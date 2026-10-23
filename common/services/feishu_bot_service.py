"""
飞书应用机器人服务

与现有「飞书自定义机器人（webhook）」的区别：
- webhook 机器人：只能单向推送，无法接收消息。
- 应用机器人（本模块）：既能**主动推送**（无限量、无窗口限制），
  又能通过**长连接**接收用户消息（无需公网 IP、无需回调地址）。

用途：
1. 主动推送：订单成交、商品上架、账号异常、监控命中、任务失败等
2. 双向交互：在飞书里发指令查询数据（订单/账号/监控商品）

配置（渠道 config）：
    app_id     飞书应用 App ID
    app_secret 飞书应用 App Secret
    receive_id 默认接收者（open_id / user_id / email / chat_id 均可）
    receive_id_type 接收者类型，默认 open_id

注意：长连接全局只需一个实例（按 app_id 去重），多个渠道共用同一个应用时
不会重复建连。
"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Callable, Optional

from loguru import logger

# 长连接实例缓存：app_id -> 运行状态，避免同一应用重复建连
_active_clients: dict[str, dict[str, Any]] = {}
_client_lock = threading.Lock()


class FeishuBotError(RuntimeError):
    """飞书应用机器人调用失败。"""


def _load_sdk():
    """延迟导入 SDK：未安装时给出明确提示，而不是让整个服务起不来。"""
    try:
        import lark_oapi as lark
        from lark_oapi.api.im.v1 import (
            CreateMessageRequest,
            CreateMessageRequestBody,
        )
    except ImportError as exc:  # noqa: BLE001
        raise FeishuBotError(
            "飞书 SDK 未安装，请执行 pip install lark-oapi"
        ) from exc
    return lark, CreateMessageRequest, CreateMessageRequestBody


class FeishuBotClient:
    """飞书应用机器人客户端（主动推送）。"""

    def __init__(self, app_id: str, app_secret: str) -> None:
        if not app_id or not app_secret:
            raise FeishuBotError("飞书应用缺少 app_id 或 app_secret")
        self.app_id = app_id
        self.app_secret = app_secret
        lark, _, _ = _load_sdk()
        self._client = (
            lark.Client.builder()
            .app_id(app_id)
            .app_secret(app_secret)
            .log_level(lark.LogLevel.WARNING)
            .build()
        )

    def send_text(
        self,
        receive_id: str,
        text: str,
        *,
        receive_id_type: str = "open_id",
    ) -> bool:
        """主动发送文本消息，返回是否成功。

        这是应用机器人的核心能力：**无需用户先发消息**，
        随时可推（与微信 ClawBot 的被动应答模型根本不同）。
        """
        _, CreateMessageRequest, CreateMessageRequestBody = _load_sdk()

        body = (
            CreateMessageRequestBody.builder()
            .receive_id(receive_id)
            .msg_type("text")
            .content(json.dumps({"text": text}, ensure_ascii=False))
            .build()
        )
        request = (
            CreateMessageRequest.builder()
            .receive_id_type(receive_id_type)
            .request_body(body)
            .build()
        )
        response = self._client.im.v1.message.create(request)
        if not response.success():
        # 失败时带上飞书返回的 code/msg，便于定位（如权限不足、ID 类型不匹配）
            logger.warning(
                f"飞书推送失败: code={response.code} msg={response.msg} "
                f"log_id={getattr(response, 'log_id', '')}"
            )
            return False
        return True


def build_client_from_config(config: dict[str, Any]) -> FeishuBotClient:
    """从渠道配置构造客户端。"""
    return FeishuBotClient(
        str(config.get("app_id") or "").strip(),
        str(config.get("app_secret") or "").strip(),
    )


async def send_feishu_app_message(config_data: dict[str, Any], message: str) -> bool:
    """通知体系入口：用应用机器人推送一条文本。

    与 `send_feishu_notification`（webhook 版）并存：
    配置里有 app_id/app_secret 时走应用机器人，否则调用方应回退 webhook。
    """
    app_id = str(config_data.get("app_id") or "").strip()
    app_secret = str(config_data.get("app_secret") or "").strip()
    receive_id = str(config_data.get("receive_id") or "").strip()
    receive_id_type = str(config_data.get("receive_id_type") or "open_id").strip()

    if not (app_id and app_secret):
        raise FeishuBotError("飞书应用机器人缺少 app_id/app_secret")
    if not receive_id:
        raise FeishuBotError("飞书应用机器人缺少接收者（receive_id）")

    try:
        # SDK 是同步的，放线程池避免阻塞事件循环
        client = await asyncio.to_thread(build_client_from_config, config_data)
        return await asyncio.to_thread(client.send_text, receive_id, message, receive_id_type=receive_id_type)
    except FeishuBotError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise FeishuBotError(f"飞书推送异常：{exc}") from exc


def start_event_listener(
    app_id: str,
    app_secret: str,
    on_message: Callable[[str, str], Optional[str]],
) -> bool:
    """启动长连接接收消息（幂等：同一 app_id 只启动一次）。

    Args:
        app_id / app_secret: 飞书应用凭证
        on_message: 收到消息时的回调，签名 (sender_id, text) -> 回复文本（None 表示不回复）

    Returns:
        是否成功启动（已在运行也返回 True）。

    说明：长连接跑在独立线程里（SDK 的 ws.Client 是阻塞式），
    收到消息后调用回调并把返回值作为回复发回。
    """
    with _client_lock:
        if app_id in _active_clients:
            return True

    try:
        import lark_oapi as lark
        from lark_oapi.api.im.v1 import P2ImMessageReceiveV1
    except ImportError as exc:  # noqa: BLE001
        logger.warning(f"飞书 SDK 不可用，无法启动长连接：{exc}")
        return False

    # 标记为启动中，防止并发重复建连
    with _client_lock:
        _active_clients[app_id] = {"status": "starting"}
    listener_holder: dict[str, Any] = {}

    def handle_message(data: P2ImMessageReceiveV1) -> None:
        """收到飞书消息：解析文本 -> 调回调 -> 回复。"""
        try:
            event = data.event
            message = event.message
            sender = event.sender

            sender_id = _extract_sender_id(sender)
            if not sender_id:
                return

            # 忽略机器人自己发的消息：否则「主动推送」会被当成用户消息，
            # 触发回复 -> 又收到自己的消息 -> 无限循环。
            sender_type = getattr(sender, "sender_type", "") if sender else ""
            if str(sender_type).lower() == "app":
                return

            # 只处理文本消息，其他类型（图片/文件）提示不支持
            msg_type = getattr(message, "message_type", "")
            if msg_type != "text":
                reply = "目前只支持文本指令，请直接输入文字（如：帮助）"
            else:
                content = getattr(message, "content", "") or "{}"
                try:
                    text = str(json.loads(content).get("text") or "").strip()
                except (ValueError, TypeError):
                    text = ""
                reply = on_message(sender_id, text)

            if reply:
                listener_holder["client"].send_text(sender_id, reply)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"处理飞书消息异常：{exc}")

    try:
        client = FeishuBotClient(app_id, app_secret)
        listener_holder["client"] = client

        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(handle_message)
            .build()
        )
        ws_client = lark.ws.Client(
            app_id,
            app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.WARNING,
        )
    except Exception as exc:  # noqa: BLE001
        with _client_lock:
            _active_clients.pop(app_id, None)
        logger.warning(f"飞书长连接初始化失败：{exc}")
        return False

    def run_listener() -> None:
        try:
            # SDK 的 ws.Client 使用**模块级全局 event loop**
            # （lark_oapi/ws/client.py 里的 `loop = asyncio.new_event_loop()`），
            # 而它的 start() 内部用 loop.run_until_complete 驱动连接。
            # 后端主进程已有运行中的 loop，直接调用会报
            # 「This event loop is already running」。
            # 因此这里把 SDK 的全局 loop 换成本线程专属的新 loop：
            # 该线程独占它，不会与主进程的事件循环冲突。
            import lark_oapi.ws.client as ws_client_module

            new_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(new_loop)
            ws_client_module.loop = new_loop

            logger.info(f"飞书长连接已启动（app_id={app_id[:8]}...）")
            ws_client.start()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"飞书长连接异常退出：{exc}")
        finally:
            with _client_lock:
                _active_clients.pop(app_id, None)

    thread = threading.Thread(target=run_listener, name=f"feishu-ws-{app_id[:8]}", daemon=True)
    thread.start()

    with _client_lock:
        _active_clients[app_id] = {"status": "running", "thread": thread}
    return True


def _extract_sender_id(sender: Any) -> Optional[str]:
    """从事件里取发送者 open_id（回复时用它作为 receive_id）。"""
    if sender is None:
        return None
    sender_id = getattr(sender, "sender_id", None)
    if sender_id is None:
        return None
    return getattr(sender_id, "open_id", None)


def is_listener_running(app_id: str) -> bool:
    with _client_lock:
        info = _active_clients.get(app_id)
        return bool(info and info.get("status") == "running")


def stop_all_listeners() -> None:
    """停止所有长连接（进程退出时调用）。

    注意：SDK 的 ws.Client 没有公开的 stop 方法，且线程是 daemon，
    进程退出会自动结束，这里只清理状态缓存。
    """
    with _client_lock:
        _active_clients.clear()
