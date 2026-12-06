/* ============================================================================
   第 13 周 · 并发控制实验
   实验 4 辅助 · 锁与等待记录（另开一个会话执行，只读）
   ----------------------------------------------------------------------------
   前置：任意时刻，尤其 A 持锁、B 等待时
   隔离：无
   步骤：1) 当前锁明细（资源类型/模式/状态/对象）2) 阻塞链 3) 会话隔离级别
   预期：能看到 `LCK_M_U` / `LCK_M_X`、`GRANT` 与 `WAIT`、`blocking_session_id` 指向对方
   恢复：无需
   ============================================================================ */
USE milktea_shop;
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;      -- 写 tbl_order_header 必须（过滤唯一索引要求）

/* ---- 1. 当前锁：资源类型、模式、授予/等待状态、落到哪张表哪个键 ---------- */
SELECT  r.session_id            AS 会话,
        r.blocking_session_id   AS 被谁阻塞,
        r.wait_type             AS 等待类型,
        r.wait_time             AS 已等待ms,
        r.wait_resource         AS 等待资源,
        DB_NAME(l.resource_database_id) AS 库,
        OBJECT_NAME(l.resource_associated_entity_id, l.resource_database_id) AS 对象,
        l.resource_type         AS 资源类型,
        l.request_mode          AS 模式,
        l.request_status        AS 状态
FROM sys.dm_tran_locks l
LEFT JOIN sys.dm_exec_requests r ON r.session_id = l.request_session_id
WHERE l.resource_database_id = DB_ID()
ORDER BY l.request_session_id, l.resource_type;

/* ---- 2. 阻塞链（谁等谁） ------------------------------------------------- */
SELECT  r.session_id AS 等待者, r.blocking_session_id AS 阻塞者,
        r.wait_type, r.wait_time AS 等待ms, r.status, r.command,
        SUBSTRING(t.text, (r.statement_start_offset/2)+1, 120) AS 当前语句
FROM sys.dm_exec_requests r
OUTER APPLY sys.dm_exec_sql_text(r.sql_handle) t
WHERE r.session_id <> @@SPID AND r.blocking_session_id <> 0;

/* ---- 3. 各会话隔离级别（任务①要求记录） --------------------------------- */
SELECT  s.session_id, s.login_name, s.status,
        CASE s.transaction_isolation_level
             WHEN 0 THEN 'UNSPECIFIED' WHEN 1 THEN 'READ UNCOMMITTED'
             WHEN 2 THEN 'READ COMMITTED' WHEN 3 THEN 'REPEATABLE READ'
             WHEN 4 THEN 'SERIALIZABLE'  WHEN 5 THEN 'SNAPSHOT' END AS 隔离级别,
        (SELECT COUNT(*) FROM sys.dm_tran_session_transactions t WHERE t.session_id = s.session_id) AS 未提交事务数
FROM sys.dm_exec_sessions s
WHERE s.is_user_process = 1 AND s.session_id <> @@SPID
ORDER BY s.session_id;

/* ---- 4. 关系速记：把上面「阻塞者 → 等待者」画成文字图 ------------------- */
PRINT N'示例：A 持 P 等 Q、B 持 Q 等 P  →  A --(P)--> [持] ; A --(Q)--> [等] <--(Q)-- B ; B --(P)--> [等] <-- A';
