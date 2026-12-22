<#
Checks only by default. Stop the studio first for repairs. Select only the
needed steps. -Backend installs missing requirements into backend\.venv.
-Frontend installs missing node_modules from package-lock.json.
-Rebuild compiles the installed UI. No models or service processes are changed.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Backend, [switch]$Frontend, [switch]$Rebuild)
$ErrorActionPreference = 'Stop'
if (-not ($Backend -or $Frontend -or $Rebuild)) {
    Write-Output 'Diagnostics only. Repair options are -Backend, -Frontend and -Rebuild.'
    & (Join-Path $PSScriptRoot 'Check_VideoForge.ps1')
    return
}
if (-not $PSCmdlet.ShouldProcess($PSScriptRoot, 'Repair selected local components')) { return }
if (Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 3000,8003 }) {
    throw 'Ports 3000 or 8003 are in use. Stop the studio before repairing it.'
}
if ($Backend) {
    $Python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $Python)) {
        $Environment = Join-Path $PSScriptRoot 'backend\.venv'
        if (Test-Path -LiteralPath $Environment) { throw 'Incomplete environment. Preserve and inspect it before replacement.' }
        & uv venv --no-python-downloads --python 3.11 $Environment
        if ($LASTEXITCODE) { throw 'Cannot create the Python 3.11 environment.' }
    }
    & uv pip install --python $Python -e "$PSScriptRoot\backend[dev,ollama]"
    if ($LASTEXITCODE) { throw 'Backend dependency repair failed.' }
}
if ($Frontend -or $Rebuild) {
    Push-Location (Join-Path $PSScriptRoot 'frontend')
    try {
        if ($Frontend) {
            if (Test-Path -LiteralPath 'node_modules') {
                Write-Output 'Existing node_modules preserved. Inspect or back up this directory before replacing it.'
            } else {
                & npm.cmd ci --no-audit --no-fund
                if ($LASTEXITCODE) { throw 'Frontend dependency installation failed.' }
            }
        }
        if ($Rebuild) {
            & npm.cmd run build
            if ($LASTEXITCODE) { throw 'Frontend build failed.' }
        }
    } finally { Pop-Location }
}
& (Join-Path $PSScriptRoot 'Check_VideoForge.ps1')
