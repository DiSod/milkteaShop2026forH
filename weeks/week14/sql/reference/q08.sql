/* ============================================================
 * 脚本：q08.sql
 * 用途：Q08 参考查询 —— 统计所有在用加料的使用份数与加料收入
 * 口径：D-口径（CTE 预过滤有效加料明细，LEFT JOIN 保留 0 使用在用加料）
 * ============================================================ */
WITH valid_topping AS (
    SELECT
        odt.topping_id,
        odt.qty,
        odt.unit_extra_price
    FROM tbl_order_detail_topping AS odt
    INNER JOIN tbl_order_detail AS od
        ON odt.order_detail_id = od.order_detail_id
    INNER JOIN tbl_order_header AS o
        ON od.order_id = o.order_id
    WHERE o.pay_status = 'SUCCESS'
        AND o.order_status <> 'CANCELLED'
)
SELECT
    t.topping_code,
    t.topping_name,
    ISNULL(SUM(vt.qty), 0) AS total_servings,
    ISNULL(
        CAST(SUM(vt.qty * vt.unit_extra_price) AS DECIMAL(10,2)),
        CAST(0.00 AS DECIMAL(10,2))
    ) AS total_topping_revenue
FROM tbl_topping AS t
LEFT JOIN valid_topping AS vt
    ON t.topping_id = vt.topping_id
WHERE t.is_active = 1
GROUP BY
    t.topping_code,
    t.topping_name
ORDER BY
    total_servings DESC,
    t.topping_code ASC;
