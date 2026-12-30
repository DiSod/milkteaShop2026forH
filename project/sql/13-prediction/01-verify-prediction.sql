/* ============================================================
 * 脚本：01-verify-prediction.sql
 * 用途：第 16 周 · 预测任务的独立复核（SQL 复算）
 *       拿 prediction_run / prediction_model / prediction_result / prediction_replenish
 *       的存库值，与历史库原始数据 + 模型系数重新算一遍，逐项对撞。
 * 依赖：
 *   - 主库 milktea_shop 的 4 张预测表（00-prediction-schema.sql 建）
 *   - 历史库 milktea_shop_history 的 tbl_feature_dataset 与 tbl_stock_ledger（同实例）
 *   - 先运行 weeks/week16/train_predict.py 产出至少一次 SUCCESS 运行
 * 何时跑：每次 train_predict.py 成功之后跑一次；作为第 16 周证据的一部分
 * 运行方式：
 *   sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -b -f 65001 -i 01-verify-prediction.sql
 * 判定：15 项断言全部 PASS → 退出码 0；任一 FAIL → THROW 51001 → -b 下非零退出码
 *
 * 容差说明（不是放水，是浮点与定长小数的边界）：
 *   - 系数存 DECIMAL(18,6)（Python 先 round(...,6)），由它复算的 predicted_qty_raw
 *     与库中（Python 全精度算完再 round 到 4 位）最大偏差实测 0.0000685（TEST）/
 *     0.000052（FORECAST），来自第 4 位小数的舍入边界 → 容差 0.0001。
 *   - 整体与分商品指标存 4 位小数 → MAE/RMSE 容差 0.001，WAPE 容差 0.0005。
 *   - 补货各列存 3 位小数 → 容差 0.001。
 *   - 其余（行数、区间、覆盖、外键关联、actual_qty、error_qty）为精确判定。
 * ============================================================ */
USE milktea_shop;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

PRINT N'============================================================';
PRINT N'【预测复算】SQL 复算第 16 周预测结果（只读，不改任何数据）';
PRINT N'============================================================';
GO

DECLARE @pass_count INT = 0;
DECLARE @fail_count INT = 0;
DECLARE @total_tests INT = 15;

DECLARE @run_id INT = (SELECT MAX(run_id) FROM dbo.prediction_run WHERE status = 'SUCCESS');

IF @run_id IS NULL OR DB_ID(N'milktea_shop_history') IS NULL
BEGIN
    THROW 51101, N'【预测复算】前提不满足：还没有 SUCCESS 的 prediction_run，或历史库 milktea_shop_history 不存在。请先跑 build_dataset.py 与 train_predict.py。', 1;
END;

PRINT CONCAT(N'复核对象：run_id = ', @run_id, N'（最新一次 SUCCESS 运行）');

/* ------------------------------------------------------------
 * 断言 1：运行区间与历史数据集一致（不是手填日期）
 * ------------------------------------------------------------ */
DECLARE @h_min DATE, @h_max DATE, @tr_max DATE, @te_min DATE, @te_max DATE;
SELECT @h_min = MIN(business_date), @h_max = MAX(business_date)
FROM milktea_shop_history.dbo.tbl_feature_dataset;
SELECT @tr_max = MAX(business_date)
FROM milktea_shop_history.dbo.tbl_feature_dataset WHERE split_flag = 'TRAIN';
SELECT @te_min = MIN(business_date), @te_max = MAX(business_date)
FROM milktea_shop_history.dbo.tbl_feature_dataset WHERE split_flag = 'TEST';

DECLARE @rs DATE, @re DATE, @ts DATE, @te DATE, @pd DATE;
SELECT @rs = train_start_date, @re = train_end_date, @ts = test_start_date,
       @te = test_end_date, @pd = predict_date
FROM dbo.prediction_run WHERE run_id = @run_id;

IF @rs = @h_min AND @re = @tr_max AND @ts = @te_min AND @te = @te_max
   AND @pd = DATEADD(DAY, 1, @te)
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】1/15 运行区间自洽：训练 ', @rs, N'~', @re,
                 N'，测试 ', @ts, N'~', @te, N'，预测日 ', @pd, N'。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】1/15 运行区间与数据集不一致：运行=', @rs, N'~', @re,
                 N' / ', @ts, N'~', @te, N'，预测日 ', @pd,
                 N'；数据集=', @h_min, N'~', @tr_max, N' / ', @te_min, N'~', @te_max);
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 2：模型行数 = 商品数，训练/测试行数与特征表可推导行数一致
 * ------------------------------------------------------------ */
DECLARE @n_model INT, @n_prod INT, @sum_train INT, @sum_test INT, @min_train INT, @min_test INT;
DECLARE @feat_train INT, @feat_test INT;
SELECT @n_model = COUNT(*), @sum_train = SUM(train_rows), @sum_test = SUM(test_rows),
       @min_train = MIN(train_rows), @min_test = MIN(test_rows)
FROM dbo.prediction_model WHERE run_id = @run_id;
SELECT @n_prod = COUNT(DISTINCT product_id) FROM milktea_shop_history.dbo.tbl_feature_dataset;
SELECT @feat_train = COUNT(*)
FROM milktea_shop_history.dbo.tbl_feature_dataset
WHERE split_flag = 'TRAIN' AND lag_1 IS NOT NULL AND lag_7 IS NOT NULL AND rolling_7_mean IS NOT NULL;
SELECT @feat_test = COUNT(*)
FROM milktea_shop_history.dbo.tbl_feature_dataset WHERE split_flag = 'TEST';

IF @n_model = @n_prod AND @min_train > 0 AND @min_test > 0
   AND @sum_train = @feat_train AND @sum_test = @feat_test
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】2/15 模型 ', @n_model, N' 行 = 商品数 ', @n_prod,
                 N'；训练行 ', @sum_train, N' = 特征表可训练行 ', @feat_train,
                 N'；测试行 ', @sum_test, N' = 特征表 TEST 行 ', @feat_test, N'。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】2/15 模型行数/训练测试行数不符：模型 ', @n_model, N' 行（商品 ', @n_prod,
                 N'），训练行 ', @sum_train, N'（应 ', @feat_train, N'），测试行 ', @sum_test,
                 N'（应 ', @feat_test, N'），最小训练/测试行 ', @min_train, N'/', @min_test, N'。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 3：结果覆盖完整（商品 × 日期网格无缺行），FORECAST 行数 = 商品数
 * ------------------------------------------------------------ */
DECLARE @n_test INT, @n_fc INT, @fc_bad_date INT, @n_test_prod INT, @n_test_dates INT;
DECLARE @min_d DATE, @max_d DATE, @min_per INT, @max_per INT;
SELECT @n_test = COUNT(*), @n_test_prod = COUNT(DISTINCT product_id),
       @n_test_dates = COUNT(DISTINCT predict_date),
       @min_d = MIN(predict_date), @max_d = MAX(predict_date)
FROM dbo.prediction_result WHERE run_id = @run_id AND result_scope = 'TEST';
SELECT @min_per = MIN(c), @max_per = MAX(c)
FROM (SELECT COUNT(*) AS c FROM dbo.prediction_result
      WHERE run_id = @run_id AND result_scope = 'TEST' GROUP BY product_id) t;
SELECT @n_fc = COUNT(*), @fc_bad_date = SUM(CASE WHEN predict_date <> @pd THEN 1 ELSE 0 END)
FROM dbo.prediction_result WHERE run_id = @run_id AND result_scope = 'FORECAST';

IF @n_test = @feat_test AND @n_test_prod = @n_prod
   AND @n_test_dates = DATEDIFF(DAY, @te_min, @te_max) + 1
   AND @min_per = @n_test_dates AND @max_per = @n_test_dates
   AND @min_d = @te_min AND @max_d = @te_max
   AND @n_fc = @n_prod AND @fc_bad_date = 0
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】3/15 测试集 ', @n_test, N' 行 = ', @n_prod, N' 商品 × ', @n_test_dates,
                 N' 天，无缺行；FORECAST ', @n_fc, N' 行，预测日均为 ', @pd, N'。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】3/15 结果覆盖不完整：TEST ', @n_test, N' 行（应 ', @feat_test,
                 N'），商品 ', @n_test_prod, N'（应 ', @n_prod, N'），日期 ', @n_test_dates,
                 N' 天（', @min_d, N'~', @max_d, N'），每商品行数 ', @min_per, N'~', @max_per,
                 N'；FORECAST ', @n_fc, N' 行（应 ', @n_prod, N'），预测日不在 ', @pd, N' 的行 ', @fc_bad_date, N'。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 4：整体指标可由逐行结果复算（MAE / RMSE / WAPE / 朴素基线 WAPE）
 * ------------------------------------------------------------ */
DECLARE @run_mae DECIMAL(12,4), @run_rmse DECIMAL(12,4), @run_wape DECIMAL(12,4), @run_bwape DECIMAL(12,4);
SELECT @run_mae = mae_test, @run_rmse = rmse_test, @run_wape = wape_test, @run_bwape = baseline_wape
FROM dbo.prediction_run WHERE run_id = @run_id;
DECLARE @calc_mae FLOAT, @calc_rmse FLOAT, @calc_wape FLOAT, @calc_bwape FLOAT;
;WITH t AS (
    SELECT r.error_qty, r.actual_qty, f.lag_1
    FROM dbo.prediction_result r
    JOIN milktea_shop_history.dbo.tbl_feature_dataset f
      ON f.product_id = r.product_id AND f.business_date = r.predict_date
    WHERE r.run_id = @run_id AND r.result_scope = 'TEST'
)
SELECT @calc_mae = AVG(CAST(ABS(t.error_qty) AS FLOAT)),
       @calc_rmse = SQRT(AVG(CAST(t.error_qty AS FLOAT) * CAST(t.error_qty AS FLOAT))),
       @calc_wape = SUM(CAST(ABS(t.error_qty) AS FLOAT)) / NULLIF(SUM(CAST(t.actual_qty AS FLOAT)), 0),
       @calc_bwape = SUM(CAST(ABS(t.lag_1 - t.actual_qty) AS FLOAT)) / NULLIF(SUM(CAST(t.actual_qty AS FLOAT)), 0)
FROM t;

IF ABS(@calc_mae - @run_mae) <= 0.001 AND ABS(@calc_rmse - @run_rmse) <= 0.001
   AND ABS(@calc_wape - @run_wape) <= 0.0005 AND ABS(@calc_bwape - @run_bwape) <= 0.0005
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】4/15 整体指标可复算：MAE ', @run_mae, N' / RMSE ', @run_rmse,
                 N' / WAPE ', @run_wape, N' / 基线 WAPE ', @run_bwape, N'。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】4/15 整体指标与复算不符：存 ', @run_mae, N'/', @run_rmse, N'/',
                 @run_wape, N'/', @run_bwape, N'；算 ', @calc_mae, N'/', @calc_rmse, N'/', @calc_wape, N'/', @calc_bwape);
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 5：分商品 MAE / WAPE 与模型行一致，且每商品测试行数 = 测试天数
 * ------------------------------------------------------------ */
DECLARE @bad_prod INT;
;WITH per AS (
    SELECT product_id,
           AVG(CAST(ABS(error_qty) AS FLOAT)) AS mae,
           SUM(CAST(ABS(error_qty) AS FLOAT)) / NULLIF(SUM(CAST(actual_qty AS FLOAT)), 0) AS wape
    FROM dbo.prediction_result
    WHERE run_id = @run_id AND result_scope = 'TEST'
    GROUP BY product_id
)
SELECT @bad_prod = SUM(CASE
        WHEN ABS(per.mae - CAST(m.mae_test AS FLOAT)) > 0.001 THEN 1
        WHEN m.wape_test IS NULL AND per.wape IS NOT NULL THEN 1
        WHEN m.wape_test IS NOT NULL AND (per.wape IS NULL OR ABS(per.wape - CAST(m.wape_test AS FLOAT)) > 0.0005) THEN 1
        WHEN m.test_rows <> @n_test_dates THEN 1
        ELSE 0 END)
FROM per JOIN dbo.prediction_model m ON m.product_id = per.product_id AND m.run_id = @run_id;

IF @bad_prod = 0
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】5/15 分商品指标一致：', @n_prod,
                 N' 个商品的 MAE / WAPE 与逐行复算相符，test_rows 均为 ', @n_test_dates, N'。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】5/15 有 ', @bad_prod, N' 个分商品指标/测试行数不一致。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 6：TEST 逐行原始预测值可由系数复算（容差 0.0001）
 * ------------------------------------------------------------ */
DECLARE @bad_raw INT, @max_diff DECIMAL(18,6);
;WITH m AS (SELECT * FROM dbo.prediction_model WHERE run_id = @run_id),
x AS (
    SELECT r.predicted_qty_raw,
           m.intercept + m.coef_lag_1 * f.lag_1 + m.coef_lag_7 * f.lag_7
             + m.coef_rolling_7_mean * f.rolling_7_mean
             + m.coef_is_weekend * CAST(f.is_weekend AS INT)
             + m.coef_is_holiday * CAST(f.is_holiday AS INT)
             + m.coef_weekday_no * f.weekday_no AS raw_calc
    FROM dbo.prediction_result r
    JOIN milktea_shop_history.dbo.tbl_feature_dataset f
      ON f.product_id = r.product_id AND f.business_date = r.predict_date
    JOIN m ON m.product_id = r.product_id
    WHERE r.run_id = @run_id AND r.result_scope = 'TEST'
)
SELECT @bad_raw = SUM(CASE WHEN ABS(x.predicted_qty_raw - x.raw_calc) > 0.0001 THEN 1 ELSE 0 END),
       @max_diff = MAX(ABS(x.predicted_qty_raw - x.raw_calc))
FROM x;

IF @bad_raw = 0 AND @max_diff IS NOT NULL
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】6/15 TEST ', @n_test, N' 行 predicted_qty_raw 可由系数复算（最大偏差 ',
                 CAST(@max_diff AS DECIMAL(12,6)), N' ≤ 0.0001）。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】6/15 有 ', @bad_raw, N' 行 raw 预测值与系数复算超出容差（最大偏差 ',
                 CAST(@max_diff AS DECIMAL(12,6)), N'）。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 7：predicted_qty = max(0, predicted_qty_raw)（TEST + FORECAST）
 * ------------------------------------------------------------ */
DECLARE @bad_qty INT, @n_neg INT;
SELECT @bad_qty = SUM(CASE WHEN predicted_qty <> CASE WHEN predicted_qty_raw < 0 THEN 0 ELSE predicted_qty_raw END THEN 1 ELSE 0 END),
       @n_neg = SUM(CASE WHEN predicted_qty_raw < 0 THEN 1 ELSE 0 END)
FROM dbo.prediction_result WHERE run_id = @run_id;

IF @bad_qty = 0
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】7/15 predicted_qty 均为原始值的非负截断（其中原始值为负 ', @n_neg, N' 行）。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】7/15 有 ', @bad_qty, N' 行 predicted_qty 不是 max(0, raw)。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 8：predicted_qty_ceil = CEILING(predicted_qty)（TEST + FORECAST）
 * ------------------------------------------------------------ */
DECLARE @bad_ceil INT, @n_rows_all INT;
SELECT @bad_ceil = SUM(CASE WHEN predicted_qty_ceil <> CAST(CEILING(predicted_qty) AS INT) THEN 1 ELSE 0 END),
       @n_rows_all = COUNT(*)
FROM dbo.prediction_result WHERE run_id = @run_id;

IF @bad_ceil = 0
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】8/15 predicted_qty_ceil 均等于 CEILING(predicted_qty)（共 ',
                 @n_rows_all, N' 行）。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】8/15 有 ', @bad_ceil, N' 行 predicted_qty_ceil 不等于 CEILING(predicted_qty)。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 9：TEST 的 actual_qty 与历史 qty_sold 一致；error_qty = predicted_qty − actual_qty
 * ------------------------------------------------------------ */
DECLARE @bad_actual INT, @bad_err INT, @miss_join INT;
SELECT @bad_actual = SUM(CASE WHEN f.product_id IS NULL THEN 0 WHEN r.actual_qty <> f.qty_sold THEN 1 ELSE 0 END),
       @bad_err = SUM(CASE WHEN ABS(r.error_qty - (r.predicted_qty - r.actual_qty)) > 0.0001 THEN 1 ELSE 0 END),
       @miss_join = SUM(CASE WHEN f.product_id IS NULL THEN 1 ELSE 0 END)
FROM dbo.prediction_result r
LEFT JOIN milktea_shop_history.dbo.tbl_feature_dataset f
  ON f.product_id = r.product_id AND f.business_date = r.predict_date
WHERE r.run_id = @run_id AND r.result_scope = 'TEST';

IF @bad_actual = 0 AND @bad_err = 0 AND @miss_join = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】9/15 测试集 actual_qty 与历史实际销量一致，error_qty = predicted_qty − actual_qty，无缺行。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】9/15 actual 不符 ', @bad_actual, N' 行，error 不符 ', @bad_err,
                 N' 行，关联不到历史特征 ', @miss_join, N' 行。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 10：FORECAST 的预测日 = 最后营业日 + 1，且最后 7 天预测窗口完整
 * ------------------------------------------------------------ */
DECLARE @last_date DATE = (SELECT MAX(business_date) FROM milktea_shop_history.dbo.tbl_feature_dataset);
DECLARE @fc_bad_derived INT, @n_win_days INT, @n_win_rows INT;
SELECT @fc_bad_derived = SUM(CASE WHEN r.predict_date <> DATEADD(DAY, 1, @last_date) THEN 1 ELSE 0 END)
FROM dbo.prediction_result r WHERE r.run_id = @run_id AND r.result_scope = 'FORECAST';
SELECT @n_win_days = COUNT(DISTINCT business_date), @n_win_rows = COUNT(*)
FROM milktea_shop_history.dbo.tbl_feature_dataset
WHERE business_date BETWEEN DATEADD(DAY, -6, @last_date) AND @last_date;

IF @fc_bad_derived = 0 AND @pd = DATEADD(DAY, 1, @last_date)
   AND @n_win_days = 7 AND @n_win_rows = 7 * @n_prod
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】10/15 FORECAST 预测日 = ', @last_date, N' + 1 = ', @pd,
                 N'；最近 7 天窗口完整（7 天 × ', @n_prod, N' 商品 = ', @n_win_rows, N' 行）。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】10/15 FORECAST 日期/窗口不满足：不匹配 ', @fc_bad_derived,
                 N' 行；最后营业日 ', @last_date, N'，预测日 ', @pd, N'；窗口 ', @n_win_days,
                 N' 天 / ', @n_win_rows, N' 行（应 7 天 × ', @n_prod, N'）。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 11：FORECAST 逐行原始值可由历史数据重建特征后复算（容差 0.0001）
 *   特征口径与 train_predict.py 完全一致：
 *   lag_1 = 最后营业日销量；lag_7 = 预测日−7（即最后营业日−6）销量；
 *   rolling_7_mean = 最后 7 天（含最后营业日）均值；weekday_no = isoweekday；
 *   is_weekend = weekday_no ≥ 6；is_holiday = 法定节假日区间（含 2026 国庆 10-01~10-07）
 * ------------------------------------------------------------ */
DECLARE @bad_fc_raw INT, @max_fc_diff DECIMAL(18,6);
;WITH l1 AS (
    SELECT product_id, qty_sold AS q1 FROM milktea_shop_history.dbo.tbl_feature_dataset WHERE business_date = @last_date
),
l7 AS (
    SELECT product_id, qty_sold AS q7 FROM milktea_shop_history.dbo.tbl_feature_dataset
    WHERE business_date = DATEADD(DAY, -6, @last_date)
),
r7 AS (
    SELECT product_id, AVG(CAST(qty_sold AS DECIMAL(18,6))) AS avg7
    FROM milktea_shop_history.dbo.tbl_feature_dataset
    WHERE business_date BETWEEN DATEADD(DAY, -6, @last_date) AND @last_date
    GROUP BY product_id
),
hol AS (
    SELECT CAST(s AS DATE) AS s, CAST(e AS DATE) AS e FROM (VALUES
        ('2025-10-01','2025-10-07'), ('2026-01-01','2026-01-03'), ('2026-02-16','2026-02-22'),
        ('2026-04-04','2026-04-06'), ('2026-05-01','2026-05-05'), ('2026-06-19','2026-06-21'),
        ('2026-09-25','2026-09-27'), ('2026-10-01','2026-10-07')) v(s, e)
),
fx AS (
    SELECT r.predicted_qty_raw,
           m.intercept + m.coef_lag_1 * l1.q1 + m.coef_lag_7 * l7.q7
             + m.coef_rolling_7_mean * r7.avg7
             + m.coef_is_weekend * CASE WHEN (((DATEDIFF(DAY, '19000101', r.predict_date) % 7) + 7) % 7 + 1) >= 6 THEN 1 ELSE 0 END
             + m.coef_is_holiday * CASE WHEN EXISTS (SELECT 1 FROM hol WHERE r.predict_date BETWEEN hol.s AND hol.e) THEN 1 ELSE 0 END
             + m.coef_weekday_no * (((DATEDIFF(DAY, '19000101', r.predict_date) % 7) + 7) % 7 + 1) AS raw_calc
    FROM dbo.prediction_result r
    JOIN dbo.prediction_model m ON m.product_id = r.product_id AND m.run_id = @run_id
    JOIN l1 ON l1.product_id = r.product_id
    JOIN l7 ON l7.product_id = r.product_id
    JOIN r7 ON r7.product_id = r.product_id
    WHERE r.run_id = @run_id AND r.result_scope = 'FORECAST'
)
SELECT @bad_fc_raw = SUM(CASE WHEN ABS(predicted_qty_raw - raw_calc) > 0.0001 THEN 1 ELSE 0 END),
       @max_fc_diff = MAX(ABS(predicted_qty_raw - raw_calc))
FROM fx;

IF @bad_fc_raw = 0 AND @max_fc_diff IS NOT NULL
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】11/15 FORECAST ', @n_fc, N' 行 raw 可由历史特征复算（最大偏差 ',
                 CAST(@max_fc_diff AS DECIMAL(12,6)), N' ≤ 0.0001）。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】11/15 有 ', @bad_fc_raw, N' 行 FORECAST raw 与复算超出容差（最大偏差 ',
                 CAST(@max_fc_diff AS DECIMAL(12,6)), N'）。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 12：补货表每原料一行，预测耗用量可由 FORECAST × 标准配方复算
 * ------------------------------------------------------------ */
DECLARE @n_rep INT, @n_ing INT, @bad_usage INT;
SELECT @n_rep = COUNT(*) FROM dbo.prediction_replenish WHERE run_id = @run_id;
SELECT @n_ing = COUNT(*) FROM dbo.tbl_ingredient;
;WITH usage_calc AS (
    SELECT r.ingredient_id,
           ROUND(SUM(CAST(fr.predicted_qty_ceil AS DECIMAL(18,4)) * r.qty), 3) AS usage_calc
    FROM dbo.prediction_result fr
    JOIN dbo.tbl_recipe r ON r.product_id = fr.product_id
    JOIN dbo.tbl_spec_option c ON c.spec_option_id = r.cup_spec_id AND c.spec_type = 'CUP' AND c.spec_code = 'M'
    WHERE fr.run_id = @run_id AND fr.result_scope = 'FORECAST'
      AND (r.sugar_spec_id IS NULL
           OR r.sugar_spec_id = (SELECT spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'SUGAR' AND spec_code = 'S50'))
    GROUP BY r.ingredient_id
)
SELECT @bad_usage = SUM(CASE WHEN ABS(p.predicted_usage - ISNULL(u.usage_calc, 0)) > 0.001 THEN 1 ELSE 0 END)
FROM dbo.prediction_replenish p
LEFT JOIN usage_calc u ON u.ingredient_id = p.ingredient_id
WHERE p.run_id = @run_id;

IF @n_rep = @n_ing AND @bad_usage = 0
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】12/15 补货表 ', @n_rep, N' 行 = 原料数 ', @n_ing,
                 N'；predicted_usage 由 FORECAST 整数杯 × 中杯/五分糖配方复算一致。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】12/15 补货表 ', @n_rep, N' 行（应 ', @n_ing, N'）；耗用量不符 ',
                 @bad_usage, N' 行。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 13：安全库存 = 测试期 90 天「模型低估缺口」的 95% 经验分位（服务水平 95%），
 *          当前库存 = 主库结存，均可复算
 *   缺口定义：每个测试日、每种原料取 max(0, Σ 单耗 × (实际销量 − 预测销量))；
 *   某原料在某测试日没有记录时按 0 缺口补齐，序列长度 = 测试日数 90。
 * ------------------------------------------------------------ */
DECLARE @bad_safety INT, @bad_current INT;
;WITH ru AS (
    SELECT r.product_id, r.ingredient_id, SUM(r.qty) AS qty_per_cup
    FROM dbo.tbl_recipe AS r
    WHERE r.cup_spec_id = (SELECT spec_option_id FROM dbo.tbl_spec_option
                           WHERE spec_type = 'CUP' AND spec_code = 'M')
      AND (r.sugar_spec_id IS NULL
           OR r.sugar_spec_id = (SELECT spec_option_id FROM dbo.tbl_spec_option
                                 WHERE spec_type = 'SUGAR' AND spec_code = 'S50'))
    GROUP BY r.product_id, r.ingredient_id
), days AS (
    SELECT DISTINCT predict_date
    FROM dbo.prediction_result
    WHERE run_id = @run_id AND result_scope = 'TEST'
), ings AS (
    SELECT DISTINCT ingredient_id FROM ru
), daily AS (
    SELECT ru.ingredient_id, pr.predict_date,
           SUM(CAST(ru.qty_per_cup AS FLOAT)
               * (CAST(pr.actual_qty AS FLOAT) - CAST(pr.predicted_qty AS FLOAT))) AS delta
    FROM dbo.prediction_result AS pr
    JOIN ru ON ru.product_id = pr.product_id
    WHERE pr.run_id = @run_id AND pr.result_scope = 'TEST'
    GROUP BY ru.ingredient_id, pr.predict_date
), grid AS (
    SELECT i.ingredient_id, d.predict_date,
           CASE WHEN x.delta > 0 THEN x.delta ELSE 0 END AS shortfall
    FROM ings AS i
    CROSS JOIN days AS d
    LEFT JOIN daily AS x
           ON x.ingredient_id = i.ingredient_id AND x.predict_date = d.predict_date
), q AS (
    SELECT DISTINCT ingredient_id,
           PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY shortfall)
               OVER (PARTITION BY ingredient_id) AS q95
    FROM grid
)
SELECT @bad_safety = SUM(CASE WHEN ABS(p.safety_stock - ISNULL(ROUND(q.q95, 3), 0)) > 0.001 THEN 1 ELSE 0 END),
       @bad_current = SUM(CASE WHEN ABS(p.current_stock - ROUND(i.qty_on_hand, 3)) > 0.001 THEN 1 ELSE 0 END)
FROM dbo.prediction_replenish AS p
JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = p.ingredient_id
LEFT JOIN q ON q.ingredient_id = p.ingredient_id
WHERE p.run_id = @run_id;

IF @bad_safety = 0 AND @bad_current = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】13/15 safety_stock = 测试期 90 天预测缺口的 95% 分位（缺口 = max(0, 实际 − 预测) × 单耗），current_stock = 当前结存，均可复算。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】13/15 安全库存不符 ', @bad_safety, N' 行，当前库存不符 ', @bad_current, N' 行。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 14：目标库存法补货建议可复算
 *   target_stock   = ROUND(predicted_usage × (lead_time_days + 1), 3) + safety_stock
 *   on_order_stock = 主库未收货采购余量（非 ACCEPTED / CANCELLED 且 qty_ordered > qty_received）
 *   lead_time_days = 历史库已到货采购单下单→到货平均间隔向上取整（1~30 天），无历史默认 2 天
 *   suggested_qty  = 缺口 <= 0 时为 0，否则 CEILING((目标 − 当前 − 在途) / moq) × moq
 *   （moq 的规格文本解析在 Python 端完成，这里校验 moq > 0 与起订量整数倍）
 * ------------------------------------------------------------ */
DECLARE @bad_sugg INT, @bad_target INT, @bad_on_order INT, @bad_lead INT, @bad_moq INT;
;WITH oo AS (
    SELECT d.ingredient_id, SUM(d.qty_ordered - d.qty_received) AS on_order
    FROM dbo.tbl_purchase_order AS o
    JOIN dbo.tbl_purchase_order_detail AS d ON d.purchase_order_id = o.purchase_order_id
    WHERE o.order_status NOT IN ('ACCEPTED', 'CANCELLED')
      AND d.qty_ordered > d.qty_received
    GROUP BY d.ingredient_id
), lt AS (
    SELECT d.ingredient_id,
           CEILING(AVG(CAST(DATEDIFF(day, o.order_date, o.arrival_date) AS FLOAT))) AS lead_days
    FROM milktea_shop_history.dbo.tbl_purchase_order AS o
    JOIN milktea_shop_history.dbo.tbl_purchase_order_detail AS d ON d.purchase_order_id = o.purchase_order_id
    WHERE o.arrival_date IS NOT NULL
    GROUP BY d.ingredient_id
)
SELECT
    @bad_target = SUM(CASE WHEN ABS(p.target_stock
        - (CAST(ROUND(p.predicted_usage * (p.lead_time_days + 1), 3) AS DECIMAL(12,3)) + p.safety_stock)) > 0.001
        THEN 1 ELSE 0 END),
    @bad_sugg = SUM(CASE WHEN ABS(p.suggested_qty
        - CASE WHEN p.target_stock - p.current_stock - p.on_order_stock <= 0 THEN 0
               ELSE CEILING((p.target_stock - p.current_stock - p.on_order_stock) / p.moq) * p.moq END) > 0.001
        THEN 1 ELSE 0 END),
    @bad_on_order = SUM(CASE WHEN ABS(p.on_order_stock - ISNULL(oo.on_order, 0)) > 0.001
        THEN 1 ELSE 0 END),
    @bad_lead = SUM(CASE WHEN p.lead_time_days <> ISNULL(CASE WHEN lt.lead_days < 1 THEN 1
                                                              WHEN lt.lead_days > 30 THEN 30
                                                              ELSE CAST(lt.lead_days AS INT) END, 2)
        THEN 1 ELSE 0 END),
    @bad_moq = SUM(CASE WHEN p.moq <= 0 THEN 1 ELSE 0 END)
FROM dbo.prediction_replenish AS p
LEFT JOIN oo ON oo.ingredient_id = p.ingredient_id
LEFT JOIN lt ON lt.ingredient_id = p.ingredient_id
WHERE p.run_id = @run_id;

IF @bad_sugg = 0 AND @bad_target = 0 AND @bad_on_order = 0 AND @bad_lead = 0 AND @bad_moq = 0
BEGIN
    PRINT N'  --> ✅ 【PASS】14/15 目标库存法可复算：target_stock = 耗用×(提前期+1)+安全库存；在途 = 未收货采购余量；提前期 = 历史到货间隔向上取整；suggested_qty = CEILING(缺口/起订量)×起订量 且缺≤0 时为 0。';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】14/15 目标库存不符 ', @bad_target, N' 行，在途不符 ', @bad_on_order,
                 N' 行，提前期不符 ', @bad_lead, N' 行，建议补货量不符 ', @bad_sugg,
                 N' 行，起订量非法 ', @bad_moq, N' 行。');
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 断言 15：数据版本一致 —— 数据集指纹与 dataset_meta 最新行一致，
 *          且本次运行的 data_version 记录的就是这个指纹
 * ------------------------------------------------------------ */
DECLARE @fp_now INT, @meta_fp INT, @meta_rows INT, @meta_days INT, @feat_total INT;
DECLARE @dv NVARCHAR(400);
SELECT @feat_total = COUNT(*) FROM milktea_shop_history.dbo.tbl_feature_dataset;
SELECT @fp_now = CHECKSUM_AGG(BINARY_CHECKSUM(
        product_id, business_date, qty_sold, is_weekend, is_holiday,
        lag_1, lag_7, rolling_7_mean, split_flag,
        lag_14, rolling_7_std, is_pre_holiday, is_post_holiday))
FROM milktea_shop_history.dbo.tbl_feature_dataset;
SELECT TOP (1) @meta_fp = fingerprint, @meta_rows = rows_total, @meta_days = days_total
FROM milktea_shop_history.dbo.dataset_meta ORDER BY meta_id DESC;
SELECT @dv = data_version FROM dbo.prediction_run WHERE run_id = @run_id;

IF @fp_now = @meta_fp AND @meta_rows = @feat_total AND @meta_days = DATEDIFF(DAY, @h_min, @h_max) + 1
   AND @dv LIKE N'%checksum=' + CAST(@fp_now AS VARCHAR(20)) + N'%'
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】15/15 指纹一致：当前 ', @fp_now, N' = dataset_meta ', @meta_fp,
                 N'；行 ', @meta_rows, N' / 天 ', @meta_days, N'；本次运行 data_version 记录了该指纹。');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】15/15 数据版本不一致：当前指纹 ', @fp_now, N' / meta ',
                 ISNULL(CAST(@meta_fp AS VARCHAR(20)), N'NULL'), N' / 行 ', @meta_rows, N' / 天 ', @meta_days,
                 N'；run.data_version = ', ISNULL(@dv, N'NULL'));
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------
 * 汇总评定与非零退出码机制
 * ------------------------------------------------------------ */
PRINT N'============================================================';
PRINT FORMATMESSAGE(N'【预测复算总览】总用例数: %d | 通过数: %d | 失败数: %d', @total_tests, @pass_count, @fail_count);
PRINT N'============================================================';

IF @fail_count > 0 OR @pass_count <> @total_tests
BEGIN
    PRINT N'【预测复算失败】存在未通过的断言，触发非零退出码。';
    THROW 51001, N'【预测复算失败】预测结果与复算不一致，请查看控制台日志排查！', 1;
END
ELSE
BEGIN
    PRINT FORMATMESSAGE(N'【预测复算结论】%d 项断言全部通过：预测结果、模型指标、补货建议与数据版本均可由 SQL 独立复算。', @total_tests);
END;
GO
