<#
    capture.ps1 —— 生成 v2.0 result 的原始输出证据

      powershell -ExecutionPolicy Bypass -File capture.ps1              # 全部
      powershell -ExecutionPolicy Bypass -File capture.ps1 -Only 03    # 只跑某一组
      powershell -ExecutionPolicy Bypass -File capture.ps1 -SkipRebuild # 不重建，直接跑（快）

    每组产出 result\<id>-<名称>.txt：文件头记命令、时间、退出码，正文是 sqlcmd / pytest 的原始输出。
    跑完重写 result\README.md（清单一览表）。

    判定口径：以 sqlcmd -b 的退出码 / pytest 的退出码为准，**不看输出里有没有 "PASS" 字样**。

    注意：本脚本会执行 99-rebuild.sql，**会把库恢复到种子基线**（演示数据会被清掉）。
#>

param(
    [string[]]$Only = @(),
    [switch]$SkipRebuild
)

$ErrorActionPreference = 'Stop'

$here    = Split-Path -Parent $MyInvocation.MyCommand.Path
$root    = (Resolve-Path (Join-Path $here '..\..\..')).Path
$sqlRoot = Join-Path $root 'project\sql'
$resDir  = Join-Path $here 'result'
$appDir  = Join-Path $root 'project\app'

New-Item -ItemType Directory -Path $resDir -Force | Out-Null

$py = 'C:\Users\GRIFFINL\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }

$StepDefs = @(
    [pscustomobject]@{ Id = '00'; Name = '99-rebuild（干净基线）'; Kind = 'rebuild'; Path = '99-rebuild.sql'; Week = '前置' }
    [pscustomobject]@{ Id = '01'; Name = '第10周 函数断言 test-function'; Kind = 'sql'; Path = '09-programmability\test-function.sql'; Week = '10' }
    [pscustomobject]@{ Id = '02'; Name = '第10周 过程断言 test-procedure'; Kind = 'sql'; Path = '09-programmability\test-procedure.sql'; Week = '10' }
    [pscustomobject]@{ Id = '03'; Name = '第11周 触发器断言 test-trigger'; Kind = 'sql'; Path = '09-programmability\test-trigger.sql'; Week = '11' }
    [pscustomobject]@{ Id = '04'; Name = '第11周 窗口查询 test-window'; Kind = 'sql'; Path = '09-programmability\test-window.sql'; Week = '11' }
    [pscustomobject]@{ Id = '05'; Name = '第12周 递归查询 test-recursive'; Kind = 'sql'; Path = '10-transaction\test-recursive.sql'; Week = '12' }
    [pscustomobject]@{ Id = '06'; Name = '第12周 订单事务 order_transaction'; Kind = 'sql'; Path = '10-transaction\order_transaction.sql'; Week = '12' }
    [pscustomobject]@{ Id = '07'; Name = '第12周 补货事务 restock_transaction'; Kind = 'sql'; Path = '10-transaction\restock_transaction.sql'; Week = '12' }
    [pscustomobject]@{ Id = '08'; Name = '第10周 整合对账 recon-integration'; Kind = 'sql'; Path = '10-transaction\recon-integration.sql'; Week = '10' }
    [pscustomobject]@{ Id = '09'; Name = '全库回归 regression（22 项）'; Kind = 'sql'; Path = '..\tests\regression.sql'; Week = '全库' }
    [pscustomobject]@{ Id = '10'; Name = '应用层 pytest（65 条）'; Kind = 'pytest'; Path = ''; Week = '应用' }
    [pscustomobject]@{ Id = '11'; Name = '第13周 环境基线 env-baseline'; Kind = 'sql'; Path = '..\tests\env-baseline.sql'; Week = '13' }
    [pscustomobject]@{ Id = '12'; Name = '第13周 对象调用取证 object-calls'; Kind = 'sql'; Path = '..\tests\object-calls.sql'; Week = '13' }
)

if ($SkipRebuild) { $StepDefs = @($StepDefs | Where-Object { $_.Kind -ne 'rebuild' }) }

if ($Only.Count -gt 0) {
    $steps = @($StepDefs | Where-Object { $Only -contains $_.Id })
    if ($steps.Count -eq 0) { throw "没有匹配的编号：$($Only -join ',')" }
} else {
    $steps = $StepDefs
}

function Save-Evidence {
    param([string]$File, [string[]]$Head, [string]$Body)
    $all = @()
    $all += $Head
    $all += ('=' * 72)
    $all += ($Body -split "`r?`n")
    [System.IO.File]::WriteAllLines($File, $all, (New-Object System.Text.UTF8Encoding($true)))
}

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$rows = @()

foreach ($s in $steps) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Write-Host ''
    Write-Host ("[{0}] {1}" -f $s.Id, $s.Name) -ForegroundColor Cyan

    if ($s.Kind -eq 'rebuild') {
        Push-Location $sqlRoot
        $out = (& sqlcmd -S '.\SQLEXPRESS' -E -C -b -f 65001 -i $s.Path 2>&1 | Out-String)
        $code = $LASTEXITCODE
        Pop-Location
        $cmd = 'cd project\sql; sqlcmd -S .\SQLEXPRESS -E -C -b -f 65001 -i 99-rebuild.sql'
    }
    elseif ($s.Kind -eq 'sql') {
        $full = Join-Path $sqlRoot $s.Path
        $out = (& sqlcmd -S '.\SQLEXPRESS' -E -C -d milktea_shop -b -f 65001 -i $full 2>&1 | Out-String)
        $code = $LASTEXITCODE
        $cmd = ('sqlcmd -S .\SQLEXPRESS -E -C -d milktea_shop -b -f 65001 -i ' + (Resolve-Path $full).Path.Replace($root + '\', ''))
    }
    else {
        Push-Location $appDir
        $out = (& $py -X utf8 -m pytest -q 2>&1 | Out-String)
        $code = $LASTEXITCODE
        Pop-Location
        $cmd = 'cd project\app; python -X utf8 -m pytest -q'
    }

    $file = Join-Path $resDir ('{0}-{1}.txt' -f $s.Id, ($s.Name -replace '[\\/:*?"<>|\s（）()]', '-'))
    $head = @(
        ('证据：' + $s.Name),
        ('周次：第 {0} 周' -f $s.Week),
        ('命令：' + $cmd),
        ('时间：' + $stamp),
        ('退出码：' + $code),
        ''
    )
    Save-Evidence -File $file -Head $head -Body $out

    # 只取一行摘要，便于人看
    $key = ($out -split "`r?`n" | Where-Object { $_ -match '总用例数|通过数|passed|结论|成功|失败数' } | Select-Object -Last 1)
    if ($key) { $key = $key.Trim() }
    $mark = if ($code -eq 0) { '✅' } else { '❌' }
    Write-Host ("    {0} exit={1}  {2}" -f $mark, $code, $key)

    $rows += [pscustomobject]@{
        Id = $s.Id; Week = $s.Week; Name = $s.Name
        File = (Split-Path $file -Leaf); Exit = $code; Key = $key
    }
}

$sw.Stop()

# ---------------------------------------------------------------- 索引
$idx = @()
$idx += '# v2.0 · result 证据索引'
$idx += ''
$idx += ('生成时间：' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '　（`capture.ps1` 自动生成，勿手改）')
$idx += ''
$idx += '| # | 周次 | 证据 | 文件 | 退出码 | 摘要 |'
$idx += '|---|---|---|---|---|---|'
foreach ($r in $rows) {
    $idx += ('| {0} | {1} | {2} | [`{3}`]({3}) | {4} | {5} |' -f $r.Id, $r.Week, $r.Name, $r.File, $r.Exit, ($r.Key -replace '\|', '\|'))
}
$idx += ''
$idx += '> 想看排版后的版本：打开 [`index.html`](index.html)（同目录，由 `build-result-html.py` 生成）。'
$idx += ''
$idx += '> 判定口径：**以退出码为准**，不看输出里有没有 PASS 字样。'
$idx += '> 其余手工/脚本类证据（并发实验、死锁取证、抽样手算、变异测试、负控、干净克隆复现）见同目录各文件。'
[System.IO.File]::WriteAllLines((Join-Path $resDir 'README.md'), $idx, (New-Object System.Text.UTF8Encoding($true)))

# 顺手把 13 个 txt 渲染成一页 HTML，评审不用逐个翻纯文本
$builder = Join-Path $here 'build-result-html.py'
if (Test-Path $builder) {
    & $py $builder | Out-Null
}

$fail = @($rows | Where-Object { $_.Exit -ne 0 }).Count
Write-Host ''
Write-Host ('=== 汇总：{0} 组，失败 {1} 组，用时 {2:N1}s ===' -f $rows.Count, $fail, $sw.Elapsed.TotalSeconds) `
    -ForegroundColor ($(if ($fail -eq 0) { 'Green' } else { 'Red' }))
Write-Host ('索引已写入：' + (Join-Path $resDir 'README.md')) -ForegroundColor DarkGray

if ($fail -gt 0) { exit 1 } else { exit 0 }
