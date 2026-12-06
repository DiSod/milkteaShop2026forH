/* ============================================================================
   第 13 周 · 并发控制实验
   实验 5 · 收尾核对：最终库存 4、只成功一单、失败单未完成
   ----------------------------------------------------------------------------
   前置：A、B 都已结束
   隔离：READ COMMITTED
   步骤：查 P 结存、两笔订单结果、流水合计
   预期：P = **4**；成功 1 单、失败 1 单；失败单 `order_status <> 'COMPLETED'`
   恢复：99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

SELECT N'最终库存' AS 项目, (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS 值
UNION ALL SELECT N'库存流水合计', (SELECT SUM(qty) FROM tbl_stock_ledger WHERE ingredient_id = @P);

SELECT h.order_no, h.order_status,
       (SELECT ISNULL(SUM(l.qty),0) FROM tbl_stock_ledger l WHERE l.order_id = h.order_id) AS 本单扣料合计
FROM tbl_order_header h WHERE h.order_no = 'CONC-TEST-ORDER';

SELECT (SELECT COUNT(*) FROM tbl_ingredient i
         WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)) AS 结存漂移;
PRINT N'预期：结存 4（10−6），失败的那一单没有任何扣料流水，状态也不是 COMPLETED。';
