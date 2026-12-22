"""制作工作台 KDS 订单小票与批量明细查询的单元测试（不依赖在线 SQL Server）。"""

import contextlib
import datetime as dt
import re
import sys
import types

import pytest

# 允许在未安装 pyodbc 的离线单测环境中导入 app / service.maker
if "pyodbc" not in sys.modules:
    try:
        import pyodbc  # noqa: F401
    except ModuleNotFoundError:
        _stub = types.ModuleType("pyodbc")
        _stub.Error = Exception
        _stub.InterfaceError = Exception
        _stub.DatabaseError = Exception
        _stub.OperationalError = Exception
        _stub.IntegrityError = Exception
        _stub.ProgrammingError = Exception
        sys.modules["pyodbc"] = _stub

from app import create_app
from config import Config
from dao import db, order_dao
from service import catalog, maker


class _FakeSession:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []

    def query(self, sql, params=()):
        self.calls.append((sql, params))
        if self.responses:
            return self.responses.pop(0)
        return []


def test_list_queue_items_empty_skips_query():
    s = _FakeSession()
    assert order_dao.list_queue_items(s, []) == []
    assert s.calls == []


def test_list_queue_items_batched_sql_respects_role_maker_grants():
    s = _FakeSession(responses=[[]])
    order_dao.list_queue_items(s, [101, 102, 101])

    assert len(s.calls) == 1
    sql, params = s.calls[0]
    assert params == (101, 102)
    assert "IN (?, ?)" in sql

    # 仅访问 role_maker 已获授权的表，绝不触碰 tbl_member 或 vw_order_detail_full
    for allowed in (
        "tbl_order_detail",
        "tbl_product",
        "tbl_spec_option",
        "tbl_order_detail_topping",
        "tbl_topping",
    ):
        assert allowed in sql
    assert "tbl_member" not in sql.lower()
    assert "vw_order_detail_full" not in sql.lower()


def test_board_empty_queue_runs_single_query(monkeypatch):
    fake_session = _FakeSession(responses=[[]])
    seen_users = []

    @contextlib.contextmanager
    def _fake_open_session(db_user=None, read_only=False):
        seen_users.append(db_user)
        yield fake_session

    monkeypatch.setattr(db, "open_session", _fake_open_session)

    tickets = maker.board("MAKER", limit=15)
    assert tickets == []
    assert seen_users == ["usr_test_maker"]
    assert len(fake_session.calls) == 1
    assert fake_session.calls[0][1] == (15,)


def test_board_executes_bounded_two_queries_and_groups_items_fifo(monkeypatch):
    headers = [
        (101, "ORD202610050001", 101, "PENDING", dt.datetime(2026, 10, 5, 14, 12), 42.0),
        (102, "ORD202610050002", 102, "MAKING", dt.datetime(2026, 10, 5, 14, 14), 36.0),
        (103, "ORD202610050003", 103, "READY", dt.datetime(2026, 10, 5, 14, 8), 18.0),
    ]
    item_rows = [
        # 订单 101 第 1 行：珍珠奶茶 ×2，含 2 种加料（返回两行但只应生成 1 条饮品明细）
        (101, 1001, 1, "珍珠奶茶", 2, "大杯", "五分糖", "少冰", "珍珠", 1),
        (101, 1001, 1, "珍珠奶茶", 2, "大杯", "五分糖", "少冰", "布丁", 1),
        # 订单 101 第 2 行：无加料
        (101, 1002, 2, "招牌柠檬水", 1, "大杯", "三分糖", "正常冰", None, None),
        # 订单 102：部分规格为 NULL、无加料
        (102, 1003, 1, "热纯茶", 1, "中杯", None, "热饮", None, None),
        # 订单 103：全部规格为 NULL、无加料
        (103, 1004, 1, "纯净水", 1, None, None, None, None, None),
    ]
    fake_session = _FakeSession(responses=[headers, item_rows])
    seen_users = []

    @contextlib.contextmanager
    def _fake_open_session(db_user=None, read_only=False):
        seen_users.append(db_user)
        yield fake_session

    monkeypatch.setattr(db, "open_session", _fake_open_session)

    tickets = maker.board("MAKER", limit=20)
    assert seen_users == ["usr_test_maker"]
    assert len(fake_session.calls) == 2
    assert fake_session.calls[1][1] == (101, 102, 103)

    assert [t["order_id"] for t in tickets] == [101, 102, 103]
    assert [t["status_label"] for t in tickets] == ["待制作", "制作中", "待取餐"]
    assert [t["action_label"] for t in tickets] == ["开始制作", "制作完成", "已取餐"]
    assert [t["can_cancel"] for t in tickets] == [True, False, False]

    # 校验多加料分组不重复饮品行
    t101_items = tickets[0]["items"]
    assert len(t101_items) == 2
    assert t101_items[0]["product_name"] == "珍珠奶茶"
    assert t101_items[0]["qty"] == 2
    assert t101_items[0]["specs"] == ["大杯", "五分糖", "少冰"]
    assert t101_items[0]["toppings"] == [
        {"name": "珍珠", "qty": 1},
        {"name": "布丁", "qty": 1},
    ]
    assert t101_items[1]["toppings"] == []

    # 校验可空规格被干净省略
    assert tickets[1]["items"][0]["specs"] == ["中杯", "热饮"]
    assert tickets[2]["items"][0]["specs"] == []
    assert tickets[2]["items"][0]["toppings"] == []


def test_maker_route_renders_kds_ticket_cards(monkeypatch):
    sample_tickets = [
        {
            "order_id": 101,
            "order_no": "ORD202610050001",
            "pickup_no": 101,
            "order_status": "PENDING",
            "status_label": "待制作",
            "action_label": "开始制作",
            "order_time": dt.datetime(2026, 10, 5, 14, 12),
            "amount_paid": 42.0,
            "can_cancel": True,
            "items": [
                {
                    "order_detail_id": 1001,
                    "line_no": 1,
                    "product_name": "珍珠奶茶",
                    "qty": 2,
                    "cup_name": "大杯",
                    "sugar_name": "五分糖",
                    "ice_name": "少冰",
                    "specs": ["大杯", "五分糖", "少冰"],
                    "toppings": [{"name": "珍珠", "qty": 1}, {"name": "布丁", "qty": 1}],
                },
                {
                    "order_detail_id": 1002,
                    "line_no": 2,
                    "product_name": "纯净水",
                    "qty": 1,
                    "cup_name": None,
                    "sugar_name": None,
                    "ice_name": None,
                    "specs": [],
                    "toppings": [],
                },
            ],
        },
        {
            "order_id": 102,
            "order_no": "ORD202610050002",
            "pickup_no": 102,
            "order_status": "MAKING",
            "status_label": "制作中",
            "action_label": "制作完成",
            "order_time": dt.datetime(2026, 10, 5, 14, 14),
            "amount_paid": 24.0,
            "can_cancel": False,
            "items": [
                {
                    "order_detail_id": 1003,
                    "line_no": 1,
                    "product_name": "芋泥波波奶茶",
                    "qty": 1,
                    "cup_name": "中杯",
                    "sugar_name": "七分糖",
                    "ice_name": "去冰",
                    "specs": ["中杯", "七分糖", "去冰"],
                    "toppings": [{"name": "芋圆", "qty": 1}],
                }
            ],
        },
        {
            "order_id": 103,
            "order_no": "ORD202610050003",
            "pickup_no": 103,
            "order_status": "READY",
            "status_label": "待取餐",
            "action_label": "已取餐",
            "order_time": dt.datetime(2026, 10, 5, 14, 8),
            "amount_paid": 18.0,
            "can_cancel": False,
            "items": [
                {
                    "order_detail_id": 1004,
                    "line_no": 1,
                    "product_name": "黑糖珍珠鲜奶",
                    "qty": 1,
                    "cup_name": "中杯",
                    "sugar_name": "全糖",
                    "ice_name": "热饮",
                    "specs": ["中杯", "全糖", "热饮"],
                    "toppings": [],
                }
            ],
        },
    ]
    sample_cards = {
        "cup_names": ["中杯", "大杯"],
        "attention": [
            {
                "product_name": "杨枝甘露",
                "product_code": "P005",
                "cells": {
                    "中杯": {"ingredient_out": True, "makeable": 0},
                    "大杯": {"ingredient_out": True, "makeable": 0},
                },
                "status_tone": "danger",
                "status_label": "已沽清",
            }
        ],
        "others": [],
        "total_products": 1,
        "total_rows": 2,
    }

    monkeypatch.setattr(
        maker,
        "board_page",
        lambda role, limit=20: {"queue": sample_tickets, "cards": sample_cards},
    )

    app = create_app(Config)
    app.config.update(TESTING=True)
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess["staff"] = {
                "employee_id": 3,
                "employee_code": "E003",
                "employee_name": "王强",
                "role": "MAKER",
            }
        resp = client.get("/maker")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)

    # 卡片与订单信息
    assert "待处理订单" in html
    assert "（3 单）" in html
    for token in (
        "#101",
        "ORD202610050001",
        "珍珠奶茶",
        "×2",
        "大杯 · 五分糖 · 少冰",
        "珍珠 ×1、布丁 ×1",
        "纯净水",
        "#102",
        "芋泥波波奶茶",
        "芋圆 ×1",
        "#103",
        "黑糖珍珠鲜奶",
        "开始制作",
        "制作完成",
        "已取餐",
        "需要关注",
        "全部饮品可做量",
    ):
        assert token in html

    # 取消按钮仅出现在 PENDING 订单（1 个）
    assert len(re.findall(r"/maker/order/\d+/cancel", html)) == 1
    # 推进表单每个订单都有，且携带 CSRF token
    assert len(re.findall(r"/maker/order/\d+/next", html)) == 3
    assert 'name="csrf_token"' in html
    # 空规格不渲染 None
    assert "None" not in html


def test_maker_route_empty_queue(monkeypatch):
    monkeypatch.setattr(
        maker,
        "board_page",
        lambda role, limit=20: {
            "queue": [],
            "cards": {
                "cup_names": ["中杯", "大杯"],
                "attention": [],
                "others": [],
                "total_products": 0,
                "total_rows": 0,
            },
        },
    )

    app = create_app(Config)
    app.config.update(TESTING=True)
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess["staff"] = {
                "employee_id": 3,
                "employee_code": "E003",
                "employee_name": "王强",
                "role": "MAKER",
            }
        resp = client.get("/maker")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
    assert "当前没有待处理订单。" in html
