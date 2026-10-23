"""
COOKIES刷新日志路由模块

功能：
1. 提供COOKIES刷新批次列表查询接口
2. 提供COOKIES刷新批次详情查询接口
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.services.scheduled_batch_log_service import ScheduledBatchLogService
from common.models.user import User


router = APIRouter(tags=["COOKIES刷新日志"])


@router.get("/cookies-refresh-batches")
async def list_cookies_refresh_batches(
    start_date: str | None = Query(default=None, description="开始日期，格式：YYYY-MM-DD"),
    end_date: str | None = Query(default=None, description="结束日期，格式：YYYY-MM-DD"),
    page: int = Query(default=1, ge=1, description="页码"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页数量"),
    _: User = Depends(deps.get_current_admin_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """获取COOKIES刷新执行批次列表。"""
    if start_date:
        try:
            datetime.strptime(start_date, "%Y-%m-%d")
        except ValueError:
            return {
                "success": False,
                "message": "开始日期格式错误，应为 YYYY-MM-DD",
                "data": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "total_pages": 0,
            }

    if end_date:
        try:
            datetime.strptime(end_date, "%Y-%m-%d")
        except ValueError:
            return {
                "success": False,
                "message": "结束日期格式错误，应为 YYYY-MM-DD",
                "data": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "total_pages": 0,
            }

    service = ScheduledBatchLogService(session)
    batches, total = await service.list_cookies_refresh_batches(
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
    )

    return {
        "success": True,
        "data": batches,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if total > 0 else 0,
    }


@router.get("/cookies-refresh-batches/{batch_id}")
async def get_cookies_refresh_batch_detail(
    batch_id: str,
    _: User = Depends(deps.get_current_admin_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """获取COOKIES刷新批次详情。"""
    service = ScheduledBatchLogService(session)
    detail = await service.get_cookies_refresh_batch_detail(batch_id)
    if detail is None:
        return {
            "success": False,
            "message": "批次不存在",
            "data": None,
        }
    return {"success": True, "data": detail}
