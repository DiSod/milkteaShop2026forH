# ISSUE-026: P-2 下单与取消下沉存储过程（`usp_create_order` / `usp_cancel_order` + 升序 `UPDLOCK`）

| 元数据 | 内容 |
|---|---|
| **状态** | 🟡 进行中（分支 `feat/week13-p2-order-procedures` 开发中） |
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

- [ ] 加锁顺序全链一致（下单扣料与取消回冲均按 `ingredient_id` 升序加 `UPDLOCK, ROWLOCK`）
- [ ] 保持 `SET XACT_ABORT ON`、`SET QUOTED_IDENTIFIER ON` 与 `TRY/CATCH` 事务回滚，失败后库存/积分/券零留痕
- [ ] 受限角色（`usr_test_cashier` / `usr_test_manager`）可完成下单与取消，且无法绕过过程直写底层流水表
- [ ] 18 张表结构、现有 HTTP 状态码（400/403/404/409）与返回契约 100% 兼容

---

## 3. 解决记录（完成后填写）

- 处理人：⏳（开发中，分支 `feat/week13-p2-order-procedures`）
- 解决时间：⏳
- 变更说明与 commit 引用：待分支跑绿全量门禁后补充
