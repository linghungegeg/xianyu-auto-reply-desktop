"""清理被「字段清单」污染的本地商品描述。

背景：旧版本的编辑弹窗会把同步回来的 JSON 解析成「标题: … 价格: …」的
字段清单回填进描述框；用户一保存，这串清单就成了商品描述。此后
「复制到素材库 / 发布」都会把它当正文发出去。

这些历史数据描述**非空**，所以新的描述补抓逻辑不会覆盖它们
（补抓只补空描述），需要本脚本清理。

用法（默认只报告，不修改）：
    python scripts/clean_polluted_descriptions.py            # 预览
    python scripts/clean_polluted_descriptions.py --apply    # 实际清理

清理方式：把描述置空。置空后下一次商品同步会自动补抓真实描述正文
（前提是客户端在运行、内置浏览器可用）。也可在编辑弹窗里手动填写。

注意：只处理**明确是字段清单**的描述（同时含「标题:」与「分类ID:」
等特征行），不碰正常文案，避免误删用户自己写的内容。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

# 与「复制到素材库」接口共用同一判据，避免脚本认得而接口不认得（或反之）。
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.utils.description_quality import looks_like_field_listing  # noqa: E402


def _default_db_path() -> Path:
    """默认取客户端包内的本地库。"""
    candidates = [
        Path("release/懒人铺货/resources/app/data/app.sqlite"),
        Path("resources/app/data/app.sqlite"),
    ]
    for path in candidates:
        if path.exists():
            return path
    return candidates[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="清理被字段清单污染的商品描述")
    parser.add_argument("--db", default=None, help="app.sqlite 路径（默认取 release 包内）")
    parser.add_argument("--apply", action="store_true", help="实际写入；不加则只预览")
    args = parser.parse_args()

    db_path = Path(args.db) if args.db else _default_db_path()
    if not db_path.exists():
        print(f"[ERROR] 数据库不存在: {db_path}")
        return 1

    print(f"数据库: {db_path}")
    print(f"模式:   {'实际清理' if args.apply else '预览（未修改，加 --apply 才会写入）'}")
    print()

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT id, item_id, metadata FROM xy_catalog_items"
        ).fetchall()
    except sqlite3.Error as exc:
        print(f"[ERROR] 读取失败: {exc}")
        conn.close()
        return 1

    targets: list[tuple[int, str, str]] = []
    for row_id, item_id, metadata in rows:
        try:
            meta = json.loads(metadata or "{}")
        except (TypeError, ValueError):
            continue
        if looks_like_field_listing(meta.get("description")):
            targets.append((row_id, str(item_id), str(meta.get("description"))))

    if not targets:
        print("未发现被污染的描述，无需清理。")
        conn.close()
        return 0

    print(f"发现 {len(targets)} 条被字段清单污染的描述：")
    for row_id, item_id, description in targets:
        preview = description.replace("\n", " / ")[:70]
        print(f"  id={row_id} item_id={item_id}")
        print(f"    {preview}...")
    print()

    if not args.apply:
        print("（预览模式，未修改任何数据。确认无误后加 --apply 执行）")
        conn.close()
        return 0

    cleared = 0
    for row_id, item_id, _ in targets:
        row = conn.execute(
            "SELECT metadata FROM xy_catalog_items WHERE id = ?", (row_id,)
        ).fetchone()
        if not row:
            continue
        try:
            meta = json.loads(row[0] or "{}")
        except (TypeError, ValueError):
            continue
        meta["description"] = ""
        conn.execute(
            "UPDATE xy_catalog_items SET metadata = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), row_id),
        )
        cleared += 1
    conn.commit()
    conn.close()

    print(f"已清空 {cleared} 条描述。")
    print("下一步：让客户端重新同步商品，会自动补抓真实描述正文；")
    print("        或直接在「商品管理 → 编辑」里手动填写。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
