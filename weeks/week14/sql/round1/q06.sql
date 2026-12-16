/* ============================================================
 * 题号：Q06 · 各启用商品类别销售结构（保零行）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH CategorySales AS (
    SELECT
        p.category_id,
        SUM(od.qty) AS total_cups,
        SUM(od.subtotal) AS total_subtotal
    FROM tbl_order_detail AS od
    INNER JOIN tbl_order_header AS oh
        ON oh.order_id = od.order_id
       AND oh.pay_status = 'SUCCESS'
       AND oh.order_status <> 'CANCELLED'
    INNER JOIN tbl_product AS p
        ON p.product_id = od.product_id
    GROUP BY
        p.category_id
)
SELECT
    pc.category_code,
    pc.category_name,
    COALESCE(cs.total_cups, 0) AS total_cups,
    COALESCE(cs.total_subtotal, 0.00) AS total_subtotal
FROM tbl_product_category AS pc
LEFT JOIN CategorySales AS cs
    ON cs.category_id = pc.category_id
WHERE pc.is_active = 1
ORDER BY
    total_subtotal DESC,
    pc.category_code ASC;
