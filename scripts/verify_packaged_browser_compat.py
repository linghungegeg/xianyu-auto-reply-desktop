"""纯包内隔离验证：只从封包的 resources\\app 导入 common（不碰源码树）。

验证瘦身封包自带的 browser_compat 能以 DrissionPage 直连 Chromium CDP，
并包含鼠标坐标状态保持修复（move→down 落点校验）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

APP_DIR = os.environ["BC_APP_DIR"]
assert APP_DIR.endswith("resources\\app") or APP_DIR.endswith("resources/app"), APP_DIR
sys.path.insert(0, APP_DIR)

# 封包不应存在 playwright（瘦身前提）
import importlib.util

assert importlib.util.find_spec("playwright") is None, "playwright must NOT exist in slim package"
assert importlib.util.find_spec("patchright") is None, "patchright must NOT exist in slim package"

from common.utils.browser_compat import dp_available
from common.utils.browser_compat.sync import SyncPage

# 鼠标修复已进包（字节码级检查）
assert "_mouse_obj" in SyncPage.__init__.__code__.co_names, "mouse-cache fix missing in packaged pyc"
print(f"[package] dp_available={dp_available()}, mouse-fix present")

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9334
ADDR = f"127.0.0.1:{PORT}"

chrome = None
profile = tempfile.mkdtemp(prefix="bc_pkg_test_")
try:
    chrome = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            f"--remote-debugging-port={PORT}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 30
    while True:
        try:
            with urllib.request.urlopen(f"http://{ADDR}/json/version", timeout=2) as resp:
                json.loads(resp.read())
            break
        except Exception:
            if time.monotonic() > deadline:
                raise RuntimeError("Chrome debug port did not come up")
            time.sleep(0.3)

    from common.utils.browser_compat.dp_bridge import connect

    browser = connect(f"ws://{ADDR}/devtools/browser/pkg-isolation-test", retries=10, thread_bound=True)
    context = browser.contexts[0]
    page = context.pages[0]

    page.goto("https://example.com", wait_until="domcontentloaded", timeout=30000)
    assert "Example Domain" in page.title()
    assert page.evaluate("() => 6 * 7") == 42
    h1 = page.query_selector("h1")
    assert h1 is not None and "Example" in (h1.text_content() or "")

    # 鼠标坐标保持（mousedown 必须落在最后一次 move 的位置）
    page.evaluate(
        "() => { window.__md = null; "
        "document.addEventListener('mousedown', e => { window.__md = [e.clientX, e.clientY]; }, {once: true}); }"
    )
    page.mouse.move(180, 140, steps=3)
    page.mouse.down()
    page.mouse.up()
    coords = page.evaluate("() => window.__md")
    assert coords and abs(coords[0] - 180) < 1 and abs(coords[1] - 140) < 1, f"落点异常: {coords}"
    print(f"[package] mousedown at {coords}")

    seen = []

    def on_resp(resp):
        seen.append(resp.url)

    page.on("response", on_resp)
    page.goto("https://example.com/", wait_until="domcontentloaded", timeout=30000)
    time.sleep(0.8)
    assert any("example.com" in u for u in seen), "response 事件未捕获"

    session = page.new_cdp_session(page)
    session.send("Network.clearBrowserCache")
    session.detach()

    page.close()
    context.close()
    browser.close()
    print("\nRESULT: PACKAGED ISOLATION PASSED")
finally:
    if chrome is not None:
        try:
            chrome.terminate()
            chrome.wait(timeout=10)
        except Exception:
            chrome.kill()
