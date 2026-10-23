"""
闲鱼监控采集服务

功能：
1. 按监控类型构造采集请求（关键词上新/关键词降价/指定卖家/选品分析）
2. 通过 Electron 内置浏览器桥接调用闲鱼搜索接口（请求从真实登录页面发出）
3. 解析结果、按 item_id 去重入库、记录价格变化
4. 按任务规则标记命中结果（未命中的商品同样入库，便于回看与分析）

设计说明：
- 采集动作必须走内置浏览器（common.services.electron_account_context），
  不再用 Python 直接带 Cookie 发 HTTP，避免账号风控暴露。
- 同一账号的浏览器窗口只有一个，故同一账号的采集必须串行；不同账号可并行。
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.models.monitor_item import MonitorItem
from common.models.monitor_log import MonitorLog
from common.models.monitor_price_history import MonitorPriceHistory
from common.models.monitor_task import (
    MONITOR_TYPE_KEYWORD_NEW,
    MONITOR_TYPE_KEYWORD_PRICE,
    MONITOR_TYPE_SELLER,
    MONITOR_TYPE_SORT,
    MONITOR_TYPES,
)
from common.models.xy_account import XYAccount
from common.services.electron_account_context import (
    AccountBrowserContextError,
    get_electron_account_context,
)
from common.services.monitor_parser import parse_search_items
from common.utils.price_utils import parse_price_decimal
from common.utils.time_utils import get_beijing_now_naive

# 单次搜索的桥接超时（秒）
_SEARCH_TIMEOUT = 30.0
# 采集页码与每页条数的桥接上限（electron/main.cjs 硬限制）
_MAX_PAGES = 20
_MAX_PAGE_SIZE = 100
# 标签字段入库长度上限（与表定义一致）
_TAGS_MAX_LEN = 500


class MonitorCollectError(RuntimeError):
    """采集失败（账号不可用、验证拦截、接口报错等）。"""


def _normalize_time_text(value: Optional[str]) -> Optional[str]:
    """把 HH:MM 或 HH:MM:SS 归一化成 HH:MM，非法值返回 None。"""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) < 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def _task_field(task: Any, name: str) -> Any:
    """从任务对象或字典快照里取字段（调度器传字典，采集服务传 ORM 对象）。"""
    if isinstance(task, dict):
        return task.get(name)
    return getattr(task, name, None)


def is_within_active_hours(task: Any, now: datetime) -> bool:
    """判断当前时间是否落在任务的生效时段内。

    未配置时段视为不限。跨天时段（如 22:00-06:00）按跨午夜处理。
    入参可以是 ORM 任务对象，也可以是字段字典快照。
    """
    start = _normalize_time_text(_task_field(task, "active_hours_start"))
    end = _normalize_time_text(_task_field(task, "active_hours_end"))
    if not start or not end:
        return True
    if start == end:
        return True
    current = now.strftime("%H:%M")
    if start < end:
        return start <= current <= end
    # 跨午夜：22:00-06:00
    return current >= start or current <= end


def evaluate_match(task: Any, item: dict[str, Any]) -> tuple[bool, Optional[str]]:
    """按任务规则判断商品是否命中，返回 (是否命中, 说明)。

    未命中的商品同样会入库，这里只决定 ``is_matched`` 标记与原因。
    """
    reasons: list[str] = []

    price_value = item.get("price_value")
    price_min = getattr(task, "price_min", None)
    price_max = getattr(task, "price_max", None)
    if price_min is not None or price_max is not None:
        if price_value is None:
            return False, "价格无法解析"
        if price_min is not None and price_value < price_min:
            return False, f"价格 {price_value} 低于下限 {price_min}"
        if price_max is not None and price_value > price_max:
            return False, f"价格 {price_value} 高于上限 {price_max}"

    region = (getattr(task, "region", None) or "").strip()
    if region:
        area = str(item.get("area") or "")
        if region not in area:
            return False, f"地区「{area or '未知'}」不含「{region}」"

    min_want = getattr(task, "min_want_count", None)
    if min_want:
        want = item.get("want_count")
        if want is None:
            # 闲鱼部分商品不展示想要数。数据缺失时放行而不是排除：
            # 想要数只是热度参考，不该因为拿不到它就漏掉价格合适的商品。
            reasons.append("想要数缺失（已放行）")
        elif want < int(min_want):
            return False, f"想要数 {want} 低于门槛 {min_want}"

    title = str(item.get("title") or "")
    include_keywords = getattr(task, "include_keywords", None) or []
    if include_keywords:
        hit = [word for word in include_keywords if word and word in title]
        if not hit:
            return False, f"标题不含任一必需关键词：{'、'.join(str(w) for w in include_keywords)}"
        reasons.append(f"命中关键词：{'、'.join(hit)}")

    exclude_keywords = getattr(task, "exclude_keywords", None) or []
    for word in exclude_keywords:
        if word and word in title:
            return False, f"标题含排除词「{word}」"

    if getattr(task, "only_price_drop", False) and not item.get("is_price_drop"):
        return False, "无降价标记"

    if not reasons:
        reasons.append("符合全部筛选条件")
    return True, "；".join(reasons)


class MonitorCollector:
    """监控采集器：负责单任务的单轮采集与入库。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def resolve_account_id(self, task: Any, account_id: str | None = None) -> Optional[str]:
        """选择本次采集使用的账号。

        优先使用任务指定的账号（按列表顺序取第一个可用账号）；
        未指定时取该用户任一可用账号。返回闲鱼账号ID（account_id 字段）。
        """
        configured = getattr(task, "account_ids", None) or []
        if account_id:
            if configured and account_id not in [str(value) for value in configured]:
                return None
            configured = [account_id]
        owner_id = getattr(task, "owner_id", None)

        stmt = select(XYAccount).where(XYAccount.status == "active")
        if owner_id is not None:
            stmt = stmt.where(XYAccount.owner_id == owner_id)
        if configured:
            stmt = stmt.where(XYAccount.account_id.in_([str(a) for a in configured]))
        result = await self._session.execute(stmt.order_by(XYAccount.id))
        accounts = list(result.scalars().all())
        if not accounts:
            return None

        if configured:
            # 按任务配置顺序挑选，保证多账号场景下结果可预期
            order = {str(a): index for index, a in enumerate(configured)}
            accounts.sort(key=lambda acc: order.get(str(acc.account_id), len(order)))
        return str(accounts[0].account_id)

    async def fetch(self, task: Any, account_id: str) -> list[dict[str, Any]]:
        """按任务类型采集并解析商品列表。"""
        monitor_type = getattr(task, "monitor_type", MONITOR_TYPE_KEYWORD_NEW)
        if monitor_type not in MONITOR_TYPES:
            raise MonitorCollectError(f"未知的监控类型：{monitor_type}")

        keyword = (getattr(task, "keyword", None) or "").strip()
        seller_id = (getattr(task, "seller_id", None) or "").strip()
        if monitor_type in (MONITOR_TYPE_KEYWORD_NEW, MONITOR_TYPE_KEYWORD_PRICE):
            if not keyword:
                raise MonitorCollectError("关键词监控未配置搜索关键词")
        elif monitor_type == MONITOR_TYPE_SELLER:
            # 指定卖家监控复用关键词搜索：以卖家昵称/ID 作为检索词，再按 seller_id 过滤
            keyword = keyword or seller_id
            if not keyword:
                raise MonitorCollectError("指定卖家监控未配置卖家信息")

        pages = max(1, min(int(getattr(task, "collect_pages", 1) or 1), _MAX_PAGES))
        page_size = max(1, min(int(getattr(task, "page_size", 30) or 30), _MAX_PAGE_SIZE))
        sort_field, sort_value = MONITOR_TYPE_SORT.get(monitor_type, ("create", "desc"))

        context = get_electron_account_context()
        if not context.available:
            raise MonitorCollectError("内置浏览器上下文未就绪（请确认客户端正在运行）")

        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for page in range(1, pages + 1):
            try:
                result = await context.search_items(
                    account_id,
                    keyword,
                    page=page,
                    page_size=page_size,
                    timeout=_SEARCH_TIMEOUT,
                )
            except AccountBrowserContextError as exc:
                raise MonitorCollectError(f"内置浏览器搜索失败：{exc}") from exc

            if result.get("captcha"):
                raise MonitorCollectError("搜索被验证码拦截，请在客户端完成验证后重试")

            if not result.get("search_response_captured"):
                message = result.get("message") or "搜索接口未返回数据"
                raise MonitorCollectError(str(message))

            for parsed in parse_search_items(result.get("items")):
                if parsed["item_id"] in seen_ids:
                    continue
                seen_ids.add(parsed["item_id"])
                collected.append(parsed)

            if not result.get("has_next_page"):
                break

        # 指定卖家监控：只保留该卖家的商品
        if monitor_type == MONITOR_TYPE_SELLER and seller_id:
            collected = [
                item for item in collected
                if str(item.get("seller_id") or "") == seller_id
                or str(item.get("seller_user_id") or "") == seller_id
            ]

        logger.info(
            f"【监控采集】任务={getattr(task, 'name', '')} 类型={monitor_type} "
            f"关键词={keyword} 账号={account_id} 采到 {len(collected)} 条"
        )
        return collected

    async def persist(
        self, task: Any, account_id: str, items: list[dict[str, Any]], *, trigger_type: str = "auto",
    ) -> dict[str, int]:
        """把采集结果入库（去重更新 + 价格历史 + 规则标记），返回统计。"""
        now = get_beijing_now_naive()
        new_count = updated_count = matched_count = price_changed = 0

        existing_stmt = select(MonitorItem).where(
            MonitorItem.monitor_task_id == task.id,
            MonitorItem.item_id.in_([item["item_id"] for item in items]),
        )
        existing_result = await self._session.execute(existing_stmt)
        existing_map = {row.item_id: row for row in existing_result.scalars().all()}

        for item in items:
            price_value = parse_price_decimal(item.get("price_text"))
            matched, reason = evaluate_match(task, {**item, "price_value": price_value})
            tags = item.get("tags") or []
            tags_text = ",".join(tags)[:_TAGS_MAX_LEN] or None

            row = existing_map.get(item["item_id"])
            if row is None:
                row = MonitorItem(
                    owner_id=getattr(task, "owner_id", None),
                    monitor_task_id=task.id,
                    monitor_type=getattr(task, "monitor_type", MONITOR_TYPE_KEYWORD_NEW),
                    item_id=item["item_id"],
                    title=(item.get("title") or None),
                    price_text=item.get("price_text"),
                    price_value=price_value,
                    ori_price_text=item.get("ori_price_text"),
                    area=item.get("area"),
                    pic_url=item.get("pic_url"),
                    target_url=item.get("target_url"),
                    seller_id=item.get("seller_id"),
                    seller_nick=item.get("seller_nick"),
                    want_count=item.get("want_count"),
                    tags=tags_text,
                    is_price_drop=bool(item.get("is_price_drop")),
                    is_matched=matched,
                    match_reason=reason,
                    collected_at=now,
                    last_seen_at=now,
                    seen_count=1,
                    raw_json=item.get("raw") or None,
                )
                self._session.add(row)
                existing_map[item["item_id"]] = row
                new_count += 1
                # 新商品记录一条初始价格快照，供后续比价
                if price_value is not None:
                    self._session.add(MonitorPriceHistory(
                        owner_id=getattr(task, "owner_id", None),
                        monitor_task_id=task.id,
                        item_id=item["item_id"],
                        price_value=price_value,
                        price_text=item.get("price_text"),
                        recorded_at=now,
                    ))
            else:
                if row.price_value is not None and price_value is not None and row.price_value != price_value:
                    change_amount = price_value - row.price_value
                    change_percent = None
                    if row.price_value != 0:
                        change_percent = (change_amount / row.price_value * Decimal("100")).quantize(Decimal("0.01"))
                    self._session.add(MonitorPriceHistory(
                        owner_id=row.owner_id,
                        monitor_task_id=task.id,
                        monitor_item_id=row.id,
                        item_id=row.item_id,
                        price_value=price_value,
                        price_text=item.get("price_text"),
                        prev_price_value=row.price_value,
                        change_amount=change_amount,
                        change_percent=change_percent,
                        recorded_at=now,
                    ))
                    price_changed += 1

                row.price_text = item.get("price_text")
                row.price_value = price_value if price_value is not None else row.price_value
                row.ori_price_text = item.get("ori_price_text") or row.ori_price_text
                row.title = item.get("title") or row.title
                row.area = item.get("area") or row.area
                row.pic_url = item.get("pic_url") or row.pic_url
                row.target_url = item.get("target_url") or row.target_url
                row.seller_id = item.get("seller_id") or row.seller_id
                row.seller_nick = item.get("seller_nick") or row.seller_nick
                row.want_count = item.get("want_count") if item.get("want_count") is not None else row.want_count
                row.tags = tags_text or row.tags
                row.is_price_drop = bool(item.get("is_price_drop"))
                row.is_matched = matched
                row.match_reason = reason
                row.last_seen_at = now
                row.seen_count = (row.seen_count or 0) + 1
                updated_count += 1

            if matched:
                matched_count += 1

        # 同批内可能存在同一 item 被更新两次的情况，flush 前先同步一次避免唯一键冲突
        await self._session.flush()

        stats = {
            "fetched_count": len(items),
            "new_count": new_count,
            "updated_count": updated_count,
            "matched_count": matched_count,
            "price_changed_count": price_changed,
        }
        # 日志由 run_once 统一写入（带上耗时与最终状态），此处不重复写
        return stats

    async def write_log(
        self,
        task: Any,
        account_id: Optional[str],
        stats: dict[str, int],
        *,
        trigger_type: str = "auto",
        status: str = "success",
        error_message: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> None:
        """写入一条执行日志。"""
        self._session.add(MonitorLog(
            owner_id=getattr(task, "owner_id", None),
            monitor_task_id=task.id,
            task_name=getattr(task, "name", None),
            status=status,
            trigger_type=trigger_type,
            account_id=account_id,
            fetched_count=stats.get("fetched_count", 0),
            new_count=stats.get("new_count", 0),
            updated_count=stats.get("updated_count", 0),
            matched_count=stats.get("matched_count", 0),
            price_changed_count=stats.get("price_changed_count", 0),
            duration_ms=duration_ms,
            error_message=error_message,
        ))

    async def run_once(self, task: Any, *, trigger_type: str = "auto", account_id: str | None = None) -> dict[str, Any]:
        """执行单轮采集：选账号 -> 采集 -> 入库。异常统一转成失败日志。"""
        started = datetime.now()
        try:
            account_id = await self.resolve_account_id(task, account_id)
            if not account_id:
                await self.write_log(
                    task, None, {}, trigger_type=trigger_type, status="failed",
                    error_message="没有可用的闲鱼账号（账号未启用或已删除）",
                )
                await self._session.commit()
                return {"success": False, "message": "没有可用的闲鱼账号"}

            items = await self.fetch(task, account_id)
            stats = await self.persist(task, account_id, items, trigger_type=trigger_type)
            duration_ms = int((datetime.now() - started).total_seconds() * 1000)
            await self.write_log(
                task, account_id, stats, trigger_type=trigger_type,
                status="success", duration_ms=duration_ms,
            )
            await self._session.commit()
            return {"success": True, "message": "采集完成", **stats}
        except MonitorCollectError as exc:
            duration_ms = int((datetime.now() - started).total_seconds() * 1000)
            await self._session.rollback()
            await self.write_log(
                task, account_id, {}, trigger_type=trigger_type, status="failed",
                error_message=str(exc), duration_ms=duration_ms,
            )
            await self._session.commit()
            logger.warning(f"【监控采集】任务 {getattr(task, 'name', '')} 失败：{exc}")
            return {"success": False, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001
            duration_ms = int((datetime.now() - started).total_seconds() * 1000)
            await self._session.rollback()
            await self.write_log(
                task, account_id, {}, trigger_type=trigger_type, status="failed",
                error_message=f"采集异常：{exc}", duration_ms=duration_ms,
            )
            await self._session.commit()
            logger.exception(f"【监控采集】任务 {getattr(task, 'name', '')} 异常")
            return {"success": False, "message": f"采集异常：{exc}"}
