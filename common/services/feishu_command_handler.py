"""
飞书机器人指令处理器

在飞书里发指令即可查询系统数据（「读回」能力）：
- 帮助 / help        查看可用指令
- 订单 [数量]         最近订单（默认 5 条）
- 待发货              待发货订单
- 账号                账号列表与状态
- 商品                在售商品数量概览
- 监控                监控采集商品（命中规则的优先）
- 监控任务            监控任务列表与运行状态
- 状态 / 概览         系统整体概览

设计说明：
- 指令解析做成纯函数（parse_command），便于测试且不依赖数据库。
- 数据查询按发送者的 open_id 找不到用户时，回退到系统内第一个用户
  （本地客户端场景通常只有一个用户），并在回复中说明。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

from loguru import logger
from sqlalchemy import desc, func, select

from common.utils.time_utils import get_beijing_now_naive

# 指令别名 -> 标准指令
_COMMAND_ALIASES: dict[str, str] = {
    "帮助": "help", "help": "help", "?": "help", "？": "help", "菜单": "help",
    "订单": "orders", "orders": "orders", "最近订单": "orders",
    "待发货": "pending", "pending": "pending",
    "账号": "accounts", "accounts": "accounts", "账号状态": "accounts",
    "商品": "items", "items": "items", "在售": "items",
    "监控": "monitor", "monitor": "monitor", "监控商品": "monitor",
    "监控任务": "monitor_tasks", "任务": "monitor_tasks",
    "状态": "status", "概览": "status", "status": "status", "总览": "status",
}

HELP_TEXT = """可用指令：

【查询】
订单 [数量]    最近订单（默认 5 条）
待发货         待发货订单
账号           账号列表与状态
商品           在售商品概览
商品详情 <词>  按关键词/ID 查商品
素材           素材库列表
监控           监控采集到的商品
监控任务       监控任务运行状态
状态           系统整体概览
帮助           显示本说明

【操作】（需回复「确认」才执行）
下架 <关键词>      下架匹配的在售商品
上架 <素材ID>      把素材重新发布到闲鱼
改价 <词> <价格>   修改在售商品价格

【监控】
建监控 <词> [价格]  创建关键词上新监控
跑监控 <词>         立即采集一次
暂停监控 <词>       停用任务
启用监控 <词>       启用任务

【搬家】
搬家 <链接或ID>     搬到素材库（完成后推送结果）

配置 AI 后还可以直接说人话，例如：
「今天卖了多少」「哪个账号有问题」"""


def _is_ai_configured(settings: dict[str, Any] | None) -> bool:
    """判断 AI 配置是否可用（缺 key 或 model 都算未配置）。"""
    if not isinstance(settings, dict):
        return False
    return bool(settings.get("api_key") and settings.get("model_name"))


def parse_command(text: str) -> tuple[str, Optional[int]]:
    """解析指令，返回 (标准指令, 可选的数字参数)。

    无法识别时返回 ("unknown", None)。
    """
    raw = (text or "").strip()
    if not raw:
        return "unknown", None

    parts = raw.split()
    head = parts[0].lower()
    command = _COMMAND_ALIASES.get(head) or _COMMAND_ALIASES.get(parts[0])
    if not command:
        return "unknown", None

    number: Optional[int] = None
    for part in parts[1:]:
        if part.isdigit():
            number = int(part)
            break
    return command, number


def _clip(text: Any, limit: int = 30) -> str:
    """截断长文本，避免飞书消息过长。"""
    value = str(text or "").strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _format_time(value: Any) -> str:
    if not value:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%m-%d %H:%M")
    return str(value)[:16]


async def _resolve_owner_id(session: Any, sender_id: str) -> tuple[Optional[int], str]:
    """确定查询归属用户。

    本地客户端通常只有一个用户，无法按 open_id 映射时回退到第一个用户，
    并在回复里注明，避免使用者误以为数据缺失。
    """
    from common.models.user import User

    result = await session.execute(select(User).order_by(User.id).limit(1))
    user = result.scalars().first()
    if user is None:
        return None, "系统内还没有用户"
    return user.id, ""


async def handle_command(session: Any, sender_id: str, text: str) -> str:
    """处理一条指令，返回回复文本。

    session 由调用方提供（复用请求/连接池），本函数不负责关闭。

    处理顺序：
    1. 确认/取消：处理待确认的写操作（两段式确认的第二段）
    2. 写操作指令（下架/上架/改价）：生成待确认操作，等用户确认
    3. 固定读指令（订单/账号/监控等）直接查库返回
    4. 无法识别时，若配置了 AI 则交给 AI 用自然语言回答
    5. 未配置 AI 则返回帮助
    """
    raw_text = (text or "").strip()

    # ---- 0) 回复买家（带 #编号）----
    # 形如「#A1 有货的」，把内容发给对应买家。必须在其它解析之前处理，
    # 否则带编号的文本会被当成未知指令。
    from common.services.feishu_reply_router import extract_code, resolve as resolve_route

    route_code, route_body = extract_code(raw_text)
    if route_code:
        entry = await resolve_route(route_code)
        if entry is None:
            return (
                f"编号 #{route_code} 找不到对应消息（可能已超过 24 小时）。\n"
                "请在最新收到的通知里用其中的编号回复。"
            )
        if not route_body:
            return (
                f"#{route_code} 是给买家「{entry.buyer_name}」的回复，"
                "但没写内容。\n格式：#编号 你的回复内容"
            )
        return await _send_to_buyer(entry, route_body)

    # ---- 1) 确认 / 取消 ----
    from common.services.feishu_action_handler import (
        get_pending,
        is_cancel_text,
        is_confirm_text,
    )

    if is_cancel_text(raw_text):
        if get_pending(sender_id):
            from common.services.feishu_action_handler import clear_pending
            clear_pending(sender_id)
            return "已取消该操作。"
        return HELP_TEXT

    if is_confirm_text(raw_text):
        pending = get_pending(sender_id)
        if not pending:
            return "没有待确认的操作（可能已超时，请重新发起）。"
        owner_id, note = await _resolve_owner_id(session, sender_id)
        if owner_id is None:
            return note or "系统内还没有用户"
        return await _execute_pending_action(session, owner_id, sender_id, pending)

    command, number = parse_command(text)

    # 纯静态指令先返回，不必查库
    if command == "help":
        return HELP_TEXT

    # ---- 2) 写操作指令（需二次确认）----
    from common.services.feishu_action_handler import (
        PendingAction,
        build_action_summary,
        format_confirm_prompt,
        parse_reprice_args,
        parse_write_command,
        set_pending,
    )

    write_command, rest = parse_write_command(raw_text)

    # 读类但带参数（或需要专用别名的）：素材库、商品详情。
    # 必须在 command == "unknown" 之前处理——parse_command 不认识这些词，
    # 否则会被当成「未识别」而回退到 AI/帮助。
    if write_command in ("materials", "items_detail"):
        owner_id, note = await _resolve_owner_id(session, sender_id)
        if owner_id is None:
            return note or "系统内还没有用户"
        try:
            if write_command == "materials":
                return await _reply_materials(session, owner_id)
            return await _reply_item_detail(session, owner_id, (rest or "").strip())
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"飞书指令 {write_command} 执行失败")
            return f"查询失败：{exc}"

    # ---- 监控任务管理 ----
    if write_command in ("monitor_add", "monitor_stop", "monitor_start", "monitor_run"):
        owner_id, note = await _resolve_owner_id(session, sender_id)
        if owner_id is None:
            return note or "系统内还没有用户"
        try:
            return await _handle_monitor_command(
                session, owner_id, sender_id, write_command, rest,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"飞书监控指令 {write_command} 执行失败")
            return f"操作失败：{exc}"

    # ---- 搬家（异步：先受理，完成后主动推送结果）----
    if write_command == "move":
        owner_id, note = await _resolve_owner_id(session, sender_id)
        if owner_id is None:
            return note or "系统内还没有用户"
        target = (rest or "").strip()
        if not target:
            return (
                "搬家用法：\n"
                "搬家 <商品链接或ID>   搬单个商品\n"
                "搬家 素材            提示从素材库操作\n\n"
                "也可在「商品搬家」页面批量勾选监控商品。"
            )
        return await _start_move_task(session, owner_id, sender_id, target)

    if write_command in ("offline", "relist", "reprice"):
        owner_id, note = await _resolve_owner_id(session, sender_id)
        if owner_id is None:
            return note or "系统内还没有用户"

        if write_command == "offline":
            targets = await _find_items_for_action(session, owner_id, rest)
            if not targets:
                return f"没找到匹配「{rest}」的在售商品。\n\n可先发「商品」查看在售列表。"
            summary = build_action_summary(targets, "下架")
            action = PendingAction(
                action="offline",
                description=summary,
                payload={"item_ids": [t["item_id"] for t in targets]},
            )
            set_pending(sender_id, action)
            return format_confirm_prompt(action)

        if write_command == "reprice":
            keyword, price = parse_reprice_args(rest)
            if price is None or price <= 0:
                return "改价格式：改价 <商品关键词> <新价格>\n例如：改价 显卡 120"
            targets = await _find_items_for_action(session, owner_id, keyword)
            if not targets:
                return f"没找到匹配「{keyword}」的在售商品。"
            if len(targets) > 1:
                summary = build_action_summary(targets, "改价")
                return (
                    f"匹配到多个商品，请用更精确的关键词：\n\n{summary}\n\n"
                    "（改价需要唯一定位，避免批量误改）"
                )
            action = PendingAction(
                action="reprice",
                description=f"把「{str(targets[0].get('title'))[:30]}」价格改为 ¥{price}",
                payload={
                    "item_id": targets[0]["item_id"],
                    "price": price,
                    # 带上归属账号，改价必须用商品所属账号
                    "account_pk": targets[0].get("account_pk"),
                },
            )
            set_pending(sender_id, action)
            return format_confirm_prompt(action)

        if write_command == "relist":
            materials = await _find_materials_for_action(session, owner_id, rest)
            if not materials:
                return f"素材库里没找到匹配「{rest}」的商品。\n\n可先发「素材」查看素材库。"
            summary = build_action_summary(materials, "重新上架")
            action = PendingAction(
                action="relist",
                description=summary,
                payload={"material_ids": [m["id"] for m in materials]},
            )
            set_pending(sender_id, action)
            return format_confirm_prompt(action)

    owner_id, note = await _resolve_owner_id(session, sender_id)
    if owner_id is None:
        return note or "系统内还没有用户"

    if command == "unknown":
        # 自然语言提问：有 AI 就交给它，否则回退帮助
        ai_reply = await _reply_with_ai(session, owner_id, text)
        if ai_reply:
            return ai_reply
        return f"没识别这个指令。\n\n{HELP_TEXT}"

    try:
        if command == "orders":
            return await _reply_orders(session, owner_id, number or 5)
        if command == "pending":
            return await _reply_pending_orders(session, owner_id)
        if command == "accounts":
            return await _reply_accounts(session, owner_id)
        if command == "items":
            return await _reply_items(session, owner_id)
        if command == "monitor":
            return await _reply_monitor_items(session, owner_id, number or 5)
        if command == "monitor_tasks":
            return await _reply_monitor_tasks(session, owner_id)
        if command == "status":
            return await _reply_status(session, owner_id)
    except Exception as exc:  # noqa: BLE001
        logger.exception(f"飞书指令 {command} 执行失败")
        return f"查询失败：{exc}"

    return HELP_TEXT


async def _find_items_for_action(session: Any, owner_id: int, keyword: str) -> list[dict[str, Any]]:
    """按关键词或商品ID查找在售商品（用于写操作的定位）。

    关键词为空时返回空列表——写操作必须明确指定对象，
    避免「下架」（不带参数）把全部商品下架。
    """
    from common.models.xy_catalog_item import XYCatalogItem

    target = (keyword or "").strip()
    if not target:
        return []

    conditions = [XYCatalogItem.owner_id == owner_id]
    # 纯数字且长度像商品ID时按 ID 精确匹配，否则按标题模糊匹配
    if target.isdigit() and len(target) >= 8:
        conditions.append(XYCatalogItem.item_id == target)
    else:
        conditions.append(XYCatalogItem.title.like(f"%{target}%"))

    result = await session.execute(select(XYCatalogItem).where(*conditions).limit(20))
    return [
        {
            "id": row.id,
            "item_id": row.item_id,
            "title": row.title,
            # 归属账号是 account_pk（映射到列 account_id）；
            # 读 row.account_id 会恒为 None，导致后续无法定位归属账号。
            "account_pk": int(row.account_pk) if row.account_pk else None,
        }
        for row in result.scalars().all()
    ]


async def _find_materials_for_action(session: Any, owner_id: int, keyword: str) -> list[dict[str, Any]]:
    """按关键词或素材ID查找素材库商品（用于重新上架）。"""
    from common.models.product_material import ProductMaterial

    target = (keyword or "").strip()
    if not target:
        return []

    conditions = [ProductMaterial.user_id == owner_id]
    if target.isdigit():
        conditions.append(ProductMaterial.id == int(target))
    else:
        conditions.append(ProductMaterial.title.like(f"%{target}%"))

    result = await session.execute(select(ProductMaterial).where(*conditions).limit(20))
    return [
        {
            "id": row.id,
            "title": row.title,
            "price": float(row.price) if row.price is not None else None,
        }
        for row in result.scalars().all()
    ]


async def _execute_pending_action(
    session: Any,
    owner_id: int,
    sender_id: str,
    pending: Any,
) -> str:
    """执行待确认的写操作（两段式确认的第二段）。"""
    from common.services.feishu_action_handler import clear_pending

    try:
        if pending.action == "offline":
            reply = await _do_offline(session, owner_id, pending.payload.get("item_ids") or [])
        elif pending.action == "relist":
            reply = await _do_relist(session, owner_id, pending.payload.get("material_ids") or [])
        elif pending.action == "reprice":
            reply = await _do_reprice(
                session, owner_id,
                pending.payload.get("item_id"), pending.payload.get("price"),
                pending.payload.get("account_pk"),
            )
        else:
            reply = f"未知操作：{pending.action}"
    except Exception as exc:  # noqa: BLE001
        logger.exception(f"执行待确认操作失败：{pending.action}")
        reply = f"执行失败：{exc}"
    finally:
        clear_pending(sender_id)
    return reply


async def _do_offline(session: Any, owner_id: int, item_ids: list[str]) -> str:
    """执行下架（走内置浏览器）。

    必须用**商品归属账号**下架：闲鱼对不属于该账号的商品会直接返回失败
    （前端批量下架接口同样要求所选账号是商品归属账号）。
    因此这里按本地商品库里的归属账号分组，逐个账号下架自己那批。
    """
    from common.models.xy_account import XYAccount
    from common.models.xy_catalog_item import XYCatalogItem
    from common.services.item_offline_service import batch_offline_items_from_xianyu

    if not item_ids:
        return "没有要下架的商品。"

    # 取商品归属账号（account_pk 指向 xy_accounts.id）
    rows = await session.execute(
        select(XYCatalogItem.item_id, XYCatalogItem.account_pk).where(
            XYCatalogItem.owner_id == owner_id,
            XYCatalogItem.item_id.in_([str(i) for i in item_ids]),
        )
    )
    owner_by_item = {str(item_id): account_pk for item_id, account_pk in rows.all()}

    # 本地库查不到归属时（如刚发布、列表未同步）退回到「唯一可用账号」；
    # 多账号时无法判断该用哪个，明确报错而不是猜一个账号乱下架。
    unknown = [str(i) for i in item_ids if str(i) not in owner_by_item]
    fallback_account = None
    if unknown:
        accounts_result = await session.execute(
            select(XYAccount).where(XYAccount.owner_id == owner_id, XYAccount.status == "active")
        )
        active_accounts = list(accounts_result.scalars().all())
        if len(active_accounts) == 1:
            fallback_account = active_accounts[0]
        elif not active_accounts:
            return "没有可用的闲鱼账号，无法下架。"
        else:
            return (
                f"有 {len(unknown)} 个商品在本地库查不到归属账号，"
                "当前有多个可用账号，无法确定用哪个下架。\n"
                "请先在客户端刷新商品同步，或到「商品管理」页面下架。"
            )

    # 归属账号 -> 该账号要下架的商品
    grouped: dict[int, list[str]] = {}
    for item_id, account_pk in owner_by_item.items():
        grouped.setdefault(int(account_pk), []).append(item_id)
    if fallback_account is not None:
        grouped.setdefault(int(fallback_account.id), []).extend(unknown)

    account_rows = await session.execute(
        select(XYAccount).where(XYAccount.id.in_(list(grouped)))
    )
    account_by_pk = {int(acc.id): acc for acc in account_rows.scalars().all()}

    total_suc = 0
    total_fail = 0
    failures: list[str] = []
    for account_pk, ids in grouped.items():
        account = account_by_pk.get(account_pk)
        if account is None:
            total_fail += len(ids)
            failures.append(f"账号记录不存在（{len(ids)} 个商品）")
            continue
        outcome = await batch_offline_items_from_xianyu(
            str(account.account_id),
            account.cookie or "",
            ids,
            account_row_id=account.id,
            owner_id=owner_id,
        )
        total_suc += int(outcome.get("suc_count", 0) or 0)
        total_fail += int(outcome.get("fail_count", 0) or 0)
        if not outcome.get("success"):
            failures.append(f"账号 {account.account_id}：{outcome.get('message') or '未知原因'}")

    if not failures:
        return f"✅ 下架完成：成功 {total_suc} 个，失败 {total_fail} 个"

    # 失败时把平台原因带出来。本地商品库可能滞后（平台已下架但本地仍标在售），
    # 此时平台会返回业务错误，直接说明原因比笼统报错有用。
    detail = "；".join(failures[:3])
    hint = ""
    if any(k in detail for k in ("不存在", "已下架", "处理异常")):
        hint = (
            "\n\n可能原因：这些商品在平台上已经下架（本地列表未及时同步）。"
            "\n可发「商品」查看本地列表，或到客户端刷新商品同步。"
        )
    return f"❌ 下架失败：成功 {total_suc} 个，失败 {total_fail} 个。{detail}{hint}"


async def _do_relist(session: Any, owner_id: int, material_ids: list[int]) -> str:
    """执行重新上架（把素材库商品发布到闲鱼）。

    用 common 层的 `execute_single_publish`（只依赖 common.*），
    而不是 backend-web 的 `PublishExecutorService`——`app` 是 backend-web
    的包，飞书指令在其它进程执行时会直接 `No module named 'app'`，
    整个「上架」指令不可用。
    """
    from common.models.product_material import ProductMaterial
    from common.models.xy_account import XYAccount
    from common.services.publish_execution_service import execute_single_publish

    if not material_ids:
        return "没有要上架的素材。"

    result = await session.execute(
        select(XYAccount).where(XYAccount.owner_id == owner_id, XYAccount.status == "active").limit(1)
    )
    account = result.scalars().first()
    if account is None:
        return "没有可用的闲鱼账号，无法上架。"

    materials_result = await session.execute(
        select(ProductMaterial).where(
            ProductMaterial.user_id == owner_id,
            ProductMaterial.id.in_(material_ids),
        )
    )
    materials = list(materials_result.scalars().all())
    if not materials:
        return "素材不存在或无权访问。"

    material_payloads = [
        {
            "id": m.id,
            "title": m.title,
            "description": m.description,
            "price": float(m.price) if m.price is not None else 0,
            "images": m.images or [],
            "category": m.category,
            "condition": m.condition,
            "postage": float(m.postage) if m.postage is not None else 0,
            "stock": m.stock,
        }
        for m in materials
    ]

    success = 0
    failed = 0
    failures: list[str] = []
    for payload in material_payloads:
        try:
            outcome = await execute_single_publish(
                session,
                owner_id,
                str(account.account_id),
                payload,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"上架素材 {payload.get('id')} 异常")
            failed += 1
            failures.append(f"{str(payload.get('title'))[:20]}：{exc}")
            continue
        if outcome.get("success"):
            success += 1
        else:
            failed += 1
            failures.append(
                f"{str(payload.get('title'))[:20]}：{outcome.get('message') or '未知原因'}"
            )

    if failed == 0:
        return f"✅ 上架完成：成功 {success} 个"
    detail = "；".join(failures[:3])
    return f"❌ 上架失败：成功 {success} 个，失败 {failed} 个。{detail}"


async def _do_reprice(
    session: Any,
    owner_id: int,
    item_id: Optional[str],
    price: Optional[float],
    account_pk: Optional[int] = None,
) -> str:
    """执行改价（走内置浏览器）。

    优先用商品归属账号：闲鱼只允许商品所属账号改价，用错账号会直接失败
    （多账号时「随便取第一个可用账号」基本必然失败）。
    """
    from common.models.xy_account import XYAccount
    from common.services.electron_account_context import (
        AccountBrowserContextError,
        get_electron_account_context,
    )

    if not item_id or not price:
        return "改价参数不完整。"

    account = None
    if account_pk:
        account = (
            await session.execute(select(XYAccount).where(XYAccount.id == int(account_pk)))
        ).scalars().first()
    if account is None:
        account = (
            await session.execute(
                select(XYAccount)
                .where(XYAccount.owner_id == owner_id, XYAccount.status == "active")
                .limit(1)
            )
        ).scalars().first()
    if account is None:
        return "没有可用的闲鱼账号，无法改价。"

    context = get_electron_account_context()
    if not context.available:
        return "内置浏览器未就绪，无法改价。"

    try:
        outcome = await context.update_product(
            str(account.account_id),
            str(item_id),
            price=price,
            show=False,
        )
    except AccountBrowserContextError as exc:
        return f"❌ 改价失败：{exc}"

    if isinstance(outcome, dict) and outcome.get("success"):
        return f"✅ 已改价到 ¥{price}"
    message = outcome.get("message") if isinstance(outcome, dict) else ""
    return f"❌ 改价失败：{message or '未知原因'}"


async def _send_to_buyer(entry: Any, content: str) -> str:
    """把内容发给指定买家（按路由条目里的账号 + 会话）。

    走 websocket 服务的发消息接口——买家会话与登录态都在那个进程里，
    后端直接调闲鱼接口发不出去。
    """
    import os

    import httpx

    base_url = (os.environ.get("WEBSOCKET_SERVICE_URL") or "http://127.0.0.1:8090").rstrip("/")
    url = f"{base_url}/internal/accounts/{entry.account_id}/send-message"

    try:
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            response = await client.post(url, json={
                "chat_id": entry.chat_id,
                "to_user_id": entry.buyer_id or None,
                "message": content,
                # 等闲鱼回执：否则「发送成功」只代表帧写出去了，
                # 被安全拦截（CSI_FORBID 等）也会显示已回复，用户以为发出去了。
                "wait_result": True,
                "wait_timeout": 10.0,
            })
            payload = response.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"回复买家失败（网络）：{exc}")
        return f"❌ 发送失败：{exc}"

    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    if payload.get("success") and data.get("send_status") != "failed":
        buyer = entry.buyer_name or "买家"
        return f"✅ 已回复「{buyer}」：{content[:60]}"

    # 失败时把原因带出来（账号未运行 / WebSocket 未连接 / 风控拦截等）
    message = data.get("send_fail_reason") or payload.get("message") or "未知原因"
    return f"❌ 回复「{entry.buyer_name or '买家'}」失败：{message}"


async def _handle_monitor_command(
    session: Any,
    owner_id: int,
    sender_id: str,
    command: str,
    rest: str,
) -> str:
    """处理监控相关指令：建任务 / 启停 / 立即执行。"""
    from common.models.monitor_task import MONITOR_TYPE_KEYWORD_NEW, MONITOR_TYPE_LABELS, MonitorTask

    target = (rest or "").strip()

    if command == "monitor_add":
        from common.services.feishu_action_handler import parse_monitor_args

        keyword, price_max = parse_monitor_args(target)
        if not keyword:
            return (
                "建监控用法：建监控 <关键词> [价格上限]\n"
                "例如：建监控 显卡 500\n\n"
                "默认监控「关键词上新」，每 10 分钟采集一次，全天生效。\n"
                "更复杂的规则（地区、想要数、排除词）请到客户端「闲鱼监控」页面配置。"
            )

        task = MonitorTask(
            owner_id=owner_id,
            created_by=owner_id,
            name=f"{keyword}监控",
            monitor_type=MONITOR_TYPE_KEYWORD_NEW,
            keyword=keyword,
            collect_pages=1,
            page_size=30,
            price_max=price_max,
            interval_minutes=10,
            active_hours_start="00:00",
            active_hours_end="23:59",
            is_enabled=True,
            account_ids=[],
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        price_desc = f"，价格上限 ¥{price_max}" if price_max else ""
        return (
            f"✅ 已创建监控任务「{task.name}」\n"
            f"关键词：{keyword}{price_desc}\n"
            f"频率：每 {task.interval_minutes} 分钟\n\n"
            f"发「跑监控 {keyword}」可立即采集一次。"
        )

    # 启停/执行都需要先定位任务
    result = await session.execute(
        select(MonitorTask)
        .where(MonitorTask.owner_id == owner_id, MonitorTask.is_deleted.is_(False))
        .order_by(desc(MonitorTask.id))
        .limit(20)
    )
    tasks = list(result.scalars().all())
    if not tasks:
        return "还没有监控任务。发「建监控 关键词」可创建一个。"

    # 按名称或关键词匹配；未指定则用最近一个任务
    matched: list[Any] = []
    if target:
        matched = [t for t in tasks if target in (t.name or "") or target in (t.keyword or "")]
    if not matched:
        matched = [tasks[0]]

    if command == "monitor_stop":
        for task in matched:
            task.is_enabled = False
        await session.commit()
        names = "、".join(t.name for t in matched[:3])
        return f"⏸ 已停用：{names}"

    if command == "monitor_start":
        for task in matched:
            task.is_enabled = True
        await session.commit()
        names = "、".join(t.name for t in matched[:3])
        return f"▶️ 已启用：{names}"

    if command == "monitor_run":
        from common.services.monitor_collector import MonitorCollector

        collector = MonitorCollector(session)
        lines: list[str] = []
        for task in matched[:3]:
            outcome = await collector.run_once(task, trigger_type="manual")
            if outcome.get("success"):
                lines.append(
                    f"✅ {task.name}：采集 {outcome.get('fetched_count', 0)} 条，"
                    f"新增 {outcome.get('new_count', 0)}，命中 {outcome.get('matched_count', 0)}"
                )
            else:
                lines.append(f"❌ {task.name}：{outcome.get('message')}")
        return "\n".join(lines)

    return "未知监控指令。"


async def _start_move_task(session: Any, owner_id: int, sender_id: str, target: str) -> str:
    """受理搬家请求。

    搬家需要抓详情 + 下载图片（单商品约 2 秒，批量更久），
    同步回复会超时，因此先受理并立即返回，后台完成后主动推送结果。
    """
    from common.services.monitor_detail_parser import parse_item_id_from_url

    item_id = parse_item_id_from_url(target)
    if not item_id:
        return (
            "没识别出商品ID。\n"
            "搬家用法：搬家 <商品链接或商品ID>\n"
            "例如：搬家 https://www.goofish.com/item?id=123456"
        )

    async def run_move() -> None:
        """后台执行搬家，完成后通过飞书推送结果。"""
        from common.db.session import async_session_maker
        from common.models.notification_channel import NotificationChannel
        from common.services.feishu_bot_service import (
            FeishuBotError,
            send_feishu_app_message,
        )
        from common.services.item_move_service import ItemMoveError, ItemMoveService

        message: str
        try:
            async with async_session_maker() as bg_session:
                service = ItemMoveService(bg_session)
                result = await service.move_one(
                    owner_id=owner_id,
                    user_id=owner_id,
                    item_id=item_id,
                    source="feishu",
                    source_ref=sender_id,
                )
            message = (
                f"✅ 搬家完成\n{result.get('title')}\n"
                f"图片 {result.get('image_count', 0)} 张，已入素材库（ID {result.get('material_id')}）"
            )
        except ItemMoveError as exc:
            message = f"❌ 搬家失败：{exc}"
        except Exception as exc:  # noqa: BLE001
            logger.exception("飞书搬家任务异常")
            message = f"❌ 搬家异常：{exc}"

        # 用同一渠道的配置把结果推回去
        try:
            async with async_session_maker() as bg_session:
                rows = await bg_session.execute(
                    select(NotificationChannel).where(
                        NotificationChannel.owner_id == owner_id,
                        NotificationChannel.channel_type.in_(["feishu", "lark"]),
                        NotificationChannel.enabled.is_(True),
                    ).limit(1)
                )
                channel = rows.scalars().first()
                config = channel.config_payload if channel and isinstance(channel.config_payload, dict) else {}
                if config.get("app_id") and config.get("app_secret") and config.get("receive_id"):
                    await send_feishu_app_message(config, message)
                else:
                    logger.warning("飞书渠道未配置应用凭证，搬家结果无法推送")
        except FeishuBotError as exc:
            logger.warning(f"搬家结果推送失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"搬家结果推送异常：{exc}")

    # 用独立线程跑：飞书回调每次都是「短命线程 + asyncio.run」，
    # 若用 asyncio.create_task，回调返回时 asyncio.run 会关闭事件循环并把
    # 这个任务取消，搬家体一行都不会执行（表现为永远收不到结果推送）。
    from common.utils.background_task import run_coroutine_in_background

    run_coroutine_in_background(run_move(), name="feishu-move")
    return f"⏳ 已开始搬家（商品 {item_id}），完成后会推送结果给你。\n\n图片下载需要一点时间，请稍等。"


async def _reply_materials(session: Any, owner_id: int) -> str:
    """素材库列表。"""
    from common.models.product_material import ProductMaterial

    count_result = await session.execute(
        select(func.count(ProductMaterial.id)).where(ProductMaterial.user_id == owner_id)
    )
    total = count_result.scalar() or 0

    result = await session.execute(
        select(ProductMaterial)
        .where(ProductMaterial.user_id == owner_id)
        .order_by(desc(ProductMaterial.id))
        .limit(8)
    )
    materials = list(result.scalars().all())
    if not materials:
        return "素材库还是空的（可在「商品搬家」或「商品发布 → 素材库」添加）"

    lines = [f"素材库 {total} 个，最近 {len(materials)} 个："]
    for m in materials:
        lines.append(f"· [{m.id}] {_clip(m.title, 24)} ¥{m.price}")
    lines.append("")
    lines.append("发「上架 <素材ID>」可重新发布")
    return "\n".join(lines)


async def _reply_item_detail(session: Any, owner_id: int, keyword: str) -> str:
    """按关键词/ID 查在售商品详情。"""
    if not keyword:
        return "请指定商品关键词或ID，例如：商品详情 显卡"

    items = await _find_items_for_action(session, owner_id, keyword)
    if not items:
        return f"没找到匹配「{keyword}」的在售商品。"

    lines = [f"匹配到 {len(items)} 个商品："]
    for item in items[:8]:
        lines.append(f"· {_clip(item.get('title'), 28)}")
        lines.append(f"  ID: {item.get('item_id')}")
    if len(items) > 8:
        lines.append(f"…还有 {len(items) - 8} 个")
    return "\n".join(lines)


async def _reply_with_ai(session: Any, owner_id: int, question: str) -> Optional[str]:
    """把自然语言问题交给 AI 回答，并附上系统数据上下文。

    未配置 AI 或调用失败时返回 None，由调用方回退到帮助文本。
    """
    from common.services.ai_provider_service import call_ai_text
    from common.services.user_ai_config_service import UserAIConfigService

    if not question.strip():
        return None

    try:
        settings = await UserAIConfigService(session).get_settings(owner_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"读取 AI 配置失败：{exc}")
        return None

    if not _is_ai_configured(settings):
        return None

    # 带上系统实时数据作为上下文，避免 AI 凭空回答
    try:
        context = await _build_data_context(session, owner_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"构造 AI 上下文失败：{exc}")
        context = "（数据上下文获取失败）"

    messages = [
        {
            "role": "system",
            "content": (
                "你是闲鱼店铺运营助手，通过飞书回答店主的问题。"
                "下面是店铺的实时数据，请基于这些数据回答，不要编造数据。"
                "回答要简短、口语化，适合手机上看，不要用 markdown 表格。\n\n"
                f"【店铺实时数据】\n{context}"
            ),
        },
        {"role": "user", "content": question},
    ]

    try:
        reply = await call_ai_text(settings, messages, max_tokens=600, temperature=0.3)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"AI 回答失败：{exc}")
        return None

    return (reply or "").strip() or None


async def _build_data_context(session: Any, owner_id: int) -> str:
    """汇总当前店铺数据，作为 AI 回答的上下文。"""
    from common.models.monitor_item import MonitorItem
    from common.models.xy_account import XYAccount
    from common.models.xy_catalog_item import XYCatalogItem
    from common.models.xy_order import XYOrder

    now = get_beijing_now_naive()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    account_result = await session.execute(
        select(XYAccount).where(XYAccount.owner_id == owner_id).order_by(XYAccount.id).limit(10)
    )
    accounts = list(result_scalars(account_result))
    account_lines = [
        f"- {acc.display_name or acc.account_id}：状态 {acc.status or '未知'}"
        for acc in accounts
    ] or ["- 暂无账号"]

    order_result = await session.execute(
        select(XYOrder)
        .where(XYOrder.owner_id == owner_id)
        .order_by(desc(XYOrder.placed_at))
        .limit(10)
    )
    orders = list(result_scalars(order_result))
    order_lines = [
        f"- {_format_time(o.placed_at)} ¥{o.amount or '-'} 状态 {o.status or '-'} "
        f"买家 {_clip(o.buyer_nick, 10)}"
        for o in orders
    ] or ["- 暂无订单"]

    item_count_result = await session.execute(
        select(func.count(XYCatalogItem.id)).where(XYCatalogItem.owner_id == owner_id)
    )
    item_count = item_count_result.scalar() or 0

    today_order_result = await session.execute(
        select(func.count(XYOrder.id)).where(
            XYOrder.owner_id == owner_id, XYOrder.placed_at >= today_start
        )
    )
    today_orders = today_order_result.scalar() or 0

    monitor_result = await session.execute(
        select(MonitorItem)
        .where(MonitorItem.owner_id == owner_id)
        .order_by(desc(MonitorItem.is_matched), desc(MonitorItem.collected_at))
        .limit(8)
    )
    monitor_items = list(result_scalars(monitor_result))
    monitor_lines = [
        f"- {m.price_text or '-'} {_clip(m.title, 26)} "
        f"{('[' + m.area + ']') if m.area else ''} "
        f"{('命中规则' if m.is_matched else '未命中')}"
        for m in monitor_items
    ] or ["- 暂无监控采集商品"]

    return (
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}\n"
        f"在售商品：{item_count} 件\n"
        f"今日订单：{today_orders} 条\n\n"
        f"账号列表：\n" + "\n".join(account_lines) + "\n\n"
        f"最近订单：\n" + "\n".join(order_lines) + "\n\n"
        f"监控采集商品：\n" + "\n".join(monitor_lines)
    )


def result_scalars(result: Any):
    """取 SQLAlchemy 查询结果的标量列表（小工具，避免重复写 .scalars().all()）。"""
    return result.scalars().all()


async def _reply_orders(session: Any, owner_id: int, limit: int) -> str:
    from common.models.xy_order import XYOrder

    limit = max(1, min(limit, 20))
    result = await session.execute(
        select(XYOrder)
        .where(XYOrder.owner_id == owner_id)
        .order_by(desc(XYOrder.placed_at), desc(XYOrder.id))
        .limit(limit)
    )
    orders = list(result.scalars().all())
    if not orders:
        return "暂无订单"

    lines = [f"最近 {len(orders)} 条订单："]
    for order in orders:
        title = _clip(_order_title(order), 22)
        lines.append(
            f"· {_format_time(order.placed_at)} ¥{order.amount or '-'} "
            f"[{order.status or '-'}] {title}"
        )
    return "\n".join(lines)


async def _reply_pending_orders(session: Any, owner_id: int) -> str:
    from common.models.xy_order import XYOrder

    # 待发货状态在库里有多种取值（与 order_service.get_pending_order_by_buyer 保持一致）
    pending_statuses = ["pending", "paid", "待发货"]
    result = await session.execute(
        select(XYOrder)
        .where(XYOrder.owner_id == owner_id, XYOrder.status.in_(pending_statuses))
        .order_by(desc(XYOrder.placed_at))
        .limit(20)
    )
    orders = list(result.scalars().all())
    if not orders:
        return "没有待发货订单 ✅"

    lines = [f"待发货 {len(orders)} 条："]
    for order in orders:
        lines.append(
            f"· {_format_time(order.placed_at)} ¥{order.amount or '-'} "
            f"{_clip(order.buyer_nick, 14)} {_clip(_order_title(order), 20)}"
        )
    return "\n".join(lines)


async def _reply_accounts(session: Any, owner_id: int) -> str:
    from common.models.xy_account import XYAccount

    result = await session.execute(
        select(XYAccount).where(XYAccount.owner_id == owner_id).order_by(XYAccount.id)
    )
    accounts = list(result.scalars().all())
    if not accounts:
        return "还没有添加账号"

    active = sum(1 for acc in accounts if acc.status == "active")
    lines = [f"账号 {len(accounts)} 个（可用 {active} 个）："]
    for acc in accounts:
        mark = "✅" if acc.status == "active" else "⚠️"
        name = acc.display_name or acc.account_id
        lines.append(f"{mark} {_clip(name, 16)} [{acc.status or '-'}]")
    return "\n".join(lines)


async def _reply_items(session: Any, owner_id: int) -> str:
    from common.models.xy_catalog_item import XYCatalogItem

    count_result = await session.execute(
        select(func.count(XYCatalogItem.id)).where(XYCatalogItem.owner_id == owner_id)
    )
    total = count_result.scalar() or 0

    result = await session.execute(
        select(XYCatalogItem)
        .where(XYCatalogItem.owner_id == owner_id)
        .order_by(desc(XYCatalogItem.id))
        .limit(5)
    )
    items = list(result.scalars().all())
    if not items:
        return "暂无在售商品"

    lines = [f"在售商品 {total} 件，最近 5 件："]
    for item in items:
        lines.append(f"· {_clip(item.title, 28)}")
    return "\n".join(lines)


async def _reply_monitor_items(session: Any, owner_id: int, limit: int) -> str:
    from common.models.monitor_item import MonitorItem

    limit = max(1, min(limit, 20))
    # 优先给命中规则的，其次按采集时间倒序
    result = await session.execute(
        select(MonitorItem)
        .where(MonitorItem.owner_id == owner_id)
        .order_by(desc(MonitorItem.is_matched), desc(MonitorItem.collected_at))
        .limit(limit)
    )
    items = list(result.scalars().all())
    if not items:
        return "监控还没有采集到商品（可在「闲鱼监控 → 监控任务」中创建任务）"

    total_result = await session.execute(
        select(func.count(MonitorItem.id)).where(MonitorItem.owner_id == owner_id)
    )
    total = total_result.scalar() or 0
    matched_result = await session.execute(
        select(func.count(MonitorItem.id)).where(
            MonitorItem.owner_id == owner_id, MonitorItem.is_matched.is_(True)
        )
    )
    matched = matched_result.scalar() or 0

    lines = [f"监控商品 {total} 条（命中 {matched} 条），最新 {len(items)} 条："]
    for item in items:
        flag = "🎯" if item.is_matched else "·"
        lines.append(
            f"{flag} {item.price_text or '-'} {_clip(item.title, 24)} "
            f"{('[' + item.area + ']') if item.area else ''}"
        )
    return "\n".join(lines)


async def _reply_monitor_tasks(session: Any, owner_id: int) -> str:
    from common.models.monitor_task import MONITOR_TYPE_LABELS, MonitorTask

    result = await session.execute(
        select(MonitorTask)
        .where(MonitorTask.owner_id == owner_id, MonitorTask.is_deleted.is_(False))
        .order_by(desc(MonitorTask.id))
        .limit(15)
    )
    tasks = list(result.scalars().all())
    if not tasks:
        return "还没有监控任务"

    lines = [f"监控任务 {len(tasks)} 个："]
    for task in tasks:
        mark = "✅" if task.is_enabled else "⏸"
        label = MONITOR_TYPE_LABELS.get(task.monitor_type, task.monitor_type)
        target = task.keyword or task.seller_nick or task.seller_id or "-"
        lines.append(
            f"{mark} {_clip(task.name, 16)} [{label}] {_clip(target, 14)} "
            f"每{task.interval_minutes}分"
        )
    return "\n".join(lines)


async def _reply_status(session: Any, owner_id: int) -> str:
    from common.models.monitor_item import MonitorItem
    from common.models.xy_account import XYAccount
    from common.models.xy_catalog_item import XYCatalogItem
    from common.models.xy_order import XYOrder

    now = get_beijing_now_naive()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    account_result = await session.execute(
        select(func.count(XYAccount.id)).where(
            XYAccount.owner_id == owner_id, XYAccount.status == "active"
        )
    )
    active_accounts = account_result.scalar() or 0

    order_result = await session.execute(
        select(func.count(XYOrder.id)).where(
            XYOrder.owner_id == owner_id, XYOrder.placed_at >= today_start
        )
    )
    today_orders = order_result.scalar() or 0

    pending_result = await session.execute(
        select(func.count(XYOrder.id)).where(
            XYOrder.owner_id == owner_id,
            XYOrder.status.in_(["pending", "paid", "待发货"]),
        )
    )
    pending_orders = pending_result.scalar() or 0

    item_result = await session.execute(
        select(func.count(XYCatalogItem.id)).where(XYCatalogItem.owner_id == owner_id)
    )
    items = item_result.scalar() or 0

    monitor_result = await session.execute(
        select(func.count(MonitorItem.id)).where(
            MonitorItem.owner_id == owner_id, MonitorItem.collected_at >= today_start
        )
    )
    today_monitor = monitor_result.scalar() or 0

    return (
        f"系统概览（{now.strftime('%m-%d %H:%M')}）\n\n"
        f"可用账号：{active_accounts}\n"
        f"今日订单：{today_orders}\n"
        f"待发货：{pending_orders}\n"
        f"在售商品：{items}\n"
        f"今日监控采集：{today_monitor}"
    )


def _order_title(order: Any) -> str:
    """订单标题：优先用快照，其次取规格名。"""
    snapshot = getattr(order, "item_snapshot", None)
    if isinstance(snapshot, dict):
        title = snapshot.get("title") or snapshot.get("item_title")
        if title:
            return str(title)
    return str(getattr(order, "spec_name", "") or getattr(order, "order_no", ""))
