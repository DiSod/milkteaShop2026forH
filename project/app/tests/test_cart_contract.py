"""客户端多行购物车与共享规格配置器的静态契约与表单解析测试。

无需连接 SQL Server，覆盖：
  1. `_parse_items` 支持同款饮品多行不同规格、20 行 × 20 杯、删除行重排后
     `topping_id_N` 下标对齐，以及无 JS 降级提交（跳过 qty=0 的行）。
  2. `_menu_cards.html` 共享配置器不含 `name` 属性（不干扰无 JS 提交），
     静态兜底对话框保留 0 杯默认且支持 1–20 杯。
  3. `_cart_shell.html` 含隐藏域容器、提示条与抽屉底部的总杯数/总金额展示。
"""

import ast
import pathlib
import re

APP_DIR = pathlib.Path(__file__).resolve().parent.parent
TEMPLATES_DIR = APP_DIR / "web" / "templates"
ROUTES_MEMBER = APP_DIR / "web" / "routes_member.py"


class _MultiDict:
    """最小化模拟 Flask request.form.getlist()。"""

    def __init__(self, pairs):
        self._data = {}
        for key, value in pairs:
            self._data.setdefault(key, []).append(str(value))

    def getlist(self, key):
        return list(self._data.get(key, []))

    def get(self, key, default=None):
        values = self._data.get(key)
        return values[0] if values else default


def _load_parse_items():
    """从 routes_member.py 直接提取纯函数 `_parse_items`（不触发数据库/Flask 依赖）。"""
    source = ROUTES_MEMBER.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(ROUTES_MEMBER))
    fn_node = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_parse_items"
    )
    mod = ast.Module(body=[fn_node], type_ignores=[])
    ns = {}
    exec(compile(mod, str(ROUTES_MEMBER), "exec"), ns)
    return ns["_parse_items"]


def test_parse_items_accepts_multiple_variants_of_same_product():
    parse_items = _load_parse_items()
    form = _MultiDict(
        [
            ("product_id", "101"),
            ("cup_spec_id", "1"),
            ("sugar_spec_id", "10"),
            ("ice_spec_id", "20"),
            ("qty", "2"),
            ("topping_id_0", "1"),
            ("topping_id_0", "3"),
            ("product_id", "101"),
            ("cup_spec_id", "2"),
            ("sugar_spec_id", "11"),
            ("ice_spec_id", "21"),
            ("qty", "12"),
            ("topping_id_1", "2"),
        ]
    )
    items = parse_items(form)
    assert len(items) == 2
    assert items[0] == {
        "product_id": 101,
        "cup_spec_id": 1,
        "sugar_spec_id": 10,
        "ice_spec_id": 20,
        "qty": 2,
        "toppings": [{"topping_id": 1, "qty": 2}, {"topping_id": 3, "qty": 2}],
    }
    assert items[1] == {
        "product_id": 101,
        "cup_spec_id": 2,
        "sugar_spec_id": 11,
        "ice_spec_id": 21,
        "qty": 12,
        "toppings": [{"topping_id": 2, "qty": 12}],
    }


def test_parse_items_supports_max_20_lines_and_20_cups():
    parse_items = _load_parse_items()
    pairs = []
    for idx in range(20):
        pairs.extend(
            [
                ("product_id", "101"),
                ("cup_spec_id", "1"),
                ("sugar_spec_id", str(10 + (idx % 4))),
                ("ice_spec_id", str(20 + (idx // 4))),
                ("qty", "20"),
                (f"topping_id_{idx}", "1"),
            ]
        )
    items = parse_items(_MultiDict(pairs))
    assert len(items) == 20
    assert all(it["qty"] == 20 and it["toppings"] == [{"topping_id": 1, "qty": 20}] for it in items)


def test_parse_items_no_js_fallback_skips_zero_qty_products():
    parse_items = _load_parse_items()
    form = _MultiDict(
        [
            ("product_id", "101"),
            ("cup_spec_id", "1"),
            ("sugar_spec_id", "10"),
            ("ice_spec_id", "20"),
            ("qty", "0"),
            ("product_id", "102"),
            ("cup_spec_id", "2"),
            ("sugar_spec_id", "11"),
            ("ice_spec_id", "21"),
            ("qty", "3"),
            ("topping_id_1", "5"),
        ]
    )
    items = parse_items(form)
    assert items == [
        {
            "product_id": 102,
            "cup_spec_id": 2,
            "sugar_spec_id": 11,
            "ice_spec_id": 21,
            "qty": 3,
            "toppings": [{"topping_id": 5, "qty": 3}],
        }
    ]


def test_menu_cards_template_preserves_progressive_enhancement_and_shared_configurator():
    html = (TEMPLATES_DIR / "_menu_cards.html").read_text(encoding="utf-8")
    assert "data-product-id=" in html
    assert "range(1, 21)" in html
    assert '<option value="0">0 杯</option>' in html
    assert "data-drink-configurator" in html

    config_section = html.split("data-drink-configurator", 1)[1]
    assert not re.search(r'(?<![-\w])name="', config_section), (
        "共享规格配置器不得带 name 属性，避免无 JS 时向服务端多提交字段"
    )


def test_cart_shell_template_has_hidden_inputs_and_drawer_footer_totals():
    html = (TEMPLATES_DIR / "_cart_shell.html").read_text(encoding="utf-8")
    assert "data-cart-hidden-inputs" in html
    assert "data-cart-feedback" in html
    assert "data-cart-sheet-count" in html
    assert "data-cart-sheet-total" in html
