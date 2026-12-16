# -*- coding: utf-8 -*-
"""第 14 周 run_llm.py 单元测试（不依赖外部 API Key，覆盖核心边界与安全门禁）。"""

from __future__ import annotations

from decimal import Decimal
import json
import pathlib
import sys

import pytest

WEEK14_DIR = pathlib.Path(__file__).resolve().parent
if str(WEEK14_DIR) not in sys.path:
    sys.path.insert(0, str(WEEK14_DIR))

import run_llm  # noqa: E402


def test_parse_questions_and_ignore_hints():
    md = """# 问题清单

### Q01 · 测试题一

- **难度**：基础
- **问题**：查询所有在售商品的编码和名称。
- **预期口径与易错点**：不要把这段提示发给模型。

### Q02 · 测试题二

- **难度**：进阶
- **问题**：统计每日有效销售额。
"""
    qs = run_llm.parse_questions(md)
    assert [q.qid for q in qs] == ["Q01", "Q02"]
    assert qs[0].difficulty == "基础"
    assert qs[0].text == "查询所有在售商品的编码和名称。"
    assert "不要把这段提示" not in qs[0].text


def test_parse_questions_rejects_duplicate_ids():
    md = """### Q01 · A
- **问题**：问题一
### Q01 · B
- **问题**：问题二
"""
    with pytest.raises(ValueError, match="重复题号"):
        run_llm.parse_questions(md)


def test_extract_sql_handles_fences_and_think_tags():
    raw = "<think>先想想表结构</think>\n```sql\nSELECT TOP (5) product_id FROM tbl_product;\n```"
    assert run_llm.extract_sql(raw) == "SELECT TOP (5) product_id FROM tbl_product;"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT product_code FROM tbl_product WHERE product_status = 'ON_SALE';",
        "-- 注释里出现 DELETE 不应误杀\nWITH cte AS (SELECT 1 AS n) SELECT n FROM cte;",
        "SELECT N'DROP TABLE test' AS label FROM tbl_product;",
    ],
)
def test_check_readonly_sql_allows_valid_queries(sql: str):
    verdict = run_llm.check_readonly_sql(sql)
    assert verdict.allowed, verdict.reason


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM tbl_order_header;",
        "SELECT * INTO tbl_tmp FROM tbl_product;",
        "SELECT 1; DROP TABLE tbl_member;",
        "EXEC usp_sales_report '2026-09-17', '2026-09-23';",
        "UPDATE tbl_ingredient SET qty_on_hand = 0;",
        "   -- 只有注释",
    ],
)
def test_check_readonly_sql_blocks_unsafe_statements(sql: str):
    verdict = run_llm.check_readonly_sql(sql)
    assert not verdict.allowed


def test_compare_results_normalizes_decimal_and_detects_order_diff():
    ref = run_llm.QueryResult(
        columns=("code", "amt"),
        rows=(("P001", Decimal("10.00")), ("P002", Decimal("20.50"))),
        elapsed_ms=1.0,
    )
    same = run_llm.QueryResult(
        columns=("code", "amt"),
        rows=(("P001", Decimal("10.0000")), ("P002", Decimal("20.5"))),
        elapsed_ms=1.2,
    )
    swapped = run_llm.QueryResult(
        columns=("code", "amt"),
        rows=(("P002", Decimal("20.50")), ("P001", Decimal("10.00"))),
        elapsed_ms=1.2,
    )
    assert run_llm.compare_results(same, ref).status == "EXACT_MATCH"
    assert run_llm.compare_results(swapped, ref).status == "ROW_SET_MATCH_ORDER_DIFF"


def test_run_generate_writes_bom_crlf_and_never_leaks_api_key(tmp_path: pathlib.Path):
    schema = tmp_path / "schema-context.md"
    questions = tmp_path / "questions.md"
    prompt = tmp_path / "prompt-v1.md"
    out_dir = tmp_path / "sql" / "round1"

    schema.write_text("# schema\n", encoding="utf-8")
    questions.write_text("### Q01 · 测试\n- **难度**：基础\n- **问题**：查商品数。\n", encoding="utf-8")
    prompt.write_text(
        "<!-- SYSTEM -->\n只出 SELECT。\n<!-- USER -->\n{{SCHEMA_CONTEXT}}\n{{QUESTION}}\n",
        encoding="utf-8",
    )

    secret_key = "sk-test-super-secret-value"
    cfg = run_llm.LlmConfig(
        base_url="https://api.example.com/v1",
        api_key=secret_key,
        model="demo-model",
        temperature=0.0,
        max_tokens=512,
        timeout_sec=30.0,
        api_key_source="env:LLM_API_KEY",
    )

    def fake_caller(_cfg, _msgs):
        return "```sql\nSELECT COUNT(*) AS cnt FROM tbl_product;\n```", {
            "elapsed_ms": 12.5,
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "finish_reason": "stop",
        }

    run_llm.run_generate(
        round_name="round1",
        schema_path=schema,
        questions_path=questions,
        prompt_path=prompt,
        out_dir=out_dir,
        config=cfg,
        only=None,
        dry_run=False,
        llm_caller=fake_caller,
    )

    sql_bytes = (out_dir / "q01.sql").read_bytes()
    assert sql_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in sql_bytes

    cfg_text = (out_dir / "run-config.json").read_text(encoding="utf-8")
    assert secret_key not in cfg_text
    cfg_data = json.loads(cfg_text)
    assert cfg_data["question_count"] == 1
    assert cfg_data["items"][0]["safety_ok"] is True


def test_diff_rounds_detects_improved_and_regressed():
    r1 = {
        "items": [
            {"qid": "Q01", "status": "EXACT_MATCH"},
            {"qid": "Q02", "status": "MISMATCH"},
            {"qid": "Q03", "status": "EXACT_MATCH"},
        ]
    }
    r2 = {
        "items": [
            {"qid": "Q01", "status": "EXACT_MATCH"},
            {"qid": "Q02", "status": "EXACT_MATCH"},
            {"qid": "Q03", "status": "MISMATCH"},
        ]
    }
    res = run_llm.diff_rounds(r1, r2)
    assert res["round1_pass"] == 2
    assert res["round2_pass"] == 2
    assert res["improved"] == ["Q02"]
    assert res["regressed"] == ["Q03"]


def test_collect_stream_chunks_and_omni_defaults(monkeypatch):
    from types import SimpleNamespace

    chunks = [
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="SELECT "), finish_reason=None)],
            usage=None,
        ),
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="1;"), finish_reason="stop")],
            usage=None,
        ),
        SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3, total_tokens=13),
        ),
    ]
    text, meta = run_llm.collect_stream_chunks(chunks)
    assert text == "SELECT 1;"
    assert meta == {
        "prompt_tokens": 10,
        "completion_tokens": 3,
        "total_tokens": 13,
        "finish_reason": "stop",
    }

    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-dash-demo")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    args = run_llm.build_parser().parse_args(
        ["generate", "--round", "round1", "--model", "qwen3.8-omni-flash"]
    )
    cfg = run_llm.resolve_llm_config(args)
    assert cfg.api_key_source == "env:DASHSCOPE_API_KEY"
    assert cfg.base_url == "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1"
    assert cfg.stream is True
    assert cfg.modalities == ("text",)


def test_check_sql_style_flags_round1_defects_and_passes_clean_sql():
    bad_sql = """
    WITH CategorySales AS (
        SELECT p.product_id, CAST(SUM(od.subtotal) AS decimal(18, 2)) AS [金额]
        FROM dbo.tbl_product AS p
        JOIN tbl_order_detail AS od ON p.product_id = od.product_id
        GROUP BY p.product_id
    )
    SELECT product_id, [金额] FROM CategorySales;
    """
    issues = set(run_llm.check_sql_style(bad_sql))
    assert issues == {
        "NON_ASCII_ALIAS",
        "LOWERCASE_TYPE",
        "NON_STANDARD_MONEY_SCALE",
        "DBO_PREFIX",
        "IMPLICIT_JOIN",
        "PASCAL_CASE_CTE",
    }

    clean_sql = """
    WITH category_sales AS (
        SELECT p.product_id, CAST(SUM(od.subtotal) AS DECIMAL(10,2)) AS total_subtotal
        FROM tbl_product AS p
        INNER JOIN tbl_order_detail AS od ON p.product_id = od.product_id
        GROUP BY p.product_id
    )
    SELECT product_id, total_subtotal FROM category_sales;
    """
    assert run_llm.check_sql_style(clean_sql) == []
