from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class Phase7CoreBusinessLocalClosureTests(unittest.TestCase):
    def test_local_sqlite_reuses_redis_compatible_cache_and_locks(self) -> None:
        redis_source = read_source("common/db/redis_client.py")
        sqlite_source = read_source("common/db/local_sqlite.py")

        self.assertIn("class LocalSQLiteRedis", redis_source)
        self.assertIn("if settings.is_sqlite_database", redis_source)
        self.assertIn("xy_local_locks", sqlite_source)
        self.assertIn("xy_local_cache", sqlite_source)
        self.assertIn("local_lock_acquire", redis_source)
        self.assertIn("local_cache_set", redis_source)

    def test_ai_generation_reuses_single_task_fallback_and_charge_chain(self) -> None:
        route_source = read_source("backend-web/app/api/routes/product_publish.py")
        ai_task_source = read_source("common/services/ai_task_service.py")

        self.assertIn("_material_ai_task_id", route_source)
        self.assertIn("request_id", route_source)
        self.assertIn("run_with_fallback", route_source)
        self.assertIn("charge_task_once", route_source)
        self.assertIn('distributed_lock(f"ai_task:{task_id}"', ai_task_source)
        self.assertIn('distributed_lock(f"ai_task_charge:{task_id}"', ai_task_source)
        self.assertNotIn("asyncio.gather", ai_task_source)

    def test_publish_batch_status_falls_back_to_existing_publish_logs(self) -> None:
        route_source = read_source("backend-web/app/api/routes/product_publish.py")

        self.assertIn("batch_snapshot is None", route_source)
        self.assertIn("PublishLog.batch_id == batch_id", route_source)
        self.assertIn('"sync_status": "unknown"', route_source)
        self.assertIn('"finished": total > 0 and (publishing + pending) == 0', route_source)
        self.assertNotIn("CREATE TABLE xy_publish_batches", route_source)

    def test_auto_reply_and_delivery_use_existing_local_lock_paths(self) -> None:
        reply_source = read_source("websocket/app/services/xianyu/auto_reply_service.py")
        delivery_source = read_source("websocket/app/services/xianyu/auto_delivery_handler.py")
        redelivery_source = read_source("scheduler/app/services/scheduler/redelivery_task.py")

        self.assertIn("distributed_lock", reply_source)
        self.assertIn("try_acquire_delivery_lock", delivery_source)
        self.assertIn("release_delivery_lock", delivery_source)
        self.assertIn("try_acquire_delivery_lock", redelivery_source)
        self.assertIn("release_delivery_lock", redelivery_source)

    def test_phase7_does_not_add_duplicate_core_mechanisms(self) -> None:
        changed_sources = "\n".join(
            [
                read_source("backend-web/app/api/routes/product_publish.py"),
                read_source("common/services/ai_task_service.py"),
                read_source("common/db/redis_client.py"),
            ]
        )

        forbidden = [
            "CREATE TABLE xy_local_task_queue",
            "CREATE TABLE xy_ai_billing",
            "CREATE TABLE xy_publish_queue",
            "CREATE TABLE xy_notification_queue",
            "class Second",
        ]
        for token in forbidden:
            self.assertNotIn(token, changed_sources)


if __name__ == "__main__":
    unittest.main()
