/* ============================================================
 * 脚本：q11.sql
 * 用途：Q11 参考查询 —— 统计有效消费排名前 10 位的会员（订单数、杯数、实付、用券数）
 * 口径：D-口径；CTE 先按 order_id 聚合明细杯数，避免头表与明细表扇出放大
 * ============================================================ */
WITH order_cups_cte AS (
    SELECT
        od.order_id,
        SUM(od.qty) AS order_cups
    FROM tbl_order_detail AS od
    GROUP BY od.order_id
)
SELECT TOP (10)
    m.member_code,
    m.member_name,
    COUNT(*) AS order_cnt,
    SUM(d.order_cups) AS total_cups,
    SUM(o.amount_paid) AS total_paid,
    COUNT(o.coupon_id) AS coupon_used_cnt
FROM tbl_order_header AS o
INNER JOIN tbl_member AS m
    ON o.member_id = m.member_id
INNER JOIN order_cups_cte AS d
    ON o.order_id = d.order_id
WHERE o.pay_status = 'SUCCESS'
    AND o.order_status <> 'CANCELLED'
GROUP BY
    m.member_code,
    m.member_name
ORDER BY
    total_paid DESC,
    m.member_code ASC;
