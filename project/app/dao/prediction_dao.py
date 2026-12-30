"""预测与预测补货的查询、以及按预测补货的过程调用（店长工作台用）。

第 17 周：页面上的数字都来自库里的预测对象，应用不重新算一遍。
"""


def latest_valid_run(s):
    """最新一次可用预测运行（status=SUCCESS 且预测/补货结果完整）。

    没有则返回 None。调用标量函数须显式传 NULL（T-SQL 函数参数没有默认值）。
    """
    return s.query_one(
        "SELECT r.run_id, r.predict_date, r.run_time, r.model_name, "
        "       r.mae_test, r.rmse_test, r.wape_test, r.baseline_wape "
        "  FROM dbo.prediction_run AS r "
        " WHERE r.run_id = dbo.fn_latest_valid_prediction(NULL)"
    )


def latest_any_run(s):
    """最近一次预测运行（含失败），没有可用预测时用来给页面一句人话提示。"""
    return s.query_one(
        "SELECT TOP (1) run_id, predict_date, run_time, status, message "
        "  FROM dbo.prediction_run "
        " ORDER BY run_id DESC"
    )


def candidates(s, run_id: int) -> list:
    """某次运行里建议补货量 > 0 的原料（页面表格直接按下标取用）。"""
    return s.query(
        "SELECT rp.ingredient_id, i.ingredient_name, i.unit, "
        "       rp.predicted_usage, rp.safety_stock, rp.current_stock, rp.suggested_qty "
        "  FROM dbo.prediction_replenish AS rp "
        "  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = rp.ingredient_id "
        " WHERE rp.run_id = ? AND rp.suggested_qty > 0 "
        " ORDER BY rp.suggested_qty DESC, rp.ingredient_id",
        (run_id,),
    )


def recent_feedback(s, limit: int = 5) -> list:
    """最近几条补货反馈（成功/失败都留痕）。"""
    return s.query(
        "SELECT TOP (?) f.feedback_id, f.run_id, i.ingredient_name, "
        "       f.suggested_qty, f.actual_qty, f.status, f.reason, f.executed_at "
        "  FROM dbo.replenish_feedback AS f "
        "  JOIN dbo.tbl_ingredient AS i ON i.ingredient_id = f.ingredient_id "
        " ORDER BY f.feedback_id DESC",
        (limit,),
    )


def run_replenish(s, operator_id: int, run_id=None):
    """调用 dbo.usp_replenish_from_prediction，返回过程的结果文案。"""
    row = s.query_one(
        "DECLARE @res NVARCHAR(200); "
        "EXEC dbo.usp_replenish_from_prediction "
        "     @operator_id = ?, @run_id = ?, @result = @res OUTPUT; "
        "SELECT @res;",
        (operator_id, run_id),
    )
    return row[0] if row and row[0] is not None else ""


def preview(s, run_id: int) -> list:
    """补货预演：逐行给出供应商、单价、补货前后结存与是否可执行（只读）。"""
    return s.query(
        "SELECT p.ingredient_id, p.ingredient_name, p.unit, p.suggested_qty, p.stock_before, "
        "       p.stock_after, p.unit_price, p.line_amount, p.supplier_id, p.supplier_name, "
        "       p.can_execute, p.blocker "
        "  FROM dbo.fn_replenish_preview(?) AS p "
        " ORDER BY p.suggested_qty DESC, p.ingredient_id",
        (run_id,),
    )


def risk_board(s, run_id: int) -> list:
    """缺货风险看板：可用天数、断货日、风险等级（只读）。"""
    return s.query(
        "SELECT r.ingredient_id, r.ingredient_name, r.unit, r.current_stock, r.on_order_stock, "
        "       r.daily_usage, r.lead_time_days, r.days_cover, r.stockout_date, r.risk_level "
        "  FROM dbo.fn_stockout_risk(?) AS r "
        " ORDER BY CASE r.risk_level WHEN 'RED' THEN 0 WHEN 'YELLOW' THEN 1 "
        "          WHEN 'GREEN' THEN 2 ELSE 3 END, "
        "          r.days_cover, r.ingredient_id",
        (run_id,),
    )
