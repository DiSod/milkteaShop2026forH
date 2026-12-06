/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 会话 A / A1：订单事务先更新 P，不提交
   ----------------------------------------------------------------------------
   前置：00-init.sql（P=10、Q=8）
   隔离：READ COMMITTED
   步骤：A1 开始事务 → 更新 P −1 → 停住
   预期：A 持有 P 的行锁
   恢复：本窗口执行 exp4-a2-want-q.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 1.000 WHERE ingredient_id = @P;
SELECT N'A1 已持有 P 的锁' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> 立刻到 B 窗口执行 exp4-b1-lock-q.sql（B 先锁 Q），再回来执行 exp4-a2。';
