@echo off
chcp 65001 >nul
cd /d "%~dp0..\..\.."
py -3 dev\tools\build\build_mod.py %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
