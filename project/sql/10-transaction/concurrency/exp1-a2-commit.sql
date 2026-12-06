/* ============================================================================
   第 13 周 · 并发控制实验
   实验 1 · 会话 A / A2（提交路径）：提交 A1 的事务
   ----------------------------------------------------------------------------
   前置：A1 已执行、B1 正在等待
   隔离：READ COMMITTED
   步骤：A2 直接 COMMIT → B 的更新被放行
   预期：提交后 B1 继续，B2 提交完成时 P = 10 − 2 + 5 = **13**
   恢复：执行 exp1-b2-finish.sql 收尾
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
DECLARE @PO INT = (SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

IF @@TRANCOUNT = 0 THROW 51702, N'当前会话没有未提交事务，A1 是否已执行过？', 1;
COMMIT TRANSACTION;
SELECT N'A2 提交完成' AS 步骤, @@TRANCOUNT AS 未提交事务数,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> B 的补货更新应已放行；请到 B 窗口观察并执行 exp1-b2-finish.sql。';
