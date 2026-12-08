/* ============================================================================
   第 13 周 · 并发控制实验
   【初始化】实验基线与专用测试数据
   ----------------------------------------------------------------------------
   前置：任意会话执行一次；可重复执行（幂等）
   隔离：各会话默认 READ COMMITTED
   步骤：1) 打印环境 2) 把 P、Q 结存设成 10 与 8（写调整流水，保持 A6 不变量）3) 造 1 张测试订单与 1 张测试补货单
   预期：P=10、Q=8；测试订单 1 张、测试补货单 1 张；结存漂移 0
   恢复：99-cleanup.sql
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

/* ---- 1. 环境记录（任务①要求写进证据） ---------------------------------- */
SELECT  @@SERVERNAME                        AS 实例,
        CAST(SERVERPROPERTY('ProductVersion') AS VARCHAR(30)) AS 版本,
        CAST(SERVERPROPERTY('Edition')        AS VARCHAR(60)) AS 版本类型,
        (SELECT is_read_committed_snapshot_on FROM sys.databases WHERE name = DB_NAME()) AS RCSI,
        (SELECT snapshot_isolation_state_desc FROM sys.databases WHERE name = DB_NAME()) AS 快照隔离,
        @@SPID                              AS 本会话SPID,
        /* 真实隔离级别只能从 sys.dm_exec_sessions 读；
           SESSIONPROPERTY('transaction_isolation') 不是受支持的属性，恒为 NULL */
        s.transaction_isolation_level       AS 本会话隔离级别代码,
        CASE s.transaction_isolation_level
             WHEN 2 THEN 'READ COMMITTED'
             WHEN 4 THEN 'SERIALIZABLE'
             WHEN 5 THEN 'SNAPSHOT'
             ELSE '其他'
        END                                 AS 本会话隔离级别
FROM    sys.dm_exec_sessions AS s
WHERE   s.session_id = @@SPID;

/* ---- 2. P、Q 结存设成 10 / 8：用调整流水把 Σ流水 顶到目标值，A6 始终成立 ---- */
DECLARE @P INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I019');
DECLARE @Q INT = (SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = 'I024');
IF @P IS NULL OR @Q IS NULL THROW 51701, N'实验物料 I019/I024 不存在。', 1;

DECLARE @target TABLE (id INT PRIMARY KEY, want DECIMAL(12,3));
INSERT INTO @target VALUES (@P, 10.000), (@Q, 8.000);

DECLARE @id INT, @want DECIMAL(12,3), @flow DECIMAL(12,3), @delta DECIMAL(12,3);
DECLARE cur CURSOR LOCAL FAST_FORWARD FOR SELECT id, want FROM @target;
OPEN cur;
FETCH NEXT FROM cur INTO @id, @want;
WHILE @@FETCH_STATUS = 0
BEGIN
    SELECT @flow = ISNULL(SUM(qty), 0) FROM tbl_stock_ledger WHERE ingredient_id = @id;
    SET @delta = @want - @flow;
    IF @delta <> 0
    BEGIN
        INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)
        VALUES (@id, CASE WHEN @delta > 0 THEN 'PURCHASE_IN' ELSE 'LOSS' END, @delta, 'MANUAL', 5,
                N'并发实验基线调整');
    END
    UPDATE tbl_ingredient SET qty_on_hand = @want WHERE ingredient_id = @id;
    FETCH NEXT FROM cur INTO @id, @want;
END
CLOSE cur; DEALLOCATE cur;

/* ---- 3. 测试订单（PENDING）与测试补货单（ORDERED） ------------------------ */
IF NOT EXISTS (SELECT 1 FROM tbl_order_header WHERE order_no = 'CONC-TEST-ORDER')
    INSERT INTO tbl_order_header
        (order_no, business_date, pickup_no, member_id, discount_amount, amount_due, amount_paid,
         pay_method, pay_status, order_status, order_time, cashier_id)
    VALUES ('CONC-TEST-ORDER', CAST(SYSDATETIME() AS DATE), 9001, NULL, 0, 0, 0,
            'CASH', 'SUCCESS', 'PENDING', SYSDATETIME(), 2);

IF NOT EXISTS (SELECT 1 FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO')
BEGIN
    INSERT INTO tbl_purchase_order (purchase_no, supplier_id, order_date, order_status, ordered_by)
    VALUES ('CONC-TEST-PO', (SELECT MIN(supplier_id) FROM tbl_supplier), CAST(SYSDATETIME() AS DATE), 'ORDERED', 5);
    INSERT INTO tbl_purchase_order_detail (purchase_order_id, ingredient_id, qty_ordered, qty_received, unit_price)
    VALUES ((SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = 'CONC-TEST-PO'),
            @P, 5.000, 0.000, 0.0620);
END

/* ---- 4. 基线核对 --------------------------------------------------------- */
SELECT i.ingredient_code, i.qty_on_hand,
       (SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id) AS 流水合计
FROM tbl_ingredient i WHERE i.ingredient_id IN (@P, @Q);

SELECT (SELECT COUNT(*) FROM tbl_order_header) AS 订单数,
       (SELECT COUNT(*) FROM tbl_ingredient i
         WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)) AS 结存漂移;
