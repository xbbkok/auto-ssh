param(
    [Parameter(Mandatory = $true)][ValidateSet('add', 'remove')][string]$Action,
    [Parameter(Mandatory = $true)][string]$Dir
)

# Add or remove one directory from the *user* PATH, idempotently.
# Called by the NSIS installer/uninstaller.

$ErrorActionPreference = 'Stop'
$entry = $Dir.TrimEnd('\')
$current = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($null -eq $current) { $current = '' }

$parts = @($current -split ';')
$kept = New-Object System.Collections.ArrayList
$found = $false
foreach ($part in $parts) {
    if ([string]::IsNullOrWhiteSpace($part)) { continue }
    if ($part.Trim().TrimEnd('\') -ieq $entry) {
        $found = $true
        if ($Action -eq 'add') { [void]$kept.Add($part) }
    } else {
        [void]$kept.Add($part)
    }
}

if ($Action -eq 'add' -and -not $found) {
    [void]$kept.Add($entry)
    [Environment]::SetEnvironmentVariable('Path', ($kept -join ';'), 'User')
    Write-Output "PATH += $entry"
} elseif ($Action -eq 'remove' -and $found) {
    [Environment]::SetEnvironmentVariable('Path', ($kept -join ';'), 'User')
    Write-Output "PATH -= $entry"
} else {
    Write-Output "PATH unchanged"
}
exit 0
