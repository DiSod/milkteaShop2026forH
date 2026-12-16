# ISSUE-028: 第 14 周「自然语言转 SQL」完整交付与交叉合并请求（`feat/week14-nl2sql`）

| 元数据 | 内容 |
|---|---|
| **状态** | 🟢 已解决（已由 DiSod 复核并合入 `main`，`4611c2d`） |
| **类型** | 分支协同 / 交叉合并 / 第 14 周交付 |
| **提报人/Agent** | 何争霖 (hezhlin5) |
| **指派处理** | 文档主编 (DiSod) 复核合并 |
| **提报日期** | 2026-12-16 |
| **源分支** | `origin/feat/week14-nl2sql`（提交 `4fdb4d0`、`dadff62`，基于 `origin/feat/week14-schema-context` = `7faff8b`） |
| **关联文件** | `weeks/week14/`（`README.md`、`questions.md`、`prompt-v1.md`、`prompt-v2.md`、`run_llm.py`、`test_week14_tools.py`、`analysis.md`、`sql/reference/`、`sql/round1/`、`sql/round2/`、`sql/diff-summary.md`） |

---

## 1. 交付概要

基于队友在 `origin/feat/week14-schema-context`（`7faff8b`）上完成的第 1 项交付物（`schema-context.md` 与 `build_schema_context.py`，**原样保留未改**），本分支 `feat/week14-nl2sql` 补齐了第 14 周「自然语言转 SQL」其余 4 项交付物：

1. **问题清单与实库基准（交付物 ②）**：`weeks/week14/questions.md`（基础 / 中等 / 进阶共 15 题，覆盖 D 口径含弃单、`LEFT JOIN` 保零行、防多表头明细扇出、`LAG`/`ROW_NUMBER` 窗口函数与库存账实核对 A6）及 15 条标准核对 SQL（`sql/reference/q01.sql`—`q15.sql`）。
2. **两版提示模板（交付物 ③）**：`prompt-v1.md`（5 条基础方言、模式边界与只读规则）与 `prompt-v2.md`（针对首轮复核发现的 4 类工程规范缺陷增补至 9 条规则）。
3. **调用核对工具与两轮实测产物（交付物 ④）**：`run_llm.py`（OpenAI 兼容接口 + DashScope `qwen3.8-omni-flash` 流式适配、只读词法门禁、实库事务回滚执行、结果集数值归一化比对、对照 `02-sql-style.md` 的确定性规范检查与双轮 `diff`）、17 条单元测试（`test_week14_tools.py`），以及 `sql/round1/`、`sql/round2/` 全部 30 条原始 SQL 与脱敏 `run-config.json`（零密钥落盘）。
4. **逐题对比分析与周索引（交付物 ⑤）**：`weeks/week14/analysis.md` 与增量更新后的 `weeks/week14/README.md`。

---

## 2. 本机验证与实测数据

| 检查项 | 实测结果 |
|---|---|
| 基准 SQL 实库验证（`verify --round reference --compare-reference`） | **15 / 15 `EXACT_MATCH`**，规范合规 **15 / 15 `STYLE_OK`** |
| 首轮实测（`qwen3.8-omni-flash` + `prompt-v1.md`，`temperature=0.0`） | 数据 **15 / 15 `EXACT_MATCH`**，工程规范 **5 / 15**（10 题命中中文/方括号别名、小写 `decimal(18,2)`、大驼峰 CTE、裸 `JOIN`、`dbo.` 前缀） |
| 第二轮实测（`qwen3.8-omni-flash` + `prompt-v2.md`，`temperature=0.0`） | 数据 **15 / 15 `EXACT_MATCH`**，工程规范 **15 / 15 `STYLE_OK`**（10 题全修） |
| 「首轮对、改后错」回归核查（`diff --round1 round1 --round2 round2`） | **0 题回归**（数据与规范均无回归；输出 Token 由均 1,970 升至 2,854，已在 `analysis.md` 如实分析权衡） |
| 单元测试（`pytest -q weeks/week14/test_week14_tools.py`） | **17 passed**（0.10s） |
| 编码与防泄露审计（`weeks/week14/` 全部 92 个文件） | **0 编码违规**（`.sql` 全为 UTF-8 with BOM + CRLF，`.md`/`.py`/`.json` 全为无 BOM + CRLF），**0 密钥泄露** |
| 影响范围 | 全部改动收敛在 `weeks/week14/`，未动 `project/sql/` 与 `99-rebuild.sql` |

---

## 3. 请 DiSod 复核与交叉合并指引

### 3.1 本地复算命令（无需外部 API Key）

```powershell
git fetch --all --prune
git switch feat/week14-nl2sql

# 1) 单元测试
python -X utf8 -m pytest -q weeks/week14/test_week14_tools.py

# 2) 复核基准、首轮、二轮（直接连本机 .\SQLEXPRESS milktea_shop 只读执行并比对）
python weeks/week14/run_llm.py verify --round reference --compare-reference
python weeks/week14/run_llm.py verify --round round1 --compare-reference
python weeks/week14/run_llm.py verify --round round2 --compare-reference

# 3) 复算双轮对比与回归检查
python weeks/week14/run_llm.py diff --round1 round1 --round2 round2
```

### 3.2 复核关注点与合并收尾

- [x] 抽查 `questions.md` 15 题表述与 `analysis.md` 归因/文风是否符合团队交付口径
- [x] 复核上述本地验证命令在你的机器上全部通过
- [x] 将 `origin/feat/week14-nl2sql` 合入 `main`（`4611c2d`；原 `origin/feat/week14-schema-context` 已被完整包含）
- [x] 同步更新 `weeks/README.md` 第 14 周索引状态，并将本 Issue 标 `🟢 已解决` 闭环

---

## 4. 解决记录（合入后填写）

- 处理人：DiSod（复核 + 合并）
- 解决时间：2026-12-16
- 状态：🟢 已解决
- 复核记录（在本机实测，`main` 合并前）：
  - `pytest -q weeks/week14/test_week14_tools.py` → **17 passed**（0.51s）
  - `verify --round reference --compare-reference` → 15/15 `EXACT_MATCH` / `STYLE_OK`
  - `verify --round round1 --compare-reference` → 数据 15/15，规范 5/15（与提报一致）
  - `verify --round round2 --compare-reference` → 数据 15/15、规范 15/15
  - `diff --round1 round1 --round2 round2` → `Data 15/15 -> 15/15`、`Style 5/15 -> 15/15`、`improved=[]`、`regressed=[]`
- 合入方式：`git merge --no-ff feat/week14-nl2sql`（`4611c2d`），改动全部在 `weeks/week14/`，未动 `project/sql/`。
