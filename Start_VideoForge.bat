@echo off
setlocal
if not exist "%~dp0backend\.venv\Scripts\python.exe" (
  echo Missing backend environment. See Repair_VideoForge.ps1.
  if "%~1"=="" pause
  exit /b 1
)
"%~dp0backend\.venv\Scripts\python.exe" "%~dp0scripts\windows\services.py" start %*
set "code=%errorlevel%"
rem Keep the message on screen after a double-click. Any argument means a script is waiting.
if not "%code%"=="0" if "%~1"=="" pause
exit /b %code%
