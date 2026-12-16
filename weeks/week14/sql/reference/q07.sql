/* ============================================================
 * 脚本：q07.sql
 * 用途：Q07 参考查询 —— 查询有效订单总杯数排名前 5 的商品
 * 口径：D-口径（pay_status = 'SUCCESS' AND order_status <> 'CANCELLED'）
 * ============================================================ */
SELECT TOP (5)
    p.product_code,
    p.product_name,
    c.category_name,
    SUM(od.qty) AS total_cups,
    SUM(od.subtotal) AS total_subtotal
FROM tbl_order_detail AS od
INNER JOIN tbl_order_header AS o
    ON od.order_id = o.order_id
INNER JOIN tbl_product AS p
    ON od.product_id = p.product_id
INNER JOIN tbl_product_category AS c
    ON p.category_id = c.category_id
WHERE o.pay_status = 'SUCCESS'
    AND o.order_status <> 'CANCELLED'
GROUP BY
    p.product_code,
    p.product_name,
    c.category_name
ORDER BY
    total_cups DESC,
    total_subtotal DESC,
    p.product_code ASC;
