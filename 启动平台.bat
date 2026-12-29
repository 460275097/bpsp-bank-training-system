@echo off
chcp 65001 >nul
title 商业银行综合业务仿真实训平台
cd /d "%~dp0"

if exist "dist\商业银行综合业务仿真实训平台.exe" (
    echo 正在启动 EXE 版本...
    start "" "dist\商业银行综合业务仿真实训平台.exe"
    echo 服务窗口已另开，浏览器会自动打开。关闭那个窗口即停止服务。
    timeout /t 3 >nul
    exit /b
)

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Python，也没有找到已打包的 EXE。
    echo 请直接双击 dist\商业银行综合业务仿真实训平台.exe
    pause
    exit /b 1
)

echo 正在以源码方式启动（Python）...
python run_bpsp.py
pause
