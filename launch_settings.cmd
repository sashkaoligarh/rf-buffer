@echo off
setlocal
set "PYTHONUTF8=1"
pushd "%~dp0"
start "" "%LOCALAPPDATA%\RFOverlay\venv\Scripts\pythonw.exe" -m rfbuffer.desktop
popd
