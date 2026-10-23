"""
账密登录：password2 加密的定长与编码测试

password2 是 login.do 的密码字段（RSA PKCS#1 v1.5）。它有两条极难发现的坑，
都会表现为「登录失败但看不出原因」，因此必须锁住：

1. **密文必须是定长**。RSA 输出落在 [0, n) 内，n 是 128 字节，但若最高字节恰为
   0x00（概率约 1/256），按十六进制格式化会丢掉它，长度变成 254 而非 256。
   服务端按定长解析即失败——用户侧表现为「偶发登录失败」。
2. **UTF-8 编码必须是标准 UTF-8**。原先手写分支只覆盖到 3 字节，会把
   U+10000 以上（emoji、部分生僻字）编成错误字节（🎉 → ff8e89 而非 f09f8e89），
   服务端解不出密码。

本文件锁住这些性质。
"""
from __future__ import annotations

import unittest

from common.services.xianyu_login.password2 import (
    HARD_CODED_EXPONENT,
    HARD_CODED_MODULUS,
    _js_string_to_utf8_bytes,
    generate_password2,
)

KEY_BYTES = (int(HARD_CODED_MODULUS, 16).bit_length() + 7) // 8
EXPECTED_HEX_LEN = KEY_BYTES * 2


class Password2EncodingTests(unittest.TestCase):
    """UTF-8 编码必须与标准 UTF-8 逐字节一致。"""

    def test_matches_standard_utf8_for_common_passwords(self) -> None:
        for text in ("abc123", "密码123", "p@ssw0rd!", "a" * 100):
            with self.subTest(text=text[:12]):
                self.assertEqual(_js_string_to_utf8_bytes(text), text.encode("utf-8"))

    def test_matches_standard_utf8_for_four_byte_characters(self) -> None:
        """emoji 与 U+10000 以上字符是原先手写逻辑的漏网之鱼。"""
        for text in ("🎉", "😀", "p@ss!中文🎉", "\U0010FFFF"):
            with self.subTest(text=text):
                self.assertEqual(_js_string_to_utf8_bytes(text), text.encode("utf-8"))

    def test_four_byte_character_is_not_truncated_to_three(self) -> None:
        """明确锁住旧缺陷的形状：🎉 必须是 4 字节，不能是 3 字节。"""
        encoded = _js_string_to_utf8_bytes("🎉")
        self.assertEqual(len(encoded), 4)
        self.assertEqual(encoded, b"\xf0\x9f\x8e\x89")


class Password2CiphertextTests(unittest.TestCase):
    """密文长度必须恒定，否则服务端解析失败。"""

    def test_ciphertext_length_is_always_constant(self) -> None:
        """跑足量样本：旧实现约每 256 次出现一次 254 长度。"""
        lengths = {len(generate_password2("TestPass123")) for _ in range(2000)}
        self.assertEqual(lengths, {EXPECTED_HEX_LEN})

    def test_ciphertext_is_lowercase_hex(self) -> None:
        out = generate_password2("TestPass123")
        self.assertEqual(out, out.lower())
        int(out, 16)  # 非法 hex 会抛错

    def test_ciphertext_never_has_odd_length(self) -> None:
        for _ in range(300):
            self.assertEqual(len(generate_password2("x")) % 2, 0)

    def test_leading_zero_byte_is_preserved(self) -> None:
        """直接构造最高字节为 0 的密文场景：长度仍须补满。"""
        # 通过 monkeypatch 让 pow 返回一个最高字节为 0 的值，模拟 1/256 的偶发情况
        import common.services.xianyu_login.password2 as mod

        original_pow = pow
        small = 1 << (8 * (KEY_BYTES - 1) - 1)  # 最高字节为 0 的数

        def fake_pow(*args, **kwargs):  # noqa: ANN002, ANN003
            return small

        mod.pow = fake_pow
        try:
            out = mod.generate_password2("TestPass123")
        finally:
            mod.pow = original_pow
        self.assertEqual(len(out), EXPECTED_HEX_LEN)
        self.assertTrue(out.startswith("00"))


class Password2BoundaryTests(unittest.TestCase):
    """长度边界：能装下的要通过，装不下的要明确拒绝。"""

    def test_max_length_password_is_accepted(self) -> None:
        max_bytes = KEY_BYTES - 11
        out = generate_password2("a" * max_bytes)
        self.assertEqual(len(out), EXPECTED_HEX_LEN)

    def test_too_long_password_is_rejected(self) -> None:
        max_bytes = KEY_BYTES - 11
        with self.assertRaises(ValueError):
            generate_password2("a" * (max_bytes + 1))

    def test_multibyte_password_counts_bytes_not_characters(self) -> None:
        """中文一个字 3 字节，按字节数限长而不是字符数。"""
        max_bytes = KEY_BYTES - 11
        # 能装下的中文（每字 3 字节）
        generate_password2("中" * (max_bytes // 3))
        # 超出即拒绝
        with self.assertRaises(ValueError):
            generate_password2("中" * (max_bytes // 3 + 1))

    def test_public_key_shape_is_1024_bit(self) -> None:
        self.assertEqual(KEY_BYTES, 128)
        self.assertEqual(int(HARD_CODED_EXPONENT, 16), 65537)


if __name__ == "__main__":
    unittest.main()
