"""
公共闲鱼发布服务

功能：
1. 统一加载闲鱼发布器实现
2. 为不同后端提供共享的直调发布入口
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from loguru import logger

from common.services.backend_web_loader import load_backend_web_class
from common.services.electron_account_context import get_electron_account_context

# 图片既可能以本机绝对路径给出（单品发布页上传后返回），也可能以
# /static/uploads/... 的 URL 形式给出（素材库存的是这种），两种都要能解析。
STATIC_URL_PREFIX = "/static/"


def _resolve_local_image_path(raw: Any, static_root: str | Path | None) -> str | None:
    """把一条图片记录解析成本机文件路径；已经是 http(s) 或解析不出来则返回 None。"""
    value = str(raw or "").strip()
    if not value or value.startswith(("http://", "https://")):
        return None
    if value.startswith(STATIC_URL_PREFIX):
        if not static_root:
            return None
        candidate = Path(static_root) / value[len(STATIC_URL_PREFIX):]
    else:
        candidate = Path(value)
    return str(candidate) if candidate.is_file() else None


async def upload_local_images_to_cdn(
    item_data: dict,
    cookie: str,
    static_root: str | Path | None = None,
) -> tuple[list[str], list[str]]:
    """把 item_data 里的本机图片上传到闲鱼 CDN。

    返回 (CDN URL 列表, 失败项描述)。已经是 CDN URL 的直接透传，不上传。

    发布接口要求 ``imageInfoDOList`` 里是闲鱼自己的 CDN 地址（本地路径会被
    当成无效图片，接口报 ``FAIL_BIZ_ITEM_NO_PICS``）。改接口前这一步由发布页
    自己完成（把本地文件塞进 input[type=file] 由页面上传），改接口后必须自己传。
    """
    raw_images = item_data.get("images") or item_data.get("image_urls") or []
    if not isinstance(raw_images, list) or not raw_images:
        return [], []

    from common.utils.image_uploader import ImageUploader

    uploaded: list[str] = []
    failures: list[str] = []
    uploader = ImageUploader(cookie or "")
    async with uploader:
        for raw in raw_images:
            value = str(raw or "").strip()
            if not value:
                continue
            if value.startswith(("http://", "https://")):
                uploaded.append(value)
                continue
            local_path = _resolve_local_image_path(value, static_root)
            if not local_path:
                failures.append(f"{value}（文件不存在）")
                continue
            url = await uploader.upload_image(local_path)
            if url:
                uploaded.append(url)
            else:
                failures.append(f"{value}（上传失败）")
    return uploaded, failures


class ElectronAccountPublisher:
    """本地客户端发布器适配器，始终使用 Electron 账号 session。"""

    def __init__(self, static_root: str | Path | None = None) -> None:
        self.static_root = static_root
        self.account_id = ""

    async def initialize(self, headless: bool = False, profile_key: str | None = None) -> None:
        prefix = "account:"
        if profile_key and profile_key.startswith(prefix):
            self.account_id = profile_key[len(prefix):]

    async def set_cookies(self, cookies_str: str) -> None:
        """兼容旧调用方；Electron session 不接受 Python Cookie 注入。"""
        return None

    async def publish_item(
        self,
        item_data: dict,
        cookie_data: dict,
        reuse_browser: bool = False,
        should_close: bool = True,
    ) -> dict:
        account_id = str(cookie_data.get("account_id") or self.account_id or "").strip()
        if not account_id:
            return {"success": False, "message": "缺少账号标识，无法定位 Electron 账号上下文"}
        self.account_id = account_id
        try:
            images, failures = await upload_local_images_to_cdn(
                item_data,
                str(cookie_data.get("cookie") or ""),
                self.static_root,
            )
            if failures:
                return {
                    "success": False,
                    "message": f"商品图片上传失败: {'、'.join(failures)}",
                }
            if not images:
                return {"success": False, "message": "至少需要一张商品图片"}
            # 发布接口只认 CDN 地址，用 image_urls 覆盖掉本机路径。
            payload = {**item_data, "image_urls": images}
            return await get_electron_account_context().publish_item(
                account_id,
                payload,
                show=bool(cookie_data.get("show_browser", True)),
            )
        except Exception as exc:
            logger.error(f"Electron 账号上下文发布失败: {exc}")
            return {"success": False, "message": str(exc)}

    async def close(self) -> None:
        return None


def get_xianyu_publisher_class() -> type[Any]:
    """动态加载并返回共享闲鱼发布器类。"""
    return load_backend_web_class(
        module_name="common.services._shared_xianyu_publisher",
        relative_path="backend-web/app/services/xianyu_publisher.py",
        class_name="XianyuPublisher",
    )


def create_xianyu_publisher(static_root: str | Path | None = None) -> Any:
    """创建一个共享闲鱼发布器实例。"""
    if os.getenv("LOCAL_CLIENT_MODE", "").strip().lower() == "true":
        return ElectronAccountPublisher(static_root=static_root)
    publisher_class = get_xianyu_publisher_class()
    return publisher_class(static_root=static_root)


async def publish_single_item(
    item_data: dict,
    cookie: str,
    account_id: str,
    show_browser: bool = False,
    static_root: str | Path | None = None,
) -> dict:
    """使用共享发布器执行一次单品发布。"""
    publisher = create_xianyu_publisher(static_root=static_root)
    return await publisher.publish_item(
        item_data=item_data,
        cookie_data={
            "cookie": cookie,
            "account_id": account_id,
            "show_browser": show_browser,
        },
        reuse_browser=False,
        should_close=True,
    )
