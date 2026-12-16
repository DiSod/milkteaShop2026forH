/* ============================================================
 * 题号：Q13 · 各商品类别销售额 Top 2 商品（分组窗口排名）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_order_details AS (
    SELECT
        p.category_id,
        p.product_id,
        od.subtotal
    FROM tbl_order_detail AS od
    INNER JOIN tbl_order_header AS oh
        ON od.order_id = oh.order_id
    INNER JOIN tbl_product AS p
        ON od.product_id = p.product_id
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
),
category_product_sales AS (
    SELECT
        pc.category_code,
        pc.category_name,
        p.product_code,
        p.product_name,
        CAST(SUM(vod.subtotal) AS DECIMAL(10,2)) AS detail_subtotal_total
    FROM valid_order_details AS vod
    INNER JOIN tbl_product AS p
        ON vod.product_id = p.product_id
    INNER JOIN tbl_product_category AS pc
        ON vod.category_id = pc.category_id
    GROUP BY
        pc.category_code,
        pc.category_name,
        p.product_code,
        p.product_name
),
ranked_products AS (
    SELECT
        category_code,
        category_name,
        ROW_NUMBER() OVER (
            PARTITION BY category_code
            ORDER BY detail_subtotal_total DESC, product_code ASC
        ) AS rank_in_category,
        product_code,
        product_name,
        detail_subtotal_total
    FROM category_product_sales
)
SELECT
    category_code,
    category_name,
    rank_in_category,
    product_code,
    product_name,
    detail_subtotal_total
FROM ranked_products
WHERE rank_in_category <= 2
ORDER BY
    category_code ASC,
    rank_in_category ASC;
