/* ============================================================
 * 题号：Q14 · 报损原料库存账实核对（不变量 A6）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH stock_ledger_agg AS (
    SELECT
        ingredient_id,
        CAST(SUM(qty) AS DECIMAL(12,3)) AS ledger_total_qty,
        CAST(
            SUM(
                CASE
                    WHEN ledger_type IN ('PURCHASE_IN', 'CANCEL_BACK') THEN qty
                    ELSE CAST(0.000 AS DECIMAL(12,3))
                END
            ) AS DECIMAL(12,3)
        ) AS inbound_qty,
        CAST(
            SUM(
                CASE
                    WHEN ledger_type = 'SALES_USE' THEN ABS(qty)
                    ELSE CAST(0.000 AS DECIMAL(12,3))
                END
            ) AS DECIMAL(12,3)
        ) AS sales_use_qty,
        CAST(
            SUM(
                CASE
                    WHEN ledger_type = 'LOSS' THEN ABS(qty)
                    ELSE CAST(0.000 AS DECIMAL(12,3))
                END
            ) AS DECIMAL(12,3)
        ) AS loss_qty
    FROM tbl_stock_ledger
    GROUP BY ingredient_id
)
SELECT
    ingredient.ingredient_code,
    ingredient.ingredient_name,
    CAST(ingredient.qty_on_hand AS DECIMAL(12,3)) AS qty_on_hand,
    stock_agg.ledger_total_qty,
    CAST(ingredient.qty_on_hand - stock_agg.ledger_total_qty AS DECIMAL(12,3)) AS diff_qty,
    stock_agg.inbound_qty,
    stock_agg.sales_use_qty,
    stock_agg.loss_qty
FROM tbl_ingredient AS ingredient
INNER JOIN stock_ledger_agg AS stock_agg
    ON ingredient.ingredient_id = stock_agg.ingredient_id
WHERE stock_agg.loss_qty > 0
ORDER BY stock_agg.loss_qty DESC, ingredient.ingredient_code ASC;
