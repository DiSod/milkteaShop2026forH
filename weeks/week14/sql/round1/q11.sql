/* ============================================================
 * 题号：Q11 · 高价值会员消费与用券画像 Top 10（防头明细扇出）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_orders AS (
    SELECT
        oh.order_id,
        oh.member_id,
        oh.amount_paid,
        oh.coupon_id
    FROM tbl_order_header AS oh
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
      AND oh.member_id IS NOT NULL
),
order_cups AS (
    SELECT
        vo.order_id,
        SUM(od.qty) AS cups
    FROM valid_orders AS vo
    INNER JOIN tbl_order_detail AS od
        ON od.order_id = vo.order_id
    GROUP BY vo.order_id
)
SELECT TOP (10)
    m.member_code AS [会员号],
    m.member_name AS [会员姓名],
    COUNT(vo.order_id) AS [有效订单数],
    COALESCE(SUM(oc.cups), 0) AS [消费总杯数],
    SUM(vo.amount_paid) AS [有效实付总额],
    COUNT(vo.coupon_id) AS [使用优惠券次数]
FROM valid_orders AS vo
INNER JOIN tbl_member AS m
    ON m.member_id = vo.member_id
LEFT JOIN order_cups AS oc
    ON oc.order_id = vo.order_id
GROUP BY
    m.member_id,
    m.member_code,
    m.member_name
ORDER BY
    [有效实付总额] DESC,
    [会员号] ASC;
