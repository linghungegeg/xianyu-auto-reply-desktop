from __future__ import annotations

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.http_client import get_http_client
from common.models.scheduled_task import ScheduledTask
from common.utils.time_utils import safe_isoformat


async def list_scheduled_tasks(session: AsyncSession) -> dict:
    try:
        stmt = select(ScheduledTask).order_by(ScheduledTask.id)
        result = await session.execute(stmt)
        tasks = result.scalars().all()

        return {
            "success": True,
            "message": "查询成功",
            "data": [
                {
                    "id": task.id,
                    "task_code": task.task_code,
                    "task_name": task.task_name,
                    "interval_seconds": task.interval_seconds,
                    "enabled": task.enabled,
                    "description": task.description,
                    "created_at": safe_isoformat(task.created_at),
                    "updated_at": safe_isoformat(task.updated_at),
                }
                for task in tasks
            ],
        }
    except Exception as exc:
        logger.error(f"[定时任务配置] 查询任务配置失败: {exc}")
        return {
            "success": False,
            "message": f"查询任务配置失败: {str(exc)}",
            "data": None,
        }


async def update_scheduled_task(
    session: AsyncSession,
    task_code: str,
    interval_seconds: int | None,
    enabled: bool | None,
) -> dict:
    settings = get_settings()

    try:
        stmt = select(ScheduledTask).where(ScheduledTask.task_code == task_code)
        result = await session.execute(stmt)
        task = result.scalar_one_or_none()

        if not task:
            return {
                "success": False,
                "message": f"任务不存在: {task_code}",
                "data": None,
            }

        if interval_seconds is not None:
            if interval_seconds < 1:
                return {
                    "success": False,
                    "message": "执行间隔不能小于1秒",
                    "data": None,
                }
            task.interval_seconds = interval_seconds

        if enabled is not None:
            task.enabled = enabled

        await session.commit()
        await session.refresh(task)

        logger.info(
            f"[定时任务配置] 任务配置已更新: {task_code}, "
            f"间隔={task.interval_seconds}秒, 启用={task.enabled}"
        )

        reload_success = False
        try:
            http_client = get_http_client()
            url = f"{settings.scheduler_service_url}/internal/tasks/reload"
            response = await http_client.post(url)
            if response.get("success"):
                reload_success = True
                logger.info(f"[定时任务配置] 已通知Scheduler服务重新加载配置: {task_code}")
            else:
                logger.warning(f"[定时任务配置] 通知Scheduler服务失败: {response.get('message')}")
        except Exception as exc:
            logger.error(f"[定时任务配置] 通知Scheduler服务异常: {exc}")

        return {
            "success": True,
            "message": "更新成功" + ("，已通知调度器刷新配置" if reload_success else ""),
            "data": {
                "id": task.id,
                "task_code": task.task_code,
                "task_name": task.task_name,
                "interval_seconds": task.interval_seconds,
                "enabled": task.enabled,
                "description": task.description,
            },
        }
    except Exception as exc:
        logger.error(f"[定时任务配置] 更新任务配置失败: {exc}")
        await session.rollback()
        return {
            "success": False,
            "message": f"更新任务配置失败: {str(exc)}",
            "data": None,
        }


async def trigger_scheduled_task(task_code: str) -> dict:
    settings = get_settings()

    try:
        http_client = get_http_client()
        url = f"{settings.scheduler_service_url}/internal/tasks/{task_code}/trigger"
        response = await http_client.post(url)

        if response.get("success"):
            logger.info(f"[定时任务] 手动触发任务成功: {task_code}")
            return {
                "success": True,
                "message": response.get("message", f"任务 {task_code} 已触发执行"),
            }
        return {
            "success": False,
            "message": response.get("message", "触发任务失败"),
        }
    except Exception as exc:
        logger.error(f"[定时任务] 手动触发任务异常: {exc}")
        return {
            "success": False,
            "message": f"触发任务失败: {str(exc)}",
        }
