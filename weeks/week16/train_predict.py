#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第 16 周 · 简单线性回归预测次日销量 + 原料级补货建议。

数据来源（只读）：
  milktea_shop_history.tbl_feature_dataset   第 15 周的「商品 × 日期」特征表
  （安全库存由测试期 90 天的回测缺口分位得到，不再读历史台账）
结果写入：
  milktea_shop.prediction_run / prediction_model / prediction_result / prediction_replenish
  （表结构见 project/sql/13-prediction/00-prediction-schema.sql，本脚本自动补建）

用法（项目根目录）：
  python -X utf8 weeks/week16/train_predict.py
  python -X utf8 weeks/week16/train_predict.py --simulate-failure   # 演示失败留痕

口径说明：
  * 模型：每个商品一条 OLS 直线，特征 lag_1 / lag_7 / rolling_7_mean /
    is_weekend / is_holiday / weekday_no；只用训练期（TRAIN）拟合，测试期（TEST）留出评估。
  * 预测日 = 历史库最新营业日 + 1 天；特征全部来自该日之前的数据。
  * 预测值截断到 ≥ 0，补货计算用向上取整的整数杯数。
  * 原料补货：标准配方取「中杯 M + 五分糖 S50」（与糖度无关的配方行也计入）；
    预测耗用量 = Σ 向上取整预测杯数 × 单耗；
    安全库存 = 测试期 90 天「模型低估缺口」（实际耗用 − 预测耗用，负值记 0）的 95% 分位
    （默认服务水平 95%，在 project/sql/13-prediction/05-service-level.sql 可看权衡表）；
    建议补货量 = max(0, ceil(预测耗用量 + 安全库存 − 当前库存))。
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
import time
import traceback
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pyodbc

ROOT = Path(__file__).resolve().parents[2]
INSTANCE = r".\SQLEXPRESS"
DRIVER = "ODBC Driver 17 for SQL Server"
MAIN_DB = "milktea_shop"
HISTORY_DB = "milktea_shop_history"
SCHEMA_SQL = ROOT / "project" / "sql" / "13-prediction" / "00-prediction-schema.sql"
REPLENISH_SQL = ROOT / "project" / "sql" / "13-prediction" / "03-replenish.sql"
PREVIEW_SQL = ROOT / "project" / "sql" / "13-prediction" / "06-preview-risk.sql"
REPORT_PATH = Path(__file__).resolve().parent / "prediction-check.txt"

FEATURE_NAMES = ["lag_1", "lag_7", "rolling_7_mean", "is_weekend", "is_holiday", "weekday_no"]
COEF_COLUMNS = [
    "intercept", "coef_lag_1", "coef_lag_7", "coef_rolling_7_mean",
    "coef_is_weekend", "coef_is_holiday", "coef_weekday_no",
]
MODEL_NAME = "per-product OLS simple linear regression"
FEATURE_LIST = "lag_1, lag_7, rolling_7_mean, is_weekend, is_holiday, weekday_no"
STD_CUP_CODE = "M"
STD_SUGAR_CODE = "S50"
SAFETY_SERVICE_LEVEL = 0.95  # 服务水平：安全库存覆盖测试期 95% 的「预测缺口」日
DEFAULT_LEAD_TIME_DAYS = 2  # 提前期默认值：历史库无该原料到货记录时使用

# 与 project/data/generate_seed.py 的 HOLIDAY_RANGES 一致（只用于给预测日打 is_holiday 标记）
HOLIDAY_RANGES = [
    ("2025-10-01", "2025-10-07", "国庆"),
    ("2026-01-01", "2026-01-03", "元旦"),
    ("2026-02-16", "2026-02-22", "春节"),
    ("2026-04-04", "2026-04-06", "清明"),
    ("2026-05-01", "2026-05-05", "五一"),
    ("2026-06-19", "2026-06-21", "端午"),
    ("2026-09-25", "2026-09-27", "中秋"),
    ("2026-10-01", "2026-10-07", "国庆"),
]


def conn_str(db: str) -> str:
    return (
        f"DRIVER={{{DRIVER}}};SERVER={INSTANCE};DATABASE={db};"
        "Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes"
    )


def holiday_of(d: date) -> str | None:
    iso = d.isoformat()
    for start, end, name in HOLIDAY_RANGES:
        if start <= iso <= end:
            return name
    return None


def ensure_schema() -> None:
    """幂等建表：不存在才创建，不删已有运行记录；顺带创建补货反馈对象。"""
    for script in (SCHEMA_SQL, REPLENISH_SQL, PREVIEW_SQL):
        cmd = [
            "sqlcmd", "-S", INSTANCE, "-E", "-C", "-b", "-f", "65001",
            "-d", MAIN_DB, "-i", str(script),
        ]
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if out.returncode != 0:
            raise RuntimeError(f"建表脚本失败（{script.name}）：{out.stdout}\n{out.stderr}")
        for line in out.stdout.splitlines():
            if "预测对象" in line or "预测补货" in line or "预演函数" in line:
                print(line.strip())


def load_features(conn) -> list[dict]:
    cur = conn.cursor()
    cur.execute("""
        SELECT business_date, product_id, product_code, product_name,
               weekday_no, is_weekend, is_holiday, qty_sold,
               lag_1, lag_7, rolling_7_mean, split_flag
        FROM dbo.tbl_feature_dataset
        ORDER BY product_id, business_date
    """)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def dataset_fingerprint(conn) -> int:
    cur = conn.cursor()
    cur.execute("""
        SELECT CHECKSUM_AGG(BINARY_CHECKSUM(
            product_id, business_date, qty_sold, is_weekend, is_holiday,
            lag_1, lag_7, rolling_7_mean, split_flag,
            lag_14, rolling_7_std, is_pre_holiday, is_post_holiday))
        FROM dbo.tbl_feature_dataset
    """)
    return int(cur.fetchone()[0])


def inspect_dataset(rows: list[dict], fingerprint: int) -> dict:
    """输入体检：范围、缺失、异常。返回统计字典（同时写报告）。"""
    total = len(rows)
    products = sorted({r["product_id"] for r in rows})
    dates = sorted({r["business_date"] for r in rows})
    first_date = dates[0]
    per_product = defaultdict(int)
    for r in rows:
        per_product[r["product_id"]] += 1

    train_rows = [r for r in rows if r["split_flag"] == "TRAIN"]
    test_rows = [r for r in rows if r["split_flag"] == "TEST"]
    train_max = max(r["business_date"] for r in train_rows)
    test_min = min(r["business_date"] for r in test_rows)

    nulls_after_warmup = {f: 0 for f in ("lag_1", "lag_7", "rolling_7_mean")}
    for r in rows:
        if (r["business_date"] - first_date).days >= 7:
            for f in nulls_after_warmup:
                if r[f] is None:
                    nulls_after_warmup[f] += 1

    negatives = sum(1 for r in rows if r["qty_sold"] < 0)
    bad_weekday = sum(1 for r in rows if not (1 <= int(r["weekday_no"]) <= 7))
    bad_weekend = sum(
        1 for r in rows
        if bool(r["is_weekend"]) != (int(r["weekday_no"]) >= 6)
    )
    null_temp = sum(1 for r in rows if r["lag_1"] is None or r["is_weekend"] is None)
    zeros = sum(1 for r in rows if r["qty_sold"] == 0)
    max_row = max(rows, key=lambda r: r["qty_sold"])
    holiday_rows = sum(1 for r in rows if bool(r["is_holiday"]))

    return {
        "total": total,
        "products": len(products),
        "product_ids": products,
        "dates": len(dates),
        "date_min": dates[0],
        "date_max": dates[-1],
        "per_product": per_product,
        "train_rows": len(train_rows),
        "test_rows": len(test_rows),
        "train_max": train_max,
        "test_min": test_min,
        "nulls_after_warmup": nulls_after_warmup,
        "negatives": negatives,
        "bad_weekday": bad_weekday,
        "bad_weekend": bad_weekend,
        "null_temp": null_temp,
        "zeros": zeros,
        "max_row": max_row,
        "holiday_rows": holiday_rows,
        "fingerprint": fingerprint,
    }


def fit_product_models(rows: list[dict]) -> dict:
    """每个商品拟合一条 OLS；同时给出测试集逐行预测与按商品模型系数。"""
    by_product: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        by_product[r["product_id"]].append(r)

    models: dict[int, dict] = {}
    test_records: list[dict] = []

    for product_id in sorted(by_product):
        group = sorted(by_product[product_id], key=lambda r: r["business_date"])
        train = [
            r for r in group
            if r["split_flag"] == "TRAIN" and all(r[f] is not None for f in FEATURE_NAMES)
        ]
        test = [r for r in group if r["split_flag"] == "TEST"]
        if len(train) < 30 or not test:
            raise RuntimeError(f"商品 {product_id} 训练样本不足：{len(train)} 行")
        X = np.array(
            [[1.0] + [float(r[f]) for f in FEATURE_NAMES] for r in train], dtype=float
        )
        y = np.array([float(r["qty_sold"]) for r in train], dtype=float)
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        if not np.all(np.isfinite(coef)):
            raise RuntimeError(f"商品 {product_id} 回归系数异常（非有限值）")

        product_errors = []
        product_actuals = []
        for r in test:
            feature_vec = [1.0] + [float(r[f]) for f in FEATURE_NAMES]
            raw = float(np.dot(coef, feature_vec))
            pred = max(0.0, raw)
            ceil_qty = int(math.ceil(round(pred, 6)))
            actual = int(r["qty_sold"])
            error = pred - actual
            product_errors.append(error)
            product_actuals.append(actual)
            test_records.append({
                "product_id": product_id,
                "product_name": r["product_name"],
                "predict_date": r["business_date"],
                "predicted_qty_raw": raw,
                "predicted_qty": pred,
                "predicted_qty_ceil": ceil_qty,
                "actual_qty": actual,
                "error_qty": error,
                "lag_1": int(r["lag_1"]),
            })
        pe = np.array(product_errors, dtype=float)
        pa = np.array(product_actuals, dtype=float)
        models[product_id] = {
            "product_id": product_id,
            "product_name": group[0]["product_name"],
            "coef": coef,
            "train_rows": len(train),
            "test_rows": len(test),
            "mae_test": float(np.mean(np.abs(pe))),
            "wape_test": float(np.sum(np.abs(pe)) / np.sum(pa)) if np.sum(pa) > 0 else None,
        }

    return {"models": models, "test_records": test_records}


def compute_overall_metrics(test_records: list[dict]) -> dict:
    err = np.array([r["error_qty"] for r in test_records], dtype=float)
    act = np.array([r["actual_qty"] for r in test_records], dtype=float)
    naive_err = np.array(
        [r["lag_1"] - r["actual_qty"] for r in test_records], dtype=float
    )
    total_actual = float(np.sum(act))
    return {
        "rows": len(test_records),
        "total_actual": total_actual,
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "wape": float(np.sum(np.abs(err)) / total_actual) if total_actual else None,
        "baseline_mae": float(np.mean(np.abs(naive_err))),
        "baseline_rmse": float(np.sqrt(np.mean(naive_err ** 2))),
        "baseline_wape": float(np.sum(np.abs(naive_err)) / total_actual) if total_actual else None,
    }


def forecast_next_day(rows: list[dict], models: dict) -> tuple[list[dict], date, str | None]:
    """按最新营业日的 lag_1/lag_7/rolling_7_mean 预测次日销量。"""
    by_product: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        by_product[r["product_id"]].append(r)

    last_date = max(r["business_date"] for r in rows)
    predict_date = last_date + timedelta(days=1)
    weekday_no = predict_date.isoweekday()          # 1=周一 … 7=周日
    is_weekend = 1 if weekday_no >= 6 else 0
    holiday_name = holiday_of(predict_date)
    is_holiday = 1 if holiday_name else 0

    forecast: list[dict] = []
    for product_id in sorted(by_product):
        group = sorted(by_product[product_id], key=lambda r: r["business_date"])
        qmap = {r["business_date"]: int(r["qty_sold"]) for r in group}
        lag_1 = qmap[last_date]
        lag_7 = qmap[last_date - timedelta(days=6)]     # 预测日 - 7 = last_date - 6
        rolling = sum(
            qmap[last_date - timedelta(days=i)] for i in range(0, 7)
        ) / 7.0
        feature_vec = [1.0, float(lag_1), float(lag_7), float(rolling),
                       float(is_weekend), float(is_holiday), float(weekday_no)]
        coef = models[product_id]["coef"]
        raw = float(np.dot(coef, feature_vec))
        pred = max(0.0, raw)
        forecast.append({
            "product_id": product_id,
            "product_name": group[0]["product_name"],
            "predict_date": predict_date,
            "raw": raw,
            "predicted_qty": pred,
            "predicted_qty_ceil": int(math.ceil(round(pred, 6))),
            "lag_1": lag_1,
            "lag_7": lag_7,
            "rolling_7_mean": rolling,
        })
    return forecast, predict_date, holiday_name


def load_recipe_usage(main_conn) -> dict[tuple[int, int], float]:
    """标准配方（中杯 M + 五分糖 S50）的每商品每原料单耗。"""
    cur = main_conn.cursor()
    cur.execute("""
        SELECT r.product_id, r.ingredient_id, SUM(r.qty) AS qty_per_cup
        FROM dbo.tbl_recipe r
        WHERE r.cup_spec_id = (
                  SELECT spec_option_id FROM dbo.tbl_spec_option
                  WHERE spec_type = 'CUP' AND spec_code = ?)
          AND (r.sugar_spec_id IS NULL
               OR r.sugar_spec_id = (
                  SELECT spec_option_id FROM dbo.tbl_spec_option
                  WHERE spec_type = 'SUGAR' AND spec_code = ?))
        GROUP BY r.product_id, r.ingredient_id
    """, STD_CUP_CODE, STD_SUGAR_CODE)
    usage: dict[tuple[int, int], float] = defaultdict(float)
    for product_id, ingredient_id, qty_per_cup in cur.fetchall():
        usage[(int(product_id), int(ingredient_id))] += float(qty_per_cup)
    return dict(usage)


def compute_safety_stock(test_records, recipe_usage,
                         service_level: float = SAFETY_SERVICE_LEVEL) -> dict[int, float]:
    """服务水平驱动的安全库存：测试期「模型低估缺口」的经验分位。

    对每个测试日 d 和每种原料 i：
        shortfall_i(d) = max(0, Σ_p 单耗[p,i] × (实际销量_p(d) − 预测销量_p(d)))
    安全库存_i = shortfall_i 在测试期 90 天序列上的 service_level 分位
    （np.percentile 默认线性插值，与 SQL PERCENTILE_CONT 口径一致）。
    直观解释：按此安全库存备货，测试期内约 95% 的日子不会因模型低估而缺料。
    """
    per_day: dict[int, dict] = defaultdict(lambda: defaultdict(float))
    recipe_by_product: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for (pid, iid), qty_per_cup in recipe_usage.items():
        recipe_by_product[int(pid)].append((int(iid), float(qty_per_cup)))

    for r in test_records:
        # 与落库口径一致：prediction_result.predicted_qty 存 4 位小数
        gap = float(r["actual_qty"]) - round(float(r["predicted_qty"]), 4)
        for iid, qty_per_cup in recipe_by_product.get(int(r["product_id"]), ()):
            per_day[iid][r["predict_date"]] += qty_per_cup * gap

    dates = sorted({r["predict_date"] for r in test_records})
    if not dates:
        return {}
    ingredient_ids = sorted({int(iid) for (_, iid) in recipe_usage})
    safety: dict[int, float] = {}
    for iid in ingredient_ids:
        series = [max(0.0, per_day[iid].get(d, 0.0)) for d in dates]
        value = float(np.percentile(series, service_level * 100.0))
        safety[iid] = round(max(0.0, value), 3)
    return safety


def load_ingredients(main_conn) -> list[dict]:
    cur = main_conn.cursor()
    cur.execute("""
        SELECT ingredient_id, ingredient_code, ingredient_name, unit, spec, qty_on_hand, is_active
        FROM dbo.tbl_ingredient
        ORDER BY ingredient_id
    """)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def parse_moq(spec, unit) -> float:
    """从包装规格（如 '500g/袋'、'2.5kg/桶'、'100个/箱'、'5L/袋'）解析起订量，
    换算到原料的计量单位；无法解析（'散装'、'自制'、'桶装' 等）时按 1 计。
    糖浆类（原料单位为 ml、规格写 kg）按 1kg ≈ 1000ml 近似换算。"""
    if not spec or not unit:
        return 1.0
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([A-Za-z\u4e00-\u9fa5]+)?\s*/", str(spec))
    if not m:
        return 1.0
    number = float(m.group(1))
    u = (m.group(2) or "").strip().lower()
    target = str(unit).strip().lower()
    if target == "g":
        factor = {"g": 1.0, "kg": 1000.0, "mg": 0.001}.get(u)
    elif target == "ml":
        factor = {"ml": 1.0, "l": 1000.0, "kg": 1000.0, "g": 1.0}.get(u)
    elif target in ("个", "根", "张", "包", "袋", "盒", "瓶", "罐"):
        factor = 1.0 if u == target else None
    else:
        factor = None
    if factor is None:
        return 1.0
    value = round(number * factor, 3)
    return value if value > 0 else 1.0


def load_lead_times(hist_conn) -> dict[int, int]:
    """提前期（天）：历史库已到货采购单「下单→到货」平均间隔向上取整，限 1~30 天。"""
    cur = hist_conn.cursor()
    cur.execute("""
        SELECT d.ingredient_id,
               CEILING(AVG(CAST(DATEDIFF(day, o.order_date, o.arrival_date) AS FLOAT))) AS lead_days
        FROM dbo.tbl_purchase_order AS o
        JOIN dbo.tbl_purchase_order_detail AS d ON d.purchase_order_id = o.purchase_order_id
        WHERE o.arrival_date IS NOT NULL
        GROUP BY d.ingredient_id
    """)
    result: dict[int, int] = {}
    for iid, lead_days in cur.fetchall():
        if lead_days is None:
            continue
        result[int(iid)] = min(30, max(1, int(lead_days)))
    return result


def load_on_order(main_conn) -> dict[int, float]:
    """在途量：主库未收货采购余量 = qty_ordered − qty_received（非 ACCEPTED/CANCELLED 且有余量）。"""
    cur = main_conn.cursor()
    cur.execute("""
        SELECT d.ingredient_id, SUM(d.qty_ordered - d.qty_received) AS on_order
        FROM dbo.tbl_purchase_order AS o
        JOIN dbo.tbl_purchase_order_detail AS d ON d.purchase_order_id = o.purchase_order_id
        WHERE o.order_status NOT IN ('ACCEPTED', 'CANCELLED')
          AND d.qty_ordered > d.qty_received
        GROUP BY d.ingredient_id
    """)
    return {int(iid): round(float(qty), 3) for iid, qty in cur.fetchall()}


def compute_replenish(forecast, recipe_usage, safety_usage, ingredients,
                      lead_times=None, on_order=None) -> list[dict]:
    """目标库存法补货建议：
    目标库存 = 预测耗用 × (提前期 + 1) + 安全库存；
    缺口 = 目标库存 − 当前库存 − 在途量；缺口 > 0 时按起订量向上取整，否则 0。"""
    lead_times = lead_times or {}
    on_order = on_order or {}
    usage = defaultdict(float)
    for item in forecast:
        pid = item["product_id"]
        ceil_cups = item["predicted_qty_ceil"]
        for (rp, ri), qty_per_cup in recipe_usage.items():
            if rp == pid:
                usage[ri] += ceil_cups * qty_per_cup

    rows = []
    for ing in ingredients:
        iid = int(ing["ingredient_id"])
        predicted_usage = round(usage.get(iid, 0.0), 3)
        safety = round(safety_usage.get(iid, 0.0), 3)
        current = round(float(ing["qty_on_hand"]), 3)
        lead_days = int(lead_times.get(iid, DEFAULT_LEAD_TIME_DAYS))
        on_order_qty = round(float(on_order.get(iid, 0.0)), 3)
        moq = parse_moq(ing.get("spec"), ing["unit"])
        target = round(predicted_usage * (lead_days + 1), 3) + safety
        needed = target - current - on_order_qty
        if needed <= 0:
            suggested = 0.0
        else:
            suggested = float(math.ceil(round(needed / moq, 9)) * moq)
        rows.append({
            "ingredient_id": iid,
            "ingredient_code": ing["ingredient_code"],
            "ingredient_name": ing["ingredient_name"],
            "unit": ing["unit"],
            "spec": ing.get("spec"),
            "predicted_usage": predicted_usage,
            "safety_stock": safety,
            "current_stock": current,
            "lead_time_days": lead_days,
            "on_order_stock": on_order_qty,
            "moq": moq,
            "target_stock": round(target, 3),
            "suggested_qty": round(suggested, 3),
        })
    return rows


def write_success(main_conn, run_meta, models, test_records, forecast, replenish) -> int:
    """成功写入：单事务（运行记录 + 模型 + 结果 + 补货建议）。"""
    cur = main_conn.cursor()
    try:
        cur.execute("""
            INSERT INTO dbo.prediction_run (
                predict_date, train_start_date, train_end_date, test_start_date, test_end_date,
                data_version, model_name, feature_list, safety_stock_note, status, message,
                train_rows, test_rows, mae_test, rmse_test, wape_test, baseline_wape
            )
            OUTPUT INSERTED.run_id
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            run_meta["predict_date"], run_meta["train_start_date"],
            run_meta["train_end_date"], run_meta["test_start_date"],
            run_meta["test_end_date"], run_meta["data_version"],
            MODEL_NAME, FEATURE_LIST, run_meta["safety_stock_note"], "SUCCESS",
            run_meta["message"], run_meta["train_rows"], run_meta["test_rows"],
            run_meta["mae"], run_meta["rmse"], run_meta["wape"], run_meta["baseline_wape"],
        ))
        run_id = int(cur.fetchone()[0])

        result_rows = []
        for r in test_records:
            result_rows.append((
                run_id, "TEST", r["product_id"], r["predict_date"],
                round(r["predicted_qty_raw"], 4), round(r["predicted_qty"], 4),
                r["predicted_qty_ceil"], r["actual_qty"], round(r["error_qty"], 4),
            ))
        for r in forecast:
            result_rows.append((
                run_id, "FORECAST", r["product_id"], r["predict_date"],
                round(r["raw"], 4), round(r["predicted_qty"], 4),
                r["predicted_qty_ceil"], None, None,
            ))
        cur.executemany("""
            INSERT INTO dbo.prediction_result (
                run_id, result_scope, product_id, predict_date,
                predicted_qty_raw, predicted_qty, predicted_qty_ceil, actual_qty, error_qty
            ) VALUES (?,?,?,?,?,?,?,?,?)
        """, result_rows)

        model_rows = []
        for pid in sorted(models):
            m = models[pid]
            coef = m["coef"]
            model_rows.append((
                run_id, pid,
                round(float(coef[0]), 6), round(float(coef[1]), 6), round(float(coef[2]), 6),
                round(float(coef[3]), 6), round(float(coef[4]), 6), round(float(coef[5]), 6),
                round(float(coef[6]), 6),
                m["train_rows"], m["test_rows"],
                round(m["mae_test"], 4),
                round(m["wape_test"], 4) if m["wape_test"] is not None else None,
            ))
        cur.executemany("""
            INSERT INTO dbo.prediction_model (
                run_id, product_id, intercept, coef_lag_1, coef_lag_7, coef_rolling_7_mean,
                coef_is_weekend, coef_is_holiday, coef_weekday_no,
                train_rows, test_rows, mae_test, wape_test
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, model_rows)

        replenish_rows = [(
            run_id, r["ingredient_id"],
            round(r["predicted_usage"], 3), round(r["safety_stock"], 3),
            round(r["current_stock"], 3), round(r["suggested_qty"], 3),
            int(r["lead_time_days"]), round(r["on_order_stock"], 3),
            round(r["moq"], 3), round(r["target_stock"], 3),
        ) for r in replenish]
        cur.executemany("""
            INSERT INTO dbo.prediction_replenish (
                run_id, ingredient_id, predicted_usage, safety_stock, current_stock, suggested_qty,
                lead_time_days, on_order_stock, moq, target_stock
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """, replenish_rows)

        main_conn.commit()
        return run_id
    except Exception:
        main_conn.rollback()
        raise


def fmt(x, nd=2) -> str:
    return "—" if x is None else f"{x:,.{nd}f}"


def build_report(sections: list[str]) -> str:
    return "\n".join(sections) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="第 16 周：简单线性回归预测次日销量 + 补货建议")
    parser.add_argument("--simulate-failure", action="store_true",
                        help="演示用：在训练前抛异常，验证失败运行记录（status=FAILED）能留痕")
    args = parser.parse_args()

    started = time.time()
    ensure_schema()

    hist = pyodbc.connect(conn_str(HISTORY_DB), autocommit=True)
    main_conn = pyodbc.connect(conn_str(MAIN_DB), autocommit=False)
    run_meta = {
        "predict_date": None, "train_start_date": None, "train_end_date": None,
        "test_start_date": None, "test_end_date": None,
        "data_version": "milktea_shop_history.tbl_feature_dataset",
        "safety_stock_note": (
            f"安全库存 = 测试期 {SAFETY_SERVICE_LEVEL:.0%} 服务水平：模型低估缺口"
            "（实际耗用 − 预测耗用，负值记 0）的 90 天经验分位；"
            "补货 = 目标库存法：目标 = 预测耗用 × (提前期 + 1) + 安全库存，扣在库与在途，按包装起订量向上取整"
        ),
    }
    try:
        rows = load_features(hist)
        fingerprint = dataset_fingerprint(hist)
        info = inspect_dataset(rows, fingerprint)
        run_meta.update({
            "train_start_date": info["date_min"],
            "train_end_date": info["train_max"],
            "test_start_date": info["test_min"],
            "test_end_date": info["date_max"],
            "predict_date": info["date_max"] + timedelta(days=1),
            "data_version": (
                f"milktea_shop_history.tbl_feature_dataset | "
                f"{info['date_min']}~{info['date_max']} | {info['total']:,} 行 | "
                f"checksum={fingerprint}"
            ),
        })
        if args.simulate_failure:
            raise RuntimeError("演示：模拟模型训练异常（--simulate-failure）")

        fit = fit_product_models(rows)
        models = fit["models"]
        test_records = fit["test_records"]
        overall = compute_overall_metrics(test_records)
        forecast, predict_date, holiday_name = forecast_next_day(rows, models)
        last_date = info["date_max"]
        recipe_usage = load_recipe_usage(main_conn)
        safety_usage = compute_safety_stock(test_records, recipe_usage)
        ingredients = load_ingredients(main_conn)
        lead_times = load_lead_times(hist)
        on_order = load_on_order(main_conn)
        replenish = compute_replenish(forecast, recipe_usage, safety_usage, ingredients,
                                      lead_times, on_order)

        run_meta.update({
            "predict_date": predict_date,
            "train_rows": sum(m["train_rows"] for m in models.values()),
            "test_rows": overall["rows"],
            "mae": round(overall["mae"], 4),
            "rmse": round(overall["rmse"], 4),
            "wape": round(overall["wape"], 4) if overall["wape"] is not None else None,
            "baseline_wape": (
                round(overall["baseline_wape"], 4)
                if overall["baseline_wape"] is not None else None
            ),
            "message": (
                f"成功：29 商品回归；测试集 {overall['rows']} 行；"
                f"WAPE={overall['wape']:.4f} vs 基线 {overall['baseline_wape']:.4f}"
                if overall["wape"] is not None and overall["baseline_wape"] is not None
                else "成功"
            ),
        })

        run_id = write_success(main_conn, run_meta, models, test_records, forecast, replenish)

        # ---- 写回核对 ----
        cur = main_conn.cursor()
        cur.execute("""
            SELECT
              (SELECT COUNT(*) FROM dbo.prediction_result WHERE run_id = ? AND result_scope = 'TEST'),
              (SELECT COUNT(*) FROM dbo.prediction_result WHERE run_id = ? AND result_scope = 'FORECAST'),
              (SELECT COUNT(*) FROM dbo.prediction_model WHERE run_id = ?),
              (SELECT COUNT(*) FROM dbo.prediction_replenish WHERE run_id = ?),
              (SELECT COUNT(*) FROM dbo.prediction_run WHERE run_id = ?),
              (SELECT COUNT(*) FROM dbo.prediction_run)
        """, run_id, run_id, run_id, run_id, run_id)
        c_test, c_fcst, c_model, c_repl, c_run, c_all_runs = [int(v) for v in cur.fetchone()]

        cur.execute("""
            SELECT COUNT(*) FROM dbo.prediction_replenish
            WHERE run_id = ?
              AND (
                    ABS(target_stock - (CAST(ROUND(predicted_usage * (lead_time_days + 1), 3) AS DECIMAL(12,3))
                                        + safety_stock)) > 0.001
                 OR suggested_qty <> CAST(CASE
                        WHEN target_stock - current_stock - on_order_stock <= 0 THEN 0
                        ELSE CEILING((target_stock - current_stock - on_order_stock) / moq) * moq
                    END AS DECIMAL(12,3))
              )
        """, run_id)
        repl_bad = int(cur.fetchone()[0])

        cur.execute("""
            SELECT COUNT(*) FROM dbo.prediction_result
            WHERE run_id = ? AND predicted_qty < 0
        """, run_id)
        neg_bad = int(cur.fetchone()[0])

        cur.execute("""
            SELECT COUNT(*) FROM dbo.prediction_result
            WHERE run_id = ? AND result_scope = 'FORECAST' AND predict_date <> ?
        """, run_id, predict_date)
        date_bad = int(cur.fetchone()[0])

        cur.execute("""
            SELECT COUNT(DISTINCT product_id) FROM dbo.prediction_result
            WHERE run_id = ? AND result_scope = 'FORECAST'
        """, run_id)
        fcst_products = int(cur.fetchone()[0])

        # ---- 报告 ----
        L: list[str] = []
        L.append("第 16 周 · 简单线性回归预测次日销量 —— 运行检查结果")
        L.append("=" * 68)
        L.append(f"生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
        L.append("脚本：weeks/week16/train_predict.py")
        L.append(f"模型：{MODEL_NAME}（每个商品一条直线，OLS）")
        L.append(f"特征：{FEATURE_LIST}")
        L.append(f"运行编号：run_id={run_id}  状态=SUCCESS  预测目标日={predict_date}")
        L.append("")

        L.append("一、输入数据体检（来源 milktea_shop_history.tbl_feature_dataset）")
        L.append(f"  行数 {info['total']:,} / 商品 {info['products']} 个 / 日期 "
                 f"{info['date_min']} ~ {info['date_max']}（{info['dates']} 天）")
        L.append(f"  split：TRAIN {info['train_rows']:,} 行（每商品 {models[info['product_ids'][0]]['train_rows']} 行参与训练）"
                 f" / TEST {info['test_rows']:,} 行")
        L.append(f"  划分边界：TRAIN 最大日 {info['train_max']} < TEST 最小日 {info['test_min']}（按时间留出，不打乱）")
        L.append(f"  数据版本指纹：CHECKSUM_AGG = {info['fingerprint']}")
        L.append(f"  缺失：qty_sold NULL = 0；冷启动前 7 天之后的 NULL：lag_1={info['nulls_after_warmup']['lag_1']}"
                 f" / lag_7={info['nulls_after_warmup']['lag_7']}"
                 f" / rolling_7_mean={info['nulls_after_warmup']['rolling_7_mean']}")
        L.append(f"  异常：负销量 {info['negatives']} 行；weekday_no 越界 {info['bad_weekday']} 行；"
                 f"周末标记与星期不一致 {info['bad_weekend']} 行")
        L.append(f"  零销量行 {info['zeros']:,} 行；节假日行 {info['holiday_rows']:,} 行")
        mr = info["max_row"]
        L.append(f"  最大单日单商品销量：{mr['product_name']}（{mr['product_code']}）"
                 f" @ {mr['business_date']} = {mr['qty_sold']} 杯")
        L.append("")

        L.append("二、测试集评估（2026-07-03 ~ 2026-09-30，每商品 90 天，共 "
                 f"{overall['rows']:,} 行）")
        L.append("  指标        本模型        朴素基线（前一日销量当预测）")
        L.append(f"  MAE        {overall['mae']:8.3f}      {overall['baseline_mae']:8.3f}")
        L.append(f"  RMSE       {overall['rmse']:8.3f}      {overall['baseline_rmse']:8.3f}")
        L.append(f"  WAPE       {overall['wape']:8.4f}      {overall['baseline_wape']:8.4f}")
        L.append(f"  测试集实际总销量 {overall['total_actual']:,.0f} 杯")
        L.append("    WAPE = Σ|预测−实际| / Σ实际（不遇零除，比 MAPE 稳）")
        L.append("")

        ranked = sorted(
            (m for m in models.values() if m["wape_test"] is not None),
            key=lambda m: m["wape_test"],
        )
        L.append("  按商品 WAPE（越低越好）摘录：")
        L.append("  最好 5 个：")
        for m in ranked[:5]:
            L.append(f"    {m['product_name']:12s} MAE={m['mae_test']:6.2f}  WAPE={m['wape_test']:.4f}")
        L.append("  最差 5 个：")
        for m in ranked[-5:]:
            L.append(f"    {m['product_name']:12s} MAE={m['mae_test']:6.2f}  WAPE={m['wape_test']:.4f}")
        L.append("")

        L.append(f"三、次日预测（{predict_date} {holiday_name or '工作日'}"
                 f" {'、'.join('一二三四五六日'[predict_date.isoweekday() - 1])}）—— "
                 f"{len(forecast)} 个在售商品")
        fcst_cups = sum(r["predicted_qty_ceil"] for r in forecast)
        L.append(f"  预测杯数（截断≥0，RAW 可能为负）合计：{fcst_cups} 杯（向上取整后）")
        L.append("  商品                    lag_1  lag_7  rolling7  原始预测  截断预测  整数杯")
        for r in sorted(forecast, key=lambda x: -x["predicted_qty"])[:10]:
            L.append(f"  {r['product_name']:20s} {r['lag_1']:6d} {r['lag_7']:6d} "
                     f"{r['rolling_7_mean']:8.2f} {r['raw']:9.3f} {r['predicted_qty']:9.3f} "
                     f"{r['predicted_qty_ceil']:6d}")
        L.append("  （全量 29 行见 prediction_result.result_scope='FORECAST'）")
        L.append("")

        L.append("四、补货建议（60 种原料；目标库存法：目标 = 预测耗用 × (提前期 + 1) + 安全库存，"
                 "扣在库与在途，按包装起订量向上取整；"
                 f"安全库存 = 测试期 90 天模型低估缺口的 {SAFETY_SERVICE_LEVEL:.0%} 分位）")
        repl_pos = [r for r in replenish if r["suggested_qty"] > 0]
        L.append(f"  需补货原料 {len(repl_pos)} 种 / 库存充足 {len(replenish) - len(repl_pos)} 种")
        L.append("  原料                     提前期  预测耗用   安全库存   当前库存     在途量     目标库存   起订量   建议补货")
        for r in sorted(replenish, key=lambda x: -x["suggested_qty"])[:15]:
            L.append(f"  {r['ingredient_name']:22s} {r['lead_time_days']:5d} "
                     f"{r['predicted_usage']:10.3f} {r['safety_stock']:11.3f} "
                     f"{r['current_stock']:11.3f} {r['on_order_stock']:11.3f} "
                     f"{r['target_stock']:11.3f} {r['moq']:8.0f} {r['suggested_qty']:10.0f}")
        L.append("  （全量 60 行见 prediction_replenish：lead_time_days / on_order_stock / moq / target_stock）")
        L.append("")

        L.append("五、写回核对")
        L.append(f"  本次 run_id={run_id}：prediction_result TEST={c_test:,} 行 / FORECAST={c_fcst} 行；"
                 f"prediction_model={c_model} 行；prediction_replenish={c_repl} 行")
        L.append(f"  prediction_run 全表运行记录累计 {c_all_runs} 条（含历史与失败记录，重跑不覆盖）")
        L.append(f"  不变量：FORECAST 商品数 {fcst_products}/29；预测日不一致 {date_bad} 行；"
                 f"负预测 {neg_bad} 行；补货公式偏差 {repl_bad} 行")
        L.append("")

        L.append("六、复算命令（项目根目录）")
        L.append("  python -X utf8 weeks/week16/train_predict.py")
        L.append("  sqlcmd -S '.\\SQLEXPRESS' -E -C -b -f 65001 -d milktea_shop -W -Q "
                 "\"SELECT run_id, status, predict_date, mae_test, wape_test, baseline_wape FROM dbo.prediction_run ORDER BY run_id\"")
        L.append("  sqlcmd -S '.\\SQLEXPRESS' -E -C -b -f 65001 -d milktea_shop -W -Q "
                 "\"SELECT TOP 10 * FROM dbo.prediction_replenish WHERE run_id = "
                 f"{run_id} ORDER BY suggested_qty DESC\"")
        L.append("")
        L.append(f"耗时 {time.time() - started:.2f} 秒。")

        REPORT_PATH.write_text(build_report(L), encoding="utf-8")
        print(f"成功：run_id={run_id}，报告已写 {REPORT_PATH}")
        print(f"  TEST 行 {c_test:,}，FORECAST 行 {c_fcst}，模型 {c_model}，补货 {c_repl}")
        print(f"  MAE={overall['mae']:.3f} RMSE={overall['rmse']:.3f} "
              f"WAPE={overall['wape']:.4f}（基线 {overall['baseline_wape']:.4f}）")
        print(f"  次日 {predict_date} 预测 {fcst_cups} 杯；需补货原料 {len(repl_pos)} 种")
        return 0
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        if run_meta["predict_date"] is None:
            # 连数据都没读到：用占位日期保证失败记录也能落库（CHECK 约束仍成立）
            run_meta.update({
                "train_start_date": date(2000, 1, 1), "train_end_date": date(2000, 1, 1),
                "test_start_date": date(2000, 1, 1), "test_end_date": date(2000, 1, 1),
                "predict_date": date(2001, 1, 1),
            })
        try:
            cur = main_conn.cursor()
            cur.execute("""
                INSERT INTO dbo.prediction_run (
                    predict_date, train_start_date, train_end_date, test_start_date, test_end_date,
                    data_version, model_name, feature_list, safety_stock_note, status, message
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (
                run_meta["predict_date"], run_meta["train_start_date"],
                run_meta["train_end_date"], run_meta["test_start_date"],
                run_meta["test_end_date"], run_meta["data_version"],
                MODEL_NAME, FEATURE_LIST, run_meta["safety_stock_note"],
                "FAILED", msg[:400],
            ))
            main_conn.commit()
            print(f"失败已记录：prediction_run.status=FAILED，message={msg[:200]}")
        except Exception as inner:
            print(f"失败记录也写入失败：{inner}", file=sys.stderr)
        print(traceback.format_exc(), file=sys.stderr)
        return 1
    finally:
        hist.close()
        main_conn.close()


if __name__ == "__main__":
    sys.exit(main())
