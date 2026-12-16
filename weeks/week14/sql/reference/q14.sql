/* ============================================================
 * 脚本：q14.sql
 * 用途：Q14 参考查询 —— 有报损原料的库存流水核对（A6）及分项汇总
 * 口径：按 ingredient_id 聚合 tbl_stock_ledger，筛选 loss_qty > 0
 * ============================================================ */
WITH ledger_agg AS (
    SELECT
        sl.ingredient_id,
        SUM(sl.qty) AS ledger_sum,
        SUM(CASE WHEN sl.ledger_type IN ('PURCHASE_IN', 'CANCEL_BACK') THEN sl.qty ELSE 0 END) AS in_qty,
        SUM(CASE WHEN sl.ledger_type = 'SALES_USE' THEN -sl.qty ELSE 0 END) AS sales_use_qty,
        SUM(CASE WHEN sl.ledger_type = 'LOSS' THEN -sl.qty ELSE 0 END) AS loss_qty
    FROM tbl_stock_ledger AS sl
    GROUP BY sl.ingredient_id
)
SELECT
    i.ingredient_code,
    i.ingredient_name,
    i.qty_on_hand,
    la.ledger_sum,
    i.qty_on_hand - la.ledger_sum AS diff_qty,
    la.in_qty,
    la.sales_use_qty,
    la.loss_qty
FROM tbl_ingredient AS i
INNER JOIN ledger_agg AS la
    ON i.ingredient_id = la.ingredient_id
WHERE la.loss_qty > 0
ORDER BY
    la.loss_qty DESC,
    i.ingredient_code ASC;
