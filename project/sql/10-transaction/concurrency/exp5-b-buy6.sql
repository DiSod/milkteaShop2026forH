/* ============================================================================
   第 13 周 · 并发控制实验
   实验 5 · 会话 B：同样买 6，被阻塞后判定库存不足
   ----------------------------------------------------------------------------
   前置：A 已扣 6 且（稍后）提交
   隔离：READ COMMITTED
   步骤：B 开始事务 → `UPDLOCK` 读 P（等待 A）→ A 提交后读到 4 → 库存不足回滚
   预期：B 抛库存不足并回滚；**失败订单不得标为 COMPLETED**
   恢复：B 执行 exp5-b-verify.sql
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
    SELECT N'B：库存不足，已回滚（预期）' AS 结果, @stock AS 当前结存;
END
ELSE
BEGIN
    UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 6.000 WHERE ingredient_id = @P;
    COMMIT TRANSACTION;
    SELECT N'B：扣减成功（异常情况，说明锁没生效）' AS 结果, @stock AS 扣前结存;
END
