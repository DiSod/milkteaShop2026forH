"""预测驱动补货（第 17 周）：店长工作台调用库内过程。

页面只做展示与触发；补货的数量、供应商、入库与反馈全部由
``dbo.usp_replenish_from_prediction`` 在数据库里完成（第 17 周设计决定）。
"""

import re
from decimal import Decimal

from config import db_user_for
from dao import db, prediction_dao
from dao.errors import DaoError
from service.errors import (
    BusinessRuleViolation,
    NotFound,
    PermissionDenied,
    ValidationError,
    from_dao,
)

_FEEDBACK_LIMIT = 5

# 过程错误码（13-prediction/03-replenish.sql）→ 页面语义
_ERROR_TEXT = {
    51561: "操作员不存在或已停用",
    51562: "指定的预测运行不存在",
    51563: "指定的预测运行不可用于补货",
    51564: "找不到可用的预测结果，请先运行第 16 周的预测脚本",
    51566: "该预测运行已经补过货，不能重复补货",
    51567: "候选原料不存在或已停用",
    51568: "有原料缺少供应商历史，本次补货已整单回滚",
    51569: "预测建议量必须为正数",
    51570: "采购明细入库数量更新异常",
}
_VALIDATION_CODES = {51561, 51569}
_NOT_FOUND_CODES = {51562}


def _require_manager(role: str) -> None:
    if role != "MANAGER":
        raise PermissionDenied("只有店长可以执行预测补货")


def _extract_sql_message(raw: str, fallback: str) -> str:
    match = re.search(r"\[SQL Server\](.+?)\s*\(\d{1,6}\)", raw or "")
    return match.group(1).strip() if match else fallback


def _raise(exc: DaoError) -> None:
    code = exc.native
    msg = _extract_sql_message(exc.message, _ERROR_TEXT.get(code, "补货失败"))
    if code in _VALIDATION_CODES:
        raise ValidationError(msg) from exc
    if code in _NOT_FOUND_CODES:
        raise NotFound(msg) from exc
    if code in _ERROR_TEXT:
        raise BusinessRuleViolation(msg) from exc
    raise from_dao(exc) from exc


def collect(s) -> dict:
    """用调用方已有的只读会话收集「预测补货」区块数据（不再多开一次连接）。"""
    run = prediction_dao.latest_valid_run(s)
    run_id = int(run[0]) if run else None
    candidates = list(prediction_dao.candidates(s, run_id)) if run_id else []
    preview = list(prediction_dao.preview(s, run_id)) if run_id else []
    risk = list(prediction_dao.risk_board(s, run_id)) if run_id else []
    latest_any = prediction_dao.latest_any_run(s)
    feedback = list(prediction_dao.recent_feedback(s, _FEEDBACK_LIMIT))

    total = sum((Decimal(str(c[6])) for c in candidates), Decimal("0"))
    risk_counts = {"RED": 0, "YELLOW": 0, "GREEN": 0, "NONE": 0}
    for row in risk:
        level = str(row[9])
        if level in risk_counts:
            risk_counts[level] += 1
    return {
        "run": run,
        "run_id": run_id,
        "candidates": candidates,
        "preview": preview,
        "preview_blocked": sum(1 for row in preview if not row[10]),
        "risk": risk,
        "risk_counts": risk_counts,
        "suggest_total": total,
        "latest_any": latest_any,
        "feedback": feedback,
    }


def workspace(role: str) -> dict:
    """店长台「预测补货」区块需要的数据：最新有效预测、建议表、最近反馈。"""
    _require_manager(role)
    with db.open_session(db_user_for(role), read_only=True) as s:
        return collect(s)


def replenish(role: str, staff_id, run_id=None) -> dict:
    """按预测建议整批补货：调用 usp_replenish_from_prediction。"""
    _require_manager(role)
    try:
        operator_id = int(staff_id)
    except (TypeError, ValueError):
        raise ValidationError("操作员编号无效")

    if run_id not in (None, ""):
        try:
            run_id = int(run_id)
        except (TypeError, ValueError):
            raise ValidationError("预测运行编号无效")
    else:
        run_id = None

    with db.open_session(db_user_for(role)) as s:
        try:
            message = prediction_dao.run_replenish(s, operator_id, run_id)
        except DaoError as exc:
            _raise(exc)
        s.commit()

    return {"message": message or "补货完成", "run_id": run_id}
