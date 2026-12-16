/* ============================================================
 * 题号：Q12 · 每日销售额环比与 7 日累计（窗口函数）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH daily_sales AS (
    SELECT
        business_date,
        SUM(amount_paid) AS daily_sales_amount
    FROM tbl_order_header
    WHERE pay_status = 'SUCCESS'
      AND order_status <> 'CANCELLED'
    GROUP BY business_date
)
SELECT
    business_date,
    daily_sales_amount,
    LAG(daily_sales_amount) OVER (ORDER BY business_date) AS previous_day_sales_amount,
    daily_sales_amount - LAG(daily_sales_amount) OVER (ORDER BY business_date) AS day_over_day_change_amount,
    SUM(daily_sales_amount) OVER (
        ORDER BY business_date
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS cumulative_sales_amount
FROM daily_sales
ORDER BY business_date;
