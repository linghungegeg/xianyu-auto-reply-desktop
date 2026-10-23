# -*- coding: utf-8 -*-
"""抓取闲鱼卖家后台「交易」菜单下各售后页面真实调用的 mtop 接口。

竞品的售后走 `goofishConnect.*`（其加密 preload，我们拿不到），但内部仍是
mtop 调用。这里走正路：让卖家后台自己导航到售后页面，拦截它发出的 mtop 请求。

卖家后台是 JS 渲染的 SPA（`<a>` 数为 0，菜单项是 div/span），所以必须用
点击文本的方式导航，不能改 hash 路由——实测改 hash 会被重定向回 IM 页。

只读：不点击任何「同意退款」之类的操作按钮。

用法:
    python scripts/probe_after_sales_apis.py --account 2650048193
    python scripts/probe_after_sales_apis.py --account 2650048193 --label 退款管理
"""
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

SELLER_HOME = "https://seller.goofish.com/?site=COMMONPRO"

# 卖家后台「交易」菜单下的售后入口（实测菜单文案）
TRADE_MENU_LABELS = ["订单管理", "退款管理", "评价管理", "投诉管理", "退货地址"]

# 记录所有 mtop 调用。闲鱼页面走 window.lib.mtop.request（不是裸 fetch/XHR），
# 所以必须包裹该方法本身；同时保留 fetch/XHR 拦截作为兜底。
INTERCEPTOR = r"""
() => {
  if (window.__mtopProbeInstalled) return 'already';
  window.__mtopProbeInstalled = true;
  window.__mtopProbeLog = [];

  const push = (api, data) => {
    if (!api) return;
    window.__mtopProbeLog.push({
      api: String(api),
      data: typeof data === 'string' ? data.slice(0, 400) : JSON.stringify(data || {}).slice(0, 400),
      ts: Date.now(),
    });
  };

  // 主通道：页面自己的 lib.mtop.request
  const installMtop = () => {
    const lib = window.lib;
    if (!lib || !lib.mtop || !lib.mtop.request || lib.mtop.__probed) return false;
    const orig = lib.mtop.request;
    lib.mtop.request = function (params, ...rest) {
      try { push(params && params.api, params && params.data); } catch (e) {}
      return orig.call(this, params, ...rest);
    };
    lib.mtop.__probed = true;
    return true;
  };
  if (!installMtop()) {
    // lib 可能后加载，轮询若干次
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (installMtop() || tries > 60) clearInterval(timer);
    }, 500);
  }

  // 兜底：fetch / XHR
  const recordUrl = (url, body) => {
    try {
      const params = new URLSearchParams(typeof body === 'string' ? body : '');
      push(params.get('api'), params.get('data'));
    } catch (e) {}
  };
  const origFetch = window.fetch;
  window.fetch = function (...args) {
    try {
      const [input, init] = args;
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      if (String(url).includes('mtop')) recordUrl(url, init && init.body);
    } catch (e) {}
    return origFetch.apply(this, args);
  };
  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    this.__probeUrl = url;
    return origOpen.call(this, method, url, ...rest);
  };
  XMLHttpRequest.prototype.send = function (body) {
    try {
      if (String(this.__probeUrl || '').includes('mtop')) recordUrl(this.__probeUrl, body);
    } catch (e) {}
    return origSend.call(this, body);
  };
  return 'installed';
}
"""

# 点击含指定文案的最内层元素（SPA 菜单是 div/span，不是 a）
CLICK_BY_TEXT = r"""
() => {
  const label = __LABEL__;
  const candidates = Array.from(document.querySelectorAll('div, span, li, a'));
  // 取「文本恰好等于 label 且没有子元素」的最内层节点
  const exact = candidates.filter((el) => (el.textContent || '').trim() === label && el.children.length === 0);
  const target = exact[0] || candidates.find((el) => {
    const t = (el.textContent || '').trim();
    return t === label;
  });
  if (!target) return { clicked: false, reason: 'not-found' };
  target.click();
  return { clicked: true, tag: target.tagName, cls: String(target.className || '').slice(0, 60) };
}
"""

READ_LOG = "() => (window.__mtopProbeLog || []).slice(-150)"


def inherit_bridge_env() -> None:
    """bridge 的 URL 与 token 只注入后端进程环境，独立脚本需继承。"""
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
        url = env.get("ELECTRON_ACCOUNT_BRIDGE_URL")
        token = env.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN")
        if url and token:
            os.environ["ELECTRON_ACCOUNT_BRIDGE_URL"] = url
            os.environ["ELECTRON_ACCOUNT_BRIDGE_TOKEN"] = token
            print(f"[信息] 已从后端进程 PID={proc.info['pid']} 继承 bridge 凭证")
            return
    raise SystemExit("未找到可用的 bridge 凭证（请确认应用与后端已启动）")


def click_by_text(page, label: str) -> dict:
    return page.evaluate(CLICK_BY_TEXT.replace("__LABEL__", json.dumps(label)))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", default="2650048193")
    parser.add_argument("--label", default="", help="只点击单个菜单文案")
    args = parser.parse_args()

    inherit_bridge_env()
    session = connect_sync(None, f"account:{args.account}")
    if session is None:
        print(json.dumps({"error": "未能连接账号浏览器上下文"}, ensure_ascii=True))
        return 1

    page = session.context.new_page()
    collected: dict[str, list] = {}
    routes: dict[str, str] = {}
    try:
        # 卖家后台首页（数据总览）——菜单在此渲染，不是 IM 页
        page.goto(SELLER_HOME, wait_until="domcontentloaded", timeout=60000)
        time.sleep(9)
        print("[信息] 拦截器:", page.evaluate(INTERCEPTOR))

        labels = [args.label] if args.label else TRADE_MENU_LABELS
        for label in labels:
            print(f"\n=== 点击「{label}」 ===")
            before = page.evaluate("() => location.href")
            result = click_by_text(page, label)
            print(f"  点击: {result}")
            if not result.get("clicked"):
                continue
            time.sleep(9)
            after = page.evaluate("() => location.href")
            routes[label] = after
            body = (page.evaluate("() => document.body.innerText") or "").replace("\n", " ")
            print(f"  路由: {before}  ->  {after}")
            print(f"  正文: {body[:300]}")
            logs = page.evaluate(READ_LOG)
            collected[label] = logs
            tail = logs[-10:]
            print(f"  捕获 mtop（累计 {len(logs)}，末尾 {len(tail)}）:")
            for entry in tail:
                print(f"    - {entry['api']}")
                if entry.get("data"):
                    print(f"        data={entry['data'][:200]}")

        print("\n=== 菜单 → 真实路由 ===")
        for label, url in routes.items():
            print(f"  {label}: {url}")

        print("\n=== 捕获到的 mtop 接口（去重）===")
        seen: dict[str, set] = {}
        for label, logs in collected.items():
            for entry in logs:
                seen.setdefault(entry["api"], set()).add(label)
        for api in sorted(seen):
            print(f"  {api}   ← {', '.join(sorted(seen[api]))}")
    finally:
        try:
            page.close()
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
