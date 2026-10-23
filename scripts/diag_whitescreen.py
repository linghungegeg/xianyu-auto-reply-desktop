# -*- coding: utf-8 -*-
"""白屏诊断：无头访问本地客户端前端，抓 console/page 错误并截图。"""
import json
import sys

from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:9000/login?exe=1"


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        events: list[str] = []
        page.on("console", lambda m: events.append(f"[console.{m.type}] {m.text}") if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: events.append(f"[pageerror] {getattr(e, 'stack', None) or e}"))
        page.on("requestfailed", lambda r: events.append(f"[requestfailed] {r.url} -> {r.failure}"))
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(6000)
            title = page.title()
            body_len = len(page.content())
            root = page.evaluate("() => { const el = document.getElementById('root'); return el ? el.innerHTML.length : -1 }")
            screenshot = "scripts/diag_whitescreen.png"
            page.screenshot(path=screenshot)
            result = {
                "title": title,
                "body_len": body_len,
                "root_innerhtml_len": root,
                "screenshot": screenshot,
                "events": events[:60],
            }
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"fatal": str(exc), "events": events[:60]}, ensure_ascii=True, indent=2))
            return 1
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
