"""库管员工作台：库存查询、补货预警、手工沽清、按单收货、报损。

库管员的对象权限里没有 ``tbl_product``（商品档案不归他管），
所以这个页面不出现商品 —— 岗位边界在页面上也看得见。
"""

from decimal import Decimal
import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for

from service import stock
from service.errors import BusinessRuleViolation, NotFound, ValidationError
from web.security import current_staff, staff_required

log = logging.getLogger(__name__)
bp = Blueprint("stocker", __name__)

VALID_TABS = ("receive", "alerts", "inventory")


def _resolve_tab(raw_tab, default_tab: str) -> str:
    if raw_tab in VALID_TABS:
        return raw_tab
    return default_tab


def _fmt_qty(value) -> str:
    d = Decimal(str(value))
    text = format(d.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


@bp.route("/stocker")
@staff_required("STOCKER", "MANAGER")
def index():
    staff = current_staff()
    data = stock.overview(staff["role"])
    if data["open_lines"]:
        default_tab = "receive"
    elif data["low_stock_alerts"] or data["manual_sold_out"]:
        default_tab = "alerts"
    else:
        default_tab = "inventory"
    active_tab = _resolve_tab(request.args.get("tab"), default_tab)
    return render_template("stocker.html", staff=staff, active_tab=active_tab, **data)


@bp.route("/stocker/receive", methods=["POST"])
@staff_required("STOCKER", "MANAGER")
def receive():
    staff = current_staff()
    tab = _resolve_tab(request.form.get("tab"), "receive")
    try:
        result = stock.receive(
            staff["role"],
            staff["employee_id"],
            request.form.get("detail_id"),
            request.form.get("qty"),
        )
    except (ValidationError, BusinessRuleViolation) as exc:
        flash(exc.message, "danger")
        return redirect(url_for("stocker.index", tab=tab))
    log.info("收货入库 detail=%s qty=%s", request.form.get("detail_id"), result["qty"])
    flash(
        "已收货：%s +%s%s%s"
        % (
            result["ingredient_name"],
            _fmt_qty(result["qty"]),
            result["unit"],
            "（该采购单已收满结案）" if result["order_closed"] else "",
        ),
        "success",
    )
    return redirect(url_for("stocker.index", tab=tab))


@bp.route("/stocker/loss", methods=["POST"])
@staff_required("STOCKER", "MANAGER")
def report_loss():
    staff = current_staff()
    tab = _resolve_tab(request.form.get("tab"), "inventory")
    try:
        result = stock.loss(
            staff["role"],
            staff["employee_id"],
            request.form.get("ingredient_id"),
            request.form.get("qty"),
            request.form.get("remark"),
        )
    except (ValidationError, BusinessRuleViolation) as exc:
        flash(exc.message, "danger")
        return redirect(url_for("stocker.index", tab=tab))
    log.info("报损 ingredient=%s qty=%s", request.form.get("ingredient_id"), result["qty"])
    flash(
        "已登记报损：%s −%s%s（%s）"
        % (
            result["ingredient_name"],
            _fmt_qty(result["qty"]),
            result["unit"],
            result["remark"],
        ),
        "success",
    )
    return redirect(url_for("stocker.index", tab=tab))


@bp.route("/stocker/sold-out", methods=["POST"])
@staff_required("STOCKER", "MANAGER")
def toggle_sold_out():
    staff = current_staff()
    tab = _resolve_tab(request.form.get("tab"), "alerts")
    try:
        result = stock.set_sold_out(
            staff["role"],
            request.form.get("ingredient_id"),
            request.form.get("is_sold_out"),
        )
    except (ValidationError, BusinessRuleViolation) as exc:
        flash(exc.message, "danger")
        return redirect(url_for("stocker.index", tab=tab))
    log.info(
        "切换手工沽清 ingredient=%s is_sold_out=%s",
        result["ingredient_id"],
        result["is_sold_out"],
    )
    flash(
        "%s：%s"
        % ("已标记手工沽清" if result["is_sold_out"] else "已取消手工沽清", result["ingredient_name"]),
        "success",
    )
    return redirect(url_for("stocker.index", tab=tab))


@bp.route("/stocker/ingredient/<int:ingredient_id>/toggle-86", methods=["POST"])
@staff_required("STOCKER", "MANAGER")
def toggle_86(ingredient_id: int):
    staff = current_staff()
    tab = _resolve_tab(request.form.get("tab"), "alerts")
    try:
        result = stock.toggle_sold_out(staff["role"], ingredient_id)
    except (ValidationError, BusinessRuleViolation, NotFound) as exc:
        flash(exc.message, "danger")
        return redirect(url_for("stocker.index", tab=tab))
    log.info(
        "一键切换手工沽清 ingredient=%s is_sold_out=%s",
        result["ingredient_id"],
        result["is_sold_out"],
    )
    if result["is_sold_out"]:
        flash("已手工沽清：%s（相关饮品与加料已同步置灰）" % result["ingredient_name"], "success")
    else:
        flash("已恢复在售：%s（库存充足时相关饮品与加料将自动恢复可选）" % result["ingredient_name"], "success")
    return redirect(url_for("stocker.index", tab=tab))
