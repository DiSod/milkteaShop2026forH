"""店长工作台：经营日报 + 商品档案维护。

店长是唯一同时拥有"看"与"改"商品档案权限的岗位，所以工作台分两块：
上面是当天经营快照（``vw_daily_business_summary``，只读），
下面是商品档案的增 / 改 / 下架。
"""

import logging

from flask import Blueprint, flash, redirect, render_template, request, url_for

from service import admin, stock
from service.errors import BusinessRuleViolation, NotFound, ValidationError
from web.security import current_staff, staff_required

log = logging.getLogger(__name__)
bp = Blueprint("manager", __name__)


@bp.route("/manager")
@staff_required("MANAGER")
def index():
    staff = current_staff("MANAGER")
    data = admin.dashboard(staff["role"])
    return render_template(
        "manager.html",
        staff=staff,
        statuses=admin.STATUS_LABEL,
        **data,
    )


@bp.route("/manager/product/new", methods=["POST"])
@staff_required("MANAGER")
def create_product():
    staff = current_staff("MANAGER")
    product_id = admin.create(
        staff["role"],
        request.form.get("product_code"),
        request.form.get("product_name"),
        request.form.get("category_id"),
        request.form.get("base_price"),
        request.form.get("product_status"),
    )
    log.info("新建商品 product_id=%s", product_id)
    flash("商品已新建（编号 %d）" % product_id, "success")
    return redirect(url_for("manager.index"))


@bp.route("/manager/product/<int:product_id>/edit", methods=["POST"])
@staff_required("MANAGER")
def edit_product(product_id: int):
    staff = current_staff("MANAGER")
    admin.update(
        staff["role"],
        product_id,
        request.form.get("product_name"),
        request.form.get("base_price"),
        request.form.get("product_status"),
    )
    log.info("修改商品 product_id=%s", product_id)
    flash("商品 %d 已更新" % product_id, "success")
    return redirect(url_for("manager.index"))


@bp.route("/manager/product/<int:product_id>/retire", methods=["POST"])
@staff_required("MANAGER")
def retire_product(product_id: int):
    """删除的等价物：下架。历史订单仍指向这个商品。"""
    staff = current_staff("MANAGER")
    admin.retire(staff["role"], product_id)
    log.info("下架商品 product_id=%s", product_id)
    flash("商品 %d 已下架" % product_id, "success")
    return redirect(url_for("manager.index"))


@bp.route("/manager/purchase-orders/from-alerts", methods=["POST"])
@staff_required("MANAGER")
def create_purchase_orders_from_alerts():
    """店长从低库存预警一键按供应商分组生成采购单。"""
    staff = current_staff("MANAGER")
    selected_ids = request.form.getlist("selected_ingredient_ids")
    items = [
        {
            "ingredient_id": iid,
            "supplier_id": request.form.get("supplier_id_%s" % iid),
            "qty_ordered": request.form.get("qty_ordered_%s" % iid),
            "unit_price": request.form.get("unit_price_%s" % iid),
        }
        for iid in selected_ids
    ]
    try:
        created = stock.create_purchase_orders_from_alerts(
            staff["role"],
            staff["employee_id"],
            items,
        )
    except (ValidationError, BusinessRuleViolation, NotFound) as exc:
        flash(exc.message, "danger")
        return redirect(url_for("stocker.index", tab="alerts"))

    summary = "、".join(
        "%s（%s，%d 项）" % (po["purchase_no"], po["supplier_name"], po["line_count"])
        for po in created
    )
    log.info("低库存一键生成采购单 count=%d pos=%s", len(created), summary)
    flash("已生成 %d 张采购单：%s" % (len(created), summary), "success")

    in_transit_notes = []
    seen_warn_ing = set()
    for po in created:
        for warn in po.get("in_transit_warnings") or ():
            if warn["ingredient_id"] in seen_warn_ing:
                continue
            seen_warn_ing.add(warn["ingredient_id"])
            in_transit_notes.append(
                "%s（已有在途 %s）"
                % (warn["ingredient_name"], "、".join(warn["purchase_nos"]))
            )
    if in_transit_notes:
        flash(
            "注意：以下原料已有在途采购单，请注意核对避免重复进货：%s"
            % "；".join(in_transit_notes),
            "warning",
        )
    return redirect(url_for("stocker.index", tab="receive"))
