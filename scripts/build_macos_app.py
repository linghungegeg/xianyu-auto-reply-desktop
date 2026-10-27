#!/usr/bin/env python3
"""macOS 上的 .app 打包脚本（Windows 侧继续用 EXE打包构建.bat）。

做法与 Windows 绿色版保持一致：**不编译**，随包带一份 CPython 运行时 + 已装好的
站点包 + 源码，Electron 直接用它跑 launcher/electron_runtime.py。

产物布局：
    懒人铺货.app/Contents/
        Info.plist                     ← 改名/换 bundle id/写版本号
        MacOS/Electron                 ← Electron 可执行文件（沿用原文件名）
        Resources/app/
            electron/ launcher/ common/ backend-web/ websocket/ scheduler/
            frontend/dist/             ← 前端构建产物（ServiceManager 固定读 frontend/dist）
            data/app.sqlite.template   ← 首次启动由 Electron 复制到用户数据目录
            .runtime/python/           ← CPython 运行时 + 其 site-packages
            python3                    ← 供 main.cjs 的 resolvePythonExecutable() 命中的包装脚本

用法：
    python3 scripts/build_macos_app.py                 # 完整打包
    python3 scripts/build_macos_app.py --skip-sign     # 只组装、不签名
    python3 scripts/build_macos_app.py --output dist-mac
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "懒人铺货"
BUNDLE_ID = "com.lanrenpuhuo.desktop"

# 拷进 .app 的源码目录。node_modules 不需要：main.cjs 只用 Node 内置模块。
SOURCE_DIRS = ("electron", "launcher", "common", "backend-web", "websocket", "scheduler")
# 这些是运行期产物，绝不能进包。
EXCLUDE_NAMES = {
    "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", ".git",
    "logs", "data", "backups", ".runtime", ".venv", "build_output", "release",
    "browser_data", "static/uploads",
}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".log", ".sqlite", ".sqlite-journal", ".env", ".orig", ".rej")


def log(message: str) -> None:
    print(f"[build-mac] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[build-mac][ERROR] {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def read_version() -> str:
    source = (REPO_ROOT / "launcher" / "version.py").read_text(encoding="utf-8")
    match = re.search(r'CURRENT_VERSION\s*=\s*"([^"]+)"', source)
    if not match:
        fail("无法从 launcher/version.py 读取 CURRENT_VERSION")
    return match.group(1)


def check_prerequisites() -> Path:
    frontend_index = REPO_ROOT / "frontend" / "dist" / "index.html"
    if not frontend_index.is_file():
        fail("缺少 frontend/dist（ServiceManager 固定从 frontend/dist 提供页面）。"
             "请先在 frontend 目录执行 npm install && npm run build:local -- --outDir dist")

    electron_app = REPO_ROOT / "node_modules" / "electron" / "dist" / "Electron.app"
    if not electron_app.is_dir():
        fail(f"缺少 Electron.app：{electron_app}。请先在仓库根目录执行 npm install。")
    return electron_app


def find_python_runtime() -> Path:
    """返回要打进包的 CPython base_prefix（不是 venv 根）。"""
    base_prefix = Path(sys.base_prefix)
    if not (base_prefix / "bin" / "python3").exists():
        candidate = base_prefix / "bin" / "python3.12"
        if not candidate.exists():
            fail(f"找不到可打包的 Python 运行时：{base_prefix}")
    return base_prefix


def find_site_packages() -> Path:
    import sysconfig

    path = Path(sysconfig.get_paths()["purelib"])
    if not path.is_dir():
        fail(f"找不到站点包目录：{path}")
    return path


def copy_tree(src: Path, dst: Path, extra_ignore: tuple[str, ...] = ()) -> None:
    shutil.copytree(
        src,
        dst,
        symlinks=True,
        ignore=shutil.ignore_patterns(*EXCLUDE_NAMES, *extra_ignore),
        dirs_exist_ok=True,
    )


def copytree_filtered(src: Path, dst: Path) -> None:
    """按名字/后缀过滤后拷贝目录（shutil 的 ignore 只按名字，这里补后缀过滤）。"""

    def _ignore(directory: str, names: list[str]) -> set[str]:
        ignored = set()
        for name in names:
            if name in EXCLUDE_NAMES or name.endswith(EXCLUDE_SUFFIXES):
                ignored.add(name)
        return ignored

    shutil.copytree(src, dst, symlinks=True, ignore=_ignore, dirs_exist_ok=True)


def rewrite_info_plist(contents: Path, version: str) -> None:
    plist_path = contents / "Info.plist"
    with plist_path.open("rb") as handle:
        info = plistlib.load(handle)
    info["CFBundleName"] = APP_NAME
    info["CFBundleDisplayName"] = APP_NAME
    info["CFBundleIdentifier"] = BUNDLE_ID
    info["CFBundleShortVersionString"] = version
    info["CFBundleVersion"] = version
    info["LSMinimumSystemVersion"] = "11.0"
    with plist_path.open("wb") as handle:
        plistlib.dump(info, handle)
    log(f"Info.plist 已更新：{APP_NAME} {version} / {BUNDLE_ID}")


def build_python_runtime(app_dir: Path) -> None:
    runtime_root = app_dir / ".runtime"
    python_home = runtime_root / "python"
    log("拷贝 Python 运行时…")
    copytree_filtered(find_python_runtime(), python_home)

    site_packages = find_site_packages()
    log(f"合并站点包 {site_packages} …")
    major, minor = sys.version_info[:2]
    target = python_home / "lib" / f"python{major}.{minor}" / "site-packages"
    target.mkdir(parents=True, exist_ok=True)
    copytree_filtered(site_packages, target)

    # main.cjs 的 resolvePythonExecutable() 会优先找 projectRoot 下的 python3。
    wrapper = app_dir / "python3"
    wrapper.write_text(
        '#!/bin/sh\n'
        'HERE="$(cd "$(dirname "$0")" && pwd)"\n'
        'exec "$HERE/.runtime/python/bin/python3" "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    log("已写入 app/python3 包装脚本")


def create_sqlite_template(app_dir: Path, python_exe: Path) -> None:
    """生成空库模板；首次启动时由 Electron 复制到 ~/Library/Application Support。"""
    template = app_dir / "data" / "app.sqlite.template"
    template.parent.mkdir(parents=True, exist_ok=True)
    if template.exists():
        template.unlink()

    env = os.environ.copy()
    env.update({
        "LOCAL_CLIENT_MODE": "true",
        "DATABASE_BACKEND": "sqlite",
        "LOCAL_CLIENT_DATA_DIR": str(template.parent),
        "LOCAL_SQLITE_PATH": str(template),
        "PYTHONPATH": str(app_dir),
        "PYTHONIOENCODING": "utf-8",
    })
    log("生成空 SQLite 模板库…")
    result = subprocess.run(
        [str(python_exe), "-m", "common.db.init_database"],
        cwd=str(app_dir / "backend-web"),
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not template.is_file():
        print(result.stdout[-2000:], result.stderr[-2000:], sep="\n", flush=True)
        fail("生成 SQLite 模板库失败")

    # 确认模板里没有账号数据（与 Windows 打包脚本的口径一致）。
    verify = subprocess.run(
        [
            str(python_exe), "-c",
            "import sqlite3,sys;"
            "c=sqlite3.connect(sys.argv[1]);"
            "cur=c.cursor();"
            "n=cur.execute('SELECT COUNT(*) FROM xy_accounts').fetchone()[0];"
            "c.close();"
            "sys.exit(1 if n else 0)",
            str(template),
        ],
        capture_output=True,
        text=True,
    )
    if verify.returncode != 0:
        fail("SQLite 模板库包含账号数据，拒绝打进发行包")
    log("SQLite 模板库就绪（无账号数据）")


SIGN_IDENTITY_ENV = ("CODESIGN_IDENTITY", "CSC_NAME")


def sign_app(app_path: Path) -> str:
    """签名并返回使用的身份。

    默认 ad-hoc（`-`）：本机/内测可用，但**对外分发会被 Gatekeeper 拦**。
    设 COD_SIGN_IDENTITY 或 CSC_NAME（如 "Developer ID Application: Xxx (TEAMID)"）
    才会用正式证书签名 + 打 hardened runtime，之后才能公证。
    """
    identity = ""
    for key in SIGN_IDENTITY_ENV:
        value = os.environ.get(key, "").strip()
        if value:
            identity = value
            break

    subprocess.run(["xattr", "-cr", str(app_path)], check=False)
    if identity:
        log(f"使用证书签名：{identity}")
        cmd = [
            "codesign", "--force", "--deep", "--timestamp", "--options", "runtime",
            "--sign", identity,
            "--preserve-metadata=entitlements,requirements,flags,runtime",
            str(app_path),
        ]
    else:
        log("ad-hoc 签名（未公证；正式分发需 Developer ID + notarytool）…")
        cmd = [
            "codesign", "--force", "--deep", "--sign", "-",
            "--preserve-metadata=entitlements,requirements,flags,runtime",
            str(app_path),
        ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr[-2000:], flush=True)
        fail("codesign 失败")
    verify = subprocess.run(["codesign", "--verify", "--deep", str(app_path)],
                            capture_output=True, text=True)
    if verify.returncode != 0:
        print(verify.stderr[-2000:], flush=True)
        fail("签名后校验失败")
    log("签名校验通过")
    return identity


def build_app_icon(contents: Path) -> None:
    """把 launcher/assets/app-icon.ico 转成 .icns（图标源最大 256px，向上插值到 1024）。"""
    from PIL import Image

    ico_path = REPO_ROOT / "launcher" / "assets" / "app-icon.ico"
    if not ico_path.is_file():
        log("未找到 app-icon.ico，跳过图标替换（沿用 Electron 默认图标）")
        return

    source = Image.open(ico_path)
    source.size = max(source.info.get("sizes", [(256, 256)]))
    source = source.convert("RGBA").resize((1024, 1024), Image.LANCZOS)

    iconset = Path("/tmp/lanrenpuhuo.iconset")
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True)
    for size in (16, 32, 64, 128, 256, 512):
        source.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
        source.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")

    icns_path = contents / "Resources" / "app-icon.icns"
    result = subprocess.run(
        ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        log(f"iconutil 失败，跳过图标替换：{result.stderr.strip()[:200]}")
        return

    plist_path = contents / "Info.plist"
    with plist_path.open("rb") as handle:
        info = plistlib.load(handle)
    info["CFBundleIconFile"] = "app-icon.icns"
    with plist_path.open("wb") as handle:
        plistlib.dump(info, handle)
    log("已替换 app 图标")


def notarize_app(app_path: Path, identity: str) -> None:
    """上传公证并 staple。需要 APPLE_ID / APPLE_APP_PASSWORD / APPLE_TEAM_ID。"""
    if not identity:
        log("未提供签名身份，跳过公证（ad-hoc 无法公证）")
        return
    apple_id = os.environ.get("APPLE_ID", "").strip()
    password = os.environ.get("APPLE_APP_PASSWORD", "").strip()
    team_id = os.environ.get("APPLE_TEAM_ID", "").strip()
    if not (apple_id and password and team_id):
        log("缺少 APPLE_ID / APPLE_APP_PASSWORD / APPLE_TEAM_ID，跳过公证")
        return

    archive = Path("/tmp") / f"{app_path.stem}-notarize.zip"
    if archive.exists():
        archive.unlink()
    log("打包 zip 以便公证…")
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app_path), str(archive)], check=True)

    log("提交 Apple 公证（可能要几分钟）…")
    result = subprocess.run(
        ["xcrun", "notarytool", "submit", str(archive),
         "--apple-id", apple_id, "--password", password, "--team-id", team_id,
         "--wait", "--output-format", "json"],
        capture_output=True, text=True,
    )
    print(result.stdout[-1500:], result.stderr[-800:], sep="\n", flush=True)
    if result.returncode != 0 or '"status":"Accepted"' not in result.stdout.replace(" ", ""):
        log("公证未通过，产物仍是未公证版本")
        return

    log("公证通过，staple 到 app…")
    subprocess.run(["xcrun", "stapler", "staple", str(app_path)], check=False)
    archive.unlink(missing_ok=True)


def write_install_note(out_root: Path, identity: str) -> Path:
    """dmg 里附一份安装说明；未公证时必须告诉用户怎么绕过 Gatekeeper。"""
    note = out_root / "安装说明.txt"
    if identity:
        body = (
            "懒人铺货 macOS 版\n\n"
            "1. 把「懒人铺货」拖到「应用程序」\n"
            "2. 双击启动即可（已用 Developer ID 签名并公证）\n"
        )
    else:
        body = (
            "懒人铺货 macOS 版（内测包，未公证）\n\n"
            "1. 把「懒人铺货」拖到「应用程序」\n"
            "2. 首次打开若提示“无法验证开发者/已损坏”，二选一：\n"
            "   a) 右键点图标 → 打开 → 再点“打开”\n"
            "   b) 打开“终端”执行：\n"
            "      xattr -dr com.apple.quarantine \"/Applications/懒人铺货.app\"\n"
            "3. 数据目录：~/Library/Application Support/懒人铺货\n"
            "   日志目录：~/Library/Logs/懒人铺货\n"
        )
    note.write_text(body, encoding="utf-8")
    return note


def create_dmg(app_path: Path, out_root: Path, version: str) -> Path:
    """用系统自带 hdiutil 打一个 .dmg（不引入第三方依赖）。"""
    staging = out_root / "dmg-staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copytree(app_path, staging / app_path.name, symlinks=True)
    (staging / "Applications").symlink_to("/Applications")
    note = out_root / "安装说明.txt"
    if note.is_file():
        shutil.copy2(note, staging / note.name)

    dmg_path = out_root / f"{APP_NAME}-{version}-arm64.dmg"
    if dmg_path.exists():
        dmg_path.unlink()
    result = subprocess.run(
        [
            "hdiutil", "create",
            "-volname", APP_NAME,
            "-srcfolder", str(staging),
            "-ov", "-format", "UDZO",
            str(dmg_path),
        ],
        capture_output=True, text=True,
    )
    shutil.rmtree(staging, ignore_errors=True)
    if result.returncode != 0:
        log(f"hdiutil 失败：{result.stderr.strip()[:300]}")
        return Path()
    log(f"dmg 已生成：{dmg_path}（{dmg_path.stat().st_size / 1024 / 1024:.0f} MB）")
    return dmg_path


def verify_app(app_path: Path, timeout_seconds: int = 150) -> bool:
    """启动打包出来的 .app 并自检：服务健康 + 窗口加载 + 包体未被写入。

    用独立 userData（--user-data-dir）跑，避免和用户正在使用的实例抢单实例锁。
    """
    import socket
    import urllib.request

    binary = app_path / "Contents" / "MacOS" / "Electron"
    if not binary.is_file():
        fail(f"找不到可执行文件：{binary}")

    profile = Path("/tmp/lanrenpuhuo-verify-profile")
    if profile.exists():
        shutil.rmtree(profile)

    # 端口互斥：若已有客户端实例在跑，健康检查会命中它，自检会变成假通过。
    for probe_url in ("http://127.0.0.1:8089/health", "http://127.0.0.1:9000/"):
        try:
            with urllib.request.urlopen(probe_url, timeout=2) as response:
                if response.status == 200:
                    fail(f"已有客户端在运行（{probe_url} 可用），请先退出「懒人铺货」再执行自检")
        except Exception:
            pass

    bundle_before = snapshot_tree(app_path)
    log_dir = Path.home() / "Library" / "Logs" / APP_NAME
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "electron-main.log"
    log_size_before = log_path.stat().st_size if log_path.is_file() else 0
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    env["XIANYU_ELECTRON_VERIFY"] = "1"
    log("启动打包产物做自检…")
    process = subprocess.Popen(
        [str(binary), f"--user-data-dir={profile}"],
        cwd=str(app_path.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    health_urls = {
        "backend-web": "http://127.0.0.1:8089/health",
        "websocket": "http://127.0.0.1:8090/health",
        "scheduler": "http://127.0.0.1:8091/health",
        "frontend": "http://127.0.0.1:9000/",
    }
    pending = dict(health_urls)
    deadline = time.time() + timeout_seconds
    while pending and time.time() < deadline:
        for name, url in list(pending.items()):
            try:
                with urllib.request.urlopen(url, timeout=2) as response:
                    if response.status == 200:
                        log(f"  ✓ {name} 健康检查通过")
                        pending.pop(name)
            except Exception:
                pass
        if process.poll() is not None:
            break
        time.sleep(2)

    ok = not pending
    if pending:
        log(f"  ✗ 未就绪的服务：{', '.join(pending)}")

    # 日志位置：必须在 ~/Library/Logs，且本次运行确实写入了新行
    log_file = log_dir / "electron-main.log"
    log_ok = log_file.is_file() and log_file.stat().st_size > log_size_before
    log(f"  {'✓' if log_ok else '✗'} 日志写入 {log_file}")

    # 窗口：从日志里取本次调试端口，用 CDP 确认页面标题
    window_ok = False
    try:
        text = log_file.read_text(encoding="utf-8", errors="ignore")
        match = re.findall(r"调试端口 (\d+)", text)
        if match:
            port = match[-1]
            targets = json.loads(
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3).read()
            )
            window_ok = any(t.get("type") == "page" and t.get("title") == APP_NAME for t in targets)
    except Exception as exc:  # noqa: BLE001
        log(f"  ! 窗口检查异常: {exc}")
    log(f"  {'✓' if window_ok else '✗'} 主窗口已加载（标题={APP_NAME}）")

    # 自动回复决策链路：用包内 Python 跑真实 AutoReplyService（不需要闲鱼账号）
    probe_script = REPO_ROOT / "scripts" / "mac_autoreply_probe.py"
    python_exe = app_path / "Contents" / "Resources" / "app" / ".runtime" / "python" / "bin" / "python3"
    autoreply_ok = False
    if probe_script.is_file() and python_exe.is_file():
        # 解释器启动阶段（encodings 等）也会写 .pyc，脚本内的开关来不及生效，
        # 因此必须用环境变量在进程启动时就禁掉。
        probe_env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
        probe_env["PYTHONDONTWRITEBYTECODE"] = "1"
        probe = subprocess.run(
            [str(python_exe), "-B", str(probe_script), "--app", str(app_path)],
            capture_output=True, text=True, timeout=180, env=probe_env,
        )
        autoreply_ok = probe.returncode == 0
        detail = probe.stdout.strip().splitlines()[-1] if probe.stdout.strip() else probe.stderr[-200:]
        log(f"  {'✓' if autoreply_ok else '✗'} 自动回复决策链路：{detail}")
    else:
        log("  ! 跳过自动回复自检（缺少探针脚本或包内 Python）")

    probe_env_with_data = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    probe_env_with_data["PYTHONDONTWRITEBYTECODE"] = "1"
    probe_env_with_data["LOCAL_CLIENT_MODE"] = "true"
    probe_env_with_data["LOCAL_CLIENT_DATA_DIR"] = str(Path.home() / "Library" / "Application Support" / APP_NAME / "data")

    # 激活文件路径回归：必须落在 LOCAL_CLIENT_DATA_DIR，不能落到包内（否则后端读不到 → 全站 403）
    license_check = subprocess.run(
        [
            str(python_exe), "-B", "-c",
            "import sys, os; sys.path.insert(0, sys.argv[1]);"
            "from launcher.activation import _get_license_path;"
            "p = str(_get_license_path());"
            "data = os.environ['LOCAL_CLIENT_DATA_DIR'];"
            "print(p); sys.exit(0 if p.startswith(data) else 1)",
            str(app_path / "Contents" / "Resources" / "app"),
        ],
        capture_output=True, text=True, timeout=120, env=probe_env_with_data,
    )
    license_ok = license_check.returncode == 0
    log(f"  {'✓' if license_ok else '✗'} 激活文件路径：{license_check.stdout.strip() or license_check.stderr[-120:]}")

    bundle_after = snapshot_tree(app_path)
    new_files = sorted(set(bundle_after) - set(bundle_before))
    bundle_clean = not new_files
    if new_files:
        log(f"  ✗ 运行后包内新增 {len(new_files)} 个文件：{new_files[:5]}")
    else:
        log("  ✓ 运行期间没有向 .app 包体内写入文件")

    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
    shutil.rmtree(profile, ignore_errors=True)

    return ok and log_ok and window_ok and bundle_clean and autoreply_ok and license_ok


def snapshot_tree(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 macOS .app")
    parser.add_argument("--output", default="dist-mac", help="输出目录（默认 dist-mac）")
    parser.add_argument("--verify-only", metavar="APP_PATH", default="",
                        help="只做自检：验证一个已存在的 .app（例如从 dmg 装出来的那份）")
    parser.add_argument("--skip-sign", action="store_true", help="只组装，不执行 codesign/dmg")
    parser.add_argument("--verify", action="store_true",
                        help="打包后启动产物自检：服务健康 + 日志位置 + 包体未被写入")
    parser.add_argument("--with-browsers", action="store_true",
                        help="连同 ms-playwright（Chromium/patchright）一起打进去；dmg 会大 600MB 左右")
    args = parser.parse_args()

    started = time.time()
    if args.verify_only:
        target = Path(args.verify_only).expanduser().resolve()
        if not target.is_dir():
            fail(f"路径不存在：{target}")
        log(f"仅自检：{target}")
        passed = verify_app(target)
        log("自检结果：" + ("通过" if passed else "失败"))
        return 0 if passed else 1

    electron_app = check_prerequisites()
    version = read_version()

    out_root = (REPO_ROOT / args.output).resolve()
    app_path = out_root / f"{APP_NAME}.app"
    if app_path.exists():
        log(f"清理旧产物 {app_path}")
        shutil.rmtree(app_path)
    out_root.mkdir(parents=True, exist_ok=True)

    log(f"复制 Electron.app → {app_path}")
    shutil.copytree(electron_app, app_path, symlinks=True)

    contents = app_path / "Contents"
    resources = contents / "Resources"
    app_dir = resources / "app"
    app_dir.mkdir(parents=True, exist_ok=True)

    log("复制源码与前端产物…")
    for name in SOURCE_DIRS:
        source = REPO_ROOT / name
        if not source.is_dir():
            fail(f"源码目录缺失：{source}")
        copytree_filtered(source, app_dir / name)
    copytree_filtered(REPO_ROOT / "frontend" / "dist", app_dir / "frontend" / "dist")
    if args.with_browsers:
        browsers = REPO_ROOT / "ms-playwright"
        if not browsers.is_dir():
            fail(f"--with-browsers 需要先准备浏览器目录：{browsers}"
                 "（PLAYWRIGHT_BROWSERS_PATH=./ms-playwright python -m playwright install chromium）")
        log("拷贝 Playwright/Patchright 浏览器…")
        copytree_filtered(browsers, app_dir / "ms-playwright")
    shutil.copy2(REPO_ROOT / "package.json", app_dir / "package.json")

    rewrite_info_plist(contents, version)
    build_app_icon(contents)
    build_python_runtime(app_dir)
    create_sqlite_template(app_dir, app_dir / ".runtime" / "python" / "bin" / "python3")

    (app_dir / "mac-build.json").write_text(
        json.dumps({
            "app": APP_NAME,
            "version": version,
            "bundle_id": BUNDLE_ID,
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "python": sys.version.split()[0],
            "arch": os.uname().machine,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 打包后目录会带着本地 .env / 日志等敏感文件，这里再兜底扫一遍。
    leftovers = [
        str(p.relative_to(app_dir))
        for p in app_dir.rglob("*")
        if p.is_file() and (p.name == ".env" or p.name.endswith((".pyc", ".log")))
    ]
    if leftovers:
        log(f"清理兜底命中的 {len(leftovers)} 个文件")
        for rel in leftovers:
            (app_dir / rel).unlink(missing_ok=True)

    identity = ""
    if not args.skip_sign:
        identity = sign_app(app_path)
        notarize_app(app_path, identity)
    write_install_note(out_root, identity)
    if not args.skip_sign:
        create_dmg(app_path, out_root, version)

    verified = True
    if args.verify:
        verified = verify_app(app_path)
        log("自检结果：" + ("通过" if verified else "失败"))

    size_mb = sum(p.stat().st_size for p in app_path.rglob("*") if p.is_file()) / (1024 * 1024)
    log(f"完成：{app_path}")
    log(f"体积：{size_mb:.0f} MB，耗时 {time.time() - started:.0f}s")
    log(f"试运行：open \"{app_path}\"")
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
