"""统一 AI 任务状态与主备切换。"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.db.redis_client import distributed_lock
from common.models.ai_task import AITask
from common.models.fund_flow import FundFlow
from common.models.user_setting import UserSetting

AI_TASK_STATES = {"pending", "primary", "fallback", "success", "failed"}
BALANCE_KEY = "balance"


class AITaskService:
    """在现有 MySQL、Redis 链路上提供单任务幂等状态变更。"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_task(
        self,
        owner_id: int,
        task_type: str,
        primary_provider: str,
        fallback_provider: str | None = None,
        task_id: str | None = None,
    ) -> AITask:
        if task_id:
            existing = await self.get_task(task_id)
            if existing:
                if int(existing.owner_id) != int(owner_id) or existing.task_type != task_type:
                    raise ValueError("AI任务幂等键已被其他任务占用")
                return existing

        task = AITask(
            id=task_id or uuid4().hex,
            owner_id=owner_id,
            task_type=task_type,
            state="pending",
            primary_provider=primary_provider,
            fallback_provider=fallback_provider,
        )
        self.session.add(task)
        await self.session.commit()
        await self.session.refresh(task)
        return task

    async def get_task(self, task_id: str) -> AITask | None:
        result = await self.session.execute(select(AITask).where(AITask.id == task_id))
        return result.scalars().first()

    async def charge_task_once(
        self,
        task_id: str,
        *,
        owner_id: int,
        amount: str | Decimal,
        business_type: str,
        before_commit: Callable[[], Awaitable[None]] | None = None,
    ) -> dict[str, str | bool]:
        """按 AI 任务 ID 幂等扣费，余额和流水保持同一事务。"""
        try:
            charge_amount = Decimal(str(amount or "0"))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("AI生成单价配置有误") from exc
        if charge_amount < 0:
            raise ValueError("AI生成单价不能为负数")

        async with distributed_lock(f"ai_task_charge:{task_id}", expire=180, blocking=True, timeout=8) as lock:
            if not lock.is_locked:
                raise RuntimeError(f"AI任务扣费正在执行: {task_id}")

            task_stmt = select(AITask).where(AITask.id == task_id).with_for_update()
            task = (await self.session.execute(task_stmt)).scalars().first()
            if task is None:
                raise ValueError(f"AI任务不存在: {task_id}")
            if int(task.owner_id) != int(owner_id):
                raise ValueError("AI任务归属不匹配")
            if task.charge_status == "charged":
                if before_commit is not None:
                    try:
                        await before_commit()
                    except Exception:
                        await self.session.rollback()
                        raise
                    await self.session.commit()
                return {"charged": False, "status": "charged"}
            if task.charge_status == "skipped":
                return {"charged": False, "status": "skipped"}
            if task.state not in {"primary", "fallback", "success"}:
                raise ValueError(f"AI任务当前状态不可扣费: {task.state}")
            if charge_amount == 0:
                task.charge_status = "skipped"
                if before_commit is not None:
                    try:
                        await before_commit()
                    except Exception:
                        await self.session.rollback()
                        raise
                await self.session.commit()
                return {"charged": False, "status": "skipped"}

            balance_stmt = select(UserSetting).where(
                UserSetting.user_id == owner_id,
                UserSetting.key == BALANCE_KEY,
            ).with_for_update()
            balance_setting = (await self.session.execute(balance_stmt)).scalar_one_or_none()
            try:
                balance_before = Decimal(balance_setting.value or "0") if balance_setting else Decimal("0")
            except (InvalidOperation, ValueError) as exc:
                task.charge_status = "failed"
                await self.session.commit()
                raise RuntimeError("用户余额数据异常，请联系管理员处理") from exc

            if balance_before < charge_amount:
                task.charge_status = "failed"
                await self.session.commit()
                raise RuntimeError(f"余额不足，AI生成需 ¥{charge_amount:.2f}，当前余额 ¥{balance_before:.2f}")

            balance_after = balance_before - charge_amount
            if balance_setting:
                balance_setting.value = str(balance_after)
            else:
                balance_setting = UserSetting(
                    user_id=owner_id,
                    key=BALANCE_KEY,
                    value=str(balance_after),
                    description="用户余额",
                )
                self.session.add(balance_setting)

            self.session.add(
                FundFlow(
                    user_id=owner_id,
                    type="expense",
                    amount=str(charge_amount),
                    balance_before=str(balance_before),
                    balance_after=str(balance_after),
                    description=f"AI生成扣费（{business_type}，任务: {task_id}）",
                )
            )
            task.charge_status = "charged"
            if before_commit is not None:
                try:
                    await before_commit()
                except Exception:
                    await self.session.rollback()
                    raise
            await self.session.commit()
            return {"charged": True, "status": "charged"}

    async def _transition(
        self,
        task_id: str,
        expected_states: set[str],
        next_state: str,
        *,
        provider: str | None = None,
        result_text: str | None = None,
        error_message: str | None = None,
    ) -> AITask:
        if next_state not in AI_TASK_STATES:
            raise ValueError(f"不支持的AI任务状态: {next_state}")

        result = await self.session.execute(
            select(AITask).where(AITask.id == task_id).with_for_update()
        )
        task = result.scalars().first()
        if task is None:
            raise ValueError(f"AI任务不存在: {task_id}")
        if task.state not in expected_states:
            raise ValueError(
                f"AI任务状态不允许转换: task_id={task_id}, state={task.state}, next={next_state}"
            )

        task.state = next_state
        if provider:
            task.active_provider = provider
        if result_text is not None:
            task.result_text = result_text
        if error_message is not None:
            task.error_message = error_message[:2000]
        await self.session.commit()
        await self.session.refresh(task)
        return task

    async def transition_task(
        self,
        task_id: str,
        expected_states: set[str],
        next_state: str,
        *,
        provider: str | None = None,
        result_text: str | None = None,
        error_message: str | None = None,
    ) -> AITask:
        return await self._transition(
            task_id,
            expected_states,
            next_state,
            provider=provider,
            result_text=result_text,
            error_message=error_message,
        )

    async def run_with_fallback(
        self,
        task_id: str,
        primary_provider: str,
        primary_call: Callable[[], Awaitable[str]],
        fallback_provider: str | None = None,
        fallback_call: Callable[[], Awaitable[str]] | None = None,
        on_success: Callable[[str], Awaitable[None]] | None = None,
        result_text_transform: Callable[[str], str] | None = None,
    ) -> str:
        """顺序执行主备通道，备用通道始终复用原任务 ID。"""
        async with distributed_lock(f"ai_task:{task_id}", expire=180, blocking=False) as lock:
            if not lock.is_locked:
                raise RuntimeError(f"AI任务正在执行: {task_id}")

            task = await self.get_task(task_id)
            if task is None:
                raise ValueError(f"AI任务不存在: {task_id}")
            if task.state == "success":
                return task.result_text or ""
            if task.state == "failed":
                raise RuntimeError(task.error_message or "AI任务已失败")

            if task.state == "pending":
                await self._transition(task_id, {"pending"}, "primary", provider=primary_provider)
            elif task.state not in {"primary", "fallback"}:
                raise ValueError(f"AI任务状态不可恢复: {task.state}")
            try:
                result = await primary_call()
                if not result:
                    raise RuntimeError("AI返回空内容")
            except Exception as primary_error:
                if not fallback_provider or fallback_call is None:
                    await self._transition(
                        task_id,
                        {"primary"},
                        "failed",
                        error_message=str(primary_error) or type(primary_error).__name__,
                    )
                    raise

                await self._transition(task_id, {"primary"}, "fallback", provider=fallback_provider)
                try:
                    result = await fallback_call()
                    if not result:
                        raise RuntimeError("AI返回空内容")
                except Exception as fallback_error:
                    await self._transition(
                        task_id,
                        {"fallback"},
                        "failed",
                        error_message=str(fallback_error) or type(fallback_error).__name__,
                    )
                    raise

            if on_success is not None:
                try:
                    await on_success(result)
                except Exception as success_error:
                    await self.session.rollback()
                    await self._transition(
                        task_id,
                        {"primary", "fallback"},
                        "failed",
                        error_message=str(success_error) or type(success_error).__name__,
                    )
                    raise

            await self._transition(
                task_id,
                {"primary", "fallback"},
                "success",
                result_text=result_text_transform(result) if result_text_transform else result,
            )
            return result
