"""菜单交互契约测试（无需数据库）：
1. _parse_items 同时兼容新索引单选字段（cup_spec_id_<i> 等）与旧平行列表字段。
2. _menu_cards.html 渲染吸顶搜索栏、分类锚点标签、分组 section、单选药丸、
   默认 1 杯预览步进器 + 隐藏 qty=0，且不暴露内部 SKU 编码（product_code）。
"""

import pathlib
import re
import sys
import types

import pytest
from jinja2 import Environment, FileSystemLoader
from werkzeug.datastructures import MultiDict

APP_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

try:
    import pyodbc  # noqa: F401
except ModuleNotFoundError:
    _stub = types.ModuleType("pyodbc")
    _stub.Error = Exception
    _stub.IntegrityError = Exception
    _stub.ProgrammingError = Exception
    sys.modules.setdefault("pyodbc", _stub)

from web.routes_member import _parse_items  # noqa: E402

TEMPLATES_DIR = APP_DIR / "web" / "templates"


def _sample_menu_data():
    cards = {
        "groups": [
            {
                "category_name": "招牌奶茶",
                "cards": [
                    {
                        "product_id": 101,
                        "product_code": "SKU-MT-001",
                        "product_name": "珍珠奶茶",
                        "category_name": "招牌奶茶",
                        "price_min": 14.0,
                        "price_max": 17.0,
                        "sold_out": False,
                        "cups": [
                            {"cup_spec_id": 1, "cup_spec_name": "中杯", "price": 14.0, "sold_out": False},
                            {"cup_spec_id": 2, "cup_spec_name": "大杯", "price": 17.0, "sold_out": False},
                        ],
                    },
                    {
                        "product_id": 102,
                        "product_code": "SKU-MT-002",
                        "product_name": "桂花乌龙拿铁",
                        "category_name": "招牌奶茶",
                        "price_min": 17.0,
                        "price_max": 17.0,
                        "sold_out": False,
                        "cups": [
                            {"cup_spec_id": 1, "cup_spec_name": "中杯", "price": 14.0, "sold_out": True},
                            {"cup_spec_id": 2, "cup_spec_name": "大杯", "price": 17.0, "sold_out": False},
                        ],
                    },
                ],
            },
            {
                "category_name": "鲜果茶",
                "cards": [
                    {
                        "product_id": 201,
                        "product_code": "SKU-FT-001",
                        "product_name": "杨枝甘露",
                        "category_name": "鲜果茶",
                        "price_min": 18.0,
                        "price_max": 21.0,
                        "sold_out": False,
                        "cups": [
                            {"cup_spec_id": 1, "cup_spec_name": "中杯", "price": 18.0, "sold_out": False},
                            {"cup_spec_id": 2, "cup_spec_name": "大杯", "price": 21.0, "sold_out": False},
                        ],
                    }
                ],
            },
        ],
        "sold_out": [
            {
                "product_id": 301,
                "product_code": "SKU-SO-001",
                "product_name": "季节限定草莓乳茶",
                "category_name": "鲜果茶",
                "price_min": 20.0,
                "price_max": 20.0,
                "sold_out": True,
                "cups": [],
            }
        ],
    }
    options = {
        "specs": {
            "CUP": [
                {"spec_option_id": 1, "spec_code": "M", "spec_name": "中杯", "extra_price": 0.0},
                {"spec_option_id": 2, "spec_code": "L", "spec_name": "大杯", "extra_price": 3.0},
            ],
            "SUGAR": [
                {"spec_option_id": 11, "spec_code": "S100", "spec_name": "正常糖", "extra_price": 0.0},
                {"spec_option_id": 12, "spec_code": "S50", "spec_name": "五分糖", "extra_price": 0.0},
                {"spec_option_id": 13, "spec_code": "S0", "spec_name": "无糖", "extra_price": 0.0},
            ],
            "ICE": [
                {"spec_option_id": 21, "spec_code": "I100", "spec_name": "正常冰", "extra_price": 0.0},
                {"spec_option_id": 22, "spec_code": "I50", "spec_name": "少冰", "extra_price": 0.0},
                {"spec_option_id": 23, "spec_code": "I0", "spec_name": "热饮", "extra_price": 0.0},
            ],
        },
        "toppings": [
            {"topping_id": 31, "topping_code": "T1", "topping_name": "珍珠", "extra_price": 2.0},
            {"topping_id": 32, "topping_code": "T2", "topping_name": "椰果", "extra_price": 2.0},
        ],
    }
    return cards, options


def _render_menu_cards(cards, options) -> str:
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)
    return env.get_template("_menu_cards.html").render(cards=cards, options=options)


def test_parse_items_indexed_radio_fields():
    form = MultiDict(
        [
            ("product_id", "101"),
            ("qty", "0"),
            ("cup_spec_id_0", "1"),
            ("sugar_spec_id_0", "11"),
            ("ice_spec_id_0", "21"),
            ("product_id", "102"),
            ("qty", "2"),
            ("cup_spec_id_1", "2"),
            ("sugar_spec_id_1", "12"),
            ("ice_spec_id_1", "22"),
            ("topping_id_1", "31"),
            ("topping_id_1", "32"),
            ("product_id", "201"),
            ("qty", "1"),
            ("cup_spec_id_2", "1"),
            ("sugar_spec_id_2", "13"),
            ("ice_spec_id_2", "23"),
        ]
    )

    items = _parse_items(form)

    assert items == [
        {
            "product_id": 102,
            "cup_spec_id": 2,
            "sugar_spec_id": 12,
            "ice_spec_id": 22,
            "qty": 2,
            "toppings": [
                {"topping_id": 31, "qty": 2},
                {"topping_id": 32, "qty": 2},
            ],
        },
        {
            "product_id": 201,
            "cup_spec_id": 1,
            "sugar_spec_id": 13,
            "ice_spec_id": 23,
            "qty": 1,
            "toppings": [],
        },
    ]


def test_parse_items_legacy_parallel_lists_fallback():
    form = MultiDict(
        [
            ("product_id", "101"),
            ("cup_spec_id", "1"),
            ("sugar_spec_id", "11"),
            ("ice_spec_id", "21"),
            ("qty", "0"),
            ("product_id", "102"),
            ("cup_spec_id", "2"),
            ("sugar_spec_id", "12"),
            ("ice_spec_id", "22"),
            ("qty", "3"),
            ("topping_id_1", "31"),
        ]
    )

    items = _parse_items(form)

    assert items == [
        {
            "product_id": 102,
            "cup_spec_id": 2,
            "sugar_spec_id": 12,
            "ice_spec_id": 22,
            "qty": 3,
            "toppings": [{"topping_id": 31, "qty": 3}],
        }
    ]


def test_menu_cards_renders_search_tabs_pills_and_hides_sku():
    cards, options = _sample_menu_data()
    html = _render_menu_cards(cards, options)

    # 1. Sticky toolbar with search input and category anchor pills
    assert 'class="menu-toolbar"' in html
    assert "data-menu-search" in html
    assert 'href="#menu-cat-0"' in html
    assert 'href="#menu-cat-1"' in html
    assert 'href="#menu-cat-soldout"' in html
    assert 'id="menu-cat-0"' in html
    assert 'id="menu-cat-1"' in html
    assert 'id="menu-cat-soldout"' in html
    assert "data-menu-empty" in html

    # 2. No visible SKU / product_code anywhere in cards or modal headers
    for sku in ("SKU-MT-001", "SKU-MT-002", "SKU-FT-001", "SKU-SO-001"):
        assert sku not in html

    # 3. Radio pills with global indexed names and no <select> dropdowns
    assert "<select" not in html
    for idx in (0, 1, 2):
        assert f'name="cup_spec_id_{idx}"' in html
        assert f'name="sugar_spec_id_{idx}"' in html
        assert f'name="ice_spec_id_{idx}"' in html
        assert f'name="topping_id_{idx}"' in html

    # 4. Sold-out cup option is disabled and first available cup is checked
    # Product 102 (index 1) has cup_spec_id=1 sold out and cup_spec_id=2 available.
    sold_out_cup = re.search(
        r'<input[^>]*name="cup_spec_id_1"[^>]*value="1"[^>]*>', html
    )
    available_cup = re.search(
        r'<input[^>]*name="cup_spec_id_1"[^>]*value="2"[^>]*>', html
    )
    assert sold_out_cup is not None and "disabled" in sold_out_cup.group(0)
    assert "checked" not in sold_out_cup.group(0)
    assert available_cup is not None and "checked" in available_cup.group(0)

    # 5. Quantity uses hidden committed qty=0 + stepper defaulting preview to 1 cup
    assert html.count('name="qty" value="0" data-qty') == 3
    assert html.count("data-qty-minus") == 3
    assert html.count("data-qty-plus") == 3
    assert html.count(">1 杯<") == 3
    assert "请选择数量" not in html
    assert "小计 ¥14.00（¥14.00 × 1）" in html
