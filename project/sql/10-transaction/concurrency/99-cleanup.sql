/* ============================================================================
   第 13 周 · 并发控制实验
   【清理】删除测试数据并复原结存
   ----------------------------------------------------------------------------
   前置：实验全部结束后执行；可重复执行
   隔离：无
   步骤：1) 删测试订单与其流水 2) 删测试补货单与其流水 3) 按 Σ流水 重算 P/Q 结存 4) 校验零漂移
   预期：订单数回到基线、结存漂移 0、P/Q 结存等于各自 Σ流水
   恢复：无需
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');

/* 删测试订单的流水（先流水后单据，避外键） */
DELETE l FROM tbl_stock_ledger l
JOIN tbl_order_header h ON h.order_id = l.order_id
WHERE h.order_no = 'CONC-TEST-ORDER';

DELETE d FROM tbl_order_detail d
JOIN tbl_order_header h ON h.order_id = d.order_id
WHERE h.order_no = 'CONC-TEST-ORDER';

DELETE FROM tbl_order_header WHERE order_no = 'CONC-TEST-ORDER';

/* 删测试补货单的流水与明细 */
DELETE l FROM tbl_stock_ledger l
JOIN tbl_purchase_order p ON p.purchase_order_id = l.purchase_order_id
WHERE p.purchase_no = 'CONC-TEST-PO';

DELETE d FROM tbl_purchase_order_detail d
JOIN tbl_purchase_order p ON p.purchase_order_id = d.purchase_order_id
WHERE p.purchase_no = 'CONC-TEST-PO';

DELETE FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO';

/* P、Q 按 Σ流水 重算，把结存拉回不变量 */
UPDATE i SET i.qty_on_hand = f.total
FROM tbl_ingredient i
JOIN (SELECT ingredient_id, SUM(qty) AS total FROM tbl_stock_ledger GROUP BY ingredient_id) f
  ON f.ingredient_id = i.ingredient_id
WHERE i.ingredient_id IN (@P, @Q) AND i.qty_on_hand <> f.total;

SELECT (SELECT COUNT(*) FROM tbl_order_header) AS 订单数,
       (SELECT COUNT(*) FROM tbl_ingredient i
         WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)) AS 结存漂移,
       (SELECT COUNT(*) FROM tbl_member m
         WHERE m.points_balance <> (SELECT ISNULL(SUM(pl.point_change),0)
                                     FROM tbl_points_ledger pl WHERE pl.member_id = m.member_id)) AS 积分不符会员;
