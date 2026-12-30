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
