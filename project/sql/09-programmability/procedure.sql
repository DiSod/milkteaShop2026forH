/* ============================================================
   脚本：procedure.sql
   用途：第 10 周 —— 两个存储过程（销售统计 / 库存调整）
   依赖：09-programmability/function.sql（usp_sales_report 会调用 fn_sales_summary）
   阶段：第 10 周（存储过程与函数）
   作者：DiSod
   日期：2026-11-20
   幂等：是（CREATE OR ALTER）
   ============================================================ */
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE milktea_shop;
GO

/* ------------------------------------------------------------
   1. dbo.usp_sales_report —— 销售统计
   ------------------------------------------------------------
   为什么用存储过程而不是函数：
     它要返回**两个结果集**（汇总 + 商品明细），函数做不到；
     而且它要做参数校验并"明确报错"，这也是过程的职责。
   两个结果集：
     结果集 1：一行汇总（订单数 / 销售数量 / 销售金额 / 会员单数 / 客单价）
     结果集 2：商品明细（编号 / 名称 / 杯数 / 金额 / 金额占比）
   口径：pay_status='SUCCESS' 且 order_status<>'CANCELLED'（D 口径），
         日期是**闭区间**，含首尾两天。
   空区间：汇总仍返回一行 0，不报错 —— 让调用方拿到数字，不用判断 NULL。
   ------------------------------------------------------------ */
CREATE OR ALTER PROCEDURE dbo.usp_sales_report
    @start_date DATE,
    @end_date   DATE
AS
BEGIN
    SET NOCOUNT ON;

    /* 参数校验：三种非法输入直接抛，错误号固定，方便调用方识别 */
    IF @start_date IS NULL OR @end_date IS NULL
        THROW 51401, N'销售统计：起止日期不能为空。', 1;
    IF @start_date > @end_date
        THROW 51402, N'销售统计：开始日期不能晚于结束日期。', 1;
    IF DATEDIFF(DAY, @start_date, @end_date) > 366
        THROW 51403, N'销售统计：日期跨度不能超过 366 天（防止误查全库）。', 1;

    DECLARE @orders  INT           = 0,
            @amount  DECIMAL(12,2) = 0,
            @members INT           = 0,
            @cups    DECIMAL(12,3) = 0;

    /* 订单级指标：从订单头算，避免与明细 JOIN 后行数翻倍 */
    SELECT  @orders  = COUNT(*),
            @amount  = ISNULL(SUM(h.amount_paid), 0),
            @members = ISNULL(SUM(CASE WHEN h.member_id IS NOT NULL THEN 1 ELSE 0 END), 0)
    FROM    dbo.tbl_order_header AS h
    WHERE   h.pay_status   = 'SUCCESS'
      AND   h.order_status <> 'CANCELLED'
      AND   h.business_date >= @start_date
      AND   h.business_date <= @end_date;

    /* 杯数：从明细算，同样用 D 口径过滤 */
    SELECT  @cups = ISNULL(SUM(d.qty), 0)
    FROM    dbo.tbl_order_detail AS d
    JOIN    dbo.tbl_order_header AS h ON h.order_id = d.order_id
    WHERE   h.pay_status   = 'SUCCESS'
      AND   h.order_status <> 'CANCELLED'
      AND   h.business_date >= @start_date
      AND   h.business_date <= @end_date;

    /* 结果集 1：汇总（始终一行） */
    SELECT  @start_date                                              AS 开始日期,
            @end_date                                                AS 结束日期,
            @orders                                                  AS 订单数,
            @cups                                                    AS 销售数量,
            @amount                                                  AS 销售金额,
            @members                                                 AS 会员单数,
            CAST(CASE WHEN @orders = 0 THEN 0
                      ELSE @amount / @orders END AS DECIMAL(10,2))   AS 客单价;

    /* 明细不在这个过程里返回，交给表值函数：
         SELECT * FROM dbo.fn_sales_summary(@start_date, @end_date);
       理由有二：
         1) 过程管"汇总 + 报错 + 事务"，函数管"可复用的明细查询"，职责不混；
         2) 一个过程只返回一个结果集，调用方才能 INSERT ... EXEC 抓结果做断言。
           （返回两个结果集时 SQL Server 会直接报 213，实测过。）
    */
END;
GO

/* ------------------------------------------------------------
   2. dbo.usp_stock_adjust —— 库存调整
   ------------------------------------------------------------
   为什么用存储过程：它要**写数据**（改结存 + 记流水），而且必须
   "要么都成、要么都不成" —— 这正是事务该在数据库里做的原因。
   流水类型复用现有取值（不新增类型）：
     @delta > 0 → PURCHASE_IN（盘盈/手工入库）
     @delta < 0 → LOSS（盘亏/报损）
     两者都配 ref_type='MANUAL'，order_id 与 purchase_order_id 留空，
     这样 ck_stock_ledger_ref_consistency 才能通过。
   并发：读结存时加 UPDLOCK, ROWLOCK，防止两个人同时调整把数量算错。
   ------------------------------------------------------------ */
CREATE OR ALTER PROCEDURE dbo.usp_stock_adjust
    @ingredient_id INT,
    @delta         DECIMAL(12,3),      -- 正数入库、负数出库
    @reason        NVARCHAR(200),
    @operator_id   INT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;                 -- 出任何错都回滚，不留半条数据

    /* 参数校验：五个拒绝条件 */
    IF NOT EXISTS (SELECT 1 FROM dbo.tbl_ingredient WHERE ingredient_id = @ingredient_id)
        THROW 51411, N'库存调整：原料不存在。', 1;

    IF @delta IS NULL OR @delta = 0
        THROW 51412, N'库存调整：调整数量不能为空，也不能为 0。', 1;

    IF @reason IS NULL OR LTRIM(RTRIM(@reason)) = N''
        THROW 51413, N'库存调整：必须填写调整原因。', 1;

    IF LEN(@reason) > 200
        THROW 51414, N'库存调整：原因不能超过 200 个字。', 1;

    IF NOT EXISTS (SELECT 1 FROM dbo.tbl_employee WHERE employee_id = @operator_id)
        THROW 51416, N'库存调整：操作员不存在。', 1;

    DECLARE @before    DECIMAL(12,3),
            @after     DECIMAL(12,3),
            @ledger_id INT,
            @type      VARCHAR(20),
            @msg       NVARCHAR(400);

    SET @type = CASE WHEN @delta > 0 THEN 'PURCHASE_IN' ELSE 'LOSS' END;

    BEGIN TRY
        BEGIN TRANSACTION;

        /* 本次改结存由流水解释：告知审计触发器跳过（ISSUE-027 决策 1 · 方案 B） */
        EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;

        /* 加锁读当前结存：并发下两个会话会排队，不会各读各的 */
        SELECT @before = i.qty_on_hand
        FROM   dbo.tbl_ingredient AS i WITH (UPDLOCK, ROWLOCK)
        WHERE  i.ingredient_id = @ingredient_id;

        SET @after = @before + @delta;

        /* 调整后不能为负：报错信息里带当前结存与调整量，方便定位 */
        IF @after < 0
        BEGIN
            SET @msg = N'库存调整：原料 ' + CAST(@ingredient_id AS NVARCHAR(10))
                     + N' 当前结存 ' + CAST(@before AS NVARCHAR(30))
                     + N'，调整量 ' + CAST(@delta AS NVARCHAR(30))
                     + N' 会变成负库存。';
            ROLLBACK TRANSACTION;
            THROW 51415, @msg, 1;
        END

        /* ① 改结存 */
        UPDATE dbo.tbl_ingredient
        SET    qty_on_hand = @after
        WHERE  ingredient_id = @ingredient_id;

        /* ② 记流水：qty 与 delta 同号，remark 存原因 */
        INSERT INTO dbo.tbl_stock_ledger
            (ingredient_id, ledger_type, qty, ref_type, order_id, purchase_order_id,
             operator_id, ledger_time, remark)
        VALUES
            (@ingredient_id, @type, @delta, 'MANUAL', NULL, NULL,
             @operator_id, SYSDATETIME(), @reason);

        SET @ledger_id = SCOPE_IDENTITY();

        COMMIT TRANSACTION;

        /* 清掉标记，避免污染同会话后续语句 */
        EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
        THROW;                          -- 原样抛出，错误号不丢
    END CATCH

    /* 返回一行结果，调用方可以直接显示"调整前 → 调整后" */
    SELECT  @ingredient_id AS 原料编号,
            @before        AS 调整前结存,
            @delta         AS 调整量,
            @after         AS 调整后结存,
            @type          AS 流水类型,
            @ledger_id     AS 流水号;
END;
GO


/* ------------------------------------------------------------
   3. dbo.usp_daily_report —— 按日经营日报（第 10 周任务⑥ 整合用）
   ------------------------------------------------------------
   背景：第 10 周任务⑥ 要求"应用里已实现的要替换，页面层只调用"。
   店长台原来的日报表直接 SELECT vw_daily_business_summary，
   这里把同一口径搬进过程，应用改调本过程，视图仍保留给回归断言用。

   口径与视图 vw_daily_business_summary 逐列一致（迁移前做过对账）：
     - 订单数/完成/取消：**全部订单**（含取消单，看的是接单流量）
     - 杯数/毛销售/折扣/实收/会员单：只算 D 口径
       （pay_status='SUCCESS' 且 order_status<>'CANCELLED'）
   两者故意不同源：取消单是真实发生过的接单，只是没形成营收。
   ------------------------------------------------------------ */
CREATE OR ALTER PROCEDURE dbo.usp_daily_report
    @start_date DATE,
    @end_date   DATE
AS
BEGIN
    SET NOCOUNT ON;

    IF @start_date IS NULL OR @end_date IS NULL
        THROW 51421, N'日报：起止日期不能为空。', 1;

    IF @start_date > @end_date
        THROW 51422, N'日报：开始日期不能晚于结束日期。', 1;

    IF DATEDIFF(DAY, @start_date, @end_date) > 366
        THROW 51423, N'日报：查询跨度不能超过 366 天。', 1;

    SELECT  h.business_date                                                        AS 营业日,
            COUNT(h.order_id)                                                      AS 订单,
            SUM(CASE WHEN h.order_status = 'COMPLETED' THEN 1 ELSE 0 END)          AS 完成,
            SUM(CASE WHEN h.order_status = 'CANCELLED' THEN 1 ELSE 0 END)          AS 取消,
            ISNULL(SUM(CASE WHEN h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
                            THEN c.cup_count ELSE 0 END), 0)                       AS 杯数,
            ISNULL(SUM(CASE WHEN h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
                            THEN h.amount_due + h.discount_amount ELSE 0 END), 0)  AS 毛销售,
            ISNULL(SUM(CASE WHEN h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
                            THEN h.discount_amount ELSE 0 END), 0)                 AS 折扣,
            ISNULL(SUM(CASE WHEN h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
                            THEN h.amount_paid ELSE 0 END), 0)                     AS 实收,
            ISNULL(SUM(CASE WHEN h.member_id IS NOT NULL
                             AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
                            THEN 1 ELSE 0 END), 0)                                 AS 会员单
      FROM  dbo.tbl_order_header AS h
      LEFT JOIN (
            SELECT order_id, SUM(qty) AS cup_count
              FROM dbo.tbl_order_detail
             GROUP BY order_id
      ) AS c ON c.order_id = h.order_id
     WHERE  h.business_date >= @start_date
       AND  h.business_date <= @end_date
     GROUP BY h.business_date
     ORDER BY h.business_date DESC;
END;
GO

/* ------------------------------------------------------------
 * 4. dbo.usp_complete_order
 *    第 12 周「订单完成事务」：校验 → 推进到 COMPLETED（过程走主路径、触发器兜底）。
 *    校验四条（与 trg_order_header_state_guard 的 51523—51526 一一对应）：
 *      ① 至少一条明细 ② 每条 qty > 0 ③ amount_due = Σsubtotal − discount_amount
 *      ④ 该单已有 SALES_USE 扣料流水
 *    不校验「库存是否还够」：本库下单即扣，完成时再查会误判。
 *    返回：@result 输出一句人话；失败一律 THROW（51541—51548）。
 * ------------------------------------------------------------ */
CREATE OR ALTER PROCEDURE dbo.usp_complete_order
    @order_id INT,
    @result   NVARCHAR(200) = NULL OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    IF @order_id IS NULL
        THROW 51541, N'【完成事务】订单号不能为空。', 1;

    DECLARE @status VARCHAR(20), @due DECIMAL(10,2), @disc DECIMAL(10,2);
    DECLARE @lines INT, @bad_qty INT, @sum_sub DECIMAL(12,2), @flows INT;

    SELECT @status = h.order_status, @due = h.amount_due, @disc = h.discount_amount
      FROM dbo.tbl_order_header AS h
     WHERE h.order_id = @order_id;

    IF @status IS NULL
        THROW 51542, N'【完成事务】订单不存在。', 1;

    IF @status = 'COMPLETED'
    BEGIN
        SET @result = N'订单已是完成状态，无需重复完成。';
        RETURN;
    END;

    IF @status <> 'READY'
        THROW 51543, N'【完成事务】只有「待取餐（READY）」的订单可以完成。', 1;

    SELECT @lines   = COUNT(*),
           @bad_qty = ISNULL(SUM(CASE WHEN d.qty <= 0 THEN 1 ELSE 0 END), 0),
           @sum_sub = ISNULL(SUM(d.subtotal), 0)
      FROM dbo.tbl_order_detail AS d
     WHERE d.order_id = @order_id;

    IF @lines = 0
        THROW 51544, N'【完成事务】订单没有任何明细。', 1;
    IF @bad_qty > 0
        THROW 51545, N'【完成事务】订单存在数量非正的明细。', 1;
    IF @due <> @sum_sub - @disc
        THROW 51546, N'【完成事务】订单金额与明细合计对不上。', 1;

    SELECT @flows = COUNT(*)
      FROM dbo.tbl_stock_ledger AS l
     WHERE l.order_id = @order_id AND l.ledger_type = 'SALES_USE';

    IF @flows = 0
        THROW 51547, N'【完成事务】订单没有 SALES_USE 扣料流水。', 1;

    BEGIN TRANSACTION;

    UPDATE dbo.tbl_order_header
       SET order_status = 'COMPLETED',
           finish_time  = CASE
               WHEN pay_time IS NULL OR SYSDATETIME() >= pay_time THEN SYSDATETIME()
               ELSE pay_time
           END
     WHERE order_id = @order_id
       AND order_status = 'READY';

    IF @@ROWCOUNT = 0
    BEGIN
        ROLLBACK TRANSACTION;
        THROW 51548, N'【完成事务】订单状态已被其他会话改变，请刷新后重试。', 1;
    END;

    COMMIT TRANSACTION;

    SET @result = N'订单已完成。';
END;
GO

PRINT N'【过程】四个存储过程已创建/更新：usp_sales_report、usp_stock_adjust、usp_daily_report、usp_complete_order';
GO
