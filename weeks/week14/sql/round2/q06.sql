/* ============================================================
 * 题号：Q06 · 各启用商品类别销售结构（保零行）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_product_sales AS (
    SELECT
        order_detail.product_id,
        SUM(order_detail.qty) AS total_cups,
        CAST(SUM(order_detail.subtotal) AS DECIMAL(10,2)) AS subtotal_amount
    FROM tbl_order_detail AS order_detail
    INNER JOIN tbl_order_header AS order_header
        ON order_detail.order_id = order_header.order_id
    WHERE order_header.pay_status = 'SUCCESS'
      AND order_header.order_status <> 'CANCELLED'
    GROUP BY order_detail.product_id
)
SELECT
    product_category.category_code,
    product_category.category_name,
    ISNULL(SUM(product_sales.total_cups), 0) AS total_cups,
    CAST(
        ISNULL(
            SUM(product_sales.subtotal_amount),
            CAST(0.00 AS DECIMAL(10,2))
        ) AS DECIMAL(10,2)
    ) AS subtotal_amount
FROM tbl_product_category AS product_category
LEFT JOIN tbl_product AS product
    ON product_category.category_id = product.category_id
LEFT JOIN valid_product_sales AS product_sales
    ON product.product_id = product_sales.product_id
WHERE product_category.is_active = 1
GROUP BY
    product_category.category_code,
    product_category.category_name
ORDER BY
    subtotal_amount DESC,
    product_category.category_code ASC;
