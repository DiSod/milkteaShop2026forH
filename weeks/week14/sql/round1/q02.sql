/* ============================================================
 * 题号：Q02 · 低库存启用原料补货预警
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    ingredient_code AS [原料编码],
    ingredient_name AS [原料名称],
    qty_on_hand AS [当前结存],
    reorder_point AS [补货点],
    target_level AS [目标库存],
    CAST(target_level - qty_on_hand AS DECIMAL(12,3)) AS [建议补货量]
FROM tbl_ingredient
WHERE is_active = 1
  AND qty_on_hand < reorder_point
ORDER BY [建议补货量] DESC, ingredient_code ASC;
