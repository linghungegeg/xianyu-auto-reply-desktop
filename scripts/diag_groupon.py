# -*- coding: utf-8 -*-
"""2人小刀接口真机诊断：用账号 Cookie 直调 mtop 验证签名/路径/解析。

只调用 search（只读查询，不开启/关闭任何商品）。
用法: python scripts/diag_groupon.py [account_id]
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "websocket"))

from app.services.xianyu.groupon_service import (  # noqa: E402
    GrouponService,
    _GROUPON_SEARCH_API,
    _BASE_URL,
    _build_sign,
)


def load_cookie(account_id: str) -> str:
    con = sqlite3.connect(ROOT / "data" / "app.sqlite")
    try:
        row = con.execute(
            "SELECT cookie FROM xy_accounts WHERE account_id = ?", (account_id,)
        ).fetchone()
    finally:
        con.close()
    if not row or not row[0]:
        raise SystemExit(f"本地库无账号 {account_id} 的 Cookie")
    return row[0]


async def raw_call(cookies_str: str, api: str, data: dict) -> dict:
    """直接调 mtop 并返回原始响应（不做解析），验证签名链路。"""
    import aiohttp

    data_str = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    params, headers = _build_sign(cookies_str, data_str)
    params["api"] = api
    url = f"{_BASE_URL}/{api}/1.0/"
    async with aiohttp.ClientSession() as session:
        async with session.post(
            url,
            params=params,
            data={"data": data_str},
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            return {
                "http_status": resp.status,
                "url": str(resp.url)[:140],
                "body": await resp.text(),
            }


async def main() -> int:
    account_id = sys.argv[1] if len(sys.argv) > 1 else "2650048193"
    cookie = load_cookie(account_id)
    svc = GrouponService(account_id, cookie)

    print("=" * 70)
    print("[1] 解析后查询 groupon=True（已开启列表，验证解析）")
    r1 = await svc.search(groupon=True, page_number=1, page_size=5)
    print(json.dumps(r1, ensure_ascii=False, indent=2)[:2000])
    print("=" * 70)
    print("[2] 原始响应 groupon=False")
    raw1 = await raw_call(cookie, _GROUPON_SEARCH_API, {"pageNumber": 1, "pageSize": 5, "groupon": False})
    print(f"http={raw1['http_status']} url={raw1['url']}")
    print(raw1["body"][:1500])
    print("=" * 70)
    print("[3] 原始响应 groupon=True（已开启列表）")
    raw2 = await raw_call(cookie, _GROUPON_SEARCH_API, {"pageNumber": 1, "pageSize": 5, "groupon": True})
    print(f"http={raw2['http_status']} url={raw2['url']}")
    print(raw2["body"][:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
