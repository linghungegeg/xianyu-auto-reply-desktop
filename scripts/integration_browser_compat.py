"""browser_compat 端到端集成测试（headless Chrome + 调试端口模拟比特窗口）。

覆盖：dp_bridge 连接、goto/evaluate/query_selector/cookies/mouse/CDP/
response 事件/screenshot/关闭，以及 async 面（AsyncBridge + wrap_browser）。
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, r"E:\懒人铺货")

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9333
ADDR = f"127.0.0.1:{PORT}"
WS_FAKE = f"ws://{ADDR}/devtools/browser/test-integration-id"

chrome = None
profile = tempfile.mkdtemp(prefix="bc_compat_test_")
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

    print("[1] dp_bridge 连接...")
    from common.utils.browser_compat.dp_bridge import connect

    # 与生产一致：异步面（专用执行器线程）也会操作这些对象，禁用线程绑定检查
    browser = connect(WS_FAKE, retries=10, thread_bound=False)
    context = browser.contexts[0]
    pages = context.pages
    print(f"    contexts={len(browser.contexts)}, pages={len(pages)}")
    assert pages, "未获取到页面"
    page = pages[0]

    print("[2] 导航 + 属性...")
    page.goto("https://example.com", wait_until="domcontentloaded", timeout=30000)
    print(f"    title={page.title()!r}, url={page.url[:40]}")
    assert "Example Domain" in page.title()
    assert "example.com" in page.url

    print("[3] evaluate / query_selector / 文本...")
    h1 = page.query_selector("h1")
    assert h1 is not None and h1.is_visible()
    print(f"    h1.text={h1.text_content()!r}")
    assert "Example Domain" in (h1.text_content() or "")
    body_text = page.evaluate("() => document.body.innerText")
    assert isinstance(body_text, str) and "Example" in body_text
    value = page.evaluate("() => 6 * 7")
    assert value == 42, f"evaluate 返回值异常: {value!r}"
    el_eval = page.query_selector("a").evaluate("el => el.href")
    print(f"    a.href={el_eval}")
    assert "iana.org" in el_eval

    print("[4] wait_for_selector / wait_for_function / frames...")
    el = page.wait_for_selector("h1", timeout=5000)
    assert el is not None
    assert page.wait_for_function("() => document.querySelector('h1') !== null", timeout=5000)
    frames = page.frames
    assert frames and frames[0].is_main
    print(f"    frames={len(frames)}")

    print("[5] cookies 读写...")
    context.clear_cookies()
    context.add_cookies([{"name": "bc_test", "value": "1", "domain": ".example.com", "path": "/"}])
    cookies = context.cookies()
    names = {c.get("name") for c in cookies}
    assert "bc_test" in names, f"cookie 未写入: {names}"
    print(f"    cookies={len(cookies)} 个")

    print("[6] mouse / wheel（CDP Input）...")
    page.mouse.move(100, 100, steps=5)
    page.mouse.down()
    page.mouse.up()
    page.mouse.wheel(0, 300)

    print("[6b] mouse 坐标状态保持（move→down 落点校验）...")
    page.evaluate(
        "() => { window.__md = null; "
        "document.addEventListener('mousedown', e => { window.__md = [e.clientX, e.clientY]; }, {once: true}); }"
    )
    page.mouse.move(150, 120, steps=3)
    page.mouse.down()
    page.mouse.up()
    coords = page.evaluate("() => window.__md")
    assert coords and abs(coords[0] - 150) < 1 and abs(coords[1] - 120) < 1, (
        f"mousedown 落点异常（move 坐标未保持）: {coords}"
    )
    print(f"    mousedown at {coords}")

    print("[7] response 事件...")
    seen = []

    def on_resp(resp):
        seen.append(resp.url)

    page.on("response", on_resp)
    page.goto("https://example.com/", wait_until="domcontentloaded", timeout=30000)
    time.sleep(1.0)
    assert any("example.com" in u for u in seen), f"未捕获响应事件: {seen[:5]}"
    print(f"    捕获响应 {len(seen)} 个，示例: {seen[:2]}")

    print("[8] CDP 会话直通（Network.clearBrowserCache 等）...")
    session = page.new_cdp_session(page)
    result = session.send("Network.clearBrowserCache")
    assert isinstance(result, dict)
    session.detach()

    print("[9] 截图...")
    shot = page.screenshot(full_page=False)
    assert isinstance(shot, bytes) and len(shot) > 1000
    print(f"    screenshot={len(shot)} bytes")

    print("[10] init script + reload 生效...")
    page.add_init_script("window.__bc_test = 'injected';")
    page.reload(wait_until="domcontentloaded", timeout=30000)
    injected = page.evaluate("() => window.__bc_test || null")
    assert injected == "injected", f"init script 未生效: {injected!r}"

    print("[11] 异步面（AsyncBridge）...")

    async def async_flow():
        from common.utils.browser_compat.async_ import AsyncBridge, wrap_browser

        bridge = AsyncBridge()
        async_browser = wrap_browser(browser, bridge)
        async_context = async_browser.contexts[0]
        async_page = async_context.pages[0]
        await async_page.goto("https://example.com/", wait_until="domcontentloaded", timeout=30000)
        title = await async_page.title()
        assert "Example Domain" in title
        h1 = await async_page.query_selector("h1")
        assert h1 is not None and await h1.is_visible()
        text = await h1.text_content()
        assert "Example Domain" in (text or "")
        val = await async_page.evaluate("() => 40 + 2")
        assert val == 42
        await async_page.mouse.move(50, 50, steps=2)
        await async_page.mouse.down()
        await async_page.mouse.up()
        await async_page.keyboard.press("Tab")
        session2 = await async_context.new_cdp_session(async_page)
        r2 = await session2.send("Network.clearBrowserCache")
        assert isinstance(r2, dict)
        await session2.detach()
        print("    async 面 OK")

    asyncio.run(async_flow())

    print("[12] 关闭（断开连接，不杀浏览器进程）...")
    page.close()
    context.close()
    browser.close()
    print("    closed")

    print("\nRESULT: ALL PASSED")
finally:
    if chrome is not None:
        try:
            chrome.terminate()
            chrome.wait(timeout=10)
        except Exception:
            chrome.kill()
