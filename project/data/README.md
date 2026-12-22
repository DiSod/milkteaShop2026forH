# data · 数据文件

> ⚠️ **本目录下的数据文件不进 git**（见根目录 `.gitignore`）。  
> 原因：大文件一旦进入 git 历史便无法回落。  
> **替代方案：本 README 记录母本出处与自建造数脚本，他人 clone 后执行脚本即可 100% 幂等复现。**

---

## ⓪ 数据源总览与选型

依据第一周调研结论（[`weeks/week01/data-availability.md`](../../weeks/week01/data-availability.md)），公开零售数据无法覆盖进销存入库、配方耗用与会员体系。
本项目采用 **“母本波动规律驱动 + 高保真业务仿真自建（Simulation-driven Synthetic Data）”** 模式：

- **销量母本**：参考 Mendeley *Retail Transactions and Stocks Data* 的真实零售客流周期波动曲线（工作日/周末双峰分布）；
- **业务实体**：严格遵循 [`project/docs/data-dictionary.md`](../docs/data-dictionary.md) 的 17 张表模式定义与主数据。

---

## ① 三个子目录

| 目录 | 放什么 | 进 git |
|---|---|---|
| `raw/` | 外部母本参考文件（只读不改） | ❌ |
| `interim/` | 清洗/转换的中间特征数据 | ❌ |
| `generated/` | 由 `generate_seed.py` 生成的 17 表 CSV 数据集 | ❌ |

---

## ② 数据源登记表

### Mendeley Retail Transactions and Stocks Data

| 项 | 内容 |
|---|---|
| 用途 | 提供客流波动曲线母本参考（周末高峰/午晚双峰） |
| 出处 | Mendeley Data (DOI: 10.17632/27x8mjm8k4.1) |
| 链接 | https://data.mendeley.com/datasets/27x8mjm8k4/1 |
| 许可 | CC BY 4.0 |
| 状态 | ✅ 已采纳其客流概率分布参数用于造数引擎 |

---

## ③ 自建造数引擎（`generate_seed.py`）

数据生成主脚本位于本目录下：[`generate_seed.py`](generate_seed.py)。

### 运行方式与复现指令

```powershell
# 运行默认 7 天仿真原型（第 2 周基线测试，输出终端进销存对账报表）
python project/data/generate_seed.py --days 7

# 运行 90 天完整仿真并生成 SQL 种子脚本（第 3 周直接用于建库装载）
python project/data/generate_seed.py --days 90 --export-sql

# 运行第 8 周模式重构测试（开启实物未知损耗方差）
python project/data/generate_seed.py --days 90 --enable-stocktake-variance
```

* **可复现性保证**：脚本内默认固定随机种子 `random.seed(2026)`，确保任何人在任何环境执行输出的订单、流水与金额哈希值 100% 一致。

* ⚠️ **编码要求（第 3 周实测，务必遵守）**：导出 SQL 时必须使用 **`encoding='utf-8-sig'`**（UTF-8 **带 BOM**）。

  ```python
  with open(sql_path, 'w', encoding='utf-8-sig', newline='\r\n') as f:
      f.write(sql_text)
  ```

  **原因**：`sqlcmd -i` 在文件**没有 BOM** 时按系统 OEM 代码页（中文 Windows 上是 GBK）读取。
  UTF-8 的中文被错误解码后，**不报错，而是整个批次静默失效** ——
  1.9 MB 的种子数据看起来装载成功，**实际一行都没进去**。

  > 证据与验收标准见 [**ISSUE-007**](../../harness/issues/007-seed-generator-encoding-and-datasource.md)，
  > 规范见 [`02-sql-style.md`](../../harness/conventions/02-sql-style.md) §9。
  > 备选救急手段：`sqlcmd -f 65001 -i seed_data.sql`（不改文件）。

---

## ④ 进销存台账自洽平衡公式

脚本生成的业务数据在全生命周期内严格满足以下不变量（Invariants）：

$$
\text{期初原料库存} + \sum\text{采购入库} - \sum(\text{订单明细}\times\text{配方反冲}) - \sum\text{打烊已知报损} = \text{期末库存}
$$

且物理约束全时段成立：

$$
\forall t, \quad \text{qty\_on\_hand}(t) \ge 0 \quad (\text{绝无负库存})
$$

### 核心记账口径
1. **两路反冲扣料**（D-06）：$\text{应耗用} = \sum(\text{配方用量} \times \text{杯数}) + \sum(\text{加料份数} \times \text{每份耗量})$；
2. **干重当量记账**（D2）：煮制/泡制形态转变不产生流水，散装物料统一按 `g`/`ml` 计量；
3. **流水关联**：销售耗用 `ref_type='ORDER'`, `operator_id=NULL`（系统自动反冲）；报损 `ref_type='MANUAL'`, `operator_id=制作员工号`。

---

## ⑤ 进销存数据演进路径：从阶段一自洽闭环到第 8 周损耗重构

本项目的数据生成引擎采用**两阶段演进设计**，精准支撑课程不同阶段的实验与答辩需求：

### 阶段一（v0.1 · 第 1—4 周基线）：无差错自洽闭环
- **业务设定**：新店运营初期的“理想账面”。
- **台账平衡**：期初 + 累计采购 − 累计销售耗用 − 累计打烊已知报损 ＝ 期末库存。
- **未知损耗**：设定为 0（无差错闭环）。
- **目的**：服务于第 1 阶段作业（建库完整性、CHECK 约束与权限），确保数据库从空库装载后，账面无任何悬垂异常，所有查询与视图计算 100% 成立。

### 阶段二（v1.0 · 第 8 周模式重构）：真实实物损耗与盘点单迁移
- **课程任务**：第 8 周（ch7 模式重构），要求演示真实的 DDL 变更与数据迁移（由单据留白演进为企业级单据）。
- **业务设定**：真实经营中必定存在蒸发、滴漏、挂壁损耗等“未知损耗”，导致“账实不符”。
- **演进机制**：
  1. 造数脚本开启参数 `--enable-stocktake-variance`（注入 0.5%~1.5% 真实物理损溢）；
  2. 产生“实际盘点库存 ≠ 账面理论库存”的真实差异数据；
  3. 数据库补建 `tbl_stocktake`（盘点单头）与 `tbl_stocktake_detail`（盘点明细）；
  4. 数据库流水表扩展 `STOCKTAKE` 盘盈盘亏类型，执行平账迁移。
- **价值**：第 8 周无须凭空捏造假数据，本脚本可一键为重构实验提供完整的进销存冲突与平账数据源！

---

## ⑥ 节假日倍率与长周期数据（第 15 周）

- `generate_seed.py` 内置 7 类法定节日的销量倍率（1.15 ~ 1.40），见 `HOLIDAY_RANGES`；非节假日倍率为 1。
- 同一订单多条明细会累计「已预留原料」，避免叠加占用导致负库存误报（`item_ingredient_usage` + `can_fulfill_item(..., reserved)`）。
- 365 天历史数据放在独立库 `milktea_shop_history`，构建与质检见 [`weeks/week15/`](../../weeks/week15/README.md)。

### 真实化分布档（`--realism`，仅 365 天历史数据集使用）

默认档（主库 7 天演示数据、v1.0/v2.0 报告数字、回归基线）**保持不变**；历史数据集改用 `--realism`，修正统计上的“假”：

| 项目 | 默认档 | 真实化档（`--realism`） |
|---|---|---|
| 下单时段 | 5 段均匀，13:31–13:59 / 16:31–17:29 是真空带 | 10:00–21:59 连续单峰/三峰加权（午、下午茶、晚） |
| 商品偏好 | 等概率 | 长尾权重（0.35–3.2）+ 季节系数（果茶/冰品夏季高，奶茶/纯茶冬季高） |
| 会员池 | 80 人，会员单占 60% | 1000 人，会员单占 50%，一年内渐进注册，期初积分为 0 |
| 日订单量 | 工作日 N(240,12)、周末 N(350,15) | 均值 × 增长(0.90→1.10) × 周五 1.10 × σ=12%，clamp 80–900 |
| 优惠券 / 积分 | 期初 24 张券，4 天用完 | 每月 1 日发 15 张活动券 + 积分满 500 可兑换，写 `REDEEM` 流水 |
| 热饮比例 | 全年固定 10% | 冬季 45% / 夏季 2% |
| 明细数量 qty | 恒为 1 | 约 4% 明细买 2 杯、1% 买 3 杯 |
| 加料选择 | 等概率 | 与主饮品类相关（珍珠/芋圆更常配奶茶，椰果更常配果茶） |
| 糖度 | 固定分布 | 按季节调整（冬季偏甜、夏季偏清淡） |
| 采购价 | 恒为移动加权成本 | 3%/年缓慢上涨 + ±2% 随机波动 |
| 到货间隔 | 恒为次日 | 1–3 天随机（1 天 55% / 2 天 30% / 3 天 15%；窗口末尾仍在途的订单保持 ORDERED） |

```powershell
# 第 15 周 365 天历史数据集（真实化档）
python project/data/generate_seed.py --days 365 --start-date 2025-10-01 --realism
```
