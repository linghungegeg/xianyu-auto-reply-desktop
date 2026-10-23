from __future__ import annotations

import asyncio
import os
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text


class Phase2SQLiteLocalDataLayerTests(unittest.TestCase):
    def test_local_sqlite_initializes_user_tables_and_local_lock_cache(self) -> None:
        if os.environ.get("XIANYU_SQLITE_TEST_ISOLATED") != "1":
            result = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "tests.test_phase2_sqlite_local_data_layer"],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "XIANYU_SQLITE_TEST_ISOLATED": "1"},
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(result.returncode, 0, result.stderr[-4000:])
            return
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            sqlite_path = Path(tmpdir) / "app.sqlite"
            env = {
                "DATABASE_BACKEND": "sqlite",
                "LOCAL_CLIENT_MODE": "true",
                "LOCAL_SQLITE_PATH": str(sqlite_path),
            }
            with patch.dict(os.environ, env, clear=False):
                async def scenario() -> None:
                    from common.core.config import get_settings

                    get_settings.cache_clear()
                    settings = get_settings()
                    self.assertTrue(settings.is_sqlite_database)
                    self.assertIn("sqlite+aiosqlite:///", settings.async_database_url)

                    from common.db.init_database import init_database
                    from common.db.session import async_engine, async_session_maker

                    await init_database()
                    self.assertTrue(sqlite_path.exists())
                    self.assertTrue((sqlite_path.parent / "uploads").is_dir())
                    self.assertTrue((sqlite_path.parent / "cache").is_dir())
                    self.assertTrue((sqlite_path.parent / "browser_profile").is_dir())

                    async with async_engine.connect() as conn:
                        rows = await conn.execute(
                            text("SELECT name FROM sqlite_master WHERE type='table'")
                        )
                        tables = {row[0] for row in rows.fetchall()}
                    self.assertIn("xy_accounts", tables)
                    self.assertIn("xy_token_cache", tables)
                    self.assertIn("xy_local_locks", tables)
                    self.assertIn("xy_local_cache", tables)
                    self.assertIn("xy_activation_logs", tables)
                    self.assertIn("xy_message_filters", tables)
                    self.assertIn("xy_auto_rate_configs", tables)
                    self.assertIn("xy_popup_announcements", tables)
                    self.assertIn("xy_dock_records", tables)
                    self.assertIn("xy_fund_flows", tables)
                    self.assertIn("xy_scheduled_red_flower_log", tables)

                    from common.db.local_sqlite import assert_local_sqlite_schema_complete

                    assert_local_sqlite_schema_complete()

                    from common.models.user import User

                    async with async_session_maker() as session:
                        user = User(
                            username="phase2_user",
                            email="phase2@example.com",
                            password_hash="hash",
                        )
                        session.add(user)
                        await session.commit()
                        await session.refresh(user)
                        self.assertGreaterEqual(user.id, 1)

                    from common.services.token_renewal_cache_service import upsert_token_cache

                    first = await upsert_token_cache(
                        token_user_id="chat_phase2",
                        device_id="device1",
                        token="token1",
                        max_attempts=1,
                    )
                    second = await upsert_token_cache(
                        token_user_id="chat_phase2",
                        device_id="device2",
                        token="token2",
                        max_attempts=1,
                    )
                    self.assertTrue(first.success, first.message)
                    self.assertTrue(second.success, second.message)

                    from common.db.redis_client import DistributedLock, get_redis_client

                    lock = DistributedLock("phase2", expire=5)
                    self.assertTrue(await lock.acquire(blocking=False))
                    self.assertTrue(await lock.extend(5))
                    self.assertTrue(await lock.release())

                    redis = await get_redis_client()
                    self.assertTrue(await redis.set("phase2-cache", "ok", ex=5))
                    pipe = redis.pipeline()
                    pipe.get("phase2-cache")
                    self.assertEqual(await pipe.execute(), ["ok"])
                    await async_engine.dispose()
                    await asyncio.sleep(0.1)

                asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
