"""商品定时发布任务适配器。"""
from __future__ import annotations

from loguru import logger

from common.db.session import async_session_maker
from common.services.scheduled_publish_service import ScheduledPublishService


class ScheduledPublishTaskService:
    """复用主调度循环执行到期发布任务。"""

    async def execute(self) -> None:
        async with async_session_maker() as session:
            results = await ScheduledPublishService(session).execute_due()
        if results:
            logger.info("[定时发布] 本轮执行 {} 个任务", len(results))


scheduled_publish_task_service = ScheduledPublishTaskService()
