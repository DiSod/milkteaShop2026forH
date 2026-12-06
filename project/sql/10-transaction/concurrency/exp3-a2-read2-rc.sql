/* ============================================================================
   第 13 周 · 并发控制实验
   实验 3 · 会话 A / A2：同一事务第二次读，读到 15（不可重复读）
   ----------------------------------------------------------------------------
   前置：B1 已提交
   隔离：READ COMMITTED
   步骤：A2 再读 P → 记下与第一次的差异 → 提交
   预期：第二次读 **15**：同一事务内两次读不一致
   恢复：执行 99-cleanup.sql，再做可重复读对照
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

SELECT N'A2 第二次读（READ COMMITTED）' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
COMMIT TRANSACTION;
PRINT N'10 → 15：同一事务两次读不同，这就是不可重复读。';
