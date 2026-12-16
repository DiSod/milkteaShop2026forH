# 第 14 周 · 自然语言转 SQL

目标：拿 12—15 个业务问题，让模型写 SQL，**人工核对 → 归纳错误 → 改提示模板 → 重新生成**，
最后给出两轮对比的统计。

## 一、本周要交的五样东西

| # | 交付物 | 状态 | 落点 |
|---|---|---|---|
| 1 | 模式上下文（表 / 字段 / 主外键 / 口径 / SQL Server 版本） | ✅ 已完成 | `schema-context.md`（由 `build_schema_context.py` 从实库生成） |
| 2 | 问题清单（12—15 个，含预期业务含义或核对方法） | ✅ 已完成 | `questions.md`（15 题，含 `sql/reference/q01.sql`—`q15.sql` 实库基准） |
| 3 | 初版提示模板 + 优化版提示模板 | ✅ 已完成 | `prompt-v1.md` / `prompt-v2.md`（针对首轮 4 类规范缺陷迭代） |
| 4 | 调用脚本 + 首轮 / 第二轮 SQL + 运行配置 | ✅ 已完成 | `run_llm.py`、`sql/round1/`、`sql/round2/`（各 15 题 + 脱敏 `run-config.json` + `verify-report.json`） |
| 5 | 逐题分析表（SQL / 人工修改 / 执行结果 / 是否正确 / 问题类型） | ✅ 已完成 | `analysis.md`（含两轮统计、4 类问题归纳与 0 回归核查） |

## 二、模式上下文怎么来的

**不是手抄的**。`build_schema_context.py` 直接连 `milktea_shop` 读 `sys.*` 与 `INFORMATION_SCHEMA`：

```powershell
python weeks/week14/build_schema_context.py
```

它会核对两件事，任一不通过就报错退出：

- 表数必须为 18；
- 每个非敏感列都必须在脚本的 `DESC` 字典里有中文说明（漏一个、多一个都报错）。

也就是说：**库结构变了、字段加删了，脚本会提醒你重写说明**，不会悄悄过时。

## 三、脱敏

给模型的上下文里删掉了这些：

- `tbl_employee.password_hash`、`tbl_member.password_hash` 两列整体不出现；
- 样例数据里 `member_phone`、`trade_no` 打码（形如 `138******01`、`WE2*************84`）。

字段本身（手机号、交易号）保留在结构里，因为它们是业务字段。

## 四、文件清单

| 文件 | 说明 |
|---|---|
| `schema-context.md` | 交付物 ①：给模型看的模式上下文（业务口径 + 18 表结构 + 枚举 + 样例） |
| `build_schema_context.py` | 生成上面这份文件，可反复重跑 |
| `questions.md` | 交付物 ②：15 道业务问题清单（基础 / 中等 / 进阶各 5 题），含口径与核对方法 |
| `sql/reference/q01.sql`—`q15.sql` | 15 题实库标准核对 SQL（UTF-8 with BOM + CRLF，已全部在实库验真） |
| `prompt-v1.md` | 交付物 ③（初版）：T-SQL 语法、只用给定模式、只出单条 SELECT 约束模板 |
| `prompt-v2.md` | 交付物 ③（优化版）：补齐防扇出、英文小写别名、大写类型与 `DECIMAL(10,2)`、显式 JOIN 与小写 CTE 约束 |
| `run_llm.py` | 交付物 ④（脚本）：OpenAI 兼容接口批量生成、实库只读核对、规范检查与两轮对比工具 |
| `sql/round1/`、`sql/round2/` | 交付物 ④（产物）：`qwen3.8-omni-flash` 两轮 15 题原始 SQL、脱敏运行配置与实库核对报告 |
| `analysis.md` | 交付物 ⑤：两轮统计对比、4 类问题归因、15 题逐题分析表与「首轮对、改后错」检查 |
| `test_week14_tools.py` | `run_llm.py` 单元测试（只读安全门禁、解析、规范检查、脱敏配置与结果对比） |

## 五、待办

- [x] 写 `questions.md`：12—15 题，由浅到深，每题带核对方法
- [x] 写 `prompt-v1.md`：初版提示模板（含「只用给定模式、只出 SELECT、SQL Server 语法」约束）
- [x] 写 `run_llm.py`：读 `schema-context.md` + `questions.md`，逐题调用模型，把原始 SQL 落盘
- [x] 人工核对首轮 SQL → 归纳问题类型 → 写 `prompt-v2.md`
- [x] 跑第二轮 → 写 `analysis.md`（两轮对比表 + 正确数统计 + 「首轮对、改后错」的题）

## 六、复算与运行入口

```powershell
# 1) 核对 15 条基准 SQL（实库只读执行）
python weeks/week14/run_llm.py verify --round reference --compare-reference

# 2) 无 API Key 干跑：验证问题解析与 prompt-v1 渲染
python weeks/week14/run_llm.py generate --round round1 --prompt prompt-v1.md --dry-run

# 3) 配置 OpenAI 兼容环境变量后运行首轮（绝不把 Key 写入仓库）
$env:LLM_BASE_URL="https://api.openai.com/v1"
$env:LLM_API_KEY="<your-api-key>"
$env:LLM_MODEL="<your-model-name>"
python weeks/week14/run_llm.py generate --round round1 --prompt prompt-v1.md
python weeks/week14/run_llm.py verify --round round1 --compare-reference --out-md weeks/week14/sql/round1/verify-summary.md

# 4) 二轮迭代与双轮差异统计
python weeks/week14/run_llm.py generate --round round2 --prompt prompt-v2.md
python weeks/week14/run_llm.py verify --round round2 --compare-reference --out-md weeks/week14/sql/round2/verify-summary.md
python weeks/week14/run_llm.py diff --round1 round1 --round2 round2 --out-md weeks/week14/sql/diff-summary.md
```
