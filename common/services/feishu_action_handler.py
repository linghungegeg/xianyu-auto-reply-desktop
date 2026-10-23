"""
飞书机器人操控指令（写操作）

设计原则：**两段式确认**——破坏性操作不直接执行。
    1. 用户说「下架 xxx」→ 机器人回待执行的操作摘要与确认提示
    2. 用户回「确认」→ 才真正执行
未确认的操作有 5 分钟有效期，且同一用户同时只保留一条待确认操作，
避免「先说要下架A、后说要下架B、再回确认」时执行错对象。

支持的写操作：
    下架 <关键词|商品ID>   把匹配的商品下架
    上架 <素材ID|关键词>   把素材库的商品重新发布
    改价 <关键词> <价格>   修改在售商品价格

读操作（无需确认）：
    商品                  在售商品列表
    素材                  素材库列表
    商品详情 <关键词|ID>   单个商品详情
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

# 待确认操作的有效期（秒）
_CONFIRM_TTL_SECONDS = 300
# 每个用户只保留一条待确认操作：sender_id -> PendingAction
_pending_actions: dict[str, "PendingAction"] = {}

# 需要二次确认的指令
CONFIRM_REQUIRED_COMMANDS = ("offline", "relist", "reprice")


@dataclass
class PendingAction:
    """一条待确认的写操作。"""

    action: str
    description: str
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def expired(self) -> bool:
        return (time.time() - self.created_at) > _CONFIRM_TTL_SECONDS


def clear_pending(sender_id: str) -> None:
    _pending_actions.pop(sender_id, None)


def get_pending(sender_id: str) -> Optional[PendingAction]:
    """取未过期的待确认操作（过期自动清理）。"""
    action = _pending_actions.get(sender_id)
    if action is None:
        return None
    if action.expired():
        _pending_actions.pop(sender_id, None)
        return None
    return action


def set_pending(sender_id: str, action: PendingAction) -> None:
    _pending_actions[sender_id] = action


def is_confirm_text(text: str) -> bool:
    """判断是否为确认指令。"""
    return (text or "").strip().lower() in ("确认", "确定", "yes", "y", "ok", "执行")


def is_cancel_text(text: str) -> bool:
    """判断是否为取消指令。"""
    return (text or "").strip().lower() in ("取消", "不", "no", "n", "算了")


# 操控指令别名 -> 标准指令（不含参数的头部词）。
# 这里**只放写操作与需要参数的读操作**；无参数的读指令（商品/订单/账号等）
# 由 feishu_command_handler.parse_command 处理，避免两处别名表冲突。
WRITE_COMMAND_ALIASES: dict[str, str] = {
    "下架": "offline",
    "offline": "offline",
    "重新上架": "relist",
    "上架": "relist",
    "relist": "relist",
    "改价": "reprice",
    "reprice": "reprice",
    "商品详情": "items_detail",
    "素材库": "materials",
    "素材": "materials",
    "搬家": "move",
    "move": "move",
    "建监控": "monitor_add",
    "新建监控": "monitor_add",
    "monitor_add": "monitor_add",
    "暂停监控": "monitor_stop",
    "停用监控": "monitor_stop",
    "monitor_stop": "monitor_stop",
    "启用监控": "monitor_start",
    "monitor_start": "monitor_start",
    "跑监控": "monitor_run",
    "执行监控": "monitor_run",
    "monitor_run": "monitor_run",
}


def parse_monitor_args(rest: str) -> tuple[str, Optional[float]]:
    """解析建监控参数：「显卡 500」-> ("显卡", 500.0)。

    价格可省略（表示不限），也可带「500内」「500以下」等后缀。
    """
    text = (rest or "").strip()
    if not text:
        return "", None
    parts = text.split()
    price: Optional[float] = None
    if len(parts) >= 2:
        candidate = parts[-1]
        price = extract_price_number(candidate)
        if price is not None:
            return " ".join(parts[:-1]).strip(), price
    return text, None


def parse_write_command(text: str) -> tuple[str, str]:
    """解析写操作指令，返回 (标准指令, 参数字符串)。

    例：「下架 显卡」-> ("offline", "显卡")
        「改价 显卡 100」-> ("reprice", "显卡 100")
    """
    raw = (text or "").strip()
    if not raw:
        return "", ""

    # 长词优先匹配（「重新上架」要先于「上架」）
    for alias in sorted(WRITE_COMMAND_ALIASES, key=len, reverse=True):
        if raw.startswith(alias):
            rest = raw[len(alias):].strip()
            return WRITE_COMMAND_ALIASES[alias], rest
    return "", ""


def parse_reprice_args(rest: str) -> tuple[str, Optional[float]]:
    """解析改价参数：「显卡 100」-> ("显卡", 100.0)。"""
    parts = (rest or "").split()
    if len(parts) < 2:
        return rest.strip(), None
    price_text = parts[-1]
    try:
        price = float(price_text)
    except ValueError:
        return " ".join(parts), None
    keyword = " ".join(parts[:-1]).strip()
    return keyword, price


def format_confirm_prompt(action: PendingAction) -> str:
    """构造确认提示文本。"""
    return (
        f"即将执行：{action.description}\n\n"
        f"回复「确认」执行，回复「取消」放弃。\n"
        f"（{_CONFIRM_TTL_SECONDS // 60} 分钟内有效）"
    )


def build_action_summary(items: list[dict[str, Any]], verb: str) -> str:
    """把待操作的商品列成摘要，便于用户核对。"""
    if not items:
        return ""
    lines = [f"{verb} {len(items)} 个商品："]
    for item in items[:5]:
        title = str(item.get("title") or "")[:26]
        price = item.get("price_text") or item.get("price") or ""
        lines.append(f"· {title} {price}".rstrip())
    if len(items) > 5:
        lines.append(f"…还有 {len(items) - 5} 个")
    return "\n".join(lines)


def extract_price_number(text: Any) -> Optional[float]:
    """从「¥158」「158元」等文本里取数字。"""
    if text is None:
        return None
    matched = re.search(r"(\d+(?:\.\d+)?)", str(text).replace(",", ""))
    return float(matched.group(1)) if matched else None
