# Blackout Contingency Orchestrator (BCO) — Deployment Setup Script
# Opt-in Windows Startup shortcut installation (-InstallStartup) and Windows Firewall rule
# for UDP port 50505 (requires Administrator for firewall). Supports -Uninstall cleanup.

param(
    [switch]$InstallStartup = $false,
    [switch]$InstallFirewallRule = $true,
    [switch]$Uninstall = $false
)

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VbsPath = Join-Path $PSScriptRoot "run_bco_silent.vbs"
$StartupDir = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupDir "BCO_Contingency_Daemon.lnk"
$RuleName = "BCO-CONTINGENCY Sentry UDP 50505"

if ($Uninstall) {
    if (Test-Path $ShortcutPath) {
        Remove-Item $ShortcutPath -Force
        Write-Host "[OK] Removed Startup shortcut: $ShortcutPath" -ForegroundColor Yellow
    } else {
        Write-Host "[INFO] Startup shortcut not present." -ForegroundColor DarkGray
    }

    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($isAdmin) {
        netsh advfirewall firewall delete rule name="$RuleName" | Out-Null
        Write-Host "[OK] Removed Firewall rule: $RuleName" -ForegroundColor Yellow
    }
    exit 0
}

if ($InstallStartup) {
    if (-not (Test-Path $VbsPath)) {
        Write-Error "Launcher not found: $VbsPath"
        exit 1
    }
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = "wscript.exe"
    $Shortcut.Arguments = "`"$VbsPath`""
    $Shortcut.WorkingDirectory = $RepoRoot
    $Shortcut.Description = "Blackout Contingency Orchestrator (BCO) Master Daemon"
    $Shortcut.Save()
    Write-Host "[OK] Startup shortcut installed at: $ShortcutPath" -ForegroundColor Green
} else {
    Write-Host "[INFO] Startup autostart skipped (opt-in only; pass -InstallStartup to enable)." -ForegroundColor DarkGray
}

if ($InstallFirewallRule) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($isAdmin) {
        netsh advfirewall firewall delete rule name="$RuleName" | Out-Null
        netsh advfirewall firewall add rule name="$RuleName" dir=in action=allow protocol=UDP localport=50505 profile=private | Out-Null
        Write-Host "[OK] Firewall rule added: $RuleName (UDP 50505 Inbound Private)" -ForegroundColor Green
    } else {
        Write-Warning "Skipping firewall rule creation (requires Administrator PowerShell). Run as Admin: netsh advfirewall firewall add rule name=`"$RuleName`" dir=in action=allow protocol=UDP localport=50505 profile=private"
    }
}
