"""第 13 周 · 死锁【现场取证】：抓锁表、等待链、1205 原文，并用临时 Extended Events 会话取死锁图。

分两段：
  第 1 段「正常等待」：A 持 P 不提交 → B 请求 P 阻塞 → 监视连接抓 sys.dm_tran_locks / dm_exec_requests；
  第 2 段「循环等待」：A 持 P、B 持 Q（先各自持锁、停一会儿取证）→ 再互相请求 → 一方 1205；
                        同时用临时 XE 会话 dsh_deadlock_capture 捕获 xml_deadlock_report（死锁图）。

运行：
    project\\app\\.venv\\Scripts\\python.exe project\\sql\\10-transaction\\run-deadlock-capture.py
"""

import pathlib
import re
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
XE_NAME = "dsh_deadlock_capture"
OUT = ROOT_DIR / "weeks" / "submissions" / "v2.0" / "result" / "concurrency-deadlock-capture.txt"


def new_conn(autocommit=False, timeout=25):
    return pyodbc.connect(Config.connection_string(), autocommit=autocommit, timeout=timeout)


def q(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(sql, params)
    return cur.fetchall()


def scalar(conn, sql, params=()):
    rows = q(conn, sql, params)
    return rows[0][0] if rows else None


def prep(conn):
    conn.autocommit = True
    pid = scalar(conn, "SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = ?", (P_CODE,))
    qid = scalar(conn, "SELECT ingredient_id FROM tbl_ingredient WHERE ingredient_code = ?", (Q_CODE,))
    assert pid and qid, "实验物料 I019 / I024 不存在"
    for iid, want in ((pid, 10), (qid, 8)):
        flow = scalar(conn, "SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = ?", (iid,))
        delta = want - float(flow)
        cur = conn.cursor()
        if abs(delta) > 1e-9:
            kind = "PURCHASE_IN" if delta > 0 else "LOSS"
            cur.execute("INSERT INTO tbl_stock_ledger (ingredient_id, ledger_type, qty, ref_type, operator_id, remark)"
                        " VALUES (?, ?, ?, 'MANUAL', 5, N'死锁取证基线调整')", iid, kind, delta)
        cur.execute("UPDATE tbl_ingredient SET qty_on_hand = ? WHERE ingredient_id = ?", want, iid)
    conn.commit()                      # 关键：先把调整落地，否则这里的事务锁会挡住后续会话
    conn.autocommit = True
    return pid, qid


def restore(conn):
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("UPDATE i SET i.qty_on_hand = f.total FROM tbl_ingredient i"
                " JOIN (SELECT ingredient_id, SUM(qty) AS total FROM tbl_stock_ledger GROUP BY ingredient_id) f"
                " ON f.ingredient_id = i.ingredient_id WHERE i.qty_on_hand <> f.total")
    conn.autocommit = False


def lock_rows(conn, spids):
    ph = ",".join("?" for _ in spids)
    return q(conn,
             "SELECT l.request_session_id, l.resource_type, l.resource_description, l.request_mode,"
             "       l.request_status,"
             # resource_associated_entity_id 可能是 7205759404… 这类 bigint（分配单元），
             # 直接喂 OBJECT_NAME 会 8115 算术溢出，所以先判范围
             "       CASE WHEN l.resource_associated_entity_id BETWEEN 1 AND 2147483647"
             "            THEN OBJECT_NAME(l.resource_associated_entity_id, l.resource_database_id)"
             "            ELSE NULL END"
             " FROM sys.dm_tran_locks l"
             " WHERE l.resource_database_id = DB_ID()"
             f"   AND l.request_session_id IN ({ph})"
             " ORDER BY l.request_session_id, l.resource_type", tuple(spids))


def wait_rows(conn, spids):
    ph = ",".join("?" for _ in spids)
    return q(conn,
             "SELECT r.session_id, r.blocking_session_id, r.wait_type, r.wait_time, r.wait_resource,"
             "       SUBSTRING(t.text, (r.statement_start_offset/2)+1, 70)"
             " FROM sys.dm_exec_requests r"
             " OUTER APPLY sys.dm_exec_sql_text(r.sql_handle) t"
             f" WHERE r.session_id IN ({ph})", tuple(spids))


def xe_ensure(conn):
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("IF EXISTS (SELECT 1 FROM sys.server_event_sessions WHERE name = ?) "
                "BEGIN DROP EVENT SESSION [dsh_deadlock_capture] ON SERVER END", XE_NAME)
    cur.execute("CREATE EVENT SESSION [dsh_deadlock_capture] ON SERVER "
                "ADD EVENT sqlserver.xml_deadlock_report "
                "ADD TARGET package0.ring_buffer(SET max_memory=4096) "
                "WITH (MAX_DISPATCH_LATENCY=1 SECONDS, STARTUP_STATE=OFF)")
    cur.execute("ALTER EVENT SESSION [dsh_deadlock_capture] ON SERVER STATE=START")
    conn.autocommit = False


def xe_read(conn):
    conn.autocommit = True
    rows = q(conn,
             "SELECT CAST(t.target_data AS NVARCHAR(MAX)) FROM sys.dm_xe_session_targets t"
             " JOIN sys.dm_xe_sessions s ON s.address = t.event_session_address"
             " WHERE s.name = ? AND t.target_name = 'ring_buffer'", (XE_NAME,))
    conn.autocommit = False
    if not rows or not rows[0][0]:
        return None
    data = rows[0][0]
    m = re.search(r"<deadlock[^>]*>.*?</deadlock>", data, re.S)
    return m.group(0) if m else None


def xe_drop(conn):
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("IF EXISTS (SELECT 1 FROM sys.server_event_sessions WHERE name = ?) "
                "BEGIN ALTER EVENT SESSION [dsh_deadlock_capture] ON SERVER STATE=STOP;"
                " DROP EVENT SESSION [dsh_deadlock_capture] ON SERVER; END", XE_NAME)
    conn.autocommit = False


def graph_summary(xml):
    out = []
    victim = re.search(r'<victimProcess id="(process[0-9a-fA-F]+)"', xml)
    if victim:
        out.append("    牺牲品：%s" % victim.group(1))
    # 进程与 inputbuf 分开取再按顺序配对：inputbuf 不一定紧跟在 <process> 后面
    procs = re.findall(r'<process\s+id="(process[0-9a-fA-F]+)"([^>]*)>', xml)
    bufs = [" ".join(b.split()) for b in re.findall(r'<inputbuf>\s*(.*?)\s*</inputbuf>', xml, re.S)]
    for i, (pid, attrs) in enumerate(procs):
        spid = re.search(r'spid="(\d+)"', attrs)
        wr = re.search(r'waitresource="([^"]*)"', attrs)
        buf = bufs[i] if i < len(bufs) else "（未记录）"
        out.append("    进程 %s = SPID %s，等待 %s%s｜执行：%s" % (
            pid,
            spid.group(1) if spid else "?",
            wr.group(1) if wr else "（无）",
            "" if wr else "（持有者，非等待方）",
            buf[:90]))
    for m in re.finditer(r'<(keylock|pagelock|rowlock|objectlock)([^>]*)>(.*?)</\1>', xml, re.S):
        attrs, body = m.group(2), m.group(3)
        obj = re.search(r'objectname="([^"]*)"', attrs)
        idx = re.search(r'indexname="([^"]*)"', attrs)
        mode = re.search(r'mode="([^"]*)"', attrs)
        owners = re.findall(r'<owner[^>]*id="(process[0-9a-fA-F]+)"[^>]*mode="([^"]*)"', body)
        waiters = re.findall(r'<waiter[^>]*id="(process[0-9a-fA-F]+)"[^>]*mode="([^"]*)"', body)
        if owners or waiters:
            out.append("    资源 %s%s：持有 %s ；等待 %s" % (
                obj.group(1) if obj else "?",
                ("（索引 %s）" % idx.group(1)) if idx else "",
                ", ".join("%s(%s)" % (p, mo) for p, mo in owners) or "无",
                ", ".join("%s(%s)" % (p, mo) for p, mo in waiters) or "无"))
        _ = mode
    return "\n".join(out) if out else "    （未能解析，见下方 XML 片段）"


def main() -> int:
    mon = new_conn(autocommit=True)
    mon.cursor().execute("SET LOCK_TIMEOUT 10000")   # 收尾的 restore 也不能无限等
    stale = q(mon, "SELECT session_id, program_name, status FROM sys.dm_exec_sessions"
                   " WHERE is_user_process = 1 AND session_id <> @@SPID AND program_name = 'Python'")
    if stale:
        print("[abort] 还有其它 Python 会话在连（可能是上一次异常退出的残留，会一直占着锁）：", flush=True)
        for r in stale:
            print("   SPID %s / %s / %s" % tuple(r), flush=True)
        print("   先执行：KILL <上述 SPID> 再重跑。", flush=True)
        mon.close()
        return 2
    pid, qid = prep(mon)
    mon.autocommit = True
    monitor_sid = int(scalar(mon, "SELECT @@SPID"))
    lines = []
    spids = {}
    a = b = None

    try:
        xe_ensure(mon)
        print("[1/5] XE 会话就绪，开始第 1 段（正常等待）", flush=True)
        lines.append("【第 13 周 · 死锁现场取证】")
        lines.append("实例 %s | 版本 %s | RCSI=%s | 监视会话 SPID=%d" % (
            scalar(mon, "SELECT CAST(SERVERPROPERTY('ServerName') AS VARCHAR(80))"),
            scalar(mon, "SELECT CAST(SERVERPROPERTY('ProductVersion') AS VARCHAR(30))"),
            scalar(mon, "SELECT is_read_committed_snapshot_on FROM sys.databases WHERE name = DB_NAME()"),
            monitor_sid))
        lines.append("物料：P(I019)=%d（基线 10）、Q(I024)=%d（基线 8）" % (pid, qid))
        lines.append("")

        # ---------------- 第 1 段：正常等待（能稳定抓到锁与等待链） ----------------
        a = new_conn()
        b = new_conn()
        spids["A"] = int(scalar(a, "SELECT @@SPID"))
        spids["B"] = int(scalar(b, "SELECT @@SPID"))
        ca, cb = a.cursor(), b.cursor()
        cb.execute("SET LOCK_TIMEOUT 6000")   # 让被阻塞的一方最多等 6 秒，避免线程永久挂住
        ca.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - 1 WHERE ingredient_id = ?", pid)
        b_holder = {}

        def b_update():
            t0 = time.perf_counter()
            try:
                cb.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + 5 WHERE ingredient_id = ?", pid)
                b_holder["ok"] = True
            except pyodbc.Error as exc:
                b_holder["err"] = str(exc)[:160]
            b_holder["ms"] = round((time.perf_counter() - t0) * 1000, 1)

        th = threading.Thread(target=b_update, daemon=True)
        th.start()
        time.sleep(0.8)
        print("[2/5] B 已发起请求，抓锁表与等待链", flush=True)
        lines.append("一、正常等待（A 持 P 未提交，B 请求 P 被阻塞）")
        lines.append("  锁表（sys.dm_tran_locks）：")
        lines.append("    SPID | 资源类型 | 资源描述 | 模式 | 状态 | 对象")
        for r in lock_rows(mon, [spids["A"], spids["B"]]):
            lines.append("    %-4s | %-8s | %-26s | %-2s | %-5s | %s" % (
                r[0], r[1], (r[2] or "")[:26], r[3], r[4], r[5] or ""))
        lines.append("  等待链（sys.dm_exec_requests）：")
        lines.append("    等待者 | 阻塞者 | 等待类型 | 已等ms | 等待资源")
        waits = wait_rows(mon, [spids["A"], spids["B"]])
        for r in waits:
            lines.append("    %-6s | %-6s | %-9s | %-6s | %s" % (r[0], r[1], r[2], r[3], (r[4] or "")[:30]))
        if waits:
            w = waits[0]
            lines.append("  说明：等待者 SPID %s 被 %s 阻塞，wait_type=%s、已等 %sms、状态 WAIT —— 这是【正常等待】，不是死锁。" % (w[0], w[1], w[2], w[3]))
        else:
            lines.append("  说明：未采到等待行。")
        a.rollback()
        th.join(15)
        lines.append("  A 回滚后 B 放行：%s，B 等待 %sms" % (b_holder.get("ok") and "成功" or b_holder.get("err"), b_holder.get("ms")))
        a.close()
        b.close()
        lines.append("")

        # ---------------- 第 2 段：AB-BA 循环等待 ----------------
        a = new_conn()
        b = new_conn()
        spids["A"] = int(scalar(a, "SELECT @@SPID"))
        spids["B"] = int(scalar(b, "SELECT @@SPID"))
        ca, cb = a.cursor(), b.cursor()
        ca.execute("SET LOCK_TIMEOUT 20000")
        cb.execute("SET LOCK_TIMEOUT 20000")
        hold_a = threading.Event()
        hold_b = threading.Event()
        go = threading.Event()
        results = {}

        def sess(name, conn, cur, first, second, my_evt, other_evt):
            try:
                cur.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + ? WHERE ingredient_id = ?",
                            -1 if name == "A" else 1, first)
                my_evt.set()
                other_evt.wait(8)
                go.wait(8)          # 等监视端取完「双方各持一把锁」的快照
                cur.execute("UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + ? WHERE ingredient_id = ?",
                            -1 if name == "A" else 1, second)
                conn.commit()
                results[name] = "committed"
            except pyodbc.Error as exc:
                msg = str(exc)
                results[name] = ("deadlock_1205 :: " + msg[:200]) if "1205" in msg else ("error :: " + msg[:200])
                try:
                    conn.rollback()
                except Exception:
                    pass

        ta = threading.Thread(target=sess, args=("A", a, ca, pid, qid, hold_a, hold_b), daemon=True)
        tb = threading.Thread(target=sess, args=("B", b, cb, qid, pid, hold_b, hold_a), daemon=True)
        ta.start()
        tb.start()
        hold_a.wait(8)
        hold_b.wait(8)
        print("[3/5] 双方各持一把锁，抓快照后放行", flush=True)

        lines.append("二、循环等待形成前：双方各持一把锁（此时还没有死锁）")
        lines.append("  锁表：")
        for r in lock_rows(mon, [spids["A"], spids["B"]]):
            lines.append("    %-4s | %-8s | %-26s | %-2s | %-5s | %s" % (
                r[0], r[1], (r[2] or "")[:26], r[3], r[4], r[5] or ""))
        lines.append("  等待链：无（双方都在等监视端放行）")
        lines.append("")

        go.set()
        # 现在两边互相请求：轮询抓「双向等待」
        cycle = None
        deadline = time.time() + 15
        while time.time() < deadline and (ta.is_alive() or tb.is_alive()):
            try:
                waits = wait_rows(mon, [spids["A"], spids["B"]])
                g = {int(r[0]): int(r[1] or 0) for r in waits}
                if g.get(spids["A"]) == spids["B"] and g.get(spids["B"]) == spids["A"]:
                    cycle = (lock_rows(mon, [spids["A"], spids["B"]]), waits)
                    break
            except Exception:
                pass
            time.sleep(0.02)

        ta.join(25)
        tb.join(25)
        lines.append("三、互相请求后：")
        if cycle:
            lines.append("  ✅ 抓到双向等待（A 等 B、B 等 A）：")
            lines.append("    等待者 | 阻塞者 | 等待类型 | 已等ms | 等待资源")
            for r in cycle[1]:
                lines.append("    %-6s | %-6s | %-9s | %-6s | %s" % (r[0], r[1], r[2], r[3], (r[4] or "")[:30]))
        else:
            lines.append("  ⚠ 没抓到双向等待的瞬时快照（SQL Server 死锁监视器约 5s 检测一次，"
                         "一旦判定立刻杀掉一方，窗口极短）；以 1205 原文 + 死锁图为准。")
        lines.append("  A 结果：%s" % results.get("A"))
        lines.append("  B 结果：%s" % results.get("B"))
        lines.append("")

        xml = xe_read(mon)
        lines.append("四、死锁图（临时 XE 会话 %s 捕获的 xml_deadlock_report）" % XE_NAME)
        if xml:
            lines.append(graph_summary(xml))
            lines.append("  —— 原始 XML 前 900 字符 ——")
            for i in range(0, min(len(xml), 900), 90):
                lines.append("  " + xml[i:i + 90])
        else:
            lines.append("  未捕获（可能性：本次未真正进入死锁，或 XE 会话被提前停止）")
        lines.append("")

        a.close()
        b.close()
    finally:
        # 先把 A/B 这两条连接上的事务收掉，否则它们的锁会挡住下面的 restore()
        for conn in (a, b):
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass
        try:
            xe_drop(mon)
        except Exception as exc:
            print("[warn] drop XE:", exc)
        restore(mon)
        drift = scalar(mon, "SELECT COUNT(*) FROM tbl_ingredient i WHERE i.qty_on_hand <> "
                            "(SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = i.ingredient_id)")
        lines.append("五、复原核对")
        lines.append("  订单数 %s | 结存漂移 %s | P=%s / Σ流水 %s | Q=%s / Σ流水 %s" % (
            scalar(mon, "SELECT COUNT(*) FROM tbl_order_header"), drift,
            scalar(mon, "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?", (pid,)),
            scalar(mon, "SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = ?", (pid,)),
            scalar(mon, "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?", (qid,)),
            scalar(mon, "SELECT ISNULL(SUM(qty),0) FROM tbl_stock_ledger WHERE ingredient_id = ?", (qid,))))
        mon.close()

    text = "\n".join(lines)
    print(text)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text + "\n", encoding="utf-8")
    print("\n[saved]", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
