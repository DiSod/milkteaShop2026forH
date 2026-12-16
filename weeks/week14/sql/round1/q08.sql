/* ============================================================
 * 题号：Q08 · 在售加料点单热度与收入（保零行）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH ValidToppingSales AS (
    SELECT
        odt.topping_id,
        SUM(odt.qty) AS total_qty,
        SUM(CAST(odt.qty AS decimal(18, 4)) * odt.unit_extra_price) AS total_income
    FROM tbl_order_detail_topping AS odt
    INNER JOIN tbl_order_detail AS od
        ON od.order_detail_id = odt.order_detail_id
    INNER JOIN tbl_order_header AS oh
        ON oh.order_id = od.order_id
    WHERE oh.pay_status = 'SUCCESS'
      AND oh.order_status <> 'CANCELLED'
    GROUP BY odt.topping_id
)
SELECT
    t.topping_code,
    t.topping_name,
    ISNULL(vts.total_qty, 0) AS total_qty,
    CAST(ROUND(ISNULL(vts.total_income, 0), 2) AS decimal(18, 2)) AS total_income
FROM tbl_topping AS t
LEFT JOIN ValidToppingSales AS vts
    ON vts.topping_id = t.topping_id
WHERE t.is_active = 1
ORDER BY total_qty DESC, t.topping_code ASC;
