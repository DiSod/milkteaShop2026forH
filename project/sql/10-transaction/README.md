# 10-transaction · 递归查询、业务事务与并发控制

本目录存放第 12—13 周的可独立执行脚本（均不纳入 `99-rebuild.sql` 空库重建，重建后按需执行）。第 17 周起，补货事务改为**预测驱动**：`restock_transaction.sql` 的入口是 `dbo.usp_replenish_from_prediction`，需先跑过 `weeks/week16/train_predict.py`。设计理由、口径说明与断言复盘见 [`weeks/week12/README.md`](../../../weeks/week12/README.md)。

## 文件清单与执行方式

| 文件 | 用途 | 执行方式 |
|---|---|---|
| [`recursive_query.sql`](recursive_query.sql) | 递归 CTE 三段（R1 日期轴补零 / R2 断档识别 / R3 临时表三级品类树汇总） | `sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\recursive_query.sql` |
| [`test-recursive.sql`](test-recursive.sql) | 递归查询 15 条自动化断言（全只读，零漂移） | 同上，换文件名 |
| [`order_transaction.sql`](order_transaction.sql) | 订单事务三部分：① 下单提交（建单 + 扣料 + 积分）② 超扣撞 547 回滚 ③ **订单完成事务**（`usp_complete_order` + 触发器兜底） | 同上，换文件名 |
| [`restock_transaction.sql`](restock_transaction.sql) | 预测驱动补货事务两部分：① 最新预测建议整批入库（`usp_replenish_from_prediction`，生成采购单 + 反馈）② 缺供应商历史 `51568` 整单回滚（零半边账 + FAILED 反馈） | 同上，换文件名（需先跑 `weeks/week16/train_predict.py`） |
| [`recon-integration.sql`](recon-integration.sql) | 第 10 周任务⑥ 的**整合对账**：Top10 / 补货 / 日报 / 折扣四组，应用层旧算法 vs 库内对象的只读比对 | 同上，换文件名 |
| [`concurrency-guide.sql`](concurrency-guide.sql) | 第 13 周课堂 SSMS / 多 `sqlcmd` 窗口交互演示分段剧本 | 按会话 A / B / C 分段粘贴执行（勿整本直跑） |
| [`concurrency/`](concurrency/) | 第 13 周**分会话逐步脚本**（初始化/清理 + 实验 1—5 的 A、B 分文件，共 29 个） | 两个查询窗口按 `00-init` → `expN-*` → `99-cleanup` 顺序执行，详见 [`weeks/week13/README.md`](../../../weeks/week13/README.md) |
| [`run-concurrency-experiments.py`](run-concurrency-experiments.py) | 第 13 周多会话并发实验套件（隔离级别 / `LCK_M_U` 锁等待 / 1205 死锁与升序根治） | `python project\sql\10-transaction\run-concurrency-experiments.py` |
| [`run-concurrency-extra.py`](run-concurrency-extra.py) | 补充两例的自动化复现（任务②写入等待 13/15、任务⑥超卖 4） | `python project\sql\10-transaction\run-concurrency-extra.py` |
| [`run-deadlock-capture.py`](run-deadlock-capture.py) | 第 13 周**死锁现场取证**（正常等待锁表 / 双方持锁快照 / 双向等待 / 1205 与 XE 死锁图，自建临时 XE 会话） | `python project\sql\10-transaction\run-deadlock-capture.py` |

> 文件名对齐课程作业要求（第 12 周「作业」一栏点名 `order_transaction.sql` / `restock_transaction.sql`）。原先按场景拆开的 `tx1`—`tx4` 已合入这两个文件，各段保留独立的小节标题与自清理逻辑，单独一段失败不影响其余段落。

## 事务入口与测试数据

> 第 12 周任务① 要求先梳理「事务入口」与「测试数据」——订单 / 明细 / 库存 / 补货 / 审计表之间的关系，以及实验用的商品 P、Q 与初始值。这一节就是那份梳理，脚本里的自检数字都以本节的表为准。

### 1. 五个事务入口，边界各不相同

| 入口 | 位置 | 事务边界 | 写入的表 |
|---|---|---|---|
| 下单 | `project/app/service/ordering.py` → `order_dao` + `stock_dao.apply_movement()` | **应用层** `BEGIN TRAN` / `COMMIT`（DAO 不自行提交） | `tbl_order_header`、`tbl_order_detail`、`tbl_order_detail_topping`、`tbl_ingredient`、`tbl_stock_ledger`、`tbl_member`、`tbl_points_ledger` |
| 订单完成 | `dbo.usp_complete_order`（`09-programmability/procedure.sql`） | **过程内** `BEGIN TRAN` + `WHERE order_status='READY'` 乐观并发 | `tbl_order_header`（状态 + `finish_time`）；不碰库存 |
| 取消订单 | `dao/order_dao.py::mark_cancelled`（migration-06） | **应用层** | `tbl_order_header`、`tbl_stock_ledger`（`CANCEL_BACK` 回冲）、`tbl_points_ledger`（`REVOKE`） |
| 库存调整 | `dbo.usp_stock_adjust` | **过程内**；写结存与流水，受 `trg_ingredient_qty_audit` 监管 | `tbl_ingredient`、`tbl_stock_ledger` |
| 补货收货 | 应用层 `service/stock.py`（**未下沉**，见 ISSUE-024 §2） | **应用层**五步 | `tbl_purchase_order`、`tbl_purchase_order_detail`、`tbl_ingredient`、`tbl_stock_ledger` |
| 预测补货 | `dbo.usp_replenish_from_prediction`（第 17 周，`13-prediction/03-replenish.sql`） | **过程内** `BEGIN TRAN`；读取最新有效预测，按建议量建单入库并写反馈 | `tbl_purchase_order`、`tbl_purchase_order_detail`、`tbl_ingredient`、`tbl_stock_ledger`、`replenish_feedback` |

两个反直觉之处，写在这里免得被问：

1. **下单就扣料，完成时不再动库存**。这是课程允许的两条简化路径之一（另一条是"完成时扣"）。代价是"完成前校验"不能校验"库存是否还够"——那时原料可能已被后续订单消耗，再判会把合法订单误拒（ISSUE-027 决策 2）。
2. **收货留在应用层**。它的语义不是"调整结存"：要改采购明细、重算移动加权成本、把单据置 `ACCEPTED`，塞进 `usp_stock_adjust` 会变成第二种语义的函数（ISSUE-024 §2）。

### 2. 实验用商品 P、Q

| 代号 | 原料 | 脚本里的初始结存 | 为什么是它们 |
|---|---|---|---|
| P | `I019` 布丁粉 | 10 | 并发实验里会话 A 扣、会话 B 补，两个会话必须落在**同一行**上才等得到锁 |
| Q | `I024` 啵啵脆 | 8 | 死锁实验里让 A 先锁 P 再要 Q、B 先锁 Q 再要 P，构成交叉等待 |

初始值不是直接 `UPDATE` 出来的：`concurrency/00-init.sql` 用 `PURCHASE_IN` / `LOSS` 两张流水把结存顶到 10 / 8，**保证 `qty_on_hand = Σ流水`（A6）在任何时刻都成立**——否则后面一开审计触发器就会自己补一行"未登记结存变更"，实验结论就被污染了。

### 3. 各脚本动了哪些表

| 脚本 | 表 | 造数 / 清理 |
|---|---|---|
| `order_transaction.sql` | header、detail、detail_topping、ingredient、stock_ledger、member、points_ledger、recipe、spec_option | 造 `TX*` 单号订单；跑完删单、删流水、按 Σ流水重算结存 |
| `restock_transaction.sql` | purchase_order、purchase_order_detail、ingredient、stock_ledger、supplier、prediction_replenish、replenish_feedback | 用最新预测补货建议造单入库；跑完删反馈/流水/明细/单，按保存的原值还原结存与成本 |
| `recursive_query.sql` / `test-recursive.sql` | order_header、order_detail、product、product_category | **只读**（三级树造在 `#tmp_category` 临时表里，不动真表） |
| `recon-integration.sql` | order_header、order_detail、product、ingredient、coupon、coupon_template | **只读** |
| `concurrency/*` | ingredient、stock_ledger | `00-init` 建数、`99-cleanup` 复原 |

> 所有写库脚本都遵循同一条收尾规矩：**先删流水、再按 Σ流水 重算结存**。反过来（先补结存、再删流水）会被审计触发器判成"未登记变更"，留下假流水。
