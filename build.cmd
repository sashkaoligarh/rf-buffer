@echo off
setlocal
set "PYTHONUTF8=1"
call "%~dp0tools\build_action.cmd"
if errorlevel 1 exit /b 1
"%LOCALAPPDATA%\RFOverlay\venv\Scripts\python.exe" "%~dp0tools\build_windows.py" %*
exit /b %ERRORLEVEL%
