from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.services.scheduled_task_control_service import (
    list_scheduled_tasks as list_tasks,
    trigger_scheduled_task as trigger_task,
    update_scheduled_task as update_task,
)
from common.models.user import User

router = APIRouter(prefix="/local-execution", tags=["本地执行控制"])


@router.get("/scheduled-tasks")
async def list_scheduled_tasks(
    _: User = Depends(deps.get_current_local_execution_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """获取本地定时任务列表。"""
    return await list_tasks(session)


@router.put("/scheduled-tasks/{task_code}")
async def update_scheduled_task(
    task_code: str,
    interval_seconds: int | None = None,
    enabled: bool | None = None,
    _: User = Depends(deps.get_current_local_execution_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """更新本地定时任务配置。"""
    return await update_task(session, task_code, interval_seconds, enabled)


@router.post("/scheduled-tasks/{task_code}/trigger")
async def trigger_scheduled_task(
    task_code: str,
    _: User = Depends(deps.get_current_local_execution_user),
) -> dict:
    """手动触发本地定时任务。"""
    return await trigger_task(task_code)
