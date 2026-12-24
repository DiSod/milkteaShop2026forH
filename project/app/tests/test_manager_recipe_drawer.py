"""店长台一体化商品与配方发布抽屉的单元测试与契约测试（离线可跑）。

覆盖需求与验收标准：
  1. GET /manager 展示发布就绪徽章、缺配方警告、已配置杯型与侧滑抽屉结构（单只读会话）。
  2. GET /manager/product/<id>/recipe 返回商品基础信息与完整配方行（含 NULL 糖度与指定糖度）。
  3. POST /manager/product/save 与 POST /manager/product/<id>/save 在单事务内原子写入
     tbl_product 与 tbl_recipe，异常时整体回滚不留半写状态。
  4. 无有效配方行时阻止将 product_status 设为 ON_SALE，但允许存为 OFF_SALE 草稿。
  5. 数据库提交前强制校验复合唯一键 (product_id, cup_spec_id, sugar_spec_id, ingredient_id)。
  6. 校验非法杯型、非法糖度、停用原料、非正用量与重复商品编码。
  7. Flask 路由守卫与 service.admin 两层均拒绝 CASHIER / MAKER / STOCKER 越权访问。
"""

from datetime import date
from decimal import Decimal

import pytest

from app import create_app
from config import Config
from dao import db
from service import admin
from service.errors import PermissionDenied


class _FakeCursor:
    def __init__(self, tracker, responder):
        self._tracker = tracker
        self._responder = responder
        self.description = None
        self.rowcount = 0
        self._rows = []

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

    def executemany(self, sql, seq_of_params):
        text = " ".join(sql.split())
        batch = list(seq_of_params)
        self._tracker["round_trips"].append(("executemany", text, batch))
        self._responder(text, batch)
        self.description = None
        self._rows = []
        self.rowcount = len(batch)

    def nextset(self):
        return False

    def fetchall(self):
        return list(self._rows)

    def close(self):
        pass


class _FakeConnection:
    def __init__(self, tracker, responder):
        self._tracker = tracker
        self._responder = responder

    def cursor(self):
        return _FakeCursor(self._tracker, self._responder)

    def commit(self):
        self._tracker["commits"] += 1
        self._tracker["round_trips"].append(("commit", None, None))

    def rollback(self):
        self._tracker["rollbacks"] += 1
        self._tracker["round_trips"].append(("rollback", None, None))

    def close(self):
        pass


def _default_responder(sql: str, params):
    if "usp_daily_report" in sql:
        return [(date(2026, 9, 23), 12, 11, 1, 18, Decimal("280.00"), Decimal("10.00"), Decimal("270.00"), 6)]
    if "usp_sales_report" in sql:
        return [(date(2026, 9, 17), date(2026, 9, 23), 50, 72, Decimal("1080.00"), Decimal("30.00"), Decimal("21.60"))]
    if "fn_sales_summary" in sql:
        return [(1, "幽兰拿铁", 20, Decimal("320.00"))]
    if "FROM tbl_product p" in sql and "WHERE p.product_id = ?" in sql:
        if params == (26,):
            return [(26, "P026", "幽兰拿铁", 1, "招牌鲜奶", Decimal("16.00"), "ON_SALE")]
        if params == (30,):
            return [(30, "P030", "红丝绒奶昔", 2, "季节限定", Decimal("12.00"), "ON_SALE")]
        return []
    if "FROM tbl_product p" in sql:
        return [
            (26, "P026", "幽兰拿铁", "招牌鲜奶", Decimal("16.00"), "ON_SALE"),
            (30, "P030", "红丝绒奶昔", "季节限定", Decimal("12.00"), "ON_SALE"),
        ]
    if "SELECT product_id FROM tbl_product WHERE product_code = ?" in sql:
        return [(26,)] if params == ("P026",) else []
    if "FROM tbl_product_category" in sql:
        return [
            (1, "C01", "招牌鲜奶"),
            (2, "C02", "季节限定"),
        ]
    if "FROM tbl_recipe r" in sql and "GROUP BY" in sql:
        return [
            (26, 1, "中杯", 1, 9),
            (26, 2, "大杯", 2, 9),
        ]
    if "FROM tbl_recipe" in sql and "WHERE product_id = ?" in sql:
        if params == (26,):
            return [
                (1, 1, None, 10, Decimal("5.000")),
                (2, 1, None, 11, Decimal("200.000")),
                (3, 1, 5, 12, Decimal("15.000")),
                (4, 2, None, 10, Decimal("7.000")),
            ]
        return []
    if "FROM tbl_spec_option" in sql:
        return [
            (1, "CUP", "M", "中杯", Decimal("0.00"), 1),
            (2, "CUP", "L", "大杯", Decimal("3.00"), 2),
            (4, "SUGAR", "NONE", "无糖", Decimal("0.00"), 2),
            (5, "SUGAR", "S30", "三分糖", Decimal("0.00"), 3),
            (6, "SUGAR", "S50", "五分糖", Decimal("0.00"), 4),
            (7, "SUGAR", "S70", "七分糖", Decimal("0.00"), 5),
            (8, "SUGAR", "FULL", "全糖", Decimal("0.00"), 6),
            (9, "ICE", "NO_ICE", "去冰", Decimal("0.00"), 1),
        ]
    if "FROM tbl_ingredient" in sql:
        return [
            (10, "I010", "乌龙茶", "g", "500g", Decimal("984.000"), Decimal("100"), Decimal("500"), Decimal("0.1"), 0, 1),
            (11, "I011", "纯牛奶", "ml", "1L", Decimal("59800.000"), Decimal("5000"), Decimal("20000"), Decimal("0.01"), 0, 1),
            (12, "I012", "果糖", "ml", "2L", Decimal("12000.000"), Decimal("1000"), Decimal("5000"), Decimal("0.01"), 0, 1),
            (99, "I099", "已停用原料", "g", "100g", Decimal("100.000"), Decimal("10"), Decimal("50"), Decimal("0.1"), 0, 0),
        ]
    if "INSERT INTO tbl_product" in sql:
        return [(31,)]
    if "UPDATE tbl_product" in sql or "DELETE FROM tbl_recipe" in sql or "INSERT INTO tbl_recipe" in sql:
        return None
    return []


@pytest.fixture()
def fake_db(monkeypatch):
    tracker = {
        "sessions": [],
        "connects": 0,
        "commits": 0,
        "rollbacks": 0,
        "round_trips": [],
        "responder": _default_responder,
    }

    def _fake_connect(_conn_str, autocommit=False, timeout=5):
        tracker["connects"] += 1
        return _FakeConnection(tracker, tracker["responder"])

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


def _login_as(client, role: str):
    with client.session_transaction() as sess:
        sess.clear()
        sess["staff"] = {
            "employee_id": 1,
            "employee_code": "E001",
            "employee_name": "张伟",
            "role": role,
        }


# ------------------------------------------------------------ 1. 工作台展示


def test_manager_page_shows_readiness_badges_and_drawer(client, fake_db):
    _login_as(client, "MANAGER")
    resp = client.get("/manager")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    assert "商品档案（2 个）" in html
    assert "1 项待补全配方" in html
    assert "中杯 / 大杯 (18项)" in html
    assert "缺配方（菜单不可见）" in html
    assert "补全配方" in html
    assert "新建商品与配方" in html
    assert 'id="recipe-drawer"' in html
    assert 'id="btn-scale-sync"' in html

    assert fake_db["sessions"] == [{"db_user": "usr_test_manager", "read_only": True}]
    assert fake_db["rollbacks"] == 0


# ------------------------------------------------------------ 2. 读取商品与配方


def test_get_product_recipe_returns_product_and_rows(client, fake_db):
    _login_as(client, "MANAGER")
    resp = client.get("/manager/product/26/recipe", headers={"Accept": "application/json"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["product"]["product_code"] == "P026"
    assert data["product"]["category_id"] == 1
    assert data["product"]["base_price"] == "16.00"
    assert len(data["recipes"]) == 4
    assert data["recipes"][0]["sugar_spec_id"] is None
    assert data["recipes"][2]["sugar_spec_id"] == 5


def test_get_product_recipe_not_found_returns_404(client, fake_db):
    _login_as(client, "MANAGER")
    resp = client.get("/manager/product/999/recipe", headers={"Accept": "application/json"})
    assert resp.status_code == 404
    assert resp.get_json()["code"] == "NOT_FOUND"


# ------------------------------------------------------------ 3. 单事务原子新建/编辑


def test_save_new_product_with_recipe_commits_in_single_transaction(client, fake_db):
    _login_as(client, "MANAGER")
    payload = {
        "product_code": "P031",
        "product_name": "桂花珍珠奶茶",
        "category_id": 2,
        "base_price": "10.00",
        "product_status": "ON_SALE",
        "recipes": [
            {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 10, "qty": "5"},
            {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 11, "qty": "200"},
            {"cup_spec_id": 1, "sugar_spec_id": 5, "ingredient_id": 12, "qty": "15"},
            {"cup_spec_id": 2, "sugar_spec_id": None, "ingredient_id": 10, "qty": "7"},
        ],
    }
    resp = client.post(
        "/manager/product/save",
        json=payload,
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["ok"] is True
    assert data["product_id"] == 31
    assert data["recipe_count"] == 4
    assert data["status"] == "ON_SALE"

    assert fake_db["sessions"] == [{"db_user": "usr_test_manager", "read_only": False}]
    assert fake_db["connects"] == 1
    assert fake_db["commits"] == 1
    assert fake_db["rollbacks"] == 0

    recipe_inserts = [
        batch for kind, sql, batch in fake_db["round_trips"]
        if kind == "executemany" and "INSERT INTO tbl_recipe" in sql
    ]
    assert len(recipe_inserts) == 1
    assert len(recipe_inserts[0]) == 4
    assert recipe_inserts[0][0] == (31, 1, None, 10, Decimal("5.000"))
    assert recipe_inserts[0][2] == (31, 1, 5, 12, Decimal("15.000"))


def test_save_edit_product_replaces_recipes_atomically(client, fake_db):
    _login_as(client, "MANAGER")
    payload = {
        "product_code": "P030",
        "product_name": "红丝绒奶昔（升级）",
        "category_id": 2,
        "base_price": "13.00",
        "product_status": "ON_SALE",
        "recipes": [
            {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 11, "qty": "220"},
            {"cup_spec_id": 2, "sugar_spec_id": None, "ingredient_id": 11, "qty": "308"},
        ],
    }
    resp = client.post(
        "/manager/product/30/save",
        json=payload,
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["recipe_count"] == 2
    assert fake_db["connects"] == 1
    assert fake_db["commits"] == 1
    assert fake_db["rollbacks"] == 0

    ops = [sql for _kind, sql, _p in fake_db["round_trips"] if sql]
    assert any("UPDATE tbl_product" in s for s in ops)
    assert any("DELETE FROM tbl_recipe WHERE product_id = ?" in s for s in ops)
    assert any("INSERT INTO tbl_recipe" in s for s in ops)


def test_recipe_insert_failure_rolls_back_entire_transaction(client, fake_db):
    _login_as(client, "MANAGER")
    base_responder = fake_db["responder"]

    def _boom_on_recipe(sql, params):
        if "INSERT INTO tbl_recipe" in sql:
            raise RuntimeError("simulated DB failure")
        return base_responder(sql, params)

    fake_db["responder"] = _boom_on_recipe

    resp = client.post(
        "/manager/product/save",
        json={
            "product_code": "P032",
            "product_name": "回滚测试",
            "category_id": 1,
            "base_price": "10.00",
            "product_status": "ON_SALE",
            "recipes": [
                {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 10, "qty": "5"},
            ],
        },
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 500
    assert fake_db["commits"] == 0
    assert fake_db["rollbacks"] == 1


# ------------------------------------------------------------ 4. 校验护栏


def test_blocks_on_sale_without_recipe_and_allows_off_sale_draft(client, fake_db):
    _login_as(client, "MANAGER")
    blocked = client.post(
        "/manager/product/save",
        json={
            "product_code": "P033",
            "product_name": "无配方新品",
            "category_id": 1,
            "base_price": "12.00",
            "product_status": "ON_SALE",
            "recipes": [],
        },
        headers={"Accept": "application/json"},
    )
    assert blocked.status_code == 400
    assert "至少需要" in blocked.get_json()["message"]
    assert fake_db["connects"] == 0

    draft = client.post(
        "/manager/product/save",
        json={
            "product_code": "P033",
            "product_name": "无配方草稿",
            "category_id": 1,
            "base_price": "12.00",
            "product_status": "OFF_SALE",
            "recipes": [],
        },
        headers={"Accept": "application/json"},
    )
    assert draft.status_code == 201
    assert draft.get_json()["status"] == "OFF_SALE"
    assert draft.get_json()["recipe_count"] == 0
    assert fake_db["commits"] == 1


@pytest.mark.parametrize(
    "dup_recipes",
    [
        [
            {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 10, "qty": "5"},
            {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 10, "qty": "8"},
        ],
        [
            {"cup_spec_id": 1, "sugar_spec_id": 5, "ingredient_id": 12, "qty": "15"},
            {"cup_spec_id": 1, "sugar_spec_id": 5, "ingredient_id": 12, "qty": "20"},
        ],
    ],
)
def test_duplicate_composite_recipe_key_rejected_before_db(client, fake_db, dup_recipes):
    _login_as(client, "MANAGER")
    resp = client.post(
        "/manager/product/save",
        json={
            "product_code": "P034",
            "product_name": "重复原料测试",
            "category_id": 1,
            "base_price": "10.00",
            "product_status": "ON_SALE",
            "recipes": dup_recipes,
        },
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 400
    assert "重复原料" in resp.get_json()["message"]
    assert fake_db["connects"] == 0


def test_rejects_invalid_specs_inactive_ingredient_and_duplicate_code(client, fake_db):
    _login_as(client, "MANAGER")

    # 停用原料
    r_ing = client.post(
        "/manager/product/save",
        json={
            "product_code": "P035",
            "product_name": "停用原料测试",
            "category_id": 1,
            "base_price": "10.00",
            "product_status": "ON_SALE",
            "recipes": [
                {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 99, "qty": "5"},
            ],
        },
        headers={"Accept": "application/json"},
    )
    assert r_ing.status_code == 400
    assert "停用的原料" in r_ing.get_json()["message"]

    # 冰度误当糖度
    r_sugar = client.post(
        "/manager/product/save",
        json={
            "product_code": "P035",
            "product_name": "非法糖度测试",
            "category_id": 1,
            "base_price": "10.00",
            "product_status": "ON_SALE",
            "recipes": [
                {"cup_spec_id": 1, "sugar_spec_id": 9, "ingredient_id": 12, "qty": "15"},
            ],
        },
        headers={"Accept": "application/json"},
    )
    assert r_sugar.status_code == 400
    assert "糖度规格" in r_sugar.get_json()["message"]

    # 重复商品编码
    r_dup_code = client.post(
        "/manager/product/save",
        json={
            "product_code": "P026",
            "product_name": "重复编码",
            "category_id": 1,
            "base_price": "10.00",
            "product_status": "ON_SALE",
            "recipes": [
                {"cup_spec_id": 1, "sugar_spec_id": None, "ingredient_id": 10, "qty": "5"},
            ],
        },
        headers={"Accept": "application/json"},
    )
    assert r_dup_code.status_code == 400
    assert "已存在" in r_dup_code.get_json()["message"]
    assert fake_db["commits"] == 0


# ------------------------------------------------------------ 5. 角色权限隔离


@pytest.mark.parametrize("role", ["CASHIER", "MAKER", "STOCKER"])
def test_non_manager_roles_blocked_on_all_new_endpoints(client, fake_db, role):
    _login_as(client, role)

    r_get = client.get("/manager/product/26/recipe", headers={"Accept": "application/json"})
    assert r_get.status_code == 403
    assert r_get.get_json()["code"] == "PERMISSION_DENIED"

    r_create = client.post(
        "/manager/product/save",
        json={"product_code": "P099", "product_name": "越权", "category_id": 1, "base_price": "10", "product_status": "OFF_SALE", "recipes": []},
        headers={"Accept": "application/json"},
    )
    assert r_create.status_code == 403
    assert r_create.get_json()["code"] == "PERMISSION_DENIED"

    r_edit = client.post(
        "/manager/product/26/save",
        json={"product_name": "越权改", "category_id": 1, "base_price": "10", "product_status": "OFF_SALE", "recipes": []},
        headers={"Accept": "application/json"},
    )
    assert r_edit.status_code == 403
    assert r_edit.get_json()["code"] == "PERMISSION_DENIED"

    assert fake_db["connects"] == 0


@pytest.mark.parametrize("role", ["CASHIER", "MAKER", "STOCKER"])
def test_service_layer_rejects_non_manager_directly(role):
    with pytest.raises(PermissionDenied):
        admin.get_product_with_recipe(role, 26)
    with pytest.raises(PermissionDenied):
        admin.save_product_with_recipe(role, None, "P099", "越权", 1, "10.00", "OFF_SALE", [])
