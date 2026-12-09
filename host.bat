@echo off
REM Launch Wallwalker using pythonw so no console
REM window appears at login.

setlocal
cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pythonw wallwalker.py
    goto :end
)

where pyw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pyw wallwalker.py
    goto :end
)

where py >nul 2>nul
if %errorlevel% equ 0 (
    start "" /min py -3 wallwalker.py
    goto :end
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    start "" /min python wallwalker.py
    goto :end
)

echo [ERROR] Python not found on PATH.
exit /b 1

:end
endlocal
