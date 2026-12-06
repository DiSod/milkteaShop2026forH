# 第 13 周 · 并发控制（锁等待 / 隔离级别 / 死锁）

第三阶段收尾周。目标不是"知道有这么几个隔离级别"，而是**能在自己的业务数据上指出谁锁了谁、
为什么等、死锁怎么来的、改了之后还在不在**。

## 一、六个任务与落点

| # | 课程任务 | 手工脚本（`project/sql/10-transaction/concurrency/`） | 自动化 | 证据 |
|---|---|---|---|---|
| ① | 独立会话与实验基线（`@@SPID`、版本、隔离级别、RCSI、P=10 / Q=8） | `00-init.sql` | 脚本首段打印 | 控制台输出 |
| ② | 同一库存的写入等待：提交 → P=13；回滚 → P=15 | `exp1-a1` → `exp1-b1` → `exp1-a2-commit` / `exp1-a2-rollback` → `exp1-b2-finish` | `run-concurrency-extra.py` Exp1 | `result/concurrency-extra-experiments.txt` |
| ③ | 脏读 vs 已提交读（含 RCSI 与 `READCOMMITTEDLOCK` 说明） | `exp2-a1` → `exp2-b1-read-uncommitted` / `exp2-b2-read-committed` → `exp2-a2-rollback` | `run-concurrency-experiments.py` Exp1A | `result/concurrency-experiments.txt` |
| ④ | 不可重复读 vs 可重复读 | `exp3-a1-read1-rc` → `exp3-b1-restock-commit` → `exp3-a2-read2-rc`；`exp3-a1-read1-rr` → `exp3-b1-restock-wait` → `exp3-a2-read2-rr` | Exp1B | 同上 |
| ⑤ | AB-BA 死锁（1205）+ 升序加锁改进 | `exp4-a1-lock-p` → `exp4-b1-lock-q` → `exp4-a2-want-q` → `exp4-b2-want-p`；改进：`exp4-fix-a` / `exp4-fix-b` / `exp4-fix-a2` | Exp3A / Exp3B | 同上 |
| ⑥ | 业务回归：P=10 两会话各买 6 → 一成一败、最终 4、失败单未完成 | `exp5-a-buy6` → `exp5-a-commit` → `exp5-b-buy6` → `exp5-b-verify` | `run-concurrency-extra.py` Exp5 | `result/concurrency-extra-experiments.txt` |

辅助：`exp4-lock-report.sql`（另开会话执行，查 `sys.dm_tran_locks` 的资源类型/模式/授予-等待状态、
`sys.dm_exec_requests` 的阻塞链、各会话隔离级别）——任务⑤要求「死锁图**或**会话/锁记录」，用它采记录。

## 二、怎么执行

1. **两个查询窗口**（SSMS 或 Azure Data Studio），A 与 B 各一个，都连 `milktea_shop`；
2. 任一窗口执行 `00-init.sql`：打印版本 / 隔离级别 / RCSI，把 P（`I019`）设 10、Q（`I024`）设 8，
   并造 1 张测试订单 `CONC-TEST-ORDER` 与 1 张测试补货单 `CONC-TEST-PO`；
3. 按第一节表格的顺序**在同一个窗口里逐步执行**（A1 → 停 → 切 B 跑 B1 → 回 A 跑 A2）；
   每个文件头部都写明「前置 / 隔离 / 步骤 / 预期 / 恢复」；
4. 卡住是**预期**的：那正是行锁在起作用。想看锁明细时另开第三个窗口跑 `exp4-lock-report.sql`；
5. 每组实验之间用 `99-cleanup.sql` 复位（幂等，可反复跑），最后再跑一次确保库回到基线；
6. 要一次性拿机器证据（不手工点），跑两个 python 套件：
   `run-concurrency-experiments.py`（隔离/锁等待/死锁）与 `run-concurrency-extra.py`（任务②与⑥）。

## 三、实测结果（本机 SQL Server 2022 Express 16.0.1000.6 / RCSI=0）

| 实验 | 结果 |
|---|---|
| 写入等待 · 提交路径 | A 扣后 P=8，B 阻塞 607ms，最终 **P=13** |
| 写入等待 · 回滚路径 | A 回滚，B 阻塞 602ms 后写入，最终 **P=15** |
| 脏读 | `READ UNCOMMITTED` 读到 **5306.900**（A 未提交值），`READ COMMITTED` 阻塞 251ms 读到 **4418.900** |
| 不可重复读 | `READ COMMITTED` 下 4418.900 → **4428.900**；`REPEATABLE READ` 下 B 写被阻塞 351ms、A 二读仍 **4418.900** |
| 幻读 | `REPEATABLE READ` 0 → 1；`SERIALIZABLE` 插入被范围锁阻塞 352ms |
| 死锁 | AB-BA 稳定复现 **1205**（一方被牺牲）；按 `ingredient_id` 升序后 10 次并发 **0 死锁** |
| 超卖 | P=10、两会话各买 6 → **1 成功 / 1 被拒**，最终 **P=4**，结存漂移 0 |

所有实验前后都核对：订单数、结存漂移、积分漂移；脚本在 `finally` 里清理，**跑完库回到基线**。

## 四、为什么同时有「手工脚本」和「自动化脚本」

- **手工脚本**对课程「两个会话、按 A1/B1/A2 步骤、标出暂停与提交位置」的要求 —— 证据是**可回放的步骤**，
  每一步都能截图，答辩时能现场演示「卡住」这件事本身；
- **自动化脚本**保证**可重复**：同样的时序跑十次结果一致，适合放进 CI 式的门禁，也避免人工点错步骤。

两者不重复劳动：手工脚本是"给人看的证据"，自动化脚本是"给机器判的断言"（与 v1.0 定下的
「快照给人看、`regression.sql` 给机器判」是同一个分工）。

## 五、没做的

- **没有在共享库上改 `READ_COMMITTED_SNAPSHOT`** —— 课程明确说不要为实验擅自改共享库选项，
  所以脏读对照是在 RCSI=0 的现状下做的，RCSI=ON 的差异只在脚本注释里说明（用 `READCOMMITTEDLOCK`
  可强制回到"等待"语义）。
- **没有真死锁图**（图形化 XML 报告）—— 任务⑤允许「死锁图**或**会话/锁记录」，我们用
  `exp4-lock-report.sql` 的锁表 + 阻塞链 + 1205 原文，并在文件末尾给出文字版持有-等待关系。
