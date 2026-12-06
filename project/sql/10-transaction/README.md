# 10-transaction · 递归查询、业务事务与并发控制

本目录存放第 12—13 周的可独立执行脚本（均不纳入 `99-rebuild.sql` 空库重建，重建后按需执行）。设计理由、口径说明与断言复盘见 [`weeks/week12/README.md`](../../../weeks/week12/README.md)。

| [`run-deadlock-capture.py`](run-deadlock-capture.py) | 第 13 周**死锁现场取证**（正常等待锁表 / 双方持锁快照 / 双向等待 / 1205 与 XE 死锁图，自建临时 XE 会话） | `project\app\.venv\Scripts\python.exe project\sql\10-transaction\run-deadlock-capture.py` |

## 文件清单与执行方式

| 文件 | 用途 | 执行方式 |
|---|---|---|
| [`recursive_query.sql`](recursive_query.sql) | 递归 CTE 三段（R1 日期轴补零 / R2 断档识别 / R3 临时表三级品类树汇总） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\recursive_query.sql` |
| [`test-recursive.sql`](test-recursive.sql) | 递归查询 15 条自动化断言（全只读，零漂移） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\test-recursive.sql` |
| [`tx1-order-commit.sql`](tx1-order-commit.sql) | 订单下单事务成功路径（`COMMIT` + 自清理） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\tx1-order-commit.sql` |
| [`tx2-order-rollback.sql`](tx2-order-rollback.sql) | 订单下单超扣撞 547 约束回滚路径（`ROLLBACK`） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\tx2-order-rollback.sql` |
| [`tx3-purchase-commit.sql`](tx3-purchase-commit.sql) | 补货入库五步事务成功路径（重算移动加权成本 + 自清理） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\tx3-purchase-commit.sql` |
| [`tx4-purchase-rollback.sql`](tx4-purchase-rollback.sql) | 补货入库中途异常回滚路径（`THROW 51642` + 零半边账） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\tx4-purchase-rollback.sql` |
| [`run-concurrency-experiments.py`](run-concurrency-experiments.py) | 第 13 周多会话并发实验套件（隔离级别 / `LCK_M_U` 锁等待 / 1205 死锁与升序根治） | `project\app\.venv\Scripts\python.exe project\sql\10-transaction\run-concurrency-experiments.py` |
| [`concurrency-guide.sql`](concurrency-guide.sql) | 第 13 周课堂 SSMS / 多 `sqlcmd` 窗口交互演示分段剧本 | 按会话 A / B / C 分段粘贴执行（勿整本直跑） |
| [`concurrency/`](concurrency/) | 第 13 周**分会话逐步脚本**（初始化/清理 + 实验 1—5 的 A、B 分文件，共 29 个） | 两个查询窗口按 `00-init` → `expN-*` → `99-cleanup` 顺序执行，详见 [`weeks/week13/README.md`](../../../weeks/week13/README.md) |
| [`run-concurrency-extra.py`](run-concurrency-extra.py) | 补充两例的自动化复现（任务②写入等待 13/15、任务⑥超卖 4） | `project\app\.venv\Scripts\python.exe project\sql\10-transaction\run-concurrency-extra.py` |
