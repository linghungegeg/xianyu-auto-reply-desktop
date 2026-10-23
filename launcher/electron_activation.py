"""Electron 激活 IPC 助手。

只复用现有 launcher.activation 与 launcher.hardware_id，不实现第二套授权源。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _response(success: bool, message: str, data: dict | None = None) -> None:
    print(json.dumps({
        "success": success,
        "message": message,
        "data": data or None,
    }, ensure_ascii=True))


def _read_payload() -> dict:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _format_license_data(result: dict, machine_id: str) -> dict:
    return {
        "expire_ts": int(result.get("expire_ts") or 0),
        "expired": bool(result.get("expired")),
        "machine_id": machine_id,
    }


def main() -> int:
    from launcher.activation import (
        get_local_license_identity,
        load_local_license_status,
        rebind_server_card,
        redeem_server_card,
    )
    from launcher.hardware_id import generate_machine_id

    action = sys.argv[1] if len(sys.argv) > 1 else ""
    payload = _read_payload()
    machine_id = generate_machine_id()

    if action == "machine-id":
        _response(True, "机器码获取成功", {"machine_id": machine_id})
        return 0

    if action == "status":
        result = load_local_license_status(machine_id)
        _response(
            bool(result.get("valid")),
            str(result.get("message") or "激活状态查询完成"),
            _format_license_data(result, machine_id),
        )
        return 0

    if action == "identity":
        identity = get_local_license_identity(machine_id)
        if not identity:
            _response(False, "未找到有效本机卡密")
            return 0
        _response(True, "本机卡密读取成功", identity)
        return 0

    card_code = str(payload.get("cardCode") or "").strip().upper()
    if not card_code:
        _response(False, "请输入激活卡密")
        return 0

    if action == "redeem":
        result = redeem_server_card(machine_id, card_code)
    elif action == "rebind":
        result = rebind_server_card(machine_id, card_code)
    else:
        _response(False, "未知激活操作")
        return 0

    _response(
        bool(result.get("valid")),
        str(result.get("message") or "激活操作完成"),
        _format_license_data(result, machine_id),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
