/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 会话 A / A2：A 再请求 Q —— 与 B 形成 AB-BA 循环等待
   ----------------------------------------------------------------------------
   前置：A 持 P、B 持 Q
   隔离：READ COMMITTED
   步骤：A2 更新 Q → 等待 B → SQL Server 死锁检测选牺牲者（一方收到 1205）
   预期：其中一方报 **1205 死锁**并被回滚；另一方继续完成
   恢复：收到 1205 的会话需重跑；之后 99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRY
    UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 1.000 WHERE ingredient_id = @Q;
    SELECT N'A2 拿到了 Q（本会话未被牺牲）' AS 步骤, @@TRANCOUNT;
    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    SELECT N'A2 被选为死锁牺牲品' AS 步骤, ERROR_NUMBER() AS 错误号, ERROR_MESSAGE() AS 说明;
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    PRINT N'1205：A 持 P 等 Q、B 持 Q 等 P，形成循环等待，引擎选了本会话回滚。';
END CATCH
