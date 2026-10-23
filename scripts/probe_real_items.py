"""只读拉取闲鱼账号的真实在售商品列表，与本地库对比。

用于验证「平台操作不再被本地库门槛拦截」：找出真实存在于闲鱼、
但本地库没有记录的商品（刚发布/列表接口延迟时的典型状态）。

用法:
    python scripts/probe_real_items.py [account_id]
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DB_PATH = PROJECT_ROOT / "data" / "app.sqlite"


def load_account(account_id: str) -> tuple[str, str]:
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "select account_id, cookie from xy_accounts where account_id = ?",
        (account_id,),
    ).fetchone()
    con.close()
    if not row:
        raise SystemExit(f"本地库找不到账号 {account_id}")
    return row[0], row[1]


def local_item_ids(account_id: str) -> set[str]:
    """xy_catalog_items.account_id 存的是账号主键（xy_accounts.id），不是字符串账号ID。"""
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "select id from xy_accounts where account_id = ?",
        (account_id,),
    ).fetchone()
    if not row:
        con.close()
        return set()
    rows = con.execute(
        "select item_id from xy_catalog_items where account_id = ?",
        (row[0],),
    ).fetchall()
    con.close()
    return {str(r[0]) for r in rows}


async def main() -> int:
    account_id = sys.argv[1] if len(sys.argv) > 1 else "2650048193"
    account_id, cookie = load_account(account_id)
    print(f"[信息] 账号={account_id} cookie长度={len(cookie)}")

    from common.utils.item_info_manager import ItemInfoManager

    manager = ItemInfoManager(account_id, cookie)
    try:
        result = await manager.get_item_list_info(1, 20, myid=account_id)
    finally:
        await manager.close()

    if not result or not result.get("success"):
        message = ""
        if isinstance(result, dict):
            message = result.get("message") or result.get("error") or ""
        print(f"[失败] 拉取闲鱼商品列表失败: {message}")
        return 1

    items = result.get("items") or []
    print(f"[成功] 闲鱼在售/在架商品 {len(items)} 件 (current_count={result.get('current_count')})")

    local = local_item_ids(account_id)
    print(f"[信息] 本地库商品 {len(local)} 件")

    print("\n--- 闲鱼真实商品 ---")
    for item in items:
        item_id = str(item.get("id") or "").strip()
        title = str(item.get("title") or "")[:28]
        status = item.get("item_status")
        price = item.get("price")
        flag = "本地库已有" if item_id in local else "★本地库无记录"
        print(f"  {item_id}  状态={status}  价格={price}  [{flag}]  {title}")

    missing = [str(i.get('id')).strip() for i in items if str(i.get("id") or "").strip() not in local]
    print(f"\n[结论] 闲鱼有、本地库无的商品: {len(missing)} 件")
    for item_id in missing:
        print(f"  ★ {item_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
