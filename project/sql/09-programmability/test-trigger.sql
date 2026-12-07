/* ============================================================
 * 脚本：test-trigger.sql
 * 用途：第 11 周触发器正反例自动化验证（20 条断言，测后零漂移）
 * 依赖：09-programmability/trigger.sql
 * 阶段：第 11 周（触发器）
 * 作者：何争霖 (hezhlin5)
 * 日期：2026-11-25
 * 幂等：是（测前清理残留，测后完整还原）
 * ============================================================ */
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET NOCOUNT ON;
GO

USE milktea_shop;
GO

PRINT N'============================================================';
PRINT N'【触发器测试】启动第 11 周 5 个触发器的正反例验证（25 项断言）...';
PRINT N'============================================================';

DECLARE @pass INT = 0, @fail INT = 0, @expected_total INT = 25;
DECLARE @err INT = 0;

/* 准备测试所需基准主键 */
DECLARE @ing_id INT, @member_id INT, @prod_id INT;
DECLARE @cup_id INT, @sugar_id INT, @ice_id INT;
DECLARE @seed_sl_id INT, @seed_pl_id INT;

SELECT TOP 1 @ing_id = ingredient_id FROM dbo.tbl_ingredient ORDER BY ingredient_id;
SELECT TOP 1 @member_id = member_id FROM dbo.tbl_member ORDER BY member_id;
SELECT TOP 1 @prod_id = product_id FROM dbo.tbl_product WHERE product_status = 'ON_SALE' ORDER BY product_id;
SELECT TOP 1 @cup_id = spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'CUP' ORDER BY spec_option_id;
SELECT TOP 1 @sugar_id = spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'SUGAR' ORDER BY spec_option_id;
SELECT TOP 1 @ice_id = spec_option_id FROM dbo.tbl_spec_option WHERE spec_type = 'ICE' ORDER BY spec_option_id;
SELECT TOP 1 @seed_sl_id = ledger_id FROM dbo.tbl_stock_ledger WHERE ledger_time < DATEADD(DAY, -1, SYSDATETIME()) ORDER BY ledger_id;
SELECT TOP 1 @seed_pl_id = point_ledger_id FROM dbo.tbl_points_ledger WHERE change_time < DATEADD(DAY, -1, SYSDATETIME()) ORDER BY point_ledger_id;

/* 清理可能遗留的测试行（最近 24h 内测试记录允许 dbo 删除） */
DELETE FROM dbo.tbl_order_detail
WHERE order_id IN (SELECT order_id FROM dbo.tbl_order_header WHERE order_no LIKE N'TRG-TEST-%');
DELETE FROM dbo.tbl_order_header WHERE order_no LIKE N'TRG-TEST-%';
DELETE FROM dbo.tbl_stock_ledger WHERE remark = N'TRG-TEST-SL';

/* ============================================================
 * 一、trg_stock_ledger_immutable（T01 ~ T04）
 * ============================================================ */
INSERT INTO dbo.tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)
VALUES (@ing_id, 'PURCHASE_IN', 1.000, 'MANUAL', 1, N'TRG-TEST-SL');
DECLARE @fresh_sl_id INT = SCOPE_IDENTITY();

-- T01: 禁止 UPDATE 库存流水（51501）
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_stock_ledger SET qty = 2.000 WHERE ledger_id = @fresh_sl_id;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51501 BEGIN PRINT N'  ✅ 【PASS】T01 库存流水 UPDATE 被拦截 (51501)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T01 期望 51501，实际 %d', @err); SET @fail += 1; END;

-- T02: 禁止 dbo 删除超过 24 小时的历史库存流水（51502）
SET @err = 0;
BEGIN TRY
    DELETE FROM dbo.tbl_stock_ledger WHERE ledger_id = @seed_sl_id;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51502 BEGIN PRINT N'  ✅ 【PASS】T02 历史库存流水 DELETE 被拦截 (51502)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T02 期望 51502，实际 %d', @err); SET @fail += 1; END;

-- T03: 禁止非 dbo（usr_test_manager）删除当天新流水（51502）
SET @err = 0;
BEGIN TRY
    EXECUTE AS USER = N'usr_test_manager';
    DELETE FROM dbo.tbl_stock_ledger WHERE ledger_id = @fresh_sl_id;
    REVERT;
END TRY
BEGIN CATCH
    WHILE USER_NAME() LIKE N'usr_test[_]%' REVERT;
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51502 BEGIN PRINT N'  ✅ 【PASS】T03 非 dbo 删除库存流水被拦截 (51502)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T03 期望 51502，实际 %d', @err); SET @fail += 1; END;

-- T04: 允许 dbo 删除 24 小时内的测试流水
SET @err = 0;
BEGIN TRY
    DELETE FROM dbo.tbl_stock_ledger WHERE ledger_id = @fresh_sl_id;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 0 AND NOT EXISTS (SELECT 1 FROM dbo.tbl_stock_ledger WHERE ledger_id = @fresh_sl_id)
BEGIN PRINT N'  ✅ 【PASS】T04 dbo 清理 24h 内测试库存流水成功'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T04 dbo 清理失败，err=%d', @err); SET @fail += 1; END;

/* ============================================================
 * 二、trg_points_ledger_immutable（T05 ~ T08）
 * ============================================================ */
INSERT INTO dbo.tbl_points_ledger (member_id, point_type, point_change, order_id, coupon_id)
VALUES (@member_id, 'OPENING', 1, NULL, NULL);
DECLARE @fresh_pl_id INT = SCOPE_IDENTITY();

-- T05: 禁止 UPDATE 积分流水（51503）
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_points_ledger SET point_change = 2 WHERE point_ledger_id = @fresh_pl_id;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51503 BEGIN PRINT N'  ✅ 【PASS】T05 积分流水 UPDATE 被拦截 (51503)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T05 期望 51503，实际 %d', @err); SET @fail += 1; END;

-- T06: 禁止 dbo 删除超过 24 小时的历史积分流水（51504）
SET @err = 0;
BEGIN TRY
    DELETE FROM dbo.tbl_points_ledger WHERE point_ledger_id = @seed_pl_id;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51504 BEGIN PRINT N'  ✅ 【PASS】T06 历史积分流水 DELETE 被拦截 (51504)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T06 期望 51504，实际 %d', @err); SET @fail += 1; END;

-- T07: 禁止非 dbo（usr_test_manager）删除当天新积分流水（51504）
SET @err = 0;
BEGIN TRY
    EXECUTE AS USER = N'usr_test_manager';
    DELETE FROM dbo.tbl_points_ledger WHERE point_ledger_id = @fresh_pl_id;
    REVERT;
END TRY
BEGIN CATCH
    WHILE USER_NAME() LIKE N'usr_test[_]%' REVERT;
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51504 BEGIN PRINT N'  ✅ 【PASS】T07 非 dbo 删除积分流水被拦截 (51504)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T07 期望 51504，实际 %d', @err); SET @fail += 1; END;

-- T08: 允许 dbo 删除 24 小时内的测试积分流水
SET @err = 0;
BEGIN TRY
    DELETE FROM dbo.tbl_points_ledger WHERE point_ledger_id = @fresh_pl_id;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 0 AND NOT EXISTS (SELECT 1 FROM dbo.tbl_points_ledger WHERE point_ledger_id = @fresh_pl_id)
BEGIN PRINT N'  ✅ 【PASS】T08 dbo 清理 24h 内测试积分流水成功'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T08 dbo 清理失败，err=%d', @err); SET @fail += 1; END;

/* ============================================================
 * 三、trg_order_detail_spec_type_guard（T09 ~ T13）
 * ============================================================ */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount,
     amount_due, amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES
    (N'TRG-TEST-01', CAST(SYSDATETIME() AS DATE), 991, @member_id, 0.00,
     12.00, 12.00, 'WECHAT', 'SUCCESS', 'PENDING', SYSDATETIME(), 2);
DECLARE @oid1 INT = SCOPE_IDENTITY();

-- T09: 合法 CUP/SUGAR/ICE 插入成功
SET @err = 0;
BEGIN TRY
    INSERT INTO dbo.tbl_order_detail
        (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES
        (@oid1, 1, @prod_id, 1, 12.00, @cup_id, @sugar_id, @ice_id, 12.00);
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 0 BEGIN PRINT N'  ✅ 【PASS】T09 合法 CUP/SUGAR/ICE 订单明细插入成功'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T09 合法插入失败，err=%d', @err); SET @fail += 1; END;

-- T10: 错误 cup_spec_id 被拦截（51511）
SET @err = 0;
BEGIN TRY
    INSERT INTO dbo.tbl_order_detail
        (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES
        (@oid1, 2, @prod_id, 1, 12.00, @sugar_id, @sugar_id, @ice_id, 12.00);
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51511 BEGIN PRINT N'  ✅ 【PASS】T10 错误杯型规格被拦截 (51511)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T10 期望 51511，实际 %d', @err); SET @fail += 1; END;

-- T11: 错误 sugar_spec_id 被拦截（51512）
SET @err = 0;
BEGIN TRY
    INSERT INTO dbo.tbl_order_detail
        (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES
        (@oid1, 3, @prod_id, 1, 12.00, @cup_id, @cup_id, @ice_id, 12.00);
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51512 BEGIN PRINT N'  ✅ 【PASS】T11 错误糖度规格被拦截 (51512)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T11 期望 51512，实际 %d', @err); SET @fail += 1; END;

-- T12: 错误 ice_spec_id 被拦截（51513）
SET @err = 0;
BEGIN TRY
    INSERT INTO dbo.tbl_order_detail
        (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES
        (@oid1, 4, @prod_id, 1, 12.00, @cup_id, @sugar_id, @sugar_id, 12.00);
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51513 BEGIN PRINT N'  ✅ 【PASS】T12 错误冰度规格被拦截 (51513)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T12 期望 51513，实际 %d', @err); SET @fail += 1; END;

-- T13: 多行批量插入（1 合法 + 1 非法）整批原子回滚
SET @err = 0;
DECLARE @cnt_before INT = (SELECT COUNT(*) FROM dbo.tbl_order_detail WHERE order_id = @oid1);
BEGIN TRY
    INSERT INTO dbo.tbl_order_detail
        (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES
        (@oid1, 5, @prod_id, 1, 12.00, @cup_id, @sugar_id, @ice_id, 12.00),
        (@oid1, 6, @prod_id, 1, 12.00, @cup_id, @ice_id, @ice_id, 12.00);
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
DECLARE @cnt_after INT = (SELECT COUNT(*) FROM dbo.tbl_order_detail WHERE order_id = @oid1);
IF @err = 51512 AND @cnt_after = @cnt_before
BEGIN PRINT N'  ✅ 【PASS】T13 多行批量插入含非法规格整批原子回滚 (51512)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T13 err=%d before=%d after=%d', @err, @cnt_before, @cnt_after); SET @fail += 1; END;

/* ============================================================
 * 四、trg_order_header_state_guard（T14 ~ T18）
 * ============================================================ */
-- T14: 正向流转 PENDING -> MAKING -> READY -> COMPLETED 且自动补全 finish_time
/* 完成前校验（51523—51526）上线后，完成一张单必须先「有明细 + 金额自洽 + 有扣料流水」。
 * @oid1 已有 1 条 12.00 的明细、amount_due = 12.00，这里补一条 SALES_USE 流水即可。 */
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
UPDATE dbo.tbl_ingredient SET qty_on_hand = qty_on_hand - 0.500 WHERE ingredient_id = 54;
INSERT INTO dbo.tbl_stock_ledger
    (ingredient_id, ledger_type, qty, ref_type, order_id, operator_id, ledger_time, remark)
VALUES (54, 'SALES_USE', -0.500, 'ORDER', @oid1, 2, SYSDATETIME(), N'T14 状态机用例');
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'MAKING'    WHERE order_id = @oid1;
    UPDATE dbo.tbl_order_header SET order_status = 'READY'     WHERE order_id = @oid1;
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @oid1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
DECLARE @fin DATETIME2 = (SELECT finish_time FROM dbo.tbl_order_header WHERE order_id = @oid1);
IF @err = 0 AND @fin IS NOT NULL
BEGIN PRINT N'  ✅ 【PASS】T14 正向状态机流转成功且自动补全 finish_time'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T14 err=%d finish_time=%s', @err, ISNULL(CONVERT(NVARCHAR(30), @fin), N'NULL')); SET @fail += 1; END;

-- T15: 终态 COMPLETED 不可逆转为 CANCELLED（51521）
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'CANCELLED' WHERE order_id = @oid1;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51521 BEGIN PRINT N'  ✅ 【PASS】T15 终态 COMPLETED 改状态被拦截 (51521)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T15 期望 51521，实际 %d', @err); SET @fail += 1; END;

-- 新建第二张待制作测试单测试跳过/回退与取消
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount,
     amount_due, amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES
    (N'TRG-TEST-02', CAST(SYSDATETIME() AS DATE), 992, @member_id, 0.00,
     10.00, 10.00, 'WECHAT', 'SUCCESS', 'PENDING', SYSDATETIME(), 2);
DECLARE @oid2 INT = SCOPE_IDENTITY();

-- T16: 禁止跳态 PENDING -> COMPLETED（51522）
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @oid2;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51522 BEGIN PRINT N'  ✅ 【PASS】T16 跳态 PENDING->COMPLETED 被拦截 (51522)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T16 期望 51522，实际 %d', @err); SET @fail += 1; END;

-- T17: PENDING -> MAKING 后禁止逆向回退或取消（READY->MAKING / MAKING->CANCELLED 均拦 51522）
UPDATE dbo.tbl_order_header SET order_status = 'MAKING' WHERE order_id = @oid2;
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'CANCELLED' WHERE order_id = @oid2;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51522 BEGIN PRINT N'  ✅ 【PASS】T17 制作中订单取消 MAKING->CANCELLED 被拦截 (51522)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T17 期望 51522，实际 %d', @err); SET @fail += 1; END;

-- T18: 新建第 3 单验证 PENDING -> CANCELLED 合法，且 CANCELLED 不可复活为 MAKING（51521）
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount,
     amount_due, amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES
    (N'TRG-TEST-03', CAST(SYSDATETIME() AS DATE), 993, @member_id, 0.00,
     10.00, 10.00, 'WECHAT', 'SUCCESS', 'PENDING', SYSDATETIME(), 2);
DECLARE @oid3 INT = SCOPE_IDENTITY();
UPDATE dbo.tbl_order_header SET order_status = 'CANCELLED' WHERE order_id = @oid3;

SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'MAKING' WHERE order_id = @oid3;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51521 BEGIN PRINT N'  ✅ 【PASS】T18 已取消单复活 CANCELLED->MAKING 被拦截 (51521)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T18 期望 51521，实际 %d', @err); SET @fail += 1; END;

/* ---------- 五、trg_ingredient_qty_audit（T19 ~ T20） ---------- */
SET @err = 0;

DECLARE @ing5 INT = 54;
DECLARE @audit_before INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');
DECLARE @ledger_max5 INT = (SELECT MAX(ledger_id) FROM dbo.tbl_stock_ledger);

/* T19：绕过业务入口直接改结存 → 触发器补一条审计流水，且 A6 自愈 */
BEGIN TRY
    EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
    UPDATE dbo.tbl_ingredient SET qty_on_hand = qty_on_hand + 7 WHERE ingredient_id = @ing5;
END TRY
BEGIN CATCH
    SET @err = ERROR_NUMBER();
END CATCH;

DECLARE @audit_after INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');
DECLARE @audit_qty DECIMAL(12,3) = (SELECT TOP 1 qty FROM dbo.tbl_stock_ledger
                                     WHERE remark LIKE N'未登记结存变更%' ORDER BY ledger_id DESC);
DECLARE @drift5 INT = (SELECT COUNT(*) FROM dbo.tbl_ingredient i
                        WHERE i.ingredient_id = @ing5
                          AND i.qty_on_hand <> ISNULL((SELECT SUM(qty) FROM dbo.tbl_stock_ledger l
                                                        WHERE l.ingredient_id = @ing5), 0));
IF @err = 0 AND @audit_after = @audit_before + 1 AND @audit_qty = 7.000 AND @drift5 = 0
BEGIN PRINT N'  ✅ 【PASS】T19 直接改库被自动记录：新增 1 条审计流水（qty=7.000、remark 含 前→后），且 Σ流水 = 结存（漂移 0）';
      SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T19 期望新增审计 1 条 / qty=7.000 / 零漂移，实际 err=%d, audit=%d→%d, qty=%s, drift=%d',
           @err, @audit_before, @audit_after, CAST(@audit_qty AS NVARCHAR(20)), @drift5);
      SET @fail += 1; END;

/* T20：走业务入口（usp_stock_adjust）改结存 → 不产生审计流水（不重复记账） */
SET @err = 0;
DECLARE @audit_before2 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');
BEGIN TRY
    EXEC dbo.usp_stock_adjust @ingredient_id = @ing5, @delta = 1,  @reason = N'T20 业务入口验证', @operator_id = 5;
    EXEC dbo.usp_stock_adjust @ingredient_id = @ing5, @delta = -1, @reason = N'T20 业务入口验证', @operator_id = 5;
END TRY
BEGIN CATCH
    SET @err = ERROR_NUMBER();
END CATCH;
DECLARE @audit_after2 INT = (SELECT COUNT(*) FROM dbo.tbl_stock_ledger WHERE remark LIKE N'未登记结存变更%');
IF @err = 0 AND @audit_after2 = @audit_before2
BEGIN PRINT N'  ✅ 【PASS】T20 业务入口（usp_stock_adjust）不产生审计流水，未重复记账'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T20 期望审计数不变，实际 err=%d, %d→%d', @err, @audit_before2, @audit_after2);
      SET @fail += 1; END;

/* 清理 T19/T20 痕迹：删本次新增流水，再按 Σ流水 重算结存（走豁免标记，免得自己再记一条） */
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
DELETE FROM dbo.tbl_stock_ledger WHERE ledger_id > @ledger_max5;
UPDATE dbo.tbl_ingredient
   SET qty_on_hand = ISNULL((SELECT SUM(qty) FROM dbo.tbl_stock_ledger WHERE ingredient_id = @ing5), 0)
 WHERE ingredient_id = @ing5;
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;

/* ---------- 六、完成前四条校验（T21 ~ T25，ISSUE-027 决策 2） ---------- */
SET @err = 0;

/* T21 无明细 → 51523 */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
     amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES (N'TRG-TEST-04', CAST(SYSDATETIME() AS DATE), 994, NULL, 0.00, 4.00,
        4.00, 'WECHAT', 'SUCCESS', 'READY', SYSDATETIME(), 2);
DECLARE @o4 INT = SCOPE_IDENTITY();
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @o4;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51523 BEGIN PRINT N'  ✅ 【PASS】T21 无明细订单置完成被拦截 (51523)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T21 期望 51523，实际 %d', @err); SET @fail += 1; END;

/* T22 明细数量非正 → 51524
 * qty > 0 平时由 ck_order_detail_qty 兜着，这里临时关掉约束才造得出坏行；
 * 造完立刻删坏行、重新启用约束（WITH CHECK），不留后患。 */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
     amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES (N'TRG-TEST-05', CAST(SYSDATETIME() AS DATE), 995, NULL, 0.00, 0.00,
        0.00, 'WECHAT', 'SUCCESS', 'READY', SYSDATETIME(), 2);
DECLARE @o5 INT = SCOPE_IDENTITY();
ALTER TABLE dbo.tbl_order_detail NOCHECK CONSTRAINT ck_order_detail_qty;
INSERT INTO dbo.tbl_order_detail
    (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
VALUES (@o5, 1, 1, 0, 4.00, 1, 4, 9, 0.00);
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @o5;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
DELETE FROM dbo.tbl_order_detail WHERE order_id = @o5;
ALTER TABLE dbo.tbl_order_detail WITH CHECK CHECK CONSTRAINT ck_order_detail_qty;
IF @err = 51524 BEGIN PRINT N'  ✅ 【PASS】T22 明细数量为 0 的订单置完成被拦截 (51524)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T22 期望 51524，实际 %d', @err); SET @fail += 1; END;

/* T23 金额与明细合计对不上 → 51525 */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
     amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES (N'TRG-TEST-06', CAST(SYSDATETIME() AS DATE), 996, NULL, 0.00, 99.00,
        99.00, 'WECHAT', 'SUCCESS', 'READY', SYSDATETIME(), 2);
DECLARE @o6 INT = SCOPE_IDENTITY();
INSERT INTO dbo.tbl_order_detail
    (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
VALUES (@o6, 1, 1, 1, 4.00, 1, 4, 9, 4.00);
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @o6;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51525 BEGIN PRINT N'  ✅ 【PASS】T23 金额与明细对不上的订单置完成被拦截 (51525)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T23 期望 51525，实际 %d', @err); SET @fail += 1; END;

/* T24 没有 SALES_USE 扣料流水 → 51526 */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
     amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES (N'TRG-TEST-07', CAST(SYSDATETIME() AS DATE), 997, NULL, 0.00, 4.00,
        4.00, 'WECHAT', 'SUCCESS', 'READY', SYSDATETIME(), 2);
DECLARE @o7 INT = SCOPE_IDENTITY();
INSERT INTO dbo.tbl_order_detail
    (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
VALUES (@o7, 1, 1, 1, 4.00, 1, 4, 9, 4.00);
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @o7;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
IF @err = 51526 BEGIN PRINT N'  ✅ 【PASS】T24 没有扣料流水的订单置完成被拦截 (51526)'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T24 期望 51526，实际 %d', @err); SET @fail += 1; END;

/* T25 四条都满足 → 允许完成，且 finish_time 自动补全 */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
     amount_paid, pay_method, pay_status, order_time, cashier_id, order_status)
VALUES (N'TRG-TEST-08', CAST(SYSDATETIME() AS DATE), 998, NULL, 0.00, 4.00,
        4.00, 'WECHAT', 'SUCCESS', SYSDATETIME(), 2, 'READY');
DECLARE @o8 INT = SCOPE_IDENTITY();
INSERT INTO dbo.tbl_order_detail
    (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
VALUES (@o8, 1, 1, 1, 4.00, 1, 4, 9, 4.00);
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
UPDATE dbo.tbl_ingredient SET qty_on_hand = qty_on_hand - 0.500 WHERE ingredient_id = 54;
INSERT INTO dbo.tbl_stock_ledger
    (ingredient_id, ledger_type, qty, ref_type, order_id, operator_id, ledger_time, remark)
VALUES (54, 'SALES_USE', -0.500, 'ORDER', @o8, 2, SYSDATETIME(), N'T25 完成用例');
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
SET @err = 0;
BEGIN TRY
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @o8;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    SET @err = ERROR_NUMBER();
END CATCH;
DECLARE @st8 VARCHAR(20) = (SELECT order_status FROM dbo.tbl_order_header WHERE order_id = @o8);
DECLARE @ft8 DATETIME2  = (SELECT finish_time  FROM dbo.tbl_order_header WHERE order_id = @o8);
IF @err = 0 AND @st8 = 'COMPLETED' AND @ft8 IS NOT NULL
BEGIN PRINT N'  ✅ 【PASS】T25 四条都满足时允许完成，且 finish_time 自动补全'; SET @pass += 1; END
ELSE BEGIN PRINT FORMATMESSAGE(N'  ❌ 【FAIL】T25 期望成功且 finish_time 非空，实际 err=%d, status=%s, finish=%s',
           @err, ISNULL(@st8, N'(NULL)'), ISNULL(CONVERT(NVARCHAR(30), @ft8, 120), N'(NULL)')); SET @fail += 1; END;

/* 清理 T21 ~ T25 造的单与流水 */
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
DELETE FROM dbo.tbl_stock_ledger WHERE order_id IN (@oid1, @o4, @o5, @o6, @o7, @o8);
UPDATE i
   SET i.qty_on_hand = ISNULL((SELECT SUM(l.qty) FROM dbo.tbl_stock_ledger AS l
                                WHERE l.ingredient_id = i.ingredient_id), 0)
  FROM dbo.tbl_ingredient AS i
 WHERE i.ingredient_id = 54;
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
DELETE FROM dbo.tbl_order_detail WHERE order_id IN (@o4, @o5, @o6, @o7, @o8);
DELETE FROM dbo.tbl_order_header WHERE order_id IN (@o4, @o5, @o6, @o7, @o8);

/* 清理全部测试订单，确保零漂移 */
DELETE FROM dbo.tbl_order_detail WHERE order_id IN (@oid1, @oid2, @oid3);
DELETE FROM dbo.tbl_order_header WHERE order_id IN (@oid1, @oid2, @oid3);

PRINT N'============================================================';
PRINT FORMATMESSAGE(N'【触发器测试总览】总用例数: %d | 通过数: %d | 失败数: %d', @expected_total, @pass, @fail);
PRINT N'============================================================';

IF @fail > 0 OR @pass <> @expected_total
    THROW 51599, N'【触发器测试失败】存在未通过断言，请检查输出日志！', 1;
GO
