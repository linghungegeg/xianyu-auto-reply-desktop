from __future__ import annotations

import importlib.metadata
import shutil
import site
import sys
from pathlib import Path


IMPORT_PACKAGES = {
    "bcrypt": ["bcrypt"],
    "jose": ["python-jose"],
    "pyautogui": [
        "PyAutoGUI",
        "PyGetWindow",
        "PyMsgBox",
        "pyperclip",
        "PyRect",
        "PyScreeze",
        "pytweening",
        "MouseInfo",
        "Pillow",
    ],
    # 瘦身：本地客户端浏览器自动化走 DrissionPage 直连 BitBrowser，
    # 不再复制 playwright/patchright（node 驱动 ~203MB 不进包）。
    "DrissionPage": ["DrissionPage"],
}


def _site_dirs() -> list[Path]:
    dirs: list[Path] = []
    for item in site.getsitepackages():
        path = Path(item)
        if path.exists():
            dirs.append(path)
    user_site = Path(site.getusersitepackages())
    if user_site.exists():
        dirs.append(user_site)
    return dirs


def _copy_path(src: Path, dst_root: Path) -> None:
    dst = dst_root / src.name
    if dst.exists():
        if dst.is_dir():
            shutil.rmtree(dst)
        else:
            dst.unlink()
    if src.is_dir():
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
    else:
        shutil.copy2(src, dst)


def _copy_distribution(dist_name: str, dst_root: Path) -> None:
    dist = importlib.metadata.distribution(dist_name)
    dist_path = Path(dist.locate_file(""))
    metadata_path = Path(dist._path)  # type: ignore[attr-defined]

    if metadata_path.exists():
        _copy_path(metadata_path, dst_root)

    files = dist.files or []
    top_names = {
        Path(str(file)).parts[0]
        for file in files
        if Path(str(file)).parts
        and Path(str(file)).parts[0] not in {".", ".."}
        and not Path(str(file)).is_absolute()
        and not Path(str(file)).parts[0].endswith(".dist-info")
    }
    for name in sorted(top_names):
        src = dist_path / name
        if src.exists():
            _copy_path(src, dst_root)


def _assert_imports(dst_root: Path) -> None:
    sys.path.insert(0, str(dst_root))
    for package_name in IMPORT_PACKAGES:
        __import__(package_name)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python copy_python_runtime_deps.py <target-site-packages>", file=sys.stderr)
        return 2

    dst_root = Path(sys.argv[1]).resolve()
    dst_root.mkdir(parents=True, exist_ok=True)

    source_dirs = [str(path) for path in _site_dirs()]
    print(f"[INFO] Copying runtime deps from local Python: {sys.executable}")
    print(f"[INFO] Source site-packages: {source_dirs}")
    print(f"[INFO] Target site-packages: {dst_root}")

    copied: set[str] = set()
    for distribution_names in IMPORT_PACKAGES.values():
        for dist_name in distribution_names:
            if dist_name in copied:
                continue
            _copy_distribution(dist_name, dst_root)
            copied.add(dist_name)
            print(f"[INFO] Copied {dist_name}")

    _assert_imports(dst_root)
    print("[INFO] Local runtime dependency copy complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
