"""Offline 375x812 Playwright mobile layout regression tests for menu & cart.

Renders `menu.html` and `cashier.html` via Flask + local vendored assets (no SQL Server
or external network required) and verifies all 7 mobile layout assertions:
  1. `.cart-bar-summary` 0px horizontal overflow and >= 12px gap to `.cart-bar-submit`
     in 1-cup ineligible coupon state.
  2. `.cart-bar-summary` 0px horizontal overflow and >= 12px gap to `.cart-bar-submit`
     in 10-cup applied coupon state.
  3. `#cartSheet` 1-cup + coupon state: `.cart-summary-total` 0px clipping above footer.
  4. `#cartSheet .offcanvas-footer` hierarchy: primary CTA「提交订单」dominates width and
     is not placed below secondary「继续点单」.
  5. `#cartSheet .cart-line-right` step buttons reuse `.qty-stepper-btn` at 32x32px with
     50% border-radius, matching `#drinkConfigurator`.
  6. Picked `.drink-card[data-product-id='1']`: `.drink-main` width shrink < 20% and
     `.drink-meta` remains single-line.
  7. `.menu-tabs-wrap::after` top-level fade overlay is visible initially and fades out
     (`.is-scrolled-end`) when scrolled to the far right.
  8. `cashier.html` renders cleanly at 375x812 and 1280x800 with no horizontal overflow.
"""

from datetime import datetime
from decimal import Decimal
import os
import pathlib
import sys
import threading
import types

import pytest
from werkzeug.serving import make_server

APP_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

try:
    import pyodbc  # noqa: F401
except (ModuleNotFoundError, ImportError):
    _stub = types.ModuleType("pyodbc")
    _stub.Error = Exception
    _stub.IntegrityError = Exception
    _stub.ProgrammingError = Exception
    _stub.OperationalError = Exception
    _stub.DatabaseError = Exception
    sys.modules["pyodbc"] = _stub

playwright_sync = pytest.importorskip("playwright.sync_api")

from app import create_app  # noqa: E402
from config import Config  # noqa: E402
from service import cashier as cashier_service  # noqa: E402
from service import catalog, coupons as coupon_service  # noqa: E402


def _rich_sample_cards():
    return {
        "groups": [
            {
                "category_name": "经典鲜奶茶",
                "cards": [
                    {
                        "product_id": 1,
                        "product_code": "P001",
                        "product_name": "幽兰拿铁",
                        "category_name": "经典鲜奶茶",
                        "price_min": Decimal("19.00"),
                        "price_max": Decimal("22.00"),
                        "cups": [
                            {"cup_spec_id": 10, "cup_spec_name": "中杯", "price": Decimal("19.00"), "sold_out": False},
                            {"cup_spec_id": 11, "cup_spec_name": "大杯", "price": Decimal("22.00"), "sold_out": False},
                        ],
                    },
                    {
                        "product_id": 2,
                        "product_code": "P002",
                        "product_name": "声声乌龙",
                        "category_name": "经典鲜奶茶",
                        "price_min": Decimal("16.00"),
                        "price_max": Decimal("19.00"),
                        "cups": [
                            {"cup_spec_id": 10, "cup_spec_name": "中杯", "price": Decimal("16.00"), "sold_out": False},
                            {"cup_spec_id": 11, "cup_spec_name": "大杯", "price": Decimal("19.00"), "sold_out": False},
                        ],
                    },
                ],
            },
            {
                "category_name": "清爽鲜果茶",
                "cards": [
                    {
                        "product_id": 3,
                        "product_code": "P003",
                        "product_name": "满杯杨枝甘露",
                        "category_name": "清爽鲜果茶",
                        "price_min": Decimal("18.00"),
                        "price_max": Decimal("21.00"),
                        "cups": [
                            {"cup_spec_id": 10, "cup_spec_name": "中杯", "price": Decimal("18.00"), "sold_out": False},
                            {"cup_spec_id": 11, "cup_spec_name": "大杯", "price": Decimal("21.00"), "sold_out": False},
                        ],
                    }
                ],
            },
            {
                "category_name": "季节限定乳茶",
                "cards": [
                    {
                        "product_id": 4,
                        "product_code": "P004",
                        "product_name": "桂花酒酿牛乳茶",
                        "category_name": "季节限定乳茶",
                        "price_min": Decimal("20.00"),
                        "price_max": Decimal("20.00"),
                        "cups": [
                            {"cup_spec_id": 10, "cup_spec_name": "中杯", "price": Decimal("20.00"), "sold_out": False},
                        ],
                    }
                ],
            },
            {
                "category_name": "芝士奶盖纯茶",
                "cards": [
                    {
                        "product_id": 5,
                        "product_code": "P005",
                        "product_name": "芝芝金凤茶王",
                        "category_name": "芝士奶盖纯茶",
                        "price_min": Decimal("15.00"),
                        "price_max": Decimal("18.00"),
                        "cups": [
                            {"cup_spec_id": 10, "cup_spec_name": "中杯", "price": Decimal("15.00"), "sold_out": False},
                            {"cup_spec_id": 11, "cup_spec_name": "大杯", "price": Decimal("18.00"), "sold_out": False},
                        ],
                    }
                ],
            },
            {
                "category_name": "手打柠檬与冰沙",
                "cards": [
                    {
                        "product_id": 6,
                        "product_code": "P006",
                        "product_name": "鸭屎香手打柠檬茶",
                        "category_name": "手打柠檬与冰沙",
                        "price_min": Decimal("14.00"),
                        "price_max": Decimal("17.00"),
                        "cups": [
                            {"cup_spec_id": 10, "cup_spec_name": "中杯", "price": Decimal("14.00"), "sold_out": False},
                            {"cup_spec_id": 11, "cup_spec_name": "大杯", "price": Decimal("17.00"), "sold_out": False},
                        ],
                    }
                ],
            },
        ],
        "sold_out": [],
    }


def _sample_options():
    return {
        "specs": {
            "SUGAR": [
                {"spec_option_id": 20, "spec_name": "半糖"},
                {"spec_option_id": 21, "spec_name": "少糖"},
            ],
            "ICE": [
                {"spec_option_id": 30, "spec_name": "少冰"},
                {"spec_option_id": 31, "spec_name": "去冰"},
            ],
        },
        "toppings": [
            {"topping_id": 40, "topping_name": "珍珠", "extra_price": Decimal("2.00"), "sold_out": False},
            {"topping_id": 41, "topping_name": "碧根果碎", "extra_price": Decimal("3.00"), "sold_out": False},
        ],
    }


def _sample_coupons():
    return [
        {
            "coupon_id": 201,
            "coupon_code": "CP-5-30",
            "template_name": "满30减5券",
            "discount_amount": Decimal("5.00"),
            "min_order_amount": Decimal("30.00"),
            "valid_from": datetime(2026, 1, 1),
            "valid_to": datetime(2026, 12, 31),
            "status": "UNUSED",
            "used_time": None,
        }
    ]


@pytest.fixture()
def live_offline_server(monkeypatch):
    monkeypatch.setattr(catalog, "menu_cards", lambda role="MEMBER": _rich_sample_cards())
    monkeypatch.setattr(catalog, "options", lambda role="MEMBER": _sample_options())
    monkeypatch.setattr(coupon_service, "available", lambda member_id, role="MEMBER": _sample_coupons())
    monkeypatch.setattr(
        catalog,
        "member_menu_page",
        lambda member_id, role="MEMBER": {
            "cards": _rich_sample_cards(),
            "options": _sample_options(),
            "my_coupons": _sample_coupons(),
        },
    )
    monkeypatch.setattr(
        cashier_service,
        "menu_data",
        lambda role="CASHIER": {"cards": _rich_sample_cards(), "options": _sample_options()},
    )

    app = create_app(Config)
    app.config.update(TESTING=True)

    @app.route("/__test_login_member")
    def _test_login_member():
        from flask import session
        session["member"] = {
            "member_id": 1,
            "member_name": "测试顾客",
            "member_phone": "13800000001",
        }
        return "ok"

    @app.route("/__test_login_cashier")
    def _test_login_cashier():
        from flask import session
        session["staff"] = {
            "employee_id": 2,
            "employee_name": "测试收银员",
            "role": "CASHIER",
        }
        return "ok"

    server = make_server("127.0.0.1", 0, app)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()


def test_mobile_menu_and_cart_layout_375x812(live_offline_server):
    screenshot_dir = os.environ.get("MOBILE_LAYOUT_SCREENSHOT_DIR", "")
    base_url = live_offline_server

    with playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(viewport={"width": 375, "height": 812})
            page = context.new_page()

            # Login as member and open menu with preselected 满30减5 coupon
            page.goto(f"{base_url}/__test_login_member", wait_until="domcontentloaded")
            page.goto(f"{base_url}/?coupon_id=201", wait_until="networkidle")

            # --- Assertion 7: .menu-tabs top-level fade overlay ---
            tabs_initial = page.evaluate("""() => {
                const wrap = document.querySelector('[data-menu-tabs-wrap]');
                const tabs = wrap.querySelector('.menu-tabs');
                const after = window.getComputedStyle(wrap, '::after');
                return {
                    overflowX: tabs.scrollWidth - tabs.clientWidth,
                    isScrolledEnd: wrap.classList.contains('is-scrolled-end'),
                    afterOpacity: parseFloat(after.opacity),
                    afterPointerEvents: after.pointerEvents,
                    afterZIndex: parseInt(after.zIndex, 10) || 0,
                    afterBg: after.backgroundImage,
                };
            }""")
            assert tabs_initial["overflowX"] > 20, f"Expected scrollable tabs, got {tabs_initial}"
            assert tabs_initial["isScrolledEnd"] is False
            assert tabs_initial["afterOpacity"] == pytest.approx(1.0, abs=0.05)
            assert tabs_initial["afterPointerEvents"] == "none"
            assert tabs_initial["afterZIndex"] >= 1
            assert "linear-gradient" in tabs_initial["afterBg"]

            # Scroll tabs to far right -> fade overlay should hide
            page.evaluate("""() => {
                const tabs = document.querySelector('[data-menu-tabs-wrap] .menu-tabs');
                tabs.scrollLeft = tabs.scrollWidth;
                tabs.dispatchEvent(new Event('scroll'));
            }""")
            page.wait_for_timeout(220)
            tabs_end = page.evaluate("""() => {
                const wrap = document.querySelector('[data-menu-tabs-wrap]');
                const after = window.getComputedStyle(wrap, '::after');
                return {
                    isScrolledEnd: wrap.classList.contains('is-scrolled-end'),
                    afterOpacity: parseFloat(after.opacity),
                };
            }""")
            assert tabs_end["isScrolledEnd"] is True
            assert tabs_end["afterOpacity"] == pytest.approx(0.0, abs=0.05)
            # Scroll back to 0 for screenshots
            page.evaluate("""() => {
                const tabs = document.querySelector('[data-menu-tabs-wrap] .menu-tabs');
                tabs.scrollLeft = 0;
                tabs.dispatchEvent(new Event('scroll'));
            }""")

            # --- Assertion 6 (baseline): Measure .drink-main width before picking ---
            card_before = page.evaluate("""() => {
                const card = document.querySelector(".drink-card[data-product-id='1']");
                const main = card.querySelector('.drink-main');
                return { mainWidth: main.getBoundingClientRect().width };
            }""")

            # Open configurator for product 1 (幽兰拿铁) and check modal stepper dimensions
            page.click(".drink-card[data-product-id='1']")
            page.wait_for_selector("#drinkConfigurator.show")
            modal_stepper = page.evaluate("""() => {
                const btn = document.querySelector('#drinkConfigurator .qty-stepper-btn');
                const rect = btn.getBoundingClientRect();
                const cs = window.getComputedStyle(btn);
                return { width: rect.width, height: rect.height, borderRadius: cs.borderRadius };
            }""")
            assert modal_stepper["width"] == pytest.approx(32.0, abs=1.0)
            assert modal_stepper["height"] == pytest.approx(32.0, abs=1.0)
            assert modal_stepper["borderRadius"] == "50%"

            # Save 1 cup
            page.click("[data-config-save]")
            page.wait_for_selector("#drinkConfigurator.show", state="hidden")
            page.wait_for_timeout(350)

            # --- Assertion 6 (after pick): .drink-main shrink < 20% and .drink-meta single line ---
            card_after = page.evaluate("""() => {
                const card = document.querySelector(".drink-card[data-product-id='1']");
                const main = card.querySelector('.drink-main');
                const meta = card.querySelector('.drink-meta');
                const metaStyle = window.getComputedStyle(meta);
                const lineHeight = parseFloat(metaStyle.lineHeight) || 18;
                return {
                    isPicked: card.classList.contains('is-picked'),
                    mainWidth: main.getBoundingClientRect().width,
                    metaHeight: meta.getBoundingClientRect().height,
                    metaLineHeight: lineHeight,
                };
            }""")
            assert card_after["isPicked"] is True
            shrink_ratio = (card_before["mainWidth"] - card_after["mainWidth"]) / card_before["mainWidth"]
            assert shrink_ratio < 0.20, f".drink-main shrank by {shrink_ratio:.1%} (>= 20%)"
            assert card_after["metaHeight"] <= card_after["metaLineHeight"] * 1.35, (
                f".drink-meta wrapped to multiple lines: height={card_after['metaHeight']}"
            )

            # --- Assertion 1: 1 cup + ineligible coupon .cart-bar-summary ---
            bar_1cup = page.evaluate("""() => {
                const summary = document.querySelector('.cart-bar-summary');
                const submit = document.querySelector('.cart-bar-submit');
                const sRect = summary.getBoundingClientRect();
                const bRect = submit.getBoundingClientRect();
                return {
                    overflowX: summary.scrollWidth - summary.clientWidth,
                    gap: bRect.left - sRect.right,
                    couponText: document.querySelector('[data-cart-bar-coupon]').textContent,
                };
            }""")
            assert bar_1cup["overflowX"] <= 0, f"1-cup cart-bar-summary overflowed: {bar_1cup}"
            assert bar_1cup["gap"] >= 12.0, f"1-cup cart-bar gap < 12px: {bar_1cup}"
            assert "差" in bar_1cup["couponText"]

            if screenshot_dir:
                page.screenshot(path=os.path.join(screenshot_dir, "mobile-menu-1cup.png"))

            # --- Assertions 3, 4, 5: Open #cartSheet with 1 cup + coupon ---
            page.click(".cart-bar-summary")
            page.wait_for_selector("#cartSheet.show")
            page.wait_for_timeout(350)

            sheet_metrics = page.evaluate("""() => {
                const totalRow = document.querySelector('#cartSheet .cart-summary-total');
                const footer = document.querySelector('#cartSheet .offcanvas-footer');
                const clearBtn = document.querySelector('#cartSheet [data-cart-clear]');
                const continueBtn = document.querySelector('#cartSheet .cart-sheet-continue');
                const submitBtn = document.querySelector('#cartSheet [data-cart-submit]');
                const stepBtns = Array.from(document.querySelectorAll('#cartSheet .cart-line-right .qty-stepper-btn'));
                return {
                    totalBottom: totalRow.getBoundingClientRect().bottom,
                    footerTop: footer.getBoundingClientRect().top,
                    clearRect: clearBtn.getBoundingClientRect().toJSON(),
                    continueRect: continueBtn.getBoundingClientRect().toJSON(),
                    submitRect: submitBtn.getBoundingClientRect().toJSON(),
                    stepBtns: stepBtns.map(b => {
                        const r = b.getBoundingClientRect();
                        const cs = window.getComputedStyle(b);
                        return { width: r.width, height: r.height, borderRadius: cs.borderRadius };
                    }),
                };
            }""")

            # Assertion 3: 0px clipping on .cart-summary-total
            assert sheet_metrics["totalBottom"] <= sheet_metrics["footerTop"] + 0.5, (
                f".cart-summary-total clipped by {sheet_metrics['totalBottom'] - sheet_metrics['footerTop']:.1f}px"
            )

            # Assertion 4: Primary CTA hierarchy
            assert sheet_metrics["submitRect"]["width"] > sheet_metrics["continueRect"]["width"]
            assert abs(sheet_metrics["submitRect"]["top"] - sheet_metrics["continueRect"]["top"]) <= 4.0
            assert sheet_metrics["clearRect"]["bottom"] <= sheet_metrics["submitRect"]["top"]

            # Assertion 5: Circular 32x32 .qty-stepper-btn in cart lines
            assert len(sheet_metrics["stepBtns"]) == 2
            for btn in sheet_metrics["stepBtns"]:
                assert btn["width"] == pytest.approx(32.0, abs=1.0)
                assert btn["height"] == pytest.approx(32.0, abs=1.0)
                assert btn["borderRadius"] == "50%"

            if screenshot_dir:
                page.screenshot(path=os.path.join(screenshot_dir, "mobile-cart-sheet-1cup.png"))

            # Increase quantity to 10 cups via circular '+' button and close sheet
            for _ in range(9):
                page.click("#cartSheet .cart-line-right .qty-stepper-btn:last-of-type")
            page.click("#cartSheet .cart-sheet-continue")
            page.wait_for_selector("#cartSheet.show", state="hidden")
            page.wait_for_timeout(150)

            # --- Assertion 2: 10 cups + applied coupon .cart-bar-summary ---
            bar_10cups = page.evaluate("""() => {
                const summary = document.querySelector('.cart-bar-summary');
                const submit = document.querySelector('.cart-bar-submit');
                const sRect = summary.getBoundingClientRect();
                const bRect = submit.getBoundingClientRect();
                return {
                    overflowX: summary.scrollWidth - summary.clientWidth,
                    gap: bRect.left - sRect.right,
                    couponText: document.querySelector('[data-cart-bar-coupon]').textContent,
                };
            }""")
            assert bar_10cups["overflowX"] <= 0, f"10-cup cart-bar-summary overflowed: {bar_10cups}"
            assert bar_10cups["gap"] >= 12.0, f"10-cup cart-bar gap < 12px: {bar_10cups}"
            assert "券已省" in bar_10cups["couponText"]

            if screenshot_dir:
                page.screenshot(path=os.path.join(screenshot_dir, "mobile-menu-10cups.png"))

            # --- Assertion 8: Cashier page at 375x812 and 1280x800 ---
            page.goto(f"{base_url}/__test_login_cashier", wait_until="domcontentloaded")
            page.goto(f"{base_url}/cashier", wait_until="networkidle")
            page.click(".drink-card[data-product-id='1']")
            page.wait_for_selector("#drinkConfigurator.show")
            page.click("[data-config-save]")
            page.wait_for_selector("#drinkConfigurator.show", state="hidden")
            page.wait_for_timeout(350)

            cashier_mobile = page.evaluate("""() => {
                const summary = document.querySelector('.cart-bar-summary');
                const submit = document.querySelector('.cart-bar-submit');
                return {
                    overflowX: summary.scrollWidth - summary.clientWidth,
                    gap: submit.getBoundingClientRect().left - summary.getBoundingClientRect().right,
                    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                };
            }""")
            assert cashier_mobile["overflowX"] <= 0
            assert cashier_mobile["gap"] >= 12.0
            assert cashier_mobile["docOverflow"] <= 0

            if screenshot_dir:
                page.screenshot(path=os.path.join(screenshot_dir, "mobile-cashier.png"))

            # Desktop 1280x800 check on cashier
            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(150)
            cashier_desktop = page.evaluate("""() => {
                const cards = Array.from(document.querySelectorAll('.menu-group:first-of-type .drink-card'));
                const r0 = cards[0] ? cards[0].getBoundingClientRect() : null;
                const r1 = cards[1] ? cards[1].getBoundingClientRect() : null;
                return {
                    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                    cardCount: cards.length,
                    twoColumns: Boolean(r0 && r1 && Math.abs(r0.top - r1.top) <= 2 && r1.left > r0.left),
                };
            }""")
            assert cashier_desktop["docOverflow"] <= 0
            assert cashier_desktop["cardCount"] >= 2
            assert cashier_desktop["twoColumns"] is True

            if screenshot_dir:
                page.screenshot(path=os.path.join(screenshot_dir, "desktop-cashier.png"))

            # Ultra-narrow 320px cart bar check (10 cups + >= ¥1,000 + coupon)
            narrow_ctx = browser.new_context(viewport={"width": 320, "height": 812})
            try:
                narrow_page = narrow_ctx.new_page()
                narrow_page.goto(f"{base_url}/__test_login_member", wait_until="domcontentloaded")
                narrow_page.goto(f"{base_url}/?coupon_id=201", wait_until="networkidle")
                narrow_bar = narrow_page.evaluate("""() => {
                    const bar = document.querySelector('.cart-bar');
                    bar.hidden = false;
                    document.querySelector('[data-cart-count]').textContent = '10 杯';
                    document.querySelector('[data-cart-total]').textContent = '¥1,234.00';
                    const cp = document.querySelector('[data-cart-bar-coupon]');
                    cp.hidden = false;
                    cp.textContent = '券已省 ¥5.00';
                    document.querySelector('.cart-bar-summary-sub').classList.add('has-coupon');
                    const summary = document.querySelector('.cart-bar-summary');
                    return {
                        overflowX: summary.scrollWidth - summary.clientWidth,
                        docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                    };
                }""")
                assert narrow_bar["overflowX"] <= 0, f"320px cart-bar-summary overflowed: {narrow_bar}"
                assert narrow_bar["docOverflow"] <= 0
            finally:
                narrow_ctx.close()

            # No-JS 767px non-overflowing tabs must not render phantom fade
            nojs_ctx = browser.new_context(viewport={"width": 767, "height": 800}, java_script_enabled=False)
            try:
                nojs_page = nojs_ctx.new_page()
                nojs_page.goto(f"{base_url}/__test_login_member", wait_until="domcontentloaded")
                nojs_page.goto(f"{base_url}/", wait_until="load")
                nojs_tabs = nojs_page.evaluate("""() => {
                    const wrap = document.querySelector('[data-menu-tabs-wrap]');
                    const tabs = wrap.querySelector('.menu-tabs');
                    return {
                        overflowX: tabs.scrollWidth - tabs.clientWidth,
                        afterOpacity: parseFloat(window.getComputedStyle(wrap, '::after').opacity),
                    };
                }""")
                assert nojs_tabs["overflowX"] <= 1
                assert nojs_tabs["afterOpacity"] == pytest.approx(0.0, abs=0.05)
            finally:
                nojs_ctx.close()
        finally:
            browser.close()
