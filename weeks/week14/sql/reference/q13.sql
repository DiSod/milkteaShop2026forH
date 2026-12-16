/* ============================================================
 * 脚本：q13.sql
 * 用途：Q13 参考查询 —— 各类别有效销售额排名前 2 位的商品
 * 口径：D-口径 + ROW_NUMBER() OVER (PARTITION BY category_id ...)
 * ============================================================ */
WITH product_sales AS (
    SELECT
        c.category_id,
        c.category_code,
        c.category_name,
        p.product_code,
        p.product_name,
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
        c.category_id,
        c.category_code,
        c.category_name,
        p.product_code,
        p.product_name
),
ranked_products AS (
    SELECT
        ps.category_code,
        ps.category_name,
        ROW_NUMBER() OVER (
            PARTITION BY ps.category_id
            ORDER BY ps.total_subtotal DESC, ps.product_code ASC
        ) AS category_rank,
        ps.product_code,
        ps.product_name,
        ps.total_subtotal
    FROM product_sales AS ps
)
SELECT
    rp.category_code,
    rp.category_name,
    rp.category_rank,
    rp.product_code,
    rp.product_name,
    rp.total_subtotal
FROM ranked_products AS rp
WHERE rp.category_rank <= 2
ORDER BY
    rp.category_code ASC,
    rp.category_rank ASC;
