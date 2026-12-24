"""购物车内联选券、优惠预览与券包直达链接的模板与路由单测。

不依赖 SQL Server 实例：通过 monkeypatch 模拟 service 层返回的商品与券数据，
验证：
  1. 菜单页为每个优惠券选项渲染 data-discount / data-min-amount 元数据与挂载钩子
  2. 传入合法的 ?coupon_id= 时预选该券
  3. 传入非法、负数或他人/不可用的 ?coupon_id= 时安全忽略且不报错
  4. 券包页为每张可用券渲染直达菜单并带 coupon_id 的「去使用」链接
  5. 收银台页面在无会员券时正常渲染且不含 #coupon_id
"""

from datetime import datetime
from decimal import Decimal

import pytest

from app import create_app
from config import Config
from service import cashier as cashier_service
from service import catalog, coupons as coupon_service


def _sample_cards():
    return {
        "groups": [
            {
                "category_name": "招牌奶茶",
                "cards": [
                    {
                        "product_id": 1,
                        "product_code": "P001",
                        "product_name": "珍珠奶茶",
                        "category_name": "招牌奶茶",
                        "price_min": Decimal("14.00"),
                        "price_max": Decimal("18.00"),
                        "cups": [
                            {
                                "cup_spec_id": 10,
                                "cup_spec_name": "中杯",
                                "price": Decimal("14.00"),
                                "sold_out": False,
                            },
                            {
                                "cup_spec_id": 11,
                                "cup_spec_name": "大杯",
                                "price": Decimal("18.00"),
                                "sold_out": False,
                            },
                        ],
                    }
                ],
            }
        ],
        "sold_out": [],
    }


def _sample_options():
    return {
        "specs": {
            "SUGAR": [{"spec_option_id": 20, "spec_name": "半糖"}],
            "ICE": [{"spec_option_id": 30, "spec_name": "少冰"}],
        },
        "toppings": [
            {"topping_id": 40, "topping_name": "珍珠", "extra_price": Decimal("2.00")}
        ],
    }


def _sample_coupons():
    return [
        {
            "coupon_id": 101,
            "coupon_code": "CP-5-20",
            "template_name": "满20减5券",
            "discount_amount": Decimal("5.00"),
            "min_order_amount": Decimal("20.00"),
            "valid_from": datetime(2026, 1, 1),
            "valid_to": datetime(2026, 12, 31),
            "status": "UNUSED",
            "used_time": None,
        },
        {
            "coupon_id": 102,
            "coupon_code": "CP-3-0",
            "template_name": "无门槛3元券",
            "discount_amount": Decimal("3.00"),
            "min_order_amount": Decimal("0.00"),
            "valid_from": datetime(2026, 1, 1),
            "valid_to": datetime(2026, 12, 31),
            "status": "UNUSED",
            "used_time": None,
        },
    ]


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(catalog, "menu_cards", lambda role="MEMBER": _sample_cards())
    monkeypatch.setattr(catalog, "options", lambda role="MEMBER": _sample_options())
    monkeypatch.setattr(coupon_service, "available", lambda member_id, role="MEMBER": _sample_coupons())
    monkeypatch.setattr(
        coupon_service,
        "wallet",
        lambda member_id, role="MEMBER": {
            "available": _sample_coupons(),
            "used": [],
            "expired": [],
            "total": 2,
        },
    )
    monkeypatch.setattr(
        cashier_service,
        "menu_data",
        lambda role="CASHIER": {"cards": _sample_cards(), "options": _sample_options()},
    )
    monkeypatch.setattr(
        catalog,
        "member_menu_page",
        lambda member_id, role="MEMBER": {
            "cards": _sample_cards(),
            "options": _sample_options(),
            "my_coupons": _sample_coupons(),
        },
    )

    app = create_app(Config)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c


def _set_member_session(client):
    with client.session_transaction() as sess:
        sess["member"] = {
            "member_id": 1,
            "member_name": "测试会员",
            "member_phone": "13800000001",
        }


def _set_staff_session(client):
    with client.session_transaction() as sess:
        sess["staff"] = {
            "employee_id": 2,
            "employee_name": "测试收银员",
            "role": "CASHIER",
        }


def test_menu_renders_coupon_metadata_and_cart_shell_hooks(client):
    _set_member_session(client)
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert 'id="coupon_id"' in body
    assert 'data-discount="5.00"' in body
    assert 'data-min-amount="20.00"' in body
    assert 'data-discount="3.00"' in body
    assert 'data-min-amount="0.00"' in body
    assert "data-coupon-card" in body
    assert "data-coupon-picker" in body
    assert "data-cart-coupon-section" in body
    assert "data-cart-summary" in body


def test_menu_preselects_valid_member_coupon_from_query(client):
    _set_member_session(client)
    resp = client.get("/?coupon_id=101")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert 'value="101"' in body
    # 101 应被预选，102 不应被选中
    opt_101 = body.split('value="101"', 1)[1].split(">", 1)[0]
    opt_102 = body.split('value="102"', 1)[1].split(">", 1)[0]
    assert "selected" in opt_101
    assert "selected" not in opt_102


@pytest.mark.parametrize("bad_param", ["abc", "-5", "99999", ""])
def test_menu_safely_ignores_invalid_or_foreign_coupon_id(client, bad_param):
    _set_member_session(client)
    resp = client.get("/?coupon_id=" + bad_param)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    opt_101 = body.split('value="101"', 1)[1].split(">", 1)[0]
    opt_102 = body.split('value="102"', 1)[1].split(">", 1)[0]
    assert "selected" not in opt_101
    assert "selected" not in opt_102


def test_coupons_wallet_renders_direct_use_links(client):
    _set_member_session(client)
    resp = client.get("/coupons")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert 'href="/?coupon_id=101"' in body
    assert 'href="/?coupon_id=102"' in body
    assert "去下单使用" in body


def test_coupons_empty_state_is_honest_and_links_to_menu(client, monkeypatch):
    monkeypatch.setattr(
        coupon_service,
        "wallet",
        lambda member_id, role="MEMBER": {
            "available": [],
            "used": [],
            "expired": [],
            "total": 0,
        },
    )
    _set_member_session(client)
    resp = client.get("/coupons")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert "积分兑换" not in body
    assert "门店活动" in body
    assert 'href="/"' in body


def test_me_graceful_degradation_uses_customer_friendly_copy(client, monkeypatch):
    from service import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "profile",
        lambda member_id: {
            "member": {
                "member_id": 1,
                "member_code": "M001",
                "member_name": "测试会员",
                "member_phone": "13800000001",
                "points_balance": 566,
            },
            "points": [],
            "points_denied": True,
            "orders": [],
            "order_views": [],
            "active_orders": [],
            "history_orders": [],
        },
    )
    _set_member_session(client)
    resp = client.get("/me")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert "积分流水明细暂不可用" in body
    assert "tbl_points_ledger" not in body
    assert "tbl_member" not in body
    assert "查看我的券" in body
    assert "查看全部订单" in body


def test_cashier_page_has_no_coupon_selector(client):
    _set_staff_session(client)
    resp = client.get("/cashier")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert "data-cart-bar" in body
    assert 'id="coupon_id"' not in body
    assert "data-coupon-card" not in body
