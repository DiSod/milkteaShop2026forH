/* ============================================================
 * 题号：Q15 · 合作供应商采购履约与金额汇总（防采购单扇出）
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
WITH order_counts AS (
    SELECT
        supplier_id,
        COUNT(*) AS total_orders,
        SUM(CASE WHEN order_status = 'ACCEPTED' THEN 1 ELSE 0 END) AS accepted_orders,
        SUM(CASE WHEN order_status = 'PARTIAL' THEN 1 ELSE 0 END) AS partial_orders
    FROM tbl_purchase_order
    GROUP BY supplier_id
),
amount_sums AS (
    SELECT
        po.supplier_id,
        SUM(pod.qty_ordered * pod.unit_price) AS ordered_amount,
        SUM(pod.qty_received * pod.unit_price) AS received_amount
    FROM tbl_purchase_order AS po
    INNER JOIN tbl_purchase_order_detail AS pod
        ON pod.purchase_order_id = po.purchase_order_id
    GROUP BY po.supplier_id
)
SELECT
    s.supplier_code,
    s.supplier_name,
    ISNULL(oc.total_orders, 0) AS purchase_order_count,
    ISNULL(oc.accepted_orders, 0) AS accepted_order_count,
    ISNULL(oc.partial_orders, 0) AS partial_order_count,
    CAST(ROUND(ISNULL(a.ordered_amount, 0), 2) AS decimal(18, 2)) AS total_ordered_amount,
    CAST(ROUND(ISNULL(a.received_amount, 0), 2) AS decimal(18, 2)) AS total_received_amount
FROM tbl_supplier AS s
LEFT JOIN order_counts AS oc
    ON oc.supplier_id = s.supplier_id
LEFT JOIN amount_sums AS a
    ON a.supplier_id = s.supplier_id
WHERE s.is_active = 1
ORDER BY
    total_received_amount DESC,
    s.supplier_code ASC;
