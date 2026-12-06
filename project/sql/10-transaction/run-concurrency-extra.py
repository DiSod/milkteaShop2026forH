"""第 13 周并发实验 · 补充两例（任务②写入等待、任务⑥超卖）的自动化复现。

课程第 13 周任务②要求「A 扣 P 不提交 → B 补货等待 → A 提交后 P=13；重置后 A 回滚 P=15」，
任务⑥要求「P=10，两会话各买 6 → 仅一单成功、另一单库存不足、最终 4，且失败单不标完成」。
这两例在手工脚本目录 `concurrency/exp1-*.sql`、`exp5-*.sql` 中可逐步执行；
本脚本用真实双连接按同样时序自动跑一遍，产出可复制的文本证据。

运行：
    project\\app\\.venv\\Scripts\\python.exe project\\sql\\10-transaction\\run-concurrency-extra.py
"""

import pathlib
import sys
import threading
import time

import pyodbc

ROOT_DIR = pathlib.Path(__file__).resolve().parents[3]
APP_DIR = ROOT_DIR / "project" / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from config import Config  # noqa: E402

P_CODE, Q_CODE = "I019", "I024"
TEST_ORDER_NO = "CONC-AUTO-ORDER"
TEST_PO_NO = "CONC-AUTO-PO"


def new_conn(timeout=20):
    return pyodbc.connect(Config.connection_string(), autocommit=False, timeout=timeout)


def q(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur.fetchall()


def scalar(conn, sql, params=()):
    rows = q(conn, sql, params)
    return rows[0][0] if rows else None


def prep(conn):
    """把 P、Q 设成 10 / 8（写调整流水，守 A6），并造测试订单与补货单。"""
    conn.autocommit = True
    pid = scalar(conn, "SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = ?", (P_CODE,))
    qid = scalar(conn, "SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = ?", (Q_CODE,))
    assert pid and qid, "实验物料不存在"
    for iid, want in ((pid, 10), (qid, 8)):
        flow = scalar(conn, "SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = ?", (iid,))
        delta = want - float(flow)
        if abs(delta) > 1e-9:
            kind = "PURCHASE_IN" if delta > 0 else "LOSS"
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)"
                " VALUES (?, ?, ?, 'MANUAL', 5, N'并发实验基线调整')", iid, kind, delta)
        cur = conn.cursor()
        cur.execute("UPDATE tbl_ingredient SET qty_on_hand = ? WHERE ingredient_id = ?", want, iid)
    cur = conn.cursor()
    if not scalar(conn, "SELECT COUNT(*) FROM tbl_order_header WHERE order_no = ?", (TEST_ORDER_NO,)):
        cur.execute(
            "INSERT INTO tbl_order_header (order_no, business_date, pickup_no, member_id, discount_amount,"
            " amount_due, amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)"
            " VALUES (?, CAST(SYSDATETIME() AS DATE), 9002, NULL, 0, 0, 0, 'CASH', 'SUCCESS', 'PENDING',"
            " SYSDATETIME(), 2)", TEST_ORDER_NO)
    if not scalar(conn, "SELECT COUNT(*) FROM tbl_purchase_order WHERE purchase_no = ?", (TEST_PO_NO,)):
        cur.execute(
            "INSERT INTO tbl_purchase_order (purchase_no, supplier_id, order_date, order_status, ordered_by)"
            " VALUES (?, (SELECT MIN(supplier_id) FROM tbl_supplier), CAST(SYSDATETIME() AS DATE), 'ORDERED', 5)",
            TEST_PO_NO)
        cur.execute(
            "INSERT INTO tbl_purchase_order_detail (purchase_order_id, ingredient_id, qty_ordered,"
            " qty_received, unit_price)"
            " VALUES ((SELECT purchase_order_id FROM tbl_purchase_order WHERE purchase_no = ?), ?, 5, 0, 0.0620)",
            TEST_PO_NO, pid)
    conn.autocommit = False
    return pid, qid


def teardown(conn, pid, qid):
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DELETE l FROM tbl_stock_ledger l JOIN tbl_order_header h ON h.order_id = l.order_id"
                " WHERE h.order_no = ?", TEST_ORDER_NO)
    cur.execute("DELETE d FROM tbl_order_detail d JOIN tbl_order_header h ON h.order_id = d.order_id"
                " WHERE h.order_no = ?", TEST_ORDER_NO)
    cur.execute("DELETE FROM tbl_order_header WHERE order_no = ?", TEST_ORDER_NO)
    cur.execute("DELETE l FROM tbl_stock_ledger l JOIN tbl_purchase_order p"
                " ON p.purchase_order_id = l.purchase_order_id WHERE p.purchase_no = ?", TEST_PO_NO)
    cur.execute("DELETE d FROM tbl_purchase_order_detail d JOIN tbl_purchase_order p"
                " ON p.purchase_order_id = d.purchase_order_id WHERE p.purchase_no = ?", TEST_PO_NO)
    cur.execute("DELETE FROM tbl_purchase_order WHERE purchase_no = ?", TEST_PO_NO)
    cur.execute("UPDATE i SET i.qty_on_hand = f.total FROM tbl_ingredient i"
                " JOIN (SELECT ingredient_id, SUM(qty) AS total FROM tbl_stock_ledger GROUP BY ingredient_id) f"
                " ON f.ingredient_id = i.ingredient_id WHERE i.qty_on_hand <> f.total")
    conn.autocommit = False


def stock(conn, iid):
    return float(scalar(conn, "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?", (iid,)))


def exp1_write_wait(pid, after_commit: bool) -> str:
    """A 扣 P 2 件不提交 → B 补 5 被阻塞 → A 提交/回滚 → P=13 / 15。"""
    a, b = new_conn(), new_conn()
    blocked = threading.Event()
    release = threading.Event()
    result = {}

    def sess_b():
        cur = b.cursor()
        b.autocommit = False
        started = time.perf_counter()
        cur.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 5 WHERE ingredient_id = ?", pid)
        result["b_wait_ms"] = round((time.perf_counter() - started) * 1000, 1)
        cur.execute("INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)"
                    " VALUES (?, 'PURCHASE_IN', 5, 'MANUAL', 5, N'实验1 补货入库')", pid)
        b.commit()
        result["b_stock"] = stock(b, pid)
        release.set()

    try:
        a.autocommit = False
        cur = a.cursor()
        cur.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 2 WHERE ingredient_id = ?", pid)
        cur.execute("INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)"
                    " VALUES (?, 'SALES_USE', -2, 'MANUAL', 5, N'实验1 订单扣料')", pid)
        a_stock_before = stock(a, pid)

        t = threading.Thread(target=sess_b)
        t.start()
        time.sleep(0.6)                      # 让 B 真的撞上阻塞
        blocked.set()
        waited = int(scalar(a, "SELECT COUNT(*) FROM sys.dm_exec_requests"
                               " WHERE blocking_session_id = @@SPID AND session_id <> @@SPID"))
        if after_commit:
            a.commit()
        else:
            a.rollback()
        t.join(timeout=20)
        assert not t.is_alive(), "B 未被放行"
        final = stock(a, pid)
        kind = "A 提交" if after_commit else "A 回滚"
        return (f"[Exp1 {kind}] A 扣后 {a_stock_before:.3f} | 阻塞期有 {waited} 个会话在等 A | "
                f"B 等待 {result.get('b_wait_ms')}ms 后写入 | 最终 P = {final:.3f}")
    finally:
        a.close()
        b.close()


def exp5_oversell(pid) -> str:
    """P=10，两会话各买 6，UPDLOCK 先锁后判 → 一成一败，最终 4。"""
    a, b = new_conn(), new_conn()
    out = []

    def buy(conn, tag):
        conn.autocommit = False
        cur = conn.cursor()
        cur.execute("SELECT qty_on_hand FROM tbl_ingredient WITH (UPDLOCK, ROWLOCK) WHERE ingredient_id = ?", pid)
        have = float(cur.fetchone()[0])
        if have < 6:
            conn.rollback()
            out.append((tag, "rejected", have))
        else:
            cur.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 6 WHERE ingredient_id = ?", pid)
            cur.execute("INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, order_id,"
                        " operator_id, remark) VALUES (?, 'SALES_USE', -6, 'ORDER',"
                        " (SELECT order_id FROM tbl_order_header WHERE order_no = ?), 5, N'实验5 买 6')",
                        pid, TEST_ORDER_NO)
            conn.commit()
            out.append((tag, "committed", have))

    try:
        ta = threading.Thread(target=buy, args=(a, "A"))
        tb = threading.Thread(target=buy, args=(b, "B"))
        ta.start()
        time.sleep(0.2)
        tb.start()
        ta.join(timeout=20)
        tb.join(timeout=20)
        assert not ta.is_alive() and not tb.is_alive(), "会话未结束"
        committed = [x for x in out if x[1] == "committed"]
        rejected = [x for x in out if x[1] == "rejected"]
        final = stock(a, pid)
        drift = int(scalar(a, "SELECT COUNT(*) FROM tbl_ingredient i WHERE i.qty_on_hand <>"
                              " (SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)"))
        return (f"[Exp5 超卖] 结果 {out} | 成功 {len(committed)} 单、被拒 {len(rejected)} 单 | "
                f"最终 P = {final:.3f}（期望 4）| 结存漂移 {drift}")
    finally:
        a.close()
        b.close()


def main() -> int:
    conn = new_conn()
    pid, qid = prep(conn)
    lines = ["【补充并发实验】写入等待（任务②）与超卖（任务⑥）", ""]
    try:
        lines.append(exp1_write_wait(pid, after_commit=True))
        teardown(conn, pid, qid)
        pid, qid = prep(conn)
        lines.append(exp1_write_wait(pid, after_commit=False))
        teardown(conn, pid, qid)
        pid, qid = prep(conn)
        lines.append(exp5_oversell(pid))
        lines.append("")
        lines.append(f"【基线核对】订单 {scalar(conn, 'SELECT COUNT(*) FROM tbl_order_header')} | "
                     f"结存漂移 {scalar(conn, 'SELECT COUNT(*) FROM tbl_ingredient i WHERE i.qty_on_hand <> (SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)')} | "
                     f"积分漂移 {scalar(conn, 'SELECT COUNT(*) FROM tbl_member m WHERE m.points_balance <> (SELECT ISNULL(SUM(pl.point_change),0) FROM tbl_points_ledger pl WHERE pl.member_id = m.member_id)')}")
    finally:
        teardown(conn, pid, qid)
        conn.close()
    text = "\n".join(lines)
    print(text)
    out = ROOT_DIR / "weeks" / "submissions" / "v2.0" / "result" / "concurrency-extra-experiments.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
    print("[saved]", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
