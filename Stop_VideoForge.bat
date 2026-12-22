@echo off
setlocal
"%~dp0backend\.venv\Scripts\python.exe" "%~dp0scripts\windows\services.py" stop
set "code=%errorlevel%"
rem Keep the message on screen after a double-click. Any argument means a script is waiting.
if not "%code%"=="0" if "%~1"=="" pause
exit /b %code%
