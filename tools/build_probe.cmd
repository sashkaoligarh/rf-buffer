@echo off
setlocal
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "RFBUFFER_VS=%%i"
if not defined RFBUFFER_VS exit /b 1
call "%RFBUFFER_VS%\VC\Auxiliary\Build\vcvars32.bat"
if errorlevel 1 exit /b 1
pushd "%~dp0.."
if not exist out\probe mkdir out\probe
cl /nologo /W4 /WX /O2 /MT /LD native\probe.cpp /Foout\probe\probe.obj /Feout\probe\RFBufferProbe32.dll /link user32.lib /IMPLIB:out\probe\RFBufferProbe32.lib
if errorlevel 1 (popd & exit /b 1)
cl /nologo /W4 /WX /O2 /MT native\loader.cpp /Foout\probe\loader.obj /Feout\probe\RFBufferProbe32.exe /link user32.lib
set "RFBUFFER_RESULT=%ERRORLEVEL%"
popd
exit /b %RFBUFFER_RESULT%
