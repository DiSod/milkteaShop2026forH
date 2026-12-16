/* ============================================================
 * 题号：Q04 · 有效订单支付方式分布
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    order_header.pay_method,
    COUNT(DISTINCT order_header.order_id) AS order_cnt,
    CAST(SUM(order_header.amount_paid) AS DECIMAL(10,2)) AS total_sales,
    CAST(
        SUM(order_header.amount_paid) / COUNT(DISTINCT order_header.order_id)
        AS DECIMAL(10,2)
    ) AS avg_paid
FROM tbl_order_header AS order_header
WHERE order_header.pay_status = 'SUCCESS'
  AND order_header.order_status <> 'CANCELLED'
GROUP BY
    order_header.pay_method
ORDER BY
    total_sales DESC,
    order_header.pay_method ASC;
