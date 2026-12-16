/* ============================================================
 * 题号：Q04 · 有效订单支付方式分布
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    pay_method,
    COUNT(DISTINCT order_id) AS order_count,
    SUM(amount_paid) AS total_amount_paid,
    CAST(ROUND(AVG(amount_paid), 2) AS DECIMAL(10, 2)) AS avg_amount_paid
FROM tbl_order_header
WHERE pay_status = 'SUCCESS'
  AND order_status <> 'CANCELLED'
GROUP BY pay_method
ORDER BY total_amount_paid DESC, pay_method ASC;
