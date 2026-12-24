"""低库存预警一键生成采购单与库存流水查看器的单元测试与路由集成测试。

不依赖实时 SQL Server，通过受控 fake DB / DAO 覆盖：
  1. purchase_dao 启用供应商、历史首选供应商推断、采购单号生成与建单 SQL；
  2. stock_dao.list_ledger_history 的原料/类型筛选、条数上限与 role_stocker 权限隔离；
  3. service.stock.create_purchase_orders_from_alerts 按供应商分组建单、单事务原子性、
     校验拦截（空选、<=0 数量、负单价、缺供应商、停用供应商、重复原料）与回滚；
  4. POST /manager/purchase-orders/from-alerts 的店长权限、STOCKER 403、CSRF 校验、
     闪现双单号确认提示及立即出现在待收货表并可由 STOCKER 收货的闭环；
  5. /stocker 页面上 MANAGER 可见采购单控件、STOCKER 只读且无控件、双方均可折叠/筛选库存流水。
"""

import contextlib
from datetime import date, datetime
from decimal import Decimal
import re

import pytest

from app import create_app
from config import Config
from dao import db, purchase_dao, stock_dao
from service import stock
from service.errors import BusinessRuleViolation, NotFound, PermissionDenied, ValidationError


class _RecordingSession:
    """记录 SQL 与参数调用，用于测试 DAO 层查询与事务提交/回滚。"""

    def __init__(self, query_results=None, identity_seq=None):
        self.calls = []
        self._query_results = list(query_results or [])
        self._identity_seq = list(identity_seq or [101, 102, 103])
        self.committed = False
        self.rolled_back = False

    def query(self, sql, params=()):
        self.calls.append(("query", " ".join(sql.split()), params))
        if self._query_results:
            return self._query_results.pop(0)
        return []

    def query_one(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, sql, params=()):
        self.calls.append(("execute", " ".join(sql.split()), params))
        return 1

    def identity(self):
        return self._identity_seq.pop(0) if self._identity_seq else 1

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


class _InMemoryStore:
    """支持建单 -> 待收货 -> 库管收货全闭环的内存模拟库。"""

    def __init__(self):
        self.suppliers = {
            1: (1, "S001", "晨光乳业", 1),
            2: (2, "S002", "闽南茶叶批发", 1),
            3: (3, "S003", "已停用供应商", 0),
        }
        self.ingredients = {
            7: (7, "I007", "植脂末（奶精）", "g", "1kg/袋", Decimal("2856.000"), Decimal("3000.000"), Decimal("15000.000"), Decimal("0.0220"), False, True),
            3: (3, "I003", "四季春茶", "g", "500g/包", Decimal("380.000"), Decimal("800.000"), Decimal("4000.000"), Decimal("0.0650"), False, True),
            9: (9, "I009", "淡奶油", "ml", "1L/盒", Decimal("420.000"), Decimal("1000.000"), Decimal("5000.000"), Decimal("0.0350"), False, True),
            60: (60, "I060", "老款糖浆", "ml", "2L/瓶", Decimal("0.000"), Decimal("500.000"), Decimal("2000.000"), Decimal("0.0150"), False, False),
        }
        self.alerts = [
            (7, "I007", "植脂末（奶精）", "g", "1kg/袋", Decimal("2856.000"), Decimal("3000.000"), Decimal("15000.000"), Decimal("12144.000"), "触及补货点", 3),
            (3, "I003", "四季春茶", "g", "500g/包", Decimal("380.000"), Decimal("800.000"), Decimal("4000.000"), Decimal("3620.000"), "严重不足", 2),
            (9, "I009", "淡奶油", "ml", "1L/盒", Decimal("420.000"), Decimal("1000.000"), Decimal("5000.000"), Decimal("4580.000"), "严重不足", 2),
        ]
        self.preferred_suppliers = {7: 1, 3: 2}
        self.purchase_orders = {}
        self.po_details = {}
        self.next_po_id = 100
        self.next_detail_id = 500
        self.ledger = [
            (1, datetime(2026, 9, 23, 9, 15), 7, "I007", "植脂末（奶精）", "g", "PURCHASE_IN", Decimal("2829.400"), "PURCHASE", 10, None, "PO20260919001", 1, "张店长", "晨光乳业整箱验收"),
            (2, datetime(2026, 9, 23, 11, 42), 9, "I009", "淡奶油", "ml", "SALES_USE", Decimal("-180.000"), "ORDER", None, 42, None, None, None, "幽兰拿铁 x2"),
            (3, datetime(2026, 9, 23, 13, 10), 3, "I003", "四季春茶", "g", "LOSS", Decimal("-200.000"), "MANUAL", None, None, None, 5, "陈静", "茶汤超时废弃"),
        ]
        self.sessions = []

    def patch(self, monkeypatch):
        store = self

        @contextlib.contextmanager
        def _open_session(_user=None, read_only=False):
            sess = _RecordingSession()
            store.sessions.append(sess)
            # 事务快照：若未 commit 则回滚到进入前状态
            snap_pos = dict(store.purchase_orders)
            snap_details = {k: dict(v) for k, v in store.po_details.items()}
            snap_next_po = store.next_po_id
            snap_next_det = store.next_detail_id
            try:
                yield sess
            except BaseException:
                sess.rollback()
                store.purchase_orders = snap_pos
                store.po_details = snap_details
                store.next_po_id = snap_next_po
                store.next_detail_id = snap_next_det
                raise
            finally:
                if not sess.committed and not read_only:
                    sess.rollback()
                    store.purchase_orders = snap_pos
                    store.po_details = snap_details
                    store.next_po_id = snap_next_po
                    store.next_detail_id = snap_next_det

        monkeypatch.setattr(db, "open_session", _open_session)
        monkeypatch.setattr(stock_dao, "list_ingredients", lambda _s: list(store.ingredients.values()))
        monkeypatch.setattr(stock_dao, "get_ingredient", lambda _s, iid: store.ingredients.get(iid))
        monkeypatch.setattr(stock_dao, "list_alerts", lambda _s: list(store.alerts))
        monkeypatch.setattr(stock_dao, "ledger_drift", lambda _s: [])

        def _list_ledger(_s, ingredient_id=None, ledger_type=None, limit=100, include_operator_name=True):
            rows = []
            for r in store.ledger:
                if ingredient_id is not None and r[2] != int(ingredient_id):
                    continue
                if ledger_type and r[6] != ledger_type:
                    continue
                if not include_operator_name:
                    r = r[:13] + (None,) + r[14:]
                rows.append(r)
            return rows[:limit]

        monkeypatch.setattr(stock_dao, "list_ledger_history", _list_ledger)
        monkeypatch.setattr(
            purchase_dao,
            "list_active_suppliers",
            lambda _s: [(s[0], s[1], s[2]) for s in store.suppliers.values() if s[3]],
        )
        monkeypatch.setattr(purchase_dao, "get_supplier", lambda _s, sid: store.suppliers.get(sid))
        monkeypatch.setattr(purchase_dao, "list_preferred_suppliers", lambda _s: dict(store.preferred_suppliers))

        def _next_po_no(_s, order_date=None):
            target = order_date or date.today()
            prefix = "PO" + target.strftime("%Y%m%d")
            existing = [
                int(po["purchase_no"][len(prefix):])
                for po in store.purchase_orders.values()
                if po["purchase_no"].startswith(prefix)
            ]
            return "%s%03d" % (prefix, (max(existing) + 1) if existing else 1)

        def _create_po(_s, purchase_no, supplier_id, order_date, ordered_by):
            po_id = store.next_po_id
            store.next_po_id += 1
            store.purchase_orders[po_id] = {
                "purchase_order_id": po_id,
                "purchase_no": purchase_no,
                "supplier_id": supplier_id,
                "order_date": order_date,
                "order_status": "ORDERED",
                "ordered_by": ordered_by,
                "received_by": None,
            }
            return po_id

        def _add_detail(_s, purchase_order_id, ingredient_id, qty_ordered, unit_price):
            det_id = store.next_detail_id
            store.next_detail_id += 1
            store.po_details[det_id] = {
                "purchase_order_detail_id": det_id,
                "purchase_order_id": purchase_order_id,
                "ingredient_id": ingredient_id,
                "qty_ordered": Decimal(str(qty_ordered)),
                "qty_received": Decimal("0"),
                "unit_price": Decimal(str(unit_price)),
            }

        def _list_open_lines(_s):
            out = []
            for det in store.po_details.values():
                po = store.purchase_orders[det["purchase_order_id"]]
                if po["order_status"] in ("ACCEPTED", "CANCELLED"):
                    continue
                rem = det["qty_ordered"] - det["qty_received"]
                if rem <= 0:
                    continue
                ing = store.ingredients[det["ingredient_id"]]
                sup = store.suppliers[po["supplier_id"]]
                out.append(
                    (
                        det["purchase_order_detail_id"],
                        po["purchase_order_id"],
                        po["purchase_no"],
                        po["order_status"],
                        ing[0],
                        ing[1],
                        ing[2],
                        ing[3],
                        det["qty_ordered"],
                        det["qty_received"],
                        rem,
                        det["unit_price"],
                        sup[2],
                    )
                )
            return out

        def _get_line(_s, detail_id):
            det = store.po_details.get(detail_id)
            if not det:
                return None
            po = store.purchase_orders[det["purchase_order_id"]]
            ing = store.ingredients[det["ingredient_id"]]
            rem = det["qty_ordered"] - det["qty_received"]
            return (
                det["purchase_order_detail_id"],
                po["purchase_order_id"],
                ing[0],
                ing[2],
                ing[3],
                det["qty_ordered"],
                det["qty_received"],
                rem,
                po["order_status"],
            )

        def _add_received(_s, detail_id, qty):
            det = store.po_details[detail_id]
            if det["qty_received"] + qty > det["qty_ordered"]:
                return 0
            det["qty_received"] += qty
            return 1

        def _count_open(_s, po_id):
            return sum(
                1
                for d in store.po_details.values()
                if d["purchase_order_id"] == po_id and d["qty_ordered"] > d["qty_received"]
            )

        def _mark_received(_s, po_id, receiver_id):
            store.purchase_orders[po_id]["order_status"] = "ACCEPTED"
            store.purchase_orders[po_id]["received_by"] = receiver_id
            return 1

        def _apply_movement(_s, ingredient_id, delta, ledger_type, ref_type, remark=None, purchase_order_id=None, order_id=None, operator_id=None):
            ing = store.ingredients[ingredient_id]
            po_no = store.purchase_orders[purchase_order_id]["purchase_no"] if purchase_order_id else None
            store.ledger.insert(
                0,
                (
                    len(store.ledger) + 1,
                    datetime(2026, 9, 23, 15, 0),
                    ingredient_id,
                    ing[1],
                    ing[2],
                    ing[3],
                    ledger_type,
                    Decimal(str(delta)),
                    ref_type,
                    purchase_order_id,
                    order_id,
                    po_no,
                    operator_id,
                    "陈静" if operator_id == 5 else "张店长",
                    remark,
                ),
            )

        monkeypatch.setattr(purchase_dao, "next_purchase_no", _next_po_no)
        monkeypatch.setattr(purchase_dao, "create_purchase_order", _create_po)
        monkeypatch.setattr(purchase_dao, "add_purchase_order_detail", _add_detail)
        monkeypatch.setattr(purchase_dao, "list_open_lines", _list_open_lines)
        monkeypatch.setattr(purchase_dao, "get_line", _get_line)
        monkeypatch.setattr(purchase_dao, "add_received", _add_received)
        monkeypatch.setattr(purchase_dao, "count_open_lines", _count_open)
        monkeypatch.setattr(purchase_dao, "mark_order_received", _mark_received)
        monkeypatch.setattr(stock_dao, "apply_movement", _apply_movement)


@pytest.fixture()
def app():
    instance = create_app(Config)
    instance.config.update(TESTING=True)
    return instance


@pytest.fixture()
def client(app):
    with app.test_client() as c:
        yield c


def _set_staff(client, role="MANAGER", employee_id=1, name="张店长"):
    with client.session_transaction() as sess:
        sess["staff"] = {"employee_id": employee_id, "employee_name": name, "role": role}


# ---------------------------------------------------------------- 1. DAO 层查询契约


def test_purchase_dao_preferred_suppliers_and_next_po_no():
    s = _RecordingSession(
        query_results=[
            [(7, 1), (3, 2)],
            [("PO20261223007",)],
            [],
        ]
    )
    pref = purchase_dao.list_preferred_suppliers(s)
    assert pref == {7: 1, 3: 2}
    assert "ROW_NUMBER()" in s.calls[0][1]
    assert "tbl_purchase_order_detail" in s.calls[0][1]
    assert "sup.is_active = 1" in s.calls[0][1]

    po_next = purchase_dao.next_purchase_no(s, order_date=date(2026, 12, 23))
    assert po_next == "PO20261223008"
    assert "UPDLOCK, HOLDLOCK" in s.calls[1][1]

    po_first = purchase_dao.next_purchase_no(s, order_date=date(2026, 12, 24))
    assert po_first == "PO20261224001"


def test_stock_dao_list_ledger_history_filters_and_operator_join():
    s_mgr = _RecordingSession(query_results=[[]])
    stock_dao.list_ledger_history(
        s_mgr, ingredient_id=7, ledger_type="PURCHASE_IN", limit=100, include_operator_name=True
    )
    kind, sql, params = s_mgr.calls[0]
    assert kind == "query"
    assert "LEFT JOIN tbl_employee e" in sql
    assert "l.ingredient_id = ?" in sql
    assert "l.ledger_type = ?" in sql
    assert params == (100, 7, "PURCHASE_IN")

    # STOCKER 路径不关联 tbl_employee，防止触发 SQL Server 229
    s_stk = _RecordingSession(query_results=[[]])
    stock_dao.list_ledger_history(s_stk, include_operator_name=False)
    _, sql_stk, params_stk = s_stk.calls[0]
    assert "tbl_employee" not in sql_stk
    assert params_stk == (100,)


# ---------------------------------------------------------------- 2. Service 层事务建单与校验


def test_create_po_from_alerts_groups_by_supplier_and_commits(monkeypatch):
    store = _InMemoryStore()
    store.patch(monkeypatch)

    created = stock.create_purchase_orders_from_alerts(
        "MANAGER",
        ordered_by=1,
        items=[
            {"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "12144", "unit_price": "0.0220"},
            {"ingredient_id": "9", "supplier_id": "1", "qty_ordered": "4580", "unit_price": "0.0350"},
            {"ingredient_id": "3", "supplier_id": "2", "qty_ordered": "3620", "unit_price": "0.0650"},
        ],
        order_date=date(2026, 9, 23),
    )

    assert len(created) == 2
    assert created[0]["purchase_no"] == "PO20260923001"
    assert created[0]["supplier_name"] == "晨光乳业"
    assert created[0]["line_count"] == 2
    assert created[1]["purchase_no"] == "PO20260923002"
    assert created[1]["supplier_name"] == "闽南茶叶批发"
    assert created[1]["line_count"] == 1
    assert store.sessions[-1].committed is True
    assert all(po["order_status"] == "ORDERED" for po in store.purchase_orders.values())
    assert all(d["qty_received"] == Decimal("0") for d in store.po_details.values())


@pytest.mark.parametrize(
    "bad_items,err_cls,expected_msg",
    [
        ([], ValidationError, "请至少勾选一条低库存原料"),
        (
            [{"ingredient_id": "7", "supplier_id": "", "qty_ordered": "10", "unit_price": "0.02"}],
            ValidationError,
            "请选择供应商",
        ),
        (
            [{"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "0", "unit_price": "0.02"}],
            ValidationError,
            "采购数量必须大于 0",
        ),
        (
            [{"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "-5", "unit_price": "0.02"}],
            ValidationError,
            "采购数量必须大于 0",
        ),
        (
            [{"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "10", "unit_price": "-0.01"}],
            ValidationError,
            "单价不能小于 0",
        ),
        (
            [
                {"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "10", "unit_price": "0.02"},
                {"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "20", "unit_price": "0.02"},
            ],
            ValidationError,
            "不能包含重复原料",
        ),
        (
            [
                {"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "10", "unit_price": "0.02"},
                {"ingredient_id": "3", "supplier_id": "3", "qty_ordered": "10", "unit_price": "0.05"},
            ],
            ValidationError,
            "不存在或已停用",
        ),
        (
            [{"ingredient_id": "60", "supplier_id": "1", "qty_ordered": "10", "unit_price": "0.02"}],
            BusinessRuleViolation,
            "已停用",
        ),
        (
            [{"ingredient_id": "999", "supplier_id": "1", "qty_ordered": "10", "unit_price": "0.02"}],
            NotFound,
            "原料不存在",
        ),
    ],
)
def test_create_po_validation_and_rollback(monkeypatch, bad_items, err_cls, expected_msg):
    store = _InMemoryStore()
    store.patch(monkeypatch)

    with pytest.raises(err_cls) as exc_info:
        stock.create_purchase_orders_from_alerts("MANAGER", ordered_by=1, items=bad_items)
    assert expected_msg in exc_info.value.message or "供应商" in exc_info.value.message
    assert store.purchase_orders == {}
    assert store.po_details == {}
    if store.sessions:
        assert store.sessions[-1].committed is False
        assert store.sessions[-1].rolled_back is True


def test_create_po_service_blocks_stocker():
    with pytest.raises(PermissionDenied):
        stock.create_purchase_orders_from_alerts(
            "STOCKER",
            ordered_by=5,
            items=[{"ingredient_id": "7", "supplier_id": "1", "qty_ordered": "10", "unit_price": "0.02"}],
        )


# ---------------------------------------------------------------- 3. Web 闭环：建单 -> 待收货 -> 库管收货


def test_manager_creates_two_pos_and_stocker_receives_them(client, monkeypatch):
    store = _InMemoryStore()
    store.patch(monkeypatch)

    # 1. 店长打开 /stocker 看到采购单控件和预填供应商
    _set_staff(client, "MANAGER", employee_id=1, name="张店长")
    alerts_page = client.get("/stocker?tab=alerts").get_data(as_text=True)
    assert "/manager/purchase-orders/from-alerts" in alerts_page
    assert 'id="generate-po-btn"' in alerts_page
    assert 'name="selected_ingredient_ids"' in alerts_page
    assert "晨光乳业" in alerts_page
    assert "闽南茶叶批发" in alerts_page

    # 2. 店长勾选两家不同供应商的 2 条预警并提交
    resp = client.post(
        "/manager/purchase-orders/from-alerts",
        data={
            "selected_ingredient_ids": ["7", "3"],
            "supplier_id_7": "1",
            "qty_ordered_7": "12144",
            "unit_price_7": "0.0220",
            "supplier_id_3": "2",
            "qty_ordered_3": "3620",
            "unit_price_3": "0.0650",
        },
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/stocker?tab=receive")

    # 3. 闪现提示含两张新 PO 单号，且立即出现在待收货表中（qty_received=0）
    receive_page = client.get(resp.headers["Location"]).get_data(as_text=True)
    po_numbers = [po["purchase_no"] for po in store.purchase_orders.values()]
    assert len(po_numbers) == 2
    for po_no in po_numbers:
        assert po_no in receive_page
    assert "已生成 2 张采购单" in receive_page
    assert "待收货采购明细（2 条）" in receive_page

    # 4. 库管员登录收货无报错
    _set_staff(client, "STOCKER", employee_id=5, name="陈静")
    for det_id, det in list(store.po_details.items()):
        r_recv = client.post(
            "/stocker/receive",
            data={"detail_id": str(det_id), "qty": str(det["qty_ordered"]), "tab": "receive"},
        )
        assert r_recv.status_code == 302
    assert all(po["order_status"] == "ACCEPTED" for po in store.purchase_orders.values())


def test_stocker_cannot_see_po_controls_and_gets_403_on_post(monkeypatch):
    store = _InMemoryStore()
    store.patch(monkeypatch)

    instance = create_app(Config)
    instance.config.update(TESTING=True, CSRF_TEST_ENFORCE=True)
    with instance.test_client() as c:
        _set_staff(c, "STOCKER", employee_id=5, name="陈静")
        page = c.get("/stocker?tab=alerts").get_data(as_text=True)
        assert "/manager/purchase-orders/from-alerts" not in page
        assert 'id="generate-po-btn"' not in page
        assert 'name="selected_ingredient_ids"' not in page

        token = re.search(r'name="csrf_token"\s+value="([^"]+)"', page).group(1)
        denied = c.post(
            "/manager/purchase-orders/from-alerts",
            data={
                "csrf_token": token,
                "selected_ingredient_ids": ["7"],
                "supplier_id_7": "1",
                "qty_ordered_7": "10",
                "unit_price_7": "0.02",
            },
        )
        assert denied.status_code == 403
        assert "当前岗位无权进入该页面" in denied.get_data(as_text=True)

        # 店长缺少 CSRF 也必须 403
        _set_staff(c, "MANAGER", employee_id=1, name="张店长")
        no_csrf = c.post(
            "/manager/purchase-orders/from-alerts",
            data={"selected_ingredient_ids": ["7"], "supplier_id_7": "1", "qty_ordered_7": "10", "unit_price_7": "0.02"},
        )
        assert no_csrf.status_code == 403


def test_manager_invalid_po_submission_flashes_error(client, monkeypatch):
    store = _InMemoryStore()
    store.patch(monkeypatch)
    _set_staff(client, "MANAGER", employee_id=1, name="张店长")

    resp = client.post(
        "/manager/purchase-orders/from-alerts",
        data={
            "selected_ingredient_ids": ["7"],
            "supplier_id_7": "3",  # 停用供应商
            "qty_ordered_7": "100",
            "unit_price_7": "0.02",
        },
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/stocker?tab=alerts")
    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "alert-danger" in html
    assert "不存在或已停用" in html
    assert store.purchase_orders == {}


# ---------------------------------------------------------------- 4. 库存流水查看器（双角色 + 筛选）


@pytest.mark.parametrize("role", ["STOCKER", "MANAGER"])
def test_ledger_panel_filterable_for_stocker_and_manager(client, monkeypatch, role):
    store = _InMemoryStore()
    store.patch(monkeypatch)
    _set_staff(client, role, employee_id=5 if role == "STOCKER" else 1, name="陈静" if role == "STOCKER" else "张店长")

    # 默认折叠（无 <details>，采用 Bootstrap collapse）
    base_html = client.get("/stocker").get_data(as_text=True)
    assert "<details" not in base_html
    assert "库存流水记录" in base_html
    assert 'id="ledgerCollapse"' in base_html
    assert "+2829.4 g" in base_html
    assert "-200 g" in base_html
    assert "2026-09-23 09:15" in base_html

    # 按变动类型 LOSS 筛选 -> 面板自动展开，仅显示报损记录
    loss_html = client.get("/stocker?ledger_type=LOSS").get_data(as_text=True)
    assert 'class="collapse show" id="ledgerCollapse"' in loss_html
    assert "茶汤超时废弃" in loss_html
    assert "晨光乳业整箱验收" not in loss_html

    # 按原料 + 类型组合筛选
    ing_html = client.get("/stocker?ledger_ingredient_id=7&ledger_type=PURCHASE_IN").get_data(as_text=True)
    assert "晨光乳业整箱验收" in ing_html
    assert "PO20260919001" in ing_html
    assert "幽兰拿铁 x2" not in ing_html
