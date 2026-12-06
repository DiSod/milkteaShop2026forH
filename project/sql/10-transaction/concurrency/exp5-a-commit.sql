/* ============================================================================
   第 13 周 · 并发控制实验
   实验 5 · 会话 A：提交
   ----------------------------------------------------------------------------
   前置：A 已扣 6 未提交
   隔离：READ COMMITTED
   步骤：A 提交 → B 被放行
   预期：P 最终 = **4**；B 读到 4 后判定不足并回滚
   恢复：B 执行 exp5-b-verify.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

IF @@TRANCOUNT = 0 THROW 51702, N'当前会话没有未提交事务。', 1;
COMMIT TRANSACTION;
SELECT N'A 已提交' AS 结果, (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS P结存;
