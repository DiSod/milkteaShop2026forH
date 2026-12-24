"""会话合并与只读回滚优化的回归与往返计数测试。

通过替换 ``pyodbc.connect`` 记录真实 ``db.open_session`` 生命周期内的每一次
连接建立、SQL 执行（含 ``EXECUTE AS USER`` 与 ``REVERT``）、``rollback()``、
``commit()`` 与关闭动作，验证：

  1. ``open_session(..., read_only=True)`` 在正常退出时跳过 ``rollback()``，
     仅执行 ``REVERT`` 后关闭游标与连接；异常退出时仍安全回滚并清理。
  2. ``GET /``：1 次会话、6 次数据库往返、0 次 rollback。
  3. ``GET /maker``：1 次会话、6 次数据库往返、0 次 rollback。
  4. ``GET /cashier``：1 次会话、5 次数据库往返、0 次 rollback。
  5. ``POST /cashier/order``（带会员手机号）：1 次可写会话、1 次 commit、0 次 rollback。
  6. 非法手机号 / 空购物车在打开数据库会话前快速失败（0 次会话）。
  7. 原有单功能服务函数在不传 ``session`` 时保持完全向后兼容。
"""

from datetime import datetime
from decimal import Decimal

import pytest

from app import create_app
from config import Config
from dao import db
from dao.errors import DaoError
from service import cashier, catalog, coupons, maker, ordering
from service.errors import ValidationError


class _FakeCursor:
    def __init__(self, tracker, responder):
        self._tracker = tracker
        self._responder = responder
        self.description = None
        self.rowcount = 0
        self._rows = []
        self.closed = False

    def execute(self, sql, params=()):
        text = " ".join(sql.split())
        self._tracker["round_trips"].append(("execute", text, params))
        if text.startswith("EXECUTE AS USER") or text == "REVERT":
            self.description = None
            self._rows = []
            self.rowcount = -1
            return
        rows = self._responder(text, params)
        if rows is None:
            self.description = None
            self._rows = []
            self.rowcount = 1
        else:
            self.description = [("col",)]
            self._rows = list(rows)
            self.rowcount = len(self._rows)

    def nextset(self):
        return False

    def fetchall(self):
        return list(self._rows)

    def close(self):
        self.closed = True
        self._tracker["cursor_closes"] += 1


class _FakeConnection:
    def __init__(self, tracker, responder):
        self._tracker = tracker
        self._responder = responder
        self.closed = False

    def cursor(self):
        cur = _FakeCursor(self._tracker, self._responder)
        self._tracker["cursors"].append(cur)
        return cur

    def commit(self):
        self._tracker["commits"] += 1
        self._tracker["round_trips"].append(("commit", None, None))

    def rollback(self):
        self._tracker["rollbacks"] += 1
        self._tracker["round_trips"].append(("rollback", None, None))

    def close(self):
        self.closed = True
        self._tracker["conn_closes"] += 1


def _default_responder(sql: str, params):
    if "FROM vw_product_stock_availability" in sql and "product_id, product_code" in sql:
        return [
            (1, "P001", "招牌珍珠奶茶", "经典奶茶", 1, "中杯", Decimal("14.00"), 20, 0, "充足在售"),
            (1, "P001", "招牌珍珠奶茶", "经典奶茶", 2, "大杯", Decimal("16.00"), 15, 0, "充足在售"),
        ]
    if "FROM vw_product_stock_availability" in sql and "product_code, product_name, cup_spec_name" in sql:
        return [
            ("P001", "招牌珍珠奶茶", "中杯", 20, 0, "充足在售"),
            ("P001", "招牌珍珠奶茶", "大杯", 3, 0, "紧张预警"),
        ]
    if "FROM tbl_spec_option" in sql:
        return [
            (1, "CUP", "M", "中杯", Decimal("0.00"), 1),
            (2, "CUP", "L", "大杯", Decimal("2.00"), 2),
            (3, "SUGAR", "HALF", "半糖", Decimal("0.00"), 1),
            (4, "ICE", "LESS", "少冰", Decimal("0.00"), 1),
        ]
    if "FROM vw_topping_stock_availability" in sql:
        return [
            (1, "T01", "黑糖珍珠", Decimal("2.00"), Decimal("20"), 0, 1, "充足在售"),
        ]
    if "FROM tbl_topping" in sql:
        return [
            (1, "T01", "黑糖珍珠", Decimal("2.00")),
        ]
    if "FROM tbl_coupon c" in sql and "c.status = 'UNUSED'" in sql:
        return [
            (10, "CPN-001", "满20减3", Decimal("3.00"), Decimal("20.00"), datetime(2026, 12, 31, 23, 59)),
        ]
    if "FROM tbl_coupon c" in sql:
        return [
            (
                10,
                "CPN-001",
                "满20减3",
                Decimal("3.00"),
                Decimal("20.00"),
                datetime(2026, 1, 1, 0, 0),
                datetime(2026, 12, 31, 23, 59),
                "UNUSED",
                None,
                "AVAILABLE",
            ),
        ]
    if "FROM tbl_order_header" in sql and "order_status IN ('PENDING', 'MAKING', 'READY')" in sql:
        return [
            (101, "ORD202612210001", 1, "PENDING", datetime(2026, 12, 21, 10, 30), Decimal("14.00")),
        ]
    if "FROM tbl_member" in sql and "member_phone = ?" in sql:
        if params == ("13800000001",):
            return [(1, "M001", "张三", "13800000001", 50)]
        return []
    if "EXEC dbo.usp_create_order" in sql:
        return [(202, "ORD202612210002", 2, Decimal("14.00"), 14, 1, Decimal("0.00"), None)]
    return []


@pytest.fixture()
def instrumented_db(monkeypatch):
    tracker = {
        "sessions": [],
        "connects": 0,
        "commits": 0,
        "rollbacks": 0,
        "conn_closes": 0,
        "cursor_closes": 0,
        "cursors": [],
        "conns": [],
        "round_trips": [],
        "responder": _default_responder,
    }

    def _fake_connect(_conn_str, autocommit=False, timeout=5):
        tracker["connects"] += 1
        conn = _FakeConnection(tracker, tracker["responder"])
        tracker["conns"].append(conn)
        return conn

    orig_open_session = db.open_session

    def _wrapped_open_session(db_user=None, read_only: bool = False):
        tracker["sessions"].append({"db_user": db_user, "read_only": read_only})
        return orig_open_session(db_user=db_user, read_only=read_only)

    monkeypatch.setattr(db.pyodbc, "connect", _fake_connect)
    monkeypatch.setattr(db, "open_session", _wrapped_open_session)
    return tracker


@pytest.fixture()
def client():
    app = create_app(Config)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c


# ------------------------------------------------------------ open_session 行为


def test_open_session_read_only_skips_rollback_and_reverts(instrumented_db):
    with db.open_session("usr_test_cashier", read_only=True) as s:
        s.query("SELECT 1")

    assert instrumented_db["connects"] == 1
    assert instrumented_db["rollbacks"] == 0
    assert instrumented_db["commits"] == 0
    assert instrumented_db["cursor_closes"] == 1
    assert instrumented_db["conn_closes"] == 1
    sqls = [sql for kind, sql, _ in instrumented_db["round_trips"] if kind == "execute"]
    assert sqls == ["EXECUTE AS USER = N'usr_test_cashier'", "SELECT 1", "REVERT"]


def test_open_session_read_only_exception_still_reverts_and_closes(instrumented_db):
    with pytest.raises(RuntimeError, match="boom"):
        with db.open_session("usr_test_cashier", read_only=True) as s:
            s.query("SELECT 1")
            raise RuntimeError("boom")

    assert instrumented_db["connects"] == 1
    assert instrumented_db["rollbacks"] == 1
    assert instrumented_db["cursor_closes"] == 1
    assert instrumented_db["conn_closes"] == 1
    sqls = [sql for kind, sql, _ in instrumented_db["round_trips"] if kind == "execute"]
    assert sqls[-1] == "REVERT"


def test_open_session_writable_retains_rollback_on_uncommitted_exit(instrumented_db):
    with db.open_session("usr_test_cashier") as s:
        s.query("SELECT 1")

    assert instrumented_db["connects"] == 1
    assert instrumented_db["rollbacks"] == 1
    assert instrumented_db["commits"] == 0
    sqls = [sql for kind, sql, _ in instrumented_db["round_trips"] if kind == "execute"]
    assert sqls[-1] == "REVERT"


def test_open_session_rejects_disallowed_db_user_before_connect(instrumented_db):
    with pytest.raises(DaoError):
        with db.open_session("evil_user", read_only=True):
            pass
    assert instrumented_db["connects"] == 0


# ------------------------------------------------------------ 四条核心路由回归


def test_member_menu_route_uses_single_read_only_session(client, instrumented_db):
    with client.session_transaction() as sess:
        sess["member"] = {
            "member_id": 1,
            "member_code": "M001",
            "member_name": "张三",
            "member_phone": "13800000001",
            "points_balance": 50,
        }

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "招牌珍珠奶茶" in html
    assert "黑糖珍珠" in html
    assert "满20减3" in html

    assert len(instrumented_db["sessions"]) == 1
    assert instrumented_db["sessions"][0] == {"db_user": "usr_test_cashier", "read_only": True}
    assert instrumented_db["connects"] == 1
    assert instrumented_db["rollbacks"] == 0
    assert len(instrumented_db["round_trips"]) == 6


def test_maker_board_route_uses_single_read_only_session(client, instrumented_db):
    with client.session_transaction() as sess:
        sess["staff"] = {
            "employee_id": 3,
            "employee_code": "E003",
            "employee_name": "王制作",
            "role": "MAKER",
        }

    resp = client.get("/maker")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "ORD202612210001" in html
    assert "招牌珍珠奶茶" in html

    assert len(instrumented_db["sessions"]) == 1
    assert instrumented_db["sessions"][0] == {"db_user": "usr_test_maker", "read_only": True}
    assert instrumented_db["connects"] == 1
    assert instrumented_db["rollbacks"] == 0
    # PR #1 为 KDS 小票批量查明细增加了 1 次 list_queue_items 查询（仍在同一只读会话内）
    assert len(instrumented_db["round_trips"]) == 7


def test_cashier_index_route_uses_single_read_only_session(client, instrumented_db):
    with client.session_transaction() as sess:
        sess["staff"] = {
            "employee_id": 2,
            "employee_code": "E002",
            "employee_name": "李娜",
            "role": "CASHIER",
        }

    resp = client.get("/cashier")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "招牌珍珠奶茶" in html
    assert "黑糖珍珠" in html

    assert len(instrumented_db["sessions"]) == 1
    assert instrumented_db["sessions"][0] == {"db_user": "usr_test_cashier", "read_only": True}
    assert instrumented_db["connects"] == 1
    assert instrumented_db["rollbacks"] == 0
    assert len(instrumented_db["round_trips"]) == 5


def test_cashier_order_with_member_phone_uses_single_writable_session(client, instrumented_db):
    with client.session_transaction() as sess:
        sess["staff"] = {
            "employee_id": 2,
            "employee_code": "E002",
            "employee_name": "李娜",
            "role": "CASHIER",
        }

    resp = client.post(
        "/cashier/order",
        data={
            "member_phone": "13800000001",
            "product_id": "1",
            "cup_spec_id": "1",
            "sugar_spec_id": "3",
            "ice_spec_id": "4",
            "qty": "1",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/cashier")

    assert len(instrumented_db["sessions"]) == 1
    assert instrumented_db["sessions"][0] == {"db_user": "usr_test_cashier", "read_only": False}
    assert instrumented_db["connects"] == 1
    assert instrumented_db["commits"] == 1
    assert instrumented_db["rollbacks"] == 0


def test_cashier_place_validates_before_opening_session(client, instrumented_db):
    with client.session_transaction() as sess:
        sess["staff"] = {
            "employee_id": 2,
            "employee_code": "E002",
            "employee_name": "李娜",
            "role": "CASHIER",
        }

    bad_phone = client.post(
        "/cashier/order",
        data={
            "member_phone": "12345",
            "product_id": "1",
            "cup_spec_id": "1",
            "sugar_spec_id": "3",
            "ice_spec_id": "4",
            "qty": "1",
        },
        follow_redirects=False,
    )
    assert bad_phone.status_code == 303
    with client.session_transaction() as sess:
        assert ("error", "手机号必须是 11 位数字") in (sess.get("_flashes") or [])

    empty_cart = client.post(
        "/cashier/order",
        data={"member_phone": "13800000001"},
        follow_redirects=False,
    )
    assert empty_cart.status_code == 303
    with client.session_transaction() as sess:
        assert any("请至少选择一个商品" in msg for _cat, msg in (sess.get("_flashes") or []))

    # 校验阶段不打开任何数据库连接（不跟随 303 跳转至 GET /cashier）
    assert instrumented_db["connects"] == 0
    assert instrumented_db["sessions"] == []


def test_cashier_place_unknown_phone_rolls_back_single_session(instrumented_db):
    item = {
        "product_id": 1,
        "cup_spec_id": 1,
        "sugar_spec_id": 3,
        "ice_spec_id": 4,
        "qty": 1,
        "toppings": [],
    }
    with pytest.raises(ValidationError, match="没有找到该手机号"):
        cashier.place("CASHIER", "13900000000", [item])

    assert instrumented_db["connects"] == 1
    assert instrumented_db["commits"] == 0
    assert instrumented_db["rollbacks"] == 1


# ------------------------------------------------------------ 单函数向后兼容


def test_standalone_service_helpers_remain_backward_compatible(instrumented_db):
    assert len(catalog.menu("MEMBER")) == 2
    assert len(catalog.menu_cards("MEMBER")["available"]) == 1
    assert len(catalog.options("MEMBER")["specs"]["CUP"]) == 2
    assert len(catalog.makeable("MAKER")) == 2

    connects_before_makeable_cards = instrumented_db["connects"]
    cards = catalog.makeable_cards("MAKER")
    assert cards["cup_names"] == ["中杯", "大杯"]
    assert len(cards["attention"]) == 1
    assert instrumented_db["connects"] - connects_before_makeable_cards == 1

    assert len(coupons.available(1)) == 1
    assert coupons.wallet(1)["total"] == 1
    assert len(maker.board("MAKER")) == 1
    assert cashier.resolve_member("CASHIER", "13800000001")["member_name"] == "张三"
    assert cashier.resolve_member("CASHIER", "") is None

    # 以上均为只读查询，不应触发任何 rollback
    assert instrumented_db["rollbacks"] == 0

    placed = ordering.place_order(
        1,
        [
            {
                "product_id": 1,
                "cup_spec_id": 1,
                "sugar_spec_id": 3,
                "ice_spec_id": 4,
                "qty": 1,
                "toppings": [],
            }
        ],
        role="MEMBER",
    )
    assert placed["order_no"] == "ORD202612210002"
    assert instrumented_db["commits"] == 1
    assert instrumented_db["rollbacks"] == 0
