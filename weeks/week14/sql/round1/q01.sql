/* ============================================================
 * 题号：Q01 · 在售商品价格目录
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    product_code,
    product_name,
    base_price
FROM tbl_product
WHERE product_status = 'ON_SALE'
ORDER BY
    base_price DESC,
    product_code ASC;
