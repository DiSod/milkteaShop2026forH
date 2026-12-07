# 第 12 周上游原稿（归档）

本目录保存 hezhlin5 在分支 `feat/week12-advanced-query-and-transaction` 上的两份原始脚本，
**只作来源留证，不参与构建、不纳入 `99-rebuild.sql`、不要直接执行**。

| 文件 | 来源 | 行数 |
|---|---|---|
| `advanced-query.sql` | `origin/feat/week12-advanced-query-and-transaction:project/sql/06-query/advanced-query.sql` | 338 |
| `tx-order-and-replenish.sql` | 同一分支 `project/sql/10-transaction/tx-order-and-replenish.sql` | 384 |
| `10-transaction-README.md` | 同一分支 `project/sql/10-transaction/README.md` | 25 |

- 分支 head：`cb18704`（`3dcf90f` 高级查询 + `cb18704` 事务与并发套件）
- 归档时间：2026-12-07
- 处理方式：按 `harness/issues/022` 的**方案 B（去重吸纳）**，其逻辑已由主干改写吸收 ——

| 原稿内容 | 主干落点 |
|---|---|
| AQ1 每日汇总 / AQ4 日期轴 | `project/sql/10-transaction/recursive_query.sql` 的 R1（补零）、R2（断档） |
| AQ2 会员分层 / AQ3 成本 ABC | `project/sql/09-programmability/window_query.sql` 查询 5、查询 6 |
| AQ5 多级品类树 | 同文件 R3（临时表三级树，真表零写入） |
| TX-1A / TX-1B 订单事务 | `tx1-order-commit.sql` / `tx2-order-rollback.sql` |
| TX-2A / TX-2B 补货事务 | `tx3-purchase-commit.sql` / `tx4-purchase-rollback.sql` |
| 并发实验套件 | 原样复制进 `project/sql/10-transaction/{concurrency-guide.sql,run-concurrency-experiments.py}` |

原始文件与主干版本的差异只在**组织方式**（AQ5 改成临时表以避免 `ROLLBACK` 不退 `IDENTITY` 号段、
事务拆成四段便于分别验证提交与回滚），业务口径没有变化。`harness/issues/023` 有逐条对照。

归档后该远端分支已删除；如需恢复，用上述 SHA 重新 push 即可（对象仍在本地仓库中）。
