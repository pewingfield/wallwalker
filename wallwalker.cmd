@echo off
REM wallwalker [show|find|resume|skip|turn|tray ...] - control the running Wallwalker.
REM With no arguments it starts Wallwalker (if it is not already running).
REM Wallwalker puts this folder on your user PATH, so this works from any
REM terminal.
setlocal
set "APP=%~dp0wallwalker.py"
if not "%~1"=="" goto :command
where pythonw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pythonw "%APP%"
    exit /b 0
)
where pyw >nul 2>nul
if %errorlevel% equ 0 (
    start "" pyw "%APP%"
    exit /b 0
)
:command
where py >nul 2>nul
if %errorlevel% equ 0 goto :py
where python >nul 2>nul
if %errorlevel% equ 0 goto :python
echo [ERROR] Python not found on PATH.
exit /b 1
:py
py -3 "%APP%" %*
exit /b
:python
python "%APP%" %*
exit /b
