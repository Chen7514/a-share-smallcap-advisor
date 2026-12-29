$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

$InstallDir = $PSScriptRoot
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host " A股小资金分析助手 (v3.6 · 通用 AI 个性化版) 一键安装" -ForegroundColor Cyan
Write-Host " 安装目录: $InstallDir" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Detect Python 3.10+
$pyCmd = $null
$pyArgs = @()
foreach ($candidate in @(
    @{ cmd = "py"; args = @("-3") },
    @{ cmd = "python"; args = @() },
    @{ cmd = "python3"; args = @() }
)) {
    if (Get-Command $candidate.cmd -ErrorAction SilentlyContinue) {
        $prevEap = $ErrorActionPreference
        try {
            $ErrorActionPreference = "Continue"
            $verOut = (& $candidate.cmd @($candidate.args) -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -eq 0 -and $verOut) {
                $parts = $verOut.Split(".")
                $major = [int]$parts[0]
                $minor = [int]$parts[1]
                if ($major -gt 3 -or ($major -eq 3 -and $minor -ge 10)) {
                    $pyCmd = $candidate.cmd
                    $pyArgs = $candidate.args
                    Write-Host "[OK] 检测到 Python $verOut ($($candidate.cmd) $($candidate.args -join ' '))" -ForegroundColor Green
                    break
                }
            }
        } catch { } finally {
            $ErrorActionPreference = $prevEap
        }
    }
}

if (-not $pyCmd) {
    Write-Host "[错误] 未检测到 Python 3.10 或更高版本！" -ForegroundColor Red
    Write-Host "请前往官网下载安装（安装时务必勾选 Add python.exe to PATH）：" -ForegroundColor Yellow
    Write-Host "https://www.python.org/downloads/" -ForegroundColor Yellow
    exit 1
}

# 2. Initialize config and journal file if absent
$configDir = Join-Path $InstallDir "config"
if (-not (Test-Path $configDir)) { New-Item -ItemType Directory -Path $configDir -Force | Out-Null }
$journalFile = Join-Path $InstallDir "journal\observation_log.json"
if (-not (Test-Path $journalFile)) {
    New-Item -ItemType Directory -Path (Split-Path $journalFile -Parent) -Force | Out-Null
    [IO.File]::WriteAllText($journalFile, "[]`n", [Text.UTF8Encoding]::new($false))
}

# 3. Create .venv if absent
$venvDir = Join-Path $InstallDir ".venv"
$venvPy = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "[1/4] 正在创建独立虚拟环境 .venv ..." -ForegroundColor Cyan
    & $pyCmd @pyArgs -m venv $venvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) {
        throw "创建虚拟环境失败，请检查 Python 安装是否完整。"
    }
} else {
    Write-Host "[1/4] 已存在 .venv 虚拟环境，跳过创建。" -ForegroundColor Green
}

# 4. Install dependencies (Tsinghua mirror first, fallback to PyPI)
$reqFile = Join-Path $InstallDir "requirements.txt"
Write-Host "[2/4] 正在安装依赖包（优先使用清华镜像源）..." -ForegroundColor Cyan
$prevEap = $ErrorActionPreference
try {
    $ErrorActionPreference = "Continue"
    & $venvPy -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 15 --retries 2 --quiet 2>$null | Out-Null
    $global:LASTEXITCODE = 0
} catch {
    $global:LASTEXITCODE = 0
} finally {
    $ErrorActionPreference = $prevEap
}

$prevEap = $ErrorActionPreference
try {
    $ErrorActionPreference = "Continue"
    & $venvPy -m pip install -r $reqFile -i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 15 --retries 2
    $installExit = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevEap
}
if ($installExit -ne 0) {
    Write-Host "[提示] 清华镜像安装失败，正在尝试官方 PyPI 源..." -ForegroundColor Yellow
    & $venvPy -m pip install -r $reqFile
    if ($LASTEXITCODE -ne 0) {
        throw "依赖安装失败，请检查网络连接后重试。"
    }
}

# 5. Generate personalized SKILL, zip, and local MCP config
Write-Host "[3/4] 正在生成通用 AI 指令文件、Skill 包与本地 MCP 配置..." -ForegroundColor Cyan
$skillSrc = Join-Path $InstallDir "SKILL.md"
$skillOut = Join-Path $InstallDir "SKILL_通用AI指令.md"
$skillText = [IO.File]::ReadAllText($skillSrc, [Text.UTF8Encoding]::new($false))
$skillText = $skillText.Replace("__INSTALL_DIR__", $InstallDir)
[IO.File]::WriteAllText($skillOut, $skillText, [Text.UTF8Encoding]::new($false))

$skillZip = Join-Path $InstallDir "a-share-smallcap-advisor-skill.zip"
& $venvPy -c "import zipfile, sys; z = zipfile.ZipFile(sys.argv[2], 'w', zipfile.ZIP_DEFLATED); z.write(sys.argv[1], 'SKILL.md'); z.close()" $skillOut $skillZip
if ($LASTEXITCODE -ne 0) {
    throw "生成 a-share-smallcap-advisor-skill.zip 失败。"
}

$mcpServerPath = Join-Path $InstallDir "scripts\mcp_server.py"
$mcpConfigOut = Join-Path $InstallDir "mcp_config_本地MCP配置.json"
& $venvPy -c "
import json, sys
cfg = {
    'mcpServers': {
        'a-share-assistant': {
            'command': sys.argv[1],
            'args': [sys.argv[2]],
            'env': {'PYTHONUTF8': '1'}
        }
    }
}
with open(sys.argv[3], 'w', encoding='utf-8') as f:
    json.dump(cfg, f, ensure_ascii=False, indent=2)
" $venvPy $mcpServerPath $mcpConfigOut
if ($LASTEXITCODE -ne 0) {
    throw "生成 mcp_config_本地MCP配置.json 失败。"
}

# 6. Smoke tests
Write-Host "[4/4] 正在运行依赖、CLI 与 MCP 自检 ..." -ForegroundColor Cyan
& $venvPy -c "import MyTT, akshare, pandas, numpy, requests, bs4, lxml" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "核心依赖（含 MyTT）导入自检失败。" }
$cliPath = Join-Path $InstallDir "scripts\assistant_cli.py"
& $venvPy $cliPath --help | Out-Null
if ($LASTEXITCODE -ne 0) { throw "CLI --help 自检失败。" }
& $venvPy $cliPath log-review | Out-Null
if ($LASTEXITCODE -ne 0) { throw "CLI log-review 自检失败。" }

$mcpTest = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05"}}' + "`n" + '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' + "`n"
$mcpOut = ($mcpTest | & $venvPy $mcpServerPath) -join "`n"
if ($LASTEXITCODE -ne 0 -or ($mcpOut -notmatch "ashare_profile_get") -or ($mcpOut -notmatch "ashare_log_update") -or ($mcpOut -notmatch "ashare_log_delete")) {
    throw "MCP 服务自检失败。"
}

Write-Host ""
Write-Host "==================================================" -ForegroundColor Green
Write-Host " 安装与自检全部通过！" -ForegroundColor Green
Write-Host "==================================================" -ForegroundColor Green
Write-Host "1. Kimi / DeepSeek / 豆包 / 通义千问等网页/App AI："
Write-Host "   -> 双击「启动股票分析助手(通用模式).bat」即可！"
Write-Host "2. Cherry Studio / Cursor / Trae / Windsurf / Claude Desktop / Kimi Code："
Write-Host "   -> 导入自动生成的「mcp_config_本地MCP配置.json」"
Write-Host "3. 云端网页 AI 远程直连（可选）："
Write-Host "   -> 双击「启动云端远程连接桥(可选_Hub).bat」（需 Node.js 18+）"
