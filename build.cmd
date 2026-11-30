@echo off
setlocal
set "PYTHONUTF8=1"
if not defined RFBUFFER_PYTHON (
    if exist "%~dp0.venv\Scripts\python.exe" (
        set "RFBUFFER_PYTHON=%~dp0.venv\Scripts\python.exe"
    ) else (
        set "RFBUFFER_PYTHON=python"
    )
)
call "%~dp0tools\build_action.cmd"
if errorlevel 1 exit /b 1
"%RFBUFFER_PYTHON%" "%~dp0tools\build_windows.py" %*
exit /b %ERRORLEVEL%
