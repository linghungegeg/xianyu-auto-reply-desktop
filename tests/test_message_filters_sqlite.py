"""消息过滤接口在本地 SQLite 上的兼容性测试。

背景（真实故障）：列表接口的 SQL 里写了 ``DATE_FORMAT(created_at, ...)``。
这是 MySQL 函数，本地客户端跑的是 SQLite，会抛
``sqlite3.OperationalError: no such function: DATE_FORMAT``，
整个「消息过滤」页打不开。

这些测试用**真实 SQLite 引擎**执行那段 SQL，因此能真正复现该故障
（而不是只做字符串断言）。
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from common.db import local_sqlite  # noqa: F401 - 注册 SQLite 主键编译规则

ROOT = Path(__file__).resolve().parents[1]
_ROUTE_FILE = ROOT / "backend-web" / "app" / "api" / "routes" / "message_filters.py"


def _load_route_module():
    """按文件路径加载路由模块，加载后完全还原 sys.path 与 sys.modules。

    不能简单地 ``sys.path.insert(backend-web)`` 就完事：该路由文件
    ``from app.api import deps``，会把顶层包 ``app`` 指向 backend-web 并留在
    sys.modules 里，覆盖其它测试（如 websocket 的 ``app.services.xianyu``）
    对同名包的解析，造成无关测试失败（实测会让
    test_electron_im_socket_drops_browser_owned_acks_only 报
    ModuleNotFoundError）。

    因此：临时加路径 -> 加载 -> 移除临时加入的 ``app*`` 模块 -> 还原路径。
    本模块只使用其中两个纯函数，不需要 ``app`` 包继续存在。
    """
    module_name = "_test_only_message_filters_route"
    if module_name in sys.modules:
        return sys.modules[module_name]

    backend_root = str(ROOT / "backend-web")
    saved_path = list(sys.path)
    saved_app_modules = {
        key: value
        for key, value in sys.modules.items()
        if key == "app" or key.startswith("app.")
    }

    try:
        sys.path.insert(0, backend_root)
        spec = importlib.util.spec_from_file_location(module_name, _ROUTE_FILE)
        if spec is None or spec.loader is None:  # pragma: no cover - 环境异常
            raise RuntimeError(f"无法加载路由模块: {_ROUTE_FILE}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = saved_path
        # 丢弃本次加载引入的 app*，还原加载前已有的同名模块
        for key in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
            del sys.modules[key]
        sys.modules.update(saved_app_modules)

    return module


_route = _load_route_module()
_format_datetime = _route._format_datetime
build_filter_list_sql = _route.build_filter_list_sql


class FormatDatetimeTests(unittest.TestCase):
    """时间格式化要同时兼容 MySQL 的 datetime 与 SQLite 的字符串。"""

    def test_formats_datetime_object(self) -> None:
        value = datetime(2026, 9, 30, 12, 34, 56)
        self.assertEqual(_format_datetime(value), "2026-09-30 12:34:56")

    def test_passes_through_string(self) -> None:
        """本地 SQLite 的时间列可能是已格式化的字符串。"""
        self.assertEqual(_format_datetime("2026-09-30 12:34:56"), "2026-09-30 12:34:56")

    def test_none_stays_none(self) -> None:
        self.assertIsNone(_format_datetime(None))

    def test_unknown_type_falls_back_to_str(self) -> None:
        self.assertEqual(_format_datetime(12345), "12345")


class MessageFilterSqliteExecutionTests(unittest.IsolatedAsyncioTestCase):
    """在真实 SQLite 上执行列表 SQL，确认不再依赖 MySQL 函数。"""

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE xy_message_filters (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        account_id VARCHAR(64) NOT NULL,
                        keyword VARCHAR(255) NOT NULL,
                        filter_type VARCHAR(32) NOT NULL,
                        enabled BOOLEAN NOT NULL DEFAULT 1,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                    """
                )
            )
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)()

    async def asyncTearDown(self) -> None:
        await self.session.close()
        await self.engine.dispose()

    async def _insert(self, account_id: str, keyword: str, created_at: str) -> None:
        await self.session.execute(
            text(
                """
                INSERT INTO xy_message_filters
                    (account_id, keyword, filter_type, enabled, created_at, updated_at)
                VALUES (:acc, :kw, 'skip_reply', 1, :ts, :ts)
                """
            ),
            {"acc": account_id, "kw": keyword, "ts": created_at},
        )
        await self.session.commit()

    async def test_list_sql_runs_on_sqlite(self) -> None:
        """核心回归：这段 SQL 必须在 SQLite 上能跑通。

        旧实现含 DATE_FORMAT，会在此抛 OperationalError。
        """
        await self._insert("acc-1", "测试关键词", "2026-09-30 10:00:00")

        sql, params = build_filter_list_sql(["acc-1"])
        result = await self.session.execute(text(sql), params)
        rows = result.fetchall()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].keyword, "测试关键词")

    async def test_list_sql_has_no_mysql_only_functions(self) -> None:
        """SQL 里不应再出现 MySQL 专有函数名。"""
        sql, _ = build_filter_list_sql(["acc-1"])
        upper = sql.upper()
        for func in ("DATE_FORMAT", "DATE_ADD", "DATE_SUB", "IFNULL", "UNIX_TIMESTAMP", "FROM_UNIXTIME"):
            self.assertNotIn(func, upper, f"{func} 是 MySQL 专有函数，SQLite 上会直接报错")

    async def test_ordering_and_filtering(self) -> None:
        """排序（新在前）与账号过滤都要仍然正确。"""
        await self._insert("acc-1", "早", "2026-09-30 09:00:00")
        await self._insert("acc-1", "晚", "2026-09-30 11:00:00")
        await self._insert("acc-2", "别的账号", "2026-09-30 12:00:00")

        sql, params = build_filter_list_sql(["acc-1"])
        rows = (await self.session.execute(text(sql), params)).fetchall()

        self.assertEqual([r.keyword for r in rows], ["晚", "早"])

    async def test_multiple_accounts_placeholder_expansion(self) -> None:
        """多账号的 IN 占位符展开正确，参数能对上。"""
        await self._insert("acc-1", "a", "2026-09-30 09:00:00")
        await self._insert("acc-2", "b", "2026-09-30 10:00:00")
        await self._insert("acc-3", "c", "2026-09-30 11:00:00")

        sql, params = build_filter_list_sql(["acc-1", "acc-3"])
        rows = (await self.session.execute(text(sql), params)).fetchall()

        self.assertEqual(sorted(r.keyword for r in rows), ["a", "c"])

    async def test_row_datetime_is_formatted_by_helper(self) -> None:
        """接口层把取到的时间交给 _format_datetime 后是标准字符串。"""
        await self._insert("acc-1", "kw", "2026-09-30 10:00:00")
        sql, params = build_filter_list_sql(["acc-1"])
        row = (await self.session.execute(text(sql), params)).fetchone()

        formatted = _format_datetime(row.created_at)
        self.assertIsInstance(formatted, str)
        self.assertRegex(formatted, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


if __name__ == "__main__":
    unittest.main()
