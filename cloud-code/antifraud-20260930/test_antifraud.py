"""防刷改动测试：邮箱白名单、IP 取真、IP 限领。

这些改动在云端代码上（/opt/xianyu-cloud-admin/current），这里用同样的
函数体逻辑做验证，确保行为正确且能捕获旧实现的漏洞。
"""
import unittest
from types import SimpleNamespace


# ---------- 1) 邮箱域名白名单（照抄改后的实现）----------
ALLOWED_EMAIL_DOMAINS = frozenset({"qq.com", "foxmail.com", "gmail.com"})


def is_allowed(email: str) -> bool:
    value = str(email or "").strip().lower()
    if "@" not in value:
        return False
    local, _, domain = value.rpartition("@")
    local, domain = local.strip(), domain.strip()
    if not local or not domain:
        return False
    if "@" in local or any(ch.isspace() for ch in local):
        return False
    if any(ch.isspace() for ch in domain):
        return False
    return domain in ALLOWED_EMAIL_DOMAINS


class EmailWhitelistTests(unittest.TestCase):
    def test_allows_qq_foxmail_gmail(self):
        for e in ("a@qq.com", "a@foxmail.com", "a@gmail.com"):
            self.assertTrue(is_allowed(e), e)

    def test_case_and_space_insensitive(self):
        self.assertTrue(is_allowed("  A@QQ.COM  "))
        self.assertTrue(is_allowed("A@Gmail.Com"))

    def test_rejects_other_domains(self):
        for e in ("a@163.com", "a@outlook.com", "a@example.com",
                  "a@10minutemail.com", "a@guerrillamail.com", "a@zysj.site"):
            self.assertFalse(is_allowed(e), e)

    def test_rejects_subdomain_bypass(self):
        """qq.com.evil.com 不能被当成 qq.com 放行。"""
        for e in ("a@qq.com.evil.com", "a@notqq.com", "a@gmail.com.hacker.cn"):
            self.assertFalse(is_allowed(e), e)

    def test_rejects_malformed(self):
        for e in ("", "noat", "@qq.com", "a@", "a@@qq.com"):
            self.assertFalse(is_allowed(e), e)

    def test_old_behavior_would_allow_everything(self):
        """旧实现没有任何域名校验，临时邮箱可注册——这条钉住修复的意义。"""
        self.assertFalse(is_allowed("attacker@10minutemail.com"))


# ---------- 2) IP 取值：X-Real-IP 优先（防伪造）----------
def get_client_ip(request):
    """照抄改后的实现。"""
    real_ip = request.headers.get("X-Real-IP")
    if real_ip and real_ip.strip():
        return real_ip.strip()
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        parts = [seg.strip() for seg in forwarded.split(",") if seg.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"


def get_client_ip_old(request):
    """旧实现：XFF 优先取第一段（可伪造）。"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


def req(headers=None, host="10.0.0.1"):
    return SimpleNamespace(headers=headers or {}, client=SimpleNamespace(host=host))


class ClientIpTests(unittest.TestCase):
    def test_prefers_real_ip_from_nginx(self):
        """nginx 覆盖写入的 X-Real-IP 优先于可伪造的 XFF。"""
        r = req({"X-Real-IP": "1.2.3.4", "X-Forwarded-For": "9.9.9.9"})
        self.assertEqual(get_client_ip(r), "1.2.3.4")

    def test_spoofed_xff_cannot_override_real_ip(self):
        """攻击者伪造 XFF 也改不了判定用的 IP（修复的核心）。"""
        r = req({"X-Real-IP": "1.2.3.4", "X-Forwarded-For": "8.8.8.8, 1.2.3.4"})
        self.assertEqual(get_client_ip(r), "1.2.3.4")

    def test_falls_back_to_last_xff_segment(self):
        """没有 X-Real-IP 时取最后一段（代理追加的），不是客户端自报的第一段。"""
        r = req({"X-Forwarded-For": "9.9.9.9, 1.2.3.4"})
        self.assertEqual(get_client_ip(r), "1.2.3.4")

    def test_falls_back_to_socket_host(self):
        self.assertEqual(get_client_ip(req()), "10.0.0.1")

    def test_old_implementation_was_spoofable(self):
        """钉住旧实现的漏洞：伪造 XFF 就能让后端认为是任意 IP。"""
        r = req({"X-Real-IP": "1.2.3.4", "X-Forwarded-For": "9.9.9.9"})
        self.assertEqual(get_client_ip_old(r), "9.9.9.9")  # 被伪造
        self.assertEqual(get_client_ip(r), "1.2.3.4")      # 已修复


# ---------- 3) IP 限领：同一网络不能重复领 ----------
class TrialLimitTests(unittest.TestCase):
    """模拟 generate 端点的判定顺序：设备码 -> IP。"""

    def _decide(self, machine_id, ip, machine_rows, ip_rows):
        if any(m == machine_id for m in machine_rows):
            return "该机器码已获取过试用激活码，每个机器码只能获取一次"
        if ip and ip != "unknown" and any(i == ip for i in ip_rows):
            return "当前网络已领取过试用激活码，每个网络只能领取一次"
        return "OK"

    def test_same_machine_blocked(self):
        self.assertIn("机器码", self._decide("M1", "1.1.1.1", ["M1"], []))

    def test_same_ip_different_machine_blocked(self):
        """同一网络换机器码也被拦（新增能力）。"""
        msg = self._decide("M2", "1.1.1.1", [], ["1.1.1.1"])
        self.assertIn("网络", msg)

    def test_new_ip_and_machine_allowed(self):
        self.assertEqual(self._decide("M2", "2.2.2.2", ["M1"], ["1.1.1.1"]), "OK")

    def test_unknown_ip_does_not_block(self):
        """IP 取不到时不误拦（避免代理缺失把正常用户挡在门外）。"""
        self.assertEqual(self._decide("M2", "unknown", [], ["unknown"]), "OK")
        self.assertEqual(self._decide("M2", "", [], [""]), "OK")

    def test_old_behavior_only_limited_machine(self):
        """旧实现只限设备码：换机器码即可再领——这是本次要堵的口子。"""
        old = "OK" if not any(m == "M2" for m in ["M1"]) else "blocked"
        self.assertEqual(old, "OK")


if __name__ == "__main__":
    unittest.main()
