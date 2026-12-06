/* ============================================================================
   第 13 周 · 并发控制实验
   实验 2 · 会话 A / A2：回滚，P 恢复 10
   ----------------------------------------------------------------------------
   前置：A1 未提交
   隔离：READ COMMITTED
   步骤：A2 回滚 → 打印 P
   预期：P 回到 **10**；B 之前读到的 15 是脏值
   恢复：执行 99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
DECLARE @PO INT = (SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

IF @@TRANCOUNT = 0 THROW 51702, N'当前会话没有未提交事务。', 1;
ROLLBACK TRANSACTION;
SELECT N'A2 回滚' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> 库里从未存在过 15，但 B1 读到过它 —— 这就是脏读。';
