"""
监控采集商品模型

功能：
1. 定义采集商品表结构（xy_monitor_items）
2. 保存从闲鱼搜索/详情接口采集到的商品原始字段
3. 记录规则命中结果、首次/末次采集时间与降价追踪
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, DateTime, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base, TimestampMixin


class MonitorItem(TimestampMixin, Base):
    """监控采集商品表"""

    __tablename__ = "xy_monitor_items"
    __table_args__ = (
        # 同一任务下同一商品只保留一条，重复采集走更新
        UniqueConstraint("monitor_task_id", "item_id", name="uk_mi_task_item"),
        Index("idx_mi_owner_collected", "owner_id", "collected_at"),
        Index("idx_mi_owner_matched", "owner_id", "is_matched"),
        Index("idx_mi_task_collected", "monitor_task_id", "collected_at"),
        Index("idx_mi_owner_price", "owner_id", "price_value"),
        Index("idx_mi_item_id", "item_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="归属用户ID，用于多用户数据隔离")
    monitor_task_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="所属监控任务ID")
    monitor_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="采集时的监控类型（便于分析按来源区分）")

    # 商品标识与内容
    item_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="闲鱼商品ID")
    title: Mapped[str | None] = mapped_column(String(500), comment="商品标题")
    price_text: Mapped[str | None] = mapped_column(String(64), comment="价格原文（如 ¥3、1.2万）")
    price_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), comment="价格数值（解析后，用于区间筛选与排序）")
    ori_price_text: Mapped[str | None] = mapped_column(String(64), comment="原价原文")
    area: Mapped[str | None] = mapped_column(String(120), comment="商品所在地区")
    pic_url: Mapped[str | None] = mapped_column(String(1000), comment="商品主图URL")
    target_url: Mapped[str | None] = mapped_column(String(1000), comment="商品详情页URL")

    # 卖家
    seller_id: Mapped[str | None] = mapped_column(String(120), comment="卖家ID（搜索接口提供的加密ID）")
    seller_user_id: Mapped[str | None] = mapped_column(String(64), comment="卖家真实用户ID（详情接口补全）")
    seller_nick: Mapped[str | None] = mapped_column(String(120), comment="卖家昵称")

    # 互动指标与标签
    want_count: Mapped[int | None] = mapped_column(Integer, comment="想要人数（从标签解析）")
    tags: Mapped[str | None] = mapped_column(String(500), comment="商品标签（逗号分隔，如：4天内降价,累计降价68%）")
    is_price_drop: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否带降价标记",
    )

    # 规则命中
    is_matched: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否命中任务筛选规则（未命中也会入库）",
    )
    match_reason: Mapped[str | None] = mapped_column(String(500), comment="规则命中说明，未命中时记录未通过原因")

    # 采集追踪
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="首次采集时间")
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="最近一次采集到的时间")
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="被采集到的次数")
    raw_json: Mapped[dict | None] = mapped_column(JSON, comment="商品原始数据（保留用于后续解析字段扩展）")
