/* ============================================================
 * 题号：Q09 · 会员单与游客单消费对比
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    CASE
        WHEN member_id IS NOT NULL THEN N'会员单'
        ELSE N'游客单'
    END AS customer_type,
    COUNT(DISTINCT order_id) AS order_count,
    SUM(amount_paid) AS total_paid,
    CAST(ROUND(AVG(amount_paid), 2) AS decimal(10,2)) AS avg_paid,
    SUM(discount_amount) AS total_discount
FROM tbl_order_header
WHERE pay_status = 'SUCCESS'
  AND order_status <> 'CANCELLED'
GROUP BY
    CASE
        WHEN member_id IS NOT NULL THEN N'会员单'
        ELSE N'游客单'
    END
ORDER BY total_paid DESC;
