"""
商品搬家接口

功能：
1. 从商品链接/商品ID 搬家到素材库（单条）
2. 从监控采集到的商品批量搬家（支持勾选多条）
3. 从指定卖家的在售商品批量搬家
4. 搬家记录查询
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db_session
from common.models.monitor_item import MonitorItem
from common.models.user import User
from common.schemas.common import ApiResponse
from common.services.item_move_service import ItemMoveError, ItemMoveService
from common.utils.auth_scope import resolve_owner_scope

router = APIRouter(prefix="/item-move", tags=["商品搬家"])


class MoveByUrlRequest(BaseModel):
    """按链接搬家请求"""

    url: str = Field(..., min_length=1, max_length=1000, description="闲鱼商品链接或商品ID")
    account_id: Optional[str] = Field(None, max_length=80, description="使用的闲鱼账号ID（空=自动选择）")


class MoveByMonitorRequest(BaseModel):
    """按监控商品搬家请求"""

    item_ids: List[str] = Field(default_factory=list, description="要搬家的商品ID列表（来自监控采集）")
    monitor_item_ids: List[int] = Field(default_factory=list, description="监控采集记录ID列表（与 item_ids 二选一）")
    account_id: Optional[str] = Field(None, max_length=80, description="使用的闲鱼账号ID（空=自动选择）")


class MoveBySellerRequest(BaseModel):
    """按卖家搬家请求"""

    seller_keyword: str = Field(..., min_length=1, max_length=200, description="卖家检索词（用于搜索该卖家商品）")
    seller_id: Optional[str] = Field(None, max_length=64, description="卖家用户ID（精确过滤）")
    limit: int = Field(10, ge=1, le=50, description="最多搬多少个商品")
    account_id: Optional[str] = Field(None, max_length=80, description="使用的闲鱼账号ID（空=自动选择）")


@router.post("/by-url", response_model=ApiResponse)
async def move_by_url(
    payload: MoveByUrlRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """从商品链接搬家到素材库。"""
    owner_id, _ = resolve_owner_scope(current_user)
    service = ItemMoveService(session)
    try:
        result = await service.move_from_url(
            owner_id=owner_id,
            user_id=current_user.id,
            url=payload.url,
            account_id=payload.account_id,
        )
    except ItemMoveError as exc:
        return ApiResponse(success=False, message=str(exc))

    return ApiResponse(
        success=True,
        message=f"已搬家到素材库（{result.get('image_count', 0)} 张图片）",
        data=result,
    )


class CopyFromSnapshotRequest(BaseModel):
    """从快照复制到素材库（官方推荐用）

    商品数据来自云端快照，前端拉取后原样提交，本地只负责下载图片并建素材，
    不再请求闲鱼详情接口。
    """

    item_id: str = Field(..., min_length=1, max_length=64, description="闲鱼商品ID")
    title: str = Field(..., min_length=1, max_length=200, description="商品标题")
    description: str = Field("", max_length=20000, description="商品描述")
    price: Any = Field(..., description="价格（采集原文，如 ¥9.90）")
    images: List[str] = Field(default_factory=list, description="图片URL列表（闲鱼CDN直链）")
    category: Optional[str] = Field(None, max_length=100, description="商品分类")
    source_ref: Optional[str] = Field(None, max_length=200, description="来源标记（如推荐位名称）")


@router.post("/copy-from-snapshot", response_model=ApiResponse)
async def copy_from_snapshot(
    payload: CopyFromSnapshotRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """按已有快照复制到素材库（官方推荐）。

    与 /by-url 的区别：不请求闲鱼详情。官方推荐的商品数据由云端快照维护，
    复制时只需下载图片，避免再次抓取（慢且可能触发风控）。
    """
    service = ItemMoveService(session)
    try:
        result = await service.copy_from_snapshot(
            user_id=current_user.id,
            item_id=payload.item_id,
            title=payload.title,
            description=payload.description,
            price=payload.price,
            images=payload.images,
            category=payload.category,
            source_ref=payload.source_ref,
        )
    except ItemMoveError as exc:
        return ApiResponse(success=False, message=str(exc))

    return ApiResponse(
        success=True,
        message=f"已复制到素材库（{result.get('image_count', 0)} 张图片）",
        data=result,
    )


@router.post("/by-monitor", response_model=ApiResponse)
async def move_by_monitor(
    payload: MoveByMonitorRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """把监控采集到的商品批量搬家到素材库。

    支持两种入参：直接给闲鱼商品ID（item_ids），或给监控采集记录ID（monitor_item_ids，
    由后端查出对应商品ID）。后者用于前端勾选表格行。
    """
    owner_id, _ = resolve_owner_scope(current_user)

    item_ids = [str(x).strip() for x in payload.item_ids if str(x).strip()]

    if payload.monitor_item_ids:
        stmt = select(MonitorItem.item_id).where(MonitorItem.id.in_(payload.monitor_item_ids))
        if owner_id is not None:
            stmt = stmt.where(MonitorItem.owner_id == owner_id)
        result = await session.execute(stmt)
        item_ids.extend(str(row[0]) for row in result.all() if row[0])

    if not item_ids:
        return ApiResponse(success=False, message="请选择要搬家的商品")

    service = ItemMoveService(session)
    outcome = await service.move_batch(
        owner_id=owner_id,
        user_id=current_user.id,
        item_ids=item_ids,
        account_id=payload.account_id,
        source="monitor",
    )
    return ApiResponse(
        success=bool(outcome.get("success")),
        message=outcome.get("message") or "",
        data=outcome,
    )


@router.post("/by-seller", response_model=ApiResponse)
async def move_by_seller(
    payload: MoveBySellerRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """搜索指定卖家的在售商品并批量搬家。

    实现方式：先用检索词搜索该卖家商品（走内置浏览器），过滤出该卖家的商品，
    再逐个抓详情搬家。适合「看中某个同行店铺，整店搬运」的场景。
    """
    owner_id, _ = resolve_owner_scope(current_user)
    service = ItemMoveService(session)

    account_id = payload.account_id or await service.resolve_account_id(owner_id)
    if not account_id:
        return ApiResponse(success=False, message="没有可用的闲鱼账号（账号未启用或已删除）")

    from common.services.electron_account_context import (
        AccountBrowserContextError,
        get_electron_account_context,
    )
    from common.services.monitor_parser import parse_search_items

    context = get_electron_account_context()
    if not context.available:
        return ApiResponse(success=False, message="内置浏览器上下文未就绪（请确认客户端正在运行）")

    # 搜索该卖家的商品（多取几页，便于凑够 limit）
    wanted = payload.limit
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page in range(1, 6):
        try:
            result = await context.search_items(
                account_id, payload.seller_keyword, page=page,
                page_size=min(100, max(20, wanted)), timeout=30.0,
            )
        except AccountBrowserContextError as exc:
            return ApiResponse(success=False, message=f"搜索卖家商品失败：{exc}")

        if result.get("captcha"):
            return ApiResponse(success=False, message="搜索被验证码拦截，请在客户端完成验证后重试")
        if not result.get("search_response_captured"):
            break

        for parsed in parse_search_items(result.get("items")):
            item_id = parsed["item_id"]
            if item_id in seen:
                continue
            # 指定了卖家ID时精确过滤
            if payload.seller_id:
                seller_hit = (
                    str(parsed.get("seller_id") or "") == payload.seller_id
                    or str(parsed.get("seller_user_id") or "") == payload.seller_id
                )
                if not seller_hit:
                    continue
            seen.add(item_id)
            collected.append(parsed)
            if len(collected) >= wanted:
                break
        if len(collected) >= wanted or not result.get("has_next_page"):
            break

    if not collected:
        return ApiResponse(success=False, message="没有搜索到该卖家的商品（请检查检索词或卖家ID）")

    outcome = await service.move_batch(
        owner_id=owner_id,
        user_id=current_user.id,
        item_ids=[row["item_id"] for row in collected],
        account_id=account_id,
        source="seller",
        source_ref=payload.seller_keyword,
    )
    return ApiResponse(
        success=bool(outcome.get("success")),
        message=outcome.get("message") or "",
        data=outcome,
    )


@router.get("/candidates", response_model=ApiResponse)
async def list_move_candidates(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    task_id: Optional[int] = Query(None, description="按监控任务筛选"),
    keyword: Optional[str] = Query(None, description="标题模糊搜索"),
    only_matched: bool = Query(False, description="只看命中规则的"),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """监控采集商品里可作为搬家来源的列表（带分页）。"""
    owner_id, _ = resolve_owner_scope(current_user)

    conditions: list[Any] = []
    if owner_id is not None:
        conditions.append(MonitorItem.owner_id == owner_id)
    if task_id:
        conditions.append(MonitorItem.monitor_task_id == task_id)
    if keyword:
        conditions.append(MonitorItem.title.like(f"%{keyword}%"))
    if only_matched:
        conditions.append(MonitorItem.is_matched.is_(True))

    count_result = await session.execute(select(func.count(MonitorItem.id)).where(*conditions))
    total = count_result.scalar() or 0

    stmt = (
        select(MonitorItem)
        .where(*conditions)
        .order_by(desc(MonitorItem.collected_at), desc(MonitorItem.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    result = await session.execute(stmt)
    rows = list(result.scalars().all())

    total_pages = max(1, (total + page_size - 1) // page_size)
    return ApiResponse(
        success=True,
        data={
            "items": [
                {
                    "id": row.id,
                    "item_id": row.item_id,
                    "title": row.title,
                    "price_text": row.price_text,
                    "price_value": float(row.price_value) if row.price_value is not None else None,
                    "area": row.area,
                    "pic_url": row.pic_url,
                    "target_url": row.target_url,
                    "seller_nick": row.seller_nick,
                    "want_count": row.want_count,
                    "is_matched": bool(row.is_matched),
                    "collected_at": row.collected_at.isoformat() if row.collected_at else None,
                }
                for row in rows
            ],
            "total": total,
            "total_pages": total_pages,
            "page": page,
            "page_size": page_size,
        },
    )
