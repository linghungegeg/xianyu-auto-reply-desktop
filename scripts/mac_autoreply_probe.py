#!/usr/bin/env python3
"""在打包产物自带的 Python 运行时里跑一遍自动回复的**决策链路**（不需要真实闲鱼账号）。

它做的事：
    1. 用 .app 里的模板库复制一份临时 SQLite；
    2. 造一个账号 + 一条关键词规则 + 一条默认回复；
    3. 调用真实的 `AutoReplyService.get_keyword_reply()` / `get_default_reply()`，
       断言返回内容符合预期。

这不是替代端到端（真实 IM 收发），而是证明：打包进 .app 的 Python 运行时、
site-packages、ORM/DB 层与自动回复业务代码，能在 macOS 上真实跑起来。

用法（必须用 .app 自带的 python 执行）：
    APP=dist-mac/懒人铺货.app
    PYTHONPATH="$PWD/$APP/Contents/Resources/app:$PWD/$APP/Contents/Resources/app/websocket" \
    "$APP/Contents/Resources/app/.runtime/python/bin/python3" scripts/mac_autoreply_probe.py --app "$APP"
"""
from __future__ import annotations

import sys

# 必须最先执行：探针直接跑包内 Python，若不关掉字节码缓存，
# 会在 .app 的运行时目录里生成几百个 __pycache__，破坏签名封印。
sys.dont_write_bytecode = True

import argparse
import asyncio
import os
import shutil
import tempfile
from pathlib import Path

ACCOUNT_ID = "probe_mac_account"


async def seed_database(session) -> None:
    """用 ORM 造数据：屏蔽列的 Python 侧默认值，避免裸 SQL 撞 NOT NULL。"""
    from common.models.default_reply import DefaultReply
    from common.models.xy_account import XYAccount
    from common.models.xy_keyword_rule import XYKeywordRule

    account = XYAccount(
        owner_id=1,
        account_id=ACCOUNT_ID,
        display_name="探针账号",
        cookie="unb=probe; cookie2=probe",
        login_method="cookie",
        status="active",
    )
    session.add(account)
    await session.flush()

    session.add(XYKeywordRule(
        owner_id=1,
        account_pk=account.id,
        keyword="发货",
        reply_content="关键词命中：今天 18 点前发出",
        reply_type="text",
        priority=100,
        is_active=True,
    ))
    session.add(DefaultReply(
        account_id=ACCOUNT_ID,
        item_id=None,
        enabled=True,
        reply_type="text",
        reply_content="默认回复：稍等，马上回你",
        reply_once=False,
    ))
    await session.commit()


async def run_probe(db_path: Path) -> int:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.services.xianyu.auto_reply_service import AutoReplyService

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    failures = []
    async with session_maker() as session:
        await seed_database(session)
        service = AutoReplyService(ACCOUNT_ID, xianyu_instance=None)

        keyword_reply = await service.get_keyword_reply(
            session,
            send_user_name="买家A",
            send_user_id="buyer_probe",
            send_message="你好，什么时候发货？",
            item_id=None,
        )
        print(f"关键词回复 => {keyword_reply!r}")
        if not keyword_reply or "18 点前发出" not in keyword_reply:
            failures.append("关键词规则未命中")

        default_reply = await service.get_default_reply(
            session,
            send_user_name="买家A",
            send_user_id="buyer_probe",
            send_message="在吗",
            chat_id="chat_probe",
            item_id=None,
        )
        print(f"默认回复 => {default_reply!r}")
        if not default_reply or "稍等" not in default_reply:
            failures.append("默认回复未命中")

        # 系统消息应被跳过（不回复），这是链路里的过滤分支
        skipped = await service.get_keyword_reply(
            session,
            send_user_name="买家A",
            send_user_id="buyer_probe",
            send_message="[你已确认收货，交易成功]",
            item_id=None,
        )
        print(f"系统消息 => {skipped!r}")

    await engine.dispose()
    if failures:
        print("自检失败: " + "；".join(failures), file=sys.stderr)
        return 1
    print("自动回复决策链路自检通过")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", default="dist-mac/懒人铺货.app", help=".app 路径")
    args = parser.parse_args()

    app_dir = Path(args.app).resolve() / "Contents" / "Resources" / "app"
    template = app_dir / "data" / "app.sqlite.template"
    if not template.is_file():
        print(f"找不到模板库：{template}", file=sys.stderr)
        return 1

    workdir = Path(tempfile.mkdtemp(prefix="lanren-autoreply-probe-"))
    db_path = workdir / "app.sqlite"
    shutil.copy2(template, db_path)

    os.environ.update({
        "LOCAL_CLIENT_MODE": "true",
        "DATABASE_BACKEND": "sqlite",
        "LOCAL_CLIENT_DATA_DIR": str(workdir),
        "LOCAL_SQLITE_PATH": str(db_path),
        "STATIC_DIR": str(workdir / "static"),
        "PYTHONIOENCODING": "utf-8",
    })
    for path in (str(app_dir), str(app_dir / "websocket")):
        if path not in sys.path:
            sys.path.insert(0, path)

    print(f"临时库: {db_path}")
    code = asyncio.run(run_probe(db_path))
    shutil.rmtree(workdir, ignore_errors=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
