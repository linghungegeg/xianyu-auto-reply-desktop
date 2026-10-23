"""
官方推荐路由

功能：
1. 推荐位管理（管理员增删改；客户端作为筛选标签展示）
2. 来源账号管理（管理员填账号 -> 该账号全部商品自动进推荐，免审核）
3. 推荐商品管理（列表、审核：单个/批量、移除）
4. 联系方式管理（按用户配置，客户端卡片直接展示）
5. 客户端拉取（分页 20 条，带当前用户的联系方式）
6. 客户端上报（发布成功/商品同步后上报商品数据，云端存快照）

设计要点：
- 商品数据是**快照**：客户端上报一次，之后同步持续刷新，避免云端反复请求闲鱼。
- 来源分 account（指定账号，自动 approved）与 item（指定商品，需审核）。
- 图片用闲鱼 CDN 直链，不落云端存储。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from jose import JWTError
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_current_admin_user, get_db_session
from app.core.security import decode_token
from common.models.official_recommendation import (
    OfficialRecommendation,
    OfficialRecommendationContact,
    OfficialRecommendationItem,
    OfficialRecommendationSource,
)
from common.models.user import User, UserStatus
from common.schemas.auth import TokenPayload
from common.schemas.common import ApiResponse
from common.utils.time_utils import get_beijing_now_naive, safe_isoformat

logger = logging.getLogger(__name__)

router = APIRouter(tags=["official-recommendations"])

# 卡密的到期时间在库里是北京时间 naive 值，比较时用同一时区（勿用 UTC）。
_BJ_TZ = timezone(timedelta(hours=8))


def _mask_secret(value: str) -> str:
    """日志里只留卡密首尾各 4 位，避免明文卡密进日志。"""
    text_value = str(value or "").strip()
    if len(text_value) <= 8:
        return "***"
    return f"{text_value[:4]}***{text_value[-4:]}"


# 注意：推荐位的单条操作用 /positions/{id} 前缀，而不是裸 /{id}。
# 裸 /{id} 会与 /sources、/items、/contacts 这些固定前缀冲突——
# FastAPI 按声明顺序匹配，`PUT /contacts` 会被 `PUT /{recommendation_id}` 吃掉，
# 把字符串 "contacts" 当 id 解析而报 int_parsing 错误（实测踩过）。
# 加一层 /positions 前缀彻底消除歧义。

_MAX_PAGE_SIZE = 100
_DEFAULT_PAGE_SIZE = 20

_STATUS_PENDING = "pending"
_STATUS_APPROVED = "approved"
_STATUS_REJECTED = "rejected"
_VALID_STATUSES = {_STATUS_PENDING, _STATUS_APPROVED, _STATUS_REJECTED}


# ==================== 请求模型 ====================

class RecommendationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    sort_order: int = 0
    enabled: bool = True


class RecommendationUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    sort_order: Optional[int] = None
    enabled: Optional[bool] = None


class SourceCreate(BaseModel):
    recommendation_id: int
    account_id: str = Field(min_length=1, max_length=80)
    enabled: bool = True


class ItemCreate(BaseModel):
    """手动添加推荐商品（指定商品，进待审核）"""

    recommendation_id: int
    item_id: str = Field(min_length=1, max_length=64)
    sort_order: int = 0


class ReviewRequest(BaseModel):
    """审核请求（支持单个与批量）"""

    item_ids: list[int] = Field(default_factory=list)
    action: str = Field(description="approve 或 reject")
    recommendation_id: Optional[int] = None
    sort_order: Optional[int] = None


class ContactUpsert(BaseModel):
    user_id: int
    recommendation_id: Optional[int] = None
    contact: str = Field(default="", max_length=500)
    enabled: bool = True


class ReportItem(BaseModel):
    """客户端上报的单个商品数据"""

    item_id: str = Field(min_length=1, max_length=64)
    title: str = ""
    price: Optional[str] = None
    description: Optional[str] = None
    images: Optional[list[Any]] = None
    category: Optional[str] = None
    account_id: Optional[str] = Field(default=None, max_length=80)


class ReportRequest(BaseModel):
    items: list[ReportItem] = Field(default_factory=list)
    # 打包客户端在「发布成功后的后台流程」里拿不到前端登录令牌（localStorage
    # 只在渲染进程，且那时请求上下文已结束），改用本机卡密+机器码鉴权——
    # 与 /activation/client/* 同一套凭证，无需新增密钥。
    card_code: Optional[str] = Field(default=None, max_length=64)
    machine_id: Optional[str] = Field(default=None, max_length=64)


# ==================== 序列化 ====================

def _serialize_recommendation(row: OfficialRecommendation) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "name": row.name,
        "sort_order": int(row.sort_order or 0),
        "enabled": bool(row.enabled),
        "created_at": safe_isoformat(row.created_at),
        "updated_at": safe_isoformat(row.updated_at),
    }


def _serialize_item(row: OfficialRecommendationItem, *, contact: str = "") -> dict[str, Any]:
    images = row.images if isinstance(row.images, list) else []
    return {
        "id": int(row.id),
        "recommendation_id": int(row.recommendation_id),
        "source_type": row.source_type,
        "source_account_id": row.source_account_id,
        "item_id": row.item_id,
        "title": row.title or "",
        "price": row.price,
        "description": row.description or "",
        "images": images,
        "category": row.category,
        "status": row.status,
        # 管理员是否手动隐藏。前端据此显示「显示/隐藏」按钮，
        # 且上报流程不会覆盖它（否则隐藏会被下一次同步撤销）。
        "hidden_by_admin": bool(getattr(row, "hidden_by_admin", False)),
        "sort_order": int(row.sort_order or 0),
        "synced_at": safe_isoformat(row.synced_at),
        "created_at": safe_isoformat(row.created_at),
        "contact": contact,
    }


def _serialize_source(row: OfficialRecommendationSource) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "recommendation_id": int(row.recommendation_id),
        "account_id": row.account_id,
        "enabled": bool(row.enabled),
        "created_at": safe_isoformat(row.created_at),
    }


def _serialize_contact(row: OfficialRecommendationContact) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "user_id": int(row.user_id),
        "recommendation_id": int(row.recommendation_id) if row.recommendation_id else None,
        "contact": row.contact or "",
        "enabled": bool(row.enabled),
        "updated_at": safe_isoformat(row.updated_at),
    }


# ==================== 推荐位管理（管理员）====================

@router.get("", response_model=ApiResponse)
async def list_recommendations(
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    rows = (
        await session.execute(
            select(OfficialRecommendation).order_by(
                desc(OfficialRecommendation.sort_order), OfficialRecommendation.id
            )
        )
    ).scalars().all()
    return ApiResponse(success=True, message="获取成功", data=[_serialize_recommendation(r) for r in rows])


@router.post("", response_model=ApiResponse)
async def create_recommendation(
    payload: RecommendationCreate,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    row = OfficialRecommendation(
        name=payload.name.strip(),
        sort_order=payload.sort_order,
        enabled=payload.enabled,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiResponse(success=True, message="推荐位已创建", data=_serialize_recommendation(row))


@router.put("/positions/{recommendation_id}", response_model=ApiResponse)
async def update_recommendation(
    recommendation_id: int,
    payload: RecommendationUpdate,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    row = await session.get(OfficialRecommendation, recommendation_id)
    if not row:
        return ApiResponse(success=False, message="推荐位不存在")
    data = payload.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        row.name = str(data["name"]).strip()
    if data.get("sort_order") is not None:
        row.sort_order = int(data["sort_order"])
    if data.get("enabled") is not None:
        row.enabled = bool(data["enabled"])
    await session.commit()
    await session.refresh(row)
    return ApiResponse(success=True, message="推荐位已更新", data=_serialize_recommendation(row))


@router.delete("/positions/{recommendation_id}", response_model=ApiResponse)
async def delete_recommendation(
    recommendation_id: int,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """删除推荐位及其下商品/来源（联系方式保留，避免误删其他位配置）。"""
    row = await session.get(OfficialRecommendation, recommendation_id)
    if not row:
        return ApiResponse(success=False, message="推荐位不存在")
    await session.execute(
        delete(OfficialRecommendationItem).where(
            OfficialRecommendationItem.recommendation_id == recommendation_id
        )
    )
    await session.execute(
        delete(OfficialRecommendationSource).where(
            OfficialRecommendationSource.recommendation_id == recommendation_id
        )
    )
    await session.delete(row)
    await session.commit()
    return ApiResponse(success=True, message="推荐位已删除")


# ==================== 来源账号管理（管理员）====================

@router.get("/sources", response_model=ApiResponse)
async def list_sources(
    recommendation_id: Optional[int] = Query(default=None),
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    stmt = select(OfficialRecommendationSource).order_by(desc(OfficialRecommendationSource.id))
    if recommendation_id is not None:
        stmt = stmt.where(OfficialRecommendationSource.recommendation_id == recommendation_id)
    rows = (await session.execute(stmt)).scalars().all()
    return ApiResponse(success=True, message="获取成功", data=[_serialize_source(r) for r in rows])


@router.post("/sources", response_model=ApiResponse)
async def create_source(
    payload: SourceCreate,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """添加来源账号：该账号的全部商品上报后自动进推荐（免审核）。"""
    rec = await session.get(OfficialRecommendation, payload.recommendation_id)
    if not rec:
        return ApiResponse(success=False, message="推荐位不存在")

    account_id = payload.account_id.strip()
    existing = (
        await session.execute(
            select(OfficialRecommendationSource).where(
                OfficialRecommendationSource.recommendation_id == payload.recommendation_id,
                OfficialRecommendationSource.account_id == account_id,
            )
        )
    ).scalars().first()
    if existing:
        return ApiResponse(success=False, message="该账号已在推荐来源中")

    row = OfficialRecommendationSource(
        recommendation_id=payload.recommendation_id,
        account_id=account_id,
        enabled=payload.enabled,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiResponse(success=True, message="来源账号已添加", data=_serialize_source(row))


@router.delete("/sources/{source_id}", response_model=ApiResponse)
async def delete_source(
    source_id: int,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    row = await session.get(OfficialRecommendationSource, source_id)
    if not row:
        return ApiResponse(success=False, message="来源账号不存在")
    await session.delete(row)
    await session.commit()
    return ApiResponse(success=True, message="来源账号已移除")


# ==================== 推荐商品管理（管理员）====================

@router.get("/items", response_model=ApiResponse)
async def list_items(
    recommendation_id: Optional[int] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=_DEFAULT_PAGE_SIZE, ge=1, le=_MAX_PAGE_SIZE),
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    stmt = select(OfficialRecommendationItem)
    count_stmt = select(func.count(OfficialRecommendationItem.id))
    if recommendation_id is not None:
        stmt = stmt.where(OfficialRecommendationItem.recommendation_id == recommendation_id)
        count_stmt = count_stmt.where(OfficialRecommendationItem.recommendation_id == recommendation_id)
    if status_filter:
        if status_filter not in _VALID_STATUSES:
            return ApiResponse(success=False, message=f"状态无效：{status_filter}")
        stmt = stmt.where(OfficialRecommendationItem.status == status_filter)
        count_stmt = count_stmt.where(OfficialRecommendationItem.status == status_filter)

    total = int((await session.execute(count_stmt)).scalar() or 0)
    rows = (
        await session.execute(
            stmt.order_by(
                desc(OfficialRecommendationItem.sort_order),
                desc(OfficialRecommendationItem.id),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return ApiResponse(
        success=True,
        message="获取成功",
        data={
            "items": [_serialize_item(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    )


@router.post("/items", response_model=ApiResponse)
async def create_item(
    payload: ItemCreate,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """手动添加指定商品（进待审核，等客户端上报商品数据后可见内容）。"""
    rec = await session.get(OfficialRecommendation, payload.recommendation_id)
    if not rec:
        return ApiResponse(success=False, message="推荐位不存在")

    item_id = payload.item_id.strip()
    existing = (
        await session.execute(
            select(OfficialRecommendationItem).where(
                OfficialRecommendationItem.recommendation_id == payload.recommendation_id,
                OfficialRecommendationItem.item_id == item_id,
            )
        )
    ).scalars().first()
    if existing:
        return ApiResponse(success=False, message="该商品已在推荐位中")

    row = OfficialRecommendationItem(
        recommendation_id=payload.recommendation_id,
        source_type="item",
        item_id=item_id,
        status=_STATUS_PENDING,
        sort_order=payload.sort_order,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiResponse(success=True, message="已加入待审核", data=_serialize_item(row))


@router.post("/items/review", response_model=ApiResponse)
async def review_items(
    payload: ReviewRequest,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """显示 / 隐藏推荐商品（支持单个与批量）。

    管理动作只有「显示」「隐藏」两个：显示 = 客户端可见，隐藏 = 客户端不展示。
    隐藏只改展示状态，**不删除商品数据**，随时可以再显示回来。

    实现上仍复用 status 列（approved / rejected），另用 hidden_by_admin 记录
    「这是人工隐藏的」——上报流程看到该标记就不再自动改回 approved，
    否则来源账号的商品每次同步都会把人工隐藏撤销掉。
    """
    action = str(payload.action or "").strip().lower()
    if action not in {"show", "hide", "approve", "reject"}:
        return ApiResponse(success=False, message="action 必须是 show 或 hide")
    if not payload.item_ids:
        return ApiResponse(success=False, message="请选择要操作的商品")

    showing = action in {"show", "approve"}
    target_status = _STATUS_APPROVED if showing else _STATUS_REJECTED
    rows = (
        await session.execute(
            select(OfficialRecommendationItem).where(
                OfficialRecommendationItem.id.in_([int(i) for i in payload.item_ids])
            )
        )
    ).scalars().all()
    if not rows:
        return ApiResponse(success=False, message="未找到推荐商品")

    for row in rows:
        row.status = target_status
        # 隐藏时打上人工标记，显示时清除——上报据此决定是否覆盖状态
        row.hidden_by_admin = not showing
        if payload.recommendation_id is not None:
            row.recommendation_id = int(payload.recommendation_id)
        if payload.sort_order is not None:
            row.sort_order = int(payload.sort_order)
    await session.commit()

    action_name = "显示" if showing else "隐藏"
    return ApiResponse(
        success=True,
        message=f"已{action_name} {len(rows)} 个商品",
        data={"updated": len(rows), "status": target_status, "hidden": not showing},
    )


@router.delete("/items/{item_pk}", response_model=ApiResponse)
async def delete_item(
    item_pk: int,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    row = await session.get(OfficialRecommendationItem, item_pk)
    if not row:
        return ApiResponse(success=False, message="推荐商品不存在")
    await session.delete(row)
    await session.commit()
    return ApiResponse(success=True, message="已移除")


# ==================== 联系方式（管理员，按用户）====================

@router.get("/contacts", response_model=ApiResponse)
async def list_contacts(
    user_id: Optional[int] = Query(default=None),
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    stmt = select(OfficialRecommendationContact).order_by(desc(OfficialRecommendationContact.id))
    if user_id is not None:
        stmt = stmt.where(OfficialRecommendationContact.user_id == user_id)
    rows = (await session.execute(stmt)).scalars().all()
    return ApiResponse(success=True, message="获取成功", data=[_serialize_contact(r) for r in rows])


@router.put("/contacts", response_model=ApiResponse)
async def upsert_contact(
    payload: ContactUpsert,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """新增或更新某用户的联系方式（recommendation_id 为空表示该用户的全局默认）。"""
    user = await session.get(User, payload.user_id)
    if not user:
        return ApiResponse(success=False, message="用户不存在")

    stmt = select(OfficialRecommendationContact).where(
        OfficialRecommendationContact.user_id == payload.user_id
    )
    if payload.recommendation_id is None:
        stmt = stmt.where(OfficialRecommendationContact.recommendation_id.is_(None))
    else:
        stmt = stmt.where(OfficialRecommendationContact.recommendation_id == payload.recommendation_id)
    row = (await session.execute(stmt)).scalars().first()

    if row:
        row.contact = payload.contact
        row.enabled = payload.enabled
    else:
        row = OfficialRecommendationContact(
            user_id=payload.user_id,
            recommendation_id=payload.recommendation_id,
            contact=payload.contact,
            enabled=payload.enabled,
        )
        session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiResponse(success=True, message="联系方式已保存", data=_serialize_contact(row))


@router.delete("/contacts/{contact_id}", response_model=ApiResponse)
async def delete_contact(
    contact_id: int,
    _: User = Depends(get_current_admin_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    row = await session.get(OfficialRecommendationContact, contact_id)
    if not row:
        return ApiResponse(success=False, message="联系方式不存在")
    await session.delete(row)
    await session.commit()
    return ApiResponse(success=True, message="已删除")


# ==================== 客户端拉取 ====================

@router.get("/public/tags", response_model=ApiResponse)
async def public_tags(
    _: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """客户端筛选标签：只返回启用的推荐位。"""
    rows = (
        await session.execute(
            select(OfficialRecommendation)
            .where(OfficialRecommendation.enabled.is_(True))
            .order_by(desc(OfficialRecommendation.sort_order), OfficialRecommendation.id)
        )
    ).scalars().all()
    return ApiResponse(success=True, message="获取成功", data=[_serialize_recommendation(r) for r in rows])


async def _resolve_contact(
    session: AsyncSession, user_id: int, recommendation_id: int | None
) -> str:
    """取该用户在此推荐位下的联系方式：推荐位专属优先，其次全局默认。"""
    if recommendation_id is not None:
        row = (
            await session.execute(
                select(OfficialRecommendationContact).where(
                    OfficialRecommendationContact.user_id == user_id,
                    OfficialRecommendationContact.recommendation_id == recommendation_id,
                    OfficialRecommendationContact.enabled.is_(True),
                )
            )
        ).scalars().first()
        if row and row.contact:
            return row.contact
    row = (
        await session.execute(
            select(OfficialRecommendationContact).where(
                OfficialRecommendationContact.user_id == user_id,
                OfficialRecommendationContact.recommendation_id.is_(None),
                OfficialRecommendationContact.enabled.is_(True),
            )
        )
    ).scalars().first()
    return row.contact if row and row.contact else ""


@router.get("/public", response_model=ApiResponse)
async def public_items(
    recommendation_id: Optional[int] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=_DEFAULT_PAGE_SIZE, ge=1, le=_MAX_PAGE_SIZE),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """客户端拉取已上架的推荐商品（分页，带当前用户的联系方式）。

    双重过滤：status=approved **且** 未被管理员隐藏。正常路径下隐藏会把
    status 置为 rejected，这里再挡一次是为了防止状态被别处改回后漏出。
    """
    stmt = select(OfficialRecommendationItem).where(
        OfficialRecommendationItem.status == _STATUS_APPROVED,
        OfficialRecommendationItem.hidden_by_admin.is_(False),
    )
    count_stmt = select(func.count(OfficialRecommendationItem.id)).where(
        OfficialRecommendationItem.status == _STATUS_APPROVED,
        OfficialRecommendationItem.hidden_by_admin.is_(False),
    )
    if recommendation_id is not None:
        stmt = stmt.where(OfficialRecommendationItem.recommendation_id == recommendation_id)
        count_stmt = count_stmt.where(
            OfficialRecommendationItem.recommendation_id == recommendation_id
        )

    total = int((await session.execute(count_stmt)).scalar() or 0)
    rows = (
        await session.execute(
            stmt.order_by(
                desc(OfficialRecommendationItem.sort_order),
                desc(OfficialRecommendationItem.id),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    # 联系方式按推荐位逐个解析；同一推荐位只查一次
    contact_cache: dict[int, str] = {}
    items: list[dict[str, Any]] = []
    for row in rows:
        key = int(row.recommendation_id)
        if key not in contact_cache:
            contact_cache[key] = await _resolve_contact(session, int(current_user.id), key)
        items.append(_serialize_item(row, contact=contact_cache[key]))

    return ApiResponse(
        success=True,
        message="获取成功",
        data={
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    )


# ==================== 客户端上报 ====================

async def _resolve_report_reporter(
    payload: ReportRequest,
    authorization: str | None,
    session: AsyncSession,
) -> User | None:
    """解析上报者身份：登录令牌优先，其次本机卡密+机器码。

    为什么两条路都要：后台/网页端用登录令牌；打包客户端在发布成功后的**后台流程**
    里没有前端令牌（localStorage 在渲染进程，请求上下文已结束），只有本机
    `license.dat` 里的卡密+机器码。后者与 `/activation/client/status` 同一套校验，
    校验通过即认定为本机有效授权用户，用卡密绑定的 user_id 作为上报者。
    """
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    if token:
        try:
            payload_data = TokenPayload(**decode_token(token))
        except (JWTError, ValueError):
            payload_data = None
        if payload_data and payload_data.sub is not None:
            try:
                user = await session.get(User, int(payload_data.sub))
            except (TypeError, ValueError):
                user = None
            if user and user.status == UserStatus.ACTIVE:
                return user

    card_code = str(payload.card_code or "").strip().upper()
    machine_id = str(payload.machine_id or "").strip().upper()
    if not card_code or not machine_id:
        return None

    # 卡密到期时间在库里是**北京时间 naive 值**（与 /activation/client/status 一致），
    # 必须用同一个「北京时间的 naive now」比较；用 UTC 会让过期卡密多活 8 小时。
    now = get_beijing_now_naive()
    row = (
        await session.execute(
            text(
                "SELECT user_id, bind_machine_id, status, expire_at FROM xy_activation_logs "
                "WHERE generated_code = :code AND code_type LIKE 'card_%' LIMIT 1"
            ),
            {"code": card_code},
        )
    ).first()
    if row is None:
        logger.warning("官方推荐上报：卡密无效 card=%s", _mask_secret(card_code))
        return None
    card = row._mapping
    if str(card["status"] or "") != "redeemed":
        logger.warning("官方推荐上报：卡密未兑换 card=%s", _mask_secret(card_code))
        return None
    expire_at = card["expire_at"]
    if expire_at is not None:
        if expire_at.tzinfo is not None:
            expire_at = expire_at.astimezone(_BJ_TZ).replace(tzinfo=None)
        if expire_at <= now:
            logger.warning("官方推荐上报：卡密已到期 card=%s", _mask_secret(card_code))
            return None
    if str(card["bind_machine_id"] or "").strip().upper() != machine_id:
        logger.warning("官方推荐上报：机器码不匹配 card=%s", _mask_secret(card_code))
        return None

    bound_user_id = card["user_id"]
    if bound_user_id is None:
        # 卡密已兑换但还没关联云端账号（用户未登录过），此时无法归属上报者。
        logger.info("官方推荐上报：卡密尚未关联用户 card=%s", _mask_secret(card_code))
        return None
    user = await session.get(User, int(bound_user_id))
    if not user or user.status != UserStatus.ACTIVE:
        return None
    return user


@router.post("/report", response_model=ApiResponse)
async def report_items(
    payload: ReportRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse:
    """客户端上报商品数据（发布成功 / 商品同步后调用）。

    鉴权：登录令牌（Bearer）或本机卡密+机器码，二者取一即可。

    处理规则：
    - 命中「来源账号」的商品 -> 自动 approved（指定账号免审核）
    - 其余 -> 保持/置为 pending（指定商品需审核）

    以 (recommendation_id, item_id) 为唯一键做 upsert：已存在的更新快照，
    使推荐位数据随客户端同步保持最新。
    """
    if not payload.items:
        return ApiResponse(success=False, message="没有要上报的商品")

    reporter = await _resolve_report_reporter(
        payload, request.headers.get("Authorization"), session
    )
    if reporter is None:
        return ApiResponse(success=False, message="上报凭证无效，请重新激活或登录")

    sources = (
        await session.execute(
            select(OfficialRecommendationSource).where(
                OfficialRecommendationSource.enabled.is_(True)
            )
        )
    ).scalars().all()
    source_map: dict[str, list[int]] = {}
    for src in sources:
        source_map.setdefault(src.account_id, []).append(int(src.recommendation_id))

    item_ids = [str(it.item_id).strip() for it in payload.items if str(it.item_id).strip()]
    existing_rows = (
        await session.execute(
            select(OfficialRecommendationItem).where(OfficialRecommendationItem.item_id.in_(item_ids))
        )
    ).scalars().all()
    existing_map: dict[tuple[int, str], OfficialRecommendationItem] = {
        (int(r.recommendation_id), r.item_id): r for r in existing_rows
    }

    now = datetime.now(timezone.utc)
    created = 0
    updated = 0

    for report in payload.items:
        item_id = str(report.item_id).strip()
        if not item_id:
            continue
        account_id = (report.account_id or "").strip()

        target_recs: set[int] = set()
        if account_id and account_id in source_map:
            target_recs.update(source_map[account_id])
        for (rec_id, existing_item_id) in existing_map.keys():
            if existing_item_id == item_id:
                target_recs.add(rec_id)
        if not target_recs:
            # 既不是来源账号的商品，也没有被后台手动添加过 -> 不上报
            continue

        for rec_id in target_recs:
            row = existing_map.get((rec_id, item_id))
            auto_approved = bool(
                account_id and account_id in source_map and rec_id in source_map[account_id]
            )
            if row is None:
                row = OfficialRecommendationItem(
                    recommendation_id=rec_id,
                    source_type="account" if auto_approved else "item",
                    source_account_id=account_id or None,
                    item_id=item_id,
                    status=_STATUS_APPROVED if auto_approved else _STATUS_PENDING,
                )
                session.add(row)
                existing_map[(rec_id, item_id)] = row
                created += 1
            else:
                # 人工隐藏过的商品不自动改回显示——否则管理员刚隐藏，
                # 下一次客户端同步就把它撤销了（隐藏形同虚设）。
                # 只刷新快照字段，状态与来源保持人工设置。
                if auto_approved and not getattr(row, "hidden_by_admin", False):
                    row.status = _STATUS_APPROVED
                    row.source_type = "account"
                    row.source_account_id = account_id or row.source_account_id
                updated += 1

            row.title = (report.title or row.title or "")[:200]
            if report.price is not None:
                row.price = str(report.price)[:32]
            if report.description is not None:
                row.description = report.description
            if report.images is not None:
                row.images = report.images
            if report.category is not None:
                row.category = str(report.category)[:100]
            row.synced_at = now

    await session.commit()
    logger.info(
        "官方推荐上报: user_id=%s, 收到=%s, 新建=%s, 更新=%s",
        reporter.id, len(payload.items), created, updated,
    )
    return ApiResponse(
        success=True,
        message=f"已上报（新建 {created}，更新 {updated}）",
        data={"created": created, "updated": updated},
    )
