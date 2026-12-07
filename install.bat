@echo off
REM Double-click to install. Runs install.ps1 with -ExecutionPolicy Bypass
REM so Windows' default script-blocking policy doesn't stop it. Any
REM arguments are passed through, e.g.:  install.bat -Uninstall
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
