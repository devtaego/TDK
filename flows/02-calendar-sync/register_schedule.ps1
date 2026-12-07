# Run interactively from the Windows account that will own the task.
param([switch]$ClipboardHost)

$ErrorActionPreference = 'Stop'
if ((Get-TimeZone).Id -ne 'Korea Standard Time') {
    throw 'Windows time zone must be Korea Standard Time for 07:00 and 17:00 KST.'
}

function Get-AirPoolerHost {
    param([AllowEmptyString()][string]$InputText)

    $hostPattern = '[a-z0-9]+(?:[.-][a-z0-9]+)*[.]pooler[.]supabase[.]com'
    $candidate = $InputText.Trim()
    if ($candidate -match ('^' + $hostPattern + '$')) { return $candidate }
    $template = '^postgres(?:ql)?://postgres[.]aoltrwcziuyhdhdsztbq:[^@\r\n]+@(?<hostname>' +
        $hostPattern + '):5432/postgres(?:\?[^\r\n]*)?$'
    if ($candidate -match $template) { return $Matches.hostname }
    throw 'Copy the AIR Session pooler host or URI from Connect, then run this script with -ClipboardHost.'
}

function New-AirPoolerUri {
    param(
        [Parameter(Mandatory)][string]$PoolerHost,
        [Parameter(Mandatory)][System.Security.SecureString]$Password
    )

    $PoolerHost = $PoolerHost.Trim()
    if ($PoolerHost -notmatch '^[a-z0-9]+(?:[.-][a-z0-9]+)*[.]pooler[.]supabase[.]com$') {
        throw 'Copy only the Session pooler host (ending in .pooler.supabase.com), without the URI or port.'
    }
    if ($Password.Length -eq 0) { throw 'AIR database password is empty.' }

    $passwordText = [System.Net.NetworkCredential]::new('', $Password).Password
    try {
        $encodedPassword = [Uri]::EscapeDataString($passwordText)
        return ('postgresql://postgres.aoltrwcziuyhdhdsztbq:{0}@{1}:5432/postgres?sslmode=require' -f $encodedPassword, $PoolerHost)
    } finally {
        $passwordText = $null
        $encodedPassword = $null
    }
}

$credentialDirectory = Join-Path $env:LOCALAPPDATA 'AIR\BOKSchedule'
$credentialPath = Join-Path $credentialDirectory 'connection.dpapi'
$pythonPath = (Get-Command python -ErrorAction Stop).Source
$previousUrl = $env:AIR_SCHEDULE_DATABASE_URL
$connection = $null
$passwordInput = $null

try {
    if ($ClipboardHost) {
        $poolerHost = Get-AirPoolerHost -InputText (Get-Clipboard -Raw)
    } else {
        $poolerHost = Get-AirPoolerHost -InputText (Read-Host 'AIR Session pooler host (hostname only)')
    }
    $passwordInput = Read-Host 'Enter the existing AIR database password' -AsSecureString
    $connection = New-AirPoolerUri -PoolerHost $poolerHost -Password $passwordInput

    & $pythonPath -c "import importlib.util,sys; sys.exit(not all(importlib.util.find_spec(x) for x in ('requests','bs4','psycopg')))"
    if ($LASTEXITCODE -ne 0) {
        & $pythonPath -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the schedule collector dependencies.' }
    }
    $env:AIR_SCHEDULE_DATABASE_URL = $connection
    & $pythonPath (Join-Path $PSScriptRoot 'collect_bok_schedule.py') --publish
    if ($LASTEXITCODE -ne 0) {
        throw 'Live publish check failed. The task was not registered.'
    }

    New-Item -ItemType Directory -Path $credentialDirectory -Force | Out-Null
    $encrypted = ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $connection -AsPlainText -Force)
    Set-Content -LiteralPath $credentialPath -Value $encrypted -Encoding ascii
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'python-path.txt') -Value $pythonPath -Encoding utf8
} finally {
    $connection = $null
    $passwordInput = $null
    $env:AIR_SCHEDULE_DATABASE_URL = $previousUrl
}

$scriptPath = Join-Path $PSScriptRoot 'run_schedule.ps1'
$action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe') -Argument ('-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $scriptPath + '"') -WorkingDirectory $PSScriptRoot
$triggers = @((New-ScheduledTaskTrigger -Daily -At '07:00'), (New-ScheduledTaskTrigger -Daily -At '17:00'))
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable
$account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'AIR-BOK-Schedule' -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Force | Out-Null
$registered = Get-ScheduledTask -TaskName 'AIR-BOK-Schedule'
$times = @($registered.Triggers | ForEach-Object { ([datetime]$_.StartBoundary).ToString('HH:mm') })
if ($times.Count -ne 2 -or '07:00' -notin $times -or '17:00' -notin $times) {
    throw 'The task was registered, but verification of its two start times failed.'
}
Write-Output 'AIR-BOK-Schedule installed: 07:00, 17:00 KST.'
Get-ScheduledTaskInfo -TaskName 'AIR-BOK-Schedule' | Select-Object NextRunTime
