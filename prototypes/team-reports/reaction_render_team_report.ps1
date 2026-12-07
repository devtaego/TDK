$ErrorActionPreference = 'Stop'
$reportPath = Join-Path $PSScriptRoot 'AIR-ECOS-발표일-시장반응-팀공유-2026-12-06.docx'
$renderPath = Join-Path $PSScriptRoot 'rendered'
New-Item -ItemType Directory -Path $renderPath -Force | Out-Null
$pdfPath = Join-Path $renderPath 'team-report.pdf'
$word = $null
$document = $null
try {
    $word = New-Object -ComObject Word.Application
    if ($word.Documents.Count -ne 0) { throw 'Unexpected open documents; stopping without changing them.' }
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3
    $document = $word.Documents.Open($reportPath, $false, $true, $false)
    $document.Repaginate()
    $pages = $document.ComputeStatistics(2)
    $document.ExportAsFixedFormat($pdfPath, 17)
    Write-Output "Rendered pages: $pages"
    Write-Output $pdfPath
} finally {
    if ($null -ne $document) { $document.Close(0) }
    if ($null -ne $word -and $word.Documents.Count -eq 0) { $word.Quit() }
}
