<# Inspect dependencies and managed listeners. Use -RequireRunning to also test the studio and its API. #>
[CmdletBinding()]
param([switch]$RequireRunning)
$ErrorActionPreference = 'Stop'
$Python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'Missing backend environment. See Repair_VideoForge.ps1.'
}
$Options = @()
if ($RequireRunning) { $Options += '--require-running' }
$Prior = $env:PYTHONDONTWRITEBYTECODE
try {
    $env:PYTHONDONTWRITEBYTECODE = '1'
    & $Python (Join-Path $PSScriptRoot 'scripts\windows\services.py') check @Options
    if ($LASTEXITCODE) { throw 'VideoForge checks failed. See the messages above.' }
    if ($RequireRunning) {
        $Routes = Invoke-RestMethod -Uri 'http://127.0.0.1:8003/openapi.json' -TimeoutSec 10 -MaximumRedirection 0
        if (-not $Routes.paths.'/api/studio/projects'.get -or -not $Routes.paths.'/api/studio/projects/{pid}/jobs'.post) {
            throw 'The running API does not expose the studio project and queue routes.'
        }
        Write-Output 'Studio project and queue routes registered.'
    }
} finally {
    $env:PYTHONDONTWRITEBYTECODE = $Prior
}
