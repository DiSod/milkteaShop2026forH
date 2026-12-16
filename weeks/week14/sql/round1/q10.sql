/* ============================================================
 * 题号：Q10 · 优惠券模板发放与核销效果
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_order_coupon_discount AS (
    SELECT
        coupon_id,
        SUM(discount_amount) AS discount_amount
    FROM tbl_order_header
    WHERE pay_status = 'SUCCESS'
      AND order_status <> 'CANCELLED'
      AND coupon_id IS NOT NULL
    GROUP BY coupon_id
)
SELECT
    ct.template_code,
    ct.template_name,
    ct.source,
    COUNT(c.coupon_id) AS issued_count,
    SUM(CASE WHEN c.status = 'USED' THEN 1 ELSE 0 END) AS used_count,
    SUM(CASE WHEN c.status = 'UNUSED' THEN 1 ELSE 0 END) AS unused_count,
    COALESCE(SUM(vod.discount_amount), 0) AS total_discount_amount
FROM tbl_coupon_template AS ct
LEFT JOIN tbl_coupon AS c
    ON c.template_id = ct.template_id
LEFT JOIN valid_order_coupon_discount AS vod
    ON vod.coupon_id = c.coupon_id
GROUP BY
    ct.template_id,
    ct.template_code,
    ct.template_name,
    ct.source
ORDER BY ct.template_code ASC;
