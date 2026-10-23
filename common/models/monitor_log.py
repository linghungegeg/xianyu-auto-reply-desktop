"""
监控执行日志模型

功能：
1. 定义执行日志表结构（xy_monitor_logs）
2. 每次任务执行记录采集/新增/更新/命中数量与耗时
3. 记录失败原因（账号不可用、验证拦截、接口报错等），便于排查
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base, TimestampMixin


class MonitorLog(TimestampMixin, Base):
    """监控执行日志表"""

    __tablename__ = "xy_monitor_logs"
    __table_args__ = (
        Index("idx_ml_owner_created", "owner_id", "created_at"),
        Index("idx_ml_task_created", "monitor_task_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="归属用户ID")
    monitor_task_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="所属监控任务ID")
    task_name: Mapped[str | None] = mapped_column(String(120), comment="任务名称快照（任务删除后日志仍可读）")

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="success", server_default="success",
        comment="执行结果：success-成功，partial-部分成功，failed-失败，skipped-跳过",
    )
    trigger_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default="auto", server_default="auto", comment="触发方式：auto-定时，manual-手动",
    )

    account_id: Mapped[str | None] = mapped_column(String(80), comment="本次执行使用的闲鱼账号ID")
    fetched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="采集到的商品条数")
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="新增商品数")
    updated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="更新商品数")
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="命中规则商品数")
    price_changed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="价格变化商品数")

    duration_ms: Mapped[int | None] = mapped_column(Integer, comment="耗时（毫秒）")
    error_message: Mapped[str | None] = mapped_column(Text, comment="失败原因")
