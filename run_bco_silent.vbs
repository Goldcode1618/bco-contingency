' ====================================================================================
' Blackout Contingency Orchestrator (BCO v1.0.0) — Root Forwarder Launcher
' Delegates execution cleanly to scripts\run_bco_silent.vbs (single source of truth).
' ====================================================================================

Option Explicit

Dim fso, shell, rootDir, targetVbs, cmdArgs, arg

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("Wscript.Shell")

rootDir = fso.GetParentFolderName(WScript.ScriptFullName)
targetVbs = rootDir & "\scripts\run_bco_silent.vbs"

If Not fso.FileExists(targetVbs) Then
    WScript.Quit 1
End If

cmdArgs = "wscript.exe //B """ & targetVbs & """"
For Each arg In WScript.Arguments
    cmdArgs = cmdArgs & " """ & arg & """"
Next

shell.CurrentDirectory = rootDir
shell.Run cmdArgs, 0, False
