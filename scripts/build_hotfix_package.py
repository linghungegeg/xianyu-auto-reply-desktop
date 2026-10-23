# -*- coding: utf-8 -*-
"""生成客户端热更包（hotfix zip + manifest）。

用途
----
配合客户端「强制更新」通道：只下发业务代码，不含 Python 运行时与用户数据。
服务端把产出的 zip 放到更新服务器目录，并在 version.json 里加 hotfix 字段即可。

用法
----
    python scripts/build_hotfix_package.py <release_dir> [--version 3.0.1] [--out release]

    release_dir: 打包脚本产出的目录，如 release\\懒人铺货
    --version  : 目标版本号（默认读 release_dir/../launcher/version.py 或 launcher/version.pyc 附近的版本文件）
    --out      : 输出目录（默认 release_dir 的上一级）

产出
----
    <out>/hotfix-v<version>.zip     热更包（含 manifest.json）
    <out>/hotfix-v<version>.json    可直接粘进 version.json 的 hotfix 片段

安全约束（与客户端 hotfix_service 的白名单严格对应）
--------------------------------------------------
- 只收 common / backend-web / websocket / scheduler / frontend / electron / launcher
- 排除 Lib / DLLs / data / logs / __pycache__ / node_modules
- 每个文件记录 MD5，客户端应用前逐个校验
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import zipfile
import marshal
import types
import subprocess
import importlib.util
from pathlib import Path

# 与 backend-web/app/services/hotfix_service.py 的白名单保持一致
ALLOWED_ROOTS = {
    "common",
    "backend-web",
    "websocket",
    "scheduler",
    "frontend",
    "electron",
    "launcher",
}
FORBIDDEN_DIRS = {"__pycache__", "node_modules", ".git", "logs", "data"}

# 打包进热更包的前端子目录（只带 dist，不带源码与 node_modules）
FRONTEND_SUBDIR = "dist"

# 单文件大小上限，与客户端一致
MAX_SINGLE_FILE_BYTES = 64 * 1024 * 1024


def md5_of_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def iter_hotfix_files(release_dir: Path):
    """遍历需要打进热更包的文件，产出 (相对路径, 绝对路径)。"""
    for root_name in sorted(ALLOWED_ROOTS):
        root_path = release_dir / root_name
        if not root_path.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root_path):
            # 原地过滤，避免走进被排除的目录
            dirnames[:] = [d for d in dirnames if d not in FORBIDDEN_DIRS]
            current = Path(dirpath)
            # frontend 只带 dist
            if root_name == "frontend":
                rel_to_frontend = current.relative_to(root_path)
                first = rel_to_frontend.parts[0] if rel_to_frontend.parts else ""
                if first and first != FRONTEND_SUBDIR:
                    dirnames[:] = []
                    continue
            for name in filenames:
                if name.endswith(".hotfix_tmp"):
                    continue
                abs_path = current / name
                try:
                    if abs_path.stat().st_size > MAX_SINGLE_FILE_BYTES:
                        print(f"  [skip] 超过单文件上限: {abs_path}")
                        continue
                except OSError:
                    continue
                rel_path = abs_path.relative_to(release_dir).as_posix()
                yield rel_path, abs_path


def read_version(release_dir: Path, override: str | None) -> str:
    """确定版本号：命令行 > release_dir/version.txt > 源码 launcher/version.py。"""
    if override:
        return override.strip().lstrip("vV")

    version_txt = release_dir / "data" / "version.txt"
    if version_txt.exists():
        text = version_txt.read_text(encoding="utf-8").strip()
        if text:
            return text.lstrip("vV")

    version_py = release_dir / "launcher" / "version.py"
    if version_py.exists():
        for line in version_py.read_text(encoding="utf-8").splitlines():
            if line.startswith("CURRENT_VERSION"):
                _, _, value = line.partition("=")
                return value.strip().strip('"').strip("'").lstrip("vV")

    version_pyc = release_dir / "launcher" / "version.pyc"
    if version_pyc.is_file():
        code = marshal.loads(version_pyc.read_bytes()[16:])
        versions = [value for value in code.co_consts if isinstance(value, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value)]
        if len(versions) == 1:
            return versions[0]
    raise ValueError("无法确认发布目录的版本号")


def resolve_release_dir(raw: Path) -> Path:
    """容忍两种传参：包根目录（含 resources/app）或业务代码目录本身。

    热更包相对路径必须与客户端项目根一致（客户端在 resources/app 下就地覆盖），
    所以这里统一归一化到含 common/ 的那一层。
    """
    if (raw / "common").is_dir():
        return raw
    nested = raw / "resources" / "app"
    if (nested / "common").is_dir():
        return nested
    return raw






def validate_release_source(release_dir: Path, source_root: Path, version: str) -> dict[str, str]:
    if read_version(release_dir, None) != version or read_version(source_root, None) != version:
        raise ValueError("源码、整包与热更目标版本不一致，请重新完整构建")
    source_hashes = {}
    for root_name in sorted(ALLOWED_ROOTS - {"frontend"}):
        for source in (source_root / root_name).rglob("*"):
            if not source.is_file() or source.suffix not in {".py", ".cjs"}:
                continue
            if any(part in FORBIDDEN_DIRS for part in source.relative_to(source_root).parts):
                continue
            relative = source.relative_to(source_root)
            destination = release_dir / relative
            raw = source.read_bytes()
            if source.suffix == ".py":
                bytecode = destination.with_suffix(".pyc")
                if bytecode.is_file():
                    content = bytecode.read_bytes()
                    if content[:4] != importlib.util.MAGIC_NUMBER:
                        raise ValueError(f"运行时版本不一致：{relative}")
                    actual = marshal.loads(content[16:])
                    expected = compile(raw, actual.co_filename, "exec", dont_inherit=True, optimize=0)
                    if actual != expected:
                        raise ValueError(f"整包仍含旧代码：{relative}")
                elif not destination.is_file() or destination.read_bytes() != raw:
                    raise ValueError(f"整包源码缺失或过旧：{relative}")
            elif not destination.is_file() or destination.read_bytes() != raw:
                raise ValueError(f"整包主程序缺失或过旧：{relative}")
            source_hashes[relative.as_posix()] = hashlib.sha256(raw).hexdigest()
    for relative in ["electron/main.cjs", "backend-web/app/api/routes/version.py", "common/services/order_service.py", "websocket/app/services/shipping/confirm_service.py"]:
        if relative not in source_hashes:
            raise ValueError(f"必要更新文件缺失：{relative}")
    frontend_source = source_root / "frontend" / "dist-local"
    if not (frontend_source / "index.html").is_file():
        raise ValueError("缺少本地客户端前端构建产物")
    for source in frontend_source.rglob("*"):
        if source.is_file():
            destination = release_dir / "frontend" / "dist" / source.relative_to(frontend_source)
            if not destination.is_file() or destination.read_bytes() != source.read_bytes():
                raise ValueError(f"整包前端不是本次构建：{source.name}")
            source_hashes[(Path("frontend/dist") / source.relative_to(frontend_source)).as_posix()] = hashlib.sha256(source.read_bytes()).hexdigest()
    return source_hashes


def build(release_dir: Path, out_dir: Path, version: str, bump_version: bool = True) -> int:
    if not release_dir.is_dir():
        print(f"[ERROR] release 目录不存在：{release_dir}")
        return 1

    # 关键：把目标版本号写进 release 目录的 launcher/version.py，让热更包里的
    # 版本号与清单一致。否则热更后客户端版本号不变（仍是旧版），
    # 下次启动又发现「有新版本」→ 无限弹更新窗。
    source_root = Path(__file__).resolve().parents[1]
    try:
        source_hashes = validate_release_source(release_dir, source_root, version)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source_root, text=True).strip()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"[ERROR] 构建一致性验证失败：{exc}")
        return 1

    print(f"扫描热更文件：{release_dir}")
    entries: list[tuple[str, Path, str, int]] = []
    for rel_path, abs_path in iter_hotfix_files(release_dir):
        digest = md5_of_file(abs_path)
        size = abs_path.stat().st_size
        entries.append((rel_path, abs_path, digest, size))

    if not entries:
        print("[ERROR] 没有找到任何可热更文件，检查 release 目录结构")
        print("        期望目录下有 common/ backend-web/ websocket/ 等业务目录")
        return 1

    total_bytes = sum(e[3] for e in entries)
    print(f"共 {len(entries)} 个文件，未压缩合计 {total_bytes / 1048576:.1f}MB")

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"hotfix-v{version}.zip"
    zip_path = out_dir / zip_name
    if zip_path.exists():
        zip_path.unlink()

    manifest = {
        "format": 2,
        "python_magic": importlib.util.MAGIC_NUMBER.hex(),
        "source_revision": revision,
        "source_hashes": source_hashes,
        "version": version,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": {
            rel: {"md5": digest, "size": size}
            for rel, _abs, digest, size in entries
        },
    }

    print(f"写入热更包：{zip_path}")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel, abs_path, _digest, _size in entries:
            zf.write(abs_path, rel)
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    zip_size = zip_path.stat().st_size
    zip_md5 = md5_of_file(zip_path)

    snippet = {
        "hotfix": {
            "filename": zip_name,
            "md5": zip_md5,
            "size": zip_size,
            "from_versions": ["3.0.0", "3.0.1"],
        }
    }
    snippet_path = out_dir / f"hotfix-v{version}.json"
    snippet_path.write_text(json.dumps(snippet, ensure_ascii=False, indent=2), encoding="utf-8")

    print()
    print("=" * 60)
    print(f"热更包：{zip_path}")
    print(f"  压缩后 {zip_size / 1048576:.1f}MB（原始 {total_bytes / 1048576:.1f}MB）")
    print(f"  MD5   {zip_md5}")
    print(f"清单片段：{snippet_path}")
    print()
    print("发布步骤：")
    print(f"  1. 把 {zip_name} 上传到更新服务器目录")
    print("  2. 在服务器 version.json 中加入：")
    print(json.dumps(snippet, ensure_ascii=False, indent=4))
    print("     并把顶层 version 改成新版本号、description 写更新说明")
    print("=" * 60)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="生成客户端热更包")
    parser.add_argument("release_dir", help="打包产出的目录，如 release/懒人铺货")
    parser.add_argument("--version", default=None, help="目标版本号，默认自动探测")
    parser.add_argument("--out", default=None, help="输出目录，默认 release_dir 的上一级")
    args = parser.parse_args()

    release_dir = resolve_release_dir(Path(args.release_dir).resolve())
    out_dir = Path(args.out).resolve() if args.out else release_dir.parent
    version = read_version(release_dir, args.version)
    print(f"目标版本：v{version}")
    return build(release_dir, out_dir, version)


if __name__ == "__main__":
    sys.exit(main())
