@echo off
chcp 65001 >nul
REM Blackout Contingency Orchestrator (BCO v1.0.0) - Forensic History Summary Viewer
set "PY_EXE=%USERPROFILE%\miniforge3\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" "%~dp0scripts\bco_history_report.py" --export-md %*
echo.
pause
