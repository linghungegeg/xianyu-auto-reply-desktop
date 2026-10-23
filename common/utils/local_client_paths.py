"""本地客户端路径工具。"""
from __future__ import annotations

import os
from pathlib import Path


def is_explicit_local_client_mode() -> bool:
    """仅当环境变量显式开启时视为本地客户端运行。"""
    return os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def get_local_client_data_dir() -> Path:
    raw_dir = os.environ.get("LOCAL_CLIENT_DATA_DIR", "").strip()
    if raw_dir:
        path = Path(raw_dir).expanduser()
        return path.resolve() if path.is_absolute() else (get_project_root() / path).resolve()
    return (get_project_root() / "data").resolve()


def get_browser_profile_root() -> Path:
    raw_dir = os.environ.get("LOCAL_BROWSER_PROFILE_DIR", "").strip()
    if raw_dir:
        path = Path(raw_dir).expanduser()
        return path.resolve() if path.is_absolute() else (get_project_root() / path).resolve()
    if is_explicit_local_client_mode():
        return get_local_client_data_dir() / "browser_profile"
    return get_project_root() / "browser_data"


def get_account_browser_profile_dir(account_id: str) -> Path:
    profile_root = get_browser_profile_root()
    profile_root.mkdir(parents=True, exist_ok=True)
    return profile_root / f"user_{account_id}"
