# ISSUE-029: 第 17 周「预测驱动的补货闭环」交付与分支合并请求（`feat/week17-prediction-replenish`）

| 元数据 | 内容 |
|---|---|
| **状态** | 🟡 待复核合并（分支已推送 `origin/feat/week17-prediction-replenish`） |
| **类型** | 分支协同 / 第 17 周交付 / 预测补货 |
| **提报人/Agent** | DiSod |
| **指派处理** | 核心工程 (hezhlin5) 复核后合入 `main` |
| **提报日期** | 2026-12-30 |
| **源分支** | `origin/feat/week17-prediction-replenish`（基于 `main` `a8e7916`；4 个提交：`1274917`、`2f29fe1`、`3bc4537`、`5c08985`） |
| **关联文件** | [`weeks/week17/README.md`](../../weeks/week17/README.md)、[`project/sql/13-prediction/`](../../project/sql/13-prediction/)、[`project/sql/10-transaction/restock_transaction.sql`](../../project/sql/10-transaction/restock_transaction.sql) |

---

## 1. 这个分支做了什么

把第 16 周的预测结果接到补货流程上：**不再手工编补货量**，按最新一次有效预测自动生成采购单并入库，
执行前能预演、执行后能回滚、能看缺货风险。共 4 个提交、25 个文件（+3050 / −412）。

### 1.1 预测驱动补货闭环（`1274917`）

- `project/sql/13-prediction/03-replenish.sql`：补货过程 `usp_replenish_from_prediction`
  （同一事务内建采购单 + 明细 + 入库流水 + 反馈行）、`fn_latest_valid_prediction`（取最新有效运行）、
  补货反馈表 `replenish_feedback`；错误码 `51561`—`51570`。
  - 供应商取该原料最近一张非取消采购单的供应商；无供应商历史 → 整单回滚并写 FAILED 反馈（需求 3 曾裁定「整单回滚 + 留痕」）；
  - 同一 `run_id` 已补过货 → `51566`，不重复建单；
  - 全部对象仅授 `role_manager`（授权计数 92 / 38）。
- `project/sql/13-prediction/04-test-replenish.sql`：**27 条断言**（正例、五类异常、权限、重复补货、回滚留痕、库复原）。
- `project/sql/10-transaction/restock_transaction.sql`：补货事务改为预测驱动
  —— 第一部分 `【TXP-COMMIT】` 提交路径（5 种原料 / 1 张采购单 / 5 行明细 / 5 条流水，结存合计 +13750），
  第二部分 `【TXP-ROLLBACK】` 用无供应商历史的四季春茶触发 `51568`，验证整单回滚、零半边账、5 条 FAILED 反馈。
- 应用：`dao/prediction_dao.py` 新增只读查询与过程调用；`service/prediction.py`；
  店长台 `manager.html` 加「预测补货（按最新有效预测）」区块与 `POST /manager/replenish/from-prediction` 入口；
  工作台查询改为复用 `service/admin.py` 的同一条只读会话（不再多开连接）。
- 新增 `weeks/week17/README.md` 记录本周交付。

### 1.2 安全库存改为服务水平驱动（`2f29fe1`）

- 旧口径：安全库存 = 近 7 天日均耗用。新口径：**测试期 90 天「实际 − 预测」正缺口的 95% 分位**（α 可调）。
- `weeks/week16/train_predict.py` 重算安全库存与补货建议；`01-verify-prediction.sql` 断言 13 同步新口径；
  新增 `project/sql/13-prediction/05-service-level.sql`（5 条断言：α 越高安全库存与覆盖率越高、默认 95% 达标）；
  `weeks/week16/service-level.txt` 给出 α 权衡表与新旧对照。
- 实测：95% 服务水平安全库存金额 **535.51**、实测覆盖率 **96.0%**（旧方案 1482.69 / 99.9%）。

### 1.3 补货数量改目标库存法（`3bc4537`）

- 不再用 `预测 + 安全 − 当前`，改为
  **目标库存 =（提前期 + 1）× 预测耗用 + 安全库存**，扣掉当前结存与在途，按起订量向上取整。
- `00-prediction-schema.sql` 补 `lead_time_days` / `on_order_stock` / `moq` 等列；
  `03-replenish.sql`、`01-verify-prediction.sql`（断言 14）、`04-test-replenish.sql` 同步。

### 1.4 补货预演与缺货风险看板（`5c08985`）

- `project/sql/13-prediction/06-preview-risk.sql`：两个只读内联 TVF
  - `fn_replenish_preview(@run_id)`：供应商、单价、金额、补货前后结存、`can_execute` / `blocker`；
  - `fn_stockout_risk(@run_id)`：当前结存、在途、日均耗用、提前期、可用天数、断货日、风险等级
    （可用天数 < 提前期 = 红，< 提前期 + 3 = 黄，其余绿，无预测耗用 = 灰）。
  - 仅授店长 `SELECT` 两条 → `regression.sql` TC-15 店长授权计数 **92 / 38 → 94 / 40**。
- `07-test-preview-risk.sql`：**9 条断言** —— 只读性（查询前后零写入）、预演逐列与基表复算、
  供应商取法与过程一致 + 阻塞行标出、**事务内「预演 = 实做」后回滚零残留**（drift=0 / audit=0）、
  看板覆盖全部 60 行且可用天数 / 断货日 / 风险等级可由基表复算、店长可读 / 收银不可读。
- 店长台 `manager.html`：候选表下加「补货预演（只读，不写库）」表，预测区后加「缺货风险看板」卡
  （含高校 1 / 中 14 / 低 32 / 无 13 的风险数量小结）；`prediction_dao.py` / `service/prediction.py` 同步复用同一条只读会话。
- `99-rebuild.sql` 与 `train_predict.py` 的幂等建表都接入 `06-preview-risk.sql`。

---

## 2. 本机验证与实测数据

全部在 `99-rebuild.sql` 干净重建后重跑：

| 检查项 | 实测结果 |
|---|---|
| `project/sql/99-rebuild.sql` | exit=0：**23 表 / 202 字段 / 41 外键 / 58 CHECK / 22 索引 / 7 视图 / 4 安全角色**；新库预测表为空，需再跑 `train_predict.py` |
| `weeks/week16/train_predict.py` | exit=0：`run_id=1`（重建后），TEST 2,610 行 / FORECAST 29 行 / 模型 29 / 补货 60 行；MAE=3.934、RMSE=5.298、**WAPE=0.2755**（基线 0.4014）；次日 2026-10-01 预测 461 杯、需补货 5 种 |
| `01-verify-prediction.sql` | **15 / 15 PASS**（含服务水平安全库存、目标库存法、数据版本） |
| `02-prediction-interval.sql` | **6 / 6 PASS** |
| `04-test-replenish.sql` | **27 / 27 PASS** |
| `05-service-level.sql` | **5 / 5 PASS** |
| `07-test-preview-risk.sql` | **9 / 9 PASS**（预演 5 行、阻塞 3 行；看板 60 行：RED 1 / YELLOW 14 / GREEN 32 / NONE 13） |
| `restock_transaction.sql` | 提交路径与回滚路径 PASS（提交 5 种 / 结存 +13750；回滚捕获 51568 并留 5 条 FAILED 反馈；清理后库复原） |
| `project/tests/regression.sql` | **22 / 22 PASS**（TC-15 授权 94/40、25/18、12/8、11/10） |
| `pytest -q`（`project/app`） | **327 passed, 1 skipped** |

---

## 3. 请 hezhlin5 复核指引

```powershell
git fetch --all --prune
git switch feat/week17-prediction-replenish

# 1) 干净重建（在 project/sql 下执行，内部用相对路径）
cd project/sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i 99-rebuild.sql
cd ../..

# 2) 重建后重新生成预测（预测表会被清空）
python -X utf8 weeks/week16/train_predict.py

# 3) 逐个跑 SQL 套件
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\13-prediction\01-verify-prediction.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\13-prediction\02-prediction-interval.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\13-prediction\04-test-replenish.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\13-prediction\05-service-level.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\13-prediction\07-test-preview-risk.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\tests\regression.sql

# 4) 应用测试
cd project/app
python -X utf8 -m pytest -q
```

复核关注点：
- [ ] 工作台入口：店长登录 → `/manager` 可见「预测补货」「补货预演（只读，不写库）」「缺货风险看板」三块；收银/库管访问 `/manager` 仍 403
- [ ] 补货过程失败语义：整单回滚 + 事务外写 FAILED 反馈（`04` 已覆盖）
- [ ] `99-rebuild.sql` / `train_predict.py` 幂等建表已接入 `06-preview-risk.sql`，重建后两次 `train_predict.py` 不会破坏历史运行
- [ ] 授权计数：TC-15 已同步为店长 94 / 40
- [ ] 将 `origin/feat/week17-prediction-replenish` 合入 `main`，回填本 Issue §5

---

## 4. 范围与边界说明

- 18 张业务表结构未动；新增的是 13-prediction 的预测/补货 5 张表与 2 个只读函数。
- `99-rebuild.sql` 会清空演示数据与预测表，重建后需重新跑 `train_predict.py`（README 已注明）。
- 当前库中补货候选的 5 种原料里，有 3 种（四季春茶 / 淡奶油 / 香草糖浆）从未采购过、无供应商历史，
  预演会标为「阻塞」，直接执行会整单回滚 —— 这是设计内的失败路径，演示回滚路径也依赖它。
- 未做的：补货策略回测对比（可选改进 4）、v3.0 完整阶段报告 / ai-log / contributions / 打包。

---

## 5. 解决记录（合入后填写）

- 处理人：
- 解决时间：
- 合入 commit：
- 复核记录：
