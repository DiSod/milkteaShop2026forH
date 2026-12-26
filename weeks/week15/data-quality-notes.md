# 销量数据集 · 异常与零销量说明

> 配套 [`quality-check.txt`](quality-check.txt)（17 项自动检查）的一页人工说明。
> 结论先说：数据集里看起来"不正常"的只有三类——**零销量 145 行**、**高值 80 行**、**节假日走高**，
> 它们都来自真实业务口径（订单明细逐条可复核），**全部保留、不删不改**。

## 一、零销量 145 行

- 占全表 10,585 行的 1.4%；每商品每天都有行、主键唯一（质量检查已通过），所以 **0 是"当天没卖出"，不是缺数据**。
- 按日类型：工作日 97 行、周末 29 行、节假日 19 行（其中节假日周末 15 行）。
- 按商品（前 8）：纯水 30、芋泥波波奶茶 17、草莓啵啵 15、巧克力奶昔 11、杨枝甘露 10、原味奶昔 8、草莓奶昔 8、草莓圣代/脆皮甜筒/香草圣代各 6。
  集中在本身日均销量低的少数商品（纯水日均 3.5 杯、巧克力奶昔 7.8 杯），属于长尾正常现象。
- 按月：2026-02 19 行、04 月 19 行、05 月 20 行偏多，2026-01 只有 2 行。

## 二、高值 80 行（全部是"高"，没有"低"）

- 判据：每个商品单独算 `均值 + 3×标准差`，全表超过的行 **80 行**（占 0.76%），低于 `均值 − 3σ` 的 **0 行**。
- 时间分布：周末 36 行、节假日周末 26 行、节假日 1 行、普通工作日 17 行 —— 约 78% 落在周末或节假日。
- 最大的两行：2025-10-05（国庆 + 周日）**四季春茶 162 杯**、**纯水 91 杯**。回原始订单逐条复核：
  四季春茶 162 杯来自 132 张有效订单，纯水 91 杯来自 76 张有效订单，与数据集一致。
- 其余高值（如 2026-05-02 珍珠奶茶 67、2026-09-27 招牌柠檬水 64、2026-06-21 蜜桃四季春 40）也都是节日或周末的消费高峰。

## 三、节假日单日全店销量（Top 5 / 最低）

- 最高：2026-06-21 端午节 704 杯、2026-05-02 劳动节 651 杯、2026-09-27 中秋节 637 杯、
  2026-02-22 春节 633 杯、2026-04-04 清明节 613 杯。
- 单日全店最低不在节假日：2025-10-22 218 杯（工作日）。
- 周末 91 天日均 489 杯、节假日 31 天日均 496 杯、工作日 243 天日均 338 杯 —— 差异明显，已用作特征。

## 四、怎么处理的

1. **不删行**：保留全部 10,585 行（每商品 365 天齐全），避免"删掉高峰日导致训练看不到节假日"。
2. **交给特征解释**：`is_weekend`、`is_holiday`、`holiday_name`、`is_pre_holiday`、`is_post_holiday`，
   以及 `lag_1 / lag_7 / lag_14 / rolling_7_mean / rolling_7_std`，让模型能区分"平常日"和"高峰日"。
3. **评估用 WAPE**，不用 MAPE：零销量 145 行会让 MAPE 分母为 0。
4. **报告里写明局限**：365 天里只有 1 个国庆、1 个春节，节假日系数的样本少（见第 16 周 README §七）。

## 五、复核命令（可直接重跑）

```sql
-- 零销量按商品
SELECT product_name, COUNT(*) FROM dbo.tbl_feature_dataset WHERE qty_sold = 0 GROUP BY product_name ORDER BY COUNT(*) DESC;

-- 超 3σ 行数（按商品分别算）
WITH s AS (SELECT product_id, AVG(CAST(qty_sold AS FLOAT)) a, STDEV(CAST(qty_sold AS FLOAT)) d
           FROM dbo.tbl_feature_dataset GROUP BY product_id)
SELECT SUM(CASE WHEN f.qty_sold > s.a + 3*s.d THEN 1 ELSE 0 END),
       SUM(CASE WHEN f.qty_sold < s.a - 3*s.d THEN 1 ELSE 0 END)
FROM dbo.tbl_feature_dataset f JOIN s ON s.product_id = f.product_id;

-- 原始订单复核 2025-10-05 四季春茶 / 纯水
SELECT p.product_name, SUM(od.qty), COUNT(DISTINCT oh.order_id)
FROM dbo.tbl_order_header oh JOIN dbo.tbl_order_detail od ON od.order_id = oh.order_id
JOIN dbo.tbl_product p ON p.product_id = od.product_id
WHERE oh.business_date = '2025-10-05'
  AND oh.pay_status = 'SUCCESS' AND oh.order_status <> 'CANCELLED'
  AND p.product_name IN (N'四季春茶', N'纯水')
GROUP BY p.product_name;
```
