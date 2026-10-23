"""连接层：从 BitBrowser 返回的 CDP ws 地址接入 DrissionPage。

BitBrowser ``/browser/open`` 返回 browser 级 ws（``ws://host:port/devtools/browser/<id>``）。
DrissionPage 按 ``host:port`` 地址接管已有浏览器（HTTP /json 发现），这里只传裸地址
字符串——绝不设置 user_agent / headless / user_data_path / new_env，避免触发
DrissionPage "环境不符就 quit 重开" 的路径把用户的比特浏览器关掉。
"""
from __future__ import annotations

import time
from typing import Any, List, Optional
from urllib.parse import urlparse

from loguru import logger

try:
    from DrissionPage import Chromium
    _DP_AVAILABLE = True
except Exception:  # noqa: BLE001
    Chromium = Any  # type: ignore
    _DP_AVAILABLE = False


def dp_available() -> bool:
    return _DP_AVAILABLE


def _page_tabs(browser: Any) -> List[Any]:
    try:
        return list(browser.get_tabs(tab_type="page") or [])
    except Exception:
        return []


def connect(
    ws_url: str, retries: int = 40, interval: float = 0.5, thread_bound: bool = True
) -> Any:
    """按 BitBrowser ws 地址连接并返回 ``SyncBrowser``（browser_compat.sync）。

    Args:
        ws_url: BitBrowser /browser/open 返回的 browser 级 ws 地址。
        retries: 连接重试次数（窗口刚打开时调试端点可能尚未就绪）。
        interval: 重试间隔（秒）。
        thread_bound: 是否启用 sync 对象的线程绑定检查（异步面传 False）。

    Returns:
        SyncBrowser 实例。
    """
    if not _DP_AVAILABLE:
        raise RuntimeError("DrissionPage 未安装，无法直连 BitBrowser CDP")

    parsed = urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if not port:
        raise RuntimeError(f"无法从 CDP 地址解析端口: {ws_url!r}")
    address = f"{host}:{port}"

    # 延迟导入，避免循环依赖
    from .sync import SyncBrowser

    last_exc: Optional[Exception] = None
    for attempt in range(1, max(1, int(retries)) + 1):
        try:
            browser = Chromium(address)
            tabs = _page_tabs(browser)
            chosen = None
            for tab in tabs:
                if "goofish" in (tab.url or ""):
                    chosen = tab
                    break
            if chosen is None and tabs:
                chosen = tabs[0]
            if chosen is None:
                raise RuntimeError("BitBrowser 调试端口没有 page 类型标签页")
            return SyncBrowser(browser, chosen, thread_bound=thread_bound)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            try:
                # 端口复用 + 单例缓存可能命中已断开的旧实例，尝试重连一次
                browser.reconnect()  # type: ignore[name-defined]
            except Exception:  # noqa: BLE001
                pass
            logger.debug(f"browser_compat: 连接 BitBrowser 第 {attempt} 次失败: {exc}")
            time.sleep(interval)

    raise RuntimeError(f"DrissionPage 连接 BitBrowser 失败（{address}）: {last_exc}")
