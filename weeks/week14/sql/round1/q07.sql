/* ============================================================
 * 题号：Q07 · 有效订单畅销商品 Top 5
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT TOP (5)
    p.product_code AS [商品编码],
    p.product_name AS [商品名称],
    pc.category_name AS [所属类别名称],
    SUM(od.qty) AS [总杯数],
    SUM(od.subtotal) AS [明细小计总额]
FROM tbl_order_detail AS od
INNER JOIN tbl_order_header AS oh
    ON oh.order_id = od.order_id
INNER JOIN tbl_product AS p
    ON p.product_id = od.product_id
INNER JOIN tbl_product_category AS pc
    ON pc.category_id = p.category_id
WHERE oh.pay_status = 'SUCCESS'
  AND oh.order_status <> 'CANCELLED'
GROUP BY
    p.product_code,
    p.product_name,
    pc.category_name
ORDER BY
    [总杯数] DESC,
    [明细小计总额] DESC,
    [商品编码] ASC;
