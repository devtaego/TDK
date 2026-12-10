# 마이그레이션 하나를 운영 DB 에 적용한다. 판정 작업(run_intraday.ps1)과 같은 암호화 연결·파이썬을 쓴다.
# 연결 문자열은 화면·로그에 나오지 않는다. 예:
#   powershell -ExecutionPolicy Bypass -File db\apply_migration.ps1 -File 31_anomaly_runs_holds.sql -Expect air.anomaly_runs,air.anomaly_holds
param([Parameter(Mandatory)][string]$File, [string[]]$Expect = @())

$ErrorActionPreference = 'Stop'
$configDir = Join-Path $env:LOCALAPPDATA 'AIR\Intraday'
$config = Get-Content -LiteralPath (Join-Path $configDir 'config.json') -Raw -Encoding utf8 | ConvertFrom-Json
$previousUrl = $env:AIR_ANOMALY_DATABASE_URL
try {
    $encrypted = (Get-Content -LiteralPath (Join-Path $configDir 'connection.dpapi') -Raw).Trim()
    $env:AIR_ANOMALY_DATABASE_URL = [System.Net.NetworkCredential]::new('', (ConvertTo-SecureString -String $encrypted)).Password
    $env:PYTHONIOENCODING = 'utf-8'
    $sql = Join-Path $PSScriptRoot (Join-Path 'migrations' $File)
    $pyArgs = @((Join-Path $PSScriptRoot 'apply_migration.py'), $sql)
    $names = @($Expect | ForEach-Object { $_ -split "," } | Where-Object { $_ })  # -File 로 부르면 쉼표 목록이 한 문자열로 온다
    if ($names.Count) { $pyArgs += @("--expect") + $names }
    & $config.python @pyArgs
    $code = $LASTEXITCODE
} finally {
    $env:AIR_ANOMALY_DATABASE_URL = $previousUrl
}
exit $code
