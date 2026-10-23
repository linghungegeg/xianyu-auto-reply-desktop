"""Electron 本地客户端 SQLite 初始化与本地缓存。

本模块只承接本地客户端运行时需要的 SQLite 建表、目录创建和 Redis 语义替代。
业务表仍复用现有 SQLAlchemy 模型，避免产生第二套表结构。
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

from loguru import logger
from sqlalchemy import BigInteger, text
from sqlalchemy.ext.compiler import compiles

from common.core.config import get_settings
from common.db.base_class import Base

try:
    from sqlalchemy.dialects.mysql import LONGTEXT
except Exception:  # pragma: no cover - only absent when SQLAlchemy mysql dialect is unavailable
    LONGTEXT = None


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(element, compiler, **kw):  # noqa: ANN001
    return "INTEGER"


if LONGTEXT is not None:
    @compiles(LONGTEXT, "sqlite")
    def _compile_longtext_sqlite(element, compiler, **kw):  # noqa: ANN001
        return "TEXT"


LOCAL_SQLITE_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS xy_local_locks (
        lock_key TEXT PRIMARY KEY,
        lock_value TEXT NOT NULL,
        expires_at REAL NOT NULL,
        holder_info TEXT,
        created_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS xy_local_cache (
        cache_key TEXT PRIMARY KEY,
        cache_value TEXT NOT NULL,
        expires_at REAL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS xy_activation_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        machine_id VARCHAR(32) NOT NULL,
        code_type VARCHAR(20) NOT NULL,
        generated_code VARCHAR(255) NOT NULL,
        days INTEGER NOT NULL,
        ip_address VARCHAR(64),
        user_id INTEGER,
        bind_machine_id VARCHAR(32),
        status VARCHAR(32) NOT NULL DEFAULT 'generated',
        period_type VARCHAR(20),
        redeemed_at DATETIME,
        expire_at DATETIME,
        rebind_count INTEGER NOT NULL DEFAULT 0,
        last_event VARCHAR(64),
        remark VARCHAR(500),
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_activation_machine_id ON xy_activation_logs (machine_id)",
    "CREATE INDEX IF NOT EXISTS idx_activation_code_type ON xy_activation_logs (code_type)",
    "CREATE INDEX IF NOT EXISTS idx_activation_machine_type_time ON xy_activation_logs (machine_id, code_type, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_activation_user_status_expire ON xy_activation_logs (user_id, status, expire_at)",
    "CREATE INDEX IF NOT EXISTS idx_activation_code_type_status ON xy_activation_logs (generated_code, code_type, status)",
    """
    CREATE TABLE IF NOT EXISTS xy_message_filters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_id VARCHAR(80) NOT NULL,
        keyword VARCHAR(255) NOT NULL,
        filter_type VARCHAR(20) NOT NULL,
        enabled BOOLEAN DEFAULT 1,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (account_id, keyword, filter_type)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_message_filters_account_id ON xy_message_filters (account_id)",
    "CREATE INDEX IF NOT EXISTS idx_message_filters_keyword ON xy_message_filters (keyword)",
)

LOCAL_SQLITE_COLUMN_MIGRATIONS = {
    "xy_recharge_orders": (
        ("purpose", "VARCHAR(32) NOT NULL DEFAULT 'recharge'"),
        ("business_id", "INTEGER"),
        ("payment_method", "VARCHAR(32)"),
        ("provider_source", "VARCHAR(32)"),
    ),
    "xy_settlement_records": (
        ("alipay_name", "VARCHAR(64)"),
    ),
    "xy_product_materials": (
        ("sku_config", "JSON"),
        ("stock", "INTEGER"),
    ),
}

LOCAL_CLIENT_BROWSER_SETTING_OVERRIDES = {
    "captcha.slider_mode": ("browser", "滑块滑动方式：browser/real_mouse"),
    "password_login.mode": ("protocol", "账号密码登录模式：protocol/browser"),
}

_local_runtime_tables_ready_path: str | None = None
_local_runtime_tables_lock = asyncio.Lock()


def ensure_local_client_dirs() -> None:
    """创建阶段 1 确认的本地客户端目录结构。"""
    settings = get_settings()
    data_dir = settings.local_sqlite_file.parent
    for path in (
        data_dir,
        data_dir / "uploads",
        data_dir / "cache",
        data_dir / "browser_profile",
        settings.project_root / "logs",
    ):
        path.mkdir(parents=True, exist_ok=True)


def get_missing_local_sqlite_tables() -> list[str]:
    """Return required local SQLite tables that are absent from the bundled DB."""
    from common.db.init_database import DatabaseInitializer

    sqlite_path = get_settings().local_sqlite_file
    if not sqlite_path.is_file():
        return sorted(set(DatabaseInitializer.TABLES_DDL) | {"xy_local_cache", "xy_local_locks"})

    with sqlite3.connect(sqlite_path) as conn:
        existing_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    required_tables = set(DatabaseInitializer.TABLES_DDL) | {
        "xy_local_cache",
        "xy_local_locks",
    }
    return sorted(required_tables - existing_tables)


def assert_local_sqlite_schema_complete() -> None:
    """Fail packaging when the bundled local SQLite database is missing tables."""
    missing_tables = get_missing_local_sqlite_tables()
    if missing_tables:
        raise RuntimeError(
            "本地 SQLite schema 缺表: " + ", ".join(missing_tables)
        )


async def apply_local_sqlite_column_migrations() -> None:
    """给本地 SQLite 老库补新增列（幂等），供本地客户端每次启动调用。

    老设备升级新包后数据库文件保留，但代码里的模型可能带新列；
    本函数只执行缺列补列，不建表、不清数据、不影响已有内容。
    """
    from common.db.session import async_engine

    import common.models

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _apply_local_sqlite_column_migrations(conn)


async def ensure_local_sqlite_database(
    *,
    default_settings: Iterable[tuple[str, str, str | None]] = (),
    default_tasks: Iterable[tuple[str, str, int, bool, str | None]] = (),
    default_addresses: Iterable[dict[str, Any]] = (),
) -> None:
    """初始化本地 SQLite 数据库和本地运行表。"""
    ensure_local_client_dirs()

    # 注册所有现有业务模型，不在 SQLite 分支复制第二套模型定义。
    import common.models  # noqa: F401
    from common.db.session import async_engine

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for ddl in LOCAL_SQLITE_TABLES:
            await conn.execute(text(ddl))
        await _apply_local_sqlite_column_migrations(conn)

    await _insert_default_settings(_with_local_client_browser_overrides(default_settings))
    await _insert_default_tasks(default_tasks)
    await _insert_default_addresses(default_addresses)
    logger.info("本地 SQLite 数据库初始化完成: {}", get_settings().local_sqlite_file)


async def ensure_local_client_browser_settings() -> None:
    """本地客户端强制使用 BitBrowser 相关浏览器主线。"""
    from common.db.session import async_session_maker
    from common.models.system_setting import SystemSetting

    changed = False
    async with async_session_maker() as session:
        for key, (value, description) in LOCAL_CLIENT_BROWSER_SETTING_OVERRIDES.items():
            existing = await session.get(SystemSetting, key)
            if not existing:
                session.add(SystemSetting(key=key, value=value, description=description))
                changed = True
                continue
            current_value = str(existing.value or "").strip().lower()
            if current_value != value:
                existing.value = value
                existing.description = existing.description or description
                changed = True
        if changed:
            await session.commit()
            logger.info("本地客户端已应用 BitBrowser 浏览器主线设置")


def _with_local_client_browser_overrides(
    default_settings: Iterable[tuple[str, str, str | None]],
) -> list[tuple[str, str, str | None]]:
    settings = {key: (value, description) for key, value, description in default_settings}
    for key, (value, description) in LOCAL_CLIENT_BROWSER_SETTING_OVERRIDES.items():
        settings[key] = (value, description)
    return [(key, value, description) for key, (value, description) in settings.items()]


async def ensure_local_runtime_tables() -> None:
    """确保本地缓存/锁表存在，供 Redis 替代入口在早期调用。"""
    global _local_runtime_tables_ready_path

    settings = get_settings()
    sqlite_path = str(settings.local_sqlite_file.resolve())
    if _local_runtime_tables_ready_path == sqlite_path:
        return

    async with _local_runtime_tables_lock:
        if _local_runtime_tables_ready_path == sqlite_path:
            return

        ensure_local_client_dirs()
        from common.db.session import async_engine

        async with async_engine.begin() as conn:
            for ddl in LOCAL_SQLITE_TABLES:
                await conn.execute(text(ddl))
        _local_runtime_tables_ready_path = sqlite_path


async def _apply_local_sqlite_column_migrations(conn) -> None:  # noqa: ANN001
    """补齐 SQLite 模板库中已有表缺少的新字段。"""
    for table_name, columns in LOCAL_SQLITE_COLUMN_MIGRATIONS.items():
        result = await conn.execute(text(f"PRAGMA table_info({table_name})"))
        existing_columns = {row[1] for row in result.fetchall()}
        if not existing_columns:
            continue
        for column_name, column_sql in columns:
            if column_name in existing_columns:
                continue
            await conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_sql}"))


async def _insert_default_settings(default_settings: Iterable[tuple[str, str, str | None]]) -> None:
    if not default_settings:
        return
    from common.db.session import async_session_maker
    from common.models.system_setting import SystemSetting

    async with async_session_maker() as session:
        for key, value, description in default_settings:
            existing = await session.get(SystemSetting, key)
            if existing:
                continue
            session.add(SystemSetting(key=key, value=value, description=description))
        await session.commit()


async def _insert_default_tasks(default_tasks: Iterable[tuple[str, str, int, bool, str | None]]) -> None:
    if not default_tasks:
        return
    from common.db.session import async_session_maker
    from common.models.scheduled_task import ScheduledTask

    async with async_session_maker() as session:
        for task_code, task_name, interval_seconds, enabled, description in default_tasks:
            result = await session.execute(
                text("SELECT id FROM xy_scheduled_tasks WHERE task_code = :task_code LIMIT 1"),
                {"task_code": task_code},
            )
            if result.first():
                continue
            session.add(
                ScheduledTask(
                    task_code=task_code,
                    task_name=task_name,
                    interval_seconds=interval_seconds,
                    enabled=enabled,
                    description=description,
                )
            )
        await session.commit()


async def _insert_default_addresses(default_addresses: Iterable[dict[str, Any]]) -> None:
    addresses = list(default_addresses)
    if not addresses:
        return
    from common.db.session import async_session_maker
    from common.models.publish_address import PublishAddress

    async with async_session_maker() as session:
        for raw_address in addresses:
            if isinstance(raw_address, dict):
                address = dict(raw_address)
            else:
                search_keyword_value = str(raw_address or "").strip()
                address = {
                    "name": search_keyword_value,
                    "search_keyword": search_keyword_value,
                    "expected_text": search_keyword_value,
                    "remark": "系统初始化默认地址",
                }
            search_keyword = str(address.get("search_keyword") or "").strip()
            if not search_keyword:
                continue
            result = await session.execute(
                text(
                    "SELECT id FROM xy_publish_addresses "
                    "WHERE account_id IS NULL AND search_keyword = :search_keyword LIMIT 1"
                ),
                {"search_keyword": search_keyword},
            )
            if result.first():
                continue
            session.add(PublishAddress(**address))
        await session.commit()


async def local_cache_get(cache_key: str) -> str | None:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    now = time.time()
    async with async_engine.begin() as conn:
        await _cleanup_expired_cache(conn, now)
        result = await conn.execute(
            text("SELECT cache_value FROM xy_local_cache WHERE cache_key = :key"),
            {"key": cache_key},
        )
        row = result.first()
        return str(row[0]) if row else None


async def local_cache_set(
    cache_key: str,
    cache_value: Any,
    *,
    nx: bool = False,
    ex: int | None = None,
) -> bool:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    value = cache_value if isinstance(cache_value, str) else json.dumps(cache_value, ensure_ascii=False)
    now = time.time()
    expires_at = now + int(ex) if ex else None
    async with async_engine.begin() as conn:
        await _cleanup_expired_cache(conn, now)
        if nx:
            result = await conn.execute(
                text(
                    "INSERT OR IGNORE INTO xy_local_cache "
                    "(cache_key, cache_value, expires_at, created_at, updated_at) "
                    "VALUES (:key, :value, :expires_at, :now, :now)"
                ),
                {"key": cache_key, "value": value, "expires_at": expires_at, "now": now},
            )
            return result.rowcount == 1
        await conn.execute(
            text(
                "INSERT INTO xy_local_cache (cache_key, cache_value, expires_at, created_at, updated_at) "
                "VALUES (:key, :value, :expires_at, :now, :now) "
                "ON CONFLICT(cache_key) DO UPDATE SET "
                "cache_value = excluded.cache_value, "
                "expires_at = excluded.expires_at, "
                "updated_at = excluded.updated_at"
            ),
            {"key": cache_key, "value": value, "expires_at": expires_at, "now": now},
        )
        return True


async def local_cache_ttl(cache_key: str) -> int:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    now = time.time()
    async with async_engine.begin() as conn:
        await _cleanup_expired_cache(conn, now)
        result = await conn.execute(
            text("SELECT expires_at FROM xy_local_cache WHERE cache_key = :key"),
            {"key": cache_key},
        )
        row = result.first()
        if not row:
            return -2
        if row[0] is None:
            return -1
        return max(0, int(float(row[0]) - now))


async def local_cache_delete(cache_key: str) -> int:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    async with async_engine.begin() as conn:
        result = await conn.execute(
            text("DELETE FROM xy_local_cache WHERE cache_key = :key"),
            {"key": cache_key},
        )
        return int(result.rowcount or 0)


async def local_lock_release(lock_key: str, lock_value: str) -> bool:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    async with async_engine.begin() as conn:
        result = await conn.execute(
            text("DELETE FROM xy_local_locks WHERE lock_key = :key AND lock_value = :value"),
            {"key": lock_key, "value": lock_value},
        )
        return result.rowcount == 1


async def local_lock_acquire(
    lock_key: str,
    lock_value: str,
    *,
    expire: int,
    holder_info: str = "",
) -> bool:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    now = time.time()
    async with async_engine.begin() as conn:
        await _cleanup_expired_cache(conn, now)
        result = await conn.execute(
            text(
                "INSERT OR IGNORE INTO xy_local_locks "
                "(lock_key, lock_value, expires_at, holder_info, created_at) "
                "VALUES (:key, :value, :expires_at, :holder_info, :now)"
            ),
            {
                "key": lock_key,
                "value": lock_value,
                "expires_at": now + int(expire),
                "holder_info": holder_info,
                "now": now,
            },
        )
        return result.rowcount == 1


async def local_lock_get(lock_key: str) -> str | None:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    now = time.time()
    async with async_engine.begin() as conn:
        await _cleanup_expired_cache(conn, now)
        result = await conn.execute(
            text("SELECT lock_value FROM xy_local_locks WHERE lock_key = :key"),
            {"key": lock_key},
        )
        row = result.first()
        return str(row[0]) if row else None


async def local_lock_ttl(lock_key: str) -> int:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    now = time.time()
    async with async_engine.begin() as conn:
        await _cleanup_expired_cache(conn, now)
        result = await conn.execute(
            text("SELECT expires_at FROM xy_local_locks WHERE lock_key = :key"),
            {"key": lock_key},
        )
        row = result.first()
        if not row:
            return -2
        return max(0, int(float(row[0]) - now))


async def local_lock_extend(lock_key: str, lock_value: str, expire: int) -> bool:
    from common.db.session import async_engine

    await ensure_local_runtime_tables()
    async with async_engine.begin() as conn:
        result = await conn.execute(
            text(
                "UPDATE xy_local_locks SET expires_at = :expires_at "
                "WHERE lock_key = :key AND lock_value = :value"
            ),
            {"key": lock_key, "value": lock_value, "expires_at": time.time() + int(expire)},
        )
        return result.rowcount == 1


async def _cleanup_expired_cache(conn, now: float) -> None:  # noqa: ANN001
    await conn.execute(
        text("DELETE FROM xy_local_cache WHERE expires_at IS NOT NULL AND expires_at <= :now"),
        {"now": now},
    )
    await conn.execute(
        text("DELETE FROM xy_local_locks WHERE expires_at <= :now"),
        {"now": now},
    )
