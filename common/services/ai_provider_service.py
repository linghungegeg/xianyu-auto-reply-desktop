"""
AI服务商工具

功能：
1. 统一AI服务商类型识别
2. 按服务商协议获取模型列表
3. 按服务商协议测试AI连接
"""
from __future__ import annotations

import base64
import json
import mimetypes
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

import httpx
from loguru import logger


DEFAULT_AI_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_AI_PROVIDER_TYPE = "openai_compatible"
DEFAULT_OPENAI_ENDPOINT = "chat_completions"
VALID_OPENAI_ENDPOINTS = {"chat_completions", "responses"}
VALID_AI_PROVIDER_TYPES = {
    "openai_compatible",
    "anthropic",
    "gemini",
    "dashscope_app",
}
AI_PROVIDER_NAMES = {
    "openai_compatible": "OpenAI兼容",
    "anthropic": "Anthropic Claude",
    "gemini": "Google Gemini",
    "dashscope_app": "DashScope应用",
}

AI_PROVIDER_DEFAULT_BASE_URLS = {
    "openai_compatible": DEFAULT_AI_BASE_URL,
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "dashscope_app": "https://dashscope.aliyuncs.com/api/v1/apps/{app_id}/completion",
}

SUPPORTED_IMAGE_GENERATION_PROVIDERS = {"openai_compatible"}


def clean_ai_text(value: Any) -> str:
    """清理AI配置文本中的危险换行和首尾空白"""
    return str(value or "").replace("\r", "").replace("\n", "").strip()


def _clean_ai_output_text(value: Any) -> str:
    """清理模型正文，保留标题与文案之间的换行。"""
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def normalize_ai_provider_type(
    provider_type: Any = None,
    base_url: Any = "",
    model_name: Any = "",
) -> str:
    """规范化AI服务商类型，兼容旧配置没有服务商字段的场景"""
    provider = clean_ai_text(provider_type).lower().replace("-", "_")
    aliases = {
        "openai": "openai_compatible",
        "openai_compatible": "openai_compatible",
        "openai兼容": "openai_compatible",
        "dashscope_compatible": "openai_compatible",
        "qwen": "openai_compatible",
        "anthropic": "anthropic",
        "claude": "anthropic",
        "gemini": "gemini",
        "google_gemini": "gemini",
        "dashscope_app": "dashscope_app",
        "dashscope应用": "dashscope_app",
    }
    if provider in aliases:
        return aliases[provider]
    if provider in VALID_AI_PROVIDER_TYPES:
        return provider

    base = clean_ai_text(base_url).lower()
    model = clean_ai_text(model_name).lower()
    if "dashscope.aliyuncs.com" in base and "/apps/" in base:
        return "dashscope_app"
    if "generativelanguage.googleapis.com" in base:
        return "gemini"
    if "api.anthropic.com" in base:
        return "anthropic"
    if provider == "dashscope" and "/apps/" in base:
        return "dashscope_app"
    if provider == "dashscope":
        return "openai_compatible"
    if not base and "gemini" in model:
        return "gemini"
    if not base and "claude" in model:
        return "anthropic"
    return DEFAULT_AI_PROVIDER_TYPE


def is_known_ai_provider_type(provider_type: Any) -> bool:
    """判断配置中的服务商类型是否为已支持类型或已知别名。"""
    provider = clean_ai_text(provider_type).lower().replace("-", "_")
    return provider in {
        "openai",
        "openai_compatible",
        "openai兼容",
        "dashscope_compatible",
        "qwen",
        "dashscope",
        "anthropic",
        "claude",
        "gemini",
        "google_gemini",
        "dashscope_app",
        "dashscope应用",
    }


def get_ai_provider_name(provider_type: Any = None, base_url: Any = "", model_name: Any = "") -> str:
    """获取AI服务商中文名称"""
    provider = normalize_ai_provider_type(provider_type, base_url, model_name)
    base = clean_ai_text(base_url).lower()
    model = clean_ai_text(model_name).lower()
    if provider != "openai_compatible":
        return AI_PROVIDER_NAMES.get(provider, "OpenAI兼容")

    provider_map = {
        "api.openai.com": "OpenAI",
        "dashscope.aliyuncs.com": "阿里云百炼兼容模式",
        "open.bigmodel.cn": "智谱AI",
        "api.moonshot.cn": "Moonshot/Kimi",
        "api.deepseek.com": "DeepSeek",
        "api.lingyiwanwu.com": "零一万物",
        "api.siliconflow.cn": "硅基流动",
        "api.groq.com": "Groq",
        "api.together.xyz": "Together AI",
        "aip.baidubce.com": "百度文心",
        "localhost": "本地部署",
        "127.0.0.1": "本地部署",
    }
    for domain, name in provider_map.items():
        if domain in base:
            return name
    if "gpt" in model:
        return "OpenAI兼容"
    if "qwen" in model:
        return "通义千问"
    if "glm" in model:
        return "智谱AI"
    if "deepseek" in model:
        return "DeepSeek"
    if "claude" in model:
        return "Claude中转"
    if "gemini" in model:
        return "Gemini中转"
    return "OpenAI兼容"


def get_default_ai_base_url(provider_type: Any = None) -> str:
    """获取服务商默认API地址"""
    provider = normalize_ai_provider_type(provider_type)
    return AI_PROVIDER_DEFAULT_BASE_URLS.get(provider, DEFAULT_AI_BASE_URL)


def read_ai_enabled(ai_settings: dict[str, Any] | None) -> bool:
    """读取AI启用状态，兼容历史enabled字段"""
    settings = ai_settings or {}
    value = settings.get("ai_enabled")
    if value is None:
        value = settings.get("enabled", False)
    return bool(value)


def normalize_ai_settings(settings: dict[str, Any] | None) -> dict[str, Any]:
    """规范化AI设置字典"""
    payload = dict(settings or {})
    provider_type = normalize_ai_provider_type(
        payload.get("provider_type"),
        payload.get("base_url"),
        payload.get("model_name"),
    )
    payload["provider_type"] = provider_type
    payload["api_key"] = clean_ai_text(payload.get("api_key"))
    payload["base_url"] = clean_ai_text(payload.get("base_url")) or get_default_ai_base_url(provider_type)
    payload["model_name"] = clean_ai_text(payload.get("model_name")) or "qwen-plus"
    payload["openai_endpoint"] = normalize_openai_endpoint(payload.get("openai_endpoint"))
    return payload


def normalize_openai_endpoint(value: Any) -> str:
    endpoint = clean_ai_text(value).lower().replace("-", "_").replace("/", "_")
    aliases = {
        "chat": "chat_completions",
        "chat_completions": "chat_completions",
        "chatcompletions": "chat_completions",
        "completions": "chat_completions",
        "responses": "responses",
        "response": "responses",
    }
    normalized = aliases.get(endpoint, DEFAULT_OPENAI_ENDPOINT)
    return normalized if normalized in VALID_OPENAI_ENDPOINTS else DEFAULT_OPENAI_ENDPOINT


def validate_ai_provider_transport(base_url: Any) -> str:
    """校验AI服务地址，外部地址必须使用HTTPS，本机开发地址允许HTTP。"""
    value = clean_ai_text(base_url)
    parsed = urlparse(value)
    if parsed.scheme == "https" and parsed.netloc:
        return value
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
        return value
    raise ValueError("AI服务地址必须使用HTTPS；仅允许 localhost、127.0.0.1 或 ::1 使用HTTP")


def get_ai_settings_missing_fields(settings: dict[str, Any] | None) -> list[str]:
    """获取启用AI前必须补全的配置字段"""
    payload = dict(settings or {})
    provider = normalize_ai_provider_type(
        payload.get("provider_type"),
        payload.get("base_url"),
        payload.get("model_name"),
    )
    base_url = clean_ai_text(payload.get("base_url"))
    api_key = clean_ai_text(payload.get("api_key"))
    model_name = clean_ai_text(payload.get("model_name"))
    missing_fields: list[str] = []
    if not base_url:
        missing_fields.append("API地址")
    if not api_key:
        missing_fields.append("API Key")
    if provider != "dashscope_app" and not model_name:
        missing_fields.append("模型名称")
    if provider == "dashscope_app" and ("{app_id}" in base_url or "/apps/" not in base_url):
        missing_fields.append("DashScope应用地址")
    return missing_fields


def normalize_openai_base_url(base_url: str) -> str:
    """规范化OpenAI兼容接口基础地址"""
    base = clean_ai_text(base_url) or DEFAULT_AI_BASE_URL
    base = base.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    if base.endswith("/responses"):
        base = base[: -len("/responses")]
    if base.endswith("/models"):
        base = base[: -len("/models")]
    return base


def build_openai_url(base_url: str, path: str) -> str:
    """拼接OpenAI兼容接口地址"""
    base = normalize_openai_base_url(base_url)
    return f"{base}/{path.lstrip('/')}"


def build_anthropic_url(base_url: str, path: str) -> str:
    """拼接Anthropic官方接口地址"""
    base = (clean_ai_text(base_url) or AI_PROVIDER_DEFAULT_BASE_URLS["anthropic"]).rstrip("/")
    if base.endswith("/v1"):
        return f"{base}/{path.lstrip('/')}"
    return f"{base}/v1/{path.lstrip('/')}"


def build_gemini_url(base_url: str, path: str) -> str:
    """拼接Gemini官方接口地址"""
    base = (clean_ai_text(base_url) or AI_PROVIDER_DEFAULT_BASE_URLS["gemini"]).rstrip("/")
    if base.endswith("/v1beta") or base.endswith("/v1"):
        return f"{base}/{path.lstrip('/')}"
    return f"{base}/v1beta/{path.lstrip('/')}"


def extract_response_error(response: httpx.Response) -> str:
    """提取第三方接口错误消息"""
    try:
        body = response.json()
    except Exception:
        body_text = response.text or ""
        return body_text[:500] if body_text else f"HTTP {response.status_code}"

    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("type") or error)[:500]
        if isinstance(error, str):
            return error[:500]
        for key in ("message", "msg", "detail"):
            if body.get(key):
                return str(body[key])[:500]
    return str(body)[:500]


def ensure_success_response(response: httpx.Response, provider_name: str) -> None:
    """检查第三方接口响应状态"""
    if 200 <= response.status_code < 300:
        return
    error_detail = extract_response_error(response)
    request_url = str(response.request.url)
    safe_request_url = request_url.split("?", 1)[0]
    logger.warning(
        f"【AI接口】{provider_name} 调用失败 status={response.status_code} url={safe_request_url} body={error_detail}"
    )
    raise RuntimeError(f"{provider_name}返回HTTP {response.status_code}: {error_detail}")


def _normalize_message_content(content: Any, *, loose: bool = False) -> str:
    if loose:
        # 兼容 ai_reply_engine._normalize_text 的历史语义：首尾去空白，
        # 列表片段直接拼接（不换行），并支持字符串片段与带 text 属性的对象。
        if content is None:
            return ""
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    if item:
                        parts.append(item)
                    continue
                if isinstance(item, dict):
                    text = item.get("text")
                else:
                    text = getattr(item, "text", None)
                if text is not None:
                    parts.append(str(text))
            return "".join(parts).strip()
        return str(content).strip()

    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") in {"text", "input_text"}:
                    parts.append(str(item.get("text") or ""))
                elif item.get("text"):
                    parts.append(str(item["text"]))
        return "\n".join(part for part in parts if part)
    return str(content or "")


def _extract_image_url(part: dict[str, Any]) -> str:
    raw = part.get("image_url") or part.get("input_image") or part.get("url")
    if isinstance(raw, dict):
        raw = raw.get("url")
    return clean_ai_text(raw)


def _split_data_url(image_url: str) -> tuple[str, str] | None:
    if not image_url.startswith("data:") or ";base64," not in image_url:
        return None
    header, data = image_url.split(";base64,", 1)
    mime_type = header.removeprefix("data:") or "image/jpeg"
    return mime_type, data


def _build_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for message in messages:
        role = clean_ai_text(message.get("role")) or "user"
        content = message.get("content", "")
        if isinstance(content, list):
            parts: list[dict[str, Any]] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                part_type = part.get("type")
                if part_type in {"text", "input_text"}:
                    parts.append({"type": "text", "text": str(part.get("text") or "")})
                elif part_type in {"image_url", "input_image"}:
                    image_url = _extract_image_url(part)
                    if image_url:
                        parts.append({"type": "image_url", "image_url": {"url": image_url}})
            normalized.append({"role": role, "content": parts or _normalize_message_content(content)})
        else:
            normalized.append({"role": role, "content": _normalize_message_content(content)})
    return normalized


def _build_openai_responses_payload(
    messages: list[dict[str, Any]],
    *,
    model: str,
    max_tokens: int,
    temperature: float,
    reasoning_effort: str = "",
    stream: bool = False,
) -> dict[str, Any]:
    instructions: list[str] = []
    input_items: list[dict[str, str]] = []
    for message in messages:
        role = clean_ai_text(message.get("role")) or "user"
        content = _normalize_message_content(message.get("content", ""))
        if role in {"system", "developer"}:
            if content:
                instructions.append(content)
            continue
        input_items.append({
            "role": "assistant" if role == "assistant" else "user",
            "content": content,
        })

    payload: dict[str, Any] = {
        "model": model,
        "input": input_items or [{"role": "user", "content": ""}],
        "max_output_tokens": max_tokens,
        "temperature": temperature,
        "stream": stream,
    }
    if instructions:
        payload["instructions"] = "\n".join(instructions)
    if reasoning_effort:
        payload["reasoning"] = {"effort": reasoning_effort}
    return payload


def _build_anthropic_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system_content = ""
    user_messages: list[dict[str, Any]] = []
    for message in messages:
        role = clean_ai_text(message.get("role")) or "user"
        if role == "system":
            system_content = _normalize_message_content(message.get("content", ""))
            continue
        if role not in {"user", "assistant"}:
            role = "user"
        content = message.get("content", "")
        if isinstance(content, list):
            blocks: list[dict[str, Any]] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                part_type = part.get("type")
                if part_type in {"text", "input_text"}:
                    blocks.append({"type": "text", "text": str(part.get("text") or "")})
                elif part_type in {"image_url", "input_image"}:
                    image_url = _extract_image_url(part)
                    data_url = _split_data_url(image_url)
                    if data_url is None:
                        raise ValueError("Anthropic多模态仅支持data URL图片")
                    media_type, data = data_url
                    blocks.append({
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": data},
                    })
            user_messages.append({"role": role, "content": blocks or [{"type": "text", "text": ""}]})
        else:
            user_messages.append({"role": role, "content": _normalize_message_content(content)})
    return system_content, user_messages or [{"role": "user", "content": ""}]


def _build_gemini_payload(
    messages: list[dict[str, Any]],
    *,
    max_tokens: int,
    temperature: float,
) -> dict[str, Any]:
    system_instruction = ""
    contents: list[dict[str, Any]] = []
    for message in messages:
        role = clean_ai_text(message.get("role")) or "user"
        content = message.get("content", "")
        if role == "system":
            system_instruction = _normalize_message_content(content)
            continue
        gemini_role = "model" if role == "assistant" else "user"
        parts: list[dict[str, Any]] = []
        if isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                part_type = part.get("type")
                if part_type in {"text", "input_text"}:
                    parts.append({"text": str(part.get("text") or "")})
                elif part_type in {"image_url", "input_image"}:
                    image_url = _extract_image_url(part)
                    data_url = _split_data_url(image_url)
                    if data_url is None:
                        raise ValueError("Gemini多模态仅支持data URL图片")
                    mime_type, data = data_url
                    parts.append({"inline_data": {"mime_type": mime_type, "data": data}})
        else:
            parts.append({"text": _normalize_message_content(content)})
        contents.append({"role": gemini_role, "parts": parts or [{"text": ""}]})
    payload: dict[str, Any] = {
        "contents": contents or [{"role": "user", "parts": [{"text": ""}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
    return payload


def _extract_text_value(value: Any) -> str:
    if isinstance(value, str):
        return _clean_ai_output_text(value)
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            text = _extract_text_value(item)
            if text:
                parts.append(text)
        return _clean_ai_output_text("\n".join(parts))
    if isinstance(value, dict):
        for key in ("text", "content", "output_text", "answer"):
            if key in value:
                text = _extract_text_value(value.get(key))
                if text:
                    return text
    return ""


def _describe_openai_result_shape(result: Any) -> str:
    if not isinstance(result, dict):
        return f"type={type(result).__name__}"
    parts = [f"keys={','.join(str(key) for key in list(result.keys())[:8])}"]
    choices = result.get("choices")
    if isinstance(choices, list):
        parts.append(f"choices={len(choices)}")
        if choices and isinstance(choices[0], dict):
            choice = choices[0]
            parts.append(f"choice_keys={','.join(str(key) for key in list(choice.keys())[:8])}")
            message = choice.get("message")
            if isinstance(message, dict):
                parts.append(f"message_keys={','.join(str(key) for key in list(message.keys())[:8])}")
                content = message.get("content")
                parts.append(f"content_type={type(content).__name__}")
    output = result.get("output")
    if isinstance(output, list):
        parts.append(f"output={len(output)}")
        if output and isinstance(output[0], dict):
            parts.append(f"output0_keys={','.join(str(key) for key in list(output[0].keys())[:8])}")
    return "; ".join(parts)


def _extract_text_from_openai_result(result: Any) -> str:
    if isinstance(result, dict):
        for key in ("output_text", "text", "content", "answer"):
            text = _extract_text_value(result.get(key))
            if text:
                return text
        choices = result.get("choices") or []
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                text = _extract_text_value(message.get("content"))
                if text:
                    return text
            for key in ("text", "content"):
                text = _extract_text_value(choices[0].get(key))
                if text:
                    return text
        output = result.get("output")
        if isinstance(output, list):
            text_parts: list[str] = []
            for item in output:
                if not isinstance(item, dict):
                    continue
                for key in ("content", "text", "output_text"):
                    text = _extract_text_value(item.get(key))
                    if text:
                        text_parts.append(text)
            return _clean_ai_output_text("\n".join(text_parts))
    return ""


def _extract_text_delta_from_openai_stream(chunk: Any) -> str:
    if not isinstance(chunk, dict):
        return ""
    event_type = clean_ai_text(chunk.get("type"))
    if event_type in {"response.output_text.delta", "output_text.delta"}:
        return str(chunk.get("delta") or "")
    choices = chunk.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    delta = choices[0].get("delta") or {}
    if not isinstance(delta, dict):
        return ""
    text = _normalize_message_content(delta.get("content"))
    if text:
        return text
    return _clean_ai_output_text(delta.get("text"))


def _extract_text_from_anthropic_result(result: Any) -> str:
    content = result.get("content", []) if isinstance(result, dict) else []
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
            return _clean_ai_output_text(item["text"])
    return ""


def _extract_text_from_gemini_result(result: Any) -> str:
    try:
        return _clean_ai_output_text(result["candidates"][0]["content"]["parts"][0]["text"])
    except Exception:
        return ""


async def call_ai_text(
    provider_settings: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 1000,
    temperature: float = 0.7,
    timeout_seconds: float = 60.0,
) -> str:
    """统一文本/多模态调用入口，返回文本结果。"""
    missing_fields = get_ai_settings_missing_fields(provider_settings)
    if missing_fields:
        raise ValueError(f"AI配置未填写完整，请先补全：{'、'.join(missing_fields)}")

    settings = normalize_ai_settings(provider_settings)
    validate_ai_provider_transport(settings["base_url"])
    provider = settings["provider_type"]
    provider_name = get_ai_provider_name(provider, settings["base_url"], settings["model_name"])
    key = settings["api_key"]
    model = settings["model_name"]
    reasoning_effort = clean_ai_text(settings.get("reasoning_effort"))

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        if provider == "anthropic":
            system_content, anthropic_messages = _build_anthropic_messages(messages)
            payload: dict[str, Any] = {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": anthropic_messages,
            }
            if system_content:
                payload["system"] = system_content
            response = await client.post(
                build_anthropic_url(settings["base_url"], "/messages"),
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            ensure_success_response(response, provider_name)
            text = _extract_text_from_anthropic_result(response.json())
        elif provider == "gemini":
            response = await client.post(
                build_gemini_url(settings["base_url"], f"/models/{model}:generateContent"),
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json=_build_gemini_payload(messages, max_tokens=max_tokens, temperature=temperature),
            )
            ensure_success_response(response, provider_name)
            text = _extract_text_from_gemini_result(response.json())
        elif provider == "dashscope_app":
            base = settings["base_url"]
            if "/apps/" not in base:
                raise ValueError("DashScope应用API地址中未找到app_id")
            app_id = base.split("/apps/", 1)[1].split("/", 1)[0]
            prompt = "\n".join(
                f"{clean_ai_text(message.get('role')) or 'user'}: {_normalize_message_content(message.get('content', ''))}"
                for message in messages
            )
            response = await client.post(
                f"https://dashscope.aliyuncs.com/api/v1/apps/{app_id}/completion",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "input": {"prompt": prompt},
                    "parameters": {"max_tokens": max_tokens, "temperature": temperature},
                    "debug": {},
                },
            )
            ensure_success_response(response, provider_name)
            result = response.json()
            text = _clean_ai_output_text((result.get("output") or {}).get("text") if isinstance(result, dict) else "")
        else:
            if settings.get("openai_endpoint") == "responses":
                response = await client.post(
                    build_openai_url(settings["base_url"], "/responses"),
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=_build_openai_responses_payload(
                        messages,
                        model=model,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        reasoning_effort=reasoning_effort,
                    ),
                )
            else:
                response = await client.post(
                    build_openai_url(settings["base_url"], "/chat/completions"),
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": _build_openai_messages(messages),
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                        **({"reasoning_effort": reasoning_effort} if reasoning_effort else {}),
                    },
                )
            ensure_success_response(response, provider_name)
            result = response.json()
            text = _extract_text_from_openai_result(result)

    if not text:
        shape = _describe_openai_result_shape(result) if provider == "openai_compatible" else ""
        suffix = f"：{shape}" if shape else ""
        logger.warning(f"【AI接口】{provider_name} 返回200但未解析到文本{suffix}")
        raise RuntimeError(f"{provider_name}返回200但未解析到文本{suffix}")
    return text


async def call_ai_text_stream(
    provider_settings: dict[str, Any],
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 1000,
    temperature: float = 0.7,
    timeout_seconds: float = 60.0,
    on_chunk: Callable[[str], Awaitable[None]] | None = None,
) -> str:
    """统一文本调用入口，OpenAI 兼容接口优先使用流式输出。"""
    settings = normalize_ai_settings(provider_settings)
    validate_ai_provider_transport(settings["base_url"])
    provider = settings["provider_type"]
    if provider != "openai_compatible":
        text = await call_ai_text(
            settings,
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout_seconds=timeout_seconds,
        )
        if on_chunk and text:
            await on_chunk(text)
        return text

    missing_fields = get_ai_settings_missing_fields(settings)
    if missing_fields:
        raise ValueError(f"AI配置未填写完整，请先补全：{'、'.join(missing_fields)}")

    provider_name = get_ai_provider_name(provider, settings["base_url"], settings["model_name"])
    key = settings["api_key"]
    model = settings["model_name"]
    reasoning_effort = clean_ai_text(settings.get("reasoning_effort"))
    if settings.get("openai_endpoint") == "responses":
        url = build_openai_url(settings["base_url"], "/responses")
        payload = _build_openai_responses_payload(
            messages,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            reasoning_effort=reasoning_effort,
            stream=True,
        )
    else:
        url = build_openai_url(settings["base_url"], "/chat/completions")
        payload = {
            "model": model,
            "messages": _build_openai_messages(messages),
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            **({"reasoning_effort": reasoning_effort} if reasoning_effort else {}),
        }

    chunks: list[str] = []
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        async with client.stream(
            "POST",
            url,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
        ) as response:
            if response.status_code < 200 or response.status_code >= 300:
                await response.aread()
                ensure_success_response(response, provider_name)
            async for line in response.aiter_lines():
                raw_line = line.strip()
                if not raw_line:
                    continue
                if raw_line.startswith("data:"):
                    data = raw_line[5:].strip()
                else:
                    continue
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except Exception:
                    continue
                delta = _extract_text_delta_from_openai_stream(chunk)
                if not delta:
                    continue
                chunks.append(delta)
                if on_chunk is not None:
                    await on_chunk(delta)

    text = "".join(chunks).strip()
    if not text:
        raise RuntimeError(f"{provider_name}返回空内容")
    return text


async def generate_ai_image(
    provider_settings: dict[str, Any],
    prompt: str,
    *,
    size: str = "1024x1024",
    timeout_seconds: float = 120.0,
) -> list[str]:
    """统一 AI 生图入口。当前仅启用 OpenAI 兼容 images/generations 协议。"""
    settings = normalize_ai_settings(provider_settings)
    validate_ai_provider_transport(settings["base_url"])
    provider = settings["provider_type"]
    if provider not in SUPPORTED_IMAGE_GENERATION_PROVIDERS:
        raise ValueError("当前服务商暂未提供统一AI生图协议，请配置OpenAI兼容图片通道")
    key = settings["api_key"]
    if not key:
        raise ValueError("请先填写API Key")
    prompt_text = clean_ai_text(prompt)
    if not prompt_text:
        raise ValueError("生图提示词不能为空")

    model = settings["model_name"] or "gpt-image-1"
    provider_name = get_ai_provider_name(provider, settings["base_url"], model)
    payload = {
        "model": model,
        "prompt": prompt_text,
        "size": clean_ai_text(size) or "1024x1024",
        "n": 1,
    }
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(
            build_openai_url(settings["base_url"], "/images/generations"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
        )
        ensure_success_response(response, provider_name)
        result = response.json()

    data = result.get("data", []) if isinstance(result, dict) else []
    image_refs: list[str] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("url"):
            image_refs.append(clean_ai_text(item["url"]))
            continue
        if item.get("b64_json"):
            mime_type = mimetypes.types_map.get(".png", "image/png")
            try:
                base64.b64decode(str(item["b64_json"]), validate=True)
            except Exception as exc:
                raise RuntimeError("AI生图返回了无效的base64图片") from exc
            image_refs.append(f"data:{mime_type};base64,{item['b64_json']}")
    if not image_refs:
        raise RuntimeError(f"{provider_name}未返回图片")
    return image_refs


def normalize_model_options(models: list[dict[str, Any]]) -> list[dict[str, str]]:
    """规范化模型选项"""
    seen: set[str] = set()
    options: list[dict[str, str]] = []
    for model in models:
        model_id = clean_ai_text(model.get("id") or model.get("name") or model.get("model"))
        if model_id.startswith("models/"):
            model_id = model_id.split("/", 1)[1]
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        display_name = clean_ai_text(model.get("display_name") or model.get("displayName") or model.get("name"))
        if display_name.startswith("models/"):
            display_name = model_id
        options.append({"id": model_id, "name": display_name or model_id})
    return options


async def fetch_ai_model_list(provider_type: Any, base_url: Any, api_key: Any) -> list[dict[str, str]]:
    """按服务商协议获取模型列表"""
    settings = normalize_ai_settings({"provider_type": provider_type, "base_url": base_url, "api_key": api_key})
    validate_ai_provider_transport(settings["base_url"])
    provider = settings["provider_type"]
    key = settings["api_key"]
    if not key:
        raise ValueError("请先填写API Key")

    if provider == "dashscope_app":
        raise ValueError("DashScope应用API不支持自动获取模型列表，请手动填写模型名称")

    async with httpx.AsyncClient(timeout=30.0) as client:
        if provider == "anthropic":
            url = build_anthropic_url(settings["base_url"], "/models")
            response = await client.get(
                url,
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
            )
            ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"]))
            result = response.json()
            data = result.get("data", []) if isinstance(result, dict) else []
            return normalize_model_options(data if isinstance(data, list) else [])

        if provider == "gemini":
            url = build_gemini_url(settings["base_url"], "/models")
            response = await client.get(
                url,
                headers={
                    "x-goog-api-key": key,
                    "Content-Type": "application/json",
                },
            )
            ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"]))
            result = response.json()
            data = result.get("models", []) if isinstance(result, dict) else []
            if isinstance(data, list):
                data = [
                    item for item in data
                    if not isinstance(item, dict)
                    or "supportedGenerationMethods" not in item
                    or "generateContent" in item.get("supportedGenerationMethods", [])
                ]
            return normalize_model_options(data if isinstance(data, list) else [])

        url = build_openai_url(settings["base_url"], "/models")
        response = await client.get(url, headers={"Authorization": f"Bearer {key}"})
        ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"]))
        result = response.json()
        if isinstance(result, dict):
            data = result.get("data") or result.get("models") or []
        elif isinstance(result, list):
            data = result
        else:
            data = []
        return normalize_model_options(data if isinstance(data, list) else [])


async def test_ai_connection(
    provider_type: Any,
    base_url: Any,
    api_key: Any,
    model_name: Any,
    openai_endpoint: Any = "",
    reasoning_effort: Any = "",
) -> str:
    """按服务商协议测试AI连接"""
    raw_settings = {
        "provider_type": provider_type,
        "base_url": base_url,
        "api_key": api_key,
        "model_name": model_name,
        "openai_endpoint": openai_endpoint,
        "reasoning_effort": reasoning_effort,
    }
    missing_fields = get_ai_settings_missing_fields(raw_settings)
    if missing_fields:
        raise ValueError(f"AI配置未填写完整，请先补全：{'、'.join(missing_fields)}")

    settings = normalize_ai_settings(raw_settings)
    validate_ai_provider_transport(settings["base_url"])
    provider = settings["provider_type"]
    key = settings["api_key"]
    model = settings["model_name"]
    if not key:
        raise ValueError("未配置API Key，请先配置AI设置")

    max_tokens = 100
    temperature = 0.7
    messages = [
        {"role": "system", "content": "你是AI连接测试助手。"},
        {"role": "user", "content": "你好，请回复'测试成功'"},
    ]

    async with httpx.AsyncClient(timeout=30.0) as client:
        if provider == "anthropic":
            url = build_anthropic_url(settings["base_url"], "/messages")
            system_content = ""
            user_messages: list[dict[str, str]] = []
            for msg in messages:
                role = msg.get("role")
                content = msg.get("content", "")
                if role == "system":
                    system_content = content
                elif role in ("user", "assistant"):
                    user_messages.append({"role": role, "content": content})
            payload = {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": user_messages or [{"role": "user", "content": ""}],
            }
            if system_content:
                payload["system"] = system_content
            response = await client.post(
                url,
                headers={
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"], model))
            result = response.json()
            content = result.get("content", []) if isinstance(result, dict) else []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                    return _clean_ai_output_text(item["text"])
            raise RuntimeError(f"Anthropic响应格式错误: {str(result)[:500]}")

        if provider == "gemini":
            url = build_gemini_url(settings["base_url"], f"/models/{model}:generateContent")
            system_instruction = ""
            user_content_parts: list[str] = []
            for msg in messages:
                if msg["role"] == "system":
                    system_instruction = msg["content"]
                elif msg["role"] == "user":
                    user_content_parts.append(msg["content"])
            user_content = "\n".join(user_content_parts)
            if not user_content:
                raise ValueError("未在消息中找到用户内容")
            payload = {
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_tokens,
                },
            }
            if system_instruction:
                payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}
            response = await client.post(
                url,
                headers={
                    "x-goog-api-key": key,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"], model))
            result = response.json()
            try:
                return _clean_ai_output_text(result["candidates"][0]["content"]["parts"][0]["text"])
            except Exception as exc:
                raise RuntimeError(f"Gemini响应格式错误: {str(result)[:500]}") from exc

        if provider == "dashscope_app":
            base = settings["base_url"]
            if "/apps/" not in base:
                raise ValueError("DashScope应用API地址中未找到app_id")
            app_id = base.split("/apps/", 1)[1].split("/", 1)[0]
            url = f"https://dashscope.aliyuncs.com/api/v1/apps/{app_id}/completion"
            system_content = ""
            user_content = ""
            for msg in messages:
                if msg["role"] == "system":
                    system_content = msg["content"]
                elif msg["role"] == "user":
                    user_content = msg["content"]
            if system_content and user_content:
                prompt = f"{system_content}\n\n用户问题：{user_content}\n\n请直接回答用户的问题："
            elif user_content:
                prompt = user_content
            else:
                prompt = "\n".join([f"{msg['role']}: {msg['content']}" for msg in messages])
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "input": {"prompt": prompt},
                    "parameters": {"max_tokens": max_tokens, "temperature": temperature},
                    "debug": {},
                },
            )
            ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"], model))
            result = response.json()
            try:
                return _clean_ai_output_text(result["output"]["text"])
            except Exception as exc:
                raise RuntimeError(f"DashScope应用响应格式错误: {str(result)[:500]}") from exc

        url = build_openai_url(settings["base_url"], "/chat/completions")
        # 优先使用字符串 content（兼容性最广），失败后回退到数组形式（兼容omni等多模态模型）
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if settings.get("openai_endpoint") == "responses":
            response = await client.post(
                build_openai_url(settings["base_url"], "/responses"),
                headers=headers,
                json=_build_openai_responses_payload(
                    messages,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    reasoning_effort=clean_ai_text(settings.get("reasoning_effort")),
                ),
            )
            ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"], model))
            result = response.json()
            text = _extract_text_from_openai_result(result)
            if text:
                return text
            raise RuntimeError(f"OpenAI Responses响应格式错误: {str(result)[:500]}")
        response = await client.post(
            url,
            headers=headers,
            json={
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        if response.status_code == 400:
            # 多模态/全模态模型可能要求 content 为数组格式，回退重试
            logger.info(f"【AI接口】OpenAI兼容 字符串content被拒绝，尝试数组content格式 model={model}")
            converted_messages = []
            for msg in messages:
                content = msg.get("content")
                if isinstance(content, str):
                    converted_messages.append({**msg, "content": [{"type": "text", "text": content}]})
                else:
                    converted_messages.append(msg)
            response = await client.post(
                url,
                headers=headers,
                json={
                    "model": model,
                    "messages": converted_messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
            )
        ensure_success_response(response, get_ai_provider_name(provider, settings["base_url"], model))
        result = response.json()
        try:
            return _clean_ai_output_text(result["choices"][0]["message"]["content"])
        except Exception as exc:
            raise RuntimeError(f"OpenAI兼容响应格式错误: {str(result)[:500]}") from exc
