/* ============================================================
 * 脚本：q09.sql
 * 用途：Q09 参考查询 —— 对比会员单与游客单的订单数、销售额、客单价与优惠额
 * 口径：D-口径（pay_status = 'SUCCESS' AND order_status <> 'CANCELLED'）
 * ============================================================ */
SELECT
    CASE
        WHEN o.member_id IS NULL THEN N'游客单'
        ELSE N'会员单'
    END AS customer_type,
    COUNT(*) AS order_cnt,
    SUM(o.amount_paid) AS total_sales,
    CAST(AVG(o.amount_paid) AS DECIMAL(10,2)) AS avg_order_amount,
    SUM(o.discount_amount) AS total_discount
FROM tbl_order_header AS o
WHERE o.pay_status = 'SUCCESS'
    AND o.order_status <> 'CANCELLED'
GROUP BY
    CASE
        WHEN o.member_id IS NULL THEN N'游客单'
        ELSE N'会员单'
    END
ORDER BY total_sales DESC;
