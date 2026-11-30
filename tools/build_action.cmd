@echo off
setlocal
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "RFBUFFER_VS=%%i"
if not defined RFBUFFER_VS exit /b 1
call "%RFBUFFER_VS%\VC\Auxiliary\Build\vcvars32.bat"
if errorlevel 1 exit /b 1
pushd "%~dp0.."
if not exist out\action mkdir out\action
cl /nologo /W4 /WX /O2 /MT /LD native\action.cpp /Foout\action\probe.obj /Feout\action\RFBufferAction32.dll /link user32.lib /IMPLIB:out\action\RFBufferAction32.lib
if errorlevel 1 (popd & exit /b 1)
cl /nologo /W4 /WX /O2 /MT native\action_loader.cpp /Foout\action\loader.obj /Feout\action\RFBufferAction32.exe /link user32.lib
set "RFBUFFER_RESULT=%ERRORLEVEL%"
popd
exit /b %RFBUFFER_RESULT%
