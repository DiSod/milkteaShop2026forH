/* ============================================================
 * 题号：Q12 · 每日销售额环比与 7 日累计（窗口函数）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_order_daily AS (
    SELECT
        oh.business_date,
        CAST(SUM(oh.amount_paid) AS DECIMAL(10,2)) AS daily_sales
    FROM tbl_order_header AS oh
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
    GROUP BY oh.business_date
),
business_date_range AS (
    SELECT
        MIN(oh.business_date) AS min_business_date,
        MAX(oh.business_date) AS max_business_date
    FROM tbl_order_header AS oh
),
business_calendar AS (
    SELECT
        br.min_business_date AS business_date
    FROM business_date_range AS br
    WHERE br.min_business_date IS NOT NULL
    UNION ALL
    SELECT
        DATEADD(DAY, 1, bc.business_date)
    FROM business_calendar AS bc
    INNER JOIN business_date_range AS br
        ON bc.business_date < br.max_business_date
),
daily_sales_filled AS (
    SELECT
        bc.business_date,
        CAST(ISNULL(vod.daily_sales, CAST(0.00 AS DECIMAL(10,2))) AS DECIMAL(10,2)) AS daily_sales
    FROM business_calendar AS bc
    LEFT JOIN valid_order_daily AS vod
        ON bc.business_date = vod.business_date
),
daily_with_prev AS (
    SELECT
        dsf.business_date,
        dsf.daily_sales,
        LAG(dsf.daily_sales) OVER (ORDER BY dsf.business_date) AS prev_day_sales,
        LAG(dsf.business_date) OVER (ORDER BY dsf.business_date) AS prev_business_date
    FROM daily_sales_filled AS dsf
)
SELECT
    dwp.business_date,
    CAST(dwp.daily_sales AS DECIMAL(10,2)) AS daily_sales,
    CAST(dwp.prev_day_sales AS DECIMAL(10,2)) AS prev_day_sales,
    CASE
        WHEN dwp.prev_business_date IS NULL THEN NULL
        ELSE CAST(dwp.daily_sales - dwp.prev_day_sales AS DECIMAL(10,2))
    END AS day_over_day_change,
    CAST(
        SUM(dwp.daily_sales) OVER (
            ORDER BY dwp.business_date
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS DECIMAL(10,2)
    ) AS cumulative_sales
FROM daily_with_prev AS dwp
ORDER BY dwp.business_date ASC
OPTION (MAXRECURSION 0);
