/* ============================================================
 * 题号：Q03 · 营业日有效销售额（D 口径）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    business_date,
    COUNT(DISTINCT order_id) AS valid_order_count,
    SUM(amount_paid) AS valid_sales_amount
FROM tbl_order_header
WHERE business_date BETWEEN '2026-09-17' AND '2026-09-23'
  AND pay_status = 'SUCCESS'
  AND order_status <> 'CANCELLED'
GROUP BY business_date
ORDER BY business_date ASC;
