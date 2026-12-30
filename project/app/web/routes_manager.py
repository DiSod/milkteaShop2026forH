"""店长工作台：经营日报 + 商品档案维护 + 会员 CRM 与优惠券营销。

店长是唯一同时拥有"看"与"改"商品档案、优惠券模板与定向发券权限的岗位：
  · ``/manager``：经营快照（``vw_daily_business_summary``）与商品档案增 / 改 / 下架；
  · ``/manager/crm``：会员消费画像筛选、优惠券模板启停与新建、定向分群批量发券。
"""

from datetime import date, timedelta
import json
import logging
import secrets

from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for

from service import admin, crm, prediction, stock
from service.errors import BusinessRuleViolation, NotFound, ValidationError
from web.security import current_staff, staff_required

log = logging.getLogger(__name__)
bp = Blueprint("manager", __name__)

_ISSUE_TOKENS_KEY = "_crm_issue_tokens"
_MAX_ISSUE_TOKENS = 10


def _mint_issue_token(member_ids) -> str:
    """为发券表单签发一次性防重提交令牌，并绑定当前预览分群快照（人数 + 摘要）。"""
    token = secrets.token_urlsafe(16)
    ids = list(member_ids)
    snapshot = {
        "count": len(ids),
        "digest": crm.cohort_digest(ids),
    }
    raw = session.get(_ISSUE_TOKENS_KEY)
    tokens = dict(raw) if isinstance(raw, dict) else {}
    tokens[token] = snapshot
    if len(tokens) > _MAX_ISSUE_TOKENS:
        for stale in list(tokens.keys())[:-_MAX_ISSUE_TOKENS]:
            tokens.pop(stale, None)
    session[_ISSUE_TOKENS_KEY] = tokens
    session.modified = True
    return token


def _consume_issue_token(submitted: str) -> dict:
    """消费一次性防重令牌，防止重复点击或刷新表单导致重复发券，并返回预览分群快照。"""
    token = (submitted or "").strip()
    if not token:
        raise BusinessRuleViolation("发券请求已过期或重复提交，请刷新页面后重试")
    raw = session.get(_ISSUE_TOKENS_KEY)
    tokens = dict(raw) if isinstance(raw, dict) else {}
    if token not in tokens:
        raise BusinessRuleViolation("请勿重复提交发券请求，请刷新页面查看结果")
    snapshot = tokens.pop(token)
    session[_ISSUE_TOKENS_KEY] = tokens
    session.modified = True
    return snapshot


def _crm_redirect_url() -> str:
    params = {}
    for key in ("member_tier", "activity_level", "q"):
        val = (request.form.get(key) or "").strip()
        if val:
            params[key] = val
    return url_for("manager.crm_page", **params)


def _parse_save_payload() -> dict:
    """解析抽屉提交的商品与配方负载（支持 application/json 或带 recipes_json 的表单）。"""
    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValidationError("请求体必须是有效的 JSON 对象")
        return data
    raw_recipes = request.form.get("recipes_json") or "[]"
    try:
        recipes = json.loads(raw_recipes)
    except (TypeError, ValueError):
        raise ValidationError("配方明细 JSON 无法解析")
    return {
        "product_code": request.form.get("product_code"),
        "product_name": request.form.get("product_name"),
        "category_id": request.form.get("category_id"),
        "base_price": request.form.get("base_price"),
        "product_status": request.form.get("product_status"),
        "recipes": recipes,
    }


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


@bp.route("/manager/replenish/from-prediction", methods=["POST"])
@staff_required("MANAGER")
def replenish_from_prediction():
    """按最新有效预测整批补货（第 17 周）：过程在库内完成建单、入库与反馈。"""
    staff = current_staff("MANAGER")
    result = prediction.replenish(
        staff["role"], staff["employee_id"], request.form.get("run_id") or None
    )
    log.info(
        "预测补货 staff_id=%s run_id=%s message=%s",
        staff["employee_id"],
        result["run_id"],
        result["message"],
    )
    flash(result["message"], "success")
    return redirect(url_for("manager.index") + "#prediction-replenish")


@bp.route("/manager/crm")
@staff_required("MANAGER")
def crm_page():
    staff = current_staff("MANAGER")
    data = crm.workspace(
        staff["role"],
        member_tier=request.args.get("member_tier", ""),
        activity_level=request.args.get("activity_level", ""),
        search=request.args.get("q", ""),
    )
    today = date.today()
    preview_ids = [m["member_id"] for m in data["members"]]
    return render_template(
        "manager_crm.html",
        staff=staff,
        issue_token=_mint_issue_token(preview_ids),
        max_batch_size=crm.MAX_BATCH_ISSUE_SIZE,
        default_valid_from=today.isoformat(),
        default_valid_to=(today + timedelta(days=30)).isoformat(),
        **data,
    )


@bp.route("/manager/crm/templates", methods=["POST"])
@staff_required("MANAGER")
def create_coupon_template():
    staff = current_staff("MANAGER")
    template_id = crm.create_template(
        staff["role"],
        request.form.get("template_code"),
        request.form.get("template_name"),
        request.form.get("source"),
        request.form.get("discount_amount"),
        request.form.get("min_order_amount"),
    )
    log.info("新建优惠券模板 template_id=%s", template_id)
    flash("优惠券模板已创建（编号 %d）" % template_id, "success")
    return redirect(_crm_redirect_url())


@bp.route("/manager/crm/templates/<int:template_id>/toggle", methods=["POST"])
@staff_required("MANAGER")
def toggle_coupon_template(template_id: int):
    staff = current_staff("MANAGER")
    result = crm.toggle_template(staff["role"], template_id)
    state_label = "启用" if result["is_active"] else "停用"
    log.info("切换优惠券模板状态 template_id=%s is_active=%s", template_id, result["is_active"])
    flash("优惠券模板「%s」已%s" % (result["template_name"], state_label), "success")
    return redirect(_crm_redirect_url())


@bp.route("/manager/crm/issue", methods=["POST"])
@staff_required("MANAGER")
def issue_coupons():
    staff = current_staff("MANAGER")
    snapshot = _consume_issue_token(request.form.get("issue_token"))
    result = crm.issue_coupons(
        staff["role"],
        request.form.get("template_id"),
        request.form.get("valid_from"),
        request.form.get("valid_to"),
        member_tier=request.form.get("member_tier", ""),
        activity_level=request.form.get("activity_level", ""),
        search=request.form.get("q", ""),
        expected_member_count=snapshot["count"],
        expected_cohort_digest=snapshot["digest"],
    )
    log.info(
        "批量发放优惠券 template_id=%s count=%s skipped=%s",
        result["template_id"],
        result["issued_count"],
        result["skipped_count"],
    )
    msg = "已成功向 %d 位会员发放「%s」优惠券（有效期 %s 至 %s）" % (
        result["issued_count"],
        result["template_name"],
        result["valid_from"].strftime("%Y-%m-%d"),
        result["valid_to"].strftime("%Y-%m-%d"),
    )
    if result["skipped_count"] > 0:
        msg += "，已自动跳过 %d 位已持有该模板有效券的会员" % result["skipped_count"]
    flash(msg, "success")
    return redirect(_crm_redirect_url())


@bp.route("/manager/product/<int:product_id>/recipe", methods=["GET"])
@staff_required("MANAGER")
def product_recipe(product_id: int):
    staff = current_staff("MANAGER")
    return jsonify(admin.get_product_with_recipe(staff["role"], product_id))


@bp.route("/manager/product/save", methods=["POST"])
@staff_required("MANAGER")
def save_new_product():
    staff = current_staff("MANAGER")
    payload = _parse_save_payload()
    result = admin.save_product_with_recipe(
        staff["role"],
        None,
        payload.get("product_code"),
        payload.get("product_name"),
        payload.get("category_id"),
        payload.get("base_price"),
        payload.get("product_status"),
        payload.get("recipes"),
    )
    msg = (
        "商品已创建并上架（编号 %d，已配置 %d 条配方）"
        % (result["product_id"], result["recipe_count"])
        if result["status"] == "ON_SALE"
        else "商品已存为下架草稿（编号 %d）" % result["product_id"]
    )
    log.info("新建商品与配方 product_id=%s recipe_count=%s", result["product_id"], result["recipe_count"])
    flash(msg, "success")
    return jsonify({"ok": True, "message": msg, **result}), 201


@bp.route("/manager/product/<int:product_id>/save", methods=["POST"])
@staff_required("MANAGER")
def save_edit_product(product_id: int):
    staff = current_staff("MANAGER")
    payload = _parse_save_payload()
    result = admin.save_product_with_recipe(
        staff["role"],
        product_id,
        payload.get("product_code"),
        payload.get("product_name"),
        payload.get("category_id"),
        payload.get("base_price"),
        payload.get("product_status"),
        payload.get("recipes"),
    )
    msg = (
        "商品 %d 与配方已保存并上架（共 %d 条配方）" % (product_id, result["recipe_count"])
        if result["status"] == "ON_SALE"
        else "商品 %d 已更新为下架草稿" % product_id
    )
    log.info("更新商品与配方 product_id=%s recipe_count=%s", product_id, result["recipe_count"])
    flash(msg, "success")
    return jsonify({"ok": True, "message": msg, **result}), 200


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
