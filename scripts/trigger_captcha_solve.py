"""端到端触发一次滑块求解（开发环境自测用）。

流程：读账号 Cookie → 内存剥离 x5sec 取新鲜 punish 链接 → POST 到 websocket
内部接口 /internal/captcha/solve 走生产滑块管线 → 打印结果。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

try:
    import requests
except ImportError:
    requests = None

ROOT = Path(__file__).resolve().parent.parent
for _path in (str(ROOT),):
    if _path not in sys.path:
        sys.path.insert(0, _path)

os.environ.setdefault("LOCAL_CLIENT_MODE", "true")
os.environ.setdefault("DATABASE_BACKEND", "sqlite")
os.environ.setdefault("LOCAL_CLIENT_DATA_DIR", "data")
os.environ.setdefault("LOCAL_SQLITE_PATH", "data/app.sqlite")

WEBSOCKET_INTERNAL = "http://127.0.0.1:8090/internal/captcha/solve"


def main() -> int:
    account_id = sys.argv[1].strip() if len(sys.argv) > 1 else "2650048193"
    db_path = ROOT / "data" / "app.sqlite"
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT cookie FROM xy_accounts WHERE account_id = ?", (account_id,)
        ).fetchone()
        if not row:
            print(f"[trigger] 账号 {account_id} 不存在")
            return 2
        cookie_str = str(row[0])
        dev = conn.execute(
            "SELECT device_id FROM xy_token_cache WHERE user_id IN (?, ?) ORDER BY expire_at DESC LIMIT 1",
            (account_id, f"chat_{account_id}"),
        ).fetchone()
        device_id = str(dev[0]) if dev else ""
    finally:
        conn.close()

    from common.utils.xianyu_utils import trans_cookies
    from common.services.captcha.token_refetch import request_fresh_captcha_url

    cookies = trans_cookies(cookie_str)
    # 内存剥离 x5sec 逼风控重发验证链接（不写库）
    stripped = {k: v for k, v in cookies.items() if not k.lower().startswith(("x5sec", "x5sectag"))}
    stripped_str = "; ".join(f"{k}={v}" for k, v in stripped.items())
    print(f"[trigger] 取新鲜 punish 链接（cookie {len(stripped)} 字段）...", flush=True)
    result = request_fresh_captcha_url(account_id, stripped, stripped_str, device_id)
    url = result.get("fresh_url")
    if not url:
        print(f"[trigger] 未拿到验证链接（风控可能已解除）: {json.dumps({k: v for k, v in result.items() if k != 'new_cookies'}, ensure_ascii=True)}")
        return 1

    print(f"[trigger] 提交滑块任务: {url[:110]}", flush=True)
    if requests is None:
        print("[trigger] requests 不可用", file=sys.stderr)
        return 3
    payload = {
        "account_id": account_id,
        "url": url,
        "browser_timeout": 120,
        "call_type": "local",
        "cookies": cookie_str,
        "device_id": device_id,
    }
    started = time.time()
    try:
        resp = requests.post(WEBSOCKET_INTERNAL, json=payload, timeout=180)
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text[:300]}
        print(f"[trigger] HTTP {resp.status_code}, 耗时 {time.time() - started:.1f}s", flush=True)
        print(json.dumps(body, ensure_ascii=True, indent=2)[:2000], flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[trigger] 请求失败: {type(exc).__name__}: {exc}", flush=True)
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
