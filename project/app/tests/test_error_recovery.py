"""行内错误恢复、同源 Referer 校验、按角色首页链接与错误页脱敏的单元测试。

本文件通过 monkeypatch 隔离业务层，不依赖在线 SQL Server 实例即可完整执行。
"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402
from service import admin, auth, cashier, catalog, coupons, maker, ordering, stock  # noqa: E402
from service.errors import (  # noqa: E402
    BusinessRuleViolation,
    NotFound,
    PermissionDenied,
    TransactionFailed,
    Unauthenticated,
    ValidationError,
)


@pytest.fixture()
def app():
    application = create_app(Config)
    application.config.update(TESTING=True)
    return application


@pytest.fixture()
def client(app):
    with app.test_client() as c:
        yield c


def _set_member_session(client):
    with client.session_transaction() as sess:
        sess.clear()
        sess["member"] = {
            "member_id": 1,
            "member_name": "林小茶",
            "member_phone": "13800000001",
        }


def _set_staff_session(client, role: str):
    with client.session_transaction() as sess:
        sess.clear()
        sess["staff"] = {
            "employee_id": 2,
            "employee_code": "E002",
            "employee_name": "测试员工",
            "role": role,
        }


def _mock_empty_menu(monkeypatch):
    empty_cards = {"groups": [], "sold_out": []}
    empty_opts = {"specs": {"SUGAR": [], "ICE": []}, "toppings": []}
    monkeypatch.setattr(catalog, "menu_cards", lambda _role: empty_cards)
    monkeypatch.setattr(catalog, "options", lambda _role: empty_opts)
    monkeypatch.setattr(coupons, "available", lambda _mid: [])
    monkeypatch.setattr(
        catalog,
        "member_menu_page",
        lambda _mid, role="MEMBER": {
            "cards": empty_cards,
            "options": empty_opts,
            "my_coupons": [],
        },
    )


# ------------------------------------------------------------ 1. 表单 POST 行内恢复


def test_member_login_error_flashes_and_redirects_303(client, monkeypatch):
    def _fail(_phone, _password):
        raise Unauthenticated("手机号或密码错误")

    monkeypatch.setattr(auth, "login", _fail)
    resp = client.post("/login", data={"phone": "13800000001", "password": "wrong"})
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/login")

    page = client.get(resp.headers["Location"])
    assert page.status_code == 200
    body = page.get_data(as_text=True)
    assert "alert-danger" in body
    assert "手机号或密码错误" in body


def test_staff_login_error_flashes_and_redirects_303(client, monkeypatch):
    def _fail(_code, _password):
        raise ValidationError("请输入工号与密码")

    monkeypatch.setattr(auth, "login_employee", _fail)
    resp = client.post("/staff/login", data={"employee_code": "", "password": ""})
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/staff/login")

    page = client.get(resp.headers["Location"])
    body = page.get_data(as_text=True)
    assert "alert-danger" in body
    assert "请输入工号与密码" in body


def test_member_checkout_stock_error_flashes_and_redirects_to_menu(client, monkeypatch):
    _set_member_session(client)
    _mock_empty_menu(monkeypatch)

    def _fail(*_args, **_kwargs):
        raise BusinessRuleViolation("库存不足：黑糖珍珠奶茶（大杯）当前库存紧张")

    monkeypatch.setattr(ordering, "place_order", _fail)
    resp = client.post("/order", data={"qty": "1"})
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/")

    page = client.get(resp.headers["Location"])
    body = page.get_data(as_text=True)
    assert "alert-danger" in body
    assert "库存不足：黑糖珍珠奶茶（大杯）当前库存紧张" in body


def test_member_cancel_error_flashes_and_redirects_to_orders(client, monkeypatch):
    _set_member_session(client)

    def _fail(*_args, **_kwargs):
        raise BusinessRuleViolation("订单已开始制作，无法自助取消")

    monkeypatch.setattr(ordering, "cancel_order", _fail)
    resp = client.post("/orders/42/cancel")
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/orders")


@pytest.mark.parametrize(
    "role,path,module,attr,expected_target,exc",
    [
        (
            "CASHIER",
            "/cashier/order",
            cashier,
            "place",
            "/cashier",
            ValidationError("请至少选择一杯饮品"),
        ),
        (
            "MAKER",
            "/maker/order/10/next",
            maker,
            "advance",
            "/maker",
            BusinessRuleViolation("订单状态已被其他操作改变"),
        ),
        (
            "MAKER",
            "/maker/order/10/cancel",
            ordering,
            "cancel_order",
            "/maker",
            BusinessRuleViolation("该订单不可取消"),
        ),
        (
            "STOCKER",
            "/stocker/receive",
            stock,
            "receive",
            "/stocker",
            ValidationError("收货数量必须大于 0"),
        ),
        (
            "STOCKER",
            "/stocker/loss",
            stock,
            "loss",
            "/stocker",
            BusinessRuleViolation("报损数量超过当前库存"),
        ),
        (
            "MANAGER",
            "/manager/product/new",
            admin,
            "create",
            "/manager",
            ValidationError("商品名称不能为空"),
        ),
        (
            "MANAGER",
            "/manager/product/1/edit",
            admin,
            "update",
            "/manager",
            ValidationError("基础价格必须大于 0"),
        ),
        (
            "MANAGER",
            "/manager/product/1/retire",
            admin,
            "retire",
            "/manager",
            BusinessRuleViolation("商品已下架"),
        ),
    ],
)
def test_staff_post_errors_flash_and_redirect_to_workbench(
    client, monkeypatch, role, path, module, attr, expected_target, exc
):
    _set_staff_session(client, role)

    def _fail(*_args, **_kwargs):
        raise exc

    monkeypatch.setattr(module, attr, _fail)
    resp = client.post(path, data={})
    # 库管路由（PR #11）自身用 302 携带 tab 参数回跳；其余走 app.py 303 兜底
    assert resp.status_code in ((302, 303) if role == "STOCKER" else (303,))
    assert expected_target in resp.headers["Location"]

    with client.session_transaction() as sess:
        flashes = sess.get("_flashes") or []
        expected_cat = "danger" if role == "STOCKER" else "error"
        assert (expected_cat, exc.message) in flashes


# ------------------------------------------------------------ 2. 同源 Referer 校验


def test_same_origin_referer_is_preserved_with_query(client, monkeypatch):
    _set_staff_session(client, "CASHIER")
    monkeypatch.setattr(
        cashier, "place", lambda *_a, **_kw: (_ for _ in ()).throw(ValidationError("请选饮品"))
    )
    resp = client.post(
        "/cashier/order",
        headers={"Referer": "http://localhost/cashier?category=1"},
    )
    assert resp.status_code == 303
    assert resp.headers["Location"] == "/cashier?category=1"


@pytest.mark.parametrize(
    "bad_referer",
    [
        "https://evil.example/phish",
        "http://evil.example/cashier",
        "//evil.example/cashier",
        "///evil.example/cashier",
        "javascript:alert(1)",
        "/\\evil.example/cashier",
    ],
)
def test_cross_origin_or_malformed_referer_is_ignored(client, monkeypatch, bad_referer):
    _set_staff_session(client, "CASHIER")
    monkeypatch.setattr(
        cashier, "place", lambda *_a, **_kw: (_ for _ in ()).throw(ValidationError("请选饮品"))
    )
    resp = client.post("/cashier/order", headers={"Referer": bad_referer})
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/cashier")


# ------------------------------------------------------------ 3. home_url() 与按角色首页链接


@pytest.mark.parametrize(
    "role,expected_path",
    [
        ("CASHIER", "/cashier"),
        ("MAKER", "/maker"),
        ("STOCKER", "/stocker"),
        ("MANAGER", "/manager"),
        ("UNKNOWN_ROLE", "/staff/login"),
    ],
)
def test_home_url_for_all_staff_roles(app, role, expected_path):
    home_url = app.jinja_env.globals["home_url"]
    with app.test_request_context("/"):
        from flask import g

        g.staff = {"role": role}
        g.member = None
        assert home_url() == expected_path


def test_home_url_for_member_and_guest(app):
    home_url = app.jinja_env.globals["home_url"]
    with app.test_request_context("/"):
        from flask import g

        g.staff = None
        g.member = {"member_id": 1}
        assert home_url() == "/"

        g.member = None
        assert home_url() == "/login"


@pytest.mark.parametrize(
    "role,expected_workbench",
    [
        ("CASHIER", "/cashier"),
        ("MAKER", "/maker"),
        ("STOCKER", "/stocker"),
        ("MANAGER", "/manager"),
    ],
)
def test_error_page_and_navbar_route_staff_to_their_workbench(client, role, expected_workbench):
    _set_staff_session(client, role)
    resp = client.get("/nonexistent-route-404")
    assert resp.status_code == 404
    body = resp.get_data(as_text=True)
    assert '<a class="navbar-brand" href="%s">' % expected_workbench in body
    assert '<a class="btn btn-primary" href="%s">回到工作台</a>' % expected_workbench in body


# ------------------------------------------------------------ 4. 错误页隐藏原始错误码


def test_error_page_hides_raw_code_and_ref_for_member_and_guest(client, monkeypatch):
    # 访客触发 404（无 ref）或 500（带 ref）
    def _boom(*_a, **_kw):
        raise TransactionFailed("系统暂时无法完成操作")

    monkeypatch.setattr(auth, "login", _boom)
    guest_resp = client.post("/login", data={"phone": "1", "password": "2"})
    assert guest_resp.status_code == 500
    guest_body = guest_resp.get_data(as_text=True)
    assert "TRANSACTION_FAILED" not in guest_body
    assert "error-code" not in guest_body
    assert "error-ref" not in guest_body
    assert "请求标识" not in guest_body
    assert "系统暂时无法完成操作" in guest_body

    # 会员触发 500（带 ref）同样隐藏 error.code 和 error.ref
    _set_member_session(client)
    monkeypatch.setattr(ordering, "place_order", _boom)
    member_resp = client.post("/order", data={})
    assert member_resp.status_code == 500
    member_body = member_resp.get_data(as_text=True)
    assert "TRANSACTION_FAILED" not in member_body
    assert "error-code" not in member_body
    assert "error-ref" not in member_body
    assert "请求标识" not in member_body
    assert '<a class="btn btn-primary" href="/">回到菜单</a>' in member_body


def test_error_page_shows_raw_code_and_ref_for_staff(client):
    _set_staff_session(client, "STOCKER")
    resp = client.get("/maker")
    assert resp.status_code == 403
    body = resp.get_data(as_text=True)
    assert "PERMISSION_DENIED" in body
    assert "error-code" in body
    assert "error-ref" in body
    assert "请求标识" in body
    assert '<a class="btn btn-primary" href="/stocker">回到工作台</a>' in body


# ------------------------------------------------------------ 5. 保留 403 / 404 / 500 与 JSON 契约


def test_permission_denied_post_stays_403_without_redirect(client):
    _set_staff_session(client, "STOCKER")
    resp = client.post("/maker/order/1/next")
    assert resp.status_code == 403
    assert "Location" not in resp.headers
    assert "当前岗位无权进入该页面" in resp.get_data(as_text=True)


def test_not_found_and_server_error_post_stay_on_error_page(client, monkeypatch):
    _set_member_session(client)
    monkeypatch.setattr(
        ordering, "cancel_order", lambda *_a, **_kw: (_ for _ in ()).throw(NotFound("订单不存在"))
    )
    r404 = client.post("/orders/999999/cancel")
    assert r404.status_code == 404
    assert "Location" not in r404.headers

    monkeypatch.setattr(
        ordering,
        "cancel_order",
        lambda *_a, **_kw: (_ for _ in ()).throw(TransactionFailed("事务回滚")),
    )
    r500 = client.post("/orders/999999/cancel")
    assert r500.status_code == 500
    assert "Location" not in r500.headers


def test_json_accept_header_preserves_json_error_payloads(client, monkeypatch):
    _set_member_session(client)
    monkeypatch.setattr(
        ordering,
        "place_order",
        lambda *_a, **_kw: (_ for _ in ()).throw(BusinessRuleViolation("库存不足")),
    )
    resp = client.post(
        "/order",
        data={},
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 409
    data = resp.get_json()
    assert data["code"] == "BUSINESS_RULE_VIOLATION"
    assert data["message"] == "库存不足"
    assert data["request_id"]


def test_successful_member_order_marks_cart_draft_for_clearing(client, monkeypatch):
    _set_member_session(client)
    _mock_empty_menu(monkeypatch)
    monkeypatch.setattr(
        ordering,
        "place_order",
        lambda *_a, **_kw: {
            "order_no": "20261221-0001",
            "pickup_no": 101,
            "amount_paid": 16.0,
            "discount": 0,
            "earned_points": 16,
            "coupon_id": None,
        },
    )
    resp = client.post("/order", data={"qty": "1"})
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/orders")

    menu_first = client.get("/")
    assert menu_first.status_code == 200
    assert "data-clear-cart-draft" in menu_first.get_data(as_text=True)

    menu_second = client.get("/")
    assert menu_second.status_code == 200
    assert "data-clear-cart-draft" not in menu_second.get_data(as_text=True)
