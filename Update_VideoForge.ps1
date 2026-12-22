<#
Default output compares this branch to the last fetched origin/main.
-Fetch refreshes origin/main without modifying source files.
-Apply <full SHA> accepts only the reviewed origin/main tip and a clean
fast-forward. The previous commit stays on a new local backup branch.
No automatic environment, frontend, model or data changes.
#>
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Fetch, [ValidatePattern('^[0-9a-fA-F]{40}$')][string]$Apply)
$ErrorActionPreference = 'Stop'
function Invoke-VideoForgeGit {
    & git --no-optional-locks -C $PSScriptRoot @args
    if ($LASTEXITCODE) { throw "Git operation failed ($($args[0])). No automatic recovery attempted." }
}
if ($Fetch) {
    if (-not $PSCmdlet.ShouldProcess('origin/main', 'Fetch source updates')) { return }
    Invoke-VideoForgeGit fetch --no-tags origin main:refs/remotes/origin/main
}
$Current = Invoke-VideoForgeGit rev-parse --verify HEAD
$Candidate = Invoke-VideoForgeGit rev-parse --verify refs/remotes/origin/main
Write-Output "Current commit $Current"
Write-Output "Cached origin/main $Candidate"
Invoke-VideoForgeGit log --oneline -15 "$Current..$Candidate"
if (-not $Apply) {
    Write-Output 'To refresh the cached revision use -Fetch. To fast-forward use -Apply followed by the reviewed SHA.'
    return
}
if ($Apply -ne $Candidate) { throw 'Revision differs from origin/main. Review the cached revision first.' }
if ($Current -eq $Candidate) { Write-Output 'Already current.'; return }
if (-not $PSCmdlet.ShouldProcess($PSScriptRoot, "Fast-forward to $Candidate")) { return }
if (Invoke-VideoForgeGit status --porcelain --untracked-files=normal) { throw 'Save or commit current work first.' }
if (-not (Invoke-VideoForgeGit branch --show-current)) { throw 'Check out a local branch first.' }
Invoke-VideoForgeGit merge-base --is-ancestor $Current $Candidate
if (Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 3000,8003 }) {
    throw 'Stop VideoForge before updating source files.'
}
$Backup = 'backup/videoforge-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
Invoke-VideoForgeGit branch $Backup $Current
Write-Output "Previous source saved on local branch $Backup."
Invoke-VideoForgeGit merge --ff-only --no-overwrite-ignore $Candidate
Write-Output 'Review dependency changes and run Repair_VideoForge.ps1 -Rebuild before starting.'
