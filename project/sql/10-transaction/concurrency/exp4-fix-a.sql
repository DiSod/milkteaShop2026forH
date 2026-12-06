/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 改进后 · 会话 A：按 ingredient_id 升序加锁
   ----------------------------------------------------------------------------
   前置：00-init.sql；P 的编号小于 Q
   隔离：READ COMMITTED
   步骤：A 开始事务 → **先 P 后 Q**（升序）→ 停住
   预期：与 B 的加锁顺序一致，不会形成循环
   恢复：本窗口执行 exp4-fix-a2.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 1.000 WHERE ingredient_id = @P;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 1.000 WHERE ingredient_id = @Q;
SELECT N'改进后 A：按 P → Q 升序持锁' AS 步骤, @@TRANCOUNT;
PRINT N'>>> 到 B 窗口执行 exp4-fix-b.sql：它也会先请求 P，因此只会「等待」而不会「循环」。';
