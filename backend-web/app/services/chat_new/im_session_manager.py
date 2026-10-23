"""
IM会话管理器

功能：
1. 管理多账号的GoofishImClient实例（单例模式）
2. 根据account_id获取或创建IM客户端连接
3. 断开指定账号连接
4. 从数据库获取账号Cookie
5. 管理前端WebSocket客户端，将IM推送消息转发给前端
"""
import asyncio
import json
from typing import Any, Callable, Dict, List, Optional, Set

from loguru import logger
from sqlalchemy import select
from starlette.websockets import WebSocket

from common.db.session import async_session_maker
from common.models import XYAccount
from common.utils.xianyu_utils import trans_cookies

from app.services.websocket_client import websocket_client


class MainImClientProxy:
    """主 WebSocket IM 连接的 backend 代理，不在 backend 进程建立第二条 Goofish 连接。"""

    def __init__(self, account_id: str, cookies_str: str, connected: bool):
        self.account_id = account_id
        self.cookies_str = cookies_str
        self.cookies = trans_cookies(cookies_str)
        self.myid = self.cookies.get("unb", "")
        self._connected = connected

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def disconnect(self):
        self._connected = False

    async def get_conversations(self, start_timestamp=None, limit=20):
        response = await websocket_client.get_chat_conversations(
            self.account_id, start_timestamp, limit
        )
        return response.get("data", {}) if response.get("success") else {"reason": response.get("message", "主 IM 请求失败")}

    async def get_messages(self, cid, start_timestamp=None, limit=20):
        response = await websocket_client.get_chat_messages(
            self.account_id, cid, start_timestamp, limit
        )
        return response.get("data", {}) if response.get("success") else {"reason": response.get("message", "主 IM 请求失败")}

    async def send_text_message(self, cid, to_user_id, text):
        response = await websocket_client.send_message(
            self.account_id, cid, text, "text", to_user_id=to_user_id
        )
        if not response.get("success"):
            raise RuntimeError(response.get("message", "主 IM 发送失败"))
        return response.get("data", {})

    async def send_image_message(self, cid, to_user_id, image_url, width=800, height=600):
        response = await websocket_client.send_chat_image(
            self.account_id, cid, to_user_id, image_url, width, height
        )
        if not response.get("success"):
            raise RuntimeError(response.get("message", "主 IM 图片发送失败"))
        return response.get("data", {})

    async def recall_message(self, message_id):
        response = await websocket_client.recall_chat_message(self.account_id, message_id)
        if not response.get("success"):
            raise RuntimeError(response.get("message", "主 IM 撤回失败"))
        return response.get("data", {})


class ImSessionManager:
    """IM会话管理器（单例），管理多账号的IM WebSocket客户端"""

    _instance: Optional["ImSessionManager"] = None

    def __init__(self):
        # account_id -> 主 WebSocket 代理
        self.clients: Dict[str, MainImClientProxy] = {}
        self._lock = asyncio.Lock()
        # 前端 WebSocket 客户端: account_id -> Set[WebSocket]
        self._ws_clients: Dict[str, Set[WebSocket]] = {}

    @classmethod
    def get_instance(cls) -> "ImSessionManager":
        """获取单例实例"""
        if cls._instance is None:
            cls._instance = ImSessionManager()
        return cls._instance

    async def get_or_connect(self, account_id: str) -> MainImClientProxy:
        """
        获取已连接的客户端，或新建连接

        Args:
            account_id: 账号ID

        Returns:
            主 WebSocket IM 代理

        Raises:
            ValueError: 账号不存在或Cookie为空
            Exception: 连接失败
        """
        async with self._lock:
            # 已有连接且仍在线，直接返回
            if account_id in self.clients:
                client = self.clients[account_id]
                if client.is_connected:
                    account_context = await self._get_account_context(account_id)
                    status_response = await websocket_client.get_account_status(account_id)
                    status_data = status_response.get("data", {}) if isinstance(status_response, dict) else {}
                    if (
                        account_context
                        and client.cookies_str == account_context[1]
                        and status_response.get("success")
                        and status_data.get("is_connected")
                    ):
                        return client
                    logger.info(f"【{account_id}】检测到数据库Cookie变化，重建聊天IM会话")
                    await client.disconnect()
                    del self.clients[account_id]
                # 已断开，清理后重建
                elif account_id in self.clients:
                    await client.disconnect()
                    del self.clients[account_id]

            # 本地客户端模式：尝试按需启动 Electron 账号上下文 IM 连接
            from common.services.electron_account_context import get_electron_account_context

            electron_context = get_electron_account_context()
            if electron_context.available:
                account_context = await self._get_account_context(account_id)
                status_response = await websocket_client.get_account_status(account_id)
                status_data = status_response.get("data", {}) if isinstance(status_response, dict) else {}
                if not status_response.get("success") or not status_data.get("is_connected"):
                    if account_context:
                        await electron_context.sync_cookies(account_id, account_context[1])
                    start_response = await websocket_client.start_account_websocket(account_id)
                    if not start_response.get("success"):
                        raise RuntimeError(start_response.get("message") or "账号连接未能启动")
                    status_response = await websocket_client.get_account_status(account_id)
                    status_data = status_response.get("data", {}) if isinstance(status_response, dict) else {}
                ready_deadline = asyncio.get_running_loop().time() + 30.0  # 增加到 30 秒
                while (
                    (not status_response.get("success") or not status_data.get("is_connected"))
                    and asyncio.get_running_loop().time() < ready_deadline
                ):
                    await asyncio.sleep(0.2)
                    status_response = await websocket_client.get_account_status(account_id)
                    status_data = status_response.get("data", {}) if isinstance(status_response, dict) else {}

                if status_response.get("success") and status_data.get("is_connected"):
                    # 带上数据库 Cookie：IM 收发走页面 WebSocket 不需要它，
                    # 但图片要先上传闲鱼 CDN，缺 Cookie 会被判为失效。
                    client = MainImClientProxy(
                        account_id,
                        account_context[1] if account_context else "",
                        True,
                    )
                    self.clients[account_id] = client
                    logger.info(f"【{account_id}】Electron IM 连接已建立")
                    return client
                raise RuntimeError(f"【{account_id}】Electron IM 连接超时未就绪")

            # 服务端模式：从数据库获取账号行 ID 和 Cookie，供滑块成功后精准持久化。
            account_context = await self._get_account_context(account_id)
            if not account_context:
                raise ValueError(f"账号Cookie为空: {account_id}")
            account_row_id, cookies_str = account_context

            status_response = await websocket_client.get_account_status(account_id)
            status_data = status_response.get("data", {}) if isinstance(status_response, dict) else {}
            ready_deadline = asyncio.get_running_loop().time() + 15.0
            while (
                (not status_response.get("success") or not status_data.get("is_connected"))
                and asyncio.get_running_loop().time() < ready_deadline
            ):
                await asyncio.sleep(0.2)
                status_response = await websocket_client.get_account_status(account_id)
                status_data = status_response.get("data", {}) if isinstance(status_response, dict) else {}
            if not status_response.get("success") or not status_data.get("is_connected"):
                raise Exception(f"主 IM 未连接: {account_id}")

            client = MainImClientProxy(account_id, cookies_str, connected=True)

            self.clients[account_id] = client
            # 连接成功后，如果有前端WS客户端在等待，挂载推送回调
            await self._setup_push_callback_after_connect(account_id, client)
            return client

    async def disconnect(self, account_id: str):
        """
        断开指定账号的IM连接

        Args:
            account_id: 账号ID
        """
        async with self._lock:
            client = self.clients.pop(account_id, None)
            if client:
                await client.disconnect()
                logger.info(f"【{account_id}】IM会话已断开并移除")

    async def disconnect_all(self):
        """断开所有连接"""
        async with self._lock:
            for account_id, client in list(self.clients.items()):
                try:
                    await client.disconnect()
                except Exception as e:
                    logger.warning(f"【{account_id}】断开连接异常: {e}")
            self.clients.clear()
            logger.info("所有IM会话已断开")

    def get_connected_account_ids(self) -> list:
        """获取所有已连接的账号ID列表"""
        return [
            aid for aid, client in self.clients.items()
            if client.is_connected
        ]

    # ==================== 前端 WebSocket 客户端管理 ====================

    async def register_ws_client(self, account_id: str, ws: WebSocket):
        """
        注册前端 WebSocket 客户端，同时在 IM 客户端上挂载推送回调

        Args:
            account_id: 账号ID
            ws: 前端 WebSocket 连接
        """
        if account_id not in self._ws_clients:
            self._ws_clients[account_id] = set()
        self._ws_clients[account_id].add(ws)
        logger.info(f"【{account_id}】前端WebSocket客户端已注册，当前连接数: {len(self._ws_clients[account_id])}")

        # 主 WebSocket 通过内部推送接口转发消息，无需 backend 建立 IM 回调。

    async def unregister_ws_client(self, account_id: str, ws: WebSocket):
        """
        注销前端 WebSocket 客户端

        Args:
            account_id: 账号ID
            ws: 前端 WebSocket 连接
        """
        clients = self._ws_clients.get(account_id)
        if clients:
            clients.discard(ws)
            if not clients:
                del self._ws_clients[account_id]
        logger.info(
            f"【{account_id}】前端WebSocket客户端已注销，"
            f"剩余连接数: {len(self._ws_clients.get(account_id, set()))}"
        )

    def _ensure_push_callback(self, account_id: str, client: MainImClientProxy):
        """确保 IM 客户端上已挂载推送回调（避免重复注册）"""
        # 用属性标记是否已挂载
        if getattr(client, "_push_cb_registered", False):
            return

        async def _forward_to_frontend(parsed_msg: dict):
            """将解析后的推送消息转发给所有前端 WebSocket 客户端"""
            ws_set = self._ws_clients.get(account_id)
            if not ws_set:
                return
            payload = json.dumps(parsed_msg, ensure_ascii=False)
            dead: List[WebSocket] = []
            for ws in ws_set:
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.append(ws)
            # 清理已断开的连接
            for ws in dead:
                ws_set.discard(ws)
            if not ws_set and account_id in self._ws_clients:
                del self._ws_clients[account_id]

        return None

    async def forward_push(self, account_id: str, parsed_message: dict) -> None:
        """转发主 WebSocket 推送到当前 backend 前端订阅者。"""
        ws_set = self._ws_clients.get(account_id)
        if not ws_set:
            return
        payload = json.dumps(parsed_message, ensure_ascii=False)
        dead: List[WebSocket] = []
        for ws in ws_set:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            ws_set.discard(ws)
        if not ws_set:
            self._ws_clients.pop(account_id, None)

    async def _setup_push_callback_after_connect(
        self, account_id: str, client: MainImClientProxy
    ):
        """主 WebSocket 负责推送，代理无需注册独立回调。"""
        return None

    async def _get_account_context(self, account_id: str) -> tuple[int, str] | None:
        """
        从数据库获取账号行 ID 和 Cookie。

        Args:
            account_id: 账号ID

        Returns:
            ``(账号行ID, Cookie字符串)``，账号不存在或 Cookie 为空时返回 ``None``。
        """
        try:
            async with async_session_maker() as db:
                result = await db.execute(
                    select(XYAccount).where(
                        XYAccount.account_id == account_id
                    )
                )
                account = result.scalar_one_or_none()

                if not account:
                    logger.error(
                        f"【{account_id}】数据库中未找到账号"
                    )
                    return None

                if not account.cookie:
                    logger.error(
                        f"【{account_id}】账号Cookie为空"
                    )
                    return None

                return int(account.id), account.cookie

        except Exception as e:
            logger.error(f"【{account_id}】获取账号Cookie失败: {e}")
            return None


def get_im_session_manager() -> ImSessionManager:
    """获取IM会话管理器单例的快捷方法"""
    return ImSessionManager.get_instance()
