"""Electron 账号浏览器上下文的本机桥接客户端。

本模块不接收、拼接或下发闲鱼 Cookie。账号登录态仅保存在 Electron 的
``persist:<account_id>`` session 中，后端只能请求打开或读取该账号上下文状态。
"""
from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx


class AccountBrowserContextError(RuntimeError):
    """Electron 账号浏览器上下文不可用或拒绝请求。"""


class ElectronAccountContextClient:
    """访问 Electron 主进程暴露的本机、带令牌保护的上下文 bridge。"""

    def __init__(self) -> None:
        self._base_url = (os.getenv("ELECTRON_ACCOUNT_BRIDGE_URL") or "").rstrip("/")
        self._token = os.getenv("ELECTRON_ACCOUNT_BRIDGE_TOKEN") or ""

    @property
    def available(self) -> bool:
        # 调度器是独立进程，启动时可能拿不到 Electron 注入的凭证；
        # 这里按需探测一次（从 backend-web 进程继承），之后走缓存。
        if self._base_url and self._token:
            return True
        from common.services.bridge_credentials import ensure_bridge_credentials

        if not ensure_bridge_credentials():
            return False
        self._base_url = (os.getenv("ELECTRON_ACCOUNT_BRIDGE_URL") or "").rstrip("/")
        self._token = os.getenv("ELECTRON_ACCOUNT_BRIDGE_TOKEN") or ""
        return bool(self._base_url and self._token)

    async def open_account_context(
        self,
        account_id: str,
        *,
        url: str = "https://www.goofish.com/",
        show: bool = False,
    ) -> dict[str, Any]:
        """在账号分区里打开指定页面，用于预热登录态。

        IM 会话建立前调用：先把账号分区导航到闲鱼主页，确保分区 Cookie 生效、
        页面里的 mtop 能力可用，避免首个请求打在未登录的空白页上。

        此前 `im_session_manager` 直接调用了本方法但这里并未实现，每次建连都会
        抛 AttributeError（被捕获成一条 warning），预热实际从未生效。
        """
        return await self._request(
            "open",
            {
                "account_id": account_id,
                "url": url,
                "show": show,
            },
        )

    async def open_item(self, account_id: str, item_id: str, *, show: bool = True) -> dict[str, Any]:
        return await self._request(
            "open",
            {
                "account_id": account_id,
                "url": f"https://www.goofish.com/item?id={quote(str(item_id), safe='')}",
                "show": show,
            },
        )

    async def open_publish_page(self, account_id: str, *, show: bool = True) -> dict[str, Any]:
        return await self._request(
            "open",
            {
                "account_id": account_id,
                "url": "https://www.goofish.com/publish",
                "show": show,
            },
        )

    async def publish_item(
        self,
        account_id: str,
        item_data: dict[str, Any],
        *,
        show: bool = True,
    ) -> dict[str, Any]:
        return await self._request(
            "publish",
            {
                "account_id": account_id,
                "item_data": item_data,
                "show": show,
            },
            request_timeout=45.0,
        )

    async def read_item_detail(
        self,
        account_id: str,
        item_id: str,
        *,
        timeout: float = 20.0,
        show: bool = True,
    ) -> dict[str, Any]:
        return await self._request(
            "read-detail",
            {
                "account_id": account_id,
                "item_id": str(item_id),
                "timeout_ms": max(1000, min(int(timeout * 1000), 60000)),
                "show": show,
            },
            request_timeout=max(20.0, timeout + 5.0),
        )

    async def search_items(
        self,
        account_id: str,
        keyword: str,
        *,
        page: int = 1,
        page_size: int = 20,
        timeout: float = 25.0,
    ) -> dict[str, Any]:
        return await self._request(
            "search",
            {
                "account_id": account_id,
                "keyword": keyword,
                "page": page,
                "page_size": page_size,
                "timeout_ms": max(5000, min(int(timeout * 1000), 60000)),
                "show": False,
            },
            request_timeout=max(20.0, timeout + 5.0),
        )

    async def get_state(self, account_id: str) -> dict[str, Any]:
        return await self._request("state", {"account_id": account_id})

    async def sync_cookies(self, account_id: str, cookie: str) -> dict[str, Any]:
        """把数据库中的账号 Cookie 写入 Electron 账号分区。

        账号分区 ``persist:<account_id>`` 只在扫码/账密登录时写入一次，
        之后数据库 Cookie 续期不会回灌到分区，导致分区登录态先于数据库过期。
        """
        from common.utils.xianyu_utils import trans_cookies

        cookies = [
            {"name": name, "value": value, "domain": ".goofish.com", "path": "/"}
            for name, value in trans_cookies(cookie or "").items()
            if name
        ]
        if not cookies:
            return {"account_id": account_id, "applied": 0}
        return await self._request("cookies", {"account_id": account_id, "cookies": cookies})

    async def call_mtop(
        self,
        account_id: str,
        api: str,
        data: dict[str, Any] | None = None,
        *,
        version: str = "1.0",
        show: bool = False,
    ) -> dict[str, Any]:
        """在账号页面里调用闲鱼官方 mtop 接口。

        页面自带 ``lib.mtop``（含登录态与签名），直接调用不依赖页面 DOM 结构，
        比模拟填表稳定。
        """
        return await self._request(
            "mtop",
            {
                "account_id": account_id,
                "api": api,
                "data": data or {},
                "version": version,
                "show": show,
            },
            request_timeout=60.0,
        )

    async def update_product(
        self,
        account_id: str,
        product_id: str,
        *,
        price: float | None = None,
        original_price: float | None = None,
        stock: int | None = None,
        sku_items: list[dict[str, Any]] | None = None,
        contact_card: bool | None = None,
        authorize_id: str | None = None,
        show: bool = True,
    ) -> dict[str, Any]:
        return await self._request(
            "product-update",
            {
                "account_id": account_id,
                "product_id": product_id,
                "price": price,
                "original_price": original_price,
                "stock": stock,
                "sku_items": sku_items,
                "contact_card": contact_card,
                "show": show,
            },
        )

    async def iter_im_frames(
        self,
        account_id: str,
        *,
        show: bool = True,
    ) -> AsyncIterator[str | None]:
        if not self.available:
            raise AccountBrowserContextError("Electron 账号浏览器上下文未启动")

        timeout = httpx.Timeout(connect=20.0, read=None, write=20.0, pool=20.0)
        try:
            # trust_env=False：本机回环请求不得走系统代理，否则会超时。
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                async with client.stream(
                    "GET",
                    f"{self._base_url}/im-events",
                    params={"account_id": account_id, "show": "true" if show else "false"},
                    headers={"X-Xianyu-Account-Bridge": self._token},
                ) as response:
                    if response.status_code >= 400:
                        # 把 bridge 的错误正文带出来：只报 "400 Bad Request" 无法判断
                        # 是「未登录」「正在初始化」还是调试器冲突。
                        await response.aread()
                        detail = response.text.strip()[:300] or "无正文"
                        raise AccountBrowserContextError(
                            f"账号浏览器 IM 事件流失败({response.status_code}): {detail}"
                        )
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if event.get("event") == "ready":
                            yield None
                            continue
                        payload = event.get("payload") if event.get("event") == "frame" else None
                        if isinstance(payload, str):
                            yield payload
        except httpx.HTTPError as exc:
            raise AccountBrowserContextError(f"账号浏览器 IM 事件流失败: {exc}") from exc

    async def send_im_frame(self, account_id: str, payload: str) -> dict[str, Any]:
        return await self._request("im-send", {"account_id": account_id, "payload": payload})

    async def _request(
        self,
        action: str,
        payload: dict[str, Any],
        *,
        request_timeout: float = 20.0,
    ) -> dict[str, Any]:
        if not self.available:
            raise AccountBrowserContextError("Electron 账号浏览器上下文未启动")

        try:
            # trust_env=False：本机回环请求不得走系统代理，否则会超时。
            async with httpx.AsyncClient(timeout=request_timeout, trust_env=False) as client:
                response = await client.post(
                    f"{self._base_url}/{action}",
                    json=payload,
                    headers={"X-Xianyu-Account-Bridge": self._token},
                )
                body = response.json()
                if response.is_error:
                    message = body.get("message") if isinstance(body, dict) else ""
                    raise AccountBrowserContextError(
                        str(message or f"账号浏览器上下文返回 HTTP {response.status_code}")
                    )
        except AccountBrowserContextError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise AccountBrowserContextError(f"账号浏览器上下文请求失败: {exc}") from exc

        if action == "mtop" and isinstance(body.get("data"), dict):
            data = body["data"]
            if isinstance(data.get("ret"), list) and data["ret"]:
                return data
        if not body.get("success"):
            # publish / product-update 这类「业务失败」把原因放在 data.message 里，
            # 只读顶层会丢掉真正的原因，只剩一句笼统的「请求被拒绝」。
            data = body.get("data")
            message = body.get("message")
            if not message and isinstance(data, dict):
                message = data.get("message")
            if action == "product-update":
                return {
                    "success": False,
                    **(data if isinstance(data, dict) else {}),
                    "message": message,
                }
            if action == "publish":
                return {
                    "success": False,
                    **(data if isinstance(data, dict) else {}),
                    "message": message or "账号浏览器上下文发布失败",
                }
            raise AccountBrowserContextError(str(message or "账号浏览器上下文请求被拒绝"))
        data = body.get("data")
        if not isinstance(data, dict):
            return {"success": True}
        return {"success": True, **data}


def get_electron_account_context() -> ElectronAccountContextClient:
    return ElectronAccountContextClient()
