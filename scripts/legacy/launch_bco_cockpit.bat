@echo off
title BCO TELEMETRY COCKPIT [UNIFIED 2x2]
mode con: cols=126 lines=38
color 0F
cd /d "%~dp0..\.."
python src\tui_cockpit.py --mode=unified
pause
