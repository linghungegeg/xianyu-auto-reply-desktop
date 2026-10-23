"""
监控商品价格历史模型

功能：
1. 定义价格快照表结构（xy_monitor_price_history）
2. 每次采集到已存在商品且价格变化时写入一条快照
3. 为降价分析与价格趋势提供数据基础
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base, TimestampMixin


class MonitorPriceHistory(TimestampMixin, Base):
    """监控商品价格历史表"""

    __tablename__ = "xy_monitor_price_history"
    __table_args__ = (
        Index("idx_mph_owner_item", "owner_id", "item_id", "recorded_at"),
        Index("idx_mph_task_recorded", "monitor_task_id", "recorded_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="归属用户ID")
    monitor_task_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="所属监控任务ID")
    monitor_item_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="采集商品记录ID")
    item_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="闲鱼商品ID")

    price_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), comment="本次价格数值")
    price_text: Mapped[str | None] = mapped_column(String(64), comment="本次价格原文")
    prev_price_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), comment="上次价格数值")
    change_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), comment="变化金额（负数=降价）")
    change_percent: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), comment="变化百分比（负数=降价）")

    recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="记录时间")
