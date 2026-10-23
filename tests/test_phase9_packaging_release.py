from __future__ import annotations

import ast
import json
import py_compile
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class Phase9PackagingReleaseTests(unittest.TestCase):
    def test_backend_web_loader_accepts_compiled_module_when_source_is_protected(self) -> None:
        from common.services import backend_web_loader

        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            source_path = repo_root / "backend-web" / "app" / "services" / "runtime_only.py"
            source_path.parent.mkdir(parents=True)
            source_path.write_text("class RuntimeOnly:\n    pass\n", encoding="utf-8")
            py_compile.compile(str(source_path), cfile=str(source_path.with_suffix(".pyc")), doraise=True)
            source_path.unlink()

            module_name = "tests.runtime_only_protected_module"
            backend_web_loader._load_backend_web_module.cache_clear()
            backend_web_loader.load_backend_web_class.cache_clear()
            try:
                with patch.object(backend_web_loader, "_get_repo_root", return_value=repo_root):
                    loaded = backend_web_loader.load_backend_web_class(
                        module_name=module_name,
                        relative_path="backend-web/app/services/runtime_only.py",
                        class_name="RuntimeOnly",
                    )
                self.assertEqual(loaded.__name__, "RuntimeOnly")
            finally:
                sys.modules.pop(module_name, None)
                backend_web_loader._load_backend_web_module.cache_clear()
                backend_web_loader.load_backend_web_class.cache_clear()

    def test_electron_main_prefers_packaged_runtime_and_logs_crashes(self) -> None:
        source = read_source("electron/main.cjs")

        self.assertIn("function resolveProjectRoot()", source)
        self.assertIn("app.isPackaged", source)
        self.assertIn("process.resourcesPath", source)
        self.assertIn("frontend', 'dist', 'index.html'", source)
        self.assertIn("function resolvePythonExecutable()", source)
        self.assertIn("'pythonw.exe', 'python.exe'", source)
        self.assertIn("'py', 'python.exe'", source)
        self.assertIn("path.join(projectRoot, name)", source)
        self.assertIn("electron-main.log", source)
        self.assertIn("[runtime:stderr]", source)
        self.assertIn("[main:error]", source)
        self.assertIn("requestSingleInstanceLock", source)
        self.assertIn("second-instance", source)
        self.assertIn("taskkill", source)
        self.assertIn("/T", source)
        self.assertIn("function resolvePythonScript", source)
        self.assertIn("pyPath.endsWith('.py')", source)
        self.assertIn("`${pyPath.slice(0, -3)}.pyc`", source)
        self.assertNotIn("app.exit(0)", source)

    def test_existing_release_script_bundles_runtime_without_user_data(self) -> None:
        source = read_source("EXE打包构建.bat")

        self.assertIn("node_modules\\electron\\dist\\electron.exe", source)
        self.assertIn('set "APP_DISPLAY_NAME=懒人铺货"', source)
        self.assertIn('set "APP_EXE_NAME=%APP_DISPLAY_NAME%.exe"', source)
        self.assertIn('set "RELEASE_DIR=release\\%APP_DISPLAY_NAME%"', source)
        self.assertIn('set "BUILD_SUCCESS=1"', source)
        self.assertIn(':build_complete\nset "BUILD_SUCCESS=0"', source)
        self.assertIn('exit /b %BUILD_SUCCESS%', source)
        self.assertIn("resources\\app", source)
        self.assertIn('ren "%DIST_DIR%\\electron.exe" "%APP_EXE_NAME%"', source)
        self.assertIn('--set-icon "launcher\\assets\\app-icon.ico"', source)
        self.assertIn('--set-version-string "ProductName" "%APP_DISPLAY_NAME%"', source)
        self.assertIn("javascript-obfuscator", source)
        self.assertIn("ENABLE_JS_OBFUSCATION", source)
        self.assertNotIn("npm ci", source)
        self.assertIn("Missing local frontend dependency", source)
        self.assertIn("Missing local Electron runtime", source)
        self.assertIn("Restore root node_modules from local/offline dependencies", source)
        self.assertIn('xcopy /E /I /Y "electron" "%APP_DIR%\\electron"', source)
        self.assertIn('copy /Y "package.json" "%APP_DIR%\\package.json"', source)
        self.assertIn('findstr /b "CURRENT_VERSION" launcher\\version.py', source)
        self.assertIn('if not defined APP_VER', source)
        self.assertIn('xcopy /E /I /Y "%FRONTEND_DIST%"', source)
        self.assertIn("VITE_APP_RUNTIME_MODE=local", source)
        self.assertIn("dist-local", source)
        self.assertIn('xcopy /E /I /Y "backend-web"', source)
        self.assertIn('xcopy /E /I /Y "websocket"', source)
        self.assertIn('xcopy /E /I /Y "scheduler"', source)
        self.assertIn('xcopy /E /I /Y "common"', source)
        self.assertIn("pythonw.exe", source)
        self.assertIn("Python standard library", source)
        self.assertIn("Python DLL extensions", source)
        self.assertIn('"%PYTHON_DIR%DLLs"', source)
        self.assertIn('copy /Y "%PYTHON_DIR%*.dll" "%APP_DIR%"', source)
        self.assertIn("built-in Electron browser", source)
        self.assertIn("skipped bundled Chromium", source)
        self.assertIn("copy_python_runtime_deps.py", source)
        self.assertIn("Copying packaged backend/runtime dependencies from local Python", source)
        self.assertIn("import pyautogui", source)
        # 瘦身：本地客户端浏览器自动化走 DrissionPage 直连 BitBrowser，
        # playwright/patchright 的 node 驱动不再进包（构建脚本需明确移除并校验缺席）。
        self.assertIn("%APP_DIR%\\Lib\\site-packages\\playwright*", source)
        self.assertIn("%APP_DIR%\\Lib\\site-packages\\patchright*", source)
        self.assertIn("DrissionPage packaged import validation failed", source)
        self.assertIn("playwright must NOT be bundled", source)
        self.assertIn("patchright must NOT be bundled", source)
        self.assertIn("playwright/patchright correctly absent", source)
        self.assertIn("artifact_tool_v2*", source)
        self.assertIn("pdfminer*", source)
        self.assertIn("python_docx*", source)
        self.assertIn("python_pptx*", source)
        self.assertIn("paramiko*", source)
        self.assertIn("pandas*", source)
        self.assertIn("numpy*", source)
        self.assertIn("redis*", source)
        self.assertIn("asyncmy*", source)
        self.assertIn("pymysql*", source)
        # 瘦身：无 import openai 的遗留包、构建工具、Python 测试套件垃圾均不进包
        self.assertIn("openai*", source)
        self.assertIn("PyInstaller*", source)
        self.assertIn("_pyinstaller_hooks_contrib*", source)
        self.assertIn("for %%D in (test idlelib ensurepip pydoc_data)", source)
        # 瘦身：Electron locales 只保留 zh-CN/en-US
        self.assertIn("zh-CN", source)
        self.assertIn("en-US", source)
        self.assertNotIn("playwright install chromium", source)
        self.assertNotIn("patchright install chromium", source)
        self.assertIn('if exist "%RELEASE_DIR%\\data" rmdir /s /q', source)
        self.assertIn("Create a clean local SQLite database for the release", source)
        self.assertIn('if exist "%APP_DIR%\\data\\app.sqlite" del /f "%APP_DIR%\\data\\app.sqlite"', source)
        self.assertIn("Updating bundled local SQLite schema", source)
        self.assertIn("assert_local_sqlite_schema_complete", source)
        self.assertIn('set "LOCAL_CLIENT_DATA_DIR=data"', source)
        self.assertIn('set "LOCAL_SQLITE_PATH=data\\app.sqlite"', source)
        self.assertNotIn('set "LOCAL_SQLITE_PATH=..\\data\\app.sqlite"', source)
        self.assertIn("bundled local SQLite has no account/runtime data", source)
        self.assertIn("get_settings().local_sqlite_file", source)
        self.assertIn("xy_accounts", source)
        self.assertIn("xy_account_login_logs", source)
        self.assertIn("resources\\app\\data\\app.sqlite", source)
        self.assertNotIn('copy /Y "%~dp0data\\app.sqlite"', source)
        self.assertNotIn('if exist "%RELEASE_DIR%\\resources\\app\\data" rmdir /s /q', source)
        self.assertIn('if exist "%RELEASE_DIR%\\resources\\app\\websocket\\logs" rmdir /s /q', source)
        self.assertIn("PROTECT_PYTHON_SOURCE", source)
        self.assertIn("Compiling Python business source to bytecode", source)
        self.assertIn("backend-web dynamic bytecode load ok", source)
        self.assertIn('"%APP_DIR%\\launcher"', source)
        self.assertIn("release\\%ZIP_NAME%", source)
        self.assertIn('if "%SKIP_ZIP%"=="1"', source)
        self.assertIn("Zip:    skipped", source)
        self.assertIn("PYTHON_EXE", source)
        self.assertIn("NO_PAUSE", source)
        self.assertNotIn("参考源", source)
        self.assertNotIn("Nuitka compiling", source)

    def test_packaging_strips_captcha_session_metadata_but_keeps_drag_samples(self) -> None:
        import subprocess
        import re

        build_source = read_source("EXE打包构建.bat")
        line = next(line for line in build_source.splitlines() if "packaged captcha samples sanitized:" in line)
        command = re.search(r'-c "(.*)"$', line).group(1)
        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary)
            sample = app / "common/services/captcha/human_trails/login.json"
            sample.parent.mkdir(parents=True)
            original = {"passed": True, "slide_code": 200, "trail": [{"x": 1, "y": 2}],
                        "cookies": [{"name": "session", "value": "private-value"}],
                        "login_url": "https://example.invalid/?token=private", "login_response": {"token": "private"}}
            sample.write_text(json.dumps(original), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-c", command.replace("%APP_DIR%", str(app))],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stderr)
            sanitized = json.loads(sample.read_text(encoding="utf-8"))
            self.assertEqual(sanitized, {key: original[key] for key in ("passed", "slide_code", "trail")})
            self.assertNotIn("private", sample.read_text(encoding="utf-8"))
        self.assertIn("Failed to sanitize packaged captcha samples", build_source)

    def test_electron_cold_start_wait_budget_covers_serial_service_startup(self) -> None:
        import subprocess
        script = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const source = fs.readFileSync('electron/main.cjs', 'utf8');
const budget = source.match(/const LOCAL_CLIENT_STARTUP_TIMEOUT_MS = ([0-9_]+)/)[1];
assert(Number(budget.replaceAll('_', '')) >= 3 * 30000);
const block = source.slice(source.indexOf('function waitForFrontend('), source.indexOf('function isAllowedLocalUrl'));
let now = 0; const queue = []; let accepted = false;
const context = { frontendPort: 9000, LOCAL_CLIENT_STARTUP_TIMEOUT_MS: Number(budget.replaceAll('_', '')),
  Date: { now: () => now }, setTimeout: callback => queue.push(callback),
  http: { get: (_url, callback) => {
    const ready = now >= 60000;
    if (ready) callback({ statusCode: 200, resume: () => {} });
    return { on: (_event, handler) => { if (!ready) queue.push(handler); }, setTimeout: () => {} };
  } } };
vm.runInNewContext(block + '; globalThis.wait = waitForFrontend;', context);
context.wait().then(() => accepted = true).catch(error => { console.error(error); process.exitCode = 1; });
while (queue.length && now < 125000) { now += 500; queue.shift()(); }
setImmediate(() => assert(accepted, 'healthy cold startup was rejected before services became ready'));
"""
        result = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_local_runtime_initializes_sqlite_and_not_mysql_or_redis(self) -> None:
        manager_source = read_source("launcher/service_manager.py")
        deps_source = read_source("backend-web/app/api/deps.py")
        sqlite_source = read_source("common/db/local_sqlite.py")
        session_source = read_source("common/db/session.py")

        self.assertIn('"DATABASE_BACKEND": "sqlite"', manager_source)
        self.assertNotIn('"pandas>=', read_source("backend-web/pyproject.toml"))
        self.assertIn('"LOCAL_CLIENT_MODE": "true"', manager_source)
        self.assertIn('"LOCAL_SQLITE_PATH"', manager_source)
        self.assertIn('"LOCAL_BROWSER_PROFILE_DIR"', manager_source)
        redis_source = read_source("common/db/redis_client.py")
        dashboard_source = read_source("backend-web/app/services/dashboard_stats_service.py")
        self.assertIn("def _load_redis_module()", redis_source)
        self.assertIn("import redis.asyncio as redis_module", redis_source)
        self.assertIn("cmd = [python_exe, str(entry_file)]", manager_source)
        self.assertIn("健康检查超时", manager_source)
        self.assertIn("前端服务启动超时", manager_source)
        self.assertIn("_cleanup_stale_local_runtime", manager_source)
        self.assertIn("_wait_for_http_ok", manager_source)
        self.assertIn("_cloud_token_inflight", deps_source)
        self.assertIn("asyncio.create_task(_fetch_cloud_token(token))", deps_source)
        self.assertIn('select(User).where(User.external_id == f"cloud:{local_user_id}")', deps_source)
        self.assertIn("if not user and _is_local_client_runtime():", deps_source)
        self.assertIn("user = await _get_or_sync_local_cloud_user(session, cloud_user)", deps_source)
        self.assertIn('"/local-session"', read_source("backend-web/app/api/routes/auth.py"))
        bootstrap_source = read_source("backend-web/_bootstrap.py")
        self.assertIn("LOCAL_CLIENT_ALLOWED_AUTH_PATHS", bootstrap_source)
        self.assertIn('"/api/v1/auth/local-session"', bootstrap_source)
        self.assertIn('"/api/v1/auth/verify"', bootstrap_source)
        self.assertIn('"/api/v1/auth/refresh"', bootstrap_source)
        self.assertIn('path in LOCAL_CLIENT_ALLOWED_AUTH_PATHS', bootstrap_source)
        self.assertNotIn("超时但进程还在运行，记录警告但继续", manager_source)
        self.assertNotIn('cmd = [sys.executable, "--run-service"', manager_source)
        self.assertIn("data_dir / \"browser_profile\"", sqlite_source)
        self.assertIn("Base.metadata.create_all", sqlite_source)
        self.assertIn("settings.is_sqlite_database", session_source)
        self.assertIn("本地客户端使用随包 SQLite 数据库，跳过启动时 schema 初始化", bootstrap_source)
        self.assertIn("local_client_runtime = _is_local_client_runtime()", bootstrap_source)
        self.assertIn("local_client_runtime and not sqlite_path.is_file()", bootstrap_source)
        self.assertIn("await init_database()", bootstrap_source)
        self.assertIn("asyncio.wait_for(get_http_client().get(url), timeout=3.0)", dashboard_source)
        self.assertIn("self.__class__._online_cookies_cache = (now, 0)", dashboard_source)
        self.assertNotIn("MYSQL_PASSWORD", manager_source)
        self.assertNotIn("REDIS_PASSWORD", manager_source)

    def test_local_backend_startup_skips_schema_initialization(self) -> None:
        source = read_source("backend-web/_bootstrap.py")
        tree = ast.parse(source)
        lifespan = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan"
        )
        local_runtime_assignment = next(
            node
            for node in lifespan.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "local_client_runtime"
        )
        self.assertIsInstance(local_runtime_assignment.value, ast.Call)
        self.assertIsInstance(local_runtime_assignment.value.func, ast.Name)
        self.assertEqual(local_runtime_assignment.value.func.id, "_is_local_client_runtime")
        local_branch = next(
            node
            for node in lifespan.body
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "local_client_runtime"
            and any(
                isinstance(child, ast.Expr)
                and isinstance(child.value, ast.Call)
                and isinstance(child.value.func, ast.Attribute)
                and child.value.func.attr == "info"
                for child in node.body
            )
        )
        local_calls = [
            node
            for child in local_branch.body
            for node in ast.walk(child)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "init_database"
        ]
        cloud_calls = [
            node
            for child in local_branch.orelse
            for node in ast.walk(child)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "init_database"
        ]
        self.assertFalse(local_calls)
        self.assertTrue(cloud_calls)

    def test_local_client_forces_local_login_paths(self) -> None:
        manager_source = read_source("launcher/service_manager.py")
        sqlite_source = read_source("common/db/local_sqlite.py")
        bootstrap_source = read_source("backend-web/_bootstrap.py")
        accounts_source = read_source("frontend/src/pages/accounts/Accounts.tsx")
        cookies_source = read_source("backend-web/app/api/routes/cookies.py")
        xianyu_slider_source = read_source("common/services/captcha/xianyu_slider_stealth.py")
        password_login_source = read_source("backend-web/app/api/routes/password_login.py")
        settings_route_source = read_source("backend-web/app/api/routes/system_settings.py")
        settings_service_source = read_source("backend-web/app/services/system_setting_service.py")

        # 浏览器自动化统一走内置 Electron 浏览器，BitBrowser 已删除，
        # 不再注入 BITBROWSER_ENABLED/REQUIRED（见 client-cleanup-20260929）。
        self.assertNotIn('"BITBROWSER_ENABLED"', manager_source)
        self.assertNotIn('"BITBROWSER_REQUIRED"', manager_source)
        self.assertIn('"CAPTCHA_DRISSIONPAGE_FALLBACK_ENABLED": "false"', manager_source)
        self.assertIn("ensure_local_client_browser_settings", bootstrap_source)
        self.assertIn('"captcha.slider_mode": ("browser"', sqlite_source)
        self.assertIn('"password_login.mode": ("protocol"', sqlite_source)
        self.assertIn("{isExeMode &&", accounts_source)
        self.assertIn("onClick={startBitBrowserAutoCookie}", accounts_source)
        self.assertNotIn("await startBitBrowserAutoCookie()", accounts_source)
        self.assertIn("使用二维码登录", accounts_source)
        self.assertIn("_reset_login_context", cookies_source)
        self.assertIn("请在打开的登录窗口完成闲鱼登录", cookies_source)
        self.assertIn("await websocket_client.start_account(", cookies_source)
        self.assertIn("await websocket_client.restart_account(", cookies_source)
        self.assertNotIn("_start_account_task", cookies_source)
        self.assertIn("def _solve_login_slider_with_limao", xianyu_slider_source)
        self.assertIn("def _drag_limao_full_slider", xianyu_slider_source)
        self.assertIn("self._solve_login_slider(max_retries=3)", xianyu_slider_source)
        self.assertIn("return True", password_login_source)
        self.assertIn('setting_value = "protocol"', settings_route_source)
        self.assertIn('setting_value = "browser"', settings_route_source)
        self.assertIn("CAPTCHA_SLIDER_MODE_KEY", settings_route_source)
        self.assertIn("LOCAL_CLIENT_BROWSER_SETTING_OVERRIDES", settings_service_source)

    def test_version_update_reuses_existing_frontend_and_service(self) -> None:
        api_source = read_source("frontend/src/api/version.ts")
        about_source = read_source("frontend/src/pages/about/About.tsx")
        service_source = read_source("backend-web/app/services/version_service.py")

        self.assertIn("/api/v1/version", api_source)
        self.assertIn("force_update", api_source)
        self.assertIn("checkUpdate", about_source)
        self.assertIn("check_update_from_managed_settings", service_source)
        self.assertIn("更新下载地址必须使用 HTTPS", service_source)

    def test_local_electron_refreshes_cloud_token_from_cloud_api(self) -> None:
        request_source = read_source("frontend/src/utils/request.ts")
        auth_source = read_source("frontend/src/api/auth.ts")
        app_source = read_source("frontend/src/App.tsx")
        login_source = read_source("frontend/src/pages/auth/Login.tsx")

        self.assertIn("get<VerifyTokenResult>(`${AUTH_PREFIX}/verify`, cloudApiConfig())", auth_source)
        self.assertIn("const refreshBaseURL = originalRequest.baseURL || undefined", request_source)
        self.assertIn("type RefreshSubscriber", request_source)
        self.assertIn("onRefreshFailed(refreshChannel, refreshError)", request_source)
        self.assertIn("onRefreshFailed(refreshChannel, error)", request_source)
        self.assertNotIn(
            "isAuthLikeApiPath(originalRequest.url)",
            request_source,
        )
        self.assertIn("createLocalSession", auth_source)
        self.assertIn("token_source: 'local'", auth_source)
        self.assertIn("token_source: cloudResult.authenticated ? 'cloud' : undefined", auth_source)
        self.assertIn("result.token_source !== 'cloud'", app_source)
        self.assertIn("createLocalSession(result.token)", login_source)
        self.assertNotIn("LOCAL_CLIENT_BOOTSTRAP_TIMEOUT_MS", app_source)

    def test_no_second_packaging_or_launcher_declared(self) -> None:
        package_data = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        scripts = package_data.get("scripts", {})

        self.assertEqual(package_data["main"], "electron/main.cjs")
        self.assertEqual(scripts["electron"], "electron .")
        self.assertNotIn("electron-builder", json.dumps(package_data))
        self.assertNotIn("electron-packager", json.dumps(package_data))


if __name__ == "__main__":
    unittest.main()
