"""价格解析工具。

采集到的商品价格是原文（如 "¥3"、"1.2万"、"面议"），入库前需统一转成 Decimal。
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Optional

_CENT = Decimal("0.01")
_EMPTY_PRICE_TEXTS = {"", "-", "n/a", "none", "null", "暂无", "价格异常", "面议"}


def _quantize_price(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def parse_price_decimal(value: Any) -> Optional[Decimal]:
    """将采集价格转为 Decimal；非法、空值、非固定价格返回 None。"""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return _quantize_price(value)
    text = str(value).strip().lower()
    if text in _EMPTY_PRICE_TEXTS:
        return None
    text = (
        text.replace("¥", "")
        .replace("￥", "")
        .replace("rmb", "")
        .replace(",", "")
        .strip()
    )
    multiplier = Decimal("1")
    if text.endswith("万"):
        multiplier = Decimal("10000")
        text = text[:-1].strip()
    try:
        price = Decimal(text) * multiplier
    except (InvalidOperation, ValueError):
        return None
    if price < 0:
        return None
    return _quantize_price(price)


def decimal_to_text(value: Optional[Decimal]) -> Optional[str]:
    """将 Decimal 还原为两位小数的字符串，None 原样返回。"""
    if value is None:
        return None
    return str(_quantize_price(value))
