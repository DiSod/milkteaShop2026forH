#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第 16 周 · 模型评估补充：特征消融对比 + 滚动回测（walk-forward）。

只读：连接历史库 milktea_shop_history.tbl_feature_dataset，不写任何数据库表。
输出：
  weeks/week16/model-compare.txt    —— 5 个变体在同一测试集（2,610 行）上的 MAE / RMSE / WAPE
  weeks/week16/walk-forward.txt     —— 6 折滚动回测（初始训练 185 天，每折评估 30 天，共覆盖 180 天）

用法（项目根目录）：
  python -X utf8 weeks/week16/evaluate_models.py
  python -X utf8 weeks/week16/evaluate_models.py --only ablation
  python -X utf8 weeks/week16/evaluate_models.py --only walk-forward

口径与 train_predict.py 保持一致：
  * 每个商品一条 OLS 直线；预测值截断到 >= 0（与 predicted_qty 相同）；
  * 只用「该折评估开始之前」的数据训练，评估行不参与训练；
  * 朴素基线 = 前一日销量（lag_1）当预测；WAPE = Σ|预测−实际| / Σ实际。
"""

from __future__ import annotations

import argparse
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pyodbc

ROOT = Path(__file__).resolve().parents[2]
INSTANCE = r".\SQLEXPRESS"
DRIVER = "ODBC Driver 17 for SQL Server"
HISTORY_DB = "milktea_shop_history"

CURRENT_FEATURES = ["lag_1", "lag_7", "rolling_7_mean", "is_weekend", "is_holiday", "weekday_no"]
EXTENDED_FEATURES = CURRENT_FEATURES + ["lag_14", "rolling_7_std", "is_pre_holiday", "is_post_holiday"]

# 滚动回测参数
INITIAL_TRAIN_DAYS = 185
FOLD_DAYS = 30
N_FOLDS = 6

ABLATION_OUT = Path(__file__).resolve().parent / "model-compare.txt"
WALK_FORWARD_OUT = Path(__file__).resolve().parent / "walk-forward.txt"


def conn_str() -> str:
    return (
        f"DRIVER={{{DRIVER}}};SERVER={INSTANCE};DATABASE={HISTORY_DB};"
        "Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes"
    )


def load_rows() -> list[dict]:
    cols = (
        ["business_date", "product_id", "product_name", "qty_sold", "split_flag"]
        + CURRENT_FEATURES
        + ["lag_14", "rolling_7_std", "is_pre_holiday", "is_post_holiday"]
    )
    sql = "SELECT " + ", ".join(cols) + " FROM dbo.tbl_feature_dataset ORDER BY product_id, business_date"
    conn = pyodbc.connect(conn_str(), autocommit=True)
    try:
        cur = conn.cursor()
        cur.execute(sql)
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()
    return rows


def fits_all(r: dict, features: list[str]) -> bool:
    return all(r[f] is not None for f in features)


def fit_models(train_rows: list[dict], features: list[str]) -> tuple[dict, int]:
    """按商品拟合 OLS；返回 {product_id: coef} 与总训练行数。"""
    by_product: dict[int, list[dict]] = defaultdict(list)
    for r in train_rows:
        if fits_all(r, features):
            by_product[r["product_id"]].append(r)

    models: dict[int, np.ndarray] = {}
    used_rows = 0
    for pid in sorted(by_product):
        group = by_product[pid]
        if len(group) < 30:
            raise RuntimeError(f"商品 {pid} 训练样本不足：{len(group)} 行")
        X = np.array([[1.0] + [float(r[f]) for f in features] for r in group], dtype=float)
        y = np.array([float(r["qty_sold"]) for r in group], dtype=float)
        coef, *_ = np.linalg.lstsq(X, y, rcond=None)
        models[pid] = coef
        used_rows += len(group)
    return models, used_rows


def predict_rows(eval_rows: list[dict], models: dict, features: list[str]) -> list[tuple[int, float]]:
    """返回 [(实际, 预测)]；缺模型的商品直接报错（确保不悄悄漏行）。"""
    pairs: list[tuple[int, float]] = []
    for r in eval_rows:
        pid = r["product_id"]
        if pid not in models:
            raise RuntimeError(f"商品 {pid} 没有模型，无法预测 {r['business_date']}。")
        vec = np.array([1.0] + [float(r[f]) for f in features], dtype=float)
        raw = float(np.dot(models[pid], vec))
        pairs.append((int(r["qty_sold"]), max(0.0, raw)))
    return pairs


def metrics(pairs: list[tuple[int, float]]) -> dict:
    err = np.array([pred - actual for actual, pred in pairs], dtype=float)
    act = np.array([actual for actual, _ in pairs], dtype=float)
    total = float(np.sum(act))
    return {
        "rows": len(pairs),
        "total_actual": total,
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err ** 2))),
        "wape": float(np.sum(np.abs(err)) / total) if total else float("nan"),
    }


def baseline_pairs(eval_rows: list[dict]) -> list[tuple[int, float]]:
    return [(int(r["qty_sold"]), float(r["lag_1"])) for r in eval_rows]


# ---------------------------------------------------------------- ② 消融对比
def run_ablation(rows: list[dict]) -> dict:
    train_all = [r for r in rows if r["split_flag"] == "TRAIN"]
    test_rows = [r for r in rows if r["split_flag"] == "TEST"]
    if not test_rows:
        raise RuntimeError("特征表里没有 TEST 行。")

    variants = [
        ("A 朴素基线（预测 = 前一日销量 lag_1）", None),
        ("B 线性回归 · 仅 lag_1", ["lag_1"]),
        ("C 线性回归 · lag_1 + lag_7 + rolling_7_mean", ["lag_1", "lag_7", "rolling_7_mean"]),
        ("D 线性回归 · 6 特征（现行模型）", CURRENT_FEATURES),
    ]
    if all(f in rows[0] for f in EXTENDED_FEATURES):
        variants.append(("E 线性回归 · 10 特征（+lag_14 / rolling_7_std / 节前节后）", EXTENDED_FEATURES))

    results = []
    per_product: dict[str, dict[int, float]] = {}
    for name, features in variants:
        if features is None:
            pairs = baseline_pairs(test_rows)
            train_used = 0
            n_feat = 0
        else:
            models, train_used = fit_models(train_all, features)
            pairs = predict_rows(test_rows, models, features)
            n_feat = len(features)
        m = metrics(pairs)
        results.append({"name": name, "features": n_feat, "train_rows": train_used, **m})
        # 分商品 WAPE（用于比较 D vs E）
        if features is not None:
            by_prod: dict[int, list[tuple[int, float]]] = defaultdict(list)
            for r, pair in zip(test_rows, pairs):
                by_prod[r["product_id"]].append(pair)
            per_product[name[0]] = {pid: metrics(ps)["wape"] for pid, ps in by_prod.items()}

    current = next(r for r in results if r["name"].startswith("D "))
    for r in results:
        r["wape_diff_vs_current"] = r["wape"] - current["wape"]

    lines: list[str] = []
    lines.append("=== 第 16 周 · 模型消融对比（只读，历史库特征表） ===")
    lines.append(f"生成时间：{date.today().isoformat()}  （weeks/week16/evaluate_models.py）")
    lines.append(
        f"测试集：{len(test_rows):,} 行 = {len({r['product_id'] for r in test_rows})} 个商品 × "
        f"{len({r['business_date'] for r in test_rows})} 天"
        f"（{min(r['business_date'] for r in test_rows)} ~ {max(r['business_date'] for r in test_rows)}）"
    )
    lines.append(f"训练集：split_flag = TRAIN（{min(r['business_date'] for r in train_all)} ~ "
                 f"{max(r['business_date'] for r in train_all)}）；各变体因特征滞后长度不同，可用训练行数不同")
    lines.append("")
    lines.append(f"{'变体':<44}{'特征数':>6}{'训练行':>9}{'MAE':>10}{'RMSE':>9}{'WAPE':>9}{'与 D 差':>10}")
    lines.append("-" * 98)
    for r in results:
        lines.append(
            f"{r['name']:<44}{r['features']:>6}{r['train_rows']:>9,}{r['mae']:>10.3f}"
            f"{r['rmse']:>9.3f}{r['wape']:>9.4f}{r['wape_diff_vs_current']:>+10.4f}"
        )
    lines.append("")
    lines.append("注：预测值均截断到 >= 0；WAPE 越低越好；「与 D 差」= 该变体 WAPE − 现行 6 特征模型 WAPE（负值表示更好）。")
    if "E" in per_product and "D" in per_product:
        improved = sum(1 for pid in per_product["E"] if per_product["E"][pid] < per_product["D"][pid])
        worsened = sum(1 for pid in per_product["E"] if per_product["E"][pid] > per_product["D"][pid])
        lines.append(
            f"分商品对比（E vs D）：{len(per_product['E'])} 个商品中，E 的 WAPE 更低的 {improved} 个、更高的 {worsened} 个；"
            f"其余持平或无定义。"
        )
    text = "\n".join(lines) + "\n"
    ABLATION_OUT.write_text(text, encoding="utf-8", newline="\r\n")
    return {"results": results, "text": text}


# ---------------------------------------------------------------- ③ 滚动回测
def run_walk_forward(rows: list[dict]) -> dict:
    dates = sorted({r["business_date"] for r in rows})
    start, end = dates[0], dates[-1]
    total_days = (end - start).days + 1
    needed = INITIAL_TRAIN_DAYS + FOLD_DAYS * N_FOLDS
    if total_days < needed:
        raise RuntimeError(f"历史只有 {total_days} 天，不够 {needed} 天（{INITIAL_TRAIN_DAYS} + {N_FOLDS}×{FOLD_DAYS}）。")

    lines: list[str] = []
    lines.append("=== 第 16 周 · 滚动回测 walk-forward（只读，历史库特征表） ===")
    lines.append(f"生成时间：{date.today().isoformat()}  （weeks/week16/evaluate_models.py）")
    lines.append(
        f"设计：初始训练 {INITIAL_TRAIN_DAYS} 天，之后每折用「该折之前全部数据」重新训练、"
        f"评估接下来 {FOLD_DAYS} 天，共 {N_FOLDS} 折（覆盖 {FOLD_DAYS * N_FOLDS} 天）"
    )
    lines.append(f"特征：{', '.join(CURRENT_FEATURES)}（每个商品一条 OLS，预测值截断到 >= 0）")
    lines.append("")
    lines.append(f"{'折':>3}{'训练截止':>12}{'评估区间':>24}{'评估行':>8}{'MAE':>9}{'RMSE':>9}{'WAPE':>9}{'基线 WAPE':>10}")
    lines.append("-" * 88)

    all_pairs: list[tuple[int, float]] = []
    all_base: list[tuple[int, float]] = []
    folds = []
    for k in range(N_FOLDS):
        eval_start = start + timedelta(days=INITIAL_TRAIN_DAYS + k * FOLD_DAYS)
        eval_end = eval_start + timedelta(days=FOLD_DAYS - 1)
        train_rows = [r for r in rows if r["business_date"] < eval_start]
        eval_rows = [r for r in rows if eval_start <= r["business_date"] <= eval_end]
        models, _ = fit_models(train_rows, CURRENT_FEATURES)
        pairs = predict_rows(eval_rows, models, CURRENT_FEATURES)
        base = baseline_pairs(eval_rows)
        m, bm = metrics(pairs), metrics(base)
        all_pairs.extend(pairs)
        all_base.extend(base)
        folds.append({"fold": k + 1, "eval_start": eval_start, "eval_end": eval_end, **m,
                      "baseline_wape": bm["wape"]})
        last_train = max(r["business_date"] for r in train_rows)
        lines.append(
            f"{k + 1:>3}{last_train.isoformat():>12}"
            f"{eval_start.isoformat() + ' ~ ' + eval_end.isoformat():>24}"
            f"{m['rows']:>8,}{m['mae']:>9.3f}{m['rmse']:>9.3f}{m['wape']:>9.4f}{bm['wape']:>10.4f}"
        )

    overall, overall_base = metrics(all_pairs), metrics(all_base)
    lines.append("-" * 88)
    lines.append(
        f"合计（{overall['rows']:,} 行）：MAE {overall['mae']:.3f}，RMSE {overall['rmse']:.3f}，"
        f"WAPE {overall['wape']:.4f}；朴素基线 WAPE {overall_base['wape']:.4f}"
    )
    lines.append("")
    lines.append("说明：")
    lines.append(f"- 参照：第 16 周固定切分（前 275 天训练 / 后 90 天测试）的 WAPE 见 prediction-check.txt（约 0.2755）；")
    lines.append("- 滚动回测里每一折的模型只用评估开始前的数据训练，评估期不参与训练，因此没有未来信息泄漏；")
    lines.append("- 前几折训练期较短（185 天起），评估期覆盖清明、五一、端午、中秋等节假日，WAPE 逐折变化反映训练样本量变化与节日的影响。")
    text = "\n".join(lines) + "\n"
    WALK_FORWARD_OUT.write_text(text, encoding="utf-8", newline="\r\n")
    return {"folds": folds, "overall": overall, "overall_baseline": overall_base, "text": text}


def main() -> int:
    ap = argparse.ArgumentParser(description="第 16 周 模型消融对比与滚动回测（只读）")
    ap.add_argument("--only", choices=["ablation", "walk-forward"], default=None)
    args = ap.parse_args()
    rows = load_rows()
    print(f"读取特征表 {len(rows):,} 行（{len({r['product_id'] for r in rows})} 商品，"
          f"{min(r['business_date'] for r in rows)} ~ {max(r['business_date'] for r in rows)}）")
    if args.only in (None, "ablation"):
        out = run_ablation(rows)
        print(out["text"])
        print(f"已写入：{ABLATION_OUT}")
    if args.only in (None, "walk-forward"):
        out = run_walk_forward(rows)
        print(out["text"])
        print(f"已写入：{WALK_FORWARD_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
