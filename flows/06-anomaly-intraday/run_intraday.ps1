# 작업 스케줄러가 부르는 실행 스크립트. register_intraday_tasks.ps1 이 설정을 만든 뒤에 쓴다.
#   -Mode baseline : 10 클린 → 13 β(다음 거래일 β 포함) → nightly_baseline.py --publish   (매일 05:30)
#   -Mode realtime : realtime_judge.py (장 시작 전에 띄우면 15:35 이후 끝난다)            (평일 08:45)
#   -Mode close    : 11 시세 갱신(키움) → 10 클린 → 13 β → flows/05 daily_check.py --publish (종가 판정, 791종목)  (평일 20:15)
#                    11 을 따로 등록하지 않아도 되게 여기서 먼저 돈다 (2026-12-09). 키움 키는 shared/.env
param([Parameter(Mandatory)][ValidateSet('baseline', 'realtime', 'close')][string]$Mode)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$configDir = Join-Path $env:LOCALAPPDATA 'AIR\Intraday'
$logPath = Join-Path $configDir ("$Mode-" + (Get-Date -Format 'yyyyMM') + '.log')
$previousUrl = $env:AIR_ANOMALY_DATABASE_URL
$previousRoot = $env:AIR_DATA_ROOT
$code = 1

function Invoke-Step {
    param([string]$Name, [string[]]$Arguments)
    Add-Content -LiteralPath $logPath -Value ("[$(Get-Date -Format o)] $Name")
    $ErrorActionPreference = 'Continue'
    $output = & $script:python @Arguments 2>&1
    $rc = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Add-Content -LiteralPath $logPath -Value ($output | Out-String)
    if ($rc -ne 0) { throw "$Name failed (exit $rc)" }
}

try {
    New-Item -ItemType Directory -Path $configDir -Force | Out-Null
    $config = Get-Content -LiteralPath (Join-Path $configDir 'config.json') -Raw -Encoding utf8 | ConvertFrom-Json
    $script:python = $config.python
    $env:AIR_DATA_ROOT = $config.data_root
    $encrypted = (Get-Content -LiteralPath (Join-Path $configDir 'connection.dpapi') -Raw).Trim()
    $env:AIR_ANOMALY_DATABASE_URL = [System.Net.NetworkCredential]::new('', (ConvertTo-SecureString -String $encrypted)).Password
    $env:PYTHONIOENCODING = 'utf-8'
    $marketData = Join-Path $PSScriptRoot '..\..\shared\market-data'

    if ($Mode -eq 'baseline') {
        Invoke-Step 'clean daily' @((Join-Path $marketData '10_build_clean_daily.py'))
        Invoke-Step 'beta' @((Join-Path $marketData '13_build_beta.py'))
        Invoke-Step 'intraday baseline' @((Join-Path $PSScriptRoot 'nightly_baseline.py'), '--publish')
    } elseif ($Mode -eq 'close') {
        $flow5 = Join-Path $PSScriptRoot '..\05-anomaly-daily'
        Invoke-Step 'daily update' @((Join-Path $marketData '11_kiwoom_daily_update.py'))
        Invoke-Step 'clean daily' @((Join-Path $marketData '10_build_clean_daily.py'))
        Invoke-Step 'beta' @((Join-Path $marketData '13_build_beta.py'))
        Invoke-Step 'close judge' @((Join-Path $flow5 'daily_check.py'), '--config', (Join-Path $flow5 'config.json'), '--publish')
    } else {
        Invoke-Step 'intraday judge' @((Join-Path $PSScriptRoot 'realtime_judge.py'))
    }
    $code = 0
} catch {
    $code = 1
    Add-Content -LiteralPath $logPath -Value ("ERROR: " + $_.Exception.Message)
} finally {
    $env:AIR_ANOMALY_DATABASE_URL = $previousUrl
    $env:AIR_DATA_ROOT = $previousRoot
    Add-Content -LiteralPath $logPath -Value ("[$(Get-Date -Format o)] exit=$code")
}
exit $code
