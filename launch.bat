@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHONW=%~dp0.venv\Scripts\pythonw.exe"

if not exist "%PYTHONW%" (
    echo.
    echo [错误] 没有找到虚拟环境。
    echo.
    echo 请先在当前目录依次执行：
    echo     python -m venv .venv
    echo     .venv\Scripts\pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

rem 用 pythonw 启动，不保留黑色控制台窗口；异常会写入 data\启动错误.log
start "" "%PYTHONW%" "%~dp0launcher.py"

endlocal
exit /b 0
