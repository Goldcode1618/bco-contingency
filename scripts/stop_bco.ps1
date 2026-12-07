# Blackout Contingency Orchestrator (BCO) — Clean Manual Kill-Switch
# Signals graceful stop (so System Tray icon removes itself with zero ghost icons),
# then force-stops any stubborn bco_daemon.py / gui_countdown.py / run_bco_silent.vbs processes.

param(
    [switch]$RemoveAutostart = $false
)

$ErrorActionPreference = "SilentlyContinue"
$LogDir = "C:\Contingency_Backup\Logs"
$StopFlag = Join-Path $LogDir "bco_stop.flag"
$PidFile = Join-Path $LogDir "bco_daemon.pid"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
Set-Content -Path $StopFlag -Value ("STOP_REQUESTED " + (Get-Date -Format "o")) -Encoding UTF8

function Get-BcoProcesses {
    Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -match '^(pythonw?(\d+(\.\d+)*)?|wscript)\.exe$') -and
        ($_.CommandLine -match 'bco_daemon\.py|gui_countdown\.py|run_bco_silent\.vbs')
    }
}

# 1. Wait up to 1.8s for graceful self-shutdown (removes Windows System Tray icon cleanly)
$graceDeadline = (Get-Date).AddMilliseconds(1800)
while ((Get-Date) -lt $graceDeadline) {
    $alive = @(Get-BcoProcesses)
    if ($alive.Count -eq 0) {
        break
    }
    Start-Sleep -Milliseconds 150
}

# 2. Force-terminate any remaining processes
$stopped = 0
$procs = @(Get-BcoProcesses)
foreach ($p in $procs) {
    try {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
        Write-Host "[OK] Force-stopped PID $($p.ProcessId) ($($p.Name))" -ForegroundColor Green
        $stopped++
    } catch {
        Write-Warning "Could not stop PID $($p.ProcessId): $_"
    }
}

if (Test-Path $PidFile) {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

if ($RemoveAutostart) {
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $ShortcutPath = Join-Path $StartupDir "BCO_Contingency_Daemon.lnk"
    if (Test-Path $ShortcutPath) {
        Remove-Item $ShortcutPath -Force
        Write-Host "[OK] Removed Startup shortcut: $ShortcutPath" -ForegroundColor Yellow
    }
    $RunKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    $RunValueName = "BCO_Contingency_Daemon"
    if (Test-Path $RunKeyPath) {
        $existingRun = Get-ItemProperty -Path $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
        if ($existingRun) {
            Remove-ItemProperty -Path $RunKeyPath -Name $RunValueName -ErrorAction SilentlyContinue
            Write-Host "[OK] Removed Registry Run autostart: $RunKeyPath\$RunValueName" -ForegroundColor Yellow
        }
    }
    $TaskName = "BCO_Contingency_Daemon"
    $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        Write-Host "[OK] Unregistered Scheduled Task: $TaskName" -ForegroundColor Yellow
    }
}

Write-Host "[DONE] BCO stopped cleanly. Force-terminated: $stopped. Stop flag set at: $StopFlag" -ForegroundColor Cyan
