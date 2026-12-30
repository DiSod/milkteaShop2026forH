/* ============================================================
 * 第 16-17 周 · 服务水平驱动的安全库存权衡（只读）
 * ------------------------------------------------------------
 * 用途：用测试期 90 天的「模型低估缺口」经验分位，给出
 *       服务水平 α ↔ 安全库存（总量 / 金额）↔ 实测覆盖率
 *       的权衡表，并与旧方案「近 7 天日均耗用量」对照。
 *
 * 口径：
 *   缺口_i(d) = max(0, Σ_p 单耗[p,i] × (实际销量_p(d) − 预测销量_p(d)))
 *   安全库存_i(α) = 缺口_i 在 90 天序列上的 α 分位（PERCENTILE_CONT 线性插值）
 *   实测覆盖率(α) = 测试日中「实际耗用 ≤ 取整预测耗用 + 安全库存(α)」的占比
 *
 * 运行（项目根目录）：
 *   sqlcmd -S '.\SQLEXPRESS' -E -C -b -f 65001 -d milktea_shop -i project/sql/13-prediction/05-service-level.sql
 * 只读：只建 # 临时表，不写任何基表。
 * ============================================================ */
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

DECLARE @run_id INT = (SELECT MAX(run_id) FROM dbo.prediction_run WHERE status = 'SUCCESS');
IF @run_id IS NULL
BEGIN
    THROW 51005, N'没有 SUCCESS 预测运行，请先执行 weeks/week16/train_predict.py', 1;
END;

DECLARE @pass_count INT = 0, @fail_count INT = 0, @total_tests INT = 5;
PRINT N'============================================================';
PRINT N'【服务水平驱动的安全库存】只读复核';
PRINT CONCAT(N'复核对象：run_id = ', @run_id, N'（最新 SUCCESS 运行）');
PRINT N'============================================================';

/* ---------- 1. 准备中间数据（全部为临时表） ---------- */
IF OBJECT_ID('tempdb..#ru') IS NOT NULL DROP TABLE #ru;
IF OBJECT_ID('tempdb..#days') IS NOT NULL DROP TABLE #days;
IF OBJECT_ID('tempdb..#ing') IS NOT NULL DROP TABLE #ing;
IF OBJECT_ID('tempdb..#daily') IS NOT NULL DROP TABLE #daily;
IF OBJECT_ID('tempdb..#grid') IS NOT NULL DROP TABLE #grid;
IF OBJECT_ID('tempdb..#qsafe') IS NOT NULL DROP TABLE #qsafe;
IF OBJECT_ID('tempdb..#cov') IS NOT NULL DROP TABLE #cov;
IF OBJECT_ID('tempdb..#old') IS NOT NULL DROP TABLE #old;

SELECT r.product_id, r.ingredient_id, SUM(r.qty) AS qty_per_cup
INTO #ru
FROM dbo.tbl_recipe AS r
WHERE r.cup_spec_id = (SELECT spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'CUP' AND spec_code = 'M')
  AND (r.sugar_spec_id IS NULL
       OR r.sugar_spec_id = (SELECT spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'SUGAR' AND spec_code = 'S50'))
GROUP BY r.product_id, r.ingredient_id;

SELECT DISTINCT predict_date INTO #days
FROM dbo.prediction_result WHERE run_id = @run_id AND result_scope = 'TEST';

SELECT DISTINCT ingredient_id INTO #ing FROM #ru;

SELECT ru.ingredient_id, pr.predict_date,
       CAST(SUM(CAST(ru.qty_per_cup AS FLOAT) * CAST(pr.actual_qty AS FLOAT)) AS FLOAT) AS actual_usage,
       CAST(SUM(CAST(ru.qty_per_cup AS FLOAT) * CAST(pr.predicted_qty_ceil AS FLOAT)) AS FLOAT) AS plan_usage,
       CAST(SUM(CAST(ru.qty_per_cup AS FLOAT) * (CAST(pr.actual_qty AS FLOAT) - CAST(pr.predicted_qty AS FLOAT))) AS FLOAT) AS delta
INTO #daily
FROM dbo.prediction_result AS pr
JOIN #ru AS ru ON ru.product_id = pr.product_id
WHERE pr.run_id = @run_id AND pr.result_scope = 'TEST'
GROUP BY ru.ingredient_id, pr.predict_date;

SELECT i.ingredient_id, d.predict_date,
       ISNULL(x.actual_usage, 0) AS actual_usage,
       ISNULL(x.plan_usage, 0) AS plan_usage,
       CASE WHEN x.delta > 0 THEN x.delta ELSE 0 END AS shortfall
INTO #grid
FROM #ing AS i
CROSS JOIN #days AS d
LEFT JOIN #daily AS x
       ON x.ingredient_id = i.ingredient_id AND x.predict_date = d.predict_date;

CREATE TABLE #qsafe (ingredient_id INT, level DECIMAL(5,3), safety FLOAT);

INSERT INTO #qsafe (ingredient_id, level, safety)
SELECT DISTINCT ingredient_id, CAST(0.80 AS DECIMAL(5,3)),
       PERCENTILE_CONT(0.80) WITHIN GROUP (ORDER BY shortfall) OVER (PARTITION BY ingredient_id)
FROM #grid
UNION ALL
SELECT DISTINCT ingredient_id, CAST(0.90 AS DECIMAL(5,3)),
       PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY shortfall) OVER (PARTITION BY ingredient_id)
FROM #grid
UNION ALL
SELECT DISTINCT ingredient_id, CAST(0.95 AS DECIMAL(5,3)),
       PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY shortfall) OVER (PARTITION BY ingredient_id)
FROM #grid
UNION ALL
SELECT DISTINCT ingredient_id, CAST(0.975 AS DECIMAL(5,3)),
       PERCENTILE_CONT(0.975) WITHIN GROUP (ORDER BY shortfall) OVER (PARTITION BY ingredient_id)
FROM #grid
UNION ALL
SELECT DISTINCT ingredient_id, CAST(0.99 AS DECIMAL(5,3)),
       PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY shortfall) OVER (PARTITION BY ingredient_id)
FROM #grid;

/* ---------- 2. 服务水平权衡表 ---------- */
CREATE TABLE #cov (
    level DECIMAL(5,3) PRIMARY KEY,
    safety_total FLOAT NULL,
    safety_value FLOAT NULL,
    ing_pos INT NULL,
    coverage FLOAT NULL
);

INSERT INTO #cov (level, safety_total, safety_value, ing_pos)
SELECT q.level,
       SUM(CASE WHEN q.safety > 0 THEN q.safety ELSE 0 END),
       SUM(CASE WHEN q.safety > 0 THEN q.safety * ISNULL(i.moving_avg_cost, 0) ELSE 0 END),
       SUM(CASE WHEN q.safety > 0 THEN 1 ELSE 0 END)
FROM #qsafe AS q
JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = q.ingredient_id
GROUP BY q.level;

UPDATE c
SET coverage = x.cov
FROM #cov AS c
JOIN (
    SELECT q.level,
           AVG(CASE WHEN g.actual_usage <= g.plan_usage + q.safety THEN 1.0 ELSE 0.0 END) AS cov
    FROM #qsafe AS q
    JOIN #grid AS g ON g.ingredient_id = q.ingredient_id
    GROUP BY q.level
) AS x ON x.level = c.level;

PRINT N'--- 服务水平权衡表（新方案：测试期 90 天模型缺口分位）---';
SELECT level AS [服务水平 α],
       CAST(ROUND(safety_total, 1) AS DECIMAL(18,1)) AS [安全库存合计(原料单位)],
       CAST(ROUND(safety_value, 2) AS DECIMAL(18,2)) AS [安全库存金额],
       ing_pos AS [正安全库存原料数],
       CAST(ROUND(coverage * 100, 1) AS DECIMAL(5,1)) AS [实测覆盖率%]
FROM #cov
ORDER BY level;

/* ---------- 3. 与旧方案（近 7 天日均耗用）对照 ---------- */
DECLARE @last_date DATE = (SELECT MAX(business_date) FROM milktea_shop_history.dbo.tbl_feature_dataset);

SELECT ingredient_id, CAST(ROUND(CAST(SUM(-qty) AS FLOAT) / 7.0, 3) AS FLOAT) AS safety
INTO #old
FROM milktea_shop_history.dbo.tbl_stock_ledger
WHERE ledger_type = 'SALES_USE'
  AND ledger_time >= DATEADD(DAY, -6, @last_date)
  AND ledger_time < DATEADD(DAY, 1, @last_date)
GROUP BY ingredient_id;

DECLARE @old_total FLOAT, @old_value FLOAT, @old_pos INT, @old_cov FLOAT;
SELECT @old_total = ISNULL(SUM(ISNULL(o.safety, 0)), 0),
       @old_value = ISNULL(SUM(ISNULL(o.safety, 0) * ISNULL(i.moving_avg_cost, 0)), 0),
       @old_pos = SUM(CASE WHEN ISNULL(o.safety, 0) > 0 THEN 1 ELSE 0 END)
FROM #ing AS ing
LEFT JOIN #old AS o ON o.ingredient_id = ing.ingredient_id
LEFT JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = ing.ingredient_id;

SELECT @old_cov = AVG(CASE WHEN g.actual_usage <= g.plan_usage + ISNULL(o.safety, 0) THEN 1.0 ELSE 0.0 END)
FROM #grid AS g
LEFT JOIN #old AS o ON o.ingredient_id = g.ingredient_id;

PRINT N'--- 新旧方案对照（同一测试集 90 天）---';
SELECT N'旧方案 · 近 7 天日均' AS [方案],
       CAST(ROUND(@old_total, 1) AS DECIMAL(18,1)) AS [安全库存合计(原料单位)],
       CAST(ROUND(@old_value, 2) AS DECIMAL(18,2)) AS [安全库存金额],
       @old_pos AS [正安全库存原料数],
       CAST(ROUND(@old_cov * 100, 1) AS DECIMAL(5,1)) AS [实测覆盖率%]
UNION ALL
SELECT CONCAT(N'新方案 · α=', CAST(ROUND(c.level, 3) AS DECIMAL(5,3))),
       CAST(ROUND(c.safety_total, 1) AS DECIMAL(18,1)),
       CAST(ROUND(c.safety_value, 2) AS DECIMAL(18,2)),
       c.ing_pos,
       CAST(ROUND(c.coverage * 100, 1) AS DECIMAL(5,1))
FROM #cov AS c
ORDER BY 1;

/* ---------- 4. 自证断言 ---------- */
PRINT N'--- 自证断言 ---';

/* 断言 1：存储的 safety_stock = 95% 分位复算值 */
DECLARE @bad95 INT;
SELECT @bad95 = SUM(CASE WHEN ABS(p.safety_stock - ISNULL(ROUND(q.safety, 3), 0)) > 0.001 THEN 1 ELSE 0 END)
FROM dbo.prediction_replenish AS p
LEFT JOIN #qsafe AS q ON q.ingredient_id = p.ingredient_id AND q.level = 0.95
WHERE p.run_id = @run_id;

IF @bad95 = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】1/5 prediction_replenish.safety_stock 等于 95% 缺口分位复算值。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】1/5 有 ', @bad95, N' 行安全库存与 95% 分位复算不一致。');
    SET @fail_count = @fail_count + 1;
END;

/* 断言 2：安全库存随服务水平单调不减（按原料逐一比较） */
DECLARE @bad_mono INT;
;WITH piv AS (
    SELECT ingredient_id,
           MAX(CASE WHEN level = 0.80 THEN safety ELSE 0 END) AS s80,
           MAX(CASE WHEN level = 0.90 THEN safety ELSE 0 END) AS s90,
           MAX(CASE WHEN level = 0.95 THEN safety ELSE 0 END) AS s95,
           MAX(CASE WHEN level = 0.975 THEN safety ELSE 0 END) AS s975,
           MAX(CASE WHEN level = 0.99 THEN safety ELSE 0 END) AS s99
    FROM #qsafe GROUP BY ingredient_id
)
SELECT @bad_mono = SUM(CASE WHEN s80 > s90 + 1e-6 OR s90 > s95 + 1e-6 OR s95 > s975 + 1e-6
                           OR s975 > s99 + 1e-6 THEN 1 ELSE 0 END)
FROM piv;

IF @bad_mono = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】2/5 安全库存随 α 单调不减（0.80 ≤ 0.90 ≤ 0.95 ≤ 0.975 ≤ 0.99）。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】2/5 有 ', @bad_mono, N' 种原料的安全库存不单调。');
    SET @fail_count = @fail_count + 1;
END;

/* 断言 3：实测覆盖率随 α 单调不减 */
DECLARE @bad_cov_mono INT;
;WITH ord AS (
    SELECT level, coverage, LAG(coverage) OVER (ORDER BY level) AS prev FROM #cov
)
SELECT @bad_cov_mono = SUM(CASE WHEN prev IS NOT NULL AND coverage < prev - 1e-9 THEN 1 ELSE 0 END)
FROM ord;

IF @bad_cov_mono = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】3/5 实测覆盖率随 α 单调不减。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】3/5 实测覆盖率有 ', @bad_cov_mono, N' 处随 α 下降。');
    SET @fail_count = @fail_count + 1;
END;

/* 断言 4：95% 水平下实测覆盖率 ≥ 95% */
DECLARE @cov95 FLOAT = (SELECT coverage FROM #cov WHERE level = 0.95);

IF @cov95 IS NOT NULL AND @cov95 >= 0.95 - 1e-9
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】4/5 95% 服务水平下实测覆盖率 = ',
                 CAST(ROUND(@cov95 * 100, 1) AS DECIMAL(5,1)), N'% ≥ 95%。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】4/5 95% 服务水平下实测覆盖率 = ',
                 ISNULL(CAST(ROUND(@cov95 * 100, 1) AS VARCHAR(20)), N'NULL'), N'%，低于 95%。');
    SET @fail_count = @fail_count + 1;
END;

/* 断言 5：所有安全库存 ≥ 0，且参与计算的原料都有 95% 分位行 */
DECLARE @neg_safety INT, @missing95 INT;
SELECT @neg_safety = SUM(CASE WHEN safety < 0 THEN 1 ELSE 0 END)
FROM #qsafe;
SELECT @missing95 = COUNT(*)
FROM #ing AS ing
WHERE NOT EXISTS (SELECT 1 FROM #qsafe AS q WHERE q.ingredient_id = ing.ingredient_id AND q.level = 0.95);

IF @neg_safety = 0 AND @missing95 = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】5/5 安全库存全部 ≥ 0，每种配方原料都有 95% 分位结果。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】5/5 负安全库存 ', @neg_safety, N' 行，缺 95% 分位行的原料 ',
                 @missing95, N' 种。');
    SET @fail_count = @fail_count + 1;
END;

/* ---------- 5. 汇总评定 ---------- */
PRINT N'============================================================';
PRINT FORMATMESSAGE(N'【服务水平权衡总览】总用例数: %d | 通过数: %d | 失败数: %d',
                    @total_tests, @pass_count, @fail_count);
PRINT N'============================================================';

IF @fail_count > 0 OR @pass_count <> @total_tests
BEGIN
    PRINT N'【服务水平权衡失败】存在未通过断言，触发非零退出码。';
    THROW 51006, N'【服务水平权衡失败】安全库存分位或权衡表存在不一致。', 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'【服务水平权衡结论】', @total_tests,
                 N' 项断言全部通过：安全库存 = 测试期缺口经验分位；α 越高安全库存与覆盖率越高；默认 95% 服务水平覆盖率达标。');
END;
GO
