/* ============================================================================
   第 13 周 · 并发控制实验
   实验 3 · 会话 B / B1（可重复读对照）：补货 +5 被 A 的共享锁阻塞
   ----------------------------------------------------------------------------
   前置：A 以 REPEATABLE READ 读过 P 且未提交
   隔离：READ COMMITTED
   步骤：B1 更新 P +5 → 阻塞在 A 持有的 S 锁上（升级为 X 被阻）
   预期：B1 卡住；A 提交后才继续，此时 P = 15
   恢复：A 提交后 B1 自动完成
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
VALUES (@P, 'PURCHASE_IN', 5.000, 'MANUAL', 5, N'实验3 补货（可重复读对照）');
COMMIT TRANSACTION;
SELECT N'B1 已提交（说明 A 已提交）' AS 步骤,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
