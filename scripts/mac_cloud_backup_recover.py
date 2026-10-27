#!/usr/bin/env python3
"""从云端 user-settings 里找回并恢复加密快照。

背景：客户端每 30 分钟/每次写操作都往云端推一份快照（AES-GCM 加密 + 40KB 分片）。
清理旧快照时只删了 meta/preview，分片因为 key 前缀扫描不到而残留——所以历史数据
往往还能从这里捞回来。

用法（用仓库的 .venv 执行，需要 cryptography）：
    export CLOUD_TOKEN="<cloud_auth_token>"
    python scripts/mac_cloud_backup_recover.py --scan                # 只列出各快照里有什么
    python scripts/mac_cloud_backup_recover.py --restore <snapshot>  # 恢复指定快照到本地库
    python scripts/mac_cloud_backup_recover.py --restore-latest-data # 恢复行数最多的那份
"""
from __future__ import annotations

import argparse
import base64
import collections
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

CLOUD_BASE = os.environ.get("CLOUD_BASE", "https://xy.1yxku.com")
LOCAL_BASE = os.environ.get("LOCAL_BASE", "http://127.0.0.1:8089")
TOKEN = os.environ.get("CLOUD_TOKEN", "").strip()
SHARD_PATTERN = re.compile(r"^backup\.snapshot\.shard\.(.+)\.(\d+)$")
KEY_SETTING = "backup.snapshot.key"


def cloud_get(path: str) -> dict:
    request = urllib.request.Request(
        f"{CLOUD_BASE}{path}",
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def decrypt(payload: str, key_b64: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    iv_b64, cipher_b64 = payload.split(".")
    key = base64.b64decode(key_b64)
    iv = base64.b64decode(iv_b64)
    cipher = base64.b64decode(cipher_b64)
    plaintext = AESGCM(key).decrypt(iv, cipher, None)
    return plaintext.decode("utf-8")


def collect_groups() -> dict[str, list[int]]:
    keys = cloud_get("/api/v1/user-settings?keys_only=true").get("keys", [])
    groups: dict[str, list[int]] = collections.defaultdict(list)
    for key in keys:
        match = SHARD_PATTERN.match(key)
        if match:
            groups[match.group(1)].append(int(match.group(2)))
    return dict(groups)


def load_snapshot(snapshot_id: str, indexes: list[int], key_b64: str) -> dict | None:
    # 清理旧快照是逐个删分片的，可能留下空洞：拼接后 base64 会坏，必须先检查连续性。
    ordered_indexes = sorted(indexes)
    if ordered_indexes != list(range(len(ordered_indexes))):
        print(f"  分片不连续（缺少中间片），跳过：{ordered_indexes[:6]}…")
        return None
    chunks = []
    for index in sorted(indexes):
        item = cloud_get(f"/api/v1/user-settings/backup.snapshot.shard.{snapshot_id}.{index}")
        value = item.get("value")
        if not value:
            return None
        chunks.append(value)
    payload = "".join(chunks)
    try:
        plaintext = decrypt(payload, key_b64)
    except Exception as exc:  # noqa: BLE001
        print(f"  解密失败: {exc}")
        return None
    try:
        data = json.loads(plaintext)
    except json.JSONDecodeError:
        print("  解密结果不是 JSON（可能密钥不同）")
        return None
    data["_checksum"] = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
    return data


def summarize(snapshot_id: str, data: dict) -> tuple:
    tables = data.get("tables", {})
    accounts = len(tables.get("xy_accounts") or [])
    cards = len(tables.get("xy_cards") or [])
    items = len(tables.get("xy_catalog_items") or [])
    orders = len(tables.get("xy_orders") or [])
    keywords = len(tables.get("xy_keyword_rules") or [])
    return (snapshot_id, accounts, cards, items, orders, keywords, data.get("_checksum", ""))


def restore_to_local(data: dict) -> bool:
    payload = {key: value for key, value in data.items() if not key.startswith("_")}
    body = json.dumps({"payload": payload}).encode("utf-8")
    request = urllib.request.Request(
        f"{LOCAL_BASE}/api/v1/backup/import",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        print("本地导入失败:", exc.code, exc.read()[:300])
        return False
    print("本地导入结果:", json.dumps(result, ensure_ascii=False)[:400])
    return bool(result.get("success"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan", action="store_true", help="列出各快照包含多少业务数据")
    parser.add_argument("--limit", type=int, default=12, help="扫描前 N 组（分片数从多到少）")
    parser.add_argument("--restore", metavar="SNAPSHOT_ID", help="恢复指定快照到本地")
    parser.add_argument("--restore-latest-data", action="store_true", help="恢复业务数据最多的一份")
    parser.add_argument("--key", default="", help="指定解密密钥（换设备后旧快照要用旧密钥）")
    parser.add_argument("--list-groups", action="store_true", help="按分片数从多到少列出分组")
    args = parser.parse_args()

    if not TOKEN:
        print("缺少 CLOUD_TOKEN 环境变量（浏览器 localStorage 里的 cloud_auth_token）", file=sys.stderr)
        return 1

    key_b64 = args.key.strip() or (cloud_get(f"/api/v1/user-settings/{KEY_SETTING}") or {}).get("value", "")
    if not key_b64:
        print("云端没有备份解密密钥 backup.snapshot.key", file=sys.stderr)
        return 1

    groups = collect_groups()
    if args.list_groups:
        for sid, ix in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:20]:
            print(f"{sid}  分片 {len(ix)}  {'连续' if sorted(ix) == list(range(len(ix))) else '缺片'}")
    ordered = sorted(groups.items(), key=lambda kv: len(kv[1]), reverse=True)
    print(f"云端共 {len(ordered)} 组历史分片，解密密钥已取到（{len(key_b64)} B）\n")

    if args.restore:
        targets = [(args.restore, groups.get(args.restore, []))]
        if not groups.get(args.restore):
            print(f"找不到快照 {args.restore} 的分片", file=sys.stderr)
            return 1
    else:
        targets = ordered[: args.limit]

    print(f"{'snapshot':32} {'账号':>4} {'卡券':>4} {'商品':>4} {'订单':>4} {'关键词':>5} {'字节':>10}")
    found = []
    for snapshot_id, indexes in targets:
        data = load_snapshot(snapshot_id, indexes, key_b64)
        if not data:
            print(f"{snapshot_id:32} 无法解密")
            continue
        summary = summarize(snapshot_id, data)
        size = len(json.dumps(data, ensure_ascii=False))
        print(f"{summary[0]:32} {summary[1]:>4} {summary[2]:>4} {summary[3]:>4} {summary[4]:>4} {summary[5]:>5} {size:>10}")
        if summary[1] or summary[2] or summary[3]:
            found.append((summary[1] + summary[2] + summary[3] + summary[4], summary[0], data))

    if args.restore or args.restore_latest_data:
        if not found:
            print("\n没有找到含业务数据的快照，无法恢复", file=sys.stderr)
            return 1
        found.sort(reverse=True, key=lambda item: item[0])
        _, snapshot_id, data = found[0]
        print(f"\n选择数据最多的快照 {snapshot_id} 进行恢复…")
        return 0 if restore_to_local(data) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
