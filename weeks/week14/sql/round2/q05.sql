/* ============================================================
 * 题号：Q05 · 会员积分余额 Top 10
 * 轮次：round2
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v2.md
 * 生成时间：2026-12-16 10:44:16
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT TOP (10)
    m.member_code AS member_code,
    m.member_name AS member_name,
    m.register_date AS register_date,
    m.points_balance AS points_balance
FROM tbl_member AS m
ORDER BY m.points_balance DESC, m.member_code ASC;
