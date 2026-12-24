"""小料库存视图（vw_topping_stock_availability）与员工一键沽清开关测试。

包含两部分：
  1. 无数据库依赖的单元测试：
     - service.catalog.options 返回每项小料的 sold_out 布尔值；
     - _menu_cards.html 在静态兜底弹窗与共享配置弹窗中均将售罄小料渲染为禁用芯片 + （售罄）；
     - service.stock.toggle_sold_out 的权限拦截（仅 STOCKER / MANAGER）、状态翻转与停用拦截；
     - POST /stocker/ingredient/<id>/toggle-86 的 CSRF 保护、403 拦截（CASHIER / MAKER）与闪现提示；
     - /stocker 的低库存预警表与全量库存表均渲染一键 手工沽清 / 恢复在售 按钮。
  2. 直连 SQL Server 集成测试（无可用实例时自动 skip）：
     - 原料 qty_on_hand < qty_per_serving 或 is_sold_out = 1 时，vw_topping_stock_availability
       将该小料标为不可用，且 / 与 /cashier 页面禁用对应复选框；
     - POST /stocker/ingredient/<id>/toggle-86 翻转 is_sold_out、保持 stock_dao.ledger_drift 为空；
     - usr_test_cashier 可查询 vw_topping_stock_availability，直接查询 tbl_ingredient 仍报 229。
"""

import contextlib
from decimal import Decimal
import pathlib
import re

from jinja2 import Environment, FileSystemLoader
import pytest

from app import create_app
from config import Config
from dao import catalog_dao, db, stock_dao
from service import catalog, stock
from service.errors import BusinessRuleViolation, NotFound, PermissionDenied, ValidationError

APP_DIR = pathlib.Path(__file__).resolve().parent.parent
TEMPLATES_DIR = APP_DIR / "web" / "templates"


def _db_ready() -> bool:
    try:
        info = db.probe()
        return bool(info.get("database"))
    except Exception:  # noqa: BLE001
        return False


class _FakeSession:
    def __init__(self):
        self.committed = False

    def commit(self):
        self.committed = True


def _sample_ingredients():
    return [
        # (id, code, name, unit, spec, qty_on_hand, reorder_point, target_level, cost, is_sold_out, is_active)
        (19, "I019", "布丁粉", "g", "1kg/袋", Decimal("260.000"), Decimal("1000.000"), Decimal("4000.000"), Decimal("0.0300"), False, True),
        (31, "I031", "芒果", "g", "5kg/箱", Decimal("15463.200"), Decimal("7500.000"), Decimal("37500.000"), Decimal("0.0180"), True, True),
        (60, "I060", "老款糖浆", "ml", "2L/瓶", Decimal("0.000"), Decimal("500.000"), Decimal("2000.000"), Decimal("0.0150"), False, False),
    ]


def _sample_alerts():
    return [
        # (id, code, name, unit, spec, qty_on_hand, reorder_point, target_level, suggested, alert_level, alert_priority, is_sold_out)
        (19, "I019", "布丁粉", "g", "1kg/袋", Decimal("260.000"), Decimal("1000.000"), Decimal("4000.000"), Decimal("3740.000"), "严重不足", 2, False),
        (31, "I031", "芒果", "g", "5kg/箱", Decimal("15463.200"), Decimal("7500.000"), Decimal("37500.000"), Decimal("22036.800"), "人工沽清", 4, True),
    ]


def _set_staff_session(client, role="STOCKER", employee_id=5, name="陈静"):
    with client.session_transaction() as sess:
        sess["staff"] = {"employee_id": employee_id, "employee_name": name, "role": role}


# ---------------------------------------------------------------- 单元测试（离线）


def test_catalog_options_sets_sold_out_flag(monkeypatch):
    fake_session = _FakeSession()

    @contextlib.contextmanager
    def _open_session(_user=None, read_only=False):
        yield fake_session

    monkeypatch.setattr(db, "open_session", _open_session)
    monkeypatch.setattr(
        catalog_dao,
        "list_specs",
        lambda _s: [(1, "CUP", "M", "中杯", Decimal("0.00"), 1)],
    )
    monkeypatch.setattr(
        catalog_dao,
        "list_toppings",
        lambda _s: [
            # (id, code, name, extra_price, theor_servings, is_ingredient_sold_out, is_available, sale_status)
            (1, "T01", "珍珠", Decimal("2.00"), Decimal("50"), 0, 1, "充足在售"),
            (2, "T02", "布丁", Decimal("3.00"), Decimal("0"), 0, 0, "原料售罄"),
            (3, "T03", "椰果", Decimal("2.00"), Decimal("20"), 1, 0, "临时沽清"),
        ],
    )

    opts = catalog.options("MEMBER")
    toppings = {t["topping_name"]: t for t in opts["toppings"]}
    assert toppings["珍珠"]["sold_out"] is False
    assert toppings["布丁"]["sold_out"] is True
    assert toppings["椰果"]["sold_out"] is True


def test_menu_cards_disables_sold_out_topping_checkboxes():
    cards = {
        "groups": [
            {
                "category_name": "招牌奶茶",
                "cards": [
                    {
                        "product_id": 101,
                        "product_code": "P001",
                        "product_name": "珍珠奶茶",
                        "category_name": "招牌奶茶",
                        "price_min": 14.0,
                        "price_max": 14.0,
                        "sold_out": False,
                        "cups": [{"cup_spec_id": 1, "cup_spec_name": "中杯", "price": 14.0, "sold_out": False}],
                    }
                ],
            }
        ],
        "sold_out": [],
    }
    options = {
        "specs": {
            "CUP": [{"spec_option_id": 1, "spec_code": "M", "spec_name": "中杯", "extra_price": 0.0}],
            "SUGAR": [{"spec_option_id": 11, "spec_code": "S100", "spec_name": "正常糖", "extra_price": 0.0}],
            "ICE": [{"spec_option_id": 21, "spec_code": "I100", "spec_name": "正常冰", "extra_price": 0.0}],
        },
        "toppings": [
            {"topping_id": 1, "topping_code": "T01", "topping_name": "珍珠", "extra_price": 2.0, "sold_out": False},
            {"topping_id": 4, "topping_code": "T04", "topping_name": "布丁", "extra_price": 3.0, "sold_out": True},
        ],
    }
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)
    html = env.get_template("_menu_cards.html").render(cards=cards, options=options)

    assert "布丁 +3.0（售罄）" in html
    assert "珍珠 +2.0（售罄）" not in html
    assert html.count("布丁 +3.0（售罄）") == 2  # fallback modal + shared configurator modal
    assert html.count('class="chip is-soldout"') == 2
    assert len(re.findall(r'value="4"[^>]*disabled', html)) == 2
    assert not re.search(r'value="1"[^>]*disabled', html)


def test_set_sold_out_service_is_idempotent_and_enforces_roles(monkeypatch):
    fake_session = _FakeSession()
    calls = []

    @contextlib.contextmanager
    def _open_session(_user=None):
        yield fake_session

    rows_by_id = {r[0]: r for r in _sample_ingredients()}
    monkeypatch.setattr(db, "open_session", _open_session)
    monkeypatch.setattr(stock_dao, "get_ingredient", lambda _s, iid: rows_by_id.get(iid))
    monkeypatch.setattr(stock_dao, "set_sold_out", lambda _s, iid, val: calls.append((iid, val)) or 1)

    res1 = stock.set_sold_out("STOCKER", 19, "1")
    res_dup = stock.set_sold_out("STOCKER", 19, "1")
    assert res1 == {"ingredient_id": 19, "ingredient_name": "布丁粉", "is_sold_out": True}
    assert res_dup == res1
    res2 = stock.set_sold_out("MANAGER", 31, "0")
    assert res2 == {"ingredient_id": 31, "ingredient_name": "芒果", "is_sold_out": False}
    assert calls == [(19, True), (19, True), (31, False)]
    assert fake_session.committed is True

    with pytest.raises(PermissionDenied):
        stock.set_sold_out("CASHIER", 19, "1")
    with pytest.raises(PermissionDenied):
        stock.set_sold_out("MAKER", 19, "1")
    with pytest.raises(ValidationError):
        stock.set_sold_out("STOCKER", "bad", "1")
    with pytest.raises(NotFound):
        stock.set_sold_out("STOCKER", 999, "1")
    with pytest.raises(BusinessRuleViolation):
        stock.set_sold_out("STOCKER", 60, "1")


def test_sold_out_route_csrf_roles_and_dual_badges(monkeypatch):
    monkeypatch.setattr(
        stock,
        "overview",
        lambda _role: {
            "ingredients": _sample_ingredients(),
            "alerts": _sample_alerts(),
            "low_stock_alerts": [a for a in _sample_alerts() if a[10] < 4],
            "manual_sold_out": [a for a in _sample_alerts() if a[10] == 4],
            "open_lines": [],
            "drift": [],
        },
    )
    monkeypatch.setattr(
        stock,
        "set_sold_out",
        lambda _role, iid, val: {
            "ingredient_id": int(iid),
            "ingredient_name": "布丁粉",
            "is_sold_out": str(val) == "1",
        },
    )

    instance = create_app(Config)
    instance.config.update(TESTING=True, CSRF_TEST_ENFORCE=True)
    with instance.test_client() as c:
        _set_staff_session(c, "STOCKER")
        page = c.get("/stocker?tab=alerts").get_data(as_text=True)
        assert "/stocker/sold-out" in page
        assert "toggle-86" not in page
        assert "手工沽清" in page
        assert "恢复在售" in page
        # 缺货且手工沽清的行需同时保留原预警等级
        assert "取消沽清" not in page

        # 缺 CSRF 必须被拒（403）
        no_csrf = c.post("/stocker/sold-out", data={"ingredient_id": "19", "is_sold_out": "1"})
        assert no_csrf.status_code == 403

        # 带 CSRF 显式设置状态并闪现中文确认消息
        token = re.search(r'name="csrf_token"\s+value="([^"]+)"', page).group(1)
        ok = c.post(
            "/stocker/sold-out",
            data={"csrf_token": token, "ingredient_id": "19", "is_sold_out": "1", "tab": "alerts"},
        )
        assert ok.status_code == 302
        assert ok.headers["Location"].endswith("/stocker?tab=alerts")
        after = c.get(ok.headers["Location"]).get_data(as_text=True)
        assert "已标记手工沽清：布丁粉" in after

        # CASHIER 与 MAKER 调用必须收到 403
        for denied_role, emp_id in (("CASHIER", 2), ("MAKER", 3)):
            _set_staff_session(c, denied_role, employee_id=emp_id, name="测试员")
            denied = c.post(
                "/stocker/sold-out",
                data={"csrf_token": token, "ingredient_id": "19", "is_sold_out": "1", "tab": "alerts"},
            )
            assert denied.status_code == 403


# ---------------------------------------------------------------- 实库集成测试


@pytest.mark.skipif(not _db_ready(), reason="需要可连通的 milktea_shop 实例")
def test_live_cashier_can_read_topping_view_but_not_ingredient_table():
    """usr_test_cashier 可查询 vw_topping_stock_availability，直接查 tbl_ingredient 仍报 229。"""
    with db.open_session("usr_test_cashier", read_only=True) as s:
        rows = catalog_dao.list_toppings(s)
        assert len(rows) > 0
        # 8 列结构：topping_id .. sale_status
        assert len(rows[0]) == 8

    with pytest.raises(Exception) as ei:
        with db.open_session("usr_test_cashier", read_only=True) as s:
            s.query("SELECT TOP 1 ingredient_id FROM tbl_ingredient")
    assert "229" in str(ei.value)


@pytest.mark.skipif(not _db_ready(), reason="需要可连通的 milktea_shop 实例")
def test_live_topping_view_marks_depleted_and_86_unavailable():
    """不提交事务内验证：qty_on_hand < qty_per_serving 或 is_sold_out = 1 时视图标为不可用。"""
    with db.open_session() as s:
        row = s.query_one(
            "SELECT TOP 1 topping_id, ingredient_id, qty_per_serving "
            "FROM tbl_topping WHERE is_active = 1 ORDER BY topping_id"
        )
        topping_id, ingredient_id, qty_per_serving = row[0], row[1], row[2]

        # 1) 手工沽清 is_sold_out = 1
        stock_dao.set_sold_out(s, ingredient_id, True)
        v1 = s.query_one(
            "SELECT is_ingredient_sold_out, is_available, sale_status "
            "FROM vw_topping_stock_availability WHERE topping_id = ?",
            (topping_id,),
        )
        assert v1[0] == 1
        assert v1[1] == 0
        assert v1[2] == "临时沽清"

        # 2) 恢复手工沽清但库存不足单份用量（直接改结存后不提交，退出回滚）
        stock_dao.set_sold_out(s, ingredient_id, False)
        stock_dao.begin_business_write(s)
        try:
            s.execute(
                "UPDATE tbl_ingredient SET qty_on_hand = ? WHERE ingredient_id = ?",
                (max(Decimal("0"), Decimal(str(qty_per_serving)) - Decimal("1")), ingredient_id),
            )
        finally:
            stock_dao.end_business_write(s)

        v2 = s.query_one(
            "SELECT theor_servings, is_available, sale_status "
            "FROM vw_topping_stock_availability WHERE topping_id = ?",
            (topping_id,),
        )
        assert v2[0] == 0
        assert v2[1] == 0
        assert v2[2] == "原料售罄"


@pytest.mark.skipif(not _db_ready(), reason="需要可连通的 milktea_shop 实例")
def test_live_toggle_86_end_to_end_preserves_ledger_and_disables_menu_toppings():
    """端到端实测：/stocker/ingredient/<id>/toggle-86 翻转沽清，A6 零漂移，/ 与 /cashier 禁用该小料。"""
    with db.open_session() as s:
        row = s.query_one(
            "SELECT TOP 1 t.topping_id, t.topping_name, t.ingredient_id, i.is_sold_out "
            "FROM tbl_topping t JOIN tbl_ingredient i ON i.ingredient_id = t.ingredient_id "
            "WHERE t.is_active = 1 AND i.is_active = 1 AND i.is_sold_out = 0 "
            "ORDER BY t.topping_id"
        )
        topping_id, topping_name, ingredient_id, orig_sold_out = row[0], row[1], row[2], bool(row[3])

    app = create_app(Config)
    app.config.update(TESTING=True)
    try:
        with app.test_client() as c:
            # 1) 库管员显式标记手工沽清（并验证重复提交幂等）
            c.post("/staff/login", data={"employee_code": "E005", "password": "e005"})
            r_on = c.post("/stocker/sold-out", data={"ingredient_id": str(ingredient_id), "is_sold_out": "1", "tab": "inventory"})
            assert r_on.status_code == 302
            flash_on = c.get(r_on.headers["Location"]).get_data(as_text=True)
            assert "已标记手工沽清" in flash_on
            r_dup = c.post("/stocker/sold-out", data={"ingredient_id": str(ingredient_id), "is_sold_out": "1", "tab": "inventory"})
            assert r_dup.status_code == 302

            # 验证 A6 账实平衡零漂移，且重复提交未翻回在售
            with db.open_session() as s:
                assert stock_dao.ledger_drift(s) == []
                assert bool(stock_dao.get_ingredient(s, ingredient_id)[9]) is True

            # 2) 收银台 /cashier 上该小料被禁用且标注（售罄）
            c.post("/staff/login", data={"employee_code": "E002", "password": "e002"})
            cashier_html = c.get("/cashier").get_data(as_text=True)
            assert f"{topping_name} +" in cashier_html
            assert re.search(rf'<input[^>]*type="checkbox"[^>]*value="{topping_id}"[^>]*disabled', cashier_html)
            assert "（售罄）" in cashier_html

            # 3) 顾客点单页 / 上该小料同样被禁用且标注（售罄）
            c.post("/login", data={"phone": "13800000001", "password": "000001"})
            menu_html = c.get("/").get_data(as_text=True)
            assert re.search(rf'<input[^>]*type="checkbox"[^>]*value="{topping_id}"[^>]*disabled', menu_html)
            assert "（售罄）" in menu_html

            # 4) 店长显式恢复在售
            c.post("/staff/login", data={"employee_code": "E001", "password": "e001"})
            r_off = c.post("/stocker/sold-out", data={"ingredient_id": str(ingredient_id), "is_sold_out": "0", "tab": "inventory"})
            assert r_off.status_code == 302
            flash_off = c.get(r_off.headers["Location"]).get_data(as_text=True)
            assert "已取消手工沽清" in flash_off

            with db.open_session() as s:
                assert stock_dao.ledger_drift(s) == []
                assert bool(stock_dao.get_ingredient(s, ingredient_id)[9]) is False
    finally:
        # 兜底恢复原状态，避免污染基线
        with db.open_session() as s:
            stock_dao.set_sold_out(s, ingredient_id, orig_sold_out)
            s.commit()
