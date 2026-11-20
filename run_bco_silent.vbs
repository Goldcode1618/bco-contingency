' ====================================================================================
' Blackout Contingency Orchestrator (BCO) — Silent Background Launcher (Single-Instance)
' Runs bco_daemon.py in background without persistent CMD console window (Style = 0)
' Checks WMI before launch and respects bco_stop.flag unless --force is passed.
' ====================================================================================

Option Explicit

Dim fso, wmi, procs, shell, scriptDir, daemonPath, stopFlagPath, forceStart, arg

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("Wscript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
daemonPath = scriptDir & "\src\bco_daemon.py"
stopFlagPath = "C:\Contingency_Backup\Logs\bco_stop.flag"

forceStart = False
For Each arg In WScript.Arguments
    If LCase(arg) = "--force" Or LCase(arg) = "/force" Or LCase(arg) = "--clear-stop" Then
        forceStart = True
    End If
Next

' Prevent duplicate bco_daemon.py launch via WMI check (matches pythonw.exe, pythonw3.12.exe, etc.)
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
Set procs = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE (Name LIKE 'pythonw%.exe' OR Name LIKE 'python%.exe') AND CommandLine LIKE '%bco_daemon.py%'")
If procs.Count > 0 Then
    WScript.Quit 0
End If

' Respect bco_stop.flag (from STOP_DAEMON / stop_bco.ps1 / TUI [K]) unless explicitly overridden
If fso.FileExists(stopFlagPath) Then
    If forceStart Then
        On Error Resume Next
        fso.DeleteFile stopFlagPath, True
        On Error GoTo 0
    Else
        WScript.Quit 0
    End If
End If

shell.Run "pythonw """ & daemonPath & """", 0, False
