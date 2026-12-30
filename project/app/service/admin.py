"""商品档案维护（课程任务④的"商品查询维护"、⑤的"增删改查"）。

为什么只有店长：``tbl_product`` / ``tbl_product_category`` 的写权限只授给了
``role_manager``（``project/sql/08-security/role.sql``），收银员和制作员都是只读。
所以这一层的岗位判断不是"多写的一道保险"，而是**库层权限的应用层镜像** ——
两层同时成立才叫三层一致；任何一层单独成立都还能被绕过。

"删除"实现为下架（``product_status = 'OFF_SALE'``）：商品被历史订单引用，
硬删会让 ``tbl_order_detail`` 失去指向，违反"历史订单不因删商品而消失"的取舍。
"""

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from config import db_user_for
from dao import catalog_dao, db, product_dao, report_dao, stock_dao
from service import prediction
from service.errors import BusinessRuleViolation, NotFound, PermissionDenied, ValidationError

STATUSES = ("ON_SALE", "OFF_SALE")
STATUS_LABEL = {"ON_SALE": "在售", "OFF_SALE": "已下架"}

MAX_CODE = 16
MAX_NAME = 40
MAX_RECIPE_QTY = Decimal("999999999.999")
MAX_RECIPE_ROWS = 300


def _require_manager(role: str) -> None:
    if role != "MANAGER":
        raise PermissionDenied("商品档案只有店长可以维护")


def _clean_price(text) -> Decimal:
    try:
        price = Decimal(str(text).strip())
    except (InvalidOperation, AttributeError, ValueError):
        raise ValidationError("价格必须是数字")
    if not price.is_finite():
        raise ValidationError("价格必须是有效数字")
    if price < 0:
        raise ValidationError("价格不能为负")
    if price > Decimal("9999.9999"):
        raise ValidationError("价格超出 DECIMAL(12,4) 的可用范围")
    return price


def _clean_qty(text) -> Decimal:
    try:
        qty = Decimal(str(text).strip())
    except (InvalidOperation, AttributeError, ValueError):
        raise ValidationError("原料用量必须是数字")
    if not qty.is_finite():
        raise ValidationError("原料用量必须是有效数字")
    if qty > MAX_RECIPE_QTY:
        raise ValidationError("原料用量超出可用范围")
    try:
        qty = qty.quantize(Decimal("0.001"))
    except InvalidOperation:
        raise ValidationError("原料用量超出可用范围")
    if qty <= 0:
        raise ValidationError("原料用量必须大于 0（最小支持 0.001）")
    if qty > MAX_RECIPE_QTY:
        raise ValidationError("原料用量超出可用范围")
    return qty


def _clean_text(value, field: str, limit: int) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError("%s不能为空" % field)
    if len(text) > limit:
        raise ValidationError("%s不能超过 %d 个字符" % (field, limit))
    return text


def _clean_recipe_rows(recipe_rows) -> list:
    """校验配方明细并在写入数据库前强制执行复合唯一键 (cup_spec_id, sugar_spec_id, ingredient_id)。"""
    if recipe_rows is None:
        return []
    if not isinstance(recipe_rows, list):
        raise ValidationError("配方数据格式无效")
    if len(recipe_rows) > MAX_RECIPE_ROWS:
        raise ValidationError("单次最多配置 %d 条配方明细" % MAX_RECIPE_ROWS)

    cleaned = []
    seen_keys = set()
    for idx, item in enumerate(recipe_rows, start=1):
        if not isinstance(item, dict):
            raise ValidationError("第 %d 条配方格式无效" % idx)
        try:
            cup_spec_id = int(item.get("cup_spec_id"))
        except (TypeError, ValueError):
            raise ValidationError("第 %d 条配方的杯型无效" % idx)

        raw_sugar = item.get("sugar_spec_id")
        if raw_sugar is None or raw_sugar == "":
            sugar_spec_id = None
        else:
            try:
                sugar_spec_id = int(raw_sugar)
            except (TypeError, ValueError):
                raise ValidationError("第 %d 条配方的糖度规格无效" % idx)

        try:
            ingredient_id = int(item.get("ingredient_id"))
        except (TypeError, ValueError):
            raise ValidationError("第 %d 条配方请选择有效原料" % idx)

        qty = _clean_qty(item.get("qty"))

        key = (cup_spec_id, sugar_spec_id, ingredient_id)
        if key in seen_keys:
            raise ValidationError("同一杯型与糖度下存在重复原料，请合并或删除重复行后再保存")
        seen_keys.add(key)
        cleaned.append((cup_spec_id, sugar_spec_id, ingredient_id, qty))

    return cleaned


def _validate_on_sale_recipes(cleaned_recipes: list) -> None:
    """上架销售门禁：至少 1 个杯型有基础原料，且每个已配置杯型均需至少 1 条基础原料（sugar_spec_id IS NULL）。"""
    if not cleaned_recipes:
        raise ValidationError(
            "上架销售（在售）至少需要为 1 个杯型配置 1 条有效基础原料配方；请添加基础原料后再上架，或点击「存为下架草稿」"
        )
    all_cups = {cup_id for cup_id, _sugar_id, _ing_id, _qty in cleaned_recipes}
    base_cups = {
        cup_id
        for cup_id, sugar_id, _ing_id, _qty in cleaned_recipes
        if sugar_id is None
    }
    if not base_cups or (all_cups - base_cups):
        raise ValidationError(
            "每个可售杯型至少需要配置 1 条基础原料（与糖度无关），否则顾客选择「无糖」时无法下单；请补全基础原料或存为下架草稿"
        )


def _build_recipe_meta(products, recipe_summaries) -> tuple:
    """把按商品+杯型汇总的配方行折成模板直接可用的就绪态字典。"""
    by_product = {}
    for row in recipe_summaries:
        pid = int(row[0])
        cup_name = row[2]
        item_count = int(row[4] or 0)
        entry = by_product.setdefault(pid, {"cup_names": [], "item_count": 0})
        if cup_name not in entry["cup_names"]:
            entry["cup_names"].append(cup_name)
        entry["item_count"] += item_count

    meta = {}
    missing = 0
    for p in products:
        pid = int(p[0])
        info = by_product.get(pid)
        if info and info["item_count"] > 0:
            meta[pid] = {
                "cup_names": info["cup_names"],
                "cup_count": len(info["cup_names"]),
                "item_count": info["item_count"],
                "has_recipe": True,
            }
        else:
            missing += 1
            meta[pid] = {
                "cup_names": [],
                "cup_count": 0,
                "item_count": 0,
                "has_recipe": False,
            }
    return meta, missing


def _build_editor_ref(categories, specs, ingredients) -> dict:
    """抽屉前端所需的纯量参考数据（分类、杯型、糖度、在用原料）。"""
    cups = [
        {
            "spec_option_id": int(r[0]),
            "spec_code": r[2],
            "spec_name": r[3],
            "extra_price": float(r[4] or 0),
        }
        for r in specs
        if r[1] == "CUP"
    ]
    sugars = [
        {
            "spec_option_id": int(r[0]),
            "spec_code": r[2],
            "spec_name": r[3],
            "sort_no": int(r[5] or 0),
        }
        for r in specs
        if r[1] == "SUGAR"
    ]
    active_ingredients = [
        {
            "ingredient_id": int(i[0]),
            "ingredient_code": i[1],
            "ingredient_name": i[2],
            "unit": i[3],
            "qty_on_hand": float(i[5] or 0),
            "is_sold_out": bool(i[9]),
        }
        for i in ingredients
        if i[10]
    ]
    return {
        "categories": [
            {
                "category_id": int(c[0]),
                "category_code": c[1],
                "category_name": c[2],
            }
            for c in categories
        ],
        "cups": cups,
        "sugars": sugars,
        "ingredients": active_ingredients,
    }


def overview(role: str) -> dict:
    with db.open_session(db_user_for(role)) as s:
        return {
            "products": product_dao.list_products(s),
            "categories": product_dao.list_categories(s),
        }


def _chart_payload(daily, top_products) -> dict:
    """把报表行折成图表能直接吃的纯量（float / int / str）。

    放在服务层而不是模板里：模板里做浮点运算既不好读，也会把 Decimal 带进 JSON
    （Flask 的 tojson 不认识 Decimal）。
    """
    rows = sorted(daily, key=lambda r: r[0])          # 日期升序，折线才从旧到新

    # 营业日之间可能有断档：种子数据截到 2026-09-23，演示单落在 11-08，中间 46 天
    # 没有任何记录。如果把这些点直接连起来，会画出一条从 2911 元直坠 12 元的假折线。
    # 做法是在缺口处插一个「无数据」的占位标签，各序列都填 None，
    # 折线在 None 处断开（模板里 spanGaps: false），占位标签用浅色显示。
    labels, orders, net, gross = [], [], [], []
    prev_day = None
    for r in rows:
        day = r[0] if hasattr(r[0], "strftime") else None
        if prev_day is not None and day is not None and (day - prev_day).days > 1:
            labels.append(
                "%s~%s"
                % (
                    (prev_day + timedelta(days=1)).strftime("%m-%d"),
                    (day - timedelta(days=1)).strftime("%m-%d"),
                )
            )
            orders.append(None)
            net.append(None)
            gross.append(None)
        labels.append(day.strftime("%m-%d") if day else str(r[0])[:10])
        orders.append(int(r[1] or 0))
        net.append(float(r[7] or 0))
        gross.append(float(r[5] or 0))
        prev_day = day

    trend = {"labels": labels, "orders": orders, "net": net, "gross": gross}
    ranked = list(top_products)          # 已是杯数降序
    top = {
        # Chart.js 的横向柱状图把数组第 0 项画在最上面，所以这里保持降序
        "labels": [t[1] for t in ranked],
        "cups": [int(t[2] or 0) for t in ranked],
        "amount": [float(t[3] or 0) for t in ranked],
    }
    return {"trend": trend, "top": top}


def dashboard(role: str, days: int = 7) -> dict:
    """店长工作台首页：经营日报 + 商品销量 Top 10 + 商品档案与配方就绪态。"""
    _require_manager(role)
    with db.open_session(db_user_for(role), read_only=True) as s:
        daily = list(report_dao.daily_summary(s, days))
        summary = report_dao.sales_summary(s, days)
        top_products = list(report_dao.product_sales(s))
        products = list(product_dao.list_products(s))
        categories = list(product_dao.list_categories(s))
        recipe_summaries = list(product_dao.list_recipe_summaries(s))
        specs = list(catalog_dao.list_specs(s))
        ingredients = list(stock_dao.list_ingredients(s))
        pred_workspace = prediction.collect(s)

    recipe_meta, missing_recipe_count = _build_recipe_meta(products, recipe_summaries)
    return {
        "daily": daily,
        "summary": summary[0] if summary else None,
        "top_products": top_products,
        "products": products,
        "recipe_meta": recipe_meta,
        "missing_recipe_count": missing_recipe_count,
        "categories": categories,
        "editor_ref": _build_editor_ref(categories, specs, ingredients),
        "charts": _chart_payload(daily, top_products),
        "prediction": pred_workspace,
    }


def get_product_with_recipe(role: str, product_id) -> dict:
    """读取单个商品基础信息与其完整配方行，供店长侧滑抽屉编辑使用。"""
    _require_manager(role)
    try:
        product_id = int(product_id)
    except (TypeError, ValueError):
        raise ValidationError("商品编号无效")

    with db.open_session(db_user_for(role), read_only=True) as s:
        prod = product_dao.get_product_detail(s, product_id)
        if prod is None:
            raise NotFound("商品不存在")
        recipes = product_dao.list_recipes_for_product(s, product_id)
        all_ingredients = stock_dao.list_ingredients(s)

    ing_lookup = {int(i[0]): i for i in all_ingredients}
    recipe_items = []
    for r in recipes:
        ing_id = int(r[3])
        ing = ing_lookup.get(ing_id)
        recipe_items.append(
            {
                "recipe_id": int(r[0]),
                "cup_spec_id": int(r[1]),
                "sugar_spec_id": int(r[2]) if r[2] is not None else None,
                "ingredient_id": ing_id,
                "qty": float(r[4]),
                "ingredient_name": ing[2] if ing else ("原料 #%d" % ing_id),
                "unit": ing[3] if ing else "",
                "is_active": bool(ing[10]) if ing else False,
            }
        )

    return {
        "product": {
            "product_id": int(prod[0]),
            "product_code": prod[1],
            "product_name": prod[2],
            "category_id": int(prod[3]),
            "category_name": prod[4],
            "base_price": "%.2f" % Decimal(str(prod[5])),
            "product_status": prod[6],
        },
        "recipes": recipe_items,
    }


def save_product_with_recipe(
    role: str,
    product_id,
    code,
    name,
    category_id,
    price,
    status,
    recipe_rows,
) -> dict:
    """在单事务内原子保存 tbl_product 与 tbl_recipe，杜绝无配方在售或部分写入。"""
    _require_manager(role)
    is_create = product_id is None
    if is_create:
        code = _clean_text(code, "商品编码", MAX_CODE)
    else:
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            raise ValidationError("商品编号无效")

    name = _clean_text(name, "商品名称", MAX_NAME)
    if status not in STATUSES:
        raise ValidationError("商品状态只能是 %s" % " / ".join(STATUSES))
    price = _clean_price(price)
    try:
        category_id = int(category_id)
    except (TypeError, ValueError):
        raise ValidationError("请选择商品分类")

    cleaned_recipes = _clean_recipe_rows(recipe_rows)
    if status == "ON_SALE":
        _validate_on_sale_recipes(cleaned_recipes)

    with db.open_session(db_user_for(role)) as s:
        known_categories = {int(row[0]) for row in product_dao.list_categories(s)}
        if category_id not in known_categories:
            raise ValidationError("商品分类不存在或已停用")

        if cleaned_recipes:
            specs = catalog_dao.list_specs(s)
            cup_ids = {int(r[0]) for r in specs if r[1] == "CUP"}
            sugar_ids = {int(r[0]) for r in specs if r[1] == "SUGAR"}
            active_ingredient_ids = {
                int(i[0]) for i in stock_dao.list_ingredients(s) if i[10]
            }
            for cup_spec_id, sugar_spec_id, ingredient_id, _qty in cleaned_recipes:
                if cup_spec_id not in cup_ids:
                    raise ValidationError("配方中包含无效的杯型规格")
                if sugar_spec_id is not None and sugar_spec_id not in sugar_ids:
                    raise ValidationError("配方中包含无效的糖度规格")
                if ingredient_id not in active_ingredient_ids:
                    raise ValidationError("配方中包含不存在或已停用的原料")

        if is_create:
            if product_dao.find_product_by_code(s, code) is not None:
                raise ValidationError("商品编码「%s」已存在，请换用其他编码" % code)
            product_id = product_dao.insert_product(s, code, name, category_id, price, status)
        else:
            if product_dao.get_product_detail(s, product_id) is None:
                raise NotFound("商品不存在")
            product_dao.update_product_full(s, product_id, name, category_id, price, status)
            product_dao.delete_recipes_for_product(s, product_id)

        if cleaned_recipes:
            product_dao.insert_recipes(s, product_id, cleaned_recipes)

        s.commit()

    return {
        "product_id": int(product_id),
        "recipe_count": len(cleaned_recipes),
        "status": status,
    }


def create(role: str, code, name, category_id, price, status) -> int:
    _require_manager(role)
    code = _clean_text(code, "商品编码", MAX_CODE)
    name = _clean_text(name, "商品名称", MAX_NAME)
    if status not in STATUSES:
        raise ValidationError("商品状态只能是 %s" % " / ".join(STATUSES))
    price = _clean_price(price)
    try:
        category_id = int(category_id)
    except (TypeError, ValueError):
        raise ValidationError("请选择商品分类")

    with db.open_session(db_user_for(role)) as s:
        known = {row[0] for row in product_dao.list_categories(s)}
        if category_id not in known:
            raise ValidationError("商品分类不存在或已停用")
        product_id = product_dao.insert_product(s, code, name, category_id, price, status)
        s.commit()
    return product_id


def update(role: str, product_id, name, price, status) -> int:
    _require_manager(role)
    name = _clean_text(name, "商品名称", MAX_NAME)
    if status not in STATUSES:
        raise ValidationError("商品状态只能是 %s" % " / ".join(STATUSES))
    price = _clean_price(price)
    try:
        product_id = int(product_id)
    except (TypeError, ValueError):
        raise ValidationError("商品编号无效")

    with db.open_session(db_user_for(role)) as s:
        existing = product_dao.get_product(s, product_id)
        if existing is None:
            raise NotFound("商品不存在")
        if status == "ON_SALE" and existing[5] != "ON_SALE":
            active_ingredient_ids = {
                int(i[0]) for i in stock_dao.list_ingredients(s) if i[10]
            }
            valid_rows = [
                (int(r[1]), int(r[2]) if r[2] is not None else None, int(r[3]), r[4])
                for r in product_dao.list_recipes_for_product(s, product_id)
                if Decimal(str(r[4])) > 0 and int(r[3]) in active_ingredient_ids
            ]
            _validate_on_sale_recipes(valid_rows)
        changed = product_dao.update_product(s, product_id, name, price, status)
        s.commit()
    return changed


def retire(role: str, product_id) -> int:
    """下架（不是物理删除）。"""
    _require_manager(role)
    try:
        product_id = int(product_id)
    except (TypeError, ValueError):
        raise ValidationError("商品编号无效")

    with db.open_session(db_user_for(role)) as s:
        row = product_dao.get_product(s, product_id)
        if row is None:
            raise NotFound("商品不存在")
        if row[5] == "OFF_SALE":
            raise BusinessRuleViolation("该商品已经是下架状态")
        changed = product_dao.update_product(s, product_id, row[2], row[4], "OFF_SALE")
        s.commit()
    return changed
