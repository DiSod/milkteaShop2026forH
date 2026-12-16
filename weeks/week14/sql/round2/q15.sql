/* ============================================================
 * 题号：Q15 · 合作供应商采购履约与金额汇总（防采购单扇出）
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH purchase_detail_amount AS (
    SELECT
        purchase_order_id,
        SUM(qty_ordered * unit_price) AS ordered_amount,
        SUM(qty_received * unit_price) AS received_amount
    FROM tbl_purchase_order_detail
    GROUP BY purchase_order_id
)
SELECT
    s.supplier_code,
    s.supplier_name,
    COUNT(DISTINCT po.purchase_order_id) AS purchase_order_cnt,
    COUNT(DISTINCT CASE WHEN po.order_status = 'ACCEPTED' THEN po.purchase_order_id END) AS accepted_order_cnt,
    COUNT(DISTINCT CASE WHEN po.order_status = 'PARTIAL' THEN po.purchase_order_id END) AS partial_order_cnt,
    COALESCE(CAST(SUM(da.ordered_amount) AS DECIMAL(10,2)), CAST(0.00 AS DECIMAL(10,2))) AS total_ordered_amount,
    COALESCE(CAST(SUM(da.received_amount) AS DECIMAL(10,2)), CAST(0.00 AS DECIMAL(10,2))) AS total_received_amount
FROM tbl_supplier AS s
LEFT JOIN tbl_purchase_order AS po
    ON s.supplier_id = po.supplier_id
LEFT JOIN purchase_detail_amount AS da
    ON po.purchase_order_id = da.purchase_order_id
WHERE s.is_active = 1
GROUP BY
    s.supplier_code,
    s.supplier_name
ORDER BY
    total_received_amount DESC,
    s.supplier_code ASC;
