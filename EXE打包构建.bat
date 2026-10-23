@echo off
REM === Lanren Puhuo Electron Green Build Script (One-Click) ===
chcp 65001 >nul
cd /d "%~dp0"

if not defined APP_DISPLAY_NAME set "APP_DISPLAY_NAME=懒人铺货"
set "APP_EXE_NAME=%APP_DISPLAY_NAME%.exe"
set "RELEASE_DIR=release\%APP_DISPLAY_NAME%"
set "RCEDIT_EXE=node_modules\rcedit\bin\rcedit-x64.exe"
set "BUILD_SUCCESS=1"

echo ============================================
echo   %APP_DISPLAY_NAME% - One-Click Build
echo ============================================
echo.

if not defined PYTHON_EXE set "PYTHON_EXE=python"
if not defined NPM_CMD set "NPM_CMD=npm"
if not defined SKIP_ZIP set "SKIP_ZIP=0"
if not defined ENABLE_JS_OBFUSCATION set "ENABLE_JS_OBFUSCATION=1"
if not defined PROTECT_PYTHON_SOURCE set "PROTECT_PYTHON_SOURCE=1"

REM --- Ask whether to skip frontend build ---
if not defined SKIP_FRONTEND (
    set SKIP_FRONTEND=0
    choice /C YN /M "Skip frontend build (Y=skip, N=rebuild)"
    REM choice: Y=1 N=2；括号块内 %errorlevel% 会提前展开，必须用运行时判断 if errorlevel
    if not errorlevel 2 set SKIP_FRONTEND=1
) else (
    echo [INFO] SKIP_FRONTEND=%SKIP_FRONTEND%
)
echo.

REM --- Check python ---
"%PYTHON_EXE%" --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found.
    goto :end
)

REM --- Check node/npm ---
call %NPM_CMD% --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] npm not found, please install Node.js first.
    goto :end
)

REM --- Read version from launcher/version.py ---
for /f "tokens=3" %%a in ('findstr /b "CURRENT_VERSION" launcher\version.py') do set "APP_VER=%%~a"
if not defined APP_VER (
    echo [ERROR] Failed to read application version.
    goto :end
)
echo [INFO] Current version: v%APP_VER%
echo.

echo [1/6] Cleaning old build output...
REM === 用户数据保护：清 release 前抢救旧包的本地数据库，构建完成后写回新包 ===
REM RETAIN_USER_DATA=1（默认）：自用换包——打包后新包继续带着你的数据（账号/卡券/商品）。
REM RETAIN_USER_DATA=0（分发）：发给别人——不抢救也不写回，新包是干净空库，绝不携带你的数据。
if not defined RETAIN_USER_DATA set "RETAIN_USER_DATA=1"
set "USER_DB_BACKUP=%TEMP%\lanren_puhuo_user_db_%RANDOM%.sqlite"
set "USER_DATA_BACKUP_DIR=%TEMP%\lanren_puhuo_user_data_%RANDOM%"
set "USER_DB_RESCUED=0"
set "USER_DATA_RESCUED=0"
if "%RETAIN_USER_DATA%"=="0" (
    echo        [数据保护] 分发模式：不保留用户数据，新包为空库模板
    if exist "%RELEASE_DIR%\resources\app\data\app.sqlite" (
        del /f "%RELEASE_DIR%\resources\app\data\app.sqlite"
    )
) else if exist "%RELEASE_DIR%\resources\app\data\app.sqlite" (
    copy /y "%RELEASE_DIR%\resources\app\data\app.sqlite" "%USER_DB_BACKUP%" >nul
    if exist "%USER_DB_BACKUP%" (
        set "USER_DB_RESCUED=1"
        echo        [数据保护] 已抢救旧包用户数据库到 %USER_DB_BACKUP%
    )
    mkdir "%USER_DATA_BACKUP_DIR%" >nul 2>&1
    REM bitbrowser_profiles.json 已不再被代码读取，但保留在保护清单里，
    REM 以免老用户升级时该文件被清掉。
    for %%F in (license.dat bitbrowser_profiles.json update_config.json) do (
        if exist "%RELEASE_DIR%\resources\app\data\%%F" (
            copy /y "%RELEASE_DIR%\resources\app\data\%%F" "%USER_DATA_BACKUP_DIR%\%%F" >nul
            set "USER_DATA_RESCUED=1"
        )
    )
) else (
    echo        [数据保护] 旧包无用户数据库（首次打包/空包），无需抢救
)
if exist "build_output" (
    echo        Removing build_output...
    REM rmdir 在超过 MAX_PATH 的路径上会失败并留下空壳，使下一次打包直接中止。
    "%PYTHON_EXE%" "%~dp0scripts\remove_tree_longpath.py" "build_output" >nul
    if exist "build_output" (
        echo [ERROR] Failed to remove build_output. Close running packaged services and retry.
        goto :end
    )
)
if exist "release" (
    echo        Removing release...
    "%PYTHON_EXE%" "%~dp0scripts\remove_tree_longpath.py" "release" >nul
    if exist "release" (
        echo [ERROR] Failed to remove release. Close %RELEASE_DIR% before rebuilding.
        goto :end
    )
)
mkdir release 2>nul
echo        Done.

if %SKIP_FRONTEND% equ 1 goto :skip_frontend

echo [2/6] Building frontend...
cd frontend
if not exist "node_modules\.bin\vite.cmd" (
    echo [ERROR] Missing local frontend dependency: node_modules\.bin\vite.cmd
    echo [ERROR] Restore frontend\node_modules from local/offline dependencies before building.
    cd ..
    goto :end
)
if not exist "node_modules\.bin\tsc.cmd" (
    echo [ERROR] Missing local frontend dependency: node_modules\.bin\tsc.cmd
    echo [ERROR] Restore frontend\node_modules from local/offline dependencies before building.
    cd ..
    goto :end
)
if "%ENABLE_JS_OBFUSCATION%"=="1" (
    if not exist "node_modules\.bin\javascript-obfuscator.cmd" (
        echo [ERROR] Missing local frontend dependency: node_modules\.bin\javascript-obfuscator.cmd
        echo [ERROR] Restore frontend\node_modules from local/offline dependencies before building.
        cd ..
        goto :end
    )
)
REM --- 本地客户端前端构建模式：纯用户端（不注册 admin 路由，云端管理端独立）。
REM     构建产物写 dist-local，不覆盖 frontend\dist（Web full 构建共用源目录）。
REM     build:local（--mode exe）由 vite.config 的 define 强制注入 VITE_APP_RUNTIME_MODE=local，
REM     不依赖环境变量，杜绝误打成 full 产物导致客户端白屏。 ---
call %NPM_CMD% run build:local -- --outDir dist-local
if errorlevel 1 (
    echo [ERROR] npm run build failed.
    cd ..
    goto :end
)
cd ..

if not exist "frontend\dist-local\index.html" (
    echo [ERROR] Frontend build output not found.
    goto :end
)
echo [INFO] Frontend build complete (local client mode).
goto :after_frontend

:skip_frontend
echo [2/6] Skipping frontend build.

:after_frontend
set "FRONTEND_DIST=frontend\dist-local"
if not exist "frontend\dist-local\index.html" (
    if not exist "frontend\dist\index.html" (
        echo [ERROR] frontend\dist-local and frontend\dist both missing. Run full build first.
        goto :end
    )
    set "FRONTEND_DIST=frontend\dist"
    echo [WARN] frontend\dist-local missing, falling back to frontend\dist full-mode build.
)
if "%ENABLE_JS_OBFUSCATION%"=="1" (
    REM 本块在 :skip_frontend 之后，复用已有产物时会对着已混淆的 JS 再混淆一遍。
    REM 该工具是原地改写，重复执行会持续膨胀并可能破坏代码。仅在复用（SKIP_FRONTEND=1）
    REM 时检查标记：全新构建必定是未混淆的源产物，无需检查也不会误判。
    if "%SKIP_FRONTEND%"=="1" (
        findstr /s /m /c:"_0x" "%FRONTEND_DIST%\assets\*.js" >nul 2>&1
        if not errorlevel 1 (
            echo [WARN] Frontend JavaScript already obfuscated; skipping to avoid double obfuscation.
            goto :after_obfuscation
        )
    )
    echo [INFO] Obfuscating frontend JavaScript...
    if not exist "frontend\node_modules\.bin\javascript-obfuscator.cmd" (
        echo [ERROR] javascript-obfuscator not found in local frontend\node_modules.
        goto :end
    )
    for /r "%FRONTEND_DIST%\assets" %%F in (*.js) do (
        call "frontend\node_modules\.bin\javascript-obfuscator.cmd" "%%~fF" --output "%%~fF" --target browser --compact true --control-flow-flattening false --dead-code-injection false --string-array true --string-array-threshold 0.35 --rename-globals false --self-defending false
        if errorlevel 1 (
            echo [ERROR] Frontend JavaScript obfuscation failed: %%~fF
            goto :end
        )
    )
)

:after_obfuscation

echo [3/6] Preparing Electron runtime...
if not exist "node_modules\electron\dist\electron.exe" (
    echo [ERROR] Missing local Electron runtime: node_modules\electron\dist\electron.exe
    echo [ERROR] Restore root node_modules from local/offline dependencies before building.
    goto :end
)
if not exist "%RCEDIT_EXE%" (
    echo [ERROR] Missing local rcedit executable: %RCEDIT_EXE%
    echo [ERROR] Restore root node_modules from local/offline dependencies before building.
    goto :end
)
set DIST_DIR=build_output\electron.dist
set APP_DIR=%DIST_DIR%\resources\app
xcopy /E /I /Y "node_modules\electron\dist" "%DIST_DIR%" >nul
if errorlevel 1 (
    echo [ERROR] Failed to copy Electron runtime.
    goto :end
)
if exist "%DIST_DIR%\electron.exe" ren "%DIST_DIR%\electron.exe" "%APP_EXE_NAME%"
REM --- 瘦身：Electron 语言包只保留 zh-CN / en-US（~38MB -> ~2MB） ---
REM     en-US 必须保留（Electron 缺它会回退失败），zh-CN 为产品语言。
for %%L in ("%DIST_DIR%\locales\*.pak") do (
    if /i not "%%~nL"=="zh-CN" if /i not "%%~nL"=="en-US" del /q "%%~fL"
)
"%RCEDIT_EXE%" "%DIST_DIR%\%APP_EXE_NAME%" --set-icon "launcher\assets\app-icon.ico" --set-version-string "ProductName" "%APP_DISPLAY_NAME%" --set-version-string "FileDescription" "%APP_DISPLAY_NAME%" --set-version-string "OriginalFilename" "%APP_EXE_NAME%" --set-version-string "CompanyName" "%APP_DISPLAY_NAME%" --set-file-version "%APP_VER%.0" --set-product-version "%APP_VER%.0"
if errorlevel 1 (
    echo [ERROR] Failed to update EXE icon/version metadata.
    goto :end
)
if exist "%APP_DIR%" rmdir /s /q "%APP_DIR%"
mkdir "%APP_DIR%" 2>nul

echo [4/6] Copying project files to dist...

REM --- electron/ 是 Electron 主进程入口（package.json 的 main），缺失会打出起不来的包 ---
if not exist "electron\main.cjs" (
    echo [ERROR] Missing source electron\main.cjs. Restore the electron\ directory before packaging.
    goto :end
)

REM --- Copy sub-service source and common ---
xcopy /E /I /Y "electron" "%APP_DIR%\electron" >nul
xcopy /E /I /Y "launcher" "%APP_DIR%\launcher" >nul
xcopy /E /I /Y "backend-web" "%APP_DIR%\backend-web" >nul
xcopy /E /I /Y "websocket" "%APP_DIR%\websocket" >nul
xcopy /E /I /Y "scheduler" "%APP_DIR%\scheduler" >nul
xcopy /E /I /Y "common" "%APP_DIR%\common" >nul
xcopy /E /I /Y "%FRONTEND_DIST%" "%APP_DIR%\frontend\dist" >nul
copy /Y "package.json" "%APP_DIR%\package.json" >nul
if exist "package-lock.json" copy /Y "package-lock.json" "%APP_DIR%\package-lock.json" >nul
if not exist "%APP_DIR%\electron\main.cjs" (
    echo [ERROR] electron\main.cjs missing from dist dir; Electron entry point would be broken.
    goto :end
)

"%PYTHON_EXE%" -c "import json; from pathlib import Path; paths=list((Path(r'%APP_DIR%')/'common/services/captcha/human_trails').glob('*.json')); [path.write_text(json.dumps({key:value for key,value in json.loads(path.read_text(encoding='utf-8')).items() if key in ('passed','slide_code','trail')},ensure_ascii=False),encoding='utf-8') for path in paths]; print('packaged captcha samples sanitized:',len(paths))"
if errorlevel 1 (
    echo [ERROR] Failed to sanitize packaged captcha samples.
    goto :end
)

REM --- Copy pythonw.exe to dist dir (used for launching sub-services without console window) ---
if exist "%PYTHON_EXE%" (
    for %%P in ("%PYTHON_EXE%") do set "PYTHON_DIR=%%~dpP"
) else (
    for %%P in (python.exe) do set "PYTHON_DIR=%%~dp$PATH:P"
)
if not exist "%APP_DIR%\python.exe" (
    if exist "%PYTHON_DIR%python.exe" (
        copy /Y "%PYTHON_DIR%python.exe" "%APP_DIR%\python.exe" >nul
        echo [INFO] Copied python.exe to dist dir
    ) else (
        echo [WARN] python.exe not found, Playwright fallback install may fail
    )
)
if not exist "%APP_DIR%\pythonw.exe" (
    if exist "%PYTHON_DIR%pythonw.exe" (
        copy /Y "%PYTHON_DIR%pythonw.exe" "%APP_DIR%\pythonw.exe" >nul
        echo [INFO] Copied pythonw.exe to dist dir
    ) else (
        echo [WARN] pythonw.exe not found, sub-services may show console windows
    )
)

REM --- Copy Python standard library so standalone python.exe can work ---
REM    python.exe needs at least encodings module to start. Copy the Lib
REM    directory from the build machine's Python installation.
if defined PYTHON_DIR (
    if not exist "%APP_DIR%\Lib\encodings" (
        if exist "%PYTHON_DIR%Lib" (
            echo [INFO] Copying Python standard library...
            REM xcopy 在拷贝 4.8 万文件的 Lib 树时会耗尽内部缓冲并静默截断：
            REM 只向 stderr 打一句 Insufficient memory 就停下，退出码却仍是成功，
            REM 于是 string/sqlite3/urllib 等成片缺失却报"拷贝完成"。必须用 robocopy。
            REM robocopy 退出码小于 8 算成功（包括"已复制文件"的 1），达到 8 才是失败。
            REM 排除 __pycache__：它是可重建的中间产物，且 lark_oapi 带着它会超过
            REM Windows 260 字符路径上限，使产物目录连 rmdir 都删不掉。
            robocopy "%PYTHON_DIR%Lib" "%APP_DIR%\Lib" /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP /R:1 /W:1 >nul
            if errorlevel 8 (
                echo [ERROR] Failed to copy Python standard library.
                goto :end
            )
            echo [INFO] Python standard library copied to dist dir
        ) else (
            echo [WARN] Python Lib dir not found at %PYTHON_DIR%Lib, standalone python.exe may fail
        )
    )
    if exist "%PYTHON_DIR%DLLs" (
        echo [INFO] Copying Python DLL extensions...
        robocopy "%PYTHON_DIR%DLLs" "%APP_DIR%\DLLs" /E /NFL /NDL /NJH /NJS /NP /R:1 /W:1 >nul
        if errorlevel 8 (
            echo [ERROR] Failed to copy Python DLL extensions.
            goto :end
        )
    ) else (
        echo [WARN] Python DLLs dir not found at %PYTHON_DIR%DLLs
    )
    copy /Y "%PYTHON_DIR%*.dll" "%APP_DIR%" >nul
    REM 自检：截断的 stdlib 拷贝必须在这里就失败，不能等到 SQLite 初始化时才以一句莫名其妙的 No module named 暴露。
    if exist "%APP_DIR%\python.exe" (
        "%APP_DIR%\python.exe" -c "import string, logging, sqlite3, urllib.request, zipfile, unittest, email, json; print('packaged stdlib import ok')"
        if errorlevel 1 (
            echo [ERROR] Packaged Python standard library is incomplete.
            goto :end
        )
    )
)

REM --- Ensure runtime dependencies required by packaged startup ---
REM    These packages are declared by backend-web/websocket but may be absent
REM    from the build machine's shared Python Lib copy.
if exist "%APP_DIR%\python.exe" (
    echo [INFO] Copying packaged backend/runtime dependencies from local Python...
    "%PYTHON_EXE%" "%~dp0scripts\copy_python_runtime_deps.py" "%APP_DIR%\Lib\site-packages"
    if errorlevel 1 (
        echo [ERROR] Failed to copy packaged backend/runtime dependencies from local Python.
        goto :end
    )
)
REM --- Browser runtime is provided by the built-in Electron browser. ---
REM Do not bundle Playwright/Patchright Chromium revisions: they add more than 1GB
REM and are not needed — automation drives the app's own Electron via CDP.
if exist "%APP_DIR%\ms-playwright" rmdir /s /q "%APP_DIR%\ms-playwright"
echo [INFO] Browser automation uses the built-in Electron browser; skipped bundled Chromium.

REM --- Remove build/test-only packages copied from the shared Python install. ---
REM Keep runtime libraries and all declared business dependencies intact.
for /d %%D in (
    "%APP_DIR%\Lib\site-packages\artifact_tool_v2*"
    "%APP_DIR%\Lib\site-packages\nuitka*"
    "%APP_DIR%\Lib\site-packages\ordered_set*"
    "%APP_DIR%\Lib\site-packages\zstandard*"
    "%APP_DIR%\Lib\site-packages\pip*"
    "%APP_DIR%\Lib\site-packages\setuptools*"
    "%APP_DIR%\Lib\site-packages\wheel*"
    "%APP_DIR%\Lib\site-packages\pytest*"
    "%APP_DIR%\Lib\site-packages\_pytest*"
    "%APP_DIR%\Lib\site-packages\pluggy*"
    "%APP_DIR%\Lib\site-packages\iniconfig*"
    "%APP_DIR%\Lib\site-packages\pdfminer*"
    "%APP_DIR%\Lib\site-packages\pdfplumber*"
    "%APP_DIR%\Lib\site-packages\pdf2image*"
    "%APP_DIR%\Lib\site-packages\pypdf*"
    "%APP_DIR%\Lib\site-packages\reportlab*"
    "%APP_DIR%\Lib\site-packages\docx"
    "%APP_DIR%\Lib\site-packages\python_docx*"
    "%APP_DIR%\Lib\site-packages\pptx"
    "%APP_DIR%\Lib\site-packages\python_pptx*"
    "%APP_DIR%\Lib\site-packages\paramiko*"
    "%APP_DIR%\Lib\site-packages\invoke*"
    "%APP_DIR%\Lib\site-packages\pandas*"
    "%APP_DIR%\Lib\site-packages\numpy*"
    "%APP_DIR%\Lib\site-packages\redis*"
    "%APP_DIR%\Lib\site-packages\asyncmy*"
    "%APP_DIR%\Lib\site-packages\pymysql*"
    REM --- 瘦身：本地客户端浏览器自动化走 DrissionPage 直连内置 Electron 浏览器，
    REM     Playwright/Patchright 的 node 驱动（~203MB）不再进包。 ---
    "%APP_DIR%\Lib\site-packages\playwright*"
    "%APP_DIR%\Lib\site-packages\patchright*"
    "%APP_DIR%\Lib\site-packages\pyee*"
    REM --- 瘦身：业务代码全部 HTTP 直连 AI 接口（无 import openai），打包工具不进包。 ---
    "%APP_DIR%\Lib\site-packages\openai*"
    "%APP_DIR%\Lib\site-packages\PyInstaller*"
    "%APP_DIR%\Lib\site-packages\_pyinstaller_hooks_contrib*"
    REM --- 瘦身：这些是构建机共享 Python 环境里装的、与业务无关的包（约 55MB）。
    REM     已用 AST 静态扫描 510 个 .py 确认零 import（含间接），
    REM     且打包末尾的冷启动 import 校验会兜底：删错会直接构建失败。
    REM     注意 pygments 不在清单内——它被 httpx[jedi 等] 声明依赖，
    REM     虽然仅 cli extra 用得到、我们的库模式不需要，但保守保留。 ---
    "%APP_DIR%\Lib\site-packages\jedi*"
    "%APP_DIR%\Lib\site-packages\networkx*"
    "%APP_DIR%\Lib\site-packages\androguard*"
    "%APP_DIR%\Lib\site-packages\capstone*"
    "%APP_DIR%\Lib\site-packages\IPython*"
    "%APP_DIR%\Lib\site-packages\ipython*"
) do (
    if exist "%%~fD" rmdir /s /q "%%~fD"
)

REM --- 瘦身：Python 标准库里客户端用不到的模块（测试套件/IDE/打包引导等 ~37MB） ---
REM     tkinter（launcher 桌面 GUI 用）与 unittest（个别运行时路径引用）保留。
for %%D in (test idlelib ensurepip pydoc_data) do (
    if exist "%APP_DIR%\Lib\%%D" rmdir /s /q "%APP_DIR%\Lib\%%D"
)

REM --- Clean temp files from copies ---
if exist "%APP_DIR%\backend-web\logs" rmdir /s /q "%APP_DIR%\backend-web\logs"
if exist "%APP_DIR%\websocket\logs" rmdir /s /q "%APP_DIR%\websocket\logs"
if exist "%APP_DIR%\scheduler\logs" rmdir /s /q "%APP_DIR%\scheduler\logs"
if exist "%APP_DIR%\backend-web\.env" del /f "%APP_DIR%\backend-web\.env"
if exist "%APP_DIR%\websocket\.env" del /f "%APP_DIR%\websocket\.env"
if exist "%APP_DIR%\scheduler\.env" del /f "%APP_DIR%\scheduler\.env"
if exist "%APP_DIR%\backend-web\.env.example" del /f "%APP_DIR%\backend-web\.env.example"
if exist "%APP_DIR%\websocket\.env.example" del /f "%APP_DIR%\websocket\.env.example"
if exist "%APP_DIR%\scheduler\.env.example" del /f "%APP_DIR%\scheduler\.env.example"
if exist "%APP_DIR%\backend-web\pyproject.toml" del /f "%APP_DIR%\backend-web\pyproject.toml"
if exist "%APP_DIR%\websocket\pyproject.toml" del /f "%APP_DIR%\websocket\pyproject.toml"
if exist "%APP_DIR%\scheduler\pyproject.toml" del /f "%APP_DIR%\scheduler\pyproject.toml"
if exist "%APP_DIR%\backend-web\static\uploads" rmdir /s /q "%APP_DIR%\backend-web\static\uploads"
if exist "%APP_DIR%\websocket\static\uploads" rmdir /s /q "%APP_DIR%\websocket\static\uploads"
if exist "%APP_DIR%\scheduler\static\uploads" rmdir /s /q "%APP_DIR%\scheduler\static\uploads"
if exist "%APP_DIR%\backend-web\data" rmdir /s /q "%APP_DIR%\backend-web\data"
if exist "%APP_DIR%\websocket\data" rmdir /s /q "%APP_DIR%\websocket\data"
if exist "%APP_DIR%\scheduler\data" rmdir /s /q "%APP_DIR%\scheduler\data"
if exist "%APP_DIR%\websocket\browser_data" rmdir /s /q "%APP_DIR%\websocket\browser_data"
REM --- Create a clean local SQLite database for the release. Never copy dev/runtime data. ---
if not exist "%APP_DIR%\data" mkdir "%APP_DIR%\data"
REM 清空 data 下全部运行时子目录（browser_profile 等测试/运行产物），只保留全新空库
for /d %%D in ("%APP_DIR%\data\*") do rmdir /s /q "%%~fD"
if exist "%APP_DIR%\data\app.sqlite" del /f "%APP_DIR%\data\app.sqlite"
for %%D in ("%APP_DIR%\backend-web" "%APP_DIR%\websocket" "%APP_DIR%\scheduler" "%APP_DIR%\common" "%APP_DIR%\launcher") do (
    for /d /r "%%~fD" %%C in (__pycache__) do (
        if exist "%%~fC" rmdir /s /q "%%~fC"
    )
    del /s /q "%%~fD\*.pyc" 2>nul
    del /s /q "%%~fD\*.pyo" 2>nul
    if exist "%%~fD\.pytest_cache" rmdir /s /q "%%~fD\.pytest_cache"
    if exist "%%~fD\.mypy_cache" rmdir /s /q "%%~fD\.mypy_cache"
    if exist "%%~fD\temp" rmdir /s /q "%%~fD\temp"
    if exist "%%~fD\tmp" rmdir /s /q "%%~fD\tmp"
)

REM --- Validate cold packaged Python imports before copying release ---
set "PYTHONNOUSERSITE=1"
set "LOCAL_CLIENT_MODE=true"
set "DATABASE_BACKEND=sqlite"
set "LOCAL_CLIENT_DATA_DIR=data"
set "LOCAL_SQLITE_PATH=data\app.sqlite"
echo [INFO] Updating bundled local SQLite schema...
pushd "%APP_DIR%\backend-web"
set "PYTHONPATH=.."
"..\python.exe" -m common.db.init_database
if errorlevel 1 (
    popd
    echo [ERROR] bundled local SQLite schema update failed.
    goto :end
)
"..\python.exe" -c "from common.db.local_sqlite import assert_local_sqlite_schema_complete; assert_local_sqlite_schema_complete(); print('bundled local SQLite schema complete')"
if errorlevel 1 (
    popd
    echo [ERROR] bundled local SQLite schema completeness check failed.
    goto :end
)
"..\python.exe" -c "import sqlite3; from common.core.config import get_settings; db=get_settings().local_sqlite_file; c=sqlite3.connect(db); cur=c.cursor(); tables=['xy_accounts','xy_account_login_logs']; counts={t:cur.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in tables}; c.close(); assert all(v == 0 for v in counts.values()), counts; print('bundled local SQLite has no account/runtime data:', db)"
if errorlevel 1 (
    popd
    echo [ERROR] bundled local SQLite contains account/runtime data.
    goto :end
)
popd
echo [INFO] Validating packaged service imports...
pushd "%APP_DIR%\backend-web"
set "PYTHONPATH=.."
set "LOCAL_CLIENT_DATA_DIR=data"
set "LOCAL_SQLITE_PATH=data\app.sqlite"
"..\python.exe" -c "import main; import common.utils.security; import bcrypt; import pyautogui; print('backend-web import ok')"
if errorlevel 1 (
    popd
    echo [ERROR] backend-web packaged import validation failed.
    goto :end
)
"..\python.exe" -c "import DrissionPage; print('browser control imports ok (DrissionPage)')"
if errorlevel 1 (
    popd
    echo [ERROR] DrissionPage packaged import validation failed.
    goto :end
)
"..\python.exe" -c "import importlib.util; assert importlib.util.find_spec('playwright') is None, 'playwright must NOT be bundled'; assert importlib.util.find_spec('patchright') is None, 'patchright must NOT be bundled'; print('playwright/patchright correctly absent')"
if errorlevel 1 (
    popd
    echo [ERROR] Playwright/Patchright must not be bundled in the slim client.
    goto :end
)
popd
pushd "%APP_DIR%\websocket"
set "PYTHONPATH=.."
set "LOCAL_CLIENT_DATA_DIR=data"
set "LOCAL_SQLITE_PATH=data\app.sqlite"
"..\python.exe" -c "import main; print('websocket import ok')"
if errorlevel 1 (
    popd
    echo [ERROR] websocket packaged import validation failed.
    goto :end
)
popd
pushd "%APP_DIR%\scheduler"
set "PYTHONPATH=.."
set "LOCAL_CLIENT_DATA_DIR=data"
set "LOCAL_SQLITE_PATH=data\app.sqlite"
"..\python.exe" -c "import main; print('scheduler import ok')"
if errorlevel 1 (
    popd
    echo [ERROR] scheduler packaged import validation failed.
    goto :end
)
popd

if "%PROTECT_PYTHON_SOURCE%"=="1" (
    echo [INFO] Compiling Python business source to bytecode...
    copy /Y "%APP_DIR%\launcher\compile_pyc.py" "%TEMP%\lanren_compile_pyc.py" >nul
    "%APP_DIR%\python.exe" "%TEMP%\lanren_compile_pyc.py" "%APP_DIR%\backend-web" "%APP_DIR%\websocket" "%APP_DIR%\scheduler" "%APP_DIR%\common" "%APP_DIR%\launcher"
    if errorlevel 1 (
        echo [ERROR] Python bytecode protection failed.
        goto :end
    )
    if exist "%TEMP%\lanren_compile_pyc.py" del /f "%TEMP%\lanren_compile_pyc.py"
    echo [INFO] Validating bytecode-only service imports...
    pushd "%APP_DIR%\backend-web"
    set "PYTHONPATH=.."
    set "LOCAL_CLIENT_DATA_DIR=data"
    set "LOCAL_SQLITE_PATH=data\app.sqlite"
    "..\python.exe" -c "import main; import common.utils.security; import bcrypt; import pyautogui; print('backend-web pyc import ok')"
    if errorlevel 1 (
        popd
        echo [ERROR] backend-web bytecode import validation failed.
        goto :end
    )
    "..\python.exe" -c "from common.services.xianyu_publish_service import get_xianyu_publisher_class; get_xianyu_publisher_class(); print('backend-web dynamic bytecode load ok')"
    if errorlevel 1 (
        popd
        echo [ERROR] backend-web dynamic bytecode load validation failed.
        goto :end
    )
    popd
    pushd "%APP_DIR%\websocket"
    set "PYTHONPATH=.."
    set "LOCAL_CLIENT_DATA_DIR=data"
    set "LOCAL_SQLITE_PATH=data\app.sqlite"
    "..\python.exe" -c "import main; print('websocket pyc import ok')"
    if errorlevel 1 (
        popd
        echo [ERROR] websocket bytecode import validation failed.
        goto :end
    )
    popd
    pushd "%APP_DIR%\scheduler"
    set "PYTHONPATH=.."
    set "LOCAL_CLIENT_DATA_DIR=data"
    set "LOCAL_SQLITE_PATH=data\app.sqlite"
    "..\python.exe" -c "import main; print('scheduler pyc import ok')"
    if errorlevel 1 (
        popd
        echo [ERROR] scheduler bytecode import validation failed.
        goto :end
    )
    popd
)

REM --- 剥离构建期自检产生的字节码缓存 ---
REM     拷贝 Lib 时已用 /XD __pycache__ 排除，但随后用打包 python.exe 跑的导入自检
REM     会重新生成它们（实测 1268 个 / 26.7MB 进包）。这些 .pyc 头部记录构建机
REM     绝对路径，进包属信息泄漏，还会把 lark_oapi 那类深层路径重新推过 260 上限。
if exist "%APP_DIR%\Lib" (
    for /d /r "%APP_DIR%\Lib" %%C in (__pycache__) do (
        if exist "%%~fC" rmdir /s /q "%%~fC"
    )
    del /s /q "%APP_DIR%\Lib\*.pyc" >nul 2>&1
)

echo [5/6] Moving to release dir...
"%PYTHON_EXE%" "%~dp0scripts\copy_with_progress.py" "%DIST_DIR%" "%RELEASE_DIR%"
if errorlevel 1 (
    echo [INFO] Fallback to xcopy...
    xcopy /E /I /Y "%DIST_DIR%" "%RELEASE_DIR%" >nul
    if errorlevel 1 (
        echo [ERROR] Failed to copy green release directory.
        goto :end
    )
)
if not exist "%RELEASE_DIR%\logs" mkdir "%RELEASE_DIR%\logs" >nul
if not exist "%RELEASE_DIR%\%APP_EXE_NAME%" (
    echo [ERROR] Packaged executable missing: %RELEASE_DIR%\%APP_EXE_NAME%
    goto :end
)

REM --- Remove service-local runtime data only; keep resources\app\data\app.sqlite as packaged template. ---
if exist "%RELEASE_DIR%\data" rmdir /s /q "%RELEASE_DIR%\data"
if exist "%RELEASE_DIR%\resources\app\backend-web\data" rmdir /s /q "%RELEASE_DIR%\resources\app\backend-web\data"
if exist "%RELEASE_DIR%\resources\app\websocket\data" rmdir /s /q "%RELEASE_DIR%\resources\app\websocket\data"
if exist "%RELEASE_DIR%\resources\app\scheduler\data" rmdir /s /q "%RELEASE_DIR%\resources\app\scheduler\data"
if exist "%RELEASE_DIR%\resources\app\backend-web\logs" rmdir /s /q "%RELEASE_DIR%\resources\app\backend-web\logs"
if exist "%RELEASE_DIR%\resources\app\websocket\logs" rmdir /s /q "%RELEASE_DIR%\resources\app\websocket\logs"
if exist "%RELEASE_DIR%\resources\app\scheduler\logs" rmdir /s /q "%RELEASE_DIR%\resources\app\scheduler\logs"
if exist "%RELEASE_DIR%\resources\app\logs" rmdir /s /q "%RELEASE_DIR%\resources\app\logs"
REM 自动备份目录可能含用户数据快照，打包产物一律清空（分发安全 + 自用换包由数据保护写回）
if exist "%RELEASE_DIR%\resources\app\backups" rmdir /s /q "%RELEASE_DIR%\resources\app\backups"

REM === 热更运行时文件：属于「本机跑过什么」的状态，不该随包分发 ===
REM hotfix_applied.json 尤其危险：它记录「已应用过的版本」，若把测试时写入的版本带进包，
REM 客户端会跳过该版本的热更（check 时按已应用过滤）。hotfix_state.json 若停在
REM ready/failed，还会让新包一启动就弹「待应用更新」。
if exist "%RELEASE_DIR%\resources\app\data\hotfix_applied.json" del /f /q "%RELEASE_DIR%\resources\app\data\hotfix_applied.json"
if exist "%RELEASE_DIR%\resources\app\data\hotfix_state.json" del /f /q "%RELEASE_DIR%\resources\app\data\hotfix_state.json"
if exist "%RELEASE_DIR%\resources\app\data\hotfix_backup" rmdir /s /q "%RELEASE_DIR%\resources\app\data\hotfix_backup"
if exist "%RELEASE_DIR%\resources\app\data\hotfix_releases" rmdir /s /q "%RELEASE_DIR%\resources\app\data\hotfix_releases"

REM === 用户数据写回：把抢救的旧包数据库覆盖新包空模板，重新打包不再丢用户数据 ===
if "%USER_DB_RESCUED%"=="1" (
    if exist "%USER_DB_BACKUP%" (
        copy /y "%USER_DB_BACKUP%" "%RELEASE_DIR%\resources\app\data\app.sqlite" >nul
        if exist "%RELEASE_DIR%\resources\app\data\app.sqlite" (
            echo        [数据保护] 已把旧包用户数据库写回新包（账号/商品/设置/地址完整保留）
            del /f "%USER_DB_BACKUP%" >nul 2>&1
        ) else (
            echo        [数据保护][警告] 用户数据库写回失败，请手动从 %USER_DB_BACKUP% 恢复
        )
    )
    if "%USER_DATA_RESCUED%"=="1" (
        REM bitbrowser_profiles.json 已不再被代码读取，但保留在保护清单里，
        REM 以免老用户升级时该文件被清掉。
        for %%F in (license.dat bitbrowser_profiles.json update_config.json) do (
            if exist "%USER_DATA_BACKUP_DIR%\%%F" (
                copy /y "%USER_DATA_BACKUP_DIR%\%%F" "%RELEASE_DIR%\resources\app\data\%%F" >nul
            )
        )
        echo        [数据保护] 已把旧包授权/浏览器配置写回新包
    )
    if exist "%USER_DATA_BACKUP_DIR%" rmdir /s /q "%USER_DATA_BACKUP_DIR%" >nul 2>&1
) else if "%RETAIN_USER_DATA%"=="0" (
    echo        [数据保护] 分发模式：新包为干净空库，不含任何用户数据，可安全发给他人
) else (
    echo        [数据保护] 本次为全新打包（空库模板）
)

if "%SKIP_ZIP%"=="1" (
    echo [6/6] Skipping release zip.
    goto :build_complete
)

echo [6/6] Packaging release zip...
set ZIP_NAME=app-v%APP_VER%.zip
if exist "release\%ZIP_NAME%" del /f "release\%ZIP_NAME%"

echo        Source: %CD%\%RELEASE_DIR%
echo        Target: %CD%\release\%ZIP_NAME%

REM --- Compress: prefer 7-Zip (fast, multi-threaded), fallback to Python zipfile (stored mode) ---
set ZIP_OK=0
where 7z >nul 2>&1
if %errorlevel% equ 0 (
    echo [INFO] Using 7-Zip for fast compression...
    7z a -tzip -mx=1 -mmt=on "release\%ZIP_NAME%" ".\%RELEASE_DIR%\*"
    if not errorlevel 1 set ZIP_OK=1
)

if %ZIP_OK% equ 0 (
    echo [INFO] Using Python zipfile...
    "%PYTHON_EXE%" "%~dp0scripts\zip_with_progress.py" "%CD%\%RELEASE_DIR%" "%CD%\release\%ZIP_NAME%"
)

if not exist "release\%ZIP_NAME%" (
    echo [INFO] Fallback to PowerShell Compress-Archive...
    powershell -Command "Compress-Archive -Path '%RELEASE_DIR%\*' -DestinationPath 'release\%ZIP_NAME%' -Force"
)

if not exist "release\%ZIP_NAME%" (
    echo [ERROR] Failed to create zip package.
    goto :end
)

:build_complete
set "BUILD_SUCCESS=0"
echo.
echo ============================================
echo   Build Complete!
echo   Output: %RELEASE_DIR%\
if "%SKIP_ZIP%"=="1" (
    echo   Zip:    skipped
) else (
    echo   Zip:    release\%ZIP_NAME%
)
echo   Run:    %RELEASE_DIR%\%APP_EXE_NAME%
echo ============================================
if "%RETAIN_USER_DATA%"=="0" (
    echo.
    echo   [分发安全] 本包为空库模板，不含用户数据，可安全发给他人。
) else (
    echo.
    echo   ^[数据保护^] 本包已写入你的本地数据（账号/Cookie/商品/卡券）！
    echo   ^[数据保护^] 此包仅供你自己换包使用，发给他人前必须重新打包：
    echo   ^[数据保护^]   set RETAIN_USER_DATA=0 ^&^& EXE打包构建.bat
)
echo.
echo Notes:
echo   1. Release dir contains Electron runtime, frontend obfuscated assets, and local Python runtime
echo   2. Electron main process starts the existing local launcher runtime
echo   3. Send %RELEASE_DIR% folder to users
if not "%SKIP_ZIP%"=="1" echo   4. release\%ZIP_NAME% can be uploaded to update server
echo.

:end
echo.
if "%NO_PAUSE%"=="1" exit /b %BUILD_SUCCESS%
echo Press any key to exit...
pause >nul
exit /b %BUILD_SUCCESS%
