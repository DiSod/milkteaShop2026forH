"""P-2 存储过程下沉专项集成测试（ISSUE-021 / ISSUE-026）。

覆盖点：
  1) 受限角色权限边界：STOCKER 无权调用 usp_create_order / usp_cancel_order（229 → 403），
     MAKER 无权下单但可代取消，MANAGER / CASHIER 可下单与取消；
  2) 手动停卖边界：单层结存充足但 is_sold_out=1 时必须 409 拦截，且不自动改写标记；
  3) 真并发防超卖与零死锁：双线程同时通过受限角色调用 usp_create_order 争抢仅够 1 杯的
     原料，结果必须为 1 成功 + 1 优雅拒单（BusinessRuleViolation），零 547 崩溃、零 1205 死锁。
"""

import threading
from decimal import Decimal

import pytest

from dao import db, stock_dao
from service import ordering
from service.errors import BusinessRuleViolation, PermissionDenied


def _pick_sellable_item():
    with db.open_session() as s:
        row = s.query_one(
            """
            SELECT TOP 1 v.product_id, v.cup_spec_id
            FROM vw_product_stock_availability v
            WHERE v.product_status = 'ON_SALE'
              AND v.is_ingredient_sold_out = 0
              AND v.theor_makeable_cups >= 5
            ORDER BY v.product_id, v.cup_spec_id
            """
        )
        sugar = s.query_one(
            "SELECT TOP 1 spec_option_id FROM tbl_spec_option WHERE spec_type = 'SUGAR' ORDER BY spec_option_id"
        )[0]
        ice = s.query_one(
            "SELECT TOP 1 spec_option_id FROM tbl_spec_option WHERE spec_type = 'ICE' ORDER BY spec_option_id"
        )[0]
        rec = s.query_one(
            """
            SELECT TOP 1 r.ingredient_id, SUM(r.qty) AS need_qty
            FROM tbl_recipe r
            WHERE r.product_id = ?
              AND r.cup_spec_id = ?
              AND (r.sugar_spec_id = ? OR r.sugar_spec_id IS NULL)
            GROUP BY r.ingredient_id
            ORDER BY r.ingredient_id
            """,
            (row[0], row[1], sugar),
        )
    return (
        {
            "product_id": int(row[0]),
            "cup_spec_id": int(row[1]),
            "sugar_spec_id": int(sugar),
            "ice_spec_id": int(ice),
            "qty": 1,
            "toppings": [],
        },
        int(rec[0]),
        Decimal(str(rec[1])),
    )


def _purge_order(order_id: int) -> None:
    with db.open_session() as s:
        member_row = s.query_one(
            "SELECT member_id FROM tbl_order_header WHERE order_id = ?", (order_id,)
        )
        ing_ids = [
            r[0]
            for r in s.query(
                "SELECT DISTINCT ingredient_id FROM tbl_stock_ledger WHERE order_id = ?",
                (order_id,),
            )
        ]
        s.execute(
            "DELETE FROM tbl_order_detail_topping WHERE order_detail_id IN "
            "(SELECT order_detail_id FROM tbl_order_detail WHERE order_id = ?)",
            (order_id,),
        )
        s.execute("DELETE FROM tbl_order_detail WHERE order_id = ?", (order_id,))
        s.execute("DELETE FROM tbl_stock_ledger WHERE order_id = ?", (order_id,))
        s.execute("DELETE FROM tbl_points_ledger WHERE order_id = ?", (order_id,))
        s.execute("DELETE FROM tbl_order_header WHERE order_id = ?", (order_id,))
        for iid in ing_ids:
            s.execute(
                """
                UPDATE tbl_ingredient
                   SET qty_on_hand = ISNULL(
                       (SELECT SUM(qty) FROM tbl_stock_ledger WHERE ingredient_id = ?), 0
                   )
                 WHERE ingredient_id = ?
                """,
                (iid, iid),
            )
        if member_row and member_row[0] is not None:
            mid = member_row[0]
            s.execute(
                """
                UPDATE tbl_member
                   SET points_balance = ISNULL(
                       (SELECT SUM(point_change) FROM tbl_points_ledger WHERE member_id = ?), 0
                   )
                 WHERE member_id = ?
                """,
                (mid, mid),
            )
        s.commit()


def test_p2_restricted_role_permissions_enforced_by_database():
    """未授权角色直调下单/取消存储过程必须由数据库 229 拒绝，授权角色可闭环执行。"""
    item, _ing_id, _need_qty = _pick_sellable_item()

    # 库管员与制作员无权下单（SQL Server 229 -> PermissionDenied）
    with pytest.raises(PermissionDenied):
        ordering.place_order(None, [item], role="STOCKER")
    with pytest.raises(PermissionDenied):
        ordering.place_order(None, [item], role="MAKER")

    # 收银员受限身份可下单，库管员无权取消，制作员可代取消
    placed = ordering.place_order(None, [item], role="CASHIER")
    oid = placed["order_id"]
    try:
        with pytest.raises(PermissionDenied):
            ordering.cancel_order(oid, role="STOCKER")

        cancelled = ordering.cancel_order(oid, role="MAKER")
        assert cancelled["order_id"] == oid
        assert cancelled["restored_ingredients"] > 0
        with db.open_session() as s:
            assert stock_dao.ledger_drift(s) == []
    finally:
        _purge_order(oid)


def test_p2_manual_sold_out_blocks_even_when_stock_sufficient():
    """手动停卖机制：单层结存充足但 is_sold_out=1 时必须 409 拒单且不改写标记。"""
    item, ing_id, _need_qty = _pick_sellable_item()
    with db.open_session() as s:
        before_sold = bool(
            s.query_one(
                "SELECT is_sold_out FROM tbl_ingredient WHERE ingredient_id = ?", (ing_id,)
            )[0]
        )
        s.execute(
            "UPDATE tbl_ingredient SET is_sold_out = 1 WHERE ingredient_id = ?", (ing_id,)
        )
        s.commit()

    try:
        with pytest.raises(BusinessRuleViolation) as exc_info:
            ordering.place_order(1, [item], role="MEMBER")
        assert "已沽清" in str(exc_info.value)

        with db.open_session() as s:
            still_sold = bool(
                s.query_one(
                    "SELECT is_sold_out FROM tbl_ingredient WHERE ingredient_id = ?",
                    (ing_id,),
                )[0]
            )
            assert still_sold is True
            assert stock_dao.ledger_drift(s) == []
    finally:
        with db.open_session() as s:
            s.execute(
                "UPDATE tbl_ingredient SET is_sold_out = ? WHERE ingredient_id = ?",
                (1 if before_sold else 0, ing_id),
            )
            s.commit()


def test_p2_concurrent_create_order_prevents_oversell_without_crash():
    """双会话并发调用 usp_create_order 争抢恰好 1 杯库存：1 成功 + 1 优雅拒绝，零崩溃零漂移。"""
    item, ing_id, need_qty = _pick_sellable_item()
    with db.open_session() as s:
        orig_qty = Decimal(
            str(
                s.query_one(
                    "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?",
                    (ing_id,),
                )[0]
            )
        )
        # 并发夹具：把结存压到"刚好一杯"，属于测试注入而不是业务写入，
        # 显式告知审计触发器跳过（ISSUE-027 决策 1 · 方案 B）
        stock_dao.begin_business_write(s)
        try:
            s.execute(
                "UPDATE tbl_ingredient SET qty_on_hand = ? WHERE ingredient_id = ?",
                (need_qty, ing_id),
            )
            s.commit()
        finally:
            stock_dao.end_business_write(s)

    barrier = threading.Barrier(2)
    results = []
    created_ids = []
    lock = threading.Lock()

    def worker(tag):
        barrier.wait()
        try:
            res = ordering.place_order(None, [item], role="CASHIER")
            with lock:
                created_ids.append(res["order_id"])
                results.append((tag, "ok", res["order_id"]))
        except BusinessRuleViolation as exc:
            with lock:
                results.append((tag, "rejected", str(exc)))
        except Exception as exc:
            with lock:
                results.append((tag, "unexpected", f"{type(exc).__name__}: {exc}"))

    t1 = threading.Thread(target=worker, args=("A",))
    t2 = threading.Thread(target=worker, args=("B",))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    try:
        statuses = sorted(r[1] for r in results)
        assert statuses == ["ok", "rejected"], f"并发结果异常: {results}"
        assert len(created_ids) == 1
    finally:
        for oid in created_ids:
            _purge_order(oid)
        with db.open_session() as s:
            stock_dao.begin_business_write(s)
            try:
                s.execute(
                    "UPDATE tbl_ingredient SET qty_on_hand = ? WHERE ingredient_id = ?",
                    (orig_qty, ing_id),
                )
                s.commit()
            finally:
                stock_dao.end_business_write(s)
            assert stock_dao.ledger_drift(s) == []
