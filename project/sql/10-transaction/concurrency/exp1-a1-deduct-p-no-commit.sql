/* ============================================================================
   第 13 周 · 并发控制实验
   实验 1 · 会话 A / A1：订单事务扣减 P −2，**不提交**
   ----------------------------------------------------------------------------
   前置：00-init.sql 已执行；A 窗口与 B 窗口同时打开
   隔离：READ COMMITTED（默认）
   步骤：A1 开始事务 → 扣 P 2 件 → 写 SALES_USE 流水 → 打印 P 与 @@TRANCOUNT → **停住，切到 B 窗口执行 exp1-b1**
   预期：P 显示 8；@@TRANCOUNT = 1；B 的补货更新会阻塞在 P 的行锁上
   恢复：本窗口内执行 exp1-a2-commit.sql 或 exp1-a2-rollback.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
DECLARE @PO INT = (SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;

UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 2.000 WHERE ingredient_id = @P;
INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, order_id, operator_id, remark)
VALUES (@P, 'SALES_USE', -2.000, 'ORDER',
        (SELECT order_id FROM tbl_order_header WHERE order_no = 'CONC-TEST-ORDER'), 5, N'实验1 订单扣料');

SELECT N'A1 完成：事务未提交' AS 步骤, @@TRANCOUNT AS 未提交事务数,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
PRINT N'>>> 请切到 B 窗口执行 exp1-b1-restock-wait.sql，观察其被阻塞；不要在本窗口提交。';
