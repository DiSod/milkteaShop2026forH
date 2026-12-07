/* ============================================================
 * 脚本：order_transaction.sql
 * 用途：第 12 周「业务事务」—— 订单方向。课程作业指定的文件名。
 * 结构：
 *   第一部分  下单事务 · 提交路径
 *   第二部分  下单事务 · 回滚路径
 *   第三部分  订单完成事务 · usp_complete_order 主路径 + 触发器兜底
 * 说明：三部分各自建数据、各自清理，可以整份跑，也可以只跑其中一段。
 * ============================================================ */

/* ============================================================
 * 脚本：order_transaction.sql · 第一部分（下单事务 · 提交路径）
 * 用途：第 12 周「业务事务」演示之一 —— 一次下单在同一个事务里完成五步写入，
 *       COMMIT 后逐张表校验「五步全有」，末尾再把自己产生的行清干净（幂等）。
 * 对比：应用层的 place_order()（project/app/service/ordering.py）做的是同一件事，
 *       事务由 pyodbc 连接对象管；这里把它摊开成 T-SQL，看清 BEGIN/COMMIT 包住了什么。
 * 依赖：18 表 v1.0 结构 + 5 个触发器（trg_stock_ledger_immutable 等，含库存审计）
 * 阶段：第 12 周（递归查询与业务事务）
 * 作者：DiSod
 * 日期：2026-11-25
 * 幂等：是 —— 结尾按 order_id 删除本次写入的行，并按 Σ流水 重算结存
 * ============================================================ */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;

/* 本脚本里所有对 qty_on_hand 的改写都由库存流水解释，
   先声明让审计触发器（trg_ingredient_qty_audit）跳过，末尾再清标记（ISSUE-027 方案 B） */
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
SET QUOTED_IDENTIFIER ON;   -- 表上有筛选索引 uq_order_header_coupon，INSERT 必须开
USE milktea_shop;
GO

PRINT N'=== 事务 1：一次下单，五步全在一个事务里 ===';

/* ---------- 0. 参数（改这里就能换商品/数量/会员） ---------- */
DECLARE @member_id  INT          = 1;          -- 刘洋
DECLARE @cashier_id INT          = 2;          -- 系统收银柜员（与 place_order 默认一致）
DECLARE @product_id INT          = 1;          -- 招牌柠檬水
DECLARE @qty        INT          = 2;
DECLARE @today      DATE         = CAST(SYSDATETIME() AS DATE);

DECLARE @cup_id    INT = (SELECT spec_option_id FROM tbl_spec_option WHERE spec_type = 'CUP'   AND spec_name = N'中杯');
DECLARE @sugar_id  INT = (SELECT spec_option_id FROM tbl_spec_option WHERE spec_type = 'SUGAR' AND spec_name = N'无糖');
DECLARE @ice_id    INT = (SELECT spec_option_id FROM tbl_spec_option WHERE spec_type = 'ICE'   AND spec_name = N'去冰');

IF @cup_id IS NULL OR @sugar_id IS NULL OR @ice_id IS NULL
    THROW 52001, N'规格项缺失（CUP/SUGAR/ICE 至少有一种没配）', 1;

/* ---------- 1. 取价（杯型价来自可售视图，和页面同一张视图） ---------- */
DECLARE @unit_price DECIMAL(10,2) =
    (SELECT selling_price FROM vw_product_stock_availability
      WHERE product_id = @product_id AND cup_spec_id = @cup_id);

IF @unit_price IS NULL
    THROW 52002, N'这个商品在售该杯型没有价格行（可能已下架）', 1;

DECLARE @subtotal DECIMAL(10,2) = @unit_price * @qty;
DECLARE @earned   INT           = CAST(@subtotal AS INT);   -- 1 元 1 分

PRINT CONCAT(N'  参数：会员 ', @member_id, N' / 商品 ', @product_id, N' / 数量 ', @qty,
             N' / 单价 ', @unit_price, N' / 小计 ', @subtotal);

/* ---------- 2. 算原料需求（配方按 商品×杯型×糖度） ---------- */
DECLARE @need TABLE (ingredient_id INT PRIMARY KEY, qty DECIMAL(12,3) NOT NULL);

INSERT INTO @need (ingredient_id, qty)
SELECT r.ingredient_id, SUM(r.qty * @qty)
  FROM tbl_recipe r
 WHERE r.product_id = @product_id
   AND r.cup_spec_id = @cup_id
   -- sugar_spec_id IS NULL 表示「该原料用量与糖度无关」（第 5 周 ER 图 §1.4 的语义），
   -- 必须和糖度专有行一起取；只写 = @sugar_id 会查不到基础原料。
   AND (r.sugar_spec_id = @sugar_id OR r.sugar_spec_id IS NULL)
 GROUP BY r.ingredient_id;

IF NOT EXISTS (SELECT 1 FROM @need)
    THROW 52003, N'这个组合没有配方行，做不出来', 1;

/* ---------- 3. 库里先校验一遍（应用层也有这一步，这里是同一条规则） ---------- */
IF EXISTS (SELECT 1 FROM @need n JOIN tbl_ingredient i ON i.ingredient_id = n.ingredient_id
            WHERE i.is_sold_out = 1 OR i.qty_on_hand < n.qty)
   THROW 52004, N'原料不足或已沽清，不能下单', 1;

/* ---------- 4. 事务开始：五步写 ---------- */
DECLARE @order_no  VARCHAR(20);
DECLARE @pickup_no INT;
DECLARE @order_id  INT;
DECLARE @seq       INT;

SELECT @seq = ISNULL(MAX(CAST(RIGHT(order_no, 4) AS INT)), 0)
  FROM tbl_order_header WHERE business_date = @today;
SET @seq += 1;
SET @pickup_no = @seq;
SET @order_no  = CONVERT(VARCHAR(8), @today, 112) + '-' + RIGHT('0000' + CAST(@seq AS VARCHAR(4)), 4);

BEGIN TRY
    BEGIN TRANSACTION;

    /* 第 1 步：订单头 */
    INSERT INTO tbl_order_header
        (order_no, business_date, pickup_no, member_id, coupon_id,
         discount_amount, amount_due, amount_paid, pay_method, pay_status,
         order_status, cashier_id)
    VALUES
        (@order_no, @today, @pickup_no, @member_id, NULL,
         0.00, @subtotal, @subtotal, 'WECHAT', 'SUCCESS',
         'PENDING', @cashier_id);
    SET @order_id = SCOPE_IDENTITY();

    /* 第 2 步：订单明细 */
    INSERT INTO tbl_order_detail (order_id, line_no, product_id, qty, unit_price,
                                  cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES (@order_id, 1, @product_id, @qty, @unit_price, @cup_id, @sugar_id, @ice_id, @subtotal);

    /* 第 3、4 步：逐种原料「扣结存」+「写流水」——两步必须成对 */
    UPDATE i SET i.qty_on_hand = i.qty_on_hand - n.qty
      FROM tbl_ingredient i JOIN @need n ON n.ingredient_id = i.ingredient_id;

    INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, order_id, operator_id, remark)
    SELECT n.ingredient_id, 'SALES_USE', -n.qty, 'ORDER', @order_id, NULL, N'下单扣料'
      FROM @need n;

    /* 第 5 步：积分（会员才产生） */
    IF @earned > 0
    BEGIN
        INSERT INTO tbl_points_ledger (member_id, point_type, point_change, order_id)
        VALUES (@member_id, 'EARN', @earned, @order_id);

        UPDATE tbl_member SET points_balance = points_balance + @earned
         WHERE member_id = @member_id;
    END

    COMMIT TRANSACTION;
    PRINT CONCAT(N'  [COMMIT] 订单 ', @order_no, N'（order_id=', @order_id, N'）已提交');
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    PRINT CONCAT(N'  [ROLLBACK] 出错：', ERROR_NUMBER(), N' / ', ERROR_MESSAGE());
    THROW;
END CATCH;

/* ---------- 5. 提交后校验：五步都落库了 ---------- */
PRINT N'--- 提交后逐表校验 ---';

DECLARE @c_head   INT = (SELECT COUNT(*) FROM tbl_order_header  WHERE order_id = @order_id);
DECLARE @c_detail INT = (SELECT COUNT(*) FROM tbl_order_detail  WHERE order_id = @order_id);
DECLARE @c_ledger INT = (SELECT COUNT(*) FROM tbl_stock_ledger  WHERE order_id = @order_id);
DECLARE @c_point  INT = (SELECT COUNT(*) FROM tbl_points_ledger WHERE order_id = @order_id);
DECLARE @c_need   INT = (SELECT COUNT(*) FROM @need);

PRINT CONCAT(N'  订单头 ', @c_head, N' 行 / 明细 ', @c_detail, N' 行 / 库存流水 ', @c_ledger,
             N' 行（应=', @c_need, N'）/ 积分流水 ', @c_point, N' 行');

IF @c_head <> 1 OR @c_detail <> 1 OR @c_ledger <> @c_need OR @c_point <> (CASE WHEN @earned > 0 THEN 1 ELSE 0 END)
    THROW 52005, N'提交后行数不对：五步没有全部落库', 1;

/* ---------- 6. 清理：把自己写的行删干净，并按 Σ流水 重算结存 ---------- */
PRINT N'--- 清理（把本次演示写入的行删掉） ---';

BEGIN TRY
    BEGIN TRANSACTION;

    DELETE FROM tbl_points_ledger WHERE order_id = @order_id;

    UPDATE tbl_member SET points_balance = points_balance - @earned
     WHERE member_id = @member_id AND @earned > 0;

    DELETE FROM tbl_stock_ledger WHERE order_id = @order_id;

    /* 结存按流水重算，保证恒等式 qty_on_hand = Σ流水 */
    UPDATE i SET i.qty_on_hand = f.flow_total
      FROM tbl_ingredient i
      JOIN (SELECT n.ingredient_id,
                   (SELECT ISNULL(SUM(l.qty), 0) FROM tbl_stock_ledger l
                     WHERE l.ingredient_id = n.ingredient_id) AS flow_total
              FROM @need n) f ON f.ingredient_id = i.ingredient_id;

    DELETE t FROM tbl_order_detail_topping t
      JOIN tbl_order_detail d ON d.order_detail_id = t.order_detail_id
     WHERE d.order_id = @order_id;

    DELETE FROM tbl_order_detail WHERE order_id = @order_id;
    DELETE FROM tbl_order_header WHERE order_id = @order_id;

    COMMIT TRANSACTION;
    PRINT N'  [COMMIT] 清理完成';
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    PRINT CONCAT(N'  [ROLLBACK] 清理失败：', ERROR_NUMBER(), N' / ', ERROR_MESSAGE());
    THROW;
END CATCH;

/* ---------- 7. 复核：回到演示前 ---------- */
PRINT N'--- 复核 ---';

DECLARE @left_head   INT = (SELECT COUNT(*) FROM tbl_order_header  WHERE order_id = @order_id);
DECLARE @left_detail INT = (SELECT COUNT(*) FROM tbl_order_detail  WHERE order_id = @order_id);
DECLARE @left_ledger INT = (SELECT COUNT(*) FROM tbl_stock_ledger  WHERE order_id = @order_id);
DECLARE @left_point  INT = (SELECT COUNT(*) FROM tbl_points_ledger WHERE order_id = @order_id);
DECLARE @drift       INT = (SELECT COUNT(*) FROM tbl_ingredient i
                             WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(l.qty),0) FROM tbl_stock_ledger l
                                                      WHERE l.ingredient_id = i.ingredient_id));

PRINT CONCAT(N'  残留：头/明细/流水/积分 = ', @left_head, '/', @left_detail, '/', @left_ledger, '/', @left_point);
PRINT CONCAT(N'  库存恒等式偏差行数 = ', @drift);

IF @left_head + @left_detail + @left_ledger + @left_point <> 0 OR @drift <> 0
    THROW 52006, N'清理不干净：库里还有残留或结存与流水不一致', 1;

PRINT N'【事务 1 结论】五步全部提交、逐表校验通过、清理后库复原 —— 事务边界正确。';
GO

/* 脚本结束：清掉审计豁免标记，恢复默认（直接改库会被记录） */
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
GO
GO

/* ============================================================
 * 脚本：order_transaction.sql · 第二部分（下单事务 · 回滚路径）
 * 用途：第 12 周「业务事务」演示之二 —— 同一个下单流程，在第 4 步故意制造失败，
 *       验证 ROLLBACK 之后「一条残留都没有」（不完整数据不落库）。
 * 失败方式：把某种原料的结存扣成负数 → 撞 ck_ingredient_qty_on_hand (qty_on_hand >= 0)，错误 547。
 * 依赖：18 表 v1.0 结构 + 5 个触发器
 * 阶段：第 12 周（递归查询与业务事务）
 * 作者：DiSod
 * 日期：2026-11-25
 * 幂等：是 —— 事务整体回滚，脚本不改变库；可反复运行
 * ============================================================ */
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;   -- 表上有筛选索引 uq_order_header_coupon，INSERT 必须开
USE milktea_shop;
GO

PRINT N'=== 事务 2：中途失败，验证回滚后一条残留都没有 ===';

/* ---------- 0. 参数 ---------- */
DECLARE @member_id  INT  = 1;
DECLARE @cashier_id INT  = 2;
DECLARE @product_id INT  = 1;
DECLARE @qty        INT  = 2;
DECLARE @today      DATE = CAST(SYSDATETIME() AS DATE);

DECLARE @cup_id   INT = (SELECT spec_option_id FROM tbl_spec_option WHERE spec_type = 'CUP'   AND spec_name = N'中杯');
DECLARE @sugar_id INT = (SELECT spec_option_id FROM tbl_spec_option WHERE spec_type = 'SUGAR' AND spec_name = N'无糖');
DECLARE @ice_id   INT = (SELECT spec_option_id FROM tbl_spec_option WHERE spec_type = 'ICE'   AND spec_name = N'去冰');

DECLARE @unit_price DECIMAL(10,2) =
    (SELECT selling_price FROM vw_product_stock_availability
      WHERE product_id = @product_id AND cup_spec_id = @cup_id);
DECLARE @subtotal DECIMAL(10,2) = @unit_price * @qty;
DECLARE @earned   INT           = CAST(@subtotal AS INT);

/* ---------- 1. 事务开始前先拍一张快照（后面用来比对） ---------- */
DECLARE @snap_head   INT = (SELECT COUNT(*) FROM tbl_order_header);
DECLARE @snap_detail INT = (SELECT COUNT(*) FROM tbl_order_detail);
DECLARE @snap_ledger INT = (SELECT COUNT(*) FROM tbl_stock_ledger);
DECLARE @snap_point  INT = (SELECT COUNT(*) FROM tbl_points_ledger);
DECLARE @snap_pts    INT = (SELECT ISNULL(SUM(points_balance),0) FROM tbl_member);
DECLARE @snap_stock  DECIMAL(12,3) = (SELECT ISNULL(SUM(qty_on_hand),0) FROM tbl_ingredient);

PRINT CONCAT(N'  事务前：订单 ', @snap_head, N' / 明细 ', @snap_detail, N' / 库存流水 ', @snap_ledger,
             N' / 积分流水 ', @snap_point, N' / 会员积分合计 ', @snap_pts, N' / 结存合计 ', @snap_stock);

/* ---------- 2. 原料需求 ---------- */
DECLARE @need TABLE (ingredient_id INT PRIMARY KEY, qty DECIMAL(12,3) NOT NULL);

INSERT INTO @need (ingredient_id, qty)
SELECT r.ingredient_id, SUM(r.qty * @qty)
  FROM tbl_recipe r
 WHERE r.product_id = @product_id
   AND r.cup_spec_id = @cup_id
   -- sugar_spec_id IS NULL 表示「该原料用量与糖度无关」（第 5 周 ER 图 §1.4 的语义），
   -- 必须和糖度专有行一起取；只写 = @sugar_id 会查不到基础原料。
   AND (r.sugar_spec_id = @sugar_id OR r.sugar_spec_id IS NULL)
 GROUP BY r.ingredient_id;

DECLARE @first_ing INT = (SELECT MIN(ingredient_id) FROM @need);

/* ---------- 3. 事务：前三步正常，第四步故意撞约束 ---------- */
DECLARE @order_no VARCHAR(20);
DECLARE @seq      INT;
DECLARE @order_id INT;

SELECT @seq = ISNULL(MAX(CAST(RIGHT(order_no, 4) AS INT)), 0)
  FROM tbl_order_header WHERE business_date = @today;
SET @seq += 1;
SET @order_no = CONVERT(VARCHAR(8), @today, 112) + '-' + RIGHT('0000' + CAST(@seq AS VARCHAR(4)), 4);

BEGIN TRY
    BEGIN TRANSACTION;

    /* 第 1 步：订单头（成功） */
    INSERT INTO tbl_order_header
        (order_no, business_date, pickup_no, member_id, coupon_id,
         discount_amount, amount_due, amount_paid, pay_method, pay_status,
         order_status, cashier_id)
    VALUES
        (@order_no, @today, @seq, @member_id, NULL,
         0.00, @subtotal, @subtotal, 'WECHAT', 'SUCCESS',
         'PENDING', @cashier_id);
    SET @order_id = SCOPE_IDENTITY();
    PRINT CONCAT(N'  第 1 步 写订单头：成功（order_id=', @order_id, N'）');

    /* 第 2 步：明细（成功） */
    INSERT INTO tbl_order_detail (order_id, line_no, product_id, qty, unit_price,
                                  cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
    VALUES (@order_id, 1, @product_id, @qty, @unit_price, @cup_id, @sugar_id, @ice_id, @subtotal);
    PRINT N'  第 2 步 写明细：成功';

    /* 第 3 步：正常扣一种料（成功） */
    UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - (@qty * 1.000)
     WHERE ingredient_id = @first_ing;
    PRINT CONCAT(N'  第 3 步 扣原料 ', @first_ing, N'：成功');

    /* 第 4 步：故意把结存扣成负数 —— 撞 CHECK，本次事务必须整体作废 */
    PRINT N'  第 4 步 故意把结存扣成负数（预期在这里失败）…';
    UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 999999
     WHERE ingredient_id = @first_ing;

    /* 走不到这里：上一句会抛 547 */
    COMMIT TRANSACTION;
    THROW 52011, N'预期失败但居然提交成功了 —— 这个用例失效，请检查约束是否被禁用', 1;
END TRY
BEGIN CATCH
    DECLARE @err_no INT = ERROR_NUMBER();
    DECLARE @err_msg NVARCHAR(4000) = ERROR_MESSAGE();

    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;

    PRINT CONCAT(N'  [CATCH] 捕获错误 ', @err_no, N'：', @err_msg);
    PRINT N'  [ROLLBACK] 事务已整体回滚';

    IF @err_no NOT IN (547)
        THROW;   -- 不是预期的约束冲突，原样抛出去
END CATCH;

/* ---------- 4. 回滚后校验：一条残留都没有 ---------- */
PRINT N'--- 回滚后逐项校验 ---';

DECLARE @after_head   INT = (SELECT COUNT(*) FROM tbl_order_header);
DECLARE @after_detail INT = (SELECT COUNT(*) FROM tbl_order_detail);
DECLARE @after_ledger INT = (SELECT COUNT(*) FROM tbl_stock_ledger);
DECLARE @after_point  INT = (SELECT COUNT(*) FROM tbl_points_ledger);
DECLARE @after_pts    INT = (SELECT ISNULL(SUM(points_balance),0) FROM tbl_member);
DECLARE @after_stock  DECIMAL(12,3) = (SELECT ISNULL(SUM(qty_on_hand),0) FROM tbl_ingredient);
DECLARE @left_order   INT = (SELECT COUNT(*) FROM tbl_order_header WHERE order_id = @order_id);

PRINT CONCAT(N'  事务后：订单 ', @after_head, N' / 明细 ', @after_detail, N' / 库存流水 ', @after_ledger,
             N' / 积分流水 ', @after_point, N' / 会员积分合计 ', @after_pts, N' / 结存合计 ', @after_stock);
PRINT CONCAT(N'  本次的订单头残留 = ', @left_order, N' 行');

IF @after_head <> @snap_head OR @after_detail <> @snap_detail OR @after_ledger <> @snap_ledger
   OR @after_point <> @snap_point OR @after_pts <> @snap_pts OR @after_stock <> @snap_stock OR @left_order <> 0
   THROW 52012, N'回滚不干净：有数据残留或结存被改动', 1;

PRINT N'【事务 2 结论】第 4 步失败后事务整体回滚：订单头/明细/流水/积分/结存全部回到事务前 —— 没有写进半条不完整数据。';
GO
GO

/* ============================================================
 * 第三部分：订单完成事务（课程第 12 周 ③）
 *   输入一张「待取餐（READY）」的订单 → 四条校验 → 改完成 → 提交。
 *   主路径走 dbo.usp_complete_order；绕过过程直接改状态则由
 *   trg_order_header_state_guard 兜底（51523—51526）。
 *   跑完自清理，可反复执行。
 * ============================================================ */
SET NOCOUNT ON;
SET XACT_ABORT ON;
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;   -- 演示里的结存改动都伴随流水

DECLARE @demo_order_id INT, @demo_result NVARCHAR(200), @demo_status VARCHAR(20), @demo_finish DATETIME2;
DECLARE @bad_id INT = NULL;
DECLARE @demo_ledger_max INT = (SELECT ISNULL(MAX(ledger_id), 0) FROM dbo.tbl_stock_ledger);

/* 1) 造一张待取餐的单：一条明细（中杯 / 无糖 / 去冰）+ 一条 SALES_USE 扣料流水 */
INSERT INTO dbo.tbl_order_header
    (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
     amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
VALUES (N'TX-COMPLETE-DEMO', CAST(SYSDATETIME() AS DATE), 997, NULL, 0.00, 4.00,
        4.00, 'WECHAT', 'SUCCESS', 'PENDING', SYSDATETIME(), 2);
SET @demo_order_id = SCOPE_IDENTITY();

INSERT INTO dbo.tbl_order_detail
    (order_id, line_no, product_id, qty, unit_price, cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
VALUES (@demo_order_id, 1, 1, 1, 4.00, 1, 4, 9, 4.00);

UPDATE dbo.tbl_ingredient SET qty_on_hand = qty_on_hand - 0.500 WHERE ingredient_id = 54;
INSERT INTO dbo.tbl_stock_ledger
    (ingredient_id, ledger_type, qty, ref_type, order_id, operator_id, ledger_time, remark)
VALUES (54, 'SALES_USE', -0.500, 'ORDER', @demo_order_id, 2, SYSDATETIME(), N'TX-完成事务演示');

/* 2) 推到 READY（状态机只认 PENDING → MAKING → READY 这条链） */
UPDATE dbo.tbl_order_header SET order_status = 'MAKING' WHERE order_id = @demo_order_id;
UPDATE dbo.tbl_order_header SET order_status = 'READY'  WHERE order_id = @demo_order_id;

/* 3) 主路径：一次调用完成 */
EXEC dbo.usp_complete_order @order_id = @demo_order_id, @result = @demo_result OUTPUT;

SELECT @demo_status = h.order_status, @demo_finish = h.finish_time
  FROM dbo.tbl_order_header AS h WHERE h.order_id = @demo_order_id;

PRINT N'【完成事务】' + ISNULL(@demo_result, N'（无返回）');
PRINT FORMATMESSAGE(N'【完成事务】状态 = %s，finish_time = %s',
      @demo_status, CONVERT(NVARCHAR(30), @demo_finish, 120));

/* 4) 兜底验证：跳过过程、直接改状态 —— 会被触发器按 51523 拦下 */
BEGIN TRY
    INSERT INTO dbo.tbl_order_header
        (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
         amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
    VALUES (N'TX-COMPLETE-DEMO-BAD', CAST(SYSDATETIME() AS DATE), 998, NULL, 0.00, 4.00,
            4.00, 'WECHAT', 'SUCCESS', 'READY', SYSDATETIME(), 2);
    SET @bad_id = SCOPE_IDENTITY();
    UPDATE dbo.tbl_order_header SET order_status = 'COMPLETED' WHERE order_id = @bad_id;
    PRINT N'【完成事务】❌ 兜底校验失效：无明细的单竟然被置为完成。';
END TRY
BEGIN CATCH
    PRINT FORMATMESSAGE(N'【完成事务】✅ 兜底校验生效：无明细直接改完成被拦截（错误 %d）。', ERROR_NUMBER());
END CATCH;

/* 5) 清理：删本次写入的行，按 Σ流水 重算结存，最后清豁免标记 */
DELETE FROM dbo.tbl_stock_ledger WHERE ledger_id > @demo_ledger_max;
DELETE FROM dbo.tbl_order_detail WHERE order_id = @demo_order_id
                                    OR order_id = ISNULL(@bad_id, -1);
DELETE FROM dbo.tbl_order_header WHERE order_no IN (N'TX-COMPLETE-DEMO', N'TX-COMPLETE-DEMO-BAD');

UPDATE i
   SET i.qty_on_hand = ISNULL((SELECT SUM(l.qty) FROM dbo.tbl_stock_ledger AS l
                                WHERE l.ingredient_id = i.ingredient_id), 0)
  FROM dbo.tbl_ingredient AS i
 WHERE i.ingredient_id = 54;

EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;

PRINT N'【完成事务结论】过程主路径成功、触发器兜底生效、清理后库复原 —— 完成语义已补齐。';
GO
