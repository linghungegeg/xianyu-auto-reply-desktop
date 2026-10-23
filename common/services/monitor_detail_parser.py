"""
闲鱼商品详情解析器

从 mtop.taobao.idle.pc.detail 的响应里提取搬家所需字段（描述、图片、分类、价格）。

响应结构：``{"data": {"itemDO": {...}, "sellerDO": {...}, ...}}``，
但闲鱼会随版本调整字段位置，故所有取值均容错：拿不到返回 None/空列表，
不让单个字段缺失导致整条搬家失败。
"""
from __future__ import annotations

import json
from typing import Any, Optional

# 图片数量上限（闲鱼发布最多 9 张）
MAX_IMAGES = 9


def _load_body(response: Any) -> Optional[dict[str, Any]]:
    """把 read-detail 的响应体解析成字典。"""
    if isinstance(response, dict):
        body = response.get("body")
    else:
        body = response
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except (ValueError, TypeError):
            return None
    return body if isinstance(body, dict) else None


def extract_detail_payload(result: Any) -> Optional[dict[str, Any]]:
    """从 read_item_detail 的返回里取出 ``data`` 段。

    ``result`` 是 ElectronAccountContextClient.read_item_detail 的返回值，
    形如 ``{"responses": [{"url": ..., "body": "..."}]}``。
    """
    if not isinstance(result, dict):
        return None
    responses = result.get("responses")
    if not isinstance(responses, list):
        return None
    for response in responses:
        if not isinstance(response, dict):
            continue
        body = _load_body(response)
        if not body:
            continue
        data = body.get("data")
        if isinstance(data, dict) and data.get("itemDO"):
            return data
    return None


def extract_images(item_do: dict[str, Any]) -> list[str]:
    """提取商品图片 URL，主图排在最前，最多 9 张。"""
    raw = item_do.get("imageInfos")
    if not isinstance(raw, list):
        return []

    ordered: list[str] = []
    others: list[str] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        url = entry.get("url") or entry.get("picUrl")
        if not isinstance(url, str) or not url.strip():
            continue
        url = url.strip()
        # 主图优先（major=True），其余按原顺序
        if entry.get("major") is True:
            if url not in ordered:
                ordered.append(url)
        elif url not in others:
            others.append(url)

    merged = ordered + [url for url in others if url not in ordered]
    return merged[:MAX_IMAGES]


def extract_card_images(card_data: dict[str, Any]) -> list[str]:
    """从商品列表接口的 cardData 里提取图片 URL。

    与 ``extract_images`` 的区别（这是两个接口的差异，不是重复实现）：
    - 列表接口把图片放在 ``detailParams.imageInfos``，且该值是 **JSON 字符串**
      （详情接口是顶层 ``imageInfos`` 数组），直接当 list 用会取不到任何图；
    - 列表接口的 ``picInfo.picUrl`` 只有一张主图，作为兜底。
    图片没抓到会让「复制到素材库」发布出无图商品，故两级兜底都保留。

    字段名同时接受驼峰与下划线两种写法：列表接口原始响应是 ``detailParams``，
    但落库进 ``metadata.detail`` 时被规范成 ``detail_params``（``pic_info`` 同理），
    只认一种会导致「实时抓取能出图、读库却出不了图」。
    """
    container = card_data.get("detailParams")
    if not isinstance(container, dict):
        container = card_data.get("detail_params")
    raw: Any = container.get("imageInfos") if isinstance(container, dict) else None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            raw = None

    images = extract_images({"imageInfos": raw}) if isinstance(raw, list) else []

    if not images:
        # 兜底：picInfo 里的单张主图（老版本列表接口可能没有 detailParams）
        pic_info = card_data.get("picInfo")
        if not isinstance(pic_info, dict):
            pic_info = card_data.get("pic_info")
        if isinstance(pic_info, dict):
            url = pic_info.get("picUrl") or pic_info.get("url")
            if isinstance(url, str) and url.strip():
                images = [url.strip()]
    return images


def extract_price(item_do: dict[str, Any]) -> Optional[float]:
    """提取价格数值。

    闲鱼同一商品可能同时给出多个价格字段，且未必一致：
    - ``originalPrice`` 有时为 '0'（部分商品不填），而真实售价在 ``soldPrice``
    - ``defaultPrice`` 可能是布尔 False
    因此这里取所有有效价格字段中的**最大值**，避免因某个字段为 0 而误判为"无价格"。
    """
    candidates: list[float] = []
    for key in ("originalPrice", "soldPrice", "defaultPrice", "price", "promotionPrice"):
        value = item_do.get(key)
        if value is None or isinstance(value, bool):
            continue
        try:
            price = float(value)
        except (TypeError, ValueError):
            continue
        if price > 0:
            candidates.append(price)
    return max(candidates) if candidates else None


def extract_category_id(item_do: dict[str, Any]) -> Optional[str]:
    """提取分类ID（发布时需作为 catId 使用）。"""
    cat = item_do.get("itemCatDTO")
    if isinstance(cat, dict):
        cat_id = cat.get("catId")
        if cat_id is not None:
            return str(cat_id)
    category_id = item_do.get("categoryId")
    if category_id is not None:
        return str(category_id)
    return None


def extract_description(item_do: dict[str, Any]) -> Optional[str]:
    """提取商品描述正文。

    描述的位置随接口/版本不同，实测有两种：
    - ``itemDO.itemTextDTO.desc``：详情接口（mtop.taobao.idle.pc.detail）的真实结构；
    - ``itemDO.desc``：早期结构/部分响应。
    只认后者会让描述恒为空（搬家与商品同步都会拿不到正文），故两者都取。

    **不做标题剥离**：实测详情接口返回的 desc 里，标题与正文是**直接相连**的
    （如「Discord自动采集加好友工具｜…｜多窗口集成\n\n适用于…」，标题后紧跟
    正文首字，中间无分隔符），没有可靠的边界可依。曾尝试「标题后接空白才剥离」，
    结果对真实数据完全无效，却会误删「标题\n\n正文」形态描述的第一行。
    与其留下一个既不生效又有误伤风险的规则，不如原样返回。
    """
    text_dto = item_do.get("itemTextDTO")
    if isinstance(text_dto, dict):
        desc = text_dto.get("desc")
        if isinstance(desc, str) and desc.strip():
            return desc.strip()
    desc = item_do.get("desc")
    if isinstance(desc, str) and desc.strip():
        return desc.strip()
    return None


def parse_item_detail(result: Any) -> Optional[dict[str, Any]]:
    """解析详情响应，返回搬家所需的字段集合。

    返回键：item_id / title / description / price / images / category_id /
    postage / quantity / want_count / browse_count / seller_id / seller_nick。
    结构不符合预期时返回 None。
    """
    data = extract_detail_payload(result)
    if not data:
        return None

    item_do = data.get("itemDO")
    if not isinstance(item_do, dict):
        return None

    item_id = item_do.get("itemId")
    if item_id is None:
        return None

    seller_do = data.get("sellerDO")
    seller = seller_do if isinstance(seller_do, dict) else {}

    postage: Optional[float] = None
    raw_postage = item_do.get("transportFee")
    if raw_postage is not None:
        try:
            postage = float(raw_postage)
        except (TypeError, ValueError):
            postage = None

    return {
        "item_id": str(item_id),
        "title": (item_do.get("title") or "").strip() or None,
        "description": extract_description(item_do),
        "price": extract_price(item_do),
        "images": extract_images(item_do),
        "category_id": extract_category_id(item_do),
        "postage": postage,
        "quantity": item_do.get("quantity"),
        "want_count": item_do.get("wantCnt"),
        "browse_count": item_do.get("browseCnt"),
        "seller_id": str(seller.get("sellerId") or seller.get("userId") or "") or None,
        "seller_nick": seller.get("nick") or seller.get("userNick") or None,
    }


def parse_item_id_from_url(url: str) -> Optional[str]:
    """从闲鱼商品链接里提取 item_id。

    支持 ``https://www.goofish.com/item?id=123``、
    ``https://h5.m.goofish.com/item?id=123``、以及纯数字 ID。
    """
    if not url:
        return None
    text = str(url).strip()
    if text.isdigit():
        return text

    from urllib.parse import parse_qs, urlsplit

    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    query = parse_qs(parts.query)
    for key in ("id", "itemId", "item_id"):
        values = query.get(key)
        if values and values[0].strip().isdigit():
            return values[0].strip()

    # 兜底：路径里的长数字串
    import re

    matched = re.search(r"(\d{8,})", parts.path or "")
    return matched.group(1) if matched else None
