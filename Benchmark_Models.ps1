<#
Preview a local benchmark. Pass -Run to create one isolated test project per
model and collect actual measurements. No paid providers or full productions.
Example: .\Benchmark_Models.ps1 -Models z_image,z_image_base -Repeats 2 -Run
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidateSet('flux2_klein_4b','z_image','z_image_base','ltx2_22B_distilled_gguf_q4_k_m','ltx2_22B_distilled_1_1','kokoro')]
    [string[]]$Models = @('flux2_klein_4b'),
    [ValidateRange(1,5)][int]$Repeats = 1,
    [switch]$Run
)
$ErrorActionPreference = 'Stop'
$Options = @('measure', '--repeats', "$Repeats", '--models') + $Models
if ($Run -and $PSCmdlet.ShouldProcess(($Models -join ', '), "Run $Repeats local benchmark pass(es)")) {
    & (Join-Path $PSScriptRoot 'Check_VideoForge.ps1') -RequireRunning
    $Options += '--run'
}
& (Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe') -B (Join-Path $PSScriptRoot 'scripts\windows\benchmark.py') @Options
if ($LASTEXITCODE) { throw 'Benchmark failed. Check the reported job in Studio before retrying.' }
