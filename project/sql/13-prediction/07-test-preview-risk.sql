/* ============================================================
   脚本：07-test-preview-risk.sql
   用途：第 17 周 —— 补货预演（fn_replenish_preview）与缺货风险看板（fn_stockout_risk）自证
   设计要点：
   1) 只读性：查询两个函数前后，各台账表行数与结存合计完全不变；
   2) 口径一致性：预演逐列与 prediction_replenish / tbl_ingredient / 供应商历史复算一致；
   3) 预演 = 实做：事务内给无供应商历史原料临时补一张历史单后执行
      usp_replenish_from_prediction，逐行比对预演与真实写入的采购明细 / 反馈
      （数量、单价、供应商、补货前后结存），比对完 ROLLBACK，零残留；
   4) 风险看板：覆盖该运行全部 60 行补货建议，可用天数 / 断货日 / 风险等级与基表复算一致；
   5) 权限：店长可读两个函数，收银不可读。
   用例总数固定 9，漏跑判红。
   退出码：任一 FAIL → RAISERROR 16 → 配合 sqlcmd -b 非零退出
   ============================================================ */
SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE milktea_shop;
GO

DECLARE @r TABLE
(
    seq      INT IDENTITY(1,1) PRIMARY KEY,
    item     NVARCHAR(140),
    expected NVARCHAR(80),
    actual   NVARCHAR(80),
    ok       BIT
);

DECLARE @code INT, @m NVARCHAR(400);

/* ============ 一、前置与基线 ============ */
DECLARE @run INT = dbo.fn_latest_valid_prediction(NULL);
DECLARE @cand_cnt INT = 0;

SELECT @cand_cnt = COUNT(*)
  FROM dbo.prediction_replenish
 WHERE run_id = @run AND suggested_qty > 0;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'前置·存在可用预测运行且候选 > 0', N'非空 / >=1',
        ISNULL(CONVERT(NVARCHAR(80), @run), N'NULL') + N' / ' + CAST(@cand_cnt AS NVARCHAR(10)),
        CASE WHEN @run IS NOT NULL AND @cand_cnt >= 1 THEN 1 ELSE 0 END);

IF @run IS NULL OR @cand_cnt = 0
BEGIN
    SET @m = N'【预演/风险测试】没有可用预测运行或候选原料，请先运行 weeks/week16/train_predict.py。';
    RAISERROR(@m, 16, 1);
    RETURN;
END

DECLARE @prev TABLE
(
    ingredient_id INT PRIMARY KEY,
    ingredient_name NVARCHAR(60),
    suggested_qty DECIMAL(12,3),
    stock_before DECIMAL(12,3),
    stock_after DECIMAL(12,3),
    unit_price DECIMAL(12,4),
    line_amount DECIMAL(16,4),
    supplier_id INT,
    can_execute BIT,
    blocker NVARCHAR(80)
);

DECLARE @po0 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order),
        @pod0 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail),
        @led0 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger),
        @fb0 INT = (SELECT COUNT(*) FROM dbo.replenish_feedback),
        @sum0 DECIMAL(18,3) = (SELECT ISNULL(SUM(qty_on_hand), 0) FROM dbo.tbl_ingredient);

INSERT INTO @prev (ingredient_id, ingredient_name, suggested_qty, stock_before, stock_after,
                   unit_price, line_amount, supplier_id, can_execute, blocker)
SELECT ingredient_id, ingredient_name, suggested_qty, stock_before, stock_after,
       unit_price, line_amount, supplier_id, can_execute, blocker
  FROM dbo.fn_replenish_preview(@run);

DECLARE @risk_cnt INT = (SELECT COUNT(*) FROM dbo.fn_stockout_risk(@run));

/* 断言 2：预演列与基表一致 + 覆盖全部候选 */
DECLARE @bad2 INT;
SELECT @bad2 = COUNT(*)
  FROM dbo.fn_replenish_preview(@run) AS p
  JOIN dbo.prediction_replenish AS rp ON rp.run_id = @run AND rp.ingredient_id = p.ingredient_id
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = p.ingredient_id
 WHERE p.suggested_qty <> rp.suggested_qty
    OR p.stock_before <> i.qty_on_hand
    OR p.unit_price <> i.moving_avg_cost
    OR p.line_amount <> CAST(rp.suggested_qty * i.moving_avg_cost AS DECIMAL(16,4));

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'预演·行数 = 候选数且逐列与基表一致', N'差 0 行',
        CONVERT(NVARCHAR(80), @bad2) + N' 行偏差 / 预览 ' + CAST((SELECT COUNT(*) FROM @prev) AS NVARCHAR(10)) + N' 行',
        CASE WHEN @bad2 = 0 AND (SELECT COUNT(*) FROM @prev) = @cand_cnt THEN 1 ELSE 0 END);

/* 断言 3：供应商解析与过程口径一致（独立复算）；阻塞行 = 无启用供应商的候选 */
DECLARE @bad3 INT;
SELECT @bad3 = COUNT(*)
  FROM @prev AS p
  OUTER APPLY (
      SELECT TOP (1) o.supplier_id
        FROM dbo.tbl_purchase_order_detail AS d
        JOIN dbo.tbl_purchase_order AS o ON o.purchase_order_id = d.purchase_order_id
        JOIN dbo.tbl_supplier AS s ON s.supplier_id = o.supplier_id
       WHERE d.ingredient_id = p.ingredient_id
         AND o.order_status <> 'CANCELLED'
         AND s.is_active = 1
       ORDER BY o.order_date DESC, o.purchase_order_id DESC, d.purchase_order_detail_id DESC
  ) AS sup
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = p.ingredient_id
 WHERE ISNULL(p.supplier_id, -1) <> ISNULL(sup.supplier_id, -1)
    OR p.can_execute <> CASE WHEN i.is_active = 1 AND sup.supplier_id IS NOT NULL THEN 1 ELSE 0 END
    OR (i.is_active = 1 AND sup.supplier_id IS NULL AND p.blocker IS NULL);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'预演·供应商取法与过程一致、阻塞行标出', N'差 0 行',
        CONVERT(NVARCHAR(80), @bad3) + N' 行偏差；阻塞 ' + CAST((SELECT COUNT(*) FROM @prev WHERE can_execute = 0) AS NVARCHAR(10)) + N' 行',
        CASE WHEN @bad3 = 0 THEN 1 ELSE 0 END);

/* 断言 4：两个函数只读 —— 查询前后各表行数与结存合计不变 */
DECLARE @po1 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order),
        @pod1 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail),
        @led1 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger),
        @fb1 INT = (SELECT COUNT(*) FROM dbo.replenish_feedback),
        @sum1 DECIMAL(18,3) = (SELECT ISNULL(SUM(qty_on_hand), 0) FROM dbo.tbl_ingredient);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'只读·查询预演与看板前后零写入', N'全部不变',
        CONCAT(@po1 - @po0, N'/', @pod1 - @pod0, N'/', @led1 - @led0, N'/', @fb1 - @fb0,
               N'/', CAST(@sum1 - @sum0 AS NVARCHAR(40))),
        CASE WHEN @po1 = @po0 AND @pod1 = @pod0 AND @led1 = @led0
              AND @fb1 = @fb0 AND @sum1 = @sum0 THEN 1 ELSE 0 END);

/* ============ 二、预演 = 实做（事务内执行后回滚） ============ */
DECLARE @fb_new INT = 0, @mismatch INT = 0, @prev2_cnt INT = 0;
DECLARE @res NVARCHAR(200) = NULL;

BEGIN TRY
    BEGIN TRANSACTION;

    /* 给无供应商历史的原料临时补一张历史单（演示前提，回滚时一并撤销） */
    INSERT INTO dbo.tbl_purchase_order
        (purchase_no, supplier_id, order_date, arrival_date, order_status, ordered_by, received_by)
    VALUES (N'TEST-PRV-HIST', 1, CAST(SYSDATETIME() AS DATE), CAST(SYSDATETIME() AS DATE), 'ACCEPTED', 1, 1);
    DECLARE @hist_po INT = SCOPE_IDENTITY();
    INSERT INTO dbo.tbl_purchase_order_detail
        (purchase_order_id, ingredient_id, qty_ordered, qty_received, unit_price)
    SELECT @hist_po, ingredient_id, 1.000, 1.000, unit_price FROM @prev;

    /* 补历史单后重新取预演（这才是此刻真正会执行的结果） */
    IF OBJECT_ID(N'tempdb..#prev2') IS NOT NULL DROP TABLE #prev2;
    SELECT * INTO #prev2 FROM dbo.fn_replenish_preview(@run);
    SET @prev2_cnt = (SELECT COUNT(*) FROM #prev2);

    EXEC dbo.usp_replenish_from_prediction
        @operator_id = 1, @run_id = @run, @result = @res OUTPUT;

    SELECT @fb_new = COUNT(*)
      FROM dbo.replenish_feedback
     WHERE run_id = @run AND status = 'SUCCESS';

    SELECT @mismatch = COUNT(*)
      FROM #prev2 AS p
      LEFT JOIN dbo.replenish_feedback AS f
             ON f.run_id = @run AND f.ingredient_id = p.ingredient_id AND f.status = 'SUCCESS'
      LEFT JOIN dbo.tbl_purchase_order_detail AS d
             ON d.purchase_order_id = f.purchase_order_id AND d.ingredient_id = p.ingredient_id
      LEFT JOIN dbo.tbl_purchase_order AS o
             ON o.purchase_order_id = d.purchase_order_id
     WHERE f.feedback_id IS NULL
        OR d.purchase_order_detail_id IS NULL
        OR f.actual_qty <> p.suggested_qty
        OR f.stock_before <> p.stock_before
        OR f.stock_after <> p.stock_after
        OR d.qty_ordered <> p.suggested_qty
        OR d.unit_price <> p.unit_price
        OR o.supplier_id <> p.supplier_id;

    ROLLBACK TRANSACTION;
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    IF OBJECT_ID(N'tempdb..#prev2') IS NOT NULL DROP TABLE #prev2;
    THROW;
END CATCH;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'一致·事务内实做后预演逐行等于真实写入', N'差 0 行',
        CONVERT(NVARCHAR(80), @mismatch) + N' 行偏差 / 成功反馈 ' + CAST(@fb_new AS NVARCHAR(10)) + N' 条',
        CASE WHEN @mismatch = 0 AND @fb_new = @prev2_cnt AND @prev2_cnt > 0 THEN 1 ELSE 0 END);

/* 断言 6：回滚后零残留（行数、结存、A6 漂移、审计流水） */
DECLARE @po2 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order),
        @pod2 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail),
        @led2 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger),
        @fb2 INT = (SELECT COUNT(*) FROM dbo.replenish_feedback),
        @sum2 DECIMAL(18,3) = (SELECT ISNULL(SUM(qty_on_hand), 0) FROM dbo.tbl_ingredient),
        @drift INT = (SELECT COUNT(*) FROM dbo.tbl_ingredient i
                       WHERE i.qty_on_hand <> ISNULL((SELECT SUM(qty) FROM dbo.tbl_stock_ledger
                                                       WHERE ingredient_id = i.ingredient_id), 0)),
        @audit INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记%');

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'回滚·事务后零残留且 A6 不变量成立', N'全部复原 / 漂移 0',
        CONCAT(@po2 - @po0, N'/', @pod2 - @pod0, N'/', @led2 - @led0, N'/', @fb2 - @fb0,
               N'/ drift=', @drift, N'/ audit=', @audit),
        CASE WHEN @po2 = @po0 AND @pod2 = @pod0 AND @led2 = @led0 AND @fb2 = @fb0
              AND @sum2 = @sum0 AND @drift = 0 AND @audit = 0 THEN 1 ELSE 0 END);

/* ============ 三、缺货风险看板 ============ */
DECLARE @rp_cnt INT = (SELECT COUNT(*) FROM dbo.prediction_replenish WHERE run_id = @run);

/* 断言 7：看板覆盖全部补货建议行，基础列与基表一致 */
DECLARE @bad7 INT;
SELECT @bad7 = COUNT(*)
  FROM dbo.fn_stockout_risk(@run) AS r
  JOIN dbo.prediction_replenish AS rp ON rp.run_id = @run AND rp.ingredient_id = r.ingredient_id
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = r.ingredient_id
 WHERE r.current_stock <> i.qty_on_hand
    OR r.on_order_stock <> rp.on_order_stock
    OR r.daily_usage <> rp.predicted_usage
    OR r.lead_time_days <> rp.lead_time_days;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'看板·覆盖全部建议行且基础列与基表一致', N'0 行偏差',
        CONVERT(NVARCHAR(80), @bad7) + N' 行偏差 / 看板 ' + CAST(@risk_cnt AS NVARCHAR(10)) + N' 行',
        CASE WHEN @bad7 = 0 AND @risk_cnt = @rp_cnt THEN 1 ELSE 0 END);

/* 断言 8：可用天数 / 断货日 / 风险等级与基表复算一致，且 NONE = 预测耗用为 0 的行 */
DECLARE @bad8 INT, @bad_none INT, @red_cnt INT;
SELECT @bad8 = COUNT(*)
  FROM dbo.fn_stockout_risk(@run) AS r
  JOIN dbo.prediction_replenish AS rp ON rp.run_id = @run AND rp.ingredient_id = r.ingredient_id
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = r.ingredient_id
  JOIN dbo.prediction_run AS run ON run.run_id = @run
 WHERE (rp.predicted_usage > 0 AND r.days_cover <> CAST((i.qty_on_hand + rp.on_order_stock) / NULLIF(rp.predicted_usage, 0) AS DECIMAL(10,2)))
    OR (rp.predicted_usage <= 0 AND r.days_cover IS NOT NULL)
    OR r.risk_level <> CASE
            WHEN rp.predicted_usage <= 0 THEN 'NONE'
            WHEN CAST((i.qty_on_hand + rp.on_order_stock) / NULLIF(rp.predicted_usage, 0) AS DECIMAL(10,2)) < rp.lead_time_days THEN 'RED'
            WHEN CAST((i.qty_on_hand + rp.on_order_stock) / NULLIF(rp.predicted_usage, 0) AS DECIMAL(10,2)) < rp.lead_time_days + 3 THEN 'YELLOW'
            ELSE 'GREEN' END
    OR (rp.predicted_usage > 0 AND r.stockout_date <>
            DATEADD(day, CAST(FLOOR(CAST((i.qty_on_hand + rp.on_order_stock) / NULLIF(rp.predicted_usage, 0) AS DECIMAL(10,2))) AS INT), run.predict_date))
    OR (rp.predicted_usage <= 0 AND r.stockout_date IS NOT NULL);

SELECT @bad_none = COUNT(*)
  FROM dbo.fn_stockout_risk(@run) AS r
  JOIN dbo.prediction_replenish AS rp ON rp.run_id = @run AND rp.ingredient_id = r.ingredient_id
 WHERE (r.risk_level = 'NONE' AND rp.predicted_usage > 0)
    OR (r.risk_level <> 'NONE' AND rp.predicted_usage <= 0);

SELECT @red_cnt = COUNT(*) FROM dbo.fn_stockout_risk(@run) WHERE risk_level = 'RED';

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'看板·可用天数/断货日/风险等级与复算一致', N'0 行偏差',
        CONVERT(NVARCHAR(80), @bad8) + N' / NONE 错配 ' + CONVERT(NVARCHAR(80), @bad_none) + N' / RED ' + CAST(@red_cnt AS NVARCHAR(10)),
        CASE WHEN @bad8 = 0 AND @bad_none = 0 THEN 1 ELSE 0 END);

/* 断言 9：权限 —— 店长可读，收银不可读 */
DECLARE @perm_mgr_prev INT = 0, @perm_mgr_risk INT = 0,
        @perm_cash_prev INT = 1, @perm_cash_risk INT = 1;

BEGIN TRY
    EXECUTE AS USER = N'usr_test_manager';
    SELECT @perm_mgr_prev = HAS_PERMS_BY_NAME(N'dbo.fn_replenish_preview', N'OBJECT', N'SELECT'),
           @perm_mgr_risk = HAS_PERMS_BY_NAME(N'dbo.fn_stockout_risk', N'OBJECT', N'SELECT');
    REVERT;

    EXECUTE AS USER = N'usr_test_cashier';
    SELECT @perm_cash_prev = HAS_PERMS_BY_NAME(N'dbo.fn_replenish_preview', N'OBJECT', N'SELECT'),
           @perm_cash_risk = HAS_PERMS_BY_NAME(N'dbo.fn_stockout_risk', N'OBJECT', N'SELECT');
    REVERT;
END TRY
BEGIN CATCH
    WHILE USER_NAME() LIKE N'usr_test[_]%' REVERT;
    THROW;
END CATCH;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'权限·店长可读两函数、收银不可读', N'1/1 且 0/0',
        CONCAT(ISNULL(@perm_mgr_prev, -1), N'/', ISNULL(@perm_mgr_risk, -1), N' 且 ',
               ISNULL(@perm_cash_prev, -1), N'/', ISNULL(@perm_cash_risk, -1)),
        CASE WHEN ISNULL(@perm_mgr_prev, 0) = 1 AND ISNULL(@perm_mgr_risk, 0) = 1
              AND ISNULL(@perm_cash_prev, 1) = 0 AND ISNULL(@perm_cash_risk, 1) = 0 THEN 1 ELSE 0 END);

/* ============ 四、汇总判定 ============ */
DECLARE @pass INT, @fail INT, @total INT;
SELECT @pass = SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END),
       @fail = SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END)
  FROM @r;
SET @total = @pass + @fail;

SELECT seq AS [#], item AS 项目, expected AS 期望, actual AS 实际,
       CASE WHEN ok = 1 THEN N'PASS' ELSE N'FAIL' END AS 结果
  FROM @r ORDER BY seq;

PRINT N'============================================================';
PRINT N'【预演/风险测试总览】用例数: ' + CAST(@total AS NVARCHAR(10))
    + N' | 通过: ' + CAST(@pass AS NVARCHAR(10))
    + N' | 失败: ' + CAST(@fail AS NVARCHAR(10));
PRINT N'============================================================';

IF @total <> 9
BEGIN
    SET @m = N'【预演/风险测试】用例数应为 9，实际 ' + CAST(@total AS NVARCHAR(10)) + N' 条 —— 有用例没跑，按失败处理。';
    RAISERROR(@m, 16, 1);
END
ELSE IF @fail > 0
BEGIN
    SET @m = N'【预演/风险测试】有 ' + CAST(@fail AS NVARCHAR(10)) + N' 条用例失败。';
    RAISERROR(@m, 16, 1);
END
ELSE
    PRINT N'【预演/风险测试结论】9 项断言全部通过：预演只读且与实做一致，风险看板可由基表复算。';
GO
