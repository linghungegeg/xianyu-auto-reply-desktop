"""Electron 本地客户端运行时桥接。

只复用 launcher.service_manager.ServiceManager，不实现第二套服务管理。
"""
from __future__ import annotations

import json
import signal
import sys
import threading
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def main() -> int:
    from common.services.backend_web_loader import _load_backend_web_module

    hotfix_service = _load_backend_web_module("_launcher_hotfix_recovery", "backend-web/app/services/hotfix_service.py")
    hotfix_service.recover_interrupted_apply()
    from launcher.service_manager import ServiceManager

    stop_event = threading.Event()
    manager = ServiceManager(PROJECT_ROOT)

    def _stop(_signum=None, _frame=None):  # noqa: ANN001
        stop_event.set()

    for sig_name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            signal.signal(sig, _stop)

    try:
        runtime = manager.get_local_runtime_config()
        results = manager.start_all(runtime)
        errors = manager.get_errors()
        print(json.dumps({"event": "started", "results": results, "errors": errors}, ensure_ascii=False), flush=True)
        if not all(results.values()):
            print(json.dumps({"event": "failed", "results": results, "errors": errors}, ensure_ascii=False), file=sys.stderr, flush=True)
            return 1
        stop_event.wait()
        return 0
    finally:
        manager.stop_all()


if __name__ == "__main__":
    raise SystemExit(main())
