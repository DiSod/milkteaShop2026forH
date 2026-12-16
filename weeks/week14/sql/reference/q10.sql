/* ============================================================
 * 脚本：q10.sql
 * 用途：Q10 参考查询 —— 统计各优惠券模板的发放量、已用/未用数与优惠总额
 * 口径：LEFT JOIN 保留全部模板，优惠总额仅计入 D-口径有效订单
 * ============================================================ */
SELECT
    ct.template_code,
    ct.template_name,
    ct.source,
    COUNT(DISTINCT c.coupon_id) AS issued_cnt,
    COUNT(DISTINCT CASE WHEN c.status = 'USED' THEN c.coupon_id END) AS used_cnt,
    COUNT(DISTINCT CASE WHEN c.status = 'UNUSED' THEN c.coupon_id END) AS unused_cnt,
    ISNULL(
        SUM(
            CASE
                WHEN o.pay_status = 'SUCCESS' AND o.order_status <> 'CANCELLED'
                    THEN o.discount_amount
                ELSE CAST(0.00 AS DECIMAL(10,2))
            END
        ),
        CAST(0.00 AS DECIMAL(10,2))
    ) AS total_discount_amount
FROM tbl_coupon_template AS ct
LEFT JOIN tbl_coupon AS c
    ON ct.template_id = c.template_id
LEFT JOIN tbl_order_header AS o
    ON c.coupon_id = o.coupon_id
GROUP BY
    ct.template_code,
    ct.template_name,
    ct.source
ORDER BY ct.template_code ASC;
