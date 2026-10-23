"""商品定时发布任务状态机。

任务由 backend 创建/控制，由现有 scheduler 轮询并认领。发布动作继续调用
``execute_single_publish``，因此不会产生第二个发布器或第二个调度循环。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from common.models.product_material import ProductMaterial
from common.models.publish_log import PublishLog
from common.models.scheduled_publish_task import ScheduledPublishTask
from common.models.xy_account import XYAccount


TASK_PENDING = "pending"
TASK_PAUSED = "paused"
TASK_RUNNING = "running"
TASK_SUCCESS = "success"
TASK_FAILED = "failed"
TASK_CANCELLED = "cancelled"
TASK_MANUAL_REQUIRED = "manual_required"

TERMINAL_TASK_STATUSES = {TASK_SUCCESS, TASK_FAILED, TASK_CANCELLED, TASK_MANUAL_REQUIRED}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _material_payload(material: ProductMaterial) -> dict[str, Any]:
    return {
        "id": material.id,
        "title": material.title,
        "description": material.description,
        "price": float(material.price),
        "stock": material.stock,
        "original_price": float(material.original_price) if material.original_price is not None else None,
        "category": material.category,
        "images": material.images or [],
        "delivery_method": material.delivery_method,
        "postage": float(material.postage or 0),
        "address": material.address,
        "brand": material.brand,
        "condition": material.condition,
        "sku_config": material.sku_config,
    }


class ScheduledPublishService:
    """创建、控制、认领和执行按账号隔离的发布任务。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        owner_id: int,
        account_id: str,
        material_id: int,
        scheduled_at: datetime,
        idempotency_key: str | None = None,
        max_attempts: int = 3,
    ) -> ScheduledPublishTask:
        account = await self._get_account(owner_id, account_id)
        if not account:
            raise ValueError("账号不存在或无权使用")
        if str(account.status or "").lower() in {"inactive", "disabled", "suspended", "deleted"}:
            raise ValueError("账号未启用")
        material = await self._get_material(owner_id, material_id)
        if not material:
            raise ValueError("素材不存在或无权使用")
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        key = (idempotency_key or f"{owner_id}:{account_id}:{material_id}:{scheduled_at.isoformat()}").strip()
        if not key:
            raise ValueError("幂等键不能为空")
        existing = await self.session.scalar(
            select(ScheduledPublishTask).where(
                ScheduledPublishTask.owner_id == owner_id,
                ScheduledPublishTask.idempotency_key == key,
            )
        )
        if existing:
            return existing

        task = ScheduledPublishTask(
            owner_id=owner_id,
            account_id=account_id,
            material_id=material_id,
            scheduled_at=scheduled_at,
            status=TASK_PENDING,
            max_attempts=max(1, min(int(max_attempts), 10)),
            idempotency_key=key,
            payload_json=_material_payload(material),
        )
        self.session.add(task)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            existing = await self.session.scalar(
                select(ScheduledPublishTask).where(
                    ScheduledPublishTask.owner_id == owner_id,
                    ScheduledPublishTask.idempotency_key == key,
                )
            )
            if existing:
                return existing
            raise
        await self.session.refresh(task)
        return task

    async def list(self, owner_id: int | None, *, status: str | None = None) -> list[ScheduledPublishTask]:
        conditions = []
        if owner_id is not None:
            conditions.append(ScheduledPublishTask.owner_id == owner_id)
        if status:
            conditions.append(ScheduledPublishTask.status == status)
        result = await self.session.execute(
            select(ScheduledPublishTask)
            .where(*conditions)
            .order_by(ScheduledPublishTask.scheduled_at.asc(), ScheduledPublishTask.id.asc())
        )
        return list(result.scalars().all())

    async def pause(self, owner_id: int, task_id: int) -> ScheduledPublishTask | None:
        return await self._set_status(owner_id, task_id, {TASK_PENDING}, TASK_PAUSED)

    async def cancel(self, owner_id: int, task_id: int) -> ScheduledPublishTask | None:
        return await self._set_status(owner_id, task_id, {TASK_PENDING, TASK_PAUSED, TASK_FAILED, TASK_MANUAL_REQUIRED}, TASK_CANCELLED)

    async def retry(self, owner_id: int, task_id: int) -> ScheduledPublishTask | None:
        task = await self._get_task(owner_id, task_id)
        if (
            not task
            or task.status not in {TASK_FAILED, TASK_PAUSED}
            or task.attempt_count >= task.max_attempts
        ):
            return None
        task.status = TASK_PENDING
        task.next_retry_at = None
        task.last_error = None
        await self.session.commit()
        await self.session.refresh(task)
        return task

    async def recover_interrupted(self) -> int:
        tasks = await self.session.scalars(
            select(ScheduledPublishTask).where(ScheduledPublishTask.status == TASK_RUNNING)
        )
        recovered = 0
        for task in tasks:
            publish_log = await self.session.get(PublishLog, task.publish_log_id) if task.publish_log_id else None
            if (publish_log and publish_log.user_id == task.owner_id
                    and publish_log.account_id == task.account_id
                    and publish_log.status == "success" and publish_log.item_id):
                task.status = TASK_SUCCESS
                task.last_error = None
            else:
                task.status = TASK_MANUAL_REQUIRED
                task.last_error = "发布被中断，请先核对闲鱼商品，避免重复发布"
            task.completed_at = _utc_now()
            recovered += 1
        await self.session.commit()
        return recovered

    async def execute_due(self, *, limit: int = 20) -> list[dict[str, Any]]:
        now = _utc_now()
        due = await self.session.execute(
            select(ScheduledPublishTask)
            .where(
                or_(
                    and_(
                        ScheduledPublishTask.status == TASK_PENDING,
                        ScheduledPublishTask.scheduled_at <= now,
                        or_(
                            ScheduledPublishTask.next_retry_at.is_(None),
                            ScheduledPublishTask.next_retry_at <= now,
                        ),
                    ),
                )
            )
            .order_by(ScheduledPublishTask.scheduled_at.asc(), ScheduledPublishTask.id.asc())
            .limit(limit)
        )
        results = []
        for candidate in due.scalars().all():
            claimed = await self._claim(candidate.id, now)
            if not claimed:
                continue
            results.append(await self._execute_claimed(candidate.id))
        return results

    async def _execute_claimed(self, task_id: int) -> dict[str, Any]:
        task = await self.session.get(ScheduledPublishTask, task_id)
        if not task:
            return {"task_id": task_id, "success": False, "message": "任务不存在"}
        payload = dict(task.payload_json or {})
        try:
            from common.services.publish_execution_service import execute_single_publish

            result = await execute_single_publish(
                session=self.session,
                user_id=task.owner_id,
                account_id=task.account_id,
                item_data=payload,
            )
            task.publish_log_id = result.get("log_id")
            if result.get("success"):
                task.status = TASK_SUCCESS
                task.last_error = None
            elif result.get("manual_publish_required"):
                task.status = TASK_MANUAL_REQUIRED
                task.last_error = str(result.get("message") or "等待人工完成发布")[:2000]
            else:
                task.status = TASK_FAILED
                task.last_error = str(result.get("message") or "发布失败")[:2000]
            task.completed_at = _utc_now()
            await self.session.commit()
            return {"task_id": task.id, **result, "status": task.status}
        except Exception as exc:
            task.status = TASK_FAILED
            task.last_error = str(exc)[:2000]
            task.completed_at = _utc_now()
            await self.session.commit()
            return {"task_id": task.id, "success": False, "message": str(exc), "status": task.status}

    async def _claim(self, task_id: int, now: datetime) -> bool:
        result = await self.session.execute(
            update(ScheduledPublishTask)
            .where(
                ScheduledPublishTask.id == task_id,
                ScheduledPublishTask.status == TASK_PENDING,
            )
            .values(
                status=TASK_RUNNING,
                attempt_count=ScheduledPublishTask.attempt_count + 1,
                started_at=now,
                last_error=None,
            )
        )
        await self.session.commit()
        return bool(result.rowcount)

    async def _set_status(
        self,
        owner_id: int,
        task_id: int,
        allowed: set[str],
        target: str,
    ) -> ScheduledPublishTask | None:
        task = await self._get_task(owner_id, task_id)
        if not task or task.status not in allowed:
            return None
        task.status = target
        if target == TASK_CANCELLED:
            task.completed_at = _utc_now()
        await self.session.commit()
        await self.session.refresh(task)
        return task

    async def _get_task(self, owner_id: int, task_id: int) -> ScheduledPublishTask | None:
        return await self.session.scalar(
            select(ScheduledPublishTask).where(
                ScheduledPublishTask.id == task_id,
                ScheduledPublishTask.owner_id == owner_id,
            )
        )

    async def _get_account(self, owner_id: int, account_id: str) -> XYAccount | None:
        return await self.session.scalar(
            select(XYAccount).where(
                XYAccount.owner_id == owner_id,
                XYAccount.account_id == account_id,
            )
        )

    async def _get_material(self, owner_id: int, material_id: int) -> ProductMaterial | None:
        return await self.session.scalar(
            select(ProductMaterial).where(
                ProductMaterial.user_id == owner_id,
                ProductMaterial.id == material_id,
            )
        )


def serialize_scheduled_publish_task(task: ScheduledPublishTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "owner_id": task.owner_id,
        "account_id": task.account_id,
        "material_id": task.material_id,
        "scheduled_at": task.scheduled_at.isoformat() if task.scheduled_at else None,
        "next_retry_at": task.next_retry_at.isoformat() if task.next_retry_at else None,
        "status": task.status,
        "attempt_count": task.attempt_count,
        "max_attempts": task.max_attempts,
        "idempotency_key": task.idempotency_key,
        "publish_log_id": task.publish_log_id,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "last_error": task.last_error,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
    }
