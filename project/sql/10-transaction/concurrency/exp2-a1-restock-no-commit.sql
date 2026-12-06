/* ============================================================================
   第 13 周 · 并发控制实验
   实验 2 · 会话 A / A1：补货事务把 P 从 10 改到 15，**不提交**
   ----------------------------------------------------------------------------
   前置：00-init.sql 已执行（P=10）
   隔离：READ COMMITTED
   步骤：A1 开始事务 → P +5 → 打印 P=15 → 停住
   预期：P 在 A 会话内显示 15，但未提交
   恢复：本窗口执行 exp2-a2-rollback.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
DECLARE @PO INT = (SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 5.000 WHERE ingredient_id = @P;
SELECT N'A1：已改为未提交的 15' AS 步骤, @@TRANCOUNT,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS A看到的P;
PRINT N'>>> 请到 B 窗口先跑 exp2-b1-read-uncommitted.sql，再跑 exp2-b2-read-committed.sql。';
