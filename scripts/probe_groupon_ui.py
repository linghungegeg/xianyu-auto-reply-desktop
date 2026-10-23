# -*- coding: utf-8 -*-
"""探测闲鱼 H5「2人小刀」工作台页面的真实 UI 结构与文案（只读）。"""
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

TEAM_WORK_URL = "https://h5.m.goofish.com/wow/moyu/moyu-project/fish-pro-workbench/pages/team-work"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", default="2650048193")
    args = parser.parse_args()

    session = connect_sync(None, f"account:{args.account}")
    if session is None:
        print(json.dumps({"error": "connect_sync 未连上比特"}, ensure_ascii=True))
        return 1
    page = session.context.new_page()
    result: dict = {"account": args.account}
    try:
        page.goto(TEAM_WORK_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(8)
        result["url"] = page.url
        result["bodyText"] = (page.evaluate("() => document.body.innerText") or "")[:2000]
        result["tabs"] = page.evaluate(r"""
        () => {
          const out = [];
          for (const el of document.querySelectorAll('div, span, a, button')) {
            const t = (el.textContent || '').trim().replace(/\s+/g, ' ');
            if (/(未开启|已开启|宝贝|小刀)/.test(t) && t.length <= 10 && el.children.length <= 2) {
              out.push({ tag: el.tagName, text: t, cls: String(el.className).slice(0, 120) });
            }
          }
          return out.slice(0, 25);
        }
        """)
        result["buttons"] = page.evaluate(r"""
        () => Array.from(document.querySelectorAll('button, div[role="button"]')).map(b => ({
          text: (b.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 20),
          cls: String(b.className).slice(0, 140),
        })).filter(b => b.text).slice(0, 40)
        """)
        # 商品卡片结构
        # 切到「已开启宝贝」tab 看商品卡片细节
        result["clickTab"] = page.evaluate(r"""
        () => {
          const tabs = Array.from(document.querySelectorAll('.Tab--tabItem--f4P7qFe, div'));
          const target = tabs.find(el => (el.textContent || '').trim().replace(/\s+/g, '') === '已开启宝贝' && el.children.length <= 2);
          if (!target) return { ok: false };
          target.click();
          return { ok: true };
        }
        """)
        time.sleep(5)
        result["enabledBody"] = (page.evaluate("() => document.body.innerText") or "")[:1500]
        result["enabledCards"] = page.evaluate(r"""
        () => {
          const out = [];
          for (const el of document.querySelectorAll('div, li')) {
            const t = (el.textContent || '').trim().replace(/\s+/g, ' ');
            if (/价格|库存|关闭|修改|小刀/.test(t) && t.length < 260 && t.length > 10) {
              const rect = el.getBoundingClientRect();
              if (rect.width < 100) continue;
              out.push({ cls: String(el.className).slice(0, 160), text: t.slice(0, 220), html: el.outerHTML.replace(/\s+/g, ' ').slice(0, 900) });
            }
          }
          return out.slice(0, 10);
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
