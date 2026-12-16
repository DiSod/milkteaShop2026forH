/* ============================================================
 * 题号：Q07 · 有效订单畅销商品 Top 5
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_order_details AS (
    SELECT
        od.product_id,
        od.qty,
        od.subtotal
    FROM tbl_order_detail AS od
    INNER JOIN tbl_order_header AS oh
        ON od.order_id = oh.order_id
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
),
product_sales AS (
    SELECT
        p.product_code,
        p.product_name,
        pc.category_name,
        CAST(SUM(vod.qty) AS INT) AS total_cups,
        CAST(SUM(vod.subtotal) AS DECIMAL(10,2)) AS total_subtotal
    FROM tbl_product AS p
    INNER JOIN tbl_product_category AS pc
        ON p.category_id = pc.category_id
    INNER JOIN valid_order_details AS vod
        ON p.product_id = vod.product_id
    GROUP BY
        p.product_code,
        p.product_name,
        pc.category_name
)
SELECT TOP (5)
    product_code,
    product_name,
    category_name,
    total_cups,
    total_subtotal
FROM product_sales
ORDER BY
    total_cups DESC,
    total_subtotal DESC,
    product_code ASC;
