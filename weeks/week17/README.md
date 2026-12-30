# 第 17 周 · 预测驱动的补货闭环（第四阶段）

> 本周把第 16 周的预测结果接到补货流程上：不再手工编补货数量，
> 而是用最新一次有效预测的建议量生成采购单并入库，每一步都可复算、可回滚。

## 一、本周做了什么

| 文件 | 说明 |
|---|---|
| [`project/sql/13-prediction/03-replenish.sql`](../../project/sql/13-prediction/03-replenish.sql) | 新增补货过程 `usp_replenish_from_prediction` 与函数 `fn_latest_valid_prediction`；补货反馈表 `replenish_feedback` |
| [`project/sql/13-prediction/04-test-replenish.sql`](../../project/sql/13-prediction/04-test-replenish.sql) | 27 条自动化断言（正例、五类异常、权限、重复补货、回滚留痕、库复原） |
| [`project/sql/10-transaction/restock_transaction.sql`](../../project/sql/10-transaction/restock_transaction.sql) | 补货事务改为预测驱动：第一部分提交路径、第二部分失败回滚路径 |
| `project/sql/99-rebuild.sql` | 接入 `13-prediction/00` 建表与 `03` 补货对象 |
| `project/tests/regression.sql` | TC-15 店长授权计数更新为 92 / 38 |
| `weeks/week16/train_predict.py` | 建表时一并建补货对象（幂等） |
| `weeks/week16/train_predict.py` + `project/sql/13-prediction/01-verify-prediction.sql` + `05-service-level.sql` | 安全库存改为**服务水平驱动**（测试期 90 天低估缺口的 95% 分位）；补服务水平权衡表与新旧对照（`weeks/week16/service-level.txt`） |
| `project/sql/13-prediction/06-preview-risk.sql` | 两个只读内联 TVF：`fn_replenish_preview`（补货预演：供应商 / 单价 / 金额 / 补货前后结存 / 是否阻塞）与 `fn_stockout_risk`（缺货风险看板：可用天数 / 断货日 / 红黄绿等级），仅授店长 `SELECT` |
| `project/sql/13-prediction/07-test-preview-risk.sql` | 9 条断言：只读性、逐列复算一致、事务内「预演 = 实做」后回滚零残留、风险分级复算、店长可读 / 收银不可读 |
| `project/app/`（`prediction_dao.py` / `service/prediction.py` / `web/templates/manager.html`） | 店长台新增「补货预演（只读，不写库）」表与「缺货风险看板」卡（复用工作台同一条只读会话，不额外开连接） |

## 二、补货怎么走

```
第16周预测运行（prediction_run / prediction_replenish）
        │ 取最新一次"有效"运行：status = SUCCESS 且已有 FORECAST 结果
        ▼
dbo.usp_replenish_from_prediction(@run_id)
        │ 在同一个事务里：
        │   1. 读建议量 > 0 的候选原料
        │   2. 每种原料找最近一次合作且仍在合作的供应商
        │   3. 建采购单（ACCEPTED）+ 明细（qty_ordered = qty_received = 建议量）
        │   4. 加结存 + 写 PURCHASE_IN 流水
        │   5. 写补货反馈行（SUCCESS）
        ▼
replenish_feedback
```

- **补货数量** = 预测建议量（目标库存法：`(提前期+1)×预测耗用 + 安全库存 − 当前 − 在途`，
  按起订量向上取整，来自 `prediction_replenish.suggested_qty`）。
- **供应商**取该原料最近一次采购单的供应商；若该供应商停用或从未采购过，整单回滚。
- **失败留痕**：过程失败时整单回滚，只在事务外写 `status = FAILED` 的反馈行（写明原因），方便事后查。
- **幂等**：同一 `run_id` 已成功补货则报 51566，不会重复建单。

## 三、事务脚本演示

```powershell
# 需要先跑过第 16 周脚本，库里有可用预测运行
python -X utf8 weeks/week16/train_predict.py

cd project/sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i 99-rebuild.sql   # 可选：干净重建
# 重建后重新跑 train_predict.py
cd ../..
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i project\sql\10-transaction\restock_transaction.sql
```

脚本分两部分：`【TXP-COMMIT】` 正常补货提交（5 种原料 / 1 张采购单 / 5 行明细 / 5 条流水，结存合计 +13750）；
`【TXP-ROLLBACK】` 把「四季春茶（无供应商历史）」的建议量临时设为 1 以触发 `51568`，验证整单回滚、零半边账，
并落 5 条 FAILED 反馈（= 候选数），演示完把四季春茶的建议量还原。两部分各自清理复原。

## 四、校验结果

| 项 | 结果 |
|---|---|
| `04-test-replenish.sql` | 27 / 27 PASS |
| `01-verify-prediction.sql` | 15 / 15 PASS（断言 13 已按新口径改） |
| `02-prediction-interval.sql` | 6 / 6 PASS（95% 上界额外耗用 47/47 被安全库存覆盖，最低 1.22 倍、平均 3.20 倍、平均 0.49 天） |
| `05-service-level.sql` | 5 / 5 PASS（95% 服务水平：安全库存金额 535.51、实测覆盖率 96.0%；旧方案 1482.69 / 99.9%） |
| `restock_transaction.sql` | 提交路径与回滚路径均 PASS（提交 5 种 / 结存 +13750；回滚捕获 51568 并留 5 条 FAILED 反馈），清理后 `采购单 8 / 明细 21 / 流水 13,851 / 反馈 0 / 结存漂移 0` |
| `99-rebuild.sql` | 全链路可跑（新增 5 张预测/补货表，表总数 23） |
| `07-test-preview-risk.sql` | 9 / 9 PASS（预演 5 行、阻塞 3 行；看板 60 行：RED 1 / YELLOW 14 / GREEN 32 / NONE 13） |
| `regression.sql` | TC-15 授权计数：店长 94 / 40（新增预演 / 风险两个对象），其余角色不变 |

## 五、设计决定

1. **补货过程放数据库里**（`usp_replenish_from_prediction`）：建单、改结存、写流水、写反馈必须一起成功或一起失败，交给数据库事务最稳。
2. **失败也要留痕**：整单失败时只在事务外写 FAILED 反馈，记录「为什么失败」，但绝不改结存/流水/采购单。
3. **没有可用预测时**：过程报 `51564`（无可用预测）或 `51563`（运行不可用）；`99-rebuild` 刚重建完的表是空的，要先跑 `train_predict.py`。
4. **四季春茶缺供应商历史**走失败回滚路径（问题不在预测，而在基础数据没维护），不自动编供应商；
   它在目标库存法下本身是候选之一，演示回滚时由脚本把它的建议量临时设为 1（其余候选正常），跑完还原。
5. **安全库存 = 服务水平 95%**（第 17 周改进）：旧口径「近 7 天日均耗用」不看模型误差，
   新口径用测试期 90 天「实际 − 预测」正缺口的 95% 分位，同一服务水平下库存金额约为旧方案 1/3（535.51 vs 1482.69），
   实测覆盖率 96.0% vs 99.9%，α 与金额的权衡见 `weeks/week16/service-level.txt`。
6. **Web 接入**：店长台新增「按最新预测一键补货」入口（见 `project/app/`），调用同一过程并展示反馈结果。
7. **补货预演与缺货看板是只读函数**：执行前就能看到「谁会买什么、单价多少、钱花多少、会不会被阻塞」，
   执行与预演共用同一套供应商 / 单价规则（预演即 `fn_replenish_preview`，断言 5 在事务内验证「预演 = 实做」后回滚）；
   风险等级用 `(结存 + 在途) / 预测日耗` 与提前期比较，`< 提前期` 红、`< 提前期 + 3` 黄、其余绿、无预测耗用为灰。
8. **目标库存法**：补货不再是 `预测 + 安全 − 当前`，而是
   `(提前期 + 1) × 预测耗用 + 安全库存` 为分母目标，扣掉当前与在途、按起订量向上取整（`04` 与 `01` 断言 14 同步覆盖）。

## 六、待办

- [x] 补货过程、反馈表、27 条断言
- [x] 补货事务脚本改为预测驱动
- [x] Web 店长台接入补货入口（`POST /manager/replenish/from-prediction`，与工作台共用同一条只读会话查询预测）
- [x] 安全库存改为服务水平驱动（95% 缺口分位），补 `05-service-level.sql` 与权衡表
- [x] 目标库存法（提前期 / 在途 / 起订量）接入补货过程与断言
- [x] 补货预演 dry-run 与缺货风险看板（`06-preview-risk.sql` + 店长台展示）
- [ ] 完整项目与阶段报告（v3.0）
