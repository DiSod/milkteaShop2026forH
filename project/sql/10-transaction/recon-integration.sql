/* ============================================================
 * 对账脚本（只读）：整合前，把「应用现在的算法」与「库内对象的算法」
 * 放在同一批输入上比对，看数字是否一致、差在哪。
 * 不修改任何数据，不建任何对象。
 * ============================================================ */
SET NOCOUNT ON;

PRINT N'=== ① 店长台日报：视图给的列 vs 过程给的列 ===';

/* 视图现在给店长台的 9 列（日报表数据源） */
SELECT TOP (3) business_date AS 营业日, total_orders AS 订单, completed_orders AS 完成,
       cancelled_orders AS 取消, total_cups AS 杯数, gross_sales AS 毛销售,
       total_discount AS 折扣, net_revenue AS 实收, member_orders AS 会员单
  FROM dbo.vw_daily_business_summary
 ORDER BY business_date DESC;

/* 过程只给 6 列（区间汇总，不是按日） */
DECLARE @p1 TABLE (开始日期 DATE, 结束日期 DATE, 订单数 INT, 销售数量 DECIMAL(18,3),
                   销售金额 DECIMAL(18,2), 会员单数 INT, 客单价 DECIMAL(10,2));
INSERT INTO @p1 EXEC dbo.usp_sales_report @start_date = '2026-09-17', @end_date = '2026-09-23';
SELECT * FROM @p1;

/* 同一区间的按日汇总（如果要把过程换成日报数据源，缺的就是这些列） */
SELECT COUNT(*) AS 区间订单数,
       SUM(CASE WHEN order_status = 'COMPLETED' THEN 1 ELSE 0 END) AS 完成单数,
       SUM(CASE WHEN order_status = 'CANCELLED' THEN 1 ELSE 0 END) AS 取消单数,
       CAST(SUM(amount_paid) AS DECIMAL(12,2)) AS 实收合计
  FROM dbo.tbl_order_header
 WHERE pay_status = 'SUCCESS' AND order_status <> 'CANCELLED'
   AND business_date BETWEEN '2026-09-17' AND '2026-09-23';

PRINT N'';
PRINT N'=== ② Top10：应用自己 GROUP BY vs fn_sales_summary ===';

/* 应用现在的写法（report_dao.product_sales，简化：同一 D 口径、按销售额取前 10） */
SELECT TOP (10) p.product_id, p.product_name,
       SUM(d.qty) AS 应用_杯数, CAST(SUM(d.subtotal) AS DECIMAL(12,2)) AS 应用_销售额
  INTO #app_top
  FROM dbo.tbl_order_detail d
  JOIN dbo.tbl_order_header h ON h.order_id = d.order_id
  JOIN dbo.tbl_product      p ON p.product_id = d.product_id
 WHERE h.pay_status = 'SUCCESS' AND h.order_status <> 'CANCELLED'
 GROUP BY p.product_id, p.product_name
 ORDER BY SUM(d.subtotal) DESC;

/* 函数的写法（列名是 qty / amount） */
SELECT TOP (10) product_id, product_name, qty, amount
  INTO #fn_top
  FROM dbo.fn_sales_summary('2026-09-17', '2026-09-23')
 ORDER BY amount DESC;

/* 逐商品比对：杯数 / 金额 */
SELECT ISNULL(a.product_id, f.product_id) AS product_id,
       ISNULL(a.product_name, f.product_name) AS 商品,
       a.应用_杯数, f.qty AS 函数_杯数,
       a.应用_销售额, f.amount AS 函数_销售额,
       CASE WHEN ISNULL(a.应用_杯数, -1) = ISNULL(f.qty, -1)
             AND ISNULL(a.应用_销售额, -1) = ISNULL(f.amount, -1) THEN N'一致' ELSE N'**不一致**' END AS 结论
  FROM #app_top a
  FULL JOIN #fn_top f ON f.product_id = a.product_id
 ORDER BY ISNULL(a.应用_销售额, f.amount) DESC;

PRINT N'';
PRINT N'=== ③ 补货量：视图 suggested_order_qty vs fn_replenish_qty ===';

SELECT i.ingredient_id, i.ingredient_name, i.qty_on_hand, i.reorder_point, i.target_level,
       v.suggested_order_qty AS 视图_建议进货,
       dbo.fn_replenish_qty(i.ingredient_id) AS 函数_补货量,
       CASE WHEN ISNULL(v.suggested_order_qty, -1) = ISNULL(dbo.fn_replenish_qty(i.ingredient_id), -1)
            THEN N'一致' ELSE N'**不一致**' END AS 结论
  FROM dbo.tbl_ingredient i
  LEFT JOIN dbo.vw_ingredient_reorder_alert v ON v.ingredient_id = i.ingredient_id
 WHERE ISNULL(v.suggested_order_qty, -1) <> ISNULL(dbo.fn_replenish_qty(i.ingredient_id), -1)
    OR v.ingredient_id IS NULL
 ORDER BY i.ingredient_id;

SELECT COUNT(*) AS 视图_原料数 FROM dbo.vw_ingredient_reorder_alert;
SELECT COUNT(*) AS 函数_非空结果数 FROM dbo.tbl_ingredient i WHERE dbo.fn_replenish_qty(i.ingredient_id) IS NOT NULL;

PRINT N'';
PRINT N'=== ④ 折扣：应用逻辑（券面额与总额取小）vs fn_discount_amount ===';

SELECT c.coupon_id, c.coupon_code, t.discount_amount AS 券面额,
       g.gross AS 订单金额,
       CASE WHEN g.gross < t.discount_amount THEN g.gross ELSE t.discount_amount END AS 应用_折扣,
       dbo.fn_discount_amount(c.member_id, g.gross, c.coupon_id) AS 函数_折扣,
       CASE WHEN (CASE WHEN g.gross < t.discount_amount THEN g.gross ELSE t.discount_amount END)
                 = dbo.fn_discount_amount(c.member_id, g.gross, c.coupon_id)
            THEN N'一致' ELSE N'**不一致**' END AS 结论
  FROM dbo.tbl_coupon c
  JOIN dbo.tbl_coupon_template t ON t.template_id = c.template_id
 CROSS JOIN (VALUES (CAST(8.00 AS DECIMAL(10,2))), (35.00), (55.00), (120.00)) AS g(gross)
 WHERE c.status = 'UNUSED'
   AND SYSDATETIME() BETWEEN c.valid_from AND c.valid_to
 ORDER BY c.coupon_id, g.gross;

/* 无券时（散客 / 会员 / 不同金额） */
SELECT g.gross AS 订单金额,
       dbo.fn_discount_amount(NULL, g.gross, NULL) AS 散客_函数折扣,
       dbo.fn_discount_amount(1, g.gross, NULL) AS 会员M001_函数折扣,
       N'应用现在一律 0' AS 应用_折扣
  FROM (VALUES (CAST(8.00 AS DECIMAL(10,2))), (35.00), (55.00), (120.00)) AS g(gross);

DROP TABLE #app_top;
DROP TABLE #fn_top;
GO
