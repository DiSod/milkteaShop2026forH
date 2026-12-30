# weeks · 过程域

17 周的过程记录与阶段提交。

## 放什么 / 不放什么

| ✅ 放这里 | ❌ 不放这里 |
|---|---|
| 每周的产出：周报、探索脚本、设计草稿 | 最终版 SQL（→ `project/sql/`） |
| 周次索引与进度 | 完整业务文档（→ `project/docs/`） |
| 阶段提交快照（`submissions/`） | 规范与 AI 记录（→ `harness/`） |

## 核心规矩：草稿 → 正式 的升级路径

```
weeks/weekNN/ 草稿脚本
      │  验证通过、纳入正式流程
      ▼
project/sql/NN-xxx/ 正式脚本
      │
      ▼
在 weeks/weekNN/README.md 留一行：
      "本周产出的 xxx.sql 已并入 project/sql/01-schema/"
```

> 保留过程痕迹，同时避免出现两份各自演化的 SQL。

## 周次索引

> 目录按需创建（当前 `week01/` — `week07/` 与合并的 `week08-09/`），索引表先行，便于查看全局进度。
> 状态：✅ 已完成　🔄 进行中　⬜ 未开始

| 周次 | 理论内容 | 当周产出 | 状态 | 目录 |
|---|---|---|---|---|
| 1 | 数据库系统概述与业务需求分析 | 业务流程、角色与职能清单、数据边界清单 | ✅ | [`week01/`](week01/) |
| 2 | ch2 关系、属性、码、模式 | 表清单（**17 张**）、字段字典（132 字段）、码标注（30 外码）、样例元组 | ✅ | [`week02/`](week02/) |
| 3 | ch3 DDL 与数据修改 | 建库 / 建表（17 张）/ 约束 / 索引 / 种子数据 / **CRUD 演示**，一键重建实测 17 秒跑通 | ✅ | [`week03/`](week03/) |
| 4 | ch4 连接、视图、完整性、授权 | 5 业务视图 + 4 组深度查询 + 4 岗位 RBAC 与负例拦截，一键重建 17 秒闭环 | ✅ | [`week04/`](week04/) |
| 5 | ch6 ER 模型 | **ER 图、业务规则与映射清单、v0.1 问题清单**；兼**阶段一 v0.1 交付**（交接见 [`week05/README.md`](week05/README.md)） | ✅ | [`week05/`](week05/) → `project/docs/` |
| 6 | ch7 函数依赖与规范化 | 依赖分析、分解方案、`migration.sql`、回归测试 | ✅ | [`week06/`](week06/) → `project/docs/normalization.md`、`project/sql/11-migration/` |
| 7 | ch8 应用开发（一） | 选型定案（Flask 三层）→ 连接配置 / DAO / 登录 / 基础 CRUD 界面落地；四岗位工作台、登录凭据迁移、全员 MD3 界面 | ✅ | [`week07/`](week07/) → `project/app/` |
| 8 | ch8 应用开发（二） | 可运行应用（当周 20 条路由 / 13 个模板；当前 21 / 14）、测试脚本（**当周 46 条 pytest + 16 项库回归**；当前 58 / 21）、[操作手册](../project/docs/manual.md) | ✅ | [`week08-09/`](week08-09/) → `project/app/` + `project/tests/` + `project/docs/manual.md` |
| 9 | ch8 应用开发（二·续） | 角色界面（四个岗位工作台 + 顾客 4 页）、**订单取消（仅「待制作」）**、集成测试与证据归档（37 图 `result/`） | ✅ | [`week08-09/`](week08-09/) → `weeks/submissions/v1.0/` |
| 10 | ch9 存储过程与函数 | **阶段二提交 v1.0** + 展示；同时开工第三阶段：3 函数 + 3 过程 + 44 条正反例，任务⑥ 整合完成 | ✅ | `weeks/submissions/v1.0/`、[`week10/`](week10/README.md) |
| 11 | ch10 触发器与窗口函数 | 4 个集合级触发器（流水不可篡改 ×2 / 规格类型守卫 / 订单状态机守卫）+ 三窗口查询 + 30 条断言 | ✅ | [`week12/`](week12/README.md) → `project/sql/09-programmability/` |
| 12 | ch11 递归查询与业务事务 | 递归三段（日期补零 / 断档识别 / 临时表多级品类树）+ 四段事务脚本（订单提交回滚 / 补货提交回滚） | ✅ | [`week12/`](week12/README.md) → `project/sql/10-transaction/` |
| 13 | ch12 并发控制 | 双会话实验：锁等待（13/15）/ 脏读 / 不可重复读 / 幻读 / TOCTOU / 超卖（最终 4）/ 死锁 1205 与升序加锁零死锁；分会话逐步脚本 29 个 | ✅ | [`week13/`](week13/README.md) · `result/concurrency-experiments.txt` · `result/concurrency-extra-experiments.txt` |
| 14 | 自然语言转 SQL | **阶段三提交 v2.0** + 展示；第四阶段开工：模式上下文 + 15 题两轮实测（数据 15/15、规范 5/15→15/15、0 回归） | ✅ | [`week14/`](week14/README.md) · `weeks/submissions/v2.0/` |
| 15 | 销量数据集构造 | 365 天历史库 `milktea_shop_history`（含 7 类法定节日差异）+ `feature_dataset.sql` + 特征数据集 10,585 行（含 `lag_14` / `rolling_7_std` / 节前节后标记）+ 训练/测试集 CSV + 17 项质量检查 + `dataset_meta` 指纹 + 异常与零销量说明 | ✅ | [`week15/`](week15/README.md) |
| 16 | 简单线性回归预测 | 按商品一条 OLS 的 `train_predict.py`（6 特征）+ 主库四张预测表 `prediction_run / prediction_model / prediction_result / prediction_replenish`；测试集 2,610 行 WAPE 0.2755（基线 0.4014）、次日 2026-10-01 预测 461 杯、补货建议 5 种原料；**SQL 独立复算 15 项断言、消融对比 A—E、6 折滚动回测（WAPE 0.2826）、预测区间与安全库存对照（6 项自检）** | ✅ | [`week16/`](week16/README.md) |
| 17 | 预测驱动的补货闭环 | 用最新预测替换人工模拟值、`usp_replenish_from_prediction` 补货过程 + 反馈表 `replenish_feedback`、补货事务改为预测驱动（提交/回滚两部分）、Web 店长台接入、27 条 SQL 断言 | 🟡 | [`week17/`](week17/README.md) |
| 18 | — | **阶段四提交 v3.0** + 展示（第 17 周） | ⬜ | — |

## 子目录

| 目录 | 用途 |
|---|---|
| `weekNN/` | 每周产出（按需创建） |
| `submissions/` | 四次阶段提交的快照归档 |
