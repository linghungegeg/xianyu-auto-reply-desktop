from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AIReplySettings(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    
    ai_enabled: bool = False
    provider_type: str = "openai_compatible"
    model_name: str = "qwen-plus"
    api_key: str = ""
    api_key_configured: bool = False
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    openai_endpoint: str = "chat_completions"
    reasoning_effort: str = ""
    fallback_provider_type: str = ""
    fallback_model_name: str = ""
    fallback_api_key: str = ""
    fallback_api_key_configured: bool = False
    fallback_base_url: str = ""
    fallback_openai_endpoint: str = "chat_completions"
    fallback_reasoning_effort: str = ""
    max_discount_percent: int = 10
    max_discount_amount: int = 100
    max_bargain_rounds: int = 3
    custom_prompts: str = ""
    ai_time_range_start: str = ""
    ai_time_range_end: str = ""
    # 默认提示词（展示用；账号设置未自定义时实际生效的文案，来自 common.services.ai_reply_prompts）
    default_prompts: dict[str, str] = Field(default_factory=dict)


class AIReplySettingsUpdate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    ai_enabled: bool | None = None
    provider_type: str | None = None
    model_name: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    openai_endpoint: str | None = None
    reasoning_effort: str | None = None
    fallback_provider_type: str | None = None
    fallback_model_name: str | None = None
    fallback_api_key: str | None = None
    fallback_base_url: str | None = None
    fallback_openai_endpoint: str | None = None
    fallback_reasoning_effort: str | None = None
    max_discount_percent: int | None = None
    max_discount_amount: int | None = None
    max_bargain_rounds: int | None = None
    custom_prompts: str | None = None
    enabled: bool | None = None
    ai_time_range_start: str | None = None
    ai_time_range_end: str | None = None


class AIModelListRequest(BaseModel):
    provider_type: str = "openai_compatible"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str = ""
    openai_endpoint: str = "chat_completions"


class AIProviderSettingsPayload(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    provider_type: str = "openai_compatible"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str = ""
    model_name: str = "qwen-plus"
    openai_endpoint: str = "chat_completions"
    reasoning_effort: str = ""


class AITextRunRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    primary: AIProviderSettingsPayload
    fallback: AIProviderSettingsPayload | None = None
    messages: list[dict[str, Any]] = Field(default_factory=list)
    task_type: str = "text"
    max_tokens: int = 1000
    temperature: float = 0.7


class AIImageRunRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    primary: AIProviderSettingsPayload
    fallback: AIProviderSettingsPayload | None = None
    prompt: str
    task_type: str = "image"
    size: str = "1024x1024"


class AIRunResponse(BaseModel):
    task_id: str
    result: str | list[str]
    provider: str | None = None
