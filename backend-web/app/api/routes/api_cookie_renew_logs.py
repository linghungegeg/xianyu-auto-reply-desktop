"""
接口续期Cookies日志路由模块

功能：
1. 提供接口续期Cookies批次列表查询接口（按日期范围、分页）
2. 提供接口续期Cookies批次详情查询接口（含批次汇总和该批次所有账号日志）
3. 提供清空10天前历史日志接口
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.services.scheduled_batch_log_service import ScheduledBatchLogService
from common.models.scheduled_api_cookie_renew_log import ScheduledApiCookieRenewLog
from common.models.user import User


router = APIRouter(tags=["接口续期Cookies日志"])


@router.get("/api-cookie-renew-batches")
async def list_api_cookie_renew_batches(
    start_date: str | None = Query(default=None, description="开始日期，格式：YYYY-MM-DD"),
    end_date: str | None = Query(default=None, description="结束日期，格式：YYYY-MM-DD"),
    page: int = Query(default=1, ge=1, description="页码"),
    page_size: int = Query(default=20, ge=1, le=100, description="每页数量"),
    _: User = Depends(deps.get_current_admin_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """获取接口续期Cookies批次列表。"""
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
    batches, total = await service.list_api_cookie_renew_batches(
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


@router.get("/api-cookie-renew-batches/{batch_id}")
async def get_api_cookie_renew_batch_detail(
    batch_id: str,
    _: User = Depends(deps.get_current_admin_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """获取接口续期Cookies批次详情。"""
    service = ScheduledBatchLogService(session)
    detail = await service.get_api_cookie_renew_batch_detail(batch_id)
    if detail is None:
        return {
            "success": False,
            "message": "批次不存在",
            "data": None,
        }
    return {"success": True, "data": detail}


@router.delete("/api-cookie-renew-logs/clear")
async def clear_api_cookie_renew_logs(
    _: User = Depends(deps.get_current_admin_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> dict:
    """清空10天前的接口续期Cookies日志（保留最近10天）。"""
    try:
        deleted_count = await ScheduledBatchLogService.clear_old_logs(
            session, ScheduledApiCookieRenewLog
        )
        logger.info(
            f"[接口续期Cookies日志] 已清空 {deleted_count} 条 10 天前的日志"
        )
        return {
            "success": True,
            "message": f"已清空 {deleted_count} 条 10 天前的接口续期Cookies日志",
            "data": {"deleted_count": deleted_count},
        }
    except Exception as exc:
        await session.rollback()
        logger.error(f"[接口续期Cookies日志] 清空日志失败: {exc}")
        return {
            "success": False,
            "message": f"清空失败：{exc}",
            "data": None,
        }
