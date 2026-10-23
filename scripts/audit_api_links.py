"""核对前端 API 调用与后端注册路由，找出真正的死链。

前端 `api/*.ts` 用两种写法拼 URL，直接抓字面量会把前缀常量误报成死链：
1. `const XXX_PREFIX = '/api/v1/xxx'` 再拼 `${XXX_PREFIX}/rest`
2. 模板串里追加查询参数，如 `${PREFIX}/list${qs ? '?' + qs : ''}`

这里先还原前缀、丢掉查询串，再把「后端 {param}」与「前端 ${expr}」都归一成
`[^/]+` 通配后逐条比对。

用法:
    python scripts/audit_api_links.py
"""
from __future__ import annotations

import glob
import json
import os
import re
import urllib.request

BACKEND = "http://127.0.0.1:8089"

# 匹配 api/*.ts 里的字符串/模板字面量
LITERAL_RE = re.compile(r"`([^`]*)`|'([^'\n]*)'|\"([^\"\n]*)\"")


def load_backend_paths() -> list[str]:
    with urllib.request.urlopen(f"{BACKEND}/openapi.json", timeout=10) as resp:
        spec = json.load(resp)
    return sorted(spec.get("paths", {}).keys())


def backend_pattern(path: str) -> re.Pattern[str]:
    """后端路由 → 正则；{param} 匹配任意单段路径。"""
    escaped = re.escape(path).replace(r"\{", "{").replace(r"\}", "}")
    body = re.sub(r"\{[^}]+\}", "[^/]+", escaped)
    return re.compile("^" + body.rstrip("/") + "$")


def collect_url_candidates(text: str, prefixes: dict[str, str]) -> list[str]:
    """提取一个 api/*.ts 文件里所有指向 /api/v1 的 URL 候选。

    模板串常跨多行（如 `${PREFIX}/list${\n  qs ? '?' + qs : ''\n}`），所以按
    「反引号配对」切分整段模板，而不是逐行找引号。
    """
    out: list[str] = []
    # 反引号模板串（可跨行）
    for chunk in re.findall(r"`([^`]*)`", text, re.S):
        if "/api/v1" in chunk or any("${" + v + "}" in chunk for v in prefixes):
            out.append(chunk)
    # 普通单/双引号字面量（不跨行）
    for chunk in re.findall(r"'([^'\n]*)'", text) + re.findall(r'"([^"\n]*)"', text):
        if "/api/v1" in chunk:
            out.append(chunk)
    return out


def main() -> int:
    backend = load_backend_paths()
    patterns = [backend_pattern(p) for p in backend]
    print(f"后端注册路由: {len(backend)} 条\n")

    dead: list[tuple[str, str]] = []
    checked = 0
    for path in glob.glob(os.path.join("frontend", "src", "api", "*.ts")):
        text = open(path, encoding="utf-8", errors="ignore").read()
        name = os.path.basename(path)
        prefixes = dict(
            re.findall(r"const\s+([A-Z_]+)\s*=\s*['\"](/api/v1/[^'\"]*)['\"]", text)
        )
        prefix_values = set(prefixes.values())

        for raw in collect_url_candidates(text, prefixes):
            # 还原已知前缀常量
            resolved = raw
            for var, value in prefixes.items():
                resolved = resolved.replace("${" + var + "}", value)
            # 截掉查询串，剩余模板段按路径参数处理
            resolved = resolved.split("?", 1)[0]
            resolved = re.sub(r"\$\{[^}]*\}", "X", resolved)
            # 多行拼接留下的空白
            resolved = re.sub(r"\s+", "", resolved).rstrip("/")
            if not resolved.startswith("/api/v1/") or resolved == "/api/v1":
                continue
            # 纯前缀常量本身不是调用
            if resolved in prefix_values:
                continue
            # 只保留像完整路径的（至少两段）
            if resolved.count("/") < 3:
                continue
            checked += 1
            if not any(rx.match(resolved) for rx in patterns):
                dead.append((name, resolved))

    unique = sorted(set(dead))
    print(f"已核对调用: {checked} 条")
    print(f"疑似死链: {len(unique)} 条\n")
    for name, candidate in unique:
        print(f"  {name:26s} {candidate}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
