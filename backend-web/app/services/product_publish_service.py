"""
商品发布业务逻辑服务

功能：
1. 素材库 CRUD（创建/查询/更新/删除商品模板）
2. 提供素材字典转换工具，供发布执行链路复用
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from uuid import uuid4

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from common.models.product_material import ProductMaterial


# ==================== 素材库服务 ====================

from common.utils.time_utils import safe_isoformat

def _strip_markdown_json(raw: str) -> str:
    text = str(raw or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    if text.startswith("{") and text.endswith("}"):
        return text
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start:end + 1]
    return text


def parse_material_ai_content(raw: str) -> dict[str, str]:
    """解析 AI 生成的素材标题和文案，优先使用 JSON，兼容文本结果。"""
    text = _strip_markdown_json(raw)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        title = str(payload.get("title") or "").strip()
        description = str(payload.get("description") or "").strip()
    else:
        title_match = re.search(r"(?:^|\n)\s*(?:商品)?标题\s*[:：]\s*(.+)", text, re.I)
        description_match = re.search(r"(?:^|\n)\s*(?:商品)?(?:描述|文案)\s*[:：]\s*([\s\S]+)", text, re.I)
        if title_match and description_match:
            title = title_match.group(1).strip()
            description = description_match.group(1).strip()
        else:
            lines = [line.strip(" #-*\t") for line in text.splitlines() if line.strip()]
            title = lines[0] if lines else ""
            description = "\n".join(lines[1:]).strip()
    if not title or not description:
        raise ValueError("AI内容生成结果缺少标题或文案")
    return {"title": title[:200], "description": description}


def build_material_content_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """构造商品标题/文案生成消息，输出结果回填 xy_product_materials。"""
    product_type = str(payload.get("product_type") or payload.get("category") or "商品").strip()
    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    condition = str(payload.get("condition") or "").strip()
    brand = str(payload.get("brand") or "").strip()
    prompt = str(payload.get("prompt") or "").strip()
    return [
        {
            "role": "system",
            "content": (
                "你负责为闲鱼商品素材库生成商品标题和商品文案。"
                "直接输出纯文本：第一行是标题，空一行后输出商品描述。"
                "标题不超过200个字符，描述适合二手/闲置商品发布，不要输出解释、标签或JSON。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"商品类型：{product_type}\n"
                f"当前标题：{title}\n"
                f"当前描述：{description}\n"
                f"品牌：{brand}\n"
                f"成色：{condition}\n"
                f"补充要求：{prompt}"
            ),
        },
    ]


def build_material_image_prompt(payload: dict[str, Any], optimized_prompt: str = "") -> str:
    """构造文生图提示词；图生图等模式先由多模态文本能力产出 optimized_prompt。"""
    mode = str(payload.get("mode") or "text_to_image")
    product_type = str(payload.get("product_type") or payload.get("category") or "商品").strip()
    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    prompt = str(payload.get("prompt") or "").strip()
    mode_text = {
        "text_to_image": "生成一张适合闲鱼商品发布的商品主图。",
        "image_to_image": "参考输入图片，重新生成更清晰、更适合商品发布的图片。",
        "white_bg": "参考输入图片，生成白底商品图，主体完整、边缘干净。",
        "scrape_optimize": "参考扒取图片，二次优化成更适合商品发布的图片，避免杂乱背景。",
    }.get(mode, "生成一张适合闲鱼商品发布的商品图片。")
    parts = [
        mode_text,
        f"商品类型：{product_type}",
        f"商品标题：{title}" if title else "",
        f"商品描述：{description}" if description else "",
        f"补充要求：{prompt}" if prompt else "",
        f"图片理解结果：{optimized_prompt}" if optimized_prompt else "",
        "画面真实自然，突出商品主体，不要添加文字水印、价格标签或平台标识。",
    ]
    return "\n".join(part for part in parts if part).strip()


def build_material_image_prompt_messages(payload: dict[str, Any], image_refs: list[str]) -> list[dict[str, Any]]:
    """构造带图片输入的多模态提示词优化消息。"""
    text = build_material_image_prompt(payload)
    content: list[dict[str, Any]] = [{"type": "text", "text": f"{text}\n请输出一段可直接用于生图模型的中文提示词。"}]
    content.extend({"type": "image_url", "image_url": {"url": ref}} for ref in image_refs)
    return [{"role": "user", "content": content}]


def validate_ai_image_ref(ref: str) -> str:
    """AI 图片输入/输出只允许 HTTPS、data URL 或本机静态上传路径。"""
    value = str(ref or "").strip()
    if not value:
        raise ValueError("图片地址不能为空")
    if value.startswith("data:image/") and ";base64," in value:
        header, data = value.split(";base64,", 1)
        if not header.removeprefix("data:image/"):
            raise ValueError("图片data URL格式无效")
        base64.b64decode(data, validate=True)
        return value
    if value.startswith("/static/uploads/products/"):
        return value
    parsed = urlparse(value)
    if parsed.scheme == "https" and parsed.netloc:
        return value
    raise ValueError("AI图片地址必须使用HTTPS或本机商品上传图片")


def local_product_image_to_data_url(ref: str, uploads_dir: Path) -> str:
    """将本机商品上传图片转成 data URL，供多模态请求体传输。"""
    value = validate_ai_image_ref(ref)
    if not value.startswith("/static/uploads/products/"):
        return value
    filename = value.rsplit("/", 1)[-1]
    path = (uploads_dir / filename).resolve()
    root = uploads_dir.resolve()
    if root not in path.parents and path != root:
        raise ValueError("图片路径无效")
    if not path.exists() or not path.is_file():
        raise ValueError("本机商品图片不存在")
    suffix = path.suffix.lower() or ".jpg"
    mime_type = mimetypes.types_map.get(suffix, "image/jpeg")
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{data}"


def persist_ai_generated_image_ref(ref: str, uploads_dir: Path) -> str:
    """把 AI 返回的图片引用规范化为素材库可保存的 HTTPS URL 或本机静态 URL。"""
    value = validate_ai_image_ref(ref)
    if not value.startswith("data:image/"):
        return value
    header, data = value.split(";base64,", 1)
    mime_type = header.removeprefix("data:") or "image/png"
    ext = mimetypes.guess_extension(mime_type) or ".png"
    if ext == ".jpe":
        ext = ".jpg"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    filename = f"ai_material_{uuid4().hex}{ext}"
    path = uploads_dir / filename
    path.write_bytes(base64.b64decode(data, validate=True))
    return f"/static/uploads/products/{filename}"


class ProductMaterialService:
    """商品素材库 CRUD 服务"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, user_id: int, data: dict) -> ProductMaterial:
        """创建素材"""
        material = ProductMaterial(
            user_id=user_id,
            title=data["title"],
            description=data["description"],
            price=float(data["price"]),
            stock=int(data["stock"]) if data.get("stock") else None,
            original_price=float(data["original_price"]) if data.get("original_price") else None,
            category=data.get("category"),
            images=data.get("images", []),
            delivery_method=data.get("delivery_method", "express"),
            postage=float(data.get("postage", 0)),
            address=data.get("address"),
            brand=data.get("brand"),
            condition=data.get("condition", "全新"),
            remark=data.get("remark"),
            sku_config=data.get("sku_config") or None,
        )
        self.session.add(material)
        await self.session.commit()
        await self.session.refresh(material)
        return material

    async def list_materials(
        self, user_id: int = None, page: int = 1, page_size: int = 20,
        title: str = None, category: str = None, condition: str = None,
    ) -> Dict[str, Any]:
        """分页查询素材列表
        
        Args:
            user_id: 用户ID，为None时查询全部（管理员场景）
            title: 标题模糊搜索
            category: 分类筛选
            condition: 成色筛选
        """
        page = max(page, 1)
        page_size = page_size if page_size in (10, 20, 50, 100, 500, 1000) else 20

        base_cond = []
        if user_id is not None:
            base_cond.append(ProductMaterial.user_id == user_id)
        if title:
            base_cond.append(ProductMaterial.title.ilike(f"%{title}%"))
        if category:
            base_cond.append(ProductMaterial.category == category)
        if condition:
            base_cond.append(ProductMaterial.condition == condition)

        count_stmt = (
            select(func.count())
            .select_from(ProductMaterial)
            .where(*base_cond)
        )
        total = (await self.session.execute(count_stmt)).scalar() or 0

        stmt = (
            select(ProductMaterial)
            .where(*base_cond)
            .order_by(desc(ProductMaterial.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).scalars().all()

        return {
            "list": [_material_to_dict(r) for r in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size if total else 0,
        }

    async def get(self, material_id: int, user_id: int = None) -> Optional[ProductMaterial]:
        """查询单条素材
        
        Args:
            material_id: 素材ID
            user_id: 用户ID，为None时不限用户（管理员场景）
        """
        conds = [ProductMaterial.id == material_id]
        if user_id is not None:
            conds.append(ProductMaterial.user_id == user_id)
        stmt = select(ProductMaterial).where(*conds)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_by_ids(self, material_ids: List[int], user_id: int) -> List[ProductMaterial]:
        if not material_ids:
            return []
        unique_ids = list(dict.fromkeys(material_ids))
        stmt = select(ProductMaterial).where(
            ProductMaterial.user_id == user_id,
            ProductMaterial.id.in_(unique_ids),
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        material_map = {row.id: row for row in rows}
        return [material_map[mid] for mid in material_ids if mid in material_map]

    async def update(self, material_id: int, user_id: int = None, data: dict = None) -> Optional[ProductMaterial]:
        """更新素材（user_id=None时管理员可操作任意素材）"""
        data = data or {}
        material = await self.get(material_id, user_id)
        if not material:
            return None

        updatable = [
            "title", "description", "price", "original_price", "category",
            "images", "delivery_method", "postage", "address", "brand",
            "condition", "remark",
        ]
        for field in updatable:
            if field in data and data[field] is not None:
                value = data[field]
                if field in ("price", "original_price", "postage"):
                    value = float(value) if value else (None if field == "original_price" else 0)
                setattr(material, field, value)

        # stock 允许显式清空（空值表示回到默认 999）
        if "stock" in data:
            material.stock = int(data["stock"]) if data["stock"] else None

        # sku_config 允许显式置空（None/{} 都表示清除 SKU 配置）
        if "sku_config" in data:
            material.sku_config = data["sku_config"] or None

        await self.session.commit()
        await self.session.refresh(material)
        return material

    async def delete(self, material_id: int, user_id: int = None) -> bool:
        """删除素材（user_id=None时管理员可操作任意素材）"""
        material = await self.get(material_id, user_id)
        if not material:
            return False
        await self.session.delete(material)
        await self.session.commit()
        return True

    async def batch_delete(self, material_ids: List[int], user_id: int = None) -> int:
        """批量删除素材，返回实际删除数量
        
        Args:
            material_ids: 素材ID列表
            user_id: 用户ID，为None时管理员可操作任意素材
        """
        if not material_ids:
            return 0
        from sqlalchemy import delete as sa_delete
        conds = [ProductMaterial.id.in_(material_ids)]
        if user_id is not None:
            conds.append(ProductMaterial.user_id == user_id)
        stmt = sa_delete(ProductMaterial).where(*conds)
        result = await self.session.execute(stmt)
        await self.session.commit()
        return result.rowcount


# ==================== 工具函数 ====================

def _material_to_dict(m: ProductMaterial) -> dict:
    """将素材模型转为字典"""
    return {
        "id": m.id,
        "user_id": m.user_id,
        "title": m.title,
        "description": m.description,
        "price": float(m.price) if m.price is not None else 0,
        "stock": m.stock,
        "original_price": float(m.original_price) if m.original_price is not None else None,
        "category": m.category,
        "images": m.images or [],
        "delivery_method": m.delivery_method,
        "postage": float(m.postage) if m.postage is not None else 0,
        "address": m.address,
        "brand": m.brand,
        "condition": m.condition,
        "remark": m.remark,
        "sku_config": m.sku_config,
        "created_at": safe_isoformat(m.created_at),
        "updated_at": safe_isoformat(m.updated_at),
    }
