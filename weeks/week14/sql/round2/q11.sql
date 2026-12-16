/* ============================================================
 * 题号：Q11 · 高价值会员消费与用券画像 Top 10（防头明细扇出）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_orders AS (
    SELECT
        order_header.order_id,
        order_header.member_id,
        order_header.amount_paid,
        order_header.coupon_id
    FROM tbl_order_header AS order_header
    WHERE order_header.pay_status = 'SUCCESS'
      AND order_header.order_status <> 'CANCELLED'
      AND order_header.member_id IS NOT NULL
),
order_cups AS (
    SELECT
        order_detail.order_id,
        SUM(order_detail.qty) AS total_cups
    FROM tbl_order_detail AS order_detail
    INNER JOIN valid_orders AS valid_order
        ON valid_order.order_id = order_detail.order_id
    GROUP BY order_detail.order_id
)
SELECT TOP (10)
    member_info.member_code,
    member_info.member_name,
    COUNT(DISTINCT valid_order.order_id) AS valid_order_cnt,
    ISNULL(SUM(cup_summary.total_cups), 0) AS total_cup_cnt,
    CAST(SUM(valid_order.amount_paid) AS DECIMAL(10,2)) AS total_paid_amount,
    SUM(CASE WHEN valid_order.coupon_id IS NOT NULL THEN 1 ELSE 0 END) AS coupon_use_cnt
FROM valid_orders AS valid_order
INNER JOIN tbl_member AS member_info
    ON member_info.member_id = valid_order.member_id
LEFT JOIN order_cups AS cup_summary
    ON cup_summary.order_id = valid_order.order_id
GROUP BY
    member_info.member_code,
    member_info.member_name
ORDER BY
    total_paid_amount DESC,
    member_info.member_code ASC;
