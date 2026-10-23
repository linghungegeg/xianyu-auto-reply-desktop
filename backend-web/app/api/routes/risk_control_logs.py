"""
 风控日志查询路由。

 提供普通登录用户可访问的风控日志分页查询能力。
 管理员可查看全部数据，普通用户仅可查看自己的账号数据。
 """

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.services.risk_control_log_service import RiskControlLogService
from app.services.system_setting_service import SystemSettingService
from common.models.risk_control_log import XYRiskControlLog
from common.models.user import User
from common.schemas.common import ApiResponse
from common.utils.auth_scope import resolve_owner_scope

router = APIRouter(tags=["风控日志"])
LOCAL_SLIDER_DISABLED_KEY = "captcha.local_slider_disabled"


def _cloud_admin_strategy_blocked_response() -> dict | None:
    if os.environ.get("CLOUD_ADMIN_MODE", "").strip().lower() == "true":
        return {
            "success": False,
            "code": 403,
            "message": "云端Admin不配置桌面端滑块执行策略",
            "data": None,
        }
    return None


class LocalSliderConfigUpdate(BaseModel):
    """本机滑块处理开关更新参数。"""

    enabled: bool


@router.get("/risk-control-logs")
async def list_risk_logs(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    cookie_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    processing_status: str | None = None,
    call_type: str | None = None,
    call_user: str | None = None,
    current_user: User = Depends(deps.get_current_active_user),
    risk_log_service: RiskControlLogService = Depends(deps.get_risk_log_service),
) -> dict:
    """分页查询风控日志，普通用户只返回自己的数据，管理员返回全部数据。"""
    try:
        owner_id, _ = resolve_owner_scope(current_user)
        items, total = await risk_log_service.list_logs(
            owner_id=owner_id,
            account_identifier=cookie_id,
            start_date=start_date,
            end_date=end_date,
            processing_status=processing_status,
            call_type=call_type,
            call_user=call_user,
            limit=limit,
            offset=offset,
        )
        return {"success": True, "data": items, "total": total, "limit": limit, "offset": offset}
    except Exception as exc:
        return {"success": False, "message": f"加载风控日志失败: {str(exc)}", "data": [], "total": 0, "limit": limit, "offset": offset}


@router.get("/risk-control-logs/today-success-rate")
async def get_today_success_rate(
    current_user: User = Depends(deps.get_current_active_user),
    risk_log_service: RiskControlLogService = Depends(deps.get_risk_log_service),
) -> dict:
    """查询当日（北京时间）风控处理成功率，普通用户只统计自己的数据，管理员统计全部数据。"""
    try:
        owner_id, _ = resolve_owner_scope(current_user)
        data = await risk_log_service.get_today_success_rate(owner_id=owner_id)
        return {"success": True, "data": data}
    except Exception as exc:
        return {"success": False, "message": f"加载当日成功率失败: {str(exc)}", "data": None}


@router.delete("/risk-control-logs", response_model=ApiResponse)
async def clear_risk_logs(
    cookie_id: str | None = None,
    processing_status: str | None = Query(default=None, description="可选：仅清空指定处理状态的日志，如 processing"),
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> ApiResponse:
    """清空当前用户范围内的风控日志；管理员可清空全部。"""
    valid_statuses = {"success", "failed", "processing", "cancelled"}
    if processing_status and processing_status not in valid_statuses:
        return ApiResponse(success=False, message=f"无效的处理状态: {processing_status}")

    owner_id, _ = resolve_owner_scope(current_user)
    try:
        stmt = delete(XYRiskControlLog)
        if owner_id is not None:
            stmt = stmt.where(XYRiskControlLog.owner_id == owner_id)
        if cookie_id:
            stmt = stmt.where(XYRiskControlLog.account_identifier == cookie_id)
        if processing_status:
            stmt = stmt.where(XYRiskControlLog.processing_status == processing_status)

        result = await session.execute(stmt)
        await session.commit()

        deleted_count = result.rowcount
        status_label = {"processing": "处理中", "success": "成功", "failed": "失败", "cancelled": "已取消"}.get(processing_status or "", "")
        scope = f"账号 {cookie_id} 的" if cookie_id else ""
        return ApiResponse(success=True, message=f"已清空{scope} {deleted_count} 条{status_label}风控日志")
    except Exception as exc:
        await session.rollback()
        return ApiResponse(success=False, message=f"清空风控日志失败: {str(exc)}")


@router.get("/risk-control-logs/local-slider-config")
async def get_local_slider_config(
    current_user: User = Depends(deps.get_current_local_execution_user),
    setting_service: SystemSettingService = Depends(deps.get_system_setting_service),
) -> dict:
    """读取本机滑块处理开关。"""
    blocked = _cloud_admin_strategy_blocked_response()
    if blocked:
        return blocked

    try:
        settings = await setting_service.list_settings()
        enabled = str(settings.get(LOCAL_SLIDER_DISABLED_KEY, "false")).strip().lower() == "true"
        return {
            "success": True,
            "code": 200,
            "message": "本机滑块处理开关加载成功",
            "data": {"enabled": enabled},
        }
    except Exception as exc:
        return {
            "success": False,
            "code": 40001,
            "message": f"加载本机滑块处理开关失败: {str(exc)}",
            "data": None,
        }


@router.put("/risk-control-logs/local-slider-config")
async def update_local_slider_config(
    payload: LocalSliderConfigUpdate,
    current_user: User = Depends(deps.get_current_local_execution_user),
    setting_service: SystemSettingService = Depends(deps.get_system_setting_service),
) -> dict:
    """实时更新本机滑块处理开关。"""
    blocked = _cloud_admin_strategy_blocked_response()
    if blocked:
        return blocked

    try:
        await setting_service.set_setting(
            LOCAL_SLIDER_DISABLED_KEY,
            "true" if payload.enabled else "false",
            "本机是否停止处理滑块；缓存缺失时仍请求Token接口",
        )
        return {
            "success": True,
            "code": 200,
            "message": "本机滑块不处理已开启" if payload.enabled else "本机滑块不处理已关闭",
            "data": {"enabled": payload.enabled},
        }
    except Exception as exc:
        return {
            "success": False,
            "code": 40002,
            "message": f"更新本机滑块处理开关失败: {str(exc)}",
            "data": None,
        }
