/* ============================================================
 * 题号：Q01 · 在售商品价格目录
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    product_code,
    product_name,
    CAST(base_price AS DECIMAL(10,2)) AS base_price
FROM tbl_product
WHERE product_status = 'ON_SALE'
ORDER BY base_price DESC, product_code ASC;
