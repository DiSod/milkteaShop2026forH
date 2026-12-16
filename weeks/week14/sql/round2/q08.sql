/* ============================================================
 * 题号：Q08 · 在售加料点单热度与收入（保零行）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH valid_topping_sales AS (
    SELECT
        od_topping.topping_id,
        SUM(od_topping.qty) AS total_qty,
        CAST(SUM(od_topping.qty * od_topping.unit_extra_price) AS DECIMAL(10,2)) AS total_income
    FROM tbl_order_detail_topping AS od_topping
    INNER JOIN tbl_order_detail AS od
        ON od.order_detail_id = od_topping.order_detail_id
    INNER JOIN tbl_order_header AS oh
        ON oh.order_id = od.order_id
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
    GROUP BY od_topping.topping_id
)
SELECT
    tp.topping_code,
    tp.topping_name,
    ISNULL(vts.total_qty, 0) AS total_qty,
    ISNULL(vts.total_income, CAST(0.00 AS DECIMAL(10,2))) AS total_income
FROM tbl_topping AS tp
LEFT JOIN valid_topping_sales AS vts
    ON vts.topping_id = tp.topping_id
WHERE tp.is_active = 1
ORDER BY total_qty DESC, tp.topping_code ASC;
