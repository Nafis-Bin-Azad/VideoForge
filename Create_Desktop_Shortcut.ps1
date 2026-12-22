<#
Adds a VideoForge icon to the desktop. It opens Start_VideoForge.bat.
An existing shortcut with the same name is left alone.
#>
$ErrorActionPreference = 'Stop'
$Path = Join-Path ([Environment]::GetFolderPath('Desktop')) 'VideoForge.lnk'
if (Test-Path -LiteralPath $Path) { Write-Output "Shortcut already exists: $Path"; return }
$Link = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
$Link.TargetPath = Join-Path $PSScriptRoot 'Start_VideoForge.bat'
$Link.WorkingDirectory = $PSScriptRoot
# A normal window, so a failed start can be read.
$Link.WindowStyle = 1
$Link.IconLocation = "$env:SystemRoot\System32\imageres.dll,18"
$Link.Description = 'Start VideoForge Studio'
$Link.Save()
Write-Output "Created $Path"
