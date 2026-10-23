"""
飞书长连接启动引导

从通知渠道表里找出配置了飞书应用凭证的渠道，启动长连接接收指令。

为什么需要单独一层：
- 长连接是**按飞书应用（app_id）**维度的，不是按渠道。同一应用配了多个渠道
  时只应建一条连接，故这里按 app_id 去重。
- 启动失败不能影响后端其它功能，因此异常只记日志。

配置要求（通知渠道 config）：
    app_id / app_secret  必填，用于长连接
    receive_id 等为主动推送所需，长连接不需要
"""
from __future__ import annotations

import asyncio
import concurrent.futures

from loguru import logger
from sqlalchemy import select

from common.db.session import async_session_maker
from common.models.notification_channel import NotificationChannel
from common.services.feishu_bot_service import is_listener_running, start_event_listener


async def start_configured_listeners() -> int:
    """启动所有已配置的飞书应用长连接，返回启动数量。"""
    from common.services.feishu_command_handler import handle_command

    async with async_session_maker() as session:
        result = await session.execute(
            select(NotificationChannel).where(
                NotificationChannel.channel_type.in_(["feishu", "lark"]),
                NotificationChannel.enabled.is_(True),
            )
        )
        channels = list(result.scalars().all())

    started = 0
    seen_apps: set[str] = set()
    for channel in channels:
        config = channel.config_payload if isinstance(channel.config_payload, dict) else {}
        app_id = str(config.get("app_id") or "").strip()
        app_secret = str(config.get("app_secret") or "").strip()
        if not (app_id and app_secret):
            # 只配了 webhook 的渠道：仅单向推送，无需长连接
            continue
        if app_id in seen_apps:
            continue
        seen_apps.add(app_id)

        if is_listener_running(app_id):
            started += 1
            continue

        # 只允许「渠道配置里指定的接收者」发指令：机器人所在的飞书应用可能
        # 被同组织其他人加到会话里，而指令包含下架/改价/上架等写操作，
        # 且会按发送者查系统数据（本地单用户场景下回退到唯一用户）。
        # 未配置 receive_id 时不过滤（保持既有行为，避免把功能锁死）。
        allowed_sender = str(config.get("receive_id") or "").strip()
        if allowed_sender:
            logger.info(f"飞书指令仅接受配置的接收者：{allowed_sender[:12]}…")
        else:
            logger.warning("飞书渠道未配置 receive_id，指令不限制发送者（建议配置以限制操作权限）")

        ok = await asyncio.to_thread(
            start_event_listener,
            app_id,
            app_secret,
            _make_sync_handler(handle_command, allowed_sender=allowed_sender),
        )
        if ok:
            started += 1
            logger.info(f"飞书指令长连接已启动：渠道「{channel.name}」")

    if started:
        logger.info(f"飞书长连接就绪，共 {started} 个应用")
    return started


def _make_sync_handler(handle_command, *, allowed_sender: str = ""):
    """把异步指令处理器包装成长连接线程可调用的同步函数。

    关键约束：SDK 的消息回调跑在**它自己的事件循环线程**里（该 loop 正在运行），
    因此回调内**不能**调用 asyncio.run()（会报「asyncio.run() cannot be called
    from a running event loop」），也不能直接 await。

    做法：把查询放到一个**独立线程**里执行（该线程没有运行中的 loop），
    用 asyncio.run 在那里跑；主回调线程同步等待结果。
    这样既不影响 SDK 的 loop，也能安全访问异步数据库。

    Args:
        allowed_sender: 允许发指令的 open_id；为空表示不限制。
    """

    def handler(sender_id: str, text: str) -> str | None:
        if allowed_sender and sender_id != allowed_sender:
            logger.warning(f"忽略非授权发送者的飞书指令（sender={str(sender_id)[:12]}…）")
            return "无权限：本机器人只接受已配置接收者的指令。"

        async def run() -> str | None:
            from common.db.session import async_session_maker

            async with async_session_maker() as session:
                return await handle_command(session, sender_id, text)

        try:
            # 每次调用起一个短命线程：避免与 SDK loop 冲突，也避免跨线程复用 loop
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(lambda: asyncio.run(run()))
                return future.result(timeout=60)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"飞书指令处理异常：{exc}")
            return f"处理指令时出错：{exc}"

    return handler
