# -*- coding: utf-8 -*-
"""第 14 周「自然语言转 SQL」批量调用与实库自动核对工具。

功能：
1. generate：读取 schema-context.md + questions.md + 提示模板（如 prompt-v1.md），
   调用 OpenAI 兼容接口逐题生成 SQL，落盘到 sql/<round>/q01.sql..q15.sql，
   并写出脱敏后的 run-config.json（绝不写入 API Key）。
   支持 --dry-run，在不配置 API Key 时验证题目解析、模板渲染与字符统计。
2. verify：对 sql/<round>/q*.sql 做只读安全校验并在本机 SQL Server milktea_shop 上
   只读执行；传入 --compare-reference 时与 sql/reference/q*.sql 逐题比对结果集，
   输出 verify-report.json 与可选 Markdown 汇总表。
3. diff：对比两轮 verify-report.json（如 round1 vs round2），统计正确数变化、
   修复题与「首轮对、改后错」回归题，生成 analysis.md 所需的对比草稿。

环境变量（OpenAI 兼容接口，不硬编码密钥）：
  LLM_API_KEY   （回退读取 OPENAI_API_KEY / DASHSCOPE_API_KEY，并兼容 Windows 用户环境变量）
  LLM_BASE_URL  （回退读取 OPENAI_BASE_URL，默认 https://api.openai.com/v1）
  LLM_MODEL     （回退读取 OPENAI_MODEL）
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
import datetime
from decimal import Decimal
import hashlib
import json
import os
import pathlib
import re
import sys
import time
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import urlparse


WEEK14_DIR = pathlib.Path(__file__).resolve().parent
DEFAULT_SCHEMA_PATH = WEEK14_DIR / "schema-context.md"
DEFAULT_QUESTIONS_PATH = WEEK14_DIR / "questions.md"
DEFAULT_PROMPT_PATH = WEEK14_DIR / "prompt-v1.md"
SQL_ROOT = WEEK14_DIR / "sql"

SERVER = r".\SQLEXPRESS"
DATABASE = "milktea_shop"
CONN_STR = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    f"SERVER={SERVER};DATABASE={DATABASE};"
    "Trusted_Connection=yes;TrustServerCertificate=yes;"
)

SYSTEM_MARKER = "<!-- SYSTEM -->"
USER_MARKER = "<!-- USER -->"
REQUIRED_PLACEHOLDERS = ("{{SCHEMA_CONTEXT}}", "{{QUESTION}}")

FORBIDDEN_SQL_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "EXEC",
    "EXECUTE",
    "GRANT",
    "REVOKE",
    "DENY",
    "INTO",
    "WAITFOR",
    "SHUTDOWN",
    "BULK",
    "OPENROWSET",
    "OPENDATASOURCE",
    "XP_CMDSHELL",
    "DBCC",
    "BACKUP",
    "RESTORE",
)


@dataclass(frozen=True)
class Question:
    qid: str
    title: str
    difficulty: str
    text: str


@dataclass(frozen=True)
class LlmConfig:
    base_url: str
    api_key: str
    model: str
    temperature: float
    max_tokens: int
    timeout_sec: float
    api_key_source: str
    stream: bool = False
    modalities: tuple[str, ...] = ()


@dataclass(frozen=True)
class SqlSafetyVerdict:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    elapsed_ms: float


@dataclass(frozen=True)
class CompareVerdict:
    status: str
    detail: str


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_utf8_crlf(path: pathlib.Path, text: str, *, bom: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    encoding = "utf-8-sig" if bom else "utf-8"
    path.write_bytes(normalized.encode(encoding))


def sanitize_base_url(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return url
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    path = parsed.path or ""
    return f"{parsed.scheme}://{host}{port}{path}"


def parse_questions(markdown_text: str) -> list[Question]:
    """从 questions.md 解析全部题目块（只抽取自然语言问题，绝不包含核对提示）。"""
    heading_re = re.compile(r"^###\s+(Q\d{2})\s*[·\-:]\s*(.+?)\s*$", re.MULTILINE)
    matches = list(heading_re.finditer(markdown_text))
    if not matches:
        raise ValueError("questions.md 中未找到形如 '### Q01 · 标题' 的题目分段。")

    questions: list[Question] = []
    seen_ids: set[str] = set()
    for idx, match in enumerate(matches):
        qid = match.group(1).upper()
        title = match.group(2).strip()
        if qid in seen_ids:
            raise ValueError(f"发现重复题号：{qid}")
        seen_ids.add(qid)

        block_start = match.end()
        block_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown_text)
        block = markdown_text[block_start:block_end]

        diff_match = re.search(r"^-\s+\*\*难度\*\*[：:]\s*(.+?)\s*$", block, re.MULTILINE)
        prompt_match = re.search(r"^-\s+\*\*问题\*\*[：:]\s*(.+?)\s*$", block, re.MULTILINE)
        if not prompt_match:
            raise ValueError(f"题目 {qid} 缺少 '- **问题**：...' 字段。")

        difficulty = diff_match.group(1).strip() if diff_match else "未标注"
        text = prompt_match.group(1).strip()
        if not text:
            raise ValueError(f"题目 {qid} 的问题内容为空。")

        questions.append(Question(qid=qid, title=title, difficulty=difficulty, text=text))
    return questions


def parse_prompt_template(template_text: str) -> tuple[str, str]:
    """解析带 <!-- SYSTEM --> / <!-- USER --> 标记的提示词模板。"""
    for placeholder in REQUIRED_PLACEHOLDERS:
        if placeholder not in template_text:
            raise ValueError(f"提示模板缺少必需占位符：{placeholder}")

    if SYSTEM_MARKER in template_text and USER_MARKER in template_text:
        after_sys = template_text.split(SYSTEM_MARKER, 1)[1]
        system_part, user_part = after_sys.split(USER_MARKER, 1)
        return system_part.strip(), user_part.strip()
    return "", template_text.strip()


def render_messages(
    system_tpl: str,
    user_tpl: str,
    schema_context: str,
    question: Question,
) -> list[dict[str, str]]:
    def _fill(tpl: str) -> str:
        return (
            tpl.replace("{{SCHEMA_CONTEXT}}", schema_context.strip())
            .replace("{{QUESTION}}", question.text.strip())
            .replace("{{QUESTION_ID}}", question.qid)
        )

    messages: list[dict[str, str]] = []
    if system_tpl:
        messages.append({"role": "system", "content": _fill(system_tpl)})
    messages.append({"role": "user", "content": _fill(user_tpl)})
    return messages


def extract_sql(raw_response: str) -> str:
    """从模型原始回复中提取纯 SQL（剥离思维链标签与 Markdown 代码围栏）。"""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_response, flags=re.DOTALL | re.IGNORECASE).strip()
    sql_fence = re.search(r"```sql\s*\r?\n(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if sql_fence:
        return sql_fence.group(1).strip()
    any_fence = re.search(r"```\s*\r?\n(.*?)```", cleaned, flags=re.DOTALL)
    if any_fence:
        return any_fence.group(1).strip()
    return cleaned


def strip_sql_comments_and_strings(sql: str) -> str:
    """将注释与字符串字面量替换为空格，保留外部语法词素供只读安全校验。"""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            i += 2
            while i < n and sql[i] not in ("\r", "\n"):
                i += 1
            out.append(" ")
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i = min(n, i + 2)
            out.append(" ")
            continue
        if ch == "'":
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append(" '' ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def check_readonly_sql(sql: str) -> SqlSafetyVerdict:
    """严格只读门禁：仅放行单条 SELECT 或 WITH ... SELECT 语句。"""
    stripped = strip_sql_comments_and_strings(sql).strip()
    if not stripped:
        return SqlSafetyVerdict(False, "SQL 内容为空")

    without_trailing_semi = stripped.rstrip().rstrip(";").strip()
    if ";" in without_trailing_semi:
        return SqlSafetyVerdict(False, "检测到多语句分号，只允许单条查询")

    first_token_match = re.match(r"^([A-Za-z_]+)", without_trailing_semi)
    if not first_token_match:
        return SqlSafetyVerdict(False, "无法识别首词关键字")
    first_token = first_token_match.group(1).upper()
    if first_token not in ("SELECT", "WITH"):
        return SqlSafetyVerdict(False, f"仅允许 SELECT 或 WITH 查询，实际首词为 {first_token}")

    upper_sql = without_trailing_semi.upper()
    for kw in FORBIDDEN_SQL_KEYWORDS:
        if re.search(rf"\b{kw}\b", upper_sql):
            return SqlSafetyVerdict(False, f"包含禁止关键字：{kw}")

    return SqlSafetyVerdict(True, "OK")


def check_sql_style(sql: str) -> list[str]:
    """对照 harness/conventions/02-sql-style.md 的确定性规范检查。"""
    stripped = strip_sql_comments_and_strings(sql)
    issues: list[str] = []

    if re.search(r"\[\s*[^\x00-\x7f][^\]]*\]", stripped) or re.search(
        r"\bAS\s+[^\x00-\x7f]", stripped, flags=re.IGNORECASE
    ):
        issues.append("NON_ASCII_ALIAS")

    if re.search(
        r"\b(?:decimal|numeric|varchar|nvarchar|datetime2|int|bigint)\s*\(",
        stripped,
    ):
        issues.append("LOWERCASE_TYPE")

    if re.search(r"\bDECIMAL\s*\(\s*18\s*,\s*2\s*\)", stripped, flags=re.IGNORECASE):
        issues.append("NON_STANDARD_MONEY_SCALE")

    if re.search(r"\bdbo\.tbl_", stripped, flags=re.IGNORECASE):
        issues.append("DBO_PREFIX")

    if re.search(
        r"(?<!INNER\s)(?<!LEFT\s)(?<!RIGHT\s)(?<!FULL\s)(?<!CROSS\s)(?<!OUTER\s)\bJOIN\b",
        stripped,
        flags=re.IGNORECASE,
    ):
        issues.append("IMPLICIT_JOIN")

    cte_names = re.findall(r"(?:\bWITH|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s*\(", stripped, flags=re.IGNORECASE)
    if any(re.search(r"[A-Z]", name) for name in cte_names):
        issues.append("PASCAL_CASE_CTE")

    return issues


def normalize_cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, Decimal):
        normalized = value.normalize()
        # 避免科学计数法（如 0E-2 -> 0，100.00 -> 100）
        s = format(normalized, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s if s != "-0" else "0"
    if isinstance(value, float):
        return normalize_cell(Decimal(str(round(value, 6))))
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip()
    return str(value)


def normalize_rows(rows: Sequence[Sequence[Any]]) -> list[tuple[Any, ...]]:
    return [tuple(normalize_cell(cell) for cell in row) for row in rows]


def compare_results(candidate: QueryResult, reference: QueryResult) -> CompareVerdict:
    if len(candidate.columns) != len(reference.columns):
        return CompareVerdict(
            "MISMATCH",
            f"列数不一致：实测 {len(candidate.columns)} 列 vs 基准 {len(reference.columns)} 列",
        )

    cand_rows = normalize_rows(candidate.rows)
    ref_rows = normalize_rows(reference.rows)
    if len(cand_rows) != len(ref_rows):
        return CompareVerdict(
            "MISMATCH",
            f"行数不一致：实测 {len(cand_rows)} 行 vs 基准 {len(ref_rows)} 行",
        )

    if cand_rows == ref_rows:
        return CompareVerdict("EXACT_MATCH", f"完全一致（{len(ref_rows)} 行 × {len(ref_rows[0]) if ref_rows else len(reference.columns)} 列）")

    if Counter(cand_rows) == Counter(ref_rows):
        return CompareVerdict("ROW_SET_MATCH_ORDER_DIFF", f"行集合一致但排序不同（{len(ref_rows)} 行）")

    for idx, (c_row, r_row) in enumerate(zip(cand_rows, ref_rows), start=1):
        if c_row != r_row:
            return CompareVerdict(
                "MISMATCH",
                f"第 {idx} 行数据不一致：实测={c_row} vs 基准={r_row}",
            )
    return CompareVerdict("MISMATCH", "结果不一致")


def read_env_with_winreg(name: str) -> str:
    val = os.environ.get(name, "")
    if val:
        return val
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        for root, sub in (
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(root, sub) as rk:
                    reg_val, _ = winreg.QueryValueEx(rk, name)
                    if reg_val:
                        return str(reg_val)
            except OSError:
                continue
    except Exception:
        return ""
    return ""


def resolve_llm_config(args: argparse.Namespace) -> LlmConfig:
    api_key = ""
    api_key_source = "unset"
    if args.api_key:
        api_key = args.api_key
        api_key_source = "cli:--api-key"
    else:
        for env_name in ("LLM_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY"):
            candidate = read_env_with_winreg(env_name)
            if candidate:
                api_key = candidate
                api_key_source = f"env:{env_name}"
                break

    base_url = (
        args.base_url
        or read_env_with_winreg("LLM_BASE_URL")
        or read_env_with_winreg("OPENAI_BASE_URL")
        or (
            "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1"
            if api_key_source == "env:DASHSCOPE_API_KEY"
            else "https://api.openai.com/v1"
        )
    )
    model = (
        args.model
        or read_env_with_winreg("LLM_MODEL")
        or read_env_with_winreg("OPENAI_MODEL")
        or ""
    )

    if not args.dry_run:
        if not api_key:
            raise ValueError(
                "未设置 API Key。请配置环境变量 LLM_API_KEY、OPENAI_API_KEY 或 DASHSCOPE_API_KEY。"
            )
        if not model:
            raise ValueError("未指定模型名。请传入 --model 或配置环境变量 LLM_MODEL（或 OPENAI_MODEL）。")

    is_omni = "omni" in model.lower()
    raw_modalities = getattr(args, "modalities", None)
    if raw_modalities:
        modalities = tuple(m.strip() for m in raw_modalities.split(",") if m.strip())
    elif is_omni:
        modalities = ("text",)
    else:
        modalities = ()

    stream = bool(getattr(args, "stream", False) or is_omni)

    return LlmConfig(
        base_url=base_url,
        api_key=api_key,
        model=model or "DRY_RUN_MODEL",
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        timeout_sec=args.timeout_sec,
        api_key_source=api_key_source,
        stream=stream,
        modalities=modalities,
    )


def collect_stream_chunks(chunks: Iterable[Any]) -> tuple[str, dict[str, Any]]:
    parts: list[str] = []
    finish_reason: str | None = None
    usage = None
    for chunk in chunks:
        choices = getattr(chunk, "choices", None) or []
        if choices:
            delta = getattr(choices[0], "delta", None)
            piece = getattr(delta, "content", None) if delta is not None else None
            if piece:
                parts.append(piece)
            if getattr(choices[0], "finish_reason", None):
                finish_reason = choices[0].finish_reason
        chunk_usage = getattr(chunk, "usage", None)
        if chunk_usage is not None:
            usage = chunk_usage
    meta = {
        "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
        "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
        "total_tokens": getattr(usage, "total_tokens", None) if usage else None,
        "finish_reason": finish_reason,
    }
    return "".join(parts), meta


def call_openai_compatible(
    config: LlmConfig,
    messages: list[dict[str, str]],
) -> tuple[str, dict[str, Any]]:
    from openai import OpenAI

    client = OpenAI(
        api_key=config.api_key,
        base_url=config.base_url,
        timeout=config.timeout_sec,
    )
    kwargs: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
    }
    if config.modalities:
        kwargs["modalities"] = list(config.modalities)

    t0 = time.perf_counter()
    if config.stream:
        kwargs["stream"] = True
        kwargs["stream_options"] = {"include_usage": True}
        stream_resp = client.chat.completions.create(**kwargs)
        content, stream_meta = collect_stream_chunks(stream_resp)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return content, {"elapsed_ms": elapsed_ms, **stream_meta}

    resp = client.chat.completions.create(**kwargs)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    content = (resp.choices[0].message.content or "") if resp.choices else ""
    usage = resp.usage
    meta = {
        "elapsed_ms": elapsed_ms,
        "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
        "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
        "total_tokens": getattr(usage, "total_tokens", None) if usage else None,
        "finish_reason": resp.choices[0].finish_reason if resp.choices else None,
    }
    return content, meta


def format_generated_sql_file(
    question: Question,
    round_name: str,
    model: str,
    prompt_file: str,
    sql_body: str,
    generated_at: str,
) -> str:
    header = (
        "/* ============================================================\n"
        f" * 题号：{question.qid} · {question.title}\n"
        f" * 轮次：{round_name}\n"
        f" * 模型：{model}\n"
        f" * 模板：{prompt_file}\n"
        f" * 生成时间：{generated_at}\n"
        " * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）\n"
        " * ============================================================ */\n"
    )
    return header + sql_body.strip() + "\n"


def filter_questions(questions: list[Question], only: str | None) -> list[Question]:
    if not only:
        return questions
    wanted = {item.strip().upper() for item in only.split(",") if item.strip()}
    selected = [q for q in questions if q.qid in wanted]
    missing = wanted - {q.qid for q in selected}
    if missing:
        raise ValueError(f"--only 包含未知题号：{sorted(missing)}")
    return selected


def run_generate(
    *,
    round_name: str,
    schema_path: pathlib.Path,
    questions_path: pathlib.Path,
    prompt_path: pathlib.Path,
    out_dir: pathlib.Path,
    config: LlmConfig,
    only: str | None,
    dry_run: bool,
    workers: int = 1,
    llm_caller: Callable[[LlmConfig, list[dict[str, str]]], tuple[str, dict[str, Any]]] = call_openai_compatible,
) -> dict[str, Any]:
    schema_text = schema_path.read_text(encoding="utf-8-sig")
    questions_text = questions_path.read_text(encoding="utf-8-sig")
    prompt_text = prompt_path.read_text(encoding="utf-8-sig")

    questions = filter_questions(parse_questions(questions_text), only)
    system_tpl, user_tpl = parse_prompt_template(prompt_text)

    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _run_one(q: Question) -> dict[str, Any]:
        messages = render_messages(system_tpl, user_tpl, schema_text, q)
        prompt_chars = sum(len(m["content"]) for m in messages)
        if dry_run:
            print(f"[DRY-RUN] {q.qid} ({q.difficulty}) | {q.title} | prompt={prompt_chars} chars", flush=True)
            return {
                "qid": q.qid,
                "title": q.title,
                "difficulty": q.difficulty,
                "prompt_chars": prompt_chars,
                "status": "DRY_RUN_OK",
            }

        raw_content, meta = llm_caller(config, messages)
        sql_body = extract_sql(raw_content)
        verdict = check_readonly_sql(sql_body)
        style_issues = check_sql_style(sql_body)

        sql_path = out_dir / f"{q.qid.lower()}.sql"
        raw_path = out_dir / "raw" / f"{q.qid.lower()}.txt"
        write_utf8_crlf(raw_path, raw_content, bom=False)
        write_utf8_crlf(
            sql_path,
            format_generated_sql_file(q, round_name, config.model, prompt_path.name, sql_body, generated_at),
            bom=True,
        )

        try:
            sql_file_rel = str(sql_path.relative_to(WEEK14_DIR)).replace("\\", "/")
        except ValueError:
            sql_file_rel = str(sql_path).replace("\\", "/")

        rec = {
            "qid": q.qid,
            "title": q.title,
            "difficulty": q.difficulty,
            "sql_file": sql_file_rel,
            "safety_ok": verdict.allowed,
            "safety_reason": verdict.reason,
            "style_issues": style_issues,
            **meta,
        }
        tag = "OK" if verdict.allowed else f"UNSAFE:{verdict.reason}"
        style_tag = "STYLE_OK" if not style_issues else f"STYLE:{','.join(style_issues)}"
        print(f"[{round_name}] {q.qid} | {tag} | {style_tag} | {meta.get('elapsed_ms')} ms", flush=True)
        return rec

    if dry_run or workers <= 1 or len(questions) <= 1:
        records = [_run_one(q) for q in questions]
    else:
        ordered: dict[str, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {pool.submit(_run_one, q): q.qid for q in questions}
            for fut in as_completed(future_map):
                rec = fut.result()
                ordered[rec["qid"]] = rec
        records = [ordered[q.qid] for q in questions]

    summary = {
        "round": round_name,
        "generated_at": generated_at,
        "dry_run": dry_run,
        "model": config.model,
        "base_url": sanitize_base_url(config.base_url),
        "api_key_source": config.api_key_source,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "timeout_sec": config.timeout_sec,
        "stream": config.stream,
        "modalities": list(config.modalities),
        "schema_file": schema_path.name,
        "schema_sha256": sha256_text(schema_text),
        "prompt_file": prompt_path.name,
        "prompt_sha256": sha256_text(prompt_text),
        "questions_file": questions_path.name,
        "question_count": len(records),
        "items": records,
    }

    if not dry_run:
        write_utf8_crlf(
            out_dir / "run-config.json",
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            bom=False,
        )
    return summary


def execute_readonly_query(conn: Any, sql: str) -> QueryResult:
    verdict = check_readonly_sql(sql)
    if not verdict.allowed:
        raise PermissionError(verdict.reason)

    t0 = time.perf_counter()
    cur = conn.cursor()
    try:
        cur.execute(sql)
        columns = tuple(col[0] for col in (cur.description or ()))
        rows = tuple(tuple(r) for r in cur.fetchall())
    finally:
        # 无论成功或失败均显式回滚，确保对实库零副作用
        conn.rollback()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return QueryResult(columns=columns, rows=rows, elapsed_ms=elapsed_ms)


def run_verify(
    *,
    round_name: str,
    round_dir: pathlib.Path,
    reference_dir: pathlib.Path | None,
    only: str | None,
    out_md: pathlib.Path | None,
    conn_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    sql_files = sorted(round_dir.glob("q[0-9][0-9].sql"))
    if not sql_files:
        raise FileNotFoundError(f"目录 {round_dir} 下未找到 q01.sql..q15.sql 文件。")

    if only:
        wanted = {item.strip().upper() for item in only.split(",") if item.strip()}
        sql_files = [p for p in sql_files if p.stem.upper() in wanted]

    if conn_factory is None:
        import pyodbc

        def _connect() -> Any:
            return pyodbc.connect(CONN_STR, autocommit=False)

        conn_factory = _connect

    items: list[dict[str, Any]] = []
    with conn_factory() as conn:
        for sql_path in sql_files:
            qid = sql_path.stem.upper()
            sql_text = sql_path.read_text(encoding="utf-8-sig")
            verdict = check_readonly_sql(sql_text)
            style_issues = check_sql_style(sql_text)
            if not verdict.allowed:
                items.append(
                    {
                        "qid": qid,
                        "status": "BLOCKED_UNSAFE",
                        "detail": verdict.reason,
                        "style_ok": not style_issues,
                        "style_issues": style_issues,
                        "row_count": None,
                        "elapsed_ms": None,
                    }
                )
                print(f"[VERIFY] {qid} | BLOCKED_UNSAFE | {verdict.reason}")
                continue

            try:
                cand_res = execute_readonly_query(conn, sql_text)
            except Exception as exc:
                items.append(
                    {
                        "qid": qid,
                        "status": "EXEC_ERROR",
                        "detail": str(exc).splitlines()[0],
                        "style_ok": not style_issues,
                        "style_issues": style_issues,
                        "row_count": None,
                        "elapsed_ms": None,
                    }
                )
                print(f"[VERIFY] {qid} | EXEC_ERROR | {str(exc).splitlines()[0]}")
                continue

            if reference_dir is None:
                items.append(
                    {
                        "qid": qid,
                        "status": "EXEC_OK",
                        "detail": f"{len(cand_res.rows)} 行 × {len(cand_res.columns)} 列",
                        "style_ok": not style_issues,
                        "style_issues": style_issues,
                        "columns": list(cand_res.columns),
                        "row_count": len(cand_res.rows),
                        "elapsed_ms": cand_res.elapsed_ms,
                        "sample_rows": [list(r) for r in normalize_rows(cand_res.rows[:3])],
                    }
                )
                print(f"[VERIFY] {qid} | EXEC_OK | {len(cand_res.rows)} rows | {cand_res.elapsed_ms} ms")
                continue

            ref_path = reference_dir / sql_path.name
            if not ref_path.exists():
                items.append(
                    {
                        "qid": qid,
                        "status": "NO_REFERENCE",
                        "detail": f"缺少基准文件 {ref_path.name}",
                        "style_ok": not style_issues,
                        "style_issues": style_issues,
                        "row_count": len(cand_res.rows),
                        "elapsed_ms": cand_res.elapsed_ms,
                    }
                )
                print(f"[VERIFY] {qid} | NO_REFERENCE")
                continue

            ref_sql = ref_path.read_text(encoding="utf-8-sig")
            ref_res = execute_readonly_query(conn, ref_sql)
            cmp_verdict = compare_results(cand_res, ref_res)
            items.append(
                {
                    "qid": qid,
                    "status": cmp_verdict.status,
                    "detail": cmp_verdict.detail,
                    "style_ok": not style_issues,
                    "style_issues": style_issues,
                    "columns": list(cand_res.columns),
                    "row_count": len(cand_res.rows),
                    "ref_row_count": len(ref_res.rows),
                    "elapsed_ms": cand_res.elapsed_ms,
                }
            )
            style_label = "STYLE_OK" if not style_issues else f"STYLE:{','.join(style_issues)}"
            print(f"[VERIFY] {qid} | {cmp_verdict.status} | {style_label} | {cmp_verdict.detail}")

    counts = Counter(item["status"] for item in items)
    style_pass_count = sum(1 for item in items if item.get("style_ok"))
    report = {
        "round": round_name,
        "verified_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "compared_with_reference": reference_dir is not None,
        "total": len(items),
        "status_counts": dict(counts),
        "style_pass_count": style_pass_count,
        "items": items,
    }
    write_utf8_crlf(
        round_dir / "verify-report.json",
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        bom=False,
    )

    if out_md is not None:
        lines = [
            f"# {round_name} 核对汇总",
            "",
            f"核对时间：{report['verified_at']}，共 {report['total']} 题（规范合规 {style_pass_count}/{report['total']}）。",
            "",
            "| 题号 | 数据比对 | 规范检查 | 行数 | 耗时(ms) | 说明 |",
            "|---|---|---|---:|---:|---|",
        ]
        for item in items:
            rc = "-" if item["row_count"] is None else str(item["row_count"])
            ms = "-" if item["elapsed_ms"] is None else str(item["elapsed_ms"])
            style_str = "OK" if item.get("style_ok") else ", ".join(item.get("style_issues", []))
            detail = str(item["detail"]).replace("|", "\\|")
            lines.append(f"| {item['qid']} | {item['status']} | {style_str} | {rc} | {ms} | {detail} |")
        write_utf8_crlf(out_md, "\n".join(lines) + "\n", bom=False)

    return report


def diff_rounds(r1_report: dict[str, Any], r2_report: dict[str, Any]) -> dict[str, Any]:
    r1_map = {item["qid"]: item for item in r1_report["items"]}
    r2_map = {item["qid"]: item for item in r2_report["items"]}
    all_qids = sorted(set(r1_map) | set(r2_map))

    pass_statuses = {"EXACT_MATCH"}
    improved: list[str] = []
    regressed: list[str] = []
    still_pass: list[str] = []
    still_fail: list[str] = []
    style_improved: list[str] = []
    style_regressed: list[str] = []
    r1_style_pass = 0
    r2_style_pass = 0
    rows: list[dict[str, Any]] = []

    for qid in all_qids:
        it1 = r1_map.get(qid, {})
        it2 = r2_map.get(qid, {})
        s1 = it1.get("status", "MISSING")
        s2 = it2.get("status", "MISSING")
        p1 = s1 in pass_statuses
        p2 = s2 in pass_statuses
        st1 = bool(it1.get("style_ok", False))
        st2 = bool(it2.get("style_ok", False))
        r1_style_pass += int(st1)
        r2_style_pass += int(st2)
        if not st1 and st2:
            style_improved.append(qid)
        elif st1 and not st2:
            style_regressed.append(qid)

        if not p1 and p2:
            outcome = "IMPROVED"
            improved.append(qid)
        elif p1 and not p2:
            outcome = "REGRESSED"
            regressed.append(qid)
        elif p1 and p2:
            outcome = "STILL_PASS"
            still_pass.append(qid)
        else:
            outcome = "STILL_FAIL"
            still_fail.append(qid)
        rows.append(
            {
                "qid": qid,
                "round1": s1,
                "round2": s2,
                "outcome": outcome,
                "round1_style": "OK" if st1 else ",".join(it1.get("style_issues", [])),
                "round2_style": "OK" if st2 else ",".join(it2.get("style_issues", [])),
            }
        )

    return {
        "round1_pass": len(still_pass) + len(regressed),
        "round2_pass": len(still_pass) + len(improved),
        "round1_style_pass": r1_style_pass,
        "round2_style_pass": r2_style_pass,
        "total": len(all_qids),
        "improved": improved,
        "regressed": regressed,
        "style_improved": style_improved,
        "style_regressed": style_regressed,
        "still_pass": still_pass,
        "still_fail": still_fail,
        "rows": rows,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="第 14 周「自然语言转 SQL」批量调用与核对工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="读取上下文与题目，调用模型生成 SQL 并落盘")
    p_gen.add_argument("--round", required=True, help="轮次目录名，如 round1 / round2")
    p_gen.add_argument("--prompt", default=str(DEFAULT_PROMPT_PATH), help="提示词模板路径（默认 prompt-v1.md）")
    p_gen.add_argument("--schema", default=str(DEFAULT_SCHEMA_PATH), help="模式上下文路径")
    p_gen.add_argument("--questions", default=str(DEFAULT_QUESTIONS_PATH), help="问题清单路径")
    p_gen.add_argument("--only", default=None, help="仅运行指定题号，逗号分隔，如 Q01,Q03")
    p_gen.add_argument("--base-url", default=None, help="OpenAI 兼容接口地址（默认读 LLM_BASE_URL / OPENAI_BASE_URL）")
    p_gen.add_argument("--api-key", default=None, help="API Key（建议用环境变量 LLM_API_KEY，勿写进仓库）")
    p_gen.add_argument("--model", default=None, help="模型名（默认读 LLM_MODEL / OPENAI_MODEL）")
    p_gen.add_argument("--temperature", type=float, default=0.0, help="采样温度（默认 0.0）")
    p_gen.add_argument("--max-tokens", type=int, default=1024, help="单题最大输出 token（默认 1024）")
    p_gen.add_argument("--timeout-sec", type=float, default=60.0, help="单次请求超时秒数（默认 60）")
    p_gen.add_argument("--stream", action="store_true", help="启用流式输出（含 omni 模型会自动启用）")
    p_gen.add_argument("--modalities", default=None, help="可选输出模态，逗号分隔，如 text（omni 模型默认 text）")
    p_gen.add_argument("--workers", type=int, default=1, help="并发请求数（默认 1；建议 1-4）")
    p_gen.add_argument("--dry-run", action="store_true", help="仅验证解析与模板渲染，不发起网络调用")

    p_ver = sub.add_parser("verify", help="对指定轮次 SQL 做只读检查并在实库执行/对比基准")
    p_ver.add_argument("--round", required=True, help="轮次目录名，如 reference / round1 / round2")
    p_ver.add_argument("--compare-reference", action="store_true", help="与 sql/reference 逐题比对结果集")
    p_ver.add_argument("--only", default=None, help="仅核对指定题号，逗号分隔")
    p_ver.add_argument("--out-md", default=None, help="可选：输出 Markdown 核对汇总表路径")

    p_diff = sub.add_parser("diff", help="对比两轮 verify-report.json，输出提升与回归题")
    p_diff.add_argument("--round1", default="round1", help="首轮目录名（默认 round1）")
    p_diff.add_argument("--round2", default="round2", help="二轮目录名（默认 round2）")
    p_diff.add_argument("--out-md", default=None, help="可选：输出 Markdown 对比表路径")
    return parser


def resolve_path(raw: str) -> pathlib.Path:
    p = pathlib.Path(raw)
    if p.is_absolute() or p.exists():
        return p
    candidate = WEEK14_DIR / raw
    return candidate if candidate.exists() else p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "generate":
        config = resolve_llm_config(args)
        run_generate(
            round_name=args.round,
            schema_path=resolve_path(args.schema),
            questions_path=resolve_path(args.questions),
            prompt_path=resolve_path(args.prompt),
            out_dir=SQL_ROOT / args.round,
            config=config,
            only=args.only,
            dry_run=args.dry_run,
            workers=max(1, args.workers),
        )
        return 0

    if args.command == "verify":
        round_dir = SQL_ROOT / args.round
        ref_dir = (SQL_ROOT / "reference") if args.compare_reference else None
        out_md = pathlib.Path(args.out_md) if args.out_md else None
        report = run_verify(
            round_name=args.round,
            round_dir=round_dir,
            reference_dir=ref_dir,
            only=args.only,
            out_md=out_md,
        )
        bad = [
            it for it in report["items"]
            if it["status"] not in ("EXEC_OK", "EXACT_MATCH")
        ]
        return 0 if not bad else 1

    if args.command == "diff":
        p1 = SQL_ROOT / args.round1 / "verify-report.json"
        p2 = SQL_ROOT / args.round2 / "verify-report.json"
        r1 = json.loads(p1.read_text(encoding="utf-8-sig"))
        r2 = json.loads(p2.read_text(encoding="utf-8-sig"))
        summary = diff_rounds(r1, r2)
        print(
            f"Data: Round1={summary['round1_pass']}/{summary['total']} -> "
            f"Round2={summary['round2_pass']}/{summary['total']} | "
            f"improved={summary['improved']} | regressed={summary['regressed']}\n"
            f"Style: Round1={summary['round1_style_pass']}/{summary['total']} -> "
            f"Round2={summary['round2_style_pass']}/{summary['total']} | "
            f"style_improved={summary['style_improved']} | style_regressed={summary['style_regressed']}"
        )
        if args.out_md:
            lines = [
                f"# {args.round1} vs {args.round2} 对比汇总",
                "",
                f"- 数据完全正确：{summary['round1_pass']} / {summary['total']} → {summary['round2_pass']} / {summary['total']}",
                f"- 工程规范合规：{summary['round1_style_pass']} / {summary['total']} → {summary['round2_style_pass']} / {summary['total']}",
                f"- 数据新通过：{', '.join(summary['improved']) or '无'}",
                f"- 数据首轮对、改后错（回归）：{', '.join(summary['regressed']) or '无'}",
                f"- 规范修复：{', '.join(summary['style_improved']) or '无'}",
                f"- 规范回归：{', '.join(summary['style_regressed']) or '无'}",
                "",
                "| 题号 | 首轮数据 | 二轮数据 | 数据变化 | 首轮规范 | 二轮规范 |",
                "|---|---|---|---|---|---|",
            ]
            for row in summary["rows"]:
                lines.append(
                    f"| {row['qid']} | {row['round1']} | {row['round2']} | {row['outcome']} | "
                    f"{row['round1_style']} | {row['round2_style']} |"
                )
            write_utf8_crlf(pathlib.Path(args.out_md), "\n".join(lines) + "\n", bom=False)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
