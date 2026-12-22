"""顾客（= 会员）侧页面：菜单、下单、我的订单、我的积分、我的券。"""

import logging

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from service import auth, catalog, coupons as coupon_service, ordering
from web.security import current_member, member_required

log = logging.getLogger(__name__)
bp = Blueprint("member", __name__)


@bp.route("/")
@member_required
def menu():
    member = current_member()
    data = catalog.member_menu_page(member["member_id"], role="MEMBER")
    my_coupons = data["my_coupons"]
    coupon_raw = (request.args.get("coupon_id") or "").strip()
    requested_id = int(coupon_raw) if coupon_raw.isdigit() else None
    available_ids = {c["coupon_id"] for c in my_coupons}
    selected_coupon_id = requested_id if requested_id in available_ids else None
    return render_template(
        "menu.html",
        member=member,
        cards=data["cards"],
        options=data["options"],
        my_coupons=my_coupons,
        selected_coupon_id=selected_coupon_id,
        clear_cart_draft=bool(session.pop("_clear_cart_draft", False)),
    )


def _parse_items(form) -> list:
    """把表单解析成下单参数。价格一律由服务端重算，这里只取「选了哪些」。

    支持两种控件命名：
    - 索引命名（单选药丸）：``cup_spec_id_<idx>`` / ``sugar_spec_id_<idx>`` / ``ice_spec_id_<idx>``
    - 平行列表（兼容旧提交）：``cup_spec_id`` / ``sugar_spec_id`` / ``ice_spec_id``
    """
    items = []
    product_ids = form.getlist("product_id")
    cup_ids = form.getlist("cup_spec_id")
    sugar_ids = form.getlist("sugar_spec_id")
    ice_ids = form.getlist("ice_spec_id")
    qtys = form.getlist("qty")

    def _spec_id(field: str, fallback: list, idx: int) -> int:
        indexed = form.get("%s_%d" % (field, idx))
        if indexed is not None and str(indexed).strip() != "":
            return int(indexed)
        return int(fallback[idx])

    for idx, product_id in enumerate(product_ids):
        qty_raw = qtys[idx] if idx < len(qtys) else "0"
        if not qty_raw.strip().isdigit() or int(qty_raw) == 0:
            continue
        toppings = []
        for topping_id in form.getlist("topping_id_%d" % idx):
            toppings.append({"topping_id": int(topping_id), "qty": int(qty_raw)})
        items.append(
            {
                "product_id": int(product_id),
                "cup_spec_id": _spec_id("cup_spec_id", cup_ids, idx),
                "sugar_spec_id": _spec_id("sugar_spec_id", sugar_ids, idx),
                "ice_spec_id": _spec_id("ice_spec_id", ice_ids, idx),
                "qty": int(qty_raw),
                "toppings": toppings,
            }
        )
    return items


@bp.route("/order", methods=["POST"])
@member_required
def place_order():
    member = current_member()
    coupon_raw = (request.form.get("coupon_id") or "").strip()
    coupon_id = int(coupon_raw) if coupon_raw.isdigit() else None
    result = ordering.place_order(
        member["member_id"], _parse_items(request.form), coupon_id=coupon_id, role="MEMBER"
    )
    log.info(
        "下单成功 member_id=%s order_no=%s coupon_id=%s",
        member["member_id"], result["order_no"], result["coupon_id"],
    )
    coupon_note = ""
    if result["discount"] and result["discount"] > 0:
        coupon_note = "，用券抵扣 %.2f 元" % result["discount"]
    flash(
        "下单成功：单号 %s，取餐号 %d，实付 %.2f 元%s，获得 %d 积分"
        % (result["order_no"], result["pickup_no"], result["amount_paid"],
           coupon_note, result["earned_points"]),
        "success",
    )
    session["_clear_cart_draft"] = True
    return redirect(url_for("member.orders"))


@bp.route("/orders")
@member_required
def orders():
    data = auth.profile(current_member()["member_id"])
    return render_template(
        "orders.html",
        member=data["member"],
        active_orders=data["active_orders"],
        history_orders=data["history_orders"],
    )


@bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
@member_required
def cancel_order(order_id):
    """会员自助取消 —— 只允许自己的、还没开始做的单。"""
    member = current_member()
    result = ordering.cancel_order(
        order_id, member_id=member["member_id"], role="MEMBER"
    )
    log.info("订单取消 member_id=%s order_no=%s", member["member_id"], result["order_no"])
    flash(
        "订单 %s 已取消：回冲 %d 种原料%s%s"
        % (
            result["order_no"],
            result["restored_ingredients"],
            "，扣回 %d 积分" % result["points_revoked"] if result["points_revoked"] else "",
            "，券已退回" if result.get("coupon_released") else "",
        ),
        "success",
    )
    return redirect(url_for("member.orders"))


@bp.route("/coupons")
@member_required
def coupons():
    """我的券：可用 / 已用 / 已过期。"""
    member = current_member()
    return render_template(
        "coupons.html",
        member=member,
        wallet=coupon_service.wallet(member["member_id"]),
    )


@bp.route("/me")
@member_required
def me():
    data = auth.profile(current_member()["member_id"])
    return render_template(
        "me.html",
        member=data["member"],
        points=data["points"],
        points_denied=data.get("points_denied", False),
        orders=data["order_views"][:5],
        states=auth.ORDER_STATUS_LABEL,
    )
