"""店长工作台：经营日报 + 商品档案维护。

店长是唯一同时拥有"看"与"改"商品档案权限的岗位，所以工作台分两块：
上面是当天经营快照（``vw_daily_business_summary``，只读），
下面是商品档案的增 / 改 / 下架。
"""

import json
import logging

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from service import admin
from service.errors import ValidationError
from web.security import current_staff, staff_required

log = logging.getLogger(__name__)
bp = Blueprint("manager", __name__)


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
