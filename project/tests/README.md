# tests · 测试用例与运行记录

课程明确要求："课程不仅要求程序和 SQL 能够运行，还要求同学们能够解释自己的设计思路，并**通过运行结果、测试记录和实验报告验证其正确性**。"

本目录是这些"验证证据"的落点。

## 放什么

| 类型 | 说明 | 对应课程要求 |
|---|---|---|
| 约束验证 | 非法数据被拒绝的运行截图/输出 | 第 4 周：非法数据被拒绝 |
| 权限验证 | 越权操作失败的运行证据 | 第 4 周：越权操作失败 |
| 查询验证 | 多表查询与视图的结果正确性 | 第 4 周：查询结果正确 |
| 规范化与迁移验证 | 模式拆分、约束拦截与语义保持 | 第 6 周：无损分解与语义保持 |
| 事务验证 | 正常提交与失败回滚 | 第 3 阶段：事务边界清楚 |
| 并发验证 | 锁等待、隔离现象、死锁分析 | 第 3 阶段：有证据 |

## 两个门槛

本项目有**两套**验证手段，用途不同，不能互相替代：

| | 快照（baseline） | 回归测试（regression） |
|---|---|---|
| 目的 | 存下"迁移前是什么样"，供人工比对 | 断言"必须成立的条件"，让机器判定 |
| 失败方式 | 不会失败，只会 diff 出不同 | 必须返回非零退出码（Non-zero Exit Code） |
| 数字来源 | 直接从库里查出来 | 硬编码期望值，由快照基线固化而来 |
| 落点 | `baseline/` | [`regression.sql`](regression.sql) 与专项测试 `NN-*.sql` |

串起来用：**先跑快照建基线，再把关键数字固化成回归测试的期望值**。

## 核心脚本清单

| 文件 | 类型 | 用途 | 退出码机制 |
|---|---|---|---|
| [`regression.sql`](regression.sql) | 全库自动化回归入口 | 覆盖 18 表结构、券模板、销售额 D 口径、明细不变量、积分台账对账、登录凭据质量、可编程对象、触发器体系、跨对象口径一致性等 22 项硬断言 | 失败触发 `THROW 51000`，`sqlcmd -b` 退出码 1 |
| [`01-migration-verification.sql`](01-migration-verification.sql) | 迁移专项正反例 | 针对核销有效区间 `ck_coupon_used_time_range` 与外键 `fk_coupon_template` 5 项测试 | 失败触发 `THROW 51000`，`sqlcmd -b` 退出码 1 |
| [`01-migration-verification.md`](01-migration-verification.md) | 测试报告与记录 | 迁移测试输入输出、执行日志与全链路证据 | 文档归档 |
| [`baseline/`](baseline/README.md) | 迁移基线对比 | 迁移前后明细（S1）、销售（S2）、库存（S3）无损比对 | 人工与快照比对（0 差异） |
| [`mutation-check.ps1`](mutation-check.ps1) | 变异测试（负控） | 故意破坏 10 处（结构/行数/台账/权限/触发器/事务），验证套件真的会红 | 有盲区时 `exit 2`；每条变异后 `99-rebuild` 复原 |
| [`02-manual-recalc.sql`](02-manual-recalc.sql) | 抽样手算复核 | 不用视图/不用应用 SQL，从明细正向构造金额，与库内与视图三方对撞 | 任一差额 ≠ 0 → `THROW 52001` |
| [`02-manual-recalc.md`](02-manual-recalc.md) | 抽样手算记录 | 5 单分层抽样、逐行手算、逐日与区间三方对照，附本次发现的三处过期文档 | 文档归档 |
| [`audit-assertions.py`](audit-assertions.py) | 断言审计（机器扫描） | 抽取 421 个断言点按形状分类，标出恒真嫌疑 | 只产出报告，不阻断；结论交人工 |
| [`assertion-audit.md`](assertion-audit.md) | 断言审计报告 | 机器汇总表 + 14 条标记的人工逐条判定（全部误报） | 文档归档 |
| [`env-baseline.sql`](env-baseline.sql) | 第 13 周环境基线取证 | 实例/版本、排序规则、`RCSI` 与快照隔离、兼容级别、本会话隔离级别、对象计数 | 只读；由 `capture.ps1` 第 11 步调用 |
| [`object-calls.sql`](object-calls.sql) | 第 13 周对象调用取证 | 3 函数 + 4 过程的正常与异常入参、触发器单行/多行/豁免三场景，全部包事务回滚 | 异常错误码逐条打印；由 `capture.ps1` 第 12 步调用 |

## 约定

- **断言只锁「种子数据」，不锁「业务增长」**：`regression.sql` 里凡是硬编码的绝对数字（如 TC-10 的 1,926 单 / 23,762.00 元）都限定在 `business_date < '2026-10-01'` 的 v0.1 种子区间内统计。应用上线后顾客会真的下单，若把断言写死在「全库」，正常点一杯就会让回归变红（2026-11-08 实测：两张演示单把数字抬到 1,928 单 / 23,770.00 元）。运行期新增的数据只打印、不参与断言。
- 每个测试一个 `.md`：**目的 → 输入 → 期望 → 实际输出 → 结论**
- 运行证据（输出文本、截图）与被测脚本放在同一目录
- 测试文件命名：`NN-<被测对象>-<场景>.md`，如 `01-migration-verification.md`
- **测试脚本失败必须返回非零退出码**（`THROW` 或 `RAISERROR(...,16,1)` 配合 `sqlcmd -b`），任何断言失败必须立即阻断流水线，绝不允许静默掩盖。

## 变异测试（负控）：让测试先证明自己会红

「全绿」只证明当前没坏，不证明**坏了会被发现**。`mutation-check.ps1` 逐条故意破坏 10 处，
跑对应套件，期望它变红，然后复原 —— 只有「破坏 → 必然红」才说明断言真的绑住了行为。

```powershell
# 全跑（约 3 分钟，每条变异后都用 99-rebuild 恢复基线）
powershell -NoProfile -ExecutionPolicy Bypass -File project\tests\mutation-check.ps1

# 只跑某几条
powershell -NoProfile -ExecutionPolicy Bypass -File project\tests\mutation-check.ps1 -Only M04,M07
```

| 编号 | 破坏方式 | 目标 | 期望被哪条断言抓住 |
| --- | --- | --- | --- |
| M01 | 多建一张业务表 | `regression.sql` | TC-01 表数 18 → 19 |
| M02 | 券模板多一行 | `regression.sql` | TC-02 模板数 2 → 3 |
| M03 | 种子区间多一张券 | `regression.sql` | TC-03 券实例 24 → 25 |
| M04 | 绕过入口给结存凭空 +5 | `regression.sql` | TC-17 `qty_on_hand ≠ Σ流水` |
| M05 | 把结存改成负数 | `regression.sql` | TC-12 负库存 > 0 |
| M06 | 给制作员授会员表读权限 | `regression.sql` | TC-15 授权条数 / 越权被拒 |
| M07 | 删掉状态机触发器 | `regression.sql` | TC-21 触发器 5 → 4 |
| M08 | 停用不可变触发器后改流水 | `regression.sql` | TC-21 `ledger_blocked=0` |
| M09 | 库存统一入口加减写反 | `pytest` | 移动后结存方向错 |
| M10 | 订单提交路径 `COMMIT` 改 `ROLLBACK` | `order_transaction.sql` | 脚本自检失败 |
| M11 | `fn_sales_summary` 杯数 `+1`（函数口径漂移） | `regression.sql` | TC-22 基表 / 视图 / 函数 / 过程四处口径不一致 |

**最近一次结果**：注入 11 处 / 被捕获 11 处 / 盲区 0 处（用时 204.4s，2026-12-08）。
原始输出：[`weeks/submissions/v2.0/result/mutation-check.txt`](../../weeks/submissions/v2.0/result/mutation-check.txt)

**它确实抓到过东西**：第一次跑时 M02 未被捕获 —— TC-02 当时只校验「两个标准模板存在」，
多插第三个模板不会失败。据此把 TC-02 补成「标准模板 2 个 **且全表恰好 2 行**」，复测才被抓住。
这条链路（破坏 → 没红 → 说明断言是空的 → 补强 → 复测变红）就是变异测试的价值所在。

> 判定口径：捕获 = 套件退出码非 0，或输出里出现 `失败数: N>0` / `❌` / `[FAIL]`。
> 未被捕获会以 `exit 2` 结束，提醒补断言，而不是当成「通过」。

## 断言审计：把「断言本身能不能失败」扫一遍

变异测试证明的是「**抽样**的破坏会被抓」，断言审计回答的是「**整体**里有没有
一开始就写空的断言」。脚本 [`audit-assertions.py`](audit-assertions.py) 把六个 SQL 套件
与 10 个 pytest 文件的断言点全抽出来，按形状分类（对撞式 / 区间存在式 / 成员真值式），
并标出恒真嫌疑（`1=1`、`@x=@x`、`COUNT(*)=COUNT(*)`、`>= 0`、只断言非空）。

```powershell
python project\tests\audit-assertions.py
# → 写出 project/tests/assertion-audit.md（机器部分 + 保留人工复核段）
```

| 套件 | 断言点 | 恒真嫌疑 |
| --- | ---: | ---: |
| `regression.sql` | 33 | 2（均误报） |
| `test-function.sql` | 23 | 1（可接受） |
| `test-procedure.sql` | 29 | 0 |
| `test-trigger.sql` | 49 | 0 |
| `test-window.sql` | 29 | 2（1 有效 / 1 误报） |
| `test-recursive.sql` | 22 | 1（误报） |
| pytest 9 个文件 | 236 | 8（均误报） |
| **合计** | **421** | **14，人工判定后 0 条恒真** |

**审计结论**：没有一条恒真断言；机器标记的 14 条全是误报（逐条理由见
[`assertion-audit.md`](assertion-audit.md) 的人工复核段）。误报率 100% 说明这类扫描器
只能当过滤器，不能当结论——真正的证据仍然是变异测试。

**审计顺手修掉 3 处真问题**（都在验证器自己身上）：

1. `test_layering.py` 的 SQL 探测器正则末尾多了个 `\b`，导致 `SELECT *`（关键字后接
   非单词字符）**永远匹配不上**，探测器一半失效；
2. 新增 `test_detectors_actually_detect`：喂样本给三个探测器，必须都命中——没有这条，
   扫描器写坏也会全绿（第 1 条就是这么潜伏下来的）；
3. 新增动态导入扫描：`__import__('pyodbc')` / `importlib.import_module(...)` 原本能绕过检查。

## 直连库用例：不 mock、不打 `test_client`

[`project/app/tests/test_db_live.py`](../app/tests/test_db_live.py) 三条用例开真连接、
跑真 SQL，且**全程不提交**（退出即回滚，跑完整库仍与基线一致）：

| 用例 | 断言方式 | 为什么不能 mock |
| --- | --- | --- |
| 区间汇总 | 过程结果 vs 测试内**另写一套**聚合，双向对撞 | mock 掉 DAO 只能证明"调用形状对" |
| 库存统一入口 | `apply_movement` 后结存 +2.5、Σ流水 +2.5、A6 恒等；回滚后复原 | 只有真库能验"改结存与写流水同时发生" |
| 订单完成事务 | `usp_complete_order` 主路径 → COMPLETED + `finish_time`；PENDING 单被 51543 拒 | 触发器与过程都在库里，mock 不到 |

三条用例自己也被负控过：把期望值改坏后三条全部变红（见
[`db-live-negative-control.txt`](../../weeks/submissions/v2.0/result/db-live-negative-control.txt)）。

## 干净克隆复现：证明结果不依赖本机的临时文件

以上所有结论都可能在一种情况下失真：它们是在**我的机器**上跑出来的，而我的机器上有
未入库的 `.env`、临时脚本、手工改过的库。所以最后一道验证是「换一个空目录，只用
仓库里提交的东西，从零再跑一遍」：

```powershell
git clone --depth 1 git@github.com:DiSod/milkteaShop2026forH.git $tmp
cd $tmp\project\sql;    sqlcmd -S '.\SQLEXPRESS' -E -C -b -f 65001 -i 99-rebuild.sql
cd $tmp\project\tests;  sqlcmd -S '.\SQLEXPRESS' -E -C -d milktea_shop -b -f 65001 -i regression.sql
cd $tmp\project\app;    python -X utf8 -m pytest -q
```

**最近一次结果**（2026-12-08）：`rebuild=0 / regression=0（22/22）/ pytest=0（62 passed）`，
克隆目录里没有 `project/app/.env`（该文件被 `.gitignore` 排除，应用必须能在无 `.env` 时
用默认配置启动）。原始输出：
[`clean-clone-repro.txt`](../../weeks/submissions/v2.0/result/clean-clone-repro.txt)。

> 这一条抓的是「在我这儿能跑」这类问题。它证明的是**仓库自足**，不证明代码正确——
> 正确性由上面的回归、变异测试与直连库用例负责，两者不能互相替代。

