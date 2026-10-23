"""
风控日志处理中状态查询服务。

功能：
1. 按账号判断是否已有处理中的风控任务
2. 查询失败时返回明确原因，由调用方按保守策略跳过重复处理
3. 数据库连接异常时自动重试
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import exists, select, update

from common.db.session import async_session_maker
from common.models.risk_control_log import XYRiskControlLog
from common.utils.time_utils import get_beijing_now_naive


_ACCOUNT_RISK_CONTROL_LOCKS: dict[str, asyncio.Lock] = {}
STALE_PROCESSING_TIMEOUT_SECONDS = 600
STALE_PROCESSING_RESULT = "风控任务处理超时，已自动结束旧的处理中记录"
STALE_PROCESSING_ERROR = "旧风控任务超过处理中保留时间，允许后续任务重新处理"


def get_account_risk_control_lock(account_identifier: str) -> asyncio.Lock:
    """获取进程内账号级风控抢占锁。

    查询处理中状态和创建 processing 日志必须在同一把锁内完成，避免同一
    WebSocket 进程中的两个协程同时通过检查。

    Args:
        account_identifier: 账号业务标识。
    Returns:
        当前进程内该账号共用的异步锁。
    """
    clean_identifier = str(account_identifier or "").strip() or "__empty__"
    lock = _ACCOUNT_RISK_CONTROL_LOCKS.get(clean_identifier)
    if lock is None:
        lock = asyncio.Lock()
        _ACCOUNT_RISK_CONTROL_LOCKS[clean_identifier] = lock
    return lock


@dataclass(frozen=True, slots=True)
class ProcessingRiskControlCheckResult:
    """账号处理中风控日志检查结果。"""

    success: bool
    has_processing: bool
    message: str = ""


async def check_account_processing_risk_control_log(
    account_identifier: str,
    *,
    stale_timeout_seconds: int = STALE_PROCESSING_TIMEOUT_SECONDS,
    max_attempts: int = 3,
    retry_delay_seconds: float = 0.5,
) -> ProcessingRiskControlCheckResult:
    """检查指定账号是否已有处理中的风控日志。

    Args:
        account_identifier: 账号业务标识，对应风控日志 account_identifier。
        stale_timeout_seconds: 处理中日志超过该秒数时自动标记失败。
        max_attempts: 数据库查询最大尝试次数。
        retry_delay_seconds: 相邻重试之间的等待秒数。
    Returns:
        查询成功时返回实际占用状态；查询失败时按保守策略返回占用。
    """
    clean_identifier = str(account_identifier or "").strip()
    if not clean_identifier:
        return ProcessingRiskControlCheckResult(
            False,
            True,
            "账号标识为空，无法检查处理中风控日志",
        )

    attempts = max(1, int(max_attempts))
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            async with async_session_maker() as session:
                stale_seconds = max(1, int(stale_timeout_seconds))
                checked_at = get_beijing_now_naive()
                stale_before = checked_at - timedelta(seconds=stale_seconds)
                stale_result = await session.execute(
                    update(XYRiskControlLog)
                    .where(
                        XYRiskControlLog.account_identifier == clean_identifier,
                        XYRiskControlLog.processing_status == "processing",
                        XYRiskControlLog.created_at < stale_before,
                    )
                    .values(
                        processing_status="failed",
                        processing_result=STALE_PROCESSING_RESULT,
                        error_message=STALE_PROCESSING_ERROR,
                        updated_at=checked_at,
                    )
                )
                stale_count = int(stale_result.rowcount or 0)
                if stale_count:
                    await session.commit()

                has_processing = bool(
                    (
                        await session.execute(
                            select(
                                exists().where(
                                    XYRiskControlLog.account_identifier
                                    == clean_identifier,
                                    XYRiskControlLog.processing_status == "processing",
                                )
                            )
                        )
                    ).scalar()
                )
            if stale_count and not has_processing:
                message = f"已结束{stale_count}条超时风控任务，账号当前没有处理中的风控任务"
            elif stale_count:
                message = f"已结束{stale_count}条超时风控任务，账号仍有处理中的风控任务"
            else:
                message = (
                    "账号已有处理中的风控任务"
                    if has_processing
                    else "账号当前没有处理中的风控任务"
                )
            return ProcessingRiskControlCheckResult(
                True,
                has_processing,
                message,
            )
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < attempts:
                await asyncio.sleep(max(0.0, retry_delay_seconds))

    return ProcessingRiskControlCheckResult(
        False,
        True,
        f"查询处理中风控日志失败，已重试{attempts}次：{last_error}",
    )
