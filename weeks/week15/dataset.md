# 销量数据集说明

## 一、这份数据是什么

一行 = 一个商品在某一天的销量。用来训练和检验销量预测模型。

| 项目 | 取值 |
|---|---|
| 预测对象 | 单个商品**次日**（T+1）的销量，单位「杯」 |
| 统计方式 | 订单明细 `qty` 求和（杯数）；订单数另列 `order_count` 作参考 |
| 统计起止 | 2025-10-01 ~ 2026-09-30（365 天，连续） |
| 商品范围 | 在售商品 29 个（停售的 P030 不在内） |
| 粒度 | 一商品一天一行，共 10,585 行 = 365 × 29 |
| 销量定义 | 有效订单的明细 `qty` 求和，单位「杯」 |
| 有效订单 | `pay_status = 'SUCCESS'` 且 `order_status <> 'CANCELLED'` |
| 存放位置 | 数据库 `milktea_shop_history` 的 `dbo.tbl_feature_dataset`，以及 `data/*.csv` |

**为什么订单状态这样取**：已付款订单才算卖出；`ABANDONED`（弃单）钱照付、料照耗，所以计入。
`CANCELLED`（取消）已回冲库存，不计入。
全年总计 142,049 杯；如果把 CANCELLED 也算进去是 145,056 杯，两者差 3,007 杯都来自 2,085 张取消单，说明筛选是生效的。

## 二、字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `business_date` | DATE | 业务日期 |
| `product_id` | INT | 商品号 |
| `product_code` | VARCHAR(10) | 商品编码（如 P001） |
| `product_name` | NVARCHAR(60) | 商品名称 |
| `category_id` | INT | 品类号 |
| `weekday_no` | TINYINT | 星期几，1=周一 … 7=周日 |
| `is_weekend` | BIT | 是否周末 |
| `is_holiday` | BIT | 是否法定节假日 |
| `holiday_name` | NVARCHAR(20) | 节日名称（非节假日为空） |
| `qty_sold` | INT | 当日销量（杯），无销售为 0 |
| `order_count` | INT | 当日该商品出现在多少张有效订单里 |
| `subtotal_amount` | DECIMAL(12,2) | 当日该商品的小计金额 |
| `lag_1` | INT | 前一天销量（首日为 NULL） |
| `lag_7` | INT | 7 天前销量（前 7 日为 NULL） |
| `rolling_7_mean` | DECIMAL(10,2) | 前 7 天平均销量，不含当天（前 7 日为 NULL） |
| `lag_14` | INT | 14 天前销量（前 14 日为 NULL） |
| `rolling_7_std` | DECIMAL(10,2) | 前 7 天销量标准差（样本，不含当天；前 7 日为 NULL） |
| `is_pre_holiday` | BIT | 某法定节假日开始的前一天（节前），如 2026-09-30 是 2026 国庆前一天 |
| `is_post_holiday` | BIT | 某法定节假日结束的后一天（节后），如 2026-09-28 是中秋后一天 |
| `split_flag` | VARCHAR(5) | TRAIN / TEST |

主键：`(product_id, business_date)`。

> 指纹：历史库每次构建都会在 `dbo.dataset_meta` 追加一行（`built_at`、区间、天数、商品数、行数、`fingerprint`）。
> 指纹表达式与第 16 周 `train_predict.py` 的 `dataset_fingerprint` 完全相同：
> `CHECKSUM_AGG(BINARY_CHECKSUM(product_id, business_date, qty_sold, is_weekend, is_holiday, lag_1, lag_7, rolling_7_mean, split_flag, lag_14, rolling_7_std, is_pre_holiday, is_post_holiday))`。
> 当前数据集指纹 = **1757597108**（2026-12-27 重建）。第 16 周 `prediction_run.data_version` 里记录的指纹应与最新一行一致。

## 三、节假日

节假日按法定日期区间标记，共 7 段：

| 节日 | 日期 |
|---|---|
| 国庆节 | 2025-10-01 ~ 2025-10-07 |
| 元旦节 | 2026-01-01 ~ 2026-01-03 |
| 春节 | 2026-02-16 ~ 2026-02-22 |
| 清明节 | 2026-04-04 ~ 2026-04-06 |
| 劳动节 | 2026-05-01 ~ 2026-05-05 |
| 端午节 | 2026-06-19 ~ 2026-06-21 |
| 中秋节 | 2026-09-25 ~ 2026-09-27 |

共 31 天。节假日日均 496 杯，周末 489 杯，工作日 338 杯。

为了做「节前 / 节后」特征，脚本的节假日 CTE 还追加了一段 **2026-10-01 ~ 2026-10-07 国庆**：
它只用于把 2026-09-30 标成节前（`is_pre_holiday=1`），不进入本数据集（统计区间到 09-30 为止），
所以 7 类节日的 31 天计数不受影响。

## 四、训练 / 测试划分

按时间切，**不打乱顺序**：

| 集合 | 日期 | 天数 | 行数 |
|---|---|---|---|
| TRAIN | 2025-10-01 ~ 2026-07-02 | 275 | 7,975 |
| TEST | 2026-07-03 ~ 2026-09-30 | 90 | 2,610 |

同一日期不会既在训练又在测试。模型只能用前面的数据预测后面的日期。

## 五、数据怎么来的（链路）

来源表：`tbl_order_header`、`tbl_order_detail`、`tbl_product`。历史库里同时保留了库存表
（`tbl_ingredient`、`tbl_stock_ledger`），供第 16—17 周做补货用，不进入本数据集的字段。

```
generate_seed.py --realism（365 天，固定种子 2026）
        ↓ 种子 SQL
milktea_shop_history（18 表同构 + 全部约束/索引/视图）
        ↓ feature_dataset.sql（纯 SQL 聚合）
dbo.tbl_feature_dataset
        ↓ export
data/feature_dataset.csv / train.csv / test.csv
```

一键复现：

```powershell
python weeks/week15/build_dataset.py
```

## 六、边界与说明

- 数据集按商品统计，不含杯型、糖度、加料等订单属性。
- 无销售的日期补 0，全年有 145 行是 0（占 1.4%）；异常与零销量说明见 [`data-quality-notes.md`](data-quality-notes.md)。
- 数据由固定种子的仿真引擎产生，主库 `milktea_shop` 的 7 天基准数据保持不变。
- 历史数据用 `--realism` 真实化分布档生成（连续时段分布、商品长尾与季节、1000 名会员渐进注册、日波动 σ≈12%、每月发券与积分兑换，以及少量多杯明细、加料与品类相关、糖度季节化、采购价波动与到货 1–3 天随机）；
  统计见 [`realism-stats.txt`](realism-stats.txt)。
- 历史库 `milktea_shop_history` 不在 git 里，靠脚本重建；CSV 已入库（约 1.5 MB）。
