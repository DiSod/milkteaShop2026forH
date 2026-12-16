/* ============================================================
 * 题号：Q05 · 会员积分余额 Top 10
 * 轮次：round1
 * 模型：qwen3.8-omni-flash
 * 模板：prompt-v1.md
 * 生成时间：2026-12-16 10:32:04
 * 说明：由 run_llm.py 自动落盘（UTF-8 with BOM + CRLF）
 * ============================================================ */
SELECT TOP (10)
    m.member_code AS 会员号,
    m.member_name AS 会员姓名,
    m.register_date AS 注册日期,
    m.points_balance AS 积分余额
FROM dbo.tbl_member AS m
ORDER BY m.points_balance DESC, m.member_code ASC;
