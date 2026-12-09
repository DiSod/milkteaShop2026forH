/* ============================================================
 * 脚本：tests/object-calls.sql
 * 用途：第 10—11 周「可编程对象」逐个调用取证 —— 每个对象都给
 *       正常入参 + 异常入参，打印入参、返回值 / 结果集 / 错误号；
 *       P-2 的下单 / 取消过程单独一段（需要造单，正常路径包事务回滚）。
 *       末尾演示触发器在「单行更新」与「多行更新」下的行为。
 * 依赖：00-bootstrap ~ 11-migration（全库就绪），建议先跑 99-rebuild
 * 阶段：第 13 周阶段整理（课程要求结果目录含「过程 / 函数对象的
 *       正常与异常调用结果」与「触发器的单行/多行结果」）
 * 幂等：是（异常用例只读；正常用例包在外层事务里，结束即回滚）
 * 用法：sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i tests\object-calls.sql
 * ============================================================ */
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

PRINT N'=== 可编程对象逐个调用（正常 + 异常） ===';
GO

/* ---------- 1. dbo.fn_replenish_qty ---------- */
PRINT N'';
PRINT N'[1] dbo.fn_replenish_qty(@ingredient_id INT) RETURNS DECIMAL(12,3)';
DECLARE @ing INT =
    (SELECT TOP 1 i.ingredient_id
     FROM   dbo.tbl_ingredient AS i
     WHERE  i.qty_on_hand < ISNULL(i.target_level, i.reorder_point * 2)
     ORDER BY i.ingredient_id);

SELECT  @ing          AS 入参_原料编号,
        i.ingredient_code AS 原料编码,
        i.qty_on_hand  AS 当前结存,
        ISNULL(i.target_level, i.reorder_point * 2) AS 目标水位,
        dbo.fn_replenish_qty(@ing) AS 返回值_应补数量
FROM    dbo.tbl_ingredient AS i
WHERE   i.ingredient_id = @ing;

SELECT  999999 AS 入参_不存在的原料, dbo.fn_replenish_qty(999999) AS 返回值_应为NULL;
GO

/* ---------- 2. dbo.fn_sales_summary ---------- */
PRINT N'';
PRINT N'[2] dbo.fn_sales_summary(@start_date DATE, @end_date DATE) RETURNS TABLE';
PRINT N'  正常：2026-09-18 ~ 2026-09-23（闭区间）';
SELECT  COUNT(*)          AS 商品行数,
        SUM(s.qty)        AS 总杯数,
        SUM(s.amount)     AS 总金额
FROM    dbo.fn_sales_summary('2026-09-18', '2026-09-23') AS s;

PRINT N'  异常：起止颠倒（2026-09-23 ~ 2026-09-18）→ 空集';
SELECT COUNT(*) AS 商品行数 FROM dbo.fn_sales_summary('2026-09-23', '2026-09-18') AS s;

PRINT N'  异常：入参 NULL → 空集';
SELECT COUNT(*) AS 商品行数 FROM dbo.fn_sales_summary(NULL, '2026-09-23') AS s;
GO

/* ---------- 3. dbo.fn_discount_amount ---------- */
PRINT N'';
PRINT N'[3] dbo.fn_discount_amount(@member_id INT, @amount DECIMAL(10,2), @coupon_id INT)';
DECLARE @mid INT = (SELECT TOP 1 member_id FROM dbo.tbl_member ORDER BY member_id);

SELECT  N'散客 60 元（满 50 减 8）'      AS 场景, dbo.fn_discount_amount(NULL,    60.00, NULL) AS 折扣金额,
        CAST(8.00 AS DECIMAL(10,2))      AS 预期
UNION ALL
SELECT  N'会员 60 元（满减 8 + 会员 1）', dbo.fn_discount_amount(@mid,    60.00, NULL), CAST(9.00 AS DECIMAL(10,2))
UNION ALL
SELECT  N'散客 20 元（不达门槛）',        dbo.fn_discount_amount(NULL,    20.00, NULL), CAST(0.00 AS DECIMAL(10,2))
UNION ALL
SELECT  N'散客 20 元 + 不存在的券',       dbo.fn_discount_amount(NULL,    20.00, 999999), CAST(0.00 AS DECIMAL(10,2))
UNION ALL
SELECT  N'金额 NULL（非法入参）',          dbo.fn_discount_amount(NULL,    NULL,  NULL), CAST(0.00 AS DECIMAL(10,2));
GO

/* ---------- 4. dbo.usp_sales_report ---------- */
PRINT N'';
PRINT N'[4] dbo.usp_sales_report(@start_date DATE, @end_date DATE)';
PRINT N'  正常：2026-09-18 ~ 2026-09-23';
EXEC dbo.usp_sales_report @start_date = '2026-09-18', @end_date = '2026-09-23';

PRINT N'  异常：开始晚于结束 → 应抛 51402';
BEGIN TRY
    EXEC dbo.usp_sales_report @start_date = '2026-09-23', @end_date = '2026-09-18';
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH
GO

/* ---------- 5. dbo.usp_stock_adjust ---------- */
PRINT N'';
PRINT N'[5] dbo.usp_stock_adjust(@ingredient_id, @delta, @reason, @operator_id)';
DECLARE @op  INT = (SELECT TOP 1 employee_id FROM dbo.tbl_employee ORDER BY employee_id);
DECLARE @ing2 INT = (SELECT TOP 1 ingredient_id FROM dbo.tbl_ingredient ORDER BY ingredient_id);

PRINT N'  异常：调整数量 0 → 应抛 51412';
BEGIN TRY
    EXEC dbo.usp_stock_adjust @ingredient_id = @ing2, @delta = 0, @reason = N'用例', @operator_id = @op;
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH

PRINT N'  异常：原因为空 → 应抛 51413';
BEGIN TRY
    EXEC dbo.usp_stock_adjust @ingredient_id = @ing2, @delta = 1, @reason = N'', @operator_id = @op;
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH

PRINT N'  正常：+2.000（外层事务包裹，演示完回滚，库不留痕）';
BEGIN TRANSACTION;
    DECLARE @before DECIMAL(12,3) = (SELECT qty_on_hand FROM dbo.tbl_ingredient WHERE ingredient_id = @ing2);
    EXEC dbo.usp_stock_adjust @ingredient_id = @ing2, @delta = 2.000, @reason = N'对象调用取证', @operator_id = @op;
    SELECT  @ing2 AS 原料编号,
            @before AS 调整前,
            (SELECT qty_on_hand FROM dbo.tbl_ingredient WHERE ingredient_id = @ing2) AS 调整后,
            (SELECT SUM(qty) FROM dbo.tbl_stock_ledger WHERE ingredient_id = @ing2) AS 流水合计,
            (SELECT TOP 1 ledger_type FROM dbo.tbl_stock_ledger
              WHERE ingredient_id = @ing2 ORDER BY ledger_id DESC) AS 最新流水类型;
ROLLBACK TRANSACTION;
SET XACT_ABORT OFF;   -- 过程内 SET XACT_ABORT ON 会留在会话上，显式还原
PRINT N'  已回滚：库回到调用前状态。';
GO

/* ---------- 6. dbo.usp_daily_report ---------- */
PRINT N'';
PRINT N'[6] dbo.usp_daily_report(@start_date DATE, @end_date DATE)';
PRINT N'  正常：2026-09-18 ~ 2026-09-23';
EXEC dbo.usp_daily_report @start_date = '2026-09-18', @end_date = '2026-09-23';

PRINT N'  异常：起止日期为空 → 应抛 51421';
BEGIN TRY
    EXEC dbo.usp_daily_report @start_date = NULL, @end_date = '2026-09-23';
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH
GO

/* ---------- 7. dbo.usp_complete_order ---------- */
PRINT N'';
PRINT N'[7] dbo.usp_complete_order(@order_id INT, @result NVARCHAR(200) OUTPUT)';
DECLARE @done INT = (SELECT TOP 1 order_id FROM dbo.tbl_order_header
                      WHERE order_status = 'COMPLETED' ORDER BY order_id);

PRINT N'  正常（幂等）：对已完成订单再调用一次，应返回提示而不报错';
DECLARE @msg NVARCHAR(200);
BEGIN TRY
    EXEC dbo.usp_complete_order @order_id = @done, @result = @msg OUTPUT;
    PRINT CONCAT(N'  ✅ 返回：', @msg);
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✗ 意外抛错 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH

PRINT N'  异常：不存在的订单 → 应抛 51542';
BEGIN TRY
    EXEC dbo.usp_complete_order @order_id = 999999, @result = @msg OUTPUT;
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH
GO

/* ---------- 8. 触发器：单行 / 多行 ---------- */
PRINT N'';
PRINT N'[8] dbo.trg_ingredient_qty_audit —— 绕过业务入口直接改结存时的单行 / 多行记录';
BEGIN TRANSACTION;

DECLARE @audit_before INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');

PRINT N'  单行：直接改 1 个原料的结存';
UPDATE dbo.tbl_ingredient
SET    qty_on_hand = qty_on_hand + 1.000
WHERE  ingredient_id = (SELECT MIN(ingredient_id) FROM dbo.tbl_ingredient);
SELECT N'单行更新' AS 场景,
       (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%') - @audit_before AS 新增审计流水,
       1 AS 预期;

PRINT N'  多行：一条 UPDATE 改 3 个原料的结存';
DECLARE @audit_mid INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');
;WITH t AS (SELECT TOP 3 * FROM dbo.tbl_ingredient ORDER BY ingredient_id)
UPDATE t
SET    qty_on_hand = qty_on_hand - 0.500;
SELECT N'多行更新' AS 场景,
       (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%') - @audit_mid AS 新增审计流水,
       3 AS 预期;

PRINT N'  业务入口（带豁免标记）：不该再记审计流水';
DECLARE @audit_now INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
UPDATE dbo.tbl_ingredient
SET    qty_on_hand = qty_on_hand + 0.500
WHERE  ingredient_id = (SELECT MIN(ingredient_id) FROM dbo.tbl_ingredient);
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
SELECT N'业务入口（豁免）' AS 场景,
       (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%') - @audit_now AS 新增审计流水,
       0 AS 预期;

SELECT N'回滚前漂移（含豁免路径直接改库的 1 行，属预期）' AS 检查,
       (SELECT COUNT(*) FROM dbo.tbl_ingredient i
         WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(qty), 0) FROM dbo.tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)) AS 漂移行数;
ROLLBACK TRANSACTION;

SELECT N'回滚后漂移' AS 检查,
       (SELECT COUNT(*) FROM dbo.tbl_ingredient i
         WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(qty), 0) FROM dbo.tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)) AS 漂移行数;
GO

PRINT N'';
PRINT N'=== 逐个调用取证结束：库已回滚到调用前状态 ===';
PRINT N'';
/* ---------- 9. P-2 过程：下单 / 取消（第 13 周合入） ---------- */
PRINT N'';
PRINT N'[9] dbo.usp_create_order / dbo.usp_cancel_order（P-2；需要造单）';

/* 异常用例放在事务外：两个过程都是 XACT_ABORT ON，在外层事务里抛错会让事务变
   不可提交（3903），后面的正常用例就跑不完。这两个用例本身不写数据，独立跑更干净。 */
PRINT N'  异常：items_json 不是合法 JSON → 应抛 51431';
BEGIN TRY
    EXEC dbo.usp_create_order @items_json = N'{bad}';
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH;
GO

PRINT N'  异常：取消不存在的订单 → 应抛 51441';
BEGIN TRY
    EXEC dbo.usp_cancel_order @order_id = 99999999;
    PRINT N'  ✗ 未抛出（与预期不符）';
END TRY
BEGIN CATCH
    PRINT CONCAT(N'  ✅ 捕获 ', ERROR_NUMBER(), N'：', ERROR_MESSAGE());
END CATCH;
GO

BEGIN TRANSACTION;

DECLARE @p_member INT = 1;
DECLARE @p_prod INT, @p_cup INT, @p_sugar INT, @p_ice INT;
DECLARE @p_json NVARCHAR(MAX);
DECLARE @p_res TABLE (
    order_id      INT,
    order_no      VARCHAR(30),
    pickup_no     INT,
    amount_paid   DECIMAL(10,2),
    earned_points INT,
    lines         INT,
    discount      DECIMAL(10,2),
    coupon_id     INT
);
DECLARE @p_new_oid INT, @p_paid DECIMAL(10,2), @p_earned INT;

SELECT TOP (1)
       @p_prod = v.product_id,
       @p_cup  = v.cup_spec_id
  FROM dbo.vw_product_stock_availability AS v
 WHERE v.product_status         = 'ON_SALE'
   AND v.is_ingredient_sold_out = 0
   AND v.theor_makeable_cups   >= 5
 ORDER BY v.product_id, v.cup_spec_id;

SELECT TOP (1) @p_sugar = spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'SUGAR' ORDER BY spec_option_id;
SELECT TOP (1) @p_ice   = spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'ICE'   ORDER BY spec_option_id;

SET @p_json = N'[{"product_id":' + CAST(@p_prod AS NVARCHAR(10))
            + N',"cup_spec_id":' + CAST(@p_cup AS NVARCHAR(10))
            + N',"sugar_spec_id":' + CAST(@p_sugar AS NVARCHAR(10))
            + N',"ice_spec_id":' + CAST(@p_ice AS NVARCHAR(10))
            + N',"qty":2}]';

PRINT N'  正常：会员单 2 杯（过程内扣料、写单、计积分）';
INSERT INTO @p_res
    EXEC dbo.usp_create_order
         @member_id  = @p_member,
         @cashier_id = NULL,
         @coupon_id  = NULL,
         @items_json = @p_json;
SELECT TOP (1) @p_new_oid = order_id, @p_paid = amount_paid, @p_earned = earned_points FROM @p_res;
SELECT N'下单' AS 场景, @p_new_oid AS 新订单号, @p_paid AS 实付金额,
       @p_earned AS 获得积分, (SELECT COUNT(*) FROM @p_res) AS 结果行数;

PRINT N'  正常：取消刚下的单（回冲库存 + 扣回积分）';
EXEC dbo.usp_cancel_order @order_id = @p_new_oid, @member_id = @p_member;
SELECT N'取消后' AS 场景, h.order_status AS 订单状态,
       (SELECT COUNT(*) FROM dbo.tbl_stock_ledger
         WHERE order_id = h.order_id AND ledger_type = 'CANCEL_BACK') AS 回冲流水条数
  FROM dbo.tbl_order_header AS h
 WHERE h.order_id = @p_new_oid;

ROLLBACK TRANSACTION;
PRINT N'  已回滚：订单、库存与积分回到调用前状态。';
GO

PRINT N'结论：9 个可编程对象的正常与异常调用已逐个取证，库已回滚。';
