"""
客户端热更服务（服务端下发业务代码增量包）

设计要点
--------
1. **只更业务代码**：common / backend-web / websocket / scheduler / frontend/dist /
   electron / launcher 共 7 个目录，不含 Python 运行时（Lib / DLLs / python.exe）
   与用户数据（data/）。运行时几乎不变，动它风险最大；data/ 覆盖会丢激活码与数据库。
2. **清单校验**：热更包必须自带 manifest.json（文件路径 + MD5），应用前逐个校验，
   防止下载不完整或中途损坏导致「半个新版本」这种最难排查的故障。
3. **备份与回滚**：覆盖前把被替换的文件备份到 data/hotfix_backup/<版本>/，
   任一文件写入失败即整体回滚，保证要么全成、要么保持原样。
4. **应用后重启**：业务代码被 Python 进程加载在内存里，覆盖文件不会自动生效，
   必须重启 backend-web / websocket / scheduler 三个服务（前端是磁盘静态服务，
   刷新即可，不需要重启）。

状态机：idle -> downloading -> verifying -> applying -> restarting -> done / failed
前端轮询 /version/hotfix/status 拿进度。
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import tempfile
import threading
import time
import zipfile
import re
import importlib.util
from pathlib import Path
from typing import Any, Optional

import httpx
from loguru import logger



# 允许被热更覆盖的顶层目录白名单。
# 刻意不含 Lib / DLLs / python*.exe（运行时）与 data（用户数据）。
_HOTFIX_ALLOWED_ROOTS = {
    "common",
    "backend-web",
    "websocket",
    "scheduler",
    "frontend",
    "electron",
    "launcher",
}

# 运行时目录：即便包内出现也必须拒绝，防止打包脚本失误造成不可逆损坏
_HOTFIX_FORBIDDEN_ROOTS = {
    "Lib",
    "DLLs",
    "data",
    "logs",
    "__pycache__",
    "node_modules",
}

# 单文件大小上限（防 zip 炸弹），热更包本身业务代码约 20MB
_MAX_SINGLE_FILE_BYTES = 64 * 1024 * 1024
_MAX_TOTAL_BYTES = 512 * 1024 * 1024

_DEFAULT_UPDATE_URL = "https://xy.1yxku.com"
_USER_AGENT = "XianyuAutoReply-WebUpdater"
_REMOTE_TIMEOUT_SECONDS = 10

# 下载超时按「总时长」给足，热更包 20MB 在慢网下也可能要几分钟
_DOWNLOAD_TIMEOUT_SECONDS = 600

# 需要重启才能生效的服务（前端是磁盘静态服务，不需要重启）
_RESTART_SERVICES = ("backend-web", "websocket", "scheduler")


def _project_root() -> Path:
    """项目根目录：打包后是 exe 所在目录，开发时是仓库根。"""
    from common.utils.service_restart import get_project_root

    return get_project_root()


def _hotfix_state_path() -> Path:
    return _project_root() / "data" / "hotfix_state.json"


def _backup_root() -> Path:
    return _project_root() / "data" / "hotfix_backup"


def _get_update_url() -> str:
    """更新服务器地址：优先 data/update_config.json，否则用默认地址。"""
    try:
        config_path = _project_root() / "data" / "update_config.json"
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            url = str(data.get("update_url", "") or "").strip().rstrip("/")
            if url:
                return url
    except Exception as exc:
        logger.warning(f"读取更新服务器配置失败，使用默认地址: {exc}")
    return _DEFAULT_UPDATE_URL


# ---------------------------------------------------------------------------
# 状态管理（进程内单例 + 落盘，重启后前端仍能拿到最后一次结果）
# ---------------------------------------------------------------------------
#
# 必须用**线程锁**而不是 asyncio.Lock：下载/应用都通过
# `run_coroutine_in_background` 跑在**独立线程 + 独立事件循环**里，
# 模块级 asyncio.Lock 会在多线程并发时抛
# `RuntimeError: Lock object is bound to a different event loop`
# （实测 5 线程并发必现 4 次报错）。

_operation_lock = threading.Lock()
_state_lock = threading.Lock()
_state: dict[str, Any] = {
    "stage": "idle",          # idle / downloading / verifying / applying / restarting / done / failed
    "version": "",            # 目标版本号
    "downloaded": 0,          # 已下载字节
    "total": 0,               # 总字节（未知为 0）
    "percent": 0.0,           # 进度百分比
    "message": "",            # 面向用户的说明
    "error": "",              # 失败原因
    "updated_at": 0.0,
    "restart_pid": 0,
    "restart_deadline": 0.0,
    "restarted": [],          # 已触发重启的服务
}


def _persist_state() -> None:
    _write_json_atomic(_hotfix_state_path(), _state)


def _load_persisted_state() -> None:
    """进程启动时读取上次的热更状态。"""
    try:
        path = _hotfix_state_path()
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return
        for key in _state:
            if key in data:
                _state[key] = data[key]
        # 上次若停在「下载中/应用中」这类中间态，说明进程被中断，标记为失败
        if _state.get("stage") in ("downloading", "verifying", "applying"):
            _state["stage"] = "failed"
            _state["error"] = "上次更新被中断（进程退出），请重新检查更新"
            _persist_state()
    except Exception as exc:
        logger.warning(f"读取热更状态失败: {exc}")




def get_hotfix_status() -> dict[str, Any]:
    """返回当前热更状态快照。

    若状态是 ready 但暂存区已不存在（系统清理临时目录、用户手动删除），
    自动回退为 idle —— 否则客户端每次启动都会弹「待应用更新」，
    点下去又必然失败。
    """
    with _state_lock:
        snapshot = dict(_state)
    if snapshot.get("stage") == "ready" and not _staged_package_exists(snapshot.get("version") or ""):
        logger.warning("热更状态为 ready 但暂存区已不存在，回退为 idle")
        with _state_lock:
            _state.update(stage="idle", percent=0.0, downloaded=0, total=0,
                          message="", error="")
            _state["updated_at"] = time.time()
            _persist_state()
            snapshot = dict(_state)
    return snapshot


def _staged_package_exists(version: str) -> bool:
    """检查该版本的暂存目录是否还在（含 manifest.json）。"""
    try:
        stage_dir = Path(tempfile.gettempdir()) / "xianyu_hotfix" / f"stage-{version or 'unknown'}"
        return (stage_dir / "manifest.json").exists()
    except Exception:
        return False


async def _set_state(**kwargs: Any) -> None:
    """更新状态并落盘。

    保持 async 签名（调用方都在协程里），但内部用线程锁——写状态是纯内存 +
    小文件操作，不需要 await，也不该依赖调用方所在的事件循环。
    """
    with _state_lock:
        _state.update(kwargs)
        _state["updated_at"] = time.time()
        _persist_state()


# ---------------------------------------------------------------------------
# 下载与校验
# ---------------------------------------------------------------------------

def _md5_of_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _validate_manifest(manifest: Any, *, check_runtime: bool = True) -> Optional[str]:
    if not isinstance(manifest, dict) or manifest.get("format") != 2:
        return "更新包格式过旧，请重新生成更新包"
    version = str(manifest.get("version") or "")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        return "更新包版本号不合法"
    if check_runtime and manifest.get("python_magic") != importlib.util.MAGIC_NUMBER.hex():
        return "更新包运行环境不兼容，请使用完整安装包"
    if not manifest.get("source_revision") or not manifest.get("source_hashes"):
        return "更新包缺少构建来源"
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        return "更新包没有文件清单"
    for rel_path, meta in files.items():
        if not isinstance(rel_path, str) or not rel_path:
            return "更新包存在非法文件路径"
        normalized = rel_path.replace("\\", "/")
        parts = normalized.split("/")
        if normalized.startswith("/") or any(part in {"", ".", ".."} or ":" in part for part in parts):
            return f"更新包路径不合法：{rel_path}"
        if parts[0] not in _HOTFIX_ALLOWED_ROOTS or any(part in _HOTFIX_FORBIDDEN_ROOTS for part in parts):
            return f"更新包包含禁止覆盖的目录：{rel_path}"
        if parts[0] == "frontend" and parts[1:2] != ["dist"]:
            return "更新包只允许包含已构建的前端文件"
        if not isinstance(meta, dict) or not re.fullmatch(r"[0-9a-fA-F]{32}", str(meta.get("md5") or "")):
            return f"更新包缺少有效校验值：{rel_path}"
        if not isinstance(meta.get("size"), int) or not 0 <= meta["size"] <= _MAX_SINGLE_FILE_BYTES:
            return f"更新包文件大小不合法：{rel_path}"
    if sum(meta["size"] for meta in files.values()) > _MAX_TOTAL_BYTES:
        return "更新包解压后超过大小上限"
    return None


def _validate_staged(stage_dir: Path, manifest: dict, version: str, *, check_runtime: bool = True) -> Optional[str]:
    error = _validate_manifest(manifest, check_runtime=check_runtime)
    if error:
        return error
    if manifest["version"] != version:
        return "更新包版本与目标版本不一致"
    for relative, meta in manifest["files"].items():
        candidate = (stage_dir / relative).resolve()
        if stage_dir.resolve() not in candidate.parents or not candidate.is_file():
            return f"更新包缺少文件：{relative}"
        if candidate.suffix == ".pyc" and candidate.read_bytes()[:4].hex() != manifest.get("python_magic"):
            return f"更新包字节码版本不一致：{relative}"
        if candidate.stat().st_size != meta["size"] or _md5_of_file(candidate) != meta["md5"].lower():
            return f"更新包文件校验失败：{relative}"
    return None


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def recover_interrupted_apply() -> bool:
    journal_path = _project_root() / "data" / "hotfix_transaction.json"
    if not journal_path.exists():
        return False
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    if journal.get("stage") != "applying":
        return False
    manifest = journal.get("manifest")
    error = _validate_manifest(manifest)
    if error:
        raise RuntimeError(f"无法恢复中断的更新：{error}")
    backup_dir = _backup_root() / manifest["version"]
    for relative in manifest["files"]:
        destination = (_project_root() / relative).resolve()
        if _project_root().resolve() not in destination.parents:
            raise RuntimeError("恢复路径超出客户端目录")
        if relative in journal["existing"]:
            backup = backup_dir / relative
            if not backup.is_file():
                raise RuntimeError(f"更新备份缺失：{relative}")
            temporary = destination.with_suffix(destination.suffix + ".restore_tmp")
            shutil.copy2(backup, temporary)
            os.replace(temporary, destination)
        elif destination.exists():
            destination.unlink()
    journal["stage"] = "rolled_back"
    _write_json_atomic(journal_path, journal)
    return True


_load_persisted_state()


def _extract_safely(zip_path: Path, dest_dir: Path) -> tuple[list[str], Optional[str]]:
    written = []
    try:
        with zipfile.ZipFile(zip_path) as archive:
            entries = [entry for entry in archive.infolist() if not entry.is_dir()]
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)) or "manifest.json" not in names:
                return written, "更新包有重复路径或缺少清单"
            if archive.getinfo("manifest.json").file_size > _MAX_SINGLE_FILE_BYTES:
                return written, "更新清单过大"
            manifest = json.loads(archive.read("manifest.json"))
            error = _validate_manifest(manifest, check_runtime=False)
            if error:
                return written, error
            if set(names) != set(manifest["files"]) | {"manifest.json"}:
                return written, "更新包文件与清单不一致"
            for entry in entries:
                if entry.file_size > _MAX_SINGLE_FILE_BYTES or ((entry.external_attr >> 16) & 0o170000) == 0o120000:
                    return written, "更新包存在过大文件或符号链接"
                if entry.filename != "manifest.json" and entry.file_size != manifest["files"][entry.filename]["size"]:
                    return written, f"更新包文件大小不一致：{entry.filename}"
                target = (dest_dir / entry.filename).resolve()
                if dest_dir.resolve() not in target.parents:
                    return written, "更新包路径超出暂存目录"
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("wb") as destination:
                    shutil.copyfileobj(source, destination)
                written.append(entry.filename)
        return written, None
    except (OSError, ValueError, zipfile.BadZipFile, KeyError) as exc:
        return written, f"更新包无法解压：{exc}"


async def download_and_stage(version: str, filename: str, download_url: str = "", expected_md5: str = "") -> dict[str, Any]:
    if not _operation_lock.acquire(blocking=False):
        return {"success": False, "error": "已有更新任务正在执行"}
    try:
        return await _download_and_stage(version, filename, download_url, expected_md5)
    finally:
        _operation_lock.release()


async def _download_and_stage(
    version: str, filename: str, download_url: str = "", expected_md5: str = "",
) -> dict[str, Any]:
    """下载热更包到临时目录并校验 manifest；返回 {success, error, stage_dir, manifest}。

    只做「下载 + 校验 + 解压到暂存区」，不触碰正式目录——应用是下一步的独立动作，
    这样用户能在确认无误后再重启。

    Args:
        download_url: 完整下载地址。留空时按「更新服务器 + 文件名」拼接。
    """
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or filename != f"hotfix-v{version}.zip":
        return {"success": False, "error": "更新信息版本或文件名不合法"}

    if download_url:
        url = download_url
    else:
        url = f"{_get_update_url()}/{filename}"
    temp_dir = Path(tempfile.gettempdir()) / "xianyu_hotfix"
    temp_dir.mkdir(parents=True, exist_ok=True)
    zip_path = temp_dir / filename
    stage_dir = temp_dir / f"stage-{version or 'unknown'}"

    await _set_state(
        stage="downloading", version=version, downloaded=0, total=0, percent=0.0,
        message="正在下载更新包...", error="", restarted=[],
    )

    try:
        async with httpx.AsyncClient(timeout=_DOWNLOAD_TIMEOUT_SECONDS, follow_redirects=True) as client:
            async with client.stream("GET", url, headers={"User-Agent": _USER_AGENT}) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length") or 0)
                downloaded = 0
                last_report = 0.0
                with open(zip_path, "wb") as fh:
                    async for chunk in response.aiter_bytes(256 * 1024):
                        fh.write(chunk)
                        downloaded += len(chunk)
                        # 每 300ms 更新一次状态，避免高频写盘
                        now = time.time()
                        if now - last_report >= 0.3:
                            last_report = now
                            percent = (downloaded / total * 100) if total else 0.0
                            await _set_state(
                                downloaded=downloaded,
                                total=total,
                                percent=round(percent, 1),
                                message=(
                                    f"正在下载 {downloaded / 1048576:.1f}MB"
                                    + (f" / {total / 1048576:.1f}MB" if total else "")
                                ),
                            )
        await _set_state(
            stage="verifying", percent=100.0,
            downloaded=zip_path.stat().st_size,
            total=zip_path.stat().st_size,
            message="下载完成，正在校验...",
        )
    except httpx.HTTPStatusError as exc:
        err = f"下载失败：服务器返回 {exc.response.status_code}"
        await _set_state(stage="failed", error=err, message=err)
        return {"success": False, "error": err}
    except Exception as exc:
        err = f"下载失败：{exc}"
        await _set_state(stage="failed", error=err, message=err)
        return {"success": False, "error": err}

    if not expected_md5 or await asyncio.to_thread(_md5_of_file, zip_path) != expected_md5.lower():
        error = "更新包整体校验失败，请重新下载"
        await _set_state(stage="failed", error=error, message=error)
        return {"success": False, "error": error}

    # 解压到暂存区
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)
    written, err = await asyncio.to_thread(_extract_safely, zip_path, stage_dir)
    if err:
        await _set_state(stage="failed", error=err, message=err)
        return {"success": False, "error": err}

    manifest_path = stage_dir / "manifest.json"
    if not manifest_path.exists():
        err = "热更包缺少 manifest.json，拒绝应用（无法校验完整性）"
        await _set_state(stage="failed", error=err, message=err)
        return {"success": False, "error": err}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        err = f"manifest.json 解析失败：{exc}"
        await _set_state(stage="failed", error=err, message=err)
        return {"success": False, "error": err}

    err = _validate_manifest(manifest)
    if err:
        await _set_state(stage="failed", error=err, message=err)
        return {"success": False, "error": err}

    error = await asyncio.to_thread(_validate_staged, stage_dir, manifest, version)
    if error:
        await _set_state(stage="failed", error=error, message=error)
        return {"success": False, "error": error}

    # 逐个文件核对 MD5
    files = manifest.get("files") or {}
    checked = 0
    for rel_path, meta in files.items():
        candidate = stage_dir / rel_path.replace("\\", "/")
        if not candidate.exists():
            err = f"热更包缺少文件：{rel_path}"
            await _set_state(stage="failed", error=err, message=err)
            return {"success": False, "error": err}
        actual = await asyncio.to_thread(_md5_of_file, candidate)
        if actual.lower() != str(meta.get("md5", "")).lower():
            err = f"文件校验失败（可能下载不完整）：{rel_path}"
            await _set_state(stage="failed", error=err, message=err)
            return {"success": False, "error": err}
        checked += 1

    logger.info(f"热更包校验通过：v{version}，共 {checked} 个文件")
    await _set_state(
        stage="ready",
        message=f"更新包校验通过（{checked} 个文件），等待应用",
    )
    return {
        "success": True,
        "error": "",
        "stage_dir": str(stage_dir),
        "manifest": manifest,
        "file_count": checked,
    }


# ---------------------------------------------------------------------------
# 应用（备份 -> 覆盖 -> 失败回滚）
# ---------------------------------------------------------------------------

def _apply_files_sync(stage_dir: Path, manifest: dict, version: str) -> dict[str, Any]:
    error = _validate_staged(stage_dir, manifest, version)
    if error:
        return {"success": False, "error": error}
    root = _project_root()
    files = manifest["files"]
    backup_dir = _backup_root() / version
    journal_path = root / "data" / "hotfix_transaction.json"
    try:
        existing = []
        for relative in files:
            destination = (root / relative).resolve()
            if root.resolve() not in destination.parents:
                raise ValueError("更新路径超出客户端目录")
            if destination.exists():
                backup = backup_dir / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destination, backup)
                existing.append(relative)
        journal = {"stage": "applying", "manifest": manifest, "existing": existing}
        _write_json_atomic(journal_path, journal)
        for relative in files:
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_suffix(destination.suffix + ".hotfix_tmp")
            shutil.copy2(stage_dir / relative, temporary)
            os.replace(temporary, destination)
        journal["stage"] = "committed"
        _write_json_atomic(journal_path, journal)
        return {"success": True, "error": "", "applied": len(files), "backup_dir": str(backup_dir)}
    except Exception as exc:
        try:
            recover_interrupted_apply()
        except Exception as rollback_error:
            return {"success": False, "error": f"更新失败且恢复未完成，请保留备份：{rollback_error}"}
        return {"success": False, "error": f"更新失败，已恢复原文件：{exc}"}


async def apply_staged(stage_dir: str, version: str) -> dict[str, Any]:
    if not _operation_lock.acquire(blocking=False):
        return {"success": False, "error": "已有更新任务正在执行"}
    try:
        return await _apply_staged(stage_dir, version)
    finally:
        _operation_lock.release()


async def _apply_staged(stage_dir: str, version: str) -> dict[str, Any]:
    """应用已校验的暂存包。"""
    stage_path = Path(stage_dir)
    manifest_path = stage_path / "manifest.json"
    if not manifest_path.exists():
        # 暂存区被清掉（系统清理临时目录、用户手动删除、上次失败残留）时，
        # 不该把状态钉在 failed 让用户看到「更新失败」——那会误以为包坏了。
        # 退回 idle 并提示重新下载，客户端下一次检查会正常重走流程。
        err = "更新包缓存已失效，请重新下载"
        logger.warning(f"热更暂存目录不存在，重置状态为 idle：{stage_dir}")
        await _set_state(stage="idle", error="", message=err, percent=0.0, downloaded=0, total=0)
        return {"success": False, "error": err, "stale": True}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        err = f"manifest 解析失败：{exc}"
        await _set_state(stage="idle", error="", message="更新包缓存异常，请重新下载")
        return {"success": False, "error": err, "stale": True}

    error = await asyncio.to_thread(_validate_staged, stage_path, manifest, version)
    if error:
        await _set_state(stage="failed", error=error, message=error)
        return {"success": False, "error": error}
    await _set_state(stage="applying", message="正在应用更新...", error="")
    result = await asyncio.to_thread(_apply_files_sync, stage_path, manifest, version)
    if not result.get("success"):
        await _set_state(stage="failed", error=result.get("error", ""), message=result.get("error", ""))
        return result
    await _set_state(
        stage="restarting",
        message="更新已应用，正在重启服务...",
    )
    return result


async def restart_services_after_hotfix() -> dict[str, Any]:
    from common.services.electron_account_context import get_electron_account_context
    from common.utils.service_restart import restart_service

    await _set_state(stage="restarting", restart_pid=os.getpid(), restart_deadline=time.time() + 120,
                     message="更新已安装，正在重启客户端并验证...", restarted=[])
    context = get_electron_account_context()
    try:
        if context.available:
            await context._request("restart", {})
            return {"success": True, "restarting": True}
        for service_key in ("websocket", "scheduler", "backend-web"):
            outcome = await asyncio.to_thread(restart_service, service_key)
            if not outcome.get("success"):
                raise RuntimeError(outcome.get("message") or f"{service_key}重启失败")
        return {"success": True, "restarting": True}
    except Exception as exc:
        await _set_state(stage="failed", error=str(exc), message="重启失败，请重新启动客户端")
        return {"success": False, "error": str(exc)}


async def finish_pending_restart() -> bool:
    if _state.get("stage") != "restarting" or _state.get("restart_pid") == os.getpid():
        return False
    version = _state.get("version") or ""
    deadline = min(float(_state.get("restart_deadline") or 0), time.time() + 120)
    async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
        while time.time() < deadline:
            healthy = []
            for service_key, port in (("backend-web", int(os.getenv("BACKEND_WEB_PORT", "8089"))),
                                      ("websocket", int(os.getenv("WEBSOCKET_PORT", "8090"))),
                                      ("scheduler", int(os.getenv("SCHEDULER_PORT", "8091")))):
                try:
                    response = await client.get(f"http://127.0.0.1:{port}/health")
                    data = response.json().get("data") or {}
                    if response.status_code == 200 and data.get("database") == "connected" and data.get("version") == version:
                        healthy.append(service_key)
                except (httpx.HTTPError, ValueError):
                    continue
            if len(healthy) == 3 and _current_version() == version:
                journal_path = _project_root() / "data" / "hotfix_transaction.json"
                journal = json.loads(journal_path.read_text(encoding="utf-8"))
                error = await asyncio.to_thread(_validate_staged, _project_root(), journal["manifest"], version)
                if error:
                    await _set_state(stage="failed", error=error, message=error)
                    return False
                _record_applied_version(version)
                await _set_state(stage="done", message="更新完成，客户端已重新启动", restarted=healthy)
                return True
            await asyncio.sleep(1)
    await _set_state(stage="failed", error="重启后验证未通过，请重新启动客户端", message="更新未完成验证")
    return False


def _applied_versions_path() -> Path:
    return _project_root() / "data" / "hotfix_applied.json"


def _record_applied_version(version: str) -> None:
    """把已应用的版本记入 data/hotfix_applied.json。"""
    version = (version or "").strip()
    if not version:
        return
    try:
        path = _applied_versions_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data: list[str] = []
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    data = [str(v) for v in loaded]
            except Exception:
                data = []
        if version not in data:
            data.append(version)
        # 只保留最近 20 个，避免文件无限增长
        path.write_text(
            json.dumps(data[-20:], ensure_ascii=False, indent=2), encoding="utf-8"
        )
        logger.info(f"已记录应用过的热更版本：{version}")
    except Exception as exc:
        logger.warning(f"记录已应用版本失败：{exc}")


def get_applied_versions() -> list[str]:
    """读取已应用过的热更版本列表。"""
    try:
        path = _applied_versions_path()
        if not path.exists():
            return []
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return [str(v) for v in loaded] if isinstance(loaded, list) else []
    except Exception:
        return []


async def check_hotfix_availability(client_version: str = "") -> dict[str, Any]:
    """检查服务器是否提供了针对指定版本的热更包。

    Args:
        client_version: **调用方**的客户端版本号。桌面客户端传自己的
            `launcher.version`；云端场景下服务端读不到客户端的版本，
            必须由客户端上报，否则会用服务端自己的版本去比对 from_versions，
            结果永远不匹配。

    Returns:
        available / current_version / remote_version / download_url / size / md5 等。

    数据来源按优先级：
    1. **本机已发布的包**（云端自己发布过，直接读本地 —— 不走网络，也不受
       前端 SPA 路由兜底影响）
    2. 远端 ``{update_url}/api/v1/version/hotfix/manifest`` 接口
    3. 远端 ``{update_url}/version.json`` 的 hotfix 字段（兼容静态托管方式）

    为什么优先走接口而不是静态 version.json：云端（xy.1yxku.com）是前端 SPA
    在 443 上兜底，任何不存在的静态路径都会返回 200 + index.html，
    `response.json()` 因此解析 HTML 失败。走接口才能拿到真实 JSON。
    """
    current = (client_version or "").strip() or _current_version()
    result: dict[str, Any] = {
        "available": False,
        "current_version": current,
        "remote_version": "",
        "filename": "",
        "download_url": "",
        "size": 0,
        "md5": "",
        "description": "",
        "error": "",
    }

    data = _read_local_published_version_json()
    if data is None:
        update_url = _get_update_url()
        data = await _fetch_remote_version_json(update_url)
        if data is None:
            result["error"] = "服务器未提供热更包（无法获取热更信息）"
            return result
        # 远端拿到的清单，下载地址要指向远端
        result["_base_url"] = update_url

    if data.get("error"):
        result["remote_version"] = str(data.get("version") or "")
        result["error"] = str(data["error"])
        return result

    hotfix = data.get("hotfix")
    if not isinstance(hotfix, dict):
        result["error"] = "服务器未提供热更包"
        return result

    filename = str(hotfix.get("filename") or "").strip()
    if not filename:
        result["error"] = "热更信息缺少文件名"
        return result

    remote_version = str(data.get("version") or "").strip()

    from app.services.version_service import _compare_versions

    if not current or not _compare_versions(current, remote_version):
        result["remote_version"] = remote_version
        return result

    # 已应用过的版本不再提示：防止「包内版本号与清单不一致」时
    # 每次启动都弹更新窗（无限循环）。
    if remote_version and remote_version in get_applied_versions():
        result["error"] = ""
        result["remote_version"] = remote_version
        result["message"] = f"v{remote_version} 已应用"
        return result

    from_versions = hotfix.get("from_versions")
    if isinstance(from_versions, list) and from_versions:
        allowed = {str(v).strip() for v in from_versions}
        if current not in allowed:
            result["error"] = f"当前版本 {current} 不在可热更范围内，请下载完整安装包"
            return result

    base = result.pop("_base_url", "") or _get_update_url()
    explicit = str(hotfix.get("download_url") or "").strip()
    result.update({
        "available": True,
        "remote_version": remote_version,
        "description": str(data.get("description") or "").strip(),
        "filename": filename,
        "download_url": explicit or f"{base}/api/v1/version/hotfix/download/{filename}",
        "size": int(hotfix.get("size") or 0),
        "md5": str(hotfix.get("md5") or "").strip(),
    })
    return result


def _read_local_published_version_json() -> Optional[dict[str, Any]]:
    """读本机已发布的 version.json；没有则返回 None。"""
    try:
        path = _release_dir() / "version.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        hotfix = data.get("hotfix")
        if isinstance(hotfix, dict):
            filename = str(hotfix.get("filename") or "")
            package = resolve_published_package(filename)
            if package is None:
                return {**data, "hotfix": None, "error": "更新包不可用，请使用完整安装包"}
            with zipfile.ZipFile(package) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            if _validate_manifest(manifest, check_runtime=False):
                return {**data, "hotfix": None, "error": "旧版更新包已暂停，请使用完整安装包"}
        return data
    except Exception as exc:
        logger.warning(f"读取本机热更清单失败: {exc}")
        return None


async def _fetch_remote_version_json(update_url: str) -> Optional[dict[str, Any]]:
    """从远端取热更清单：先试接口，再退回静态 version.json。"""
    urls = [
        f"{update_url}/api/v1/version/hotfix/manifest",
        f"{update_url}/version.json",
    ]
    async with httpx.AsyncClient(timeout=_REMOTE_TIMEOUT_SECONDS, follow_redirects=True) as client:
        for url in urls:
            try:
                response = await client.get(url, headers={"User-Agent": _USER_AGENT})
                if response.status_code != 200:
                    continue
                # SPA 兜底会返回 HTML，必须确认拿到的是 JSON
                content_type = response.headers.get("content-type", "")
                if "json" not in content_type.lower() and not response.text.lstrip().startswith("{"):
                    continue
                data = response.json()
                if not isinstance(data, dict):
                    continue
                # `/hotfix/manifest` 走 ApiResponse 包装（{success, message, data}），
                # 而静态 version.json 是裸清单。两种都要能识别——否则客户端从云端
                # 检查更新会拿到外层包装，data.get("hotfix") 恒为 None，
                # 表现为「服务器未提供热更包」。
                if "hotfix" not in data and isinstance(data.get("data"), dict):
                    inner = data["data"]
                    if isinstance(inner.get("hotfix"), dict):
                        return inner
                return data
            except Exception:
                continue
    return None


def _current_version() -> str:
    """当前客户端版本号（与 launcher.version 保持一致）。"""
    try:
        from launcher.version import CURRENT_VERSION

        return str(CURRENT_VERSION or "").strip()
    except Exception:
        pass
    try:
        version_file = _project_root() / "data" / "version.txt"
        if version_file.exists():
            return version_file.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------------------
# 云端：热更包托管（发布 / 列表 / 取件）
# ---------------------------------------------------------------------------
#
# 目录结构（默认 <项目根>/data/hotfix_releases/）：
#   hotfix-v3.0.1.zip        热更包本体
#   hotfix-v3.0.1.json       该包的元信息（md5/size/description/from_versions）
#   version.json             客户端读取的版本信息（含 hotfix 字段）
#
# 容器部署注意：容器内 /app/data 不在任何卷里，容器重建即丢失。因此支持用
# 环境变量 HOTFIX_RELEASE_DIR 指向一个已挂载的卷（如 /app/static/hotfix），
# 让已发布的热更包在容器重建后仍然可用。

_RELEASE_DIR_NAME = "hotfix_releases"
_RELEASE_DIR_ENV = "HOTFIX_RELEASE_DIR"


def _release_dir() -> Path:
    """热更包存放目录。

    优先环境变量 HOTFIX_RELEASE_DIR（容器里指向挂载卷）；
    否则用 <项目根>/data/hotfix_releases。
    """
    override = (os.environ.get(_RELEASE_DIR_ENV) or "").strip()
    if override:
        path = Path(override)
    else:
        path = _project_root() / "data" / _RELEASE_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_published_manifest() -> Optional[dict[str, Any]]:
    """返回可供客户端消费的热更清单（发布接口写入的那份 version.json）。

    没发布过任何包时返回 None，由路由层转成「服务器未提供热更包」。
    """
    return _read_local_published_version_json()


def list_published_packages() -> list[dict[str, Any]]:
    """列出已发布的热更包（读 .json 元信息）。"""
    items: list[dict[str, Any]] = []
    try:
        for meta_path in sorted(_release_dir().glob("hotfix-v*.json")):
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    items.append(data)
            except Exception:
                continue
    except Exception as exc:
        logger.warning(f"读取热更包列表失败: {exc}")
    return items


def resolve_published_package(filename: str) -> Optional[Path]:
    """把文件名解析成真实路径；不在发布目录内则返回 None（防路径穿越）。"""
    try:
        base = _release_dir().resolve()
        candidate = (base / filename).resolve()
        # 必须仍位于发布目录内，且确实是个文件
        if base not in candidate.parents:
            return None
        if not candidate.is_file():
            return None
        return candidate
    except Exception:
        return None


async def store_published_package(
    *,
    filename: str,
    payload: bytes,
    version: str = "",
    description: str = "",
    from_versions: Optional[list[str]] = None,
) -> dict[str, Any]:
    """保存热更包并重写 version.json（发布动作）。"""
    import re

    if not re.fullmatch(r"hotfix-v[0-9A-Za-z._-]+\.zip", filename):
        return {"success": False, "error": "文件名不合法，应形如 hotfix-v3.0.1.zip"}

    if version and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        return {"success": False, "error": "版本号不合法"}
    if not version:
        # 从文件名解析：hotfix-v3.0.1.zip -> 3.0.1
        match = re.search(r"hotfix-v([0-9A-Za-z._-]+)\.zip", filename)
        version = match.group(1) if match else ""

    release_dir = _release_dir()
    zip_path = release_dir / filename

    # 校验 zip 与 manifest 是否自洽——发布前挡住坏包，比发出去再回滚便宜得多
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            names = zf.namelist()
            if "manifest.json" not in names:
                return {"success": False, "error": "热更包缺少 manifest.json"}
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    except zipfile.BadZipFile:
        return {"success": False, "error": "上传的不是有效的 zip 文件"}
    except Exception as exc:
        return {"success": False, "error": f"热更包解析失败：{exc}"}

    err = _validate_manifest(manifest, check_runtime=False)
    if err:
        return {"success": False, "error": err}
    if manifest["version"] != version:
        return {"success": False, "error": "发布版本与包内版本不一致"}
    with tempfile.TemporaryDirectory(prefix="hotfix_publish_") as temporary:
        temp_root = Path(temporary)
        temporary_zip = temp_root / "package.zip"
        temporary_zip.write_bytes(payload)
        stage = temp_root / "stage"
        _, error = _extract_safely(temporary_zip, stage)
        if not error:
            error = _validate_staged(stage, manifest, version, check_runtime=False)
        if error:
            return {"success": False, "error": error}

    try:
        temporary_zip = zip_path.with_suffix(".zip.tmp")
        temporary_zip.write_bytes(payload)
        os.replace(temporary_zip, zip_path)
    except Exception as exc:
        return {"success": False, "error": f"保存热更包失败：{exc}"}

    digest = hashlib.md5(payload).hexdigest()
    size = len(payload)
    file_count = len(manifest.get("files") or {})

    meta = {
        "filename": filename,
        "version": version,
        "md5": digest,
        "size": size,
        "file_count": file_count,
        "description": description,
        "from_versions": from_versions or [],
        "published_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        _write_json_atomic(release_dir / f"hotfix-v{version}.json", meta)
    except Exception as exc:
        return {"success": False, "error": f"写入元信息失败：{exc}"}

    # 重写 version.json：客户端据此判断有没有热更
    version_payload = {
        "version": version,
        "description": description or "无更新说明",
        "filename": filename,
        "hotfix": {
            "filename": filename,
            "md5": digest,
            "size": size,
            "from_versions": from_versions or [],
        },
    }
    try:
        _write_json_atomic(release_dir / "version.json", version_payload)
    except Exception as exc:
        return {"success": False, "error": f"写入 version.json 失败：{exc}"}

    logger.info(f"热更包已发布：v{version} {filename}（{size / 1048576:.1f}MB, {file_count} 个文件）")
    return {
        "success": True,
        "version": version,
        "filename": filename,
        "md5": digest,
        "size": size,
        "file_count": file_count,
    }
