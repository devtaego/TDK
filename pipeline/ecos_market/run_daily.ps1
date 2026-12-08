# AIR-ECOS-Market 예약 작업이 부른다. 최근 1년 환율·국고채를 받아 운영 Supabase 에 올린다 (1년보다 오래된 날은 지워진다).
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$stateDirectory = Join-Path $env:LOCALAPPDATA 'AIR\EcosMarket'
$work = Join-Path $HOME 'Documents\TDK-work'
$log = Join-Path $work 'ecos_market\daily-run.log'
New-Item -ItemType Directory -Path (Split-Path $log) -Force | Out-Null
$previousUrl = $env:AIR_ECOS_DATABASE_URL
$previousDuck = $env:AIR_DUCKDB_ROOT
$code = 1
try {
    $encrypted = (Get-Content -LiteralPath (Join-Path $stateDirectory 'connection.dpapi') -Raw).Trim()
    $secure = ConvertTo-SecureString -String $encrypted
    $env:AIR_ECOS_DATABASE_URL = [System.Net.NetworkCredential]::new('', $secure).Password
    $env:AIR_DUCKDB_ROOT = Join-Path $work 'duckdb'
    $python = (Get-Content -LiteralPath (Join-Path $stateDirectory 'python-path.txt') -Raw).Trim()
    $ErrorActionPreference = 'Continue'
    $output = & $python (Join-Path $PSScriptRoot 'collect_market_rates.py') --daily --publish --output (Join-Path $work 'ecos_market') 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Add-Content -LiteralPath $log -Value ($output | Out-String)
} catch {
    $code = 1
    Add-Content -LiteralPath $log -Value '설정을 읽지 못했거나 수집기를 실행하지 못했습니다.'
} finally {
    $env:AIR_ECOS_DATABASE_URL = $previousUrl
    $env:AIR_DUCKDB_ROOT = $previousDuck
    Add-Content -LiteralPath $log -Value ("[$(Get-Date -Format o)] exit=$code")
}
exit $code
