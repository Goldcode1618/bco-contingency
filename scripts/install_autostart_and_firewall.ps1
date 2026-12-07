# Blackout Contingency Orchestrator (BCO) — Deployment Setup Script
# Opt-in Windows Task Scheduler autostart (-InstallStartup, Opsi A: AtLogOn Interactive PT0S Zero-Admin)
# and Windows Firewall rule for UDP port 50505 (requires Administrator for firewall). Supports -Uninstall cleanup.

param(
    [switch]$InstallStartup = $false,
    [switch]$InstallFirewallRule = $true,
    [switch]$RegisterHost = $true,
    [switch]$Uninstall = $false
)

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VbsPath = Join-Path $PSScriptRoot "run_bco_silent.vbs"
$StartupDir = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupDir "BCO_Contingency_Daemon.lnk"
$MarkerPath = Join-Path $RepoRoot "config\installed_host.json"
$RuleName = "BCO-CONTINGENCY Sentry UDP 50505"
$RunKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RunValueName = "BCO_Contingency_Daemon"
$TaskName = "BCO_Contingency_Daemon"

function Remove-LegacyStartupEntries {
    if (Test-Path $ShortcutPath) {
        Remove-Item $ShortcutPath -Force
        Write-Host "[OK] Removed legacy Startup shortcut: $ShortcutPath" -ForegroundColor Yellow
    } else {
        Write-Host "[INFO] Legacy Startup shortcut not present." -ForegroundColor DarkGray
    }
    if (Test-Path $RunKeyPath) {
        $existingRun = Get-ItemProperty -Path $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
        if ($existingRun) {
            Remove-ItemProperty -Path $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
            Write-Host "[OK] Removed legacy Registry Run autostart: $RunKeyPath\$RunValueName" -ForegroundColor Yellow
        } else {
            Write-Host "[INFO] Legacy Registry Run autostart not present." -ForegroundColor DarkGray
        }
    }
}

if ($Uninstall) {
    Remove-LegacyStartupEntries
    try {
        $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($existingTask) {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop
            Write-Host "[OK] Unregistered Scheduled Task: $TaskName" -ForegroundColor Yellow
        } else {
            Write-Host "[INFO] Scheduled Task '$TaskName' not present." -ForegroundColor DarkGray
        }
    } catch {
        Write-Warning "Failed to unregister Scheduled Task '$TaskName': $($_.Exception.Message)"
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

    # Clean legacy shell:startup shortcut and HKCU Run entry first to guarantee no duplicate launches
    Remove-LegacyStartupEntries

    try {
        $taskAction = New-ScheduledTaskAction `
            -Execute "wscript.exe" `
            -Argument "//B `"$VbsPath`" --autorun" `
            -WorkingDirectory $RepoRoot

        $taskTrigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        $taskTrigger.Delay = "PT0S"

        $taskPrincipal = New-ScheduledTaskPrincipal `
            -UserId $env:USERNAME `
            -LogonType Interactive `
            -RunLevel Limited

        $taskSettings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -MultipleInstances IgnoreNew
        $taskSettings.DisallowStartIfOnBatteries = $false
        $taskSettings.StopIfGoingOnBatteries = $false

        Register-ScheduledTask `
            -TaskName $TaskName `
            -Action $taskAction `
            -Trigger $taskTrigger `
            -Principal $taskPrincipal `
            -Settings $taskSettings `
            -Description "Blackout Contingency Orchestrator (BCO) Master Daemon (AtLogOn Interactive PT0S)" `
            -Force `
            -ErrorAction Stop | Out-Null

        Write-Host "[OK] Scheduled Task '$TaskName' registered (AtLogOn Interactive, Delay=PT0S, ExecutionTimeLimit=PT0S, MultipleInstances=IgnoreNew)." -ForegroundColor Green
    } catch {
        $errMsg = $_.Exception.Message
        $hresult = if ($_.Exception.HResult) { "0x{0:X8}" -f ($_.Exception.HResult -band 0xFFFFFFFF) } else { "N/A" }
        Write-Error "Failed to register Scheduled Task '$TaskName' (HResult=$hresult): $errMsg"
        exit 1
    }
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

if ($RegisterHost) {
    $hostName = $env:COMPUTERNAME.Trim().ToUpper()
    $existingHosts = @()
    if (Test-Path $MarkerPath) {
        try {
            $existing = Get-Content $MarkerPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($existing.authorized_hosts) {
                $existingHosts = @($existing.authorized_hosts | ForEach-Object { "$_".Trim().ToUpper() })
            }
        } catch {}
    }
    if ($existingHosts -notcontains $hostName) {
        $existingHosts += $hostName
    }
    $markerObj = [ordered]@{
        installed_hostname = $hostName
        authorized_hosts   = @($existingHosts | Select-Object -Unique)
        installed_at_wib   = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss") + " WIB"
        profile            = if ($hostName -eq "GOLDENRATIO1618") { "AM5_WORKSTATION_PRIMARY" } else { "DESKTOP_AUTHORIZED" }
    }
    $markerJson = $markerObj | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText($MarkerPath, $markerJson + [Environment]::NewLine, [System.Text.UTF8Encoding]::new($false))
    Write-Host "[OK] Registered installed host '$hostName' in $MarkerPath" -ForegroundColor Green
}
