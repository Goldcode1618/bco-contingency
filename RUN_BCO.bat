@echo off
REM Blackout Contingency Orchestrator (BCO) - One-Click Start (Background + System Tray)
start "" /B wscript.exe //B "%~dp0scripts\run_bco_silent.vbs" --force
exit /b 0
