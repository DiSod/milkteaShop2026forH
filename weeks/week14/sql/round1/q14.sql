/* ============================================================
 * 题号：Q14 · 报损原料库存账实核对（不变量 A6）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT
    i.ingredient_code AS [原料编码],
    i.ingredient_name AS [原料名称],
    i.qty_on_hand AS [当前结存],
    SUM(sl.qty) AS [流水总和],
    i.qty_on_hand - SUM(sl.qty) AS [账实差额],
    SUM(CASE WHEN sl.ledger_type IN ('PURCHASE_IN', 'CANCEL_BACK') THEN sl.qty ELSE 0 END) AS [入库总量],
    SUM(CASE WHEN sl.ledger_type = 'SALES_USE' THEN -sl.qty ELSE 0 END) AS [销售耗用量],
    SUM(CASE WHEN sl.ledger_type = 'LOSS' THEN -sl.qty ELSE 0 END) AS [报损量]
FROM tbl_ingredient AS i
JOIN tbl_stock_ledger AS sl
    ON sl.ingredient_id = i.ingredient_id
GROUP BY
    i.ingredient_id,
    i.ingredient_code,
    i.ingredient_name,
    i.qty_on_hand
HAVING SUM(CASE WHEN sl.ledger_type = 'LOSS' THEN -sl.qty ELSE 0 END) > 0
ORDER BY
    [报损量] DESC,
    [原料编码] ASC;
