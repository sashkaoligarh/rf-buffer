@echo off
setlocal
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "RFBUFFER_VS=%%i"
if not defined RFBUFFER_VS exit /b 1
call "%RFBUFFER_VS%\VC\Auxiliary\Build\vcvars32.bat"
if errorlevel 1 exit /b 1
pushd "%~dp0.."
set "RFBUFFER_ACTION_OUT=out\action"
if not "%~1"=="" set "RFBUFFER_ACTION_OUT=%~1"
if not exist "%RFBUFFER_ACTION_OUT%" mkdir "%RFBUFFER_ACTION_OUT%"
cl /nologo /W4 /WX /O2 /MT /LD native\action.cpp /Fo"%RFBUFFER_ACTION_OUT%\probe.obj" /Fe"%RFBUFFER_ACTION_OUT%\RFBufferAction32.dll" /link user32.lib /IMPLIB:"%RFBUFFER_ACTION_OUT%\RFBufferAction32.lib"
if errorlevel 1 (popd & exit /b 1)
cl /nologo /W4 /WX /O2 /MT native\action_loader.cpp /Fo"%RFBUFFER_ACTION_OUT%\loader.obj" /Fe"%RFBUFFER_ACTION_OUT%\RFBufferAction32.exe" /link user32.lib
set "RFBUFFER_RESULT=%ERRORLEVEL%"
popd
exit /b %RFBUFFER_RESULT%
