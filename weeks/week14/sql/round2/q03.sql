/* ============================================================
 * 题号：Q03 · 营业日有效销售额（D 口径）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH date_range AS (
    SELECT d.business_date
    FROM (
        VALUES
            (CAST('2026-09-17' AS DATE)),
            (CAST('2026-09-18' AS DATE)),
            (CAST('2026-09-19' AS DATE)),
            (CAST('2026-09-20' AS DATE)),
            (CAST('2026-09-21' AS DATE)),
            (CAST('2026-09-22' AS DATE)),
            (CAST('2026-09-23' AS DATE))
    ) AS d(business_date)
),
valid_orders AS (
    SELECT
        oh.business_date,
        COUNT(DISTINCT oh.order_id) AS valid_order_cnt,
        CAST(SUM(oh.amount_paid) AS DECIMAL(10,2)) AS total_sales
    FROM tbl_order_header AS oh
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
      AND oh.business_date BETWEEN CAST('2026-09-17' AS DATE) AND CAST('2026-09-23' AS DATE)
    GROUP BY oh.business_date
)
SELECT
    dr.business_date,
    ISNULL(vo.valid_order_cnt, 0) AS valid_order_cnt,
    ISNULL(vo.total_sales, CAST(0.00 AS DECIMAL(10,2))) AS total_sales
FROM date_range AS dr
LEFT JOIN valid_orders AS vo
    ON dr.business_date = vo.business_date
ORDER BY dr.business_date ASC;
