"""
飞书回复买家：消息路由表（跨进程共享）

问题：闲鱼来消息会推送到飞书，用户在飞书回复时要能**准确对应到那个买家**。
直接转发文本有回错人的风险（同时收到多个买家消息时），因此采用编号路由：

    通知里带短编号：  【闲鱼消息】#A1 买家：张三 ...
    用户回复：        #A1 有货的，今天发
    -> 按 #A1 查出 (账号, chat_id, 买家) 并发送

为什么必须落库，而不能用进程内字典：
- 编号由 **websocket 进程**登记（auto_reply_service 收到买家消息时），
  而飞书长连接跑在 **backend-web 进程**（用户回复时按编号查买家）。
  进程内字典在两个进程之间互不可见——实测：一个进程登记 #A1 后，
  另一个进程 resolve("A1") 恒为 None，用户每次回复都得到
  「编号找不到对应消息」，整个「在飞书里回复买家」功能不可用。
- 故路由存到跨进程共享的存储：本地客户端落 SQLite（xy_local_cache），
  云端用 Redis，统一由 common.db.redis_client.get_redis_client() 提供。

设计要点：
- 编号按**账号**分组递增（A、B、C…），一眼能看出是哪个账号的消息
- 账号字母与递增序号**同样落库**：否则进程重启后编号从头开始，
  旧通知里的 #A1 会指向新买家——这正是本设计要避免的「回错人」
- 24 小时有效期：过期不允许回复，避免「翻出旧消息回复」发错
- 未带编号的文本不当作买家回复（避免误发），由指令处理器按指令解析

编号不重复的保证：
- 条目、序号、字母索引都带 TTL，且条目 TTL 最短，故任何存活条目的编号
  都不可能被后续消息复用（序号在条目过期后仍继续递增一小时）
- 字母索引用「原子占位」分配（set nx），多账号并发登记不会撞同一个字母
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

# 路由条目有效期（秒）：24 小时
_ROUTE_TTL_SECONDS = 24 * 3600
# 单账号编号计数的保留时间：略长于条目有效期，避免旧编号被重新使用
_SEQ_TTL_SECONDS = _ROUTE_TTL_SECONDS + 3600
# 账号字母索引的保留时间：远长于条目有效期，保证同一账号的字母稳定、
# 且不会与其它账号撞字母
_LETTER_TTL_SECONDS = 30 * 24 * 3600
# 字母索引探测上限（账号数远超此值时停止分配，避免异常情况下无限循环）
_MAX_ACCOUNT_INDEX = 512

_KEY_PREFIX = "feishu_route"

# 测试用的存储替身（None 表示用真实的跨进程存储）
_store_override: Any | None = None


@dataclass
class RouteEntry:
    """一条「通知编号 -> 买家会话」的映射。"""

    code: str
    account_id: str
    chat_id: str
    buyer_name: str
    buyer_id: str = ""
    item_id: str = ""
    item_title: str = ""
    created_at: float = field(default_factory=time.time)

    def expired(self) -> bool:
        return (time.time() - self.created_at) > _ROUTE_TTL_SECONDS

    def to_json(self) -> str:
        return json.dumps(
            {
                "code": self.code,
                "account_id": self.account_id,
                "chat_id": self.chat_id,
                "buyer_name": self.buyer_name,
                "buyer_id": self.buyer_id,
                "item_id": self.item_id,
                "item_title": self.item_title,
                "created_at": self.created_at,
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, raw: Any) -> Optional["RouteEntry"]:
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        try:
            return cls(
                code=str(data.get("code") or ""),
                account_id=str(data.get("account_id") or ""),
                chat_id=str(data.get("chat_id") or ""),
                buyer_name=str(data.get("buyer_name") or ""),
                buyer_id=str(data.get("buyer_id") or ""),
                item_id=str(data.get("item_id") or ""),
                item_title=str(data.get("item_title") or ""),
                created_at=float(data.get("created_at") or time.time()),
            )
        except (TypeError, ValueError):
            return None


def set_store_for_tests(store: Any | None) -> None:
    """注入存储替身（仅测试用；传 None 恢复真实存储）。"""
    global _store_override
    _store_override = store


async def _get_store() -> Any:
    """取跨进程共享存储（本地 SQLite / 云端 Redis，由配置自动选择）。"""
    if _store_override is not None:
        return _store_override
    from common.db.redis_client import get_redis_client

    return await get_redis_client()


def _entry_key(code: str) -> str:
    return f"{_KEY_PREFIX}:entry:{code}"


def _seq_key(account_id: str) -> str:
    return f"{_KEY_PREFIX}:seq:{account_id}"


def _letter_key(index: int) -> str:
    return f"{_KEY_PREFIX}:letter:{index}"


def _account_letter(index: int) -> str:
    """把账号序号映射成字母（0->A, 1->B, … 25->Z, 26->AA）。"""
    letters = ""
    index += 1
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


async def _resolve_account_letter(store: Any, account_id: str) -> str:
    """取该账号的字母（首次出现时原子占位分配，之后保持稳定）。

    用 set(nx=True) 占位：本地模式是 INSERT OR IGNORE、云端是 SETNX，
    都是原子的，因此多个账号并发登记不会拿到同一个字母。
    """
    for index in range(_MAX_ACCOUNT_INDEX):
        key = _letter_key(index)
        existing = await store.get(key)
        if existing == account_id:
            return _account_letter(index)
        if existing:
            continue
        claimed = await store.set(key, account_id, nx=True, ex=_LETTER_TTL_SECONDS)
        if claimed:
            return _account_letter(index)
        # 占位失败说明刚被别的账号抢走，继续探测下一个索引
    logger.warning(f"飞书回复路由：账号字母索引已用满（>{_MAX_ACCOUNT_INDEX}），{account_id} 退回 Z")
    return "Z"


async def _next_seq(store: Any, account_id: str) -> int:
    """取该账号的下一个编号序号。

    编号必须单调递增且不重复：进程重启后若从头开始，旧通知里的编号会
    指向新买家。序号落库即解决。同一账号的消息由同一个 websocket 实例
    串行处理，故这里的「读-改-写」不会被并发打断。
    """
    key = _seq_key(account_id)
    raw = await store.get(key)
    try:
        current = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        current = 0
    nxt = current + 1
    await store.set(key, str(nxt), ex=_SEQ_TTL_SECONDS)
    return nxt


async def register_message(
    *,
    account_id: str,
    chat_id: str,
    buyer_name: str,
    buyer_id: str = "",
    item_id: str = "",
    item_title: str = "",
) -> str:
    """为一条新消息登记路由，返回通知里要显示的编号（如 A1）。

    同一账号按到达顺序递增编号；账号按首次出现顺序分配字母。
    """
    store = await _get_store()
    letter = await _resolve_account_letter(store, account_id)
    seq = await _next_seq(store, account_id)
    code = f"{letter}{seq}"

    entry = RouteEntry(
        code=code,
        account_id=account_id,
        chat_id=chat_id,
        buyer_name=buyer_name,
        buyer_id=buyer_id,
        item_id=item_id,
        item_title=item_title,
    )
    await store.set(_entry_key(code), entry.to_json(), ex=_ROUTE_TTL_SECONDS)
    return code


async def resolve(code: str) -> Optional[RouteEntry]:
    """按编号取路由（过期返回 None）。"""
    normalized = (code or "").strip().upper()
    if not normalized:
        return None
    store = await _get_store()
    raw = await store.get(_entry_key(normalized))
    if raw is None:
        return None
    entry = RouteEntry.from_json(raw)
    if entry is None:
        return None
    # 存储的 TTL 是主要保障；这里再兜一层，防止 TTL 未被遵守时用到旧路由
    if entry.expired():
        await store.delete(_entry_key(normalized))
        return None
    return entry


def extract_code(text: str) -> tuple[Optional[str], str]:
    """从回复文本里取出编号与正文。

    ``#A1 有货的`` -> ("A1", "有货的")
    未带编号 -> (None, 原文)
    """
    raw = (text or "").strip()
    if not raw.startswith("#"):
        return None, raw

    parts = raw.split(None, 1)
    code = parts[0][1:].strip()
    if not code or not code.isalnum():
        return None, raw
    body = parts[1].strip() if len(parts) > 1 else ""
    return code.upper(), body


async def reset_all() -> None:
    """清空路由表（测试用）。

    条目、序号、字母索引都要删：只删字母会让旧编号仍可解析，
    后续登记的编号又会从 1 开始覆盖它们，测试之间互相污染。
    """
    store = await _get_store()
    for index in range(_MAX_ACCOUNT_INDEX):
        key = _letter_key(index)
        owner = await store.get(key)
        if owner is None:
            continue
        letter = _account_letter(index)
        raw_seq = await store.get(_seq_key(str(owner)))
        try:
            last_seq = int(raw_seq) if raw_seq is not None else 0
        except (TypeError, ValueError):
            last_seq = 0
        for seq in range(1, last_seq + 1):
            await store.delete(_entry_key(f"{letter}{seq}"))
        await store.delete(_seq_key(str(owner)))
        await store.delete(key)


async def stats() -> dict[str, Any]:
    """当前路由表状态（排查用）。"""
    store = await _get_store()
    accounts: list[str] = []
    for index in range(_MAX_ACCOUNT_INDEX):
        owner = await store.get(_letter_key(index))
        if owner:
            accounts.append(str(owner))
    return {"store": type(store).__name__, "accounts": len(accounts), "account_ids": accounts}
