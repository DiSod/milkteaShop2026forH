# 阶段三报告 · v2.0 · 程序对象、窗口与事务

> 小组：DiSod（胡博锐）· 何争霖　　阶段：第 10—13 周《数据库编程与事务处理》
> 仓库：`DiSod/milkteaShop2026forH`　分支：`main`
>
> 这份文件当前是**骨架**：章节、口径、要放哪些证据都定了，`TODO` 标记的位置等对应批次做完再填。
> 每个数字都必须能在仓库里用脚本重算——算不出来的不写。

## 0. 先说这一阶段我们干了什么

v1.0 交完时，我们的库是「18 张表 + 4 个角色 + 一个能跑的应用」，但**一条业务规则都没落在数据库里**：
下单扣料、算折扣、查报表，全在 Python 里。老师在第 10 周的任务里写得很直接——
「把业务规则落实到存储过程、函数、触发器」。

所以这三周做的事可以一句话说完：**把该在库里做的事搬回库里，并且每一件都有正反例和断言兜着。**

| 类别 | 数量 | 落点 |
|---|---:|---|
| 存储过程 | 3 | `project/sql/09-programmability/procedure.sql`（`usp_sales_report`、`usp_stock_adjust`、`usp_daily_report`） |
| 函数（标量 2 + 内联表值 1） | 3 | `project/sql/09-programmability/function.sql` |
| 触发器 | 4 | `project/sql/09-programmability/trigger.sql` |
| 分析查询脚本 | 9 段 | `window_query.sql`（窗口 6 段）、`recursive_query.sql`（递归 3 段） |
| 业务事务脚本 | 4 | `project/sql/10-transaction/tx1-*.sql`—`tx4-*.sql`（订单 2 段 + 补货 2 段） |
| 并发与死锁实验 | 7 组 | `project/sql/10-transaction/concurrency-guide.sql`、`run-concurrency-experiments.py` |
| 库内断言 | **107 条** | 五个 `test-*.sql`（22+22+18+30+15） |
| 回归断言 | **21 项** | `project/tests/regression.sql` |
| 应用层测试 | **58 条** | `project/app/tests/` |

规模没有膨胀：**还是 18 张表 / 139 字段 / 49 CHECK / 31 外键 / 22 索引 / 6 视图 / 4 角色**，
第 10—13 周**一张表都没加**（ISSUE-021 §3 定的冻结线）。

<!-- 素材出处：sys.objects 实查 3 P + 3 FN + 4 TR；表/字段数来自 result/01-build/schema-object-summary.txt -->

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

<!-- 素材出处：weeks/week10/README.md §1、project/docs/programmability.md「过程与函数的三条判据」 -->

## 1.2 六个对象：签名与分工

| 对象 | 类型 | 一句话职责 | 关键约束 |
|---|---|---|---|
| `usp_sales_report` | 过程 | 按日期区间出销售汇总 | 空参/起止颠倒/超 366 天分别抛 51401/51402/51403；**只返回一个结果集** |
| `usp_stock_adjust` | 过程 | 调整库存并写流水 | 六种拒绝（51411—51416）；`UPDLOCK` 读结存；`XACT_ABORT` + `TRY/CATCH` |
| `usp_daily_report` | 过程 | 按日经营日报（9 列，口径与视图逐列对齐） | 空参/起止颠倒/超 366 天分别抛 51421/51422/51423 |
| `fn_replenish_qty` | 标量函数 | 按水位算补货量 | 达标返回 0，编号不存在返回 **NULL**，永不为负 |
| `fn_sales_summary` | 内联 TVF | 商品级销售明细 | 能直接 `SELECT * FROM …()`；非法参数返回空集 |
| `fn_discount_amount` | 标量函数 | 算折扣金额 | 券与满减**取大不叠加**，会员再减 1，总额不超过订单金额 |

<!-- 素材出处：week10/README.md §1；实测取值见 report §2 -->

## 1.3 触发器：只在「防篡改」的地方用

五个触发器里有四个是**集合级**（`FOR INSERT, UPDATE, DELETE`），第五个 `trg_ingredient_qty_audit` 是 `AFTER UPDATE` 的库存审计：

| 触发器 | 防什么 |
|---|---|
| `trg_stock_ledger_immutable` | 库存流水被改；非 dbo 被删；dbo 删 24 小时前的历史 |
| `trg_points_ledger_immutable` | 同上（积分流水） |
| `trg_order_detail_spec_type_guard` | 明细上的杯型/糖度/冰量填成别的规格类别 |
| `trg_order_header_state_guard` | 订单状态跳态、终态回退；到 `COMPLETED` 自动补 `finish_time` |

为什么不用「下单后自动扣料」这种业务触发器：**扣料逻辑已经在 `place_order` 里，而且需要先校验库存**，
触发器里做这件事会让「库存不足」从「返回 409」变成「插入失败 500」。触发器只用在不影响正常流程的地方。

<!-- 素材出处：project/sql/09-programmability/trigger.sql、harness/issues/021 §2 -->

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
这一阶段我们用 `tx1-order-commit.sql` / `tx2-order-rollback.sql` 把同一件事摊成 T-SQL，
让「事务包住了什么」可以直接指着看。

<!-- 素材出处：project/sql/10-transaction/tx1-order-commit.sql、tx2-order-rollback.sql、week12/README.md §8 -->

# 2. 实现：逐个对象是怎么做出来的

> 这一章按「解决了什么、怎么验」写，每个对象末尾给出实测输出。

## 2.1 三个函数

TODO：三个函数各 2—3 段（含实测输出截图）

## 2.2 三个存储过程

`usp_sales_report`（区间汇总，7 列，超 366 天抛 51403）、`usp_stock_adjust`（六种拒绝 51411—51416，`UPDLOCK` 读结存）、`usp_daily_report`（整合时新增，按日 9 列，口径与 `vw_daily_business_summary` 逐列一致）各 2—3 段；错误号实测见 `test-procedure.sql` 22 条输出。

<!-- 素材出处：result/02-objects/、test-procedure.sql -->

## 2.3 五个触发器

第 11 周在 `project/sql/09-programmability/trigger.sql` 落地 4 个**纯集合级** `AFTER` 触发器，全部以 `IF @@ROWCOUNT = 0 RETURN;` 早退，禁止游标与逐行变量赋值，单句多行写入/更新时要么整批合法、要么整批原子回滚：

| 触发器 | 目标表与事件 | 核心集合级守卫与副作用 | 错误码 |
|---|---|---|---|
| `trg_stock_ledger_immutable` | `tbl_stock_ledger`（`AFTER UPDATE, DELETE`） | 命中 `inserted` 即阻断 `UPDATE`；非 `dbo` 角色或命中 `ledger_time < DATEADD(DAY, -1, SYSDATETIME())`（超 24 小时历史已结账流水）阻断 `DELETE`，保留 `dbo` 对 24 小时内测试数据的自清理窗口 | `51501` / `51502` |
| `trg_points_ledger_immutable` | `tbl_points_ledger`（`AFTER UPDATE, DELETE`） | 与库存流水同口径：只增不改；禁止非 `dbo` 删除及删除超 24 小时（`change_time`）历史积分流水 | `51503` / `51504` |
| `trg_order_detail_spec_type_guard` | `tbl_order_detail`（`AFTER INSERT, UPDATE`） | 将 `inserted` 分别关联 `tbl_spec_option`，校验 `cup_spec_id` / `sugar_spec_id` / `ice_spec_id` 必须严格属于 `CUP` / `SUGAR` / `ICE`，封堵绕过应用层错填规格导致跳过糖浆扣料的漏洞 | `51511` / `51512` / `51513` |
| `trg_order_header_state_guard` | `tbl_order_header`（`AFTER UPDATE`） | 以 `IF NOT UPDATE(order_status) RETURN;` 仅监控状态变更（兼防内部回写触发递归）；阻断终态（`COMPLETED`/`CANCELLED`/`ABANDONED`）改态与非白名单跳态（合法流转仅 `PENDING -> MAKING\|CANCELLED`、`MAKING -> READY`、`READY -> COMPLETED\|ABANDONED`）；流转至 `COMPLETED` 且 `finish_time IS NULL` 时自动回填不早于 `order_time`/`pay_time` 的完成时间 | `51521` / `51522` |

验证由 `project/sql/09-programmability/test-trigger.sql` 覆盖 **18 条正反例（T01—T18，实测 18/18 PASS）**，并在回归基线 `regression.sql` 中固化为 **TC-21**：
- 流水防篡改（T01—T08）：实测 `UPDATE`（51501/51503）、`dbo` 删 24h 前历史种子流水（51502/51504）、`usr_test_manager` 删 24h 内流水（51502/51504）全部拦截，`dbo` 删 24h 内测试行放行；
- 规格守卫（T09—T13）：覆盖合法三规格正例、三类错填单行反例（51511—51513）及「1 合法 + 1 错填」单句多行批量插入整批回滚（51512，前后行数一致）；
- 订单状态机（T14—T18）：覆盖 `PENDING -> MAKING -> READY -> COMPLETED` 完整链路与 `finish_time` 自动补全、终态回退/取消单复活拦截（51521）、跨态与制作中取消拦截（51522）。

<!-- 素材出处：project/sql/09-programmability/trigger.sql、test-trigger.sql（18/18）、regression.sql TC-21 -->

## 2.4 窗口函数：六段业务查询

TODO（DiSod）：查询 1—4（累计与环比 / 分类内排名与占比 / 近 3 日移动平均 / 排名口径对照）各 1 段 + 实测表

**查询 5 · 会员价值分层与平均复购间隔**（方案 B 吸纳，原 AQ2）：按有效单口径（`member_id IS NOT NULL AND pay_status='SUCCESS' AND order_status<>'CANCELLED'`），先用 `LAG(order_time) OVER (PARTITION BY member_id ORDER BY order_time, order_id)` 取每位会员上一单时间，再用 `DATEDIFF(MINUTE, prev_order_time, order_time) / 60.0` 求平均复购间隔（分钟转小时，避免 `DATEDIFF(HOUR)` 整点截断，首单 `NULL` 自然不计入均值）；外层以 `DENSE_RANK() OVER (ORDER BY 累计实付 DESC)` 做不跳号消费排名，以 `NTILE(4) OVER (ORDER BY 累计实付 DESC, member_code ASC)` 切分四档价值分位（加第二排序键消除并列分桶抖动）。

**查询 6 · 原料消耗成本 ABC 帕累托**（方案 B 吸纳，原 AQ3）：严格限定 `tbl_stock_ledger.ledger_type = 'SALES_USE'`（排除采购入库、损耗与期初结转），聚合各原料累计耗用量与消耗成本（`-sl.qty * i.moving_avg_cost`），以 `SUM(累计消耗成本) OVER (ORDER BY 累计消耗成本 DESC, ingredient_code ASC ROWS UNBOUNDED PRECEDING)` 与全店总成本 `SUM(...) OVER ()` 计算累计占比，按 `≤80%`（A 核心）、`≤95%`（B 重要）、其余（C 常规）划分三档。

`test-window.sql` 第 **22—30 条断言（9/9 PASS，全脚本 30/30 PASS）**实测核验结果：

| 断言范围 | 核验项 | 实测结果 |
|---|---|---|
| 22—24 | 会员四分位与排名 | **80** 名有有效单会员均分为 **4 桶（每桶 20 人）**，消费第 1 为 `member_id = 22` |
| 25—26 | 复购间隔结构不变量 | 共 **1,099** 条复购间隔（= 有效单数 − 有单会员数），最小间隔 `0` 分钟（无负值，种子含 2 条同分钟连续下单） |
| 27—30 | 原料 ABC 帕累托 | 仅 `SALES_USE` 覆盖 **48 / 60** 种有流水原料；A 档上限 **78.88%**（≤80%）、B 档上限 **94.79%**（≤95%）、末行累计占比 **100.00%** |

<!-- 素材出处：project/sql/09-programmability/window_query.sql（查询 5—6）、test-window.sql（断言 22—30） -->

## 2.5 递归：日期不是表里的数据

TODO：R1 补零 / R2 断档识别 / R3 品类树，含三段实测输出

## 2.6 四段事务脚本：订单与补货边界

TODO（DiSod）：`tx1`（下单提交五步）+ `tx2`（下单回滚基线比对），含两次运行输出

在订单两条链路之外，方案 B 补齐了**补货入库两条 T-SQL 事务脚本**（`SET XACT_ABORT ON` + `TRY/CATCH` + 原料行 `WITH (UPDLOCK, ROWLOCK)` 悲观锁），验证跨采购单、采购明细、原料表与库存流水四表的原子性与零漂移闭环：

| 脚本 | 场景与事务边界 | 实测结果与零漂移校验 |
|---|---|---|
| `tx3-purchase-commit.sql` | 预建演示采购单 `TX3-DEMO-PO`（`ORDERED`，订购 100.000，单价 `+0.0200`），事务内对目标原料加 `UPDLOCK, ROWLOCK` 后原子完成 5 步：① 更新实收量（带 `qty_received + @recv <= qty_ordered` 防超收守卫，不满足抛 `51632`）→ ② 加结存 + ③ 按移动加权公式重算 `moving_avg_cost` → ④ 写 `PURCHASE_IN` 库存流水 → ⑤ 采购单结案 `ACCEPTED` | 提交后实测：实收 **100.000**、结存 **`4418.900 → 4518.900`**、移动加权成本 **`0.0620 → 0.0624`**、本单流水 **1 条**、单据状态 `ACCEPTED`；自清理并按 `Σ流水` 重算结存后，采购单 **8 张**、库存流水 **13,851 条**、结存漂移 **0 行** |
| `tx4-purchase-rollback.sql` | 预建演示采购单 `TX4-DEMO-PO`（订购 50.000），事务内先写结存 `+50.000` 与 `PURCHASE_IN` 流水，随后模拟抽检不合格强制抛出 **`51642`**，在 `CATCH` 中判断 `XACT_STATE() <> 0` 整单 `ROLLBACK` | 捕获 `51642` 后复查：结存仍为 **`4418.900`**、成本仍为 **`0.0620`**、本单流水 **0 条**、明细实收 **`0.000`**；清理演示单头/明细后，采购单 **8 张**、流水 **13,851 条**、结存漂移 **0 行**（全库 7 项基线不变量未受任何污染） |

<!-- 素材出处：project/sql/10-transaction/tx3-purchase-commit.sql、tx4-purchase-rollback.sql -->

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
`ACCEPTED`，语义不同）；下单整体下沉（那是 ISSUE-021 的 P-2，另开一批）。

新增 `09-programmability/grants.sql` 授 8 条程序对象权限 —— 应用是 `EXECUTE AS USER` 跑的，
没授权就撞 229。**踩到一个真限制**：标量函数只能 `GRANT EXECUTE`，`SELECT` 会报
4606「特权与对象不兼容」；内联表值函数才是 `SELECT`。

换了之后有两个数字变了，都写进断言而不是悄悄改：TC-15 权限计数（店长 83/29、收银 21/14、
库管 12/8）、新单折扣多了满减与会员 1 元（8 元单用 5 元券，实付 3.00 → 2.00）。

<!-- 素材出处：result/07-app/manager.png（区间汇总卡）、ISSUE-024 -->

## 2.8 双会话并发控制与死锁实验（第 13 周）

<!-- 排版提示（DiSod 统稿时处理）：当前 `## 2.7 整合` 位于下方 `# 3. 测试` 之内，统稿可将 `## 2.7` 移至本节前，使 2.1—2.8 顺序连贯 -->

第 13 周以 `project/sql/10-transaction/concurrency-guide.sql`（SSMS 双窗口复现手册）与 `project/sql/10-transaction/run-concurrency-experiments.py`（双会话多线程自动复现 + `sys.dm_os_waiting_tasks` / `sys.dm_tran_locks` 实时锁抓包）完成 3 大类 7 组并发对照实验，实测全量输出存档于 `weeks/submissions/v2.0/result/concurrency-experiments.txt`：

| 组别 | 实验内容与靶表 | 对照机制 | 实测现象与量化证据 |
|---|---|---|---|
| **Exp 1A** | 脏读（`tbl_ingredient` `id=1`） | `READ UNCOMMITTED` vs `READ COMMITTED` | A 未提交 `+888.000` 后回滚；`READ UNCOMMITTED` 读到脏值 **`5306.900`**；`READ COMMITTED` 阻塞 **`251.0ms`** 至回滚后读回原值 **`4418.900`** |
| **Exp 1B** | 不可重复读（`tbl_ingredient` `id=1`） | `READ COMMITTED` vs `REPEATABLE READ` | B 在 A 两次读之间提交 `+10.000`；`READ COMMITTED` 两次读漂移（`4418.900 → 4428.900`，写耗时 `5.6ms`）；`REPEATABLE READ` 下 S 锁阻塞 B **`351.4ms`**，A 两次读一致（`4418.900 → 4418.900`） |
| **Exp 1C** | 幻读（`tbl_product_category` `PHANTOM%`） | `REPEATABLE READ` vs `SERIALIZABLE` | B 在 A 两次 `COUNT(*)` 之间插入 `'PHANTOM1'`；`REPEATABLE READ` 出现幻行（`0 → 1`）；`SERIALIZABLE` 范围锁阻塞 B **`352.0ms`**，计数恒定（`0 → 0`） |
| **Exp 2A** | 无锁并发防超卖失败（`tbl_ingredient` `id=1`） | 无锁 `SELECT` + `Barrier(2)` 同步扣减 | 预置结存 `100.000`、双线程各扣 `100.000`：均通过应用层余量检查，线程 B 提交后，线程 A 撞 `ck_ingredient_qty_on_hand` 报 **`547`** 崩溃（典型 TOCTOU 竞态） |
| **Exp 2B** | `UPDLOCK` 锁等待与优雅防超卖 | `SELECT ... WITH (UPDLOCK, ROWLOCK)` + DMV 抓包 | 线程 A 提交（扣 `100.000`），线程 B 被阻塞后读到余量不足优雅拒绝（`graceful_reject`）；DMV 现场抓到等待链：**`SPID=56` 被 `SPID=54` 阻塞，`wait_type=LCK_M_U`、`mode=U`、`resource=KEY`** |
| **Exp 3A** | `AB-BA` 死锁复现（`ingredient_id = 1, 2`） | A 锁 `1 → 2` vs B 锁 `2 → 1`（`UPDLOCK, ROWLOCK`） | 稳定触发 SQL Server 死锁检测：A 提交，B（进程 ID `57`）被选为牺牲品抛出 **`Msg 1205`** |
| **Exp 3B** | 升序加锁根治死锁 | 统一按 `sorted([2, 1])` 即 `1 → 2` 升序加锁 | 连跑 5 轮共 **10 次并发事务全部提交，死锁次数 = 0** |

**零漂移闭环核对**：脚本首尾自动校验业务不变量，起止状态完全一致——**`订单=1963, 库存漂移=0, 积分漂移=0`**。该组实验直接支撑后续 P-2（`usp_create_order`）采用「按 `ingredient_id` 升序加 `UPDLOCK, ROWLOCK`」作为并发扣料的标准范式。

<!-- 素材出处：project/sql/10-transaction/concurrency-guide.sql、run-concurrency-experiments.py、weeks/submissions/v2.0/result/concurrency-experiments.txt -->

# 3. 测试：这一阶段的「证明」长什么样

## 3.1 五套库内断言 + 21 项回归

| 脚本 | 断言数 | 怎么判 | 结果 |
|---|---:|---|---|
| `test-function.sql` | 22 | 固定条数，漏跑判红 | 22/22 |
| `test-procedure.sql` | 22 | 同上 | 22/22 |
| `test-trigger.sql` | 18 | 同上 | 18/18 |
| `test-window.sql` | 30 | 同上，全只读 | 30/30 |
| `test-recursive.sql` | 15 | 同上，全只读 | 15/15 |
| `regression.sql` | 21 | TC-01…TC-21 | 21/21 |

<!-- 素材出处：result/03-regression/regression-verdict.png（21/21）、各 test-*.sql 输出 -->

## 3.2 变异测试：断言到底在不在验

TODO：窗口函数那一轮的四处变异与「假通过」复盘（用例 12 收紧）

## 3.3 应用层没被改坏

`pytest` 58 passed（第 10—11 周从 46 涨到 58，新增两批回归用例），四层验证照旧：
静态 pytest → 连库 regression → 三份基线快照 293 行 → 真 HTTP 点击。

TODO：补一张四层验证矩阵表

# 4. 这一阶段踩的坑

> 只写「改了代码才发现」的，不写纯语法备忘。

## 4.1 存储过程返回多个结果集时，`INSERT … EXEC` 必报 213

TODO：现象（消息 213 列数不匹配）、根因（SQL Server 不支持从多结果集过程取第一个）、
修法（`usp_sales_report` 只返回汇总，明细交给 `fn_sales_summary`）、证明（22/22）

## 4.2 用例会「悄悄消失」——少一条反而全绿

TODO：`SELECT TOP 1` 从真实数据挑「已达标原料」，重建后挑不到 → 少一条；
改为事务里造数据 + 固定总数 22

## 4.3 测试依赖「库里还有可用券」

TODO：用户演示把券用掉 → 券用例退化成「无券」→ 3 条红；改为事务内造 `TESTFN0001/0002`

## 4.4 我写错的预期值：55 元 + 5 元券

TODO：我预期 5，实际 8（券与满减取大），实现对、测试错

## 4.5 往 `tbl_order_header` 写数据必须 `SET QUOTED_IDENTIFIER ON`

TODO：筛选索引 `uq_order_header_coupon` 导致 `消息 1934`，`sqlcmd` 默认 OFF

## 4.6 配方里 `sugar_spec_id IS NULL` 的行不能漏

TODO：只写 `= @sugar_id` 会「没有配方行」，基础原料与糖度无关

## 4.7 `date` 不能减 `bigint`

TODO：`营业日 - ROW_NUMBER()` 报类型冲突，改 `DATEADD(DAY, -CAST(... AS INT), d)`

## 4.8 变异测试抓出的假通过

TODO：用例 12 `COUNT(DISTINCT)=COUNT(*)` 恒真，去掉 `PARTITION BY` 仍绿

# 5. 总结

## 5.1 对照课程第 10—13 周任务

TODO：六项任务逐项对照表（销售统计过程 / 库存调整过程 / 补货量函数 / 销售汇总 TVF /
折扣计算 / 整合）+ 第 11—13 周（触发器与窗口 / 递归与事务 / 并发）

## 5.2 还没做到的和下一步

并发与死锁已完成（第 13 周，hezhlin5 主责，见 `result/concurrency-experiments.txt`）；
应用层五处已切到库内对象（见 §2.7），仍留在应用层的是**收货**与**下单整体下沉**；
品类树真实数据仍是平的，多级展示靠临时表演示。

# 附录

## 附录 A · AI 使用记录（摘要）

TODO：指向 `ai-log.md` 的本阶段条目

## 附录 B · 组内分工

TODO：继承 v1.0 的分工表，补第 10—13 周的分工
