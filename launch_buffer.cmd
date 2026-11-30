@echo off
setlocal
set "PYTHONUTF8=1"
set "RFBUFFER_PYTHON=%LOCALAPPDATA%\RFOverlay\venv\Scripts\python.exe"
if not exist "%RFBUFFER_PYTHON%" (
    echo Windows Python 3.12+ is required.
    exit /b 1
)
"%RFBUFFER_PYTHON%" "%~dp0tools\start_buffer.py" %*
exit /b %ERRORLEVEL%
