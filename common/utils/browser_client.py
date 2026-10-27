"""浏览器接入层：把内置 Electron 浏览器的 CDP 地址交给 DrissionPage 接管。

**这里只保留内置浏览器路径。** 早期版本还支持 BitBrowser（外部指纹浏览器），
但本地客户端已统一使用内置 Electron 浏览器：

- ``electron/main.cjs`` 启动子进程时**无条件**设置 ``LOCAL_CLIENT_MODE=true``；
- ``launcher/service_manager.py`` 同样。

所以 BitBrowser 分支永远不会被执行，已于本次清理中删除（含
``bitbrowser_discovery``、指纹配置、profile 管理、``/browser/open`` 调用等）。

``BitBrowserError`` 这个类名保留下来（外部有 27 处 except/raise 引用），
但它现在只表示"内置浏览器接入失败"，与 BitBrowser 无关。
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from loguru import logger

from common.utils.local_client_paths import is_explicit_local_client_mode


def _local_mode_enabled() -> bool:
    if is_explicit_local_client_mode():
        return True
    try:
        from common.core.config import get_settings

        return bool(get_settings().local_client_mode)
    except Exception:
        return False


class BitBrowserError(RuntimeError):
    """浏览器接入失败（历史名称保留，现指内置浏览器）。"""


def _builtin_browser_ws() -> str | None:
    """取内置 Electron 浏览器的浏览器级 CDP ws 地址。

    内置浏览器只有一个实例，账号页靠窗口自身的 ``persist:<account_id>``
    分区隔离，因此这里返回浏览器级 ws，由兼容层按 URL 挑出账号页。

    失败时区分两种原因（都返回 None，但日志不同）：
    - 端口未就绪：客户端窗口还没起来，或调试端口暂时无响应（可重试）；
    - 端口拿到了但 /json/version 连不上：端口失效（历史上会在这里连不上，
      然后被上层误报成「过滑块失败」）。
    """
    if not _local_mode_enabled():
        return None
    base = (os.environ.get("ELECTRON_ACCOUNT_BRIDGE_URL") or "").rstrip("/")
    token = (os.environ.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN") or "").strip()
    if not base or not token:
        logger.warning("未取得内置浏览器桥接凭证，无法接入")
        return None
    try:
        import httpx

        headers = {"X-Xianyu-Account-Bridge": token}
        # trust_env=False：本机回环请求不得走系统代理，否则会超时。
        with httpx.Client(timeout=10.0, trust_env=False) as client:
            # 端口可能刚被主进程选定、Chromium 尚未绑定完成，故多轮等待。
            # 主进程侧的 /cdp 已确认端口可连，这里失败基本是启动期竞态。
            deadline = time.time() + 30.0
            last_error: Exception | None = None
            port_unready = False
            while time.time() < deadline:
                try:
                    payload = client.get(f"{base}/cdp", headers=headers).json()
                    address = (payload.get("data") or {}).get("address")
                    if not address:
                        port_unready = True
                        last_error = None
                        time.sleep(1)
                        continue
                    version = client.get(f"http://{address}/json/version").json()
                    ws = version.get("webSocketDebuggerUrl")
                    if ws:
                        return ws
                    last_error = RuntimeError(f"{address} 未返回调试地址")
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                time.sleep(1)
            if port_unready and last_error is None:
                logger.warning(
                    "内置浏览器调试端口尚未就绪（已等待 30 秒）："
                    "请确认客户端窗口已打开；若刚启动请稍后重试"
                )
            else:
                logger.warning(
                    f"内置浏览器调试端口无响应（已等待 30 秒）: {last_error}；"
                    "端口可能已失效，重启客户端可恢复"
                )
            return None
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"内置浏览器地址获取失败: {exc}")
        return None


class BuiltinBrowserSession:
    """内置 Electron 浏览器的 Playwright/DrissionPage 兼容会话。

    与调用方约定的形状与旧的 BitBrowser 会话一致（``browser`` / ``context`` /
    ``disconnect_sync`` / ``disconnect_async``），所以调用点无需改动。
    """

    def __init__(self, browser: Any, context: Any) -> None:
        self.browser = browser
        self.context = context

    def open_account_window(self, account_id: str, url: str, *, show: bool = True) -> bool:
        """请 Electron 主进程为本账号打开账号窗口（``persist:<account_id>`` 分区）。

        为什么需要它：内置浏览器只有一个实例，客户端界面页与账号页共存于同一个
        CDP 端点。协议登录时账号页尚未打开，若直接取 ``context.pages[0]`` 会落到
        客户端界面页上，滑块把界面页导航去验证码页、用完再 close，用户看到「窗口
        闪退」，且页面内跳转会被主窗口的 will-navigate 守卫丢给系统浏览器。
        因此需要先显式打开账号窗口，再把自动化指向它。

        Returns:
            True 表示账号窗口已就绪。
        """
        if not account_id:
            return False
        try:
            import httpx

            from common.services.bridge_credentials import ensure_bridge_credentials

            if not ensure_bridge_credentials():
                logger.warning("未取得桥接凭证，无法打开账号窗口")
                return False
            base = (os.environ.get("ELECTRON_ACCOUNT_BRIDGE_URL") or "").rstrip("/")
            token = os.environ.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN") or ""
            if not base or not token:
                return False
            # trust_env=False：本机回环请求不得走系统代理。
            with httpx.Client(timeout=20.0, trust_env=False) as client:
                response = client.post(
                    f"{base}/open",
                    json={"account_id": account_id, "url": url, "show": show},
                    headers={"X-Xianyu-Account-Bridge": token},
                )
                if response.is_error:
                    logger.warning(
                        f"打开账号窗口失败（HTTP {response.status_code}）: {response.text[:200]}"
                    )
                    return False
            logger.info(f"【{account_id}】账号窗口已打开")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"打开账号窗口异常: {exc}")
            return False

    def ensure_account_page(self, account_id: str, url: str = "https://www.goofish.com/", show: bool = False) -> Any:
        """取得可安全操作的账号页；没有就请主进程打开账号窗口再取。

        为什么需要它：内置浏览器只有一个实例，``context.pages`` 已排除客户端
        界面页，因此协议登录等「账号页尚未打开」的场景下 ``pages`` 会是空的。
        直接回退到 ``new_page()`` 在内置浏览器上会失败（Electron 的
        ``Target.createTarget`` 返回 Not supported），必须走账号窗口。

        Returns:
            SyncPage；取不到时返回 None，由调用方决定如何处理。
        """
        from common.services.bridge_credentials import ensure_bridge_credentials
        import httpx

        if not account_id or not ensure_bridge_credentials():
            raise BitBrowserError("无法确定账号浏览器所属账号")
        base = (os.environ.get("ELECTRON_ACCOUNT_BRIDGE_URL") or "").rstrip("/")
        headers = {"X-Xianyu-Account-Bridge": os.environ.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN") or ""}
        with httpx.Client(timeout=20.0, trust_env=False) as client:
            response = client.post(f"{base}/state", json={"account_id": account_id}, headers=headers)
            response.raise_for_status()
            state = response.json().get("data") or {}
            if not state.get("target_id"):
                # show=False 时窗口在后台创建：滑块等需要人工/真实鼠标介入的场景必须传 True，
                # 否则窗口不可见、用户看不到验证码，自动滑动也拿不到真实窗口尺寸。
                response = client.post(f"{base}/open", json={"account_id": account_id, "url": url, "show": show}, headers=headers)
                response.raise_for_status()
                state = response.json().get("data") or {}
        target_id = state.get("target_id")
        if state.get("account_id") != account_id or not target_id:
            raise BitBrowserError("无法验证账号窗口身份，请升级客户端")
        self.context.bind_target(target_id)
        resync = getattr(self.context, "resync_pages", None)
        deadline = time.time() + 20.0
        while time.time() < deadline:
            if resync is not None:
                resync()
            pages = list(self.context.pages or [])
            if pages:
                return pages[0]
            time.sleep(0.5)
        return None

    def disconnect_sync(self) -> None:
        try:
            if self.browser:
                self.browser.close()
        except Exception:  # noqa: BLE001
            logger.debug("内置浏览器会话断开失败（忽略）")

    async def disconnect_async(self) -> None:
        try:
            if self.browser:
                await self.browser.close()
        except Exception:  # noqa: BLE001
            logger.debug("内置浏览器会话断开失败（忽略）")

    async def detach_async(self) -> None:
        self.browser = None
        self.context = None


def connect_builtin_sync(*, thread_bound: bool = True) -> BuiltinBrowserSession | None:
    """同步接入内置浏览器。"""
    ws = _builtin_browser_ws()
    if not ws:
        return None
    from common.utils.browser_compat import dp_bridge_available
    from common.utils.browser_compat.dp_bridge import connect as dp_connect

    if not dp_bridge_available():
        raise BitBrowserError("本地客户端未安装浏览器自动化组件（DrissionPage 不可用）")
    browser = dp_connect(ws, thread_bound=thread_bound)
    context = browser.contexts[0] if browser.contexts else None
    if context is None:
        browser.close()
        raise BitBrowserError("内置浏览器未提供可用浏览器上下文")
    return BuiltinBrowserSession(browser, context)


async def connect_builtin_async() -> BuiltinBrowserSession | None:
    """异步接入内置浏览器。"""
    ws = await asyncio.to_thread(_builtin_browser_ws)
    if not ws:
        return None
    from common.utils.browser_compat import dp_bridge_available
    from common.utils.browser_compat.async_ import AsyncBridge, wrap_browser
    from common.utils.browser_compat.dp_bridge import connect as dp_connect

    if not dp_bridge_available():
        raise BitBrowserError("本地客户端未安装浏览器自动化组件（DrissionPage 不可用）")
    sync_browser = await asyncio.to_thread(dp_connect, ws, 40, 0.5, False)
    browser = wrap_browser(sync_browser, AsyncBridge())
    context = browser.contexts[0] if browser.contexts else None
    if context is None:
        await browser.close()
        raise BitBrowserError("内置浏览器未提供可用浏览器上下文")
    return BuiltinBrowserSession(browser, context)


def connect_sync(playwright: Any, profile_key: str, *, thread_bound: bool = True) -> BuiltinBrowserSession | None:
    """接入内置浏览器（``profile_key`` 保留以兼容旧调用签名，当前未使用）。

    ``playwright`` 参数同样只为兼容调用方；内置浏览器走 DrissionPage 直连。
    """
    del playwright
    prefix, separator, account_id = profile_key.partition(":")
    if not separator or not account_id or prefix not in {"account", "search", "auto-cookie"}:
        raise BitBrowserError("浏览器操作必须指定闲鱼账号")
    if prefix == "auto-cookie":
        account_id = f"login:{account_id}"
    builtin = connect_builtin_sync(thread_bound=thread_bound)
    if builtin is not None:
        builtin.ensure_account_page(account_id)
    if builtin is not None:
        logger.info("已接入内置浏览器")
    return builtin


async def connect_async(playwright: Any, profile_key: str) -> BuiltinBrowserSession | None:
    """异步版 :func:`connect_sync`。"""
    del playwright
    builtin = await asyncio.to_thread(connect_sync, None, profile_key, thread_bound=False)
    if builtin is not None:
        from common.utils.browser_compat.async_ import AsyncBridge, wrap_browser

        builtin.browser = wrap_browser(builtin.browser, AsyncBridge())
        builtin.context = builtin.browser.contexts[0]
    if builtin is not None:
        logger.info("已接入内置浏览器")
    return builtin
