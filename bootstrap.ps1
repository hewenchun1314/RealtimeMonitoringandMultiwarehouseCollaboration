$ErrorActionPreference = 'Stop'
$reportPath = Join-Path $PSScriptRoot 'setup-report.txt'
$inventoryPath = Join-Path $PSScriptRoot 'bootstrap-tools.tsv'

function Find-Application($Name) {
    Get-Command -Name $Name -CommandType Application -All -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty Source
}

function Get-PythonReport {
    $found = $false
    $oldVersion = $null
    foreach ($candidate in @('python.exe', 'python3.exe', 'py.exe')) {
        $applications = Get-Command -Name $candidate -CommandType Application -All -ErrorAction SilentlyContinue
        foreach ($application in $applications) {
            # App execution aliases can launch an installer instead of an interpreter.
            if ($application.Source -match '[\\/]Microsoft[\\/]WindowsApps[\\/]') { continue }
            $found = $true
            try {
                if ($candidate -eq 'py.exe') {
                    $registered = & $application.Source -0p 2>$null
                    if ($LASTEXITCODE -ne 0 -or ($registered -join ' ') -notmatch '-(?:V:)?3\.\d+') { continue }
                    $version = & $application.Source -3 --version 2>$null
                } else {
                    $version = & $application.Source --version 2>$null
                }
            } catch {
                continue
            }
            if ($LASTEXITCODE -ne 0 -or ($version -join ' ') -notmatch '^Python (3\.\d+(?:\.\d+)?)\b') { continue }
            $number = $Matches[1]
            if ([version]$number -ge [version]'3.11') {
                $command = if ($candidate -eq 'py.exe') { 'py -3' } else { $candidate -replace '\.exe$', '' }
                return @('ok', "$number ($command)")
            }
            $oldVersion = $number
        }
    }
    if ($oldVersion) { return @('version_mismatch', "$oldVersion detected, need 3.11+") }
    if ($found) { return @('unavailable', 'need a working Python 3.11+') }
    return @('missing', 'need Python 3.11+')
}

$tools = Import-Csv -LiteralPath $inventoryPath -Delimiter ([char]9)
$pythonStatus, $pythonDetail = Get-PythonReport
$lines = @(
    '# 禅道接入 · 环境初始化报告'
    '平台: Windows'
    '报告只包含当前终端的工具检查。missing 表示当前命令不可见，可能需要刷新 PATH。'
    'ok / on_path 表示基础检测通过。账号登录和实际项目能力由 AI 继续验证。'
    ''
    ('工具', '状态', '适用范围', '说明' -join [char]9)
    ('Python', $pythonStatus, 'core', $pythonDetail -join [char]9)
)

foreach ($tool in $tools) {
    $status = if (Find-Application $tool.command) { 'on_path' } else { 'missing' }
    $lines += ($tool.tool, $status, $tool.group, $tool.command -join [char]9)
}
$manager = if (Find-Application 'winget.exe') { 'on_path' } else { 'missing' }
$lines += ('WinGet', $manager, 'installer', 'Windows 软件包来源之一' -join [char]9)
$lines += @(
    ''
    '1. 先按 docs/初始化指引.md 补齐 core 项，按研发路线选择 frontend、backend 或 release 工具。'
    '2. 安装后关闭旧窗口，重新运行初始化，再把 setup-report.txt 发给协助人。'
    '3. 在本机 AI 打开解压目录，让它读取 setup-report.txt 和 AI接入指令.md，完成环境和登录验证。'
)

$lines | Set-Content -LiteralPath $reportPath -Encoding UTF8
$lines | Write-Output
Write-Output "`n报告已生成 $reportPath"
