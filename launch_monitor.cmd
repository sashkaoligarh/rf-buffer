@echo off
setlocal
set "PYTHONUTF8=1"
set "RFBUFFER_PYTHON=%LOCALAPPDATA%\RFOverlay\venv\Scripts\python.exe"
if not exist "%RFBUFFER_PYTHON%" (
    echo Windows Python was not found. Install Python 3.12+ and run: python -m rfbuffer
    pause
    exit /b 1
)
pushd "%~dp0"
"%RFBUFFER_PYTHON%" -m rfbuffer %*
set "RFBUFFER_RESULT=%ERRORLEVEL%"
popd
if not "%RFBUFFER_RESULT%"=="0" pause
exit /b %RFBUFFER_RESULT%
