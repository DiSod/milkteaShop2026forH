/* ============================================================
 * 脚本：03-replenish.sql
 * 用途：第 17 周「预测驱动补货」闭环（主库 milktea_shop）
 *       1) replenish_feedback              预测补货执行反馈（成功 / 失败都留痕）
 *       2) fn_prediction_run_is_valid      某次预测运行能否用于补货（1/0）
 *       3) fn_latest_valid_prediction      最新可用于补货的预测运行（可按目标日）
 *       4) usp_replenish_from_prediction   按预测建议生成采购单、入库、写反馈
 * 幂等：表/索引不存在才建；函数、过程 CREATE OR ALTER；**不删历史运行与历史反馈**
 * 依赖：00-prediction-schema.sql、09-programmability、10-transaction、11-migration
 * 权限：目标角色 role_manager（本脚本末尾 GRANT；过程使用 WITH EXECUTE AS OWNER）
 * 口径：
 *   「有效预测运行」= status='SUCCESS'，且 FORECAST 覆盖当前全部在售商品、
 *   补货建议覆盖当前全部在用原料（见 fn_prediction_run_is_valid）。
 *   「最新」= 成功运行里 predict_date 最大的一次；同一目标日取 run_id 最大。
 *   过程只处理 suggested_qty > 0 的原料；供应商取该原料最近一张非取消采购单的
 *   启用供应商；单价取 moving_avg_cost；单事务全成或全滚，失败回滚后独立记反馈。
 * ============================================================ */
SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE milktea_shop;
GO

/* ------------------------------------------------------------
 * 1. replenish_feedback —— 预测补货执行反馈
 *    SUCCESS：事务内写入，带补货前后库存、实际补货量与采购单号；
 *    FAILED ：事务回滚后独立写入，记失败原因（原料名、供应商缺失等）。
 *    同一运行、同一原料**最多只能有一条成功反馈**（过滤唯一索引兜底）。
 * ------------------------------------------------------------ */
IF OBJECT_ID(N'dbo.replenish_feedback', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.replenish_feedback (
        feedback_id        INT IDENTITY(1, 1) NOT NULL,
        run_id             INT            NOT NULL,
        ingredient_id      INT            NOT NULL,
        suggested_qty      DECIMAL(12, 3) NOT NULL,   -- 预测建议量（快照）
        actual_qty         DECIMAL(12, 3) NULL,       -- 实际补货量（成功时=建议量）
        stock_before       DECIMAL(12, 3) NULL,       -- 补货前结存
        stock_after        DECIMAL(12, 3) NULL,       -- 补货后结存
        purchase_order_id  INT            NULL,       -- 生成 / 使用的采购单
        status             VARCHAR(10)    NOT NULL,   -- SUCCESS / FAILED
        reason             NVARCHAR(200)  NULL,       -- 成功摘要 / 失败原因
        operator_id        INT            NOT NULL,
        executed_at        DATETIME2(0)   NOT NULL
                           CONSTRAINT df_replenish_feedback_time DEFAULT SYSDATETIME(),
        CONSTRAINT pk_replenish_feedback PRIMARY KEY (feedback_id),
        CONSTRAINT fk_replenish_feedback_run FOREIGN KEY (run_id)
            REFERENCES dbo.prediction_run (run_id),
        CONSTRAINT fk_replenish_feedback_ingredient FOREIGN KEY (ingredient_id)
            REFERENCES dbo.tbl_ingredient (ingredient_id),
        CONSTRAINT fk_replenish_feedback_po FOREIGN KEY (purchase_order_id)
            REFERENCES dbo.tbl_purchase_order (purchase_order_id),
        CONSTRAINT fk_replenish_feedback_operator FOREIGN KEY (operator_id)
            REFERENCES dbo.tbl_employee (employee_id),
        CONSTRAINT ck_replenish_feedback_status CHECK (status IN ('SUCCESS', 'FAILED')),
        CONSTRAINT ck_replenish_feedback_shape CHECK (
            (status = 'SUCCESS' AND actual_qty IS NOT NULL AND actual_qty > 0
             AND stock_before IS NOT NULL AND stock_after IS NOT NULL
             AND purchase_order_id IS NOT NULL)
            OR (status = 'FAILED' AND actual_qty IS NULL
                AND stock_before IS NULL AND stock_after IS NULL
                AND purchase_order_id IS NULL)
        )
    );
END
GO

/* 同一运行、同一原料最多一条成功反馈：过滤唯一索引，兜住并发重复补货 */
IF NOT EXISTS (SELECT 1 FROM sys.indexes
               WHERE name = N'uq_replenish_feedback_success'
                 AND object_id = OBJECT_ID(N'dbo.replenish_feedback'))
BEGIN
    CREATE UNIQUE INDEX uq_replenish_feedback_success
        ON dbo.replenish_feedback (run_id, ingredient_id)
        WHERE status = 'SUCCESS';
END
GO

/* ------------------------------------------------------------
 * 2. fn_prediction_run_is_valid —— 某次预测运行能否用于补货
 *    三条都满足才返回 1：
 *      ① 运行存在且 status='SUCCESS'
 *      ② FORECAST 结果覆盖当前全部在售商品
 *      ③ 补货建议覆盖当前全部在用原料
 *    说明：按「当前」在售 / 在用核对，新增商品或新增原料后旧运行会失效，
 *          需要重新跑一次预测才能补货；理由写在脚本头部。
 * ------------------------------------------------------------ */
CREATE OR ALTER FUNCTION dbo.fn_prediction_run_is_valid (@run_id INT)
RETURNS BIT
AS
BEGIN
    IF @run_id IS NULL
        RETURN 0;

    IF NOT EXISTS (SELECT 1 FROM dbo.prediction_run AS r
                    WHERE r.run_id = @run_id AND r.status = 'SUCCESS')
        RETURN 0;

    IF NOT EXISTS (SELECT 1 FROM dbo.prediction_result AS pr
                    WHERE pr.run_id = @run_id AND pr.result_scope = 'FORECAST')
        RETURN 0;

    IF EXISTS (SELECT 1 FROM dbo.tbl_product AS p
                WHERE p.product_status = 'ON_SALE'
                  AND NOT EXISTS (SELECT 1 FROM dbo.prediction_result AS pr
                                   WHERE pr.run_id = @run_id
                                     AND pr.result_scope = 'FORECAST'
                                     AND pr.product_id = p.product_id))
        RETURN 0;

    IF NOT EXISTS (SELECT 1 FROM dbo.prediction_replenish AS rp
                    WHERE rp.run_id = @run_id)
        RETURN 0;

    IF EXISTS (SELECT 1 FROM dbo.tbl_ingredient AS i
                WHERE i.is_active = 1
                  AND NOT EXISTS (SELECT 1 FROM dbo.prediction_replenish AS rp
                                   WHERE rp.run_id = @run_id
                                     AND rp.ingredient_id = i.ingredient_id))
        RETURN 0;

    RETURN 1;
END;
GO

/* ------------------------------------------------------------
 * 3. fn_latest_valid_prediction —— 最新可用于补货的预测运行
 *    @target_date 传 NULL：在所有成功运行里按 predict_date 倒序找第一条有效的
 *    （跳过「日期更新但结果不完整」的运行，继续往前找）；表值函数参数无默认值，须显式传 NULL。
 *    @target_date 指定：只在该目标日里找。
 *    同一目标日取 run_id 最大且通过有效性校验的运行；找不到返回 NULL。
 *    注意：**不拿 SYSDATETIME 判断过期** —— 预测目标日就是业务上的"次日"，
 *          课后/演示时可能隔天运行，按日期判过期会把可用结果误杀。
 * ------------------------------------------------------------ */
CREATE OR ALTER FUNCTION dbo.fn_latest_valid_prediction (@target_date DATE)
RETURNS INT
AS
BEGIN
    DECLARE @run_id INT = NULL;

    IF @target_date IS NULL
        SELECT TOP (1) @run_id = r.run_id
          FROM dbo.prediction_run AS r
         WHERE r.status = 'SUCCESS'
           AND dbo.fn_prediction_run_is_valid(r.run_id) = 1
         ORDER BY r.predict_date DESC, r.run_id DESC;
    ELSE
        SELECT TOP (1) @run_id = r.run_id
          FROM dbo.prediction_run AS r
         WHERE r.status = 'SUCCESS'
           AND r.predict_date = @target_date
           AND dbo.fn_prediction_run_is_valid(r.run_id) = 1
         ORDER BY r.run_id DESC;

    RETURN @run_id;
END;
GO

/* ------------------------------------------------------------
 * 4. usp_replenish_from_prediction —— 预测驱动的补货入库
 *    参数：@operator_id 必填（员工，必须启用）
 *          @run_id      可选：显式指定预测运行；不传取最新有效运行
 *          @target_date 可选：限定预测目标日；与 @run_id 同传时必须一致
 *          @result      输出：一句人话结果
 *    错误码：51561 操作员无效 / 51562 运行不存在 / 51563 运行不可用 /
 *            51564 没有可用预测 / 51566 重复补货 / 51567 原料不存在或停用 /
 *            51568 无可用供应商历史 / 51569 建议量非正 / 51570 入库更新异常
 *    流程：校验 → 锁运行行（同运行串行）→ 查重复 → 逐原料锁结存、
 *          找供应商、建采购单与明细 → 实收入库（结存+移动加权成本、流水）→
 *          成功反馈 → 采购单结案 ACCEPTED → 提交。
 *    失败：回滚后（事务外）给「尚未成功」的候选原料各写一条 FAILED 反馈，
 *          再原样抛出错误；反馈写入失败不掩盖原始错误。
 * ------------------------------------------------------------ */
CREATE OR ALTER PROCEDURE dbo.usp_replenish_from_prediction
    @operator_id INT,
    @run_id      INT = NULL,
    @target_date DATE = NULL,
    @result      NVARCHAR(200) = NULL OUTPUT
WITH EXECUTE AS OWNER
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    DECLARE @use_run     INT = NULL,
            @cand_cnt    INT = 0,
            @fail_ing    INT = NULL,
            @fail_reason NVARCHAR(200) = NULL,
            @msg         NVARCHAR(400) = NULL,
            @ing_id      INT,
            @sugg        DECIMAL(12,3),
            @ing_name    NVARCHAR(60),
            @active      BIT,
            @before_qty  DECIMAL(12,3),
            @before_cost DECIMAL(12,4),
            @sup_id      INT,
            @po_id       INT,
            @po_cnt      INT = 0,
            @po_date     DATE,
            @prefix      VARCHAR(10),
            @purchase_no VARCHAR(20),
            @seq         INT,
            @last_no     VARCHAR(20) = NULL;

    /* ---------- 0. 操作员 ---------- */
    IF @operator_id IS NULL
       OR NOT EXISTS (SELECT 1 FROM dbo.tbl_employee
                       WHERE employee_id = @operator_id AND is_active = 1)
        THROW 51561, N'【预测补货】操作员不存在或已停用。', 1;

    /* ---------- 1. 选一次可用的预测运行 ---------- */
    IF @run_id IS NOT NULL
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM dbo.prediction_run WHERE run_id = @run_id)
            THROW 51562, N'【预测补货】指定的预测运行不存在。', 1;

        IF dbo.fn_prediction_run_is_valid(@run_id) = 0
            THROW 51563, N'【预测补货】指定的预测运行不可用于补货（非 SUCCESS，或预测结果不完整）。', 1;

        IF @target_date IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM dbo.prediction_run
                            WHERE run_id = @run_id AND predict_date = @target_date)
            THROW 51563, N'【预测补货】指定的预测运行与目标日期不一致。', 1;

        SET @use_run = @run_id;
    END
    ELSE
    BEGIN
        SET @use_run = dbo.fn_latest_valid_prediction(@target_date);

        IF @use_run IS NULL
            THROW 51564, N'【预测补货】找不到可用的预测结果，请先运行预测（train_predict.py）。', 1;
    END

    /* ---------- 2. 候选原料：建议补货量 > 0 ---------- */
    DECLARE @cand TABLE (
        ingredient_id INT           NOT NULL,
        suggested_qty DECIMAL(12,3) NOT NULL
    );

    INSERT INTO @cand (ingredient_id, suggested_qty)
    SELECT r.ingredient_id, r.suggested_qty
      FROM dbo.prediction_replenish AS r
     WHERE r.run_id = @use_run
       AND r.suggested_qty > 0;

    SET @cand_cnt = (SELECT COUNT(*) FROM @cand);

    IF @cand_cnt = 0
    BEGIN
        SET @result = LEFT(N'【预测补货】运行 #' + CAST(@use_run AS NVARCHAR(10))
                           + N' 没有需要补货的原料（建议量全为 0）。', 200);
        RETURN;
    END

    /* 一个供应商一张采购单：本批次内复用 */
    DECLARE @po_by_supplier TABLE (
        supplier_id       INT         NOT NULL PRIMARY KEY,
        purchase_order_id INT         NOT NULL,
        purchase_no       VARCHAR(20) NOT NULL
    );

    BEGIN TRY
        BEGIN TRANSACTION;

        /* 本次改结存由流水解释：让库存审计触发器跳过（与 usp_stock_adjust 同一约定） */
        EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;

        /* 锁住运行行：同一运行同一时刻只允许一个会话补货，后到的排队后会看到成功反馈 */
        DECLARE @lock_run INT = NULL;
        SELECT @lock_run = run_id
          FROM dbo.prediction_run WITH (UPDLOCK, HOLDLOCK)
         WHERE run_id = @use_run;

        IF @lock_run IS NULL
            THROW 51562, N'【预测补货】指定的预测运行不存在。', 1;

        /* 已成功补过货的原料不允许重复补 */
        SELECT TOP (1) @fail_ing = c.ingredient_id
          FROM @cand AS c
         WHERE EXISTS (SELECT 1 FROM dbo.replenish_feedback AS f
                        WHERE f.run_id = @use_run
                          AND f.ingredient_id = c.ingredient_id
                          AND f.status = 'SUCCESS')
         ORDER BY c.ingredient_id;

        IF @fail_ing IS NOT NULL
        BEGIN
            SET @fail_reason = N'该预测运行已补货成功，不能重复补货';
            SET @msg = N'【预测补货】运行 #' + CAST(@use_run AS NVARCHAR(10))
                     + N' 的原料 ' + CAST(@fail_ing AS NVARCHAR(10))
                     + N' 已经补货成功，不能重复补货。';
            THROW 51566, @msg, 1;
        END

        DECLARE cur CURSOR LOCAL FAST_FORWARD FOR
            SELECT ingredient_id, suggested_qty FROM @cand ORDER BY ingredient_id;

        OPEN cur;
        FETCH NEXT FROM cur INTO @ing_id, @sugg;

        WHILE @@FETCH_STATUS = 0
        BEGIN
            SET @fail_ing = @ing_id;
            SET @fail_reason = NULL;

            /* 锁结存行并取当前值 */
            SELECT @ing_name    = i.ingredient_name,
                   @active      = i.is_active,
                   @before_qty  = i.qty_on_hand,
                   @before_cost = i.moving_avg_cost
              FROM dbo.tbl_ingredient AS i WITH (UPDLOCK, ROWLOCK)
             WHERE i.ingredient_id = @ing_id;

            IF @ing_name IS NULL OR @active = 0
            BEGIN
                SET @msg = N'【预测补货】原料 ' + CAST(@ing_id AS NVARCHAR(10))
                         + N' 不存在或已停用。';
                SET @fail_reason = LEFT(@msg, 200);
                THROW 51567, @msg, 1;
            END

            IF @sugg IS NULL OR @sugg <= 0
            BEGIN
                SET @msg = N'【预测补货】原料「' + @ing_name + N'」的建议补货量必须为正数。';
                SET @fail_reason = LEFT(@msg, 200);
                THROW 51569, @msg, 1;
            END

            /* 供应商：该原料最近一张非取消采购单的启用供应商 */
            SET @sup_id = NULL;
            SELECT TOP (1) @sup_id = o.supplier_id
              FROM dbo.tbl_purchase_order_detail AS d
              JOIN dbo.tbl_purchase_order AS o
                ON o.purchase_order_id = d.purchase_order_id
              JOIN dbo.tbl_supplier AS s
                ON s.supplier_id = o.supplier_id
             WHERE d.ingredient_id = @ing_id
               AND o.order_status <> 'CANCELLED'
               AND s.is_active = 1
             ORDER BY o.order_date DESC, o.purchase_order_id DESC,
                      d.purchase_order_detail_id DESC;

            IF @sup_id IS NULL
            BEGIN
                SET @msg = N'【预测补货】原料「' + @ing_name
                         + N'」没有可用的供应商历史，本次补货整单回滚。';
                SET @fail_reason = LEFT(@msg, 200);
                THROW 51568, @msg, 1;
            END

            /* 采购单头：同一供应商复用本批次内的那一张 */
            SELECT @po_id = purchase_order_id,
                   @purchase_no = purchase_no
              FROM @po_by_supplier
             WHERE supplier_id = @sup_id;

            IF @po_id IS NULL
            BEGIN
                SET @po_date = CAST(SYSDATETIME() AS DATE);
                SET @prefix = 'PO' + CONVERT(VARCHAR(8), @po_date, 112);
                SET @seq = 0;
                SELECT TOP (1) @last_no = purchase_no
                  FROM dbo.tbl_purchase_order WITH (UPDLOCK, HOLDLOCK)
                 WHERE purchase_no LIKE @prefix + '%'
                   AND LEN(purchase_no) > 10
                   AND SUBSTRING(purchase_no, 11, 20) NOT LIKE '%[^0-9]%'
                 ORDER BY LEN(purchase_no) DESC, purchase_no DESC;

                IF @last_no IS NOT NULL
                    SET @seq = CAST(SUBSTRING(@last_no, 11, 20) AS INT);

                SET @seq = @seq + 1;
                SET @purchase_no = @prefix + RIGHT('000' + CAST(@seq AS VARCHAR(10)), 3);

                INSERT INTO dbo.tbl_purchase_order
                    (purchase_no, supplier_id, order_date, arrival_date,
                     order_status, ordered_by, received_by)
                VALUES
                    (@purchase_no, @sup_id, @po_date, NULL,
                     'ORDERED', @operator_id, NULL);

                SET @po_id = SCOPE_IDENTITY();
                SET @po_cnt = @po_cnt + 1;

                INSERT INTO @po_by_supplier (supplier_id, purchase_order_id, purchase_no)
                VALUES (@sup_id, @po_id, @purchase_no);
            END

            /* 采购明细：下单数量 = 建议量，单价取当前移动加权成本 */
            INSERT INTO dbo.tbl_purchase_order_detail
                (purchase_order_id, ingredient_id, qty_ordered, qty_received, unit_price)
            VALUES
                (@po_id, @ing_id, @sugg, 0.000, @before_cost);

            /* ① 改实收（守卫：不能超收；应恰好命中刚插入的那一行） */
            UPDATE dbo.tbl_purchase_order_detail
               SET qty_received = qty_received + @sugg
             WHERE purchase_order_id = @po_id
               AND ingredient_id = @ing_id
               AND qty_received = 0
               AND qty_ordered = @sugg;

            IF @@ROWCOUNT <> 1
                THROW 51570, N'【预测补货】采购明细实收入库更新异常。', 1;

            /* ② 加结存 + 重算移动加权成本（同一句，要么都生效要么都不生效） */
            UPDATE dbo.tbl_ingredient
               SET qty_on_hand     = @before_qty + @sugg,
                   moving_avg_cost = CAST((@before_qty * @before_cost + @sugg * @before_cost)
                                          / NULLIF(@before_qty + @sugg, 0) AS DECIMAL(12,4))
             WHERE ingredient_id = @ing_id;

            /* ③ 写采购入库流水（remark 列 NVARCHAR(100)，做长度兜底） */
            INSERT INTO dbo.tbl_stock_ledger
                (ingredient_id, ledger_type, qty, ref_type, purchase_order_id,
                 order_id, operator_id, ledger_time, remark)
            VALUES
                (@ing_id, 'PURCHASE_IN', @sugg, 'PURCHASE', @po_id,
                 NULL, @operator_id, SYSDATETIME(),
                 LEFT(N'预测补货 运行#' + CAST(@use_run AS NVARCHAR(10)), 100));

            /* ④ 成功反馈（事务内：和入库一起要么都留要么都滚） */
            INSERT INTO dbo.replenish_feedback
                (run_id, ingredient_id, suggested_qty, actual_qty,
                 stock_before, stock_after, purchase_order_id, status, reason,
                 operator_id, executed_at)
            VALUES
                (@use_run, @ing_id, @sugg, @sugg,
                 @before_qty, @before_qty + @sugg, @po_id, 'SUCCESS',
                 LEFT(N'按预测建议自动补货入库（' + CAST(@purchase_no AS NVARCHAR(20)) + N'）', 200),
                 @operator_id, SYSDATETIME());

            FETCH NEXT FROM cur INTO @ing_id, @sugg;
        END

        CLOSE cur;
        DEALLOCATE cur;

        /* ⑤ 采购单结案：本批次建的单全部 ACCEPTED */
        UPDATE dbo.tbl_purchase_order
           SET order_status = 'ACCEPTED',
               received_by  = @operator_id,
               arrival_date = CAST(SYSDATETIME() AS DATE)
         WHERE purchase_order_id IN (SELECT purchase_order_id FROM @po_by_supplier);

        COMMIT TRANSACTION;

        EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
    END TRY
    BEGIN CATCH
        DECLARE @err_msg NVARCHAR(400) = ERROR_MESSAGE();

        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        SET XACT_ABORT OFF;
        EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;

        /* 反馈写入失败不能掩盖原始错误：包一层 TRY/CATCH */
        BEGIN TRY
            IF @use_run IS NOT NULL
               AND EXISTS (SELECT 1 FROM @cand)
            BEGIN
                SET @fail_reason = LEFT(ISNULL(@fail_reason, @err_msg), 200);

                INSERT INTO dbo.replenish_feedback
                    (run_id, ingredient_id, suggested_qty, status, reason,
                     operator_id, executed_at)
                SELECT @use_run, c.ingredient_id, c.suggested_qty, 'FAILED',
                       CASE WHEN @fail_ing IS NULL OR c.ingredient_id = @fail_ing
                            THEN @fail_reason
                            ELSE LEFT(N'整单回滚，未执行（' + @fail_reason + N'）', 200)
                       END,
                       @operator_id, SYSDATETIME()
                  FROM @cand AS c
                 WHERE NOT EXISTS (SELECT 1 FROM dbo.replenish_feedback AS f
                                    WHERE f.run_id = @use_run
                                      AND f.ingredient_id = c.ingredient_id
                                      AND f.status = 'SUCCESS');
            END
        END TRY
        BEGIN CATCH
            /* 记反馈失败，忽略；原始错误下面照抛 */
        END CATCH;

        THROW;                          -- 原样抛出，错误号不丢
    END CATCH

    SET @result = LEFT(N'已按预测运行 #' + CAST(@use_run AS NVARCHAR(10))
                       + N' 补货 ' + CAST(@cand_cnt AS NVARCHAR(10))
                       + N' 种原料，生成 ' + CAST(@po_cnt AS NVARCHAR(10)) + N' 张采购单并入库。', 200);
END;
GO

/* ---------- 授权：店长可看预测建议 / 反馈，可执行预测补货 ---------- */
GRANT SELECT  ON dbo.prediction_run              TO role_manager;
GRANT SELECT  ON dbo.prediction_replenish        TO role_manager;
GRANT SELECT  ON dbo.replenish_feedback          TO role_manager;
GRANT EXECUTE ON dbo.fn_prediction_run_is_valid  TO role_manager;
GRANT EXECUTE ON dbo.fn_latest_valid_prediction  TO role_manager;
GRANT EXECUTE ON dbo.usp_replenish_from_prediction TO role_manager;
GO

/* 自证：本脚本涉及的对象与授权都在 */
DECLARE @obj_ok INT, @grant_ok INT;
SELECT @obj_ok = COUNT(*)
  FROM sys.objects
 WHERE is_ms_shipped = 0
   AND name IN (N'replenish_feedback', N'fn_prediction_run_is_valid',
                N'fn_latest_valid_prediction', N'usp_replenish_from_prediction');

SELECT @grant_ok = COUNT(*)
  FROM sys.database_permissions AS p
  JOIN sys.database_principals AS r ON r.principal_id = p.grantee_principal_id
 WHERE r.name = N'role_manager'
   AND p.class = 1
   AND p.major_id IN (OBJECT_ID(N'dbo.prediction_run'),
                      OBJECT_ID(N'dbo.prediction_replenish'),
                      OBJECT_ID(N'dbo.replenish_feedback'),
                      OBJECT_ID(N'dbo.fn_prediction_run_is_valid'),
                      OBJECT_ID(N'dbo.fn_latest_valid_prediction'),
                      OBJECT_ID(N'dbo.usp_replenish_from_prediction'));

IF @obj_ok <> 4 OR @grant_ok <> 6
    THROW 51599, N'【预测补货】对象或授权未齐（应 4 个对象 / 6 条授权）。', 1;

PRINT N'【预测补货】对象 4 个、role_manager 授权 6 条就绪。';
GO
