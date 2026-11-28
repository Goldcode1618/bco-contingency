' ====================================================================================
' Blackout Contingency Orchestrator (BCO) — Silent Background Launcher (Single-Instance)
' Runs src\bco_daemon.py in background via pythonw.exe without CMD window (Style = 0).
' Checks WMI before launch and respects bco_stop.flag unless --force is passed.
' ====================================================================================

Option Explicit

Dim fso, wmi, procs, shell, scriptDir, repoDir, daemonPath, stopFlagPath, forceStart, autorunFlag, arg, pythonwExe

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("Wscript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoDir = fso.GetParentFolderName(scriptDir)
daemonPath = repoDir & "\src\bco_daemon.py"
stopFlagPath = "C:\Contingency_Backup\Logs\bco_stop.flag"

forceStart = False
autorunFlag = False
For Each arg In WScript.Arguments
    If LCase(arg) = "--force" Or LCase(arg) = "/force" Or LCase(arg) = "--clear-stop" Then
        forceStart = True
    ElseIf LCase(arg) = "--autorun" Or LCase(arg) = "/autorun" Then
        autorunFlag = True
    End If
Next

' Prevent duplicate bco_daemon.py launch via WMI check (matches pythonw.exe, pythonw3.12.exe, etc.)
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
Set procs = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE (Name LIKE 'pythonw%.exe' OR Name LIKE 'python%.exe') AND CommandLine LIKE '%bco_daemon.py%'")
If procs.Count > 0 Then
    WScript.Quit 0
End If

' Respect bco_stop.flag (from STOP_DAEMON / stop_bco.ps1 / System Tray Stop) unless explicitly overridden
If fso.FileExists(stopFlagPath) Then
    If forceStart Then
        On Error Resume Next
        fso.DeleteFile stopFlagPath, True
        On Error GoTo 0
    Else
        WScript.Quit 0
    End If
End If

pythonwExe = "pythonw"
Dim preferredPythonw
preferredPythonw = shell.ExpandEnvironmentStrings("%USERPROFILE%\miniforge3\pythonw.exe")
If fso.FileExists(preferredPythonw) Then
    pythonwExe = """" & preferredPythonw & """"
End If

Dim daemonArgs
daemonArgs = """" & daemonPath & """"
If autorunFlag Then
    daemonArgs = daemonArgs & " --autorun"
End If

shell.CurrentDirectory = repoDir
shell.Run pythonwExe & " " & daemonArgs, 0, False
