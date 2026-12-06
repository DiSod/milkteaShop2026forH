/* ============================================================================
   第 13 周 · 并发控制实验
   实验 2 · 会话 B / B1：READ UNCOMMITTED 读到未提交的 15（脏读）
   ----------------------------------------------------------------------------
   前置：A1 未提交
   隔离：**READ UNCOMMITTED**
   步骤：B1 设隔离级别 → 读 P → 记下读数与 SPID
   预期：读到 **15**（脏值）；A 回滚后这个值从未真正存在过
   恢复：接着跑 exp2-b2
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;
SELECT N'B1 READ UNCOMMITTED' AS 步骤, @@SPID AS 本会话SPID,
       (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS B读到的P;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;   -- 复原
PRINT N'>>> 若读到 15，即为脏读；再到 A 窗口执行 exp2-a2-rollback.sql，然后跑 exp2-b2 对照。';
