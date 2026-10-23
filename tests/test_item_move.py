"""
商品搬家：详情解析器与链接解析测试

覆盖搬家依赖的字段提取与容错：
1. 详情响应体解析（字符串 body / 字典 body / 结构异常）
2. 图片提取（主图优先、去重、上限 9 张）
3. 价格 / 分类 / 邮费等字段提取与兜底
4. 商品链接与纯 ID 的识别
"""
from __future__ import annotations

import json
import unittest

from common.services.monitor_detail_parser import (
    extract_card_images,
    extract_category_id,
    extract_description,
    extract_images,
    extract_price,
    parse_item_detail,
    parse_item_id_from_url,
)


def build_detail_result(item_do: dict, seller_do: dict | None = None) -> dict:
    """构造 read_item_detail 的返回值（body 为 JSON 字符串）。"""
    body = json.dumps({"data": {"itemDO": item_do, "sellerDO": seller_do or {}}}, ensure_ascii=False)
    return {"responses": [{"url": "mtop.taobao.idle.pc.detail?itemId=1", "status": 200, "body": body}]}


class ParseItemIdTests(unittest.TestCase):
    """商品链接 / ID 识别。"""

    def test_parse_from_www_link(self) -> None:
        self.assertEqual(parse_item_id_from_url("https://www.goofish.com/item?id=123456"), "123456")

    def test_parse_from_h5_link(self) -> None:
        self.assertEqual(parse_item_id_from_url("https://h5.m.goofish.com/item?id=789"), "789")

    def test_parse_plain_id(self) -> None:
        self.assertEqual(parse_item_id_from_url("123456789"), "123456789")

    def test_parse_invalid_returns_none(self) -> None:
        self.assertIsNone(parse_item_id_from_url("https://www.goofish.com/item"))
        self.assertIsNone(parse_item_id_from_url(""))
        self.assertIsNone(parse_item_id_from_url("abc"))


class ExtractImagesTests(unittest.TestCase):
    """图片提取：主图优先、去重、上限。"""

    def test_major_image_first(self) -> None:
        item = {"imageInfos": [
            {"url": "http://img/a.jpg", "major": False},
            {"url": "http://img/b.jpg", "major": True},
        ]}
        self.assertEqual(extract_images(item), ["http://img/b.jpg", "http://img/a.jpg"])

    def test_dedupe_and_limit(self) -> None:
        raw = [{"url": f"http://img/{i}.jpg"} for i in range(15)]
        raw.append({"url": "http://img/0.jpg"})
        images = extract_images({"imageInfos": raw})
        self.assertEqual(len(images), 9)
        self.assertEqual(len(set(images)), 9)

    def test_missing_images(self) -> None:
        self.assertEqual(extract_images({}), [])
        self.assertEqual(extract_images({"imageInfos": "bad"}), [])

    def test_skip_blank_urls(self) -> None:
        item = {"imageInfos": [{"url": ""}, {"url": "  "}, {"url": "http://img/ok.jpg"}]}
        self.assertEqual(extract_images(item), ["http://img/ok.jpg"])


class ExtractPriceTests(unittest.TestCase):
    """价格提取：取所有有效价格字段中的最大值。

    闲鱼同一商品可能同时给出 originalPrice / soldPrice，且 originalPrice 有时为 '0'，
    真实售价只在 soldPrice 里，因此不能按固定优先级取第一个非空值。
    """

    def test_picks_sold_price_when_original_is_zero(self) -> None:
        """originalPrice 为 '0' 时，真实售价在 soldPrice。"""
        self.assertEqual(extract_price({"originalPrice": "0", "soldPrice": "188"}), 188.0)

    def test_picks_max_among_valid_values(self) -> None:
        self.assertEqual(extract_price({"originalPrice": 12.5, "soldPrice": 9}), 12.5)

    def test_skips_false_and_invalid(self) -> None:
        self.assertEqual(extract_price({"defaultPrice": False, "price": "abc", "soldPrice": 7}), 7.0)

    def test_zero_or_missing_returns_none(self) -> None:
        self.assertIsNone(extract_price({"originalPrice": 0, "soldPrice": "0"}))
        self.assertIsNone(extract_price({}))

    def test_ignores_boolean_true(self) -> None:
        """布尔 True 不是价格（闲鱼用 defaultPrice=False 表示未设置）。"""
        self.assertIsNone(extract_price({"defaultPrice": True}))


class ExtractCategoryTests(unittest.TestCase):
    """分类ID提取：优先 itemCatDTO.catId。"""

    def test_prefers_cat_dto(self) -> None:
        item = {"itemCatDTO": {"catId": 201664707}, "categoryId": 999}
        self.assertEqual(extract_category_id(item), "201664707")

    def test_fallback_to_category_id(self) -> None:
        self.assertEqual(extract_category_id({"categoryId": 999}), "999")

    def test_missing_returns_none(self) -> None:
        self.assertIsNone(extract_category_id({}))


class ParseItemDetailTests(unittest.TestCase):
    """整体解析：字段齐全与结构异常。"""

    def test_full_detail(self) -> None:
        item = {
            "itemId": 1065996083769,
            "title": "测试商品",
            "desc": "这是描述",
            "originalPrice": 3,
            "transportFee": 0,
            "quantity": 100,
            "wantCnt": 5,
            "browseCnt": 20,
            "itemCatDTO": {"catId": 123},
            "imageInfos": [{"url": "http://img/1.jpg", "major": True}],
        }
        parsed = parse_item_detail(build_detail_result(item, {"sellerId": "u1", "nick": "卖家"}))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["item_id"], "1065996083769")
        self.assertEqual(parsed["title"], "测试商品")
        self.assertEqual(parsed["description"], "这是描述")
        self.assertEqual(parsed["price"], 3.0)
        self.assertEqual(parsed["category_id"], "123")
        self.assertEqual(parsed["postage"], 0.0)
        self.assertEqual(parsed["images"], ["http://img/1.jpg"])
        self.assertEqual(parsed["seller_id"], "u1")
        self.assertEqual(parsed["seller_nick"], "卖家")

    def test_blank_title_becomes_none(self) -> None:
        """空标题归一为 None，便于上层判空。"""
        parsed = parse_item_detail(build_detail_result({"itemId": 1, "title": "   "}))
        self.assertIsNone(parsed["title"])

    def test_missing_item_id_returns_none(self) -> None:
        self.assertIsNone(parse_item_detail(build_detail_result({"title": "无ID"})))

    def test_malformed_result_returns_none(self) -> None:
        self.assertIsNone(parse_item_detail(None))
        self.assertIsNone(parse_item_detail({"responses": []}))
        self.assertIsNone(parse_item_detail({"responses": [{"body": "not json"}]}))
        self.assertIsNone(parse_item_detail({"responses": [{"body": json.dumps({"data": {}})}]}))

    def test_dict_body_supported(self) -> None:
        """body 已是字典时同样能解析（兼容不同调用路径）。"""
        result = {"responses": [{"body": {"data": {"itemDO": {"itemId": 5, "title": "x"}}}}]}
        parsed = parse_item_detail(result)
        self.assertEqual(parsed["item_id"], "5")


class ExtractDescriptionTests(unittest.TestCase):
    """描述正文提取：真实详情接口把 desc 放在 itemTextDTO 里。

    只认顶层 desc 会让描述恒为空——商品同步补抓与商品搬家都会拿不到正文。
    """

    def test_reads_item_text_dto_desc(self) -> None:
        """真实结构：itemDO.itemTextDTO.desc。"""
        item = {"itemTextDTO": {"desc": "这是真正的商品描述"}}
        self.assertEqual(extract_description(item), "这是真正的商品描述")

    def test_falls_back_to_top_level_desc(self) -> None:
        """早期结构：顶层 desc。"""
        self.assertEqual(extract_description({"desc": "顶层描述"}), "顶层描述")

    def test_prefers_item_text_dto_when_both_present(self) -> None:
        item = {"itemTextDTO": {"desc": "DTO 里的"}, "desc": "顶层的"}
        self.assertEqual(extract_description(item), "DTO 里的")

    def test_blank_or_missing_returns_none(self) -> None:
        self.assertIsNone(extract_description({}))
        self.assertIsNone(extract_description({"desc": "   "}))
        self.assertIsNone(extract_description({"itemTextDTO": {"desc": "  "}}))
        self.assertIsNone(extract_description({"itemTextDTO": "not-a-dict"}))

    def test_parse_item_detail_uses_item_text_dto(self) -> None:
        """整体解析同样要能取到 itemTextDTO.desc。"""
        item = {"itemId": 7, "title": "标题", "itemTextDTO": {"desc": "描述正文"}}
        parsed = parse_item_detail(build_detail_result(item))
        self.assertEqual(parsed["description"], "描述正文")

    def test_keeps_description_verbatim(self) -> None:
        """描述原样返回，不做任何改写。

        曾加过「剥离开头标题」的逻辑，但实测详情接口返回的 desc 里标题与
        正文是**直接相连**的（无分隔符），剥离规则对真实数据无效，却会误删
        「标题\\n\\n正文」形态描述的第一行。故不保留该规则。
        """
        item = {"title": "某商品标题", "itemTextDTO": {"desc": "这是卖家写的正文，与标题无关"}}
        self.assertEqual(extract_description(item), "这是卖家写的正文，与标题无关")

    def test_keeps_real_detail_shape_unchanged(self) -> None:
        """真实详情数据的形态：标题与正文直接相连，原样保留。

        取自实际接口返回（商品 1075223421411）：标题后紧跟正文首字
        「多窗口集成」，中间没有分隔符——这种形态无法可靠地切分，
        所以整段保留，交给用户自行编辑。
        """
        title = "Discord自动采集加好友工具｜代理池管理｜AI自动回复｜"
        desc = f"{title}多窗口集成\n\n适用于Discord社群运营、客户沟通和账号管理场景"
        item = {"title": title, "itemTextDTO": {"desc": desc}}
        self.assertEqual(extract_description(item), desc)

    def test_keeps_title_prefixed_description_with_separator(self) -> None:
        """即使描述是「标题 + 空行 + 正文」，也原样保留（不删首行）。

        搬家产生的真实记录就是这种形态（标题与描述都以标题开头），
        删首行会让用户丢掉描述的第一行。
        """
        title = "【24小时秒发】Alex聊混音 混音课程"
        desc = f"{title}\n\n全部都能在线播放，24小时百度网盘秒发"
        item = {"title": title, "itemTextDTO": {"desc": desc}}
        self.assertEqual(extract_description(item), desc)

    def test_keeps_text_when_it_is_only_the_title(self) -> None:
        """整段只有标题时保留原文（部分商品没有文字描述）。"""
        item = {"title": "某商品标题", "itemTextDTO": {"desc": "某商品标题"}}
        self.assertEqual(extract_description(item), "某商品标题")


class ExtractCardImagesTests(unittest.TestCase):
    """列表接口图片提取：图片在 detailParams.imageInfos，且是 JSON 字符串。

    不解析它会导致「复制到素材库」发布出无图商品。
    """

    def test_reads_json_string_image_infos(self) -> None:
        """真实结构：detailParams.imageInfos 是 JSON 字符串。"""
        card = {"detailParams": {"imageInfos": json.dumps([
            {"url": "http://img/a.png", "major": False},
            {"url": "http://img/b.png", "major": True},
        ])}}
        self.assertEqual(extract_card_images(card), ["http://img/b.png", "http://img/a.png"])

    def test_accepts_list_form(self) -> None:
        """已是数组时同样可用（不依赖字符串形态）。"""
        card = {"detailParams": {"imageInfos": [{"url": "http://img/a.png", "major": True}]}}
        self.assertEqual(extract_card_images(card), ["http://img/a.png"])

    def test_accepts_snake_case_keys(self) -> None:
        """落库后的字段名是下划线风格（detail_params / pic_info）。

        只认驼峰会「实时抓取能出图、读库却出不了图」，是最隐蔽的一种失效。
        """
        card = {"detail_params": {"imageInfos": json.dumps([{"url": "http://img/a.png", "major": True}])}}
        self.assertEqual(extract_card_images(card), ["http://img/a.png"])
        self.assertEqual(extract_card_images({"pic_info": {"picUrl": "http://img/b.png"}}), ["http://img/b.png"])

    def test_falls_back_to_pic_info(self) -> None:
        """没有 detailParams 时用 picInfo.picUrl 兜底。"""
        card = {"picInfo": {"picUrl": "http://img/only.png"}}
        self.assertEqual(extract_card_images(card), ["http://img/only.png"])

    def test_prefers_image_infos_over_pic_info(self) -> None:
        card = {
            "detailParams": {"imageInfos": json.dumps([{"url": "http://img/many.png", "major": True}])},
            "picInfo": {"picUrl": "http://img/one.png"},
        }
        self.assertEqual(extract_card_images(card), ["http://img/many.png"])

    def test_bad_json_falls_back_to_pic_info(self) -> None:
        card = {"detailParams": {"imageInfos": "not json"}, "picInfo": {"picUrl": "http://img/ok.png"}}
        self.assertEqual(extract_card_images(card), ["http://img/ok.png"])

    def test_empty_returns_empty_list(self) -> None:
        self.assertEqual(extract_card_images({}), [])
        self.assertEqual(extract_card_images({"detailParams": {}}), [])


if __name__ == "__main__":
    unittest.main()
