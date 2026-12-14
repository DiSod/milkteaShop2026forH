# -*- coding: utf-8 -*-
"""从实库生成第 14 周的「模式上下文」文件 schema-context.md。

用途：第 14 周要拿 12—15 个自然语言问题让模型生成 SQL。模型看不到我们的库，
所以必须把表名、字段、主外键、字段含义、取值范围、业务口径、SQL Server 版本
写进一个文件，粘到提示词里。

这份文件是**生成**的，不是手抄的：
  1. 表 / 字段 / 类型 / 可空 / 主键 / 外键 → 查 sys.* / INFORMATION_SCHEMA
  2. 字段的业务含义与取值 → 脚本里的 DESC 字典（人造的注释，唯一手写部分）
  3. 敏感列（password_hash）**不输出**，只在文件末尾说明已删除
  4. 检查：库里每个非敏感列都必须有中文说明，漏一个就报错退出

重跑：python weeks/week14/build_schema_context.py
"""

import datetime
import pathlib
import sys

import pyodbc

SERVER = r".\SQLEXPRESS"
DATABASE = "milktea_shop"
OUT = pathlib.Path(__file__).with_name("schema-context.md")

# 连接串与 project/app/config.py 一致：Windows 集成认证 + 信任自签证书
CONN_STR = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    f"SERVER={SERVER};DATABASE={DATABASE};Trusted_Connection=yes;TrustServerCertificate=yes;"
)

# ---------------------------------------------------------------------------
# 敏感列：不写进给模型的上下文
# ---------------------------------------------------------------------------
HIDDEN_COLUMNS = {("tbl_employee", "password_hash"), ("tbl_member", "password_hash")}

# 样例里要打码的列（字段本身留在结构里，只在样例里遮蔽值）
MASK_COLUMNS = {"member_phone", "trade_no"}


def mask(col, value):
    if value is None or col not in MASK_COLUMNS:
        return value
    s = str(value)
    if len(s) <= 4:
        return "****"
    return s[:3] + "*" * max(len(s) - 5, 1) + s[-2:]

# ---------------------------------------------------------------------------
# 每张表的一句话说明
# ---------------------------------------------------------------------------
TABLE_NOTES = {
    "tbl_employee": "员工档案。岗位决定系统角色（店长/收银/制作/库管）。",
    "tbl_member": "会员档案。会员号、手机号都能唯一标识一个会员；积分余额是冗余字段。",
    "tbl_product_category": "商品类别。当前是一级分类（parent_category_id 全为 NULL），表结构支持多级。",
    "tbl_product": "商品（饮品）。30 个商品，在售/停用用 product_status 区分，不物理删除。",
    "tbl_spec_option": "规格选项：杯型、甜度、冰度三类。杯型可加价，甜度、冰度加价为 0。",
    "tbl_recipe": "配方：某商品 + 某杯型（+ 某甜度）需要哪些原料、各多少。",
    "tbl_topping": "加料（珍珠、椰果…）。每种加料对应一种原料，按份加价。",
    "tbl_ingredient": "原料档案。qty_on_hand 是当前结存，等于该原料全部库存流水之和。",
    "tbl_supplier": "供应商档案。",
    "tbl_purchase_order": "采购单头。一张采购单 = 向一个供应商订一批原料。",
    "tbl_purchase_order_detail": "采购单明细。每行一种原料的订购量与实收量。",
    "tbl_stock_ledger": "库存流水。只增不改。qty 带符号：入库为正、出库为负。按原料求和 = 当前结存。",
    "tbl_order_header": "订单头。一行 = 一张订单，含金额、支付状态、订单状态。",
    "tbl_order_detail": "订单明细。一行 = 订单里一个商品（含杯型/甜度/冰度），qty 是杯数。",
    "tbl_order_detail_topping": "订单明细的加料明细。一行 = 某条明细里加的一种料及份数。",
    "tbl_coupon_template": "券模板。定义一种券的面额、门槛、来源。",
    "tbl_coupon": "券实例。一个会员持有一张券，有有效期和使用状态。",
    "tbl_points_ledger": "积分流水。只增不改。正数加分、负数扣分。按会员求和 = 积分余额。",
}

# ---------------------------------------------------------------------------
# 每个字段的中文说明（取值类字段把枚举写全，模型才知道怎么写 WHERE）
# ---------------------------------------------------------------------------
DESC = {
    "tbl_employee": {
        "employee_id": "员工主码，自增",
        "employee_code": "工号，全店唯一，形如 E001",
        "employee_name": "员工姓名",
        "position": "岗位：MANAGER 店长 / CASHIER 收银员 / MAKER 制作员 / STOCKER 库管员",
        "hire_date": "入职日期",
        "is_active": "是否在职：1 在职 / 0 离职（离职不删记录）",
    },
    "tbl_member": {
        "member_id": "会员主码，自增",
        "member_code": "会员号，全店唯一，形如 M001",
        "member_phone": "手机号，11 位，唯一",
        "member_name": "会员姓名",
        "register_date": "注册日期",
        "points_balance": "积分余额（≥0），冗余字段，等于该会员积分流水之和",
    },
    "tbl_product_category": {
        "category_id": "类别主码",
        "parent_category_id": "父类别；NULL 表示顶级。当前数据全为 NULL（都是顶级分类）",
        "category_code": "类别编码，唯一",
        "category_name": "类别名称（如 奶茶、水果茶）",
        "sort_no": "展示排序号",
        "is_active": "是否启用：1/0",
    },
    "tbl_product": {
        "product_id": "商品主码",
        "product_code": "商品编码，形如 P001，唯一",
        "product_name": "商品名称",
        "category_id": "所属类别，外键 → tbl_product_category.category_id",
        "base_price": "基础价（元），4 位小数",
        "product_status": "在售状态：ON_SALE 在售 / OFF_SALE 已下架",
    },
    "tbl_spec_option": {
        "spec_option_id": "规格选项主码",
        "spec_type": "规格类型：CUP 杯型 / SUGAR 甜度 / ICE 冰度",
        "spec_code": "规格码：杯型 M 中杯 / L 大杯；甜度 FULL 全糖 / S70 / S50 / S30 / NONE 无糖；冰度 NORMAL 正常冰 / LESS 少冰 / NO_ICE 去冰 / HOT 热",
        "spec_name": "规格中文名",
        "extra_price": "加价（元），只有大杯可能非 0",
        "sort_no": "展示排序号",
    },
    "tbl_recipe": {
        "recipe_id": "配方主码",
        "product_id": "商品，外键 → tbl_product",
        "cup_spec_id": "杯型规格，外键 → tbl_spec_option（spec_type='CUP'）",
        "sugar_spec_id": "甜度规格，外键 → tbl_spec_option（spec_type='SUGAR'），NULL 表示该配方不限甜度",
        "ingredient_id": "原料，外键 → tbl_ingredient",
        "qty": "用量（按原料单位，如 g / ml）",
    },
    "tbl_topping": {
        "topping_id": "加料主码",
        "topping_code": "加料编码，形如 T001",
        "topping_name": "加料名称（珍珠、椰果…）",
        "ingredient_id": "对应的原料，外键 → tbl_ingredient",
        "extra_price": "每份加价（元），4 位小数",
        "qty_per_serving": "每份消耗的原料量",
        "is_active": "是否在售：1/0",
    },
    "tbl_ingredient": {
        "ingredient_id": "原料主码",
        "ingredient_code": "原料编码，形如 I001",
        "ingredient_name": "原料名称",
        "unit": "计量单位（如 g / ml / 个）",
        "spec": "规格说明（包装规格）",
        "qty_on_hand": "当前结存，≥0，等于该原料全部 tbl_stock_ledger.qty 之和",
        "reorder_point": "补货点：低于它应补货",
        "target_level": "目标库存：补货后希望达到的上限",
        "moving_avg_cost": "移动加权平均成本（元/单位）",
        "is_sold_out": "是否手工沽清：1/0",
        "is_active": "是否启用：1/0",
    },
    "tbl_supplier": {
        "supplier_id": "供应商主码",
        "supplier_code": "供应商编码",
        "supplier_name": "供应商名称",
        "is_active": "是否合作：1/0",
    },
    "tbl_purchase_order": {
        "purchase_order_id": "采购单主码",
        "purchase_no": "采购单号，唯一",
        "supplier_id": "供应商，外键 → tbl_supplier",
        "order_date": "下单日期",
        "arrival_date": "到货日期；NULL = 尚未到货",
        "order_status": "采购单状态：ORDERED 已下单 / ARRIVED 已到货 / ACCEPTED 已验收 / PARTIAL 部分到货 / CANCELLED 已取消",
        "ordered_by": "订货员工，外键 → tbl_employee",
        "received_by": "收货员工，外键 → tbl_employee，未收货时 NULL",
    },
    "tbl_purchase_order_detail": {
        "purchase_order_detail_id": "采购明细主码",
        "purchase_order_id": "采购单，外键 → tbl_purchase_order",
        "ingredient_id": "原料，外键 → tbl_ingredient",
        "qty_ordered": "订购量",
        "qty_received": "实收量，未到货为 0",
        "unit_price": "采购单价（元），4 位小数",
    },
    "tbl_stock_ledger": {
        "ledger_id": "流水主码，自增",
        "ingredient_id": "原料，外键 → tbl_ingredient",
        "ledger_type": "流水类型：PURCHASE_IN 采购入库（正）/ LOSS 报损（负）/ SALES_USE 销售耗用（负）/ CANCEL_BACK 取消回冲（正）",
        "qty": "数量变动，带符号（入库正、出库负），≠0",
        "ref_type": "来源单据类型：PURCHASE 采购单 / ORDER 订单 / OPENING 期初 / MANUAL 手工调整",
        "purchase_order_id": "来源采购单，仅 ref_type='PURCHASE' 时有值",
        "order_id": "来源订单，仅 ref_type='ORDER' 时有值",
        "operator_id": "操作员工，外键 → tbl_employee（手工类流水才有）",
        "ledger_time": "记账时间",
        "remark": "备注（如报损原因）",
    },
    "tbl_order_header": {
        "order_id": "订单主码，自增",
        "order_no": "订单号，唯一，形如 SO20260917-0001",
        "business_date": "营业日期，等于 order_time 的日期部分",
        "pickup_no": "取餐号",
        "member_id": "会员，外键 → tbl_member；NULL = 游客单（未识别会员）",
        "coupon_id": "使用的券，外键 → tbl_coupon；NULL = 未用券。一张券最多用于一张订单",
        "discount_amount": "优惠金额（元），含券 / 满减 / 会员减免，取优不叠加，≤ 订单小计",
        "amount_due": "应付金额 = 明细小计合计 − discount_amount",
        "amount_paid": "实付金额（元）；取消单里它是退款前原值，算销售额不能直接 SUM",
        "pay_method": "支付方式：CASH 现金 / WECHAT 微信 / ALIPAY 支付宝 / CARD 银行卡",
        "pay_status": "支付状态：SUCCESS 成功 / FAILED 失败；NULL 仅见于未支付测试数据",
        "pay_time": "支付时间；FAILED 单也可能有支付时间",
        "trade_no": "第三方交易流水号",
        "order_status": "订单状态：PENDING 待制作 / MAKING 制作中 / READY 待取 / COMPLETED 已完成 / CANCELLED 已取消 / ABANDONED 已弃单（已付款未取）",
        "order_time": "下单时间",
        "finish_time": "完成时间；未完成时为 NULL",
        "cashier_id": "收银员，外键 → tbl_employee",
    },
    "tbl_order_detail": {
        "order_detail_id": "明细主码",
        "order_id": "所属订单，外键 → tbl_order_header",
        "line_no": "订单内行号",
        "product_id": "商品，外键 → tbl_product",
        "qty": "杯数，>0",
        "unit_price": "单价（元），4 位小数（含杯型加价）",
        "cup_spec_id": "杯型规格，外键 → tbl_spec_option（spec_type='CUP'）",
        "sugar_spec_id": "甜度规格，外键 → tbl_spec_option（spec_type='SUGAR'）",
        "ice_spec_id": "冰度规格，外键 → tbl_spec_option（spec_type='ICE'）",
        "subtotal": "小计（元）= qty × unit_price + 该行加料金额合计",
    },
    "tbl_order_detail_topping": {
        "od_topping_id": "主码",
        "order_detail_id": "所属订单明细，外键 → tbl_order_detail",
        "topping_id": "加料，外键 → tbl_topping",
        "qty": "份数，>0",
        "unit_extra_price": "每份加价（元），4 位小数",
    },
    "tbl_coupon_template": {
        "template_id": "模板主码",
        "template_code": "模板编码（TPL_CAMP_5 / TPL_POINTS_5 等）",
        "template_name": "模板名称",
        "source": "来源：CAMPAIGN 活动发放 / POINTS_EXCHANGE 积分兑换",
        "discount_amount": "券面额（元），>0",
        "min_order_amount": "使用门槛（元），≥0",
        "is_active": "是否启用：1/0",
        "created_at": "创建时间",
    },
    "tbl_coupon": {
        "coupon_id": "券主码",
        "coupon_code": "券码，唯一，形如 CPDEF000001",
        "member_id": "所属会员，外键 → tbl_member",
        "valid_from": "生效时间",
        "valid_to": "失效时间，> valid_from",
        "status": "状态：UNUSED 未用 / USED 已用 / EXPIRED 已过期。已用时 used_time 必须非空，否则必须为 NULL",
        "used_time": "使用时间，status='USED' 时必填",
        "template_id": "券模板，外键 → tbl_coupon_template",
    },
    "tbl_points_ledger": {
        "point_ledger_id": "流水主码",
        "member_id": "会员，外键 → tbl_member",
        "point_type": "类型：EARN 消费获得（正）/ REVOKE 取消单扣回（负）/ REDEEM 兑换券扣减（负）/ OPENING 期初结转（可正可负，无来源单）",
        "point_change": "积分变动，≠0，正加负减",
        "order_id": "来源订单，EARN / REVOKE 时必填；REDEEM 可填",
        "coupon_id": "兑换得到的券，REDEEM 时填；其他类型必须为 NULL",
        "change_time": "发生时间",
    },
}

# 敏感/不输出的列见 HIDDEN_COLUMNS

# ---------------------------------------------------------------------------
# 业务口径（必须写进上下文，否则模型只能猜）
# ---------------------------------------------------------------------------
BUSINESS_RULES = """\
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
"""


def connect():
    return pyodbc.connect(CONN_STR, autocommit=True)


def q(cur, sql, *params):
    cur.execute(sql, *params)
    return cur.fetchall()


def type_text(data_type, char_len, num_prec, num_scale):
    if data_type in ("varchar", "nvarchar", "char", "nchar"):
        n = char_len if char_len != -1 else "max"
        return f"{data_type}({n})"
    if data_type in ("decimal", "numeric"):
        return f"{data_type}({num_prec},{num_scale})"
    return data_type


def build_md(cur):
    version = q(cur, "SELECT @@VERSION")[0][0].splitlines()[0].strip()
    db = q(cur, "SELECT DB_NAME(), CAST(DATABASEPROPERTYEX(DB_NAME(),'Collation') AS VARCHAR(50))")[0]

    tables = [r[0] for r in q(cur, "SELECT name FROM sys.tables ORDER BY name")]
    assert len(tables) == 18, f"表数应为 18，实际 {len(tables)}"

    row_counts = {}
    for t in tables:
        row_counts[t] = q(cur, f"SELECT COUNT(*) FROM dbo.{t}")[0][0]

    # 字段
    cols = {}
    for t in tables:
        rows = q(
            cur,
            """SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH,
                      NUMERIC_PRECISION, NUMERIC_SCALE, IS_NULLABLE
               FROM INFORMATION_SCHEMA.COLUMNS
               WHERE TABLE_NAME = ? ORDER BY ORDINAL_POSITION""",
            t,
        )
        cols[t] = [r for r in rows if (t, r[0]) not in HIDDEN_COLUMNS]

    # 主键
    pks = {}
    for t in tables:
        rows = q(
            cur,
            """SELECT c.name
               FROM sys.indexes i
               JOIN sys.index_columns ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
               JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
               WHERE i.is_primary_key = 1 AND i.object_id = OBJECT_ID(?)""",
            f"dbo.{t}",
        )
        pks[t] = [r[0] for r in rows]

    # 外键
    fks = {}
    for t in tables:
        rows = q(
            cur,
            """SELECT fk.name, cp.name, tr.name, cr.name
               FROM sys.foreign_keys fk
               JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id
               JOIN sys.tables tp ON fkc.parent_object_id = tp.object_id
               JOIN sys.columns cp ON cp.object_id = tp.object_id AND cp.column_id = fkc.parent_column_id
               JOIN sys.tables tr ON fkc.referenced_object_id = tr.object_id
               JOIN sys.columns cr ON cr.object_id = tr.object_id AND cr.column_id = fkc.referenced_column_id
               WHERE tp.name = ? ORDER BY fk.name""",
            t,
        )
        fks[t] = rows

    # 漏注释检查
    missing = []
    extra = []
    for t in tables:
        names = {c[0] for c in cols[t]}
        d = DESC.get(t, {})
        for name in names:
            if name not in d:
                missing.append(f"{t}.{name}")
        for name in d:
            if name not in names and (t, name) not in HIDDEN_COLUMNS:
                extra.append(f"{t}.{name}")
    if missing:
        print("以下列缺少中文说明：", ", ".join(missing), file=sys.stderr)
        sys.exit(1)
    if extra:
        print("说明里有不存在的列：", ", ".join(extra), file=sys.stderr)
        sys.exit(1)

    # 样例数据：每表前 3 行（敏感列不取）
    samples = {}
    for t in tables:
        col_names = [c[0] for c in cols[t]]
        order_by = pks.get(t) or col_names[:1]
        sel = ", ".join(f"[{c}]" for c in col_names)
        rows = q(
            cur,
            f"SELECT TOP 3 {sel} FROM dbo.{t} ORDER BY {', '.join('[' + c + ']' for c in order_by)}",
        )
        samples[t] = (col_names, rows)

    # 枚举列（含 CHECK 枚举的列）：写进取值小节
    enum_rows = [
        ("tbl_employee.position", "MANAGER / CASHIER / MAKER / STOCKER"),
        ("tbl_product.product_status", "ON_SALE / OFF_SALE"),
        ("tbl_spec_option.spec_type", "CUP / SUGAR / ICE"),
        ("tbl_spec_option.spec_code", "杯型 M,L；甜度 FULL,S70,S50,S30,NONE；冰度 NORMAL,LESS,NO_ICE,HOT"),
        ("tbl_purchase_order.order_status", "ORDERED / ARRIVED / ACCEPTED / PARTIAL / CANCELLED"),
        ("tbl_stock_ledger.ledger_type", "PURCHASE_IN / LOSS / SALES_USE / CANCEL_BACK"),
        ("tbl_stock_ledger.ref_type", "PURCHASE / ORDER / OPENING / MANUAL"),
        ("tbl_order_header.order_status", "PENDING / MAKING / READY / COMPLETED / CANCELLED / ABANDONED"),
        ("tbl_order_header.pay_status", "SUCCESS / FAILED"),
        ("tbl_order_header.pay_method", "CASH / WECHAT / ALIPAY / CARD"),
        ("tbl_coupon_template.source", "CAMPAIGN / POINTS_EXCHANGE"),
        ("tbl_coupon.status", "UNUSED / USED / EXPIRED"),
        ("tbl_points_ledger.point_type", "EARN / REVOKE / REDEEM / OPENING"),
    ]

    out = []
    w = out.append
    w("# 数据库模式上下文 · milktea_shop")
    w("")
    w("> 用途：第 14 周「自然语言 → SQL」时，把这份文件原样粘进提示词。")
    w(f"> 生成方式：由 `weeks/week14/build_schema_context.py` 从实库读出，生成时间 {datetime.datetime.now():%Y-%m-%d %H:%M}。")
    w(f"> 环境：{version}，数据库 `{db[0]}`，排序规则 `{db[1]}`。")
    w("> 已删除敏感列（`tbl_employee.password_hash`、`tbl_member.password_hash`），未提供真实手机号、交易流水号样例。")
    w("")
    w("## 一、业务口径（先读这一段）")
    w("")
    w(BUSINESS_RULES.rstrip())
    w("")
    w("## 二、表清单")
    w("")
    w("| 表名 | 行数 | 一句话说明 |")
    w("|---|---:|---|")
    for t in tables:
        w(f"| `{t}` | {row_counts[t]:,} | {TABLE_NOTES[t]} |")
    w("")
    w("## 三、表结构")
    w("")
    for t in tables:
        w(f"### `{t}` — {TABLE_NOTES[t]}")
        w("")
        w("| 字段 | 类型 | 可空 | 键 | 含义 / 取值 |")
        w("|---|---|:---:|---|---|")
        pk_set = set(pks[t])
        fk_map = {r[1]: f"{r[2]}.{r[3]}" for r in fks[t]}
        for name, dtype, clen, nprec, nscale, nullable in cols[t]:
            key = []
            if name in pk_set:
                key.append("PK")
            if name in fk_map:
                key.append("FK")
            w(
                f"| `{name}` | {type_text(dtype, clen, nprec, nscale)} | {'是' if nullable == 'YES' else '否'} | "
                f"{'/'.join(key)} | {DESC[t][name]} |"
            )
        w("")
        if fks[t]:
            w("外键：" + "；".join(f"`{r[1]}` → `{r[2]}.{r[3]}`" for r in fks[t]))
            w("")

    w("## 四、枚举取值（来自 CHECK 约束）")
    w("")
    w("| 表.字段 | 可取值 |")
    w("|---|---|")
    for col, vals in enum_rows:
        w(f"| `{col}` | {vals} |")
    w("")
    w("## 五、样例数据（每表前 3 行，敏感列已略）")
    w("")
    for t in tables:
        col_names, rows = samples[t]
        w(f"### `{t}`")
        w("")
        w("| " + " | ".join(col_names) + " |")
        w("|" + "|".join(["---"] * len(col_names)) + "|")
        for row in rows:
            cells = []
            for name, v in zip(col_names, row):
                v = mask(name, v)
                if v is None:
                    cells.append("NULL")
                else:
                    sval = str(v).replace("|", "\\|").replace("\n", " ")
                    if len(sval) > 24:
                        sval = sval[:24] + "…"
                    cells.append(sval)
            w("| " + " | ".join(cells) + " |")
        w("")
    w("## 六、没放进上下文的东西")
    w("")
    w("- `tbl_employee.password_hash`、`tbl_member.password_hash`（登录口令摘要，已删除）；")
    w("- 真实手机号 / 交易流水号的样例（`member_phone`、`trade_no` 字段本身保留，样例中不展示真实值）。")
    return "\n".join(out)


def main():
    with connect() as conn:
        cur = conn.cursor()
        md = build_md(cur)
    # .md 规则：UTF-8 无 BOM + CRLF
    OUT.write_bytes(md.replace("\n", "\r\n").encode("utf-8"))
    print(f"已生成 {OUT}  ({OUT.stat().st_size} 字节)")


if __name__ == "__main__":
    main()
