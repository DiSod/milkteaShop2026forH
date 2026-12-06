/* ============================================================================
   第 13 周 · 并发控制实验
   实验 1 · 会话 B / B2：提交补货事务并核对 P
   ----------------------------------------------------------------------------
   前置：B1 已通过阻塞并写入
   隔离：READ COMMITTED
   步骤：B2 提交 → 查 P 结存与流水
   预期：P = **13**（提交路径）；若走回滚路径则 P = **15**
   恢复：执行 99-cleanup.sql 复原
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
DECLARE @PO INT = (SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

IF @@TRANCOUNT = 0 THROW 51702, N'当前会话没有未提交事务。', 1;
COMMIT TRANSACTION;
SELECT N'B2 提交完成' AS 步骤,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存,
       (SELECT SUM(qty) FROM tbl_stock_ledger WHERE ingredient_id = @P) AS P流水合计;

/* 订单与补货状态对照：解释「为什么两条路径结果不同」 */
SELECT h.order_no, h.order_status,
       (SELECT COUNT(*) FROM tbl_stock_ledger WHERE order_id = h.order_id) AS 订单流水条数
FROM tbl_order_header h WHERE h.order_no = 'CONC-TEST-ORDER';
SELECT p.purchase_no, p.order_status,
       (SELECT COUNT(*) FROM tbl_stock_ledger WHERE purchase_order_id = p.purchase_order_id) AS 补货流水条数
FROM tbl_purchase_order p WHERE p.purchase_no = 'CONC-TEST-PO';
PRINT N'提交路径：A 的 −2 与 B 的 +5 都留下 → 13；回滚路径：A 的 −2 消失，只剩 B 的 +5 → 15。';
