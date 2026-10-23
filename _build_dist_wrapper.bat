@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "RETAIN_USER_DATA=0"
set "SKIP_FRONTEND=0"
set "NO_PAUSE=1"
set "PYTHON_EXE=C:\Users\Administrator\AppData\Local\Programs\Python\Python314\python.exe"

REM electron/ source keeps disappearing after each build (cause unknown;
REM not the build script - verified 4 times). Restore from backup so the
REM build does not abort on the missing-entry-point guard.
if not exist "electron\main.cjs" (
    echo [ERROR] Missing tracked Electron source. Restore it from this branch before building.
    exit /b 1
)

echo [WRAPPER] RETAIN_USER_DATA=%RETAIN_USER_DATA% (0=dist, no user data)
echo.

call "EXE打包构建.bat"
exit /b %errorlevel%
