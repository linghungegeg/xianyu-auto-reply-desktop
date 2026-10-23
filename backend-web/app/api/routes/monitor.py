"""
闲鱼监控任务接口

功能：
1. 监控任务增删改查、启停、手动触发采集
2. 采集商品分页查询与筛选（按任务/类型/价格/地区/是否命中/关键词）
3. 选品分析统计（价格分布、地区分布、想要数排行、降价榜）
4. 执行日志查询
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db_session
from common.models.monitor_item import MonitorItem
from common.models.monitor_log import MonitorLog
from common.models.monitor_price_history import MonitorPriceHistory
from common.models.monitor_task import (
    MONITOR_TYPE_LABELS,
    MONITOR_TYPES,
    MonitorTask,
)
from common.models.user import User
from common.schemas.common import ApiResponse
from common.services.monitor_collector import MonitorCollector
from common.utils.auth_scope import resolve_owner_scope
from common.utils.time_utils import get_beijing_now_naive, safe_isoformat

router = APIRouter(prefix="/monitor", tags=["闲鱼监控"])


# --------------------------------------------------------------------------- #
# 请求模型
# --------------------------------------------------------------------------- #

class MonitorTaskCreateRequest(BaseModel):
    """创建监控任务请求"""

    name: str = Field(..., min_length=1, max_length=120, description="任务名称")
    monitor_type: str = Field(..., description="监控类型：keyword_new/keyword_price/seller/analysis")
    keyword: Optional[str] = Field(None, max_length=200, description="搜索关键词")
    seller_id: Optional[str] = Field(None, max_length=64, description="卖家用户ID")
    seller_nick: Optional[str] = Field(None, max_length=120, description="卖家昵称")
    collect_pages: int = Field(1, ge=1, le=20, description="每次采集页数")
    page_size: int = Field(30, ge=1, le=100, description="每页条数")
    price_min: Optional[Decimal] = Field(None, description="价格下限")
    price_max: Optional[Decimal] = Field(None, description="价格上限")
    region: Optional[str] = Field(None, max_length=255, description="地区筛选")
    min_want_count: Optional[int] = Field(None, ge=0, description="最小想要数")
    include_keywords: List[str] = Field(default_factory=list, description="标题必须包含的关键词")
    exclude_keywords: List[str] = Field(default_factory=list, description="标题排除关键词")
    only_price_drop: bool = Field(False, description="仅保留降价商品")
    interval_minutes: int = Field(10, ge=1, le=1440, description="执行间隔（分钟）")
    active_hours_start: Optional[str] = Field("09:00", description="生效时段开始 HH:MM")
    active_hours_end: Optional[str] = Field("23:00", description="生效时段结束 HH:MM")
    daily_max_runs: int = Field(0, ge=0, le=1000, description="每日最多执行次数（0=不限）")
    account_ids: List[str] = Field(default_factory=list, description="指定使用的账号ID列表")
    remark: Optional[str] = Field(None, max_length=500, description="备注")


class MonitorTaskUpdateRequest(BaseModel):
    """更新监控任务请求（仅传入需要修改的字段）"""

    name: Optional[str] = Field(None, min_length=1, max_length=120)
    monitor_type: Optional[str] = None
    keyword: Optional[str] = Field(None, max_length=200)
    seller_id: Optional[str] = Field(None, max_length=64)
    seller_nick: Optional[str] = Field(None, max_length=120)
    collect_pages: Optional[int] = Field(None, ge=1, le=20)
    page_size: Optional[int] = Field(None, ge=1, le=100)
    price_min: Optional[Decimal] = None
    price_max: Optional[Decimal] = None
    region: Optional[str] = Field(None, max_length=255)
    min_want_count: Optional[int] = Field(None, ge=0)
    include_keywords: Optional[List[str]] = None
    exclude_keywords: Optional[List[str]] = None
    only_price_drop: Optional[bool] = None
    interval_minutes: Optional[int] = Field(None, ge=1, le=1440)
    active_hours_start: Optional[str] = None
    active_hours_end: Optional[str] = None
    daily_max_runs: Optional[int] = Field(None, ge=0, le=1000)
    account_ids: Optional[List[str]] = None
    remark: Optional[str] = Field(None, max_length=500)


class MonitorTaskStatusRequest(BaseModel):
    """启停请求"""

    is_enabled: bool = Field(..., description="是否启用")


class MonitorBatchDeleteRequest(BaseModel):
    """批量删除请求"""

    ids: List[int] = Field(default_factory=list, description="任务ID列表")


# --------------------------------------------------------------------------- #
# 工具函数
# --------------------------------------------------------------------------- #

def _task_to_dict(task: MonitorTask) -> Dict[str, Any]:
    """任务对象转响应字典。"""
    return {
        "id": task.id,
        "owner_id": task.owner_id,
        "name": task.name,
        "monitor_type": task.monitor_type,
        "monitor_type_label": MONITOR_TYPE_LABELS.get(task.monitor_type, task.monitor_type),
        "keyword": task.keyword,
        "seller_id": task.seller_id,
        "seller_nick": task.seller_nick,
        "collect_pages": task.collect_pages,
        "page_size": task.page_size,
        "price_min": float(task.price_min) if task.price_min is not None else None,
        "price_max": float(task.price_max) if task.price_max is not None else None,
        "region": task.region,
        "min_want_count": task.min_want_count,
        "include_keywords": task.include_keywords or [],
        "exclude_keywords": task.exclude_keywords or [],
        "only_price_drop": bool(task.only_price_drop),
        "interval_minutes": task.interval_minutes,
        "active_hours_start": task.active_hours_start,
        "active_hours_end": task.active_hours_end,
        "daily_max_runs": task.daily_max_runs,
        "account_ids": task.account_ids or [],
        "is_enabled": bool(task.is_enabled),
        "last_run_at": safe_isoformat(task.last_run_at),
        "next_run_at": safe_isoformat(task.next_run_at),
        "today_run_count": task.today_run_count,
        "remark": task.remark,
        "created_at": safe_isoformat(task.created_at),
        "updated_at": safe_isoformat(task.updated_at),
    }


def _item_to_dict(item: MonitorItem) -> Dict[str, Any]:
    """采集商品转响应字典。"""
    return {
        "id": item.id,
        "monitor_task_id": item.monitor_task_id,
        "monitor_type": item.monitor_type,
        "monitor_type_label": MONITOR_TYPE_LABELS.get(item.monitor_type, item.monitor_type),
        "item_id": item.item_id,
        "title": item.title,
        "price_text": item.price_text,
        "price_value": float(item.price_value) if item.price_value is not None else None,
        "ori_price_text": item.ori_price_text,
        "area": item.area,
        "pic_url": item.pic_url,
        "target_url": item.target_url,
        "seller_id": item.seller_id,
        "seller_user_id": item.seller_user_id,
        "seller_nick": item.seller_nick,
        "want_count": item.want_count,
        "tags": item.tags.split(",") if item.tags else [],
        "is_price_drop": bool(item.is_price_drop),
        "is_matched": bool(item.is_matched),
        "match_reason": item.match_reason,
        "collected_at": safe_isoformat(item.collected_at),
        "last_seen_at": safe_isoformat(item.last_seen_at),
        "seen_count": item.seen_count,
    }


def _log_to_dict(log: MonitorLog) -> Dict[str, Any]:
    """执行日志转响应字典。"""
    return {
        "id": log.id,
        "monitor_task_id": log.monitor_task_id,
        "task_name": log.task_name,
        "status": log.status,
        "trigger_type": log.trigger_type,
        "account_id": log.account_id,
        "fetched_count": log.fetched_count,
        "new_count": log.new_count,
        "updated_count": log.updated_count,
        "matched_count": log.matched_count,
        "price_changed_count": log.price_changed_count,
        "duration_ms": log.duration_ms,
        "error_message": log.error_message,
        "created_at": safe_isoformat(log.created_at),
    }


async def _get_owned_task(session: AsyncSession, user: User, task_id: int) -> Optional[MonitorTask]:
    """取当前用户可见的任务（管理员可跨用户）。"""
    owner_id, _ = resolve_owner_scope(user)
    stmt = select(MonitorTask).where(MonitorTask.id == task_id, MonitorTask.is_deleted.is_(False))
    if owner_id is not None:
        stmt = stmt.where(MonitorTask.owner_id == owner_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


def _validate_task_payload(payload: Dict[str, Any]) -> Optional[str]:
    """校验任务参数，返回错误信息（None 表示通过）。"""
    monitor_type = payload.get("monitor_type")
    if monitor_type is not None and monitor_type not in MONITOR_TYPES:
        return f"无效的监控类型：{monitor_type}"

    price_min = payload.get("price_min")
    price_max = payload.get("price_max")
    if price_min is not None and price_max is not None and price_min > price_max:
        return "价格下限不能大于上限"
    return None


# --------------------------------------------------------------------------- #
# 任务接口
# --------------------------------------------------------------------------- #

@router.get("/tasks", response_model=ApiResponse)
async def list_monitor_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    monitor_type: Optional[str] = Query(None),
    is_enabled: Optional[bool] = Query(None),
    keyword: Optional[str] = Query(None),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """分页查询监控任务。"""
    owner_id, _ = resolve_owner_scope(current_user)
    conditions = [MonitorTask.is_deleted.is_(False)]
    if owner_id is not None:
        conditions.append(MonitorTask.owner_id == owner_id)
    if monitor_type:
        conditions.append(MonitorTask.monitor_type == monitor_type)
    if is_enabled is not None:
        conditions.append(MonitorTask.is_enabled.is_(is_enabled))
    if keyword:
        conditions.append(MonitorTask.name.like(f"%{keyword}%"))

    count_result = await session.execute(select(func.count(MonitorTask.id)).where(*conditions))
    total = count_result.scalar() or 0

    stmt = (
        select(MonitorTask)
        .where(*conditions)
        .order_by(desc(MonitorTask.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await session.execute(stmt)
    tasks = list(result.scalars().all())

    return ApiResponse(
        success=True,
        data={
            "items": [_task_to_dict(task) for task in tasks],
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "page": page,
            "page_size": page_size,
            "monitor_types": [
                {"value": value, "label": MONITOR_TYPE_LABELS[value]} for value in MONITOR_TYPES
            ],
        },
    )


@router.post("/tasks", response_model=ApiResponse)
async def create_monitor_task(
    payload: MonitorTaskCreateRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """创建监控任务。"""
    data = payload.model_dump()
    error = _validate_task_payload(data)
    if error:
        return ApiResponse(success=False, message=error)

    now = get_beijing_now_naive()
    task = MonitorTask(
        owner_id=current_user.id,
        created_by=current_user.id,
        name=data["name"],
        monitor_type=data["monitor_type"],
        keyword=data.get("keyword"),
        seller_id=data.get("seller_id"),
        seller_nick=data.get("seller_nick"),
        collect_pages=data["collect_pages"],
        page_size=data["page_size"],
        price_min=data.get("price_min"),
        price_max=data.get("price_max"),
        region=data.get("region"),
        min_want_count=data.get("min_want_count"),
        include_keywords=data.get("include_keywords") or [],
        exclude_keywords=data.get("exclude_keywords") or [],
        only_price_drop=data.get("only_price_drop", False),
        interval_minutes=data["interval_minutes"],
        active_hours_start=data.get("active_hours_start"),
        active_hours_end=data.get("active_hours_end"),
        daily_max_runs=data.get("daily_max_runs", 0),
        account_ids=data.get("account_ids") or [],
        is_enabled=True,
        next_run_at=now,
        today_run_date=now.strftime("%Y-%m-%d"),
        remark=data.get("remark"),
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return ApiResponse(success=True, message="监控任务已创建", data=_task_to_dict(task))


@router.put("/tasks/{task_id}", response_model=ApiResponse)
async def update_monitor_task(
    task_id: int,
    payload: MonitorTaskUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """更新监控任务。"""
    task = await _get_owned_task(session, current_user, task_id)
    if task is None:
        return ApiResponse(success=False, message="监控任务不存在")

    updates = payload.model_dump(exclude_unset=True)
    error = _validate_task_payload(updates)
    if error:
        return ApiResponse(success=False, message=error)

    for field, value in updates.items():
        setattr(task, field, value)
    # 间隔变更后立即重排下次执行时间，避免沿用旧节奏
    if "interval_minutes" in updates:
        task.next_run_at = get_beijing_now_naive()

    await session.commit()
    await session.refresh(task)
    return ApiResponse(success=True, message="监控任务已更新", data=_task_to_dict(task))


@router.put("/tasks/{task_id}/status", response_model=ApiResponse)
async def update_monitor_task_status(
    task_id: int,
    payload: MonitorTaskStatusRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """启用或停用监控任务。"""
    task = await _get_owned_task(session, current_user, task_id)
    if task is None:
        return ApiResponse(success=False, message="监控任务不存在")

    task.is_enabled = payload.is_enabled
    if payload.is_enabled:
        task.next_run_at = get_beijing_now_naive()
    await session.commit()
    await session.refresh(task)
    return ApiResponse(
        success=True,
        message="监控任务已启用" if payload.is_enabled else "监控任务已停用",
        data=_task_to_dict(task),
    )


@router.post("/tasks/batch-delete", response_model=ApiResponse)
async def batch_delete_monitor_tasks(
    payload: MonitorBatchDeleteRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """批量软删除监控任务（保留已采集商品，便于回看）。"""
    if not payload.ids:
        return ApiResponse(success=False, message="请选择要删除的任务")

    owner_id, _ = resolve_owner_scope(current_user)
    conditions = [MonitorTask.id.in_(payload.ids), MonitorTask.is_deleted.is_(False)]
    if owner_id is not None:
        conditions.append(MonitorTask.owner_id == owner_id)

    result = await session.execute(select(MonitorTask).where(*conditions))
    tasks = list(result.scalars().all())
    if not tasks:
        return ApiResponse(success=False, message="未找到可删除的任务")

    for task in tasks:
        task.is_deleted = True
        task.is_enabled = False
    await session.commit()
    return ApiResponse(success=True, message=f"已删除 {len(tasks)} 个监控任务")


@router.post("/tasks/{task_id}/run", response_model=ApiResponse)
async def run_monitor_task(
    task_id: int,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """立即执行一次采集（忽略间隔与时段，用于验证配置）。"""
    task = await _get_owned_task(session, current_user, task_id)
    if task is None:
        return ApiResponse(success=False, message="监控任务不存在")

    collector = MonitorCollector(session)
    result = await collector.run_once(task, trigger_type="manual")
    if result.get("success"):
        task.last_run_at = get_beijing_now_naive()
        await session.commit()
    return ApiResponse(
        success=bool(result.get("success")),
        message=result.get("message") or "",
        data=result,
    )


# --------------------------------------------------------------------------- #
# 采集商品接口
# --------------------------------------------------------------------------- #

@router.get("/items", response_model=ApiResponse)
async def list_monitor_items(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    task_id: Optional[int] = Query(None),
    monitor_type: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None, description="标题模糊搜索"),
    area: Optional[str] = Query(None, description="地区模糊搜索"),
    price_min: Optional[Decimal] = Query(None),
    price_max: Optional[Decimal] = Query(None),
    is_matched: Optional[bool] = Query(None),
    is_price_drop: Optional[bool] = Query(None),
    min_want_count: Optional[int] = Query(None),
    order_by: str = Query("collected_at", description="排序字段：collected_at/price_value/want_count"),
    order_desc: bool = Query(True),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """分页查询采集到的商品。"""
    owner_id, _ = resolve_owner_scope(current_user)
    conditions = []
    if owner_id is not None:
        conditions.append(MonitorItem.owner_id == owner_id)
    if task_id:
        conditions.append(MonitorItem.monitor_task_id == task_id)
    if monitor_type:
        conditions.append(MonitorItem.monitor_type == monitor_type)
    if keyword:
        conditions.append(MonitorItem.title.like(f"%{keyword}%"))
    if area:
        conditions.append(MonitorItem.area.like(f"%{area}%"))
    if price_min is not None:
        conditions.append(MonitorItem.price_value >= price_min)
    if price_max is not None:
        conditions.append(MonitorItem.price_value <= price_max)
    if is_matched is not None:
        conditions.append(MonitorItem.is_matched.is_(is_matched))
    if is_price_drop is not None:
        conditions.append(MonitorItem.is_price_drop.is_(is_price_drop))
    if min_want_count is not None:
        conditions.append(MonitorItem.want_count >= min_want_count)

    count_result = await session.execute(select(func.count(MonitorItem.id)).where(*conditions))
    total = count_result.scalar() or 0

    order_column = {
        "price_value": MonitorItem.price_value,
        "want_count": MonitorItem.want_count,
        "collected_at": MonitorItem.collected_at,
    }.get(order_by, MonitorItem.collected_at)
    order_clause = desc(order_column) if order_desc else order_column.asc()

    stmt = (
        select(MonitorItem)
        .where(*conditions)
        .order_by(order_clause, desc(MonitorItem.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await session.execute(stmt)
    items = list(result.scalars().all())

    return ApiResponse(
        success=True,
        data={
            "items": [_item_to_dict(item) for item in items],
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "page": page,
            "page_size": page_size,
        },
    )


@router.post("/items/batch-delete", response_model=ApiResponse)
async def batch_delete_monitor_items(
    payload: MonitorBatchDeleteRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """批量删除采集商品。"""
    if not payload.ids:
        return ApiResponse(success=False, message="请选择要删除的商品")

    owner_id, _ = resolve_owner_scope(current_user)
    conditions = [MonitorItem.id.in_(payload.ids)]
    if owner_id is not None:
        conditions.append(MonitorItem.owner_id == owner_id)

    result = await session.execute(delete(MonitorItem).where(*conditions))
    await session.commit()
    return ApiResponse(success=True, message=f"已删除 {result.rowcount or 0} 条采集商品")


@router.get("/items/{item_id}/price-history", response_model=ApiResponse)
async def get_item_price_history(
    item_id: str,
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """查询某个商品的价格变化历史。"""
    owner_id, _ = resolve_owner_scope(current_user)
    conditions = [MonitorPriceHistory.item_id == str(item_id)]
    if owner_id is not None:
        conditions.append(MonitorPriceHistory.owner_id == owner_id)

    stmt = (
        select(MonitorPriceHistory)
        .where(*conditions)
        .order_by(desc(MonitorPriceHistory.recorded_at))
        .limit(limit)
    )
    result = await session.execute(stmt)
    rows = list(result.scalars().all())

    return ApiResponse(
        success=True,
        data=[
            {
                "id": row.id,
                "price_value": float(row.price_value) if row.price_value is not None else None,
                "price_text": row.price_text,
                "prev_price_value": float(row.prev_price_value) if row.prev_price_value is not None else None,
                "change_amount": float(row.change_amount) if row.change_amount is not None else None,
                "change_percent": float(row.change_percent) if row.change_percent is not None else None,
                "recorded_at": safe_isoformat(row.recorded_at),
            }
            for row in rows
        ],
    )


# --------------------------------------------------------------------------- #
# 分析统计接口
# --------------------------------------------------------------------------- #

@router.get("/analysis/summary", response_model=ApiResponse)
async def get_monitor_analysis(
    task_id: Optional[int] = Query(None),
    monitor_type: Optional[str] = Query(None),
    days: int = Query(7, ge=1, le=90, description="统计最近多少天采集的数据"),
    top_limit: int = Query(10, ge=1, le=50, description="榜单条数"),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """选品分析：总量、价格分布、地区分布、想要数榜、降价榜。"""
    owner_id, _ = resolve_owner_scope(current_user)
    since = get_beijing_now_naive() - timedelta(days=days)

    base_conditions: list[Any] = [MonitorItem.collected_at >= since]
    if owner_id is not None:
        base_conditions.append(MonitorItem.owner_id == owner_id)
    if task_id:
        base_conditions.append(MonitorItem.monitor_task_id == task_id)
    if monitor_type:
        base_conditions.append(MonitorItem.monitor_type == monitor_type)

    # 总量与均值
    totals = await session.execute(
        select(
            func.count(MonitorItem.id),
            func.count(func.distinct(MonitorItem.item_id)),
            func.avg(MonitorItem.price_value),
            func.min(MonitorItem.price_value),
            func.max(MonitorItem.price_value),
            func.sum(case((MonitorItem.is_matched.is_(True), 1), else_=0)),
            func.sum(case((MonitorItem.is_price_drop.is_(True), 1), else_=0)),
        ).where(*base_conditions)
    )
    total_row = totals.one()
    total_count = total_row[0] or 0
    unique_count = total_row[1] or 0

    # 价格区间分布（按 0-10 / 10-50 / 50-100 / 100-500 / 500+ 分桶）
    buckets = [
        ("0-10", Decimal("0"), Decimal("10")),
        ("10-50", Decimal("10"), Decimal("50")),
        ("50-100", Decimal("50"), Decimal("100")),
        ("100-500", Decimal("100"), Decimal("500")),
        ("500+", Decimal("500"), None),
    ]
    price_distribution: list[dict[str, Any]] = []
    for label, low, high in buckets:
        conditions = list(base_conditions) + [MonitorItem.price_value >= low]
        if high is not None:
            conditions.append(MonitorItem.price_value < high)
        bucket_result = await session.execute(select(func.count(MonitorItem.id)).where(*conditions))
        price_distribution.append({"label": label, "count": bucket_result.scalar() or 0})

    # 地区分布 Top N
    area_result = await session.execute(
        select(MonitorItem.area, func.count(MonitorItem.id).label("cnt"))
        .where(*base_conditions, MonitorItem.area.is_not(None), MonitorItem.area != "")
        .group_by(MonitorItem.area)
        .order_by(desc("cnt"))
        .limit(top_limit)
    )
    area_distribution = [{"area": row[0], "count": row[1]} for row in area_result.all()]

    # 想要数榜
    want_result = await session.execute(
        select(MonitorItem)
        .where(*base_conditions, MonitorItem.want_count.is_not(None))
        .order_by(desc(MonitorItem.want_count))
        .limit(top_limit)
    )
    top_want = [_item_to_dict(row) for row in want_result.scalars().all()]

    # 降价榜（按累计降幅，取最近一次快照）
    price_result = await session.execute(
        select(MonitorPriceHistory)
        .where(MonitorPriceHistory.recorded_at >= since)
        .where(MonitorPriceHistory.change_percent.is_not(None))
        .order_by(MonitorPriceHistory.change_percent.asc())
        .limit(top_limit * 3)
    )
    seen_items: set[str] = set()
    top_drop: list[dict[str, Any]] = []
    for row in price_result.scalars().all():
        if row.item_id in seen_items:
            continue
        seen_items.add(row.item_id)
        top_drop.append({
            "item_id": row.item_id,
            "price_value": float(row.price_value) if row.price_value is not None else None,
            "prev_price_value": float(row.prev_price_value) if row.prev_price_value is not None else None,
            "change_amount": float(row.change_amount) if row.change_amount is not None else None,
            "change_percent": float(row.change_percent) if row.change_percent is not None else None,
            "recorded_at": safe_isoformat(row.recorded_at),
        })
        if len(top_drop) >= top_limit:
            break

    return ApiResponse(
        success=True,
        data={
            "days": days,
            "summary": {
                "total_count": total_count,
                "unique_item_count": unique_count,
                "avg_price": float(total_row[2]) if total_row[2] is not None else None,
                "min_price": float(total_row[3]) if total_row[3] is not None else None,
                "max_price": float(total_row[4]) if total_row[4] is not None else None,
                "matched_count": int(total_row[5] or 0),
                "price_drop_count": int(total_row[6] or 0),
            },
            "price_distribution": price_distribution,
            "area_distribution": area_distribution,
            "top_want": top_want,
            "top_price_drop": top_drop,
        },
    )


@router.get("/analysis/task-options", response_model=ApiResponse)
async def get_monitor_task_options(
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """取任务下拉选项（含各任务已采集数量），用于筛选与分析。"""
    owner_id, _ = resolve_owner_scope(current_user)
    conditions = [MonitorTask.is_deleted.is_(False)]
    if owner_id is not None:
        conditions.append(MonitorTask.owner_id == owner_id)

    result = await session.execute(select(MonitorTask).where(*conditions).order_by(desc(MonitorTask.id)))
    tasks = list(result.scalars().all())

    counts_result = await session.execute(
        select(MonitorItem.monitor_task_id, func.count(MonitorItem.id)).group_by(MonitorItem.monitor_task_id)
    )
    counts = {row[0]: row[1] for row in counts_result.all()}

    return ApiResponse(
        success=True,
        data=[
            {
                "value": task.id,
                "label": task.name,
                "monitor_type": task.monitor_type,
                "monitor_type_label": MONITOR_TYPE_LABELS.get(task.monitor_type, task.monitor_type),
                "item_count": counts.get(task.id, 0),
            }
            for task in tasks
        ],
    )


# --------------------------------------------------------------------------- #
# 执行日志接口
# --------------------------------------------------------------------------- #

@router.get("/logs", response_model=ApiResponse)
async def list_monitor_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    task_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """分页查询监控执行日志。"""
    owner_id, _ = resolve_owner_scope(current_user)
    conditions: list[Any] = []
    if owner_id is not None:
        conditions.append(MonitorLog.owner_id == owner_id)
    if task_id:
        conditions.append(MonitorLog.monitor_task_id == task_id)
    if status:
        conditions.append(MonitorLog.status == status)

    count_result = await session.execute(select(func.count(MonitorLog.id)).where(*conditions))
    total = count_result.scalar() or 0

    stmt = (
        select(MonitorLog)
        .where(*conditions)
        .order_by(desc(MonitorLog.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await session.execute(stmt)
    logs = list(result.scalars().all())

    return ApiResponse(
        success=True,
        data={
            "items": [_log_to_dict(log) for log in logs],
            "total": total,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "page": page,
            "page_size": page_size,
        },
    )
