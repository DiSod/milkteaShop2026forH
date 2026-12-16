/* ============================================================
 * 题号：Q13 · 各商品类别销售额 Top 2 商品（分组窗口排名）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH ProductSales AS (
    SELECT
        c.category_id,
        c.category_code,
        c.category_name,
        p.product_id,
        p.product_code,
        p.product_name,
        SUM(d.subtotal) AS total_subtotal
    FROM tbl_order_header AS h
    INNER JOIN tbl_order_detail AS d
        ON d.order_id = h.order_id
    INNER JOIN tbl_product AS p
        ON p.product_id = d.product_id
    INNER JOIN tbl_product_category AS c
        ON c.category_id = p.category_id
    WHERE h.pay_status = 'SUCCESS'
      AND h.order_status <> 'CANCELLED'
    GROUP BY
        c.category_id,
        c.category_code,
        c.category_name,
        p.product_id,
        p.product_code,
        p.product_name
),
RankedProductSales AS (
    SELECT
        category_code,
        category_name,
        product_code,
        product_name,
        total_subtotal,
        ROW_NUMBER() OVER (
            PARTITION BY category_id
            ORDER BY total_subtotal DESC, product_code ASC
        ) AS category_rank
    FROM ProductSales
)
SELECT
    category_code,
    category_name,
    category_rank,
    product_code,
    product_name,
    total_subtotal
FROM RankedProductSales
WHERE category_rank <= 2
ORDER BY
    category_code ASC,
    category_rank ASC;
