# 第 13 周 · 并发控制（锁等待 / 隔离级别 / 死锁）

第三阶段收尾周。目标不是"知道有这么几个隔离级别"，而是**能在自己的业务数据上指出谁锁了谁、
为什么等、死锁怎么来的、改了之后还在不在**。

## 一、六个任务与落点

| # | 课程任务 | 手工脚本（`project/sql/10-transaction/concurrency/`） | 自动化 | 证据 |
|---|---|---|---|---|
| ① | 独立会话与实验基线（`@@SPID`、版本、隔离级别、RCSI、P=10 / Q=8） | `00-init.sql`；独立取证见 `project/tests/env-baseline.sql` | 脚本首段打印 | 控制台输出 / `result/11-第13周-环境基线-env-baseline.txt` |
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

### 死锁现场的取证（补第 3 步）

任务⑤要求「保存 1205 与死锁图，或会话与锁记录」。`concurrency-experiments.txt` 里只有结论行，
所以另写了 `run-deadlock-capture.py` 做**现场取证**，结果在
[`../submissions/v2.0/result/concurrency-deadlock-capture.txt`](../submissions/v2.0/result/concurrency-deadlock-capture.txt)。

- **两段式协议**：先让 A 持 P 不提交、B 请求 P —— 此时只有一条等待边，用来证明「正常等待 ≠ 死锁」；
  再让 A 先锁 P、B 先锁 Q，双方停一拍抓「各持一把锁」的快照，然后同时互相请求形成环。
- **自建临时 Extended Events 会话**：`system_health` 的 ring_buffer 里虽有 4 MB 数据，但
  `xml_deadlock_report` 一条都没有（`event_file` 也只有 204 B），所以脚本自建
  `dsh_deadlock_capture`（`ring_buffer` 目标、`MAX_DISPATCH_LATENCY = 1 SECONDS`），用完 `DROP`。
- 文件里五段：① 正常等待的锁表与等待链（`LCK_M_X`、阻塞者、已等毫秒、等待资源）
  ② 形成环前「双方各持一把锁、等待链为空」的快照 ③ 互相请求后抓到的**双向等待**（A 等 B、B 等 A）
  ④ 牺牲品与解析后的死锁图（进程 = SPID + 执行语句；资源 = 谁持有、谁在等）
  ⑤ 复原核对（订单 1963 / 结存漂移 0 / P=10、Q=8）。
- 排错记录（四个都是真问题）：① 上一次异常退出留下的 Python 会话仍持锁，`restore()` 被它挡住 ——
  脚本现在开头就检测残留会话并中止；② 主线程里多留了一句 B 的 `UPDATE`，把自己卡到 `1222`；
  ③ `OBJECT_NAME(resource_associated_entity_id)` 遇到 7205759404… 这类分配单元 ID 会 **8115 算术溢出**；
  ④ 死锁 XML 里的进程 id 是十六进制（`process1eac…`），正则用 `\d+` 匹配不到。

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
- **死锁图已补上**（第 3 步）—— `run-deadlock-capture.py` 用临时 XE 会话抓到了
  `xml_deadlock_report` 并解析成「进程 = SPID + 语句；资源 = 谁持有、谁在等」，见上面
  「死锁现场的取证」一节。仍未做的只有**图形化渲染**（把 XML 画成图），文字版够对照。
