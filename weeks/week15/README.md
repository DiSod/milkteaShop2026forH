# 第 15 周 · 销量数据集构造（第四阶段 · 数据库数据调用与分析）

目标：把数据库里的订单、订单明细与商品数据，整理成一份「商品 × 日期」的
销量数据集，给下一周的预测模型用。本周重点是数据准备和质量，不训练模型。

## 一、本周产出

| # | 交付物 | 状态 | 落点 |
|---|---|---|---|
| 1 | 独立历史库 `milktea_shop_history`（18 表同构，365 天数据） | ✅ 已完成 | 由 `build_dataset.py` 一键重建 |
| 2 | 特征数据集表 `dbo.tbl_feature_dataset` | ✅ 已完成 | [`feature_dataset.sql`](../../project/sql/12-dataset/feature_dataset.sql) |
| 3 | 数据集 CSV（全量 / 训练 / 测试） | ✅ 已完成 | `data/feature_dataset.csv`、`train.csv`、`test.csv`（共 10,585 行） |
| 4 | 质量检查报告（15 项） | ✅ 15/15 通过 | [`quality-check.txt`](quality-check.txt) |
| 5 | 数据说明 | ✅ 已完成 | [`dataset.md`](dataset.md) |

## 二、怎么构建（一键复跑）

```powershell
# 从零重建：生成 365 天种子 → 建库装载 → 建特征表 → 导出 CSV → 质检（约 13 分钟，大头是种子装载）
python weeks/week15/build_dataset.py

# 复用已建好的历史库，只重跑特征表与质检（约 30 秒）
python weeks/week15/build_dataset.py --reuse-db
```

> 主库 `milktea_shop` 不受影响：7 天基准数据与 v1.0 / v2.0 回归快照保持原样。
> 长周期数据放在独立库 `milktea_shop_history`。

## 三、质检结论（摘录，完整见 `quality-check.txt`）

| 项目 | 结果 |
|---|---|
| 区间 | 2025-10-01 ~ 2026-09-30，365 天连续 |
| 粒度 | 一商品一天一行：10,585 行 = 365 天 × 29 个在售商品 |
| 销量定义 | `pay_status='SUCCESS'` 且 `order_status <> 'CANCELLED'` 的明细 `qty` 求和，合计 **134,111 杯** |
| 口径确实起作用 | 不加状态筛选是 136,817 杯，差在 CANCELLED 的 2,031 单 |
| 无销售日 | 补 0，只有 2 行是 0 |
| 节假日差异 | 工作日日均 315 杯，周末 465 杯，节假日 485 杯 |
| 划分 | 按时间顺序，TRAIN 7,975 行（275 天），TEST 2,610 行（最后 90 天） |
| 滞后特征 | `lag_1` / `lag_7` / `rolling_7_mean` 数值逐行复核，不符 0 行 |

## 四、为什么取 365 天而不是 90 天

任务要求「近 90 天」的合成业务数据，但 90 天装不下「元旦、春节、清明、五一、端午、中秋、国庆」全部 7 类节日，
而节假日是销量预测里最明显的因素。所以取了整一年（2025-10-01 ~ 2026-09-30）。
测试集仍按课程要求取最后 90 天。

## 五、用到的东西（口径与规则）

- **预测对象**：单个商品**次日**（T+1）销量，单位「杯」；按订单明细 `qty` 求和（订单数另列 `order_count` 作参考）。
- **订单状态**：计入 `COMPLETED`（97,537）与 `ABANDONED`（1,998，已付款照常耗料）；不计入 `CANCELLED`（2,031）。
- **商品范围**：只要 `product_status='ON_SALE'` 的 29 个商品，停售的 P030 不进数据集。
- **库存**：历史库里保留了库存表，但本数据集只统计销量；库存留给第 16—17 周补货用。
- **特征**：日期、星期、周末标记、节假日标记与名称；`lag_1`、`lag_7`、前 7 天滚动均值。
- **训练 / 测试**：按时间切，不随机打乱，避免「用未来预测过去」。

## 六、文件清单

| 文件 | 说明 |
|---|---|
| `build_dataset.py` | 一键脚本：种子生成 → 建库装载 → 特征表 → 导出 CSV → 质检 |
| `dataset.md` | 数据说明：统计范围、口径、字段、划分 |
| `data/feature_dataset.csv` | 全量数据集（10,585 行） |
| `data/train.csv` / `data/test.csv` | 训练集 7,975 行 / 测试集 2,610 行 |
| `quality-check.txt` | 15 项质检的逐项结果 |

## 七、本次同时改了造数脚本

`project/data/generate_seed.py` 两处修复，让长周期数据能跑通：

- 增加 7 类法定节日的销量倍率（1.15 ~ 1.40）；
- 修复同一订单多行明细叠加占用原料导致的「负库存」误报。

详情见 [`project/data/README.md`](../../project/data/README.md) 第六节。

## 八、待办

- [x] 生成 365 天历史数据并建 `milktea_shop_history`
- [x] 建 `tbl_feature_dataset` 并导出 CSV
- [x] 质检 15 项
- [ ] 第 16 周：训练模型、预测结果写入数据库（`prediction_run` / `prediction_result` 按实验指导建在主库 `milktea_shop`；18 表冻结只约束 v2.0 范围）
- [ ] 第 17 周：预测驱动的补货闭环
