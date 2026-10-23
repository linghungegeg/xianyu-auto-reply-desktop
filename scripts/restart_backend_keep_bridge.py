"""重启 backend-web 服务，保留 Electron bridge 凭证与前端。

改价/下架/删除等平台操作依赖 Electron bridge，其 URL 与 token 由 Electron 启动时
随机生成并注入后端进程环境。整机重启 Electron 会换掉 token，还会丢失分区登录态
（需回灌 cookie + 重载页面）。因此这里只重启后端，并从原进程读取环境变量原样复用。

用法:
    python scripts/restart_backend_keep_bridge.py
"""
from __future__ import annotations

import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend-web"
MAIN_PY = BACKEND_DIR / "main.py"
LOG_FILE = BACKEND_DIR / "logs" / "backend-web.stdout.log"
HEALTH_URL = "http://127.0.0.1:8089/health"

# 这些变量必须原样继承，否则平台调用会失去 bridge 凭证。
REQUIRED_ENV = (
    "ELECTRON_ACCOUNT_BRIDGE_URL",
    "ELECTRON_ACCOUNT_BRIDGE_TOKEN",
    "LOCAL_CLIENT_MODE",
    "DATABASE_BACKEND",
    "LOCAL_CLIENT_DATA_DIR",
    "LOCAL_SQLITE_PATH",
    "PYTHONPATH",
    "HOST",
    "ENVIRONMENT",
    "LOG_LEVEL",
    "STATIC_DIR",
    "BACKUP_DIR",
    "CAPTCHA_DRISSIONPAGE_FALLBACK_ENABLED",
    "SQLITE_BUSY_TIMEOUT",
    "AUTO_START_WEBSOCKET",
)


def find_backend_process() -> psutil.Process | None:
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if not proc.info.get("name", "").lower().startswith("python"):
            continue
        joined = " ".join(cmdline)
        if str(MAIN_PY) in joined and str(BACKEND_DIR) in joined:
            return proc
    return None


def find_sibling_service_env() -> dict[str, str] | None:
    """从同由 electron_runtime 启动的兄弟服务（websocket/scheduler）继承环境。

    后端进程可能已崩溃（例如上次重启因代码语法错误失败），此时没有 backend-web
    进程可读环境。websocket/scheduler 与它由同一个父进程启动，环境变量完全一致，
    因此可从它们恢复 bridge 凭证，避免整机重启 Electron（那会换掉 bridge token
    并丢失分区登录态）。
    """
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cmdline = " ".join(proc.info.get("cmdline") or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if not proc.info.get("name", "").lower().startswith("python"):
            continue
        if "main.py" not in cmdline:
            continue
        if "websocket" not in cmdline and "scheduler" not in cmdline:
            continue
        try:
            env = proc.environ()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if env.get("ELECTRON_ACCOUNT_BRIDGE_URL") and env.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN"):
            print(f"[信息] 后端未运行，从兄弟服务 PID={proc.info['pid']} 继承环境")
            return dict(env)
    return None


def capture_env(proc: psutil.Process) -> dict[str, str]:
    try:
        raw = proc.environ()
    except (psutil.NoSuchProcess, psutil.AccessDenied) as exc:
        raise SystemExit(f"无法读取后端进程环境变量: {exc}") from exc

    env = dict(raw)
    missing = [key for key in REQUIRED_ENV if key not in env]
    if missing:
        print(f"[警告] 原进程缺少这些变量，将不注入: {', '.join(missing)}")
    bridge_url = env.get("ELECTRON_ACCOUNT_BRIDGE_URL")
    token = env.get("ELECTRON_ACCOUNT_BRIDGE_TOKEN")
    print(f"[信息] bridge={bridge_url} token长度={len(token) if token else 0}")
    if not bridge_url or not token:
        raise SystemExit("原后端进程没有 bridge 凭证，重启会丢失平台调用能力，已中止")
    return env


def wait_for_health(timeout: float = 40.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)
    return False


def start_backend(env: dict[str, str]) -> int:
    """用给定环境启动后端并等待健康检查。"""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    stdout_handle = open(LOG_FILE, "w", encoding="utf-8")
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS

    print("[信息] 启动新后端进程 ...")
    subprocess.Popen(
        [sys.executable, str(MAIN_PY)],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=stdout_handle,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        creationflags=creationflags,
        close_fds=True,
    )

    if wait_for_health():
        print("[成功] 后端已就绪（bridge 凭证保持不变）")
        return 0

    print("[失败] 健康检查超时，日志尾部:")
    try:
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[-40:]:
            print("  " + line)
    except OSError as exc:
        print(f"  无法读取日志: {exc}")
    return 1


def main() -> int:
    proc = find_backend_process()
    if proc is None:
        # 后端已崩溃：从兄弟服务继承环境后直接启动
        env = find_sibling_service_env()
        if env is None:
            raise SystemExit(
                "未找到运行中的 backend-web 进程，也无法从 websocket/scheduler 恢复环境。\n"
                "请确认应用已启动，或重启 Electron 客户端。"
            )
        print("[信息] 后端未运行，将直接启动")
        return start_backend(env)

    print(f"[信息] 找到后端进程 PID={proc.pid}")
    env = capture_env(proc)

    print(f"[信息] 停止 PID={proc.pid} ...")
    for child in proc.children(recursive=True):
        try:
            child.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    proc.kill()
    proc.wait(timeout=10)
    print("[信息] 已停止")

    # 等端口释放
    for _ in range(20):
        if find_backend_process() is None:
            break
        time.sleep(0.5)

    return start_backend(env)


if __name__ == "__main__":
    raise SystemExit(main())
