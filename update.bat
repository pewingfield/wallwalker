@echo off
REM Wallwalker library refresh wrapper (the app also runs it weekly itself).
REM Task Scheduler runs this to refresh the wallpaper folder.

setlocal
cd /d "%~dp0"

REM Pick whichever Python launcher is on PATH.
where py >nul 2>nul
if %errorlevel% equ 0 (
    py -3 mtg_wallpapers.py
    goto :end
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    python mtg_wallpapers.py
    goto :end
)

echo [ERROR] Python not found on PATH.
echo Install from https://www.python.org/downloads/ and re-run.
exit /b 1

:end
endlocal
