# 第 16 周 · 简单线性回归预测次日销量（第四阶段 · 数据库数据调用与分析）

> 本周对应课程要求：**用数据库里的特征数据按商品训练线性回归、预测次日销量、把预测结果写回数据库，并算出补货建议**。
> 数据来自第 15 周的 `milktea_shop_history.tbl_feature_dataset`（10,585 行 = 365 天 × 29 个在售商品），
> 结果写入主库 `milktea_shop` 的四张预测表。

## 一、本周产出

| 文件 | 说明 |
|---|---|
| `train_predict.py` | 一键脚本：读特征 → 体检 → 按商品训练 → 测试集评估 → 次日预测 → 原料补货建议 → 写库 |
| `prediction-check.txt` | 本次运行检查结果（输入体检、指标、实际 vs 预测摘录、补货建议、写回核对） |
| `README.md` | 本文件 |

配套的建表脚本在 [`project/sql/13-prediction/00-prediction-schema.sql`](../../project/sql/13-prediction/00-prediction-schema.sql)（幂等，不存在才建；脚本每次运行前会自动执行）。

## 二、怎么跑

```bash
# 项目根目录
python -X utf8 weeks/week16/train_predict.py

# 演示失败留痕（会写一条 status=FAILED 的运行记录，退出码 1）
python -X utf8 weeks/week16/train_predict.py --simulate-failure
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
  - 安全库存 = **近 7 天（2026-09-24 ~ 2026-09-30）该原料日均耗用量**（`SALES_USE` 流水 ÷ 7）；
  - 当前库存 = 主库 `tbl_ingredient.qty_on_hand`；
  - **建议补货量 = max(0, ceil(预测耗用量 + 安全库存 − 当前库存))**，60 种在售原料各存一行，库存充足即为 0。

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

**补货建议（60 种原料，其中需补货 5 种）**：

| 原料 | 预测耗用 | 安全库存 | 当前库存 | 建议补货 |
|---|---|---|---|---|
| 纯净水 | 36,450 | 39,231.4 | 37,640 | **38,042** |
| 啵啵脆 | 620 | 699.4 | 224 | **1,096** |
| 布丁粉 | 320 | 773.4 | 260 | **834** |
| 植脂末（奶精） | 1,725 | 1,620.4 | 2,856 | **490** |
| 四季春茶 | 425 | 485.0 | 841 | **69** |
| 其余 55 种 | — | — | 充足 | 0 |

## 五、写回数据库与追溯

新表建在**主库 `milktea_shop`**（不带 `tbl_` 前缀，不影响 18 张业务表的冻结口径，`regression.sql` 22/22 仍绿）：

| 表 | 主键 / 粒度 | 主要字段 |
|---|---|---|
| `prediction_run` | `run_id`（每次运行一行） | `run_time`、`predict_date`、训练/测试区间、`data_version`（区间 + 行数 + 指纹）、`model_name`、`feature_list`、`status`（SUCCESS/FAILED）、`message`、`mae_test / rmse_test / wape_test / baseline_wape` |
| `prediction_model` | `(run_id, product_id)` | 截距 + 6 个系数、训练/测试行数、商品级 `mae_test / wape_test` |
| `prediction_result` | `(run_id, result_scope, product_id, predict_date)` | `result_scope` = `TEST`（2,610 行，含 `actual_qty / error_qty`）或 `FORECAST`（29 行）；`predicted_qty_raw / predicted_qty / predicted_qty_ceil` |
| `prediction_replenish` | `(run_id, ingredient_id)` | `predicted_usage / safety_stock / current_stock / suggested_qty` |

**追溯核对**（本机当前库状态）：

- `run_id = 1、2、5` 为成功运行（各写 TEST 2,610 + FORECAST 29 + 模型 29 + 补货 60 行），
  `run_id = 4` 为 `--simulate-failure` 的失败记录（`status=FAILED`，`message` 写明原因，不写结果表）；
  **重跑新增记录、不覆盖旧记录**。
- 写回不变量全过：FORECAST 商品 29/29、预测日一致、无负预测、补货公式偏差 0 行。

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

## 六、分工与 AI 使用记录

- 口径与决策（预测对象按商品、补货量按原料、安全库存用近 7 天均值、补货公式）由双方确认；
  脚本、建表脚本与文档由 AI 起草，人工核对数据口径与结果数字（WAPE、预测杯数、补货建议）后采用。
- 本阶段（第 14—17 周）的 AI 使用记录与分工在 v3.0 交付时统一汇总进
  `weeks/submissions/v3.0/ai-log.md` 与 `contributions.md`；本周没有新增需要单独记录的 AI 纠错案例。

## 七、局限说明

- 简单线性回归只用 6 个特征，预测日恰逢国庆（`is_holiday=1`），而训练期里只有 2025 年国庆 7 天，节假日系数的估计**样本很少**。
- 个别商品在某些天销量为 0（数据集中零销量行 145 行），所以评估用 WAPE 而不是 MAPE。
- 补货建议只覆盖"标准中杯 + 五分糖"这一种配方口径；大杯、其他糖度未纳入（第 17 周接补货事务时再定）。
- 主库 `99-rebuild.sql` 会重建整个库、删掉预测表；重建后重新运行 `train_predict.py` 即可恢复（脚本自动补建）。

## 八、待办

- [x] 第 16 周：训练模型、预测结果写入数据库、补货建议
- [ ] 第 17 周：预测驱动的补货闭环（用最新预测替换人工模拟值、更新补货事务、补货反馈记录、完整项目与阶段报告）
- [ ] 第 18 周：v3.0 提交与展示
