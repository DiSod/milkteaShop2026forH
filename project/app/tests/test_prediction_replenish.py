"""第 17 周：预测驱动补货 —— 页面、服务与直接查库的一致性断言。

数据全部来自库里的预测对象；测试不写库（补货写操作用 SQL 层的 04-test-replenish.sql 覆盖）。
"""

from decimal import Decimal

import pytest

from app import create_app
from config import Config
from dao import db, prediction_dao
from service import prediction
from service.errors import PermissionDenied

STAFF = {"MANAGER": ("E001", "e001"), "STOCKER": ("E005", "e005")}


def _db_ready() -> bool:
    try:
        return bool(db.probe().get("database"))
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(not _db_ready(), reason="需要可连通的 milktea_shop 实例")


@pytest.fixture()
def client():
    app = create_app(Config)
    app.config.update(TESTING=True)
    with app.test_client() as c:
        yield c


def login_staff(client, role):
    code, password = STAFF[role]
    return client.post("/staff/login", data={"employee_code": code, "password": password})


def test_manager_page_shows_prediction_section(client):
    login_staff(client, "MANAGER")
    resp = client.get("/manager")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "预测补货（按最新有效预测）" in html
    assert "最近补货反馈" in html
    assert 'action="/manager/replenish/from-prediction"' in html or "replenish/from-prediction" in html


def test_non_manager_cannot_replenish(client):
    login_staff(client, "STOCKER")
    resp = client.post("/manager/replenish/from-prediction", data={"run_id": "1"})
    assert resp.status_code == 403


def test_workspace_requires_manager():
    with pytest.raises(PermissionDenied):
        prediction.workspace("CASHIER")


def test_replenish_requires_manager():
    with pytest.raises(PermissionDenied):
        prediction.replenish("STOCKER", 1)


def test_workspace_matches_database():
    with db.open_session("usr_test_manager", read_only=True) as s:
        run = prediction_dao.latest_valid_run(s)
        run_id = int(run[0]) if run else None
        cands = list(prediction_dao.candidates(s, run_id)) if run_id else []
        total = sum((Decimal(str(c[6])) for c in cands), Decimal("0"))

    data = prediction.workspace("MANAGER")
    assert data["run_id"] == run_id
    assert len(data["candidates"]) == len(cands)
    assert data["suggest_total"] == total


def test_workspace_when_no_valid_run(monkeypatch):
    monkeypatch.setattr(prediction_dao, "latest_valid_run", lambda s: None)
    monkeypatch.setattr(prediction_dao, "latest_any_run", lambda s: None)
    monkeypatch.setattr(prediction_dao, "recent_feedback", lambda s, limit=5: [])
    data = prediction.workspace("MANAGER")
    assert data["run_id"] is None
    assert data["candidates"] == []
    assert data["suggest_total"] == 0

def test_manager_page_shows_preview_and_risk(client):
    login_staff(client, "MANAGER")
    resp = client.get("/manager")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "补货预演（只读，不写库）" in html
    assert "缺货风险看板" in html


def test_workspace_preview_and_risk_match_database():
    with db.open_session("usr_test_manager", read_only=True) as s:
        run = prediction_dao.latest_valid_run(s)
        run_id = int(run[0]) if run else None
        preview = list(prediction_dao.preview(s, run_id)) if run_id else []
        risk = list(prediction_dao.risk_board(s, run_id)) if run_id else []

    data = prediction.workspace("MANAGER")
    assert data["run_id"] == run_id
    assert len(data["preview"]) == len(preview)
    assert data["preview_blocked"] == sum(1 for row in preview if not row[10])
    assert len(data["risk"]) == len(risk)
    assert sum(data["risk_counts"].values()) == len(risk)
    assert data["risk_counts"]["RED"] == sum(1 for row in risk if str(row[9]) == "RED")
    assert data["risk_counts"]["YELLOW"] == sum(1 for row in risk if str(row[9]) == "YELLOW")

