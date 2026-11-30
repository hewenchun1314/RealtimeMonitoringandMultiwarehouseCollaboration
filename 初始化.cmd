@echo off
setlocal DisableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap.ps1"
set "result=%errorlevel%"
if not "%result%"=="0" echo Initialization failed. See docs in the extracted folder.
if /i not "%~1"=="--no-pause" pause
exit /b %result%
