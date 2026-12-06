/* ============================================================================
   第 13 周 · 并发控制实验
   实验 3 · 会话 A / A1：READ COMMITTED 第一次读 P=10，事务保持打开
   ----------------------------------------------------------------------------
   前置：00-init.sql（P=10）
   隔离：**READ COMMITTED**
   步骤：A1 开始事务 → 读 P → 停住不提交
   预期：第一次读 **10**；接下来 B 补货提交后，A2 再读会变 **15**（不可重复读）
   恢复：本窗口执行 exp3-a2-read2-rc.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
BEGIN TRANSACTION;
SELECT N'A1 第一次读（READ COMMITTED）' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> 请到 B 窗口执行 exp3-b1-restock-commit.sql（补货 5 并提交），再回来执行 exp3-a2。';
