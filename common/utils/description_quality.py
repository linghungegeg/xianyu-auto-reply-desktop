"""识别「被字段清单污染」的商品描述。

历史问题：旧版编辑弹窗会把同步回来的 JSON 解析成「标题: … 价格: …」的
字段清单回填进描述框；用户一保存，这串清单就成了商品描述。此后
「复制到素材库 / 发布」都会把它当正文发出去。

这个模块提供统一判据，供两处复用：
- ``backend-web/app/api/routes/items.py``：复制到素材库前拦截，避免污染扩散；
- ``scripts/clean_polluted_descriptions.py``：一次性清理历史数据。
两处共用同一判据，避免「脚本认得、接口不认得」的不一致。
"""
from __future__ import annotations

# 字段清单的**行首**特征。这些行是前端 itemDetailText.ts 生成的展示格式，
# 每条清单都以「字段名: 」开头。要求行首匹配而非任意位置匹配：
# 卖家在正文里偶尔会提到「标题:」「分类ID:」这些词，只在行中出现不应判定为污染。
_LINE_PREFIXES = ("标题:", "价格:", "分类ID:", "拍卖类型:", "状态:", "商品链接:")

# 至少要有这么多行以特征前缀开头才可能是清单（清单实际有 5-6 行）。
_MIN_MATCHED_LINES = 2


def looks_like_field_listing(description: object) -> bool:
    """判断描述是否为「同步 JSON 被解析成的字段清单」。

    判据：至少 2 行以字段清单的特征前缀开头，且这些行占多数。
    「占多数」这条很关键——卖家自己写的描述即使碰巧以「标题:」起头，
    也不可能整篇都是这种格式。
    """
    if not isinstance(description, str) or not description.strip():
        return False
    lines = [line.strip() for line in description.splitlines() if line.strip()]
    if not lines:
        return False
    matched = sum(1 for line in lines if line.startswith(_LINE_PREFIXES))
    return matched >= _MIN_MATCHED_LINES and matched * 2 >= len(lines)
