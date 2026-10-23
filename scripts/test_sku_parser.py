# -*- coding: utf-8 -*-
"""sku_parser 单元验证（只读验证，不改业务）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.services.sku_parser import decode_spec_fields, encode_spec_fields, pairs_match, parse_sku_info

CASES = [
    ("颜色:红", [{"name": "颜色", "value": "红"}]),
    ("颜色:红;尺码:L", [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]),
    ("颜色:红,尺码:L", [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]),
    ("颜色:红；尺码:L", [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]),
    ("颜色：红；尺码：L", [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]),
    ('{"颜色":"红","尺码":"L"}', [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]),
    ("", []),
    (None, []),
    ("无冒号文本", []),
]

fail = 0
for raw, expected in CASES:
    got = parse_sku_info(raw)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'} parse {raw!r} -> {got}")
    if not ok:
        fail += 1

# 编码/解码往返
pairs = [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]
sn, sv = encode_spec_fields(pairs)
rt = decode_spec_fields(sn, sv)
ok = rt == pairs
print(f"{'PASS' if ok else 'FAIL'} encode/decode {sn!r}/{sv!r} -> {rt}")
if not ok:
    fail += 1

# 匹配语义
order_multi = [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}]
order_single = [{"name": "颜色", "value": "红"}]
tests = [
    (order_multi, [{"name": "颜色", "value": "红"}], True, "卡券单组=订单子集"),
    (order_multi, [{"name": "颜色", "value": "红"}, {"name": "尺码", "value": "L"}], True, "卡券全组命中"),
    (order_multi, [{"name": "颜色", "value": "蓝"}], False, "值不匹配"),
    (order_multi, [{"name": "尺码", "value": "L"}, {"name": "版本", "value": "尊享"}], False, "卡券组超出订单"),
    (order_single, [{"name": "颜色", "value": "红"}], True, "旧单组精确匹配"),
    (order_single, [{"name": "颜色", "value": "蓝"}], False, "旧单组不匹配"),
    (order_single, [], False, "空卡券组"),
]
for order_p, card_p, expected, label in tests:
    got = pairs_match(order_p, card_p)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'} match {label}: {got}")
    if not ok:
        fail += 1

print("FAILED:", fail)
sys.exit(1 if fail else 0)
