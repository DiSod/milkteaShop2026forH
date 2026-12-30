/* ============================================================
 * 第 17 周 · 预测补货预演（只读）与缺货风险看板
 *
 * 两个只读内联表值函数（都不写任何数据）：
 *   1) fn_replenish_preview(@run_id)：按指定运行预览「如果现在执行一键补货会怎样」——
 *      候选原料、供应商（该原料最近一张非取消采购单的启用供应商）、建议量、
 *      单价（当前移动加权成本）、补货前后结存、可执行标记与阻塞原因；
 *   2) fn_stockout_risk(@run_id)：按预测日耗用与提前期，计算每种原料的
 *      可用天数、预计断货日与红/黄/绿风险等级。
 *
 * 与 usp_replenish_from_prediction（03-replenish.sql）口径对齐：
 *   - 候选 = 该运行 suggested_qty > 0 的原料；
 *   - 供应商取法与过程一致（无供应商历史 -> can_execute = 0，执行会整单回滚 51568）；
 *   - 单价 = 当前 moving_avg_cost（过程入库也按该成本，加结存后成本不变）；
 *   - 补货前结存取实时 qty_on_hand（不是快照）；
 *   - 过程复核对账见 07-test-preview-risk.sql（事务内实做后回滚，逐行比对预演）。
 *
 * 风险看板口径：
 *   - 日耗用 = prediction_replenish.predicted_usage（预测日这一天的预测耗用）；
 *   - 在途 = prediction_replenish.on_order_stock；提前期 = lead_time_days；
 *   - 可用天数 = (qty_on_hand + on_order_stock) / predicted_usage（两位小数，无耗用为 NULL）；
 *   - 预计断货日 = predict_date + FLOOR(可用天数)（该日起库存不再够一整天销量）；
 *   - 风险等级：RED 可用天数 < 提前期（到货前就断）；YELLOW 可用天数 < 提前期 + 3；
 *               GREEN 其他；NONE 预测耗用为 0（不参与风险排序）。
 *
 * 权限：role_manager（末尾 GRANT SELECT）。幂等：CREATE OR ALTER，不删数据。
 * ============================================================ */

/* ------------------------------------------------------------
 * 1. fn_replenish_preview —— 补货预演
 * ------------------------------------------------------------ */
CREATE OR ALTER FUNCTION dbo.fn_replenish_preview (@run_id INT)
RETURNS TABLE
AS
RETURN
(
    SELECT
        rp.run_id,
        rp.ingredient_id,
        i.ingredient_name,
        i.unit,
        i.is_active,
        rp.suggested_qty,
        i.qty_on_hand                                            AS stock_before,
        i.qty_on_hand + rp.suggested_qty                         AS stock_after,
        i.moving_avg_cost                                        AS unit_price,
        CAST(rp.suggested_qty * i.moving_avg_cost AS DECIMAL(16, 4)) AS line_amount,
        sup.supplier_id,
        s.supplier_name,
        CASE WHEN i.is_active = 0 OR sup.supplier_id IS NULL THEN 0 ELSE 1 END AS can_execute,
        CASE WHEN i.is_active = 0 THEN N'原料已停用'
             WHEN sup.supplier_id IS NULL THEN N'缺少供应商历史（执行将整单回滚 51568）'
        END                                                      AS blocker
    FROM dbo.prediction_replenish AS rp
    JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = rp.ingredient_id
    OUTER APPLY (
        SELECT TOP (1) o.supplier_id
        FROM dbo.tbl_purchase_order_detail AS d
        JOIN dbo.tbl_purchase_order AS o ON o.purchase_order_id = d.purchase_order_id
        JOIN dbo.tbl_supplier AS s2 ON s2.supplier_id = o.supplier_id
        WHERE d.ingredient_id = rp.ingredient_id
          AND o.order_status <> 'CANCELLED'
          AND s2.is_active = 1
        ORDER BY o.order_date DESC, o.purchase_order_id DESC, d.purchase_order_detail_id DESC
    ) AS sup
    LEFT JOIN dbo.tbl_supplier AS s ON s.supplier_id = sup.supplier_id
    WHERE rp.run_id = @run_id
      AND rp.suggested_qty > 0
);
GO

/* ------------------------------------------------------------
 * 2. fn_stockout_risk —— 缺货风险看板
 * ------------------------------------------------------------ */
CREATE OR ALTER FUNCTION dbo.fn_stockout_risk (@run_id INT)
RETURNS TABLE
AS
RETURN
(
    WITH base AS (
        SELECT
            rp.run_id,
            r.predict_date,
            rp.ingredient_id,
            i.ingredient_name,
            i.unit,
            i.qty_on_hand                                            AS current_stock,
            rp.on_order_stock,
            rp.predicted_usage                                       AS daily_usage,
            rp.lead_time_days,
            CASE WHEN rp.predicted_usage > 0
                 THEN CAST((i.qty_on_hand + rp.on_order_stock) / rp.predicted_usage AS DECIMAL(10, 2))
            END                                                      AS days_cover
        FROM dbo.prediction_replenish AS rp
        JOIN dbo.prediction_run AS r ON r.run_id = rp.run_id
        JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = rp.ingredient_id
        WHERE rp.run_id = @run_id
    )
    SELECT
        b.run_id,
        b.predict_date,
        b.ingredient_id,
        b.ingredient_name,
        b.unit,
        b.current_stock,
        b.on_order_stock,
        b.daily_usage,
        b.lead_time_days,
        b.days_cover,
        CAST(CASE WHEN b.days_cover IS NULL THEN NULL
                  ELSE DATEADD(day, CAST(FLOOR(b.days_cover) AS INT), b.predict_date)
             END AS DATE)                                             AS stockout_date,
        CAST(CASE WHEN b.days_cover IS NULL THEN N'NONE'
                  WHEN b.days_cover < b.lead_time_days THEN N'RED'
                  WHEN b.days_cover < b.lead_time_days + 3 THEN N'YELLOW'
                  ELSE N'GREEN'
             END AS VARCHAR(6))                                       AS risk_level
    FROM base AS b
);
GO

/* ---------- 授权：店长可读预演与风险看板 ---------- */
GRANT SELECT ON dbo.fn_replenish_preview TO role_manager;
GRANT SELECT ON dbo.fn_stockout_risk     TO role_manager;
GO

/* 自证：两个对象与两条授权都在 */
DECLARE @obj_ok INT, @grant_ok INT;
SELECT @obj_ok = COUNT(*)
  FROM sys.objects
 WHERE is_ms_shipped = 0
   AND type = 'IF'
   AND name IN (N'fn_replenish_preview', N'fn_stockout_risk');

SELECT @grant_ok = COUNT(*)
  FROM sys.database_permissions AS p
  JOIN sys.database_principals AS r ON r.principal_id = p.grantee_principal_id
 WHERE r.name = N'role_manager'
   AND p.class = 1
   AND p.permission_name = 'SELECT'
   AND p.major_id IN (OBJECT_ID(N'dbo.fn_replenish_preview'),
                      OBJECT_ID(N'dbo.fn_stockout_risk'));

IF @obj_ok <> 2 OR @grant_ok <> 2
    THROW 51598, N'【预测补货】预演/风险看板对象或授权未齐（应 2 个对象 / 2 条授权）。', 1;

PRINT N'【预测补货】预演函数 fn_replenish_preview 与风险看板函数 fn_stockout_risk 就绪，role_manager 授权 2 条。';
GO
