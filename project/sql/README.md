# sql · SQL 脚本

按 **数字前缀顺序**执行。目录名即执行顺序，无需额外文档。

## 执行顺序

| 序号 | 目录 | 内容 | 阶段 | 状态 |
|---|---|---|---|---|
| 00 | `00-bootstrap/` | 建库（排序规则 / 兼容级别 / 恢复模式） | 第 3 周 | ✅ |
| 01 | `01-schema/` | DDL 建表（17 张表 / 132 字段） | 第 3 周 | ✅ |
| 02 | `02-constraints/` | 候选码 17 / CHECK 43 / 外键 30（**v0.1 口径**；加第 6—7 周迁移后全库 18 / 48 / 31） | 第 4 周 | ✅ |
| 03 | `03-indexes/` | 索引（21 个） | 第 4 周 | ✅ |
| 04 | `04-seed/` | 种子数据装载 | 第 3 周 | ✅ |
| 05 | `05-dml/` | CRUD 示例（含 5 个负例） | 第 3 周 | ✅ |
| 06 | `06-query/` | 多表连接查询（4 组多表穿透与台账自洽审计） | 第 4 周 | ✅ |
| 07 | `07-view/` | 统计视图（5 个核心业务统计与全景视图） | 第 4 周 | ✅ |
| 08 | `08-security/` | 角色与权限（4 岗位 RBAC 与负例拦截） | 第 4 周 | ✅ |
| 09 | `09-programmability/` | 3 函数 + 6 过程 + 5 触发器 + `grants.sql`（13 条程序对象授权） | 第 10—11 周 | ✅ |
| 10 | `10-transaction/` | 递归查询 + 四段事务脚本 + 并发实验 + 整合对账脚本 | 第 12—13 周 | ✅ |
| 11 | `11-migration/` | 模式演进与规范化重构（七段，接入 99-rebuild 并支持独立重放） | 第 6—9 周 | ✅ |
| 12 | `12-dataset/` | 销量特征数据集 `tbl_feature_dataset` + 构建记录 `dataset_meta`（在**历史库 `milktea_shop_history`** 上执行，不接入 99-rebuild） | 第 15 周 | ✅ |
| 13 | `13-prediction/` | 预测四表建表 + 补货过程与反馈表（`00` / `03-replenish.sql`，**接入 99-rebuild**）+ 只读复核脚本（`01-verify-prediction.sql` 15 项断言、`02-prediction-interval.sql` 6 项自检、`04-test-replenish.sql` 27 条断言、`05-service-level.sql` 服务水平 5 项自检、`06-preview-risk.sql` 补货预演与缺货风险函数、`07-test-preview-risk.sql` 9 项自检；在主库 `milktea_shop` 执行） | 第 16—17 周 | ✅ |
| 99 | `99-rebuild.sql` | **一键重建入口** | — | ✅ **全链路可跑**（00—04, 07, 08, 09, 13） |

## 怎么跑

```powershell
# 全库重建（唯一入口）—— ⚠️ 必须先 cd 到 project\sql
cd project\sql
sqlcmd -S .\SQLEXPRESS -E -C -f 65001 -i 99-rebuild.sql
```

> ⚠️ **`99-rebuild.sql` 里用的是 sqlcmd 的 `:r` 指令，它相对【当前工作目录】解析，不是相对脚本目录。**
> 从仓库根直接跑会报"找不到 `.\00-bootstrap\...`"。
>
> **12 与 13 的跑法不同**：`12` 在历史库上跑（`-d milktea_shop_history`），**不接入 99-rebuild**；
> `13` 在主库上跑（`-d milktea_shop`），其中 `00` 建表与 `03` 补货对象**已接入 99-rebuild**，
> `01 / 02 / 04` 是只读复核与测试脚本，按需单独执行。
> 注意：`99-rebuild` 会清掉预测数据，重建后需重跑 `weeks/week16/train_predict.py` 才能演示补货闭环。

| 项 | 值 |
|---|---|
| 实例 | `.\SQLEXPRESS`（本机 Express 默认实例） |
| 认证 | `-E`（Windows 集成认证） |
| 库名 | `milktea_shop` |
| 排序规则 / 兼容级别 | `Chinese_PRC_CI_AS` / **160**（SQL Server 2022） |

## 规矩

1. 脚本命名：全小写，`-` 连接，如 `create-tables.sql`
2. 每个脚本头部写明：用途、依赖的前置脚本、作者、日期
3. 脚本必须**可重复执行**（幂等），或显式声明不可重跑
4. 新增脚本后，在上表登记
5. ⚠️ **含中文的 `.sql` 必须存为「UTF-8 带 BOM」** —— 否则 `sqlcmd` 会**静默失效**
   （无报错，但一行都不生效）。详见 [`02-sql-style.md`](../../harness/conventions/02-sql-style.md) §9
   · **备选（不改文件）**：运行时加 `-f 65001` 显式指定输入编码
     `sqlcmd -S .\SQLEXPRESS -E -f 65001 -i 99-rebuild.sql`
6. ⚠️ **日志前缀用 `【建库】` 而不是 `[建库]`** —— `sqlcmd` 会吃掉半角方括号

编写风格见 `harness/conventions/02-sql-style.md`。
