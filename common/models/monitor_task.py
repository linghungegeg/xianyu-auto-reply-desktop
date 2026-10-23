"""
闲鱼监控任务模型

功能：
1. 定义监控任务表结构（xy_monitor_tasks）
2. 支持四种监控类型：关键词上新、关键词降价、指定卖家、选品分析
3. 支持执行时段、每日次数上限、并发账号选择
4. 支持多用户数据隔离（owner_id）与软删除（is_deleted）
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, DateTime, Index, Integer, JSON, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base, TimestampMixin

# 监控类型
MONITOR_TYPE_KEYWORD_NEW = "keyword_new"      # 关键词上新监控
MONITOR_TYPE_KEYWORD_PRICE = "keyword_price"  # 关键词降价监控
MONITOR_TYPE_SELLER = "seller"                # 指定卖家监控
MONITOR_TYPE_ANALYSIS = "analysis"            # 选品分析

MONITOR_TYPES = (
    MONITOR_TYPE_KEYWORD_NEW,
    MONITOR_TYPE_KEYWORD_PRICE,
    MONITOR_TYPE_SELLER,
    MONITOR_TYPE_ANALYSIS,
)

# 监控类型 -> 闲鱼搜索排序参数（上新按发布时间倒序，降价按降价幅度倒序）
MONITOR_TYPE_SORT = {
    MONITOR_TYPE_KEYWORD_NEW: ("create", "desc"),
    MONITOR_TYPE_KEYWORD_PRICE: ("reduce", "desc"),
    MONITOR_TYPE_SELLER: ("create", "desc"),
    MONITOR_TYPE_ANALYSIS: ("create", "desc"),
}

MONITOR_TYPE_LABELS = {
    MONITOR_TYPE_KEYWORD_NEW: "关键词上新",
    MONITOR_TYPE_KEYWORD_PRICE: "关键词降价",
    MONITOR_TYPE_SELLER: "指定卖家",
    MONITOR_TYPE_ANALYSIS: "选品分析",
}


class MonitorTask(TimestampMixin, Base):
    """闲鱼监控任务表"""

    __tablename__ = "xy_monitor_tasks"
    __table_args__ = (
        Index("idx_mt_owner_enabled", "owner_id", "is_enabled"),
        Index("idx_mt_owner_deleted", "owner_id", "is_deleted"),
        Index("idx_mt_enabled_next", "is_enabled", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键ID")
    owner_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="归属用户ID，用于多用户数据隔离")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="任务名称")
    monitor_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MONITOR_TYPE_KEYWORD_NEW, server_default=MONITOR_TYPE_KEYWORD_NEW,
        comment="监控类型：keyword_new-关键词上新，keyword_price-关键词降价，seller-指定卖家，analysis-选品分析",
    )

    # 采集目标
    keyword: Mapped[str | None] = mapped_column(String(200), comment="搜索关键词（关键词类监控必填）")
    seller_id: Mapped[str | None] = mapped_column(String(64), comment="卖家用户ID（指定卖家监控必填）")
    seller_nick: Mapped[str | None] = mapped_column(String(120), comment="卖家昵称（仅用于展示）")

    # 采集参数
    collect_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="每次采集页数")
    page_size: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30", comment="每页条数")

    # 筛选规则（采集入库后按规则标记 matched，不影响入库）
    price_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), comment="价格下限（NULL=不限）")
    price_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), comment="价格上限（NULL=不限）")
    region: Mapped[str | None] = mapped_column(String(255), comment="地区筛选文本，按商品地区包含匹配（空=不限）")
    min_want_count: Mapped[int | None] = mapped_column(Integer, comment="最小想要数（NULL=不限）")
    include_keywords: Mapped[list | None] = mapped_column(JSON, comment="标题必须包含的关键词列表（命中任意一个即通过，空=不限）")
    exclude_keywords: Mapped[list | None] = mapped_column(JSON, comment="标题排除关键词列表（命中任意一个即排除）")
    only_price_drop: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="仅保留有降价标记的商品",
    )

    # 调度参数
    interval_minutes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=10, server_default="10", comment="执行间隔（分钟）",
    )
    active_hours_start: Mapped[str | None] = mapped_column(
        String(5), default="09:00", server_default="09:00", comment="生效时段开始（HH:MM，空=不限时段）",
    )
    active_hours_end: Mapped[str | None] = mapped_column(
        String(5), default="23:00", server_default="23:00", comment="生效时段结束（HH:MM，空=不限时段）",
    )
    daily_max_runs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0", comment="每日最多执行次数（0=不限，用于风控熔断）",
    )

    # 账号选择：为空表示使用任一可用账号；多账号建议按任务分摊，避免同关键词重复请求
    account_ids: Mapped[list | None] = mapped_column(JSON, comment="指定使用的闲鱼账号ID列表（JSON数组，空=自动选择）")

    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否启用")
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否已删除（软删除）")

    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="最近一次执行时间")
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), comment="下次执行时间")
    today_run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="今日已执行次数")
    today_run_date: Mapped[str | None] = mapped_column(String(10), comment="今日执行次数对应日期（YYYY-MM-DD，跨天自动重置）")

    created_by: Mapped[int | None] = mapped_column(BigInteger, comment="创建人用户ID")
    remark: Mapped[str | None] = mapped_column(String(500), comment="备注")
