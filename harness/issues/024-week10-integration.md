# ISSUE-024 · 第 10 周任务⑥「整合」落地记录

| 项 | 值 |
|---|---|
| 提出 | DiSod · 2026-12-01 |
| 状态 | 🟢 已完成（本地验证全绿，待提交） |
| 关联 | 课程第 10 周任务⑥、`weeks/week10/README.md`、`project/docs/programmability.md` §7 |
| 影响 | `project/sql/09-programmability/{procedure,grants}.sql`、`project/sql/99-rebuild.sql`、`project/app/{dao,service}` 五处、`project/tests/regression.sql`（TC-15） |

## 0. 一句话

课程第 10 周任务⑥ 要求「上述在库内实现，应用里已实现的要替换，页面层只调用」。
这一轮把**五处**应用自己算的业务搬进了库内对象，并给程序对象补了授权；
拿不动的两处（收货、下单整体下沉）说明了原因。

## 1. 先对账，再动手

改之前先写了一个只读的对账脚本 `project/sql/10-transaction/recon-integration.sql`，
把「应用算的」和「库内对象算的」逐行比了一遍：

| 落点 | 结论 | 处理 |
|---|---|---|
| 商品销量 Top 10 | `report_dao.product_sales` 的 GROUP BY 与 `fn_sales_summary` **10/10 完全一致** | 直接换 |
| 补货建议量 | 视图 `suggested_order_qty` 与 `fn_replenish_qty` **60/60 完全一致**，差异 0 行 | 直接换 |
| 按日日报 | 形状不同：视图按日 9 列，`usp_sales_report` 是区间 6 列；实收与杯数一致，只有订单数口径不同（视图 `total_orders` 是全量接单量） | **新增 `usp_daily_report`** 返回按日 9 列 |
| 折扣 | 规则不同：函数多「满减」与「会员减 1 元」 | 换掉，并同步测试期望 |

对账这一步的价值：**先证明"换了结果一样"，再换**；不一致的地方（日报形状、折扣规则）
是设计差异，不是 bug，必须显式决定怎么处理。

## 2. 五处落点与最终形态

| # | 原来 | 现在 |
|---|---|---|
| ① | `report_dao.daily_summary` 查 `vw_daily_business_summary` | `EXEC dbo.usp_daily_report ?, ?`（新增过程） |
| ② | `report_dao.product_sales` 自己 `GROUP BY` | `SELECT … FROM dbo.fn_sales_summary(?, ?)` |
| ③ | `stock_dao.list_alerts` 读视图的 `suggested_order_qty` | `dbo.fn_replenish_qty(i.ingredient_id)` 现算（档位仍取视图） |
| ④ | `service/stock.py::loss` 先读结存再 `apply_movement` | `EXEC dbo.usp_stock_adjust ?, ?, ?, ?` |
| ⑤ | `service/ordering.py` 手写「券面额与总额取小」 | `SELECT dbo.fn_discount_amount(?, ?, ?)` |
| ＋ | 店长台只有按日表 | 新增「区间汇总」四格卡，数据来自 `dbo.usp_sales_report` |

**没动的两处，以及原因**：

- **收货**（`service/stock.py::receive`）不换 `usp_stock_adjust` —— 那个过程是「调整结存」，
  而收货要改采购明细 `qty_received`、重算移动加权成本、把单据置 `ACCEPTED`，
  语义不同，硬套会让"采购单与流水"对不上。
- **下单整体下沉**（ISSUE-021 §3 的 P-2）也不在这一轮 —— 任务⑥ 说的「上述」是第 10 周那五个对象，
  不是把整条下单链路搬进存储过程。

## 3. 授权：绕不过去的一步

应用是按登录角色 `EXECUTE AS USER` 执行 SQL 的，所以切到过程/函数之后，
`08-security/role.sql` 里没有的权限会直接被引擎以 **229** 拒绝。

新增 `project/sql/09-programmability/grants.sql`，接在 `trigger.sql` 之后跑（对象必须先存在），
矩阵 8 条：

| 对象 | 授予 | 为什么 |
|---|---|---|
| `usp_stock_adjust` | `role_stocker`, `role_manager` | 库管台报损；经理也能进库存页 |
| `usp_sales_report` | `role_manager` | 店长台区间汇总 |
| `usp_daily_report` | `role_manager` | 店长台按日日报 |
| `fn_sales_summary` | `role_manager` | 店长台商品 Top 10 |
| `fn_replenish_qty` | `role_stocker`, `role_manager` | 补货预警的建议进货量 |
| `fn_discount_amount` | `role_cashier` | 下单算折扣（会员也走收银员身份） |

⭐ **踩到一个真限制**：标量函数（`FN`）上 `GRANT SELECT` 会报
**4606「所授予或撤消的特权 SELECT 与对象不兼容」**，必须 `GRANT EXECUTE`；
内联表值函数（`IF`）才是 `GRANT SELECT`。逐条实测后改对，`99-rebuild` 自证「程序对象授权条数：8」。

## 4. 副作用与处理

1. **TC-15 权限计数变了**：店长 78/24 → **83/29**、收银 20/13 → **21/14**、库管 10/6 → **12/8**。
   回归断言同步更新（这正是 TC-15 存在的意义：授权一变，回归立刻报出来）。
2. **折扣金额变了**：新单会多出「满减」与「会员减 1 元」。
   两条 pytest 断言（`test_coupon_redeem`、`test_batch1_fixes`）按新规则更新为
   「券面额与满减取优 + 会员 1 元」，并写清为什么，避免变成"把预期改成实际"。
3. **默认发放的 6 张券**仍只有 `role_cashier` 能读，`fn_discount_amount` 在同一身份下运行，无额外授权需求。

## 5. 验证（全部实测）

| 项 | 结果 |
|---|---|
| `99-rebuild.sql` | exit 0；自证「程序对象授权条数：8」；对象数不变（18 表 / 139 字段 / 31 外键 / 49 CHECK / 22 索引 / 6 视图 / 4 角色） |
| 库内断言 | `test-function` 22/22 + `test-procedure` 22/22 + `test-trigger` 18/18 + `test-window` 30/30 + `test-recursive` 15/15 = **107** |
| 事务脚本 | `tx1`—`tx4` 全部 exit 0，结存漂移 0 |
| `regression.sql` | **21/21** |
| `pytest` | **58 passed** |
| 页面 | `/manager` 200，区间汇总显示 `1926 单 / 2579 杯 / 23762.00 元 / 12.34 元`，与 `usp_sales_report` 一致 |

## 6. 复核命令

```powershell
cd project\sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i 99-rebuild.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i 09-programmability\test-procedure.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i ..\tests\regression.sql
cd ..\app; python -m pytest -q
```

## 7. 遗留

- 收货那条仍是应用层事务（见 §2）。
- 下单整体下沉（P-2）留给 v2.0 后续批次。
- 区间汇总的「订单数」保持全量接单量口径（与视图一致），与 `usp_sales_report` 的 D 口径单数会差 37 张取消单 —— 页面上两个数字并排时已分别标注。
