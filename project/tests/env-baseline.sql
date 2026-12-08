/* ============================================================
 * 脚本：tests/env-baseline.sql
 * 用途：环境基线取证 —— 版本、实例、数据库选项（RCSI / 快照隔离）、
 *       当前会话隔离级别与 SPID、对象计数快照
 * 依赖：00-bootstrap ~ 11-migration（全库就绪）
 * 阶段：第 13 周（课程要求「记录 SQL Server 版本、各会话隔离级别和
 *       数据库 READ_COMMITTED_SNAPSHOT 设置」）
 * 幂等：是（只读，不写任何表）
 * 用法：sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -d milktea_shop -i tests\env-baseline.sql
 * ============================================================ */
SET NOCOUNT ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

PRINT N'=== 环境基线 ===';
PRINT N'';

SELECT
    @@SPID                                                     AS 会话SPID,
    CAST(SERVERPROPERTY('MachineName')    AS NVARCHAR(32))     AS 实例主机,
    CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(24))     AS 产品版本号,
    CAST(SERVERPROPERTY('Edition')        AS NVARCHAR(32))     AS 版本类型,
    /* @@VERSION 含换行，先压成一行再截断，否则 sqlcmd 会把结果拆成两段 */
    LEFT(REPLACE(REPLACE(REPLACE(CONVERT(NVARCHAR(400), @@VERSION),
           NCHAR(13), N' '), NCHAR(10), N' '), NCHAR(9), N' '), 52) AS 版本首行;
GO

PRINT N'--- 数据库选项（并发实验的前提） ---';
SELECT
    CAST(DB_NAME() AS NVARCHAR(32))                                      AS 数据库,
    CAST(DATABASEPROPERTYEX(DB_NAME(), 'Collation') AS NVARCHAR(32))      AS 排序规则,
    is_read_committed_snapshot_on                                        AS RCSI_开启,
    CAST(snapshot_isolation_state_desc AS NVARCHAR(24))                  AS 快照隔离状态,
    compatibility_level                                                  AS 兼容级别
FROM sys.databases
WHERE name = DB_NAME();
GO

PRINT N'--- 当前会话隔离级别 ---';
/* 注意：SESSIONPROPERTY('transaction_isolation') 不是受支持的属性（返回 NULL），
   真实隔离级别要从 sys.dm_exec_sessions 读。
   1=READ UNCOMMITTED 2=READ COMMITTED 3=REPEATABLE READ 4=SERIALIZABLE 5=SNAPSHOT */
SELECT
    s.transaction_isolation_level         AS 隔离级别代码,
    CASE s.transaction_isolation_level
         WHEN 1 THEN N'READ UNCOMMITTED'
         WHEN 2 THEN N'READ COMMITTED'
         WHEN 3 THEN N'REPEATABLE READ'
         WHEN 4 THEN N'SERIALIZABLE'
         WHEN 5 THEN N'SNAPSHOT'
         ELSE N'未知'
    END                                   AS 隔离级别,
    /* 说明：READ COMMITTED 且 RCSI=0 时，读会拿共享锁、写持有排他锁直到提交 */
    /* SESSIONPROPERTY 返回 sql_variant，不 CAST 的话 sqlcmd 会按 8000 字符宽排版 */
    CAST(SESSIONPROPERTY('ANSI_NULLS')        AS INT) AS ANSI_NULLS,
    CAST(SESSIONPROPERTY('ANSI_PADDING')      AS INT) AS ANSI_PADDING,
    CAST(SESSIONPROPERTY('QUOTED_IDENTIFIER') AS INT) AS QUOTED_IDENTIFIER,
    CAST(s.host_name    AS NVARCHAR(32))  AS 客户端主机,
    CAST(s.program_name AS NVARCHAR(32))  AS 客户端程序
FROM sys.dm_exec_sessions AS s
WHERE s.session_id = @@SPID;
GO

PRINT N'--- 对象计数快照 ---';
SELECT
    (SELECT COUNT(*) FROM sys.tables  WHERE schema_id = SCHEMA_ID('dbo'))       AS 表,
    (SELECT COUNT(*) FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id
      WHERE t.schema_id = SCHEMA_ID('dbo'))                                     AS 字段,
    (SELECT COUNT(*) FROM sys.foreign_keys WHERE schema_id = SCHEMA_ID('dbo'))  AS 外键,
    (SELECT COUNT(*) FROM sys.check_constraints WHERE schema_id = SCHEMA_ID('dbo')) AS CHECK约束,
    /* 与 99-rebuild.sql 的口径一致：tbl_* 表上 ix_* 命名的业务索引 */
    (SELECT COUNT(*) FROM sys.indexes
      WHERE name LIKE N'ix[_]%'
        AND object_id IN (SELECT object_id FROM sys.tables WHERE name LIKE N'tbl[_]%')) AS 业务索引,
    (SELECT COUNT(*) FROM sys.views WHERE schema_id = SCHEMA_ID('dbo'))         AS 视图,
    (SELECT COUNT(*) FROM sys.database_principals
      WHERE type = 'R' AND name LIKE N'role[_]%')                               AS 安全角色,
    (SELECT COUNT(*) FROM sys.triggers WHERE is_disabled = 0)                   AS 启用触发器,
    (SELECT COUNT(*) FROM sys.procedures WHERE schema_id = SCHEMA_ID('dbo'))    AS 存储过程,
    (SELECT COUNT(*) FROM sys.objects WHERE type IN ('FN','IF','TF') AND schema_id = SCHEMA_ID('dbo')) AS 函数;
GO

PRINT N'=== 环境基线结束 ===';
PRINT N'';
PRINT N'结论：环境基线已记录（版本、数据库选项、当前会话隔离级别、对象计数）。';
