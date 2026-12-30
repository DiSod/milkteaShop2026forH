/* ============================================================
   脚本：04-test-replenish.sql
   用途：第 17 周 —— 预测驱动补货（usp_replenish_from_prediction）正反例
   设计要点：
   1) 正例：给缺供应商历史的原料临时补一条历史采购单，跑通
      「预测建议 → 采购单 → 入库 → 反馈」整条链路，再复核台账守恒（A6）
      与库存审计触发器零误记。
   2) 反例：操作员 / 运行 / 目标日 / 重复补货 / 无供应商历史 各自验证
      错误号与「零写入」；「无候选」在事务内构造并回滚，不留痕。
   3) 测试数据全部清理后复核：采购单 / 明细 / 流水 / 反馈行数与结存回到测试前。
   4) 前置条件：已跑过第 16 周 train_predict.py（存在可用的预测运行）。
   用例总数固定 27，漏跑判红。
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
DECLARE @run      INT = NULL,
        @cand_cnt INT = 0,
        @sum_sugg DECIMAL(12,3) = 0;

SET @run = dbo.fn_latest_valid_prediction(NULL);

SELECT @cand_cnt = COUNT(*), @sum_sugg = ISNULL(SUM(suggested_qty), 0)
  FROM dbo.prediction_replenish
 WHERE run_id = @run AND suggested_qty > 0;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'前置·存在可用预测运行且候选>0', N'非空 / >=1',
        ISNULL(CONVERT(NVARCHAR(80), @run), N'NULL') + N' / ' + CAST(@cand_cnt AS NVARCHAR(10)),
        CASE WHEN @run IS NOT NULL AND @cand_cnt >= 1 THEN 1 ELSE 0 END);

IF @run IS NULL OR @cand_cnt = 0
BEGIN
    SET @m = N'【预测补货测试】没有可用的预测运行或候选原料，请先运行 weeks/week16/train_predict.py。';
    RAISERROR(@m, 16, 1);
    RETURN;
END

DECLARE @po_before INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order),
        @pod_before INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail),
        @led_before INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger),
        @fb_before INT = (SELECT COUNT(*) FROM dbo.replenish_feedback),
        @fb_succ_before INT = (SELECT COUNT(*) FROM dbo.replenish_feedback
                                WHERE run_id = @run AND status = 'SUCCESS');

CREATE TABLE #orig (ingredient_id INT PRIMARY KEY, qty DECIMAL(12,3), cost DECIMAL(12,4));

INSERT INTO #orig (ingredient_id, qty, cost)
SELECT r.ingredient_id, i.qty_on_hand, i.moving_avg_cost
  FROM dbo.prediction_replenish AS r
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = r.ingredient_id
 WHERE r.run_id = @run AND r.suggested_qty > 0;

/* 清理上次可能残留的测试数据（幂等） */
DELETE FROM dbo.tbl_stock_ledger
 WHERE purchase_order_id IN (SELECT purchase_order_id FROM dbo.tbl_purchase_order WHERE purchase_no = 'TEST-RPL-HIST');
DELETE FROM dbo.tbl_purchase_order_detail
 WHERE purchase_order_id IN (SELECT purchase_order_id FROM dbo.tbl_purchase_order WHERE purchase_no = 'TEST-RPL-HIST');
DELETE FROM dbo.tbl_purchase_order WHERE purchase_no = 'TEST-RPL-HIST';
DELETE FROM dbo.prediction_run
 WHERE message = N'空运行：仅用于测试' AND NOT EXISTS (SELECT 1 FROM dbo.prediction_result x WHERE x.run_id = prediction_run.run_id);

/* ============ 二、函数与参数校验（只读） ============ */
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'有效性·fn_prediction_run_is_valid(@run)=1', N'1',
        CONVERT(NVARCHAR(80), dbo.fn_prediction_run_is_valid(@run)),
        CASE WHEN dbo.fn_prediction_run_is_valid(@run) = 1 THEN 1 ELSE 0 END);

/* 临时插入一条「SUCCESS 但没有任何预测结果」的运行：最新有效运行仍应是 @run */
DECLARE @empty_run INT;
INSERT INTO dbo.prediction_run
    (predict_date, train_start_date, train_end_date, test_start_date, test_end_date,
     data_version, model_name, feature_list, status, message)
VALUES ('2026-10-02', '2025-10-01', '2026-06-30', '2026-07-01', '2026-09-30',
        N'TEST-EMPTY-RUN', N'test-empty', N'none', 'SUCCESS', N'空运行：仅用于测试');
SET @empty_run = SCOPE_IDENTITY();

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'有效性·无预测结果的运行判为无效', N'0',
        CONVERT(NVARCHAR(80), dbo.fn_prediction_run_is_valid(@empty_run)),
        CASE WHEN dbo.fn_prediction_run_is_valid(@empty_run) = 0 THEN 1 ELSE 0 END);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'有效性·fn_latest_valid_prediction 跳过空运行', CONVERT(NVARCHAR(80), @run),
        ISNULL(CONVERT(NVARCHAR(80), dbo.fn_latest_valid_prediction(NULL)), N'NULL'),
        CASE WHEN dbo.fn_latest_valid_prediction(NULL) = @run THEN 1 ELSE 0 END);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = NULL, @run_id = @run;
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·操作员为空 → 51561', N'51561', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51561 THEN 1 ELSE 0 END);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 999999, @run_id = @run;
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·操作员不存在 → 51561', N'51561', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51561 THEN 1 ELSE 0 END);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = 999999;
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·预测运行不存在 → 51562', N'51562', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51562 THEN 1 ELSE 0 END);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = @run, @target_date = '1999-01-01';
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·目标日与运行不一致 → 51563', N'51563', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51563 THEN 1 ELSE 0 END);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = @empty_run;
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·运行不可用（无预测结果）→ 51563', N'51563', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51563 THEN 1 ELSE 0 END);

/* ============ 三、正例：补齐供应商历史后整单补货 ============ */
INSERT INTO dbo.tbl_purchase_order
    (purchase_no, supplier_id, order_date, arrival_date, order_status, ordered_by, received_by)
VALUES ('TEST-RPL-HIST', 1, CAST(SYSDATETIME() AS DATE), CAST(SYSDATETIME() AS DATE),
        'ACCEPTED', 1, 1);
DECLARE @hist_po INT = SCOPE_IDENTITY();
DECLARE @po_with_hist INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order);

INSERT INTO dbo.tbl_purchase_order_detail
    (purchase_order_id, ingredient_id, qty_ordered, qty_received, unit_price)
SELECT @hist_po, o.ingredient_id, 1.000, 1.000, o.cost
  FROM #orig AS o;

DECLARE @result NVARCHAR(200) = NULL;
EXEC dbo.usp_replenish_from_prediction
    @operator_id = 1, @run_id = @run, @result = @result OUTPUT;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·调用成功并返回结果文案', N'含「已按预测运行 #' + CONVERT(NVARCHAR(80), @run) + N'」',
        ISNULL(@result, N'NULL'),
        CASE WHEN @result LIKE N'%已按预测运行 #' + CONVERT(NVARCHAR(80), @run) + N'%' THEN 1 ELSE 0 END);

DECLARE @fb_after INT = (SELECT COUNT(*) FROM dbo.replenish_feedback WHERE run_id = @run AND status = 'SUCCESS');
DECLARE @fb_new INT = @fb_after - @fb_succ_before;

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·SUCCESS 反馈条数 = 候选数', CONVERT(NVARCHAR(80), @cand_cnt),
        CONVERT(NVARCHAR(80), @fb_new),
        CASE WHEN @fb_new = @cand_cnt THEN 1 ELSE 0 END);

DECLARE @fb_bad INT;
SELECT @fb_bad = COUNT(*)
  FROM dbo.replenish_feedback AS f
  JOIN dbo.prediction_replenish AS pr
    ON pr.run_id = f.run_id AND pr.ingredient_id = f.ingredient_id
 WHERE f.run_id = @run AND f.status = 'SUCCESS'
   AND (f.actual_qty IS NULL OR f.actual_qty <> pr.suggested_qty
        OR f.stock_before IS NULL
        OR f.stock_after <> f.stock_before + f.actual_qty
        OR f.purchase_order_id IS NULL
        OR f.operator_id <> 1);
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·反馈数量/结存前后自洽', N'0', CONVERT(NVARCHAR(80), @fb_bad),
        CASE WHEN @fb_bad = 0 THEN 1 ELSE 0 END);

DECLARE @pos TABLE (po_id INT PRIMARY KEY);
INSERT INTO @pos (po_id)
SELECT DISTINCT f.purchase_order_id
  FROM dbo.replenish_feedback AS f
 WHERE f.run_id = @run AND f.status = 'SUCCESS' AND f.purchase_order_id IS NOT NULL;

DECLARE @new_po INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order) - @po_with_hist;
DECLARE @po_bad INT;
SELECT @po_bad = COUNT(*)
  FROM dbo.tbl_purchase_order AS o
 WHERE o.purchase_order_id IN (SELECT po_id FROM @pos)
   AND (o.order_status <> 'ACCEPTED' OR o.received_by IS NULL OR o.arrival_date IS NULL);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·生成采购单 1 张且 ACCEPTED/已收货', N'1 / 0',
        CONVERT(NVARCHAR(80), @new_po) + N' / ' + CONVERT(NVARCHAR(80), @po_bad),
        CASE WHEN @new_po = 1 AND @po_bad = 0 THEN 1 ELSE 0 END);

DECLARE @pod_new INT = (SELECT COUNT(*)
                          FROM dbo.tbl_purchase_order_detail
                         WHERE purchase_order_id IN (SELECT po_id FROM @pos));
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·采购明细条数 = 候选数', CONVERT(NVARCHAR(80), @cand_cnt),
        CONVERT(NVARCHAR(80), @pod_new),
        CASE WHEN @pod_new = @cand_cnt THEN 1 ELSE 0 END);

DECLARE @led_new INT;
SELECT @led_new = COUNT(*)
  FROM dbo.tbl_stock_ledger AS l
 WHERE l.purchase_order_id IN (SELECT po_id FROM @pos)
   AND l.ledger_type = 'PURCHASE_IN'
   AND l.ref_type = 'PURCHASE'
   AND l.remark LIKE N'预测补货 运行#%';
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·PURCHASE_IN 流水条数 = 候选数', CONVERT(NVARCHAR(80), @cand_cnt),
        CONVERT(NVARCHAR(80), @led_new),
        CASE WHEN @led_new = @cand_cnt THEN 1 ELSE 0 END);

DECLARE @sum_delta DECIMAL(12,3);
SELECT @sum_delta = ISNULL(SUM(i.qty_on_hand - o.qty), 0)
  FROM #orig AS o
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = o.ingredient_id;
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·结存增量 = 建议量合计', CONVERT(NVARCHAR(80), @sum_sugg),
        CONVERT(NVARCHAR(80), @sum_delta),
        CASE WHEN @sum_delta = @sum_sugg THEN 1 ELSE 0 END);

DECLARE @cost_bad INT;
SELECT @cost_bad = COUNT(*)
  FROM #orig AS o
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = o.ingredient_id
 WHERE i.moving_avg_cost <> o.cost;
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·移动加权成本不变（入库单价=原成本）', N'0', CONVERT(NVARCHAR(80), @cost_bad),
        CASE WHEN @cost_bad = 0 THEN 1 ELSE 0 END);

DECLARE @drift INT;
SELECT @drift = COUNT(*)
  FROM dbo.tbl_ingredient AS i
 WHERE i.qty_on_hand <> ISNULL((SELECT SUM(l.qty) FROM dbo.tbl_stock_ledger AS l
                                WHERE l.ingredient_id = i.ingredient_id), 0);
DECLARE @audit_rows INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记%');
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正例·A6 漂移 0 且未登记审计流水 0', N'0 / 0',
        CONVERT(NVARCHAR(80), @drift) + N' / ' + CONVERT(NVARCHAR(80), @audit_rows),
        CASE WHEN @drift = 0 AND @audit_rows = 0 THEN 1 ELSE 0 END);

/* ============ 四、反例：重复补货 ============ */
DECLARE @po_after_ok INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order),
        @led_after_ok INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger),
        @fb_after_ok INT = (SELECT COUNT(*) FROM dbo.replenish_feedback);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = @run;
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·重复补货 → 51566', N'51566', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51566 THEN 1 ELSE 0 END);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·重复补货零写入（单/流水/反馈）', N'0 / 0 / 0',
        CONVERT(NVARCHAR(80), (SELECT COUNT(*) FROM dbo.tbl_purchase_order) - @po_after_ok) + N' / '
        + CONVERT(NVARCHAR(80), (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) - @led_after_ok) + N' / '
        + CONVERT(NVARCHAR(80), (SELECT COUNT(*) FROM dbo.replenish_feedback) - @fb_after_ok),
        CASE WHEN (SELECT COUNT(*) FROM dbo.tbl_purchase_order) = @po_after_ok
              AND (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) = @led_after_ok
              AND (SELECT COUNT(*) FROM dbo.replenish_feedback) = @fb_after_ok THEN 1 ELSE 0 END);

/* ============ 五、清理正例数据，回到测试前状态 ============ */
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;

DELETE FROM dbo.replenish_feedback WHERE run_id = @run;
DELETE FROM dbo.tbl_stock_ledger WHERE purchase_order_id IN (SELECT po_id FROM @pos);
DELETE FROM dbo.tbl_purchase_order_detail WHERE purchase_order_id IN (SELECT po_id FROM @pos);
DELETE FROM dbo.tbl_purchase_order WHERE purchase_order_id IN (SELECT po_id FROM @pos);

DELETE FROM dbo.tbl_purchase_order_detail WHERE purchase_order_id = @hist_po;
DELETE FROM dbo.tbl_purchase_order WHERE purchase_order_id = @hist_po;

UPDATE i
   SET i.qty_on_hand = o.qty, i.moving_avg_cost = o.cost
  FROM dbo.tbl_ingredient AS i
  JOIN #orig AS o ON o.ingredient_id = i.ingredient_id;

EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;

DELETE FROM dbo.prediction_run WHERE run_id = @empty_run;

/* ============ 六、反例：无供应商历史（四季春茶）整单回滚 ============ */
/* 95% 服务水平下四季春茶已不需要补货（suggested_qty = 0），为覆盖「候选里出现
   没有供应商历史的原料」这一分支，测试内临时把它的建议量抬成 1，结束后恢复原值。 */
DECLARE @cand_cnt_real INT = @cand_cnt;
DECLARE @tea_orig DECIMAL(12,3) = (
    SELECT suggested_qty FROM dbo.prediction_replenish WHERE run_id = @run AND ingredient_id = 3);
UPDATE dbo.prediction_replenish SET suggested_qty = 1
 WHERE run_id = @run AND ingredient_id = 3 AND suggested_qty = 0;
SET @cand_cnt = @cand_cnt + @@ROWCOUNT;
DECLARE @po_b INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order),
        @led_b INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger),
        @fb_b INT = (SELECT COUNT(*) FROM dbo.replenish_feedback);

SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = @run;
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·无供应商历史 → 51568', N'51568', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51568 THEN 1 ELSE 0 END);

DECLARE @fb_fail_cnt INT = (SELECT COUNT(*) FROM dbo.replenish_feedback
                             WHERE run_id = @run AND status = 'FAILED');
DECLARE @fb_reason_ok INT;
SELECT @fb_reason_ok = COUNT(*)
  FROM dbo.replenish_feedback AS f
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = f.ingredient_id
 WHERE f.run_id = @run AND f.status = 'FAILED'
   AND (f.reason LIKE N'%没有可用的供应商历史%'
        OR f.reason LIKE N'%整单回滚，未执行%');

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·失败反馈已落库（条数=候选数且原因齐全）', CONVERT(NVARCHAR(80), @cand_cnt) + N' / ' + CONVERT(NVARCHAR(80), @cand_cnt),
        CONVERT(NVARCHAR(80), @fb_fail_cnt) + N' / ' + CONVERT(NVARCHAR(80), @fb_reason_ok),
        CASE WHEN @fb_fail_cnt = @cand_cnt AND @fb_reason_ok = @cand_cnt THEN 1 ELSE 0 END);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·失败后单据/流水/结存零增量', N'0 / 0 / 0',
        CONVERT(NVARCHAR(80), (SELECT COUNT(*) FROM dbo.tbl_purchase_order) - @po_b) + N' / '
        + CONVERT(NVARCHAR(80), (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) - @led_b) + N' / '
        + CONVERT(NVARCHAR(80), (SELECT COUNT(*) FROM dbo.replenish_feedback) - @fb_b - @cand_cnt),
        CASE WHEN (SELECT COUNT(*) FROM dbo.tbl_purchase_order) = @po_b
              AND (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) = @led_b
              AND (SELECT COUNT(*) FROM dbo.replenish_feedback) = @fb_b + @cand_cnt THEN 1 ELSE 0 END);

/* 恢复四季春茶的建议量（测试脏数据不留痕） */
UPDATE dbo.prediction_replenish SET suggested_qty = @tea_orig
 WHERE run_id = @run AND ingredient_id = 3;
SET @cand_cnt = @cand_cnt_real;

/* 清掉失败反馈 */
DELETE FROM dbo.replenish_feedback WHERE run_id = @run;

/* ============ 七、无可用预测（目标日无运行）与无候选 ============ */
SET @code = 0;
BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @target_date = '1999-01-01';
END TRY
BEGIN CATCH
    SET @code = ERROR_NUMBER();
END CATCH
INSERT INTO @r (item, expected, actual, ok)
VALUES (N'反例·指定日期无可用预测 → 51564', N'51564', CONVERT(NVARCHAR(80), @code),
        CASE WHEN @code = 51564 THEN 1 ELSE 0 END);

DECLARE @res_nocand NVARCHAR(200) = NULL;
BEGIN TRY
    BEGIN TRANSACTION;
    UPDATE dbo.prediction_replenish SET suggested_qty = 0
     WHERE run_id = @run AND suggested_qty > 0;
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = @run, @result = @res_nocand OUTPUT;
    ROLLBACK TRANSACTION;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @res_nocand = LEFT(N'ERR:' + ERROR_MESSAGE(), 200);
END CATCH

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'正常·建议量全为 0 时提前返回（事务内构造并回滚）', N'含「没有需要补货的原料」',
        ISNULL(@res_nocand, N'NULL'),
        CASE WHEN @res_nocand LIKE N'%没有需要补货的原料%' THEN 1 ELSE 0 END);

/* ============ 八、权限 ============ */
DECLARE @perm_mgr INT = 0, @perm_cash INT = 0, @perm_sel_mgr INT = 0, @perm_sel_cash INT = 0;
BEGIN TRY
    EXECUTE AS USER = N'usr_test_manager';
    SELECT @perm_mgr = HAS_PERMS_BY_NAME(N'usp_replenish_from_prediction', N'OBJECT', N'EXECUTE'),
           @perm_sel_mgr = HAS_PERMS_BY_NAME(N'prediction_replenish', N'OBJECT', N'SELECT');
    REVERT;
    EXECUTE AS USER = N'usr_test_cashier';
    SELECT @perm_cash = HAS_PERMS_BY_NAME(N'usp_replenish_from_prediction', N'OBJECT', N'EXECUTE'),
           @perm_sel_cash = HAS_PERMS_BY_NAME(N'prediction_replenish', N'OBJECT', N'SELECT');
    REVERT;
END TRY
BEGIN CATCH
    WHILE USER_NAME() LIKE N'usr_test[_]%' REVERT;
    THROW;
END CATCH

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'权限·店长可执行/可查、收银不可', N'1 / 1 / 0 / 0',
        CONVERT(NVARCHAR(80), ISNULL(@perm_mgr, -1)) + N' / ' + CONVERT(NVARCHAR(80), ISNULL(@perm_sel_mgr, -1))
        + N' / ' + CONVERT(NVARCHAR(80), ISNULL(@perm_cash, -1)) + N' / ' + CONVERT(NVARCHAR(80), ISNULL(@perm_sel_cash, -1)),
        CASE WHEN @perm_mgr = 1 AND @perm_sel_mgr = 1
              AND @perm_cash = 0 AND @perm_sel_cash = 0 THEN 1 ELSE 0 END);

/* ============ 九、终局复核：回到测试前 ============ */
DELETE FROM dbo.replenish_feedback WHERE run_id = @run;

DECLARE @drift_end INT;
SELECT @drift_end = COUNT(*)
  FROM dbo.tbl_ingredient AS i
 WHERE i.qty_on_hand <> ISNULL((SELECT SUM(l.qty) FROM dbo.tbl_stock_ledger AS l
                                WHERE l.ingredient_id = i.ingredient_id), 0);

INSERT INTO @r (item, expected, actual, ok)
VALUES (N'复原·各表行数与结存回到测试前',
        CAST(@po_before AS NVARCHAR(10)) + N' / ' + CAST(@pod_before AS NVARCHAR(10)) + N' / '
        + CAST(@led_before AS NVARCHAR(10)) + N' / ' + CAST(@fb_before AS NVARCHAR(10)) + N' / 0',
        CAST((SELECT COUNT(*) FROM dbo.tbl_purchase_order) AS NVARCHAR(10)) + N' / '
        + CAST((SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail) AS NVARCHAR(10)) + N' / '
        + CAST((SELECT COUNT(*) FROM dbo.tbl_stock_ledger) AS NVARCHAR(10)) + N' / '
        + CAST((SELECT COUNT(*) FROM dbo.replenish_feedback) AS NVARCHAR(10)) + N' / '
        + CAST(@drift_end AS NVARCHAR(10)),
        CASE WHEN (SELECT COUNT(*) FROM dbo.tbl_purchase_order) = @po_before
              AND (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail) = @pod_before
              AND (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) = @led_before
              AND (SELECT COUNT(*) FROM dbo.replenish_feedback) = @fb_before
              AND @drift_end = 0 THEN 1 ELSE 0 END);

/* ============ 汇总 ============ */
SELECT seq, item AS [用例], expected AS [预期], actual AS [实际],
       CASE ok WHEN 1 THEN N'PASS' ELSE N'FAIL' END AS [结果]
  FROM @r
 ORDER BY seq;

DECLARE @pass INT, @fail INT, @total INT;
SELECT @pass = SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END),
       @fail = SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END)
  FROM @r;
SET @total = @pass + @fail;

PRINT N'============================================================';
PRINT N'【预测补货测试总览】用例数: ' + CAST(@total AS NVARCHAR(10))
    + N' | 通过: ' + CAST(@pass AS NVARCHAR(10))
    + N' | 失败: ' + CAST(@fail AS NVARCHAR(10));
PRINT N'============================================================';

IF @total <> 27
BEGIN
    SET @m = N'【预测补货测试】用例数应为 27，实际 ' + CAST(@total AS NVARCHAR(10)) + N' 条 —— 有用例没跑，按失败处理。';
    RAISERROR(@m, 16, 1);
END
ELSE IF @fail > 0
BEGIN
    SET @m = N'【预测补货测试】有 ' + CAST(@fail AS NVARCHAR(10)) + N' 条用例失败。';
    RAISERROR(@m, 16, 1);
END
ELSE
    PRINT N'【预测补货测试结论】27 条用例全部通过。';
GO
