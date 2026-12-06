/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 · 会话 B / B2：B 再请求 P（镜像步骤，用于形成/确认循环）
   ----------------------------------------------------------------------------
   前置：A2 已执行
   隔离：READ COMMITTED
   步骤：B2 更新 P → 若 A 已被牺牲则成功，否则同样可能拿到 1205
   预期：两者必有其一报 1205；另一方提交成功
   恢复：99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'先执行 00-init.sql。', 1;

BEGIN TRY
    UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 1.000 WHERE ingredient_id = @P;
    SELECT N'B2 拿到了 P（本会话未被牺牲）' AS 步骤, @@TRANCOUNT;
    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    SELECT N'B2 被选为死锁牺牲品' AS 步骤, ERROR_NUMBER() AS 错误号, ERROR_MESSAGE() AS 说明;
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
END CATCH
PRINT N'被牺牲的一方：核对它的 UPDATE 已回滚（结存与流水都没留痕）。';
