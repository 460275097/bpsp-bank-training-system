@echo off
chcp 65001 >nul
title 打包 BPSP 为 EXE
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+
    pause & exit /b 1
)

python -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo 正在安装 PyInstaller（需要联网一次）...
    python -m pip install pyinstaller
)

if not exist "app\panel_seed.csv" (
    echo 生成内置面板数据...
    python tools\dump_seed.py
)

echo 开始打包...
python -m PyInstaller --noconfirm --clean --onefile ^
  --name "商业银行综合业务仿真实训平台" ^
  --add-data "web;web" ^
  --add-data "app/panel_seed.csv;app" ^
  --add-data "app/panel_seed.csv;data" ^
  --collect-all app run_bpsp.py

if errorlevel 1 (
    echo [失败] 打包出错，请看上面的日志
    pause & exit /b 1
)

echo.
echo 打包完成： dist\商业银行综合业务仿真实训平台.exe
echo 正在做产物自测...
python tools\test_exe.py
pause
