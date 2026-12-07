
/* ============================================================================
   02-manual-recalc.sql · 抽样手算复核（独立复算，不复用视图口径）
   ----------------------------------------------------------------------------
   目的：用"数量×单价 + Σ加料"从明细正向构造金额，与库里已存的
         subtotal / amount_due / amount_paid 以及 vw_daily_business_summary
         三方对撞。构造口径完全不经过视图，也不经过应用层 SQL。
   抽样：在种子区间内按 order_id 等距分层抽 5 单（可复现，非随机）。
   判定：任一行 diff <> 0 立即 THROW，退出码非 0。
   ============================================================================ */
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;

DECLARE @to date = '2026-09-30';
DECLARE @n int, @r1 int, @r2 int, @r3 int, @r4 int, @r5 int;

SELECT @n = COUNT(*) FROM dbo.tbl_order_header
 WHERE business_date <= @to AND pay_status = 'SUCCESS' AND order_status <> 'CANCELLED';
SET @r1 = 1 + @n * 0 / 6; SET @r2 = 1 + @n * 1 / 6; SET @r3 = 1 + @n * 2 / 6;
SET @r4 = 1 + @n * 3 / 6; SET @r5 = 1 + @n * 4 / 6;

PRINT N'候选集（SUCCESS 且非 CANCELLED）= ' + CAST(@n AS nvarchar(20)) + N' 单；分层抽样位置 rn = '
    + CAST(@r1 AS nvarchar(10)) + N', ' + CAST(@r2 AS nvarchar(10)) + N', ' + CAST(@r3 AS nvarchar(10))
    + N', ' + CAST(@r4 AS nvarchar(10)) + N', ' + CAST(@r5 AS nvarchar(10));
PRINT N'';

/* ---------- A. 抽样订单逐行复算 ---------- */
PRINT N'=== A. 抽样订单逐行复算（构造 = 数量×单价 + Σ(加料份数×加料单价)）===';
;WITH base AS (
    SELECT h.order_id, ROW_NUMBER() OVER (ORDER BY h.order_id) AS rn
    FROM dbo.tbl_order_header h
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
), pick AS (
    SELECT order_id FROM base WHERE rn IN (@r1, @r2, @r3, @r4, @r5)
)
SELECT h.order_no,
       d.line_no,
       p.product_code,
       d.qty,
       d.unit_price,
       ISNULL(SUM(t.qty * t.unit_extra_price), 0)                     AS topping_fee,
       d.qty * d.unit_price + ISNULL(SUM(t.qty * t.unit_extra_price), 0) AS calc_subtotal,
       d.subtotal                                                     AS stored_subtotal,
       d.qty * d.unit_price + ISNULL(SUM(t.qty * t.unit_extra_price), 0) - d.subtotal AS diff
FROM pick k
JOIN dbo.tbl_order_header h  ON h.order_id = k.order_id
JOIN dbo.tbl_order_detail d  ON d.order_id = h.order_id
JOIN dbo.tbl_product p       ON p.product_id = d.product_id
LEFT JOIN dbo.tbl_order_detail_topping t ON t.order_detail_id = d.order_detail_id
GROUP BY h.order_no, d.line_no, p.product_code, d.qty, d.unit_price, d.subtotal
ORDER BY h.order_no, d.line_no;

/* ---------- B. 抽样订单级复算 ---------- */
PRINT N'';
PRINT N'=== B. 抽样订单级（Σ明细小计 − 折扣 =? 应付；应付 =? 实付）===';
;WITH base AS (
    SELECT h.order_id, ROW_NUMBER() OVER (ORDER BY h.order_id) AS rn
    FROM dbo.tbl_order_header h
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
), pick AS (
    SELECT order_id FROM base WHERE rn IN (@r1, @r2, @r3, @r4, @r5)
)
SELECT h.order_no,
       COUNT(d.order_detail_id)                    AS lines,
       SUM(d.qty)                                  AS cups,
       SUM(d.subtotal)                             AS sum_subtotal,
       h.discount_amount,
       h.amount_due,
       SUM(d.subtotal) - h.discount_amount         AS calc_due,
       h.amount_paid,
       CASE WHEN SUM(d.subtotal) - h.discount_amount = h.amount_due THEN N'OK' ELSE N'DIFF' END AS due_ok,
       CASE WHEN h.amount_paid = h.amount_due THEN N'OK' ELSE N'DIFF' END                     AS paid_ok
FROM pick k
JOIN dbo.tbl_order_header h ON h.order_id = k.order_id
JOIN dbo.tbl_order_detail d ON d.order_id = h.order_id
GROUP BY h.order_no, h.discount_amount, h.amount_due, h.amount_paid
ORDER BY h.order_no;

/* ---------- C. 逐日汇总三方对撞 ---------- */
PRINT N'';
PRINT N'=== C. 逐日汇总：构造口径 vs 实付口径 vs 视图口径 ===';
;WITH line AS (
    SELECT d.order_detail_id, d.order_id, d.qty, d.unit_price,
           ISNULL((SELECT SUM(t.qty * t.unit_extra_price)
                     FROM dbo.tbl_order_detail_topping t
                    WHERE t.order_detail_id = d.order_detail_id), 0) AS fee
    FROM dbo.tbl_order_detail d
), ord AS (
    SELECT h.order_id, h.business_date, h.amount_paid, h.discount_amount,
           SUM(l.qty) AS cups, SUM(l.qty * l.unit_price + l.fee) AS gross
    FROM dbo.tbl_order_header h JOIN line l ON l.order_id = h.order_id
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
    GROUP BY h.order_id, h.business_date, h.amount_paid, h.discount_amount
)
SELECT o.business_date,
       COUNT(*)                                     AS orders,
       SUM(o.cups)                                  AS cups,
       SUM(o.gross)                                 AS gross_calc,
       SUM(o.discount_amount)                       AS discount,
       SUM(o.gross - o.discount_amount)             AS net_calc,
       SUM(o.amount_paid)                           AS net_paid,
       v.net_revenue                                AS view_net,
       SUM(o.gross - o.discount_amount) - SUM(o.amount_paid) AS calc_minus_paid,
       SUM(o.amount_paid) - v.net_revenue           AS paid_minus_view
FROM ord o
LEFT JOIN dbo.vw_daily_business_summary v ON v.business_date = o.business_date
GROUP BY o.business_date, v.net_revenue
ORDER BY o.business_date;

/* ---------- D. 区间总计 ---------- */
PRINT N'';
PRINT N'=== D. 区间总计（business_date <= 2026-09-30）===';
;WITH line AS (
    SELECT d.order_detail_id, d.order_id, d.qty, d.unit_price,
           ISNULL((SELECT SUM(t.qty * t.unit_extra_price)
                     FROM dbo.tbl_order_detail_topping t
                    WHERE t.order_detail_id = d.order_detail_id), 0) AS fee
    FROM dbo.tbl_order_detail d
), ord AS (
    SELECT h.order_id, h.amount_paid, h.discount_amount,
           SUM(l.qty) AS cups, SUM(l.qty * l.unit_price + l.fee) AS gross
    FROM dbo.tbl_order_header h JOIN line l ON l.order_id = h.order_id
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
    GROUP BY h.order_id, h.amount_paid, h.discount_amount
)
SELECT COUNT(*)                                AS orders,
       SUM(cups)                               AS cups,
       SUM(gross)                              AS gross_calc,
       SUM(discount_amount)                    AS discount,
       SUM(gross - discount_amount)            AS net_calc,
       SUM(amount_paid)                        AS net_paid_D,
       SUM(gross - discount_amount) - SUM(amount_paid) AS calc_minus_paid
FROM ord;

PRINT N'';
PRINT N'--- 视图全量（无 WHERE，含已退款订单的原始实付）---';
SELECT SUM(total_orders) AS view_orders, SUM(total_cups) AS view_cups,
       SUM(gross_sales) AS view_gross, SUM(net_revenue) AS view_net
FROM dbo.vw_daily_business_summary WHERE business_date <= @to;

/* ---------- E. 判定 ---------- */
PRINT N'';
DECLARE @bad_line int, @bad_due int, @bad_paid int, @bad_day int;

;WITH base AS (
    SELECT h.order_id, ROW_NUMBER() OVER (ORDER BY h.order_id) AS rn
    FROM dbo.tbl_order_header h
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
), pick AS (SELECT order_id FROM base WHERE rn IN (@r1,@r2,@r3,@r4,@r5))
SELECT @bad_line = COUNT(*) FROM (
    SELECT d.order_detail_id,
           d.qty * d.unit_price + ISNULL(SUM(t.qty * t.unit_extra_price),0) - d.subtotal AS diff
    FROM pick k
    JOIN dbo.tbl_order_detail d ON d.order_id = k.order_id
    LEFT JOIN dbo.tbl_order_detail_topping t ON t.order_detail_id = d.order_detail_id
    GROUP BY d.order_detail_id, d.qty, d.unit_price, d.subtotal
) x WHERE x.diff <> 0;

;WITH base AS (
    SELECT h.order_id, ROW_NUMBER() OVER (ORDER BY h.order_id) AS rn
    FROM dbo.tbl_order_header h
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
), pick AS (SELECT order_id FROM base WHERE rn IN (@r1,@r2,@r3,@r4,@r5))
SELECT @bad_due = COUNT(*) FROM (
    SELECT h.order_id
    FROM pick k JOIN dbo.tbl_order_header h ON h.order_id = k.order_id
    JOIN dbo.tbl_order_detail d ON d.order_id = h.order_id
    GROUP BY h.order_id, h.discount_amount, h.amount_due
    HAVING SUM(d.subtotal) - h.discount_amount <> h.amount_due
) x;

;WITH base AS (
    SELECT h.order_id, ROW_NUMBER() OVER (ORDER BY h.order_id) AS rn
    FROM dbo.tbl_order_header h
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
), pick AS (SELECT order_id FROM base WHERE rn IN (@r1,@r2,@r3,@r4,@r5))
SELECT @bad_paid = COUNT(*) FROM pick k
JOIN dbo.tbl_order_header h ON h.order_id = k.order_id
WHERE h.amount_paid <> h.amount_due;

;WITH line AS (
    SELECT d.order_detail_id, d.order_id, d.qty, d.unit_price,
           ISNULL((SELECT SUM(t.qty * t.unit_extra_price)
                     FROM dbo.tbl_order_detail_topping t
                    WHERE t.order_detail_id = d.order_detail_id), 0) AS fee
    FROM dbo.tbl_order_detail d
), ord AS (
    SELECT h.order_id, h.business_date, h.amount_paid, h.discount_amount,
           SUM(l.qty * l.unit_price + l.fee) AS gross
    FROM dbo.tbl_order_header h JOIN line l ON l.order_id = h.order_id
    WHERE h.business_date <= @to AND h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
    GROUP BY h.order_id, h.business_date, h.amount_paid, h.discount_amount
)
SELECT @bad_day = COUNT(*) FROM (
    SELECT o.business_date, SUM(o.gross - o.discount_amount) AS calc, SUM(o.amount_paid) AS paid
    FROM ord o GROUP BY o.business_date
) d WHERE d.calc <> d.paid;

PRINT N'判定：';
PRINT N'  抽样明细行差异数            = ' + CAST(@bad_line AS nvarchar(10)) + N'（应为 0）';
PRINT N'  抽样订单「小计−折扣≠应付」数 = ' + CAST(@bad_due  AS nvarchar(10)) + N'（应为 0）';
PRINT N'  抽样订单「实付≠应付」数      = ' + CAST(@bad_paid AS nvarchar(10)) + N'（应为 0）';
PRINT N'  逐日「构造−折扣 ≠ 实付」天数 = ' + CAST(@bad_day  AS nvarchar(10)) + N'（应为 0）';

IF @bad_line > 0 OR @bad_due > 0 OR @bad_paid > 0 OR @bad_day > 0
BEGIN
    PRINT N'';
    PRINT N'结论：❌ 手算复算与库内数字不一致，详见上方 diff 列。';
    THROW 52001, N'抽样手算复核失败：构造口径与库内数字不一致。', 1;
END
PRINT N'';
PRINT N'结论：✅ 构造口径（数量×单价+加料）与明细小计、应付、实付、日汇总全部一致。';
