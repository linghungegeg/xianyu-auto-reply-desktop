"""验证码页 DOM 结构诊断脚本（定位 x5step=2 验证页滑块真实结构）。

用法：
1) watch 模式（推荐）：python scripts/diag_captcha_page.py --watch
   持续盯 websocket.log，一出现新的 punish 链接立即打开并 dump 滑块相关 DOM。
2) 手动模式：python scripts/diag_captcha_page.py --url "https://h5api....punish?..."
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "websocket" / "logs" / "websocket.log"

PUNISH_RE = re.compile(r"导航到URL: (https://h5api\.m\.goofish\.com[^\s]+punish[^\s]*)")


DUMP_JS = r"""
() => {
  const kw = /slider|slide|nc_|n1z|btn_slide|scale|drag|verify|captcha|拖动|滑块|拼图/i;
  const out = [];
  const seen = new Set();
  const pick = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (seen.has(el) || out.length >= 50) continue;
      const cls = String(el.getAttribute('class') || '');
      const id = String(el.id || '');
      if (!kw.test(cls + ' ' + id)) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width < 8 || rect.height < 8) continue;
      seen.add(el);
      const html = el.outerHTML.replace(/\s+/g, ' ').slice(0, 500);
      out.push({
        tag: el.tagName, id, cls: cls.slice(0, 140),
        rect: [Math.round(rect.left), Math.round(rect.top), Math.round(rect.width), Math.round(rect.height)],
        html
      });
    }
  };
  pick(document);
  for (const fr of document.querySelectorAll('iframe')) {
    try { pick(fr.contentDocument); } catch (e) {}
  }
  return out;
}
"""


def dump_page(page) -> dict:
    out = {"url": page.url, "title": ""}
    try:
        out["title"] = page.title()
    except Exception:
        pass
    frames = []
    main_frame = page.main_frame
    for frame in page.frames:
        try:
            info = frame.evaluate(DUMP_JS)
            frames.append({
                "url": str(frame.url)[:160],
                "is_main": frame == main_frame,
                "hits": info,
            })
        except Exception as exc:  # noqa: BLE001
            frames.append({"url": str(frame.url)[:160], "error": str(exc)[:200]})
    out["frames"] = frames
    return out


def wait_for_fresh_url(timeout_seconds: int = 600) -> str:
    print("[diag] 等待 punish 链接出现（盯 websocket.log，只取新出现的）...", flush=True)
    # 先记住日志里已存在的旧链接，避免抓到过期链接
    try:
        pre_text = LOG_PATH.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pre_text = ""
    seen: set[str] = set(PUNISH_RE.findall(pre_text))
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            text = LOG_PATH.read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            text = ""
        for url in PUNISH_RE.findall(text):
            if url not in seen:
                seen.add(url)
                return url
        time.sleep(1)
    return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="", help="punish 链接；不传且 --watch 时盯日志自动抓")
    parser.add_argument("--watch", action="store_true", help="盯 websocket.log 抓最新 punish 链接")
    args = parser.parse_args()

    url = args.url.strip()
    if not url:
        if not args.watch:
            print("[diag] 需要 --url 或 --watch", file=sys.stderr)
            return 2
        url = wait_for_fresh_url()

    if not url:
        print("[diag] 超时未发现 punish 链接", flush=True)
        return 1

    print(f"[diag] 打开: {url[:140]}", flush=True)

    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception as exc:  # noqa: BLE001
            print(f"[diag] goto 异常（继续尝试 dump）: {exc}", flush=True)
        time.sleep(8)
        result = dump_page(page)
        hits = sum(len(f.get("hits") or []) for f in result.get("frames", []))
        if hits == 0:
            print("[diag] 首轮未抓到滑块元素，再等 6 秒重试...", flush=True)
            time.sleep(6)
            result = dump_page(page)
        print("[DIAG-BEGIN]", flush=True)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        print("[DIAG-END]", flush=True)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
