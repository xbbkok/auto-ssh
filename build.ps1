#Requires -Version 5.1
<#
.SYNOPSIS
    Build auto-ssh.exe (single file) and the NSIS installer.

.EXAMPLE
    .\build.ps1                 # both artifacts into .\dist
    .\build.ps1 -SkipInstaller  # only the portable exe
#>
[CmdletBinding()]
param(
    [switch]$SkipExe,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

$arguments = @("$root\build\build.py")
if ($SkipExe) { $arguments += "--skip-exe" }
if ($SkipInstaller) { $arguments += "--skip-installer" }

& python @arguments
exit $LASTEXITCODE
