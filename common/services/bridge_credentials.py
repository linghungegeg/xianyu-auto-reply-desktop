"""
Electron 桥接凭证发现

背景：
- 采集必须走内置浏览器（Electron 账号分区），凭证由 Electron 启动时随机生成，
  并通过环境变量注入 **backend-web** 进程。
- scheduler 是独立进程，默认拿不到这些变量，导致调度器里无法调用内置浏览器。

方案（按优先级）：
1. 环境变量已存在（backend-web 自身、或调度器被 backend-web 派生时）——直接用。
2. 从本机 backend-web 进程的环境变量里读取（同机同用户，进程环境可读）——兜底。
   凭证本身不变，只是补上调度器缺失的那份。

不落盘：凭证只在本进程内存里缓存，避免把 token 写进磁盘。
"""
from __future__ import annotations

import os
from typing import Optional

from loguru import logger

_CACHE: dict[str, Optional[str]] = {}
_ENV_URL = "ELECTRON_ACCOUNT_BRIDGE_URL"
_ENV_TOKEN = "ELECTRON_ACCOUNT_BRIDGE_TOKEN"


def _from_own_env() -> Optional[tuple[str, str]]:
    url = (os.environ.get(_ENV_URL) or "").strip()
    token = (os.environ.get(_ENV_TOKEN) or "").strip()
    if url and token:
        return url, token
    return None


def _from_backend_process() -> Optional[tuple[str, str]]:
    """从本机 backend-web 进程环境里取桥接凭证。"""
    try:
        import psutil
    except ImportError:
        logger.warning("psutil 不可用，无法从 backend-web 进程发现桥接凭证")
        return None

    try:
        for process in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                cmdline = " ".join(process.info.get("cmdline") or [])
                if not cmdline:
                    continue
                # 只认 backend-web 主进程，避免误取其它进程
                if "backend-web" not in cmdline and "app.main" not in cmdline:
                    continue
                env = process.environ()
                url = (env.get(_ENV_URL) or "").strip()
                token = (env.get(_ENV_TOKEN) or "").strip()
                if url and token:
                    logger.info(f"已从 backend-web 进程（PID {process.info.get('pid')}）发现桥接凭证")
                    return url, token
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"发现桥接凭证失败：{exc}")
    return None


def ensure_bridge_credentials() -> bool:
    """确保桥接凭证已就位（写入本进程环境变量），返回是否可用。

    幂等：已就位时直接返回 True，不重复探测。
    """
    if _CACHE.get("resolved") == "ok":
        return True

    own = _from_own_env()
    if own:
        _CACHE["resolved"] = "ok"
        return True

    discovered = _from_backend_process()
    if discovered:
        url, token = discovered
        os.environ[_ENV_URL] = url
        os.environ[_ENV_TOKEN] = token
        _CACHE["resolved"] = "ok"
        return True

    logger.warning(
        "未能获取内置浏览器桥接凭证，监控采集将不可用。"
        "请确认客户端（Electron）与 backend-web 正在运行。"
    )
    return False
