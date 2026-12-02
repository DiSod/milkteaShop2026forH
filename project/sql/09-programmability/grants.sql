/* ============================================================
 * 09-programmability / grants.sql — 程序对象的执行与查询授权
 * ------------------------------------------------------------
 * 为什么单独一个文件、放在最后跑：
 *   1) 08-security/role.sql 跑在这些对象**创建之前**，那时 GRANT 会报对象不存在；
 *   2) 第 7 周起我们的原则是"逐对象授权"，不给人 SCHEMA::dbo 全权
 *      （见 ISSUE-014 与角色授权的历史教训）；
 *   3) 应用层是按登录角色 EXECUTE AS USER 执行 SQL 的，没有这几条授权，
 *      服务层调用过程/函数会直接被引擎以 229 拒绝。
 *
 * 授权矩阵（与页面权限一一对应）：
 *   usp_stock_adjust     STOCKER / MANAGER   —— 库管台报损（经理也能进库存页）
 *   usp_sales_report     MANAGER             —— 店长台区间汇总
 *   usp_daily_report     MANAGER             —— 店长台按日日报
 *   fn_sales_summary     MANAGER             —— 店长台商品 Top 10（内联 TVF，授 SELECT）
 *   fn_replenish_qty     STOCKER / MANAGER   —— 补货预警的建议进货量（标量函数，授 EXECUTE）
 *   fn_discount_amount   CASHIER             —— 下单算折扣（会员也走收银员身份；标量函数，授 EXECUTE）
 *   usp_create_order     CASHIER / MANAGER   —— 下单下沉存储过程（EXECUTE AS OWNER，P-2）
 *   usp_cancel_order     CASHIER / MAKER / MANAGER —— 取消待制作订单（会员自助/制作台代取消/店长，P-2）
 *
 * 注意：标量函数（FN）只能 GRANT EXECUTE，授 SELECT 会报 4606「特权与对象不兼容」；
 *       内联表值函数（IF）则授 SELECT。这是两者权限模型的差别，实测过。
 *
 * 幂等：GRANT 重复执行不报错。
 * ============================================================ */
USE milktea_shop;
GO

SET NOCOUNT ON;
GO

GRANT EXECUTE ON dbo.usp_stock_adjust     TO role_stocker;
GRANT EXECUTE ON dbo.usp_stock_adjust     TO role_manager;
GRANT EXECUTE ON dbo.usp_sales_report     TO role_manager;
GRANT EXECUTE ON dbo.usp_daily_report     TO role_manager;
GRANT SELECT  ON dbo.fn_sales_summary     TO role_manager;   -- 内联表值函数：SELECT
GRANT EXECUTE ON dbo.fn_replenish_qty     TO role_stocker;   -- 标量函数：EXECUTE
GRANT EXECUTE ON dbo.fn_replenish_qty     TO role_manager;   -- 标量函数：EXECUTE
GRANT EXECUTE ON dbo.fn_discount_amount   TO role_cashier;   -- 标量函数：EXECUTE
GRANT EXECUTE ON dbo.usp_create_order     TO role_cashier;   -- P-2 下单存储过程
GRANT EXECUTE ON dbo.usp_create_order     TO role_manager;   -- P-2 收银台经理代下单
GRANT EXECUTE ON dbo.usp_cancel_order     TO role_cashier;   -- P-2 会员自助取消
GRANT EXECUTE ON dbo.usp_cancel_order     TO role_maker;     -- P-2 制作台代取消
GRANT EXECUTE ON dbo.usp_cancel_order     TO role_manager;   -- P-2 店长代取消
GO

/* 自证：把刚授出去的权逐条念一遍，条数不对就报错 */
DECLARE @n INT;
SELECT @n = COUNT(*)
  FROM sys.database_permissions p
  JOIN sys.database_principals  r ON r.principal_id = p.grantee_principal_id
 WHERE r.name IN ('role_stocker', 'role_manager', 'role_cashier', 'role_maker')
   AND p.class = 1
   AND p.major_id IN (OBJECT_ID('dbo.usp_stock_adjust'), OBJECT_ID('dbo.usp_sales_report'),
                      OBJECT_ID('dbo.usp_daily_report'), OBJECT_ID('dbo.fn_sales_summary'),
                      OBJECT_ID('dbo.fn_replenish_qty'), OBJECT_ID('dbo.fn_discount_amount'),
                      OBJECT_ID('dbo.usp_create_order'), OBJECT_ID('dbo.usp_cancel_order'));

IF @n <> 13
    THROW 51499, N'【授权】程序对象授权条数不等于 13，请核对 grants.sql。', 1;

PRINT N'【授权】程序对象授权条数：' + CAST(@n AS NVARCHAR(10)) + N'（应为 13）';
GO
