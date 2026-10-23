"""本地客户端数据快照导出/导入接口（云端备份路线A的本地侧）。

导出：把关键业务表全量读成 JSON（含预览摘要，敏感列打码），供前端加密后分片上传云端。
导入：接收解密后的快照 JSON，先本地备份当前库（data/backups/pre-restore-*.db），
      再按白名单清空重建目标表。仅 LOCAL_CLIENT_MODE 下可用。
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel

from common.core.config import get_settings
from common.utils.local_client_paths import is_explicit_local_client_mode

router = APIRouter(prefix="/backup", tags=["本地数据快照"])

# (表名, 中文标签, 摘要列, 敏感列[打码])
BACKUP_TABLES: list[tuple[str, str, list[str], list[str]]] = [
    ("xy_accounts", "闲鱼账号", ["id", "account_id", "account_name"], ["cookie", "login_password"]),
    ("xy_cards", "卡券", ["id", "name", "type"], ["data_content", "text_content", "api_config"]),
    ("xy_card_item_relations", "卡券关联", ["id", "card_id", "item_id"], []),
    ("xy_catalog_items", "商品", ["id", "item_id", "title", "price"], []),
    ("xy_product_materials", "素材", ["id", "title", "price", "category"], []),
    ("xy_default_replies", "默认回复规则", ["id", "name", "type"], ["content", "image_url"]),
    ("xy_message_filters", "消息过滤规则", ["id", "keyword", "type"], []),
    ("xy_delivery_block_rules", "禁止发货规则", ["id", "name", "type"], []),
    ("xy_keyword_rules", "关键词规则", ["id", "keyword", "rule_type"], []),
    ("xy_personal_blacklist", "个人黑名单", ["id", "user_id", "name"], []),
    ("xy_platform_blacklist", "平台黑名单", ["id", "user_id", "name"], []),
    ("xy_notification_channels", "通知渠道", ["id", "name", "type"], ["webhook_url", "secret"]),
    ("xy_user_settings", "本地设置", ["id", "key"], ["value"]),
    ("xy_publish_addresses", "发布地址库", ["id", "address"], []),
    ("xy_user_publish_addresses", "个人地址库", ["id", "address"], []),
]

_ALLOWED_TABLES = {t[0] for t in BACKUP_TABLES}
_SENSITIVE_MASKS: dict[str, set[str]] = {t[0]: set(t[3]) for t in BACKUP_TABLES}
_SAMPLE_COLS: dict[str, list[str]] = {t[0]: t[2] for t in BACKUP_TABLES}
_LABELS: dict[str, str] = {t[0]: t[1] for t in BACKUP_TABLES}

_MASK_TEXT = "***"


def _mask_value(table: str, column: str, value: Any, max_len: int = 60) -> Any:
    if value is None:
        return None
    if column in _SENSITIVE_MASKS.get(table, set()):
        return _MASK_TEXT
    text = str(value)
    if len(text) > max_len:
        return text[:max_len] + "…"
    return value


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _export_from_sqlite() -> dict:
    sqlite_path = get_settings().local_sqlite_file
    if not sqlite_path.is_file():
        raise RuntimeError("本地数据库不存在")

    con = sqlite3.connect(str(sqlite_path))
    con.row_factory = sqlite3.Row
    try:
        tables: dict[str, list[dict]] = {}
        preview: list[dict] = []
        for table, label, sample_cols, _mask_cols in BACKUP_TABLES:
            try:
                rows = [dict(row) for row in con.execute(f'SELECT * FROM "{table}"')]
            except sqlite3.OperationalError:
                # 表不存在（老版本库）跳过
                continue
            tables[table] = [{k: _json_safe(v) for k, v in row.items()} for row in rows]
            samples = []
            for row in rows[:5]:
                item = {}
                for col in sample_cols:
                    if col in row.keys():
                        item[col] = _mask_value(table, col, row[col])
                samples.append(item)
            preview.append({"table": table, "label": label, "count": len(rows), "samples": samples})
        return {
            "version": 1,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "tables": tables,
            "preview": preview,
        }
    finally:
        con.close()


def _import_to_sqlite(payload: dict) -> dict:
    tables = payload.get("tables")
    if not isinstance(tables, dict) or not tables:
        raise RuntimeError("快照内容为空或格式错误")

    version = payload.get("version")
    if version != 1:
        raise RuntimeError(f"快照版本 {version!r} 不受支持（当前支持版本 1）")

    unknown = [name for name in tables if name not in _ALLOWED_TABLES]
    if unknown:
        raise RuntimeError(f"快照包含不允许的表: {unknown}")

    sqlite_path = get_settings().local_sqlite_file
    if not sqlite_path.is_file():
        raise RuntimeError("本地数据库不存在")

    # 恢复前先把当前库备份，防误操作
    backup_dir = sqlite_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    pre_restore_path = backup_dir / f"pre-restore-{int(time.time())}.db"
    shutil.copy2(str(sqlite_path), str(pre_restore_path))
    logger.info(f"恢复前已备份当前库到 {pre_restore_path}")

    con = sqlite3.connect(str(sqlite_path), timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=30000")
        for table, rows in tables.items():
            if not isinstance(rows, list):
                continue
            # 校验列名（防注入，列必须真实存在）；列集合取所有行的并集
            table_cols = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
            clean_rows: list[dict] = []
            column_union: list[str] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                clean = {k: v for k, v in row.items() if k in table_cols}
                if clean:
                    clean_rows.append(clean)
                for k in clean:
                    if k not in column_union:
                        column_union.append(k)
            if not clean_rows and tables.get(table):
                logger.warning(f"快照表 {table} 无有效行，跳过")
                continue
            con.execute("BEGIN")
            try:
                con.execute(f'DELETE FROM "{table}"')
                if clean_rows:
                    cols_sql = ", ".join(f'"{c}"' for c in column_union)
                    marks = ", ".join("?" for _ in column_union)
                    con.executemany(
                        f'INSERT INTO "{table}" ({cols_sql}) VALUES ({marks})',
                        [tuple(row.get(c) for c in column_union) for row in clean_rows],
                    )
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
            logger.info(f"恢复表 {table}: {len(clean_rows)} 行")
        return {"imported_tables": len(tables), "pre_restore_backup": str(pre_restore_path)}
    finally:
        con.close()


def _ensure_local_mode() -> None:
    if not is_explicit_local_client_mode():
        raise HTTPException(status_code=403, detail="快照接口仅本地客户端可用")


def _status_from_sqlite() -> dict:
    """各备份表白名单的行数（供自动恢复判断本地是否为空，轻量不导数据）。

    新增 core_rows：只统计"业务核心表"（账号/卡券/商品/素材）行数。
    历史事故：total_rows 包含系统预置数据（发布地址 155 行等），换包后的空库
    被误判为"有数据"，跳过云端恢复反而把空快照推上云端覆盖。
    """
    sqlite_path = get_settings().local_sqlite_file
    if not sqlite_path.is_file():
        raise RuntimeError("本地数据库不存在")
    CORE_TABLES = ("xy_accounts", "xy_cards", "xy_catalog_items", "xy_product_materials")
    con = sqlite3.connect(str(sqlite_path))
    try:
        tables: dict[str, int] = {}
        total_rows = 0
        core_rows = 0
        for table, _label, _cols, _mask in BACKUP_TABLES:
            try:
                count = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            except sqlite3.OperationalError:
                count = 0
            tables[table] = int(count)
            total_rows += int(count)
            if table in CORE_TABLES:
                core_rows += int(count)
        return {"tables": tables, "total_rows": total_rows, "core_rows": core_rows}
    finally:
        con.close()


@router.get("/status")
async def backup_status():
    """各备份表白名单行数汇总（自动恢复前判断本地是否为空的轻量接口）。"""
    _ensure_local_mode()
    import asyncio

    try:
        return await asyncio.to_thread(_status_from_sqlite)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"备份状态查询失败: {exc}")
        raise HTTPException(status_code=500, detail=f"备份状态查询失败: {exc}")


class ImportRequest(BaseModel):
    payload: dict


@router.get("/export")
async def export_snapshot():
    """导出本地关键业务表快照（含预览摘要，敏感列打码）。"""
    _ensure_local_mode()
    import asyncio

    try:
        return await asyncio.to_thread(_export_from_sqlite)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"快照导出失败: {exc}")
        raise HTTPException(status_code=500, detail=f"快照导出失败: {exc}")


@router.post("/import")
async def import_snapshot(request: ImportRequest):
    """导入快照（清空重建目标表；恢复前自动备份当前库）。"""
    _ensure_local_mode()
    import asyncio

    try:
        result = await asyncio.to_thread(_import_to_sqlite, request.payload)
        return {"success": True, **result}
    except Exception as exc:  # noqa: BLE001
        logger.error(f"快照导入失败: {exc}")
        return {"success": False, "message": f"快照导入失败: {exc}"}
