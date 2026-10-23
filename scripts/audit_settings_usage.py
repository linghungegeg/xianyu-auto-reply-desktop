"""审计系统设置项的使用情况：哪些是本地客户端（EXE）真正需要的，哪些是死配置。

`xy_system_settings` 由本地客户端与云端 admin 共用一张表，所以「被代码引用」
不等于「本地客户端需要」——必须先排除 admin 专用页面与路由。

用法:
    python scripts/audit_settings_usage.py
"""
from __future__ import annotations

import glob
import os
import sqlite3

DB_PATH = os.path.join("data", "app.sqlite")

# 本地客户端运行时会加载的代码；admin 页面与 admin 路由不计入
RUNTIME_GLOBS = (
    "common/**/*.py",
    "websocket/**/*.py",
    "scheduler/**/*.py",
    "backend-web/app/services/**/*.py",
    "backend-web/app/api/routes/*.py",
    "electron/*.cjs",
    "frontend/src/api/*.ts",
    "frontend/src/utils/*.ts",
    "frontend/src/pages/**/*.tsx",
    "frontend/src/config/*.ts",
)

# 这些文件属于云端 admin 体系，本地客户端不会走到
ADMIN_MARKERS = ("settings/Settings.tsx", "pages/admin", "AdminRoutes")


def is_admin_only(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return any(marker in normalized for marker in ADMIN_MARKERS)


def main() -> int:
    con = sqlite3.connect(DB_PATH)
    all_keys = [row[0] for row in con.execute("select key from xy_system_settings")]
    con.close()

    targets: list[str] = []
    for pattern in RUNTIME_GLOBS:
        targets.extend(glob.glob(pattern, recursive=True))
    runtime_files = [t for t in targets if not is_admin_only(t)]

    used: dict[str, list[str]] = {}
    for path in runtime_files:
        try:
            text = open(path, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        for key in all_keys:
            if f"'{key}'" in text or f'"{key}"' in text:
                used.setdefault(key, []).append(os.path.basename(path))

    unused = [k for k in all_keys if k not in used]
    print(f"设置总数: {len(all_keys)}")
    print(f"非 admin 运行时代码引用: {len(used)}")
    print(f"仅 admin/云端引用（本地客户端不读）: {len(unused)}\n")

    groups: dict[str, list[str]] = {}
    for key in unused:
        groups.setdefault(key.split(".")[0], []).append(key)
    for prefix in sorted(groups):
        print(f"  {prefix} ({len(groups[prefix])}): {', '.join(sorted(groups[prefix]))}")

    print("\n=== 被引用的设置（本地运行时确实读取）===")
    for key in sorted(used):
        print(f"  {key:42s} {', '.join(sorted(set(used[key]))[:3])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
