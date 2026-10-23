"""审计全部系统设置项在「本地客户端（EXE）」里的可见性与实际使用情况。

用户要的是**全客户端**的开关梳理（不只是支付）。判定分两个独立维度：

A. 可见性：本地客户端 UI 里能否看到/修改
   - `Settings.tsx` 里 `showLocalExecutionSettings` 分支（EXE 用户可见）
   - `user?.is_admin &&` 分支（只有云端 admin 或本地管理员可见）
B. 使用：运行时代码是否真的读取该键
   - 排除纯读写层（`system_setting_service.py`、`system_settings.py` 只是通用 CRUD）
   - 区分「本地客户端进程会走到」与「仅云端 admin 走」

用法:
    python scripts/audit_settings_full.py
"""
from __future__ import annotations

import glob
import os
import re
import sqlite3

DB_PATH = os.path.join("data", "app.sqlite")
SETTINGS_PAGE = "frontend/src/pages/settings/Settings.tsx"

# 通用读写层与声明层：包含几乎全部键，任何键都会"命中"，不能作为使用证据
GENERIC_LAYERS = (
    "system_setting_service.py",   # 默认值表（105/106 键）
    "routes\\system_settings.py",
    "routes/system_settings.py",
    "init_database.py",            # 建表与默认值
    "local_sqlite.py",
    "api/settings.ts",             # 前端设置 API 层
    "types/index.ts",              # TS 类型声明（84/106 键）
    "_exports.py",
)

# 运行时消费方（本地客户端进程会加载）
RUNTIME_GLOBS = (
    "common/**/*.py",
    "websocket/**/*.py",
    "scheduler/**/*.py",
    "backend-web/app/services/**/*.py",
    "backend-web/app/api/routes/*.py",
    "electron/*.cjs",
    "frontend/src/**/*.ts",
    "frontend/src/**/*.tsx",
)

ADMIN_MARKERS = ("pages/admin", "AdminRoutes", "settings/Settings.tsx")


def is_generic(path: str) -> bool:
    normalized = path.replace("/", "\\")
    return any(marker.replace("/", "\\") in normalized for marker in GENERIC_LAYERS)


def is_admin_only(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return any(marker in normalized for marker in ADMIN_MARKERS)


def visible_to_exe_user(settings_source: str, key: str) -> bool:
    """该键是否出现在 EXE 用户可见的本地执行设置分支里。"""
    # renderLocalExecutionSettings + 代理设置卡片用到的键
    exe_visible = {
        "password_login.mode",
        "captcha.slider_mode",
        "account.face_verify_timeout_disable",
        "proxy.api_url",
        "proxy.enabled",
    }
    return key in exe_visible


def main() -> int:
    con = sqlite3.connect(DB_PATH)
    keys = [row[0] for row in con.execute("select key from xy_system_settings order by key")]
    con.close()

    runtime_files: list[str] = []
    for pattern in RUNTIME_GLOBS:
        runtime_files.extend(glob.glob(pattern, recursive=True))
    # 通用读写层不计入证据
    evidence_files = [f for f in runtime_files if not is_generic(f)]

    used_by: dict[str, set[str]] = {}
    for path in evidence_files:
        try:
            text = open(path, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        for key in keys:
            # 三种访问形态：
            # 1) settings['ai.text.api_key'] / dict.get("ai.failover_enabled") → 字符串键
            # 2) settings.registration_enabled → 点号访问（TS 里常见）
            # 3) (result as { changed_count?: number }) 这类类型标注不算使用
            bare = key.split(".")[-1]
            dot_hit = (
                f"settings.{bare}" in text
                or f"settings?.{bare}" in text
            )
            str_hit = f"'{key}'" in text or f'"{key}"' in text
            if not (dot_hit or str_hit):
                continue
            # 点号命中必须排除：裸词恰好与某个更短的键同名（如 days/week）
            if dot_hit and not str_hit:
                # 只有当该 key 确实以这个裸词结尾、且文件里出现完整前缀时才认
                if key.count(".") >= 1 and f".{bare}" not in text:
                    continue
            used_by.setdefault(key, set()).add(path.replace("\\", "/"))

    rows = []
    for key in keys:
        files = used_by.get(key, set())
        real_files = {f for f in files if not is_admin_only(f)}
        rows.append(
            {
                "key": key,
                "exe_visible": visible_to_exe_user("", key),
                "used_by_runtime": bool(real_files),
                "samples": sorted(real_files)[:2],
                "only_admin": bool(files) and not real_files,
            }
        )

    total = len(rows)
    exe_visible = [r for r in rows if r["exe_visible"]]
    used_runtime = [r for r in rows if r["used_by_runtime"]]
    dead = [r for r in rows if not r["used_by_runtime"] and not r["only_admin"]]

    print(f"设置总数: {total}")
    print(f"EXE 用户界面可见: {len(exe_visible)}")
    print(f"本地运行时确实读取: {len(used_runtime)}")
    print(f"仅 admin 页面引用: {len([r for r in rows if r['only_admin']])}")
    print(f"无任何消费方（真死配置）: {len(dead)}\n")

    print("=== EXE 用户可见的设置 ===")
    for r in exe_visible:
        print(f"  {r['key']}")

    if dead:
        print("\n=== 无消费方（可考虑清理）===")
        for r in dead:
            print(f"  {r['key']}")

    print("\n=== 本地运行时读取（按前缀分组）===")
    groups: dict[str, list] = {}
    for r in used_runtime:
        groups.setdefault(r["key"].split(".")[0], []).append(r["key"])
    for prefix in sorted(groups):
        print(f"\n[{prefix}] {len(groups[prefix])}")
        for key in sorted(groups[prefix]):
            print(f"  {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
