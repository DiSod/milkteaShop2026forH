/* ============================================================
 * 脚本：q03.sql
 * 用途：Q03 参考查询 —— 统计 2026-09-17 至 2026-09-23 每日有效订单数与销售额
 * 口径：D-口径（pay_status = 'SUCCESS' AND order_status <> 'CANCELLED'）
 * ============================================================ */
SELECT
    o.business_date,
    COUNT(*) AS order_cnt,
    SUM(o.amount_paid) AS total_sales
FROM tbl_order_header AS o
WHERE o.pay_status = 'SUCCESS'
    AND o.order_status <> 'CANCELLED'
    AND o.business_date BETWEEN '2026-09-17' AND '2026-09-23'
GROUP BY o.business_date
ORDER BY o.business_date ASC;
