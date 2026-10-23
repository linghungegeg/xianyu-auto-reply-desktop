from __future__ import annotations

import asyncio
import json
from typing import Dict

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from app.api import deps
from common.models.user import User
from common.schemas.ai_reply import (
    AIImageRunRequest,
    AIModelListRequest,
    AIProviderSettingsPayload,
    AIReplySettings,
    AIReplySettingsUpdate,
    AIRunResponse,
    AITextRunRequest,
)
from common.schemas.common import ApiResponse
from common.services.ai_provider_service import (
    SUPPORTED_IMAGE_GENERATION_PROVIDERS,
    call_ai_text,
    call_ai_text_stream,
    fetch_ai_model_list,
    generate_ai_image,
    get_ai_provider_name,
    get_ai_settings_missing_fields,
    is_known_ai_provider_type,
    normalize_ai_provider_type,
    test_ai_connection,
)
from common.services.ai_task_service import AITaskService
from common.services.user_ai_config_service import UserAIConfigService
from common.utils.auth_scope import resolve_owner_scope
from app.services.account_service import AccountService
from app.services.ai_reply_service import AIReplySettingsService
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(tags=["ai"])
test_router = APIRouter(prefix="/ai-reply-test", tags=["ai"])

USER_AI_CONFIG_FIELDS = {
    "provider_type",
    "model_name",
    "api_key",
    "base_url",
    "openai_endpoint",
    "reasoning_effort",
    "fallback_provider_type",
    "fallback_model_name",
    "fallback_api_key",
    "fallback_base_url",
    "fallback_openai_endpoint",
    "fallback_reasoning_effort",
}
ACCOUNT_AI_BEHAVIOR_FIELDS = {
    "ai_enabled",
    "enabled",
    "max_discount_percent",
    "max_discount_amount",
    "max_bargain_rounds",
    "custom_prompts",
    "ai_time_range_start",
    "ai_time_range_end",
}


def _split_ai_settings_payload(payload: dict) -> tuple[dict, dict]:
    user_payload = {key: payload[key] for key in USER_AI_CONFIG_FIELDS if key in payload}
    account_payload = {key: payload[key] for key in ACCOUNT_AI_BEHAVIOR_FIELDS if key in payload}
    return user_payload, account_payload


def _merge_account_user_public_settings(account_settings: dict, user_settings: dict) -> dict:
    merged = dict(account_settings)
    for key in USER_AI_CONFIG_FIELDS:
        if key in user_settings:
            merged[key] = user_settings[key]
    for key in ("api_key_configured", "fallback_api_key_configured"):
        if key in user_settings:
            merged[key] = user_settings[key]
    return merged


async def _ensure_user_ai_config_complete(session: AsyncSession, owner_id: int) -> None:
    settings = await UserAIConfigService(session).get_settings(owner_id)
    missing_fields = get_ai_settings_missing_fields(settings)
    if missing_fields:
        raise ValueError(f"用户AI模型配置未填写完整，请先补全：{'、'.join(missing_fields)}")


def _ai_test_messages() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "你是AI连接测试助手。"},
        {"role": "user", "content": "你好，请用一句话回复测试成功。"},
    ]


def _stream_ai_connection(provider_settings: dict) -> StreamingResponse:
    async def stream_content():
        queue: asyncio.Queue[dict | None] = asyncio.Queue()

        async def push_event(event_type: str, data: dict) -> None:
            await queue.put({"event": event_type, "data": data})

        async def on_chunk(chunk: str) -> None:
            await push_event("chunk", {"text": chunk})

        async def run_stream() -> None:
            try:
                reply = await call_ai_text_stream(
                    provider_settings,
                    _ai_test_messages(),
                    max_tokens=100,
                    temperature=0.7,
                    timeout_seconds=30.0,
                    on_chunk=on_chunk,
                )
                await push_event("done", {"reply": reply})
            except (TimeoutError, httpx.TimeoutException):
                await push_event("error", {"message": "AI连接超时，请检查网络或API地址"})
            except Exception as exc:
                await push_event("error", {"message": f"AI连接测试失败: {exc}"})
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


@router.get("", response_model=dict[str, AIReplySettings])
async def list_ai_reply_settings(
    current_user: User = Depends(deps.get_current_active_user),
    ai_service: AIReplySettingsService = Depends(deps.get_ai_reply_service),
) -> dict[str, AIReplySettings]:
    return await ai_service.list_settings(current_user.id)


@router.post("/models", response_model=ApiResponse)
async def fetch_ai_reply_models(
    payload: AIModelListRequest,
    current_user: User = Depends(deps.get_current_active_user),
) -> ApiResponse:
    """手动获取AI模型列表，失败时返回空列表，由前端切换为手动输入"""
    try:
        models = await fetch_ai_model_list(
            payload.provider_type,
            payload.base_url,
            payload.api_key,
        )
        if not models:
            return ApiResponse(
                success=False,
                message="该服务商未返回模型列表，请直接在文本框输入模型名称",
                data={"models": []},
            )
        return ApiResponse(success=True, message=f"获取模型列表成功，共 {len(models)} 个模型", data={"models": models})
    except (TimeoutError, httpx.TimeoutException):
        return ApiResponse(
            success=False,
            message="获取模型列表超时，请直接在文本框输入模型名称",
            data={"models": []},
        )
    except Exception as e:
        return ApiResponse(
            success=False,
            message=f"获取模型列表失败：{e}，请直接在文本框输入模型名称",
            data={"models": []},
        )


@router.post("/test-stream")
async def test_ai_provider_stream(
    payload: AIProviderSettingsPayload,
    _current_user: User = Depends(deps.get_current_active_user),
) -> StreamingResponse:
    """按当前表单配置流式测试 AI 连接，不落库保存密钥。"""
    return _stream_ai_connection(payload.model_dump())


@router.get("/user", response_model=AIReplySettings)
async def get_user_ai_settings(
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> AIReplySettings:
    return AIReplySettings(**(await UserAIConfigService(session).get_public_settings(int(current_user.id))))


@router.put("/user", response_model=ApiResponse)
async def update_user_ai_settings(
    payload: AIReplySettingsUpdate,
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> ApiResponse:
    update_data = payload.model_dump(exclude_unset=True)
    if not update_data:
        return ApiResponse(success=False, message="请至少填写一个修改项")
    user_payload, _ = _split_ai_settings_payload(update_data)
    if not user_payload:
        return ApiResponse(success=False, message="请填写AI模型配置")
    try:
        await UserAIConfigService(session).update_settings(int(current_user.id), user_payload)
    except ValueError as exc:
        return ApiResponse(success=False, message=str(exc))
    return ApiResponse(success=True, message="AI模型配置已保存")


@router.post("/user/test-stream")
async def test_user_ai_settings_stream(
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> StreamingResponse:
    provider_settings = await UserAIConfigService(session).get_settings(int(current_user.id))
    return _stream_ai_connection(provider_settings)


@router.post("/run-text", response_model=ApiResponse)
async def run_unified_ai_text(
    payload: AITextRunRequest,
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> ApiResponse:
    """统一文本/多模态 AI 能力入口。

    仅建立第 1 阶段底层能力，不写商品、监控、素材或扣费业务表。
    """
    if not payload.messages:
        return ApiResponse(success=False, message="请提供AI消息内容")

    primary_settings = payload.primary.model_dump()
    fallback_settings = payload.fallback.model_dump() if payload.fallback else None
    primary_provider = get_ai_provider_name(
        primary_settings.get("provider_type"),
        primary_settings.get("base_url"),
        primary_settings.get("model_name"),
    )
    fallback_provider = (
        get_ai_provider_name(
            fallback_settings.get("provider_type"),
            fallback_settings.get("base_url"),
            fallback_settings.get("model_name"),
        )
        if fallback_settings
        else None
    )
    task_service = AITaskService(session)
    task = await task_service.create_task(
        owner_id=int(current_user.id),
        task_type=payload.task_type or "text",
        primary_provider=primary_provider,
        fallback_provider=fallback_provider,
    )
    try:
        result = await task_service.run_with_fallback(
            task_id=task.id,
            primary_provider=primary_provider,
            primary_call=lambda: call_ai_text(
                primary_settings,
                payload.messages,
                max_tokens=payload.max_tokens,
                temperature=payload.temperature,
            ),
            fallback_provider=fallback_provider,
            fallback_call=(
                lambda: call_ai_text(
                    fallback_settings,
                    payload.messages,
                    max_tokens=payload.max_tokens,
                    temperature=payload.temperature,
                )
            ) if fallback_settings else None,
        )
    except Exception as e:
        return ApiResponse(success=False, message=f"AI调用失败: {type(e).__name__}", data={"task_id": task.id})
    finished_task = await task_service.get_task(task.id)
    active_provider = finished_task.active_provider if finished_task else primary_provider
    return ApiResponse(
        success=True,
        message="AI调用成功",
        data=AIRunResponse(task_id=task.id, result=result, provider=active_provider).model_dump(),
    )


@router.post("/run-image", response_model=ApiResponse)
async def run_unified_ai_image(
    payload: AIImageRunRequest,
    current_user: User = Depends(deps.get_current_active_user),
    session: AsyncSession = Depends(deps.get_db_session),
) -> ApiResponse:
    """统一 AI 生图能力入口，不回填素材库。"""
    primary_settings = payload.primary.model_dump()
    fallback_settings = payload.fallback.model_dump() if payload.fallback else None
    primary_provider = get_ai_provider_name(
        primary_settings.get("provider_type"),
        primary_settings.get("base_url"),
        primary_settings.get("model_name"),
    )
    fallback_provider = (
        get_ai_provider_name(
            fallback_settings.get("provider_type"),
            fallback_settings.get("base_url"),
            fallback_settings.get("model_name"),
        )
        if fallback_settings
        else None
    )
    primary_provider_type = normalize_ai_provider_type(
        primary_settings.get("provider_type"),
        primary_settings.get("base_url"),
        primary_settings.get("model_name"),
    )
    fallback_provider_type = (
        normalize_ai_provider_type(
            fallback_settings.get("provider_type"),
            fallback_settings.get("base_url"),
            fallback_settings.get("model_name"),
        )
        if fallback_settings
        else None
    )
    unsupported_providers = [
        provider
        for provider in (primary_provider_type, fallback_provider_type)
        if provider and provider not in SUPPORTED_IMAGE_GENERATION_PROVIDERS
    ]
    unknown_provider_types = [
        settings.get("provider_type")
        for settings in (primary_settings, fallback_settings)
        if settings and not is_known_ai_provider_type(settings.get("provider_type"))
    ]
    if unknown_provider_types or unsupported_providers:
        return ApiResponse(
            success=False,
            message="统一AI生图仅支持OpenAI兼容服务商，请调整主通道或备用通道配置",
        )
    task_service = AITaskService(session)
    task = await task_service.create_task(
        owner_id=int(current_user.id),
        task_type=payload.task_type or "image",
        primary_provider=primary_provider,
        fallback_provider=fallback_provider,
    )
    try:
        async def call_image(provider_settings: dict) -> str:
            images = await generate_ai_image(
                provider_settings,
                payload.prompt,
                size=payload.size,
            )
            return json.dumps(images, ensure_ascii=False)

        result = await task_service.run_with_fallback(
            task_id=task.id,
            primary_provider=primary_provider,
            primary_call=lambda: call_image(primary_settings),
            fallback_provider=fallback_provider,
            fallback_call=(
                lambda: call_image(fallback_settings)
            ) if fallback_settings else None,
        )
    except Exception as e:
        return ApiResponse(success=False, message=f"AI生图失败: {type(e).__name__}", data={"task_id": task.id})
    try:
        image_refs = json.loads(result)
    except json.JSONDecodeError:
        image_refs = [result]
    finished_task = await task_service.get_task(task.id)
    active_provider = finished_task.active_provider if finished_task else primary_provider
    return ApiResponse(
        success=True,
        message="AI生图成功",
        data=AIRunResponse(task_id=task.id, result=image_refs, provider=active_provider).model_dump(),
    )


@router.get("/{cookie_id}", response_model=AIReplySettings)
async def get_ai_reply_settings(
    cookie_id: str,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
    ai_service: AIReplySettingsService = Depends(deps.get_ai_reply_service),
) -> AIReplySettings:
    # 管理员可以操作所有账号，普通用户只能操作自己的账号
    owner_id, _ = resolve_owner_scope(current_user)
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="账号不存在")
    account_settings = await ai_service.get_public_settings(account)
    user_settings = await UserAIConfigService(ai_service.session).get_public_settings(int(account.owner_id))
    from common.services.ai_reply_prompts import DEFAULT_AI_REPLY_PROMPTS

    return AIReplySettings(
        **_merge_account_user_public_settings(account_settings, user_settings),
        default_prompts=dict(DEFAULT_AI_REPLY_PROMPTS),
    )


@router.put("/{cookie_id}", response_model=ApiResponse)
async def update_ai_reply_settings(
    cookie_id: str,
    payload: AIReplySettingsUpdate,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
    ai_service: AIReplySettingsService = Depends(deps.get_ai_reply_service),
) -> ApiResponse:
    # 管理员可以操作所有账号，普通用户只能操作自己的账号
    owner_id, _ = resolve_owner_scope(current_user)
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        return ApiResponse(success=False, message="账号不存在")
    try:
        update_data = payload.model_dump(exclude_unset=True)
        if not update_data:
            return ApiResponse(success=False, message="请至少填写一个修改项")
        user_payload, account_payload = _split_ai_settings_payload(update_data)
        if user_payload:
            await UserAIConfigService(ai_service.session).update_settings(int(account.owner_id), user_payload)
        if account_payload:
            if account_payload.get("ai_enabled") or account_payload.get("enabled"):
                await _ensure_user_ai_config_complete(ai_service.session, int(account.owner_id))
            await ai_service.update_settings(account, {**account_payload, "_skip_provider_validation": True})
    except ValueError as e:
        return ApiResponse(success=False, message=str(e))
    return ApiResponse(success=True, message="AI回复设置更新成功")


@router.put("", response_model=ApiResponse)
async def bulk_update_ai_settings(
    settings_map: Dict[str, AIReplySettingsUpdate] = Body(...),
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
    ai_service: AIReplySettingsService = Depends(deps.get_ai_reply_service),
) -> ApiResponse:
    accounts = await account_service.list_accounts(current_user.id)
    account_lookup = {account.account_id: account for account in accounts}
    updated = 0
    for cookie_id, payload in settings_map.items():
        account = account_lookup.get(cookie_id)
        if not account:
            continue
        try:
            update_data = payload.model_dump(exclude_unset=True)
            if not update_data:
                continue
            user_payload, account_payload = _split_ai_settings_payload(update_data)
            if user_payload:
                await UserAIConfigService(ai_service.session).update_settings(int(account.owner_id), user_payload)
            if account_payload:
                if account_payload.get("ai_enabled") or account_payload.get("enabled"):
                    await _ensure_user_ai_config_complete(ai_service.session, int(account.owner_id))
                await ai_service.update_settings(account, {**account_payload, "_skip_provider_validation": True})
        except ValueError as e:
            return ApiResponse(success=False, message=str(e))
        updated += 1
    if not updated:
        return ApiResponse(success=False, message="未找到任何可更新的账号")
    return ApiResponse(success=True, message=f"已更新 {updated} 个账号的AI回复设置")


@test_router.post("/{cookie_id}", response_model=ApiResponse)
async def test_ai_reply_settings(
    cookie_id: str,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
    ai_service: AIReplySettingsService = Depends(deps.get_ai_reply_service),
) -> ApiResponse:
    """测试AI连接是否正常"""
    # 管理员可以操作所有账号，普通用户只能操作自己的账号
    owner_id, _ = resolve_owner_scope(current_user)
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="账号不存在")
    
    # 获取该账号的AI设置
    account_settings = await ai_service.get_settings(account)
    settings = await UserAIConfigService(ai_service.session).get_effective_settings(int(account.owner_id), account_settings)
    
    try:
        reply = await test_ai_connection(
            settings.get("provider_type", "openai_compatible"),
            settings.get("base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
            settings.get("api_key", ""),
            settings.get("model_name", "qwen-plus"),
            settings.get("openai_endpoint", "chat_completions"),
            settings.get("reasoning_effort", ""),
        )
        return ApiResponse(success=True, message=f"AI连接测试成功！模型回复: {reply[:100]}")
    except (TimeoutError, httpx.TimeoutException):
        return ApiResponse(success=False, message="AI连接超时，请检查网络或API地址")
    except Exception as e:
        return ApiResponse(success=False, message=f"AI连接测试失败: {str(e)}")


@test_router.post("/{cookie_id}/stream")
async def test_ai_reply_settings_stream(
    cookie_id: str,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
    ai_service: AIReplySettingsService = Depends(deps.get_ai_reply_service),
) -> StreamingResponse:
    """客户端账号 AI 连接流式测试。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="账号不存在")

    account_settings = await ai_service.get_settings(account)
    settings = await UserAIConfigService(ai_service.session).get_effective_settings(int(account.owner_id), account_settings)
    provider_settings = {
        "provider_type": settings.get("provider_type", "openai_compatible"),
        "base_url": settings.get("base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        "api_key": settings.get("api_key", ""),
        "model_name": settings.get("model_name", "qwen-plus"),
        "openai_endpoint": settings.get("openai_endpoint", "chat_completions"),
        "reasoning_effort": settings.get("reasoning_effort", ""),
    }
    return _stream_ai_connection(provider_settings)
