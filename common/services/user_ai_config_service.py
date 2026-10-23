from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.models.user_setting import UserSetting
from common.services.ai_provider_service import (
    DEFAULT_AI_PROVIDER_TYPE,
    clean_ai_text,
    normalize_ai_provider_type,
    normalize_openai_endpoint,
    read_ai_enabled,
    validate_ai_provider_transport,
)

USER_AI_CONFIG_SETTING_KEY = "ai.user_config"

AI_SETTINGS_DEFAULT: dict[str, Any] = {
    "ai_enabled": False,
    "provider_type": DEFAULT_AI_PROVIDER_TYPE,
    "model_name": "qwen-plus",
    "api_key": "",
    "base_url": "",
    "openai_endpoint": "chat_completions",
    "reasoning_effort": "",
    "fallback_provider_type": "",
    "fallback_model_name": "",
    "fallback_api_key": "",
    "fallback_base_url": "",
    "fallback_openai_endpoint": "chat_completions",
    "fallback_reasoning_effort": "",
    "max_discount_percent": 10,
    "max_discount_amount": 100,
    "max_bargain_rounds": 3,
    "custom_prompts": "",
    "ai_time_range_start": "",
    "ai_time_range_end": "",
}

LEGACY_BEHAVIOR_FIELDS = (
    "ai_enabled",
    "max_discount_percent",
    "max_discount_amount",
    "max_bargain_rounds",
    "custom_prompts",
    "ai_time_range_start",
    "ai_time_range_end",
)

FALLBACK_FIELD_KEYS = (
    "fallback_provider_type",
    "fallback_model_name",
    "fallback_api_key",
    "fallback_base_url",
    "fallback_openai_endpoint",
    "fallback_reasoning_effort",
)


def normalize_ai_settings_payload(
    stored: dict[str, Any] | None,
    *,
    include_fallback_defaults: bool = True,
    clean_fallback_fields: bool = False,
    include_behavior_defaults: bool = True,
    coerce_behavior_fields: bool = False,
    max_coercion_zero: bool = True,
    normalize_endpoint: bool = False,
    validate_transport: bool = False,
) -> dict[str, Any]:
    """统一的 AI 配置归一化入口，覆盖账号级与用户级两套历史实现。

    以 AI_SETTINGS_DEFAULT 为唯一默认值，先合并存储值（跳过 None），再按
    参数选择历史实现之间存在的差异行为，保证合并前后每个调用点行为一致：

    - include_fallback_defaults: 缺省时是否保留 fallback_* 字段默认值
    - clean_fallback_fields: 是否对 fallback_* 字段做 clean_ai_text / 端点归一化
    - include_behavior_defaults: 缺省时是否保留账号级行为字段默认值
    - coerce_behavior_fields: 是否处理 ai_enabled / max_* / custom_prompts / 时间段
    - max_coercion_zero: max_* 强转 int 时，空值回退 0（True）还是回退默认值（False）
    - normalize_endpoint: openai_endpoint 用 normalize_openai_endpoint（True）
      还是 clean_ai_text(...) or "chat_completions"（False）
    - validate_transport: 是否校验 base_url / fallback_base_url 传输协议
    """
    stored = stored or {}

    payload = dict(AI_SETTINGS_DEFAULT)
    if not include_fallback_defaults:
        for key in FALLBACK_FIELD_KEYS:
            payload.pop(key, None)
    if not include_behavior_defaults:
        for key in LEGACY_BEHAVIOR_FIELDS:
            payload.pop(key, None)
    payload.update({key: value for key, value in stored.items() if value is not None})

    if coerce_behavior_fields:
        payload["ai_enabled"] = read_ai_enabled(stored)
        for key, default in (
            ("max_discount_percent", 10),
            ("max_discount_amount", 100),
            ("max_bargain_rounds", 3),
        ):
            if max_coercion_zero:
                payload[key] = int(payload.get(key, default) or 0)
            else:
                payload[key] = int(payload.get(key) or default)
        payload["custom_prompts"] = payload.get("custom_prompts") or ""
        payload["ai_time_range_start"] = payload.get("ai_time_range_start") or ""
        payload["ai_time_range_end"] = payload.get("ai_time_range_end") or ""

    payload["provider_type"] = normalize_ai_provider_type(
        payload.get("provider_type"),
        payload.get("base_url"),
        payload.get("model_name"),
    )
    payload["model_name"] = clean_ai_text(payload.get("model_name"))
    payload["api_key"] = clean_ai_text(payload.get("api_key"))
    payload["base_url"] = clean_ai_text(payload.get("base_url"))
    if normalize_endpoint:
        payload["openai_endpoint"] = normalize_openai_endpoint(payload.get("openai_endpoint"))
    else:
        payload["openai_endpoint"] = clean_ai_text(payload.get("openai_endpoint")) or "chat_completions"
    payload["reasoning_effort"] = clean_ai_text(payload.get("reasoning_effort"))

    if clean_fallback_fields:
        payload["fallback_provider_type"] = clean_ai_text(payload.get("fallback_provider_type"))
        payload["fallback_model_name"] = clean_ai_text(payload.get("fallback_model_name"))
        payload["fallback_api_key"] = clean_ai_text(payload.get("fallback_api_key"))
        payload["fallback_base_url"] = clean_ai_text(payload.get("fallback_base_url"))
        if normalize_endpoint:
            payload["fallback_openai_endpoint"] = normalize_openai_endpoint(payload.get("fallback_openai_endpoint"))
        else:
            payload["fallback_openai_endpoint"] = clean_ai_text(payload.get("fallback_openai_endpoint")) or "chat_completions"
        payload["fallback_reasoning_effort"] = clean_ai_text(payload.get("fallback_reasoning_effort"))

    if validate_transport:
        validate_ai_provider_transport(payload["base_url"])
        if payload.get("fallback_api_key"):
            validate_ai_provider_transport(payload.get("fallback_base_url"))

    return payload


def build_fallback_settings(
    settings: dict[str, Any],
    *,
    carry_over_settings: bool = False,
) -> dict[str, Any] | None:
    """从 AI 设置中读取可选备用通道，构建备用通道设置。

    Args:
        settings: 归一化后的主通道设置。
        carry_over_settings: True 时以主通道设置为基底仅覆盖 provider/api_key/
            base_url/model_name（ai_reply_engine 历史行为）；False 时返回只含
            6 个字段的全新字典（user_ai_config_service 历史行为）。

    Returns:
        备用通道设置；备用通道未填写完整时返回 None。
    """
    fallback_key = clean_ai_text(settings.get("fallback_api_key"))
    fallback_base_url = clean_ai_text(settings.get("fallback_base_url"))
    fallback_model_name = clean_ai_text(settings.get("fallback_model_name"))
    if not fallback_key or not fallback_base_url or not fallback_model_name:
        return None

    provider_type = normalize_ai_provider_type(
        settings.get("fallback_provider_type"),
        fallback_base_url,
        fallback_model_name,
    )

    if carry_over_settings:
        fallback = dict(settings)
        fallback["provider_type"] = provider_type
        fallback["api_key"] = fallback_key
        fallback["base_url"] = fallback_base_url
        fallback["model_name"] = fallback_model_name
        return fallback

    return {
        "provider_type": provider_type,
        "model_name": fallback_model_name,
        "api_key": fallback_key,
        "base_url": fallback_base_url,
        "openai_endpoint": normalize_openai_endpoint(settings.get("fallback_openai_endpoint")),
        "reasoning_effort": clean_ai_text(settings.get("fallback_reasoning_effort")),
    }


class UserAIConfigService:
    """Stores user-owned AI model configuration in xy_user_settings."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def _load_raw(self, user_id: int) -> dict[str, Any]:
        stmt = select(UserSetting).where(
            UserSetting.user_id == user_id,
            UserSetting.key == USER_AI_CONFIG_SETTING_KEY,
        )
        setting = (await self.session.execute(stmt)).scalar_one_or_none()
        if not setting or not setting.value:
            return {}
        try:
            payload = json.loads(setting.value)
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    async def has_config(self, user_id: int) -> bool:
        stmt = select(UserSetting.id).where(
            UserSetting.user_id == user_id,
            UserSetting.key == USER_AI_CONFIG_SETTING_KEY,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    def normalize(self, raw: dict[str, Any] | None) -> dict[str, Any]:
        return normalize_ai_settings_payload(
            raw,
            include_fallback_defaults=True,
            clean_fallback_fields=True,
            include_behavior_defaults=False,
            coerce_behavior_fields=False,
            normalize_endpoint=True,
            validate_transport=False,
        )

    async def get_settings(self, user_id: int) -> dict[str, Any]:
        return self.normalize(await self._load_raw(user_id))

    async def get_public_settings(self, user_id: int) -> dict[str, Any]:
        settings = await self.get_settings(user_id)
        settings["api_key_configured"] = bool(settings.get("api_key"))
        settings["api_key"] = ""
        settings["fallback_api_key_configured"] = bool(settings.get("fallback_api_key"))
        settings["fallback_api_key"] = ""
        return settings

    def merge_legacy_behavior_fields(
        self,
        settings: dict[str, Any],
        legacy_settings: dict[str, Any] | None,
    ) -> dict[str, Any]:
        merged = dict(settings)
        legacy = legacy_settings or {}
        for key in LEGACY_BEHAVIOR_FIELDS:
            current = merged.get(key)
            if current in (None, "") and legacy.get(key) not in (None, ""):
                merged[key] = legacy.get(key)
        return merged

    async def get_effective_settings(
        self,
        user_id: int,
        legacy_settings: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        settings = await self.get_settings(user_id)
        if await self.has_config(user_id):
            return self.merge_legacy_behavior_fields(settings, legacy_settings)
        if legacy_settings:
            return self.normalize(legacy_settings)
        return settings

    async def update_settings(self, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        existing = await self.get_settings(user_id)
        merged = existing.copy()

        for key in (
            "provider_type",
            "model_name",
            "base_url",
            "openai_endpoint",
            "reasoning_effort",
            "fallback_provider_type",
            "fallback_model_name",
            "fallback_base_url",
            "fallback_openai_endpoint",
            "fallback_reasoning_effort",
        ):
            if key in payload:
                merged[key] = clean_ai_text(payload.get(key))

        if "api_key" in payload and payload.get("api_key") is not None:
            merged["api_key"] = clean_ai_text(payload.get("api_key"))
        if "fallback_api_key" in payload and payload.get("fallback_api_key") is not None:
            merged["fallback_api_key"] = clean_ai_text(payload.get("fallback_api_key"))

        merged = self.normalize(merged)
        validate_ai_provider_transport(merged["base_url"])
        if merged.get("fallback_api_key"):
            validate_ai_provider_transport(merged.get("fallback_base_url"))

        stmt = select(UserSetting).where(
            UserSetting.user_id == user_id,
            UserSetting.key == USER_AI_CONFIG_SETTING_KEY,
        )
        setting = (await self.session.execute(stmt)).scalar_one_or_none()
        value = json.dumps(merged, ensure_ascii=False)
        if setting:
            setting.value = value
            setting.description = "用户AI模型配置"
        else:
            self.session.add(UserSetting(
                user_id=user_id,
                key=USER_AI_CONFIG_SETTING_KEY,
                value=value,
                description="用户AI模型配置",
            ))
        await self.session.commit()
        return merged

    def build_fallback_settings(self, settings: dict[str, Any]) -> dict[str, Any] | None:
        return build_fallback_settings(settings)
