/* ============================================================================
   第 13 周 · 并发控制实验
   实验 3 · 会话 A / A2（可重复读对照）：第二次读仍为 10，提交后 B 才继续
   ----------------------------------------------------------------------------
   前置：B1 已被阻塞
   隔离：REPEATABLE READ
   步骤：A2 再读 P（应仍为 10）→ 提交 → B 放行
   预期：第二次读 **10**：可重复读保护了「已读过的行」；提交后 P 变 15
   恢复：执行 99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

SELECT N'A2 第二次读（REPEATABLE READ）' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
COMMIT TRANSACTION;
SELECT N'A2 已提交，B 应被放行' AS 步骤,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'可重复读保住的是「读过的行」，它不阻止别人插入新行，也不解决所有并发问题。';
