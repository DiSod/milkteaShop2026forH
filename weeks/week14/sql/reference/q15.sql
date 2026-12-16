/* ============================================================
 * 脚本：q15.sql
 * 用途：Q15 参考查询 —— 在合作供应商的采购单履约与金额汇总
 * 口径：s.is_active = 1；PO 头计数与明细金额分别用独立 CTE 聚合，避免扇出放大
 * ============================================================ */
WITH po_header_agg AS (
    SELECT
        po.supplier_id,
        COUNT(*) AS po_cnt,
        SUM(CASE WHEN po.order_status = 'ACCEPTED' THEN 1 ELSE 0 END) AS accepted_cnt,
        SUM(CASE WHEN po.order_status = 'PARTIAL' THEN 1 ELSE 0 END) AS partial_cnt
    FROM tbl_purchase_order AS po
    GROUP BY po.supplier_id
),
po_detail_agg AS (
    SELECT
        po.supplier_id,
        CAST(SUM(pod.qty_ordered * pod.unit_price) AS DECIMAL(10,2)) AS total_ordered_amount,
        CAST(SUM(pod.qty_received * pod.unit_price) AS DECIMAL(10,2)) AS total_received_amount
    FROM tbl_purchase_order AS po
    INNER JOIN tbl_purchase_order_detail AS pod
        ON po.purchase_order_id = pod.purchase_order_id
    GROUP BY po.supplier_id
)
SELECT
    s.supplier_code,
    s.supplier_name,
    ISNULL(ph.po_cnt, 0) AS po_cnt,
    ISNULL(ph.accepted_cnt, 0) AS accepted_cnt,
    ISNULL(ph.partial_cnt, 0) AS partial_cnt,
    ISNULL(pd.total_ordered_amount, CAST(0.00 AS DECIMAL(10,2))) AS total_ordered_amount,
    ISNULL(pd.total_received_amount, CAST(0.00 AS DECIMAL(10,2))) AS total_received_amount
FROM tbl_supplier AS s
LEFT JOIN po_header_agg AS ph
    ON s.supplier_id = ph.supplier_id
LEFT JOIN po_detail_agg AS pd
    ON s.supplier_id = pd.supplier_id
WHERE s.is_active = 1
ORDER BY
    total_received_amount DESC,
    s.supplier_code ASC;
