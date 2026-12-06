/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 改进后 · 会话 A2：提交，放行 B
   ----------------------------------------------------------------------------
   前置：A 已按升序持锁、B 正在等待
   隔离：READ COMMITTED
   步骤：A2 提交 → B 继续
   预期：两会话均成功，全程无 1205
   恢复：99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

IF @@TRANCOUNT = 0 THROW 51702, N'当前会话没有未提交事务。', 1;
COMMIT TRANSACTION;
SELECT N'改进后 A2 提交，B 应被放行' AS 步骤, @@TRANCOUNT;
