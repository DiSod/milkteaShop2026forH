/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 会话 B / B1：补货事务先更新 Q，不提交
   ----------------------------------------------------------------------------
   前置：A1 已持有 P 的锁
   隔离：READ COMMITTED
   步骤：B1 开始事务 → 更新 Q +1 → 停住
   预期：B 持有 Q 的行锁；此时 A 持 P、B 持 Q
   恢复：本窗口执行 exp4-b2-want-p.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 1.000 WHERE ingredient_id = @Q;
SELECT N'B1 已持有 Q 的锁' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @Q) AS Q结存;
PRINT N'>>> 回到 A 窗口执行 exp4-a2-want-q.sql —— 死锁就在这一步形成。';
