"""订单/商品 SKU 规格字符串解析工具。

闲鱼订单接口的 skuInfo 可能是多种格式：
- 单组：`颜色:红`
- 多组分隔：`颜色:红;尺码:L`、`颜色:红,尺码:L`、`颜色:红 尺码:L`（全角；、，同理）
- JSON：`{"颜色":"红","尺码":"L"}`

统一解析为 [{"name": 规格名, "value": 规格值}, ...]，并提供
「/」编码（names.join('/') / values.join('/')）写入订单与卡券的
spec_name / spec_value 字段——不加列、零迁移，与历史单组数据完全兼容。
"""
from __future__ import annotations

import json
import re
from typing import Any

# 组分隔符：半角/全角分号、逗号；换行也当分隔
_PAIR_SPLIT_RE = re.compile(r"[;；,，\n\r]+")


def parse_sku_info(raw: Any) -> list[dict[str, str]]:
    """把 skuInfo（任意格式）解析为规格组列表 [{name, value}]。"""
    if raw is None:
        return []
    if isinstance(raw, (dict, list)):
        return _from_json_like(raw)
    text = str(raw).strip()
    if not text:
        return []

    # JSON 字符串（如 '{"颜色":"红","尺码":"L"}'）
    if text.startswith("{") or text.startswith("["):
        try:
            return _from_json_like(json.loads(text))
        except (ValueError, TypeError):
            pass

    # 先按组分隔符拆分；没有分隔符则整体按单组处理
    parts = [p.strip() for p in _PAIR_SPLIT_RE.split(text) if p.strip()]
    if len(parts) <= 1:
        parts = [text]

    pairs: list[dict[str, str]] = []
    for part in parts:
        if ":" not in part and "：" not in part:
            continue
        name, value = re.split(r"[:：]", part, maxsplit=1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        pairs.append({"name": name, "value": value})
    return pairs


def _from_json_like(data: Any) -> list[dict[str, str]]:
    pairs: list[dict[str, str]] = []
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                continue
            name = str(key).strip()
            text = str(value).strip()
            if name and text:
                pairs.append({"name": name, "value": text})
        return pairs
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("spec_name") or item.get("key") or "").strip()
            value = str(item.get("value") or item.get("spec_value") or "").strip()
            if name and value:
                pairs.append({"name": name, "value": value})
        return pairs
    return []


def encode_spec_fields(pairs: list[dict[str, str]]) -> tuple[str, str]:
    """编码为 (spec_name, spec_value)：多组用 '/' 连接（与历史单组数据兼容）。"""
    if not pairs:
        return "", ""
    names = [p["name"] for p in pairs if p["name"]]
    values = [p["value"] for p in pairs if p["value"]]
    if len(names) != len(values):
        # 组数不对齐时按位置截断，避免数据错位
        length = min(len(names), len(values))
        names, values = names[:length], values[:length]
    return "/".join(names), "/".join(values)


def decode_spec_fields(spec_name: str | None, spec_value: str | None) -> list[dict[str, str]]:
    """从 spec_name/spec_value 还原规格组列表（卡券匹配比较用）。"""
    names = [n.strip() for n in (spec_name or "").split("/") if n.strip()]
    values = [v.strip() for v in (spec_value or "").split("/") if v.strip()]
    pairs = []
    for idx, name in enumerate(names):
        if idx < len(values):
            pairs.append({"name": name, "value": values[idx]})
    return pairs


def pairs_match(order_pairs: list[dict[str, str]], card_pairs: list[dict[str, str]]) -> bool:
    """卡券匹配：卡券标注的每组规格都必须能在订单规格中命中（子集匹配）。

    - 单组旧数据：订单 {'颜色':'红'} 卡券 {'颜色':'红'} → 命中（原精确匹配语义）
    - 多组：订单 {'颜色':'红','尺码':'L'} 卡券 {'颜色':'红'} → 命中（不限尺码）
    - 多组：订单 {'颜色':'红','尺码':'L'} 卡券 {'颜色':'红','尺码':'L'} → 命中
    - 卡券标了订单没有的组 → 不命中
    """
    if not card_pairs:
        return False
    order_map = {}
    for pair in order_pairs:
        order_map[pair["name"].strip().lower()] = pair["value"].strip().lower()
    for card_pair in card_pairs:
        card_name = card_pair["name"].strip().lower()
        card_value = card_pair["value"].strip().lower()
        if not card_name:
            return False
        if order_map.get(card_name) != card_value:
            return False
    return True
