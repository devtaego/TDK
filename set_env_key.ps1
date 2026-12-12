param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][string]$Value,
    [string]$EnvPath = (Join-Path $PSScriptRoot '.env')
)

# .env에서 키 한 줄만 바꾸거나 없으면 추가한다. 값은 화면에 출력하지 않는다.
$clean = $Value.Trim().Trim('"').Trim("'")
if (-not $clean) { throw "값이 비어 있어요." }

$lines = @()
if (Test-Path -LiteralPath $EnvPath) {
    $lines = @(Get-Content -LiteralPath $EnvPath -Encoding UTF8)
}

$found = $false
$new = foreach ($line in $lines) {
    if ($line -match "^\s*$([regex]::Escape($Name))\s*=") {
        $found = $true
        "$Name=$clean"
    } else {
        $line
    }
}
if (-not $found) { $new += "$Name=$clean" }

[System.IO.File]::WriteAllLines($EnvPath, [string[]]$new, (New-Object System.Text.UTF8Encoding($false)))
"$Name 저장 완료 ($EnvPath). 값은 표시하지 않았어요."
