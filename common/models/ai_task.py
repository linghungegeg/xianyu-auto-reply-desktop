"""
统一 AI 任务状态模型

记录 AI 任务的所有权、提供商选择、结果以及后续扣费和通知状态。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base


class AITask(Base):
    """统一 AI 任务状态表"""

    __tablename__ = "xy_ai_tasks"
    __table_args__ = (
        Index("idx_ai_tasks_state", "state"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, comment="任务ID")
    owner_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="所属用户ID")
    task_type: Mapped[str] = mapped_column(String(64), nullable=False, comment="任务类型")
    state: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="任务状态：pending/primary/fallback/success/failed",
    )
    primary_provider: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="主提供商")
    fallback_provider: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="兜底提供商")
    active_provider: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="当前提供商")
    result_text: Mapped[str | None] = mapped_column(Text, nullable=True, comment="任务结果")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="错误信息")
    charge_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="扣费状态",
    )
    notification_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="通知状态",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="创建时间",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )
