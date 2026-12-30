/* ============================================================
 * 脚本：restock_transaction.sql
 * 用途：第 12 周「业务事务」—— 补货方向。课程作业指定的文件名。
 *       第 17 周起改为「预测驱动补货」：不再手工编数量，而是把
 *       第 16 周产出的预测补货建议整批入库，用真事务演示提交/回滚。
 * 入口：dbo.usp_replenish_from_prediction（预测运行 #最新有效）
 * 结构：
 *   第一部分  预测补货 · 提交路径（补齐供应商历史 → 整单入库 → 清理）
 *   第二部分  预测补货 · 回滚路径（缺供应商历史 → 51568 → 整单回滚 → 失败反馈）
 * 说明：两部分各自清理复原，可以整份跑，也可以只跑其中一段。
 *       需要先跑过 weeks/week16/train_predict.py（库里有可用的预测运行）。
 * 阶段：第三阶段 · 第 12 周（业务事务） / 第 17 周（预测接入）
 * 幂等：是 —— 末尾自清理（删本次反馈/采购单/流水、按 #orig 还原结存与成本）
 * ============================================================ */
SET NOCOUNT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
USE milktea_shop;
GO

/* ============================================================
 * 第一部分：预测补货 · 提交路径
 * ============================================================ */
PRINT N'【TXP-COMMIT】预测驱动补货（正常提交路径）';

DECLARE @run INT = dbo.fn_latest_valid_prediction(NULL);
IF @run IS NULL
    THROW 51651, N'【TXP】库里没有可用的预测运行，请先运行 weeks/week16/train_predict.py。', 1;

DECLARE @cand TABLE (ingredient_id INT PRIMARY KEY, suggested_qty DECIMAL(12,3), qty_before DECIMAL(12,3), cost_before DECIMAL(12,4));
INSERT INTO @cand (ingredient_id, suggested_qty, qty_before, cost_before)
SELECT r.ingredient_id, r.suggested_qty, i.qty_on_hand, i.moving_avg_cost
  FROM dbo.prediction_replenish AS r
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = r.ingredient_id
 WHERE r.run_id = @run AND r.suggested_qty > 0;

DECLARE @cand_cnt INT = (SELECT COUNT(*) FROM @cand);
DECLARE @sum_sugg DECIMAL(12,3) = (SELECT ISNULL(SUM(suggested_qty), 0) FROM @cand);
IF @cand_cnt = 0
    THROW 51652, N'【TXP】最新有效预测没有建议补货的原料（建议量全为 0），无法演示。', 1;

DECLARE @po_before INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order);
DECLARE @pod_before INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail);
DECLARE @ledger_before INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger);
DECLARE @fb_before INT = (SELECT COUNT(*) FROM dbo.replenish_feedback);

/* 演示前提：四季春茶等原料在种子里没有供应商历史。
   这里临时补一张「历史采购单」（供应商 1）让整单能成功入库，演示后删掉。 */
INSERT INTO dbo.tbl_purchase_order
    (purchase_no, supplier_id, order_date, arrival_date, order_status, ordered_by, received_by)
VALUES (N'TXP-HIST-PO', 1, CAST(SYSDATETIME() AS DATE), CAST(SYSDATETIME() AS DATE), 'ACCEPTED', 1, 1);
DECLARE @hist_po INT = SCOPE_IDENTITY();
INSERT INTO dbo.tbl_purchase_order_detail
    (purchase_order_id, ingredient_id, qty_ordered, qty_received, unit_price)
SELECT @hist_po, ingredient_id, 1.000, 1.000, cost_before FROM @cand;

DECLARE @po_with_hist INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order);
DECLARE @result NVARCHAR(200) = NULL;

BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction
        @operator_id = 1, @run_id = @run, @result = @result OUTPUT;
END TRY
BEGIN CATCH
    DECLARE @err_msg NVARCHAR(400) = ERROR_MESSAGE();
    DELETE FROM dbo.tbl_purchase_order_detail WHERE purchase_order_id = @hist_po;
    DELETE FROM dbo.tbl_purchase_order WHERE purchase_order_id = @hist_po;
    THROW;
END CATCH;

DECLARE @new_po INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order) - @po_with_hist;
DECLARE @fb_new INT = (SELECT COUNT(*) FROM dbo.replenish_feedback WHERE run_id = @run AND status = 'SUCCESS');
DECLARE @ledger_new INT;
SELECT @ledger_new = COUNT(*)
  FROM dbo.tbl_stock_ledger AS l
 WHERE l.ledger_type = 'PURCHASE_IN' AND l.ref_type = 'PURCHASE'
   AND l.remark LIKE N'预测补货 运行#%'
   AND l.purchase_order_id IN (SELECT purchase_order_id FROM dbo.replenish_feedback WHERE run_id = @run AND status = 'SUCCESS');
DECLARE @sum_delta DECIMAL(12,3);
SELECT @sum_delta = ISNULL(SUM(i.qty_on_hand - c.qty_before), 0)
  FROM @cand AS c JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = c.ingredient_id;
DECLARE @cost_bad INT;
SELECT @cost_bad = COUNT(*) FROM @cand AS c JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = c.ingredient_id
 WHERE i.moving_avg_cost <> c.cost_before;
DECLARE @drift INT = (SELECT COUNT(*) FROM dbo.tbl_ingredient i
                       WHERE i.qty_on_hand <> ISNULL((SELECT SUM(qty) FROM dbo.tbl_stock_ledger
                                                       WHERE ingredient_id = i.ingredient_id), 0));
DECLARE @audit_rows INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记%');

IF @new_po <> 1 OR @fb_new <> @cand_cnt OR @ledger_new <> @cand_cnt
   OR @sum_delta <> @sum_sugg OR @cost_bad <> 0 OR @drift <> 0 OR @audit_rows <> 0
    THROW 51653, N'【TXP】提交后校验失败：采购单/反馈/流水/结存/成本/A6 有任一项不符。', 1;

DECLARE @detail_new INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail
                              WHERE purchase_order_id IN (SELECT purchase_order_id FROM dbo.replenish_feedback
                                                           WHERE run_id = @run AND status = 'SUCCESS'));
PRINT N'  ✅ ' + ISNULL(@result, N'(无结果文案)');
PRINT N'  ✅ 生成采购单 ' + CONVERT(NVARCHAR(10), @new_po) + N' 张 / 明细 ' + CONVERT(NVARCHAR(10), @detail_new)
    + N' 行 / 反馈 ' + CONVERT(NVARCHAR(10), @fb_new) + N' 条 / 流水 ' + CONVERT(NVARCHAR(10), @ledger_new) + N' 条';
PRINT N'  ✅ 结存合计 +' + CONVERT(NVARCHAR(20), @sum_delta) + N'（= 建议量合计 ' + CONVERT(NVARCHAR(20), @sum_sugg)
    + N'）；成本未变（' + CONVERT(NVARCHAR(10), @cost_bad) + N' 行异常）；A6 漂移 ' + CONVERT(NVARCHAR(10), @drift)
    + N' 行；未登记审计流水 ' + CONVERT(NVARCHAR(10), @audit_rows) + N' 条';

/* ---------- 自清理：删反馈 → 删流水 → 删明细/采购单 → 还原结存与成本 ---------- */
DECLARE @pos TABLE (purchase_order_id INT PRIMARY KEY);
INSERT INTO @pos (purchase_order_id)
SELECT DISTINCT purchase_order_id FROM dbo.replenish_feedback
 WHERE run_id = @run AND status = 'SUCCESS' AND purchase_order_id IS NOT NULL;

DELETE FROM dbo.replenish_feedback WHERE run_id = @run;
DELETE FROM dbo.tbl_stock_ledger WHERE purchase_order_id IN (SELECT purchase_order_id FROM @pos);
DELETE FROM dbo.tbl_purchase_order_detail WHERE purchase_order_id IN (SELECT purchase_order_id FROM @pos);
DELETE FROM dbo.tbl_purchase_order WHERE purchase_order_id IN (SELECT purchase_order_id FROM @pos);
DELETE FROM dbo.tbl_purchase_order_detail WHERE purchase_order_id = @hist_po;
DELETE FROM dbo.tbl_purchase_order WHERE purchase_order_id = @hist_po;

UPDATE i
   SET i.qty_on_hand = c.qty_before, i.moving_avg_cost = c.cost_before
  FROM dbo.tbl_ingredient AS i
  JOIN @cand AS c ON c.ingredient_id = i.ingredient_id;

DECLARE @drift2 INT = (SELECT COUNT(*) FROM dbo.tbl_ingredient i
                        WHERE i.qty_on_hand <> ISNULL((SELECT SUM(qty) FROM dbo.tbl_stock_ledger
                                                        WHERE ingredient_id = i.ingredient_id), 0));
IF (SELECT COUNT(*) FROM dbo.tbl_purchase_order) <> @po_before
   OR (SELECT COUNT(*) FROM dbo.tbl_purchase_order_detail) <> @pod_before
   OR (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) <> @ledger_before
   OR (SELECT COUNT(*) FROM dbo.replenish_feedback) <> @fb_before
   OR @drift2 <> 0
    THROW 51654, N'【TXP】清理后库未复原：采购单/明细/流水/反馈行数或结存漂移未回到演示前。', 1;

DECLARE @po_final INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order);
DECLARE @ledger_final INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger);
PRINT N'【TXP-COMMIT 结论】✅ PASS —— 预测建议整批入库提交成功；清理后采购单 '
    + CONVERT(NVARCHAR(10), @po_final) + N' 张、流水 '
    + CONVERT(NVARCHAR(10), @ledger_final) + N' 条、结存漂移 '
    + CONVERT(NVARCHAR(10), @drift2) + N' 行。';
GO

/* ============================================================
 * 第二部分：预测补货 · 回滚路径
 *   四季春茶没有供应商历史 → 过程抛 51568 → 整单回滚、零半边账，
 *   只在事务外留下 FAILED 反馈（这是第 17 周新增的「失败留痕」）。
 * ============================================================ */
PRINT N'【TXP-ROLLBACK】预测驱动补货（失败整单回滚）';

DECLARE @run2 INT = dbo.fn_latest_valid_prediction(NULL);
IF @run2 IS NULL
    THROW 51655, N'【TXP】库里没有可用的预测运行，请先运行 weeks/week16/train_predict.py。', 1;

/* 第 17 周服务水平口径下，候选只有 3 种（纯净水 / 啵啵脆 / 布丁粉），且都有供应商历史；
   为演示「缺供应商历史 → 整单回滚」，临时把无采购历史的四季春茶提为候选，清理时还原。 */
DECLARE @tea_qty_before DECIMAL(12,3) = (SELECT suggested_qty FROM dbo.prediction_replenish
                                          WHERE run_id = @run2 AND ingredient_id = 3);
IF @tea_qty_before IS NULL
    THROW 51655, N'【TXP】预测补货行里没有四季春茶（ingredient_id = 3），无法演示回滚路径。', 1;
IF @tea_qty_before <= 0
    UPDATE dbo.prediction_replenish SET suggested_qty = 1 WHERE run_id = @run2 AND ingredient_id = 3;

DECLARE @cand2 TABLE (ingredient_id INT PRIMARY KEY, suggested_qty DECIMAL(12,3), qty_before DECIMAL(12,3), cost_before DECIMAL(12,4));
INSERT INTO @cand2 (ingredient_id, suggested_qty, qty_before, cost_before)
SELECT r.ingredient_id, r.suggested_qty, i.qty_on_hand, i.moving_avg_cost
  FROM dbo.prediction_replenish AS r
  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = r.ingredient_id
 WHERE r.run_id = @run2 AND r.suggested_qty > 0;

IF NOT EXISTS (SELECT 1 FROM @cand2) OR NOT EXISTS (
    SELECT 1 FROM @cand2 AS c
     WHERE NOT EXISTS (
        SELECT 1 FROM dbo.tbl_purchase_order_detail AS d
        JOIN dbo.tbl_purchase_order AS o ON o.purchase_order_id = d.purchase_order_id
        JOIN dbo.tbl_supplier AS s ON s.supplier_id = o.supplier_id
        WHERE d.ingredient_id = c.ingredient_id
          AND o.order_status <> 'CANCELLED' AND s.is_active = 1))
    THROW 51655, N'【TXP】当前没有「缺供应商历史」的候选原料，无法演示回滚路径（第一季度种子数据应当有一条）。', 1;

DECLARE @po_b2 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order);
DECLARE @led_b2 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger);
DECLARE @fb_b2 INT = (SELECT COUNT(*) FROM dbo.replenish_feedback);
DECLARE @err_code INT = 0;

BEGIN TRY
    EXEC dbo.usp_replenish_from_prediction @operator_id = 1, @run_id = @run2;
END TRY
BEGIN CATCH
    SET @err_code = ERROR_NUMBER();
END CATCH;

DECLARE @fb_fail INT = (SELECT COUNT(*) FROM dbo.replenish_feedback WHERE run_id = @run2 AND status = 'FAILED');
DECLARE @qty_changed INT;
SELECT @qty_changed = COUNT(*) FROM @cand2 AS c JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = c.ingredient_id
 WHERE i.qty_on_hand <> c.qty_before;
DECLARE @drift3 INT = (SELECT COUNT(*) FROM dbo.tbl_ingredient i
                        WHERE i.qty_on_hand <> ISNULL((SELECT SUM(qty) FROM dbo.tbl_stock_ledger
                                                        WHERE ingredient_id = i.ingredient_id), 0));

IF @err_code <> 51568
    THROW 51656, N'【TXP】没有捕获到预期的 51568（缺供应商历史整单回滚）。', 1;
IF (SELECT COUNT(*) FROM dbo.tbl_purchase_order) <> @po_b2
   OR (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) <> @led_b2
   OR @fb_fail <> (SELECT COUNT(*) FROM @cand2)
   OR @qty_changed <> 0 OR @drift3 <> 0
    THROW 51657, N'【TXP】回滚不完整：采购单/流水/结存被改动，或失败反馈条数不符。', 1;

PRINT N'  ✅ 捕获 ' + CONVERT(NVARCHAR(10), @err_code) + N'（缺供应商历史）；回滚后采购单 '
    + CONVERT(NVARCHAR(10), @po_b2) + N' 张、流水 ' + CONVERT(NVARCHAR(10), @led_b2)
    + N' 条、结存改动 0 行；事务外落下 FAILED 反馈 ' + CONVERT(NVARCHAR(10), @fb_fail) + N' 条（= 候选数）。';

/* ---------- 清理：删掉本次 FAILED 反馈（失败留痕是给人审计的，演示完收走） ---------- */
DELETE FROM dbo.replenish_feedback WHERE run_id = @run2;
UPDATE dbo.prediction_replenish SET suggested_qty = @tea_qty_before
 WHERE run_id = @run2 AND ingredient_id = 3 AND @tea_qty_before <= 0;

IF (SELECT COUNT(*) FROM dbo.tbl_purchase_order) <> @po_b2
   OR (SELECT COUNT(*) FROM dbo.tbl_stock_ledger) <> @led_b2
   OR (SELECT COUNT(*) FROM dbo.replenish_feedback) <> @fb_b2
    THROW 51658, N'【TXP】清理后库未复原：行数未回到演示前。', 1;

DECLARE @po_final2 INT = (SELECT COUNT(*) FROM dbo.tbl_purchase_order);
DECLARE @ledger_final2 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger);
PRINT N'【TXP-ROLLBACK 结论】✅ PASS —— 缺供应商历史触发整单回滚、零半边账；失败反馈已清理，'
    + N'采购单 ' + CONVERT(NVARCHAR(10), @po_final2) + N' 张、流水 '
    + CONVERT(NVARCHAR(10), @ledger_final2) + N' 条。';
GO
