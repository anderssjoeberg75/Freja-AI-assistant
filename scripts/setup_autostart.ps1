# F.R.E.J.A. Windows Autostart Setup Script
# Configures or removes Windows Startup shortcut for the Freja Client HUD.

param (
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BatchFile = [System.IO.Path]::Combine($ProjectRoot, "start-freja.bat")
$StartupFolder = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Startup)
$ShortcutPath = [System.IO.Path]::Combine($StartupFolder, "FREJA Assistant.lnk")

if ($Remove) {
    if (Test-Path $ShortcutPath) {
        Remove-Item $ShortcutPath -Force
        Write-Host "[FREJA AUTOSTART] Removed startup shortcut: $ShortcutPath" -ForegroundColor Yellow
    } else {
        Write-Host "[FREJA AUTOSTART] No startup shortcut found to remove." -ForegroundColor Gray
    }
    exit 0
}

if (-not (Test-Path $BatchFile)) {
    Write-Error "[FREJA AUTOSTART] Could not find start-freja.bat at: $BatchFile"
}

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $BatchFile
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.WindowStyle = 7 # Minimized
$Shortcut.Description = "Start F.R.E.J.A. Client on Windows login"
$Shortcut.Save()

Write-Host "===========================================================" -ForegroundColor Cyan
Write-Host "  F.R.E.J.A. Autostart Configuration Updated" -ForegroundColor Green
Write-Host "===========================================================" -ForegroundColor Cyan
Write-Host "  Shortcut Location: $ShortcutPath"
Write-Host "  Target Batch File: $BatchFile"
Write-Host "  Working Directory: $ProjectRoot"
Write-Host "  Window Style:      Minimized (7)"
Write-Host "===========================================================" -ForegroundColor Cyan
