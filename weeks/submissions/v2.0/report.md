# 阶段三报告 · v2.0 · 程序对象、窗口与事务

> 小组：DiSod（胡博锐）· 何争霖　　阶段：第 10—13 周《数据库编程与事务处理》
> 仓库：`DiSod/milkteaShop2026forH`　分支：`main`
>
> 每个数字都能在仓库里用脚本重算——算不出来的不写。重跑方式见
> [`README.md`](README.md) 的「复现」一节与 [`capture.ps1`](capture.ps1)（一条命令跑 11 组，输出落 `result/`）。

# 0. 先说这一阶段我们干了什么

v1.0 交完时，我们的库是「18 张表 + 4 个角色 + 一个能跑的应用」，但**一条业务规则都没落在数据库里**：
下单扣料、算折扣、查报表，全在 Python 里。老师在第 10 周的任务里写得很直接——
「把业务规则落实到存储过程、函数、触发器」。

所以这三周做的事可以一句话说完：**把该在库里做的事搬回库里，并且每一件都有正反例和断言兜着。**

| 类别 | 数量 | 落点 |
|---|---:|---|
| 存储过程 | 4 | `project/sql/09-programmability/procedure.sql`（`usp_sales_report`、`usp_stock_adjust`、`usp_daily_report`、`usp_complete_order`） |
| 函数（标量 2 + 内联表值 1） | 3 | `project/sql/09-programmability/function.sql` |
| 触发器 | 5 | `project/sql/09-programmability/trigger.sql` |
| 分析查询脚本 | 9 段 | `window_query.sql`（窗口 6 段）、`recursive_query.sql`（递归 3 段） |
| 业务事务脚本 | 2 个文件 | `project/sql/10-transaction/order_transaction.sql`（下单提交 / 回滚 / 订单完成）、`restock_transaction.sql`（补货提交 / 回滚） |
| 并发与死锁实验 | 7 组 | `concurrency-guide.sql`、`concurrency/`（29 个分会话脚本）、3 个 Python 套件 |
| 库内断言 | **118 条** | 五个 `test-*.sql`（22 + 26 + 25 + 30 + 15） |
| 回归断言 | **22 项** | `project/tests/regression.sql` |
| 应用层测试 | **65 条** | `project/app/tests/` |

规模没有膨胀：**还是 18 张表 / 139 字段 / 49 CHECK / 31 外键 / 22 索引 / 6 视图 / 4 角色**，
第 10—13 周**一张表都没加**（ISSUE-021 §3 定的冻结线，ISSUE-027 决策 1 又确认了一次）。

| 校验项 | 命令 | 结果 |
|---|---|---|
| 结构规模 | `SQL_REBUILD_VERIFY()` | 18 表 / 139 字段 / 31 外键 / 49 CHECK / 22 索引 / 6 视图 / 4 角色 |
| 全库回归 | `project/tests/regression.sql` | **22/22** |
| 库内断言 | 五个 `test-*.sql` | **118/118** |
| 应用层 | `pytest` | **65 passed** |
| 负控 | `project/tests/mutation-check.ps1` | 注入 11 / 捕获 11 / 盲区 0 |

# 1. 设计：什么留在应用层，什么搬进库

## 1.1 三条线：怎么判断一个逻辑该放哪一层

v1.0 定的三层边界（`web/` 不写 SQL、`service/` 不碰 pyodbc、`dao/` 唯一拼 SQL）解决的是「代码放哪」。
这一阶段要解决的是另一个问题：**同一件事，为什么有的写进过程、有的留在 Python？**

我们最后用的是三条判据，逐条落地：

1. **会不会被第二个调用方用到** —— `fn_sales_summary` 被报表页、`usp_sales_report`、测试三处调用，
   所以必须是函数；而「下单」只有一个入口，留在 service 层。
2. **要不要改数据 + 要不要一个事务** —— 改数据且要原子性的（库存调整）做成过程；
   只算不写的（折扣、补货量）做成函数。
3. **错了该怎么让调用方知道** —— 过程能 `THROW`（错误号 51411…），函数不能
   （一抛整条 `SELECT` 全废），所以函数用返回值/NULL 表达「算不出来」。

## 1.2 九个对象：签名与分工

| 对象 | 类型 | 一句话职责 | 关键约束 |
|---|---|---|---|
| `usp_sales_report` | 过程 | 按日期区间出销售汇总（7 列） | 空参/起止颠倒/超 366 天分别抛 51401/51402/51403；**只返回一个结果集** |
| `usp_stock_adjust` | 过程 | 调整库存并写流水 | 六种拒绝（51411—51416）；`UPDLOCK` 读结存；`XACT_ABORT` + `TRY/CATCH` |
| `usp_daily_report` | 过程 | 按日经营日报（9 列，口径与视图逐列对齐） | 空参/起止颠倒/超 366 天分别抛 51421/51422/51423 |
| `usp_complete_order` | 过程 | 完成一张订单（READY → COMPLETED） | 51541—51548 八种拒绝；`WHERE order_status='READY'` 乐观并发；幂等（已完成直接返回） |
| `fn_replenish_qty` | 标量函数 | 按水位算补货量 | 达标返回 0，编号不存在返回 **NULL**，永不为负 |
| `fn_sales_summary` | 内联 TVF | 商品级销售明细 | 能直接 `SELECT * FROM …()`；非法参数返回空集 |
| `fn_discount_amount` | 标量函数 | 算折扣金额 | 券与满减**取大不叠加**，会员再减 1，总额不超过订单金额 |
| `usp_create_order` | 过程 | 一条语句完成下单（扣料 / 用券 / 计积分） | 51431/51436；`EXECUTE AS OWNER`；按 `ingredient_id` 升序 `UPDLOCK`；单结果集 |
| `usp_cancel_order` | 过程 | 取消 `PENDING` 单并回冲 | 51441/51442/51448/51449；同锁序；返回回冲原料数 / 扣回积分 / 是否退券 |

## 1.3 触发器：只在「防篡改」的地方用

五个触发器里有四个是**集合级**（`FOR INSERT, UPDATE, DELETE`），第五个 `trg_ingredient_qty_audit` 是 `AFTER UPDATE` 的库存审计：

| 触发器 | 防什么 |
|---|---|
| `trg_stock_ledger_immutable` | 库存流水被改；非 dbo 被删；dbo 删 24 小时前的历史 |
| `trg_points_ledger_immutable` | 同上（积分流水） |
| `trg_order_detail_spec_type_guard` | 明细上的杯型/糖度/冰量填成别的规格类别 |
| `trg_order_header_state_guard` | 订单状态跳态、终态回退；到 `COMPLETED` 自动补 `finish_time`；**完成前四项内容校验**（51523—51526） |
| `trg_ingredient_qty_audit` | `qty_on_hand ≠ Σ流水` 时补一条 `MANUAL` 审计流水并自愈（不改表结构的前提下留痕） |

为什么不用「下单后自动扣料」这种业务触发器：**扣料逻辑已经在 `place_order` 里，而且需要先校验库存**，
触发器里做这件事会让「库存不足」从「返回 409」变成「插入失败 500」。触发器只用在不影响正常流程的地方。

那第四个触发器的「完成前四项校验」为什么能做？因为它是**兜底**：主路径是 `usp_complete_order` 先查一遍，
触发器只在有人绕过过程直接 `UPDATE` 状态时拦。两项都上线前我们用历史数据反证过：
1,894 张 `COMPLETED` 单里，无明细 **0**、数量非正 **0**、金额不符 **0**、无扣料流水 **0** —— 不会把历史单判红。

## 1.4 事务边界：一次下单到底包住了什么

```
BEGIN TRANSACTION
  ① INSERT tbl_order_header        订单头
  ② INSERT tbl_order_detail        明细
  ③ UPDATE tbl_ingredient          扣结存
  ④ INSERT tbl_stock_ledger        写流水（与 ③ 必须成对）
  ⑤ INSERT points_ledger + UPDATE member
COMMIT
```

这五步**要么全有、要么全无**。v1.0 时这件事由 Python 的 `with db.open_session() as s:` 保证，
这一阶段我们用 `order_transaction.sql` 的前两部分把同一件事摊成 T-SQL，
让「事务包住了什么」可以直接指着看。

五个事务入口的边界（谁开事务、写哪些表）另有一页汇总：`project/sql/10-transaction/README.md`
《事务入口与测试数据》。

# 2. 实现：逐个对象是怎么做出来的

> 这一章按「解决了什么、怎么验」写，每个对象末尾给出实测输出。

## 2.1 三个函数

**`fn_replenish_qty(@ingredient_id)`** —— 补货建议量。目标水位取 `target_level`，没配就用
`reorder_point * 2` 兜底；`gap = target - qty_on_hand`，`gap <= 0` 返回 0。
**编号不存在时返回 NULL 而不是抛错**，这条是刻意的：函数会被放在 `SELECT` 里用，一个坏编号抛异常
会让整条查询失败，把「查不存在的编号」变成灾难。

```sql
SELECT dbo.fn_replenish_qty(19)     -- 3740.000  （I019 布丁粉：目标 4000 − 结存 260）
SELECT dbo.fn_replenish_qty(99999)  -- NULL      （编号不存在）
```

这个函数被库管台的预警列表直接调用（`stock_dao.list_alerts` 读它替代原来"自己算"的视图建议量），
旧的 11 列顺序保持不变 —— 换实现不换契约。

**`fn_sales_summary(@start_date, @end_date)`** —— 内联表值函数，按商品出销售明细。
口径与 D 口径一致（`pay_status='SUCCESS'` 且 `order_status<>'CANCELLED'`）；闭区间含首尾两天。
参数非法（NULL 或起止颠倒）时**返回空集而不抛错** —— 内联 TVF 里一 `THROW` 就破坏内联，校验交给外层过程。

```sql
SELECT COUNT(*) AS products, SUM(qty) AS cups, SUM(amount) AS amt
FROM dbo.fn_sales_summary('2026-09-18','2026-09-23');   -- 29 | 2245 | 20752.00
SELECT COUNT(*) FROM dbo.fn_sales_summary('2026-09-25','2026-09-23');  -- 0（起止颠倒→空集）
```

**`fn_discount_amount(@member_id, @amount, @coupon_id)`** —— 折扣金额（不是折扣率）。
三条规则：① 券（校验 `UNUSED`、归属、有效期、门槛、模板启用）② 满减（50 减 8 / 30 减 3）
③ 会员再减 1 元；**①② 取较优不叠加，③ 在较优值上叠加**，总额不超过订单金额。

```sql
dbo.fn_discount_amount(NULL, 100.00, NULL)  -- 8.000  （满减 50−8）
dbo.fn_discount_amount(1,    100.00, NULL)  -- 9.000  （满减 8 + 会员 1）
dbo.fn_discount_amount(1,     40.00, NULL)  -- 4.000  （满减 3 + 会员 1）
dbo.fn_discount_amount(NULL,  20.00, NULL)  -- 0.000  （不到门槛、非会员）
```

> 这里踩过一个坑：我一开始以为"55 元 + 5 元券"应该折 5，实际是 8 —— 满减 50 减 8 比 5 元券更优。
> **实现对、测试错**（见 §4.4）。

## 2.2 六个存储过程（前三个本节，第四个见 §2.6，P-2 两个见 §2.10）

`usp_sales_report` 只返回**一个**结果集（7 列：起止日期、订单数、销售数量、销售金额、会员单数、客单价）；
`usp_stock_adjust` 六种拒绝（51411—51416）覆盖空参、非正数量、类型非法、原料不存在、结存不足与并发冲突；
`usp_daily_report` 是整合时新增的，按日 9 列，口径与 `vw_daily_business_summary` 逐列对齐。

三者共同的写法：空参/起止颠倒/超 366 天在**过程入口**先拦（函数里拦不了），
写库的用 `SET XACT_ABORT ON` + `TRY/CATCH` + `UPDLOCK` 读结存。

错误号实测见 `test-procedure.sql` **38** 条输出（22 → 26 补 `usp_complete_order`，26 → 38 补 P-2 两个过程）。

## 2.3 五个触发器

第 11 周在 `project/sql/09-programmability/trigger.sql` 落地 4 个**纯集合级** `AFTER` 触发器，全部以 `IF @@ROWCOUNT = 0 RETURN;` 早退，禁止游标与逐行变量赋值，单句多行写入/更新时要么整批合法、要么整批原子回滚：

| 触发器 | 目标表与事件 | 核心集合级守卫与副作用 | 错误码 |
|---|---|---|---|
| `trg_stock_ledger_immutable` | `tbl_stock_ledger`（`AFTER UPDATE, DELETE`） | 命中 `inserted` 即阻断 `UPDATE`；非 `dbo` 角色或命中 `ledger_time < DATEADD(DAY, -1, SYSDATETIME())`（超 24 小时历史已结账流水）阻断 `DELETE`，保留 `dbo` 对 24 小时内测试数据的自清理窗口 | `51501` / `51502` |
| `trg_points_ledger_immutable` | `tbl_points_ledger`（`AFTER UPDATE, DELETE`） | 与库存流水同口径：只增不改；禁止非 `dbo` 删除及删除超 24 小时（`change_time`）历史积分流水 | `51503` / `51504` |
| `trg_order_detail_spec_type_guard` | `tbl_order_detail`（`AFTER INSERT, UPDATE`） | 将 `inserted` 分别关联 `tbl_spec_option`，校验 `cup_spec_id` / `sugar_spec_id` / `ice_spec_id` 必须严格属于 `CUP` / `SUGAR` / `ICE`，封堵绕过应用层错填规格导致跳过糖浆扣料的漏洞 | `51511` / `51512` / `51513` |
| `trg_order_header_state_guard` | `tbl_order_header`（`AFTER UPDATE`） | 以 `IF NOT UPDATE(order_status) RETURN;` 仅监控状态变更（兼防内部回写触发递归）；阻断终态（`COMPLETED`/`CANCELLED`/`ABANDONED`）改态与非白名单跳态（合法流转仅 `PENDING -> MAKING\|CANCELLED`、`MAKING -> READY`、`READY -> COMPLETED\|ABANDONED`）；流转至 `COMPLETED` 且 `finish_time IS NULL` 时自动回填不早于 `order_time`/`pay_time` 的完成时间；**流转至 `COMPLETED` 时再做四项内容校验**（无明细 51523 / 数量非正 51524 / 金额不自洽 51525 / 无扣料流水 51526） | `51521` / `51522` / `51523`—`51526` |

第五个 `trg_ingredient_qty_audit`（`AFTER UPDATE` on `tbl_ingredient`）是**不变量审计**：不改表结构的前提下留痕。
库里任何时刻都应满足 `qty_on_hand = Σ tbl_stock_ledger.qty`（A6）；触发器对比这两个数，
只在**对不上**时补一条 `ref_type='MANUAL'`、`remark='未登记结存变更：前 → 后'` 的流水并自愈 A6。
业务入口（`stock_dao.apply_movement`、下单扣料循环、`usp_stock_adjust`、两个事务脚本）在自己的事务里
设 `SESSION_CONTEXT('skip_qty_audit') = 1` 显式声明「我这是有流水登记的变更」，触发器随即早退。

> 为什么不用"语句顺序"约定（先写流水、后改结存）？第一版就是这么做的，单条复现通过、测试全绿，
> 但换 `order_transaction.sql` 跑一次就多出 5 条误记（合法扣料被记成未登记变更）→ 整版回退。
> **依赖隐式约定不可靠**，改成显式声明后，同一个脚本跑完审计行数为 0。

验证由 `test-trigger.sql` 覆盖 **25 条正反例（T01—T25，实测 25/25 PASS）**，并在回归基线 `regression.sql` 中固化为 **TC-21**（断言 `sys.triggers` 里 5 个触发器全部启用）：

- 流水防篡改（T01—T08）：`UPDATE`（51501/51503）、`dbo` 删 24h 前历史种子流水（51502/51504）、`usr_test_manager` 删 24h 内流水（51502/51504）全部拦截，`dbo` 删 24h 内测试行放行；
- 规格守卫（T09—T13）：合法三规格正例、三类错填单行反例（51511—51513），以及「1 合法 + 1 错填」单句多行批量插入**整批回滚**（51512，前后行数一致）；
- 订单状态机（T14—T18）：`PENDING -> MAKING -> READY -> COMPLETED` 完整链路与 `finish_time` 自动补全、终态回退/取消单复活拦截（51521）、跨态与制作中取消拦截（51522）；
- 完成前四项（T21—T25）：无明细 51523、`qty = 0` 51524（造坏行要临时 `NOCHECK` 该 CHECK，造完立刻删行并复启）、金额不符 51525、无扣料流水 51526，以及四条都满足时成功且 `finish_time` 自动补全；
- 库存审计（T19—T20）：直接 `UPDATE` 结存 → 新增 1 条审计流水且漂移归零；走 `usp_stock_adjust` → **不**产生审计流水（显式豁免生效）。

## 2.4 窗口函数：六段业务查询

**查询 1 · 每日累计与环比**（D 口径：`pay_status='SUCCESS'` 且 `order_status<>'CANCELLED'`）：
`SUM(...) OVER (ORDER BY 营业日 ROWS UNBOUNDED PRECEDING)` 做累计，`LAG()` 取前一日算差额。

| 营业日 | 订单数 | 销售额 | 累计销售额 | 环比差额 |
|---|---:|---:|---:|---:|
| 09-17 | 252 | 3,070.00 | 3,070.00 | — |
| 09-18 | 241 | 3,074.00 | 6,144.00 | +4.00 |
| 09-19 | 370 | 4,631.00 | 10,775.00 | +1,557.00 |
| 09-20 | 339 | 4,245.00 | 15,020.00 | −386.00 |
| 09-21 | 249 | 2,954.00 | 17,974.00 | −1,291.00 |
| 09-22 | 231 | 2,945.00 | 20,919.00 | −9.00 |
| 09-23 | 244 | 2,843.00 | 23,762.00 | −102.00 |

**查询 2 · 分类内排名与占比**：`RANK() OVER (PARTITION BY 分类 ORDER BY 销售额 DESC)` 给分类内名次，
`SUM() OVER (PARTITION BY 分类)` 与 `SUM() OVER ()` 分别算「占本分类」与「占全店」。
实测并列可见：`冰淇淋与奶昔` 的香草圣代与草莓圣代都是 83 杯，同列第 4 名，下一名直接跳到 6 —— 这是 `RANK` 不跳号的语义。

| 分类 | 商品 | 杯数 | 销售额 | 分类内排名 | 占本分类 | 占全店 |
|---|---|---:|---:|---:|---:|---:|
| 季节限定 | 芋泥波波奶茶 | 94 | 1,191.00 | 1 | 50.08% | 4.99% |
| 经典奶茶 | 珍珠奶茶 | 104 | 944.00 | 1 | 12.46% | 3.95% |
| 水果茶 | 葡萄冻冻 | 99 | 1,066.00 | 1 | 15.30% | 4.46% |
| 冰淇淋与奶昔 | 原味奶昔 | 102 | 1,031.00 | 1 | 23.22% | 4.32% |
| 纯茶 | 四季春茶 | 99 | 590.00 | 1 | 23.46% | 2.47% |

**查询 3 · 近 3 日移动平均**：`AVG(...) OVER (ORDER BY 营业日 ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)`。
帧显式写 `ROWS` 而不是 `RANGE`（一天一行时两者等价，改成按小时分组后 `ROWS` 语义不变）。
窗口内天数单独用 `COUNT(*) OVER (...)` 给出，**避免用 3 去除前几天**（9-17 只有 1 天，除 3 会假跌）。

| 营业日 | 当日销售额 | 近 3 日合计 | 近 3 日均值 | 窗口内天数 |
|---|---:|---:|---:|---:|
| 09-17 | 3,070.00 | 3,070.00 | 3,070.00 | 1 |
| 09-18 | 3,074.00 | 6,144.00 | 3,072.00 | 2 |
| 09-19 | 4,631.00 | 10,775.00 | 3,591.67 | 3 |
| 09-20 | 4,245.00 | 11,950.00 | 3,983.33 | 3 |
| 09-23 | 2,843.00 | 8,742.00 | 2,914.00 | 3 |

**查询 4 · 三个排名函数口径对照**：同一份数据上 `ROW_NUMBER` / `RANK` / `DENSE_RANK` 并排算，说明「并列怎么算第几名」。

| 名称 | 分数 | ROW_NUMBER | RANK | DENSE_RANK |
|---|---:|---:|---:|---:|
| 甲 | 100 | 1 | 1 | 1 |
| 丙 | 90 | 2 | 2 | 2 |
| 乙 | 90 | 3 | 2 | 2 |
| 丁 | 80 | 4 | 4 | 3 |

**查询 5 · 会员价值分层与平均复购间隔**（方案 B 吸纳，原 AQ2）：按有效单口径（`member_id IS NOT NULL AND pay_status='SUCCESS' AND order_status<>'CANCELLED'`），先用 `LAG(order_time) OVER (PARTITION BY member_id ORDER BY order_time, order_id)` 取每位会员上一单时间，再用 `DATEDIFF(MINUTE, prev_order_time, order_time) / 60.0` 求平均复购间隔（分钟转小时，避免 `DATEDIFF(HOUR)` 整点截断，首单 `NULL` 自然不计入均值）；外层以 `DENSE_RANK() OVER (ORDER BY 累计实付 DESC)` 做不跳号消费排名，以 `NTILE(4) OVER (ORDER BY 累计实付 DESC, member_code ASC)` 切分四档价值分位（加第二排序键消除并列分桶抖动）。

**查询 6 · 原料消耗成本 ABC 帕累托**（方案 B 吸纳，原 AQ3）：严格限定 `tbl_stock_ledger.ledger_type = 'SALES_USE'`（排除采购入库、损耗与期初结转），聚合各原料累计耗用量与消耗成本（`-sl.qty * i.moving_avg_cost`），以 `SUM(累计消耗成本) OVER (ORDER BY 累计消耗成本 DESC, ingredient_code ASC ROWS UNBOUNDED PRECEDING)` 与全店总成本 `SUM(...) OVER ()` 计算累计占比，按 `≤80%`（A 核心）、`≤95%`（B 重要）、其余（C 常规）划分三档。

`test-window.sql` 第 **22—30 条断言（9/9 PASS，全脚本 30/30 PASS）**实测核验结果：

| 断言范围 | 核验项 | 实测结果 |
|---|---|---|
| 22—24 | 会员四分位与排名 | **80** 名有有效单会员均分为 **4 桶（每桶 20 人）**，消费第 1 为 `member_id = 22`（累计实付 279.00，均间隔 8.58 小时） |
| 25—26 | 复购间隔结构不变量 | 共 **1,099** 条复购间隔（= 有效单数 − 有单会员数），最小间隔 `0` 分钟（无负值，种子含 2 条同分钟连续下单） |
| 27—30 | 原料 ABC 帕累托 | 仅 `SALES_USE` 覆盖 **48 / 60** 种有流水原料；A 档上限 **78.88%**（≤80%）、B 档上限 **94.79%**（≤95%）、末行累计占比 **100.00%** |

## 2.5 递归：日期不是表里的数据

三段递归都是**同一个模式**：种子行 + `UNION ALL` + 终止条件。三段对应三个真问题：

**R1 日期轴补零** —— 9 月 17 日到 26 日里有三天没营业，直接 `GROUP BY` 会让它们从报表里消失
（图上看起来是"没有这一天"，而不是"这天是 0"）。用递归生成连续日期再左连接：

| 营业日 | 订单数 | 实收 | 备注 |
|---|---:|---:|---|
| 2026-09-23 | 244 | 2,843.00 | |
| 2026-09-24 | 0 | .00 | 无营业 |
| 2026-09-25 | 0 | .00 | 无营业 |
| 2026-09-26 | 0 | .00 | 无营业 |

**R2 断档识别** —— 在 R1 的结果上找「连续无营业日」的区间：`2026-09-24 → 2026-09-26，连续 3 天`。

**R3 品类树展开** —— 真表的品类只有两级且数据是平的，三级树造在**临时表** `#tmp_category` 里
（不写真表，脚本可反复跑），再自底向上汇总。实测：

| 层级 | 编码 | 路径 | 含子级杯数 | 含子级销售额 |
|---:|---|---|---:|---:|
| 1 | R02 | 甜品与限定总类 | 717 | 6,819.00 |
| 2 | C04 | 甜品与限定总类 / 冰淇淋与奶昔 | 530 | 4,441.00 |
| 2 | C05 | 甜品与限定总类 / 季节限定 | 187 | 2,378.00 |
| 1 | R01 | 现制茶饮总类 | 1,862 | 17,063.00 |
| 2 | C01 | 现制茶饮总类 / 经典奶茶 | 743 | 7,579.00 |
| 2 | C02 | 现制茶饮总类 / 水果茶 | 676 | 6,969.00 |
| 3 | S01 | 现制茶饮总类 / 水果茶 / 鲜果茶子类（示例） | 0 | .00 |

> 两个坑：`营业日 - ROW_NUMBER()` 会报类型冲突（`date` 不能减 `bigint`），要
> `DATEADD(DAY, -CAST(... AS INT), d)`；R3 最初直接聚合真表，被否掉（真表只有两级、且不能保证零写入）。

`test-recursive.sql` 15 条断言全只读，断言「R1 行数 = 天数」「R2 断档天数 = 3」「R3 根节点合计 = 全店合计」。

## 2.6 四段事务脚本：订单与补货边界

**订单 · 第一部分（提交）**：一次下单写头 → 写明细 → 扣结存 → 写流水 → 加积分，五步同一个事务。

```
[COMMIT] 后逐表校验：订单头 1 行 / 明细 1 行 / 库存流水 5 行（= 原料种类数）/ 积分流水 1 行
清理后残留：头/明细/流水/积分 = 0/0/0/0
```

**订单 · 第二部分（回滚）**：同一流程，第 4 步故意把结存扣成负数 → 捕获 **547**（撞 `ck_ingredient_qty_on_hand`）
→ 整体 `ROLLBACK`。事务前后六项比对完全一致：

```
事务前：订单 1963 / 明细 2629 / 库存流水 13851 / 积分流水 1259 / 积分合计 25224 / 结存合计 403371.600
事务后：订单 1963 / 明细 2629 / 库存流水 13851 / 积分流水 1259 / 积分合计 25224 / 结存合计 403371.600
```

**订单 · 第三部分（完成事务）**：课程第 12 周要求「事务提交/回滚」之外还有「完成事务」的语义。
主路径是 `usp_complete_order`（READY → COMPLETED，`finish_time` 取 `pay_time` 与当前时刻的较晚者，
`WHERE order_status='READY'` 做乐观并发）；兜底是触发器 —— 脚本故意拿一张**无明细**的单直接改状态，
验证 51523 会被拦。

```
【完成事务结论】过程主路径成功、触发器兜底生效、清理后库复原 —— 完成语义已补齐。
```

在订单两条链路之外，方案 B 补齐了**补货入库两条 T-SQL 事务脚本**（`SET XACT_ABORT ON` + `TRY/CATCH` + 原料行 `WITH (UPDLOCK, ROWLOCK)` 悲观锁），验证跨采购单、采购明细、原料表与库存流水四表的原子性与零漂移闭环：

| 脚本 | 场景与事务边界 | 实测结果与零漂移校验 |
|---|---|---|
| `restock_transaction.sql` 第一部分 | 预建演示采购单 `TX3-DEMO-PO`（`ORDERED`，订购 100.000，单价 `+0.0200`），事务内对目标原料加 `UPDLOCK, ROWLOCK` 后原子完成 5 步：① 更新实收量（带 `qty_received + @recv <= qty_ordered` 防超收守卫，不满足抛 `51632`）→ ② 加结存 + ③ 按移动加权公式重算 `moving_avg_cost` → ④ 写 `PURCHASE_IN` 库存流水 → ⑤ 采购单结案 `ACCEPTED` | 提交后实测：实收 **100.000**、结存 **`4418.900 → 4518.900`**、移动加权成本 **`0.0620 → 0.0624`**、本单流水 **1 条**、单据状态 `ACCEPTED`；自清理并按 `Σ流水` 重算结存后，采购单 **8 张**、库存流水 **13,851 条**、结存漂移 **0 行** |
| `restock_transaction.sql` 第二部分 | 预建演示采购单 `TX4-DEMO-PO`（订购 50.000），事务内先写结存 `+50.000` 与 `PURCHASE_IN` 流水，随后模拟抽检不合格强制抛出 **`51642`**，在 `CATCH` 中判断 `XACT_STATE() <> 0` 整单 `ROLLBACK` | 捕获 `51642` 后复查：结存仍为 **`4418.900`**、成本仍为 **`0.0620`**、本单流水 **0 条**、明细实收 **`0.000`**；清理演示单头/明细后，采购单 **8 张**、流水 **13,851 条**、结存漂移 **0 行** |

> 四个写库段落都遵守同一条收尾规矩：**先删流水、再按 Σ流水 重算结存**。反过来会被审计触发器
> 判成"未登记变更"，留下假流水 —— 这条规矩是踩出来的（`test_staff_workbench` 里一个清理 `finally` 没改，红了一次）。

## 2.7 整合：应用改成只调用（第 10 周任务⑥）

课程的原话是「上述在库内实现，应用里已实现的要替换，页面层只调用」。
动手之前先写了 `recon-integration.sql` 逐行对账：Top 10 与应用算的 10/10 完全一致、
补货建议 60/60 一致、按日日报是**形状不同**（视图 9 列 / 过程区间 6 列）、
折扣是**规则不同**（函数多满减与会员减免）。前两项直接换，后两项先定口径再换。

| # | 原来 | 现在 |
|---|---|---|
| ① | `report_dao.daily_summary` 查视图 | `EXEC dbo.usp_daily_report ?, ?`（本轮新增的过程） |
| ② | `report_dao.product_sales` 自己 `GROUP BY` | `FROM dbo.fn_sales_summary(?, ?)` |
| ③ | `stock_dao.list_alerts` 读视图建议量 | `dbo.fn_replenish_qty(i.ingredient_id)` |
| ④ | `service/stock.py::loss` 读结存 + 写流水 | `EXEC dbo.usp_stock_adjust ?, ?, ?, ?` |
| ⑤ | `service/ordering.py` 手写取小 | `SELECT dbo.fn_discount_amount(?, ?, ?)` |

**没有换的两处**：收货（过程是"调整结存"，收货要改采购明细、重算移动加权成本、置单为
`ACCEPTED`，语义不同）；下单与取消整体下沉（ISSUE-021 的 P-2）当时另开一批，已在 v2.0 收尾合入（见 §2.10）。

新增 `09-programmability/grants.sql` 授 8 条程序对象权限 —— 应用是 `EXECUTE AS USER` 跑的，
没授权就撞 229。**踩到一个真限制**：标量函数只能 `GRANT EXECUTE`，`SELECT` 会报
4606「特权与对象不兼容」；内联表值函数才是 `SELECT`。

换了之后有两个数字变了，都写进断言而不是悄悄改：TC-15 权限计数（店长 83/29、收银 21/14、
库管 12/8）、新单折扣多了满减与会员 1 元（8 元单用 5 元券，实付 3.00 → 2.00）。

## 2.8 双会话并发控制与死锁实验（第 13 周）

第 13 周以 `project/sql/10-transaction/concurrency-guide.sql`（SSMS 双窗口复现手册）与 `project/sql/10-transaction/concurrency/`（29 个分会话逐步脚本）+ 三个 Python 套件（双会话多线程自动复现 + `sys.dm_os_waiting_tasks` / `sys.dm_tran_locks` 实时锁抓包）完成 3 大类 7 组并发对照实验，实测全量输出存档于 `result/concurrency-experiments.txt` 与 `result/concurrency-extra-experiments.txt`：

| 组别 | 实验内容与靶表 | 对照机制 | 实测现象与量化证据 |
|---|---|---|---|
| **Exp 1A** | 脏读（`tbl_ingredient` `id=1`） | `READ UNCOMMITTED` vs `READ COMMITTED` | A 未提交 `+888.000` 后回滚；`READ UNCOMMITTED` 读到脏值 **`5306.900`**；`READ COMMITTED` 阻塞 **`251.0ms`** 至回滚后读回原值 **`4418.900`** |
| **Exp 1B** | 不可重复读（`tbl_ingredient` `id=1`） | `READ COMMITTED` vs `REPEATABLE READ` | B 在 A 两次读之间提交 `+10.000`；`READ COMMITTED` 两次读漂移（`4418.900 → 4428.900`，写耗时 `5.6ms`）；`REPEATABLE READ` 下 S 锁阻塞 B **`351.4ms`**，A 两次读一致（`4418.900 → 4418.900`） |
| **Exp 1C** | 幻读（`tbl_product_category` `PHANTOM%`） | `REPEATABLE READ` vs `SERIALIZABLE` | B 在 A 两次 `COUNT(*)` 之间插入 `'PHANTOM1'`；`REPEATABLE READ` 出现幻行（`0 → 1`）；`SERIALIZABLE` 范围锁阻塞 B **`352.0ms`**，计数恒定（`0 → 0`） |
| **Exp 2A** | 无锁并发防超卖失败（`tbl_ingredient` `id=1`） | 无锁 `SELECT` + `Barrier(2)` 同步扣减 | 预置结存 `100.000`、双线程各扣 `100.000`：均通过应用层余量检查，线程 B 提交后，线程 A 撞 `ck_ingredient_qty_on_hand` 报 **`547`** 崩溃（典型 TOCTOU 竞态） |
| **Exp 2B** | `UPDLOCK` 锁等待与优雅防超卖 | `SELECT ... WITH (UPDLOCK, ROWLOCK)` + DMV 抓包 | 线程 A 提交（扣 `100.000`），线程 B 被阻塞后读到余量不足优雅拒绝（`graceful_reject`）；DMV 现场抓到等待链：**`SPID=56` 被 `SPID=54` 阻塞，`wait_type=LCK_M_U`、`mode=U`、`resource=KEY`** |
| **Exp 3A** | `AB-BA` 死锁复现（`ingredient_id = 1, 2`） | A 锁 `1 → 2` vs B 锁 `2 → 1`（`UPDLOCK, ROWLOCK`） | 稳定触发 SQL Server 死锁检测：A 提交，B（进程 ID `57`）被选为牺牲品抛出 **`Msg 1205`** |
| **Exp 3B** | 升序加锁根治死锁 | 统一按 `sorted([2, 1])` 即 `1 → 2` 升序加锁 | 连跑 5 轮共 **10 次并发事务全部提交，死锁次数 = 0** |

另外补了两例（`run-concurrency-extra.py`）：写入等待（P 顶到 10 后 A 扣、B 补，实测等待 **607 / 602 ms**，
最终 13 / 15 / 4 与课程结论一致）与超卖复现（`run-deadlock-capture.py` 自带的两段式取证：
正常等待锁表 → 双方持锁快照 → `1205` → 死锁图）。

**零漂移闭环核对**：脚本首尾自动校验业务不变量，起止状态完全一致——**`订单=1963, 库存漂移=0, 积分漂移=0`**。该组实验直接支撑后续 P-2（`usp_create_order`）采用「按 `ingredient_id` 升序加 `UPDLOCK, ROWLOCK`」作为并发扣料的标准范式。

> 死锁取证踩过一个坑：原以为能从 `system_health` 的 ring_buffer 读 `xml_deadlock_report`，
> 实测该事件在本实例**出现 0 次**（未开启捕获）→ 改为自建临时 XE 会话取证（见 §4.9）。

## 2.9 环境基线与对象调用取证（第 13 周补证）

课程第 13 周要求记录「SQL Server 版本、各会话隔离级别、`READ_COMMITTED_SNAPSHOT` 设置」，
并要求结果目录里能看到各个过程、函数的正常与异常调用，以及触发器的单行 / 多行结果。
先前这些信息散在 `concurrency/00-init.sql` 的打印和各测试脚本里，没有独立取证；
本阶段补两个脚本，纳入 `capture.ps1` 的第 11、12 步：

| 脚本 | 取证内容 | 实测输出 |
|---|---|---|
| `project/tests/env-baseline.sql` | 实例与版本、数据库选项、本会话隔离级别、对象计数 | **SQL Server 2022 Express 16.0.1000.6**、排序规则 `Chinese_PRC_CI_AS`、**`RCSI=0`、快照隔离 `OFF`**、兼容级别 `160`、会话 **`READ COMMITTED`** |
| `project/tests/object-calls.sql` | 3 个函数 + 6 个过程 + 触发器的正常与异常入参 | 见下 |

对象调用结果（`result/12-第13周-对象调用取证-object-calls.txt`）：

- `fn_replenish_qty`：结存 `4418.900`、目标 `5000.000` → 返回 `581.100`；不存在的 `999999` → `NULL`（不是 0，调用方必须自己判空）。
- `fn_sales_summary('2026-09-18','2026-09-23')`：29 个商品行、2,245 杯、`20752.00`；起止颠倒或入参 `NULL` → 空集（不报错，校验交给外层过程）。
- `fn_discount_amount`：散客 60 元 → `8.00`（满 50 减 8）、会员 60 元 → `9.00`（叠加会员 1 元）、20 元不到门槛 → `0.00`、不存在的券 → `0.00`、金额 `NULL` → `0.00`。
- `usp_sales_report`：正常返回区间汇总（1,674 单 / 2,245 杯 / `20692.00` / 客单价 `12.36`）；起止颠倒 → **`51402`**。
- `usp_stock_adjust`：`delta=0` → **`51412`**、原因为空 → **`51413`**；正常 `+2.000` 后结存与 `Σ流水` 同步变化，演示包在事务里 `ROLLBACK`，库不留痕。
- `usp_daily_report`：返回 6 个营业日；起止为空 → **`51421`**。
- `usp_complete_order`：对已完成订单再次调用 → 返回「订单已是完成状态，无需重复完成」（幂等，不抛错）；不存在的订单 → **`51542`**。
- `trg_ingredient_qty_audit`：绕过入口直接改 1 个原料 → 记 **1** 条审计流水；一条 `UPDATE` 改 3 个原料 → 记 **3** 条；带豁免标记的业务入口 → 记 **0** 条；回滚后结存漂移回到 **0**。

三条口径说明：

1. `SESSIONPROPERTY('transaction_isolation')` 不是受支持的属性，恒返回 `NULL` —— 隔离级别必须从
   `sys.dm_exec_sessions.transaction_isolation_level` 读。第一版取证脚本就栽在这：没 `CAST` 的
   `sql_variant` 被 sqlcmd 按 8000 字符宽排版，读出来是一片空白。
2. `RCSI=0` 是并发实验成立的前提：`READ COMMITTED` 下读要拿共享锁，所以 Exp 1A 的读会被未提交的写
   阻塞 `251ms`；若开了 RCSI，脏读实验的现象会完全不同。
3. 升序加锁已落在 P-2 的 `usp_create_order`（按 `ingredient_id` 升序 `UPDLOCK`，见 §2.10），
   但**没有回灌**第 12 周的 `order_transaction.sql` 演示脚本（那里是单原料扣料，一套顺序够用），
   避免同一件事写两遍。

## 2.10 P-2：下单与取消下沉（第 13 周收尾合入）

第 7 周登记的 P-2（下单与取消的写入跨越多张表，单个岗位角色权限不够）在 v2.0 收尾落地：
`project/sql/09-programmability/procedure.sql` 补到第 5、6 个过程，应用层改成「只调用、不写 SQL」。

| 过程 | 签名 | 关键写法 |
|---|---|---|
| `usp_create_order` | `(@member_id INT, @cashier_id INT, @coupon_id INT, @items_json NVARCHAR(MAX))` | `WITH EXECUTE AS OWNER`；解析 JSON 明细 → 锁 `tbl_order_header` → `tbl_coupon` → `tbl_ingredient`（**按 id 升序** `UPDLOCK`）→ `tbl_member`；返回单结果集（订单号 / 流水号 / 实付 / 积分 / 行数 / 折扣 / 券） |
| `usp_cancel_order` | `(@order_id INT, @member_id INT = NULL)` | 同样的锁序，回冲库存（`ledger_type='CANCEL_BACK'`）、退券、扣回积分；返回回冲原料数 / 扣回积分 / 是否退券 |

错误码（供应用层映射 HTTP 状态）：`51431` 明细为空或 JSON 非法、`51436` 散客单用会员券、
`51441` 订单不存在、`51442` 非本人订单、`51448` 状态已变（非 `PENDING`）、`51449` 积分不足以扣回。

三处配套改动：

1. **授权**：三个岗位只拿 `EXECUTE`，不给表级写权限；`grants.sql` 的程序对象授权从 8 条增到 **13 条**。
2. **应用层**：`service/ordering.py` 的 `place_order` / `cancel_order` 改为调用过程，不再自己拼扣料与回冲 SQL，
   分层断言仍全绿。
3. **回归**：`regression.sql` 的权限基线同步为店长 **85/31**、收银 **23/16**、库管 **12/8**、制作 **10/9**。

验证：`test-procedure.sql` 26 → **38** 条（新增 12 条覆盖受限角色直调、缺货、停卖、券越权、重复取消、
并发状态已变等），`pytest` 62 → **65** 条，`object-calls.sql` 的取证段从 8 段增到 **9 段**。

# 3. 测试：这一阶段的「证明」长什么样

## 3.1 五套库内断言 + 22 项回归

| 脚本 | 断言数 | 怎么判 | 结果 |
|---|---:|---|---|
| `test-function.sql` | 22 | 固定条数，漏跑判红 | 22/22 |
| `test-procedure.sql` | 26 | 同上 | 26/26 |
| `test-trigger.sql` | 25 | 同上 | 25/25 |
| `test-window.sql` | 30 | 同上，全只读 | 30/30 |
| `test-recursive.sql` | 15 | 同上，全只读 | 15/15 |
| `regression.sql` | 22 | TC-01…TC-22 | 22/22 |

「固定条数」的意思是：脚本末尾比对「实际执行条数」与「期望条数」，**少跑一条也判红**。
这条是踩出来的（见 §4.2）—— 用例会因为"库里挑不到数据"而悄悄消失，总数却全绿。

## 3.2 变异测试：断言到底在不在验

第 12 周对窗口查询做过一轮手工变异（改坏副本、跑断言、用完即删）：

| 变异 | 命中处 | 变红的断言 | 判定 |
|---|---|---:|---|
| M1 去掉 `PARTITION BY category_name` | 5 | 8、9、12 | ✅ 抓住 |
| M2 帧 `2 PRECEDING` 改 `1 PRECEDING` | 7 | 17、18、19 | ✅ 抓住 |
| M3 `LAG` 改 `LEAD`（第一处） | 1 | 4 | ✅ 抓住 |
| M4 `LAG` 改 `LEAD`（第二处） | 2 | 5、6 | ✅ 抓住 |

**第一轮抓出一个假通过**：M1 当时只让 8、9 变红，**用例 12 仍然绿** —— 它断言的是
`COUNT(DISTINCT category_name) = COUNT(*)`，去掉分区后只剩 1 行，两个值都等于 1，条件恒真。
收紧为「第 1 名的行数 = 5（分类数）」后，8、9、12 一起红。

期末把这套做法**脚本化**了：`project/tests/mutation-check.ps1` 注入 11 条变异
（多建表 / 多插券模板 / 种子多券 / 绕过入口改结存 / 负数结存 / 越权授权 / 删触发器 / 禁触发器 /
DAO 符号变异 / 事务改回滚 / 函数结果 +1），每条必须让某条断言变红，有盲区就 `exit 2`。

```
注入 11 / 捕获 11 / 盲区 0，204.4 秒
```

其中 M02（多插一个券模板）**首轮没被捕获**，查出 TC-02 只验"两个标准模板存在"、没验"没有多余的" →
补强为「标准模板 2 个 **且** 全表 2 个」后复测变红。

## 3.3 六层验证矩阵

这一阶段把"验证"从三层扩到六层，每层用不同的手段，互相不通气：

| 层 | 手段 | 命令 | 本期结果 |
|---|---|---|---|
| ① 静态 | 分层约束（`web` 不写 SQL / `service` 不碰 pyodbc / `dao` 唯一拼 SQL）+ 单元测试 | `pytest -q` | **65 passed** |
| ② 库内 | 五个 `test-*.sql` 正反例 | `sqlcmd -b -i …` | **118/118** |
| ③ 回归 | 结构 + 口径 + 权限 + 触发器 22 项 | `regression.sql` | **22/22** |
| ④ 负控 | 故意破坏，断言必须变红 | `mutation-check.ps1` | **11/11 捕获，0 盲区** |
| ⑤ 基线 | 三份基线快照逐行比对 | `project/tests/baseline/` | 293 行 0 差异 |
| ⑥ 真 HTTP | 起服务真点：四工作台 200、跨岗位 403、`Accept: application/json` 走内容协商 | 手工 + `curl` | 全通过 |

其中 ④ 与"干净克隆复现"（临时目录 `git clone` → 重建 → 回归 → pytest）是本阶段新加的，
专门对付「AI 写的测试自己骗自己」：**只有能自己变红的测试才算测试**。

# 4. 这一阶段踩的坑

> 只写「改了代码才发现」的，不写纯语法备忘。

## 4.1 存储过程返回多个结果集时，`INSERT … EXEC` 必报 213

现象：想用 `INSERT INTO @t EXEC dbo.usp_sales_report …` 收结果，报**消息 213：列名或所提供值的数目与表定义不匹配**。
根因：该过程当时同时返回汇总行与明细行，**SQL Server 不支持从多结果集过程里"取第一个"**。
修法：`usp_sales_report` 只返回汇总（7 列），明细交给 `fn_sales_summary`（内联 TVF 可直接 `SELECT`）。
证明：`test-procedure.sql` 里有用 `INSERT … EXEC` 收单结果集的用例，用例数从 22 一路涨到 38 条，全绿。

## 4.2 用例会「悄悄消失」——少一条反而全绿

现象：`test-function.sql` 里用 `SELECT TOP 1 … WHERE 结存 >= 目标水位` 从真实数据里挑"已达标原料"，
重建库后状态变了挑不到，那条用例根本没执行，脚本照样打印全绿。
修法：改成**事务内造数据**（固定编号），并在脚本末尾断言"实际执行条数 = 期望条数"。
证明：现在少跑一条就 `THROW`，输出里能看到 `期望 22 / 实际 21`。

## 4.3 测试依赖「库里还有可用券」

现象：演示时把券都用掉了，再跑 `test-function.sql` 里三条券相关用例全部变红 —— 不是代码坏，是数据没了。
修法：券用例改成事务内造 `TESTFN0001/0002` 两张券，跑完删掉。
教训与 §4.2 同源：**测试不能依赖"库里恰好有什么"**。

## 4.4 我写错的预期值：55 元 + 5 元券

现象：手写用例时我预期折扣 5 元，跑出来 8 元，第一反应是"函数写错了"。
根因：`fn_discount_amount` 里满减（50 减 8）与券（5 元）**取较优**，8 > 5。
结论：**实现对、测试错**。改的是预期值，不是函数。这条现在留在 `test-function.sql` 里当回归锚点。

## 4.5 往 `tbl_order_header` 写数据必须 `SET QUOTED_IDENTIFIER ON`

现象：`sqlcmd` 跑脚本报**消息 1934**：`SET` 选项设置不正确，无法对带筛选索引的表执行 `INSERT/UPDATE`。
根因：`uq_order_header_coupon` 是筛选索引（`WHERE coupon_id IS NOT NULL`），写它要求会话 `QUOTED_IDENTIFIER ON`，
而 `sqlcmd` 默认是 OFF。
修法：所有可能写订单头的脚本开头显式 `SET QUOTED_IDENTIFIER ON;`；`mutation-check.ps1` 拼内联 SQL 时也带上。

## 4.6 配方里 `sugar_spec_id IS NULL` 的行不能漏

现象：按糖度扣料时只写 `WHERE sugar_spec_id = @sugar_id`，某些饮品算出"没有配方行"，扣料为 0。
根因：**基础原料（茶底、水）与糖度无关**，配方行里 `sugar_spec_id` 是 NULL。
修法：条件写成 `(sugar_spec_id = @sugar_id OR sugar_spec_id IS NULL)`，并补一条断言：
每种在售商品的配方行数必须 ≥ 1。

## 4.7 `date` 不能减 `bigint`

现象：R1 补零时分档写 `营业日 - ROW_NUMBER() OVER (ORDER BY …)`，报类型冲突。
根因：`ROW_NUMBER()` 返回 `bigint`，`date` 与 `bigint` 之间没有减法。
修法：`DATEADD(DAY, -CAST(ROW_NUMBER() OVER (…) AS INT), 营业日)`。

## 4.8 变异测试抓出的假通过

见 §3.2：用例 12 的 `COUNT(DISTINCT …) = COUNT(*)` 是恒真断言，去掉 `PARTITION BY` 仍然绿。
经验：**"两个数相等"常常是恒真断言**，要再钉一个绝对量。

## 4.9 死锁现场不在 `system_health` 里

现象：取证脚本从 `system_health` 的 ring_buffer 里找 `xml_deadlock_report`，实测**出现 0 次**。
根因：该实例没开这个捕获，ring_buffer 里根本没有。
修法：自建临时 XE 会话（`ADD EVENT sqlserver.xml_deadlock_report`），两段式取证：
先抓正常等待的锁表，再抓双方持锁快照与 `1205`，最后取死锁图。
**取证脚本也要被验证** —— 它"跑通了"不等于"抓到了"。

# 5. 总结

## 5.1 对照课程第 10—13 周任务

| 周 | 课程要求 | 我们的落点 | 证明 |
|---|---|---|---|
| 10 | 销售统计过程 | `usp_sales_report`（单结果集 7 列） | `test-procedure.sql` 22/22 |
| 10 | 库存调整过程 | `usp_stock_adjust`（51411—51416 六种拒绝，`UPDLOCK`） | 同上 |
| 10 | 补货量函数 | `fn_replenish_qty`（NULL 表示编号不存在） | `test-function.sql` 22/22 |
| 10 | 销售汇总 TVF | `fn_sales_summary`（D 口径、闭区间、非法参数空集） | 同上 |
| 10 | 折扣计算 | `fn_discount_amount`（券/满减取优 + 会员叠加，不超订单额） | 同上 |
| 10 | 整合：应用只调用 | 五处改调库内对象（§2.7） | `recon-integration.sql` 四组对账 |
| 11 | 触发器 | 5 个（4 集合级 + 1 库存审计） | `test-trigger.sql` 25/25、TC-21 |
| 11 | 窗口查询 | 6 段（累计环比 / 分类排名占比 / 移动平均 / 排名口径 / 会员分层 / 成本 ABC） | `test-window.sql` 30/30 |
| 12 | 递归查询 | 3 段（补零 / 断档 / 三级树） | `test-recursive.sql` 15/15 |
| 12 | 事务脚本及提交/回滚 | `order_transaction.sql`、`restock_transaction.sql`（含完成事务） | 脚本自检 + 零漂移 |
| 13 | 并发与死锁 | 7 组实验 + 29 个分会话脚本 + 死锁取证 | `result/concurrency-*.txt` |
| 全期 | 测试与结论 | 130 条库内断言 + 22 项回归 + 11 条变异 + 65 条 pytest | `capture.ps1` 一条命令重跑 |

## 5.2 还没做到的和下一步

并发与死锁已完成（第 13 周，hezhlin5 主责，见 `result/concurrency-experiments.txt`）；
环境基线与 9 段对象的正常 / 异常调用已单独取证（见 §2.9）；
应用层五处已切到库内对象（见 §2.7），下单与取消也已下沉（P-2 于 2026-12-09 合入，见 §2.10），
仍留在应用层的是**收货**（语义不同，见 ISSUE-024 §2）；
品类树真实数据仍是平的，多级展示靠临时表演示。

如实登记的已知边界另有 6 条，见 [`README.md`](README.md) 的「还没做」。

# 附录

## 附录 A · AI 使用记录（摘要）

本阶段共 **14 条**实质使用记录，其中 **8 条是"AI 判断出错、被人工查出来"**（`INSERT … EXEC` 撞 213、
标量函数误授 `SELECT`、库存审计的"语句顺序约定"误记 5 条、`SET NOCOUNT ON` 悄悄废掉并发保护、
`system_health` 里没有死锁图、TC-02 空心断言、分层探测器长期空转、复现脚本假绿）。
另有 6 个 AI 方案被否决或反转。详见 [`ai-log.md`](ai-log.md) §2（逐条明细）、§3（8 个纠错案例）、§4（否决清单）。

## 附录 B · 组内分工

见 [`contributions.md`](contributions.md)：本阶段 DiSod 31 个提交 / 140 个文件 / +10,552 −951，
何争霖 14 个提交 / 60 个文件 / +3,894 −420（数字可用 §1 的命令复算）。
