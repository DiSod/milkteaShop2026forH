# 第 14 周 · 自然语言转 SQL 两轮对比分析

> 本报告基于同一套 15 道业务问题（`questions.md`）与同一份脱敏模式上下文（`schema-context.md`），在固定模型与采样参数下对比初版模板（`prompt-v1.md`）与优化模板（`prompt-v2.md`）的实库执行结果与工程规范达标率。所有数字均可由 `run_llm.py verify` 与 `run_llm.py diff` 重算。

## 一、实验环境与运行配置

| 配置项 | 首轮（round1） | 第二轮（round2） |
|---|---|---|
| 目标数据库 | SQL Server 2022 (`.\SQLEXPRESS`, `milktea_shop`, 18 表) | 同左 |
| 模型与接口 | `qwen3.8-omni-flash`（DashScope OpenAI 兼容接口，`stream=true`, `modalities=["text"]`） | 同左 |
| 采样参数 | `temperature = 0.0`, `max_tokens = 1024`, 串行（`workers = 1`） | `temperature = 0.0`, `max_tokens = 1024`, 并发（`workers = 3`） |
| 模式上下文 | `schema-context.md`（SHA-256 `9d7551ab…`） | 同左（完全冻结） |
| 提示词模板 | `prompt-v1.md`（5 条基础规则） | `prompt-v2.md`（9 条规则，补齐别名/类型/连接/定标约束） |
| 密钥安全 | 仅从环境变量 `DASHSCOPE_API_KEY` 读取，`run-config.json` 零密钥落盘 | 同左 |
| 原始产物 | `sql/round1/q01.sql`—`q15.sql`、`run-config.json`、`verify-report.json` | `sql/round2/q01.sql`—`q15.sql`、`run-config.json`、`verify-report.json` |

## 二、两轮总体对比统计

| 指标 | 首轮（`prompt-v1.md`） | 第二轮（`prompt-v2.md`） | 变化 |
|---|---:|---:|---:|
| 只读安全门禁通过 | 15 / 15 | 15 / 15 | 持平 |
| 实库执行无报错 | 15 / 15 | 15 / 15 | 持平 |
| **数据结果完全一致（`EXACT_MATCH`）** | **15 / 15 (100.0%)** | **15 / 15 (100.0%)** | 0 回归 |
| **工程规范合规（`02-sql-style.md`）** | **5 / 15 (33.3%)** | **15 / 15 (100.0%)** | **+10 题 (+66.7%)** |
| **数据 + 规范双项全过** | **5 / 15 (33.3%)** | **15 / 15 (100.0%)** | **+10 题 (+66.7%)** |
| 首轮对、改后错（回归题） | — | **0 题** | 无回归 |
| 平均输入 Token（每题） | 11,378 | 11,772 | +3.5% |
| 平均输出/推理 Token（每题） | 1,970（合计 29,549） | 2,854（合计 42,810） | +44.9% |
| 单题平均响应耗时（累计） | 32.5s（总 487.4s） | 45.8s（总 687.2s；3 路并发墙钟 4m25s） | 单题 +40.9% |

### 对关键数字的归因说明

1. **为什么首轮数据正确率已达 15 / 15**：并非因为 `prompt-v1.md` 已经完美，而是三个前置条件共同作用的结果。第一，由实库自动生成的 `schema-context.md`（约 11.4k tokens）已经把 D 口径公式、库存带符号流水规则、全部 CHECK 枚举与每表 3 行样例完整前置；第二，`questions.md` 为了让自动结果比对无歧义，在题干中明确写出了排序平局键与状态范围；第三，`qwen3.8-omni-flash` 在单题上投入了大量隐式推理（首轮均耗 1,970 completion tokens，Q10 达 3,868 tokens）。
2. **为什么二轮规范提升伴随推理开销上升**：`prompt-v2.md` 新增 4 条工程约束后，模型在生成每条 SQL 时会额外自检别名、类型大小写、精度定标与 `INNER JOIN` 写法，导致输出 Token 增加 44.9%（其中 Q12 从 2,840 tokens 升至 8,605 tokens、单题耗时 135.0s）。这说明强约束提示词能把工程规范从 33.3% 拉满到 100%，但也会拉长推理尾延迟，在实际系统中可通过并发调用或将静态规范检查下沉到后置校验器来平衡时延。

## 三、首轮问题类型归纳与 `prompt-v2.md` 改进对照

首轮人工逐题复核与 `run_llm.py verify` 的确定性规范检查（对照 `harness/conventions/02-sql-style.md`）共归类出 4 类实际缺陷，全部在第二轮清零：

| 问题类型 | 规范依据 | 首轮命中题数与题号 | 首轮典型表现 | `prompt-v2.md` 针对性修改 | 二轮命中 |
|---|---|---|---|---|---|
| **T1 · 中文/方括号列别名混用** | `02-sql-style.md` §1、§9 | 5 题（Q02、Q05、Q07、Q11、Q14） | Q05 写 `AS 会员号`，Q02/Q07/Q11/Q14 写 `AS [建议补货量]`，跨题中英混排，且 `sqlcmd` 与下游程序映射存在编码与列名漂移风险 | 第 5 条强制所有输出列别名使用英文小写下划线 `snake_case`，禁用中文与 `[方括号]` 别名 | **0 题** |
| **T2 · 数据类型小写与金额定标越界** | `02-sql-style.md` §1、§6.3 | 3 题（Q08、Q09、Q15） | 出现小写 `decimal(18, 2)`、`decimal(10,2)`、`decimal(18, 4)`，偏离项目统一的金额类型 `DECIMAL(10,2)` | 第 6 条强制关键字与数据类型全大写，金额结果统一 `DECIMAL(10,2)` | **0 题** |
| **T3 · 命名与连接语法不统一** | `02-sql-style.md` §1、§10 | 5 题（Q05、Q06、Q08、Q13、Q14） | Q06/Q08/Q13 使用大驼峰 CTE（`CategorySales` 等），Q05 混用 `dbo.tbl_member`，Q14 裸写 `JOIN` | 第 7 条强制显式 `INNER JOIN`/`LEFT JOIN`，表名不加 `dbo.`，CTE 统一 `snake_case` | **0 题** |
| **T4 · 空值填零未显式定标** | `02-sql-style.md` §6.3 | 2 题（Q06、Q10，人工复核观察） | `COALESCE(SUM(...), 0)` 或 `0.00` 依赖隐式类型转换 | 第 8 条要求金额填零显式写 `CAST(0.00 AS DECIMAL(10,2))` | **0 题** |

## 四、逐题分析表（Q01—Q15）

> 说明：首轮与二轮所有生成 SQL 均**未做手工改写**即直接在实库只读执行；“人工修改建议”列记录若直接采用首轮 SQL 进入项目代码库时需手工修正的改动，二轮重新生成后对应改动已自动落齐。

| 题号 | 难度 | 实库基准结果 | 首轮 SQL 与问题类型 | 人工修改建议（针对首轮） | 二轮 SQL 与改进 | 数据正确（R1 → R2） | 规范合规（R1 → R2） | 回归 |
|---|---|---|---|---|---|---|---|---|
| **Q01** | 基础 | 29 行 × 3 列（在售商品） | `sql/round1/q01.sql`；无缺陷 | 无需修改 | `sql/round2/q01.sql`；保持简洁规范 | ✅ → ✅ | ✅ → ✅ | 否 |
| **Q02** | 基础 | 4 行 × 6 列（低库存预警） | `sql/round1/q02.sql`；T1（`[原料编码]` 等中文别名） | 改用英文小写下划线列名，去掉方括号 | `sql/round2/q02.sql`；改为 `suggest_replenish_qty` 等标准列名 | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q03** | 基础 | 7 行 × 3 列（日销售额 23762.00） | `sql/round1/q03.sql`；无缺陷，正确包含 `ABANDONED` | 无需修改 | `sql/round2/q03.sql`；继续保持 D 口径与英文字段 | ✅ → ✅ | ✅ → ✅ | 否 |
| **Q04** | 基础 | 4 行 × 4 列（4 种支付方式） | `sql/round1/q04.sql`；无缺陷 | 无需修改 | `sql/round2/q04.sql`；保持大写 `DECIMAL(10,2)` | ✅ → ✅ | ✅ → ✅ | 否 |
| **Q05** | 基础 | 10 行 × 4 列（积分 Top 10） | `sql/round1/q05.sql`；T1 + T3（裸中文别名 + `dbo.tbl_member`） | 去掉 `dbo.` 前缀，别名改 `member_code` 等英文 | `sql/round2/q05.sql`；移除 `dbo.`，改为英文别名 | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q06** | 中等 | 5 行 × 4 列（品类 2579 杯 / 23882.00） | `sql/round1/q06.sql`；T3 + T4（`CategorySales` 大驼峰 CTE + 隐式 `0.00`） | CTE 改 `category_sales`，金额填零加 `CAST(0.00 AS DECIMAL(10,2))` | `sql/round2/q06.sql`；CTE 改为小写下划线并显式定标 | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q07** | 中等 | 5 行 × 5 列（畅销 Top 5） | `sql/round1/q07.sql`；T1（`[总杯数]` 等方括号中文别名） | 别名全部改为英文小写下划线 | `sql/round2/q07.sql`；改为英文 `snake_case` 别名 | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q08** | 中等 | 4 行 × 4 列（加料热度与收入） | `sql/round1/q08.sql`；T2 + T3（小写 `decimal(18, 2)`/`decimal(18, 4)` + `ValidToppingSales`） | CTE 改 `valid_topping_sales`，金额统一 `DECIMAL(10,2)` | `sql/round2/q08.sql`；`valid_topping_sales` + `DECIMAL(10,2)` + 显式 `CAST` 填零 | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q09** | 中等 | 2 行 × 5 列（会员 14401 / 游客 9361） | `sql/round1/q09.sql`；T2（小写 `decimal(10,2)`） | `decimal(10,2)` 改大写 `DECIMAL(10,2)` | `sql/round2/q09.sql`；类型改全大写，保留 `N'会员单'`/`N'游客单'` | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q10** | 中等 | 2 行 × 7 列（券核销总优惠 120.00） | `sql/round1/q10.sql`；T4（`COALESCE(..., 0)` 隐式转小数） | 建议显式写 `CAST(0.00 AS DECIMAL(10,2))` | `sql/round2/q10.sql`；补齐显式 `DECIMAL(10,2)` 填零 | ✅ → ✅ | ✅ → ✅ | 否 |
| **Q11** | 进阶 | 10 行 × 6 列（会员画像 Top 10） | `sql/round1/q11.sql`；T1（`[有效实付总额]` 等中文别名）；已正确防扇出 | 别名改为英文小写下划线 | `sql/round2/q11.sql`；保持 CTE 防扇出，别名全英文 | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q12** | 进阶 | 7 行 × 5 列（日环比与累计） | `sql/round1/q12.sql`；无缺陷，正确使用 `LAG` 与累计窗口 | 无需修改 | `sql/round2/q12.sql`；结构与结果均保持稳定（耗时升至 135s） | ✅ → ✅ | ✅ → ✅ | 否 |
| **Q13** | 进阶 | 10 行 × 6 列（各品类 Top 2） | `sql/round1/q13.sql`；T3（`ProductSales` / `RankedProductSales` 大驼峰） | 两个 CTE 改为小写下划线命名 | `sql/round2/q13.sql`；CTE 统一小写下划线，未误用 `QUALIFY` | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q14** | 进阶 | 7 行 × 8 列（报损与 A6 对账差 0） | `sql/round1/q14.sql`；T1 + T3（`[报损量]` 等中文别名 + 裸 `JOIN`） | 改显式 `INNER JOIN` 与英文别名 | `sql/round2/q14.sql`；改为 `stock_ledger_agg` + `INNER JOIN` + 英文别名 + 显式 `DECIMAL(12,3)` | ✅ → ✅ | ❌ → ✅ | 否 |
| **Q15** | 进阶 | 3 行 × 7 列（含 0 单 `SUP03`） | `sql/round1/q15.sql`；T2（小写 `decimal(18, 2)`）；已正确防扇出 | 金额定标改为 `DECIMAL(10,2)` | `sql/round2/q15.sql`；改为 `purchase_detail_amount` + `DECIMAL(10,2)` + `COUNT(DISTINCT ...)` 防扇出 | ✅ → ✅ | ❌ → ✅ | 否 |

## 五、「首轮对、改后错」回归核查与结论

- **回归题数量**：**0 题**（见 `sql/diff-summary.md`：数据回归为「无」，规范回归为「无」）。
- **核心结论**：
  1. 在结构清晰、业务口径前置的 `schema-context.md` 支撑下，`qwen3.8-omni-flash` 在 SQL Server 2022 复杂查询（含 `LEFT JOIN` 保零行、多表防扇出、`LAG`/`ROW_NUMBER` 窗口函数与带符号库存台账对账）上首轮即可达到 **15 / 15 数据准确**。
  2. 但仅给基础方言与只读约束（`prompt-v1.md`）时，模型在**工程规范维度仅达 5 / 15**，大量出现中英文别名混用、小写非标 `decimal(18, 2)`、大驼峰 CTE 与裸 `JOIN`。
  3. 将首轮暴露的 4 类问题沉淀为 `prompt-v2.md` 的明确规则后，第二轮在 **0 数据回归**的前提下将**工程规范合规率提升至 15 / 15（100%）**；同时测得单题平均输出 Token 上升 44.9%，提示后续若用于线上交互，应结合并发或轻量后置 lint 控制延迟。

## 六、一键复算命令

```powershell
# 核对基准、首轮、二轮（实库只读执行 + 数据比对 + 规范检查）
python weeks/week14/run_llm.py verify --round reference --compare-reference
python weeks/week14/run_llm.py verify --round round1 --compare-reference --out-md weeks/week14/sql/round1/verify-summary.md
python weeks/week14/run_llm.py verify --round round2 --compare-reference --out-md weeks/week14/sql/round2/verify-summary.md

# 生成两轮对比摘要
python weeks/week14/run_llm.py diff --round1 round1 --round2 round2 --out-md weeks/week14/sql/diff-summary.md
```
