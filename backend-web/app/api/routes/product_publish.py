"""
商品发布 API 路由

功能：
1. 素材库管理（CRUD）
2. 单品发布（触发 Playwright 自动化）
3. 批量发布（后台任务异步执行）
4. 发布日志查询（分页+过滤）
"""
from __future__ import annotations

import asyncio
import json
import hashlib
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from typing import Literal

import uuid

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user, get_db_session
from app.core.paths import UPLOADS_PRODUCTS
from app.services.product_publish_service import (
    ProductMaterialService,
    build_material_content_messages,
    build_material_image_prompt,
    build_material_image_prompt_messages,
    local_product_image_to_data_url,
    parse_material_ai_content,
    persist_ai_generated_image_ref,
    validate_ai_image_ref,
)
from app.services.account_service import AccountService
from app.services.system_setting_service import SystemSettingService
from app.services.publish_batch_status_service import PublishBatchStatusService
from app.services.publish_execution_service import PublishExecutorService, PublishLogService
from app.services.scheduled_batch_log_service import ScheduledBatchLogService
from common.models.user import User, UserRole
from common.db.redis_client import distributed_lock
from common.schemas.common import ApiResponse
from common.services.ai_provider_service import call_ai_text, call_ai_text_stream, generate_ai_image, get_ai_provider_name
from common.services.ai_task_service import AITaskService
from common.services.scheduled_publish_service import (
    ScheduledPublishService,
    serialize_scheduled_publish_task,
)
from common.utils.auth_scope import resolve_owner_scope
from common.utils.local_image_upload import ImageUploadError, save_uploaded_image
from common.utils.time_utils import get_beijing_now_naive
from common.utils.xianyu_utils import extract_account_user_id_from_cookie

DEFAULT_CLOUD_API_BASE_URL = "https://xy.1yxku.com"

def _is_admin(user: User) -> bool:
    """判断用户是否为管理员"""
    return user.role == UserRole.ADMIN


def _is_enabled_account_status(status_value: str | None) -> bool:
    if not status_value:
        return True
    return status_value.strip().lower() not in {"inactive", "disabled", "suspended", "deleted"}


router = APIRouter(prefix="/product-publish", tags=["商品发布"])
cloud_ai_router = APIRouter(prefix="/product-publish", tags=["商品AI生成"])


# ==================== Pydantic 请求 / 响应模型 ====================

class MaterialCreateRequest(BaseModel):
    """创建素材请求"""
    title: str = Field(..., min_length=1, max_length=200, description="商品标题")
    description: str = Field(..., min_length=1, description="商品描述")
    price: float = Field(..., gt=0, description="售价")
    stock: Optional[int] = Field(None, ge=1, description="库存数量；不填按 999。配了 SKU 时以各规格库存之和为准")
    original_price: Optional[float] = Field(None, description="原价（划线价）")
    category: Optional[str] = Field(None, max_length=100, description="商品分类")
    images: List[str] = Field(default=[], description="图片URL列表（最多9张）")
    delivery_method: str = Field("express", description="发货方式：express/pickup")
    postage: float = Field(0, ge=0, description="邮费，0表示包邮")
    address: Optional[str] = Field(None, max_length=200, description="宝贝所在地")
    brand: Optional[str] = Field(None, max_length=100, description="品牌")
    condition: str = Field("全新", description="成色")
    remark: Optional[str] = Field(None, max_length=500, description="备注（内部使用）")
    sku_config: Optional[Dict[str, Any]] = Field(None, description="SKU配置：{specs(≤2组), skus}，发布时写入闲鱼商品规格")


class MaterialUpdateRequest(BaseModel):
    """更新素材请求（所有字段均可选）"""
    title: Optional[str] = Field(None, max_length=200)
    description: Optional[str] = None
    price: Optional[float] = Field(None, gt=0)
    stock: Optional[int] = Field(None, ge=1, description="库存数量；传 null 清空")
    original_price: Optional[float] = None
    category: Optional[str] = None
    images: Optional[List[str]] = None
    delivery_method: Optional[str] = None
    postage: Optional[float] = Field(None, ge=0)
    address: Optional[str] = None
    brand: Optional[str] = None
    condition: Optional[str] = None
    remark: Optional[str] = None
    sku_config: Optional[Dict[str, Any]] = Field(None, description="SKU配置；传 null 或 {} 清除")


class PublishSingleRequest(BaseModel):
    """单品发布请求"""
    account_id: str = Field(..., description="闲鱼账号ID（cookie_id）")
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(...)
    price: float = Field(..., gt=0)
    original_price: Optional[float] = None
    category: Optional[str] = Field(None, description="商品分类")
    images: List[str] = Field(..., min_length=1, description="图片本地路径列表（至少1张）")
    address: Optional[str] = None
    delivery_method: str = Field("express", description="发货方式：express/pickup")
    postage: float = Field(0, ge=0, description="邮费，0表示包邮")
    brand: Optional[str] = Field(None, description="品牌")
    condition: str = Field("全新", description="成色")
    stock: Optional[int] = Field(None, ge=1, description="库存数量；不填按 999。配了 SKU 时以各规格库存之和为准")
    sku_config: Optional[Dict[str, Any]] = Field(None, description="SKU配置：{specs(≤2组), skus}，发布时写入闲鱼商品规格")


class BatchPublishRequest(BaseModel):
    """批量发布请求"""
    account_ids: List[str] = Field(..., min_length=1, description="账号ID列表")
    material_ids: List[int] = Field(..., min_length=1, description="素材ID列表")
    category: str = Field(..., min_length=1, max_length=100, description="发布项目/商品分类")


class ScheduledPublishCreateRequest(BaseModel):
    """创建按账号执行的定时发布任务。"""

    account_id: str = Field(..., min_length=1, max_length=80)
    material_id: int = Field(..., gt=0)
    scheduled_at: datetime
    idempotency_key: Optional[str] = Field(None, max_length=120)
    max_attempts: int = Field(3, ge=1, le=10)


class PublishMaterialRequest(BaseModel):
    """从素材库立即发布。"""

    account_id: str = Field(..., min_length=1, max_length=80)


class MaterialAIGenerateRequest(BaseModel):
    """AI生成并回填商品素材请求"""
    account_id: Optional[str] = Field("", description="兼容旧客户端的关联账号ID")
    mode: Literal["content", "text_to_image", "image_to_image", "white_bg", "scrape_optimize"] = Field(
        "content",
        description="生成模式",
    )
    material_id: Optional[int] = Field(None, description="传入时回填现有素材")
    apply_to_material: bool = Field(True, description="是否把生成结果直接写回现有素材")
    prompt: str = Field("", max_length=2000, description="生成要求")
    product_type: Optional[str] = Field(None, max_length=100, description="商品类型")
    title: Optional[str] = Field(None, max_length=200, description="当前标题")
    description: Optional[str] = Field(None, description="当前描述")
    price: Optional[float] = Field(None, gt=0, description="当前售价")
    category: Optional[str] = Field(None, max_length=100, description="商品分类")
    brand: Optional[str] = Field(None, max_length=100, description="品牌")
    condition: Optional[str] = Field(None, max_length=20, description="成色")
    images: List[str] = Field(default_factory=list, description="图片URL或本机商品上传图片")
    size: str = Field("1024x1024", max_length=32, description="生图尺寸")
    request_id: Optional[str] = Field(None, max_length=64, description="客户端幂等请求ID")
    stream: bool = Field(False, description="是否流式返回文案生成过程")
    return_image_data: bool = Field(False, description="本地客户端回存图片时返回data URL")


def _is_expired_user(user: User) -> bool:
    return bool(user.expire_at and user.expire_at <= get_beijing_now_naive())


def _material_charge_kind(mode: str) -> str:
    return "content" if mode == "content" else "image"


def _material_ai_task_id(user_id: int, request_id: str | None) -> str | None:
    cleaned = str(request_id or "").strip()
    if not cleaned:
        return None
    digest = hashlib.sha256(f"{user_id}:product_material:{cleaned}".encode("utf-8")).hexdigest()
    return digest


def _is_local_client_runtime() -> bool:
    return os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"


def _cloud_api_base_url() -> str:
    return (os.environ.get("CLOUD_API_BASE_URL") or DEFAULT_CLOUD_API_BASE_URL).strip().rstrip("/")


async def _save_local_material_ai_result(
    result: dict[str, Any],
    *,
    req: MaterialAIGenerateRequest,
    material: Any,
    session: AsyncSession,
) -> dict[str, Any]:
    """Persist cloud-generated images and optional material changes in the local client."""
    payload = dict(result)
    if req.mode != "content":
        images = payload.get("images")
        if not isinstance(images, list) or not images:
            raise ValueError("云端AI生图结果为空")
        payload["images"] = [
            persist_ai_generated_image_ref(str(ref), UPLOADS_PRODUCTS)
            for ref in images[:9]
        ]

    if req.apply_to_material and material is not None:
        if req.mode == "content":
            material.title = str(payload.get("title") or material.title)
            material.description = str(payload.get("description") or material.description)
        else:
            material.images = list(dict.fromkeys([*(material.images or []), *payload["images"]]))[:9]
        await session.commit()
    return payload


async def _generate_material_ai_via_cloud(
    req: MaterialAIGenerateRequest,
    *,
    authorization: str,
    material: Any,
    session: AsyncSession,
) -> ApiResponse:
    payload = req.model_dump()
    payload["material_id"] = None
    payload["apply_to_material"] = False
    # 线上旧版云端的非流式文本提取会吞掉换行；内容生成复用已验证的 SSE 路径。
    payload["stream"] = req.mode == "content"
    payload["return_image_data"] = True
    if req.mode in {"image_to_image", "white_bg", "scrape_optimize"}:
        payload["images"] = [
            local_product_image_to_data_url(ref, UPLOADS_PRODUCTS)
            for ref in payload.get("images", [])
        ]

    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                f"{_cloud_api_base_url()}/api/v1/product-publish/materials/ai-generate",
                headers={"Authorization": authorization},
                json=payload,
            )
        if "text/event-stream" in (response.headers.get("content-type") or "").lower():
            done_data: dict[str, Any] | None = None
            error_message = ""
            current_event = "message"
            for line in response.text.splitlines():
                line = line.strip()
                if line.startswith("event:"):
                    current_event = line[6:].strip()
                    continue
                if not line.startswith("data:"):
                    continue
                try:
                    event_data = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if current_event == "done" and isinstance(event_data, dict):
                    done_data = event_data
                elif current_event == "error" and isinstance(event_data, dict):
                    error_message = str(event_data.get("message") or "云端AI生成失败")
            if error_message:
                remote = {"success": False, "message": error_message}
            elif done_data is not None:
                remote = {"success": True, "message": "AI素材生成成功", "data": done_data}
            else:
                remote = {"success": False, "message": "云端AI服务未返回结果"}
        else:
            remote = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        return ApiResponse(success=False, message=f"云端AI服务不可用: {exc}")

    if not isinstance(remote, dict):
        return ApiResponse(success=False, message="云端AI服务返回异常")
    if not response.is_success or not remote.get("success"):
        return ApiResponse(success=False, message=str(remote.get("message") or "云端AI生成失败"))

    data = remote.get("data")
    if not isinstance(data, dict):
        return ApiResponse(success=False, message="云端AI服务未返回结果")
    try:
        local_data = await _save_local_material_ai_result(
            data,
            req=req,
            material=material,
            session=session,
        )
    except ValueError as exc:
        return ApiResponse(success=False, message=str(exc))
    return ApiResponse(success=True, message=str(remote.get("message") or "AI素材生成成功"), data=local_data)


async def _load_stage5_ai_settings(session: AsyncSession) -> dict[str, Any]:
    settings = await SystemSettingService(session).list_settings()
    timeout_raw = str(settings.get("ai.timeout_seconds") or "60").strip()
    try:
        timeout_seconds = int(timeout_raw)
    except ValueError:
        timeout_seconds = 60
    timeout_seconds = max(5, min(timeout_seconds, 300))
    failover_enabled = str(settings.get("ai.failover_enabled") or "true").strip().lower() in {"true", "1", "yes", "on"}
    return {
        "timeout_seconds": timeout_seconds,
        "failover_enabled": failover_enabled,
        "price_content": str(settings.get("ai.price.content") or "0").strip() or "0",
        "price_image": str(settings.get("ai.price.image") or "0").strip() or "0",
    }


def _build_image_ai_settings(settings: dict[str, Any], prefix: str) -> dict[str, Any] | None:
    api_key = str(settings.get(f"{prefix}.api_key") or "").strip()
    if not api_key:
        return None
    return {
        "provider_type": str(settings.get(f"{prefix}.provider_type") or "openai_compatible").strip(),
        "model_name": str(settings.get(f"{prefix}.model_name") or "gpt-image-1").strip(),
        "api_key": api_key,
        "base_url": str(settings.get(f"{prefix}.base_url") or "").strip(),
    }


def _build_text_ai_settings(settings: dict[str, Any], prefix: str) -> dict[str, Any] | None:
    api_key = str(settings.get(f"{prefix}.api_key") or "").strip()
    if not api_key:
        return None
    return {
        "provider_type": str(settings.get(f"{prefix}.provider_type") or "openai_compatible").strip(),
        "model_name": str(settings.get(f"{prefix}.model_name") or "qwen-plus").strip(),
        "api_key": api_key,
        "base_url": str(settings.get(f"{prefix}.base_url") or "").strip(),
        "reasoning_effort": str(settings.get(f"{prefix}.reasoning_effort") or "").strip(),
    }


async def _load_material_text_ai_settings(
    session: AsyncSession,
) -> tuple[dict[str, Any], dict[str, Any] | None, str, str | None]:
    settings = await SystemSettingService(session).list_settings()
    primary_settings = _build_text_ai_settings(settings, "ai.text")
    if primary_settings is None:
        raise ValueError("请先在系统设置中配置AI文案主通道")

    fallback_settings = _build_text_ai_settings(settings, "ai.text.fallback")
    primary_provider = get_ai_provider_name(
        primary_settings.get("provider_type"),
        primary_settings.get("base_url"),
        primary_settings.get("model_name"),
    )
    fallback_provider = None
    if fallback_settings is not None:
        fallback_provider = get_ai_provider_name(
            fallback_settings.get("provider_type"),
            fallback_settings.get("base_url"),
            fallback_settings.get("model_name"),
        )
    return primary_settings, fallback_settings, primary_provider, fallback_provider


async def _load_material_image_ai_settings(
    session: AsyncSession,
) -> tuple[dict[str, Any], dict[str, Any] | None, str, str | None]:
    settings = await SystemSettingService(session).list_settings()
    primary_settings = _build_image_ai_settings(settings, "ai.image")
    if primary_settings is None:
        raise ValueError("请先在系统设置中配置AI图片主通道")

    fallback_settings = _build_image_ai_settings(settings, "ai.image.fallback")
    primary_provider = get_ai_provider_name(
        primary_settings.get("provider_type"),
        primary_settings.get("base_url"),
        primary_settings.get("model_name"),
    )
    fallback_provider = None
    if fallback_settings is not None:
        fallback_provider = get_ai_provider_name(
            fallback_settings.get("provider_type"),
            fallback_settings.get("base_url"),
            fallback_settings.get("model_name"),
        )
    return primary_settings, fallback_settings, primary_provider, fallback_provider


def _material_ai_payload(req: MaterialAIGenerateRequest, material: Any = None) -> dict[str, Any]:
    return {
        "mode": req.mode,
        "prompt": req.prompt,
        "product_type": req.product_type or req.category or (material.category if material else None),
        "title": req.title if req.title is not None else (material.title if material else ""),
        "description": req.description if req.description is not None else (material.description if material else ""),
        "price": req.price if req.price is not None else (float(material.price) if material and material.price is not None else None),
        "category": req.category if req.category is not None else (material.category if material else None),
        "brand": req.brand if req.brand is not None else (material.brand if material else None),
        "condition": req.condition if req.condition is not None else (material.condition if material else None),
        "images": req.images or (material.images if material else []),
    }


# ==================== 素材库接口 ====================

@router.post("/materials", response_model=ApiResponse)
async def create_material(
    req: MaterialCreateRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """创建商品素材"""
    svc = ProductMaterialService(session)
    material = await svc.create(current_user.id, req.model_dump())
    return ApiResponse(success=True, message="素材创建成功", data={"id": material.id})


@router.get("/materials", response_model=ApiResponse)
async def list_materials(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, description="每页条数"),
    title: str = Query(None, description="标题模糊搜索"),
    category: str = Query(None, description="分类筛选"),
    condition: str = Query(None, description="成色筛选"),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """分页查询素材列表（管理员可查看所有用户的素材）"""
    svc = ProductMaterialService(session)
    # 管理员查看全部，普通用户只看自己的
    query_user_id = None if _is_admin(current_user) else current_user.id
    data = await svc.list_materials(
        query_user_id, page=page, page_size=page_size,
        title=title, category=category, condition=condition,
    )
    # 管理员场景：批量补充用户名
    if _is_admin(current_user) and data.get("list"):
        from sqlalchemy import select
        user_ids = list({m["user_id"] for m in data["list"]})
        stmt = select(User.id, User.username).where(User.id.in_(user_ids))
        rows = (await session.execute(stmt)).all()
        name_map = {r.id: r.username for r in rows}
        for m in data["list"]:
            m["username"] = name_map.get(m["user_id"], "未知用户")
    return ApiResponse(success=True, message="查询成功", data=data)


class BatchDeleteRequest(BaseModel):
    """批量删除素材请求"""
    ids: List[int] = Field(..., min_length=1, description="素材ID列表")


@router.post("/materials/batch-delete", response_model=ApiResponse)
async def batch_delete_materials(
    req: BatchDeleteRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """批量删除素材（管理员可删除任意素材）"""
    svc = ProductMaterialService(session)
    query_user_id = None if _is_admin(current_user) else current_user.id
    count = await svc.batch_delete(req.ids, query_user_id)
    return ApiResponse(success=True, message=f"成功删除 {count} 条素材", data={"deleted_count": count})


@router.post("/materials/ai-generate", response_model=ApiResponse)
@cloud_ai_router.post("/materials/ai-generate", response_model=ApiResponse)
async def generate_material_ai(
    req: MaterialAIGenerateRequest,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any] | StreamingResponse:
    """复用统一AI任务链路生成商品内容或图片，并可回填现有素材。"""
    if _is_expired_user(current_user):
        return ApiResponse(success=False, message="账号已到期，请重新激活或续期后再使用AI生成")

    material_svc = ProductMaterialService(session)
    query_user_id = None if _is_admin(current_user) else current_user.id
    material = None
    if req.material_id is not None:
        material = await material_svc.get(req.material_id, query_user_id)
        if not material:
            return ApiResponse(success=False, message="素材不存在或无权访问")

    if _is_local_client_runtime():
        authorization = request.headers.get("Authorization", "").strip()
        if not authorization.lower().startswith("bearer "):
            return ApiResponse(success=False, message="请重新登录后再使用AI生成")
        return await _generate_material_ai_via_cloud(
            req,
            authorization=authorization,
            material=material,
            session=session,
        )

    try:
        stage5_settings = await _load_stage5_ai_settings(session)
        if req.mode == "content":
            primary_settings, fallback_settings, primary_provider, fallback_provider = await _load_material_text_ai_settings(session)
        else:
            primary_settings, fallback_settings, primary_provider, fallback_provider = await _load_material_image_ai_settings(session)
        if not stage5_settings["failover_enabled"]:
            fallback_settings = None
            fallback_provider = None
        payload = _material_ai_payload(req, material)
        input_image_refs = []
        if req.mode in {"image_to_image", "white_bg", "scrape_optimize"}:
            material_image_refs = set(material.images or []) if material else set()
            if material is None and any(str(ref).startswith("/static/") for ref in payload["images"]):
                raise ValueError("本机商品图片需要先保存到素材库后再处理")
            if material is not None:
                unauthorized_local_refs = [
                    str(ref)
                    for ref in payload["images"]
                    if str(ref).startswith("/static/") and ref not in material_image_refs
                ]
                if unauthorized_local_refs:
                    raise ValueError("图片不属于当前素材，无法处理")
            input_image_refs = [
                local_product_image_to_data_url(ref, UPLOADS_PRODUCTS)
                for ref in payload["images"]
            ]
            input_image_refs = [validate_ai_image_ref(ref) for ref in input_image_refs]
        if req.mode in {"image_to_image", "white_bg", "scrape_optimize"} and not input_image_refs:
            return ApiResponse(success=False, message="该图片生成模式至少需要一张商品图片")
    except ValueError as exc:
        return ApiResponse(success=False, message=str(exc))

    task_service = AITaskService(session)
    task = await task_service.create_task(
        owner_id=int(current_user.id),
        task_type=f"product_material_{req.mode}",
        primary_provider=primary_provider,
        fallback_provider=fallback_provider,
        task_id=_material_ai_task_id(int(current_user.id), req.request_id),
    )
    result_payload: dict[str, Any] = {}

    async def run_content(settings: dict[str, Any], *, on_chunk=None) -> str:
        messages = build_material_content_messages(payload)
        if on_chunk is None:
            return await call_ai_text(
                settings,
                messages,
                max_tokens=1200,
                temperature=0.6,
                timeout_seconds=stage5_settings["timeout_seconds"],
            )
        return await call_ai_text_stream(
            settings,
            messages,
            max_tokens=1200,
            temperature=0.6,
            timeout_seconds=stage5_settings["timeout_seconds"],
            on_chunk=on_chunk,
        )

    async def run_image(settings: dict[str, Any]) -> str:
        optimized_prompt = ""
        if input_image_refs:
            optimized_prompt = await call_ai_text(
                settings,
                build_material_image_prompt_messages(payload, input_image_refs),
                max_tokens=800,
                temperature=0.3,
                timeout_seconds=stage5_settings["timeout_seconds"],
            )
        image_prompt = build_material_image_prompt(payload, optimized_prompt)
        image_refs = await generate_ai_image(
            settings,
            image_prompt,
            size=req.size,
            timeout_seconds=stage5_settings["timeout_seconds"],
        )
        return json.dumps({"prompt": image_prompt, "images": image_refs}, ensure_ascii=False)

    async def build_result_payload(raw_result: str) -> dict[str, Any]:
        if req.mode == "content":
            content = parse_material_ai_content(raw_result)
            return content

        image_result = json.loads(raw_result)
        raw_images = image_result.get("images") if isinstance(image_result, dict) else None
        if not isinstance(raw_images, list) or not raw_images:
            raise ValueError("AI生图结果为空")
        saved_images = (
            [validate_ai_image_ref(str(ref)) for ref in raw_images[:9]]
            if req.return_image_data
            else [persist_ai_generated_image_ref(str(ref), UPLOADS_PRODUCTS) for ref in raw_images[:9]]
        )
        return {"prompt": image_result.get("prompt", ""), "images": saved_images}

    async def persist_material_result(generated_payload: dict[str, Any]) -> None:
        if not req.apply_to_material or req.material_id is None:
            return
        if req.mode == "content":
            target = await material_svc.get(req.material_id, query_user_id)
            if not target:
                raise ValueError("素材已不存在或无权写入")
            target.title = generated_payload["title"]
            target.description = generated_payload["description"]
            return

        target = await material_svc.get(req.material_id, query_user_id)
        if not target:
            raise ValueError("素材已不存在或无权写入")
        merged_images = list(dict.fromkeys([*(target.images or []), *generated_payload["images"]]))[:9]
        target.images = merged_images

    async def persist_and_charge(raw_result: str) -> None:
        generated_payload = await build_result_payload(raw_result)
        charge_kind = _material_charge_kind(req.mode)
        charge_amount = (
            stage5_settings["price_content"]
            if charge_kind == "content"
            else stage5_settings["price_image"]
        )
        await task_service.charge_task_once(
            task.id,
            owner_id=int(current_user.id),
            amount=charge_amount,
            business_type=f"product_material_{charge_kind}",
            before_commit=lambda: persist_material_result(generated_payload),
        )
        result_payload.update(generated_payload)

    def summarize_task_result(raw_result: str) -> str:
        if req.mode == "content":
            return raw_result
        image_result = json.loads(raw_result)
        images = image_result.get("images") if isinstance(image_result, dict) else []
        return json.dumps(
            {"mode": req.mode, "image_count": len(images) if isinstance(images, list) else 0},
            ensure_ascii=False,
        )

    if req.mode == "content" and req.stream:
        async def stream_content():
            queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
            emitted_any = False

            async def push_event(event_type: str, data: dict[str, Any]) -> None:
                await queue.put({"event": event_type, "data": data})

            async def on_chunk(chunk: str) -> None:
                nonlocal emitted_any
                emitted_any = True
                await push_event("chunk", {"text": chunk})

            async def run_stream() -> None:
                nonlocal emitted_any
                try:
                    async with distributed_lock(f"ai_task:{task.id}", expire=180, blocking=False) as lock:
                        if not lock.is_locked:
                            await push_event("error", {"message": f"AI任务正在执行: {task.id}"})
                            return

                        current_task = await task_service.get_task(task.id)
                        if current_task is None:
                            raise ValueError(f"AI任务不存在: {task.id}")
                        if current_task.state == "success":
                            raw_result = current_task.result_text or ""
                            if raw_result:
                                await on_chunk(raw_result)
                            result_payload.update(await build_result_payload(raw_result))
                            await push_event(
                                "done",
                                {
                                    "task_id": task.id,
                                    "provider": current_task.active_provider,
                                    "mode": req.mode,
                                    "material_id": req.material_id,
                                    "title": result_payload.get("title", ""),
                                    "description": result_payload.get("description", ""),
                                },
                            )
                            return
                        if current_task.state == "failed":
                            await push_event("error", {"message": current_task.error_message or "AI任务已失败"})
                            return

                        await task_service.transition_task(task.id, {"pending"}, "primary", provider=primary_provider)
                        try:
                            result = await run_content(primary_settings, on_chunk=on_chunk)
                        except Exception as primary_error:
                            if not fallback_provider or fallback_settings is None or emitted_any:
                                await task_service.transition_task(
                                    task.id,
                                    {"primary"},
                                    "failed",
                                    error_message=str(primary_error) or type(primary_error).__name__,
                                )
                                await push_event("error", {"message": str(primary_error) or type(primary_error).__name__})
                                return
                            emitted_any = False
                            await task_service.transition_task(task.id, {"primary"}, "fallback", provider=fallback_provider)
                            result = await run_content(fallback_settings, on_chunk=on_chunk)

                        await persist_and_charge(result)
                        await task_service.transition_task(
                            task.id,
                            {"primary", "fallback"},
                            "success",
                            result_text=result,
                        )
                        finished_task = await task_service.get_task(task.id)
                        active_provider = finished_task.active_provider if finished_task else primary_provider
                        await push_event(
                            "done",
                            {
                                "task_id": task.id,
                                "provider": active_provider,
                                "mode": req.mode,
                                "material_id": req.material_id,
                                "title": result_payload.get("title", ""),
                                "description": result_payload.get("description", ""),
                            },
                        )
                except Exception as exc:
                    try:
                        await task_service.transition_task(
                            task.id,
                            {"pending", "primary", "fallback"},
                            "failed",
                            error_message=str(exc) or type(exc).__name__,
                        )
                    except Exception:
                        pass
                    await push_event("error", {"message": f"{type(exc).__name__}: {exc}"})
                finally:
                    await queue.put(None)

            worker = asyncio.create_task(run_stream())
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield f"event: {item['event']}\ndata: {json.dumps(item['data'], ensure_ascii=False)}\n\n"
                await worker
            finally:
                if not worker.done():
                    worker.cancel()

        return StreamingResponse(
            stream_content(),
            media_type="text/event-stream; charset=utf-8",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    try:
        run = run_content if req.mode == "content" else run_image
        result = await task_service.run_with_fallback(
            task_id=task.id,
            primary_provider=primary_provider,
            primary_call=lambda: run(primary_settings),
            fallback_provider=fallback_provider,
            fallback_call=(lambda: run(fallback_settings)) if fallback_settings else None,
            on_success=persist_and_charge,
            result_text_transform=summarize_task_result,
        )
    except Exception as exc:
        return ApiResponse(
            success=False,
            message=f"AI素材生成失败: {str(exc) or type(exc).__name__}",
            data={"task_id": task.id},
        )

    finished_task = await task_service.get_task(task.id)
    active_provider = finished_task.active_provider if finished_task else primary_provider
    result_payload["task_id"] = task.id
    result_payload["provider"] = active_provider
    result_payload["mode"] = req.mode
    result_payload["material_id"] = req.material_id
    return ApiResponse(success=True, message="AI素材生成成功", data=result_payload)


@router.get("/materials/{material_id}", response_model=ApiResponse)
async def get_material(
    material_id: int,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """获取单条素材详情（管理员可访问任意素材）"""
    svc = ProductMaterialService(session)
    query_user_id = None if _is_admin(current_user) else current_user.id
    material = await svc.get(material_id, query_user_id)
    if not material:
        return ApiResponse(success=False, message="素材不存在或无权访问")
    from app.services.product_publish_service import _material_to_dict
    return ApiResponse(success=True, message="查询成功", data=_material_to_dict(material))


@router.put("/materials/{material_id}", response_model=ApiResponse)
async def update_material(
    material_id: int,
    req: MaterialUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """更新素材信息（管理员可修改任意素材）"""
    svc = ProductMaterialService(session)
    query_user_id = None if _is_admin(current_user) else current_user.id
    updated = await svc.update(
        material_id,
        query_user_id,
        # exclude_unset：显式传 null 的字段（如 sku_config）也能到达服务层做清除
        req.model_dump(exclude_unset=True),
    )
    if not updated:
        return ApiResponse(success=False, message="素材不存在或无权修改")
    return ApiResponse(success=True, message="素材更新成功")


@router.delete("/materials/{material_id}", response_model=ApiResponse)
async def delete_material(
    material_id: int,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """删除素材（管理员可删除任意素材）"""
    svc = ProductMaterialService(session)
    query_user_id = None if _is_admin(current_user) else current_user.id
    deleted = await svc.delete(material_id, query_user_id)
    if not deleted:
        return ApiResponse(success=False, message="素材不存在或无权删除")
    return ApiResponse(success=True, message="素材删除成功")


# ==================== 发布接口 ====================

@router.post("/publish/single", response_model=ApiResponse)
async def publish_single(
    req: PublishSingleRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """单品发布（同步执行，等待 Playwright 完成后返回结果）
    
    注意：发布操作会启动无头浏览器，耗时约 30-60 秒，请前端设置合适的超时时间。
    """
    svc = PublishExecutorService(session)
    result = await svc.publish_single(
        user_id=current_user.id,
        account_id=req.account_id,
        item_data=req.model_dump(),
    )
    return ApiResponse(
        success=result.get("success", False),
        message=result.get("message", ""),
        data={
            "item_url": result.get("item_url"),
            "item_id": result.get("item_id"),
            "log_id": result.get("log_id"),
            "sync_status": result.get("sync_status"),
            "sync_message": result.get("sync_message"),
            "sync_total_count": result.get("sync_total_count"),
            "sync_saved_count": result.get("sync_saved_count"),
        },
    )


@router.post("/publish/batch", response_model=ApiResponse)
async def publish_batch(
    req: BatchPublishRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """批量发布（后台异步执行，立即返回 batch_id）
    
    前端通过 GET /publish/batch/{batch_id}/status 查询进度。
    后台会按账号循环，每个账号依次发布所有素材，复用同一浏览器实例。
    """
    category = req.category.strip()
    if not category:
        return ApiResponse(success=False, message="请选择发布项目")

    account_ids = list(dict.fromkeys(account_id.strip() for account_id in req.account_ids if account_id and account_id.strip()))
    if not account_ids:
        return ApiResponse(success=False, message="请选择至少一个账号")

    account_svc = AccountService(session)
    accounts = await account_svc.get_accounts_for_user(current_user.id, account_ids)
    account_map = {account.account_id: account for account in accounts}
    invalid_account_messages: list[str] = []
    seen_cookie_identity: dict[str, str] = {}
    embedded_account_context = os.getenv("LOCAL_CLIENT_MODE", "").strip().lower() == "true"
    for account_id in account_ids:
        account = account_map.get(account_id)
        if account is None:
            invalid_account_messages.append(f"{account_id}：账号不存在或无权使用")
            continue
        if not _is_enabled_account_status(account.status):
            invalid_account_messages.append(f"{account_id}：账号未启用")
            continue
        if embedded_account_context:
            continue
        cookie_value = (account.cookie or "").strip()
        if not cookie_value:
            invalid_account_messages.append(f"{account_id}：账号 Cookie 为空")
            continue

        cookie_unb = extract_account_user_id_from_cookie(cookie_value)
        expected_unb = str(account.unb or "").strip()
        if expected_unb and cookie_unb and cookie_unb != expected_unb:
            invalid_account_messages.append(f"{account_id}：Cookie 登录账号 {cookie_unb} 与绑定账号不一致")
            continue

        cookie_identity = cookie_unb or cookie_value
        duplicate_account_id = seen_cookie_identity.get(cookie_identity)
        if duplicate_account_id:
            invalid_account_messages.append(f"{account_id}：与账号 {duplicate_account_id} 使用同一个登录 Cookie")
            continue
        seen_cookie_identity[cookie_identity] = account_id

    if invalid_account_messages:
        suffix = "" if len(invalid_account_messages) <= 3 else f"；另有 {len(invalid_account_messages) - 3} 个账号异常"
        return ApiResponse(
            success=False,
            message=f"批量发布提交失败：{'；'.join(invalid_account_messages[:3])}{suffix}",
        )

    mat_svc = ProductMaterialService(session)
    from app.services.product_publish_service import _material_to_dict
    materials = [
        {**_material_to_dict(m), "category": category}
        for m in await mat_svc.list_by_ids(req.material_ids, current_user.id)
    ]

    if not materials:
        return ApiResponse(success=False, message="没有找到有效的素材")

    batch_id = str(uuid.uuid4())
    await PublishBatchStatusService.init_batch(
        batch_id=batch_id,
        account_ids=account_ids,
        material_count=len(materials),
    )

    # 创建后台任务
    background_tasks.add_task(
        _run_batch_publish_background,
        user_id=current_user.id,
        account_ids=account_ids,
        materials=materials,
        batch_id=batch_id,
    )

    return ApiResponse(
        success=True,
        message=f"批量发布任务已提交，共 {len(account_ids)} 个账号 × {len(materials)} 件商品",
        data={
            "batch_id": batch_id,
            "total": len(account_ids) * len(materials),
            "category": category,
        },
    )


@router.get("/publish/batch/{batch_id}/status", response_model=ApiResponse)
async def get_batch_status(
    batch_id: str,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """查询批量发布任务进度"""
    from sqlalchemy import select, func
    from common.models.publish_log import PublishLog

    unknown_sync_message = "批量任务同步状态缓存不存在，无法判断自动获取商品结果"

    stmt = select(
        PublishLog.status,
        func.count().label("cnt"),
    ).where(
        PublishLog.batch_id == batch_id,
        PublishLog.user_id == current_user.id,
    ).group_by(PublishLog.status)

    rows = (await session.execute(stmt)).all()
    counts = {r.status: r.cnt for r in rows}

    account_stmt = select(
        PublishLog.account_id,
        PublishLog.status,
        func.count().label("cnt"),
    ).where(
        PublishLog.batch_id == batch_id,
        PublishLog.user_id == current_user.id,
    ).group_by(PublishLog.account_id, PublishLog.status)
    account_rows = (await session.execute(account_stmt)).all()

    account_count_map: Dict[str, Dict[str, int]] = {}
    for row in account_rows:
        status_map = account_count_map.setdefault(row.account_id, {})
        status_map[row.status] = int(row.cnt)

    total = sum(counts.values())
    success = counts.get("success", 0)
    failed = counts.get("failed", 0)
    manual_required = counts.get("manual_required", 0)
    publishing = counts.get("publishing", 0)
    pending = counts.get("pending", 0)
    batch_snapshot = await PublishBatchStatusService.get_batch_snapshot(batch_id)

    if batch_snapshot is None:
        if total == 0:
            return ApiResponse(success=False, message="批量任务不存在或状态已失效")
        account_statuses: List[Dict[str, Any]] = []
        for account_id, status_map in account_count_map.items():
            account_total = sum(int(value or 0) for value in status_map.values())
            account_success = int(status_map.get("success", 0))
            account_failed = int(status_map.get("failed", 0))
            account_manual_required = int(status_map.get("manual_required", 0))
            account_publishing = int(status_map.get("publishing", 0))
            account_pending = int(status_map.get("pending", 0))
            account_statuses.append(
                {
                    "account_id": account_id,
                    "total": account_total,
                    "success": account_success,
                    "failed": account_failed,
                    "manual_required": account_manual_required,
                    "publishing": account_publishing,
                    "pending": account_pending,
                    "sync_status": "unknown",
                    "sync_message": unknown_sync_message,
                    "sync_total_count": 0,
                    "sync_saved_count": 0,
                }
            )
        return ApiResponse(
            success=True,
            message="查询成功",
            data={
                "batch_id": batch_id,
                "total": total,
                "success": success,
                "failed": failed,
                "manual_required": manual_required,
                "publishing": publishing,
                "pending": pending,
                "finished": total > 0 and (publishing + pending) == 0,
                "needs_manual_action": manual_required > 0,
                "account_statuses": account_statuses,
            },
        )

    account_statuses: List[Dict[str, Any]] = []
    if batch_snapshot:
        material_count = int(batch_snapshot.get("material_count") or 0)
        account_order = batch_snapshot.get("account_order") or []
        account_sync_map = batch_snapshot.get("accounts") or {}
        expected_total = material_count * len(account_order)
        if expected_total > total:
            total = expected_total
            pending = max(total - success - failed - manual_required - publishing, 0)

        for account_id in account_order:
            status_map = account_count_map.get(account_id, {})
            account_total = material_count if material_count > 0 else sum(status_map.values())
            account_success = int(status_map.get("success", 0))
            account_failed = int(status_map.get("failed", 0))
            account_manual_required = int(status_map.get("manual_required", 0))
            account_publishing = int(status_map.get("publishing", 0))
            account_pending = max(
                account_total - account_success - account_failed - account_manual_required - account_publishing,
                0,
            )
            sync_info = account_sync_map.get(account_id, {})
            account_statuses.append(
                {
                    "account_id": account_id,
                    "total": account_total,
                    "success": account_success,
                    "failed": account_failed,
                    "manual_required": account_manual_required,
                    "publishing": account_publishing,
                    "pending": account_pending,
                    "sync_status": sync_info.get("sync_status", "pending"),
                    "sync_message": sync_info.get("sync_message", "等待该账号发布完成后自动获取商品"),
                    "sync_total_count": int(sync_info.get("sync_total_count") or 0),
                    "sync_saved_count": int(sync_info.get("sync_saved_count") or 0),
                }
            )

        extra_account_ids = [account_id for account_id in account_count_map.keys() if account_id not in set(account_order)]
        for account_id in extra_account_ids:
            status_map = account_count_map.get(account_id, {})
            account_total = sum(status_map.values())
            account_success = int(status_map.get("success", 0))
            account_failed = int(status_map.get("failed", 0))
            account_manual_required = int(status_map.get("manual_required", 0))
            account_publishing = int(status_map.get("publishing", 0))
            account_pending = int(status_map.get("pending", 0))
            account_statuses.append(
                {
                    "account_id": account_id,
                    "total": account_total,
                    "success": account_success,
                    "failed": account_failed,
                    "manual_required": account_manual_required,
                    "publishing": account_publishing,
                    "pending": account_pending,
                    "sync_status": "unknown",
                    "sync_message": unknown_sync_message,
                    "sync_total_count": 0,
                    "sync_saved_count": 0,
                }
            )
    sync_finished = all(
        account_status.get("sync_status") in {"success", "failed", "skipped", "unknown"}
        for account_status in account_statuses
    ) if account_statuses else True

    return ApiResponse(
        success=True,
        message="查询成功",
        data={
            "batch_id": batch_id,
            "total": total,
            "success": success,
            "failed": failed,
            "manual_required": manual_required,
            "publishing": publishing,
            "pending": pending,
            "finished": total > 0 and (publishing + pending) == 0 and sync_finished,
            "needs_manual_action": manual_required > 0,
            "account_statuses": account_statuses,
        },
    )


@router.post("/publish/material/{material_id}", response_model=ApiResponse)
async def publish_material(
    material_id: int,
    req: PublishMaterialRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """从素材库立即发布，保持素材与账号归属校验。"""
    material_service = ProductMaterialService(session)
    material = await material_service.get(material_id, current_user.id)
    if not material:
        return ApiResponse(success=False, message="素材不存在或无权使用")
    from app.services.product_publish_service import _material_to_dict

    item_data = _material_to_dict(material)
    item_data["account_id"] = req.account_id
    result = await PublishExecutorService(session).publish_single(
        user_id=current_user.id,
        account_id=req.account_id,
        item_data=item_data,
    )
    return ApiResponse(
        success=result.get("success", False),
        message=result.get("message", ""),
        data={
            "material_id": material_id,
            "item_url": result.get("item_url"),
            "item_id": result.get("item_id"),
            "log_id": result.get("log_id"),
            "sync_status": result.get("sync_status"),
            "sync_message": result.get("sync_message"),
        },
    )


# ==================== 定时发布任务接口 ====================

@router.post("/publish/scheduled", response_model=ApiResponse)
async def create_scheduled_publish(
    req: ScheduledPublishCreateRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """创建按账号执行的定时发布任务。"""
    try:
        task = await ScheduledPublishService(session).create(
            owner_id=current_user.id,
            account_id=req.account_id,
            material_id=req.material_id,
            scheduled_at=req.scheduled_at,
            idempotency_key=req.idempotency_key,
            max_attempts=req.max_attempts,
        )
    except ValueError as exc:
        return ApiResponse(success=False, message=str(exc))
    return ApiResponse(
        success=True,
        message="定时发布任务已创建",
        data=serialize_scheduled_publish_task(task),
    )


@router.get("/publish/scheduled", response_model=ApiResponse)
async def list_scheduled_publish(
    task_status: Optional[str] = Query(None, alias="status"),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """查询当前用户的定时发布任务。"""
    tasks = await ScheduledPublishService(session).list(current_user.id, status=task_status)
    return ApiResponse(
        success=True,
        message="查询成功",
        data={"list": [serialize_scheduled_publish_task(task) for task in tasks]},
    )


@router.post("/publish/scheduled/{task_id}/pause", response_model=ApiResponse)
async def pause_scheduled_publish(
    task_id: int,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    task = await ScheduledPublishService(session).pause(current_user.id, task_id)
    if not task:
        return ApiResponse(success=False, message="任务不存在、已执行或当前状态不可暂停")
    return ApiResponse(success=True, message="定时发布任务已暂停", data=serialize_scheduled_publish_task(task))


@router.post("/publish/scheduled/{task_id}/cancel", response_model=ApiResponse)
async def cancel_scheduled_publish(
    task_id: int,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    task = await ScheduledPublishService(session).cancel(current_user.id, task_id)
    if not task:
        return ApiResponse(success=False, message="任务不存在、已执行或当前状态不可取消")
    return ApiResponse(success=True, message="定时发布任务已取消", data=serialize_scheduled_publish_task(task))


@router.post("/publish/scheduled/{task_id}/retry", response_model=ApiResponse)
async def retry_scheduled_publish(
    task_id: int,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    task = await ScheduledPublishService(session).retry(current_user.id, task_id)
    if not task:
        return ApiResponse(success=False, message="任务不存在或当前状态不可重试")
    return ApiResponse(success=True, message="定时发布任务已重新排队", data=serialize_scheduled_publish_task(task))


# ==================== 发布日志接口 ====================

@router.get("/logs", response_model=ApiResponse)
async def list_publish_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20),
    account_id: Optional[str] = Query(None, description="按账号过滤"),
    status: Optional[str] = Query(None, description="按状态过滤：pending/publishing/success/failed"),
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """分页查询发布日志（管理员可查看所有用户的发布日志）"""
    svc = PublishLogService(session)
    # 管理员查看全部，普通用户只看自己的
    query_user_id = None if _is_admin(current_user) else current_user.id
    data = await svc.list_logs(
        user_id=query_user_id,
        page=page,
        page_size=page_size,
        account_id=account_id,
        status=status,
    )
    # 管理员场景：批量补充用户名
    if _is_admin(current_user) and data.get("list"):
        from sqlalchemy import select
        user_ids = list({log["user_id"] for log in data["list"]})
        stmt = select(User.id, User.username).where(User.id.in_(user_ids))
        rows = (await session.execute(stmt)).all()
        name_map = {r.id: r.username for r in rows}
        for log in data["list"]:
            log["username"] = name_map.get(log["user_id"], "未知用户")
    return ApiResponse(success=True, message="查询成功", data=data)


@router.delete("/logs/clear", response_model=ApiResponse)
async def clear_publish_logs(
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> Dict[str, Any]:
    """清空发布日志（只清空10天前的数据）"""
    from loguru import logger

    from common.models.publish_log import PublishLog

    try:
        deleted_count = await ScheduledBatchLogService.clear_old_logs(
            session, PublishLog, extra_filters=[PublishLog.user_id == current_user.id]
        )
        logger.info(f"[发布日志] 用户 {current_user.id} 已清空 {deleted_count} 条10天前的日志")
        return ApiResponse(
            success=True,
            message=f"已清空 {deleted_count} 条10天前的发布日志",
        )
    except Exception as e:
        await session.rollback()
        logger.error(f"[发布日志] 清空日志失败: {e}")
        return ApiResponse(success=False, message=f"清空发布日志失败: {str(e)}")


# ==================== 图片上传接口 ====================

@router.post("/upload/images", response_model=ApiResponse)
async def upload_product_images(
    files: List[UploadFile] = File(...),
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """上传商品图片（支持多张，最多9张，每张最大5MB）

    返回本地文件路径列表，这些路径将直接传给 Playwright 的 set_input_files。
    """
    from app.core.paths import get_upload_path

    upload_dir = get_upload_path("products")

    if len(files) > 9:
        return ApiResponse(success=False, message="最多上传9张图片")

    saved_paths: List[str] = []
    saved_urls: List[str] = []

    for file in files:
        try:
            filepath, filename, _ = await save_uploaded_image(
                file,
                upload_dir,
            )
        except ImageUploadError as exc:
            # 在消息里带上具体哪张图片出错，方便前端展示
            return ApiResponse(
                success=False,
                message=f"文件 {file.filename}: {exc.message}",
            )

        saved_paths.append(str(filepath))                          # 绝对路径，用于 Playwright
        saved_urls.append(f"/static/uploads/products/{filename}")  # URL，用于前端预览

    return ApiResponse(
        success=True,
        message=f"成功上传 {len(saved_paths)} 张图片",
        data={"paths": saved_paths, "urls": saved_urls},
    )


# ==================== 后台任务函数 ====================

async def _run_batch_publish_background(
    user_id: int,
    account_ids: List[str],
    materials: List[dict],
    batch_id: str,
) -> None:
    """后台异步执行批量发布任务"""
    from common.db.session import async_session_maker
    from loguru import logger
    import traceback

    async with async_session_maker() as session:
        svc = PublishExecutorService(session)
        try:
            # 直接将 batch_id 传给 service，确保日志与路由返回值一致
            await svc.batch_publish(
                user_id=user_id,
                account_ids=account_ids,
                materials=materials,
                batch_id=batch_id,
            )
        except Exception as e:
            logger.error(f"批量发布后台任务异常: {e}\n{traceback.format_exc()}")
            await PublishBatchStatusService.clear_batch(batch_id)
