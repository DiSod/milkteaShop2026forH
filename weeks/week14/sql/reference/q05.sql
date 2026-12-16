/* ============================================================
 * 脚本：q05.sql
 * 用途：Q05 参考查询 —— 查询积分余额排名前 10 位的会员
 * 口径：按 points_balance DESC, member_code ASC 取 TOP (10)
 * ============================================================ */
SELECT TOP (10)
    m.member_code,
    m.member_name,
    m.register_date,
    m.points_balance
FROM tbl_member AS m
ORDER BY
    m.points_balance DESC,
    m.member_code ASC;
