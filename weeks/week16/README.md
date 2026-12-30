# 第 16 周 · 简单线性回归预测次日销量（第四阶段 · 数据库数据调用与分析）

> 本周对应课程要求：**用数据库里的特征数据按商品训练线性回归、预测次日销量、把预测结果写回数据库，并算出补货建议**。
> 数据来自第 15 周的 `milktea_shop_history.tbl_feature_dataset`（10,585 行 = 365 天 × 29 个在售商品），
> 结果写入主库 `milktea_shop` 的四张预测表。

## 一、本周产出

| 文件 | 说明 |
|---|---|
| `train_predict.py` | 一键脚本：读特征 → 体检 → 按商品训练 → 测试集评估 → 次日预测 → 原料补货建议 → 写库 |
| `prediction-check.txt` | 本次运行检查结果（输入体检、指标、实际 vs 预测摘录、补货建议、写回核对） |
| `evaluate_models.py` | 只读评估脚本：模型消融对比（A—E 五个变体）+ 6 折滚动回测 |
| `model-compare.txt` | 消融对比输出（5 个变体 × 特征数 / 训练行 / MAE / RMSE / WAPE） |
| `walk-forward.txt` | 滚动回测输出（每折 30 天、共 5,220 行的 WAPE 与基线对照） |
| `prediction-interval.txt` | 预测区间与安全库存对照输出（80% / 90% / 95% 经验区间 + 60 种原料对照 + 6 项自检） |
| `service-level.txt` | 服务水平权衡表输出（α ∈ 0.80—0.99：安全库存 / 金额 / 实测覆盖率 + 旧方案对照 + 5 项自检） |
| `README.md` | 本文件 |

配套的建表脚本在 [`project/sql/13-prediction/00-prediction-schema.sql`](../../project/sql/13-prediction/00-prediction-schema.sql)（幂等，不存在才建；脚本每次运行前会自动执行）。
只读复核脚本在 [`project/sql/13-prediction/01-verify-prediction.sql`](../../project/sql/13-prediction/01-verify-prediction.sql)（SQL 独立复算 15 项断言）、
[`project/sql/13-prediction/02-prediction-interval.sql`](../../project/sql/13-prediction/02-prediction-interval.sql)（预测区间与安全库存对照，6 项自检）与
[`project/sql/13-prediction/05-service-level.sql`](../../project/sql/13-prediction/05-service-level.sql)（服务水平权衡表与新旧方案对照，5 项自检）。
第 17 周的补货闭环对象也在同一目录：[`03-replenish.sql`](../../project/sql/13-prediction/03-replenish.sql)（`usp_replenish_from_prediction` + `fn_latest_valid_prediction`，接入 99-rebuild）与 [`04-test-replenish.sql`](../../project/sql/13-prediction/04-test-replenish.sql)（27 条断言）。

## 二、怎么跑

```bash
# 项目根目录
python -X utf8 weeks/week16/train_predict.py

# 演示失败留痕（会写一条 status=FAILED 的运行记录，退出码 1）
python -X utf8 weeks/week16/train_predict.py --simulate-failure

# 独立复核：SQL 复算预测结果（15 项断言）
sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -b -f 65001 -i project/sql/13-prediction/01-verify-prediction.sql

# 模型消融对比 + 滚动回测（只读，输出 model-compare.txt / walk-forward.txt）
python -X utf8 weeks/week16/evaluate_models.py

# 预测区间与安全库存对照（只读，6 项自检）
sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -b -f 65001 -i project/sql/13-prediction/02-prediction-interval.sql

# 服务水平权衡表 + 新旧方案对照（只读，5 项自检）
sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -b -f 65001 -i project/sql/13-prediction/05-service-level.sql
```

脚本会自动补建四张预测表；**每次运行新增一条 `run_id`，不覆盖也不删历史记录**。

## 三、模型与口径

- **模型**：每个在售商品各拟合一条简单线性回归（普通最小二乘），
  特征 6 个：`lag_1`（前一日销量）、`lag_7`（上周同日销量）、`rolling_7_mean`（前 7 日均值，不含当天）、
  `is_weekend`、`is_holiday`、`weekday_no`。系数与截距逐商品存 `prediction_model`。
- **训练 / 测试**：直接用第 15 周的 `split_flag`——前 275 天 `TRAIN`（2025-10-01 ~ 2026-07-02），
  后 90 天 `TEST`（2026-07-03 ~ 2026-09-30）。**按时间留出，不打乱**；
  每个商品训练 268 行（去掉前 7 天冷启动行），测试 90 行，共 2,610 行。
- **预测日** = 历史库最新营业日 2026-09-30 + 1 天 = **2026-10-01**（国庆节，周四，`is_holiday=1`）。
  特征全部来自该日之前的数据。
- **小数与整数**：模型原始输出保留 4 位小数（可能为负，`predicted_qty_raw`），
  预测销量截断到 ≥ 0（`predicted_qty`），补货计算用向上取整的整数杯数（`predicted_qty_ceil`）。
- **补货口径**：
  - 标准配方 = 中杯 `M` + 五分糖 `S50`（与糖度无关的配方行也计入）；
  - 预测耗用量 = Σ 各商品整数预测杯数 × 该原料单耗；
  - 安全库存 = **测试期 90 天「模型低估缺口」的 95% 经验分位（服务水平 95%）**：
    缺口_i(d) = max(0, Σ_p 单耗[p,i] × (实际销量_p(d) − 预测销量_p(d)))，按原料在 90 天序列上取
    `PERCENTILE_CONT(0.95)`（第 17 周改进：旧口径「近 7 天日均耗用」不看模型误差，改为服务水平驱动，见 `service-level.txt`）；
  - 当前库存 = 主库 `tbl_ingredient.qty_on_hand`；
  - **提前期** = `DATEDIFF(day, order_date, arrival_date)` 在历史库近 100 张已到货采购单上的同供应商均值，
    向上取整并限 1—30 天，无历史记 2 天（`DEFAULT_LEAD_TIME_DAYS`）；
  - **在途库存** = 状态为 `ORDERED / ARRIVED / PARTIAL` 的采购明细 `qty_ordered − qty_received` 合计；
  - **起订量** = 从 `tbl_ingredient.spec` 解析（如「500g/袋」→ 500、`5L/桶`→ 5000，散装/自制装 → 1）；
  - **目标库存 = (提前期 + 1) × 预测耗用量 + 安全库存**；
  - **建议补货量 = ceil(max(0, 目标库存 − 当前库存 − 在途) / 起订量) × 起订量**，60 种在售原料各存一行，不缺即为 0。

## 四、检查结果摘要（详见 `prediction-check.txt`）

**输入体检**：10,585 行 / 29 商品 × 365 天；TRAIN 7,975 行（训练用 7,772 行 = 29 × 268）、TEST 2,610 行；
冷启动 7 天之后 `lag_1 / lag_7 / rolling_7_mean` 缺失均为 0；负销量 0；周末标记与星期不一致为 0；
零销量行 145 行、节假日行 899 行。

**测试集评估（2,610 行，实际总销量 37,264 杯）**：

| 指标 | 本模型 | 朴素基线（拿前一日销量当预测） |
|---|---|---|
| MAE（平均绝对误差） | **3.934 杯** | 5.731 杯 |
| RMSE | **5.298** | 7.736 |
| WAPE = Σ\|误差\| / Σ实际 | **0.2755** | 0.4014 |

测试集样例（实际 vs 预测）：

| 商品 | 日期 | 预测（截断后） | 整数杯 | 实际 | 误差 |
|---|---|---|---|---|---|
| 招牌柠檬水 | 2026-07-03 | 28.37 | 29 | 13 | +15.37 |
| 红豆奶茶 | 2026-07-03 | 8.57 | 9 | 10 | −1.43 |
| 四季春茶 | 2026-07-03 | 8.19 | 9 | 1 | +7.19 |
| 招牌柠檬水 | 2026-09-30 | 26.84 | 27 | 30 | −3.16 |
| 红豆奶茶 | 2026-09-30 | 8.26 | 9 | 6 | +2.26 |
| 四季春茶 | 2026-09-30 | 8.64 | 9 | 8 | +0.64 |

**次日预测（2026-10-01，29 个商品）**：向上取整合计 **461 杯**。前几名：珍珠奶茶 35、招牌柠檬水 33、
百香果茶 26、珍珠奶绿 21、蜜桃四季春 21、杨枝甘露 20。

**补货建议（60 种原料，其中需补货 5 种；目标库存法：提前期 + 在途 + 起订量）**：

| 原料 | 提前期 | 预测耗用 | 安全库存 | 当前库存 | 在途 | 目标库存 | 起订量 | 建议补货 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 冰淇淋浆 | 2 | 9,300.0 | 5,117.467 | 24,090.0 | 0 | 33,017.467 | 5,000 | **10,000** |
| 椰浆 | 2 | 800.000 | 561.055 | 1,989.400 | 290.6 | 2,961.055 | 1,000 | **1,000** |
| 四季春茶 | 2 | 425.000 | 139.103 | 841.000 | 0 | 1,414.103 | 500 | **1,000** |
| 淡奶油 | 2 | 390.000 | 169.224 | 1,070.000 | 0 | 1,339.224 | 1,000 | **1,000** |
| 香草糖浆 | 2 | 150.000 | 117.376 | 445.000 | 0 | 567.376 | 750 | **750** |
| 其余 55 种 | — | — | — | 充足 | — | — | — | 0 |

*表中为当前库最新一次 SUCCESS 运行 `run_id = 10` 的数字（合计建议量 13,750）。*

## 五、模型对比、稳定性与预测区间

详见 `model-compare.txt`、`walk-forward.txt`、`prediction-interval.txt`。

**消融对比（同一测试集 2,610 行）**：

| 变体 | 特征 | 训练行 | MAE | RMSE | WAPE |
|---|---|---|---:|---:|---:|
| A 朴素基线（= 前一日销量） | — | — | 5.731 | 7.736 | 0.4014 |
| B 线性回归 · 仅 `lag_1` | 1 | 7,946 | 4.566 | 6.174 | 0.3198 |
| C 线性回归 · `lag_1 + lag_7 + rolling_7_mean` | 3 | 7,772 | 4.273 | 5.794 | 0.2993 |
| **D 线性回归 · 6 特征（现行模型）** | **6** | 7,772 | **3.934** | **5.298** | **0.2755** |
| E 线性回归 · 10 特征（+ `lag_14` / `rolling_7_std` / 节前节后） | 10 | 7,569 | 3.950 | 5.328 | 0.2767 |

结论：加入更长滞后、波动率与节前节后标记后 WAPE 反而略差（0.2767 vs 0.2755，29 个商品里 19 个更差），
所以**保持现行 6 特征**，不做多余特征。

**滚动回测（每折只用评估开始前的数据重训，6 折 × 30 天 = 5,220 行）**：

| 折 | 评估区间 | MAE | RMSE | WAPE | 基线 WAPE |
|---|---|---:|---:|---:|---:|
| 1 | 2026-04-04 ~ 05-03 | 4.040 | 5.705 | 0.2898 | 0.4032 |
| 2 | 2026-05-04 ~ 06-02 | 3.875 | 5.259 | 0.2778 | 0.4509 |
| 3 | 2026-06-03 ~ 07-02 | 4.392 | 6.145 | 0.3107 | 0.4287 |
| 4 | 2026-07-03 ~ 08-01 | 4.000 | 5.509 | 0.2811 | 0.4139 |
| 5 | 2026-08-02 ~ 08-31 | 3.891 | 5.111 | 0.2759 | 0.3969 |
| 6 | 2026-09-01 ~ 09-30 | 3.787 | 5.114 | 0.2612 | 0.3935 |
| **合计** | 5,220 行 | **3.997** | **5.486** | **0.2826** | 0.4144 |

与固定切分的 WAPE 0.2755 接近，说明结果不是靠一次切分碰运气；前几折训练期较短且覆盖清明、五一、端午、中秋等节假日，WAPE 略高。

**预测区间（测试集 90 天「预测 − 实际」日合计误差的经验分位）**：

| 口径 | 下界 | 上界 | 上界比点预测 |
|---|---:|---:|---:|
| 点预测（合计，取整） | — | 444.15（461） | — |
| 80% 区间 | 369.1 | 478.9 | +7.8% |
| 90% 区间 | 343.8 | 494.7 | +11.4% |
| 95% 区间 | 336.5 | 512.1 | +15.3% |

**安全库存对照**：将 95% 上界的超出比例（+15.3%）折算成原料额外耗用，与现行安全库存（服务水平 95% 的测试期缺口分位）逐一对照——
47 种有耗用的原料**全部覆盖**（最低 1.22 倍、平均 3.20 倍），不足 0 种；安全库存平均相当于 **0.49 天**用量；另有 13 种原料在标准配方下耗用为 0，不参与比值。

**服务水平权衡（`service-level.txt`）**：同一测试集 90 天，α 从 0.80 提到 0.95，安全库存合计 17,826 → 32,979、金额 285.27 → 535.51、实测覆盖率 84.0% → 96.0%；
α 再提到 0.99 时覆盖率 99.2% 但库存金额升到 711.84。与旧方案（近 7 天日均：金额 1,482.69、覆盖率 99.9%）相比，
**95% 服务水平下安全库存金额约为旧方案的 1/3，覆盖率仍达 96%**，说明旧口径不是「更安全」而是「更贵且说不清覆盖了多少天」。

## 六、写回数据库与追溯

新表建在**主库 `milktea_shop`**（不带 `tbl_` 前缀，不影响 18 张业务表的冻结口径，`regression.sql` 22/22 仍绿）：

| 表 | 主键 / 粒度 | 主要字段 |
|---|---|---|
| `prediction_run` | `run_id`（每次运行一行） | `run_time`、`predict_date`、训练/测试区间、`data_version`（区间 + 行数 + 指纹）、`model_name`、`feature_list`、`status`（SUCCESS/FAILED）、`message`、`mae_test / rmse_test / wape_test / baseline_wape` |
| `prediction_model` | `(run_id, product_id)` | 截距 + 6 个系数、训练/测试行数、商品级 `mae_test / wape_test` |
| `prediction_result` | `(run_id, result_scope, product_id, predict_date)` | `result_scope` = `TEST`（2,610 行，含 `actual_qty / error_qty`）或 `FORECAST`（29 行）；`predicted_qty_raw / predicted_qty / predicted_qty_ceil` |
| `prediction_replenish` | `(run_id, ingredient_id)` | `predicted_usage / safety_stock / current_stock / suggested_qty` + 目标库存法四列 `lead_time_days / on_order_stock / moq / target_stock` |

**追溯核对**（本机当前库状态）：

- 当前库最近一次 SUCCESS 运行为 `run_id = 10`（每次成功运行都写 TEST 2,610 + FORECAST 29 + 模型 29 + 补货 60 行，
  对应指纹 `1757597108`）；`--simulate-failure` 会多写一条 `status=FAILED` 的运行记录（`message` 写明原因，不写结果表）；
  **重跑新增记录、不覆盖旧记录**（`99-rebuild` 会清空预测表，重建后再跑一次 `train_predict.py` 即可恢复）。
- 写回不变量全过：FORECAST 商品 29/29、预测日一致、无负预测、补货公式偏差 0 行
  （目标库存 = (提前期+1)×预测耗用 + 安全库存；建议补货 = ceil(max(0, 目标−当前−在途)/起订量)×起订量，均 0 行偏差）。

可直接查询，例如：

```sql
-- 最近一次成功的预测
SELECT TOP (5) r.product_name, p.predict_date, p.predicted_qty, p.predicted_qty_ceil
FROM dbo.prediction_result p JOIN dbo.tbl_product r ON r.product_id = p.product_id
WHERE p.run_id = (SELECT MAX(run_id) FROM dbo.prediction_run WHERE status = 'SUCCESS')
  AND p.result_scope = 'FORECAST'
ORDER BY p.predicted_qty DESC;

-- 最近一次需补货的原料
SELECT i.ingredient_name, r.predicted_usage, r.safety_stock, r.current_stock, r.suggested_qty
FROM dbo.prediction_replenish r JOIN dbo.tbl_ingredient i ON i.ingredient_id = r.ingredient_id
WHERE r.run_id = (SELECT MAX(run_id) FROM dbo.prediction_run WHERE status = 'SUCCESS')
  AND r.suggested_qty > 0
ORDER BY r.suggested_qty DESC;
```

## 七、分工与 AI 使用记录

- 口径与决策（预测对象按商品、补货量按原料、补货公式）由双方确认；安全库存第 16 周先用「近 7 天日均耗用」，
  第 17 周复盘后改为「服务水平 95% 的测试期缺口分位」（见 `service-level.txt` 的权衡表与新旧对照）；
  脚本、建表脚本与文档由 AI 起草，人工核对数据口径与结果数字（WAPE、预测杯数、补货建议）后采用。
- 本阶段（第 14—17 周）的 AI 使用记录与分工在 v3.0 交付时统一汇总进
  `weeks/submissions/v3.0/ai-log.md` 与 `contributions.md`；本周没有新增需要单独记录的 AI 纠错案例。

## 八、局限说明

- 简单线性回归只用 6 个特征，预测日恰逢国庆（`is_holiday=1`），而训练期里只有 2025 年国庆 7 天，节假日系数的估计**样本很少**。
- 个别商品在某些天销量为 0（数据集中零销量行 145 行），所以评估用 WAPE 而不是 MAPE。
- 补货建议只覆盖"标准中杯 + 五分糖"这一种配方口径；大杯、其他糖度未纳入（第 17 周接补货事务时沿用该口径）。
- 主库 `99-rebuild.sql` 会重建整个库、删掉预测表；重建后重新运行 `train_predict.py` 即可恢复（脚本自动补建）。

## 九、待办

- [x] 第 16 周：训练模型、预测结果写入数据库、补货建议
- [x] 第 16 周：SQL 独立复算（15 项断言）、模型消融与滚动回测、预测区间与安全库存对照
- [x] 第 17 周：预测驱动的补货闭环（用最新预测替换人工模拟值、更新补货事务、补货反馈记录）
- [x] 第 17 周：安全库存改服务水平驱动；补货引入提前期 / 在途 / 起订量（目标库存法）
- [ ] 第 18 周：完整项目与阶段报告、v3.0 提交与展示
