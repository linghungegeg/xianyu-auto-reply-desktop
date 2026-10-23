"""
快速打包 ZIP（deflate 压缩）并显示进度

用法: python scripts/zip_with_progress.py <源目录> <输出zip路径>

说明: 用 deflate 压缩。此前用 ZIP_STORED（不压缩）图快，但实测代价太大：
      Electron 的 exe 能压到 45%（172MB -> 78MB）、icudtl.dat 45%、
      Python 源码与 site-packages 通常 20-30%，整包可省近一半体积。
      真正压不动的是 resources.pak（99%，本身已是压缩格式），占比很小。
      压缩耗时换来一半体积，对分发是划算的。
"""
import os
from pathlib import PurePosixPath
import sys
import zipfile

# 压缩级别 6：体积/耗时的平衡点（9 更小但明显更慢，收益有限）
_COMPRESS_LEVEL = 6


def zip_dir_with_progress(src_dir, zip_path, *, upgrade_only=False):
    """生成整包或仅覆盖程序文件的升级包；升级包不包含用户运行数据。"""
    entries = []
    runtime_roots = ("", "resources/app/", "resources/app/backend-web/",
                     "resources/app/websocket/", "resources/app/scheduler/")
    protected = tuple(root + directory + "/" for root in runtime_roots for directory in
                      ("data", "logs", "backups", "browser_data", "browser_profile", "static/uploads"))
    for root, dirs, files in os.walk(src_dir):
        for name in files:
            full_path = os.path.join(root, name)
            arc_name = os.path.relpath(full_path, src_dir).replace("\\", "/")
            if upgrade_only:
                lower = arc_name.lower()
                leaf = PurePosixPath(lower).name
                if (lower.startswith(protected) or leaf.startswith(".env")
                        or leaf.endswith((".sqlite", ".sqlite-wal", ".sqlite-shm", ".db", ".log"))):
                    continue
            entries.append((full_path, arc_name))
    total = len(entries)
    if total == 0:
        print("  没有文件需要打包")
        return

    print(f"  Total files: {total}")

    with zipfile.ZipFile(
        zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=_COMPRESS_LEVEL
    ) as zf:
        for packed, (full_path, arc_name) in enumerate(entries, 1):
            zf.write(full_path, arc_name)
            pct = int(packed * 100 / total)
            bar = '=' * (pct * 30 // 100) + '-' * (30 - pct * 30 // 100)
            sys.stdout.write(f'\r  [{bar}] {pct}% ({packed}/{total})')
            sys.stdout.flush()

    # 显示最终大小
    size_mb = os.path.getsize(zip_path) / 1024 / 1024
    sys.stdout.write('\n')
    print(f"  Done! {zip_path} ({size_mb:.1f} MB)")


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] != "--upgrade-only"):
        print("Usage: python zip_with_progress.py <src_dir> <output.zip> [--upgrade-only]")
        sys.exit(1)
    zip_dir_with_progress(sys.argv[1], sys.argv[2], upgrade_only="--upgrade-only" in sys.argv[3:])
