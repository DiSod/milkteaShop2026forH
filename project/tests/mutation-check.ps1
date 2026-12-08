<#
.SYNOPSIS
    变异测试（负控）：故意破坏 10 处，验证测试真的会红。

.DESCRIPTION
    "测试全绿"本身不证明测试有效 —— 只有"改坏了就一定红"才证明。
    本脚本逐条注入变异 → 跑对应套件 → 期望失败 → 复原，最后汇总：

        注入 N 处 / 被捕获 M 处 / 未被捕获 K 处（盲区）

    捕获 = 目标套件出现了失败信号（退出码非 0，或输出里出现 ❌ / FAIL / 失败数 > 0）。
    未被捕获 = 测试仍然全绿，说明这条断言绑不住该行为，是真实盲区，必须补断言。

    每个变异跑完都用 project/sql/99-rebuild.sql 把库恢复到基线，
    所以脚本可以反复跑，也不依赖上一条变异的残留。

.PARAMETER Only
    只跑指定的变异编号，例如 -Only M04,M06

.PARAMETER SkipBaseline
    跳过开头/结尾的基线自检（调试时用；正式取证不要跳）

.EXAMPLE
    pwsh -File project/tests/mutation-check.ps1

.EXAMPLE
    pwsh -File project/tests/mutation-check.ps1 -Only M04,M06
#>
[CmdletBinding()]
param(
    [string[]]$Only,
    [switch]$SkipBaseline
)

$ErrorActionPreference = 'Continue'

$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path (Join-Path $Root 'project\sql\99-rebuild.sql'))) {
    throw "找不到 project\sql\99-rebuild.sql，请在仓库根目录下运行。Root=$Root"
}

$Sqlcmd = 'C:\Program Files\Microsoft SQL Server\Client SDK\ODBC\170\Tools\Binn\SQLCMD.EXE'
if (-not (Test-Path $Sqlcmd)) {
    $cand = Get-Command sqlcmd -ErrorAction SilentlyContinue
    if ($null -eq $cand) { throw '找不到 sqlcmd.exe' }
    $Sqlcmd = $cand.Source
}
$Instance = '.\SQLEXPRESS'
$Db = 'milktea_shop'
$Python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $Python) { $Python = 'python' }

# ---------------------------------------------------------------- 基础设施

function Invoke-SqlScript {
    param([string]$Path)
    $out = & $Sqlcmd -S $Instance -E -C -b -f 65001 -d $Db -i $Path 2>&1
    return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = ($out | Out-String) }
}

function Invoke-SqlText {
    param([string]$Sql)
    $tmp = Join-Path $env:TEMP ("mut-{0}.sql" -f ([guid]::NewGuid().ToString('N')))
    # QUOTED_IDENTIFIER 必须显式打开：否则向带筛选索引的表插入会报 1934
    $body = "SET NOCOUNT ON;`r`nSET QUOTED_IDENTIFIER ON;`r`nSET ANSI_NULLS ON;`r`n" + $Sql
    [System.IO.File]::WriteAllText($tmp, $body, (New-Object System.Text.UTF8Encoding($false)))
    try {
        $out = & $Sqlcmd -S $Instance -E -C -b -f 65001 -d $Db -i $tmp 2>&1
        return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = ($out | Out-String) }
    } finally {
        Remove-Item $tmp -ErrorAction SilentlyContinue
    }
}

function Restore-Baseline {
    # 99-rebuild.sql 内部用相对路径引用 .\00-bootstrap\... 必须在该目录下执行
    $work = Join-Path $Root 'project\sql'
    Push-Location $work
    try {
        $out = & $Sqlcmd -S $Instance -E -C -b -f 65001 -i '99-rebuild.sql' 2>&1
        $code = $LASTEXITCODE
    } finally { Pop-Location }
    if ($code -ne 0) {
        throw ("99-rebuild.sql 失败，无法恢复基线：`n" + ($out | Out-String))
    }
}

function Test-OutputIsGreen {
    param([string]$Text)
    if ($Text -match '失败数:\s*([1-9]\d*)') { return $false }
    if ($Text -match '❌|\[FAIL\]|【FAIL】') { return $false }
    if ($Text -match '消息 \d+|Msg \d+|Unhandled exception') { return $false }
    return $true
}

function Invoke-Suite {
    param([string]$Kind, [string]$Target)
    switch ($Kind) {
        'sqlcmd' {
            $r = Invoke-SqlScript -Path (Join-Path $Root $Target)
            return [pscustomobject]@{
                ExitCode = $r.ExitCode
                Caught   = (($r.ExitCode -ne 0) -or (-not (Test-OutputIsGreen $r.Output)))
                Detail   = (Get-Signal $r.Output)
            }
        }
        'pytest' {
            Push-Location (Join-Path $Root 'project\app')
            try {
                $out = & $Python -X utf8 -m pytest -q 2>&1
                $code = $LASTEXITCODE
            } finally { Pop-Location }
            $text = $out | Out-String
            return [pscustomobject]@{
                ExitCode = $code
                Caught   = ($code -ne 0)
                Detail   = (Get-Signal $text)
            }
        }
        default { throw "未知的套件类型：$Kind" }
    }
}

function Get-Signal {
    param([string]$Text)
    $lines = $Text -split "`r?`n"
    $hit = $lines | Where-Object { $_ -match '❌|\[FAIL\]|失败数:\s*[1-9]|消息 \d+|failed|failed,|error' } |
        Where-Object { $_.Trim() -ne '' } | Select-Object -First 2
    if (-not $hit) {
        $hit = $lines | Where-Object { $_ -match '通过数|passed|全绿' } | Select-Object -First 1
    }
    return (($hit -join ' / ') -replace '\s+', ' ').Trim()
}

function Invoke-FilePatch {
    param([string]$RelPath, [string]$Old, [string]$New)
    $py = @'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
raw = p.read_bytes()
bom = raw.startswith(b"\xef\xbb\xbf")
t = raw.decode("utf-8-sig").replace("\r\n", "\n")
old, new = sys.argv[2], sys.argv[3]
n = t.count(old)
if n != 1:
    print(f"PATCH-MISS count={n}")
    sys.exit(3)
t = t.replace(old, new)
p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + t.replace("\n", "\r\n").encode("utf-8"))
print("PATCH-OK")
'@
    $tmp = Join-Path $env:TEMP ("patch-{0}.py" -f ([guid]::NewGuid().ToString('N')))
    [System.IO.File]::WriteAllText($tmp, $py, (New-Object System.Text.UTF8Encoding($false)))
    try {
        $out = & $Python -X utf8 $tmp (Join-Path $Root $RelPath) $Old $New 2>&1
        return [pscustomobject]@{ Ok = ($LASTEXITCODE -eq 0); Output = ($out | Out-String).Trim() }
    } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}

# ---------------------------------------------------------------- 变异清单
#
# 每条：编号 / 说明 / 破坏方式 / 目标套件 / 期望被哪个断言抓住

$Mutations = @(
    [pscustomobject]@{
        Id = 'M01'; Desc = '多建一张业务表（结构漂移）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-01 表数 18 → 19'
        Apply = "CREATE TABLE dbo.tbl_mutation_probe (probe_id INT NOT NULL PRIMARY KEY);"
    }
    [pscustomobject]@{
        Id = 'M02'; Desc = '券模板多一行（行数漂移）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-02 模板数 2 → 3'
        Apply = "INSERT INTO dbo.tbl_coupon_template (template_code, template_name, source, discount_amount, min_order_amount, is_active) VALUES (N'MUT-TPL', N'变异用模板', N'CAMPAIGN', 1.00, 0.00, 1);"
    }
    [pscustomobject]@{
        Id = 'M03'; Desc = '种子区间多一张券（行数漂移）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-03 券实例 24 → 25'
        Apply = @"
-- 种子区间的 24 张券全部被订单引用，删不掉（FK）；改成多插一张落在同一口径内的券
DECLARE @tid INT = (SELECT TOP 1 template_id FROM dbo.tbl_coupon_template ORDER BY template_id);
DECLARE @mid INT = (SELECT TOP 1 member_id FROM dbo.tbl_member ORDER BY member_id);
INSERT INTO dbo.tbl_coupon (coupon_code, template_id, member_id, status, valid_from, valid_to, used_time)
VALUES (N'MUTC000001', @tid, @mid, 'UNUSED', '2026-09-01', '2026-12-31', NULL);
"@
    }
    [pscustomobject]@{
        Id = 'M04'; Desc = '绕过入口给结存凭空加 5（A6 漂移）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-17 qty_on_hand ≠ Σ流水'
        Apply = @"
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
UPDATE dbo.tbl_ingredient SET qty_on_hand = qty_on_hand + 5 WHERE ingredient_id = 1;
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
"@
    }
    [pscustomobject]@{
        Id = 'M05'; Desc = '把某原料结存改成负数'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-12 负库存 > 0'
        Apply = @"
ALTER TABLE dbo.tbl_ingredient NOCHECK CONSTRAINT ck_ingredient_qty_on_hand;
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = 1;
UPDATE dbo.tbl_ingredient SET qty_on_hand = -1 WHERE ingredient_id = 2;
EXEC sys.sp_set_session_context @key = N'skip_qty_audit', @value = NULL;
"@
    }
    [pscustomobject]@{
        Id = 'M06'; Desc = '给制作员授予会员表读权限（越权）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-15 授权条数 / 越权必须被拒'
        Apply = "GRANT SELECT ON dbo.tbl_member TO role_maker;"
    }
    [pscustomobject]@{
        Id = 'M07'; Desc = '删掉状态机触发器'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-21 触发器数 5 → 4'
        Apply = "DROP TRIGGER dbo.trg_order_header_state_guard;"
    }
    [pscustomobject]@{
        Id = 'M08'; Desc = '篡改一条库存流水（不可变约束）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Expect = 'TC-21 流水防改触发器报错'
        Apply = @"
ALTER TABLE dbo.tbl_stock_ledger DISABLE TRIGGER trg_stock_ledger_immutable;
DECLARE @lid INT = (SELECT TOP 1 ledger_id FROM dbo.tbl_stock_ledger ORDER BY ledger_id);
UPDATE dbo.tbl_stock_ledger SET remark = N'mutation' WHERE ledger_id = @lid;
"@
    }
    [pscustomobject]@{
        Id = 'M09'; Desc = '库存统一入口把加减写反（方向错误）'
        Kind = 'file'; Target = 'pytest'
        File = 'project\app\dao\stock_dao.py'
        Old  = "UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand + ? WHERE ingredient_id = ?"
        New  = "UPDATE tbl_ingredient SET qty_on_hand = qty_on_hand - ? WHERE ingredient_id = ?"
        Expect = 'pytest 应该红（移动后结存方向错）'
    }
    [pscustomobject]@{
        Id = 'M10'; Desc = '订单回滚路径改成提交（事务原子性）'
        Kind = 'file'; Target = 'project\sql\10-transaction\order_transaction.sql'
        File = 'project\sql\10-transaction\order_transaction.sql'
        Old  = "    COMMIT TRANSACTION;`n    PRINT CONCAT(N'  [COMMIT] 订单 '"
        New  = "    ROLLBACK TRANSACTION;`n    PRINT CONCAT(N'  [MUTATION-ROLLBACK] 订单 '"
        Expect = '脚本自检失败（数据未回滚）'
    }
    [pscustomobject]@{
        Id = 'M11'; Desc = '函数口径漂移：fn_sales_summary 杯数 +1（跨对象一致性）'
        Kind = 'sql'; Target = 'project\tests\regression.sql'
        Apply = @"
GO
CREATE OR ALTER FUNCTION dbo.fn_sales_summary
(
    @start_date DATE,
    @end_date   DATE
)
RETURNS TABLE
AS
RETURN
(
    SELECT  d.product_id                        AS product_id,
            p.product_name                      AS product_name,
            SUM(d.qty) + 1                      AS qty,
            CAST(SUM(d.subtotal) AS DECIMAL(12,2)) AS amount,
            COUNT(DISTINCT h.order_id)          AS order_count
    FROM    dbo.tbl_order_detail AS d
    JOIN    dbo.tbl_order_header AS h ON h.order_id  = d.order_id
    JOIN    dbo.tbl_product      AS p ON p.product_id = d.product_id
    WHERE   @start_date IS NOT NULL
      AND   @end_date   IS NOT NULL
      AND   @start_date <= @end_date
      AND   h.pay_status   = 'SUCCESS'
      AND   h.order_status <> 'CANCELLED'
      AND   h.business_date >= @start_date
      AND   h.business_date <= @end_date
    GROUP BY d.product_id, p.product_name
);
"@
        Expect = 'TC-22 基表 / 视图 / 函数 / 过程四处口径不一致'
    }
)

if ($Only) {
    $Mutations = @($Mutations | Where-Object { $Only -contains $_.Id })
    if ($Mutations.Count -eq 0) { throw "没有匹配的变异编号：$($Only -join ',')" }
}

# ---------------------------------------------------------------- 基线自检

Write-Host ''
Write-Host '=== 变异测试 · 负控取证 ===' -ForegroundColor Cyan
Write-Host ("库：{0} / {1}    变异条数：{2}" -f $Instance, $Db, $Mutations.Count)

if (-not $SkipBaseline) {
    Write-Host ''
    Write-Host '[基线] 重建数据库并确认回归全绿（不绿就不该开始变异）...' -ForegroundColor Yellow
    Restore-Baseline
    $base = Invoke-Suite -Kind 'sqlcmd' -Target 'project\tests\regression.sql'
    if ($base.Caught) {
        throw ("基线不是绿的，变异测试没有意义。请先修干净：`n" + $base.Detail)
    }
    Write-Host '        基线 OK：失败数 0' -ForegroundColor Green
}

# ---------------------------------------------------------------- 逐条注入

$results = @()
$sw = [System.Diagnostics.Stopwatch]::StartNew()

foreach ($m in $Mutations) {
    Write-Host ''
    Write-Host ("[{0}] {1}" -f $m.Id, $m.Desc) -ForegroundColor Cyan

    $applied = $true
    if ($m.Kind -eq 'sql') {
        $r = Invoke-SqlText -Sql $m.Apply
        if ($r.ExitCode -ne 0) {
            Write-Host ("        注入失败（脚本本身有问题）：" + ($r.Output -replace '\s+', ' ').Trim()) -ForegroundColor Red
            $applied = $false
        }
    } else {
        $p = Invoke-FilePatch -RelPath $m.File -Old $m.Old -New $m.New
        if (-not $p.Ok) {
            Write-Host ("        注入失败：" + $p.Output) -ForegroundColor Red
            $applied = $false
        }
    }

    $caught = $false
    $detail = ''
    if ($applied) {
        $s = Invoke-Suite -Kind ($(if ($m.Target -like '*.sql') { 'sqlcmd' } else { 'pytest' })) -Target $m.Target
        $caught = $s.Caught
        $detail = $s.Detail
        if ($caught) {
            Write-Host ("        被捕获 ✓   期望：{0}" -f $m.Expect) -ForegroundColor Green
        } else {
            Write-Host ("        未被捕获 ✗  期望：{0}" -f $m.Expect) -ForegroundColor Red
            Write-Host '        → 这是真实盲区：测试仍然全绿，说明没有断言绑住这个行为。' -ForegroundColor Red
        }
        if ($detail) { Write-Host ("        信号：" + $detail) -ForegroundColor DarkGray }
    }

    # 复原：文件改动用 git checkout，库改动用重建
    if ($m.Kind -eq 'file') {
        & git -C $Root checkout -- $m.File 2>&1 | Out-Null
        Write-Host '        已用 git checkout 还原文件' -ForegroundColor DarkGray
    } else {
        Restore-Baseline
        Write-Host '        已用 99-rebuild 恢复基线' -ForegroundColor DarkGray
    }

    $results += [pscustomobject]@{
        Id     = $m.Id
        Desc   = $m.Desc
        Target = (Split-Path $m.Target -Leaf)
        Expect = $m.Expect
        Caught = ($caught -and $applied)
        Detail = $detail
    }
}

$sw.Stop()

# ---------------------------------------------------------------- 收尾自检

if (-not $SkipBaseline) {
    Write-Host ''
    Write-Host '[收尾] 确认库已恢复、回归重新变绿...' -ForegroundColor Yellow
    Restore-Baseline
    $final = Invoke-Suite -Kind 'sqlcmd' -Target 'project\tests\regression.sql'
    if ($final.Caught) {
        Write-Host '        收尾不绿，说明有变异没还原干净，请检查！' -ForegroundColor Red
    } else {
        Write-Host '        收尾 OK：回归全绿，库已复原' -ForegroundColor Green
    }
}

# ---------------------------------------------------------------- 汇总

Write-Host ''
Write-Host '=== 汇总 ===' -ForegroundColor Cyan
$results | Format-Table -AutoSize Id, Caught, Target, Expect, Desc | Out-String -Width 200 | Write-Host

$caught = @($results | Where-Object { $_.Caught }).Count
$total = @($results).Count
$blind = $total - $caught
Write-Host ("注入 {0} 处 / 被捕获 {1} 处 / 盲区 {2} 处      用时 {3:N1}s" -f $total, $caught, $blind, $sw.Elapsed.TotalSeconds) `
    -ForegroundColor ($(if ($blind -eq 0) { 'Green' } else { 'Yellow' }))

$outDir = Join-Path $Root 'weeks\submissions\v2.0\result'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$outFile = Join-Path $outDir 'mutation-check.txt'
$lines = @()
$lines += '变异测试（负控）· 故意破坏 N 处，验证测试真的会红'
$lines += ('运行时间：' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
$lines += ('库：' + $Instance + ' / ' + $Db)
$lines += ''
$lines += ('注入 {0} 处 / 被捕获 {1} 处 / 盲区 {2} 处' -f $total, $caught, $blind)
$lines += ''
foreach ($r in $results) {
    $mark = if ($r.Caught) { '捕获 ✓' } else { '未捕获 ✗' }
    $lines += ('{0}  {1,-6} {2,-24} 期望：{3}' -f $r.Id, $mark, $r.Desc, $r.Expect)
    if ($r.Detail) { $lines += ('        信号：' + $r.Detail) }
}
[System.IO.File]::WriteAllLines($outFile, $lines, (New-Object System.Text.UTF8Encoding($true)))
Write-Host ''
Write-Host ('结果已写入：' + $outFile) -ForegroundColor DarkGray

if ($blind -gt 0) { exit 2 } else { exit 0 }
