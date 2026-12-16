/* ============================================================
 * 题号：Q02 · 低库存启用原料补货预警
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    ingredient_code,
    ingredient_name,
    qty_on_hand,
    reorder_point,
    target_level,
    CAST(target_level - qty_on_hand AS DECIMAL(12,3)) AS suggest_replenish_qty
FROM tbl_ingredient
WHERE is_active = 1
  AND qty_on_hand < reorder_point
ORDER BY suggest_replenish_qty DESC, ingredient_code ASC;
