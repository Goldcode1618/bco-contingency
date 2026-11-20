@echo off
title BCO TELEMETRY COCKPIT [4-QUADRANT SNAP LAUNCHER]
cd /d "%~dp0..\.."

echo Launching BCO Cockpit Quadrants (Ares Trading Style Snap)...

start "BCO-Q1-SENTRY" cmd /k "mode con: cols=65 lines=18 && python src\tui_cockpit.py --pane=top-left"
timeout /t 1 /nobreak >nul

start "BCO-Q2-NETWORK" cmd /k "mode con: cols=65 lines=18 && python src\tui_cockpit.py --pane=top-right"
timeout /t 1 /nobreak >nul

start "BCO-Q3-OFFICE" cmd /k "mode con: cols=65 lines=18 && python src\tui_cockpit.py --pane=bottom-left"
timeout /t 1 /nobreak >nul

start "BCO-Q4-MASTER" cmd /k "mode con: cols=65 lines=18 && python src\tui_cockpit.py --pane=bottom-right"

echo All 4 Quadrants successfully dispatched to primary monitor corners.
