/* ============================================================================
   第 13 周 · 并发控制实验
   实验 1 · 会话 B / B1：给同一 P 补货 +5，被 A 阻塞
   ----------------------------------------------------------------------------
   前置：A 已在 A1 扣减 P 且未提交
   隔离：READ COMMITTED（默认）
   步骤：B1 开始事务 → 更新 P +5 → 写 PURCHASE_IN 流水 → 该 UPDATE 会**一直等待** A 释放行锁
   预期：B1 卡在 UPDATE 上（SSMS 左下角显示「正在执行…」）；另开窗口用 exp1-lock-report.sql 可看到 LCK_M_U 等待
   恢复：A 提交后 B1 自动继续（→ 执行 exp1-b2 收尾）；A 回滚后同样继续
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
DECLARE @PO INT = (SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;

/* 这条 UPDATE 会阻塞：A 持有 P 的排他锁 */
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 5.000 WHERE ingredient_id = @P;

INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, purchase_order_id, operator_id, remark)
VALUES (@P, 'PURCHASE_IN', 5.000, 'PURCHASE', @PO, 5, N'实验1 补货入库');

SELECT N'B1 完成：已拿到锁并写入' AS 步骤, @@TRANCOUNT AS 未提交事务数,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> 请切回 A 窗口提交（exp1-a2-commit.sql）或回滚（exp1-a2-rollback.sql）。';
