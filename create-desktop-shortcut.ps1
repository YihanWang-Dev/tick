# Create a shortcut for the source desktop launcher (PowerShell 5.1+).
# Usage: .\create-desktop-shortcut.ps1 [-Force]
# -DesktopDirectory is optional, e.g. for a custom shortcuts folder.
[CmdletBinding()]
param(
    [string]$DesktopDirectory = [Environment]::GetFolderPath('Desktop'),
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
try {
    if ($env:OS -ne 'Windows_NT') { throw 'Shortcut creation requires Windows.' }
    $Launcher = Join-Path $PSScriptRoot 'start-desktop.ps1'
    if (-not (Test-Path -LiteralPath $Launcher -PathType Leaf)) {
        throw 'start-desktop.ps1 not found. Keep both scripts in the repository root.'
    }
    if ([string]::IsNullOrWhiteSpace($DesktopDirectory) -or
        -not (Test-Path -LiteralPath $DesktopDirectory -PathType Container)) {
        throw 'Desktop directory is unavailable. Specify an existing folder with -DesktopDirectory.'
    }
    $ShortcutPath = Join-Path (Get-Item -LiteralPath $DesktopDirectory).FullName 'TSP Desktop.lnk'
    if ((Test-Path -LiteralPath $ShortcutPath) -and -not $Force) {
        throw 'TSP Desktop.lnk already exists. Use -Force to replace it.'
    }
    # Use the Windows PowerShell executable, independent of the current shell/PATH.
    $PowerShell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    if (-not (Test-Path -LiteralPath $PowerShell -PathType Leaf)) {
        throw 'Windows PowerShell executable not found.'
    }
    $Shell = $null
    $Shortcut = $null
    try {
        $Shell = New-Object -ComObject WScript.Shell
        $Shortcut = $Shell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $PowerShell
        # -File quotes paths with spaces/Unicode without treating them as shell code.
        # -NoExit keeps startup failures visible; Bypass applies only to this process.
        $Shortcut.Arguments = '-NoProfile -NoExit -ExecutionPolicy Bypass -File "{0}"' -f $Launcher
        $Shortcut.WorkingDirectory = $PSScriptRoot
        $Shortcut.Description = 'Start the local TSP desktop window'
        $Icon = Join-Path $PSScriptRoot 'brand\icon.ico'
        if (Test-Path -LiteralPath $Icon -PathType Leaf) { $Shortcut.IconLocation = "$Icon,0" }
        $Shortcut.Save()
    } finally {
        if ($null -ne $Shortcut) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shortcut) }
        if ($null -ne $Shell) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shell) }
    }
    Write-Host "Created: $ShortcutPath" -ForegroundColor Green
    Write-Host 'Double-click to start. The console stays open for logs; close it after TSP exits.'
    Write-Host 'If the repository moves, recreate the shortcut with -Force.'
} catch {
    Write-Host "[shortcut] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
