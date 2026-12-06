/* ============================================================================
   第 13 周 · 并发控制实验
   实验 2 · 会话 B / B2：READ COMMITTED 下的等待/已提交读
   ----------------------------------------------------------------------------
   前置：A1 仍持有未提交事务（或已回滚，两种都跑一遍更能说明问题）
   隔离：**READ COMMITTED**（RCSI 若为 ON 则读快照，不阻塞）
   步骤：B2 设 LOCK_TIMEOUT=5000 → 读 P → 超时即证明被锁阻塞
   预期：RCSI=OFF：阻塞 5 秒后报 1222；RCSI=ON：**不阻塞**，读到已提交的 10；若加 `READCOMMITTEDLOCK` 则阻塞
   恢复：接着跑 exp2-a2-rollback.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
SET LOCK_TIMEOUT 5000;
BEGIN TRY
    SELECT N'B2 READ COMMITTED' AS 步骤, @@SPID AS 本会话SPID,
           (SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = @P) AS B读到的P;
    PRINT N'读到值：说明 RCSI=ON 走了行版本快照（读到已提交的 10），或 A 已结束。';
END TRY
BEGIN CATCH
    SELECT N'B2 被阻塞并超时' AS 步骤, ERROR_NUMBER() AS 错误号, ERROR_MESSAGE() AS 说明;
    PRINT N'1222 = 锁请求超时：说明 RCSI=OFF，READ COMMITTED 会等 A 结束。';
END CATCH
SET LOCK_TIMEOUT -1;
/* 如需在 RCSI=ON 的库上仍复现「等待」，把上面读语句改成带提示：
   SELECT qty_on_hand FROM tbl_ingredient WITH (READCOMMITTEDLOCK) WHERE ingredient_id = @P; */
