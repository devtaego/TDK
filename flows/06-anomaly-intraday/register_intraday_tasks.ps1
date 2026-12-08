# 흐름 6 작업 등록. 작업을 소유할 Windows 계정에서 대화형으로 한 번 실행한다.
#   AIR-Intraday-Baseline : 매일 05:30  새벽 기준 계산 → Supabase
#   AIR-Intraday-Realtime : 평일 08:45  장중 판정 (15:35 이후 스스로 끝난다)
#   AIR-Close-Judge       : 평일 -CloseAt (기본 21:30)  종가 판정 791종목 → Supabase (일봉·5분봉 갱신이 끝난 뒤, 22:30 밤 브리핑 전)
# 전제
#   - Supabase 에 db/migrations/18_anomaly_beta.sql, 21_intraday_anomaly.sql 적용
#   - shared/.env 에 KIWOOM_APPKEY / KIWOOM_SECRETKEY (키움 REST, 이 PC IP 등록)
#   - 로컬 5분봉 갱신(shared/market-data/11_kiwoom_daily_update.py)이 매일 20:10 이후 돌고 있다
# 사용
#   powershell -ExecutionPolicy Bypass -File register_intraday_tasks.ps1 [-DataRoot <analysis-data\parquet\prices>] [-ClipboardHost]
param([string]$DataRoot, [switch]$ClipboardHost, [string]$BaselineAt = '05:30', [string]$RealtimeAt = '08:45', [string]$CloseAt = '21:30')

$ErrorActionPreference = 'Stop'
if ((Get-TimeZone).Id -ne 'Korea Standard Time') {
    throw 'Windows time zone must be Korea Standard Time.'
}

function Get-AirPoolerHost {
    param([AllowEmptyString()][string]$InputText)
    $hostPattern = '[a-z0-9]+(?:[.-][a-z0-9]+)*[.]pooler[.]supabase[.]com'
    $candidate = $InputText.Trim()
    if ($candidate -match ('^' + $hostPattern + '$')) { return $candidate }
    $template = '^postgres(?:ql)?://postgres[.]aoltrwcziuyhdhdsztbq:[^@\r\n]+@(?<hostname>' + $hostPattern + '):5432/postgres(?:\?[^\r\n]*)?$'
    if ($candidate -match $template) { return $Matches.hostname }
    throw 'Copy the AIR Session pooler host or URI from Connect, then run again (or use -ClipboardHost).'
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $DataRoot) { $DataRoot = Join-Path (Split-Path $repoRoot -Parent) 'analysis-data\parquet\prices' }
if (-not (Test-Path -LiteralPath (Join-Path $DataRoot 'hist_min5\NONE'))) { throw "AIR_DATA_ROOT not found: $DataRoot" }
$configDir = Join-Path $env:LOCALAPPDATA 'AIR\Intraday'
New-Item -ItemType Directory -Path $configDir -Force | Out-Null
$pythonPath = (Get-Command python -ErrorAction Stop).Source

& $pythonPath -c "import importlib.util,sys; sys.exit(not all(importlib.util.find_spec(x) for x in ('numpy','pandas','pyarrow','requests','psycopg')))"
if ($LASTEXITCODE -ne 0) {
    & $pythonPath -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Could not install dependencies.' }
}

$previousUrl = $env:AIR_ANOMALY_DATABASE_URL
$previousRoot = $env:AIR_DATA_ROOT
$connection = $null
try {
    $poolerHost = if ($ClipboardHost) { Get-AirPoolerHost (Get-Clipboard -Raw) } else { Get-AirPoolerHost (Read-Host 'AIR Session pooler host (hostname only)') }
    $password = Read-Host 'AIR database password' -AsSecureString
    if ($password.Length -eq 0) { throw 'AIR database password is empty.' }
    $plain = [System.Net.NetworkCredential]::new('', $password).Password
    $connection = 'postgresql://postgres.aoltrwcziuyhdhdsztbq:{0}@{1}:5432/postgres?sslmode=require' -f [Uri]::EscapeDataString($plain), $poolerHost
    $plain = $null

    # 등록 전에 실제로 한 번 돌려 본다: 기준 계산 + Supabase 올리기
    $env:AIR_ANOMALY_DATABASE_URL = $connection
    $env:AIR_DATA_ROOT = $DataRoot
    $env:PYTHONIOENCODING = 'utf-8'
    & $pythonPath (Join-Path $repoRoot 'shared\market-data\13_build_beta.py')
    if ($LASTEXITCODE -ne 0) { throw 'beta build failed. Tasks were not registered.' }
    & $pythonPath (Join-Path $PSScriptRoot 'nightly_baseline.py') --publish
    if ($LASTEXITCODE -ne 0) { throw 'Baseline publish check failed. Tasks were not registered.' }

    $encrypted = ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $connection -AsPlainText -Force)
    Set-Content -LiteralPath (Join-Path $configDir 'connection.dpapi') -Value $encrypted -Encoding ascii
    @{ python = $pythonPath; data_root = $DataRoot } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $configDir 'config.json') -Encoding utf8
} finally {
    $connection = $null
    $env:AIR_ANOMALY_DATABASE_URL = $previousUrl
    $env:AIR_DATA_ROOT = $previousRoot
}

$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$runner = Join-Path $PSScriptRoot 'run_intraday.ps1'
$account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited

$tasks = @(
    @{ Name = 'AIR-Intraday-Baseline'; Mode = 'baseline'; Trigger = (New-ScheduledTaskTrigger -Daily -At $BaselineAt); Limit = (New-TimeSpan -Hours 2) },
    @{ Name = 'AIR-Intraday-Realtime'; Mode = 'realtime'; Trigger = (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $RealtimeAt); Limit = (New-TimeSpan -Hours 8) },
    @{ Name = 'AIR-Close-Judge'; Mode = 'close'; Trigger = (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $CloseAt); Limit = (New-TimeSpan -Hours 2) }
)
foreach ($t in $tasks) {
    $action = New-ScheduledTaskAction -Execute $ps -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $runner + '" -Mode ' + $t.Mode) -WorkingDirectory $PSScriptRoot
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit $t.Limit -WakeToRun
    Register-ScheduledTask -TaskName $t.Name -Action $action -Trigger $t.Trigger -Settings $settings -Principal $principal -Force | Out-Null
    $info = Get-ScheduledTaskInfo -TaskName $t.Name
    Write-Output ("{0} installed. Next run: {1}" -f $t.Name, $info.NextRunTime)
}
Write-Output "Logs: $configDir"
