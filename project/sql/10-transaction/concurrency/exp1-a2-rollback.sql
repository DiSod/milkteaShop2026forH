/* ============================================================================
   第 13 周 · 并发控制实验
   实验 1 · 会话 A / A2（回滚路径）：回滚 A1 的扣减
   ----------------------------------------------------------------------------
   前置：先 99-cleanup.sql 复原，再重跑 00-init.sql、exp1-a1、exp1-b1
   隔离：READ COMMITTED
   步骤：A2 回滚 → B 放行 +5
   预期：P 回到 10，B 提交后 P = **15**（对照组）
   恢复：执行 exp1-b2-finish.sql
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
SELECT N'A2 回滚完成' AS 步骤, @@TRANCOUNT AS 未提交事务数,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> B 的补货更新应已放行且 P 为 10；请到 B 窗口提交后看 15。';
