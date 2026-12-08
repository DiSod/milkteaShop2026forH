# 协同说明 · 项目与交付物现状

> **这份文档解决什么问题**：两个人 + 两个 AI 并行开发时，最贵的不是写代码，是"我以为你那块已经做完了"。
> 这里只回答三件事——**项目本体做到哪了、四份交付物各自到哪了、剩下的事谁在什么时候做**。
> 文中每个数字都能用 §6 的命令重算，不用信我，跑一遍即可。
>
> 快照时间：2026-12-08 · `main` = `39f1868`

---

## 0. 一句话现状

数据库 18 表已冻结、应用四岗位能跑通、测试与证据自成体系；**v0.1 / v1.0 / v2.0 三份交付物已成包**，
**v3.0 与展示未开工**；工程上唯一在途的是 **P-2 下单下沉**（分支已实测全绿，等合并）。

---

## 1. 项目本体

### 1.1 范围

奶茶店「销售 + 库存」一体化：SQL Server 2022 Express 单实例、18 张业务表；
Flask 3 三层应用（`dao` / `service` / `web`）作为数据库的**演示前台**，不是产品。

设计边界（有意为之，别再讨论）：

| 边界 | 口径 |
|---|---|
| 表数量 | **18 表冻结**，第 10 周后不再加表（ISSUE-027 决策 1 选了"不加审计表"） |
| 游客 | 不存在。登录即会员，收银台由员工代客下单（业务规则 A12） |
| 部分退款 | 不做。整单退，退款额只能靠 `pay_status='FAILED'` 反推（A9） |
| 行级权限 | 不上 RLS。库层只到表级 GRANT，行级隔离靠应用 `WHERE`（ISSUE-021 §3） |

### 1.2 数据库：已建成

| 层 | 现状 |
|---|---|
| 结构 | **18 表 / 139 字段 / 31 外键 / 49 CHECK / 22 业务索引 / 6 视图** |
| 安全 | **4 个 `role_*` 数据库角色**：店长 83 条授权 / 29 个对象、收银 21/14、库管 12/8、制作 9/8；**架构级授权 0 条** |
| 可编程 | **5 触发器 / 4 过程 / 3 函数**（合并 P-2 后为 **6 过程 / 13 条函数过程授权**） |
| 迁移 | 七段：`00` 建库 → `01` 底座 → `02` 登录凭据 → `03` 积分期初 → `04` 时间序 → `07` 券核销 → `11` 精度与整合 |
| 重建 | `99-rebuild.sql` 一键重建，末尾自检打印上表数字，对不上直接报错退出 |

业务规则 A1—A15 全部落在约束/触发器/过程里，逐条对应见
[`project/docs/business-rules.md`](project/docs/business-rules.md)。

### 1.3 应用：已建成

- **三层**：`dao/` 是唯一 `import pyodbc` 的唯一写 SQL 层，`service/` 放业务，`web/` 只管页面；
  `tests/test_layering.py` 三条断言钉死边界。
- **四岗位工作台**：收银（点单/取消/券核销）、制作（取餐看板）、库管（结存/预警/入库）、店长（销售额/趋势/区间汇总）。
- **数据库身份切换**：登录后 `EXECUTE AS USER` 切到对应 `usr_test_*`，岗位能力由 GRANT 决定，前端藏菜单只是提示。
- **库存唯一入口**：`stock_dao.apply_movement()`，同事务改结存 + 写流水，保证 A6（`qty_on_hand = Σ流水`）。
- **五处已改调库内对象**：报表、预警补货量、库存调整、折扣计算、区间汇总（报告 §2.7）。
  收货仍留应用层（语义不同，见 ISSUE-024）。

### 1.4 验证：已建成

| 套件 | 条数 | 位置 |
|---|---|---|
| 函数断言 | 22 | `project/tests/test-function.sql` |
| 过程断言 | 26（P-2 合并后 38） | `project/tests/test-procedure.sql` |
| 触发器断言 | 25 | `project/tests/test-trigger.sql` |
| 窗口查询 | 30 | `project/tests/test-window.sql` |
| 递归查询 | 15 | `project/tests/test-recursive.sql` |
| 全库回归 | 22 | `project/tests/regression.sql` |
| 应用层 pytest | 62（合并后 65） | `project/app/tests/` |
| 变异测试（负控） | 11 条变异，全部被捕获 | `project/tests/mutation-check.ps1` |

另有四类"证明不含水"的手工证据：并发实验与死锁取证（第 13 周）、抽样手算三方对撞、
直连库负控、干净克隆复现。全部原始输出在 `weeks/submissions/v2.0/result/`（**21 份**）。

### 1.5 项目本体：还差什么

| # | 缺口 | 现状 | 归属 | 说明 |
|---|---|---|---|---|
| 1 | **P-2 下单与取消下沉** | 分支 `feat/week13-p2-merge`（`21da8a3`）已推送、本地全绿 | hezhlin5 决定合并 | 合并后 `main` 变成 6 过程 / `test-procedure` 38 条 / `pytest` 65 条 |
| 2 | 收货下沉 | 有意不做 | — | 类「调整结存」但语义不同，硬套会丢采购单状态（ISSUE-024 §2） |
| 3 | 品类树数据 | 表结构支持，真实数据是平的 | — | 演示靠临时表造三级树；补数据要动冻结线，暂不做 |
| 4 | RCSI 未开 | `READ_COMMITTED_SNAPSHOT = OFF` | — | 并发实验的现象依赖这一点，已作为前提记录（报告 §2.9） |
| 5 | 部署与备份 | 只支持本机 `.\SQLEXPRESS` | — | 课程不要求，但 README 里要写明"仅本机演示" |
| 6 | v3.0 范围 | **未知** | 待对齐 | 课程第 14—18 周的材料还没拿到，不凭猜开工 |

---

## 2. 交付物

### 2.1 四阶段总表

| 阶段 | 截止 | 分值 | 状态 | 入口 |
|---|---|---|---|---|
| v0.1 | 第 5 周周二 23:59 | 10 | ✅ 已交 | [`weeks/submissions/v0.1/`](weeks/submissions/v0.1/) |
| v1.0 | 第 10 周周二 23:59 | 20 | ✅ 已交（含 docx 与打包） | [`weeks/submissions/v1.0/`](weeks/submissions/v1.0/) |
| **v2.0** | **第 14 周周二 23:59** | 20 | ✅ **已打包，等队友确认分工** | [`weeks/submissions/v2.0/`](weeks/submissions/v2.0/) |
| v3.0 | 第 18 周周二 23:59 | 20 | ⬜ 未开工 | — |
| 展示 | 课程末 | 30 | ⬜ 未准备（有 v1.0 时的草稿可复用） | `weeks/submissions/v1.0/ deck-brief / presentation-script` |

课程要求的五件套是 **README / 代码 / 阶段报告 / AI 使用记录 / 组内分工表**，四份交付物都按这个骨架组织。

### 2.2 v2.0 里有什么（当前版本）

| 件 | 文件 | 规模 | 状态 |
|---|---|---|---|
| 入口导航 | [`README.md`](weeks/submissions/v2.0/README.md)、[`提交说明.md`](weeks/submissions/v2.0/提交说明.md) | 7 KB / 4 KB | ✅ |
| 阶段报告 | [`report.md`](weeks/submissions/v2.0/report.md) | 42 KB，§0—§5 + 附录 | ✅ 18 处 TODO 全部填实 |
| AI 使用记录 | [`ai-log.md`](weeks/submissions/v2.0/ai-log.md) | 17 KB，14 条 / 8 个纠错案例 / 6 条否决 | ✅ |
| 组内分工 | [`contributions.md`](weeks/submissions/v2.0/contributions.md) | 10 KB | 🟡 **§4 待 hezhlin5 本人确认** |
| 代码 | `project/sql/09-programmability/`、`10-transaction/`、`project/tests/` | — | ✅ |
| 运行结果 | [`result/`](weeks/submissions/v2.0/result/README.md) | 21 份 + 自动索引 | ✅ `capture.ps1` 一键重采 |
| 打包 | `第三阶段作业 胡博锐 何争霖.zip` | 500 KB | ✅（DOCX 已按约定移除，只留 Markdown） |

### 2.3 交付物：还差什么

| # | 缺口 | 影响 | 谁 |
|---|---|---|---|
| 1 | `contributions.md` §4 未经本人确认 | 分工表不能算定稿 | hezhlin5 |
| 2 | P-2 合并后需回填 v2.0 的 README §六 / `programmability.md` / 报告 §2.8、§5.2 的"未合"表述 | 文档与 `main` 不一致 | DiSod（合并后） |
| 3 | v3.0 全部 | 20 分 | 待课程材料 |
| 4 | 展示 30 分 | 30 分 | 待 v3.0 定稿后做（可直接复用 v1.0 的 `deck-brief.md` 与 `presentation-script.md` 框架） |
| 5 | 已知边界 6 条 | 报告里已如实登记，逐条决定"补 / 不补"即可 | 双方 |

---

## 3. 协作规则（已经在用，不是提案）

1. **Issue 看板统一在 `main`**：一 Issue 一文件，`harness/issues/`；开工前先读看板认领，
   修完在自己的分支上跑通 `99-rebuild` 再把 Issue 标 🟢 并合并闭环。
2. **提交前必跑**：`99-rebuild.sql`（结构自检）+ `regression.sql`（22 项）。
   结论以**退出码**为准，不看输出里有没有 PASS 字样。
3. **分支纪律**：文档与测试可直推 `main`；功能改动必须走 `feat/…`，动工前 `git pull --rebase origin main`。
4. **文件编码**（踩过坑，写进约定）：`.sql` / `.ps1` 必须 **UTF-8 带 BOM + CRLF**；`.md` **无 BOM + CRLF**。
   用 `edit` 工具改 `.sql` 会吃掉 BOM，改完要回补。

当前分支：

| 分支 | 提交 | 状态 |
|---|---|---|
| `main` | `39f1868` | 唯一长期分支 |
| `feat/week13-p2-merge` | `21da8a3` | 🟡 **已推送，等 hezhlin5 合并**；合并后 `main` 为 6 过程 |
| `feat/week13-p2-order-procedures` | `96bd7e8` | 内容已被上面分支吸收，可删 |

---

## 4. 待办清单（按优先级，带依赖）

**P0 · 阻塞交付**

1. [hezhlin5] 合并 `feat/week13-p2-merge` → `main`，删除被吸收的 `feat/week13-p2-order-procedures`。
2. [hezhlin5] 确认 `contributions.md` §4，把 🟡 改成已确认。
3. [DiSod] 合并后同步三处文档（v2.0 README §六、`project/docs/programmability.md`、报告 §2.8/§5.2），重跑 `capture.ps1` 刷新证据。
4. [双方] 拿到第 14—18 周课程材料后再定 v3.0 范围，不提前开工。

**P1 · 下一步**

5. [双方] 展示材料：复用 v1.0 的 `deck-brief.md` / `presentation-script.md`，换成 v2.0/v3.0 的内容。
6. [DiSod] 已知边界 6 条逐条给结论（补 / 不补 / 写进报告），避免答辩时被追问。

**P2 · 可选**

7. 断言审计 P2：把回归里的硬编码基线数字换成不变量（当前 22 项已足够，属优化）。
8. 换环境复现：在另一个同学的机器上按 README 从零跑一遍，验证"只靠文档能复现"。

---

## 5. 给 AI 的开工提示（两个人各自的 Agent 都适用）

- 先读 `harness/issues/README.md` 认领自己的待办，再读本文件的 §4。
- 动 `project/sql/` 下任何文件后，必须 `99-rebuild` + `regression` 双绿才能提交；
  `.sql` 改完记得检查 BOM。
- 不要为了让测试变绿去改断言 —— 本项目有变异测试（`mutation-check.ps1`），
  改弱的断言会在下一轮被当作盲区暴露。
- 不确定的口径先提 Issue，不要自己拍板写进文档。

---

## 6. 复算入口（每条结论都能自己跑）

```powershell
# 1) 重建库并自检（18/139/31/49/22/6/4/5/4/3 应全部对上）
cd project\sql
sqlcmd -S '.\SQLEXPRESS' -E -C -b -f 65001 -i .\99-rebuild.sql

# 2) 全库回归 22 项
cd ..\tests
sqlcmd -S '.\SQLEXPRESS' -E -C -b -f 65001 -d milktea_shop -i .\regression.sql

# 3) 一键重采 13 组证据（写 weeks/submissions/v2.0/result/）
cd ..\..\weeks\submissions\v2.0
.\capture.ps1

# 4) 变异测试 11 条（证明断言真的会红）
cd ..\..\..\project\tests
.\mutation-check.ps1

# 5) 应用层
cd ..\app
$env:PYTHONPATH="."
python -X utf8 -m pytest -q
```

> 数字对不上时先看 `result/00-99-rebuild-干净基线-.txt` 的自检输出，
> 它会把每一项的**期望值与实测值**并排打出来。
