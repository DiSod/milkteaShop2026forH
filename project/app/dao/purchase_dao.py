"""采购单的数据访问：待收明细查询、按单收货、供应商查询与店长建单。

库管员对 ``tbl_purchase_order`` / ``tbl_purchase_order_detail`` 只有
``SELECT`` + ``UPDATE``（没有 ``INSERT``），对 ``tbl_supplier`` 只有 ``SELECT``；
店长对上述三张表拥有完整 CRUD，这正对应业务上的分工：
**采购单由店长下单，库管员只负责按单收货。**
"""

from datetime import date


def list_open_lines(s) -> list:
    """还没收满的采购明细（``qty_ordered > qty_received``）。"""
    return s.query(
        "SELECT d.purchase_order_detail_id, o.purchase_order_id, o.purchase_no, "
        "       o.order_status, i.ingredient_id, i.ingredient_code, i.ingredient_name, "
        "       i.unit, d.qty_ordered, d.qty_received, "
        "       d.qty_ordered - d.qty_received AS qty_remaining, d.unit_price, "
        "       sup.supplier_name "
        "  FROM tbl_purchase_order_detail d "
        "  JOIN tbl_purchase_order o ON o.purchase_order_id = d.purchase_order_id "
        "  JOIN tbl_ingredient i ON i.ingredient_id = d.ingredient_id "
        "  JOIN tbl_supplier sup ON sup.supplier_id = o.supplier_id "
        " WHERE d.qty_ordered > d.qty_received "
        "   AND o.order_status NOT IN ('ACCEPTED', 'CANCELLED') "
        " ORDER BY o.purchase_order_id, d.purchase_order_detail_id"
    )


def list_active_suppliers(s) -> list:
    """返回 ``tbl_supplier`` 中所有启用的供应商。"""
    return s.query(
        "SELECT supplier_id, supplier_code, supplier_name "
        "  FROM tbl_supplier "
        " WHERE is_active = 1 "
        " ORDER BY supplier_id"
    )


def get_supplier(s, supplier_id: int):
    """按主键查询单条供应商记录（含 ``is_active`` 状态）。"""
    rows = s.query(
        "SELECT supplier_id, supplier_code, supplier_name, is_active "
        "  FROM tbl_supplier "
        " WHERE supplier_id = ?",
        (supplier_id,),
    )
    return rows[0] if rows else None


def list_preferred_suppliers(s) -> dict:
    """按历史采购单推断各原料最近一次使用的启用供应商（``{ingredient_id: supplier_id}``）。"""
    rows = s.query(
        "SELECT ingredient_id, supplier_id "
        "  FROM ( "
        "        SELECT d.ingredient_id, "
        "               o.supplier_id, "
        "               ROW_NUMBER() OVER ( "
        "                   PARTITION BY d.ingredient_id "
        "                   ORDER BY o.order_date DESC, o.purchase_order_id DESC, "
        "                            d.purchase_order_detail_id DESC "
        "               ) AS rn "
        "          FROM tbl_purchase_order_detail d "
        "          JOIN tbl_purchase_order o ON o.purchase_order_id = d.purchase_order_id "
        "          JOIN tbl_supplier sup ON sup.supplier_id = o.supplier_id "
        "         WHERE o.order_status <> 'CANCELLED' "
        "           AND sup.is_active = 1 "
        "       ) t "
        " WHERE rn = 1"
    )
    return {int(r[0]): int(r[1]) for r in rows}


def next_purchase_no(s, order_date=None) -> str:
    """在当前事务中生成唯一的采购单号（``POYYYYMMDDNNN``）。

    仅匹配纯数字后缀，避免历史存在 ``POYYYYMMDD-FIX`` 等非纯数字单号时回退到 1 撞号。
    """
    if order_date is None:
        raw_today = s.query_one(
            "SELECT CONVERT(char(10), CAST(SYSDATETIME() AS date), 120)"
        )[0]
        target_date = date.fromisoformat(str(raw_today))
    elif isinstance(order_date, str):
        target_date = date.fromisoformat(order_date)
    else:
        target_date = order_date
    prefix = "PO" + target_date.strftime("%Y%m%d")
    prefix_len = len(prefix)
    row = s.query_one(
        "SELECT TOP 1 purchase_no "
        "  FROM tbl_purchase_order WITH (UPDLOCK, HOLDLOCK) "
        " WHERE purchase_no LIKE ? "
        "   AND LEN(purchase_no) > ? "
        "   AND SUBSTRING(purchase_no, ? + 1, 20) NOT LIKE '%[^0-9]%' "
        " ORDER BY LEN(purchase_no) DESC, purchase_no DESC",
        (prefix + "%", prefix_len, prefix_len),
    )
    seq = 1
    if row and row[0]:
        suffix = str(row[0])[prefix_len:]
        if suffix.isdigit():
            seq = int(suffix) + 1
    return "%s%03d" % (prefix, seq)


def list_open_orders_by_ingredients(s, ingredient_ids) -> list:
    """查询指定原料当前在途（``ORDERED`` / ``PARTIAL`` 且未收满）的采购明细。"""
    ids = tuple(dict.fromkeys(int(iid) for iid in ingredient_ids))
    if not ids:
        return []
    placeholders = ", ".join(["?"] * len(ids))
    return s.query(
        f"SELECT d.ingredient_id, o.purchase_no, o.order_status, "
        f"       d.qty_ordered - d.qty_received AS qty_remaining "
        f"  FROM tbl_purchase_order_detail d "
        f"  JOIN tbl_purchase_order o ON o.purchase_order_id = d.purchase_order_id "
        f" WHERE d.ingredient_id IN ({placeholders}) "
        f"   AND o.order_status IN ('ORDERED', 'PARTIAL') "
        f"   AND d.qty_ordered > d.qty_received "
        f" ORDER BY d.ingredient_id, o.purchase_order_id, d.purchase_order_detail_id",
        ids,
    )


def create_purchase_order(s, purchase_no: str, supplier_id: int, order_date, ordered_by: int) -> int:
    """插入 ``order_status = 'ORDERED'`` 的采购单头并原子返回新建主键。

    使用 ``OUTPUT INSERTED.purchase_order_id INTO @out`` 在单次批处理内返回自增主键，
    避免 ``pyodbc`` 跨批调用 ``SCOPE_IDENTITY()`` 返回 NULL / 0。
    """
    row = s.query_one(
        """
        DECLARE @out TABLE (purchase_order_id INT);
        INSERT INTO tbl_purchase_order
            (purchase_no, supplier_id, order_date, arrival_date, order_status, ordered_by, received_by)
        OUTPUT INSERTED.purchase_order_id INTO @out (purchase_order_id)
        VALUES (?, ?, ?, NULL, 'ORDERED', ?, NULL);
        SELECT purchase_order_id FROM @out;
        """,
        (purchase_no, supplier_id, order_date, ordered_by),
    )
    return int(row[0])


def add_purchase_order_detail(
    s, purchase_order_id: int, ingredient_id: int, qty_ordered, unit_price
) -> None:
    """插入采购单明细行（初始 ``qty_received = 0``）。"""
    s.execute(
        "INSERT INTO tbl_purchase_order_detail "
        "    (purchase_order_id, ingredient_id, qty_ordered, qty_received, unit_price) "
        "VALUES (?, ?, ?, 0, ?)",
        (purchase_order_id, ingredient_id, qty_ordered, unit_price),
    )


def get_line(s, detail_id: int):
    rows = s.query(
        "SELECT d.purchase_order_detail_id, o.purchase_order_id, i.ingredient_id, "
        "       i.ingredient_name, i.unit, d.qty_ordered, d.qty_received, "
        "       d.qty_ordered - d.qty_received AS qty_remaining, o.order_status "
        "  FROM tbl_purchase_order_detail d "
        "  JOIN tbl_purchase_order o ON o.purchase_order_id = d.purchase_order_id "
        "  JOIN tbl_ingredient i ON i.ingredient_id = d.ingredient_id "
        " WHERE d.purchase_order_detail_id = ?",
        (detail_id,),
    )
    return rows[0] if rows else None


def add_received(s, detail_id: int, qty) -> int:
    return s.execute(
        "SET NOCOUNT OFF; "
        "UPDATE tbl_purchase_order_detail SET qty_received = qty_received + ? "
        " WHERE purchase_order_detail_id = ? "
        "   AND qty_received + ? <= qty_ordered",
        (qty, detail_id, qty),
    )


def mark_order_received(s, purchase_order_id: int, receiver_id: int) -> int:
    return s.execute(
        "SET NOCOUNT OFF; "
        "UPDATE tbl_purchase_order "
        "   SET order_status = 'ACCEPTED', received_by = ?, "
        "       arrival_date = ISNULL(arrival_date, CAST(SYSDATETIME() AS DATE)) "
        " WHERE purchase_order_id = ? "
        "   AND order_status NOT IN ('ACCEPTED', 'CANCELLED')",
        (receiver_id, purchase_order_id),
    )


def count_open_lines(s, purchase_order_id: int) -> int:
    rows = s.query(
        "SELECT COUNT(*) FROM tbl_purchase_order_detail "
        " WHERE purchase_order_id = ? AND qty_ordered > qty_received",
        (purchase_order_id,),
    )
    return int(rows[0][0]) if rows else 0
