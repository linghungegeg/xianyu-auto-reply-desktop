"""字段清单污染判据测试。

这套判据被两处共用（「复制到素材库」接口拦截 + 清理脚本），
所以边界行为必须钉住：既要认出真污染，也不能误伤卖家自己写的描述。
"""
from __future__ import annotations

import unittest

from common.utils.description_quality import looks_like_field_listing


class LooksLikeFieldListingTests(unittest.TestCase):
    """判据：至少 2 行以字段清单前缀开头，且这些行占多数。"""

    def test_detects_real_polluted_description(self) -> None:
        """真实污染样本（取自用户库里的商品描述）。"""
        desc = (
            "标题: Discord自动采集加好友工具｜代理池管理｜AI自动回复｜\n"
            "价格: ¥1000\n"
            "分类ID: 50025461\n"
            "拍卖类型: 一口价\n"
            "状态: 在售\n"
            "商品链接: https://www.goofish.com/item?id=1075223421411"
        )
        self.assertTrue(looks_like_field_listing(desc))

    def test_normal_description_is_not_flagged(self) -> None:
        """正常商品描述不能被误判。"""
        desc = "功能最全的咸鱼自动发货 闲鱼监控 搬家 等都有 标价就是年价 可测试"
        self.assertFalse(looks_like_field_listing(desc))

    def test_mentioning_keywords_inline_is_not_flagged(self) -> None:
        """正文里提到这些词（非行首）不算污染。"""
        desc = "这是全新显卡，标题: 已改，分类ID: 50025461 仅供参考，成色很好"
        self.assertFalse(looks_like_field_listing(desc))

    def test_single_prefixed_line_is_not_flagged(self) -> None:
        """只有一行以特征前缀开头，不足以判定（可能只是排版习惯）。"""
        desc = "标题: 华硕 7850\n成色很好，九成新，无拆无修，支持验货，价格可小刀"
        self.assertFalse(looks_like_field_listing(desc))

    def test_matched_lines_must_be_majority(self) -> None:
        """清单特征行必须是多数行，避免长正文里夹两行被误判。

        5 行里 2 行匹配（2*2 < 5）不算污染；这正是卖家写了较长正文、
        其中两行碰巧以「标题:」「分类ID:」开头的情形。
        """
        desc = (
            "标题: 华硕显卡\n"
            "这是一段很长的正文说明，占据多数行\n"
            "还有更多说明文字\n"
            "以及其他补充说明\n"
            "分类ID: 50025461"
        )
        self.assertFalse(looks_like_field_listing(desc))

    def test_empty_and_none_are_safe(self) -> None:
        self.assertFalse(looks_like_field_listing(""))
        self.assertFalse(looks_like_field_listing("   "))
        self.assertFalse(looks_like_field_listing(None))
        self.assertFalse(looks_like_field_listing(123))

    def test_raw_json_is_not_field_listing(self) -> None:
        """原始 JSON 不是字段清单（那是另一个问题，由接口的空描述分支处理）。"""
        self.assertFalse(looks_like_field_listing('{"id": "1", "title": "x"}'))

    def test_two_line_listing_is_flagged(self) -> None:
        """两行全是清单特征时判为污染。"""
        self.assertTrue(looks_like_field_listing("标题: A\n分类ID: 2"))


if __name__ == "__main__":
    unittest.main()
