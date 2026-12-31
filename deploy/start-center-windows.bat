@echo off
chcp 65001 >nul
title BPSP v2.5 Center Server - port 8780
rem BPSP v2.5 Center mode launcher for teacher PC / Windows Server (foreground; close window to stop).
cd /d "%~dp0"
if exist "..\run_bpsp.py" cd /d ".."

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python not found.
  echo Please install Python 3.10+ ^(tick "Add python.exe to PATH"^),
  echo or use BPSP-v2.5-portable.exe with shortcut target suffix: --center --port 8780
  pause
  exit /b 1
)

if not exist data mkdir data
echo ============================================================
echo   BPSP v2.5  CENTER MODE
echo   Local  URL : http://127.0.0.1:8780/
echo   LAN    URL : http://[this-computer-IPv4]:8780/   (run ipconfig)
echo   Data   dir : %CD%\data
echo   Tip: allow TCP 8780 in Windows Firewall for student PCs.
echo   Press Ctrl+C or close this window to stop the server.
echo ============================================================
python run_bpsp.py --direct --center --host 0.0.0.0 --port 8780
pause
