# 第 14 周 · 自然语言转 SQL

目标：拿 12—15 个业务问题，让模型写 SQL，**人工核对 → 归纳错误 → 改提示模板 → 重新生成**，
最后给出两轮对比的统计。

## 一、本周要交的五样东西

| # | 交付物 | 状态 | 落点 |
|---|---|---|---|
| 1 | 模式上下文（表 / 字段 / 主外键 / 口径 / SQL Server 版本） | ✅ 已完成 | `schema-context.md`（由 `build_schema_context.py` 从实库生成） |
| 2 | 问题清单（12—15 个，含预期业务含义或核对方法） | ⏳ | 拟 `questions.md` |
| 3 | 初版提示模板 + 优化版提示模板 | ⏳ | 拟 `prompt-v1.md` / `prompt-v2.md` |
| 4 | 调用脚本 + 首轮 / 第二轮 SQL + 运行配置 | ⏳ | 拟 `run_llm.py`、`sql/round1/`、`sql/round2/` |
| 5 | 逐题分析表（SQL / 人工修改 / 执行结果 / 是否正确 / 问题类型） | ⏳ | 拟 `analysis.md` |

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

## 五、待办

- [ ] 写 `questions.md`：12—15 题，由浅到深，每题带核对方法
- [ ] 写 `prompt-v1.md`：初版提示模板（含「只用给定模式、只出 SELECT、SQL Server 语法」约束）
- [ ] 写 `run_llm.py`：读 `schema-context.md` + `questions.md`，逐题调用模型，把原始 SQL 落盘
- [ ] 人工核对首轮 SQL → 归纳问题类型 → 写 `prompt-v2.md`
- [ ] 跑第二轮 → 写 `analysis.md`（两轮对比表 + 正确数统计 + 「首轮对、改后错」的题）
