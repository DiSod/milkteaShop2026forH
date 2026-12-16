/* ============================================================
 * 脚本：q02.sql
 * 用途：Q02 参考查询 —— 查询低于补货点的在用原料及建议补货量
 * 口径：is_active = 1 AND qty_on_hand < reorder_point
 * ============================================================ */
SELECT
    i.ingredient_code,
    i.ingredient_name,
    i.qty_on_hand,
    i.reorder_point,
    i.target_level,
    CAST(i.target_level - i.qty_on_hand AS DECIMAL(12,3)) AS suggest_replenish_qty
FROM tbl_ingredient AS i
WHERE i.is_active = 1
    AND i.qty_on_hand < i.reorder_point
ORDER BY
    suggest_replenish_qty DESC,
    i.ingredient_code ASC;
