/* ============================================================
 * 脚本：02-prediction-interval.sql
 * 用途：第 16 周 · 预测区间与安全库存对照（只读，不改任何数据）
 *       1) 用测试集 90 天的「全店预测误差」经验分位，给次日的全店预测合计配上 80% / 90% / 95% 区间；
 *       2) 用每个商品自己 90 天测试误差的经验分位，给 29 个商品的次日预测配上区间；
 *       3) 把 95% 上界折算成原料耗用的额外比例，与现行安全库存（近 7 天日均耗用）逐一对照。
 * 依赖：
 *   - 主库 milktea_shop 的 4 张预测表（00-prediction-schema.sql 建）
 *   - 先运行 weeks/week16/train_predict.py 产出至少一次 SUCCESS 运行
 * 运行方式：
 *   sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -b -f 65001 -i 02-prediction-interval.sql
 * 判定：6 项自检全部 PASS → 退出码 0；任一 FAIL → THROW 51001 → -b 下非零退出码
 * 说明：经验分位来自测试集，不做正态假设；区间只反映「这份数据下模型误差的大小」，
 *       不覆盖模型结构之外的风险（如突发促销、天气）。
 * ============================================================ */
USE milktea_shop;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

PRINT N'============================================================';
PRINT N'【预测区间】第 16 周 · 预测区间与安全库存对照（只读，不改任何数据）';
PRINT N'============================================================';
GO

DECLARE @pass_count INT = 0;
DECLARE @fail_count INT = 0;
DECLARE @total_tests INT = 6;

DECLARE @run_id INT = (SELECT MAX(run_id) FROM dbo.prediction_run WHERE status = 'SUCCESS');

IF @run_id IS NULL
BEGIN
    THROW 51101, N'【预测区间】前提不满足：还没有 SUCCESS 的 prediction_run。请先运行 build_dataset.py 与 train_predict.py。', 1;
END;

PRINT CONCAT(N'复核对象：run_id = ', @run_id, N'（最新一次 SUCCESS 运行）');

/* ------------------------------------------------------------------
 * 一、全店次日预测合计 + 日误差经验分位
 * ------------------------------------------------------------------ */
DECLARE @test_days INT, @day_avg FLOAT, @day_min FLOAT, @day_max FLOAT;
DECLARE @p025 FLOAT, @p05 FLOAT, @p10 FLOAT, @p50 FLOAT, @p90 FLOAT, @p95 FLOAT, @p975 FLOAT;
DECLARE @sum_err_daily FLOAT, @sum_err_rows FLOAT;

;WITH day_err AS (
    SELECT predict_date,
           SUM(CAST(predicted_qty AS FLOAT)) AS pred_sum,
           SUM(CAST(actual_qty AS FLOAT))    AS actual_sum,
           SUM(CAST(error_qty AS FLOAT))     AS err_sum
    FROM dbo.prediction_result
    WHERE run_id = @run_id AND result_scope = 'TEST'
    GROUP BY predict_date
)
SELECT TOP (1)
       @test_days = COUNT(*) OVER (),
       @day_min   = MIN(actual_sum) OVER (),
       @day_max   = MAX(actual_sum) OVER (),
       @day_avg   = AVG(actual_sum) OVER (),
       @sum_err_daily = SUM(err_sum) OVER (),
       @p025 = PERCENTILE_CONT(0.025) WITHIN GROUP (ORDER BY err_sum) OVER (),
       @p05  = PERCENTILE_CONT(0.05)  WITHIN GROUP (ORDER BY err_sum) OVER (),
       @p10  = PERCENTILE_CONT(0.10)  WITHIN GROUP (ORDER BY err_sum) OVER (),
       @p50  = PERCENTILE_CONT(0.50)  WITHIN GROUP (ORDER BY err_sum) OVER (),
       @p90  = PERCENTILE_CONT(0.90)  WITHIN GROUP (ORDER BY err_sum) OVER (),
       @p95  = PERCENTILE_CONT(0.95)  WITHIN GROUP (ORDER BY err_sum) OVER (),
       @p975 = PERCENTILE_CONT(0.975) WITHIN GROUP (ORDER BY err_sum) OVER ()
FROM day_err;

SELECT @sum_err_rows = SUM(CAST(error_qty AS FLOAT))
FROM dbo.prediction_result
WHERE run_id = @run_id AND result_scope = 'TEST';

DECLARE @fc_date DATE, @fc_rows INT, @fc_pred FLOAT, @fc_ceil FLOAT;
SELECT @fc_date = MIN(predict_date),
       @fc_rows = COUNT(*),
       @fc_pred = SUM(CAST(predicted_qty AS FLOAT)),
       @fc_ceil = SUM(CAST(predicted_qty_ceil AS FLOAT))
FROM dbo.prediction_result
WHERE run_id = @run_id AND result_scope = 'FORECAST';

DECLARE @up_ratio FLOAT = @p975 / NULLIF(@fc_pred, 0);

PRINT N'';
PRINT N'【一】全店次日预测合计（预测日 ' + CONVERT(NVARCHAR(10), @fc_date) + N'）';
PRINT CONCAT(N'  点预测：合计 ', CAST(@fc_pred AS DECIMAL(18,2)), N' 杯（向上取整 ',
             CAST(@fc_ceil AS DECIMAL(18,0)), N' 杯），共 ', @fc_rows, N' 个商品');
PRINT CONCAT(N'  测试期 90 天的实际全店日销：最低 ', CAST(@day_min AS DECIMAL(18,0)),
             N' 杯，最高 ', CAST(@day_max AS DECIMAL(18,0)),
             N' 杯，日均 ', CAST(@day_avg AS DECIMAL(18,1)), N' 杯');
PRINT N'  区间 = 点预测 + 测试期「全店预测误差」的经验分位（误差 = 预测 − 实际，负值代表高估）：';
PRINT CONCAT(N'    80% 区间：', CAST(@fc_pred + @p10 AS DECIMAL(18,1)), N' ~ ',
             CAST(@fc_pred + @p90 AS DECIMAL(18,1)), N' 杯');
PRINT CONCAT(N'    90% 区间：', CAST(@fc_pred + @p05 AS DECIMAL(18,1)), N' ~ ',
             CAST(@fc_pred + @p95 AS DECIMAL(18,1)), N' 杯');
PRINT CONCAT(N'    95% 区间：', CAST(@fc_pred + @p025 AS DECIMAL(18,1)), N' ~ ',
             CAST(@fc_pred + @p975 AS DECIMAL(18,1)), N' 杯');
PRINT CONCAT(N'  95% 上界相对点预测多出 ', CAST(100 * @up_ratio AS DECIMAL(6,1)), N'%。');

/* ------------------------------------------------------------------
 * 二、分商品次日预测区间（每个商品用自己的 90 天测试误差分位）
 * ------------------------------------------------------------------ */
PRINT N'';
PRINT N'【二】分商品次日预测区间（80% / 95%，下界按 0 截断）';

;WITH prod_err AS (
    SELECT product_id,
           PERCENTILE_CONT(0.10)  WITHIN GROUP (ORDER BY error_qty) OVER (PARTITION BY product_id) AS p10,
           PERCENTILE_CONT(0.90)  WITHIN GROUP (ORDER BY error_qty) OVER (PARTITION BY product_id) AS p90,
           PERCENTILE_CONT(0.025) WITHIN GROUP (ORDER BY error_qty) OVER (PARTITION BY product_id) AS p025,
           PERCENTILE_CONT(0.975) WITHIN GROUP (ORDER BY error_qty) OVER (PARTITION BY product_id) AS p975,
           COUNT(*) OVER (PARTITION BY product_id) AS test_rows
    FROM dbo.prediction_result
    WHERE run_id = @run_id AND result_scope = 'TEST'
), pe AS (
    SELECT DISTINCT product_id, p10, p90, p025, p975, test_rows FROM prod_err
)
SELECT p.product_name                                    AS 商品,
       CAST(f.predicted_qty AS DECIMAL(10,2))            AS 点预测,
       f.predicted_qty_ceil                              AS 取整杯数,
       CAST(CASE WHEN f.predicted_qty + pe.p10 < 0 THEN 0
                 ELSE f.predicted_qty + pe.p10 END AS DECIMAL(10,1)) AS 区间80下界,
       CAST(CASE WHEN f.predicted_qty + pe.p90 < 0 THEN 0
                 ELSE f.predicted_qty + pe.p90 END AS DECIMAL(10,1)) AS 区间80上界,
       CAST(CASE WHEN f.predicted_qty + pe.p025 < 0 THEN 0
                 ELSE f.predicted_qty + pe.p025 END AS DECIMAL(10,1)) AS 区间95下界,
       CAST(CASE WHEN f.predicted_qty + pe.p975 < 0 THEN 0
                 ELSE f.predicted_qty + pe.p975 END AS DECIMAL(10,1)) AS 区间95上界
FROM dbo.prediction_result f
JOIN pe                ON pe.product_id = f.product_id
JOIN dbo.tbl_product p ON p.product_id  = f.product_id
WHERE f.run_id = @run_id AND f.result_scope = 'FORECAST'
ORDER BY f.predicted_qty DESC;

/* ------------------------------------------------------------------
 * 三、安全库存对照（95% 上界折算成原料耗用的额外比例）
 * ------------------------------------------------------------------ */
PRINT N'';
PRINT N'【三】安全库存对照（额外耗用 = 预测耗用 × 95% 上界的超出比例）';

DECLARE @n_zero_usage INT = (SELECT COUNT(*) FROM dbo.prediction_replenish
                             WHERE run_id = @run_id AND predicted_usage = 0);
PRINT CONCAT(N'  说明：60 种原料中有 ', @n_zero_usage,
             N' 种在「标准中杯 + 五分糖」配方下预测耗用为 0（只出现在其他杯型/糖度），不参与比值对照。');

DECLARE @n_ing INT, @n_short INT, @n_covered INT;
DECLARE @min_cover FLOAT, @avg_cover FLOAT;
DECLARE @avg_days FLOAT;
DECLARE @n_usage_pos INT;
SELECT @n_ing = COUNT(*) FROM dbo.prediction_replenish WHERE run_id = @run_id;
SELECT @n_usage_pos = COUNT(*),
       @n_short     = SUM(CASE WHEN safety_stock < predicted_usage * @up_ratio THEN 1 ELSE 0 END),
       @n_covered   = SUM(CASE WHEN safety_stock >= predicted_usage * @up_ratio THEN 1 ELSE 0 END),
       @min_cover   = MIN(safety_stock / NULLIF(predicted_usage * @up_ratio, 0)),
       @avg_cover   = AVG(safety_stock / NULLIF(predicted_usage * @up_ratio, 0)),
       @avg_days    = AVG(safety_stock / NULLIF(predicted_usage, 0))
FROM dbo.prediction_replenish
WHERE run_id = @run_id AND predicted_usage > 0;

PRINT CONCAT(N'  ', @n_usage_pos, N' 种有耗用的原料中：安全库存能覆盖 95% 上界额外耗用的 ', @n_covered,
             N' 种，不足的 ', @n_short, N' 种');
PRINT CONCAT(N'  安全库存 ÷ 95% 上界额外耗用：最低 ', CAST(@min_cover AS DECIMAL(6,2)),
             N'，平均 ', CAST(@avg_cover AS DECIMAL(6,2)),
             N' 倍；安全库存 ÷ 预测耗用（相当于多少天用量）：平均 ',
             CAST(@avg_days AS DECIMAL(6,2)), N' 天');

;WITH c AS (
    SELECT i.ingredient_name,
           r.predicted_usage,
           r.predicted_usage * @up_ratio AS extra_usage,
           r.safety_stock,
           r.current_stock,
           r.suggested_qty,
           r.safety_stock / NULLIF(r.predicted_usage * @up_ratio, 0) AS cover_ratio
    FROM dbo.prediction_replenish r
    JOIN dbo.tbl_ingredient i ON i.ingredient_id = r.ingredient_id
    WHERE r.run_id = @run_id AND r.predicted_usage > 0
)
SELECT TOP (20)
       CASE WHEN cover_ratio < 1 THEN N'⚠ 安全库存不足' ELSE N'OK' END AS 判定,
       ingredient_name AS 原料, CAST(predicted_usage AS DECIMAL(18,2)) AS 预测耗用,
       CAST(extra_usage AS DECIMAL(18,2)) AS 上界额外耗用,
       CAST(safety_stock AS DECIMAL(18,2)) AS 安全库存,
       CAST(cover_ratio AS DECIMAL(6,2)) AS 覆盖倍数,
       suggested_qty AS 建议补货
FROM c
ORDER BY (CASE WHEN cover_ratio < 1 THEN 0 ELSE 1 END), cover_ratio, predicted_usage DESC;

/* ------------------------------------------------------------------
 * 四、6 项自检
 * ------------------------------------------------------------------ */
PRINT N'';
PRINT N'【四】自检（6 项）';

-- 1 运行前提
IF @fc_rows > 0 AND @fc_date = DATEADD(DAY, 1, (SELECT test_end_date FROM dbo.prediction_run WHERE run_id = @run_id))
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】1/6 预测日为测试期末日 + 1：', @fc_date);
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT N'  --> ❌ 【FAIL】1/6 预测日或 FORECAST 行异常';
    SET @fail_count = @fail_count + 1;
END;

-- 2 日汇总与明细一致
IF @test_days = 90 AND ABS(@sum_err_daily - @sum_err_rows) < 0.001
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】2/6 测试集 90 天日汇总误差合计 = 明细误差合计（', CAST(@sum_err_rows AS DECIMAL(18,2)), N'）');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】2/6 日汇总与明细不一致：days=', @test_days,
                 N'，日合计 ', ISNULL(CAST(@sum_err_daily AS DECIMAL(18,2)), -1),
                 N' vs 明细 ', ISNULL(CAST(@sum_err_rows AS DECIMAL(18,2)), -1));
    SET @fail_count = @fail_count + 1;
END;

-- 3 分位单调
IF @p025 <= @p05 AND @p05 <= @p10 AND @p10 <= @p50
   AND @p50 <= @p90 AND @p90 <= @p95 AND @p95 <= @p975
BEGIN
    PRINT N'  --> ✅ 【PASS】3/6 经验分位单调递增';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT N'  --> ❌ 【FAIL】3/6 经验分位不单调';
    SET @fail_count = @fail_count + 1;
END;

-- 4 FORECAST 行数 = 商品数、预测日一致
IF @fc_rows = (SELECT COUNT(*) FROM dbo.tbl_product WHERE product_status = N'ON_SALE')
   AND @fc_rows = (SELECT COUNT(DISTINCT product_id) FROM dbo.prediction_result WHERE run_id = @run_id AND result_scope = 'FORECAST')
   AND (SELECT COUNT(DISTINCT predict_date) FROM dbo.prediction_result WHERE run_id = @run_id AND result_scope = 'FORECAST') = 1
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】4/6 FORECAST 覆盖全部 ', @fc_rows, N' 个在售商品、1 个预测日');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT N'  --> ❌ 【FAIL】4/6 FORECAST 行数或预测日不一致';
    SET @fail_count = @fail_count + 1;
END;

-- 5 补货对照覆盖
DECLARE @n_ing_all INT = (SELECT COUNT(*) FROM dbo.tbl_ingredient);
DECLARE @n_replenish INT = (SELECT COUNT(*) FROM dbo.prediction_replenish WHERE run_id = @run_id);
IF @n_ing = @n_ing_all AND @n_ing = @n_replenish
   AND @n_usage_pos > 0 AND @up_ratio > 0
BEGIN
    PRINT CONCAT(N'  --> ✅ 【PASS】5/6 补货对照覆盖全部 ', @n_ing, N' 种原料（其中 ', @n_usage_pos,
                 N' 种有耗用），95% 超出比例 ', CAST(100 * @up_ratio AS DECIMAL(6,1)), N'%');
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT CONCAT(N'  --> ❌ 【FAIL】5/6 补货对照覆盖异常：原料 ', @n_ing,
                 N'，补货行 ', @n_replenish);
    SET @fail_count = @fail_count + 1;
END;

-- 6 区间宽度为正
IF (@p90 - @p10) > 0 AND (@p95 - @p05) > 0 AND (@p975 - @p025) > 0
BEGIN
    PRINT N'  --> ✅ 【PASS】6/6 三个区间的宽度均为正';
    SET @pass_count = @pass_count + 1;
END
ELSE
BEGIN
    PRINT N'  --> ❌ 【FAIL】6/6 区间宽度不为正';
    SET @fail_count = @fail_count + 1;
END;

/* ------------------------------------------------------------------
 * 汇总与非零退出码
 * ------------------------------------------------------------------ */
PRINT N'============================================================';
PRINT FORMATMESSAGE(N'【预测区间总览】总用例数: %d | 通过数: %d | 失败数: %d', @total_tests, @pass_count, @fail_count);
PRINT N'============================================================';

IF @fail_count > 0 OR @pass_count <> @total_tests
BEGIN
    PRINT N'【预测区间失败】存在未通过的自检，触发非零退出码。';
    THROW 51001, N'【预测区间失败】区间对照结果异常，请查看控制台日志排查！', 1;
END
ELSE
BEGIN
    PRINT FORMATMESSAGE(N'【预测区间结论】%d 项自检全部通过：区间与安全库存对照均可由 SQL 独立复算。', @total_tests);
END;
GO