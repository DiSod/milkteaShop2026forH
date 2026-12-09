# -*- coding: utf-8 -*-
"""
build-result-html.py —— 把 result/*.txt 渲染成一页可读的 HTML 证据

为什么要有它：
    txt 是最难造假也最难读的形式。评审想看"这些数字到底从哪来"，
    翻 13 个纯文本很痛苦。这一页把每个 txt 里 sqlcmd 的对齐表格
    还原成真表格，保留命令、时间、退出码，同时在顶部给出总览。

用法：
    python build-result-html.py            # 读 result/，写 result/index.html
    powershell -File capture.ps1           # 采证结束后会自动调用本脚本

不改变任何证据文件，只生成 index.html。
"""

import html
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
RES = HERE / "result"
OUT = RES / "index.html"

DASH = re.compile(r"^-{3,}(\s+-{3,})+$")


def col_spans(dash_line: str):
    """从 sqlcmd 的分隔线推出每列的 [start, end) 区间。"""
    spans = []
    for m in re.finditer(r"-{3,}", dash_line):
        spans.append((m.start(), m.end()))
    # 每列向右延伸到下一列起点（保留内容宽度，去掉行尾空白）
    out = []
    for i, (s, _e) in enumerate(spans):
        end = spans[i + 1][0] if i + 1 < len(spans) else None
        out.append((s, end))
    return out


def slice_row(line: str, spans):
    cells = []
    for s, e in spans:
        cells.append(line[s:e].strip() if e is not None else line[s:].strip())
    return cells


def render_lines(lines):
    """把一段文本渲染成 HTML：对齐表格 → <table>，其余 → <pre>。"""
    out = []
    pre = []
    i = 0
    n = len(lines)

    def flush_pre():
        if pre:
            body = "\n".join(line.rstrip() for line in pre + [])
            body = re.sub(r"[ \t]+$", "", body, flags=re.M)
            if body.strip():
                n = body.count("\n") + 1
                if n > 30:
                    out.append(
                        '<details><summary>展开 %d 行原始输出</summary><pre>%s</pre></details>'
                        % (n, html.escape(body))
                    )
                else:
                    out.append("<pre>%s</pre>" % html.escape(body))
            pre.clear()

    while i < n:
        line = lines[i].rstrip("\n").rstrip()
        if DASH.match(line.strip()) and i >= 1:
            header = lines[i - 1].rstrip("\n").rstrip()
            spans = col_spans(line)
            if len(spans) >= 2:
                # 表头那一行已经从 <pre> 里进了表，别重复显示（必须在 flush 之前弹）
                if pre:
                    pre.pop()
                flush_pre()
                head_cells = slice_row(header, spans)
                rows = []
                j = i + 1
                while j < n:
                    row_line = lines[j].rstrip("\n").rstrip()
                    if not row_line.strip():
                        break
                    if re.match(r"^=+$", row_line.strip()):
                        break
                    if row_line.startswith(("消息", "警告", "【", "#", "--")):
                        break
                    cells = slice_row(row_line, spans)
                    if any(cells):
                        rows.append(cells)
                    j += 1
                # 丢掉表头行已进 pre 的部分
                out.append(_table(head_cells, rows))
                i = j
                continue
        pre.append(lines[i].rstrip("\n"))
        i += 1
    flush_pre()
    return "\n".join(out)


def _table(head_cells, rows):
    th = "".join("<th>%s</th>" % html.escape(c) for c in head_cells)
    body = []
    for r in rows:
        last = r[-1].strip().upper() if r else ""
        cls = ""
        if last in ("PASS", "✅", "OK"):
            cls = ' class="pass"'
        elif last in ("FAIL", "❌", "ERROR"):
            cls = ' class="fail"'
        tds = "".join("<td>%s</td>" % html.escape(c) for c in r)
        body.append("<tr%s>%s</tr>" % (cls, tds))
    return (
        '<div class="tw"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
        % (th, "".join(body))
    )


def parse_meta(lines):
    meta = {}
    body_start = 0
    for idx, line in enumerate(lines[:12]):
        s = line.strip()
        for key in ("证据", "周次", "命令", "时间", "退出码"):
            if s.startswith("证据：") or s.startswith("命令：") or s.startswith("时间：") or s.startswith("退出码：") or s.startswith("周次："):
                k, _, v = s.partition("：")
                meta[k] = v
        if s.startswith("===") or s.startswith("#"):
            body_start = idx
            break
    else:
        body_start = min(len(lines), 12)
    return meta, body_start


def read_index_rows():
    """从 result/README.md 的表格里读每组的元信息。"""
    md = RES / "README.md"
    rows = []
    if not md.exists():
        return rows
    for line in md.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or not re.fullmatch(r"\d{2}", cells[0]):
            continue
        m = re.search(r"\[`([^`]+)`\]", cells[3])
        if not m:
            continue
        rows.append(
            {
                "id": cells[0],
                "week": cells[1],
                "name": cells[2],
                "file": m.group(1),
                "exit": cells[4],
                "key": cells[5] if len(cells) > 5 else "",
            }
        )
    return rows


def main():
    rows = read_index_rows()
    if not rows:
        print("没读到 result/README.md 的索引表，先跑 capture.ps1", file=sys.stderr)
        return 1

    total = len(rows)
    failed = [r for r in rows if r["exit"] not in ("0", "")]
    sections = []

    for r in rows:
        path = RES / r["file"]
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        meta, body_start = parse_meta(lines)
        body = render_lines(lines[body_start:])
        badge = '<span class="badge ok">退出码 0</span>' if r["exit"] == "0" else (
            '<span class="badge bad">退出码 %s</span>' % html.escape(r["exit"])
        )
        sections.append(
            """
<section id="s{id}">
  <h2><span class="no">{id}</span>{name}<span class="wk">第 {wk} 周</span></h2>
  <div class="meta">
    {badge}
    <code>{file}</code>
    <span class="t">{time}</span>
  </div>
  <div class="cmd"><code>{cmd}</code></div>
  <div class="out">{body}</div>
</section>""".format(
                id=r["id"],
                name=html.escape(r["name"]),
                wk=html.escape(r["week"]),
                badge=badge,
                file=html.escape(r["file"]),
                time=html.escape(meta.get("时间", "")),
                cmd=html.escape(meta.get("命令", "")),
                body=body,
            )
        )

    nav = "".join(
        '<a href="#s%s">%s</a>' % (r["id"], html.escape(r["name"].split("（")[0])) for r in rows
    )

    doc = TEMPLATE.format(
        total=total,
        fail=len(failed),
        verdict="全部通过" if not failed else "%d 组失败" % len(failed),
        verdict_cls="ok" if not failed else "bad",
        nav=nav,
        sections="\n".join(sections),
        now=__import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    OUT.write_text(doc, encoding="utf-8")
    print("已生成 %s（%d 组，失败 %d 组）" % (OUT, total, len(failed)))
    return 0


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>v2.0 运行结果证据</title>
<style>
  :root {{
    --ink: #1b1c1e; --dim: #5f6368; --line: #e3e6ea;
    --bg: #ffffff; --soft: #f6f8fa;
    --ok: #146b56; --okbg: #e6f4ef;
    --bad: #b3261e; --badbg: #fdeceb;
    --accent: #146b56;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; background: var(--bg); color: var(--ink);
    font: 15px/1.65 "Segoe UI", "Microsoft YaHei", system-ui, sans-serif;
  }}
  header {{
    padding: 40px 40px 26px; border-bottom: 1px solid var(--line);
    background: var(--soft);
  }}
  h1 {{ margin: 0 0 8px; font-size: 26px; letter-spacing: .3px; }}
  .sub {{ color: var(--dim); font-size: 13px; }}
  .verdict {{
    display: inline-block; margin-top: 14px; padding: 6px 14px;
    border-radius: 999px; font-size: 13px; font-weight: 600;
  }}
  .verdict.ok {{ background: var(--okbg); color: var(--ok); }}
  .verdict.bad {{ background: var(--badbg); color: var(--bad); }}
  nav {{
    position: sticky; top: 0; z-index: 5; display: flex; flex-wrap: wrap;
    gap: 6px; padding: 12px 40px; background: rgba(255,255,255,.94);
    backdrop-filter: blur(6px); border-bottom: 1px solid var(--line);
  }}
  nav a {{
    font-size: 12.5px; color: var(--dim); text-decoration: none;
    padding: 4px 9px; border-radius: 6px; border: 1px solid var(--line);
  }}
  nav a:hover {{ color: var(--accent); border-color: var(--accent); }}
  main {{ padding: 8px 40px 80px; max-width: 1180px; }}
  section {{ padding: 30px 0 10px; border-bottom: 1px dashed var(--line); }}
  h2 {{
    font-size: 18px; margin: 0 0 10px; display: flex; align-items: center; gap: 10px;
  }}
  h2 .no {{
    font: 600 12px/1 ui-monospace, Consolas, monospace; color: #fff;
    background: var(--accent); padding: 5px 7px; border-radius: 5px;
  }}
  h2 .wk {{ font-size: 12px; color: var(--dim); font-weight: 400; }}
  .meta {{
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
    font-size: 12.5px; color: var(--dim); margin-bottom: 8px;
  }}
  .badge {{ font-size: 12px; padding: 3px 9px; border-radius: 999px; font-weight: 600; }}
  .badge.ok {{ background: var(--okbg); color: var(--ok); }}
  .badge.bad {{ background: var(--badbg); color: var(--bad); }}
  code {{
    font: 12.5px/1.5 ui-monospace, Consolas, "Cascadia Mono", monospace;
    background: var(--soft); padding: 2px 5px; border-radius: 4px;
  }}
  .cmd {{ margin: 6px 0 14px; }}
  .cmd code {{ display: inline-block; padding: 6px 10px; word-break: break-all; }}
  .out {{ font-size: 13.5px; }}
  details {{ margin: 10px 0; }}
  details summary {{
    cursor: pointer; font-size: 12.5px; color: var(--dim);
    padding: 6px 10px; border: 1px solid var(--line); border-radius: 8px;
    background: var(--soft); list-style-position: inside;
  }}
  details[open] summary {{ margin-bottom: 0; border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
  details pre {{ margin-top: 0; border-top-left-radius: 0; border-top-right-radius: 0; }}
  pre {{
    background: var(--soft); border: 1px solid var(--line); border-radius: 8px;
    padding: 12px 14px; overflow-x: auto; white-space: pre-wrap; word-break: break-word;
    font: 12.5px/1.6 ui-monospace, Consolas, monospace; margin: 10px 0;
  }}
  .tw {{ overflow-x: auto; margin: 12px 0; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 12.5px; }}
  th, td {{
    border: 1px solid var(--line); padding: 6px 9px; text-align: left;
    vertical-align: top;
  }}
  th {{ background: var(--soft); font-weight: 600; white-space: nowrap; }}
  tbody tr:nth-child(even) {{ background: #fafbfc; }}
  td {{ font-family: ui-monospace, Consolas, monospace; }}
  tr.pass td {{ color: var(--ink); }}
  tr.pass td:last-child {{ color: var(--ok); font-weight: 700; }}
  tr.fail td {{ background: var(--badbg); }}
  tr.fail td:last-child {{ color: var(--bad); font-weight: 700; }}
  footer {{ padding: 30px 40px; color: var(--dim); font-size: 12.5px; }}
  @media print {{
    nav {{ display: none; }}
    section {{ break-inside: avoid; }}
    body {{ font-size: 11pt; }}
  }}
</style>
</head>
<body>
<header>
  <h1>v2.0 运行结果证据</h1>
  <div class="sub">
    课程《数据库编程与事务处理》第 10—13 周　·　{total} 组自动采证　·　生成时间 {now}
  </div>
  <div class="verdict {verdict_cls}">{verdict}：{total} 组里失败 {fail} 组</div>
</header>
<nav>{nav}</nav>
<main>
{sections}
</main>
<footer>
  判定口径：以每组命令的退出码为准，不看输出里有没有 PASS 字样。
  原始输出在 result/ 同目录的 .txt 文件里，本页只做排版，不改数字。
</footer>
</body>
</html>
"""

if __name__ == "__main__":
    sys.exit(main())
