"""工作台用例：接单队列与状态流转。

状态机（week1 §3.1 的 17 步主流程）：待制作 → 制作中 → 待取餐 → 已完成。
已弃取 / 已取消是旁支，不从这里进入。
"""

from dao import db, order_dao
from service import catalog
from service.errors import BusinessRuleViolation, ValidationError

NEXT_STATE = {
    "PENDING": "MAKING",
    "MAKING": "READY",
    "READY": "COMPLETED",
}

STATE_LABEL = {
    "PENDING": "待制作",
    "MAKING": "制作中",
    "READY": "待取餐",
    "COMPLETED": "已完成",
    "ABANDONED": "已弃取",
    "CANCELLED": "已取消",
}


def board(role: str, limit: int = 20, session=None) -> list:
    if session is not None:
        return order_dao.list_active_queue(session, limit)
    with db.open_session(db_user_for_role(role), read_only=True) as s:
        return order_dao.list_active_queue(s, limit)


def board_page(role: str, limit: int = 20) -> dict:
    """制作员工作台复合查询：一次只读会话取齐队列与可做杯数。"""
    with db.open_session(db_user_for_role(role), read_only=True) as s:
        return {
            "queue": board(role, limit=limit, session=s),
            "cards": catalog.makeable_cards(role, session=s),
        }


def _advance_in_session(s, order_id: int) -> dict:
    current = order_dao.get_status(s, order_id)
    if current is None:
        raise ValidationError("订单不存在")
    target = NEXT_STATE.get(current)
    if target is None:
        raise BusinessRuleViolation(
            "当前状态（%s）不能再推进" % STATE_LABEL.get(current, current)
        )
    updated = order_dao.update_status(s, order_id, target, expected_status=current)
    if updated != 1:
        raise BusinessRuleViolation("订单状态已被其他操作改变，请刷新后重试")
    s.commit()
    return {"order_id": order_id, "from": current, "to": target, "to_label": STATE_LABEL[target]}


def advance(role: str, order_id: int, session=None) -> dict:
    if session is not None:
        return _advance_in_session(session, order_id)
    with db.open_session(db_user_for_role(role)) as s:
        return _advance_in_session(s, order_id)


def db_user_for_role(role: str) -> str:
    from config import db_user_for

    return db_user_for(role)
