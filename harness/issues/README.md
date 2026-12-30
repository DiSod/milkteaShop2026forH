# issues · 团队协作与技术排雷看板

本项目采用 **Agent 原生文件式 Issue 系统**。
用于在舍友二人与各自的 AI Agent 之间建立高效、异步、可追溯的技术交流通道，无需对微观技术细节进行低效的口头传达。

---

## 规则摘要（两句话铁律）
1. **统一在 `main` 追踪**：所有 Issue 直接在 `main` 维护，一 Issue 一文件，避免并发编辑大文件产生 Git 冲突；
2. **开工必对齐，修复随合闭环**：
   - Agent 每次开工前，先读取本看板认领属于自己的待办；
   - 开发分支每次动工前先 `git pull --rebase origin main`；
   - 修复分支在本地跑通 `project/sql/99-rebuild.sql` 后，将对应 Issue 标记为 `🟢 已解决`，合并回 `main` 闭环。

---

## 当前 Issue 看板索引

| 编号 | 核心主题 | 类型 | 建议指派 | 状态 | 关联核心文件 |
|---|---|---|---|---|---|
| [**001**](001-real-world-inventory-and-backflushing.md) | **还原真实奶茶店库存机制**：反冲倒扣、手工沽清与打烊损耗（取消“还能做几杯”与两层移库流水） | 业务模型重构 | 双人共同讨论 / 文档主编 | 🟢 **已解决** | [`weeks/week02/issue-review.md`](../../weeks/week02/issue-review.md) (D1~D5) |
| [**002**](002-schema-scope-and-table-count.md) | **第 1 阶段表结构精简**：从 21 张表收敛至 10~12 张核心表（定案 17 张） | 架构边界 | 双人共同讨论 / 文档主编 | 🟢 **已解决** | [`weeks/week02/issue-review.md`](../../weeks/week02/issue-review.md) (2.1~2.10) |
| [**003**](003-add-supplier-entity.md) | **采购单补全供应商外码**：补建极简 `tbl_supplier`，消除“向空气采购”漏洞 | 关系规范化 | 双人共同讨论 / 文档主编 | 🟢 **已解决** | [`weeks/week01/business-requirements.md`](../../weeks/week01/business-requirements.md) (§2.4) |
| [**004**](004-data-generation-prototype.md) | **锁定销量母本并启动 Python 仿真造数原型**：验证台账平衡闭环（7天/90天） | 数据工程 | 核心工程 (主抓造数脚本) | 🟢 **已解决** | [`project/data/README.md`](../../project/data/README.md), [`project/data/generate_seed.py`](../../project/data/generate_seed.py) |
| [**005**](005-collaboration-and-git-alignment.md) | **协作与分工定调**：明确文档归舍友、工程分阶段切分、严格遵守 Agent 对齐与提交规范 | 流程与规范 | 双人共同讨论 / 文档主编 | 🟢 **已解决** | [`harness/team/README.md`](../team/README.md), [`04-git-workflow.md`](../conventions/04-git-workflow.md) |
| [**006**](006-sync-schema-design-to-17-tables.md) | **关系模式设计正文全面同步修订至 17 表及历史文档连带对齐** | 文档维护 / 模式对齐 | 文档主编 (DiSod) | 🟢 **已解决** | [`weeks/week02/schema-design.md`](../../weeks/week02/schema-design.md) |
| [**007**](007-seed-generator-encoding-and-datasource.md) | **造数引擎输出规范化（UTF-8 BOM）与配方数据源单一化** | 数据工程 / 编码规范 | 核心工程 (hezhlin5) | 🟢 **已解决** | [`project/data/generate_seed.py`](../../project/data/generate_seed.py), [`04-seed/seed_data.sql`](../../project/sql/04-seed/seed_data.sql) |
| [**008**](008-points-refund-and-crud-robustness.md) | **积分退单约束死锁修复与 CRUD 健壮性加固（防吞库存/防除零崩溃）** | 数据库约束 / DML 健壮性 | 核心工程 (hezhlin5) | 🟢 **已解决** | [`02-constraints/constraints.sql`](../../project/sql/02-constraints/constraints.sql), [`05-dml/crud.sql`](../../project/sql/05-dml/crud.sql) |
| [**009**](009-documentation-consistency-and-cleanup.md) | **交付文档全量一致性清扫与历史残留消除（132 字段定案、ANY 样例清除、D-05a 去重）** | 文档维护 / 一致性排雷 | 文档主编 (DiSod) | 🟢 **已解决** | [`report.md`](../../weeks/submissions/v0.1/report.md), [`data-dictionary.md`](../../project/docs/data-dictionary.md), [`schema-design.md`](../../weeks/week02/schema-design.md) |
| [**010**](010-v0.1-submission-review.md) | ⭐ **v0.1 提交物协同审查** —— 内容合理性 / 文档合理性 / 协同补充（含给 AI 的提示词与审查清单） | 交付审查 / 协同 | **核心工程 (hezhlin5)** | 🟢 **已解决** | [`weeks/submissions/v0.1/`](../../weeks/submissions/v0.1/) 全部 |
| [**011**](011-week06-migration-and-subtotal-alignment.md) | **第 6 周迁移接入策略定案与订单明细 subtotal 加料一致性实测反馈** | 架构决策 / 完整性约束实测 | 双人共同讨论 / 核心工程 (hezhlin5) | 🟢 **已解决** | [`project/docs/v0.1-issues.md`](../../project/docs/v0.1-issues.md), [`weeks/week06/README.md`](../../weeks/week06/README.md) |
| [**012**](012-normalization-paradigm-count-inconsistency.md) | **`normalization.md` 范式判定数字自相矛盾**：§0 写 12 BCNF + 5 反规范化，§3 判定表实为 14 BCNF + 3 张 2NF；并请作者确认标 2NF 的口径 | 文档一致性 / 范式判定口径 | **核心工程 (hezhlin5)** | 🟢 **已解决** | [`project/docs/normalization.md`](../../project/docs/normalization.md) §0 与 §3 |
| [**013**](013-coupon-branch-verification-and-er-sync.md) | **券拆分分支验证环境存疑 + 18 表未回写设计文档**：澄清验证环境(c)与回显、确认18表结构冻结与终态口径 | 协同验证 / 文档一致性 | **核心工程 (hezhlin5)** | 🟢 **已解决** | [`migration.sql`](../../project/sql/11-migration/migration.sql)、[`013-coupon-branch-verification-and-er-sync.md`](013-coupon-branch-verification-and-er-sync.md) |
| [**014**](014-week07-conformance-and-pending.md) | ⭐ **第 7 周应用开发期规范偏差清单**：已修 5 项（积分台账不可对账 / 时间序只约束一半 / 单价精度错用金额定标 / 店长架构级授权 / 业务层岗位校验漏参）+ 待裁定 4 项（登录凭据迁移）+ 已认账 4 项（A11—A14）+ 结构性待议 2 项（P-2/P-3） | 规范符合性 / 权限与安全 / 协同裁定 | **核心工程 (hezhlin5)**：裁定 §4 四问 | 🟢 **已解决** | [`weeks/week07/README.md`](../../weeks/week07/README.md) |
| [**015**](015-week09-ui-redesign.md) | ⭐ **第 9 周界面 MD3 重构**：全站视觉改 Material Design 3（不换框架、不加构建步骤）、点单二级菜单改弹窗、底部悬浮价格栏与购物车抽屉、我的订单拆分（进行中 + 折叠历史）、制作台/库管台折叠区、店长台图表；顺手修 3 个渲染 bug 与 405 被兜底吞掉的异常处理 | 界面与交互 / 交付质量 | 文档主编 (DiSod) | 🟢 **已解决** | [`project/app/README.md`](../../project/app/README.md) §3、[`app.css`](../../project/app/web/static/css/app.css) |
| [**016**](016-v1.0-delivery-handoff.md) | 📄 **v1.0 交付协同**：六件提交物清单、分工事实表（机器统计）、请队友确认 4 条 | 交付协同 | 核心工程 (DiSod) | 📄 存档 | — |
| [**017**](017-v1.0-known-boundaries.md) | 📄 **v1.0 已知边界存档**：原报告 §3.2 的 13 条迁出（10 条界面上不可见、1 条已解决、2 条待 v2.0） | 文档存档 / 范围说明 | 核心工程 (DiSod) | 📄 存档 | — |
| [**018**](018-week09-order-cancellation.md) | ⭐ **订单取消（仅待制作）**：让「下错单」有退路——写 `CANCEL_BACK` 回冲原料、`REVOKE` 扣回积分，`MAKING` 之后不允许 | 功能补齐 / 结构变更 | 核心工程 (DiSod) | 🟢 **已解决** | [`project/app/service/ordering.py`](../../project/app/service/ordering.py) |
| [**019**](019-week09-coupon-redemption.md) | ⭐ **券核销闭环**：券表第 6 周就设计好了，应用里却一次也没用过——默认发券 6 张、下单抵扣、`uq_order_header_coupon` 把「一券一单」落到库层、取消自动退券 | 功能补齐 / 结构变更 | 核心工程 (DiSod) | 🟢 **已解决** | [`project/app/service/ordering.py`](../../project/app/service/ordering.py) |
| [**020**](020-v1.0-contributions-fill-in.md) | 📄 **v1.0 组内分工表补全**：何争霖已完成 §4 本人撰写与定稿，确认四点与 §6 记录，附录 B 引用核验一致 | 交付协同 | 核心工程 (hezhlin5) | 🟢 **已解决** | [`weeks/submissions/v1.0/contributions.md`](../../weeks/submissions/v1.0/contributions.md) |
| [**021**](021-v2.0-scope-and-week11-triggers.md) | ⭐ **v2.0（第 10–13 周）范围裁定与第 11 周触发器体系**：4 个集合级触发器落地（流水不可篡改 / 规格类型校验 / 订单状态机守卫）+ v2.0 分工与四项边界提案 | 架构裁定 / 功能落地 | 核心工程 (hezhlin5) / 双人确认 | 🟢 **已解决** | [`09-programmability/trigger.sql`](../../project/sql/09-programmability/trigger.sql) |
| [**022**](022-week12-overlap-and-week13-concurrency.md) | ⭐ **第 12—13 周脚本重叠裁定**：定案方案 B 去重吸纳（会员四分位 / ABC 帕累托 / 临时表多级品类树 / 补货事务 `tx3`/`tx4` / 并发套件），5 问已回复并随分支合入 `main` 闭环 | 范围裁定 / 去重协同 | 核心工程 (DiSod) / hezhlin5 | 🟢 **已解决** | [`harness/issues/022-week12-overlap-and-week13-concurrency.md`](022-week12-overlap-and-week13-concurrency.md) |
| [**023**](023-week12-merge-branch.md) | ⭐ **分支说明：`feat/week12-merge-advanced`（方案 B 产物）**：hezhlin5 完成复核补修（BOM/精度/清理/D口径/断言确定性/并发实测存档）并全绿 squash 合入 `main` | 分支协同 / 复核闭环 | 核心工程 (DiSod) / hezhlin5 | 🟢 **已解决** | [`harness/issues/023-week12-merge-branch.md`](023-week12-merge-branch.md) |
| [**024**](024-week10-integration.md) | ⭐ **第 10 周任务⑥「整合」**：五处应用侧统计/折扣改调库内对象（`usp_daily_report` / `fn_sales_summary` / `fn_replenish_qty` / `usp_stock_adjust` / `fn_discount_amount`），新增 `09-programmability/grants.sql` 授 8 条程序对象权限；先对账后替换 | 功能落地 / 架构收口 | 核心工程 (DiSod) | 🟢 **已解决** | [`09-programmability/grants.sql`](../../project/sql/09-programmability/grants.sql) |
| [**025**](025-v2.0-report-hezhlin5-handoff.md) | 📄 **v2.0 报告 hezhlin5 主责章节交接与统稿勘误提醒**：已补齐 `§2.3` 触发器 / `§2.4` 窗口 5–6 / `§2.6` 补货事务 / `§2.8` 第 13 周并发实测，提醒 4 处统稿小勘误，并预告开启 P-2 分支 | 交付协同 / 文档一致性 | 文档主编 (DiSod) | 🟢 **已解决** | [`weeks/submissions/v2.0/report.md`](../../weeks/submissions/v2.0/report.md) |
| [**026**](026-p2-order-cancel-procedures.md) | ⭐ **P-2 下单与取消下沉存储过程**：新增 `usp_create_order` / `usp_cancel_order`（`EXECUTE AS OWNER` + 升序 `UPDLOCK` + 尊重手动停卖），应用层改走受限角色调用，断言追加至 `test-procedure.sql`；经 DiSod 合入验证与 hezhlin5 合并前审查微修后已合入 `main` 闭环 | 架构落地 / 并发安全 | 核心工程 (hezhlin5) / DiSod 复核 | 🟢 **已解决** | [`09-programmability/procedure.sql`](../../project/sql/09-programmability/procedure.sql) |
| [**027**](027-week10-12-detailed-gap-analysis.md) | ✅ **第 10—12 周「详细版」对照**：三处缺口（库存审计触发器 / 订单完成前校验 / 完成事务语义与两个文件名）**已全部补齐**，18 表未破 / `restock_transaction.sql` 两个文件名；含 3 项待拍板（是否破例加审计表 / 完成校验哪几条 / 是否改名） | 范围裁定 / 课程对照 | 核心工程 (DiSod) | 🟢 **已解决** | [`weeks/week13/README.md`](../../weeks/week13/README.md) |
| [**028**](028-week14-nl2sql-merge.md) | ⭐ **第 14 周「自然语言转 SQL」完整交付与交叉合并（`feat/week14-nl2sql`）**：基于 `feat/week14-schema-context` 补齐 15 题清单、实库基准 SQL、`prompt-v1`/`v2`、`run_llm.py`、两轮 `qwen3.8-omni-flash` 实测（数据 15/15 零回归，规范 5/15→15/15）与 `analysis.md`；DiSod 本机复核 17 条测试与三轮 verify 全过后合入 `main` | 分支协同 / 交叉合并 | 文档主编 (DiSod) | 🟢 **已解决** | [`weeks/week14/README.md`](../../weeks/week14/README.md) |
| [**029**](029-week17-replenish-branch.md) | ⭐ **第 17 周「预测驱动的补货闭环」分支说明（`feat/week17-prediction-replenish`）**：预测驱动补货过程 + 补货反馈表 + 27 条断言、安全库存改服务水平 95% 分位、目标库存法（提前期/在途/起订量）、补货预演与缺货风险两个只读函数 + 9 条断言；99-rebuild 干净重建后全绿 | 分支协同 / 第 17 周交付 | 核心工程 (hezhlin5) 复核合并 | 🟡 待复核合并 | [`weeks/week17/README.md`](../../weeks/week17/README.md) |

> **闭环进度**：🟢 已解决 **26** 条（001—015、018—028）· 🟡 进行中 **1** 条（029 第 17 周分支待复核合并）· 🔴 待处理 **0** 条 · 📄 存档 **2** 份（016 交付协同、017 已知边界）。
>
> ⚠️ **排雷重点**：
> - **008（工程主责）**：✅ 已闭环。修复 `ck_points_ledger_target` 对无券退单的拦截死锁，优化 `crud.sql` 退单聚合回冲与采购加权成本除零保护；
> - **009（文档主责）**：✅ 已闭环。统一 132 字段口径、清理数据字典样例中的 ANY 残留，重构 `schema-design.md` 重复段落；
> - **010（工程主责）**：✅ 已闭环（2026-10-06）。v0.1 六项提交物经何争霖以独立审查者身份复核，结论见 [`010-v0.1-submission-review.md`](010-v0.1-submission-review.md) §5；
> - **011（双人定案 / 工程实测）**：✅ 已闭环（2026-10-14）。穿透实测加料 100% 吻合否决单表 CHECK，定案 `project/sql/11-migration/` 并接入 `99-rebuild.sql`；
> - **012（工程主责）**：✅ 已闭环（2026-10-21）。统一全库 14 纯净 BCNF + 3 受控派生冗余口径（14+3=17），采纳单表超码视角学术定性，补齐无损分解数学证明；
> - **013（工程主责）**：✅ 已闭环（2026-10-28）。澄清验证环境为 (c) 并附带 `-b` 实测回显，确认 18 表结构完全冻结、全库终态统一为 18 表，分支 rebase main 成功；
> - **014（工程主责）**：✅ 已闭环（2026-11-04）。裁定同意解冻 2 字段（137→139）支持凭据、允许 NULL 保障 CRUD 兼容、固化 TC-14 质量断言、确认小写工号规则，特性分支完整合入 main 并跑通全量门禁。
> - **015（文档主责）**：✅ 已闭环（2026-11-08）。整站界面从 Bootstrap 默认样式重构为 Material Design 3（薄荷绿角色色 + filled text field + tonal 组件），点单二级菜单改弹窗、新增底部悬浮价格栏与购物车抽屉；顺带修掉「店长商品表格被压扁」「库管补货预警整列空白」「403 页错误条重复渲染」三个渲染问题，并把被兜底 handler 吞成 500 的 405 还给 HTTP 语义；`pytest` 38 passed、`regression.sql` 14/14 未受影响。

---

## 状态图例
- 🔴 **待处理 (Open)**：已提报，待责任人认领或双人讨论
- 🟡 **进行中 (In Progress)**：责任人已认领，正在对应分支上修复/求证
- 🟢 **已解决 (Resolved)**：修复代码或文档已合并回 main，Issue 关闭
- ⚪ **暂不处理 (WontFix)**：经讨论达成一致，维持原设计或取消

---

## 闭环怎么写（`## 5. 解决记录`）

> 定于 2026-09-23（首次闭环时总结）。**这一节是"修复随合闭环"的落点，不要省。**

### 结构

| 项 | 要求 |
|---|---|
| **处理人** | 谁做的（人名） |
| **解决时间** | 日期；未定案写 `⏳` |
| **状态** | 一句话说清"**解决了什么 / 还等什么**"，不要只写"已完成" |
| **裁决 / 变更说明** | ⭐ **逐条对照原始诉求**给出结论（采纳 / 否决 / 折中），**并说明理由** |
| **commit 引用** | 至少一条能追溯的 commit |
| **遗留** | 未解决的部分**不要删**，写在这里（`03-documentation.md` §6：抹掉未决问题会变成答辩盲区） |

### 范例

见 [`005-collaboration-and-git-alignment.md`](005-collaboration-and-git-alignment.md) 第 5 节 ——
它按"**三条原则 → 落地位置 → commit 引用 → 遗留**"四段写，是目前最干净的一个。

### 两条经验

**① 标题可能与结论不符 —— 不要改标题**

Issue 是"**提议**"，裁决后标题里的主张**可能被否决**。
**保留原标题**（它是历史记录），但在标题下方加一行 `⚠️ 标题说明` 指明差异。

> 例：ISSUE-001 的标题写着"（取消"还能做几杯"…）"，但裁决后**该视图保留**；
> ISSUE-002 的标题写着"收敛至 10~12 张"，但定案是 **17 张**。

**② Issue 之间的依赖要显式写**

**ISSUE-001（单库 vs 双库）直接决定 ISSUE-002 的表数** —— 两者是同一件事的两面。
各自独立裁决容易出半吊子结果（比如"按 002 精简了表数，表里却还留着库位字段"）。

处理方式二选一：
- **合并讨论**：像第 2 周那样把 001/002/003 写进同一份裁决意见；
- **显式声明**：在元数据里加一行 `| **依赖** | [ISSUE-00X](...) |`。

### 当前闭环进度

> **闭环进度**：🟢 已解决 **26** 条（001—015、018—028）· 🟡 进行中 **1** 条（029 第 17 周分支待复核合并）· 🔴 待处理 **0** 条 · 📄 存档 **2** 份（016 交付协同、017 已知边界）。
>
> | 批次 | Issue | 日期 |
> |---|---|---|
> | 第 1 批 | 005 协作规范 | 2026-09-23 |
> | 第 2 批 | **001 库存机制 · 002 表结构精简 · 003 供应商**（双人确认闭环） | 2026-10-03 |
> | 第 3 批 | **004 造数原型**（工程侧） | 2026-10-03 |
> | 第 4 批 | **006 文档正文同步**（文档侧） | 2026-10-03 |
> | 第 5 批 | **007 造数引擎编码与数据源**（工程侧） | 2026-10-04 |
> | 第 6 批 | **008 积分退单约束死锁与 CRUD 健壮性**（工程侧已闭环）<br>**009 文档全量一致性清扫**（文档侧已闭环） | 2026-10-04 |
> | 第 7 批 | **010 v0.1 提交物协同审查**（工程侧以独立审查者身份复核） | 2026-10-06 |
> | 第 8 批 | **011 第 6 周迁移接入定案与加料一致性实测**（工程侧实测与双人定案） | 2026-10-14 |
> | 第 9 批 | **012 范式判定口径与数字自洽闭环**（工程侧统一定案） | 2026-10-21 |
> | 第 10 批 | **013 券拆分分支验证澄清与 18 表终态冻结**（工程侧实测与对齐闭环） | 2026-10-28 |
> | 第 11 批 | **014 第 7 周应用开发期规范偏差清单**（提报，5 项已修 + 4 问待裁定 + 4 项认账） | 2026-11-05（待闭环） |
> | 第 12 批 | **015 第 9 周界面 MD3 重构**（文档侧，界面与交互优化） | 2026-11-08 |
> | 第 13 批 | **016 / 017 v1.0 交付协同与已知边界存档**（文档侧） | 2026-11-09 |
> | 第 14 批 | **018 订单取消（仅待制作）**（工程侧，含 migration-06） | 2026-11-09 |
> | 第 15 批 | **019 券核销闭环**（工程侧，含 migration-07） | 2026-11-09 |
> | 第 16 批 | **020 v1.0 组内分工表定稿**（工程侧完成 §4 本人确认） | 2026-11-10 |
> | 第 17 批 | **021 v2.0 范围裁定与第 11 周触发器体系**（工程侧落地触发器，DiSod 批注同意四项提案） | 2026-11-25 |
> | 第 20 批 | **024 第 10 周任务⑥ 整合**（五处改调库内对象 + 授权 8 条） | 2026-12-01 |
> | 第 21 批 | **025 v2.0 报告统稿**（复核 4 块补写、修正 4 处勘误） | 2026-12-06 |
> | 第 22 批 | **027 详细版任务说明对照**（3 处缺口 + 3 项待拍板） | 2026-12-06 |
> | 第 18 批 | **022 第 12—13 周脚本重叠裁定**（定案方案 B，五问确认并随分支合入闭环） | 2026-11-30 |
> | 第 19 批 | **023 分支 `feat/week12-merge-advanced` 复核合入**（补修 BOM/精度/清理/断言 + 并发实测存档，全绿 squash 入 `main`） | 2026-11-30 |
> | 第 23 批 | **026 P-2 下单与取消下沉存储过程合入闭环**（合入 `feat/week13-p2-merge` 并完成合并前审查微修与全量门禁复验） | 2026-12-08 |
