/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 改进后 · 会话 B：同样升序，只出现普通等待
   ----------------------------------------------------------------------------
   前置：A 已按升序持有 P、Q
   隔离：READ COMMITTED
   步骤：B1 按升序请求 P → 阻塞等待（不是死锁）→ A 提交后继续
   预期：B 阻塞而非 1205；A 提交后 B 完成，两者都成功
   恢复：A 窗口执行 exp4-fix-a2.sql 提交；然后 99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 1.000 WHERE ingredient_id = @P;   -- 会在这里等 A
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 1.000 WHERE ingredient_id = @Q;
COMMIT TRANSACTION;
SELECT N'改进后 B：完成（期间只发生等待）' AS 步骤,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @Q) AS Q结存;
