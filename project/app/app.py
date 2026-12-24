"""应用入口 —— 应用工厂 + 统一异常 + 请求标识日志。

启动：
    python app.py
默认监听 http://127.0.0.1:5000 ；连接信息全部来自环境变量或 .env（见 .env.example）。
"""

from decimal import Decimal, InvalidOperation
import logging
import time
import uuid
from urllib.parse import urlsplit

from flask import Flask, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException

from config import Config
from dao import db
from dao import errors as dao_errors
from service import errors as svc_errors
from service.errors import AppError
from web import (
    routes_auth,
    routes_cashier,
    routes_maker,
    routes_manager,
    routes_member,
    routes_stocker,
)
from web.security import get_csrf_token, load_current_user, verify_csrf_token

LOG_FORMAT = (
    "%(asctime)s level=%(levelname)s req=%(request_id)s "
    "op=%(operation)s role=%(role)s code=%(code)s result=%(result)s :: %(message)s"
)


class _ContextFilter(logging.Filter):
    """把请求级字段塞进每条日志记录，缺省给 '-'。"""

    def filter(self, record):
        for field in ("request_id", "operation", "role", "code", "result"):
            if not hasattr(record, field):
                setattr(record, field, "-")
        return True


def _configure_logging(app: Flask) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    handler.addFilter(_ContextFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)


_RECOVERABLE_POST_ERRORS = (
    svc_errors.ValidationError,
    svc_errors.Unauthenticated,
    svc_errors.BusinessRuleViolation,
)

_POST_ERROR_FALLBACK = {
    "auth.login": "auth.login",
    "auth.staff_login": "auth.staff_login",
    "auth.logout": "auth.login",
    "member.place_order": "member.menu",
    "member.cancel_order": "member.orders",
    "cashier.place_order": "cashier.index",
    "maker.advance": "maker.board",
    "maker.cancel_order": "maker.board",
    "stocker.receive": "stocker.index",
    "stocker.report_loss": "stocker.index",
    "manager.create_product": "manager.index",
    "manager.edit_product": "manager.index",
    "manager.retire_product": "manager.index",
    "manager.create_coupon_template": "manager.crm_page",
    "manager.toggle_coupon_template": "manager.crm_page",
    "manager.issue_coupons": "manager.crm_page",
    "manager.create_purchase_orders_from_alerts": "stocker.index",
    "manager.save_new_product": "manager.index",
    "manager.save_edit_product": "manager.index",
}


def _home_url() -> str:
    """按当前身份返回首页入口：员工回各自岗位工作台，会员回菜单，访客回登录。"""
    staff = g.get("staff")
    if staff:
        endpoint = routes_auth.WORKBENCH.get(staff.get("role"))
        if endpoint:
            return url_for(endpoint)
        return url_for("auth.staff_login")
    if g.get("member"):
        return url_for("member.menu")
    return url_for("auth.login")


def _safe_referer_target():
    """仅接受同源 Referer，并规范化为站内相对路径，防止开放重定向。"""
    ref = (request.referrer or "").strip()
    if not ref or "\r" in ref or "\n" in ref or "\\" in ref:
        return None
    parsed = urlsplit(ref)
    if parsed.scheme or parsed.netloc:
        host = urlsplit(request.host_url)
        if parsed.scheme not in ("http", "https"):
            return None
        if parsed.scheme != host.scheme or parsed.netloc != host.netloc:
            return None
        path = parsed.path or "/"
    else:
        path = parsed.path
        if not path.startswith("/"):
            return None
    if path.startswith("//"):
        return None
    return "%s?%s" % (path, parsed.query) if parsed.query else path


def _recovery_redirect_target() -> str:
    target = _safe_referer_target()
    if target:
        return target
    fallback = _POST_ERROR_FALLBACK.get(request.endpoint)
    if fallback:
        return url_for(fallback)
    return _home_url()


def create_app(config_object=Config) -> Flask:
    app = Flask(
        __name__,
        static_folder="web/static",
        template_folder="web/templates",
    )
    app.config.from_object(config_object)
    _configure_logging(app)
    app.jinja_env.globals["csrf_token"] = get_csrf_token
    app.jinja_env.globals["home_url"] = _home_url
    if app.config.get("SECRET_KEY_EPHEMERAL"):
        logging.getLogger("app").warning(
            "未配置强 SECRET_KEY，已为当前进程生成临时随机密钥（重启后会话将失效）"
        )

    @app.before_request
    def _before():
        g.request_id = uuid.uuid4().hex[:12]
        g.started_at = time.time()
        load_current_user()
        verify_csrf_token()

    @app.after_request
    def _after(response):
        elapsed = (time.time() - g.get("started_at", time.time())) * 1000
        logging.getLogger("access").info(
            "%s %s -> %s",
            request.method,
            request.path,
            response.status_code,
            extra={
                "request_id": g.get("request_id", "-"),
                "operation": "%s %s" % (request.method, request.path),
                "role": g.get("current_role") or "-",
                "code": response.status_code,
                "result": "%.0fms" % elapsed,
            },
        )
        return response

    app.register_blueprint(routes_auth.bp)
    app.register_blueprint(routes_member.bp)
    app.register_blueprint(routes_maker.bp)
    app.register_blueprint(routes_cashier.bp)
    app.register_blueprint(routes_stocker.bp)
    app.register_blueprint(routes_manager.bp)

    @app.get("/health")
    def health():
        try:
            return jsonify({"ok": True, "db": db.probe()})
        except Exception as exc:  # 健康检查本身不能抛
            logging.getLogger("health").warning("probe failed: %s", exc)
            return jsonify({"ok": False, "error": "DB_CONNECTION_FAILED"}), 503

    @app.errorhandler(dao_errors.DaoError)
    def _handle_dao_error(exc):
        """数据访问层抛上来的错误统一翻译成八类业务异常，不裸奔到 500。"""
        return _handle_app_error(svc_errors.from_dao(exc))

    @app.errorhandler(AppError)
    def _handle_app_error(exc: AppError):
        logging.getLogger("app").warning(
            "%s",
            exc.detail or exc.message,
            extra={
                "request_id": g.get("request_id", "-"),
                "operation": "%s %s" % (request.method, request.path),
                "role": g.get("current_role") or "-",
                "code": exc.code,
                "result": "error",
            },
        )
        payload = {"code": exc.code, "message": exc.message, "request_id": g.get("request_id")}
        if request.accept_mimetypes.best == "application/json":
            return jsonify(payload), exc.http_status
        if request.method == "POST" and isinstance(exc, _RECOVERABLE_POST_ERRORS):
            flash(exc.message, "error")
            return redirect(_recovery_redirect_target(), code=303)
        error = type("E", (), payload)()
        error.ref = payload["request_id"]
        return render_template("error.html", error=error), exc.http_status

    @app.errorhandler(404)
    def _not_found(_exc):
        error = type("E", (), {"code": "NOT_FOUND", "message": "页面不存在", "ref": None})()
        return render_template("error.html", error=error), 404

    _HTTP_MESSAGE = {
        400: "请求内容无法解析",
        405: "不支持用这种方式访问该地址",
        413: "提交的内容过大",
        415: "不支持的内容类型",
        429: "操作过于频繁，请稍后再试",
    }

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        """Flask/Werkzeug 自己抛的 HTTP 异常（405/413 等）也走统一错误页，别落进 500 兜底。"""
        code = exc.code or 500
        payload = {
            "code": (exc.name or "HTTP_ERROR").upper().replace(" ", "_"),
            "message": _HTTP_MESSAGE.get(code, exc.description or "请求无法完成"),
            "request_id": g.get("request_id"),
        }
        if request.accept_mimetypes.best == "application/json":
            return jsonify(payload), code
        error = type("E", (), payload)()
        error.ref = payload["request_id"]
        return render_template("error.html", error=error), code

    @app.errorhandler(Exception)
    def _unhandled(exc: Exception):
        logging.getLogger("app").exception(
            "unhandled: %s",
            exc,
            extra={
                "request_id": g.get("request_id", "-"),
                "operation": "%s %s" % (request.method, request.path),
                "role": g.get("current_role") or "-",
                "code": "INTERNAL_ERROR",
                "result": "error",
            },
        )
        error = type(
            "E", (), {"code": "INTERNAL_ERROR", "message": "系统暂时无法完成操作", "ref": g.get("request_id")}
        )()
        return render_template("error.html", error=error), 500

    @app.template_filter("dtminute")
    def _dt_minute(value):
        """DATETIME2 直接渲染会带 7 位小数秒，界面上一律截到分钟。"""
        if value is None:
            return ""
        if hasattr(value, "strftime"):
            return value.strftime("%Y-%m-%d %H:%M")
        return str(value)[:16]

    @app.template_filter("fmtqty")
    def _fmt_qty(value):
        """去掉数量末尾多余的 0（如 162360.000 -> 162360、290.600 -> 290.6、0.000 -> 0）。"""
        if value is None or value == "":
            return ""
        try:
            d = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return str(value)
        text = format(d.normalize(), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text

    @app.template_filter("fmtprice")
    def _fmt_price(value):
        """常规价格保留 2 位小数；小于 0.01 的非零小额单价最多保留 4 位有效小数，避免显示成 0.00。"""
        if value is None or value == "":
            return ""
        try:
            d = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return str(value)
        if d == 0:
            return "0.00"
        if abs(d) < Decimal("0.01"):
            text = format(d, ".4f").rstrip("0").rstrip(".")
            if text in ("0", "-0", ""):
                return format(d.normalize(), "f")
            return text
        return format(d, ".2f")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=app.config.get("DEBUG", False))
