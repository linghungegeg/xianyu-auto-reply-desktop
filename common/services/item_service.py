"""
商品服务

功能：
1. 商品目录CRUD操作
2. 商品信息更新（标题、价格、描述等）
3. 商品列表查询
4. 批量删除商品
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, Set

from loguru import logger
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from common.db.redis_client import distributed_lock
from common.models.xy_account import XYAccount
from common.models.xy_catalog_item import XYCatalogItem
from common.models.default_reply import DefaultReply
from common.models.card import Card


# 平台明确表示「该商品在闲鱼上不存在」的错误特征。
# 这类结果不是失败：平台上本就没有，删除目标已达成，
# 若仍保留本地记录，这个商品会永远删不掉（用户反复删、每次报「不存在」）。
_ITEM_MISSING_MARKERS = (
    "ITEM_NOT_EXISTED",
    "ITEM_NOT_EXIST",
    "商品不存在",
    "宝贝不存在",
)

# 补抓描述正文时单个商品的详情接口超时（秒）。与商品搬家保持一致。
_DETAIL_TIMEOUT = 20.0

# 补抓描述时两个商品之间的最小间隔（秒）。
# 详情接口是真实闲鱼请求，连续无间隔调用会显著抬高风控风险；
# 与 SKU 回填的限速节奏一致。
_DESCRIPTION_BACKFILL_INTERVAL = 1.0

# 单次同步用于补抓描述的时间预算（秒）。
# 首次同步时全部商品都缺描述，若不加限制会长时间占用同步流程，
# 而同步锁只持有 300 秒（且无续期）——超时会让并发同步写同一批商品。
# 用时间预算而非固定条数：单条详情可能耗时数秒甚至超时，
# 按条数限制在慢网络下仍可能超预算。
_DESCRIPTION_BACKFILL_BUDGET = 60.0


def _is_item_missing_on_platform(message: str) -> bool:
    """判断平台报错是否表示「商品在闲鱼上不存在」（而非真失败）。"""
    text = str(message or "")
    return any(marker in text for marker in _ITEM_MISSING_MARKERS)


class ItemService:
    """Read/write operations for catalog items."""

    def __init__(self, session: AsyncSession):
        self.session = session

    def _resolve_account_fetch_user_id(self, account: XYAccount) -> str:
        from common.utils.xianyu_utils import extract_account_user_id_from_cookie

        cookie_user_id = extract_account_user_id_from_cookie(account.cookie)
        stored_user_id = str(account.unb or "").strip()
        fallback_user_id = str(account.account_id or "").strip()
        resolved_user_id = cookie_user_id or stored_user_id or fallback_user_id

        if cookie_user_id and cookie_user_id != stored_user_id:
            logger.warning(
                f"账号[{account.account_id}]库内unb[{stored_user_id or '-'}]与当前Cookie账号[{cookie_user_id}]不一致，本次同步将按Cookie账号抓取商品"
            )

        return resolved_user_id

    def _collect_valid_item_entries(self, items: list[dict]) -> tuple[list[tuple[str, dict]], int]:
        valid_items = []
        skipped_count = 0
        for item in items:
            item_id = str(item.get("id") or "").strip()
            if not item_id or item_id.startswith("auto_"):
                skipped_count += 1
                continue
            valid_items.append((item_id, item))
        return valid_items, skipped_count

    async def _get_existing_item_map(
        self,
        account: XYAccount,
        item_ids: list[str],
    ) -> dict[str, XYCatalogItem]:
        if not item_ids:
            return {}

        stmt = select(XYCatalogItem).where(
            XYCatalogItem.owner_id == account.owner_id,
            XYCatalogItem.account_pk == account.id,
            XYCatalogItem.item_id.in_(item_ids),
        )
        existing_rows = (await self.session.execute(stmt)).scalars().all()
        return {row.item_id: row for row in existing_rows}

    async def get_existing_item_ids_for_account(
        self,
        account: XYAccount,
        item_ids: list[str],
    ) -> set[str]:
        """返回指定账号本地商品库中实际存在的商品 ID 集合。

        Args:
            account: 已完成用户权限校验的账号对象。
            item_ids: 待校验的商品 ID 列表。
        Returns:
            同时属于该账号且存在于本地商品库的商品 ID 集合。
        """
        return set((await self._get_existing_item_map(account, item_ids)).keys())

    async def list_items(self, owner_id: int | None, account_id: str | None = None) -> list[dict]:
        """获取商品列表
        
        Args:
            owner_id: 用户ID，None表示查询所有用户（管理员）
            account_id: 账号ID（可选）
        """
        stmt = (
            select(XYCatalogItem, XYAccount.account_id)
            .outerjoin(XYAccount, XYCatalogItem.account_pk == XYAccount.id)
            .order_by(XYCatalogItem.created_at.desc())
        )
        stmt = stmt.where(or_(
            XYCatalogItem.metadata_json["listing_visible"].as_boolean().is_(None),
            XYCatalogItem.metadata_json["listing_visible"].as_boolean().is_(True),
        ))
        if owner_id is not None:
            stmt = stmt.where(XYCatalogItem.owner_id == owner_id)
        if account_id:
            stmt = stmt.where(XYAccount.account_id == account_id)
        rows = await self.session.execute(stmt)
        items_data = rows.all()
        
        # 批量查询所有商品的默认回复状态和卡券状态
        default_reply_map = await self._get_default_reply_status_batch(items_data)
        card_set = await self._get_card_status_batch(items_data)
        
        return [self._serialize_item(item, acct_id, default_reply_map.get((acct_id, item.item_id)), item.item_id in card_set) for item, acct_id in items_data]

    async def list_items_paginated(
        self,
        owner_id: int | None,
        account_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
        keyword: str | None = None,
        is_polished: bool | None = None,
        is_multi_spec: bool | None = None,
        multi_quantity_delivery: bool | None = None,
    ) -> tuple[list[dict], int]:
        """获取商品列表（分页），支持多条件筛选
        
        Args:
            owner_id: 用户ID，None表示查询所有用户（管理员）
            account_id: 账号ID（可选）
            page: 页码
            page_size: 每页数量
            keyword: 关键字（支持商品ID、标题、详情）
            is_polished: 是否擦亮筛选
            is_multi_spec: 多规格筛选
            multi_quantity_delivery: 多数量发货筛选
            
        Returns:
            (商品列表, 总数)
        """
        from sqlalchemy import String, and_, cast, func, or_
        
        base_stmt = (
            select(XYCatalogItem, XYAccount.account_id)
            .outerjoin(XYAccount, XYCatalogItem.account_pk == XYAccount.id)
        )
        
        conditions = [or_(
            XYCatalogItem.metadata_json["listing_visible"].as_boolean().is_(None),
            XYCatalogItem.metadata_json["listing_visible"].as_boolean().is_(True),
        )]
        if owner_id is not None:
            conditions.append(XYCatalogItem.owner_id == owner_id)
        if account_id:
            conditions.append(XYAccount.account_id == account_id)
        if keyword and keyword.strip():
            keyword_like = f"%{keyword.strip()}%"
            conditions.append(
                or_(
                    XYCatalogItem.item_id.like(keyword_like),
                    XYCatalogItem.title.like(keyword_like),
                    cast(XYCatalogItem.metadata_json, String).like(keyword_like),
                )
            )
        
        # 是否擦亮筛选（直接字段）
        if is_polished is not None:
            conditions.append(XYCatalogItem.is_polished == is_polished)
        
        # 多规格筛选（metadata_json字段）
        if is_multi_spec is not None:
            if is_multi_spec:
                conditions.append(
                    XYCatalogItem.metadata_json["is_multi_spec"].as_boolean() == True
                )
            else:
                conditions.append(
                    or_(
                        XYCatalogItem.metadata_json.is_(None),
                        XYCatalogItem.metadata_json["is_multi_spec"].as_boolean() == False,
                        XYCatalogItem.metadata_json["is_multi_spec"].is_(None)
                    )
                )
        
        # 多数量发货筛选（metadata_json字段）
        if multi_quantity_delivery is not None:
            if multi_quantity_delivery:
                conditions.append(
                    XYCatalogItem.metadata_json["multi_quantity_delivery"].as_boolean() == True
                )
            else:
                conditions.append(
                    or_(
                        XYCatalogItem.metadata_json.is_(None),
                        XYCatalogItem.metadata_json["multi_quantity_delivery"].as_boolean() == False,
                        XYCatalogItem.metadata_json["multi_quantity_delivery"].is_(None)
                    )
                )
        
        if conditions:
            base_stmt = base_stmt.where(and_(*conditions))
        
        # 查询总数：仅在按账号筛选时才需要 JOIN 账号表，否则直接基于商品表统计，避免无谓 JOIN
        count_stmt = select(func.count(XYCatalogItem.id)).select_from(XYCatalogItem)
        if account_id:
            count_stmt = count_stmt.outerjoin(XYAccount, XYCatalogItem.account_pk == XYAccount.id)
        if conditions:
            count_stmt = count_stmt.where(and_(*conditions))
        total_result = await self.session.execute(count_stmt)
        total = total_result.scalar() or 0
        
        # 分页查询
        offset = (page - 1) * page_size
        stmt = base_stmt.order_by(XYCatalogItem.created_at.desc()).offset(offset).limit(page_size)
        rows = await self.session.execute(stmt)
        items_data = rows.all()
        
        # 批量查询所有商品的默认回复状态和卡券状态
        default_reply_map = await self._get_default_reply_status_batch(items_data)
        card_set = await self._get_card_status_batch(items_data)
        
        items = [self._serialize_item(item, acct_id, default_reply_map.get((acct_id, item.item_id)), item.item_id in card_set) for item, acct_id in items_data]
        return items, total

    async def fetch_items_page_from_account(
        self,
        account: XYAccount,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """从指定账号抓取单页商品并入库"""
        from common.utils.item_info_manager import ItemInfoManager

        myid = self._resolve_account_fetch_user_id(account)

        manager = ItemInfoManager(account.account_id, account.cookie)
        try:
            result = await manager.get_item_list_info(page, page_size, myid=myid)
        except Exception as exc:
            return {"success": False, "message": f"获取商品失败: {exc}"}
        finally:
            await manager.close()

        if not result or not result.get("success"):
            message = ""
            if isinstance(result, dict):
                message = result.get("message") or result.get("error") or ""
            return {"success": False, "message": message or "获取商品失败"}

        items = result.get("items") or []
        raw_count = result.get("current_count") or len(items)

        try:
            saved_count, _ = await self.save_fetched_items(account, items)
        except Exception as exc:
            await self.session.rollback()
            return {"success": False, "message": f"保存商品失败: {exc}"}

        # 与全量同步一致：列表接口不带描述正文，故补抓本页中缺描述的商品。
        # 只补缺失的，已抓到描述的不再请求详情接口。
        try:
            page_item_ids = [
                item_id for item_id, _ in self._collect_valid_item_entries(items)[0]
            ]
            missing_desc_ids = await self._list_items_missing_description(account, page_item_ids)
            if missing_desc_ids:
                await self._backfill_descriptions(account, missing_desc_ids)
        except Exception as exc:  # noqa: BLE001
            # 补抓失败不影响本页已写入的标题/价格/图片
            logger.warning(f"账号[{account.account_id}]本页描述补抓失败（不影响同步）: {exc}")

        filtered_count = sum(item.get("_listing_visible") is False for item in items)
        items = [item for item in items if item.get("_listing_visible") is not False]
        count = len(items)
        return {
            "success": True,
            "filtered_count": filtered_count,
            "message": f"获取到第 {page} 页商品，共 {count} 件",
            "items": items,
            "page": page,
            "page_number": page,
            "page_size": page_size,
            "count": count,
            "current_count": count,
            "has_more": result.get("has_more", raw_count >= page_size),
            "saved_count": saved_count,
        }

    async def fetch_all_items_from_account(
        self,
        account: XYAccount,
        page_size: int = 20,
        max_pages: int | None = None,
        stop_when_page_all_existing: bool = False,
        required_title_keyword: str | None = None,
    ) -> dict[str, Any]:
        """抓取指定账号全部商品并入库（账号级加锁入口）

        通过 Redis 账号级互斥锁，保证同一账号同一时刻只有一个商品同步流程在
        拉取 + 落库，避免「定时获取闲鱼商品任务」与「商品管理页手动触发同步」
        并发 upsert 同一商品。Redis 不可用时降级为无锁执行，由 xy_catalog_items
        的 (account_id, item_id) 唯一约束 + 保存时的冲突重试做最终兜底。
        """
        lock_name = f"item_sync:{account.account_id}"
        try:
            async with distributed_lock(
                lock_name, expire=300, blocking=True, timeout=8
            ) as lock:
                if not lock.is_locked:
                    logger.info(
                        f"账号[{account.account_id}]商品同步锁被占用，跳过本次"
                        f"（避免与其他同步任务并发）"
                    )
                    return {
                        "success": True,
                        "skipped": True,
                        "message": "账号商品同步锁被占用，已跳过",
                        "items": [],
                        "total_count": 0,
                        "total_pages": 0,
                        "page_size": page_size,
                        "saved_count": 0,
                    }
                return await self._fetch_all_items_from_account_impl(
                    account=account,
                    page_size=page_size,
                    max_pages=max_pages,
                    stop_when_page_all_existing=stop_when_page_all_existing,
                    required_title_keyword=required_title_keyword,
                )
        except Exception as exc:
            # Redis 不可用等异常时降级为无锁执行，靠唯一约束兜底防止重复入库
            logger.warning(
                f"账号[{account.account_id}]商品同步获取锁异常，降级无锁执行"
                f"（依赖唯一约束兜底）: {exc}"
            )
            return await self._fetch_all_items_from_account_impl(
                account=account,
                page_size=page_size,
                max_pages=max_pages,
                stop_when_page_all_existing=stop_when_page_all_existing,
                required_title_keyword=required_title_keyword,
            )

    async def _fetch_all_items_from_account_impl(
        self,
        account: XYAccount,
        page_size: int = 20,
        max_pages: int | None = None,
        stop_when_page_all_existing: bool = False,
        required_title_keyword: str | None = None,
    ) -> dict[str, Any]:
        """抓取指定账号全部商品并入库（实际实现，调用方需已持有账号锁）"""
        from common.utils.item_info_manager import ItemInfoManager

        myid = self._resolve_account_fetch_user_id(account)
        normalized_required_title_keyword = str(required_title_keyword or "").strip()

        manager = ItemInfoManager(account.account_id, account.cookie)
        fetched_items: list[dict] = []
        total_saved_count = 0
        total_changed_count = 0
        fetched_pages = 0
        filtered_count = 0
        seen_item_ids: set[str] = set()
        snapshot_complete = False
        matched_required_title_keyword = False
        try:
            page_number = 1
            while True:
                if max_pages and page_number > max_pages:
                    logger.info(f"账号[{account.account_id}]商品同步达到最大页数限制 {max_pages}，停止获取")
                    break

                logger.info(f"账号[{account.account_id}]商品同步正在获取第 {page_number} 页")
                result = await manager.get_item_list_info(page_number, page_size, myid=myid)

                if not result or not result.get("success"):
                    message = ""
                    if isinstance(result, dict):
                        message = result.get("message") or result.get("error") or ""
                    logger.error(f"账号[{account.account_id}]商品同步获取第 {page_number} 页失败: {result}")
                    return {"success": False, "message": message or f"获取第 {page_number} 页商品失败"}

                items = result.get("items") or []
                has_more = bool(result.get("has_more", len(items) >= page_size))
                if not items and not has_more:
                    snapshot_complete = True
                    logger.info(f"账号[{account.account_id}]商品同步第 {page_number} 页无数据，结束获取")
                    break

                valid_items, skipped_count = self._collect_valid_item_entries(items)
                unique_item_ids = list(dict.fromkeys(item_id for item_id, _ in valid_items))
                seen_item_ids.update(unique_item_ids)
                existing_map = await self._get_existing_item_map(account, unique_item_ids)
                page_matches_required_title = (
                    bool(normalized_required_title_keyword)
                    and any(
                        normalized_required_title_keyword in str(item.get("title") or "")
                        for _, item in valid_items
                    )
                )
                if page_matches_required_title:
                    matched_required_title_keyword = True
                page_all_existing = (
                    skipped_count == 0
                    and bool(unique_item_ids)
                    and len(existing_map) == len(unique_item_ids)
                )

                try:
                    saved_count, page_changed_count = await self.save_fetched_items(
                        account,
                        items,
                    )
                except Exception as exc:
                    await self.session.rollback()
                    return {"success": False, "message": f"保存商品失败: {exc}"}
                filtered_count += sum(item.get("_listing_visible") is False for item in items)
                fetched_items.extend(item for item in items if item.get("_listing_visible") is not False)
                total_saved_count += saved_count
                total_changed_count += page_changed_count
                fetched_pages = page_number

                logger.info(
                    f"账号[{account.account_id}]商品同步第{page_number}页完成，本页{len(items)}件，"
                    f"累计抓取{len(fetched_items)}件，整页已存在={page_all_existing}，"
                    f"命中目标商品={page_matches_required_title}"
                )

                # 列表接口不带描述正文，故对「库里描述为空」的商品补抓详情。
                # 只补缺失的：已抓到描述的商品不再请求，避免每次同步都重复调用
                # 详情接口（那会让同步变慢且抬高风控风险）。
                missing_desc_ids = await self._list_items_missing_description(
                    account, unique_item_ids
                )
                if missing_desc_ids:
                    try:
                        await self._backfill_descriptions(account, missing_desc_ids)
                    except Exception as exc:  # noqa: BLE001
                        # 补抓失败不影响本次同步已写入的标题/价格/图片
                        logger.warning(
                            f"账号[{account.account_id}]第{page_number}页描述补抓失败（不影响同步）: {exc}"
                        )

                # 仅当本页全部商品已存在且无实际字段变更（如价格/标题变化）时才停止翻页；
                # 若有商品被更新（如卖家在闲鱼改价），需继续翻页以免遗漏更早商品的变更。
                if (
                    stop_when_page_all_existing
                    and page_all_existing
                    and page_changed_count == 0
                    and (
                        not normalized_required_title_keyword
                        or matched_required_title_keyword
                    )
                ):
                    logger.info(f"账号[{account.account_id}]商品同步命中整页已存在且无字段变更，停止继续获取后续页面")
                    break

                if not has_more:
                    snapshot_complete = True
                    logger.info(f"账号[{account.account_id}]官方返回无下一页，结束获取")
                    break

                page_number += 1
                await asyncio.sleep(1)
        except Exception as exc:
            return {"success": False, "message": f"获取商品失败: {exc}"}
        finally:
            await manager.close()

        if snapshot_complete:
            # 仅完整快照可更新已消失的旧商品；分页中断或增量同步不能据此判断。
            rows = (await self.session.execute(select(XYCatalogItem).where(
                XYCatalogItem.owner_id == account.owner_id,
                XYCatalogItem.account_pk == account.id,
            ))).scalars().all()
            for row in rows:
                if row.item_id in seen_item_ids:
                    continue
                metadata = dict(row.metadata_json or {})
                metadata["listing_visible"] = False
                metadata.pop("listing_status", None)
                row.metadata_json = metadata
            await self.session.commit()

        return {
            "success": True,
            "filtered_count": filtered_count,
            "message": f"获取到 {len(fetched_items)} 个商品",
            "items": fetched_items,
            "total_count": len(fetched_items),
            "total_pages": fetched_pages,
            "page_size": page_size,
            "saved_count": total_saved_count,
            # saved_count 是「保留在库的商品数」，含本次无任何字段变化的商品；
            # changed_count 才是真正写入数据库的数量，用于如实告知用户。
            "changed_count": total_changed_count,
        }

    async def _list_items_missing_description(
        self,
        account: XYAccount,
        item_ids: list[str],
    ) -> list[str]:
        """返回这批商品里「本地描述为空」的 item_id。

        描述只补缺失的，已抓到的跳过——否则每次同步都要为全部商品重复请求
        详情接口，既慢又抬高风控风险。
        """
        if not item_ids:
            return []

        rows = (
            await self.session.execute(
                select(XYCatalogItem).where(
                    XYCatalogItem.owner_id == account.owner_id,
                    XYCatalogItem.account_pk == account.id,
                    XYCatalogItem.item_id.in_(item_ids),
                )
            )
        ).scalars().all()

        missing: list[str] = []
        for row in rows:
            metadata = row.metadata_json or {}
            description = metadata.get("description")
            if not (isinstance(description, str) and description.strip()):
                missing.append(row.item_id)
        return missing

    async def _backfill_descriptions(
        self,
        account: XYAccount,
        item_ids: list[str],
    ) -> int:
        """为指定商品补抓描述正文，返回成功补抓的数量。

        为什么需要单独这一步：商品列表接口（mtop.taobao.idle.pc.*）只返回
        标题/价格/分类等卡片字段，**不返回描述正文**；正文只在商品详情接口里
        （``itemDO.desc``）。因此同步完列表后需逐个商品再查一次详情。

        失败一律不抛出：单个商品抓不到描述不应让整次同步失败，
        更不该把已同步好的标题/价格/图片回滚。抓不到就保持原值。
        """
        if not item_ids:
            return 0

        # 单次补抓有总时间预算：首次同步时全部商品都缺描述，
        # 不加限制会长时间占用同步流程，而同步锁只持有 300 秒（无续期），
        # 超时会让并发同步写同一批商品。到点即停，剩余的下次同步继续补。
        deadline = time.monotonic() + _DESCRIPTION_BACKFILL_BUDGET

        try:
            from common.services.electron_account_context import get_electron_account_context
            from common.services.monitor_detail_parser import parse_item_detail

            context = get_electron_account_context()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"账号[{account.account_id}]描述补抓初始化失败，跳过: {exc}")
            return 0

        if not context.available:
            logger.warning(
                f"账号[{account.account_id}]内置浏览器上下文未就绪，跳过描述补抓"
                f"（{len(item_ids)} 个商品描述保持原值）"
            )
            return 0

        account_id = str(getattr(account, "account_id", "") or "").strip()
        filled = 0
        skipped_for_budget = 0
        for index, item_id in enumerate(item_ids):
            if time.monotonic() >= deadline:
                skipped_for_budget = len(item_ids) - index
                break
            # 逐商品限速：详情接口是实打实的闲鱼请求，连打会触发风控。
            # 与 SKU 回填的节奏保持一致（那里也是每商品最小间隔）。
            if index:
                await asyncio.sleep(_DESCRIPTION_BACKFILL_INTERVAL)
            try:
                result = await context.read_item_detail(
                    account_id, item_id, timeout=_DETAIL_TIMEOUT, show=False,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"账号[{account_id}]商品 {item_id} 描述补抓请求失败，跳过: {exc}")
                continue

            if isinstance(result, dict) and result.get("captcha"):
                # 风控拦截：继续抓只会加重风控，直接停止本轮补抓
                logger.warning(
                    f"账号[{account_id}]描述补抓被验证码拦截，停止本轮补抓"
                    f"（已完成 {filled}/{len(item_ids)}）"
                )
                break

            parsed = None
            try:
                parsed = parse_item_detail(result)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"账号[{account_id}]商品 {item_id} 详情解析异常，跳过: {exc}")
                continue

            description = (parsed or {}).get("description")
            if not (isinstance(description, str) and description.strip()):
                continue

            try:
                ok = await self.update_item(
                    account, item_id, {"item_description": description.strip()}
                )
                if ok:
                    filled += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"账号[{account_id}]商品 {item_id} 描述写入失败，跳过: {exc}")

        if filled or skipped_for_budget:
            logger.info(
                f"账号[{account_id}]描述补抓完成：{filled}/{len(item_ids)} 个商品写入正文"
                + (f"，{skipped_for_budget} 个因超出时间预算留待下次同步" if skipped_for_budget else "")
            )
        return filled

    async def fetch_all_items_from_accounts(
        self,
        accounts: list[XYAccount],
        page_size: int = 20,
        max_pages: int | None = None,
    ) -> dict[str, Any]:
        """按账号列表批量抓取全部商品并汇总结果"""
        if not accounts:
            return {
                "success": False,
                "message": "当前范围内没有可获取商品的账号",
                "account_count": 0,
                "success_account_count": 0,
                "failed_account_count": 0,
                "total_count": 0,
                "saved_count": 0,
                "failed_accounts": [],
                "results": [],
            }

        account_results: list[dict[str, Any]] = []
        failed_accounts: list[str] = []
        total_count = 0
        saved_count = 0
        changed_count = 0
        filtered_count = 0
        success_account_count = 0

        for account in accounts:
            try:
                result = await self.fetch_all_items_from_account(
                    account=account,
                    page_size=page_size,
                    max_pages=max_pages,
                )
                account_success = bool(result.get("success"))
                account_total_count = int(result.get("total_count") or 0)
                account_saved_count = int(result.get("saved_count") or 0)
                account_changed_count = int(result.get("changed_count") or 0)
                account_message = str(result.get("message") or "")
            except Exception as exc:
                await self.session.rollback()
                account_success = False
                account_total_count = 0
                account_saved_count = 0
                account_changed_count = 0
                account_message = f"获取商品失败: {exc}"

            if account_success:
                success_account_count += 1
                total_count += account_total_count
                saved_count += account_saved_count
                changed_count += account_changed_count
                filtered_count += int(result.get("filtered_count") or 0)
            else:
                failed_accounts.append(f"{account.account_id}: {account_message or '获取商品失败'}")

            account_results.append(
                {
                    "cookie_id": account.account_id,
                    "success": account_success,
                    "message": account_message,
                    "total_count": account_total_count,
                    "saved_count": account_saved_count,
                    "changed_count": account_changed_count,
                }
            )

        failed_account_count = len(accounts) - success_account_count
        if success_account_count == 0:
            message = f"获取所有账号商品失败，共 {failed_account_count} 个账号执行失败"
            success = False
        elif failed_account_count == 0:
            message = f"成功获取 {success_account_count} 个账号商品，共 {total_count} 件，写入 {changed_count} 件"
            success = True
        else:
            message = f"已获取 {success_account_count} 个账号商品，共 {total_count} 件，写入 {changed_count} 件；失败 {failed_account_count} 个账号"
            success = True

        return {
            "success": success,
            "message": message,
            "account_count": len(accounts),
            "success_account_count": success_account_count,
            "failed_account_count": failed_account_count,
            "total_count": total_count,
            "saved_count": saved_count,
            "changed_count": changed_count,
            "filtered_count": filtered_count,
            "failed_accounts": failed_accounts,
            "results": account_results,
        }

    async def save_fetched_items(
        self,
        account: XYAccount,
        items: list[dict],
    ) -> tuple[int, int]:
        """保存抓取到的商品数据到本地库（逐个商品独立提交）

        返回 (保存成功的商品数, 有实际字段变更的商品数)。
        """
        valid_items, _ = self._collect_valid_item_entries(items)
        if not valid_items:
            return 0, 0

        saved_count = 0
        changed_count = 0
        for item_id, item in valid_items:
            # 仅使用本次列表协议的状态，不额外请求详情或浏览器。
            status = item.get("item_status")
            item["_listing_visible"] = None if status is None else str(status) == "0"
            success, has_changes = await self._save_single_item(account, item_id, item)
            if not success:
                raise RuntimeError(f"商品 {item_id} 保存失败，请重新获取")
            if item.get("_listing_visible") is not False:
                saved_count += 1
            if has_changes:
                changed_count += 1

        return saved_count, changed_count

    async def _save_single_item(
        self,
        account: XYAccount,
        item_id: str,
        item: dict,
    ) -> tuple[bool, bool]:
        """保存单个商品并独立提交（更新或新增）。

        返回 (是否保存成功, 是否有实际字段变更)；
        单个商品失败只回滚自身，不抛出异常，由调用方继续处理其余商品。
        """
        try:
            has_changes = await self._apply_single_item(account, item_id, item)
            if has_changes:
                await self.session.commit()
            return True, has_changes
        except IntegrityError:
            await self.session.rollback()
            logger.info(
                f"账号[{account.account_id}]商品 {item_id} 保存命中唯一约束，转为更新已存在记录后重试"
            )
            try:
                has_changes = await self._apply_single_item(account, item_id, item)
                if has_changes:
                    await self.session.commit()
                return True, has_changes
            except Exception as exc:
                await self.session.rollback()
                logger.warning(
                    f"账号[{account.account_id}]商品 {item_id} 重试更新仍失败，跳过该商品: {exc}"
                )
                return False, False
        except Exception as exc:
            await self.session.rollback()
            logger.warning(
                f"账号[{account.account_id}]商品 {item_id} 保存失败，跳过该商品: {exc}"
            )
            return False, False

    async def _apply_single_item(
        self,
        account: XYAccount,
        item_id: str,
        item: dict,
    ) -> bool:
        """将单个商品写入会话（更新或新增），不提交。

        每次都在当前事务内实时查询已存在记录，保证拿到的是当前事务可用的对象。
        返回 True 表示有实际变更（新增或字段值变化），False 表示无需更新。
        """
        category = str(item.get("category_id", ""))

        stmt = select(XYCatalogItem).where(
            XYCatalogItem.owner_id == account.owner_id,
            XYCatalogItem.account_pk == account.id,
            XYCatalogItem.item_id == item_id,
        )
        existing_item = (await self.session.execute(stmt)).scalars().first()

        if existing_item:
            new_title = item.get("title", "")
            new_price = item.get("price_text", "")
            changed = False
            if existing_item.title != new_title:
                existing_item.title = new_title
                changed = True
            if existing_item.price != new_price:
                existing_item.price = new_price
                changed = True
            metadata_json = dict(existing_item.metadata_json or {})
            if item.get("item_status") is None:
                item["_listing_visible"] = metadata_json.get("listing_visible")
            if "listing_status" in metadata_json:
                metadata_json.pop("listing_status")
                changed = True
            updates = {
                "category": category,
                "item_status": item.get("item_status") if item.get("item_status") is not None else metadata_json.get("item_status"),
                "listing_visible": item.get("_listing_visible"),
            }
            # 列表接口每次都会带回图片，覆盖写入以跟上卖家改图；
            # 旧数据没有 images 时也能靠这一步补齐。
            images = item.get("images")
            if isinstance(images, list) and images:
                updates["images"] = images
            # 描述正文只能来自详情接口（列表接口不返回），故仅在补抓成功时写入；
            # 空值不覆盖，避免把用户手填或上次抓到的描述清掉。
            description = item.get("description")
            if isinstance(description, str) and description.strip():
                updates["description"] = description.strip()
            try:
                saved_detail = json.loads(metadata_json.get("detail") or "{}")
            except (TypeError, ValueError):
                saved_detail = None
            if isinstance(saved_detail, dict) and "item_status" in saved_detail and item.get("item_status") is not None:
                saved_detail["item_status"] = item.get("item_status")
                updates["detail"] = json.dumps(saved_detail, ensure_ascii=False)
            for key, value in updates.items():
                if metadata_json.get(key) != value:
                    metadata_json[key] = value
                    changed = True
            if changed:
                existing_item.metadata_json = metadata_json
                flag_modified(existing_item, "metadata_json")
            return changed

        new_item = XYCatalogItem(
            owner_id=account.owner_id,
            account_pk=account.id,
            item_id=item_id,
            title=item.get("title", ""),
            price=item.get("price_text", ""),
            is_polished=False,
            metadata_json={
                # 描述正文由详情接口补抓后写入（列表接口不返回）；此处先留空。
                "description": (item.get("description") or "").strip(),
                "category": category,
                "detail": json.dumps(item, ensure_ascii=False),
                "item_status": item.get("item_status"),
                "listing_visible": item.get("_listing_visible"),
                "images": item.get("images") if isinstance(item.get("images"), list) else [],
            },
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(new_item)
        return True
    
    async def _get_default_reply_status_batch(self, items_data: list) -> Dict[tuple, dict]:
        """批量获取商品默认回复状态
        
        Args:
            items_data: [(item, account_id), ...] 商品数据列表
            
        Returns:
            {(account_id, item_id): {'enabled': bool, 'has_config': bool}, ...}
        """
        if not items_data:
            return {}
        
        # 收集所有需要查询的 (account_id, item_id) 组合
        item_keys = [(acct_id, item.item_id) for item, acct_id in items_data]
        account_ids = list(set(acct_id for acct_id, _ in item_keys))
        item_ids = list(set(item_id for _, item_id in item_keys))
        
        # 查询所有相关的默认回复配置
        stmt = select(DefaultReply).where(
            DefaultReply.account_id.in_(account_ids),
            DefaultReply.item_id.in_(item_ids)
        )
        result = await self.session.execute(stmt)
        replies = result.scalars().all()
        
        # 构建映射
        reply_map = {}
        for reply in replies:
            key = (reply.account_id, reply.item_id)
            reply_map[key] = {
                'enabled': reply.enabled,
                'has_config': True
            }
        
        return reply_map

    async def _get_card_status_batch(self, items_data: list) -> Set[str]:
        """批量获取商品卡券配置状态（通过关联表+旧字段兼容，不区分用户）
        
        Args:
            items_data: [(item, account_id), ...] 商品数据列表
            
        Returns:
            {item_id, ...} 已配置卡券的商品ID集合
        """
        if not items_data:
            return set()
        
        # 收集所有需要查询的 item_id
        item_ids = list(set(item.item_id for item, _ in items_data))
        
        from common.services.card_matcher import CardMatcher
        matcher = CardMatcher(self.session)
        
        # 按 item_id 查询卡券状态（不区分用户，与发货配置弹窗逻辑一致）
        status_map = await matcher.get_items_with_card_status(item_ids)
        configured_items: Set[str] = set()
        for item_id, has_card in status_map.items():
            if has_card:
                configured_items.add(item_id)
        
        return configured_items

    async def get_item(self, owner_id: int | None, account_id: str, item_id: str) -> dict | None:
        stmt = (
            select(XYCatalogItem)
            .join(XYAccount, XYCatalogItem.account_pk == XYAccount.id)
            .where(
                XYAccount.account_id == account_id,
                XYCatalogItem.item_id == item_id,
            )
        )
        # 管理员 owner_id 为 None，不限制所有者
        if owner_id is not None:
            stmt = stmt.where(XYCatalogItem.owner_id == owner_id)
        result = await self.session.execute(stmt)
        item = result.scalars().first()
        if not item:
            return None
        return self._serialize_item(item, account_id)

    async def update_item(self, account: XYAccount, item_id: str, data: dict) -> bool:
        """更新商品信息"""
        from sqlalchemy.orm.attributes import flag_modified
        from loguru import logger
        
        logger.info(f"ItemService.update_item: item_id={item_id}, data={data}")
        
        stmt = (
            select(XYCatalogItem)
            .where(
                XYCatalogItem.owner_id == account.owner_id,
                XYCatalogItem.account_pk == account.id,
                XYCatalogItem.item_id == item_id,
            )
        )
        result = await self.session.execute(stmt)
        item = result.scalars().first()
        if not item:
            logger.warning(f"商品不存在: item_id={item_id}")
            return False
        
        logger.info(f"找到商品: id={item.id}, title={item.title}, metadata={item.metadata_json}")
        
        # 字段名映射（前端使用item_前缀，数据库metadata中不使用前缀）
        field_mapping = {
            'item_detail': 'detail',
            'item_description': 'description',
            'item_category': 'category',
            'item_title': 'title',
            'item_price': 'price',
        }
        
        # 更新字段
        metadata_modified = False
        for key, value in data.items():
            # 检查是否是直接字段（title, price, ai_prompt等）
            if key in ['title', 'price', 'ai_prompt'] and hasattr(item, key):
                logger.info(f"更新字段 {key}: {getattr(item, key)} -> {value}")
                setattr(item, key, value)
            # 检查是否需要映射到metadata
            elif key in field_mapping:
                mapped_key = field_mapping[key]
                if item.metadata_json is None:
                    item.metadata_json = {}
                logger.info(f"更新metadata字段 {key} -> {mapped_key}: {item.metadata_json.get(mapped_key)} -> {value}")
                item.metadata_json[mapped_key] = value
                metadata_modified = True
            # 其他字段直接存储到metadata
            else:
                if item.metadata_json is None:
                    item.metadata_json = {}
                logger.info(f"更新metadata字段 {key}: {item.metadata_json.get(key)} -> {value}")
                item.metadata_json[key] = value
                metadata_modified = True
        
        # 标记metadata_json已修改（SQLAlchemy不会自动检测JSON字段的变化）
        if metadata_modified:
            logger.info("标记metadata_json已修改")
            flag_modified(item, 'metadata_json')
        
        await self.session.commit()
        logger.info(f"商品更新已提交: item_id={item_id}")
        return True

    async def save_item_sku_config(self, account: XYAccount, item_id: str, sku_config: dict | None) -> bool:
        """发布成功后把 SKU 组合写入商品 metadata，供卡券多规格读取绑定"""
        from sqlalchemy.orm.attributes import flag_modified
        from loguru import logger

        stmt = (
            select(XYCatalogItem)
            .where(
                XYCatalogItem.owner_id == account.owner_id,
                XYCatalogItem.account_pk == account.id,
                XYCatalogItem.item_id == item_id,
            )
        )
        result = await self.session.execute(stmt)
        item = result.scalars().first()
        if not item:
            logger.warning(f"save_item_sku_config: 商品不存在 item_id={item_id}")
            return False

        metadata = item.metadata_json or {}
        metadata["sku_config"] = sku_config
        item.metadata_json = metadata
        flag_modified(item, "metadata_json")
        await self.session.commit()
        logger.info(f"save_item_sku_config: item_id={item_id} sku_config={sku_config}")
        return True

    async def delete_item(self, account: XYAccount, item_id: str) -> bool:
        """删除本地商品记录（同时删除关联表记录）。不触碰闲鱼平台。"""
        from loguru import logger
        from common.services.card_matcher import CardMatcher
        
        stmt = (
            select(XYCatalogItem)
            .where(
                XYCatalogItem.owner_id == account.owner_id,
                XYCatalogItem.account_pk == account.id,
                XYCatalogItem.item_id == item_id,
            )
        )
        result = await self.session.execute(stmt)
        item = result.scalars().first()
        if not item:
            return False
        
        # 级联删除关联表记录
        matcher = CardMatcher(self.session)
        rel_count = await matcher.delete_relations_by_item_id(item_id)
        if rel_count > 0:
            logger.info(f"删除商品 {item_id} 的 {rel_count} 条卡券关联记录")
        
        await self.session.delete(item)
        await self.session.commit()
        return True

    async def delete_item_on_platform_then_local(
        self, account: XYAccount, item_id: str
    ) -> dict[str, Any]:
        """删除商品：先在闲鱼平台删除，成功后再删本地记录。

        顺序不能反。闲鱼删除不可逆，若先删本地再删平台，平台侧一旦失败，
        本地记录已丢——用户会看到「删除成功」，但商品仍在闲鱼在售，
        而且本地再无记录可定位它（下次「获取商品」又会把它拉回来）。

        平台删除失败时保留本地记录，让用户能重试。**例外**：平台明确回
        「商品不存在」（ITEM_NOT_EXISTED）时视为已达成目标——平台上本来
        就没有了，此时若还保留本地记录，这个商品将永远删不掉（用户会
        反复看到它、反复删、每次都失败）。

        Returns:
            {"success": bool, "message": str, "platform_deleted": bool}
        """
        from common.services.item_delete_service import delete_item_from_xianyu

        if not account.cookie:
            return {
                "success": False,
                "message": "该账号未登录（Cookie为空），无法删除闲鱼商品",
                "platform_deleted": False,
            }

        outcome = await delete_item_from_xianyu(
            str(account.account_id),
            account.cookie or "",
            item_id,
            account_row_id=account.id,
            owner_id=account.owner_id,
        )
        platform_message = str(outcome.get("message") or "")
        if not outcome.get("success"):
            # 平台上本就不存在 → 目标已达成，继续清本地记录
            if not _is_item_missing_on_platform(platform_message):
                # 真失败（网络/风控/权限等）→ 本地记录原样保留，用户可重试
                return {
                    "success": False,
                    "message": platform_message or "删除闲鱼商品失败",
                    "platform_deleted": False,
                }

        # 平台已删除（或平台上本就不存在），再清本地记录；
        # 本地清理失败不算整体失败（平台侧已达成用户意图），但要如实告知。
        try:
            removed = await self.delete_item(account, item_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"闲鱼已删除但本地记录清理失败: item_id={item_id}, {exc}")
            return {
                "success": True,
                "message": "已删除闲鱼商品，但本地记录清理失败，可稍后刷新重试",
                "platform_deleted": True,
            }
        if not removed:
            return {
                "success": True,
                "message": "已删除闲鱼商品（本地无对应记录）",
                "platform_deleted": True,
            }
        return {
            "success": True,
            "message": "商品已删除（闲鱼与本地）",
            "platform_deleted": True,
        }

    async def delete_item_smart(
        self, owner_id: int | None, item_id: str, account: XYAccount | None = None
    ) -> str:
        """统一删除商品，兼容账号已被删除的孤儿商品。

        删除规则（与前端约定一致）：
        - 传入 account（调用方已校验账号归属）：按 (owner_id, account.id, item_id) 精确删除；
        - 未传 account：在 owner 范围内按 item_id 定位商品，
            * 若其所属账号仍存在 → 返回 'account_required'，要求调用方指定账号后再删；
            * 若所属账号已不存在（孤儿商品）→ 直接按 item_id 删除并清理卡券关联。

        Args:
            owner_id: 用户ID（管理员场景可为 None，表示不限制归属）
            item_id: 商品ID
            account: 已校验的账号对象（可选）

        Returns:
            'ok'：删除成功；'not_found'：商品不存在；'account_required'：商品所属账号仍存在，需指定账号
        """
        # CardMatcher 采用局部导入，避免与 card_matcher 模块产生循环依赖（与 delete_item 保持一致）
        from common.services.card_matcher import CardMatcher

        # 情况一：调用方已指定并校验账号 → 复用原有按账号删除逻辑
        if account is not None:
            ok = await self.delete_item(account, item_id)
            return "ok" if ok else "not_found"

        # 情况二：未指定账号 → 按 owner + item_id 定位商品记录
        stmt = select(XYCatalogItem).where(XYCatalogItem.item_id == item_id)
        if owner_id is not None:
            stmt = stmt.where(XYCatalogItem.owner_id == owner_id)
        items = (await self.session.execute(stmt)).scalars().all()
        if not items:
            return "not_found"

        # 校验这些商品所属账号是否仍然存在
        account_pks = {it.account_pk for it in items}
        existing_rows = await self.session.execute(
            select(XYAccount.id).where(XYAccount.id.in_(account_pks))
        )
        existing_pks = {row[0] for row in existing_rows.all()}
        if existing_pks:
            # 商品所属账号仍存在 → 不允许脱离账号删除，要求指定账号
            return "account_required"

        # 全部为孤儿商品（账号已删除）→ 按 item_id 删除，并清理卡券关联
        matcher = CardMatcher(self.session)
        rel_count = await matcher.delete_relations_by_item_id(item_id)
        if rel_count > 0:
            logger.info(f"删除孤儿商品 {item_id} 的 {rel_count} 条卡券关联记录")
        for it in items:
            await self.session.delete(it)
        await self.session.commit()
        logger.info(f"已删除孤儿商品 {item_id}（所属账号已不存在），共 {len(items)} 条记录")
        return "ok"

    async def delete_many(self, account: XYAccount, item_ids: list[str]) -> int:
        deleted = 0
        for item_id in item_ids:
            success = await self.delete_item(account, item_id)
            if success:
                deleted += 1
        return deleted

    def _serialize_item(self, item: XYCatalogItem, account_id: str, default_reply_info: dict | None = None, has_card: bool = False) -> dict:
        metadata = item.metadata_json or {}
        return {
            "id": item.id,
            "cookie_id": account_id,
            "item_id": item.item_id,
            "title": item.title,
            "item_title": item.title,
            "item_description": metadata.get("description"),
            "item_detail": metadata.get("detail"),
            "item_category": metadata.get("category"),
            "item_price": item.price,
            "original_price": metadata.get("original_price"),
            "images": metadata.get("images") or metadata.get("image_urls") or [],
            "delivery_method": metadata.get("delivery_method", "express"),
            "postage": metadata.get("postage", 0),
            "address": metadata.get("address"),
            "brand": metadata.get("brand"),
            "condition": metadata.get("condition", "全新"),
            "ai_prompt": item.ai_prompt or "",
            "has_ai_prompt": bool(item.ai_prompt),
            "is_polished": item.is_polished or False,
            "is_multi_spec": metadata.get("is_multi_spec", False),
            "multi_quantity_delivery": metadata.get("multi_quantity_delivery", False),
            "sku_config": metadata.get("sku_config"),
            "default_reply_enabled": default_reply_info.get("enabled", False) if default_reply_info else False,
            "has_default_reply": default_reply_info.get("has_config", False) if default_reply_info else False,
            "has_card": has_card,
            "created_at": self._format_dt(item.created_at),
            "updated_at": self._format_dt(item.updated_at),
        }

    @staticmethod
    def _format_dt(value: datetime | str | None) -> str | None:
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, str):
            return value
        return None
