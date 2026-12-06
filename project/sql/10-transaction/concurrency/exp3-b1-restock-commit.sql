/* ============================================================================
   第 13 周 · 并发控制实验
   实验 3 · 会话 B / B1：补货 +5 并提交
   ----------------------------------------------------------------------------
   前置：A1 已读但未提交（READ COMMITTED 不持共享锁到事务结束，所以 B 能写）
   隔离：READ COMMITTED
   步骤：B1 更新 P +5 → 写流水 → 提交
   预期：B1 立即成功（若被阻塞，说明隔离级别被设成了 REPEATABLE READ 及以上）
   恢复：回到 A 窗口执行 A2
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 5.000 WHERE ingredient_id = @P;
INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)
VALUES (@P, 'PURCHASE_IN', 5.000, 'MANUAL', 5, N'实验3 补货（对照不可重复读）');
COMMIT TRANSACTION;
SELECT N'B1 已提交' AS 步骤, (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
