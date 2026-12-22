"""下单与取消 —— 业务层通过受限角色直调 P-2 存储过程（ISSUE-021 / ISSUE-026）。

架构收口说明：
  · 校验、定价、折扣、升序 UPDLOCK 扣料、写台账、核销券/退券与积分入账/扣回
    全部下沉至库内 ``dbo.usp_create_order`` 与 ``dbo.usp_cancel_order``
    （``WITH EXECUTE AS OWNER``）；
  · 应用层不再以 ``dbo`` 直连写库：顾客/收银台走 ``usr_test_cashier``，
    制作台代取消走 ``usr_test_maker``，店长走 ``usr_test_manager``；
  · 库存保持单层结存，手动停卖（商品下架 / 原料 ``is_sold_out = 1``）由库内
    存储过程硬拦截，不自动改写手动停卖标记。
"""

import json
import re
from decimal import Decimal

from config import db_user_for
from dao import db, order_dao
from dao.errors import DaoError
from service.errors import (
    BusinessRuleViolation,
    NotFound,
    PermissionDenied,
    ValidationError,
    from_dao,
)

MAX_LINES = 20
MAX_QTY_PER_LINE = 20
MAX_TOPPING_QTY = MAX_QTY_PER_LINE * 5

# 支付方式只有 CARD / ALIPAY / WECHAT / CASH 四种（ck_order_header_pay_method），
# 网单默认走微信（具体落库已由 dbo.usp_create_order 统一固化）
PAY_METHOD = "WECHAT"
PAY_STATUS = "SUCCESS"
ORDER_STATUS = "PENDING"
CANCELLABLE_STATUS = "PENDING"

_VALIDATION_CODES = frozenset({51431, 51432, 51433, 51434, 51435, 51436})
_BUSINESS_CODES = frozenset({51443, 51444, 51445, 51446, 51447, 51448, 51449})

_FALLBACK_MSG = {
    51431: "订单明细不能为空或超过上限",
    51432: "商品选项不完整或每行数量不合法",
    51433: "商品规格选项无效，请重新选择",
    51434: "所选商品或杯型当前不可售",
    51435: "加料选项无效或已下架，请重新选择",
    51436: "散客单不能使用会员券",
    51441: "订单不存在",
    51442: "这张单不属于当前会员",
    51443: "所选商品或原料已沽清，暂时无法制作",
    51444: "库存不足，暂时无法制作",
    51445: "这张券不可用（可能已被用掉或已过期）",
    51446: "这张券未达到使用门槛",
    51447: "这张券刚刚被用掉或已过期，请换一张再提交",
    51448: "只有「待制作」的订单可以取消，或状态已被其他操作改变",
    51449: "当前会员积分余额不足以扣回本单积分",
}


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _extract_sql_message(raw: str, fallback: str) -> str:
    """提取 SQL Server THROW 的中文提示，剥离 ODBC 驱动前缀与尾随错误号。"""
    match = re.search(r"\[SQL Server\](.+?)\s*\(\d{1,6}\)", raw or "")
    if match:
        return match.group(1).strip()
    return fallback


def _raise_order_error(exc: DaoError) -> None:
    """将 P-2 存储过程错误码（51431—51449）映射为统一业务异常。"""
    code = exc.native
    msg = _extract_sql_message(exc.message, _FALLBACK_MSG.get(code, "操作失败"))
    if code in _VALIDATION_CODES:
        raise ValidationError(msg) from exc
    if code == 51441:
        raise NotFound(msg) from exc
    if code == 51442:
        raise PermissionDenied(msg) from exc
    if code in _BUSINESS_CODES:
        raise BusinessRuleViolation(msg) from exc
    raise from_dao(exc) from exc


def _validate_and_normalize(items) -> list:
    """快速入参预校验（拦截空单、越界与 Python bool，避免无效数据库往返）。"""
    if not items:
        raise ValidationError("请至少选择一个商品")
    if len(items) > MAX_LINES:
        raise ValidationError("一张订单最多 %d 种商品" % MAX_LINES)

    normalized = []
    for it in items:
        if not isinstance(it, dict):
            raise ValidationError("商品选项不完整，请重新选择")
        qty = it.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > MAX_QTY_PER_LINE:
            raise ValidationError("每行数量需在 1—%d 之间" % MAX_QTY_PER_LINE)
        for key in ("product_id", "cup_spec_id", "sugar_spec_id", "ice_spec_id"):
            val = it.get(key)
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValidationError("商品选项不完整，请重新选择")

        seen_toppings = set()
        norm_toppings = []
        for tp in it.get("toppings") or []:
            tid = tp.get("topping_id") if isinstance(tp, dict) else None
            if isinstance(tid, bool) or not isinstance(tid, int):
                raise ValidationError("加料选项无效，请重新选择")
            if tid in seen_toppings:
                raise ValidationError("同一饮品不能重复添加相同加料")
            seen_toppings.add(tid)
            t_qty = tp.get("qty", 1)
            if (
                isinstance(t_qty, bool)
                or not isinstance(t_qty, int)
                or t_qty < 1
                or t_qty > MAX_TOPPING_QTY
            ):
                raise ValidationError("加料份数不合法")
            norm_toppings.append({"topping_id": tid, "qty": t_qty})

        normalized.append(
            {
                "product_id": it["product_id"],
                "cup_spec_id": it["cup_spec_id"],
                "sugar_spec_id": it["sugar_spec_id"],
                "ice_spec_id": it["ice_spec_id"],
                "qty": qty,
                "toppings": norm_toppings,
            }
        )
    return normalized


def place_order(
    member_id, items, cashier_id=None, coupon_id=None, role: str = "MEMBER", session=None
) -> dict:
    """下单（走受限数据库角色直调 ``dbo.usp_create_order``）。

    ``member_id`` 为 ``None`` 表示散客（收银台代客下单），不产生积分且不能用券。
    ``role`` 决定 ``EXECUTE AS USER`` 身份：默认 ``MEMBER``（映射 ``usr_test_cashier``），
    收银台经理代下单可传 ``MANAGER``（映射 ``usr_test_manager``）。
    """
    normalized = _validate_and_normalize(items)
    if coupon_id is not None and member_id is None:
        raise ValidationError("散客单不能使用会员券")

    db_user = db_user_for(role)
    if db_user is None:
        raise PermissionDenied("当前角色无权执行下单操作")

    items_json = json.dumps(normalized, ensure_ascii=False)
    try:
        if session is not None:
            row = order_dao.exec_create_order(
                session, member_id, cashier_id, coupon_id, items_json
            )
            session.commit()
        else:
            with db.open_session(db_user) as s:
                row = order_dao.exec_create_order(
                    s, member_id, cashier_id, coupon_id, items_json
                )
                s.commit()
    except DaoError as exc:
        _raise_order_error(exc)

    return {
        "order_id": int(row[0]),
        "order_no": row[1],
        "pickup_no": int(row[2]),
        "amount_paid": _dec(row[3]),
        "earned_points": int(row[4]),
        "lines": int(row[5]),
        "discount": _dec(row[6]),
        "coupon_id": int(row[7]) if row[7] is not None else None,
    }


def cancel_order(
    order_id: int, member_id: int = None, role: str = None, session=None
) -> dict:
    """取消「待制作」订单（走受限数据库角色直调 ``dbo.usp_cancel_order``）。

    ``member_id`` 非空表示会员自助取消（校验归属）；为空表示店员代取消。
    ``role`` 缺省时按调用场景自动映射（会员自助走 ``MEMBER``，店员代取消走 ``MAKER``）。
    """
    effective_role = role or ("MEMBER" if member_id is not None else "MAKER")
    db_user = db_user_for(effective_role)
    if db_user is None:
        raise PermissionDenied("当前角色无权执行取消订单操作")

    try:
        if session is not None:
            row = order_dao.exec_cancel_order(session, order_id, member_id)
            session.commit()
        else:
            with db.open_session(db_user) as s:
                row = order_dao.exec_cancel_order(s, order_id, member_id)
                s.commit()
    except DaoError as exc:
        _raise_order_error(exc)

    return {
        "order_id": int(row[0]),
        "order_no": row[1],
        "restored_ingredients": int(row[2]),
        "points_revoked": int(row[3]),
        "coupon_released": bool(row[4]),
    }
