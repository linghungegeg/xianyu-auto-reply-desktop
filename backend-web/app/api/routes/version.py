"""
版本检测路由

功能：
1. 提供系统当前版本号查询接口
2. 提供"检查更新"接口，向远程更新服务器请求最新版本信息

接口规范：
- 所有接口统一返回 ApiResponse（success/message/data），
  业务错误通过 success=False + message 返回，前端据此弹 toast。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.api import deps
from app.services.system_setting_service import SystemSettingService
from app.services.version_service import check_update, check_update_from_managed_settings, get_current_version
from common.schemas.common import ApiResponse

router = APIRouter(prefix="/version", tags=["版本检测"])


@router.get("/current", response_model=ApiResponse)
async def get_current_version_api() -> ApiResponse:
    """
    获取系统当前版本号

    Returns:
        ApiResponse.data: { version: str }
    """
    version = get_current_version()
    if not version:
        return ApiResponse(success=False, message="无法读取当前版本号")
    return ApiResponse(success=True, data={"version": version})


@router.get("/check", response_model=ApiResponse)
async def check_update_api(
    setting_service: SystemSettingService = Depends(deps.get_system_setting_service),
) -> ApiResponse:
    """
    检查是否有新版本可用

    调用远程 version.json，对比本地版本后返回结果。
    即使无更新也返回 success=True，前端依据 data.has_update 判断是否展示弹窗。

    Returns:
        ApiResponse.data: {
            has_update: bool,
            current_version: str,
            remote_version: str,
            description: str,
            filename: str,
            download_url: str,
        }
    """
    settings = await setting_service.list_settings()
    result = check_update_from_managed_settings(settings)
    if result is None:
        result = await check_update()
    if result.get("error"):
        return ApiResponse(
            success=False,
            message=result["error"],
            data={
                "has_update": False,
                "current_version": result.get("current_version", ""),
                "remote_version": "",
                "description": "",
                "filename": "",
                "download_url": "",
                "force_update": False,
            },
        )

    return ApiResponse(
        success=True,
        data={
            "has_update": bool(result.get("has_update")),
            "current_version": result.get("current_version", ""),
            "remote_version": result.get("remote_version", ""),
            "description": result.get("description", ""),
            "filename": result.get("filename", ""),
            "download_url": result.get("download_url", ""),
            "force_update": bool(result.get("force_update")),
        },
    )


# ==================== 客户端热更 ====================
#
# 与服务端下发的 version.json 中 hotfix 字段配合：
#   检查 → 下载（带进度）→ 校验 → 应用 → 重启服务
# 只覆盖业务代码目录，不含 Python 运行时与 data/ 用户数据。


@router.get("/hotfix/check", response_model=ApiResponse)
async def check_hotfix_api(version: str = "") -> ApiResponse:
    """检查服务器是否提供了可用的热更包（增量更新）。

    与 /check 的区别：/check 判断「有没有新版本」，本接口判断「新版本能不能
    用热更包的方式装」——版本号可能没变（同一版本内再发一个小补丁），
    也可能当前版本不在热更允许的来源版本里（那种情况必须走完整安装包）。

    Args:
        version: 客户端上报的自身版本号。**云端必须靠这个参数**——服务端读不到
            客户端版本，用自己的版本比对 from_versions 永远不匹配。
    """
    from app.services import hotfix_service

    result = await hotfix_service.check_hotfix_availability(client_version=version)
    return ApiResponse(
        success=bool(result.get("available")) or not result.get("error"),
        message=result.get("error", ""),
        data=result,
    )


@router.post("/hotfix/download", response_model=ApiResponse)
async def download_hotfix_api(version: str = "") -> ApiResponse:
    """下载并校验热更包到**本机**（异步进行，用 /hotfix/status 查进度）。

    立即返回，实际下载在后台任务里跑——热更包可能有几十 MB，
    同步等待会让前端请求超时，也无法展示进度条。

    Args:
        version: 客户端上报的自身版本号，用于校验是否在可热更范围内。

    仅本地客户端有意义：下载要落到本机磁盘。云端调用会因没有本地发布目录
    而直接失败，这里显式拒绝以免误用。
    """
    from app.services import hotfix_service
    from app.core.config import get_settings

    if not get_settings().local_client_mode:
        return ApiResponse(success=False, message="请在桌面客户端执行更新")
    from common.utils.background_task import run_coroutine_in_background

    status = hotfix_service.get_hotfix_status()
    if status.get("stage") in ("downloading", "verifying", "applying", "restarting"):
        return ApiResponse(success=False, message="已有更新任务在进行中，请稍候")

    info = await hotfix_service.check_hotfix_availability(client_version=version)
    if not info.get("available"):
        return ApiResponse(success=False, message=info.get("error") or "服务器未提供热更包")

    target_version = info.get("remote_version") or ""
    filename = info.get("filename") or ""
    download_url = info.get("download_url") or ""

    async def _job() -> None:
        await hotfix_service.download_and_stage(target_version, filename, download_url, str(info.get("md5") or ""))

    run_coroutine_in_background(_job())
    return ApiResponse(
        success=True,
        message="已开始下载更新包",
        data={"version": target_version, "size": info.get("size") or 0},
    )


@router.get("/hotfix/status", response_model=ApiResponse)
async def hotfix_status_api() -> ApiResponse:
    """查询热更进度（前端轮询此接口画进度条）。"""
    from app.services import hotfix_service

    return ApiResponse(success=True, data=hotfix_service.get_hotfix_status())


@router.post("/hotfix/apply", response_model=ApiResponse)
async def apply_hotfix_api() -> ApiResponse:
    """应用已下载校验通过的热更包，随后重启相关服务。

    服务重启会中断当前连接，因此先返回响应，重启在后台进行。
    """
    from app.services import hotfix_service
    from app.core.config import get_settings

    if not get_settings().local_client_mode:
        return ApiResponse(success=False, message="请在桌面客户端执行更新")
    from common.utils.background_task import run_coroutine_in_background

    status = hotfix_service.get_hotfix_status()
    if status.get("stage") != "ready":
        return ApiResponse(
            success=False,
            message=f"当前没有待应用的更新包（状态：{status.get('stage')}）",
        )

    stage_dir = str((_hotfix_temp_dir() / f"stage-{status.get('version') or 'unknown'}"))

    async def _job() -> None:
        result = await hotfix_service.apply_staged(stage_dir, str(status.get("version") or ""))
        if result.get("success"):
            await hotfix_service.restart_services_after_hotfix()

    run_coroutine_in_background(_job())
    return ApiResponse(success=True, message="正在应用更新并重启服务")


def _hotfix_temp_dir():
    """热更暂存目录（与 hotfix_service 内保持一致）。"""
    import tempfile
    from pathlib import Path

    return Path(tempfile.gettempdir()) / "xianyu_hotfix"


# ==================== 云端：热更包托管 ====================
#
# 云端（xy.1yxku.com）与本地客户端共用本路由模块，因此这几个端点同时存在于两端。
# 云端版本用它们接收上传的热更包与 version.json，客户端只用到上面的 check/download。
#
# 上传需要管理端令牌：与 official-recommendations 的 /report 一致，
# 避免把「谁能发版」这件事放开成公开接口。


@router.post("/hotfix/publish", response_model=ApiResponse)
async def publish_hotfix_api(
    filename: str = Form(...),
    description: str = Form(""),
    version: str = Form(""),
    from_versions: str = Form(""),
    file: UploadFile = File(...),
    _admin=Depends(deps.get_current_admin_user),
):
    """云端发布一个热更包：保存 zip + 更新 version.json。

    仅管理员可用——发版是敏感操作，不能让任意登录用户推送代码到客户端。

    Args:
        filename:     热更包文件名（如 hotfix-v3.0.1.zip）
        version:      目标版本号（如 3.0.1）；留空则从文件名解析
        description:  更新说明（\\n 分隔）
        from_versions: 允许热更的来源版本，逗号分隔；留空表示任意版本
        file:         热更包 zip 本体
    """
    from app.services import hotfix_service

    if not filename.endswith(".zip"):
        return ApiResponse(success=False, message="热更包必须是 zip 文件")

    raw = await file.read()
    if not raw:
        return ApiResponse(success=False, message="上传内容为空")
    if len(raw) > 512 * 1024 * 1024:
        return ApiResponse(success=False, message="热更包超过 512MB 上限")

    result = await hotfix_service.store_published_package(
        filename=filename,
        payload=raw,
        version=version,
        description=description,
        from_versions=[v.strip() for v in from_versions.split(",") if v.strip()],
    )
    if not result.get("success"):
        return ApiResponse(success=False, message=result.get("error", "发布失败"))
    return ApiResponse(success=True, message="热更包已发布", data=result)


@router.get("/hotfix/manifest", response_model=ApiResponse)
async def hotfix_manifest_api() -> ApiResponse:
    """返回热更清单（客户端 check 用）。

    为什么不让客户端直接读静态 version.json：云端 443 是前端 SPA 兜底，
    任何不存在的静态路径都会返回 200 + index.html，客户端解析 JSON 会失败。
    走接口才能拿到真实数据。
    """
    from app.services import hotfix_service

    manifest = hotfix_service.read_published_manifest()
    if manifest is None:
        return ApiResponse(success=False, message="服务器未提供热更包", data=None)
    return ApiResponse(success=True, data=manifest)


@router.get("/hotfix/list", response_model=ApiResponse)
async def list_hotfix_packages_api(
    _admin=Depends(deps.get_current_admin_user),
) -> ApiResponse:
    """列出云端已发布的热更包（管理端查看用）。"""
    from app.services import hotfix_service

    return ApiResponse(success=True, data={"items": hotfix_service.list_published_packages()})


@router.get("/hotfix/download/{filename}")
async def serve_hotfix_package(filename: str):
    """下发热更包本体（客户端从这里取文件，无需鉴权——包内不含敏感数据）。

    文件名做严格校验，防止路径穿越读到服务器上的任意文件。
    """
    import re

    from fastapi import HTTPException
    from fastapi import status as http_status
    from fastapi.responses import FileResponse

    from app.services import hotfix_service

    if not re.fullmatch(r"hotfix-v[0-9A-Za-z._-]+\.zip", filename):
        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail="文件名不合法")

    resolved = hotfix_service.resolve_published_package(filename)
    if resolved is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="热更包不存在")
    return FileResponse(
        resolved,
        media_type="application/zip",
        filename=filename,
        headers={"Cache-Control": "no-cache"},
    )
