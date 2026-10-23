"""只读查询闲鱼卖家后台的商品分组及各分组商品，用于确认删除/下架结果与可恢复性。

删除的商品会进入闲鱼「回收站」分组，本脚本可确认其是否仍可找回。

用法:
    python scripts/probe_item_groups.py [account_id]
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import time
from pathlib import Path

import aiohttp

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DB_PATH = PROJECT_ROOT / "data" / "app.sqlite"
LIST_API = "mtop.idle.web.xyh.item.list"
LIST_URL = f"https://h5api.m.goofish.com/h5/{LIST_API}/1.0/"


def load_cookie(account_id: str) -> str:
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "select cookie from xy_accounts where account_id = ?",
        (account_id,),
    ).fetchone()
    con.close()
    if not row or not row[0]:
        raise SystemExit(f"本地库找不到账号 {account_id} 的 Cookie")
    return row[0]


async def fetch_group(session: aiohttp.ClientSession, cookie: str, account_id: str,
                      group_name: str, group_id: str, need_group_info: bool) -> dict:
    from common.utils.xianyu_utils import trans_cookies, generate_sign

    cookies = trans_cookies(cookie)
    token = (cookies.get("_m_h5_tk") or "").split("_")[0]
    timestamp = str(int(time.time() * 1000))
    data = {
        "needGroupInfo": need_group_info,
        "pageNumber": 1,
        "pageSize": 20,
        "groupName": group_name,
        "groupId": group_id,
        "defaultGroup": group_id == "58877261",
        "userId": account_id,
    }
    data_val = json.dumps(data, separators=(",", ":"))
    params = {
        "jsv": "2.7.2",
        "appKey": "34839810",
        "t": timestamp,
        "sign": generate_sign(timestamp, token, data_val),
        "v": "1.0",
        "type": "originaljson",
        "accountSite": "xianyu",
        "dataType": "json",
        "timeout": "20000",
        "api": LIST_API,
        "sessionOption": "AutoLoginOnly",
        "spm_cnt": "a21ybx.im.0.0",
    }
    headers = {
        "Cookie": cookie,
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.goofish.com/",
        "Origin": "https://www.goofish.com",
    }
    async with session.post(
        LIST_URL, params=params, data={"data": data_val}, headers=headers
    ) as response:
        return await response.json()


async def main() -> int:
    account_id = sys.argv[1] if len(sys.argv) > 1 else "2650048193"
    cookie = load_cookie(account_id)

    async with aiohttp.ClientSession(trust_env=False) as session:
        print("=== 查询分组信息（needGroupInfo=true）===")
        payload = await fetch_group(session, cookie, account_id, "在售", "58877261", True)
        ret = payload.get("ret")
        print(f"ret={ret}")
        groups = (payload.get("data") or {}).get("groupInfoList") or []
        if not groups:
            groups = (payload.get("data") or {}).get("groupList") or []
        if groups:
            print("--- 分组列表 ---")
            for group in groups:
                print(
                    f"  id={group.get('groupId')}  name={group.get('groupName')}  "
                    f"count={group.get('itemCount')}"
                )
        else:
            print("[信息] 返回中未找到分组列表，data 顶层键:")
            print("  ", list((payload.get("data") or {}).keys()))

        print("\n=== 在售分组商品明细（确认删除结果）===")
        payload = await fetch_group(session, cookie, account_id, "在售", "58877261", False)
        data = payload.get("data") or {}
        items = data.get("cardList") or data.get("itemList") or []
        print(
            f"ret={payload.get('ret')}  totalCount={data.get('totalCount')}  "
            f"本页商品数={len(items)}"
        )
        for entry in items:
            item = entry.get("item") if isinstance(entry, dict) and "item" in entry else entry
            print(
                f"  {item.get('id')}  状态={item.get('itemStatus')}  "
                f"价格={item.get('price')}  {str(item.get('title') or '')[:30]}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
