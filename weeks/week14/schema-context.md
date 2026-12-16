# 数据库模式上下文 · milktea_shop

> 用途：第 14 周「自然语言 → SQL」时，把这份文件原样粘进提示词。
> 生成方式：由 `weeks/week14/build_schema_context.py` 从实库读出，生成时间 2026-12-14 21:59。
> 环境：Microsoft SQL Server 2022 (RTM) - 16.0.1000.6 (X64)，数据库 `milktea_shop`，排序规则 `Chinese_PRC_CI_AS`。
> 已删除敏感列（`tbl_employee.password_hash`、`tbl_member.password_hash`），未提供真实手机号、交易流水号样例。

## 一、业务口径（先读这一段）

### 1. 订单状态怎么理解

一张订单从下单到结束可能是：

```
PENDING 待制作 → MAKING 制作中 → READY 待取 → COMPLETED 已完成
PENDING → CANCELLED 已取消（只有待制作才能取消）
已支付但顾客没取 → ABANDONED（弃单）
```

`pay_status` 和 `order_status` 是两条线：**能否算钱看 `pay_status`，是否完成看 `order_status`**。

### 2. 销售额口径（最容易算错，写题时必须说明）

**本组主口径（记作 D 口径）**：

```sql
SUM(amount_paid) WHERE pay_status = 'SUCCESS' AND order_status <> 'CANCELLED'
```

为什么必须带这两个条件：
- `pay_status` 要等于 `SUCCESS`：失败单没有收到钱；
- `order_status` 要排除 `CANCELLED`：取消单的 `amount_paid` 是**退款前原值**，实际已经退钱；
- `ABANDONED`（已付款未取）**要算进销售额**——钱收到了；
- 库里还并存着其他口径（比如视图里有不加状态过滤的金额列），**不要擅自选一个，按题目给的筛选条件写**。

常用拆分口径：
- 按天：`GROUP BY business_date`；
- 按类别：明细 → 商品 → 类别；
- 杯数：`SUM(tbl_order_detail.qty)`（一份商品一行明细）；
- 订单数：`COUNT(DISTINCT order_id)`。

### 3. 金额恒等式（用来自检 SQL 对不对）

- `subtotal = qty × unit_price + Σ(加料 qty × unit_extra_price)`
- `amount_due = Σ subtotal − discount_amount`
- 折扣规则：券面额 / 满减（满 30 减 3、满 50 减 8）/ 会员减 1 元，**三者取最优、不叠加**，且不超过订单金额。

### 4. 库存口径

- 当前结存 `tbl_ingredient.qty_on_hand` = 该原料 `tbl_stock_ledger.qty` 的**总和**；
- `ledger_type` 正负：`PURCHASE_IN` 正、`CANCEL_BACK` 正、`LOSS` 负、`SALES_USE` 负；
- 报损只写负的 `LOSS` 流水；
- 取消（CANCELLED）单：历史数据**未回冲**原料；第 9 周后的新取消单会写 `CANCEL_BACK`。`ABANDONED` 照常耗用。

### 5. 积分口径

- 1 元实付 = 1 积分；该会员 `points_balance` = 其 `tbl_points_ledger.point_change` 之和；
- 取消订单用 `REVOKE` 扣回；兑换券用 `REDEEM` 扣减。

### 6. 日期与时间

- `business_date` 是营业日（= 下单日期），做按天统计优先用它；
- 时间字段都是 `datetime2`；日期参数用 `'YYYY-MM-DD'` 字符串即可隐式转换；
- 本库当前订单数据范围：**2026-09-17 ~ 2026-09-23**（共 7 天）。

## 二、表清单

| 表名 | 行数 | 一句话说明 |
|---|---:|---|
| `tbl_coupon` | 30 | 券实例。一个会员持有一张券，有有效期和使用状态。 |
| `tbl_coupon_template` | 2 | 券模板。定义一种券的面额、门槛、来源。 |
| `tbl_employee` | 5 | 员工档案。岗位决定系统角色（店长/收银/制作/库管）。 |
| `tbl_ingredient` | 60 | 原料档案。qty_on_hand 是当前结存，等于该原料全部库存流水之和。 |
| `tbl_member` | 80 | 会员档案。会员号、手机号都能唯一标识一个会员；积分余额是冗余字段。 |
| `tbl_order_detail` | 2,629 | 订单明细。一行 = 订单里一个商品（含杯型/甜度/冰度），qty 是杯数。 |
| `tbl_order_detail_topping` | 614 | 订单明细的加料明细。一行 = 某条明细里加的一种料及份数。 |
| `tbl_order_header` | 1,963 | 订单头。一行 = 一张订单，含金额、支付状态、订单状态。 |
| `tbl_points_ledger` | 1,259 | 积分流水。只增不改。正数加分、负数扣分。按会员求和 = 积分余额。 |
| `tbl_product` | 30 | 商品（饮品）。30 个商品，在售/停用用 product_status 区分，不物理删除。 |
| `tbl_product_category` | 5 | 商品类别。当前是一级分类（parent_category_id 全为 NULL），表结构支持多级。 |
| `tbl_purchase_order` | 8 | 采购单头。一张采购单 = 向一个供应商订一批原料。 |
| `tbl_purchase_order_detail` | 21 | 采购单明细。每行一种原料的订购量与实收量。 |
| `tbl_recipe` | 492 | 配方：某商品 + 某杯型（+ 某甜度）需要哪些原料、各多少。 |
| `tbl_spec_option` | 11 | 规格选项：杯型、甜度、冰度三类。杯型可加价，甜度、冰度加价为 0。 |
| `tbl_stock_ledger` | 13,851 | 库存流水。只增不改。qty 带符号：入库为正、出库为负。按原料求和 = 当前结存。 |
| `tbl_supplier` | 3 | 供应商档案。 |
| `tbl_topping` | 4 | 加料（珍珠、椰果…）。每种加料对应一种原料，按份加价。 |

## 三、表结构

### `tbl_coupon` — 券实例。一个会员持有一张券，有有效期和使用状态。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `coupon_id` | int | 否 | PK | 券主码 |
| `coupon_code` | varchar(20) | 否 |  | 券码，唯一，形如 CPDEF000001 |
| `member_id` | int | 否 | FK | 所属会员，外键 → tbl_member |
| `valid_from` | datetime2 | 否 |  | 生效时间 |
| `valid_to` | datetime2 | 否 |  | 失效时间，> valid_from |
| `status` | varchar(8) | 否 |  | 状态：UNUSED 未用 / USED 已用 / EXPIRED 已过期。已用时 used_time 必须非空，否则必须为 NULL |
| `used_time` | datetime2 | 是 |  | 使用时间，status='USED' 时必填 |
| `template_id` | int | 否 | FK | 券模板，外键 → tbl_coupon_template |

外键：`member_id` → `tbl_member.member_id`；`template_id` → `tbl_coupon_template.template_id`

### `tbl_coupon_template` — 券模板。定义一种券的面额、门槛、来源。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `template_id` | int | 否 | PK | 模板主码 |
| `template_code` | varchar(20) | 否 |  | 模板编码（TPL_CAMP_5 / TPL_POINTS_5 等） |
| `template_name` | nvarchar(20) | 否 |  | 模板名称 |
| `source` | varchar(16) | 否 |  | 来源：CAMPAIGN 活动发放 / POINTS_EXCHANGE 积分兑换 |
| `discount_amount` | decimal(10,2) | 否 |  | 券面额（元），>0 |
| `min_order_amount` | decimal(10,2) | 否 |  | 使用门槛（元），≥0 |
| `is_active` | bit | 否 |  | 是否启用：1/0 |
| `created_at` | datetime2 | 否 |  | 创建时间 |

### `tbl_employee` — 员工档案。岗位决定系统角色（店长/收银/制作/库管）。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `employee_id` | int | 否 | PK | 员工主码，自增 |
| `employee_code` | varchar(10) | 否 |  | 工号，全店唯一，形如 E001 |
| `employee_name` | nvarchar(20) | 否 |  | 员工姓名 |
| `position` | varchar(10) | 否 |  | 岗位：MANAGER 店长 / CASHIER 收银员 / MAKER 制作员 / STOCKER 库管员 |
| `hire_date` | date | 否 |  | 入职日期 |
| `is_active` | bit | 否 |  | 是否在职：1 在职 / 0 离职（离职不删记录） |

### `tbl_ingredient` — 原料档案。qty_on_hand 是当前结存，等于该原料全部库存流水之和。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `ingredient_id` | int | 否 | PK | 原料主码 |
| `ingredient_code` | varchar(10) | 否 |  | 原料编码，形如 I001 |
| `ingredient_name` | nvarchar(30) | 否 |  | 原料名称 |
| `unit` | varchar(6) | 否 |  | 计量单位（如 g / ml / 个） |
| `spec` | nvarchar(20) | 是 |  | 规格说明（包装规格） |
| `qty_on_hand` | decimal(12,3) | 否 |  | 当前结存，≥0，等于该原料全部 tbl_stock_ledger.qty 之和 |
| `reorder_point` | decimal(12,3) | 否 |  | 补货点：低于它应补货 |
| `target_level` | decimal(12,3) | 否 |  | 目标库存：补货后希望达到的上限 |
| `moving_avg_cost` | decimal(12,4) | 否 |  | 移动加权平均成本（元/单位） |
| `is_sold_out` | bit | 否 |  | 是否手工沽清：1/0 |
| `is_active` | bit | 否 |  | 是否启用：1/0 |

### `tbl_member` — 会员档案。会员号、手机号都能唯一标识一个会员；积分余额是冗余字段。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `member_id` | int | 否 | PK | 会员主码，自增 |
| `member_code` | varchar(10) | 否 |  | 会员号，全店唯一，形如 M001 |
| `member_phone` | varchar(11) | 否 |  | 手机号，11 位，唯一 |
| `member_name` | nvarchar(20) | 否 |  | 会员姓名 |
| `register_date` | date | 否 |  | 注册日期 |
| `points_balance` | int | 否 |  | 积分余额（≥0），冗余字段，等于该会员积分流水之和 |

### `tbl_order_detail` — 订单明细。一行 = 订单里一个商品（含杯型/甜度/冰度），qty 是杯数。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `order_detail_id` | int | 否 | PK | 明细主码 |
| `order_id` | int | 否 | FK | 所属订单，外键 → tbl_order_header |
| `line_no` | int | 否 |  | 订单内行号 |
| `product_id` | int | 否 | FK | 商品，外键 → tbl_product |
| `qty` | int | 否 |  | 杯数，>0 |
| `unit_price` | decimal(12,4) | 否 |  | 单价（元），4 位小数（含杯型加价） |
| `cup_spec_id` | int | 是 | FK | 杯型规格，外键 → tbl_spec_option（spec_type='CUP'） |
| `sugar_spec_id` | int | 是 | FK | 甜度规格，外键 → tbl_spec_option（spec_type='SUGAR'） |
| `ice_spec_id` | int | 是 | FK | 冰度规格，外键 → tbl_spec_option（spec_type='ICE'） |
| `subtotal` | decimal(10,2) | 否 |  | 小计（元）= qty × unit_price + 该行加料金额合计 |

外键：`cup_spec_id` → `tbl_spec_option.spec_option_id`；`ice_spec_id` → `tbl_spec_option.spec_option_id`；`order_id` → `tbl_order_header.order_id`；`product_id` → `tbl_product.product_id`；`sugar_spec_id` → `tbl_spec_option.spec_option_id`

### `tbl_order_detail_topping` — 订单明细的加料明细。一行 = 某条明细里加的一种料及份数。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `od_topping_id` | int | 否 | PK | 主码 |
| `order_detail_id` | int | 否 | FK | 所属订单明细，外键 → tbl_order_detail |
| `topping_id` | int | 否 | FK | 加料，外键 → tbl_topping |
| `qty` | int | 否 |  | 份数，>0 |
| `unit_extra_price` | decimal(12,4) | 否 |  | 每份加价（元），4 位小数 |

外键：`order_detail_id` → `tbl_order_detail.order_detail_id`；`topping_id` → `tbl_topping.topping_id`

### `tbl_order_header` — 订单头。一行 = 一张订单，含金额、支付状态、订单状态。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `order_id` | int | 否 | PK | 订单主码，自增 |
| `order_no` | varchar(20) | 否 |  | 订单号，唯一，形如 SO20260917-0001 |
| `business_date` | date | 否 |  | 营业日期，等于 order_time 的日期部分 |
| `pickup_no` | int | 否 |  | 取餐号 |
| `member_id` | int | 是 | FK | 会员，外键 → tbl_member；NULL = 游客单（未识别会员） |
| `coupon_id` | int | 是 | FK | 使用的券，外键 → tbl_coupon；NULL = 未用券。一张券最多用于一张订单 |
| `discount_amount` | decimal(10,2) | 否 |  | 优惠金额（元），含券 / 满减 / 会员减免，取优不叠加，≤ 订单小计 |
| `amount_due` | decimal(10,2) | 否 |  | 应付金额 = 明细小计合计 − discount_amount |
| `amount_paid` | decimal(10,2) | 否 |  | 实付金额（元）；取消单里它是退款前原值，算销售额不能直接 SUM |
| `pay_method` | varchar(10) | 是 |  | 支付方式：CASH 现金 / WECHAT 微信 / ALIPAY 支付宝 / CARD 银行卡 |
| `pay_status` | varchar(8) | 是 |  | 支付状态：SUCCESS 成功 / FAILED 失败；NULL 仅见于未支付测试数据 |
| `pay_time` | datetime2 | 是 |  | 支付时间；FAILED 单也可能有支付时间 |
| `trade_no` | varchar(40) | 是 |  | 第三方交易流水号 |
| `order_status` | varchar(10) | 否 |  | 订单状态：PENDING 待制作 / MAKING 制作中 / READY 待取 / COMPLETED 已完成 / CANCELLED 已取消 / ABANDONED 已弃单（已付款未取） |
| `order_time` | datetime2 | 否 |  | 下单时间 |
| `finish_time` | datetime2 | 是 |  | 完成时间；未完成时为 NULL |
| `cashier_id` | int | 否 | FK | 收银员，外键 → tbl_employee |

外键：`cashier_id` → `tbl_employee.employee_id`；`coupon_id` → `tbl_coupon.coupon_id`；`member_id` → `tbl_member.member_id`

### `tbl_points_ledger` — 积分流水。只增不改。正数加分、负数扣分。按会员求和 = 积分余额。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `point_ledger_id` | int | 否 | PK | 流水主码 |
| `member_id` | int | 否 | FK | 会员，外键 → tbl_member |
| `point_type` | varchar(10) | 否 |  | 类型：EARN 消费获得（正）/ REVOKE 取消单扣回（负）/ REDEEM 兑换券扣减（负）/ OPENING 期初结转（可正可负，无来源单） |
| `point_change` | int | 否 |  | 积分变动，≠0，正加负减 |
| `order_id` | int | 是 | FK | 来源订单，EARN / REVOKE 时必填；REDEEM 可填 |
| `coupon_id` | int | 是 | FK | 兑换得到的券，REDEEM 时填；其他类型必须为 NULL |
| `change_time` | datetime2 | 否 |  | 发生时间 |

外键：`coupon_id` → `tbl_coupon.coupon_id`；`member_id` → `tbl_member.member_id`；`order_id` → `tbl_order_header.order_id`

### `tbl_product` — 商品（饮品）。30 个商品，在售/停用用 product_status 区分，不物理删除。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `product_id` | int | 否 | PK | 商品主码 |
| `product_code` | varchar(10) | 否 |  | 商品编码，形如 P001，唯一 |
| `product_name` | nvarchar(30) | 否 |  | 商品名称 |
| `category_id` | int | 否 | FK | 所属类别，外键 → tbl_product_category.category_id |
| `base_price` | decimal(12,4) | 否 |  | 基础价（元），4 位小数 |
| `product_status` | varchar(10) | 否 |  | 在售状态：ON_SALE 在售 / OFF_SALE 已下架 |

外键：`category_id` → `tbl_product_category.category_id`

### `tbl_product_category` — 商品类别。当前是一级分类（parent_category_id 全为 NULL），表结构支持多级。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `category_id` | int | 否 | PK | 类别主码 |
| `parent_category_id` | int | 是 | FK | 父类别；NULL 表示顶级。当前数据全为 NULL（都是顶级分类） |
| `category_code` | varchar(10) | 否 |  | 类别编码，唯一 |
| `category_name` | nvarchar(20) | 否 |  | 类别名称（如 奶茶、水果茶） |
| `sort_no` | int | 否 |  | 展示排序号 |
| `is_active` | bit | 否 |  | 是否启用：1/0 |

外键：`parent_category_id` → `tbl_product_category.category_id`

### `tbl_purchase_order` — 采购单头。一张采购单 = 向一个供应商订一批原料。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `purchase_order_id` | int | 否 | PK | 采购单主码 |
| `purchase_no` | varchar(20) | 否 |  | 采购单号，唯一 |
| `supplier_id` | int | 否 | FK | 供应商，外键 → tbl_supplier |
| `order_date` | date | 否 |  | 下单日期 |
| `arrival_date` | date | 是 |  | 到货日期；NULL = 尚未到货 |
| `order_status` | varchar(12) | 否 |  | 采购单状态：ORDERED 已下单 / ARRIVED 已到货 / ACCEPTED 已验收 / PARTIAL 部分到货 / CANCELLED 已取消 |
| `ordered_by` | int | 否 | FK | 订货员工，外键 → tbl_employee |
| `received_by` | int | 是 | FK | 收货员工，外键 → tbl_employee，未收货时 NULL |

外键：`ordered_by` → `tbl_employee.employee_id`；`received_by` → `tbl_employee.employee_id`；`supplier_id` → `tbl_supplier.supplier_id`

### `tbl_purchase_order_detail` — 采购单明细。每行一种原料的订购量与实收量。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `purchase_order_detail_id` | int | 否 | PK | 采购明细主码 |
| `purchase_order_id` | int | 否 | FK | 采购单，外键 → tbl_purchase_order |
| `ingredient_id` | int | 否 | FK | 原料，外键 → tbl_ingredient |
| `qty_ordered` | decimal(12,3) | 否 |  | 订购量 |
| `qty_received` | decimal(12,3) | 否 |  | 实收量，未到货为 0 |
| `unit_price` | decimal(12,4) | 否 |  | 采购单价（元），4 位小数 |

外键：`ingredient_id` → `tbl_ingredient.ingredient_id`；`purchase_order_id` → `tbl_purchase_order.purchase_order_id`

### `tbl_recipe` — 配方：某商品 + 某杯型（+ 某甜度）需要哪些原料、各多少。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `recipe_id` | int | 否 | PK | 配方主码 |
| `product_id` | int | 否 | FK | 商品，外键 → tbl_product |
| `cup_spec_id` | int | 否 | FK | 杯型规格，外键 → tbl_spec_option（spec_type='CUP'） |
| `sugar_spec_id` | int | 是 | FK | 甜度规格，外键 → tbl_spec_option（spec_type='SUGAR'），NULL 表示该配方不限甜度 |
| `ingredient_id` | int | 否 | FK | 原料，外键 → tbl_ingredient |
| `qty` | decimal(12,3) | 否 |  | 用量（按原料单位，如 g / ml） |

外键：`cup_spec_id` → `tbl_spec_option.spec_option_id`；`ingredient_id` → `tbl_ingredient.ingredient_id`；`product_id` → `tbl_product.product_id`；`sugar_spec_id` → `tbl_spec_option.spec_option_id`

### `tbl_spec_option` — 规格选项：杯型、甜度、冰度三类。杯型可加价，甜度、冰度加价为 0。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `spec_option_id` | int | 否 | PK | 规格选项主码 |
| `spec_type` | varchar(10) | 否 |  | 规格类型：CUP 杯型 / SUGAR 甜度 / ICE 冰度 |
| `spec_code` | varchar(6) | 否 |  | 规格码：杯型 M 中杯 / L 大杯；甜度 FULL 全糖 / S70 / S50 / S30 / NONE 无糖；冰度 NORMAL 正常冰 / LESS 少冰 / NO_ICE 去冰 / HOT 热 |
| `spec_name` | nvarchar(10) | 否 |  | 规格中文名 |
| `extra_price` | decimal(12,4) | 否 |  | 加价（元），只有大杯可能非 0 |
| `sort_no` | int | 否 |  | 展示排序号 |

### `tbl_stock_ledger` — 库存流水。只增不改。qty 带符号：入库为正、出库为负。按原料求和 = 当前结存。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `ledger_id` | int | 否 | PK | 流水主码，自增 |
| `ingredient_id` | int | 否 | FK | 原料，外键 → tbl_ingredient |
| `ledger_type` | varchar(12) | 否 |  | 流水类型：PURCHASE_IN 采购入库（正）/ LOSS 报损（负）/ SALES_USE 销售耗用（负）/ CANCEL_BACK 取消回冲（正） |
| `qty` | decimal(12,3) | 否 |  | 数量变动，带符号（入库正、出库负），≠0 |
| `ref_type` | varchar(10) | 否 |  | 来源单据类型：PURCHASE 采购单 / ORDER 订单 / OPENING 期初 / MANUAL 手工调整 |
| `purchase_order_id` | int | 是 | FK | 来源采购单，仅 ref_type='PURCHASE' 时有值 |
| `order_id` | int | 是 | FK | 来源订单，仅 ref_type='ORDER' 时有值 |
| `operator_id` | int | 是 | FK | 操作员工，外键 → tbl_employee（手工类流水才有） |
| `ledger_time` | datetime2 | 否 |  | 记账时间 |
| `remark` | nvarchar(100) | 是 |  | 备注（如报损原因） |

外键：`ingredient_id` → `tbl_ingredient.ingredient_id`；`operator_id` → `tbl_employee.employee_id`；`order_id` → `tbl_order_header.order_id`；`purchase_order_id` → `tbl_purchase_order.purchase_order_id`

### `tbl_supplier` — 供应商档案。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `supplier_id` | int | 否 | PK | 供应商主码 |
| `supplier_code` | varchar(10) | 否 |  | 供应商编码 |
| `supplier_name` | nvarchar(50) | 否 |  | 供应商名称 |
| `is_active` | bit | 否 |  | 是否合作：1/0 |

### `tbl_topping` — 加料（珍珠、椰果…）。每种加料对应一种原料，按份加价。

| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |
|---|---|:---:|---|---|
| `topping_id` | int | 否 | PK | 加料主码 |
| `topping_code` | varchar(10) | 否 |  | 加料编码，形如 T001 |
| `topping_name` | nvarchar(20) | 否 |  | 加料名称（珍珠、椰果…） |
| `ingredient_id` | int | 否 | FK | 对应的原料，外键 → tbl_ingredient |
| `extra_price` | decimal(12,4) | 否 |  | 每份加价（元），4 位小数 |
| `qty_per_serving` | decimal(12,3) | 否 |  | 每份消耗的原料量 |
| `is_active` | bit | 否 |  | 是否在售：1/0 |

外键：`ingredient_id` → `tbl_ingredient.ingredient_id`

## 四、枚举取值（来自 CHECK 约束）

| 表.字段 | 可取值 |
|---|---|
| `tbl_employee.position` | MANAGER / CASHIER / MAKER / STOCKER |
| `tbl_product.product_status` | ON_SALE / OFF_SALE |
| `tbl_spec_option.spec_type` | CUP / SUGAR / ICE |
| `tbl_spec_option.spec_code` | 杯型 M,L；甜度 FULL,S70,S50,S30,NONE；冰度 NORMAL,LESS,NO_ICE,HOT |
| `tbl_purchase_order.order_status` | ORDERED / ARRIVED / ACCEPTED / PARTIAL / CANCELLED |
| `tbl_stock_ledger.ledger_type` | PURCHASE_IN / LOSS / SALES_USE / CANCEL_BACK |
| `tbl_stock_ledger.ref_type` | PURCHASE / ORDER / OPENING / MANUAL |
| `tbl_order_header.order_status` | PENDING / MAKING / READY / COMPLETED / CANCELLED / ABANDONED |
| `tbl_order_header.pay_status` | SUCCESS / FAILED |
| `tbl_order_header.pay_method` | CASH / WECHAT / ALIPAY / CARD |
| `tbl_coupon_template.source` | CAMPAIGN / POINTS_EXCHANGE |
| `tbl_coupon.status` | UNUSED / USED / EXPIRED |
| `tbl_points_ledger.point_type` | EARN / REVOKE / REDEEM / OPENING |

## 五、样例数据（每表前 3 行，敏感列已略）

### `tbl_coupon`

| coupon_id | coupon_code | member_id | valid_from | valid_to | status | used_time | template_id |
|---|---|---|---|---|---|---|---|
| 1 | CP20260912001 | 11 | 2026-09-12 00:00:00 | 2026-10-12 23:59:59 | USED | 2026-09-17 21:01:03 | 2 |
| 2 | CP20260912002 | 23 | 2026-09-12 00:00:00 | 2026-10-12 23:59:59 | USED | 2026-09-17 10:02:49 | 1 |
| 3 | CP20260912003 | 36 | 2026-09-12 00:00:00 | 2026-10-12 23:59:59 | USED | 2026-09-18 15:27:46 | 2 |

### `tbl_coupon_template`

| template_id | template_code | template_name | source | discount_amount | min_order_amount | is_active | created_at |
|---|---|---|---|---|---|---|---|
| 1 | TPL_CAMP_5 | 5元无门槛券 | CAMPAIGN | 5.00 | 0.00 | True | 2026-12-09 10:45:12.6809… |
| 2 | TPL_POINTS_5 | 5元无门槛券 | POINTS_EXCHANGE | 5.00 | 0.00 | True | 2026-12-09 10:45:12.6809… |

### `tbl_employee`

| employee_id | employee_code | employee_name | position | hire_date | is_active |
|---|---|---|---|---|---|
| 1 | E001 | 张伟 | MANAGER | 2024-03-01 | True |
| 2 | E002 | 李娜 | CASHIER | 2024-06-15 | True |
| 3 | E003 | 王强 | MAKER | 2025-01-10 | True |

### `tbl_ingredient`

| ingredient_id | ingredient_code | ingredient_name | unit | spec | qty_on_hand | reorder_point | target_level | moving_avg_cost | is_sold_out | is_active |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | I001 | 红茶（阿萨姆） | g | 500g/袋 | 4418.900 | 1000.000 | 5000.000 | 0.0620 | False | True |
| 2 | I002 | 茉莉绿茶 | g | 500g/袋 | 2090.600 | 1000.000 | 5000.000 | 0.0580 | False | True |
| 3 | I003 | 四季春茶 | g | 500g/袋 | 841.000 | 800.000 | 4000.000 | 0.0650 | False | True |

### `tbl_member`

| member_id | member_code | member_phone | member_name | register_date | points_balance |
|---|---|---|---|---|---|
| 1 | M001 | 138******01 | 刘洋 | 2026-08-18 | 566 |
| 2 | M002 | 138******02 | 周婷 | 2026-07-24 | 230 |
| 3 | M003 | 138******03 | 吴磊 | 2026-06-30 | 1434 |

### `tbl_order_detail`

| order_detail_id | order_id | line_no | product_id | qty | unit_price | cup_spec_id | sugar_spec_id | ice_spec_id | subtotal |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 1 | 1 | 19 | 1 | 6.0000 | 1 | NULL | NULL | 6.00 |
| 2 | 2 | 1 | 19 | 1 | 6.0000 | 1 | NULL | NULL | 6.00 |
| 3 | 2 | 2 | 4 | 1 | 7.0000 | 1 | 6 | 12 | 7.00 |

### `tbl_order_detail_topping`

| od_topping_id | order_detail_id | topping_id | qty | unit_extra_price |
|---|---|---|---|---|
| 1 | 8 | 3 | 1 | 3.0000 |
| 2 | 13 | 4 | 1 | 3.0000 |
| 3 | 17 | 2 | 1 | 2.0000 |

### `tbl_order_header`

| order_id | order_no | business_date | pickup_no | member_id | coupon_id | discount_amount | amount_due | amount_paid | pay_method | pay_status | pay_time | trade_no | order_status | order_time | finish_time | cashier_id |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 20260917-0001 | 2026-09-17 | 1 | NULL | NULL | 0.00 | 6.00 | 6.00 | WECHAT | SUCCESS | 2026-09-17 10:00:48 | WE2*************84 | COMPLETED | 2026-09-17 10:00:15 | 2026-09-17 10:07:15 | 2 |
| 2 | 20260917-0002 | 2026-09-17 | 2 | 23 | 2 | 5.00 | 8.00 | 8.00 | WECHAT | SUCCESS | 2026-09-17 10:03:01 | WE2*************24 | COMPLETED | 2026-09-17 10:02:49 | 2026-09-17 10:10:49 | 2 |
| 3 | 20260917-0003 | 2026-09-17 | 3 | 19 | NULL | 0.00 | 7.00 | 7.00 | WECHAT | SUCCESS | 2026-09-17 10:05:01 | WE2*************08 | COMPLETED | 2026-09-17 10:04:48 | 2026-09-17 10:10:48 | 2 |

### `tbl_points_ledger`

| point_ledger_id | member_id | point_type | point_change | order_id | coupon_id | change_time |
|---|---|---|---|---|---|---|
| 1 | 23 | EARN | 8 | 2 | NULL | 2026-09-17 10:02:49 |
| 2 | 19 | EARN | 7 | 3 | NULL | 2026-09-17 10:04:48 |
| 3 | 9 | EARN | 10 | 4 | NULL | 2026-09-17 10:05:31 |

### `tbl_product`

| product_id | product_code | product_name | category_id | base_price | product_status |
|---|---|---|---|---|---|
| 1 | P001 | 招牌柠檬水 | 2 | 4.0000 | ON_SALE |
| 2 | P002 | 百香果茶 | 2 | 7.0000 | ON_SALE |
| 3 | P003 | 蜜桃四季春 | 2 | 8.0000 | ON_SALE |

### `tbl_product_category`

| category_id | parent_category_id | category_code | category_name | sort_no | is_active |
|---|---|---|---|---|---|
| 1 | NULL | C01 | 经典奶茶 | 1 | True |
| 2 | NULL | C02 | 水果茶 | 2 | True |
| 3 | NULL | C03 | 纯茶 | 3 | True |

### `tbl_purchase_order`

| purchase_order_id | purchase_no | supplier_id | order_date | arrival_date | order_status | ordered_by | received_by |
|---|---|---|---|---|---|---|---|
| 1 | PO20260919001 | 1 | 2026-09-19 | 2026-09-20 | PARTIAL | 1 | 5 |
| 2 | PO20260920002 | 1 | 2026-09-20 | 2026-09-21 | ACCEPTED | 1 | 5 |
| 3 | PO20260920003 | 2 | 2026-09-20 | 2026-09-21 | ACCEPTED | 1 | 5 |

### `tbl_purchase_order_detail`

| purchase_order_detail_id | purchase_order_id | ingredient_id | qty_ordered | qty_received | unit_price |
|---|---|---|---|---|---|
| 1 | 1 | 19 | 3210.000 | 3210.000 | 0.0250 |
| 2 | 1 | 24 | 1923.000 | 1923.000 | 0.0320 |
| 3 | 1 | 54 | 152080.000 | 152080.000 | 0.0015 |

### `tbl_recipe`

| recipe_id | product_id | cup_spec_id | sugar_spec_id | ingredient_id | qty |
|---|---|---|---|---|---|
| 1 | 1 | 1 | NULL | 54 | 350.000 |
| 2 | 1 | 1 | NULL | 40 | 20.000 |
| 3 | 1 | 1 | NULL | 27 | 20.000 |

### `tbl_spec_option`

| spec_option_id | spec_type | spec_code | spec_name | extra_price | sort_no |
|---|---|---|---|---|---|
| 1 | CUP | M | 中杯 | 0.0000 | 1 |
| 2 | CUP | L | 大杯 | 3.0000 | 2 |
| 4 | SUGAR | NONE | 无糖 | 0.0000 | 2 |

### `tbl_stock_ledger`

| ledger_id | ingredient_id | ledger_type | qty | ref_type | purchase_order_id | order_id | operator_id | ledger_time | remark |
|---|---|---|---|---|---|---|---|---|---|
| 1001 | 1 | PURCHASE_IN | 4250.000 | OPENING | NULL | NULL | 5 | 2026-09-17 08:00:00 | 期初建账盘点录入 |
| 1002 | 2 | PURCHASE_IN | 4250.000 | OPENING | NULL | NULL | 5 | 2026-09-17 08:00:00 | 期初建账盘点录入 |
| 1003 | 3 | PURCHASE_IN | 3400.000 | OPENING | NULL | NULL | 5 | 2026-09-17 08:00:00 | 期初建账盘点录入 |

### `tbl_supplier`

| supplier_id | supplier_code | supplier_name | is_active |
|---|---|---|---|
| 1 | SUP01 | 晨光乳业 | True |
| 2 | SUP02 | 闽南茶叶批发 | True |
| 3 | SUP03 | 佳益包材 | True |

### `tbl_topping`

| topping_id | topping_code | topping_name | ingredient_id | extra_price | qty_per_serving | is_active |
|---|---|---|---|---|---|---|
| 1 | TP01 | 珍珠 | 17 | 2.0000 | 20.000 | True |
| 2 | TP02 | 椰果 | 18 | 2.0000 | 20.000 | True |
| 3 | TP03 | 布丁 | 19 | 3.0000 | 30.000 | True |

## 六、没放进上下文的东西

- `tbl_employee.password_hash`、`tbl_member.password_hash`（登录口令摘要，已删除）；
- 真实手机号 / 交易流水号的样例（`member_phone`、`trade_no` 字段本身保留，样例中不展示真实值）。