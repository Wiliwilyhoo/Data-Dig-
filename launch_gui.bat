@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel%==0 (
    python main.py
    goto :end
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 main.py
    goto :end
)

echo.
echo [ERROR] Khong tim thay Python tren may tinh nay!
echo [ERROR] Python was not found on this PC!
echo.
echo Vui long tai va cai dat Python 3.10+ tai: https://www.python.org/downloads/
echo (Nho tick o "Add Python to PATH" khi cai dat / Remember to check "Add Python to PATH")
echo.
pause
exit /b 1

:end
if errorlevel 1 pause
