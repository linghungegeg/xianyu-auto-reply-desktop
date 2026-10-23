"""模拟 EXE 环境（无 playwright/patchright）验证所有改造模块可正常导入。"""
import os
import subprocess
import sys

REPO = r"E:\懒人铺货"
PY = os.environ.get(
    "BC_TEST_PYTHON",
    r"E:\懒人铺货\build_output\electron.dist\resources\app\python.exe",
)

BLOCKER = r"""
import sys
sys.path.insert(0, REPO)
class BlockPlaywright:
    def find_spec(self, name, path=None, target=None):
        if name == "playwright" or name.startswith("playwright.") or \
           name == "patchright" or name.startswith("patchright."):
            raise ImportError(f"blocked for slim-client test: {name}")
        return None
sys.meta_path.insert(0, BlockPlaywright())
""".replace("REPO", repr(REPO))

# 每个服务在独立子进程里验证（避免 backend-web/websocket 同名 app 包冲突）
common_checks = (
    "import common.utils.browser_compat as bc; "
    "assert bc.dp_available(), 'DrissionPage missing'; print('browser_compat OK')"
)
imports = {
    "common(captcha 全套)": (
        "import common.services.captcha.slider_stealth as ss; "
        "import common.services.captcha.xianyu_slider_stealth as xs; "
        "import common.services.captcha.real_mouse_slider as rm; "
        "import common.services.captcha.slider_elements as se; "
        "import common.services.captcha.verification_checker as vc; "
        "import common.services.captcha.orchestrator as oc; "
        "assert ss.PLAYWRIGHT_AVAILABLE is False and ss.PATCHRIGHT_AVAILABLE is False, 'slider_stealth flags'; "
        "assert rm.PLAYWRIGHT_AVAILABLE is False, 'real_mouse flag'; "
        "print('captcha OK')"
    ),
    "cookie_renew_browser_service": (
        "import common.services.cookie_renew_browser_service as cr; "
        "assert cr.PLAYWRIGHT_AVAILABLE is False, 'cookie_renew flag'; print('cookie_renew OK')"
    ),
    "browser_client": "import common.utils.browser_client; print('browser_client OK')",
}
service_imports = {
    "websocket/cookies_refresh": (
        "app.services.xianyu.cookies_refresh_service",
        "import app.services.xianyu.cookies_refresh_service as m; "
        "assert m.PLAYWRIGHT_AVAILABLE is False; print('cookies_refresh OK')",
        "websocket",
    ),
    "backend-web/search.browser": (
        "app.services.search.browser",
        "import app.services.search.browser as m; "
        "assert m.PLAYWRIGHT_AVAILABLE is False; print('search.browser OK')",
        "backend-web",
    ),
    "backend-web/xianyu_publisher": (
        "app.services.xianyu_publisher",
        "import app.services.xianyu_publisher as m; "
        "assert m.PLAYWRIGHT_AVAILABLE is False; print('xianyu_publisher OK')",
        "backend-web",
    ),
}

failed = []
for label, code in imports.items():
    full = BLOCKER + code
    proc = subprocess.run(
        [PY, "-c", full],
        capture_output=True, text=True, timeout=120,
    )
    status = "OK" if proc.returncode == 0 else f"FAIL\n{proc.stderr[-800:]}"
    print(f"[{label}] {status.splitlines()[0] if status.startswith('FAIL') else 'OK'}")
    if proc.returncode != 0:
        failed.append((label, proc.stderr[-1500:]))

for label, (mod, code, path) in service_imports.items():
    full = BLOCKER + code
    proc = subprocess.run(
        [PY, "-c", full],
        capture_output=True, text=True, timeout=120,
        cwd=REPO,
        env={**__import__("os").environ, "PYTHONPATH": f"{REPO}\\{path}"},
    )
    if proc.returncode == 0:
        print(f"[{label}] OK")
    else:
        print(f"[{label}] FAIL")
        failed.append((label, proc.stderr[-1500:]))

if failed:
    print("\nRESULT: FAILED")
    for label, err in failed:
        print(f"--- {label} ---\n{err}")
    sys.exit(1)
print("\nRESULT: ALL PASSED")
