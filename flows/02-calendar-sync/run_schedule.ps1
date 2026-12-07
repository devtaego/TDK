$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$credentialPath = Join-Path $env:LOCALAPPDATA 'AIR\BOKSchedule\connection.dpapi'
$airScheduleLog = Join-Path $PSScriptRoot 'schedule-run.log'
$previousUrl = $env:AIR_SCHEDULE_DATABASE_URL
$code = 1
try {
    $encrypted = (Get-Content -LiteralPath $credentialPath -Raw).Trim()
    $secure = ConvertTo-SecureString -String $encrypted
    $env:AIR_SCHEDULE_DATABASE_URL = [System.Net.NetworkCredential]::new('', $secure).Password
    $airSchedulePython = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'python-path.txt') -Raw).Trim()
    $ErrorActionPreference = 'Continue'
    $output = & $airSchedulePython (Join-Path $PSScriptRoot 'collect_bok_schedule.py') --publish 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Add-Content -LiteralPath $airScheduleLog -Value ($output | Out-String)
} catch {
    $code = 1
    Add-Content -LiteralPath $airScheduleLog -Value 'Unable to load the AIR scheduler configuration or run the collector.'
} finally {
    $env:AIR_SCHEDULE_DATABASE_URL = $previousUrl
    Add-Content -LiteralPath $airScheduleLog -Value ("[$(Get-Date -Format o)] exit=$code")
}
exit $code
