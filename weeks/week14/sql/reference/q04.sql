/* ============================================================
 * 脚本：q04.sql
 * 用途：Q04 参考查询 —— 按支付方式统计有效订单数、销售额与客单价
 * 口径：D-口径（pay_status = 'SUCCESS' AND order_status <> 'CANCELLED'）
 * ============================================================ */
SELECT
    o.pay_method,
    COUNT(*) AS order_cnt,
    SUM(o.amount_paid) AS total_sales,
    CAST(AVG(o.amount_paid) AS DECIMAL(10,2)) AS avg_order_amount
FROM tbl_order_header AS o
WHERE o.pay_status = 'SUCCESS'
    AND o.order_status <> 'CANCELLED'
GROUP BY o.pay_method
ORDER BY
    total_sales DESC,
    o.pay_method ASC;
