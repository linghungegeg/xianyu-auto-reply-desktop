# -*- coding: utf-8 -*-
"""从闲鱼卖家后台页面 JS 里挖售后相关的 mtop 接口名。

比起点按钮抓包，直接读页面自己的 JS bundle 更安全（不触发任何写操作），
且能拿到完整的接口清单——包括当前无数据时不会触发的接口（如同意退款）。

做法：
1. 打开卖家后台，用 performance 拿到它加载的全部 JS 资源 URL；
2. 逐个抓取 JS 文本，正则搜索 `mtop.` 接口名；
3. 按关键词分组输出（退款/投诉/小法庭/赔付/物流/备注）。

只读，不调用任何写接口。

用法:
    python scripts/probe_after_sales_api_names.py --account 2650048193
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("LOCAL_CLIENT_MODE", "true")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.utils.browser_client import connect_sync  # noqa: E402

SELLER_HOME = "https://seller.goofish.com/?site=COMMONPRO"

# 售后关键词 → 分组名
KEYWORD_GROUPS = {
    "退款/退货": ("refund", "returngoods", "return_goods"),
    "投诉": ("complain", "complaint"),
    "小法庭/纠纷": ("dispute", "court", "arbitrat"),
    "赔付": ("compensate", "compensation"),
    "物流/发货": ("logistic", "consign", "ship", "delivery", "express"),
    "订单改价/备注": ("modifyprice", "orderremark", "remark", "delay", "receive"),
    "评价": ("rate", "evaluate", "feedback"),
}


def inherit_bridge_env() -> None:
    if os.getenv("ELECTRON_ACCOUNT_BRIDGE_URL") and os.getenv("ELECTRON_ACCOUNT_BRIDGE_TOKEN"):
        return
    import psutil

    me = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        if proc.info["pid"] == me:
            continue
        try:
            cmdline = " ".join(proc.info.get("cmdline") or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if "main.py" not in cmdline or "backend-web" not in cmdline:
            continue
        if not proc.info.get("name", "").lower().startswith("python"):
            continue
        try:
            env = proc.environ()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        url, token = env.get("ELECTRON_ACCOUNT_BRIDGE_URL"), env.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN")
        if url and token:
            os.environ["ELECTRON_ACCOUNT_BRIDGE_URL"] = url
            os.environ["ELECTRON_ACCOUNT_BRIDGE_TOKEN"] = token
            print(f"[信息] 已继承 bridge 凭证（PID={proc.info['pid']}）")
            return
    raise SystemExit("未找到 bridge 凭证")


# 收集页面加载的全部 JS 资源
COLLECT_SCRIPTS = r"""
() => performance.getEntriesByType('resource')
  .map((e) => e.name)
  .filter((u) => u.includes('.js'))
  .slice(0, 200)
"""

# 抓取 JS 文本（在页面里 fetch，避免 Python 侧处理登录态）
FETCH_TEXT_TEMPLATE = r"""
async () => {
  const url = __URL__;
  try {
    const resp = await fetch(url, { credentials: 'include' });
    if (!resp.ok) return { ok: false, status: resp.status };
    const text = await resp.text();
    return { ok: true, length: text.length, text: text.slice(0, 3000000) };
  } catch (e) {
    return { ok: false, error: String(e) };
  }
}
"""

API_RE = re.compile(r"mtop\.[a-zA-Z0-9._]+")


def classify(api: str) -> str | None:
    low = api.lower()
    for group, keywords in KEYWORD_GROUPS.items():
        if any(k in low for k in keywords):
            return group
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", default="2650048193")
    parser.add_argument("--max-scripts", type=int, default=40, help="最多抓取多少个 JS")
    args = parser.parse_args()

    inherit_bridge_env()
    session = connect_sync(None, f"account:{args.account}")
    if session is None:
        print(json.dumps({"error": "未能连接账号浏览器上下文"}, ensure_ascii=True))
        return 1

    page = session.context.new_page()
    found: dict[str, set[str]] = {}
    try:
        page.goto(SELLER_HOME, wait_until="domcontentloaded", timeout=60000)
        time.sleep(9)
        # 触发交易菜单相关 chunk 加载
        page.evaluate("() => { location.hash = '#/seller-trade/refund-manage'; }")
        time.sleep(9)

        scripts = page.evaluate(COLLECT_SCRIPTS)
        print(f"[信息] 页面加载了 {len(scripts)} 个 JS 资源，最多抓取 {args.max_scripts} 个\n")

        for index, url in enumerate(scripts[: args.max_scripts], 1):
            result = page.evaluate(FETCH_TEXT_TEMPLATE.replace("__URL__", json.dumps(url)))
            if not result.get("ok"):
                continue
            apis = set(API_RE.findall(result.get("text") or ""))
            if apis:
                name = url.rsplit("/", 1)[-1][:40]
                print(f"  [{index}] {name}  →  {len(apis)} 个接口")
                for api in apis:
                    group = classify(api) or "其他"
                    found.setdefault(group, set()).add(api)

        print("\n=== 按售后主题分组 ===")
        for group in list(KEYWORD_GROUPS) + ["其他"]:
            apis = sorted(found.get(group) or [])
            if not apis:
                continue
            print(f"\n[{group}] {len(apis)} 个")
            for api in apis:
                print(f"  {api}")

        print("\n=== 全部接口（去重）===")
        all_apis = sorted({a for s in found.values() for a in s})
        print(f"共 {len(all_apis)} 个")
        for api in all_apis:
            print(f"  {api}")
    finally:
        try:
            page.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
