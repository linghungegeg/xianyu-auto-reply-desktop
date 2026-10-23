"""官方推荐上报服务

发布成功后把商品数据上报到云端，供「官方推荐」使用。

为什么需要上报：
- 云端没有商品数据（商品只存在各用户本地库），后台无法列出商品供勾选。
- 由客户端在发布/同步后把商品快照上报云端，后台即可基于快照管理推荐位。

两条上报路径（都由本模块处理）：
1. **指定账号**：后台把某账号配为「来源账号」→ 该账号的商品上报后自动上架（免审核）。
2. **指定商品**：后台手动填商品ID → 商品上报后进待审核，等管理员审核。

失败一律不影响发布主流程：网络/云端异常只记日志。
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# 云端上报超时（秒）。上报是尽力而为，不宜拖住发布流程。
_REPORT_TIMEOUT = 15.0

_REPORT_PATH = "/api/v1/official-recommendations/report"


def _cloud_base_url() -> str:
    import os

    return (
        os.environ.get("CLOUD_API_BASE_URL")
        or os.environ.get("REMOTE_OFFICIAL_BASE_URL")
        or "https://xy.1yxku.com"
    ).strip().rstrip("/")


def load_client_identity() -> dict[str, str] | None:
    """读取本机激活身份（卡密 + 机器码），用于云端上报鉴权。

    为什么不用云端登录令牌：上报发生在**发布成功之后的后台流程**里，那时前端的
    请求上下文早已结束，拿不到 localStorage 里的 `cloud_auth_token`。本机
    `license.dat` 里的卡密+机器码是打包客户端唯一稳定可用的身份凭证，
    云端 `/activation/client/*` 已用同一套凭证做公开端点鉴权。

    读不到（未激活/文件损坏/非客户端环境）时返回 None，由调用方跳过上报。
    """
    try:
        from launcher.activation import get_local_license_identity
        from launcher.hardware_id import generate_machine_id

        identity = get_local_license_identity(generate_machine_id())
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"读取本机激活身份失败（跳过官方推荐上报）: {type(exc).__name__}: {exc}")
        return None
    if not identity:
        return None
    # 归一化：云端按大写比对卡密与机器码（卡密在库里是大写），
    # 手工改过的 license.dat 也不能因此被拒。
    card_code = str(identity.get("card_code") or "").strip().upper()
    machine_id = str(identity.get("machine_id") or "").strip().upper()
    if not card_code or not machine_id:
        return None
    return {"card_code": card_code, "machine_id": machine_id}


async def report_account_items_to_cloud(
    session: Any,
    account: Any,
    *,
    only_item_ids: list[str] | None = None,
    listed_only: bool = True,
) -> dict[str, Any]:
    """把某账号在本地的商品上报云端官方推荐（尽力而为）。

    所有上报入口（发布后同步 / 手动获取商品）都调用本函数，
    因此把「查库 + 组装 + 上报」收在一处，避免各路径各写一份而漏掉字段。

    为什么在同步之后做：云端没有商品数据，推荐位内容靠客户端上报维护；
    同步刚刷新过商品数据，是天然时机。

    Args:
        only_item_ids: 只上报这些商品（None = 该账号全部）。
            手动获取商品时传入本次抓到的 ID，避免每次全量重报。
        listed_only: 只上报**在售**商品（``listing_visible`` 不为 False）。
            已下架的商品进推荐位会让用户点开发现买不到，故默认过滤。

    失败只记日志并返回结果，绝不抛给调用方——上报与发布无关。
    """
    try:
        from sqlalchemy import select

        from common.models.xy_catalog_item import XYCatalogItem

        stmt = select(XYCatalogItem).where(XYCatalogItem.account_pk == account.id)
        if only_item_ids:
            stmt = stmt.where(XYCatalogItem.item_id.in_(list(only_item_ids)))
        rows = (await session.execute(stmt)).scalars().all()

        items: list[dict[str, Any]] = []
        skipped_offline = 0
        for row in rows:
            metadata = row.metadata_json or {}
            if listed_only and metadata.get("listing_visible") is False:
                skipped_offline += 1
                continue
            images = metadata.get("images")
            if not isinstance(images, list):
                images = []
            items.append({
                "item_id": row.item_id,
                "title": row.title,
                "price": row.price,
                "description": metadata.get("description"),
                "images": images,
                "category": metadata.get("category"),
            })

        if not items:
            reason = "本地没有可上报的在售商品" if skipped_offline else "本地没有该账号的商品"
            return {"success": False, "message": f"{reason}，跳过上报"}

        result = await report_items_to_cloud(str(account.account_id), items)
        if skipped_offline:
            logger.info(
                f"账号 {getattr(account, 'account_id', '?')} 上报时跳过 {skipped_offline} 个已下架商品"
            )
        return result
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            f"账号 {getattr(account, 'account_id', '?')} 官方推荐上报失败（不影响发布）: "
            f"{type(exc).__name__}: {exc}"
        )
        return {"success": False, "message": str(exc)}


def build_report_items(account_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把本地商品记录转成云端上报格式。

    只上报云端展示需要的字段；图片用闲鱼 CDN 直链，不下载。
    """
    result: list[dict[str, Any]] = []
    for item in items:
        item_id = str(item.get("item_id") or item.get("id") or "").strip()
        if not item_id:
            continue
        images = item.get("images")
        if not isinstance(images, list):
            images = []
        result.append({
            "item_id": item_id,
            "title": str(item.get("title") or item.get("item_title") or "")[:200],
            "price": item.get("item_price") or item.get("price"),
            "description": item.get("item_description") or item.get("description"),
            # 只保留字符串 URL，避免把本地路径或异常结构带上去
            "images": [str(u) for u in images if isinstance(u, str) and u.strip()],
            "category": item.get("item_category") or item.get("category"),
            "account_id": account_id,
        })
    return result


async def report_items_to_cloud(
    account_id: str,
    items: list[dict[str, Any]],
    *,
    identity: dict[str, str] | None = None,
) -> dict[str, Any]:
    """把商品上报到云端官方推荐接口。

    鉴权用本机卡密+机器码（``identity``），不传时自动读取本机激活文件。
    云端 `/report` 需要鉴权（实测未带凭证返回 401），而本机激活身份是
    打包客户端在后台流程里唯一可用的稳定凭证。

    返回云端响应体；任何异常都返回 {"success": False, "message": ...}，
    绝不抛给调用方——上报失败不应影响发布。
    """
    payload_items = build_report_items(account_id, items)
    if not payload_items:
        return {"success": False, "message": "没有可上报的商品"}

    resolved_identity = identity if identity is not None else load_client_identity()
    if not resolved_identity:
        logger.info("本机未激活（读不到卡密/机器码），跳过官方推荐上报")
        return {"success": False, "message": "本机未激活，无法上报"}

    url = f"{_cloud_base_url()}{_REPORT_PATH}"
    headers = {"Content-Type": "application/json"}

    try:
        async with httpx.AsyncClient(timeout=_REPORT_TIMEOUT, trust_env=False) as client:
            response = await client.post(
                url,
                json={"items": payload_items, **resolved_identity},
                headers=headers,
            )
        if response.status_code >= 400:
            logger.warning(
                f"官方推荐上报失败（HTTP {response.status_code}）: {response.text[:200]}"
            )
            return {"success": False, "message": f"HTTP {response.status_code}"}
        data = response.json()
        logger.info(
            f"官方推荐上报完成: account={account_id}, 上报={len(payload_items)}, 结果={data.get('message')}"
        )
        return data if isinstance(data, dict) else {"success": True}
    except Exception as exc:  # noqa: BLE001
        # 上报是尽力而为：网络/云端异常都不该影响发布
        logger.warning(f"官方推荐上报异常（不影响发布）: {type(exc).__name__}: {exc}")
        return {"success": False, "message": str(exc)}
