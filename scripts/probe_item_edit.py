# -*- coding: utf-8 -*-
"""探测闲鱼商品「编辑页」入口与结构（草稿态只读，不保存）。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("LOCAL_CLIENT_MODE", "true")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.utils.browser_client import connect_sync  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", default="2650048193")
    parser.add_argument("--item", default="1074186162123")
    args = parser.parse_args()

    session = connect_sync(None, f"account:{args.account}")
    if session is None:
        print(json.dumps({"error": "connect_sync 未连上比特"}, ensure_ascii=True))
        return 1
    page = session.context.new_page()
    result: dict = {"account": args.account, "item": args.item}
    try:
        # 首页导航：找 发闲置/我发布的 入口
        page.goto("https://www.goofish.com", wait_until="domcontentloaded", timeout=60000)
        time.sleep(6)
        result["homeNav"] = page.evaluate(r"""
        () => {
          const out = [];
          for (const a of document.querySelectorAll('a')) {
            const t = (a.textContent || '').trim().replace(/\s+/g, ' ');
            if (/发布|发闲置|卖|管理|宝贝/.test(t)) {
              out.push({ text: t.slice(0, 30), href: (a.getAttribute('href') || '').slice(0, 200) });
            }
          }
          return out.slice(0, 20);
        }
        """)
        result["homeBody"] = (page.evaluate("() => document.body.innerText") or "").replace("\n", " ")[:400]

        # 从首页 JS bundle 里挖卖家中心路由
        page.goto("https://www.goofish.com", wait_until="domcontentloaded", timeout=60000)
        time.sleep(6)
        result["jsRoutes"] = page.evaluate(r"""
        async () => {
          const resources = performance.getEntriesByType('resource').map(r => r.name).filter(n => /\.js($|\?)/.test(n));
          const found = new Set();
          for (const url of resources.slice(0, 40)) {
            try {
              const text = await (await fetch(url)).text();
              for (const m of text.matchAll(/[\x00-\x7F]{6,120}(?:workbench|seller|seller-center|fish-pro|manage|item-manage|发布管理|卖家中心)[\x00-\x7F]{0,100}/gi)) {
                found.add(m[0].slice(0, 160));
              }
            } catch (e) {}
          }
          return Array.from(found).slice(0, 80);
        }
        """)
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)[:400]
    finally:
        try:
            page.close()
        except Exception:  # noqa: BLE001
            pass
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
