"""
官方推荐模型

功能：
1. 推荐位（xy_official_recommendations）—— 客户端展示为筛选标签，可增删改
2. 推荐商品快照（xy_official_recommendation_items）—— 含完整商品数据，随同步保持最新
3. 推荐来源账号（xy_official_recommendation_sources）—— 后台填账号，该账号全部商品自动进推荐
4. 联系方式（xy_official_recommendation_contacts）—— 按用户配置，卡片上直接展示

设计要点：
- 商品数据以**快照**存储：客户端上报一次，之后由同步持续刷新，避免每次拉取都去
  请求闲鱼（慢且触发风控）。
- 来源区分 `account`（指定账号，自动进推荐）与 `item`（指定商品，需审核）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from common.db.base_class import Base


class OfficialRecommendation(Base):
    """推荐位（客户端展示为筛选标签）"""

    __tablename__ = "xy_official_recommendations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="推荐位ID")
    name: Mapped[str] = mapped_column(String(100), nullable=False, comment="推荐位名称")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序，越大越前")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(), comment="更新时间"
    )


class OfficialRecommendationItem(Base):
    """推荐商品（快照）"""

    __tablename__ = "xy_official_recommendation_items"
    __table_args__ = (
        UniqueConstraint("recommendation_id", "item_id", name="uk_oritem_rec_item"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    recommendation_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True, comment="所属推荐位ID"
    )
    source_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="item", comment="来源类型：account-指定账号，item-指定商品"
    )
    source_account_id: Mapped[str | None] = mapped_column(
        String(80), nullable=True, comment="来源账号ID（source_type=account 时有值）"
    )
    item_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True, comment="闲鱼商品ID")
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="", comment="商品标题")
    price: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="价格（采集原文，如 ¥9.90）")
    description: Mapped[str | None] = mapped_column(Text, nullable=True, comment="商品描述")
    images: Mapped[list | None] = mapped_column(JSON, nullable=True, comment="图片URL列表（闲鱼CDN直链）")
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="商品分类")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", index=True,
        comment="状态：pending-待审核，approved-已上架，rejected-已拒绝",
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序，越大越前")
    # 管理员手动隐藏：上报流程**不得**覆盖它。
    # 否则来源账号的商品每次上报都会把人工隐藏改回 approved，隐藏功能形同虚设。
    hidden_by_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0",
        comment="管理员手动隐藏（上报不覆盖此标记）",
    )
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="快照最后更新时间"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(), comment="更新时间"
    )


class OfficialRecommendationSource(Base):
    """推荐来源账号：该账号的全部商品自动进推荐（免审核）"""

    __tablename__ = "xy_official_recommendation_sources"
    __table_args__ = (
        UniqueConstraint("recommendation_id", "account_id", name="uk_orsrc_rec_account"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    recommendation_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True, comment="所属推荐位ID"
    )
    account_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True, comment="闲鱼账号ID")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), comment="创建时间"
    )


class OfficialRecommendationContact(Base):
    """联系方式：按用户配置，客户端卡片直接展示"""

    __tablename__ = "xy_official_recommendation_contacts"
    __table_args__ = (
        UniqueConstraint("user_id", "recommendation_id", name="uk_orcontact_user_rec"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="目标用户ID")
    recommendation_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment="推荐位ID；NULL=该用户的全局默认联系方式"
    )
    contact: Mapped[str] = mapped_column(String(500), nullable=False, default="", comment="联系方式内容")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="是否启用")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(), comment="更新时间"
    )
