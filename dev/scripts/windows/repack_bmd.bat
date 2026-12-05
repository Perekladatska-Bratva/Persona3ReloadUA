@echo off
rem REPACK_MODE=changed  - repack only XML files with real changes
rem REPACK_MODE=force    - repack every XML file, useful for debugging
set "REPACK_MODE=changed"
set "REPACK_ARGS="
if /I "%REPACK_MODE%"=="force" set "REPACK_ARGS=--force"
if not defined P3R_STAGING set "P3R_STAGING=%~dp0..\..\..\build\staging"
set "OUT_DIR=%P3R_STAGING%\P3R\Content\L10N\en"
if /I not "%OUT_DIR:~-7%"=="L10N\en" (
    echo ERROR: BMD output must be L10N\en only.
    pause
    exit /b 1
)
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

call "%~dp0..\..\..\dev\tools\ensure_p3r_closed.bat" || (
    echo.
    pause
    exit /b 1
)
echo Repacking translated XML files into L10N/en uassets... [%REPACK_MODE%]
echo Guard: BMD output is locked to L10N/en only.
echo.

"%~dp0..\..\..\dev\tools\bmd\P3RBmdTool.exe" --batch-import-xml ^
    "%~dp0..\..\..\translations\uk\xml" ^
    "%~dp0..\..\..\dev\tools\dds_l10n\source" ^
    "%OUT_DIR%" ^
    %REPACK_ARGS%

echo.
pause
