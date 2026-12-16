/* ============================================================
 * 题号：Q09 · 会员单与游客单消费对比
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    CASE
        WHEN order_header.member_id IS NOT NULL THEN N'会员单'
        ELSE N'游客单'
    END AS customer_type,
    COUNT(DISTINCT order_header.order_id) AS order_cnt,
    CAST(SUM(order_header.amount_paid) AS DECIMAL(10,2)) AS total_paid,
    CAST(
        SUM(order_header.amount_paid) / NULLIF(COUNT(DISTINCT order_header.order_id), 0)
        AS DECIMAL(10,2)
    ) AS avg_paid,
    CAST(SUM(order_header.discount_amount) AS DECIMAL(10,2)) AS total_discount
FROM tbl_order_header AS order_header
WHERE order_header.pay_status = 'SUCCESS'
  AND order_header.order_status <> 'CANCELLED'
GROUP BY
    CASE
        WHEN order_header.member_id IS NOT NULL THEN N'会员单'
        ELSE N'游客单'
    END
ORDER BY total_paid DESC;
