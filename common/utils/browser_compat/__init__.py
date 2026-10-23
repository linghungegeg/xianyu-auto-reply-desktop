"""browser_compat：playwright 兼容层（DrissionPage 后端）。

用途：本地客户端（EXE）不捆绑 playwright/patchright 驱动时，
浏览器自动化改走 DrissionPage 直连 BitBrowser CDP；业务代码保持
playwright API 调用不变（连接层见 common/utils/browser_client.py）。

服务端 Docker 部署（有 playwright）不使用本包，行为不变。
"""
from __future__ import annotations

from .errors import (
    DetachedError,
    DisconnectedError,
    PlaywrightTimeoutError,
    TargetClosedError,
)
from .dp_bridge import connect, dp_available as dp_bridge_available
from .sync import dp_available
from .sync import (
    SyncBrowser,
    SyncCDPSession,
    SyncContext,
    SyncElement,
    SyncFrame,
    SyncKeyboard,
    SyncLocator,
    SyncMouse,
    SyncPage,
)
from .sync import _is_client_ui_page_url as is_client_ui_page_url

__all__ = [
    "connect",
    "dp_available",
    "dp_bridge_available",
    "is_client_ui_page_url",
    "DetachedError",
    "DisconnectedError",
    "PlaywrightTimeoutError",
    "TargetClosedError",
    "SyncBrowser",
    "SyncContext",
    "SyncPage",
    "SyncElement",
    "SyncFrame",
    "SyncLocator",
    "SyncMouse",
    "SyncKeyboard",
    "SyncCDPSession",
]
