/* ============================================================
 * 脚本：feature_dataset.sql
 * 用途：由订单/订单明细/商品 构造「商品 × 日期」每日销量特征表
 *       dbo.tbl_feature_dataset（一商品一天一行、无销售日补 0）
 *       dbo.dataset_meta（每次构建追加一行：时间、区间、行数、指纹，供第 16 周 data_version 对照）
 *       库存表（tbl_ingredient / tbl_stock_ledger）在历史库中保留，
 *       供第 16—17 周补货使用，不作本数据集的字段
 * 依赖：01-schema / 02-constraints / 03-indexes / 04-seed 均已装载，
 *       且库中已有覆盖统计区间的历史订单数据（第 15 周历史库 milktea_shop_history）
 * 阶段：第 15 周（第四阶段 · 销量数据集构造）
 * 幂等：是 —— 每次 DROP 后重建
 * ============================================================
 *
 * 【统计口径】（与 project/docs/business-rules.md 的 A10 / D 口径一致）
 *   统计区间      2025-10-01 ~ 2026-09-30（365 天，覆盖全部 7 类法定节日）
 *   计入订单状态  pay_status = 'SUCCESS' 且 order_status <> 'CANCELLED'
 *                 （COMPLETED 与 ABANDONED 均计入：ABANDONED 已支付、原料已耗用，见 A14）
 *   预测对象      单个商品次日（T+1）销量，单位「杯」
 *   销量定义      订单明细数量 SUM(qty)，单位「杯」；按明细数量求和，不按订单数
 *   商品范围      当前在售商品（product_status = 'ON_SALE'，29 个；P030 停售不在范围内）
 *   日期网格      日历 CROSS JOIN 商品，无销售日 qty_sold 补 0（不丢行、不丢日）
 *
 * 【字段】
 *   business_date     营业日期（DATE）
 *   product_id        商品 ID（产品范围 29 个在售商品）
 *   product_code / product_name
 *   category_id       商品分类 ID
 *   weekday_no        1=周一 … 7=周日
 *   is_weekend        周末标记（周六、周日为 1）
 *   is_holiday        法定节日标记
 *   holiday_name      节日名（非节日为 NULL）
 *   qty_sold          当日销量（杯，≥0）
 *   order_count       当日含该商品的有效订单数（DISTINCT order_id）
 *   subtotal_amount   当日该商品明细小计金额合计
 *   lag_1             前一日（D-1）销量，首日为 NULL
 *   lag_7             上周同日（D-7）销量，前 7 天为 NULL
 *   rolling_7_mean    前 7 日（D-7 ~ D-1，不含当日）销量均值，前 7 天为 NULL
 *   lag_14            14 天前同日销量（D-14），前 14 天为 NULL
 *   rolling_7_std     前 7 日（D-7 ~ D-1，不含当日）销量标准差（样本），前 7 天为 NULL
 *   is_pre_holiday    某法定节假日开始的前一天（节前），如 2026-09-30 是 2026 国庆前一天
 *   is_post_holiday   某法定节假日结束的后一天（节后），如 2026-09-28 是中秋后一天
 *   split_flag        时间顺序划分：前 275 天 TRAIN（2025-10-01 ~ 2026-07-02），
 *                     后 90 天 TEST（2026-07-03 ~ 2026-09-30）
 *
 * 【节假日定义】日期区间与 project/data/generate_seed.py 的 HOLIDAY_RANGES 一致（名称用正式全称）
 *   另追加 2026-10-01~2026-10-07 国庆，仅用于把 2026-09-30 标为节前（不在统计区间内，不影响本表行数）
 * ============================================================ */

SET NOCOUNT ON;
GO

IF OBJECT_ID(N'dbo.tbl_feature_dataset', N'U') IS NOT NULL
    DROP TABLE dbo.tbl_feature_dataset;
GO

CREATE TABLE dbo.tbl_feature_dataset (
    business_date     DATE          NOT NULL,
    product_id        INT           NOT NULL,
    product_code      VARCHAR(10)   NOT NULL,
    product_name      NVARCHAR(60)  NOT NULL,
    category_id       INT           NOT NULL,
    weekday_no        TINYINT       NOT NULL,
    is_weekend        BIT           NOT NULL,
    is_holiday        BIT           NOT NULL,
    holiday_name      NVARCHAR(20)  NULL,
    qty_sold          INT           NOT NULL,
    order_count       INT           NOT NULL,
    subtotal_amount   DECIMAL(12,2) NOT NULL,
    lag_1             INT           NULL,
    lag_7             INT           NULL,
    rolling_7_mean    DECIMAL(10,2) NULL,
    lag_14            INT           NULL,
    rolling_7_std     DECIMAL(10,2) NULL,
    is_pre_holiday    BIT           NOT NULL,
    is_post_holiday   BIT           NOT NULL,
    split_flag        VARCHAR(5)    NOT NULL,
    CONSTRAINT pk_feature_dataset PRIMARY KEY (product_id, business_date)
);
GO

DECLARE @start DATE = '2025-10-01';
DECLARE @end DATE = '2026-09-30';
DECLARE @test_days INT = 90;
DECLARE @test_start DATE = DATEADD(DAY, 1 - @test_days, @end);  -- 2026-07-03

;WITH holidays(holiday_start, holiday_end, holiday_name) AS (
    SELECT CAST('2025-10-01' AS DATE), CAST('2025-10-07' AS DATE), N'国庆节' UNION ALL
    SELECT CAST('2026-01-01' AS DATE), CAST('2026-01-03' AS DATE), N'元旦节' UNION ALL
    SELECT CAST('2026-02-16' AS DATE), CAST('2026-02-22' AS DATE), N'春节'   UNION ALL
    SELECT CAST('2026-04-04' AS DATE), CAST('2026-04-06' AS DATE), N'清明节' UNION ALL
    SELECT CAST('2026-05-01' AS DATE), CAST('2026-05-05' AS DATE), N'劳动节' UNION ALL
    SELECT CAST('2026-06-19' AS DATE), CAST('2026-06-21' AS DATE), N'端午节' UNION ALL
    SELECT CAST('2026-09-25' AS DATE), CAST('2026-09-27' AS DATE), N'中秋节' UNION ALL
    -- 追加 2026 国庆：只用于判定 2026-09-30 是「节前」，统计区间在 09-30 结束不进入本表
    SELECT CAST('2026-10-01' AS DATE), CAST('2026-10-07' AS DATE), N'国庆节'
),
pre_days AS (
    SELECT DISTINCT DATEADD(DAY, -1, holiday_start) AS pre_day FROM holidays
),
post_days AS (
    SELECT DISTINCT DATEADD(DAY, 1, holiday_end) AS post_day FROM holidays
),
cal(day) AS (
    SELECT @start
    UNION ALL
    SELECT DATEADD(DAY, 1, day) FROM cal WHERE day < @end
),
products AS (
    SELECT p.product_id, p.product_code, p.product_name, p.category_id
    FROM dbo.tbl_product p
    WHERE p.product_status = 'ON_SALE'
),
sales AS (
    SELECT od.product_id, oh.business_date,
           SUM(od.qty) AS qty_sold,
           COUNT(DISTINCT oh.order_id) AS order_count,
           SUM(od.subtotal) AS subtotal_amount
    FROM dbo.tbl_order_header oh
    JOIN dbo.tbl_order_detail od ON od.order_id = oh.order_id
    WHERE oh.business_date BETWEEN @start AND @end
      AND oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
    GROUP BY od.product_id, oh.business_date
),
grid AS (
    SELECT c.day AS business_date, p.product_id, p.product_code, p.product_name, p.category_id,
           ISNULL(s.qty_sold, 0) AS qty_sold,
           ISNULL(s.order_count, 0) AS order_count,
           ISNULL(s.subtotal_amount, 0.00) AS subtotal_amount
    FROM cal c
    CROSS JOIN products p
    LEFT JOIN sales s ON s.business_date = c.day AND s.product_id = p.product_id
),
with_lag AS (
    SELECT g.*,
           CAST((DATEPART(WEEKDAY, g.business_date) + @@DATEFIRST - 2) % 7 + 1 AS TINYINT) AS weekday_no,
           CAST(LAG(g.qty_sold, 1) OVER (PARTITION BY g.product_id ORDER BY g.business_date) AS INT) AS lag_1,
           CAST(LAG(g.qty_sold, 7) OVER (PARTITION BY g.product_id ORDER BY g.business_date) AS INT) AS lag_7,
           CASE WHEN ROW_NUMBER() OVER (PARTITION BY g.product_id ORDER BY g.business_date) > 7
                THEN CAST(AVG(CAST(g.qty_sold AS DECIMAL(12,2))) OVER (
                        PARTITION BY g.product_id ORDER BY g.business_date
                        ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING) AS DECIMAL(10,2))
           END AS rolling_7_mean,
           CAST(LAG(g.qty_sold, 14) OVER (PARTITION BY g.product_id ORDER BY g.business_date) AS INT) AS lag_14,
           CASE WHEN ROW_NUMBER() OVER (PARTITION BY g.product_id ORDER BY g.business_date) > 7
                THEN CAST(STDEV(CAST(g.qty_sold AS DECIMAL(12,2))) OVER (
                        PARTITION BY g.product_id ORDER BY g.business_date
                        ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING) AS DECIMAL(10,2))
           END AS rolling_7_std
    FROM grid g
)
INSERT INTO dbo.tbl_feature_dataset (
    business_date, product_id, product_code, product_name, category_id,
    weekday_no, is_weekend, is_holiday, holiday_name,
    qty_sold, order_count, subtotal_amount,
    lag_1, lag_7, rolling_7_mean, lag_14, rolling_7_std,
    is_pre_holiday, is_post_holiday, split_flag
)
SELECT w.business_date, w.product_id, w.product_code, w.product_name, w.category_id,
       w.weekday_no,
       CAST(CASE WHEN w.weekday_no IN (6, 7) THEN 1 ELSE 0 END AS BIT),
       CAST(CASE WHEN h.holiday_name IS NULL THEN 0 ELSE 1 END AS BIT),
       h.holiday_name,
       CAST(w.qty_sold AS INT), w.order_count, w.subtotal_amount,
       w.lag_1, w.lag_7, w.rolling_7_mean, w.lag_14, w.rolling_7_std,
       CAST(CASE WHEN pre.pre_day IS NULL THEN 0 ELSE 1 END AS BIT),
       CAST(CASE WHEN post.post_day IS NULL THEN 0 ELSE 1 END AS BIT),
       CASE WHEN w.business_date >= @test_start THEN 'TEST' ELSE 'TRAIN' END
FROM with_lag w
LEFT JOIN holidays h ON w.business_date BETWEEN h.holiday_start AND h.holiday_end
LEFT JOIN pre_days pre ON pre.pre_day = w.business_date
LEFT JOIN post_days post ON post.post_day = w.business_date
ORDER BY w.product_id, w.business_date
OPTION (MAXRECURSION 400);
GO

ALTER TABLE dbo.tbl_feature_dataset ADD CONSTRAINT ck_feature_dataset_weekday
    CHECK (weekday_no BETWEEN 1 AND 7);
GO

ALTER TABLE dbo.tbl_feature_dataset ADD CONSTRAINT ck_feature_dataset_split
    CHECK (split_flag IN ('TRAIN', 'TEST'));
GO

ALTER TABLE dbo.tbl_feature_dataset ADD CONSTRAINT ck_feature_dataset_qty
    CHECK (qty_sold >= 0 AND order_count >= 0);
GO

CREATE INDEX ix_feature_dataset_date ON dbo.tbl_feature_dataset (business_date)
    INCLUDE (product_id, qty_sold);
GO

/* 数据集元数据：每次构建追加一行（不删历史），指纹与第 16 周 train_predict.py 的
   dataset_fingerprint 使用同一表达式（同样的列与顺序），两者必须相等。 */
IF OBJECT_ID(N'dbo.dataset_meta', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.dataset_meta (
        meta_id        INT IDENTITY(1, 1) NOT NULL,
        dataset_name   NVARCHAR(80)  NOT NULL,
        built_at       DATETIME2(0)  NOT NULL
                       CONSTRAINT df_dataset_meta_built_at DEFAULT SYSDATETIME(),
        source_db      NVARCHAR(80)  NOT NULL,
        date_min       DATE          NOT NULL,
        date_max       DATE          NOT NULL,
        days_total     INT           NOT NULL,
        products_total INT           NOT NULL,
        rows_total     INT           NOT NULL,
        fingerprint    INT           NOT NULL,
        script_name    NVARCHAR(200) NOT NULL,
        note           NVARCHAR(300) NULL,
        CONSTRAINT pk_dataset_meta PRIMARY KEY (meta_id)
    );
END
GO

INSERT INTO dbo.dataset_meta (
    dataset_name, source_db, date_min, date_max,
    days_total, products_total, rows_total, fingerprint, script_name, note)
SELECT N'tbl_feature_dataset', DB_NAME(), MIN(business_date), MAX(business_date),
       COUNT(DISTINCT business_date), COUNT(DISTINCT product_id), COUNT(*),
       CHECKSUM_AGG(BINARY_CHECKSUM(
           product_id, business_date, qty_sold, is_weekend, is_holiday,
           lag_1, lag_7, rolling_7_mean, split_flag,
           lag_14, rolling_7_std, is_pre_holiday, is_post_holiday)),
       N'project/sql/12-dataset/feature_dataset.sql', N'第 15 周 · 数据集构建'
FROM dbo.tbl_feature_dataset;
GO

PRINT N'【数据集】 tbl_feature_dataset 已重建，dataset_meta 已追加一行。';
GO

SELECT COUNT(*) AS rows_total,
       COUNT(DISTINCT business_date) AS days_total,
       COUNT(DISTINCT product_id) AS products_total,
       MIN(business_date) AS date_min,
       MAX(business_date) AS date_max
FROM dbo.tbl_feature_dataset;
GO
