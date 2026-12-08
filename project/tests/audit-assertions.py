"""断言审计：把各测试套件里的断言抽出来，按"能不能失败"分类。

审计不追求读懂每一条断言的业务含义（那是人的活），只做机器能做的三件事：
  1. 数清每套件里有多少个断言点；
  2. 按形状分类：对撞式（actual vs expected）、区间式（>0、>=0）、存在式
     （IS NOT NULL）、异常式（pytest.raises）；
  3. 揪出**恒真嫌疑**：条件里没有比较符、`1=1`、`@x=@x`、`>= 0` 之类。

输出 Markdown 到 `project/tests/assertion-audit.md`，供人工逐条复核。
用法（仓库根目录）：
    python project/tests/audit-assertions.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SQL_SUITES = [
    ("project/tests/regression.sql", "回归（结构/数据/权限/触发器）"),
    ("project/sql/09-programmability/test-function.sql", "函数"),
    ("project/sql/09-programmability/test-procedure.sql", "存储过程"),
    ("project/sql/09-programmability/test-trigger.sql", "触发器"),
    ("project/sql/09-programmability/test-window.sql", "窗口函数"),
    ("project/sql/10-transaction/test-recursive.sql", "递归 CTE"),
]

PY_SUITES = sorted(Path(ROOT, "project/app/tests").glob("test_*.py"))

CMP = re.compile(r"(<>|>=|<=|!=|=|>|<)")
# 硬嫌疑：这类条件在任何数据下都成立，永远抓不到 bug
HARD = [
    (re.compile(r"^\s*\d+\s*=\s*\d+\s*$"), "常量自比"),
    (re.compile(r"^(\d+)\s*=\s*\1$"), "同一常量两边相等"),
    (re.compile(r"COUNT\(\*\)\s*=\s*COUNT\(\*\)", re.I), "COUNT(*)=COUNT(*)"),
    (re.compile(r">=\s*0(?!\s*[\.\d])"), ">= 0（计数不可能为负）"),
]
# 软嫌疑：只断言空/非空 —— 对返回 NULL 的函数是合理的，但抓不到数值错
SOFT_NULL = re.compile(r"^[\w\.\(\)\[\]']+\s+IS\s+(NOT\s+)?NULL$", re.I)


def norm(cond: str) -> str:
    return re.sub(r"\s+", " ", cond).strip()


def classify(cond: str) -> tuple[str, str]:
    """返回 (类别, 恒真嫌疑说明)。"""
    c = norm(cond)
    for rx, why in HARD:
        if rx.search(c):
            return "区间/存在式", "恒真：" + why
    m = re.match(r"^@(\w+)\s*(?:=|<>)\s*@(\w+)$", c)
    if m and m.group(1) == m.group(2):
        return "区间/存在式", "恒真：变量自比 @x=@x"
    if SOFT_NULL.match(c):
        return "存在式", "弱：只断言空/非空"
    if not CMP.search(c):
        if re.search(r"\b(in|not\s+in|is|is\s+not|not)\b|\ball\(|\bany\(|\bmatch\b", c):
            return "成员/真值式", ""  # in / is / not / all() 都是有效谓词
        return "无比较符", "条件里没有任何比较运算符"
    if re.search(r"CASE WHEN", c, re.I):
        return "嵌套", ""
    return "对撞式", ""


def scan_sql(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    rows: list[dict] = []
    # 形如 `CASE WHEN <cond> THEN 1` 的断言
    for m in re.finditer(r"CASE\s+WHEN\s+(.*?)\s+THEN\s+1\b", text, re.S | re.I):
        cond = m.group(1)
        if len(cond) > 400:
            continue
        cat, why = classify(cond)
        line = text[: m.start()].count("\n") + 1
        rows.append({"line": line, "cond": norm(cond)[:200], "cat": cat, "why": why})
    # 形如 `IF <cond>` 后面跟 BEGIN/PRINT 的门禁断言（回归里每条失败即 THROW）
    for m in re.finditer(r"^\s*IF\s+(.+?)\s*$", text, re.M):
        cond = m.group(1)
        if re.search(r"\bDROP\b", cond, re.I) or cond.upper().startswith("OBJECT_ID"):
            continue  # DDL 守卫，不是断言
        cat, why = classify(cond)
        line = text[: m.start()].count("\n") + 1
        rows.append({"line": line, "cond": norm(cond)[:200], "cat": cat, "why": why})
    return rows


def scan_py(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    rows: list[dict] = []
    for i, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if re.match(r"^assert\b", s):
            cat, why = classify(s[6:])
            rows.append({"line": i, "cond": norm(s)[:200], "cat": cat, "why": why})
        elif "pytest.raises" in s:
            rows.append({"line": i, "cond": norm(s)[:200], "cat": "异常式", "why": ""})
    return rows


def main() -> int:
    out: list[str] = []
    out.append("# 断言审计（机器扫描 + 人工复核）\n")
    out.append(
        "本文件由 `project/tests/audit-assertions.py` 生成。审计的是**断言本身能否失败**，"
        "不是业务对错；「恒真嫌疑」标记需要人工确认后整改。\n"
    )
    total = 0
    weak_total = 0
    out.append("## 汇总\n")
    out.append("| 套件 | 断言点 | 对撞式 | 区间/存在式 | 无比较符 | 恒真嫌疑 |")
    out.append("| --- | ---: | ---: | ---: | ---: | ---: |")

    detail: list[str] = []
    for rel, label in SQL_SUITES:
        p = Path(ROOT, rel)
        if not p.exists():
            continue
        rows = scan_sql(p)
        total += len(rows)
        cnt = {
            "对撞式": sum(1 for r in rows if r["cat"] == "对撞式"),
            "区间": sum(1 for r in rows if r["cat"] == "存在式/区间式"),
            "无比较符": sum(1 for r in rows if r["cat"] == "无比较符"),
        }
        weak = [r for r in rows if r["why"]]
        weak_total += len(weak)
        out.append(
            f"| {label} `{rel}` | {len(rows)} | {cnt['对撞式']} | {cnt['区间']} | "
            f"{cnt['无比较符']} | {len(weak)} |"
        )
        if weak:
            detail.append(f"### {label} `{rel}`\n")
            for r in weak:
                detail.append(f"- L{r['line']}：`{r['cond']}` → **{r['why']}**")

    for p in PY_SUITES:
        rows = scan_py(p)
        if not rows:
            continue
        total += len(rows)
        weak = [r for r in rows if r["why"]]
        weak_total += len(weak)
        out.append(
            f"| pytest `{p.name}` | {len(rows)} | "
            f"{sum(1 for r in rows if r['cat'] == '对撞式')} | "
            f"{sum(1 for r in rows if r['cat'] in ('存在式/区间式', '异常式'))} | "
            f"{sum(1 for r in rows if r['cat'] == '无比较符')} | {len(weak)} |"
        )
        if weak:
            detail.append(f"### pytest `{p.name}`\n")
            for r in weak:
                detail.append(f"- L{r['line']}：`{r['cond']}` → **{r['why']}**")

    out.append(f"\n合计断言点 **{total}**，恒真嫌疑 **{weak_total}**。\n")
    out.append("## 恒真嫌疑清单（需人工复核）\n")
    out.extend(detail if detail else ["（无）\n"])

    target = Path(ROOT, "project/tests/assertion-audit.md")
    marker = "<!-- HUMAN-TRIAGE -->"
    keep = ""
    if target.exists():
        prev = target.read_text(encoding="utf-8-sig")
        if marker in prev:
            keep = marker + prev.split(marker, 1)[1]  # 保留人工复核结论，重跑不丢
    body = "\n".join(out) + "\n" + keep
    target.write_text(body, encoding="utf-8", newline="\r\n")
    print(f"written {target} ; assertions={total} suspects={weak_total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
