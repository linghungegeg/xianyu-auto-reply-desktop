#!/usr/bin/env python3
"""脱离客户端，直接验证某个闲鱼账号的 IM 是否可用。

流程与客户端无关：
    1. 用账号 cookie 调 mtop `mtop.taobao.idlemessage.pc.login.token` 拿 IM token
    2. 自己连 wss-goofish.dingtalk.com，发 `/reg` 注册
    3. 发一次 `/r/Conversation/listNewestPagination`，看有没有会话数据回来

用途：判定「IM 拉不到」到底是账号/闲鱼侧的问题，还是客户端代码路径的问题。

用法：
    .venv/bin/python scripts/im_probe_direct.py                 # 探测库里全部账号
    .venv/bin/python scripts/im_probe_direct.py 2650048193      # 只探测指定账号
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiohttp  # noqa: E402
import websockets  # noqa: E402

from common.utils.xianyu_utils import generate_device_id, generate_sign, trans_cookies  # noqa: E402

DB_PATH = Path.home() / "Library/Application Support/懒人铺货/data/app.sqlite"
APP_KEY = "34839810"
IM_APP_KEY = "444e9908a51d1cb236a27862abc769c9"
MTOP_BASE = "https://h5api.m.goofish.com/h5"
IM_URL = "wss://wss-goofish.dingtalk.com/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


def load_accounts(only: str | None) -> list[tuple[str, str, str]]:
    con = sqlite3.connect(DB_PATH)
    rows = con.execute("SELECT account_id, display_name, cookie FROM xy_accounts").fetchall()
    con.close()
    if only:
        rows = [r for r in rows if r[0] == only]
    return rows


async def fetch_im_token(session: aiohttp.ClientSession, cookie: str) -> tuple[str, dict]:
    """调 mtop 拿 IM token（与客户端同一套签名规则，但完全走 HTTP）。"""
    cookies = trans_cookies(cookie)
    h5_token = (cookies.get("_m_h5_tk") or "").split("_")[0]
    # 该接口必须带 deviceId，否则返回 FAIL_SYS_BIZPARAM_MISSED
    my_id = (trans_cookies(cookie).get("unb") or "0")
    payload = {"appKey": IM_APP_KEY, "deviceId": generate_device_id(my_id)}
    data_val = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    timestamp = str(int(time.time() * 1000))
    params = {
        "jsv": "2.7.2",
        "appKey": APP_KEY,
        "t": timestamp,
        "sign": generate_sign(timestamp, h5_token, data_val),
        "v": "1.0",
        "type": "json",
        "accountSite": "xianyu",
        "dataType": "json",
        "timeout": "20000",
        "api": "mtop.taobao.idlemessage.pc.login.token",
        "sessionOption": "AutoLoginOnly",
    }
    headers = {
        "accept": "application/json",
        "content-type": "application/x-www-form-urlencoded",
        "cookie": cookie,
        "user-agent": UA,
        "referer": "https://seller.goofish.com/",
        "origin": "https://seller.goofish.com",
    }
    url = f"{MTOP_BASE}/mtop.taobao.idlemessage.pc.login.token/1.0/"
    last_ret = ""
    for attempt in range(3):
        if attempt:
            # TOKEN_EXPIRED 时响应会带回新的 _m_h5_tk，用它重签后再试（真实客户端也是这么做的）
            fresh = (cookies.get("_m_h5_tk") or "").split("_")[0]
            if fresh == h5_token:
                break
            h5_token = fresh
            params["sign"] = generate_sign(timestamp, h5_token, data_val)
        async with session.post(url, params=params, data={"data": data_val}, headers=headers, timeout=25) as response:
            text = await response.text()
            set_cookies = response.headers.getall("Set-Cookie", []) or []
        for raw in set_cookies:
            first = raw.split(";", 1)[0]
            if "=" in first:
                k, v = first.split("=", 1)
                cookies[k.strip()] = v.strip()
                if k.strip() == "_m_h5_tk":
                    headers["cookie"] = "; ".join(f"{a}={b}" for a, b in cookies.items())
        try:
            body = json.loads(text)
        except json.JSONDecodeError:
            return "", {"error": text[:200]}
        last_ret = (body.get("ret") or [""])[0]
        token = ((body.get("data") or {}).get("token") or "")
        if token:
            return token, {"ret": last_ret, "token_len": len(token), "attempts": attempt + 1}
    return "", {"ret": last_ret, "token_len": 0}


async def probe_im(account_id: str, cookie: str, token: str) -> dict:
    """连 IM 并做一次会话列表请求。"""
    headers = {
        "User-Agent": UA,
        "Origin": "https://seller.goofish.com",
        "Cookie": cookie,
    }
    result: dict = {"reg": "", "frames": 0, "conversations": None, "error": ""}
    try:
        async with websockets.connect(IM_URL, additional_headers=headers,
                                      open_timeout=15, close_timeout=5, max_size=None) as ws:
            reg = {
                "lwp": "/reg",
                "headers": {
                    "cache-header": "app-key token ua wv",
                    "app-key": IM_APP_KEY,
                    "token": token,
                    "ua": UA,
                    "dt": "j",
                    "wv": "im:3,au:3,sy:6",
                    "sync": "0,0;0;0;",
                    "did": f"{uuid.uuid4().hex[:16]}",
                    "mid": f"{int(time.time() * 1000)} 0",
                },
            }
            await ws.send(json.dumps(reg))
            deadline = time.time() + 8
            while time.time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=6)
                except asyncio.TimeoutError:
                    break
                result["frames"] += 1
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if "reg" in str(msg.get("lwp", "")).lower() or msg.get("code"):
                    result["reg"] = json.dumps(msg, ensure_ascii=False)[:200]
                    break

            mid = f"{int(time.time() * 1000)} 1"
            await ws.send(json.dumps({
                "lwp": "/r/Conversation/listNewestPagination",
                "headers": {"mid": mid},
                "body": [9007199254740991, 5],
            }))
            deadline = time.time() + 12
            while time.time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=8)
                except asyncio.TimeoutError:
                    break
                result["frames"] += 1
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if mid in str(msg.get("headers", "")):
                    body = msg.get("body") or {}
                    convs = body.get("userConvs") or []
                    result["conversations"] = len(convs)
                    break
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {str(exc)[:140]}"
    return result


async def main() -> int:
    only = sys.argv[1] if len(sys.argv) > 1 else None
    accounts = load_accounts(only)
    if not accounts:
        print("数据库里没有账号，或指定的账号不存在")
        return 1

    async with aiohttp.ClientSession() as session:
        for account_id, name, cookie in accounts:
            print(f"\n=== {account_id} {name or ''} ===")
            token, info = await fetch_im_token(session, cookie or "")
            print("  token 接口:", json.dumps(info, ensure_ascii=False))
            if not token:
                print("  → 拿不到 IM token，无法继续（账号登录态不足）")
                continue
            outcome = await probe_im(account_id, cookie or "", token)
            print("  /reg:", outcome["reg"] or "(无响应)")
            print(f"  收到帧数: {outcome['frames']} | 会话数: {outcome['conversations']}")
            if outcome["error"]:
                print("  异常:", outcome["error"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
