@echo off
REM Launch the standalone wallpaper host using pythonw so no console
REM window appears at login. Replaces running under Wallpaper Engine.

setlocal
cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pythonw host_app.py
    goto :end
)

where pyw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pyw host_app.py
    goto :end
)

where py >nul 2>nul
if %errorlevel% equ 0 (
    start "" /min py -3 host_app.py
    goto :end
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    start "" /min python host_app.py
    goto :end
)

echo [ERROR] Python not found on PATH.
exit /b 1

:end
endlocal
