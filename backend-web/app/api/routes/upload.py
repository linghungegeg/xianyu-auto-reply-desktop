"""图片上传路由"""
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, Form, UploadFile, Depends
from loguru import logger

from app.api import deps
from app.api.deps import get_current_user
from app.services.account_service import AccountService
from common.models.user import User
from common.schemas.common import ApiResponse
from common.utils.auth_scope import resolve_owner_scope
from common.utils.image_utils import image_manager

router = APIRouter(tags=["upload"])


@router.post("/upload-image", response_model=ApiResponse)
async def upload_image(
    image: UploadFile = File(...),
    current_user: User = Depends(get_current_user)
):
    """上传图片（用于卡券等功能）"""
    try:
        logger.info(f"接收到图片上传请求: filename={image.filename}, user_id={current_user.id}")

        # 验证图片文件
        if not image.content_type or not image.content_type.startswith('image/'):
            logger.warning(f"无效的图片文件类型: {image.content_type}")
            return ApiResponse(
                success=False,
                message="请上传图片文件"
            )

        # 读取图片数据
        image_data = await image.read()
        logger.info(f"读取图片数据成功，大小: {len(image_data)} bytes")

        # 保存图片
        image_url = image_manager.save_image(image_data, image.filename)
        if not image_url:
            logger.error("图片保存失败")
            return ApiResponse(
                success=False,
                message="图片保存失败"
            )

        logger.info(f"图片上传成功: {image_url}")

        return ApiResponse(
            success=True,
            message="图片上传成功",
            data={"image_url": image_url}
        )

    except Exception as e:
        logger.error(f"图片上传失败: {e}")
        return ApiResponse(
            success=False,
            message=f"图片上传失败: {str(e)}"
        )


@router.post("/upload-xianyu-image", response_model=ApiResponse)
async def upload_xianyu_image(
    cookie_id: str = Form(..., description="用于上传的闲鱼账号ID"),
    image: UploadFile = File(...),
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """把图片上传到闲鱼 CDN，返回闲鱼可访问的 URL。

    售后举证类操作（投诉举证、赔付拒绝、小法庭、退运费拒绝）都要求凭证图片是
    **闲鱼能读到的 URL**——本地 `/static/...` 地址闲鱼读不到，必须走这一步换成
    `img.alicdn.com` 的公开地址。

    复用发布链路的 `ImageUploader`（同一个闲鱼上传接口），实测返回的 URL 可公开
    访问（HTTP 200）。
    """
    from common.utils.image_uploader import ImageUploader

    owner_id, _ = resolve_owner_scope(current_user)
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        return ApiResponse(success=False, message="账号不存在或无权操作")
    if not account.cookie:
        return ApiResponse(success=False, message="该账号未登录（Cookie为空），无法上传图片")

    if not image.content_type or not image.content_type.startswith("image/"):
        return ApiResponse(success=False, message="请上传图片文件")

    temp_path = None
    uploader = None
    try:
        image_data = await image.read()
        if not image_data:
            return ApiResponse(success=False, message="图片内容为空")

        # ImageUploader 按路径读取，先落到临时文件
        suffix = Path(image.filename or "image.jpg").suffix or ".jpg"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(image_data)
            temp_path = handle.name

        uploader = ImageUploader(account.cookie)
        url = await uploader.upload_image(temp_path)
        if not url:
            return ApiResponse(
                success=False,
                message="上传到闲鱼失败，请确认账号登录状态后重试",
            )

        logger.info(f"图片已上传到闲鱼 CDN: {url}")
        return ApiResponse(
            success=True,
            message="图片已上传，可用于举证",
            data={"image_url": url},
        )
    except Exception as exc:
        logger.error(f"上传图片到闲鱼失败: {type(exc).__name__}: {exc}")
        return ApiResponse(success=False, message=f"上传图片到闲鱼失败：{exc}")
    finally:
        if uploader is not None:
            try:
                await uploader.close_session()
            except Exception:
                pass
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
