"""商品档案的数据访问。

只有店长（``role_manager``）对 ``tbl_product`` / ``tbl_product_category``
持有写权限，收银员与制作员只能 SELECT —— 所以商品维护界面天然只有店长能进，
这一层的 SQL 写错也不会被别的岗位"顺路"跑通。

「删除商品」在这里实现为**下架**（``product_status = 'OFF_SALE'``）：
``tbl_order_detail.product_id`` 有外键指向商品，硬删会让历史订单失去引用，
这与 ``project/docs/business-rules.md`` 里"历史订单不该因删商品而消失"的取舍一致。
"""

from decimal import Decimal


def _select_sql(where: str = "") -> str:
    return (
        "SELECT p.product_id, p.product_code, p.product_name, c.category_name, "
        "       p.base_price, p.product_status "
        "  FROM tbl_product p "
        "  JOIN tbl_product_category c ON c.category_id = p.category_id "
        + where
        + " ORDER BY p.product_id"
    )


def list_products(s) -> list:
    return s.query(_select_sql())


def get_product(s, product_id: int):
    rows = s.query(_select_sql(" WHERE p.product_id = ?"), (product_id,))
    return rows[0] if rows else None


def get_product_detail(s, product_id: int):
    """取单个商品完整基础字段（含 category_id），供店长抽屉编辑使用。"""
    return s.query_one(
        "SELECT p.product_id, p.product_code, p.product_name, p.category_id, "
        "       c.category_name, p.base_price, p.product_status "
        "  FROM tbl_product p "
        "  JOIN tbl_product_category c ON c.category_id = p.category_id "
        " WHERE p.product_id = ?",
        (product_id,),
    )


def find_product_by_code(s, product_code: str):
    """按商品编码查重（返回 product_id 或 None）。"""
    row = s.query_one(
        "SELECT product_id FROM tbl_product WHERE product_code = ?",
        (product_code,),
    )
    return int(row[0]) if row else None


def list_categories(s) -> list:
    return s.query(
        "SELECT category_id, category_code, category_name "
        "  FROM tbl_product_category WHERE is_active = 1 ORDER BY sort_no, category_id"
    )


def insert_product(s, code: str, name: str, category_id: int,
                   base_price: Decimal, status: str) -> int:
    # 用 OUTPUT INSERTED 而不是 SCOPE_IDENTITY()：每次 execute 是一个独立批，
    # SCOPE_IDENTITY() 换批之后拿到的是 NULL。
    row = s.query_one(
        "INSERT INTO tbl_product (product_code, product_name, category_id, base_price, product_status) "
        "OUTPUT INSERTED.product_id "
        "VALUES (?, ?, ?, ?, ?)",
        (code, name, category_id, base_price, status),
    )
    return int(row[0])


def update_product(s, product_id: int, name: str, base_price: Decimal, status: str) -> int:
    return s.execute(
        "UPDATE tbl_product "
        "   SET product_name = ?, base_price = ?, product_status = ? "
        " WHERE product_id = ?",
        (name, base_price, status, product_id),
    )


def update_product_full(s, product_id: int, name: str, category_id: int,
                        base_price: Decimal, status: str) -> int:
    """更新商品基础信息（含分类），用于一体化商品与配方抽屉。"""
    return s.execute(
        "UPDATE tbl_product "
        "   SET product_name = ?, category_id = ?, base_price = ?, product_status = ? "
        " WHERE product_id = ?",
        (name, category_id, base_price, status, product_id),
    )


def list_recipe_summaries(s) -> list:
    """按商品 + 杯型汇总有效配方项数（与 vw_product_stock_availability 及无糖下单口径对齐）。"""
    return s.query(
        "SELECT r.product_id, r.cup_spec_id, cs.spec_name, cs.sort_no, COUNT(*) AS item_count "
        "  FROM tbl_recipe r "
        "  JOIN tbl_spec_option cs ON cs.spec_option_id = r.cup_spec_id "
        "  JOIN tbl_ingredient i ON i.ingredient_id = r.ingredient_id "
        " WHERE r.qty > 0 AND i.is_active = 1 "
        " GROUP BY r.product_id, r.cup_spec_id, cs.spec_name, cs.sort_no "
        "HAVING SUM(CASE WHEN r.sugar_spec_id IS NULL THEN 1 ELSE 0 END) > 0 "
        " ORDER BY r.product_id, cs.sort_no, r.cup_spec_id"
    )


def list_recipes_for_product(s, product_id: int) -> list:
    """读取指定商品的全部配方行：(recipe_id, cup_spec_id, sugar_spec_id, ingredient_id, qty)。"""
    return s.query(
        "SELECT recipe_id, cup_spec_id, sugar_spec_id, ingredient_id, qty "
        "  FROM tbl_recipe "
        " WHERE product_id = ? "
        " ORDER BY cup_spec_id, CASE WHEN sugar_spec_id IS NULL THEN 0 ELSE 1 END, "
        "          sugar_spec_id, recipe_id",
        (product_id,),
    )


def delete_recipes_for_product(s, product_id: int) -> int:
    """清空指定商品的配方行（在单事务内与 insert_recipes 配对调用）。"""
    return s.execute("DELETE FROM tbl_recipe WHERE product_id = ?", (product_id,))


def insert_recipes(s, product_id: int, rows: list) -> int:
    """批量写入配方行。rows 每项为 (cup_spec_id, sugar_spec_id, ingredient_id, qty)。"""
    if not rows:
        return 0
    params = [
        (product_id, cup_spec_id, sugar_spec_id, ingredient_id, qty)
        for cup_spec_id, sugar_spec_id, ingredient_id, qty in rows
    ]
    return s.execute_many(
        "INSERT INTO tbl_recipe (product_id, cup_spec_id, sugar_spec_id, ingredient_id, qty) "
        "VALUES (?, ?, ?, ?, ?)",
        params,
    )


def hard_delete(s, product_id: int) -> int:
    """仅用于测试与误建撤回；有订单引用时会被外键挡住（这是期望行为）。"""
    return s.execute("DELETE FROM tbl_product WHERE product_id = ?", (product_id,))
