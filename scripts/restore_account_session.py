"""恢复 Electron 账号分区登录态：回灌数据库 Cookie 并重载账号页面。

Electron 重启或长时间运行后，``persist:<account_id>`` 分区的登录态会先于数据库
Cookie 过期，导致改价/详情等 bridge 调用返回 ``FAIL_SYS_SESSION_EXPIRED``。
只回灌 cookie 不重载页面时，页面内已加载的登录态仍是旧的，必须再调 ``/open``。

用法:
    python scripts/restore_account_session.py [account_id]
"""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DB_PATH = PROJECT_ROOT / "data" / "app.sqlite"


def load_cookie(account_id: str) -> str:
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "select cookie from xy_accounts where account_id = ?",
        (account_id,),
    ).fetchone()
    con.close()
    if not row or not row[0]:
        raise SystemExit(f"本地库找不到账号 {account_id} 的 Cookie")
    return row[0]


def inherit_bridge_env() -> None:
    """bridge 的 URL 与 token 由 Electron 启动时随机生成并只注入后端进程环境。

    本脚本在独立 shell 中运行，需要从运行中的后端进程读取这两个变量。
    """
    import os

    if os.getenv("ELECTRON_ACCOUNT_BRIDGE_URL") and os.getenv("ELECTRON_ACCOUNT_BRIDGE_TOKEN"):
        return

    import psutil

    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if not proc.info.get("name", "").lower().startswith("python"):
            continue
        if "backend-web" not in " ".join(cmdline):
            continue
        try:
            env = proc.environ()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        url = env.get("ELECTRON_ACCOUNT_BRIDGE_URL")
        token = env.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN")
        if url and token:
            os.environ["ELECTRON_ACCOUNT_BRIDGE_URL"] = url
            os.environ["ELECTRON_ACCOUNT_BRIDGE_TOKEN"] = token
            print(f"[信息] 已从后端进程 PID={proc.pid} 继承 bridge 凭证 ({url})")
            return

    raise SystemExit("未找到可用的 bridge 凭证（请确认应用与后端已启动）")


async def main() -> int:
    account_id = sys.argv[1] if len(sys.argv) > 1 else "2650048193"
    inherit_bridge_env()
    cookie = load_cookie(account_id)
    print(f"[信息] 账号={account_id} cookie长度={len(cookie)}")

    from common.services.electron_account_context import get_electron_account_context

    client = get_electron_account_context()
    if not client.available:
        print("[失败] bridge 不可用（ELECTRON_ACCOUNT_BRIDGE_URL/TOKEN 缺失）")
        return 1

    print("[步骤1] 回灌 Cookie 到账号分区 ...")
    try:
        result = await client.sync_cookies(account_id, cookie)
        print(f"         {result}")
    except Exception as exc:
        print(f"[失败] 回灌 Cookie 失败: {type(exc).__name__}: {exc}")
        return 1

    print("[步骤2] 重载账号页面（只回灌不重载，页面内登录态仍是旧的）...")
    try:
        state = await client.open_item(account_id, "1080320408723", show=True)
        print(f"         {state}")
    except Exception as exc:
        print(f"[失败] 重载页面失败: {type(exc).__name__}: {exc}")
        return 1

    print("[步骤3] 验证登录态：读取商品编辑详情 ...")
    await asyncio.sleep(3)
    try:
        detail = await client.call_mtop(
            account_id,
            "mtop.idle.pc.backend.idleitem.editdetail",
            {"itemId": "1080320408723"},
        )
        ret = detail.get("ret") if isinstance(detail, dict) else None
        print(f"         ret={ret}")
        if isinstance(ret, list) and any("SUCCESS" in str(x) for x in ret):
            print("[成功] 登录态已恢复，改价/编辑可正常调用")
            return 0
        print("[警告] 仍未返回 SUCCESS，请人工在内置浏览器窗口确认登录状态")
        return 1
    except Exception as exc:
        print(f"[警告] 验证调用失败: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
