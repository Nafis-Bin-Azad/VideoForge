<#
Validate the existing short demo. -Run queues a new local export of its
current revision, preserving the original media and previous exports.
#>
[CmdletBinding(SupportsShouldProcess)]
param([ValidatePattern('^[0-9a-f]{32}$')][string]$ProjectId, [switch]$Run)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'Check_VideoForge.ps1') -RequireRunning
$Options = @('demo')
if ($ProjectId) { $Options += @('--project', $ProjectId) }
if ($Run -and $PSCmdlet.ShouldProcess('VideoForge demo', 'Render a new local MP4 from existing assets')) {
    $Options += '--run'
}
& (Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe') -B (Join-Path $PSScriptRoot 'scripts\windows\benchmark.py') @Options
if ($LASTEXITCODE) { throw 'Demo validation or export failed. Review the project before retrying.' }
