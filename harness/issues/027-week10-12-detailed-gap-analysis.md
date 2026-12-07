# ISSUE-027 · 第 10—12 周「详细版任务说明」对照：3 处真缺口与 3 项待拍板

| 项 | 内容 |
|---|---|
| **状态** | 🟡 **待拍板**（3 项决策） |
| **提报人** | DiSod |
| **提报日期** | 2026-12-06 |
| **依据** | `第10周任务讲解 (1).docx`、`第11周任务讲解.docx`、`第十二周任务讲解.docx`（各 33—37 行，均为「第三阶段引言 + 当周章节」） |
| **结论** | 第 10 周**已齐**；第 11 周缺 **2 个触发器**；第 12 周缺 **1 段事务语义**、**2 个文件名** |

## 0. 一句话

三份详细版把「做什么」写得比周次表细，逐条对下来：**第 10 周的 6 项全部落地**；第 11 周要的两个触发器里，我们只有"防篡改/状态机"类，**没有"库存审计"和"完成前校验"**；第 12 周要的"订单完成事务"我们是"下单即扣料"，**语义对不上**，且交付文件名与课程要求不一致。

## 1. 三份文档的共同结构

三份都是同一份阶段引言（阶段目的 / 阶段目标 / 四周周次表）+ 当周章节（本周目标 / 任务 / 本周作业 / 提示与常见问题）。所以真正有差异的只有当周那一节。

## 2. 逐条对照

### 2.1 第 10 周（存储过程与函数）

| 课程要求 | 我们的落点 | 结论 |
|---|---|---|
| ① 销售统计存储过程（起止日期 → 订单数/销售数量/销售金额/商品销售情况；检查日期范围；处理无记录） | `usp_sales_report`（51401 空参 / 51402 起止颠倒 / 51403 超 366 天；汇总恒一行、空区间返回 0） | ✅ |
| ② 库存调整过程（商品号/调整量/原因/员工号；不存在、为零、不足要拒；成功后存新结存与调整记录） | `usp_stock_adjust`（51411—51416） | ✅ |
| ③ 补货量函数（当前/最低/目标；达标返 0；不存在明确处理；不得为负） | `fn_replenish_qty`（不存在返 NULL、两个水位都没配返 0） | ✅ |
| ④ 销售汇总表值函数（能在 `SELECT` 中调用） | `fn_sales_summary`（内联 TVF） | ✅ |
| ⑤ 折扣**用函数**；历史订单实际折扣与成交价**落库** | `fn_discount_amount`；`tbl_order_header.discount_amount` 与 `amount_paid` 每单都存 | ✅ |
| ⑥ 整合：应用里已实现的替换掉，页面层只调用 | 五处改调库内对象 + `grants.sql` 授 8 条（ISSUE-024） | ✅ |
| 作业：`procedure.sql` / `function.sql` / 调用与测试脚本 / 区分过程与函数 / 结果记录 | 前两者各 1 份；`test-function.sql` 22 条、`test-procedure.sql` 22 条；`programmability.md` 有三条判据与 15 行结果记录 | ✅ |

### 2.2 第 11 周（触发器与窗口函数）

| 课程要求 | 我们的落点 | 结论 |
|---|---|---|
| ① **库存审计触发器**：库存增/减/改时自动记录「商品号、调整前数量、调整后数量、变化数量、操作时间、操作类型、操作人员」 | 现有 4 个触发器：`trg_stock_ledger_immutable`、`trg_points_ledger_immutable`（防改/删流水）、`trg_order_detail_spec_type_guard`（规格类型集合级校验）、`trg_order_header_state_guard`（状态机）。**流水是应用层 `apply_movement()` 与过程显式写的，不是触发器自动记的** | ❌ **缺** |
| ② **订单完成规则触发器**：状态改「已完成」时检查明细、商品、购买数量、库存、订单金额；不满足拒绝；已完成不能重复完成 | `trg_order_header_state_guard` 只做「终态不可逆 + 只允许 5 条正向流转 + 到 COMPLETED 补 `finish_time`」，**没有任何完成前条件校验** | 🟡 **半缺** |
| ③ 排名查询（`RANK` / `DENSE_RANK` / `ROW_NUMBER`，说明业务含义） | `window_query.sql` 查询 2（分类内排名 + 占分类比 + 占全店比）、查询 4（三函数口径对照） | ✅ |
| ④ 累计值查询（明确排序字段） | 查询 1（`ROWS UNBOUNDED PRECEDING` + `LAG` 环比） | ✅ |
| ⑤ 移动平均（最近 3 天/3 笔/3 月，说明窗口范围与用途） | 查询 3（`ROWS BETWEEN 2 PRECEDING AND CURRENT ROW` + 窗口内天数） | ✅ |
| 作业：`trigger.sql` / `window_query.sql` / 测试脚本（含**多条修改**）/ 结果记录 | `test-trigger.sql` 18 条（含 T13「1 合法 + 1 非法整批原子回滚」）、`test-window.sql` 30 条 | ✅（"触发器能处理多行"已覆盖） |

### 2.3 第 12 周（递归查询与业务事务）

| 课程要求 | 我们的落点 | 结论 |
|---|---|---|
| ① 梳理事务入口与测试数据（订单/明细/库存/补货/审计表关系；商品 P、Q 与初始值） | `tx1`—`tx4` 各自建测试数据并自清理；并发实验用 P=`I019`、Q=`I024` | 🟡 分散在各脚本，缺一份集中说明 |
| ② 层级递归查询（分类—子分类，根/子/孙/另一分支；查根/中间/叶子/不存在编号） | `recursive_query.sql` R3：三级树 + 祖先-后代汇总，但**树造在 `#tmp_category` 临时表**里，真表 `parent_category_id` 仍全 NULL | 🟡 **可解释，需在报告说清** |
| ③ **订单完成事务**：输入待完成订单 → 校验状态/明细/数量/库存 → 汇总需求扣库存 → 核算金额 → 改完成 → 提交；不存在/已完成/无明细/库存不足返回明确结果 | `order_transaction.sql` 第一部分是**下单事务**（建单 + 扣料 + 积分，下单即扣库存）；**第三部分补了订单完成事务**：`usp_complete_order` 做状态机 + 明细/数量/金额/流水四项前置校验，改 `COMPLETED` 并补 `finish_time`，`WHERE order_status='READY'` 兜并发；`trg_order_header_state_guard` 用 51523—51526 兜底。口径仍是"下单即扣、完成不再动库存"（课程允许的两条简化路径之一），已在报告写明 | ✅ **已补齐（决策 2 + `usp_complete_order`）** |
| ④ 模拟补货入库事务（检查商品/数量/单据状态 → 同事务加库存、更新明细与时间与状态 → 提交；重复执行不重复加库存） | `restock_transaction.sql` 第一部分（`qty_received + @recv <= qty_ordered`、单据置 `ACCEPTED`）、第二部分中途 `THROW 51642` 回滚 | ✅ |
| ⑤ 逐项验证提交 / 回滚 / 重复调用；失败用例要**在写入部分数据之后**触发 | `tx2`（超扣撞 547）、`tx4`（入库后单据完成前失败）；`test-recursive` 15 条 | ✅ |
| ⑥ 整合任务 | 已随第 10 周完成任务⑥ | ✅ |
| 作业：`recursive_query.sql`、**`order_transaction.sql`、`restock_transaction.sql`**、验证记录、README 与阶段报告材料 | 递归脚本齐；两个事务脚本已按课程命名（`order_transaction.sql` 三部分、`restock_transaction.sql` 两部分），`tx1`—`tx4` 合入后删除 | ✅ **已对齐** |

## 3. 三个缺口的准确位置

| # | 缺口 | 位置 |
|---|---|---|
| G1 | 无库存审计触发器 | `project/sql/09-programmability/trigger.sql`（现有 4 个：51501/51502/51503/51504/51511—51513/51521/51522）；`tbl_stock_ledger` 列见 §4 方案 B |
| G2 | ~~无订单完成前校验~~ → 已补 | `trg_order_header_state_guard` 增 51523—51526 四条完成前校验（见 §8） |
| G3 | ~~缺"订单完成事务"与两个文件名~~ → 已补 | `project/sql/10-transaction/order_transaction.sql`（含第三部分完成事务）、`restock_transaction.sql` |

补充事实：`tbl_stock_ledger` 现有列 `ledger_id / ingredient_id / ledger_type / qty / ref_type / purchase_order_id / order_id / operator_id / ledger_time / remark` —— 课程的七项里，**"变化数量、时间、类型、人员"都有，只缺"调整前/调整后"**；当前表数 **18**（`ISSUE-021` §3 #4 定的是「不建新表、18 表冻结」）。

## 4. 三项待拍板

### 决策 1：库存审计触发器要不要破例加一张审计表？（✅ 已定：方案 B，2026-12-07）

| 方案 | 做法 | 代价 |
|---|---|---|
| **A（建议）** | 新增 `tbl_stock_audit`（18 → **19 表**），`trg_ingredient_qty_audit` 在 `tbl_ingredient` 的 `AFTER UPDATE` 里写「前值 / 后值 / 变化量 / 时间 / 类型 / 操作人」 | 破「18 表冻结」；要改表数断言（TC-01）、报告、数据字典、`99-rebuild` 统计 |
| B | 不加表：把写流水改由触发器完成，"前→后"塞进 `tbl_stock_ledger.remark NVARCHAR(200)`，再给视图拆两列 | 零结构变更，但会把"写流水"从过程/`apply_movement()` 挪到触发器，与现有唯一入口打架，且"前/后"是字符串、不可直接聚合 |
| C | 不加表也不改触发器：用 `SUM(qty) OVER (ORDER BY ledger_id)` 现算前值，写一份"审计视图" | 最省事，但**不是触发器自动记录**，不满足课程原意 |

### 决策 2：订单完成规则触发器校验哪几条？

建议四条（均不需新表）：① 至少一条明细 ② 每条 `qty > 0` ③ `amount_due = Σ subtotal − discount_amount` ④ 该单已有 `SALES_USE` 流水（证明库存扣过）。
**不校验"库存是否还够"** —— 我们是下单即扣，完成时再查会把"已被后续订单消耗"误判成"完成失败"。

### 决策 3：第 12 周那两个文件名

建议改名为课程要求的 `order_transaction.sql`（提交 + 回滚两段合一）与 `restock_transaction.sql`，保留现有 `tx1`—`tx4` 作为被 `:r` 引用的实现（或直接改名并同步所有引用）。纯改名，逻辑不动。

### 附带建议：补 `usp_complete_order`

第 12 周要的"订单完成事务"可以补一个 `usp_complete_order(@order_id)`：校验 ①—④ 后把状态推到 `COMPLETED`。它和决策 2 的触发器正好构成"过程做主路径、触发器兜底"，也不破坏现有 PENDING→MAKING→READY→COMPLETED 的取餐流程。

## 5. 已满足、不用重复劳动的部分

- 第 10 周六个对象 + 整合 + 授权（107 条库内断言、21 项回归、58 条应用测试）
- 第 11 周三类窗口查询（6 段、30 条断言）与触发器多行处理（T13）
- 第 12 周递归（R1 补零 / R2 断档 / R3 三级树，15 条断言）、补货事务提交与回滚、并发全套（29 个分会话脚本 + 2 个自动化 + 死锁现场取证）

## 6. 复核命令

```powershell
# 现有触发器清单与错误码
sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -h -1 -W -s '|' -Q "SELECT name FROM sys.triggers WHERE is_ms_shipped = 0 ORDER BY name;"

# 流水表列（确认缺"前/后"）
sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -h -1 -W -s '|' -Q "SELECT name FROM sys.columns WHERE object_id = OBJECT_ID('dbo.tbl_stock_ledger') ORDER BY column_id;"

# 事务脚本现状
Get-ChildItem project\sql\10-transaction\*.sql | Select-Object -ExpandProperty Name
```

## 7. 决策 1 的实施记录（方案 B：不加表，用豁免标记区分入口）

**结论**：不新增 `tbl_stock_audit`，18 表保持不变；审计行就写进现有的 `tbl_stock_ledger`（`ref_type='MANUAL'`）。

**判定标准**：A6 不变量本身。`trg_ingredient_qty_audit`（`ON dbo.tbl_ingredient AFTER UPDATE`）比较新结存与 `Σ tbl_stock_ledger.qty`：

- 两者相等 → 这次变更已有流水解释，什么也不做；
- 两者不等 → 有人绕过入口改了结存，补一条 `MANUAL` 流水（`remark = N'未登记结存变更：前 → 后（变化 x）'`），A6 随自愈。

"前值"由窗口函数精确重建，不需要新增列：

```sql
SUM(qty) OVER (PARTITION BY ingredient_id ORDER BY ledger_id ROWS UNBOUNDED PRECEDING) - qty
```

**豁免机制**：业务入口在改结存前声明 `EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;`，触发器见到标记直接 `RETURN`。涉及四处：

| 入口 | 位置 | 做法 |
| --- | --- | --- |
| 应用统一入口 | `project/app/dao/stock_dao.py` 的 `begin_business_write()` / `end_business_write()` | `apply_movement()` 用 `try/finally` 包住 |
| 下单扣料 | `project/app/service/ordering.py` 的 `need.items()` 循环 | 同上，整段包住 |
| 库存调整过程 | `project/sql/09-programmability/procedure.sql` 的 `usp_stock_adjust` | `BEGIN TRAN` 后设，`COMMIT` 后清、`CATCH` 里也清 |
| 事务脚本 | `order_transaction.sql`、`restock_transaction.sql` | 脚本级设一次，文件末尾清 |

**为什么不靠"先写流水、后改结存"的语句顺序**：第一版就是那么做的，`tx1` 每跑一次多出 5 条误记的审计行（13851 → 13856），最小复现却不复现，根因没定位住 —— 依赖隐式顺序的约定在多行 UPDATE、事务脚本、测试清理三条路径上都可能失效，于是改成显式声明。

**验证**（`99-rebuild` 后逐套件）：

| 检查 | 结果 |
| --- | --- |
| `pytest` | 58 passed |
| `test-trigger.sql` | 20 / 20（T19 直改库被记录、T20 业务入口不重复记账） |
| `regression.sql` | 21 / 21（TC-21 断言 5 个触发器） |
| 函数 / 过程 / 窗口 / 递归 | 22 / 22 / 30 / 15 |
| `tx1`—`tx4` | 全 PASS，清理后流水恒为 13851 条、漂移 0 行 |
| 库终态 | `ledgers=13851, audits=0, drift=0, trg=5` |

**连带改动**：`test-trigger.sql` 的 T19/T20 与清理段、`regression.sql` TC-21、`99-rebuild.sql` 末段文案、`project/app/tests/test_staff_workbench.py` 的 `finally` 清理（改成"先删流水、再按 Σ 重算结存"）、`project/docs/business-rules.md` A6 行、`weeks/submissions/v2.0/report.md` §2.3。

## 8. 决策 2 / 决策 3 的实施记录（2026-12-07，用户「就这么做」）

**决策 2：订单完成前校验（四条，不加表）**

`project/sql/09-programmability/trigger.sql` 的 `trg_order_header_state_guard` 在原有 51521/51522 之后新增，仅在 `d.order_status <> 'COMPLETED' AND i.order_status = 'COMPLETED'` 时判定：

| 错误码 | 规则 |
| --- | --- |
| 51523 | 该单没有任何明细 |
| 51524 | 存在 `qty <= 0` 的明细行 |
| 51525 | `amount_due <> Σsubtotal - discount_amount` |
| 51526 | 该单没有任何 `SALES_USE` 扣料流水（证明库存没扣过） |

**刻意不校验"库存是否还够"**：下单即扣，完成时再查会把"已被后续订单消耗"误判成"完成失败"。上线前用真实数据核过：`COMPLETED` 单 1,894 张，四类违规 **各 0 条**，不会卡住历史单。

**决策 3：文件名对齐**

| 旧 | 新 |
| --- | --- |
| `tx1-order-commit.sql` + `tx2-order-rollback.sql` | `order_transaction.sql` 第一 / 第二部分（+ 新增第三部分「订单完成事务」） |
| `tx3-purchase-commit.sql` + `tx4-purchase-rollback.sql` | `restock_transaction.sql` 第一 / 第二部分 |

**附带建议已落地**：`project/sql/09-programmability/procedure.sql` 新增第 4 个过程 `usp_complete_order @order_id INT, @result NVARCHAR(200) OUTPUT` —— `51541` 订单号空 / `51542` 不存在 / 已完成则写 `@result` 直接返回（**幂等**）/ `51543` 非 `READY` / `51544`—`51547` 对应四条前置校验；`UPDATE ... WHERE order_status='READY'` 影响 0 行即 `ROLLBACK` + `THROW 51548`（并发保护）；`finish_time` 同时满足 `ck_order_header_finish_after_pay`。过程是主路径、触发器是兜底，两者共用同一套判定口径。

**验证**（`99-rebuild` 后逐套件）：`pytest` 58 passed；`test-trigger` **25/25**（新增 T21—T25）；`test-procedure` **26**（新增 4 条，T23 正常完成并自动补 `finish_time`）；`test-function` 22、`test-window` 30、`test-recursive` 15；`order_transaction.sql` 与 `restock_transaction.sql` 均 exit=0；`regression` 21/21。
