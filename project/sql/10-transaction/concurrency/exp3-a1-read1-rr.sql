/* ============================================================================
   第 13 周 · 并发控制实验
   实验 3 · 会话 A / A1（可重复读对照）：REPEATABLE READ 第一次读 P=10
   ----------------------------------------------------------------------------
   前置：先 99-cleanup.sql 再 00-init.sql，使 P 回到 10
   隔离：**REPEATABLE READ**
   步骤：A1 设隔离 → 开始事务 → 读 P → 停住
   预期：第一次读 **10**；此后 B 的写会被阻塞，直到 A 提交
   恢复：本窗口执行 exp3-a2-read2-rr.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
BEGIN TRANSACTION;
SELECT N'A1 第一次读（REPEATABLE READ）' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> 请到 B 窗口执行 exp3-b1-restock-wait.sql，观察它被阻塞；再回来执行 A2。';
