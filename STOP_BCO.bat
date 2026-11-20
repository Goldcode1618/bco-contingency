@echo off
REM Blackout Contingency Orchestrator (BCO) - One-Click Clean Stop
powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\stop_bco.ps1" %*
exit /b 0
