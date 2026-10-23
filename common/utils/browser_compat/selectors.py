"""playwright 选择器 → DrissionPage 定位符翻译。

本代码库用到的 playwright 特有选择器语法（见 playwright_usage_report.md 第十节）：
- ``text=xxx`` / ``text="xxx"``            文本选择器
- ``prefix:has-text("xxx")``               后代文本包含
- ``prefix:has(tag)``                      后代标签存在
- ``...:visible``                          可见性过滤伪类
- 其余为标准 CSS（含逗号列表、``[role=...]``、``[class*=...]``、``#id``、``.cls``）

DrissionPage 定位符体系：
- 裸字符串 = 文本模糊匹配，**CSS 必须加 ``css:`` 前缀**；
- ``text=xxx`` 精确 / ``text:xxx`` 包含（xpath 实现）；
- 不支持 ``:visible`` / ``:has()`` / ``:has-text()`` 伪类，翻译成 xpath 或后置过滤。
"""
from __future__ import annotations

import re
from typing import List, Tuple

# (dp_locator, need_visible_filter)
TranslatedSelector = Tuple[str, bool]

_TEXT_SELECTOR = re.compile(r"^text=(.*)$", re.S)
_HAS_TEXT = re.compile(r'^(.*?):has-text\(\s*["\'](.+?)["\']\s*\)$', re.S)
_HAS_TAG = re.compile(r"^(.*?):has\(\s*([a-zA-Z][\w-]*)\s*\)$", re.S)
_CSS_STRUCT = re.compile(r"^([a-zA-Z][\w-]*)?((?:\[[^\]]+\])*)((?:[.#][\w-]+)*)$")
_ATTR_CLAUSE = re.compile(
    r"^([A-Za-z][\w-]*)\s*(?:([*^$!~]?=))?\s*[\"\']?([^\"\']*?)[\"\']?$"
)


def _xpath_escape(value: str) -> str:
    """转义 xpath 字符串字面量（仅支持双引号包裹的形式）。"""
    return value.replace('"', '&quot;').replace("'", "&apos;")


def _css_to_xpath(
    prefix: str,
    text_contains: str | None = None,
    has_child_tag: str | None = None,
) -> str | None:
    """把受支持子集的 CSS 翻译成 xpath；不支持的返回 None。"""
    m = _CSS_STRUCT.match(prefix.strip())
    if not m:
        return None
    tag = m.group(1) or "*"
    conditions: List[str] = []

    for clause in re.findall(r"\[([^\]]+)\]", m.group(2) or ""):
        am = _ATTR_CLAUSE.match(clause.strip())
        if not am:
            conditions.append(f"@{clause.strip()}")
            continue
        name, op, value = am.group(1), am.group(2), am.group(3)
        if op in (None, ""):
            conditions.append(f"@{name}")
        elif op == "=":
            conditions.append(f"@{name}='{_xpath_escape(value)}'")
        elif op in ("*=", "*"):
            conditions.append(f"contains(@{name},'{_xpath_escape(value)}')")
        elif op == "^=":
            conditions.append(f"starts-with(@{name},'{_xpath_escape(value)}')")
        elif op == "$=":
            conditions.append(f"contains(@{name},'{_xpath_escape(value)}')")
        elif op == "!=":
            conditions.append(f"not(@{name}='{_xpath_escape(value)}')")
        elif op == "~=":
            conditions.append(
                f"contains(concat(' ',normalize-space(@{name}),' '),' {_xpath_escape(value)} ')"
            )

    suffix = m.group(3) or ""
    for cls in re.findall(r"\.([\w-]+)", suffix):
        conditions.append(
            f"contains(concat(' ',normalize-space(@class),' '),' {_xpath_escape(cls)} ')"
        )
    for iid in re.findall(r"#([\w-]+)", suffix):
        conditions.append(f"@id='{_xpath_escape(iid)}'")

    if text_contains is not None:
        conditions.append(f"contains(.,'{_xpath_escape(text_contains)}')")
    if has_child_tag:
        conditions.append(f".//{has_child_tag}")

    return "//" + tag + "".join(f"[{c}]" for c in conditions)


def _split_top_level(selector: str) -> List[str]:
    """按顶层逗号切分（本代码库的选择器无括号嵌套逗号场景）。"""
    parts: List[str] = []
    depth = 0
    current: List[str] = []
    for ch in selector:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    if current:
        parts.append("".join(current))
    return parts


def translate(selector: str) -> List[TranslatedSelector]:
    """翻译一个 playwright 选择器为 [(dp_locator, need_visible_filter), ...]。

    逗号列表按多个定位符返回，调用方合并结果。
    """
    result: List[TranslatedSelector] = []
    for raw_part in _split_top_level(selector):
        part = raw_part.strip()
        if not part:
            continue

        text_m = _TEXT_SELECTOR.match(part)
        if text_m:
            inner = text_m.group(1).strip()
            if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in ("\"", "'"):
                result.append((f"text={inner[1:-1]}", False))
            else:
                result.append((f"text:{inner}", False))
            continue

        need_visible = ":visible" in part
        if need_visible:
            part = part.replace(":visible", "").strip()

        has_text_m = _HAS_TEXT.match(part)
        if has_text_m:
            xpath = _css_to_xpath(has_text_m.group(1), text_contains=has_text_m.group(2))
            if xpath:
                result.append((f"xpath:{xpath}", need_visible))
                continue

        has_tag_m = _HAS_TAG.match(part)
        if has_tag_m:
            xpath = _css_to_xpath(has_tag_m.group(1), has_child_tag=has_tag_m.group(2))
            if xpath:
                result.append((f"xpath:{xpath}", need_visible))
                continue

        result.append((f"css:{part}", need_visible))
    return result


def is_visible_filter_needed(translated: List[TranslatedSelector]) -> bool:
    return any(visible for _, visible in translated)
