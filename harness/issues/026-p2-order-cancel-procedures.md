# ISSUE-026: P-2 下单与取消下沉存储过程（`usp_create_order` / `usp_cancel_order` + 升序 `UPDLOCK`）

| 元数据 | 内容 |
|---|---|
| **状态** | 🟢 已解决（2026-12-08 合入 `main` 闭环） |
| **类型** | 架构落地 / 并发安全 / 权限收口 |
| **提报人/Agent** | 何争霖 (hezhlin5) |
| **指派处理** | 核心工程 (hezhlin5) / 文档主编 (DiSod) 复核 |
| **提报日期** | 2026-12-02 |
| **依赖** | [`ISSUE-021`](021-v2.0-scope-and-week11-triggers.md)（§3 #1 裁定）、[`ISSUE-024`](024-week10-integration.md)（§7 遗留） |
| **关联文件** | [`project/sql/09-programmability/procedure.sql`](../../project/sql/09-programmability/procedure.sql)、[`project/sql/09-programmability/grants.sql`](../../project/sql/09-programmability/grants.sql)、[`project/sql/09-programmability/test-procedure.sql`](../../project/sql/09-programmability/test-procedure.sql)、[`project/app/service/ordering.py`](../../project/app/service/ordering.py)、[`project/app/dao/order_dao.py`](../../project/app/dao/order_dao.py) |

---

## 1. 背景与目标

`ISSUE-024` 完成了第 10 周任务⑥的五处库内替换，但下单（`place_order`）与取消（`cancel_order`）仍留在应用层以 `dbo` 身份直连写库。
按 `ISSUE-021 §3 #1` 裁定，本批次在独立特性分支 `feat/week13-p2-order-procedures` 落地 P-2：

1. **库内双过程（`WITH EXECUTE AS OWNER`）**：
   - `dbo.usp_create_order(@member_id, @cashier_id, @coupon_id, @items_json)`：通过 `OPENJSON` 解析明细与加料（严格遵守 **18 张表冻结线**，不新增表或表类型），内部统一执行参数/规格/商品在售与手动停卖（`sale_status` / `is_sold_out`）/加料/券校验，调用 `dbo.fn_discount_amount` 算折扣，**按 `ingredient_id` 升序加 `WITH (UPDLOCK, ROWLOCK)`** 扣料防超卖防死锁，写订单头/明细/加料/`SALES_USE` 流水/会员积分并核销券，返回单结果集。
   - `dbo.usp_cancel_order(@order_id, @member_id)`：锁订单头校验存在/待制作/归属，置 `CANCELLED`、退券置 `UNUSED`、**按 `ingredient_id` 升序加 `WITH (UPDLOCK, ROWLOCK)`** 回冲结存写 `CANCEL_BACK`、校验会员余额后写 `REVOKE` 扣回积分，返回单结果集。
2. **业务设计边界确认（手动停卖机制）**：
   - 库存保持单层结存（不分备料层级）；实际备料用空时由店员通过手动停卖（商品 `sale_status = 'SOLD_OUT'` 或原料 `is_sold_out = 1`）控制停售。
   - `usp_create_order` 严格拦截手动停卖商品与原料，同时拦截结存不足（防止负库存），**不自动改写手动停卖标记**。
3. **权限收口（消除应用层 `dbo` 直连下单/取消）**：
   - `09-programmability/grants.sql` 授予 `role_cashier`、`role_manager` 对 `usp_create_order` 与 `usp_cancel_order` 的 `EXECUTE`（授权总数 `8 → 12`，同步更新 `regression.sql` TC-15）。
   - 应用层 `place_order` / `cancel_order` 改由受限角色会话（`usr_test_cashier` / `usr_test_manager`）直接调用存储过程。
4. **验证与门禁**：
   - 正反例与受限角色直调断言**追加至 `project/sql/09-programmability/test-procedure.sql`**；
   - 跑通全量门禁：`99-rebuild.sql` + 全部 `test-*.sql` + `tx1—tx4` + `regression.sql`（21/21）+ `pytest`（58+ passed）+ 并发调用防超卖/零死锁验证。

---

## 2. DiSod 复核关注点（沿用 ISSUE-021 约定）

- [x] 加锁顺序全链一致（下单扣料与取消回冲均按 `ingredient_id` 升序加 `UPDLOCK, ROWLOCK`）
- [x] 保持 `SET XACT_ABORT ON`、`SET QUOTED_IDENTIFIER ON` 与 `TRY/CATCH` 事务回滚，失败后库存/积分/券零留痕
- [x] 受限角色（`usr_test_cashier` / `usr_test_manager`）可完成下单与取消，且无法绕过过程直写底层流水表
- [x] 18 张表结构、现有 HTTP 状态码（400/403/404/409）与返回契约 100% 兼容

---

## 3. 解决记录（完成后填写）

- 处理人：hezhlin5（开发 `96bd7e8` + 合并前审查微修与合入 `main`）+ DiSod（合入验证 `21da8a3`）
- 解决时间：开发 2026-12-02；合入验证与正式合入 `main` 2026-12-08
- 状态：🟢 已解决。`feat/week13-p2-merge` 已通过三方合并合入 `main`，并经本机全量门禁复验通过。
- 变更说明与 commit 引用：见 §4 与 §5

---

## 4. 合入验证记录（DiSod，2026-12-08）

分支 `feat/week13-p2-order-procedures`（`96bd7e8`，1 个提交、10 文件 +1446/−294）落后 `main` 19 个提交（期间 main 上线了完成事务 `usp_complete_order`、库存审计触发器 `trg_ingredient_qty_audit` 等）。为不打扰 main，合并实验在本地分支 `feat/week13-p2-merge` 上做，**main 与远端均未改动**。

### 4.1 四处冲突与解决

| 文件 | 冲突原因 | 解决方式 |
| --- | --- | --- |
| `project/app/service/ordering.py` | 分支把下单/取消整体改成调存储过程；main 侧同一段被加了券核销与审计豁免标记 | 整份取分支版（main 侧的 Python 下单/取消逻辑已由过程取代） |
| `project/sql/09-programmability/procedure.sql` | main 4 个过程 / 分支 5 个过程 | main 前 4 个过程原样保留（含 `usp_complete_order`）+ 分支的 `usp_create_order` / `usp_cancel_order`，块注释重编为 5./6.，收尾 PRINT 改「六个存储过程」，全文 **1020 行** |
| `project/sql/09-programmability/test-procedure.sql` | main 26 条用例 / 分支 34 条用例 | 一二节与用例 23—26（完成事务）取 main，P-2 用例重编为 **27—38**，总数断言改 **38**；末尾补一段「只显示 seq > 22」的明细表，避免 23—38 号用例结果被埋在中段 |
| `project/sql/99-rebuild.sql` | 收尾文案仍是「三个存储过程」 | 改为「六个存储过程」 |

`regression.sql`（权限计数 83/29→85/31、21/14→23/16、9/8→10/9）与 `grants.sql`（程序对象授权 8→13 条，含两个新过程的 EXECUTE）为 Git 自动合并，内容与分支一致。

### 4.2 合入后暴露的两个真问题（均已修）

1. **审计触发器重复记账（根因与此前 `tx1` 多出 5 条审计流水同一现象）**：`usp_create_order` / `usp_cancel_order` 是「先 `UPDATE` 结存、后 `INSERT` 流水」，`trg_ingredient_qty_audit` 在 UPDATE 语句结束时就看到 `qty_on_hand ≠ Σ流水`，于是补一条 `MANUAL` 审计流水；随后过程再插 `SALES_USE` / `CANCEL_BACK`，同一笔变动被记两次 → 用例 38「测后零漂移」失败（流水 +14、6 个原料漂移）。**修法**：两个过程在 `BEGIN TRANSACTION` 后显式 `EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;`，`COMMIT` 后与 `CATCH` 内清 NULL —— 与 `usp_stock_adjust` 同一写法。这也解释了此前"按语句顺序约定"为何不可靠：**过程内部同样是先改结存后写流水**。
2. **订单号序列取值被脏数据打断**：`usp_create_order` 用 `MAX(CAST(RIGHT(order_no, 4) AS INT))` 取当日流水号，测试残留的 `PROC-TEST-COMPLETE` 让 `RIGHT(...,4)='LETE'` 触发 **245 类型转换错误**（在 `INSERT ... EXEC` 下还表现为 **3915 不能在 INSERT-EXEC 内 ROLLBACK**）。修法：改 `MAX(TRY_CAST(RIGHT(order_no, 4) AS INT))`，并在测试清理段补回漏掉的 `DELETE FROM dbo.tbl_order_header WHERE order_id IN (@po1,@po2,@po3);`。

另：用例 30「库存不足拦截」直接把结存清零造夹具，属测试注入而非业务写入，同样显式声明 `skip_qty_audit`，否则会留下审计流水。

### 4.3 门禁结果（干净 `99-rebuild` 后逐套件实跑）

| 套件 | 结果 |
| --- | --- |
| `test-function.sql` | 22/22 |
| `test-procedure.sql` | **38/38**（26 + 12） |
| `test-trigger.sql` | 25/25 |
| `test-window.sql` | 30/30 |
| `test-recursive.sql` | 15/15 |
| `order_transaction.sql` | exit 0（提交 / 回滚 / 完成事务三段全 PASS） |
| `restock_transaction.sql` | exit 0（TX3 / TX4 均 PASS，流水 13851 条、漂移 0） |
| `regression.sql` | 22/22 |
| `pytest`（`project/app`） | **65 passed**（main 58 + 分支 7 条 `test_p2_order_procedures.py`） |

重建终态仍为 **18 表 / 139 字段 / 31 外键 / 49 CHECK / 22 索引 / 6 视图 / 4 角色**，程序对象授权 13 条。

---

## 5. 合并前审查微修与后续交接（hezhlin5，2026-12-08）

合并前经独立深度审查（无阻塞漏洞），顺手落地 5 处零契约破坏的微修：

1. `procedure.sql`（`usp_create_order` / `usp_cancel_order`）：退出与 `CATCH` 改为保存并恢复外层 `SESSION_CONTEXT(N'skip_qty_audit')`，避免覆盖调用方已设标记；
2. `procedure.sql`（`usp_create_order`）：核销券校验补 `t.is_active = 1`，与 `fn_discount_amount` 口径一致；
3. `procedure.sql`（`usp_cancel_order`）：归属校验（`51442` / 403）前置到状态校验（`51448` / 409）之前，避免跨会员探测他人订单状态；
4. `procedure.sql`（`usp_cancel_order`）：`@coupon_released` 改按 `@@ROWCOUNT = 1` 赋值；
5. `regression.sql` 头注释基线锚点同步为 `85 / 31 条授权，3 函数 / 6 过程`。

后续交接（DiSod 认领的 `COLLABORATION.md` P0-3）：

- 同步 `weeks/submissions/v2.0/README.md §六`、`project/docs/programmability.md`、报告 `§2.8/§5.2`；
- 刷新证据时留意两处新增漂移：`weeks/submissions/v2.0/capture.ps1` 第 45 行标签 `pytest（62 条）`（合入后实测用例数已增）以及 `project/tests/object-calls.sql` 尚未覆盖新增的 `usp_create_order` / `usp_cancel_order`；
- 已知非阻塞边界留档：受限角色 `role_cashier` 同时承载会员与收银会话，库层尚未通过独立包装过程强制会员仅能取消本人订单（目前由应用层 `routes_member.py` 传入会话 `member_id` 守卫）。
