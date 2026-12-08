# 환율·국고채 매일 갱신을 Windows 예약 작업(AIR-ECOS-Market, 매일 09:40·17:40 KST)으로 등록한다.
# data_analysis flows/02-calendar-sync/register_schedule.ps1 과 같은 방식: 연결 문자열은 DPAPI 로 이 Windows 계정에만 저장.
# 작업을 소유할 Windows 계정에서 직접 실행한다. 등록 전에 한 번 실제로 받아 올려 본다 (실패하면 등록하지 않는다).
param([switch]$ClipboardHost)

$ErrorActionPreference = 'Stop'
if ((Get-TimeZone).Id -ne 'Korea Standard Time') {
    throw 'Windows 시간대가 한국 표준시여야 합니다 (09:40·17:40 KST).'
}

function Get-AirPoolerHost {
    param([AllowEmptyString()][string]$InputText)
    $hostPattern = '[a-z0-9]+(?:[.-][a-z0-9]+)*[.]pooler[.]supabase[.]com'
    $candidate = $InputText.Trim()
    if ($candidate -match ('^' + $hostPattern + '$')) { return $candidate }
    $template = '^postgres(?:ql)?://postgres[.]aoltrwcziuyhdhdsztbq:[^@\r\n]+@(?<hostname>' +
        $hostPattern + '):5432/postgres(?:\?[^\r\n]*)?$'
    if ($candidate -match $template) { return $Matches.hostname }
    throw 'Supabase AIR 의 Connect 에서 Session pooler 호스트나 URI 를 복사한 뒤 -ClipboardHost 로 실행하세요.'
}

function New-AirPoolerUri {
    param([Parameter(Mandatory)][string]$PoolerHost, [Parameter(Mandatory)][System.Security.SecureString]$Password)
    if ($Password.Length -eq 0) { throw 'AIR 데이터베이스 비밀번호가 비어 있습니다.' }
    $passwordText = [System.Net.NetworkCredential]::new('', $Password).Password
    try {
        $encodedPassword = [Uri]::EscapeDataString($passwordText)
        return ('postgresql://postgres.aoltrwcziuyhdhdsztbq:{0}@{1}:5432/postgres?sslmode=require' -f $encodedPassword, $PoolerHost.Trim())
    } finally { $passwordText = $null; $encodedPassword = $null }
}

$stateDirectory = Join-Path $env:LOCALAPPDATA 'AIR\EcosMarket'
$credentialPath = Join-Path $stateDirectory 'connection.dpapi'
$pythonPath = (Get-Command python -ErrorAction Stop).Source
$collector = Join-Path $PSScriptRoot 'collect_market_rates.py'
$work = Join-Path $HOME 'Documents\TDK-work'
$previousUrl = $env:AIR_ECOS_DATABASE_URL
$previousDuck = $env:AIR_DUCKDB_ROOT
$connection = $null
$passwordInput = $null

try {
    if ($ClipboardHost) { $poolerHost = Get-AirPoolerHost -InputText (Get-Clipboard -Raw) }
    else { $poolerHost = Get-AirPoolerHost -InputText (Read-Host 'AIR Session pooler 호스트 (호스트 이름만)') }
    $passwordInput = Read-Host 'AIR 데이터베이스 비밀번호' -AsSecureString
    $connection = New-AirPoolerUri -PoolerHost $poolerHost -Password $passwordInput

    & $pythonPath -m pip install -q -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw '수집기 패키지를 설치하지 못했습니다.' }

    $env:AIR_ECOS_DATABASE_URL = $connection
    $env:AIR_DUCKDB_ROOT = Join-Path $work 'duckdb'
    & $pythonPath $collector --daily --publish --output (Join-Path $work 'ecos_market')
    if ($LASTEXITCODE -ne 0) { throw '시험 수집·적재가 실패했습니다. 작업을 등록하지 않았습니다.' }

    New-Item -ItemType Directory -Path $stateDirectory -Force | Out-Null
    $encrypted = ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $connection -AsPlainText -Force)
    Set-Content -LiteralPath $credentialPath -Value $encrypted -Encoding ascii
    Set-Content -LiteralPath (Join-Path $stateDirectory 'python-path.txt') -Value $pythonPath -Encoding utf8
} finally {
    $connection = $null
    $passwordInput = $null
    $env:AIR_ECOS_DATABASE_URL = $previousUrl
    $env:AIR_DUCKDB_ROOT = $previousDuck
}

$scriptPath = Join-Path $PSScriptRoot 'run_daily.ps1'
$action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $scriptPath + '"') -WorkingDirectory $PSScriptRoot
$triggers = @((New-ScheduledTaskTrigger -Daily -At '09:40'), (New-ScheduledTaskTrigger -Daily -At '17:40'))
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable
$account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'AIR-ECOS-Market' -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Force | Out-Null
$registered = Get-ScheduledTask -TaskName 'AIR-ECOS-Market'
$times = @($registered.Triggers | ForEach-Object { ([datetime]$_.StartBoundary).ToString('HH:mm') })
if ($times.Count -ne 2 -or '09:40' -notin $times -or '17:40' -notin $times) {
    throw '작업은 등록됐지만 두 시작 시각 확인에 실패했습니다.'
}
Write-Output 'AIR-ECOS-Market 등록: 매일 09:40, 17:40 KST.'
Get-ScheduledTaskInfo -TaskName 'AIR-ECOS-Market' | Select-Object NextRunTime
