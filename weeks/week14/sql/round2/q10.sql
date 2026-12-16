/* ============================================================
 * 题号：Q10 · 优惠券模板发放与核销效果
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_order_discount AS (
    SELECT
        oh.coupon_id,
        SUM(oh.discount_amount) AS discount_amount
    FROM tbl_order_header AS oh
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
      AND oh.coupon_id IS NOT NULL
    GROUP BY oh.coupon_id
)
SELECT
    ct.template_code,
    ct.template_name,
    ct.source,
    COUNT(c.coupon_id) AS issued_coupon_cnt,
    COUNT(CASE WHEN c.status = 'USED' THEN 1 END) AS used_coupon_cnt,
    COUNT(CASE WHEN c.status = 'UNUSED' THEN 1 END) AS unused_coupon_cnt,
    CAST(
        ISNULL(
            SUM(vod.discount_amount),
            CAST(0.00 AS DECIMAL(10,2))
        ) AS DECIMAL(10,2)
    ) AS total_discount_amount
FROM tbl_coupon_template AS ct
LEFT JOIN tbl_coupon AS c
    ON c.template_id = ct.template_id
LEFT JOIN valid_order_discount AS vod
    ON vod.coupon_id = c.coupon_id
GROUP BY
    ct.template_id,
    ct.template_code,
    ct.template_name,
    ct.source
ORDER BY ct.template_code ASC;
