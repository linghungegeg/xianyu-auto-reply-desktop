"""一键滑块页结构诊断（开发环境专用）。

流程：
1. 清掉目标账号的聊天 Token 缓存（开发库，强制下次取 token 走验证链路）
2. 用账号 Cookie 直接调 token 接口拿一条【新鲜】punish 验证链接
3. 在指纹浏览器（BitBrowser）专用探针窗口里带 Cookie 打开链接
4. dump 验证页滑块相关 DOM 结构（含 iframe），供修复选择器

用法：
    python scripts/diag_captcha_live.py 2297263553
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parent.parent
for _path in (str(ROOT),):
    if _path not in sys.path:
        sys.path.insert(0, _path)

os.environ.setdefault("LOCAL_CLIENT_MODE", "true")
os.environ.setdefault("DATABASE_BACKEND", "sqlite")
os.environ.setdefault("LOCAL_CLIENT_DATA_DIR", "data")
os.environ.setdefault("LOCAL_SQLITE_PATH", "data/app.sqlite")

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


def load_account(account_id: str) -> dict:
    db_path = ROOT / "data" / "app.sqlite"
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT cookie FROM xy_accounts WHERE account_id = ?", (account_id,)
        ).fetchone()
        if not row or not row[0]:
            raise SystemExit(f"[diag] 账号 {account_id} 在开发库中不存在或无 Cookie")
        cookie_str = str(row[0])
        device_row = conn.execute(
            "SELECT device_id FROM xy_token_cache WHERE user_id IN (?, ?) ORDER BY expire_at DESC LIMIT 1",
            (account_id, f"chat_{account_id}"),
        ).fetchone()
        device_id = str(device_row[0]) if device_row and device_row[0] else ""
    finally:
        conn.close()
    from common.utils.xianyu_utils import trans_cookies

    cookies_dict = trans_cookies(cookie_str)
    print(
        f"[diag] 账号 {account_id}: cookie 字段 {len(cookies_dict)} 个, "
        f"device_id={'有' if device_id else '空'}",
        flush=True,
    )
    return {"cookie_str": cookie_str, "cookies": cookies_dict, "device_id": device_id}


def clear_chat_token_cache(account_id: str) -> None:
    db_path = ROOT / "data" / "app.sqlite"
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            "DELETE FROM xy_token_cache WHERE user_id = ?", (f"chat_{account_id}",)
        )
        conn.commit()
        print(f"[diag] 已清掉聊天 Token 缓存 {cur.rowcount} 行", flush=True)
    finally:
        conn.close()


def fetch_fresh_url(account: dict, account_id: str, strip_x5sec: bool = False) -> str | None:
    from common.services.captcha.token_refetch import request_fresh_captcha_url

    cookies = account["cookies"]
    cookie_str = account["cookie_str"]
    if strip_x5sec:
        # 仅在内存中剥掉 x5sec，逼风控重新发验证链接；不写回数据库、不影响账号状态
        cookies = {k: v for k, v in cookies.items() if not k.lower().startswith("x5sec")}
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        print(f"[diag] 已剥离 x5sec（内存副本），cookie 字段 {len(cookies)} 个", flush=True)

    result = request_fresh_captcha_url(
        account_id,
        cookies,
        cookie_str,
        account["device_id"],
    )
    if result.get("token_ok"):
        print("[diag] 风控已解除：token 直接可用，无需滑块（打印结果后退出）", flush=True)
        print(json.dumps({k: v for k, v in result.items() if k != "new_cookies"}, ensure_ascii=False), flush=True)
        return None
    return result.get("fresh_url")


def dump_in_bitbrowser(url: str) -> None:
    from common.utils.browser_client import connect_sync
    from common.utils.cookie_refresh import cookie_dict_to_playwright_payloads

    from playwright.sync_api import sync_playwright

    probe_key = "account:__diag_captcha__"
    pw = sync_playwright().start()
    session = connect_sync(pw, probe_key)
    if not session:
        print("[diag] 未连上 BitBrowser（检查比特是否在运行）", flush=True)
        pw.stop()
        return
    context = session.context
    account = load_account_state()
    payloads = cookie_dict_to_playwright_payloads(
        account["cookies"],
        [".goofish.com", ".taobao.com", ".alipay.com"],
    )
    try:
        if payloads:
            context.clear_cookies()
            context.add_cookies(payloads)
            print(f"[diag] 已注入 {len(payloads)} 个 Cookie 到探针窗口", flush=True)
        page = context.pages[0] if context.pages else context.new_page()
        print(f"[diag] 打开验证链接: {url[:130]}", flush=True)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception as exc:  # noqa: BLE001
            print(f"[diag] goto 异常（继续 dump）: {exc}", flush=True)
        time.sleep(8)
        result = dump_page(page)
        hits = sum(len(f.get("hits") or []) for f in result.get("frames", []))
        if hits == 0:
            print("[diag] 首轮未抓到滑块元素，再等 6 秒重试...", flush=True)
            time.sleep(6)
            result = dump_page(page)
        print("[DIAG-BEGIN]", flush=True)
        print(json.dumps(result, ensure_ascii=True, indent=2), flush=True)
        print("[DIAG-END]", flush=True)
    finally:
        try:
            session.disconnect_sync()
        except Exception:  # noqa: BLE001
            pass
        pw.stop()


def dump_page(page) -> dict:
    out = {"url": page.url, "title": ""}
    try:
        out["title"] = page.title()
    except Exception:  # noqa: BLE001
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


_ACCOUNT_STATE: dict = {}


def load_account_state() -> dict:
    return _ACCOUNT_STATE


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("account_id", help="闲鱼账号ID（开发库 xy_accounts.account_id）")
    parser.add_argument("--strip-x5sec", action="store_true", help="内存中剥离 x5sec 逼风控重发验证链接（不写库）")
    args = parser.parse_args()

    account_id = args.account_id.strip()
    global _ACCOUNT_STATE
    _ACCOUNT_STATE = load_account(account_id)

    clear_chat_token_cache(account_id)

    url = fetch_fresh_url(_ACCOUNT_STATE, account_id, strip_x5sec=args.strip_x5sec)
    if not url:
        return 0

    dump_in_bitbrowser(url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
