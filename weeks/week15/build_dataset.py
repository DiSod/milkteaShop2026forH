#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第 15 周 · 销量数据集构造：一键重跑脚本。

步骤：
  1. 用 project/data/generate_seed.py --realism 生成 365 天历史种子
     （2025-10-01 ~ 2026-09-30，覆盖全部 7 类法定节日），输出 SQL + 原始 CSV；
     真实化分布档：连续时段分布、商品长尾偏好与季节、1000 名会员渐进注册、
     日销量波动 σ≈12% + 缓慢增长 + 周五小高峰、每月发券与积分兑换；
     默认档（主库 7 天演示数据）不传 --realism，输出保持原样；
  2. 在独立数据库 milktea_shop_history 中装载 18 表结构 + 365 天数据
     （**不动主库 milktea_shop**，v1.0/v2.0 的 7 天基准与回归快照保持原样）；
  3. 执行 project/sql/12-dataset/feature_dataset.sql，生成 dbo.tbl_feature_dataset
     （一商品一天一行、无销售日补 0、节假日/周末标记、滞后特征、时间顺序划分）；
  4. 导出三份 CSV：feature_dataset.csv / train.csv / test.csv；
  5. 运行质量检查，写出 quality-check.txt；任何一项 FAIL 退出码 1。

用法（在项目根目录下）：
  python weeks/week15/build_dataset.py
  python weeks/week15/build_dataset.py --reuse-raw   # 复用已生成的历史种子
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pyodbc

ROOT = Path(__file__).resolve().parents[2]
SQLCMD = "sqlcmd"
INSTANCE = r".\SQLEXPRESS"
DRIVER = "ODBC Driver 17 for SQL Server"

SCHEMA_SCRIPTS = [
    "project/sql/01-schema/create-tables.sql",
    "project/sql/02-constraints/constraints.sql",
    "project/sql/03-indexes/indexes.sql",
]
FEATURE_SQL = "project/sql/12-dataset/feature_dataset.sql"

COLS = [
    "business_date", "product_id", "product_code", "product_name", "category_id",
    "weekday_no", "is_weekend", "is_holiday", "holiday_name",
    "qty_sold", "order_count", "subtotal_amount",
    "lag_1", "lag_7", "rolling_7_mean", "lag_14", "rolling_7_std",
    "is_pre_holiday", "is_post_holiday", "split_flag",
]


def conn_str(database: str) -> str:
    return (
        f"DRIVER={{{DRIVER}}};SERVER={INSTANCE};DATABASE={database};"
        "Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes"
    )


def run_child(cmd, log_path: Path | None = None) -> int:
    """执行外部命令；大输出写日志文件，只回显末尾几行。"""
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "w", encoding="utf-8", errors="replace") as log:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
        tail = ""
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            tail = "\n".join(lines[-4:])
        except OSError:
            pass
        if tail:
            print("   " + tail.replace("\n", "\n   "))
        return proc.returncode
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.stdout.strip():
        print("   " + proc.stdout.strip().replace("\n", "\n   "))
    if proc.returncode != 0 and proc.stderr.strip():
        print("   [stderr] " + proc.stderr.strip())
    return proc.returncode


def batch_split(text: str) -> list[str]:
    """按独立成行的 GO 切批（sqlcmd 批分隔）。"""
    batches, cur = [], []
    for line in text.splitlines():
        if line.strip().upper() == "GO":
            if any(x.strip() for x in cur):
                batches.append("\n".join(cur))
            cur = []
        else:
            cur.append(line)
    if any(x.strip() for x in cur):
        batches.append("\n".join(cur))
    return batches


def generate_seed(start: str, days: int, seed: int, raw_dir: Path) -> Path:
    """调用 generate_seed.py 生成 365 天历史种子。"""
    seed_sql = raw_dir / "seed_history.sql"
    print(f"[1/5] 生成 {days} 天历史种子（{start} 起，seed={seed}） ...")
    t0 = time.time()
    code = run_child([
        sys.executable, "-X", "utf8", str(ROOT / "project/data/generate_seed.py"),
        "--days", str(days), "--start-date", start, "--seed", str(seed),
        "--output-dir", str(raw_dir), "--export-sql", "--sql-output", str(seed_sql),
        "--realism",
    ], log_path=raw_dir / "generate-seed.log")
    if code != 0:
        raise SystemExit(f"生成种子失败，见 {raw_dir / 'generate-seed.log'}")
    print(f"   种子 SQL: {seed_sql} ({seed_sql.stat().st_size / 1024 / 1024:.1f} MB)，耗时 {time.time() - t0:.0f}s")
    return seed_sql


def build_history_db(db: str, seed_sql: Path, log_dir: Path):
    """重建独立历史库：建库 → 18 表结构/约束/索引 → 装载 365 天种子。"""
    print(f"[2/5] 重建历史库 {db} ...")
    cn = pyodbc.connect(conn_str("master"), autocommit=True)
    try:
        cur = cn.cursor()
        cur.execute(
            "IF DB_ID(N'%s') IS NOT NULL BEGIN "
            "ALTER DATABASE [%s] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
            "DROP DATABASE [%s]; END" % (db, db, db)
        )
        cur.execute(f"CREATE DATABASE [{db}] COLLATE Chinese_PRC_CI_AS")
        cur.execute(f"ALTER DATABASE [{db}] SET COMPATIBILITY_LEVEL = 160")
        cur.execute(f"ALTER DATABASE [{db}] SET RECOVERY SIMPLE")
        cur.execute(f"ALTER DATABASE [{db}] SET AUTO_SHRINK OFF")
        cur.close()
    finally:
        cn.close()

    tmp_dir = log_dir / "batches"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for rel in SCHEMA_SCRIPTS:
        src = ROOT / rel
        text = src.read_bytes().decode("utf-8-sig").replace("USE milktea_shop;", f"USE [{db}];")
        out = tmp_dir / (src.name + ".history")
        out.write_bytes(("\n".join(batch_split(text)) + "\n").replace("\n", "\r\n").encode("utf-8"))
        print(f"   执行 {rel} ...")
        code = run_child([SQLCMD, "-S", INSTANCE, "-E", "-C", "-b", "-f", "65001",
                          "-d", db, "-i", str(out)], log_path=log_dir / (src.stem + ".log"))
        if code != 0:
            raise SystemExit(f"执行 {rel} 失败，见 {log_dir / (src.stem + '.log')}")

    # 种子：只把 USE 行换成历史库（种子本身无 DELETE，靠新库空表）
    seed_text = seed_sql.read_bytes().decode("utf-8-sig").replace("USE milktea_shop;", f"USE [{db}];")
    seed_tmp = tmp_dir / "seed_history.sql"
    seed_tmp.write_bytes(seed_text.replace("\n", "\r\n").encode("utf-8-sig"))
    print(f"   装载 365 天种子（{seed_tmp.stat().st_size / 1024 / 1024:.1f} MB）...")
    t0 = time.time()
    code = run_child([SQLCMD, "-S", INSTANCE, "-E", "-C", "-b", "-f", "65001",
                      "-d", db, "-i", str(seed_tmp)], log_path=log_dir / "seed-load.log")
    if code != 0:
        raise SystemExit(f"装载种子失败，见 {log_dir / 'seed-load.log'}")
    print(f"   种子装载完成，耗时 {time.time() - t0:.0f}s")


def run_feature_sql(db: str, log_dir: Path):
    print("[3/5] 生成特征数据集（feature_dataset.sql）...")
    code = run_child([SQLCMD, "-S", INSTANCE, "-E", "-C", "-b", "-f", "65001",
                      "-d", db, "-i", str(ROOT / FEATURE_SQL)],
                     log_path=log_dir / "feature.log")
    if code != 0:
        raise SystemExit(f"feature_dataset.sql 失败，见 {log_dir / 'feature.log'}")


def export_csv(db: str, data_dir: Path):
    print(f"[4/5] 导出 CSV → {data_dir} ...")
    data_dir.mkdir(parents=True, exist_ok=True)
    cn = pyodbc.connect(conn_str(db), autocommit=True)
    try:
        cur = cn.cursor()
        cur.execute(
            "SELECT " + ", ".join(COLS) + " FROM dbo.tbl_feature_dataset ORDER BY product_id, business_date"
        )
        rows = cur.fetchall()
        cur.close()
    finally:
        cn.close()

    def fmt(v):
        if v is None:
            return ""
        if isinstance(v, bool):
            return "1" if v else "0"
        if hasattr(v, "isoformat"):
            return v.isoformat()
        return str(v)

    def write(path: Path, subset):
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(COLS)
            for r in subset:
                w.writerow([fmt(v) for v in r])

    split_idx = COLS.index("split_flag")
    write(data_dir / "feature_dataset.csv", rows)
    write(data_dir / "train.csv", [r for r in rows if r[split_idx] == "TRAIN"])
    write(data_dir / "test.csv", [r for r in rows if r[split_idx] == "TEST"])
    print(f"   feature_dataset.csv={len(rows)} 行，train={sum(1 for r in rows if r[split_idx]=='TRAIN')} 行，"
          f"test={sum(1 for r in rows if r[split_idx]=='TEST')} 行")


class Checker:
    def __init__(self, cn):
        self.cur = cn.cursor()
        self.results = []
        self.details = []

    def q(self, sql):
        self.cur.execute(sql)
        return self.cur.fetchall()

    def check(self, name, ok, detail):
        self.results.append((name, bool(ok), detail))
        print(f"   [{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    def note(self, line):
        self.details.append(line)
        print("   " + line)


def quality_check(db: str, quality_file: Path):
    print("[5/5] 质量检查 ...")
    cn = pyodbc.connect(conn_str(db), autocommit=True)
    c = Checker(cn)
    try:
        # ---- 网格完整性 ----
        row = c.q("""SELECT COUNT(*), COUNT(DISTINCT business_date), COUNT(DISTINCT product_id),
                            CONVERT(varchar(10), MIN(business_date), 120),
                            CONVERT(varchar(10), MAX(business_date), 120),
                            DATEDIFF(DAY, MIN(business_date), MAX(business_date)) + 1
                     FROM dbo.tbl_feature_dataset""")[0]
        total_rows, days, products, dmin, dmax, span_days = row
        on_sale = c.q("SELECT COUNT(*) FROM dbo.tbl_product WHERE product_status = 'ON_SALE'")[0][0]
        c.check("统计区间", dmin == "2025-10-01" and dmax == "2026-09-30",
                f"{dmin} ~ {dmax}（{span_days} 天，连续）")
        c.check("日期连续", days == span_days == 365, f"distinct 日期 {days} 天 = DATEDIFF+1 {span_days}")
        c.check("商品范围（在售商品）", products == on_sale == 29,
                f"数据集商品 {products} 个 = 在售商品 {on_sale} 个（剔除停售 P030）")
        c.check("一商品一天一行", total_rows == days * products,
                f"总行数 {total_rows} = {days} 天 × {products} 商品")
        bad_prod = c.q("""SELECT COUNT(*) FROM (
                       SELECT product_id FROM dbo.tbl_feature_dataset
                       GROUP BY product_id HAVING COUNT(DISTINCT business_date) <> 365) x""")[0][0]
        c.check("每商品每天都有行", bad_prod == 0, f"日期不全的商品数 {bad_prod}")

        # ---- 口径核对 ----
        ds_qty = c.q("SELECT SUM(qty_sold) FROM dbo.tbl_feature_dataset")[0][0]
        sql_filtered = c.q(f"""
            SELECT SUM(od.qty) FROM dbo.tbl_order_header oh
            JOIN dbo.tbl_order_detail od ON od.order_id = oh.order_id
            WHERE oh.business_date BETWEEN '2025-10-01' AND '2026-09-30'
              AND oh.pay_status = 'SUCCESS' AND oh.order_status <> 'CANCELLED'
              AND od.product_id IN (SELECT product_id FROM dbo.tbl_product WHERE product_status = 'ON_SALE')
        """)[0][0]
        sql_unfiltered = c.q("""
            SELECT SUM(od.qty) FROM dbo.tbl_order_header oh
            JOIN dbo.tbl_order_detail od ON od.order_id = oh.order_id
            WHERE oh.business_date BETWEEN '2025-10-01' AND '2026-09-30'
        """)[0][0]
        c.check("销量口径 = 有效订单明细数量求和", ds_qty == sql_filtered,
                f"数据集 {ds_qty} 杯 = SQL 复核 {sql_filtered} 杯（D 口径：SUCCESS 且非 CANCELLED）")
        c.check("口径筛选确实起作用（含全部订单会不同）", sql_unfiltered != sql_filtered,
                f"不加状态筛选 {sql_unfiltered} 杯 ≠ 有效口径 {sql_filtered} 杯")
        cnt = c.q("""
            SELECT SUM(CASE WHEN order_status = 'COMPLETED' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN order_status = 'ABANDONED' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN order_status = 'CANCELLED' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN pay_status = 'SUCCESS' THEN 1 ELSE 0 END),
                   COUNT(*)
            FROM dbo.tbl_order_header WHERE business_date BETWEEN '2025-10-01' AND '2026-09-30'""")[0]
        c.note(f"订单状态分布：COMPLETED={cnt[0]}，ABANDONED={cnt[1]}（均已支付、计入销量），"
               f"CANCELLED={cnt[2]}（不计入），总订单={cnt[4]}")

        # ---- 零销量补 0 ----
        zeros = c.q("SELECT COUNT(*) FROM dbo.tbl_feature_dataset WHERE qty_sold = 0")[0][0]
        neg = c.q("SELECT COUNT(*) FROM dbo.tbl_feature_dataset WHERE qty_sold < 0")[0][0]
        c.check("无销售日补 0", zeros > 0 and neg == 0,
                f"qty_sold=0 的行 {zeros} 条（占 {zeros / total_rows:.1%}），负数行 {neg} 条")

        # ---- 节假日覆盖 ----
        hol = c.q("""
            SELECT holiday_name, COUNT(*) AS days, CAST(AVG(day_qty) AS DECIMAL(10,1))
            FROM (SELECT business_date, holiday_name, SUM(qty_sold) AS day_qty
                  FROM dbo.tbl_feature_dataset WHERE is_holiday = 1
                  GROUP BY business_date, holiday_name) h
            GROUP BY holiday_name ORDER BY holiday_name""")
        expected = {"国庆节": 7, "元旦节": 3, "春节": 7, "清明节": 3, "劳动节": 5, "端午节": 3, "中秋节": 3}
        got = {r[0]: r[1] for r in hol}
        c.check("7 类法定节日全部覆盖", got == expected,
                "；".join(f"{r[0]} {r[1]} 天" for r in hol))
        grp = c.q("""
            SELECT grp, COUNT(*) AS days, CAST(AVG(day_qty) AS DECIMAL(10,1)) AS avg_qty
            FROM (
                SELECT business_date,
                       CASE WHEN MAX(CAST(is_holiday AS INT)) = 1 THEN N'节假日'
                            WHEN MAX(CAST(is_weekend AS INT)) = 1 THEN N'周末'
                            ELSE N'工作日' END AS grp,
                       SUM(qty_sold) AS day_qty
                FROM dbo.tbl_feature_dataset GROUP BY business_date
            ) d GROUP BY grp""")
        g = {r[0]: (r[1], float(r[2])) for r in grp}
        wk, we, ho = g.get("工作日"), g.get("周末"), g.get("节假日")
        c.check("工作日 / 周末 / 节假日销量有差异",
                bool(wk and we and ho and ho[1] > wk[1] and we[1] > wk[1]),
                "；".join(f"{r[0]} {r[1]} 天日均 {r[2]} 杯" for r in grp))

        # ---- 训练 / 测试划分 ----
        split = c.q("""
            SELECT split_flag, COUNT(DISTINCT business_date), COUNT(*),
                   CONVERT(varchar(10), MIN(business_date), 120),
                   CONVERT(varchar(10), MAX(business_date), 120)
            FROM dbo.tbl_feature_dataset GROUP BY split_flag ORDER BY split_flag""")
        sm = {r[0]: r for r in split}
        tr, te = sm.get("TRAIN"), sm.get("TEST")
        c.check("时间顺序划分（最后 90 天为测试集）",
                bool(tr and te and tr[1] == 275 and te[1] == 90 and tr[4] < te[3]
                     and tr[2] + te[2] == total_rows
                     and tr[3] == dmin and te[4] == dmax),
                f"TRAIN {tr[1]} 天 {tr[3]}~{tr[4]}（{tr[2]} 行）；"
                f"TEST {te[1]} 天 {te[3]}~{te[4]}（{te[2]} 行）；TR.+TE. 覆盖全部")
        overlap = c.q("""SELECT COUNT(*) FROM (
                       SELECT business_date FROM dbo.tbl_feature_dataset
                       GROUP BY business_date
                       HAVING MIN(split_flag) <> MAX(split_flag)) x""")[0][0]
        c.check("同一日期不跨训练/测试", overlap == 0, f"跨集日期 {overlap} 天")

        # ---- 滞后特征 ----
        cols = tuple(c.q("""SELECT
            SUM(CASE WHEN lag_1 IS NULL THEN 1 ELSE 0 END),
            SUM(CASE WHEN lag_7 IS NULL THEN 1 ELSE 0 END),
            SUM(CASE WHEN rolling_7_mean IS NULL THEN 1 ELSE 0 END),
            SUM(CASE WHEN lag_14 IS NULL THEN 1 ELSE 0 END),
            SUM(CASE WHEN rolling_7_std IS NULL THEN 1 ELSE 0 END)
            FROM dbo.tbl_feature_dataset""")[0])
        c.check("滞后特征首日 / 前 7 日 / 前 14 日为空",
                cols == (products, products * 7, products * 7, products * 14, products * 7),
                f"lag_1 NULL {cols[0]} 行（=商品数 {products}），lag_7 NULL {cols[1]} 行（=商品数×7），"
                f"rolling_7_mean NULL {cols[2]} 行（=商品数×7），lag_14 NULL {cols[3]} 行（=商品数×14），"
                f"rolling_7_std NULL {cols[4]} 行（=商品数×7）")
        bad_l1 = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            JOIN dbo.tbl_feature_dataset p ON p.product_id = f.product_id
             AND p.business_date = DATEADD(DAY, -1, f.business_date)
            WHERE f.lag_1 IS NOT NULL AND f.lag_1 <> p.qty_sold""")[0][0]
        bad_l7 = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            JOIN dbo.tbl_feature_dataset p ON p.product_id = f.product_id
             AND p.business_date = DATEADD(DAY, -7, f.business_date)
            WHERE f.lag_7 IS NOT NULL AND f.lag_7 <> p.qty_sold""")[0][0]
        bad_r7 = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            WHERE f.rolling_7_mean IS NOT NULL AND f.rolling_7_mean <> (
                SELECT CAST(AVG(CAST(q.qty_sold AS DECIMAL(12,2))) AS DECIMAL(10,2))
                FROM dbo.tbl_feature_dataset q
                WHERE q.product_id = f.product_id
                  AND q.business_date BETWEEN DATEADD(DAY, -7, f.business_date)
                                          AND DATEADD(DAY, -1, f.business_date))""")[0][0]
        bad_l14 = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            JOIN dbo.tbl_feature_dataset p ON p.product_id = f.product_id
             AND p.business_date = DATEADD(DAY, -14, f.business_date)
            WHERE f.lag_14 IS NOT NULL AND f.lag_14 <> p.qty_sold""")[0][0]
        bad_r7s = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            WHERE f.rolling_7_std IS NOT NULL AND f.rolling_7_std <> (
                SELECT CAST(STDEV(CAST(q.qty_sold AS DECIMAL(12,2))) AS DECIMAL(10,2))
                FROM dbo.tbl_feature_dataset q
                WHERE q.product_id = f.product_id
                  AND q.business_date BETWEEN DATEADD(DAY, -7, f.business_date)
                                          AND DATEADD(DAY, -1, f.business_date))""")[0][0]
        c.check("滞后 / 滚动特征数值正确", bad_l1 == 0 and bad_l7 == 0 and bad_r7 == 0 and bad_l14 == 0 and bad_r7s == 0,
                f"lag_1 不符 {bad_l1} 行，lag_7 不符 {bad_l7} 行，rolling_7_mean 不符 {bad_r7} 行，"
                f"lag_14 不符 {bad_l14} 行，rolling_7_std 不符 {bad_r7s} 行")

        bad_pre = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            WHERE CAST(f.is_pre_holiday AS INT) <> CASE WHEN EXISTS (
                SELECT 1 FROM (VALUES (CAST('2025-10-01' AS DATE)), (CAST('2026-01-01' AS DATE)),
                    (CAST('2026-02-16' AS DATE)), (CAST('2026-04-04' AS DATE)),
                    (CAST('2026-05-01' AS DATE)), (CAST('2026-06-19' AS DATE)),
                    (CAST('2026-09-25' AS DATE)), (CAST('2026-10-01' AS DATE))) v(d)
                WHERE DATEADD(DAY, 1, f.business_date) = v.d) THEN 1 ELSE 0 END""")[0][0]
        bad_post = c.q("""
            SELECT COUNT(*) FROM dbo.tbl_feature_dataset f
            WHERE CAST(f.is_post_holiday AS INT) <> CASE WHEN EXISTS (
                SELECT 1 FROM (VALUES (CAST('2025-10-07' AS DATE)), (CAST('2026-01-03' AS DATE)),
                    (CAST('2026-02-22' AS DATE)), (CAST('2026-04-06' AS DATE)),
                    (CAST('2026-05-05' AS DATE)), (CAST('2026-06-21' AS DATE)),
                    (CAST('2026-09-27' AS DATE))) v(d)
                WHERE DATEADD(DAY, -1, f.business_date) = v.d) THEN 1 ELSE 0 END""")[0][0]
        pre_rows, post_rows = c.q("""
            SELECT SUM(CAST(is_pre_holiday AS INT)), SUM(CAST(is_post_holiday AS INT))
            FROM dbo.tbl_feature_dataset""")[0]
        c.check("节前 / 节后标记与节假日区间一致",
                bad_pre == 0 and bad_post == 0 and pre_rows == products * 7 and post_rows == products * 7,
                f"节前 {pre_rows} 行（=7 天×{products}），节后 {post_rows} 行（=7 天×{products}），"
                f"与节假日区间不符：节前 {bad_pre} 行、节后 {bad_post} 行")

        # ---- 无重复 ----
        dup = c.q("""SELECT COUNT(*) FROM (
                   SELECT product_id, business_date FROM dbo.tbl_feature_dataset
                   GROUP BY product_id, business_date HAVING COUNT(*) > 1) x""")[0][0]
        c.check("主键唯一（无重复 商品×日期）", dup == 0, f"重复行 {dup} 条")

        # ---- 数据集元数据 / 指纹 ----
        fp_now = c.q("""SELECT CHECKSUM_AGG(BINARY_CHECKSUM(
            product_id, business_date, qty_sold, is_weekend, is_holiday,
            lag_1, lag_7, rolling_7_mean, split_flag,
            lag_14, rolling_7_std, is_pre_holiday, is_post_holiday))
            FROM dbo.tbl_feature_dataset""")[0][0]
        meta = c.q("""
            SELECT TOP (1) CONVERT(varchar(19), built_at, 120), rows_total, days_total,
                   products_total, CONVERT(varchar(10), date_min, 120),
                   CONVERT(varchar(10), date_max, 120), fingerprint
            FROM dbo.dataset_meta ORDER BY meta_id DESC""")
        m = meta[0] if meta else (None,) * 7
        c.check("数据集元数据与指纹一致",
                bool(meta) and m[1] == total_rows and m[2] == days and m[3] == products
                and m[4] == dmin and m[5] == dmax and m[6] == fp_now,
                f"dataset_meta 最新记录 {m[0]}：行数 {m[1]}、天数 {m[2]}、商品 {m[3]}、"
                f"指纹 {m[6]}；当前计算指纹 {fp_now}")

        failed = [r for r in c.results if not r[1]]
        lines = [
            "第 15 周 · 销量数据集质量检查结果",
            "=" * 60,
            f"生成时间   : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"检查数据库 : {db}",
            f"统计区间   : 2025-10-01 ~ 2026-09-30（365 天）",
            f"数据集行数 : {total_rows}（{days} 天 × {products} 个在售商品）",
            f"总销量     : {ds_qty} 杯",
            "",
            "检查项：",
        ]
        for name, ok, detail in c.results:
            lines.append(f"  [{'PASS' if ok else 'FAIL'}] {name}：{detail}")
        if fp_now is not None:
            lines.append("")
            lines.append(f"数据集指纹 : {fp_now}（CHECKSUM_AGG BINARY_CHECKSUM，与 dataset_meta 最新行一致）")
        if c.details:
            lines.append("")
            lines.append("说明：")
            lines.extend("  " + x for x in c.details)
        lines.append("")
        lines.append(f"结论：{len(c.results) - len(failed)}/{len(c.results)} 项通过"
                     + ("" if not failed else "；失败项：" + "、".join(x[0] for x in failed)))
        quality_file.parent.mkdir(parents=True, exist_ok=True)
        quality_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"   质量检查结果 → {quality_file}")
        if failed:
            raise SystemExit(1)
    finally:
        cn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-10-01")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--db", default="milktea_shop_history")
    ap.add_argument("--data-dir", default=str(ROOT / "weeks/week15/data"))
    ap.add_argument("--quality-file", default=str(ROOT / "weeks/week15/quality-check.txt"))
    ap.add_argument("--raw-dir", default=str(ROOT / "harness/logs/tmp-week15-raw"))
    ap.add_argument("--log-dir", default=str(ROOT / "harness/logs/tmp-week15-logs"))
    ap.add_argument("--reuse-raw", action="store_true", help="复用已生成的历史种子 SQL（跳过 generate_seed）")
    ap.add_argument("--reuse-db", action="store_true", help="复用已建好的历史库（跳过种子生成与建库装载）")
    args = ap.parse_args()

    raw_dir = Path(args.raw_dir)
    log_dir = Path(args.log_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    seed_sql = raw_dir / "seed_history.sql"
    if args.reuse_db:
        print(f"[1/5] 复用已建好的历史库 {args.db}（跳过种子生成与建库）")
    else:
        if not (args.reuse_raw and seed_sql.exists()):
            seed_sql = generate_seed(args.start, args.days, args.seed, raw_dir)
        else:
            print(f"[1/5] 复用历史种子 SQL: {seed_sql}")
        build_history_db(args.db, seed_sql, log_dir)
    run_feature_sql(args.db, log_dir)
    export_csv(args.db, Path(args.data_dir))
    quality_check(args.db, Path(args.quality_file))
    print("\n[DONE] 第 15 周销量数据集构建完成。")


if __name__ == "__main__":
    main()
