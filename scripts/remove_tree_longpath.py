r"""删除目录树，能处理超过 Windows MAX_PATH（260 字符）的路径。

打包产物里存在这样的路径：

    build_output\electron.dist\resources\app\Lib\site-packages\lark_oapi\
    api\security_and_compliance\v2\model\__pycache__\
    p2_security_and_compliance_device_apply_record_device_apply_event_v2.cpython-314.pyc

绝对长度 261 字符。`rmdir /s` 与 `robocopy /MIR` 都会在这个文件上失败并留下空壳
目录，使下一次打包在"Cleaning old build output"步骤直接中止。Win32 的 `\\?\`
前缀跳过路径规范化，因此能删掉它。

用法: python scripts/remove_tree_longpath.py <dir> [<dir> ...]
退出码 0 表示全部目录已不存在（含本来就不存在的情况）。
"""
from __future__ import annotations

import os
import shutil
import stat
import sys


def _onerror(func, path, _exc_info):  # noqa: ANN001 - shutil 回调签名
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception as exc:  # noqa: BLE001 - 尽力删除，失败则报告
        print(f"  [WARN] failed to remove ...{path[-90:]} -> {exc}")


def remove_tree(path: str) -> bool:
    """删除目录树，返回 True 表示该路径最终已不存在。"""
    if not os.path.exists(path):
        return True
    if not os.path.isdir(path):
        try:
            os.remove(path)
        except OSError as exc:
            print(f"  [WARN] failed to remove file {path} -> {exc}")
            return not os.path.exists(path)
        return True

    # \\?\ 需要绝对路径且用反斜杠，前缀后不再做任何规范化。
    absolute = os.path.abspath(path)
    shutil.rmtree("\\\\?\\" + absolute, onerror=_onerror)

    # 兜底：老版本 Windows 上个别 API 仍可能忽略前缀。
    if os.path.exists(absolute):
        shutil.rmtree(absolute, ignore_errors=True)
    return not os.path.exists(absolute)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    ok = True
    for target in argv[1:]:
        removed = remove_tree(target)
        print(f"  [{'OK' if removed else 'FAIL'}] remove {target}")
        ok = ok and removed
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
