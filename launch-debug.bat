@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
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

echo 正在以调试模式启动，窗口会一直保留 ...
echo.
"%PYTHON%" "%~dp0launcher.py"
set "EXITCODE=%ERRORLEVEL%"

echo.
if "%EXITCODE%"=="0" (
    echo [程序已正常退出]
) else (
    echo [程序异常退出] 退出码：%EXITCODE%
    echo 详细堆栈见 data\启动错误.log
)
echo.
pause
endlocal
exit /b %EXITCODE%
