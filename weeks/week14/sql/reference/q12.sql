/* ============================================================
 * 脚本：q12.sql
 * 用途：Q12 参考查询 —— 每日有效销售额、前一日销售额、日环比增量与累计销售额
 * 口径：D-口径 + 窗口函数（LAG 与累计 SUM）
 * ============================================================ */
WITH daily_sales_cte AS (
    SELECT
        o.business_date,
        SUM(o.amount_paid) AS daily_sales
    FROM tbl_order_header AS o
    WHERE o.pay_status = 'SUCCESS'
        AND o.order_status <> 'CANCELLED'
    GROUP BY o.business_date
)
SELECT
    ds.business_date,
    ds.daily_sales,
    LAG(ds.daily_sales) OVER (ORDER BY ds.business_date) AS prev_day_sales,
    ds.daily_sales - LAG(ds.daily_sales) OVER (ORDER BY ds.business_date) AS dod_diff,
    SUM(ds.daily_sales) OVER (
        ORDER BY ds.business_date
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS cumulative_sales
FROM daily_sales_cte AS ds
ORDER BY ds.business_date ASC;
