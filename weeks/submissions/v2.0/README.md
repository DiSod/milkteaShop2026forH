# v2.0 · 阶段三交付说明（第 10—13 周）

> 课程《数据库编程与事务处理》。v1.0 把「设计 + 迁移 + 应用」做完了，
> 这一阶段做的是**把业务规则搬进数据库**：存储过程、函数、触发器，外加窗口、递归与事务。
>
> 冻结线（ISSUE-021 §3）：**18 张表不新增**。所有新能力都靠「库内对象」实现，不改表结构。

## 一、这一版交付什么（六件，与 v1.0 同口径）

| # | 交付物 | 落点 | 状态 |
|---|---|---|---|
| 1 | 提交说明 | [`提交说明.md`](提交说明.md)（包入口）+ 本文件（完整版） | ✅ |
| 2 | SQL 代码 | `project/sql/09-programmability/`（3 函数 + 6 过程 + 5 触发器 + `grants.sql` 13 条授权 + 窗口查询）、`project/sql/10-transaction/`（递归、`order_transaction.sql`、`restock_transaction.sql`、整合对账、并发实验 29 个分步脚本） | ✅ |
| 3 | 运行结果 | `result/`（23 个文件：13 组自动采证——重建基线、五套断言、两段事务、整合对账、22 项回归、pytest、环境基线、对象调用取证；7 份手工证据——并发三份、死锁取证、抽样手算、变异测试、直连库负控与干净克隆复现；外加索引 `README.md`、`index.html`、`index.pdf`） | ✅ |
| 4 | 阶段报告 | [`report.md`](report.md) | ✅ 已完成（叙述体，结构对齐 v1.0） |
| 5 | AI 使用记录 | [`ai-log.md`](ai-log.md) | ✅ 14 条记录 / 8 个纠错案例 |
| 6 | 组内分工 | [`contributions.md`](contributions.md) | ✅ 双方均已确认（见 §6 确认记录） |

## 二、与 v1.0 比，多了什么

| 维度 | v1.0（第 8—9 周） | v2.0（第 10—13 周） |
|---|---|---|
| 表 / 字段 / CHECK | 18 / 139 / 49 | **一样**（冻结） |
| 存储过程 | 0 | **6**（`usp_sales_report`、`usp_stock_adjust`、整合时新增 `usp_daily_report`、`usp_complete_order`，以及 P-2 的 `usp_create_order`、`usp_cancel_order`） |
| 函数 | 0 | **3**（2 个标量 + 1 个内联表值） |
| 触发器 | 0 | **5**（2 个流水不可篡改 + 规格类型守卫 + 订单状态机守卫含**完成前四条校验** + **库存审计** `trg_ingredient_qty_audit`） |
| 分析查询 | 0（只有 1 处 `ROW_NUMBER`） | **窗口 6 段 + 递归 3 段**（30 + 15 条断言） |
| 业务事务脚本 | 0（事务在 Python 里） | **2 段 T-SQL**（`order_transaction.sql` 三部分含订单完成事务 / `restock_transaction.sql` 两段） |
| 库内断言 | 16 项回归 | **22 项回归 + 130 条可编程对象断言** |
| 应用层测试 | 46 条 | **161 条**（含 P-2 直调过程的 3 条、不 mock 的直连库 3 条；Stitch 改造新增 96 条） |
| 负控 | 无 | **变异测试 11 条**（注入 11 / 捕获 11 / 盲区 0）+ 断言审计 421 点 + 干净克隆复现 |

## 三、这一版立了什么不变量

| 不变量 | 落点 | 被谁守住 |
|---|---|---|
| 库存结存 = Σ 流水（A6） | 唯一入口 `stock_dao.apply_movement()`；越界由 `trg_ingredient_qty_audit` 补审计流水并自愈 | TC-17、`test-trigger` T19/T20、变异 M04 |
| 流水不可改不可删 | `trg_stock_ledger_immutable`、`trg_points_ledger_immutable` | TC-21、变异 M08 |
| 订单状态单向流转 + 完成前四项校验 | `trg_order_header_state_guard`（51521—51526）、主路径 `usp_complete_order` | `test-trigger` T21—T25、变异 M07 |
| 销售口径四对象一致 | `regression.sql` TC-22 用基表 / 视图 / 函数 / 过程对撞 | TC-22、变异 M11 |
| 权限按岗位最小化 | 22 条逐对象授权 + `grants.sql` 13 条 | TC-15、变异 M06 |

## 四、复现

```powershell
# 1) 从零重建（约 21 秒）：18 表 + 139 字段 + 31 外键 + 49 CHECK + 22 索引 / 6 视图 / 4 角色，外加 3 函数 + 6 过程 + 5 触发器
cd project\sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i 99-rebuild.sql

# 2) 可编程对象断言（130 条）
cd ..\..
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-function.sql   # 22
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-procedure.sql  # 38
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-trigger.sql    # 25
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\09-programmability\test-window.sql     # 30
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\test-recursive.sql      # 15

# 3) 两段业务事务（各自造数、自检、清理）
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\order_transaction.sql
sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i project\sql\10-transaction\restock_transaction.sql

# 4) 回归（22 项）与应用层（161 条）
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
├── 提交说明.md          ← 提交包入口（导航 + 复算命令）
├── README.md            ← 本文件（完整版交付说明）
├── report.md            ← 阶段报告
├── ai-log.md            ← AI 使用记录
├── contributions.md     ← 组内分工
├── capture.ps1          ← 一键采证（重跑全部套件，写 result/）
├── md2docx.py           ← 把四份 md 转成 docx（pandoc + python-docx 后处理）
├── build-result-html.py ← 把 result/ 的 13 个 txt 渲染成一页 HTML
├── result/              ← 运行结果证据（23 份，含 index.html / index.pdf）
├── docx/                ← 四份 Word 版：阶段报告 / 提交说明 / AI 使用记录 / 组内分工
└── 第三阶段作业 胡博锐 何争霖.zip   ← 提交包
```

正文以 Markdown 为准，`docx/` 是按 md 生成的排版稿，改内容只改 md 再重跑 `md2docx.py`。
重跑要先回到仓库根目录，它按相对路径找 `weeks/submissions/v2.0`。

提交包 `第三阶段作业 胡博锐 何争霖.zip`：

| 包内 | 内容 |
|---|---|
| 顶层 | 五份 md（提交说明 / README / report / ai-log / contributions） |
| `result/` | 全部运行结果证据 |
| `code/sql/` | 整库脚本快照 `00-bootstrap` → `11-migration` + `99-rebuild.sql` |
| `code/tests/` | `regression.sql`、`mutation-check.ps1`、断言审计 |
| `code/scripts/` | `capture.ps1`、`build-result-html.py`、`md2docx.py` |
| `docx/` | 四份 Word 版（阶段报告 / 提交说明 / AI 使用记录 / 组内分工） |

解压后进 `code\sql` 直接 `sqlcmd -i 99-rebuild.sql` 即可复挂；改过 md 就重跑 `md2docx.py` 和 `capture.ps1`。

## 六、这一版还没做（如实登记）

> P-2（下单与取消下沉）已于 2026-12-09 合入 `main`（`68ebaf3`），`contributions.md` 也由
> hezhlin5 本人确认（`e142bdf`），原先的头两条已从本清单移出。

1. **收货仍在应用层**：语义与「调整结存」不同（要改采购明细、重算移动加权成本、置单 `ACCEPTED`），
   有意保留（见 ISSUE-024 §2）。
2. **品类树的真实数据仍是平的**：`parent_category_id` 全为 NULL，多级展示靠临时表构造三级树演示；
   不补数据是为了不改 18 表冻结线之外的数据语义。

## 七、交付后的一次界面分支合并（2026-12-22）

`feat/stitch-ui-polish` 已并入 `main`（合并提交 `5fd9554`），改动只在应用层：

- MD3 样式统一；库管台改页签；收银台改多行购物车与内联券选择；KDS 票卡布局。
- 只读页复用同一个数据库会话（`open_session(read_only=True)`，各 service 支持可选 `session`）。
- POST 可恢复错误（校验失败、业务规则不满足）改为 **闪现提示 + 303 返回原页签**，并按同源 Referer 防开放重定向；GET 的 403 / 404 / 405 仍走独立错误页。
- 应用层测试 65 → **161** 条，真 HTTP 冒烟 15 项全通过。

进一步说明见 `report.md` §5.3。
