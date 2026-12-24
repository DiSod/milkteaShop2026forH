"""店长 CRM 会员名录与分群定向发券服务。

权限边界：
  · 所有公开方法均要求 ``MANAGER`` 角色（与 ``role_manager`` 在数据库层对
    ``vw_member_consumption_profile``、``tbl_coupon_template``、``tbl_coupon``
    的授权严格三层一致）。
  · 优惠券模板禁止物理删除（``tbl_coupon`` 外键引用 ``template_id``），
    统一使用 ``is_active`` 启停。
  · 批量发券在同一数据库会话与事务内完成：校验启用模板 → 查询当前筛选命中会员 →
    生成唯一券码（≤20 字符）→ 批量写入 ``status='UNUSED', used_time=NULL`` → 提交。
"""

from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
import hashlib
import secrets

from config import db_user_for
from dao import coupon_dao, db, member_dao
from dao import errors as dao_errors
from service.errors import (
    BusinessRuleViolation,
    NotFound,
    PermissionDenied,
    ValidationError,
)

# 与 project/sql/07-view/view.sql vw_member_consumption_profile 完全一致
MEMBER_TIERS = ("黑金会员", "黄金会员", "白银会员", "普通会员")
ACTIVITY_LEVELS = ("高频活跃", "中频稳定", "低频尝鲜", "沉睡新客")

TEMPLATE_SOURCES = ("CAMPAIGN", "POINTS_EXCHANGE")
SOURCE_LABEL = {
    "CAMPAIGN": "活动发券",
    "POINTS_EXCHANGE": "积分兑换",
}

MAX_TEMPLATE_CODE = 20
MAX_TEMPLATE_NAME = 20
MAX_COUPON_CODE = 20
MAX_AMOUNT = Decimal("99999999.99")
MAX_BATCH_ISSUE_SIZE = 500
MAX_CODE_COLLISION_RETRIES = 3


def _require_manager(role: str) -> None:
    if role != "MANAGER":
        raise PermissionDenied("会员 CRM 与优惠券营销仅限店长操作")


def _normalize_filter(value, allowed: tuple) -> str:
    text = (value or "").strip()
    if not text or text == "all":
        return ""
    if text not in allowed:
        return ""
    return text


def _clean_search(value) -> str:
    return (value or "").strip()[:50]


def _clean_template_code(value) -> str:
    code = (value or "").strip()
    if not code:
        raise ValidationError("模板编码不能为空")
    if len(code) > MAX_TEMPLATE_CODE:
        raise ValidationError("模板编码不能超过 %d 个字符" % MAX_TEMPLATE_CODE)
    if not code.isascii() or any(ch.isspace() for ch in code):
        raise ValidationError("模板编码仅支持无空格的英文、数字或下划线")
    return code


def _clean_template_name(value) -> str:
    name = (value or "").strip()
    if not name:
        raise ValidationError("模板名称不能为空")
    if len(name) > MAX_TEMPLATE_NAME:
        raise ValidationError("模板名称不能超过 %d 个字符" % MAX_TEMPLATE_NAME)
    return name


def _clean_source(value) -> str:
    src = (value or "").strip()
    if src not in TEMPLATE_SOURCES:
        raise ValidationError("发放类型只能是 %s" % " / ".join(TEMPLATE_SOURCES))
    return src


def _clean_amount(value, field: str, *, allow_zero: bool, default_if_empty: bool = False) -> Decimal:
    raw = "" if value is None else str(value).strip()
    if not raw:
        if default_if_empty:
            return Decimal("0.00")
        raise ValidationError("%s不能为空" % field)
    try:
        amount = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise ValidationError("%s必须是数字" % field)
    if not amount.is_finite():
        raise ValidationError("%s必须是有效数字" % field)
    if allow_zero:
        if amount < 0:
            raise ValidationError("%s不能小于 0" % field)
    else:
        if amount <= 0:
            raise ValidationError("%s必须大于 0" % field)
    if amount > MAX_AMOUNT:
        raise ValidationError("%s超出可用范围" % field)
    if amount.as_tuple().exponent < -2:
        raise ValidationError("%s最多保留两位小数" % field)
    return amount.quantize(Decimal("0.01"))


def _parse_validity(valid_from_raw, valid_to_raw) -> tuple:
    """解析并校验有效期，返回 ``(valid_from_dt, valid_to_dt)``。

    支持 ``YYYY-MM-DD`` 日期输入与本地 ISO 日期时间输入：
    - 拒绝带时区偏移（aware）的时间字符串，避免与本地时间混比触发 TypeError；
    - 严格要求 ``valid_to > valid_from``；
    - 严格要求 ``valid_to > datetime.now()``，防止误发已过期的优惠券。
    """
    from_text = (valid_from_raw or "").strip()
    to_text = (valid_to_raw or "").strip()
    if not from_text or not to_text:
        raise ValidationError("请完整填写优惠券生效日期与失效日期")

    now = datetime.now()
    date_only = len(from_text) == 10 and len(to_text) == 10
    if date_only:
        try:
            start_d = date.fromisoformat(from_text)
            end_d = date.fromisoformat(to_text)
        except ValueError:
            raise ValidationError("日期格式无效，请使用 YYYY-MM-DD")
        if end_d <= start_d:
            raise ValidationError("失效日期必须晚于生效日期")
        start_dt = datetime.combine(start_d, time(0, 0, 0))
        end_dt = datetime.combine(end_d, time(23, 59, 59))
        if end_dt <= now:
            raise ValidationError("失效日期必须晚于当前时间，不能发放已过期的优惠券")
        return start_dt, end_dt

    try:
        start_dt = datetime.fromisoformat(from_text)
        end_dt = datetime.fromisoformat(to_text)
    except ValueError:
        raise ValidationError("有效期格式无效，请检查生效与失效时间")
    if start_dt.tzinfo is not None or end_dt.tzinfo is not None:
        raise ValidationError("有效期不支持带时区的时间格式，请使用本地日期时间")
    if end_dt <= start_dt:
        raise ValidationError("失效时间必须晚于生效时间")
    if end_dt <= now:
        raise ValidationError("失效时间必须晚于当前时间，不能发放已过期的优惠券")
    return start_dt, end_dt


def _mask_phone(phone) -> str:
    """对 11 位手机号做中间 4 位脱敏（如 138****0001），非标准长度保留原值。"""
    text = (phone or "").strip()
    if len(text) == 11 and text.isdigit():
        return text[:3] + "****" + text[-4:]
    return text


def cohort_digest(member_ids) -> str:
    """计算目标会员 ID 集合的确定性摘要，用于检测预览与提交间的分群变动。"""
    normalized = ",".join(str(int(mid)) for mid in sorted(member_ids))
    return hashlib.sha256(normalized.encode("ascii")).hexdigest()


def _is_coupon_code_conflict(exc: dao_errors.DaoError) -> bool:
    """判断数据库约束冲突是否来自唯一券码碰撞（SQL Server 2627/2601 或 uq_coupon_code）。"""
    if exc.category != dao_errors.CONSTRAINT_CONFLICT:
        return False
    if exc.native in (2627, 2601):
        return True
    msg = (exc.message or "").lower()
    return "uq_coupon_code" in msg or "coupon_code" in msg


def _generate_coupon_code(used_codes: set, now: datetime) -> str:
    """生成长度 ≤20 字符的唯一 ASCII 券码（格式：CP + YYMMDD + 10位大写十六进制 = 18 字符）。"""
    prefix = "CP" + now.strftime("%y%m%d")
    while True:
        code = prefix + secrets.token_hex(5).upper()
        if len(code) <= MAX_COUPON_CODE and code not in used_codes:
            used_codes.add(code)
            return code


def _member_item(row) -> dict:
    return {
        "member_id": row[0],
        "member_code": row[1],
        "member_name": row[2],
        "member_phone": row[3],
        "member_phone_masked": _mask_phone(row[3]),
        "register_date": row[4],
        "points_balance": int(row[5] or 0),
        "total_orders": int(row[6] or 0),
        "total_spent": row[7] if row[7] is not None else Decimal("0.00"),
        "avg_order_spent": row[8] if row[8] is not None else Decimal("0.00"),
        "first_order_time": row[9],
        "last_order_time": row[10],
        "member_tier": row[11],
        "activity_level": row[12],
    }


def _template_item(row) -> dict:
    source = row[3]
    return {
        "template_id": row[0],
        "template_code": row[1],
        "template_name": row[2],
        "source": source,
        "source_label": SOURCE_LABEL.get(source, source),
        "discount_amount": row[4],
        "min_order_amount": row[5],
        "is_active": bool(row[6]),
        "created_at": row[7],
    }


def workspace(
    role: str,
    member_tier: str = "",
    activity_level: str = "",
    search: str = "",
) -> dict:
    """店长 CRM 工作区：会员消费画像名录 + 优惠券模板列表 + 当前筛选状态。"""
    _require_manager(role)
    tier = _normalize_filter(member_tier, MEMBER_TIERS)
    activity = _normalize_filter(activity_level, ACTIVITY_LEVELS)
    query = _clean_search(search)

    with db.open_session(db_user_for(role), read_only=True) as s:
        member_rows = member_dao.list_consumption_profiles(
            s,
            member_tier=tier or None,
            activity_level=activity or None,
            search=query or None,
        )
        template_rows = coupon_dao.list_templates(s)

    members = [_member_item(r) for r in member_rows]
    templates = [_template_item(r) for r in template_rows]
    active_templates = [t for t in templates if t["is_active"]]

    return {
        "members": members,
        "templates": templates,
        "active_templates": active_templates,
        "filters": {
            "member_tier": tier,
            "activity_level": activity,
            "q": query,
        },
        "tiers": MEMBER_TIERS,
        "activity_levels": ACTIVITY_LEVELS,
        "sources": SOURCE_LABEL,
    }


def create_template(
    role: str,
    template_code,
    template_name,
    source,
    discount_amount,
    min_order_amount,
) -> int:
    """新建优惠券模板（启用状态），写入前完成全字段校验与编码判重。"""
    _require_manager(role)
    code = _clean_template_code(template_code)
    name = _clean_template_name(template_name)
    src = _clean_source(source)
    discount = _clean_amount(discount_amount, "立减金额", allow_zero=False)
    min_order = _clean_amount(
        min_order_amount,
        "最低订单金额",
        allow_zero=True,
        default_if_empty=True,
    )

    with db.open_session(db_user_for(role)) as s:
        if coupon_dao.find_template_by_code(s, code) is not None:
            raise BusinessRuleViolation("模板编码「%s」已存在，请更换编码" % code)
        try:
            template_id = coupon_dao.insert_template(
                s,
                template_code=code,
                template_name=name,
                source=src,
                discount_amount=discount,
                min_order_amount=min_order,
                is_active=1,
            )
            s.commit()
        except dao_errors.DaoError as exc:
            if exc.category == dao_errors.CONSTRAINT_CONFLICT:
                raise BusinessRuleViolation("模板编码「%s」已存在，请更换编码" % code)
            raise
    return template_id


def toggle_template(role: str, template_id) -> dict:
    """启停现有优惠券模板（禁止物理删除，通过 is_active 切换）。"""
    _require_manager(role)
    try:
        tid = int(template_id)
    except (TypeError, ValueError):
        raise ValidationError("模板编号无效")

    with db.open_session(db_user_for(role)) as s:
        row = coupon_dao.get_template(s, tid)
        if row is None:
            raise NotFound("优惠券模板不存在")
        new_active = 0 if row[6] else 1
        coupon_dao.set_template_active(s, tid, new_active)
        s.commit()

    return {
        "template_id": tid,
        "template_code": row[1],
        "template_name": row[2],
        "is_active": bool(new_active),
    }


def issue_coupons(
    role: str,
    template_id,
    valid_from,
    valid_to,
    member_tier: str = "",
    activity_level: str = "",
    search: str = "",
    expected_member_count: int = None,
    expected_cohort_digest: str = None,
) -> dict:
    """向当前筛选命中的会员分群批量发券（同一事务内为每位合格会员发一张）。

    保护机制：
    - 分群快照一致性：传入 ``expected_cohort_digest`` 时，若预览与提交间会员名单变动则拒绝发券；
    - 单批上限：超过 ``MAX_BATCH_ISSUE_SIZE`` 拒绝提交，要求缩小筛选范围；
    - 同模板防重：自动跳过已持有该模板有效未使用券的会员，若全部已持有则拒绝；
    - 唯一券码碰撞：遇到 ``uq_coupon_code`` 冲突时回滚并在有限次数内重新生成券码重试。
    """
    _require_manager(role)
    try:
        tid = int(template_id)
    except (TypeError, ValueError):
        raise ValidationError("请选择有效的优惠券模板")

    start_dt, end_dt = _parse_validity(valid_from, valid_to)
    tier = _normalize_filter(member_tier, MEMBER_TIERS)
    activity = _normalize_filter(activity_level, ACTIVITY_LEVELS)
    query = _clean_search(search)

    used_codes = set()
    for attempt in range(MAX_CODE_COLLISION_RETRIES):
        with db.open_session(db_user_for(role)) as s:
            tpl = coupon_dao.get_template(s, tid)
            if tpl is None:
                raise NotFound("优惠券模板不存在")
            if not tpl[6]:
                raise BusinessRuleViolation("所选优惠券模板已停用，无法发放")

            members = member_dao.list_consumption_profiles(
                s,
                member_tier=tier or None,
                activity_level=activity or None,
                search=query or None,
            )
            member_ids = [m[0] for m in members]
            if expected_cohort_digest is not None:
                actual_digest = cohort_digest(member_ids)
                if actual_digest != expected_cohort_digest or (
                    expected_member_count is not None and len(member_ids) != expected_member_count
                ):
                    preview_cnt = expected_member_count if expected_member_count is not None else 0
                    raise BusinessRuleViolation(
                        "目标会员分群已发生变化（预览 %d 人，当前 %d 人），请刷新页面确认最新名单后再发放"
                        % (preview_cnt, len(member_ids))
                    )

            if not members:
                raise BusinessRuleViolation("当前筛选条件下没有匹配的会员，无法发券")

            if len(members) > MAX_BATCH_ISSUE_SIZE:
                raise BusinessRuleViolation(
                    "单次批量发券最多支持 %d 位会员，当前匹配 %d 位，请缩小筛选范围后分批发放"
                    % (MAX_BATCH_ISSUE_SIZE, len(members))
                )

            existing_ids = coupon_dao.list_member_ids_with_active_template(s, tid, member_ids)
            eligible_members = [m for m in members if m[0] not in existing_ids]
            skipped_count = len(members) - len(eligible_members)
            if not eligible_members:
                raise BusinessRuleViolation(
                    "当前筛选的 %d 位会员均已持有该模板的有效未使用优惠券，无需重复发放"
                    % len(members)
                )

            now = datetime.now()
            batch_rows = []
            for m in eligible_members:
                code = _generate_coupon_code(used_codes, now)
                batch_rows.append((code, m[0], tid, start_dt, end_dt))

            try:
                issued_count = coupon_dao.insert_coupons_batch(s, batch_rows)
                s.commit()
            except dao_errors.DaoError as exc:
                s.rollback()
                if _is_coupon_code_conflict(exc):
                    if attempt + 1 < MAX_CODE_COLLISION_RETRIES:
                        continue
                    raise BusinessRuleViolation("优惠券码生成冲突，请稍后重试")
                raise

            return {
                "issued_count": issued_count,
                "skipped_count": skipped_count,
                "template_id": tid,
                "template_code": tpl[1],
                "template_name": tpl[2],
                "valid_from": start_dt,
                "valid_to": end_dt,
                "coupon_codes": [r[0] for r in batch_rows],
            }
