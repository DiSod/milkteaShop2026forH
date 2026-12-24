"""店长 CRM 会员名录、优惠券模板管理与分群定向发券测试。

通过内存数据库替身替换 ``pyodbc.connect``，在不依赖在线 SQL Server 实例的前提下，
完整验证：
  1. 权限三层防线：店长可访问，收银员 / 制作员 / 库管员 / 会员 / 访客均被拦截；
  2. 会员消费画像查询与筛选（等级、活跃度、姓名/手机号/会员编号关键词）；
  3. 优惠券模板新建、输入校验、编码判重与启停切换（不物理删除）；
  4. 定向分群批量发券：同一事务提交、券码唯一且 ≤20 字符、状态 UNUSED / used_time=NULL、
     校验停用模板/非法有效期/空人群、以及防重复提交（一次性 issue_token）与 CSRF 校验；
  5. 会员端 ``/coupons`` 立即展示新发放的优惠券并可进入核销流程。
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
import re

import pyodbc
import pytest

from app import create_app
from config import Config
from dao import db
from service import crm
from service.errors import BusinessRuleViolation, PermissionDenied, ValidationError


class _InMemoryCRMStore:
    """模拟 vw_member_consumption_profile / tbl_coupon_template / tbl_coupon 的内存存储。"""

    def __init__(self):
        self.members = [
            (
                1,
                "M10001",
                "林晓雪",
                "13800000001",
                date(2026, 3, 1),
                268,
                6,
                Decimal("268.00"),
                Decimal("44.67"),
                datetime(2026, 3, 5, 10, 0),
                datetime(2026, 11, 2, 15, 30),
                "黄金会员",
                "低频尝鲜",
            ),
            (
                2,
                "M10002",
                "周雨桐",
                "13800000002",
                date(2026, 1, 12),
                486,
                16,
                Decimal("486.00"),
                Decimal("30.38"),
                datetime(2026, 1, 15, 11, 20),
                datetime(2026, 11, 5, 18, 10),
                "黑金会员",
                "高频活跃",
            ),
            (
                3,
                "M10003",
                "陈思远",
                "13800000003",
                date(2026, 5, 20),
                152,
                4,
                Decimal("152.00"),
                Decimal("38.00"),
                datetime(2026, 5, 22, 14, 0),
                datetime(2026, 10, 28, 12, 45),
                "白银会员",
                "低频尝鲜",
            ),
            (
                4,
                "M10004",
                "张子轩",
                "13800000004",
                date(2026, 10, 1),
                0,
                0,
                Decimal("0.00"),
                Decimal("0.00"),
                None,
                None,
                "普通会员",
                "沉睡新客",
            ),
        ]
        self.templates = [
            {
                "template_id": 1,
                "template_code": "TPL_CAMP_5",
                "template_name": "活动5元无门槛",
                "source": "CAMPAIGN",
                "discount_amount": Decimal("5.00"),
                "min_order_amount": Decimal("0.00"),
                "is_active": 1,
                "created_at": datetime(2026, 9, 1, 9, 0),
            },
            {
                "template_id": 2,
                "template_code": "TPL_PTS_10",
                "template_name": "积分兑换10元",
                "source": "POINTS_EXCHANGE",
                "discount_amount": Decimal("10.00"),
                "min_order_amount": Decimal("25.00"),
                "is_active": 0,
                "created_at": datetime(2026, 9, 2, 9, 0),
            },
        ]
        self.coupons = []
        self._pending_coupons = []
        self._next_tpl_id = 3
        self._next_coupon_id = 1
        self.last_identity = 0
        self.commits = 0
        self.rollbacks = 0
        self.executed_sql = []
        self.executemany_calls = 0
        self.fail_next_coupon_insert_errors = []

    def _template_tuple(self, t):
        return (
            t["template_id"],
            t["template_code"],
            t["template_name"],
            t["source"],
            t["discount_amount"],
            t["min_order_amount"],
            t["is_active"],
            t["created_at"],
        )

    def _like_match(self, value: str, pattern: str) -> bool:
        inner = pattern.strip("%").replace("\\_", "_").replace("\\%", "%").replace("\\[", "[").replace("\\\\", "\\")
        return inner.lower() in (value or "").lower()

    def handle(self, sql: str, params: tuple):
        norm = " ".join(sql.split())
        self.executed_sql.append((norm, params))

        if "FROM vw_member_consumption_profile" in norm:
            rows = list(self.members)
            idx = 0
            if "member_tier = ?" in norm:
                tier = params[idx]
                idx += 1
                rows = [r for r in rows if r[11] == tier]
            if "activity_level = ?" in norm:
                act = params[idx]
                idx += 1
                rows = [r for r in rows if r[12] == act]
            if "member_name LIKE ?" in norm:
                pat = params[idx]
                idx += 3
                rows = [
                    r
                    for r in rows
                    if self._like_match(r[2], pat)
                    or self._like_match(r[3], pat)
                    or self._like_match(r[1], pat)
                ]
            rows.sort(key=lambda r: (-r[7], -r[6], r[0]))
            return rows

        if "FROM tbl_coupon_template" in norm and "WHERE template_id = ?" in norm:
            tid = params[0]
            return [self._template_tuple(t) for t in self.templates if t["template_id"] == tid]

        if "FROM tbl_coupon_template" in norm and "WHERE template_code = ?" in norm:
            code = params[0]
            return [(t["template_id"], t["template_code"]) for t in self.templates if t["template_code"] == code]

        if "FROM tbl_coupon_template" in norm:
            ordered = sorted(self.templates, key=lambda t: (-int(bool(t["is_active"])), t["template_id"]))
            return [self._template_tuple(t) for t in ordered]

        if "INSERT INTO tbl_coupon_template" in norm:
            code, name, source, discount, min_order, is_active = params
            tid = self._next_tpl_id
            self._next_tpl_id += 1
            self.templates.append(
                {
                    "template_id": tid,
                    "template_code": code,
                    "template_name": name,
                    "source": source,
                    "discount_amount": discount,
                    "min_order_amount": min_order,
                    "is_active": int(bool(is_active)),
                    "created_at": datetime.now(),
                }
            )
            self.last_identity = tid
            if "OUTPUT INSERTED.template_id" in norm:
                return [(tid,)]
            return None

        if "SELECT CAST(SCOPE_IDENTITY() AS INT)" in norm:
            return [(self.last_identity,)]

        if norm.startswith("UPDATE tbl_coupon_template"):
            is_active, tid = params
            for t in self.templates:
                if t["template_id"] == tid:
                    t["is_active"] = int(bool(is_active))
            return None

        if norm.startswith("INSERT INTO tbl_coupon"):
            if self.fail_next_coupon_insert_errors:
                err = self.fail_next_coupon_insert_errors.pop(0)
                if err is not None:
                    raise err
            coupon_code, member_id, template_id, valid_from, valid_to = params
            assert len(coupon_code) <= 20
            assert valid_to > valid_from
            all_existing = self.coupons + self._pending_coupons
            assert all(c["coupon_code"] != coupon_code for c in all_existing)
            cid = self._next_coupon_id
            self._next_coupon_id += 1
            self._pending_coupons.append(
                {
                    "coupon_id": cid,
                    "coupon_code": coupon_code,
                    "member_id": member_id,
                    "template_id": template_id,
                    "valid_from": valid_from,
                    "valid_to": valid_to,
                    "status": "UNUSED",
                    "used_time": None,
                }
            )
            return None

        if "SELECT DISTINCT member_id FROM tbl_coupon" in norm and "WHERE template_id = ?" in norm:
            tid = params[0]
            target_ids = set(params[1:])
            now = datetime.now()
            matched = sorted(
                {
                    c["member_id"]
                    for c in self.coupons
                    if c["template_id"] == tid
                    and c["status"] == "UNUSED"
                    and c["valid_to"] > now
                    and c["member_id"] in target_ids
                }
            )
            return [(mid,) for mid in matched]

        if "FROM tbl_coupon c JOIN tbl_coupon_template t" in norm and "WHERE c.member_id = ?" in norm:
            mid = params[0]
            now = datetime.now()
            tpl_by_id = {t["template_id"]: t for t in self.templates}
            out = []
            for c in self.coupons:
                if c["member_id"] != mid:
                    continue
                t = tpl_by_id[c["template_id"]]
                if c["status"] == "USED":
                    state = "USED"
                elif c["valid_from"] <= now <= c["valid_to"]:
                    state = "AVAILABLE"
                else:
                    state = "EXPIRED"
                out.append(
                    (
                        c["coupon_id"],
                        c["coupon_code"],
                        t["template_name"],
                        t["discount_amount"],
                        t["min_order_amount"],
                        c["valid_from"],
                        c["valid_to"],
                        c["status"],
                        c["used_time"],
                        state,
                    )
                )
            return out

        raise AssertionError("Unexpected SQL in CRM test harness: %s" % norm)


class _FakeCursor:
    def __init__(self, store: _InMemoryCRMStore):
        self._store = store
        self.description = None
        self.rowcount = 0
        self._rows = []

    def execute(self, sql, params=()):
        text = " ".join(sql.split())
        if text.startswith("EXECUTE AS USER") or text == "REVERT":
            self.description = None
            self._rows = []
            self.rowcount = -1
            return
        rows = self._store.handle(text, params)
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
        self._store.executemany_calls += 1
        params_list = list(seq_of_params)
        for params in params_list:
            self._store.handle(text, params)
        self.description = None
        self._rows = []
        self.rowcount = len(params_list)

    def nextset(self):
        return False

    def fetchall(self):
        return list(self._rows)

    def close(self):
        pass


class _FakeConnection:
    def __init__(self, store: _InMemoryCRMStore):
        self._store = store

    def cursor(self):
        return _FakeCursor(self._store)

    def commit(self):
        self._store.coupons.extend(self._store._pending_coupons)
        self._store._pending_coupons.clear()
        self._store.commits += 1

    def rollback(self):
        self._store._pending_coupons.clear()
        self._store.rollbacks += 1

    def close(self):
        pass


@pytest.fixture()
def store(monkeypatch):
    s = _InMemoryCRMStore()
    monkeypatch.setattr(db.pyodbc, "connect", lambda *_a, **_kw: _FakeConnection(s))
    return s


@pytest.fixture()
def app(store):
    application = create_app(Config)
    application.config.update(TESTING=True)
    return application


@pytest.fixture()
def client(app):
    with app.test_client() as c:
        yield c


def _login_staff(client, role: str):
    with client.session_transaction() as sess:
        sess.clear()
        sess["staff"] = {
            "employee_id": 1,
            "employee_code": "E001",
            "employee_name": "王店长",
            "role": role,
        }


def _login_member(client, member_id: int = 1):
    with client.session_transaction() as sess:
        sess.clear()
        sess["member"] = {
            "member_id": member_id,
            "member_name": "林晓雪",
            "member_phone": "13800000001",
        }


def _extract_hidden(html: str, name: str) -> str:
    m = re.search(r'name="%s"\s+value="([^"]+)"' % re.escape(name), html)
    assert m, "Missing hidden field %s" % name
    return m.group(1)


# ------------------------------------------------------------ 1. 权限与导航


def test_manager_can_open_crm_and_see_nav_link(client):
    _login_staff(client, "MANAGER")
    resp = client.get("/manager/crm")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "会员 CRM 与优惠券营销" in body
    assert 'href="/manager/crm"' in body
    assert "林晓雪" in body
    assert "周雨桐" in body
    assert "TPL_CAMP_5" in body


@pytest.mark.parametrize("role", ["CASHIER", "MAKER", "STOCKER"])
def test_non_manager_staff_cannot_access_crm_routes(client, role):
    _login_staff(client, role)
    for method, path in [
        ("GET", "/manager/crm"),
        ("POST", "/manager/crm/templates"),
        ("POST", "/manager/crm/templates/1/toggle"),
        ("POST", "/manager/crm/issue"),
    ]:
        resp = client.open(path, method=method)
        assert resp.status_code == 403
        assert "当前岗位无权进入该页面" in resp.get_data(as_text=True)


def test_anonymous_and_member_cannot_access_crm(client):
    anon = client.get("/manager/crm")
    assert anon.status_code == 302
    assert "/staff/login" in anon.headers["Location"]

    _login_member(client, 1)
    mem = client.get("/manager/crm")
    assert mem.status_code == 302
    assert "/staff/login" in mem.headers["Location"]


def test_service_layer_rejects_non_manager_role(store):
    for fn, args in [
        (crm.workspace, ("CASHIER",)),
        (crm.create_template, ("STOCKER", "TPL_X", "测试", "CAMPAIGN", "3", "0")),
        (crm.toggle_template, ("MAKER", 1)),
        (crm.issue_coupons, ("MEMBER", 1, "2026-12-23", "2027-01-22")),
    ]:
        with pytest.raises(PermissionDenied):
            fn(*args)


# ------------------------------------------------------------ 2. 会员画像筛选


def test_member_directory_filters_by_tier_activity_and_search(client):
    _login_staff(client, "MANAGER")

    by_tier = client.get("/manager/crm?member_tier=黑金会员")
    body = by_tier.get_data(as_text=True)
    assert "已匹配 1 位会员" in body
    assert "周雨桐" in body
    assert "林晓雪" not in body

    by_activity = client.get("/manager/crm?activity_level=低频尝鲜")
    body = by_activity.get_data(as_text=True)
    assert "已匹配 2 位会员" in body
    assert "林晓雪" in body
    assert "陈思远" in body
    assert "周雨桐" not in body

    by_search = client.get("/manager/crm?q=13800000004")
    body = by_search.get_data(as_text=True)
    assert "已匹配 1 位会员" in body
    assert "张子轩" in body
    assert "沉睡新客" in body
    assert "138****0004" in body
    # 列表中不以明文输出 11 位手机号（搜索框 value 中会回显查询词，表格单元格应脱敏）
    assert ">13800000004<" not in body


def test_member_phone_is_masked_in_directory_table(client):
    _login_staff(client, "MANAGER")
    resp = client.get("/manager/crm")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "138****0001" in body
    assert "138****0002" in body
    assert "13800000001" not in body
    assert "13800000002" not in body
    assert "pageshow" in body
    assert "innerHTML" not in body


# ------------------------------------------------------------ 3. 优惠券模板管理


def test_create_and_toggle_coupon_template(client, store):
    _login_staff(client, "MANAGER")
    resp = client.post(
        "/manager/crm/templates",
        data={
            "template_code": "TPL_WEEKEND_3",
            "template_name": "周末满减3元",
            "source": "CAMPAIGN",
            "discount_amount": "3.00",
            "min_order_amount": "15.00",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "优惠券模板已创建" in body
    assert "TPL_WEEKEND_3" in body
    assert "周末满减3元" in body
    assert store.commits == 1

    # 停用该模板（非物理删除）
    new_id = store.templates[-1]["template_id"]
    toggled = client.post(f"/manager/crm/templates/{new_id}/toggle", follow_redirects=True)
    assert toggled.status_code == 200
    assert "已停用" in toggled.get_data(as_text=True)
    assert store.templates[-1]["is_active"] == 0

    # 再次启用
    re_enabled = client.post(f"/manager/crm/templates/{new_id}/toggle", follow_redirects=True)
    assert re_enabled.status_code == 200
    assert "已启用" in re_enabled.get_data(as_text=True)
    assert store.templates[-1]["is_active"] == 1


@pytest.mark.parametrize(
    "payload,expected_msg",
    [
        (
            {
                "template_code": "A" * 21,
                "template_name": "超长编码",
                "source": "CAMPAIGN",
                "discount_amount": "5",
                "min_order_amount": "0",
            },
            "模板编码不能超过 20 个字符",
        ),
        (
            {
                "template_code": "TPL_LONG_NAME",
                "template_name": "一" * 21,
                "source": "CAMPAIGN",
                "discount_amount": "5",
                "min_order_amount": "0",
            },
            "模板名称不能超过 20 个字符",
        ),
        (
            {
                "template_code": "TPL_BAD_SRC",
                "template_name": "非法来源",
                "source": "MANUAL",
                "discount_amount": "5",
                "min_order_amount": "0",
            },
            "发放类型只能是",
        ),
        (
            {
                "template_code": "TPL_ZERO_DISC",
                "template_name": "零元券",
                "source": "CAMPAIGN",
                "discount_amount": "0",
                "min_order_amount": "0",
            },
            "立减金额必须大于 0",
        ),
        (
            {
                "template_code": "TPL_NEG_MIN",
                "template_name": "负门槛",
                "source": "CAMPAIGN",
                "discount_amount": "5",
                "min_order_amount": "-1",
            },
            "最低订单金额不能小于 0",
        ),
        (
            {
                "template_code": "TPL_CAMP_5",
                "template_name": "重复编码",
                "source": "CAMPAIGN",
                "discount_amount": "5",
                "min_order_amount": "0",
            },
            "已存在",
        ),
    ],
)
def test_create_template_validation_errors(client, store, payload, expected_msg):
    _login_staff(client, "MANAGER")
    before_count = len(store.templates)
    resp = client.post("/manager/crm/templates", data=payload, follow_redirects=True)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "alert-danger" in body
    assert expected_msg in body
    assert len(store.templates) == before_count


# ------------------------------------------------------------ 4. 批量发券与防重


def test_batch_issue_coupons_atomic_and_visible_in_member_wallet(client, store):
    _login_staff(client, "MANAGER")
    page = client.get("/manager/crm?activity_level=低频尝鲜")
    assert page.status_code == 200
    issue_token = _extract_hidden(page.get_data(as_text=True), "issue_token")

    today = date.today()
    valid_from = today.isoformat()
    valid_to = (today + timedelta(days=30)).isoformat()

    resp = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": issue_token,
            "template_id": "1",
            "valid_from": valid_from,
            "valid_to": valid_to,
            "activity_level": "低频尝鲜",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "已成功向 2 位会员发放「活动5元无门槛」优惠券" in body
    assert store.commits == 1
    assert store.executemany_calls == 1
    assert len(store.coupons) == 2

    codes = {c["coupon_code"] for c in store.coupons}
    assert len(codes) == 2
    for c in store.coupons:
        assert len(c["coupon_code"]) <= 20
        assert c["status"] == "UNUSED"
        assert c["used_time"] is None
        assert c["valid_to"] > c["valid_from"]
    assert {c["member_id"] for c in store.coupons} == {1, 3}

    # 同一 issue_token 重复提交必须被拒绝，不会二次发券
    dup = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": issue_token,
            "template_id": "1",
            "valid_from": valid_from,
            "valid_to": valid_to,
            "activity_level": "低频尝鲜",
        },
        follow_redirects=True,
    )
    assert dup.status_code == 200
    assert "请勿重复提交发券请求" in dup.get_data(as_text=True)
    assert len(store.coupons) == 2

    # 目标会员登录打开 /coupons 应立即看到新发放的可用优惠券
    _login_member(client, 1)
    wallet_resp = client.get("/coupons")
    assert wallet_resp.status_code == 200
    wallet_body = wallet_resp.get_data(as_text=True)
    member_1_code = next(c["coupon_code"] for c in store.coupons if c["member_id"] == 1)
    assert member_1_code in wallet_body
    assert "活动5元无门槛" in wallet_body


def test_batch_issue_rejects_inactive_template_bad_dates_and_empty_cohort(client, store):
    _login_staff(client, "MANAGER")
    today = date.today()

    def _mint(query=""):
        page = client.get("/manager/crm" + query)
        assert page.status_code == 200
        return _extract_hidden(page.get_data(as_text=True), "issue_token")

    # 1) 停用模板（template_id=2）
    r1 = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": _mint(),
            "template_id": "2",
            "valid_from": today.isoformat(),
            "valid_to": (today + timedelta(days=7)).isoformat(),
        },
        follow_redirects=True,
    )
    assert "已停用" in r1.get_data(as_text=True)
    assert len(store.coupons) == 0

    # 2) 失效日期不晚于生效日期
    r2 = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": _mint(),
            "template_id": "1",
            "valid_from": today.isoformat(),
            "valid_to": today.isoformat(),
        },
        follow_redirects=True,
    )
    assert "失效日期必须晚于生效日期" in r2.get_data(as_text=True)
    assert len(store.coupons) == 0

    # 3) 目标分群无匹配会员
    r3 = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": _mint("?q=不存在的会员关键词XYZ"),
            "template_id": "1",
            "valid_from": today.isoformat(),
            "valid_to": (today + timedelta(days=7)).isoformat(),
            "q": "不存在的会员关键词XYZ",
        },
        follow_redirects=True,
    )
    assert "没有匹配的会员" in r3.get_data(as_text=True)
    assert len(store.coupons) == 0

    # 4) 缺少 issue_token 即使在 TESTING=True 且 CSRF_TEST_ENFORCE=False 时也必须被拒绝
    r4 = client.post(
        "/manager/crm/issue",
        data={
            "template_id": "1",
            "valid_from": today.isoformat(),
            "valid_to": (today + timedelta(days=7)).isoformat(),
        },
        follow_redirects=True,
    )
    assert "发券请求已过期或重复提交" in r4.get_data(as_text=True)
    assert len(store.coupons) == 0


def test_parse_validity_rejects_past_dates_and_timezone_aware_strings(store):
    past_start = (date.today() - timedelta(days=10)).isoformat()
    past_end = (date.today() - timedelta(days=1)).isoformat()
    with pytest.raises(ValidationError, match="晚于当前时间"):
        crm.issue_coupons("MANAGER", 1, past_start, past_end)

    past_dt_start = (datetime.now() - timedelta(hours=3)).isoformat(timespec="seconds")
    past_dt_end = (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds")
    with pytest.raises(ValidationError, match="晚于当前时间"):
        crm.issue_coupons("MANAGER", 1, past_dt_start, past_dt_end)

    future_base = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT10:00:00")
    future_end = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT10:00:00")
    # 混用带时区与不带时区 ISO 字符串不得抛 TypeError (500)，必须抛 ValidationError
    with pytest.raises(ValidationError, match="时区"):
        crm.issue_coupons("MANAGER", 1, future_base + "+08:00", future_end)
    with pytest.raises(ValidationError, match="时区"):
        crm.issue_coupons("MANAGER", 1, future_base, future_end + "Z")


def test_batch_issue_rejects_cohort_drift_between_preview_and_submit(client, store):
    _login_staff(client, "MANAGER")
    page = client.get("/manager/crm?activity_level=低频尝鲜")
    issue_token = _extract_hidden(page.get_data(as_text=True), "issue_token")

    # 预览后、提交前，新增 1 位同分群会员
    store.members.append(
        (
            5,
            "M10005",
            "新会员甲",
            "13800000005",
            date(2026, 12, 20),
            10,
            1,
            Decimal("20.00"),
            Decimal("20.00"),
            datetime(2026, 12, 20, 10, 0),
            datetime(2026, 12, 20, 10, 0),
            "普通会员",
            "低频尝鲜",
        )
    )

    today = date.today()
    resp = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": issue_token,
            "template_id": "1",
            "valid_from": today.isoformat(),
            "valid_to": (today + timedelta(days=7)).isoformat(),
            "activity_level": "低频尝鲜",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "目标会员分群已发生变化" in body
    assert "预览 2 人，当前 3 人" in body
    assert len(store.coupons) == 0


def test_batch_issue_enforces_max_batch_size(store, monkeypatch):
    monkeypatch.setattr(crm, "MAX_BATCH_ISSUE_SIZE", 2)
    today = date.today()
    with pytest.raises(BusinessRuleViolation, match="最多支持 2 位会员"):
        crm.issue_coupons(
            "MANAGER",
            1,
            today.isoformat(),
            (today + timedelta(days=7)).isoformat(),
        )
    assert len(store.coupons) == 0


def test_batch_issue_prevents_duplicate_template_after_page_refresh(client, store):
    _login_staff(client, "MANAGER")
    today = date.today()
    valid_from = today.isoformat()
    valid_to = (today + timedelta(days=15)).isoformat()

    # 第一次发放给「低频尝鲜」（member_id 1, 3）
    p1 = client.get("/manager/crm?activity_level=低频尝鲜")
    t1 = _extract_hidden(p1.get_data(as_text=True), "issue_token")
    r1 = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": t1,
            "template_id": "1",
            "valid_from": valid_from,
            "valid_to": valid_to,
            "activity_level": "低频尝鲜",
        },
        follow_redirects=True,
    )
    assert "已成功向 2 位会员发放" in r1.get_data(as_text=True)
    assert len(store.coupons) == 2

    # 刷新页面获取新 issue_token 再次对同一分群发同一模板 -> 全部已持有，应拒绝
    p2 = client.get("/manager/crm?activity_level=低频尝鲜")
    t2 = _extract_hidden(p2.get_data(as_text=True), "issue_token")
    r2 = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": t2,
            "template_id": "1",
            "valid_from": valid_from,
            "valid_to": valid_to,
            "activity_level": "低频尝鲜",
        },
        follow_redirects=True,
    )
    assert "均已持有该模板的有效未使用优惠券" in r2.get_data(as_text=True)
    assert len(store.coupons) == 2

    # 扩大分群到全部会员（4 位，其中 2 位已持有、2 位未持有）-> 仅向未持有的 2 位发放并跳过已持有的 2 位
    p3 = client.get("/manager/crm")
    t3 = _extract_hidden(p3.get_data(as_text=True), "issue_token")
    r3 = client.post(
        "/manager/crm/issue",
        data={
            "issue_token": t3,
            "template_id": "1",
            "valid_from": valid_from,
            "valid_to": valid_to,
        },
        follow_redirects=True,
    )
    body3 = r3.get_data(as_text=True)
    assert "已成功向 2 位会员发放" in body3
    assert "已自动跳过 2 位已持有该模板有效券的会员" in body3
    assert len(store.coupons) == 4
    assert {c["member_id"] for c in store.coupons} == {1, 2, 3, 4}


def test_batch_issue_retries_on_coupon_code_collision_and_rolls_back_on_mid_batch_error(store):
    today = date.today()
    valid_from = today.isoformat()
    valid_to = (today + timedelta(days=10)).isoformat()

    # 模拟第一批第 2 条插入遇到 uq_coupon_code 唯一键碰撞（SQL Server 2627），应整批回滚并自动重试成功
    store.fail_next_coupon_insert_errors = [
        None,
        pyodbc.IntegrityError(
            "23000",
            "[23000] [Microsoft][SQL Server]Violation of UNIQUE KEY constraint 'uq_coupon_code'. (2627)",
        ),
    ]
    res = crm.issue_coupons(
        "MANAGER",
        1,
        valid_from,
        valid_to,
        activity_level="低频尝鲜",
    )
    assert res["issued_count"] == 2
    assert store.rollbacks >= 1
    assert store.commits == 1
    assert len(store.coupons) == 2

    # 模拟非唯一键冲突（如 CHECK 约束 547）中途失败：不得重试，必须整体回滚且不提交任何部分记录
    before_count = len(store.coupons)
    store.fail_next_coupon_insert_errors = [
        None,
        pyodbc.IntegrityError(
            "23000",
            "[23000] [Microsoft][SQL Server]The INSERT statement conflicted with the CHECK constraint. (547)",
        ),
    ]
    with pytest.raises(db.DaoError) as exc_info:
        crm.issue_coupons("MANAGER", 1, valid_from, valid_to)
    assert exc_info.value.category == "CONSTRAINT_CONFLICT"
    assert len(store.coupons) == before_count
    assert len(store._pending_coupons) == 0


def test_crm_post_requires_csrf_when_enforced(app, store):
    app.config["CSRF_TEST_ENFORCE"] = True
    today = date.today()
    with app.test_client() as c:
        _login_staff(c, "MANAGER")

        r_tpl = c.post(
            "/manager/crm/templates",
            data={
                "template_code": "TPL_NO_CSRF",
                "template_name": "无令牌",
                "source": "CAMPAIGN",
                "discount_amount": "5",
                "min_order_amount": "0",
            },
        )
        assert r_tpl.status_code == 403
        assert len(store.templates) == 2

        r_toggle = c.post("/manager/crm/templates/1/toggle")
        assert r_toggle.status_code == 403
        assert store.templates[0]["is_active"] == 1

        r_issue = c.post(
            "/manager/crm/issue",
            data={
                "template_id": "1",
                "valid_from": today.isoformat(),
                "valid_to": (today + timedelta(days=7)).isoformat(),
            },
        )
        assert r_issue.status_code == 403
        assert len(store.coupons) == 0
