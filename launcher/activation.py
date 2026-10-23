"""
激活码验证模块

功能：
1. 根据机器码 + 到期时间生成带有效期的激活码
2. 验证激活码是否匹配当前机器码且未过期
3. 保存/读取激活验证文件（含到期时间）
4. 提供到期时间查询接口供GUI显示
"""
import hashlib
import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlparse
from datetime import datetime, timezone, timedelta
from pathlib import Path

# 激活码生成用的密钥盐值
_SECRET_SALT = "XianyuAutoReply@2024#Lic"

# 验证文件名
_LICENSE_FILE = "license.dat"
_DEFAULT_ACTIVATION_API_URL = "https://xy.1yxku.com/api/v1/activation"
_LICENSE_HEARTBEAT_INTERVAL_SECONDS = 6 * 60 * 60

# 北京时间时区
_BJ_TZ = timezone(timedelta(hours=8))


def _get_license_path() -> Path:
    """
    获取验证文件路径

    验证文件保存在exe同级目录，或项目根目录下的data文件夹中

    Returns:
        验证文件的完整路径
    """
    from launcher.frozen_detect import get_project_root
    configured_dir = os.environ.get("LOCAL_CLIENT_DATA_DIR", "").strip()
    data_dir = Path(configured_dir) if configured_dir else get_project_root() / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / _LICENSE_FILE


def _get_activation_api_url() -> str:
    from launcher.frozen_detect import get_project_root
    config_path = get_project_root() / "data" / "update_config.json"
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return _DEFAULT_ACTIVATION_API_URL
    explicit_url = str(data.get("activation_api_url") or "").strip().rstrip("/")
    if explicit_url:
        return explicit_url
    return _DEFAULT_ACTIVATION_API_URL


def _is_safe_activation_base_url(base_url: str) -> bool:
    parsed = urlparse(base_url)
    if parsed.scheme == "https":
        return True
    if parsed.scheme != "http":
        return False
    return parsed.hostname in {"127.0.0.1", "localhost", "::1"}


def _iso_to_ts(value: str) -> int:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_BJ_TZ)
    return int(parsed.timestamp())


def _coerce_int(value: object, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _build_license_check_hash(
    machine_id: str,
    activation_code: str,
    expire_ts: int,
    last_heartbeat_ts: int = 0,
) -> str:
    return hashlib.sha256(
        f"{machine_id}:{activation_code}:{expire_ts}:{last_heartbeat_ts}:{_SECRET_SALT}"
        .encode("utf-8")
    ).hexdigest()[:16].upper()


def _build_legacy_license_check_hash(
    machine_id: str,
    activation_code: str,
    expire_ts: int,
) -> str:
    return hashlib.sha256(
        f"{machine_id}:{activation_code}:{expire_ts}:{_SECRET_SALT}"
        .encode("utf-8")
    ).hexdigest()[:16].upper()


def _request_server_card(action: str, machine_id: str, card_code: str) -> dict:
    base_url = _get_activation_api_url()
    if not base_url:
        return {"success": False, "message": "未配置服务端激活接口"}
    if not _is_safe_activation_base_url(base_url):
        return {"success": False, "message": "服务端激活接口必须使用 HTTPS"}

    payload = json.dumps({
        "machine_id": machine_id.strip().upper(),
        "card_code": card_code.strip().upper(),
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/client/{action}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8")
            data = json.loads(body)
            if isinstance(data, dict):
                return {
                    "success": False,
                    "message": data.get("message") or data.get("detail") or f"服务端激活接口返回 {exc.code}",
                }
        except Exception:
            pass
        return {"success": False, "message": f"服务端激活接口返回 {exc.code}"}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"success": False, "message": f"服务端激活接口不可用: {exc}"}
    try:
        data = json.loads(body)
    except Exception:
        return {"success": False, "message": "服务端激活接口返回异常"}
    if not isinstance(data, dict):
        return {"success": False, "message": "服务端激活接口返回异常"}
    return data


def _now_bj() -> datetime:
    """获取当前北京时间"""
    return datetime.now(_BJ_TZ)


def calc_expire_time(unit: str, amount: int) -> int:
    """
    根据维度和数量计算到期时间戳（北京时间）

    Args:
        unit: 时间维度，h=小时 d=天 m=月 y=年
        amount: 数量，必须为正整数
    Returns:
        到期时间的Unix时间戳（秒）
    """
    now = _now_bj()
    if unit == "h":
        expire = now + timedelta(hours=amount)
    elif unit == "d":
        expire = now + timedelta(days=amount)
    elif unit == "m":
        # 月份简单处理：每月按30天
        expire = now + timedelta(days=amount * 30)
    elif unit == "y":
        expire = now + timedelta(days=amount * 365)
    else:
        raise ValueError(f"不支持的时间维度: {unit}，可选: h/d/m/y")
    return int(expire.timestamp())


def generate_activation_code(machine_id: str, expire_ts: int) -> str:
    """
    根据机器码和到期时间戳生成激活码

    激活码格式: {到期时间戳hex大写}-{签名16位大写}
    签名 = SHA256(机器码:到期时间戳:盐) 取前16位

    Args:
        machine_id: 32位大写机器码
        expire_ts: 到期时间的Unix时间戳（秒）
    Returns:
        激活码字符串，格式如 "67E3A1B0-A1B2C3D4E5F67890"
    """
    raise RuntimeError("本地离线激活码生成已禁用，请使用云端卡密")


def verify_activation_code(machine_id: str, activation_code: str) -> dict:
    """
    验证激活码是否匹配机器码，并提取到期时间

    Args:
        machine_id: 32位大写机器码
        activation_code: 激活码字符串
    Returns:
        字典包含:
        - valid: bool 签名是否有效
        - expire_ts: int 到期时间戳（签名无效时为0）
        - expired: bool 是否已过期
    """
    return {"valid": False, "expire_ts": 0, "expired": True, "message": "本地离线激活已禁用，请使用云端卡密"}


def save_license(machine_id: str, activation_code: str,
                 expire_ts: int, used_renew_codes: list = None,
                 last_renew_ts: int = 0, last_heartbeat_ts: int = 0,
                 license_type: str = "server_card") -> bool:
    """
    保存激活信息到验证文件

    Args:
        machine_id: 32位大写机器码
        activation_code: 激活码
        expire_ts: 到期时间戳
        used_renew_codes: 已使用的续期码列表（可选）
        last_renew_ts: 上次续期时间戳（可选，用于一天只能续期一次的校验）
        last_heartbeat_ts: 上次心跳时间戳（可选，用于服务端卡密 6 小时校验）
    Returns:
        True保存成功，False保存失败
    """
    try:
        normalized_heartbeat_ts = max(0, _coerce_int(last_heartbeat_ts, 0))
        check_hash = _build_license_check_hash(
            machine_id,
            activation_code,
            expire_ts,
            normalized_heartbeat_ts,
        )

        data = {
            "machine_id": machine_id,
            "activation_code": activation_code.upper(),
            "expire_ts": expire_ts,
            "check_hash": check_hash,
            "used_renew_codes": used_renew_codes or [],
            "last_renew_ts": last_renew_ts,
            "last_heartbeat_ts": normalized_heartbeat_ts,
            "license_type": license_type,
        }
        license_path = _get_license_path()
        license_path.write_text(
            json.dumps(data, indent=2), encoding="utf-8"
        )
        return True
    except Exception:
        return False


def redeem_server_card(machine_id: str, card_code: str) -> dict:
    result = _request_server_card("redeem", machine_id, card_code)
    if not result.get("success"):
        return {"valid": False, "message": result.get("message") or "卡密兑换失败"}
    expire_ts = _iso_to_ts((result.get("data") or {}).get("expire_at", ""))
    if expire_ts <= 0:
        return {"valid": False, "message": "服务端未返回有效到期时间"}
    now_ts = int(_now_bj().timestamp())
    if not save_license(
        machine_id,
        card_code,
        expire_ts,
        last_heartbeat_ts=now_ts,
        license_type="server_card",
    ):
        return {"valid": False, "message": "激活信息保存失败，请检查磁盘权限"}
    return {"valid": True, "message": result.get("message") or "卡密兑换成功", "expire_ts": expire_ts, "expired": False}


def rebind_server_card(machine_id: str, card_code: str) -> dict:
    result = _request_server_card("rebind", machine_id, card_code)
    if not result.get("success"):
        return {"valid": False, "message": result.get("message") or "换绑失败"}
    saved = redeem_server_card(machine_id, card_code)
    if saved.get("valid"):
        return {"valid": True, "message": result.get("message") or "换绑成功", "expire_ts": saved.get("expire_ts", 0), "expired": False}
    return saved


def _load_local_license_file(current_machine_id: str) -> tuple[dict, dict | None]:
    license_path = _get_license_path()
    _fail = {"valid": False, "machine_changed": False,
             "expire_ts": 0, "expired": False}

    if not license_path.exists():
        return {**_fail, "message": "未找到激活文件，请输入激活码"}, None

    try:
        data = json.loads(license_path.read_text(encoding="utf-8"))
    except Exception:
        return {**_fail, "message": "激活文件损坏，请重新激活"}, None

    stored_mid = data.get("machine_id", "")
    stored_code = data.get("activation_code", "")
    stored_expire = data.get("expire_ts", 0)
    stored_hash = data.get("check_hash", "")
    stored_heartbeat_ts = _coerce_int(data.get("last_heartbeat_ts", 0), 0)
    license_type = data.get("license_type", "local")
    if license_type != "server_card":
        return {**_fail, "message": "本地离线激活已禁用，请使用云端卡密重新激活"}, None

    # 校验文件完整性（防篡改）
    has_heartbeat = "last_heartbeat_ts" in data
    if has_heartbeat:
        expected_hash = _build_license_check_hash(
            stored_mid,
            stored_code,
            stored_expire,
            stored_heartbeat_ts,
        )
    else:
        expected_hash = _build_legacy_license_check_hash(
            stored_mid,
            stored_code,
            stored_expire,
        )
    if stored_hash != expected_hash:
        return {**_fail, "message": "激活文件已被篡改，请重新激活"}, None

    machine_matched = stored_mid == current_machine_id
    if not machine_matched:
        # 同机兼容：只有当前机器码不匹配时才枚举较慢的历史候选机器码。
        try:
            from launcher.hardware_id import generate_machine_id_candidates
            candidates = set(generate_machine_id_candidates())
            candidates.add(current_machine_id)
        except Exception:
            candidates = {current_machine_id}
        machine_matched = stored_mid in candidates

    if not machine_matched:
        return {**_fail, "message": "检测到硬件变更，机器码已变化，请重新激活",
                "machine_changed": True}, None

    now_ts = int(_now_bj().timestamp())
    stored_expire = _coerce_int(stored_expire, 0)
    if stored_expire <= 0:
        return {**_fail, "message": "卡密已到期，请重新激活", "expire_ts": 0, "expired": True}, None
    if now_ts > stored_expire:
        return {**_fail, "message": "卡密已到期，请重新激活", "expire_ts": stored_expire, "expired": True}, None

    local_data = {
        "machine_id": stored_mid,
        "activation_code": stored_code,
        "expire_ts": stored_expire,
        "last_heartbeat_ts": stored_heartbeat_ts,
        "has_heartbeat": has_heartbeat,
        "used_renew_codes": data.get("used_renew_codes") or [],
        "last_renew_ts": _coerce_int(data.get("last_renew_ts", 0), 0),
    }
    return {
        "valid": True,
        "message": "激活验证通过",
        "machine_changed": False,
        "expire_ts": stored_expire,
        "expired": False,
    }, local_data


def load_local_license_status(current_machine_id: str) -> dict:
    """
    只读取本地激活文件并校验签名、机器码和有效期，不请求云端。
    """
    result, _ = _load_local_license_file(current_machine_id)
    return result


def get_local_license_identity(current_machine_id: str) -> dict | None:
    """返回已校验本机许可证的卡密和机器码，仅供本地会话关联云端用户。"""
    result, local_data = _load_local_license_file(current_machine_id)
    if not result.get("valid") or not local_data:
        return None
    card_code = str(local_data.get("activation_code") or "").strip().upper()
    machine_id = str(local_data.get("machine_id") or "").strip().upper()
    if not card_code or not machine_id:
        return None
    return {"card_code": card_code, "machine_id": machine_id}


def load_and_verify_license(current_machine_id: str) -> dict:
    """
    加载验证文件并校验激活状态。

    本地文件有效且心跳未到期时直接返回；心跳到期才请求云端卡密状态。
    """
    local_result, local_data = _load_local_license_file(current_machine_id)
    if not local_result.get("valid") or not local_data:
        return local_result

    now_ts = int(_now_bj().timestamp())
    stored_heartbeat_ts = _coerce_int(local_data.get("last_heartbeat_ts", 0), 0)
    heartbeat_due = (
        stored_heartbeat_ts <= 0
        or now_ts - stored_heartbeat_ts >= _LICENSE_HEARTBEAT_INTERVAL_SECONDS
    )

    if not local_data.get("has_heartbeat"):
        if not save_license(
            current_machine_id,
            str(local_data["activation_code"]),
            int(local_data["expire_ts"]),
            list(local_data.get("used_renew_codes") or []),
            _coerce_int(local_data.get("last_renew_ts", 0), 0),
            now_ts,
            license_type="server_card",
        ):
            return {
                "valid": False,
                "machine_changed": False,
                "message": "心跳缓存刷新失败，请检查磁盘权限",
                "expire_ts": int(local_data["expire_ts"]),
                "expired": False,
            }
        return local_result

    if not heartbeat_due:
        return local_result

    result = _request_server_card("status", current_machine_id, str(local_data["activation_code"]))
    stored_expire = int(local_data["expire_ts"])
    if not result.get("success"):
        return {
            "valid": False,
            "machine_changed": False,
            "message": result.get("message") or "心跳验证失败，请联网后重试",
            "expire_ts": stored_expire,
            "expired": False,
        }

    expire_ts = _iso_to_ts((result.get("data") or {}).get("expire_at", ""))
    if expire_ts <= 0:
        return {
            "valid": False,
            "machine_changed": False,
            "message": "服务端未返回有效到期时间",
            "expire_ts": stored_expire,
            "expired": False,
        }
    if not save_license(
        current_machine_id,
        str(local_data["activation_code"]),
        expire_ts,
        list(local_data.get("used_renew_codes") or []),
        _coerce_int(local_data.get("last_renew_ts", 0), 0),
        now_ts,
        license_type="server_card",
    ):
        return {
            "valid": False,
            "machine_changed": False,
            "message": "心跳缓存刷新失败，请检查磁盘权限",
            "expire_ts": stored_expire,
            "expired": False,
        }
    return {
        "valid": True,
        "message": result.get("message") or "激活验证通过",
        "machine_changed": False,
        "expire_ts": expire_ts,
        "expired": False,
    }


def calc_duration_seconds(unit: str, amount: int) -> int:
    """
    根据维度和数量计算时长（秒数）

    Args:
        unit: 时间维度，h=小时 d=天 m=月 y=年
        amount: 数量，必须为正整数
    Returns:
        时长秒数
    """
    if unit == "h":
        return amount * 3600
    elif unit == "d":
        return amount * 86400
    elif unit == "m":
        return amount * 30 * 86400
    elif unit == "y":
        return amount * 365 * 86400
    else:
        raise ValueError(f"不支持的时间维度: {unit}，可选: h/d/m/y")


def generate_renew_code(machine_id: str, duration_seconds: int) -> str:
    """
    生成续期激活码（以R开头，区别于普通激活码）

    续期码格式: R{时长秒数hex大写}-{签名16位大写}
    签名 = SHA256(机器码:R:时长秒数:盐) 取前16位

    Args:
        machine_id: 32位大写机器码
        duration_seconds: 要续期的时长（秒）
    Returns:
        续期码字符串，格式如 "R278D00-A1B2C3D4E5F67890"
    """
    raise RuntimeError("本地离线续期码生成已禁用，请使用云端卡密")


def verify_renew_code(machine_id: str, renew_code: str) -> dict:
    """
    验证续期激活码是否匹配机器码，并提取续期时长

    Args:
        machine_id: 32位大写机器码
        renew_code: 续期码字符串（以R开头）
    Returns:
        字典包含:
        - valid: bool 签名是否有效
        - duration_seconds: int 续期时长秒数（无效时为0）
    """
    return {"valid": False, "duration_seconds": 0, "message": "本地离线续期已禁用，请使用云端卡密"}


def _load_used_renew_codes() -> list:
    """
    从验证文件中加载已使用的续期码列表

    Returns:
        已使用续期码的字符串列表，文件不存在或解析失败返回空列表
    """
    license_path = _get_license_path()
    if not license_path.exists():
        return []
    try:
        data = json.loads(license_path.read_text(encoding="utf-8"))
        return data.get("used_renew_codes", [])
    except Exception:
        return []


def _load_last_renew_ts() -> int:
    """
    从验证文件中加载上次续期时间戳

    Returns:
        上次续期的Unix时间戳，文件不存在或无记录返回0
    """
    license_path = _get_license_path()
    if not license_path.exists():
        return 0
    try:
        data = json.loads(license_path.read_text(encoding="utf-8"))
        return data.get("last_renew_ts", 0)
    except Exception:
        return 0


def renew_license(machine_id: str, renew_code: str) -> dict:
    """
    使用续期码对现有激活进行续期（时长叠加到原到期时间）

    Args:
        machine_id: 32位大写机器码
        renew_code: 续期码字符串
    Returns:
        字典包含:
        - success: bool 续期是否成功
        - message: str 结果说明
        - new_expire_ts: int 新的到期时间戳（失败时为0）
    """
    return {"success": False, "message": "本地离线续期已禁用，请使用云端卡密", "new_expire_ts": 0}


def revoke_license() -> dict:
    """
    注销激活状态，删除激活验证文件

    Returns:
        字典包含:
        - success: bool 注销是否成功
        - message: str 结果说明
    """
    license_path = _get_license_path()
    if not license_path.exists():
        return {"success": False, "message": "当前没有激活记录"}
    try:
        license_path.unlink()
        return {"success": True, "message": "激活已注销，请重新激活"}
    except Exception as e:
        return {"success": False, "message": f"注销失败: {e}"}


def format_expire_time(expire_ts: int) -> str:
    """
    将到期时间戳格式化为北京时间字符串

    Args:
        expire_ts: Unix时间戳
    Returns:
        格式化字符串，如 "2026-03-30 18:00:00"
    """
    if expire_ts <= 0:
        return "未知"
    dt = datetime.fromtimestamp(expire_ts, tz=_BJ_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def get_remaining_text(expire_ts: int) -> str:
    """
    计算剩余时间并返回可读文本

    Args:
        expire_ts: 到期时间戳
    Returns:
        剩余时间文本，如 "剩余 3天12小时" 或 "已过期"
    """
    if expire_ts <= 0:
        return "未知"
    now_ts = int(_now_bj().timestamp())
    diff = expire_ts - now_ts
    if diff <= 0:
        return "已过期"

    days = diff // 86400
    hours = (diff % 86400) // 3600
    minutes = (diff % 3600) // 60

    if days > 0:
        return f"剩余 {days}天{hours}小时"
    elif hours > 0:
        return f"剩余 {hours}小时{minutes}分钟"
    else:
        return f"剩余 {minutes}分钟"
