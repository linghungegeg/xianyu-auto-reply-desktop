"""
闲鱼搜索结果解析器

把闲鱼搜索接口（mtop.taobao.idlemtopsearch.pc.search）返回的嵌套结构，
解析成监控入库需要的扁平字段。

设计要点：闲鱼返回结构会随版本变化，所有字段一律容错提取——拿不到就返回 None，
绝不让单个字段的缺失导致整批采集失败。
"""
from __future__ import annotations

import re
from typing import Any, Optional

# 标签文本里表示降价的字样
_PRICE_DROP_MARKERS = ("降价", "降幅", "直降")
# 想要数标签形如「107人想要」
_WANT_PATTERN = re.compile(r"(\d+)\s*人想要")


def _iter_content_texts(node: Any) -> list[str]:
    """递归收集结构里所有 ``content`` 文本（闲鱼把文案分散在多层 label/tag 里）。"""
    texts: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            content = value.get("content")
            if isinstance(content, str) and content.strip():
                texts.append(content.strip())
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(node)
    return texts


def extract_price_text(price_node: Any) -> Optional[str]:
    """从 price 结构里拼接价格原文（闲鱼把「¥」和数字拆成多个 text 片段）。"""
    if isinstance(price_node, str):
        return price_node.strip() or None
    if isinstance(price_node, list):
        parts = [
            str(part.get("text"))
            for part in price_node
            if isinstance(part, dict) and part.get("text") is not None
        ]
        joined = "".join(parts).strip()
        return joined or None
    if isinstance(price_node, dict):
        text = price_node.get("text")
        return str(text).strip() if text is not None else None
    return None


def extract_want_count(node: Any) -> Optional[int]:
    """从标签文本里提取想要人数（如「107人想要」）。"""
    for text in _iter_content_texts(node):
        matched = _WANT_PATTERN.search(text)
        if matched:
            try:
                return int(matched.group(1))
            except ValueError:
                continue
    return None


def extract_tags(node: Any) -> list[str]:
    """提取商品标签（降价、上新、包邮等），去重并保持出现顺序。"""
    keywords = ("天内", "上新", "降价", "降幅", "直降", "包邮", "人想要", "次浏览")
    tags: list[str] = []
    for text in _iter_content_texts(node):
        if len(text) > 40:
            continue
        if any(keyword in text for keyword in keywords) and text not in tags:
            tags.append(text)
    return tags


def parse_search_item(raw_item: Any) -> Optional[dict[str, Any]]:
    """解析搜索结果里的单条商品。

    返回字段与 ``MonitorItem`` 对齐；结构不符合预期时返回 None（跳过该条，
    不影响同批其他商品）。
    """
    if not isinstance(raw_item, dict):
        return None

    data = raw_item.get("data")
    if not isinstance(data, dict):
        return None
    item = data.get("item")
    if not isinstance(item, dict):
        return None
    main = item.get("main")
    if not isinstance(main, dict):
        return None
    ex_content = main.get("exContent")
    if not isinstance(ex_content, dict):
        return None

    item_id = ex_content.get("itemId")
    if item_id is None:
        # 部分卡片把 itemId 放在 detailParams 里
        detail_params = ex_content.get("detailParams")
        if isinstance(detail_params, dict):
            item_id = detail_params.get("itemId")
    if item_id is None:
        return None

    target_url = main.get("targetUrl")
    if not isinstance(target_url, str) or not target_url:
        target_url = f"https://www.goofish.com/item?id={item_id}"

    tags = extract_tags(ex_content)
    return {
        "item_id": str(item_id),
        "title": ex_content.get("title"),
        "price_text": extract_price_text(ex_content.get("price")),
        "ori_price_text": extract_price_text(ex_content.get("oriPrice")),
        "area": ex_content.get("area"),
        "pic_url": ex_content.get("picUrl"),
        "target_url": target_url,
        "seller_id": _extract_seller_id(ex_content),
        "seller_nick": ex_content.get("userNickName"),
        "want_count": extract_want_count(ex_content),
        "tags": tags,
        "is_price_drop": any(marker in tag for tag in tags for marker in _PRICE_DROP_MARKERS),
    }


def _extract_seller_id(ex_content: dict[str, Any]) -> Optional[str]:
    """从跳转参数里取卖家ID（闲鱼在 jump2XianYuHao.args.seller_id 提供）。"""
    jump = ex_content.get("jump2XianYuHao")
    if not isinstance(jump, dict):
        return None
    args = (jump.get("clickParam") or {}).get("args") if isinstance(jump.get("clickParam"), dict) else None
    if isinstance(args, dict):
        seller_id = args.get("seller_id") or args.get("user_id")
        if seller_id:
            return str(seller_id)
    return None


def parse_search_items(raw_items: Any) -> list[dict[str, Any]]:
    """批量解析搜索结果，跳过无法解析的条目。"""
    if not isinstance(raw_items, list):
        return []
    parsed: list[dict[str, Any]] = []
    for raw in raw_items:
        item = parse_search_item(raw)
        if item is not None:
            parsed.append(item)
    return parsed
