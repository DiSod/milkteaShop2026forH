/* ============================================================================
   第 13 周 · 并发控制实验
   实验 5 · 会话 A：P 库存 10，买 6（`UPDLOCK` 先锁后判）
   ----------------------------------------------------------------------------
   前置：00-init.sql（P=10）
   隔离：READ COMMITTED
   步骤：A 开始事务 → `UPDLOCK, ROWLOCK` 读 P → 判断 ≥6 → 扣 6 → 停住
   预期：A 成功持锁并扣到 4；B 的相同操作会等待
   恢复：A 窗口执行 exp5-a-commit.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRANSACTION;
DECLARE @stock DECIMAL(12,3);
SELECT @stock = qty_on_hand FROM tbl_ingredient WITH (UPDLOCK, ROWLOCK) WHERE ingredient_id = @P;
IF @stock < 6.000
BEGIN
    ROLLBACK TRANSACTION;
    SELECT N'A：库存不足，已回滚' AS 结果, @stock AS 当前结存;
END
ELSE
BEGIN
    UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 6.000 WHERE ingredient_id = @P;
    INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)
    VALUES (@P, 'SALES_USE', -6.000, 'ORDER',
            (SELECT order_id FROM tbl_order_header WHERE order_no = 'CONC-TEST-ORDER'), 5, N'实验5 A 买 6');
    SELECT N'A：扣减成功（未提交）' AS 结果, @stock AS 扣前结存,
           (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS 扣后结存;
END
PRINT N'>>> 到 B 窗口执行 exp5-b-buy6.sql，它会等待；再回来提交。';
