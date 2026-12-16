/* ============================================================
 * 脚本：q06.sql
 * 用途：Q06 参考查询 —— 按商品类别统计在用类别的销量（杯数）与销售金额
 * 口径：D-口径（CTE 预过滤有效明细，LEFT JOIN 保留 0 销量在用类别）
 * ============================================================ */
WITH valid_order_detail AS (
    SELECT
        p.category_id,
        od.qty,
        od.subtotal
    FROM tbl_order_detail AS od
    INNER JOIN tbl_order_header AS o
        ON od.order_id = o.order_id
    INNER JOIN tbl_product AS p
        ON od.product_id = p.product_id
    WHERE o.pay_status = 'SUCCESS'
        AND o.order_status <> 'CANCELLED'
)
SELECT
    c.category_code,
    c.category_name,
    ISNULL(SUM(vod.qty), 0) AS total_cups,
    ISNULL(SUM(vod.subtotal), CAST(0.00 AS DECIMAL(10,2))) AS total_subtotal
FROM tbl_product_category AS c
LEFT JOIN valid_order_detail AS vod
    ON c.category_id = vod.category_id
WHERE c.is_active = 1
GROUP BY
    c.category_code,
    c.category_name
ORDER BY
    total_subtotal DESC,
    c.category_code ASC;
