@echo off
REM Launch the wallpaper HTTP server using pythonw so no console window
REM appears at login.

setlocal
cd /d "%~dp0"

where pythonw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pythonw serve_wallpapers.py
    goto :end
)

where pyw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pyw serve_wallpapers.py
    goto :end
)

where py >nul 2>nul
if %errorlevel% equ 0 (
    start "" /min py -3 serve_wallpapers.py
    goto :end
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    start "" /min python serve_wallpapers.py
    goto :end
)

echo [ERROR] Python not found on PATH.
exit /b 1

:end
endlocal
