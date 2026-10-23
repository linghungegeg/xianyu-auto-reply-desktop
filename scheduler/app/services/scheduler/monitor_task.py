"""
闲鱼监控定时任务服务

功能：
1. 扫描到期的启用监控任务（按 next_run_at 判断）
2. 按账号分组串行执行：同一账号的浏览器窗口只有一个，必须串行；
   不同账号之间并发执行，并发上限可配置（每个账号窗口约占 80-140MB 内存）
3. 遵守任务的生效时段与每日执行次数上限（风控熔断）
4. 执行后重排下次执行时间

并发说明：
- 内置浏览器是 Electron 单实例，每个账号对应一个窗口（partition: persist:<account_id>）。
- 不同账号的 debugger 与 IM 流互相独立，因此可以并行；
  同一账号必须串行，否则会报「账号浏览器调试器正在被其他功能使用」。
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional
from types import SimpleNamespace

from loguru import logger
from sqlalchemy import select

from common.db.session import async_session_maker
from common.models.monitor_task import MonitorTask
from common.services.monitor_collector import MonitorCollector, is_within_active_hours
from common.utils.time_utils import get_beijing_now_naive

# 同时执行的账号数量上限（每个账号窗口约占 80-140MB 内存）
MAX_CONCURRENT_ACCOUNTS = 3
# 单轮最多处理的任务数，避免一次拉取过多导致长时间占用
MAX_TASKS_PER_RUN = 50


class MonitorTaskService:
    """闲鱼监控定时任务服务"""

    def __init__(self) -> None:
        self.task_name = "闲鱼监控"
        self._running_lock = asyncio.Lock()

    async def execute(self) -> dict[str, Any]:
        """执行一轮监控：取出到期任务并按账号并发采集。"""
        # 避免上一轮未结束就重入（采集可能较慢）
        if self._running_lock.locked():
            logger.info(f"【{self.task_name}】上一轮仍在执行，跳过本轮")
            return {"skipped": True, "reason": "上一轮仍在执行"}

        async with self._running_lock:
            started = datetime.now()
            now = get_beijing_now_naive()

            # session 内把任务快照成纯字典：session 关闭后再访问 ORM 属性会触发
            # 惰性加载，在异步上下文里会抛 greenlet_spawn 错误。
            async with async_session_maker() as session:
                snapshots = await self._load_due_tasks(session, now)

            if not snapshots:
                return {"total": 0, "executed": 0, "succeeded": 0, "failed": 0}

            # 按时段与每日上限过滤
            runnable: list[dict[str, Any]] = []
            for snapshot in snapshots:
                skip_reason = self._check_skippable(snapshot, now)
                if skip_reason:
                    logger.info(f"【{self.task_name}】任务「{snapshot['name']}」跳过：{skip_reason}")
                    continue
                runnable.append(snapshot)

            if not runnable:
                return {"total": len(snapshots), "executed": 0, "succeeded": 0, "failed": 0}

            # 按账号分组：同账号串行，不同账号并发
            grouped = self._group_by_account(runnable)
            logger.info(
                f"【{self.task_name}】本轮待执行 {len(runnable)} 个任务，"
                f"分布到 {len(grouped)} 个账号（并发上限 {MAX_CONCURRENT_ACCOUNTS}）"
            )

            semaphore = asyncio.Semaphore(MAX_CONCURRENT_ACCOUNTS)
            account_jobs = [
                self._run_account_group(account_key, account_tasks, semaphore)
                for account_key, account_tasks in grouped.items()
            ]
            results = await asyncio.gather(*account_jobs, return_exceptions=True)

            succeeded = failed = 0
            for result in results:
                if isinstance(result, Exception):
                    logger.error(f"【{self.task_name}】账号分组执行异常：{result}")
                    failed += 1
                    continue
                succeeded += result.get("succeeded", 0)
                failed += result.get("failed", 0)

            duration = (datetime.now() - started).total_seconds()
            logger.info(
                f"【{self.task_name}】本轮完成：执行 {succeeded + failed} 个任务，"
                f"成功 {succeeded}，失败 {failed}，耗时 {duration:.1f} 秒"
            )
            return {
                "total": len(runnable),
                "executed": succeeded + failed,
                "succeeded": succeeded,
                "failed": failed,
            }

    async def _load_due_tasks(self, session: Any, now: datetime) -> list[dict[str, Any]]:
        """取出到期且启用的任务，返回纯字典快照（避免 session 外访问 ORM 属性）。"""
        stmt = (
            select(MonitorTask)
            .where(MonitorTask.is_enabled.is_(True))
            .where(MonitorTask.is_deleted.is_(False))
            .where(
                (MonitorTask.next_run_at.is_(None))
                | (MonitorTask.next_run_at <= now)
            )
            .order_by(MonitorTask.next_run_at.asc().nullsfirst())
            .limit(MAX_TASKS_PER_RUN)
        )
        result = await session.execute(stmt)
        snapshots = [
            {
                "id": task.id,
                "name": task.name,
                "monitor_type": task.monitor_type,
                "active_hours_start": task.active_hours_start,
                "active_hours_end": task.active_hours_end,
                "daily_max_runs": task.daily_max_runs,
                "today_run_count": task.today_run_count,
                "today_run_date": task.today_run_date,
                "account_ids": list(task.account_ids or []),
                "owner_id": task.owner_id,
            }
            for task in result.scalars().all()
        ]
        collector = MonitorCollector(session)
        for snapshot in snapshots:
            configured = [str(value) for value in snapshot["account_ids"] if value]
            count = snapshot["today_run_count"] if snapshot["today_run_date"] == now.strftime("%Y-%m-%d") else 0
            if configured:
                offset = (count or 0) % len(configured)
                configured = configured[offset:] + configured[:offset]
            snapshot["selected_account_id"] = await collector.resolve_account_id(
                SimpleNamespace(owner_id=snapshot["owner_id"], account_ids=configured)
            )
        return [snapshot for snapshot in snapshots if snapshot["selected_account_id"]]

    def _check_skippable(self, snapshot: dict[str, Any], now: datetime) -> Optional[str]:
        """判断任务本轮是否应跳过，返回跳过原因。"""
        if not is_within_active_hours(snapshot, now):
            return f"不在生效时段（{snapshot['active_hours_start']}-{snapshot['active_hours_end']}）"

        today = now.strftime("%Y-%m-%d")
        # 跨天时重置计数（下次执行时间由执行方顺延，避免补跑一整天）
        if snapshot.get("today_run_date") != today:
            snapshot["today_run_count"] = 0
            snapshot["today_run_date"] = today

        daily_max = snapshot.get("daily_max_runs") or 0
        if daily_max and (snapshot.get("today_run_count") or 0) >= daily_max:
            return f"已达每日执行上限（{daily_max} 次）"
        return None

    def _group_by_account(
        self, snapshots: list[dict[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        """把任务按账号分组。

        任务显式配置了账号时使用配置账号（多账号轮转分摊）；
        未配置时按用户维度归组，由采集器在运行时选择可用账号。
        """
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for snapshot in snapshots:
            if snapshot.get("selected_account_id"):
                grouped[snapshot["selected_account_id"]].append(snapshot)
                continue
            configured = [str(a) for a in (snapshot.get("account_ids") or []) if a]
            if configured:
                index = (snapshot.get("today_run_count") or 0) % len(configured)
                grouped[configured[index]].append(snapshot)
                continue
            grouped[f"__auto__{snapshot.get('owner_id')}"].append(snapshot)
        return dict(grouped)

    async def _run_account_group(
        self,
        account_key: str,
        snapshots: list[dict[str, Any]],
        semaphore: asyncio.Semaphore,
    ) -> dict[str, int]:
        """串行执行同一账号（或同一用户自动选号）下的所有任务。"""
        async with semaphore:
            succeeded = failed = 0
            for snapshot in snapshots:
                result = await self._run_single(snapshot["id"], snapshot.get("selected_account_id"))
                if result.get("success"):
                    succeeded += 1
                else:
                    failed += 1
                # 同一账号连续采集之间留出间隔，降低风控风险
                if len(snapshots) > 1:
                    await asyncio.sleep(2)
            return {"succeeded": succeeded, "failed": failed}

    async def _run_single(self, task_id: int, account_id: str | None = None) -> dict[str, Any]:
        """执行单个任务并更新调度状态。"""
        async with async_session_maker() as session:
            # 重新加载，确保拿到最新状态（上一轮可能已更新）
            fresh = await session.get(MonitorTask, task_id)
            if fresh is None or not fresh.is_enabled or fresh.is_deleted:
                return {"success": False, "message": "任务已停用或删除"}

            collector = MonitorCollector(session)
            result = await collector.run_once(fresh, trigger_type="auto", account_id=account_id)

            now = get_beijing_now_naive()
            fresh.last_run_at = now
            if fresh.today_run_date != now.strftime("%Y-%m-%d"):
                fresh.today_run_count = 0
            fresh.today_run_count = (fresh.today_run_count or 0) + 1
            fresh.today_run_date = now.strftime("%Y-%m-%d")
            fresh.next_run_at = now + timedelta(minutes=max(1, fresh.interval_minutes or 10))
            await session.commit()

            return result

    async def run_single(self, task_id: int, *, trigger_type: str = "manual") -> dict[str, Any]:
        """手动执行单个任务（供内部接口调用）。"""
        async with async_session_maker() as session:
            task = await session.get(MonitorTask, task_id)
            if task is None:
                return {"success": False, "message": "监控任务不存在"}

            collector = MonitorCollector(session)
            result = await collector.run_once(task, trigger_type=trigger_type)

            now = get_beijing_now_naive()
            task.last_run_at = now
            task.next_run_at = now + timedelta(minutes=max(1, task.interval_minutes or 10))
            await session.commit()
            return result


monitor_task_service = MonitorTaskService()
