"""
闲鱼商品搬家服务

功能：
1. 从闲鱼商品详情抓取完整信息（描述、图片、分类、价格、邮费）
2. 把商品图片下载到本地（转成 JPG，便于后续发布到闲鱼 CDN）
3. 写入当前用户的素材库，后续可编辑后发布

数据来源：
- 单条：商品链接或商品ID
- 批量：监控采集到的商品（已有 item_id，无需重新搜索）

设计说明：
- 抓取走 Electron 内置浏览器（真实登录页面内调 mtop），不直接用 Python 带 Cookie 请求。
- 图片必须落地到本地：闲鱼 CDN 有防盗链，且原商品下架后外链会失效，
  素材库要自包含。下载后统一转 JPG（闲鱼原图为 WebP，发布时可能不被接受）。
"""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from common.services.electron_account_context import (
    AccountBrowserContextError,
    get_electron_account_context,
)
from common.services.monitor_detail_parser import parse_item_detail, parse_item_id_from_url
from common.utils.price_utils import parse_price_decimal

# 单张图片下载超时与大小上限
_IMAGE_TIMEOUT = 20.0
_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10MB
# 搬家抓取详情的超时
_DETAIL_TIMEOUT = 30.0
# 批量搬家的并发上限（每个商品一次详情请求）
_BATCH_CONCURRENCY = 3


class ItemMoveError(RuntimeError):
    """搬家失败（抓取失败、商品不可用、图片下载失败等）。"""


def _products_dir() -> Path:
    """素材图片存放目录（必须与静态服务挂载的目录一致）。

    静态服务把 /static 挂到 backend-web/data（见后端启动日志
    「静态文件路径已挂载: /static -> .../backend-web/data」），
    因此图片要落在 <该目录>/uploads/products，否则前端拿不到图。

    难点：`local_sqlite_file` 的解析依赖进程 cwd——从项目根运行得到
    `项目根/data`，从 backend-web 目录运行得到 `backend-web/data`。
    搬家既可能由后端接口触发（cwd=项目根），也可能由飞书指令从
    websocket 进程触发，cwd 不确定，因此这里**按优先级探测候选目录**，
    选第一个已存在的，避免写错地方导致图片 404。

    注意：不能 `from app.core.paths import get_upload_path`——
    `app` 是 backend-web 的包，其它进程导入会报 `No module named 'app'`。
    """
    import os

    candidates: list[Path] = []

    env_dir = (os.environ.get("STATIC_DIR") or "").strip()
    if env_dir:
        root = Path(env_dir)
        if not root.is_absolute():
            root = Path.cwd() / root
        candidates.append(root / "uploads" / "products")

    try:
        from common.core.config import get_settings

        settings = get_settings()
        if getattr(settings, "is_sqlite_database", False):
            candidates.append(settings.local_sqlite_file.parent / "uploads" / "products")
    except Exception:  # noqa: BLE001
        pass

    project_root = Path(__file__).resolve().parents[2]
    candidates.append(project_root / "backend-web" / "data" / "uploads" / "products")
    candidates.append(project_root / "data" / "uploads" / "products")

    # 已存在的优先；都不存在时用第一个（后续会创建）
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else project_root / "backend-web" / "data" / "uploads" / "products"


async def download_image_to_local(url: str, *, referer: str = "https://www.goofish.com/") -> Optional[str]:
    """下载图片到本地并转成 JPG，返回可直接入库的 URL（/static/uploads/products/xxx.jpg）。

    下载或转换失败返回 None（调用方跳过该图，不影响其他图片）。
    """
    if not url:
        return None
    try:
        async with httpx.AsyncClient(timeout=_IMAGE_TIMEOUT, follow_redirects=True, trust_env=False) as client:
            response = await client.get(url, headers={"Referer": referer, "User-Agent": "Mozilla/5.0"})
            response.raise_for_status()
            content = response.content
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"搬家下载图片失败 {url[:80]}: {exc}")
        return None

    if not content or len(content) > _MAX_IMAGE_BYTES:
        logger.warning(f"搬家图片大小异常（{len(content)} 字节），跳过：{url[:80]}")
        return None

    try:
        # PIL 处理放线程里，避免阻塞事件循环
        return await asyncio.to_thread(_save_as_jpeg, content)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"搬家图片转换失败 {url[:80]}: {exc}")
        return None


def _save_as_jpeg(content: bytes) -> Optional[str]:
    """把图片字节转存为 JPG（闲鱼原图为 WebP，发布链路按 JPG 处理更稳）。"""
    from io import BytesIO

    from PIL import Image

    upload_dir = _products_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)

    with Image.open(BytesIO(content)) as image:
        # 统一转 RGB（WebP/PNG 可能带透明通道，JPEG 不支持）
        if image.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", image.size, (255, 255, 255))
            converted = image.convert("RGBA")
            background.paste(converted, mask=converted.split()[-1])
            image = background
        elif image.mode != "RGB":
            image = image.convert("RGB")

        filename = f"move_{uuid.uuid4().hex}.jpg"
        target = upload_dir / filename
        image.save(target, format="JPEG", quality=92, optimize=True)

    return f"/static/uploads/products/{filename}"


class ItemMoveService:
    """商品搬家服务。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def resolve_account_id(self, owner_id: Optional[int]) -> Optional[str]:
        """取一个可用账号（详情接口需要账号登录态）。"""
        from sqlalchemy import select

        from common.models.xy_account import XYAccount

        stmt = select(XYAccount).where(XYAccount.status == "active")
        if owner_id is not None:
            stmt = stmt.where(XYAccount.owner_id == owner_id)
        result = await self._session.execute(stmt.order_by(XYAccount.id))
        account = result.scalars().first()
        return str(account.account_id) if account else None

    async def fetch_detail(self, account_id: str, item_id: str) -> dict[str, Any]:
        """抓取并解析商品详情。"""
        context = get_electron_account_context()
        if not context.available:
            raise ItemMoveError("内置浏览器上下文未就绪（请确认客户端正在运行）")

        try:
            result = await context.read_item_detail(
                account_id, item_id, timeout=_DETAIL_TIMEOUT, show=False,
            )
        except AccountBrowserContextError as exc:
            raise ItemMoveError(f"读取商品详情失败：{exc}") from exc

        if result.get("captcha"):
            raise ItemMoveError("读取详情被验证码拦截，请在客户端完成验证后重试")

        parsed = parse_item_detail(result)
        if not parsed:
            raise ItemMoveError("商品详情解析失败（商品可能已下架或结构变更）")
        return parsed

    async def move_one(
        self,
        *,
        owner_id: Optional[int],
        user_id: int,
        item_id: str,
        account_id: Optional[str] = None,
        source: str = "link",
        source_ref: Optional[str] = None,
    ) -> dict[str, Any]:
        """搬单个商品到素材库，返回 {success, message, material_id, item_id, title}。"""
        resolved_account = account_id or await self.resolve_account_id(owner_id)
        if not resolved_account:
            raise ItemMoveError("没有可用的闲鱼账号（账号未启用或已删除）")

        detail = await self.fetch_detail(resolved_account, item_id)

        title = detail.get("title")
        description = detail.get("description")
        price = detail.get("price")
        if not title:
            raise ItemMoveError("商品缺少标题，无法搬家")
        if not description:
            # 闲鱼部分商品无文字描述，用标题兜底，避免素材库因必填校验失败
            description = title
        if price is None or price <= 0:
            raise ItemMoveError("商品价格无效，无法搬家")

        # 下载图片到本地（失败的图片跳过，不影响整体）
        local_images: list[str] = []
        for url in detail.get("images") or []:
            saved = await download_image_to_local(url)
            if saved:
                local_images.append(saved)
        if not local_images:
            logger.warning(f"搬家商品 {item_id} 没有可用图片（可能全部下载失败）")

        # 直接写素材模型，不依赖 backend-web 的 ProductMaterialService——
        # 那个模块属于 `app` 包，从 websocket/scheduler 进程调用会报
        # `No module named 'app'`（搬家可由飞书指令触发，跑在 websocket 进程）。
        from common.models.product_material import ProductMaterial

        material = ProductMaterial(
            user_id=user_id,
            title=title[:200],
            description=description,
            price=float(price),
            stock=None,
            original_price=None,
            category=detail.get("category_id"),
            images=local_images,
            delivery_method="express",
            postage=float(detail.get("postage") or 0),
            condition="全新",
            remark=f"搬家来源：{source}，商品 {item_id}" + (f"（{source_ref}）" if source_ref else ""),
        )
        self._session.add(material)
        await self._session.commit()
        await self._session.refresh(material)
        return {
            "success": True,
            "message": "已搬家到素材库",
            "material_id": material.id,
            "item_id": item_id,
            "title": title[:80],
            "image_count": len(local_images),
        }

    async def copy_from_snapshot(
        self,
        *,
        user_id: int,
        item_id: str,
        title: str,
        description: str,
        price: Any,
        images: list[str] | None = None,
        category: str | None = None,
        source_ref: str | None = None,
    ) -> dict[str, Any]:
        """按**已有快照**建素材（官方推荐用）。

        与 ``move_one`` 的区别：不请求闲鱼详情接口。
        官方推荐的商品数据由云端保存快照、客户端上报维护，复制时只需下载图片，
        不必再去抓一次详情——那既慢又可能触发风控。

        图片下载失败会被跳过（不影响整体），与搬家行为一致。
        """
        title_text = str(title or "").strip()
        if not title_text:
            raise ItemMoveError("商品缺少标题，无法复制到素材库")

        price_value = parse_price_decimal(price)
        if price_value is None or price_value <= 0:
            raise ItemMoveError("商品价格无效，无法复制到素材库")

        # 描述为空时用标题兜底，避免素材库必填校验失败（与搬家一致）
        description_text = str(description or "").strip() or title_text

        local_images: list[str] = []
        for url in images or []:
            if not isinstance(url, str) or not url.strip():
                continue
            saved = await download_image_to_local(url.strip())
            if saved:
                local_images.append(saved)
        if not local_images:
            logger.warning(f"官方推荐商品 {item_id} 没有可用图片（可能全部下载失败或快照无图）")

        from common.models.product_material import ProductMaterial

        material = ProductMaterial(
            user_id=user_id,
            title=title_text[:200],
            description=description_text,
            price=float(price_value),
            stock=None,
            original_price=None,
            category=str(category) if category else None,
            images=local_images,
            delivery_method="express",
            postage=0,
            condition="全新",
            remark=f"官方推荐来源：商品 {item_id}" + (f"（{source_ref}）" if source_ref else ""),
        )
        self._session.add(material)
        await self._session.commit()
        await self._session.refresh(material)
        return {
            "success": True,
            "message": "已复制到素材库",
            "material_id": material.id,
            "item_id": item_id,
            "title": title_text[:80],
            "image_count": len(local_images),
        }

    async def move_batch(
        self,
        *,
        owner_id: Optional[int],
        user_id: int,
        item_ids: list[str],
        account_id: Optional[str] = None,
        source: str = "monitor",
        source_ref: Optional[str] = None,
    ) -> dict[str, Any]:
        """批量搬家：逐条独立处理，单条失败不影响其他。

        同一账号的详情请求串行（一个账号只有一个浏览器窗口），
        用信号量限制并发避免长时间占用浏览器。
        """
        unique_ids: list[str] = []
        seen: set[str] = set()
        for item_id in item_ids:
            text = str(item_id or "").strip()
            if text and text not in seen:
                seen.add(text)
                unique_ids.append(text)

        if not unique_ids:
            return {"success": False, "message": "没有需要搬家的商品", "succeeded": 0, "failed": 0, "results": []}

        semaphore = asyncio.Semaphore(_BATCH_CONCURRENCY)
        results: list[dict[str, Any]] = []

        async def move_with_limit(target_id: str) -> dict[str, Any]:
            async with semaphore:
                try:
                    return await self.move_one(
                        owner_id=owner_id,
                        user_id=user_id,
                        item_id=target_id,
                        account_id=account_id,
                        source=source,
                        source_ref=source_ref,
                    )
                except ItemMoveError as exc:
                    return {"success": False, "item_id": target_id, "message": str(exc)}
                except Exception as exc:  # noqa: BLE001
                    logger.exception(f"搬家异常 item_id={target_id}")
                    return {"success": False, "item_id": target_id, "message": f"搬家异常：{exc}"}

        results = list(await asyncio.gather(*(move_with_limit(item_id) for item_id in unique_ids)))

        succeeded = sum(1 for row in results if row.get("success"))
        failed = len(results) - succeeded
        return {
            "success": succeeded > 0,
            "message": f"搬家完成：成功 {succeeded} 个，失败 {failed} 个",
            "succeeded": succeeded,
            "failed": failed,
            "results": results,
        }

    async def move_from_url(
        self, *, owner_id: Optional[int], user_id: int, url: str, account_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """从商品链接或商品ID搬家。"""
        item_id = parse_item_id_from_url(url)
        if not item_id:
            raise ItemMoveError("无法从链接中识别商品ID，请检查链接格式")
        return await self.move_one(
            owner_id=owner_id, user_id=user_id, item_id=item_id,
            account_id=account_id, source="link", source_ref=url[:200],
        )
