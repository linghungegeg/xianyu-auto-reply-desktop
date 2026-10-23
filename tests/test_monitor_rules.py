"""
监控规则引擎与解析器测试

覆盖：
1. 想要数缺失时放行（闲鱼部分商品不展示想要数，不应因此漏掉商品）
2. 其余规则的排除行为仍然生效（价格区间、地区、排除词、仅降价）
3. 解析器对闲鱼嵌套结构的字段提取与容错
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from common.services.monitor_collector import evaluate_match, is_within_active_hours
from common.services.monitor_parser import (
    extract_price_text,
    extract_tags,
    extract_want_count,
    parse_search_item,
    parse_search_items,
)


def make_task(**overrides) -> SimpleNamespace:
    """构造一个只含规则字段的任务对象。"""
    defaults = {
        "price_min": None,
        "price_max": None,
        "region": None,
        "min_want_count": None,
        "include_keywords": None,
        "exclude_keywords": None,
        "only_price_drop": False,
        "active_hours_start": None,
        "active_hours_end": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def make_item(**overrides) -> dict:
    """构造一个已解析的商品字段。"""
    defaults = {
        "title": "九成新显卡",
        "price_value": None,
        "area": "广东",
        "want_count": None,
        "is_price_drop": False,
    }
    defaults.update(overrides)
    return defaults


class WantCountMissingTests(unittest.TestCase):
    """想要数缺失的处理策略：放行（用户确认的行为）。"""

    def test_missing_want_count_is_allowed(self) -> None:
        task = make_task(min_want_count=5)
        matched, reason = evaluate_match(task, make_item(want_count=None))
        self.assertTrue(matched)
        self.assertIn("想要数缺失", reason)

    def test_want_count_below_threshold_is_rejected(self) -> None:
        task = make_task(min_want_count=5)
        matched, reason = evaluate_match(task, make_item(want_count=2))
        self.assertFalse(matched)
        self.assertIn("低于门槛", reason)

    def test_want_count_meeting_threshold_is_allowed(self) -> None:
        task = make_task(min_want_count=5)
        matched, _ = evaluate_match(task, make_item(want_count=5))
        self.assertTrue(matched)

    def test_no_threshold_configured_ignores_missing_value(self) -> None:
        """未配置想要数门槛时，缺失与否都不影响判定。"""
        task = make_task(min_want_count=None)
        matched, reason = evaluate_match(task, make_item(want_count=None))
        self.assertTrue(matched)
        self.assertNotIn("想要数", reason)


class RuleEngineTests(unittest.TestCase):
    """其余筛选规则的行为。"""

    def test_price_out_of_range_rejected(self) -> None:
        task = make_task(price_max=200)
        matched, reason = evaluate_match(task, make_item(price_value=300))
        self.assertFalse(matched)
        self.assertIn("高于上限", reason)

    def test_price_unparsable_rejected(self) -> None:
        task = make_task(price_max=200)
        matched, reason = evaluate_match(task, make_item(price_value=None))
        self.assertFalse(matched)
        self.assertIn("价格无法解析", reason)

    def test_region_mismatch_rejected(self) -> None:
        task = make_task(region="广东")
        matched, reason = evaluate_match(task, make_item(area="北京"))
        self.assertFalse(matched)
        self.assertIn("地区", reason)

    def test_exclude_keyword_rejected(self) -> None:
        task = make_task(exclude_keywords=["故障"])
        matched, reason = evaluate_match(task, make_item(title="GTX1080 故障显卡"))
        self.assertFalse(matched)
        self.assertIn("故障", reason)

    def test_include_keyword_requires_any_hit(self) -> None:
        task = make_task(include_keywords=["显卡", "显卡卡"])
        matched, reason = evaluate_match(task, make_item(title="拆机主板"))
        self.assertFalse(matched)
        self.assertIn("必需关键词", reason)

    def test_only_price_drop_rejects_plain_item(self) -> None:
        task = make_task(only_price_drop=True)
        matched, reason = evaluate_match(task, make_item(is_price_drop=False))
        self.assertFalse(matched)
        self.assertIn("降价", reason)

    def test_all_rules_pass(self) -> None:
        task = make_task(price_max=500, region="广东", min_want_count=1, exclude_keywords=["坏"])
        matched, reason = evaluate_match(
            task, make_item(price_value=200, area="广东深圳", want_count=10, title="九成新显卡")
        )
        self.assertTrue(matched)
        self.assertIn("符合全部筛选条件", reason)


class ActiveHoursTests(unittest.TestCase):
    """生效时段判断，含跨午夜。"""

    def _at(self, hour: int, minute: int = 0):
        from datetime import datetime
        return datetime(2026, 9, 29, hour, minute)

    def test_within_normal_range(self) -> None:
        task = make_task(active_hours_start="09:00", active_hours_end="23:00")
        self.assertTrue(is_within_active_hours(task, self._at(12)))

    def test_outside_normal_range(self) -> None:
        task = make_task(active_hours_start="09:00", active_hours_end="23:00")
        self.assertFalse(is_within_active_hours(task, self._at(3)))

    def test_cross_midnight_range(self) -> None:
        task = make_task(active_hours_start="22:00", active_hours_end="06:00")
        self.assertTrue(is_within_active_hours(task, self._at(23)))
        self.assertTrue(is_within_active_hours(task, self._at(2)))
        self.assertFalse(is_within_active_hours(task, self._at(12)))

    def test_unset_range_always_allowed(self) -> None:
        task = make_task(active_hours_start=None, active_hours_end=None)
        self.assertTrue(is_within_active_hours(task, self._at(3)))

    def test_accepts_dict_snapshot(self) -> None:
        """调度器传的是字典快照，需与 ORM 对象同样支持。"""
        snapshot = {"active_hours_start": "09:00", "active_hours_end": "23:00"}
        self.assertTrue(is_within_active_hours(snapshot, self._at(12)))
        self.assertFalse(is_within_active_hours(snapshot, self._at(3)))


class ParserTests(unittest.TestCase):
    """解析器：闲鱼嵌套结构的字段提取与容错。"""

    def test_extract_price_from_segments(self) -> None:
        """闲鱼把「¥」和数字拆成多个 text 片段，需拼接。"""
        self.assertEqual(extract_price_text([{"text": "¥"}, {"text": "158"}]), "¥158")

    def test_extract_price_from_string(self) -> None:
        self.assertEqual(extract_price_text("¥12.5"), "¥12.5")

    def test_extract_price_from_empty(self) -> None:
        self.assertIsNone(extract_price_text(None))
        self.assertIsNone(extract_price_text([]))

    def test_extract_want_count_from_nested_tags(self) -> None:
        """想要数藏在 fishTags 的 content 文本里，不在 exContent.want。"""
        node = {"fishTags": {"r3": {"tagList": [{"data": {"content": "107人想要"}}]}}}
        self.assertEqual(extract_want_count(node), 107)

    def test_extract_want_count_missing(self) -> None:
        self.assertIsNone(extract_want_count({"fishTags": {"r3": {"tagList": []}}}))

    def test_extract_tags_keeps_price_drop_marker(self) -> None:
        node = {"tagList": [{"data": {"content": "累计降价68%"}}, {"data": {"content": "107人想要"}}]}
        tags = extract_tags(node)
        self.assertIn("累计降价68%", tags)
        self.assertIn("107人想要", tags)

    def test_parse_item_handles_missing_item_id(self) -> None:
        """缺少 itemId 的卡片跳过，不影响同批其他商品。"""
        self.assertIsNone(parse_search_item({"data": {"item": {"main": {"exContent": {}}}}}))

    def test_parse_item_handles_malformed_shape(self) -> None:
        self.assertIsNone(parse_search_item(None))
        self.assertIsNone(parse_search_item({"data": "unexpected"}))

    def test_parse_items_skips_bad_entries(self) -> None:
        """坏条目被跳过，好条目仍解析出来。"""
        good = {
            "data": {"item": {"main": {
                "exContent": {"itemId": "123", "title": "显卡", "price": [{"text": "¥9"}]},
                "targetUrl": "https://www.goofish.com/item?id=123",
            }}}
        }
        parsed = parse_search_items([good, None, {"bad": True}])
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["item_id"], "123")
        self.assertEqual(parsed[0]["price_text"], "¥9")

    def test_parse_item_defaults_target_url(self) -> None:
        """缺少 targetUrl 时按 itemId 生成详情页链接。"""
        raw = {
            "data": {"item": {"main": {
                "exContent": {"itemId": "456", "title": "显卡", "price": [{"text": "¥9"}]},
            }}}
        }
        parsed = parse_search_item(raw)
        self.assertEqual(parsed["target_url"], "https://www.goofish.com/item?id=456")

    def test_parse_items_non_list_returns_empty(self) -> None:
        self.assertEqual(parse_search_items(None), [])
        self.assertEqual(parse_search_items({"not": "a list"}), [])


if __name__ == "__main__":
    unittest.main()
