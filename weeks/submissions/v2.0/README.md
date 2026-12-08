# v2.0 · 阶段三交付说明（第 10—13 周）

> 课程《数据库编程与事务处理》。v1.0 把「设计 + 迁移 + 应用」做完了，
> 这一阶段做的是**把业务规则搬进数据库**：存储过程、函数、触发器，外加窗口、递归与事务。
>
> 冻结线（ISSUE-021 §3）：**18 张表不新增**。所有新能力都靠「库内对象」实现，不改表结构。

## 一、这一版交付什么（六件，与 v1.0 同口径）

| # | 交付物 | 落点 | 状态 |
|---|---|---|---|
| 1 | 提交说明 | 本文件 | ✅ |
| 2 | SQL 代码 | `project/sql/09-programmability/`（3 函数 + 4 过程 + 5 触发器 + `grants.sql` + 窗口查询）、`project/sql/10-transaction/`（递归、`order_transaction.sql`、`restock_transaction.sql`、整合对账、并发实验 29 个分步脚本） | ✅ |
| 3 | 运行结果 | `result/`（8 份原始输出：五套断言、两段事务、整合对账、并发三份、抽样手算、变异测试、直连库负控、干净克隆复现） | ✅ |
| 4 | 阶段报告 | [`report.md`](report.md) | ✅ 已完成（18 处 TODO 全部填实） |
| 5 | AI 使用记录 | [`ai-log.md`](ai-log.md) | ✅ 14 条记录 / 8 个纠错案例 |
| 6 | 组内分工 | [`contributions.md`](contributions.md) | 🟡 DiSod 已定稿；hezhlin5 部分待确认 |

## 二、与 v1.0 比，多了什么

| 维度 | v1.0（第 8—9 周） | v2.0（第 10—13 周） |
|---|---|---|
| 表 / 字段 / CHECK | 18 / 139 / 49 | **一样**（冻结） |
| 存储过程 | 0 | **4**（`usp_sales_report`、`usp_stock_adjust`、整合时新增 `usp_daily_report`、`usp_complete_order`） |
| 函数 | 0 | **3**（2 个标量 + 1 个内联表值） |
| 触发器 | 0 | **5**（2 个流水不可篡改 + 规格类型守卫 + 订单状态机守卫含**完成前四条校验** + **库存审计** `trg_ingredient_qty_audit`） |
| 分析查询 | 0（只有 1 处 `ROW_NUMBER`） | **窗口 6 段 + 递归 3 段**（30 + 15 条断言） |
| 业务事务脚本 | 0（事务在 Python 里） | **2 段 T-SQL**（`order_transaction.sql` 三部分含订单完成事务 / `restock_transaction.sql` 两段） |
| 库内断言 | 16 项回归 | **22 项回归 + 118 条可编程对象断言** |
| 应用层测试 | 46 条 | **62 条**（含 3 条不 mock 的直连库用例） |
| 负控 | 无 | **变异测试 11 条**（注入 11 / 捕获 11 / 盲区 0）+ 断言审计 421 点 + 干净克隆复现 |

## 三、这一版立了什么不变量

| 不变量 | 落点 | 被谁守住 |
|---|---|---|
| 库存结存 = Σ 流水（A6） | 唯一入口 `stock_dao.apply_movement()`；越界由 `trg_ingredient_qty_audit` 补审计流水并自愈 | TC-17、`test-trigger` T19/T20、变异 M04 |
| 流水不可改不可删 | `trg_stock_ledger_immutable`、`trg_points_ledger_immutable` | TC-21、变异 M08 |
| 订单状态单向流转 + 完成前四项校验 | `trg_order_header_state_guard`（51521—51526）、主路径 `usp_complete_order` | `test-trigger` T21—T25、变异 M07 |
| 销售口径四对象一致 | `regression.sql` TC-22 用基表 / 视图 / 函数 / 过程对撞 | TC-22、变异 M11 |
| 权限按岗位最小化 | 22 条逐对象授权 + `grants.sql` 8 条 | TC-15、变异 M06 |

## 四、复现

```powershell
# 1) 从零重建（约 21 秒）：18 表 + 139 字段 + 31 外键 + 49 CHECK + 22 索引 / 6 视图 / 4 角色，外加 3 函数 + 4 过程 + 5 触发器
cd project\sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i 99-rebuild.sql

# 2) 可编程对象断言（118 条）
cd ..\..
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-function.sql   # 22
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-procedure.sql  # 26
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-trigger.sql    # 25
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-window.sql     # 30
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\test-recursive.sql      # 15

# 3) 两段业务事务（各自造数、自检、清理）
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\order_transaction.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\restock_transaction.sql

# 4) 回归（22 项）与应用层（62 条）
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\tests\regression.sql
cd project\app; python -m pytest -q
```

**一键采证**：`powershell -File weeks\submissions\v2.0\capture.ps1`
会把上面全部套件跑一遍，输出落到 `result/`（见 `result/README.md` 的清单与时间戳）。

`99-rebuild.sql` 里挂的是**对象**（`09-programmability/{function,procedure,trigger}.sql`）；
`test-*.sql`、`window_query.sql`、`recursive_query.sql`、两段事务脚本、`recon-integration.sql` 都是**查询与断言**，不进重建，重建后直接跑。

## 五、目录与提交包

```
weeks/submissions/v2.0/
├── README.md            ← 本文件
├── report.md            ← 阶段报告
├── ai-log.md            ← AI 使用记录
├── contributions.md     ← 组内分工
├── capture.ps1          ← 一键采证（重跑全部套件，写 result/）
├── md2docx.py           ← Markdown → DOCX（pandoc + python-docx 后处理）
├── result/              ← 运行结果证据（19 份）
├── docx/                ← 四份 DOCX
└── 第三阶段作业 胡博锐 何争霖.zip   ← 提交包
```

四份 DOCX（Word 统计）：阶段报告 **21 页**、提交说明 **5 页**、AI 使用记录 **10 页**、组内分工 **6 页**。

提交包 `第三阶段作业 胡博锐 何争霖.zip`（104 项，0.58 MB）：

| 包内 | 内容 |
|---|---|
| 顶层 | 四份 md（README / report / ai-log / contributions） |
| `docx/` | 四份 docx |
| `result/` | 全部运行结果证据 |
| `code/sql/` | 整库脚本快照 `00-bootstrap` → `11-migration` + `99-rebuild.sql` |
| `code/tests/` | `regression.sql`、`mutation-check.ps1`、断言审计 |
| `code/scripts/` | `capture.ps1`、`md2docx.py` |

解压后进 `code\sql` 直接 `sqlcmd -i 99-rebuild.sql` 即可复挂；改过 md 就重跑 `python md2docx.py` 再重新打包。

代码在 `project/sql/09-programmability/` 与 `project/sql/10-transaction/`，
报告里引用的数字都能用第四节第 1—4 步重算。

## 六、这一版还没做（如实登记）

1. **`contributions.md` 的 hezhlin5 部分待本人确认**（当前是按提交记录整理的观察稿，见其 §4）。
2. **P-2 下单与取消下沉未合**：在分支 `feat/week13-p2-order-procedures` 上开发（ISSUE-026），
   `main` 上 `ordering.py` 仍走应用层事务；合入后才会调 `usp_create_order` / `usp_cancel_order`。
3. **收货仍在应用层**：语义与「调整结存」不同（要改采购明细、重算移动加权成本、置单 `ACCEPTED`），
   有意保留（见 ISSUE-024 §2）。
4. **品类树的真实数据仍是平的**：`parent_category_id` 全为 NULL，多级展示靠临时表构造三级树演示；
   不补数据是为了不改 18 表冻结线之外的数据语义。
