"""
服务进程管理模块

功能：
1. 启动4个子服务（backend-web、websocket、scheduler、前端静态服务）
2. 管理子进程生命周期
3. 生成各服务的.env配置文件
4. 前端使用带API代理功能的HTTP服务器托管dist静态文件
5. 支持开发模式（subprocess）和打包模式（standalone目录内subprocess）
"""
import functools
import http.server
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from launcher.process_utils import kill_process_tree, kill_by_port, check_port
from launcher.frozen_detect import is_frozen, get_project_root
from typing import Optional


# 前端代理目标配置
# 注意：/static/uploads/ 代理到后端（上传文件），其余/static/由前端静态服务器直接提供
_PROXY_RULES = {
    "/api/": "http://127.0.0.1:8089",
    "/static/uploads/": "http://127.0.0.1:8089",
}

DEFAULT_SERVICE_PORTS = {
    "backend-web": 8089,
    "websocket": 8090,
    "scheduler": 8091,
    "frontend": 9000,
}


class FrontendHandler(http.server.SimpleHTTPRequestHandler):
    """
    前端静态文件服务器请求处理器
    
    功能：
    1. 托管前端dist目录的静态文件
    2. 对/api/和/static/请求代理到后端服务
    3. 对SPA路由返回index.html（Vue/React路由兼容）
    """
    
    def __init__(self, *args, dist_dir: str = "", **kwargs):
        """初始化，设置dist目录"""
        self._dist_dir = dist_dir
        super().__init__(*args, directory=dist_dir, **kwargs)

    def end_headers(self):
        request_path = self.path.split("?", 1)[0]
        if request_path == "/" or request_path.endswith("/index.html") or not Path(request_path).suffix:
            self.send_header("Cache-Control", "no-cache")
        elif request_path.startswith("/assets/"):
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "public, max-age=86400")
        super().end_headers()
    
    def do_GET(self):
        """处理GET请求，支持代理和SPA路由回退"""
        # 检查是否需要代理
        for prefix, target in _PROXY_RULES.items():
            if self.path.startswith(prefix):
                self._proxy_request(target)
                return
        
        # 检查静态文件是否存在，不存在则回退到index.html（SPA路由）
        file_path = Path(self._dist_dir) / self.path.lstrip("/").split("?")[0]
        if not file_path.exists() and not file_path.suffix:
            self.path = "/index.html"
        
        super().do_GET()
    
    def do_POST(self):
        """处理POST请求，代理到后端"""
        for prefix, target in _PROXY_RULES.items():
            if self.path.startswith(prefix):
                self._proxy_request(target)
                return
        self.send_error(404)
    
    def do_PUT(self):
        """处理PUT请求，代理到后端"""
        for prefix, target in _PROXY_RULES.items():
            if self.path.startswith(prefix):
                self._proxy_request(target)
                return
        self.send_error(404)
    
    def do_DELETE(self):
        """处理DELETE请求，代理到后端"""
        for prefix, target in _PROXY_RULES.items():
            if self.path.startswith(prefix):
                self._proxy_request(target)
                return
        self.send_error(404)
    
    def _proxy_request(self, target_base: str):
        """
        将请求代理到后端服务
        
        Args:
            target_base: 后端服务基地址，如 http://127.0.0.1:8089
        """
        try:
            target_url = f"{target_base}{self.path}"
            
            # 读取请求体
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length) if content_length > 0 else None
            
            # 构建代理请求
            req = urllib.request.Request(target_url, data=body, method=self.command)
            
            # 复制请求头（排除Host）
            for header, value in self.headers.items():
                if header.lower() not in ("host", "content-length"):
                    req.add_header(header, value)
            
            # 发送请求
            with urllib.request.urlopen(req, timeout=600) as resp:
                self.send_response(resp.status)
                for header, value in resp.getheaders():
                    if header.lower() not in ("transfer-encoding", "connection"):
                        self.send_header(header, value)
                self.end_headers()
                self.wfile.write(resp.read())
        except urllib.error.HTTPError as e:
            body = e.read()
            self.send_response(e.code)
            has_content_type = False
            for header, value in e.headers.items():
                header_name = header.lower()
                if header_name in ("transfer-encoding", "connection"):
                    continue
                if header_name == "content-type":
                    has_content_type = True
                self.send_header(header, value)
            if not has_content_type:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            error_msg = f'{{"success":false,"code":502,"message":"代理请求失败: {str(e)}","data":null}}'
            self.wfile.write(error_msg.encode("utf-8"))
    
    def log_message(self, format, *args):
        """抑制日志输出，避免控制台刷屏"""
        pass


class FrontendHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


class ServiceManager:
    """
    服务进程管理器
    
    负责启动、监控、停止4个子服务进程。
    支持两种模式：
    - 开发模式：用当前Python解释器subprocess启动各服务main.py
    - 打包模式：standalone目录中包含完整Python运行时，同样用subprocess启动
    """
    
    def __init__(self, project_root: Path):
        """
        初始化服务管理器
        
        Args:
            project_root: 项目根目录路径
        """
        self.project_root = project_root
        self._processes: dict[str, subprocess.Popen] = {}
        self._frontend_thread: Optional[threading.Thread] = None
        self._frontend_server = None
        self._stopped = False
        self._service_errors: dict[str, str] = {}
        self._log_handles: dict[str, object] = {}
        self._service_ports = dict(DEFAULT_SERVICE_PORTS)
        self._runtime_env: dict[str, str] = {}
        # 每个服务自己的环境变量：只读包体（macOS .app）下不再写 .env，改由子进程环境注入
        self._service_envs: dict[str, dict[str, str]] = {}

    def get_local_runtime_config(self) -> dict:
        """生成本地客户端服务运行配置。"""
        data_dir = Path(os.environ.get("LOCAL_CLIENT_DATA_DIR", "") or self.project_root / "data")
        sqlite_path = Path(os.environ.get("LOCAL_SQLITE_PATH", "") or data_dir / "app.sqlite")
        runtime = {
            "backend_web_port": self._read_port("BACKEND_WEB_PORT", DEFAULT_SERVICE_PORTS["backend-web"]),
            "websocket_port": self._read_port("WEBSOCKET_PORT", DEFAULT_SERVICE_PORTS["websocket"]),
            "scheduler_port": self._read_port("SCHEDULER_PORT", DEFAULT_SERVICE_PORTS["scheduler"]),
            "frontend_port": self._read_port("FRONTEND_PORT", DEFAULT_SERVICE_PORTS["frontend"]),
            "local_client_data_dir": data_dir.as_posix(),
            "local_sqlite_path": sqlite_path.as_posix(),
            "backup_dir": (self.project_root / "backups").as_posix(),
        }
        self._service_ports = {
            "backend-web": int(runtime["backend_web_port"]),
            "websocket": int(runtime["websocket_port"]),
            "scheduler": int(runtime["scheduler_port"]),
            "frontend": int(runtime["frontend_port"]),
        }
        return runtime

    def get_service_ports(self) -> dict[str, int]:
        """返回当前服务端口。"""
        return dict(self._service_ports)

    def get_frontend_url(self) -> str:
        """返回本地前端访问地址。"""
        return f"http://127.0.0.1:{self._service_ports['frontend']}"

    def get_service_url(self, service_name: str) -> str:
        """返回本地服务访问地址。"""
        return f"http://127.0.0.1:{self._service_ports[service_name]}"

    @staticmethod
    def _read_port(env_name: str, default: int) -> int:
        try:
            value = int(os.environ.get(env_name, default))
        except (TypeError, ValueError):
            return default
        if value <= 0 or value > 65535:
            return default
        return value

    def _normalize_runtime_config(self, config: Optional[dict]) -> dict:
        runtime = self.get_local_runtime_config()
        if config:
            runtime.update({k: v for k, v in config.items() if v is not None})
        self._service_ports = {
            "backend-web": int(runtime["backend_web_port"]),
            "websocket": int(runtime["websocket_port"]),
            "scheduler": int(runtime["scheduler_port"]),
            "frontend": int(runtime["frontend_port"]),
        }
        backend_url = self.get_service_url("backend-web")
        _PROXY_RULES["/api/"] = backend_url
        _PROXY_RULES["/static/uploads/"] = backend_url
        return runtime

    def _build_common_env(self, runtime: dict) -> dict[str, str]:
        env = {
            "ENVIRONMENT": "local",
            "LOG_LEVEL": "INFO",
            "DATABASE_BACKEND": "sqlite",
            "LOCAL_CLIENT_MODE": "true",
            "LOCAL_CLIENT_DATA_DIR": str(runtime["local_client_data_dir"]),
            "LOCAL_SQLITE_PATH": str(runtime["local_sqlite_path"]),
            "LOCAL_BROWSER_PROFILE_DIR": str(Path(runtime["local_client_data_dir"]) / "browser_profile"),
            # 浏览器自动化统一走内置 Electron 浏览器（经 bridge /cdp 接入）。
            "CAPTCHA_DRISSIONPAGE_FALLBACK_ENABLED": "false",
            "SQLITE_BUSY_TIMEOUT": "30",
            "HOST": "127.0.0.1",
            "STATIC_DIR": "data",
            "BACKUP_DIR": str(runtime["backup_dir"]),
        }
        # macOS 打包后的 .app 包体只读：上传图片和自动备份都要落到用户数据目录，
        # 否则会往签名过的包体里写文件（破坏 codesign），且在转位运行（只读挂载）时直接失败。
        if os.environ.get("LOCAL_LOG_DIR", "").strip():
            data_dir = Path(runtime["local_client_data_dir"])
            env["STATIC_DIR"] = str(data_dir / "static")
            env["BACKUP_DIR"] = str(data_dir / "backups")
        return env

    @staticmethod
    def _format_env(env: dict[str, str]) -> str:
        return "".join(f"{key}={value}\n" for key, value in env.items())

    @staticmethod
    def _powershell_single_quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    def _cleanup_stale_local_runtime(self) -> None:
        """
        清理同一发布目录下残留的本地客户端服务。

        只匹配当前 project_root 下三个服务入口和当前配置端口，避免误杀其他 Python
        或其他项目进程。
        """
        for port in self._service_ports.values():
            kill_by_port(port)

        if sys.platform != "win32":
            return

        service_entries = [
            str(self.project_root / "backend-web" / "main.py"),
            str(self.project_root / "websocket" / "main.py"),
            str(self.project_root / "scheduler" / "main.py"),
        ]
        quoted_entries = ", ".join(self._powershell_single_quote(path) for path in service_entries)
        script = (
            f"$needles = @({quoted_entries}); "
            "$targets = Get-CimInstance Win32_Process | Where-Object { "
            "$cmd = $_.CommandLine; "
            "$_.Name -in @('python.exe','pythonw.exe','python3.exe') -and $cmd -and "
            "($needles | Where-Object { $cmd.Contains($_) }).Count -gt 0 "
            "}; "
            "$targets | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True,
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            pass

    def _stop_process(self, name: str) -> None:
        process = self._processes.pop(name, None)
        if process is not None:
            kill_process_tree(process.pid)
            try:
                process.wait(timeout=3)
            except Exception:
                pass
        handle = self._log_handles.pop(name, None)
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass

    @staticmethod
    def _wait_for_http_ok(url: str, timeout_seconds: float, interval: float = 0.5) -> bool:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            try:
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=2) as resp:
                    if resp.status == 200:
                        return True
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(interval)
        return False
    
    def _get_python_exe(self) -> str:
        """
        获取Python解释器路径
        
        打包后standalone目录中优先使用pythonw.exe（无窗口版本），
        避免启动子服务时弹出控制台窗口。
        开发模式使用当前解释器。
        
        Returns:
            Python解释器路径
        """
        if is_frozen():
            # Nuitka standalone模式下，优先使用pythonw.exe（无窗口版本）
            exe_dir = Path(sys.executable).parent
            for name in ("pythonw.exe", "python.exe", "python3.exe", "python"):
                candidate = exe_dir / name
                if candidate.exists():
                    return str(candidate)
            # 未找到嵌入式解释器，返回空字符串以便上层抛错
            return ""
        return sys.executable
    
    def generate_env_files(self, config: Optional[dict] = None) -> None:
        """
        生成本地客户端各服务的 .env 文件。
        
        Args:
            config: 可选本地运行配置。默认使用 data/app.sqlite 和固定本地端口。
        """
        runtime = self._normalize_runtime_config(config)
        common_env = self._build_common_env(runtime)
        backend_url = self.get_service_url("backend-web")
        websocket_url = self.get_service_url("websocket")
        scheduler_url = self.get_service_url("scheduler")
        frontend_url = self.get_frontend_url()
        self._runtime_env = dict(common_env)

        backend_env = {
            **common_env,
            "BACKEND_WEB_PORT": str(runtime["backend_web_port"]),
            "JWT_ALGORITHM": "HS256",
            "ACCESS_TOKEN_EXPIRE_MINUTES": "30",
            "REFRESH_TOKEN_EXPIRE_MINUTES": "10080",
            "CORS_ORIGINS": "*",
            "WEBSOCKET_SERVICE_URL": websocket_url,
            "SCHEDULER_SERVICE_URL": scheduler_url,
            "FRONTEND_PUBLIC_URL": frontend_url,
            "BACKEND_WEB_PUBLIC_URL": backend_url,
        }

        websocket_env = {
            **common_env,
            "WEBSOCKET_PORT": str(runtime["websocket_port"]),
            "MAX_CAPTCHA_CONCURRENT": "1",
            "BROWSER_HEADLESS": "true",
            "TOKEN_REFRESH_INTERVAL": "72000",
            "TOKEN_RETRY_INTERVAL": "7200",
            "BACKEND_WEB_SERVICE_URL": backend_url,
        }

        scheduler_env = {
            **common_env,
            "SCHEDULER_PORT": str(runtime["scheduler_port"]),
            "REDELIVERY_INTERVAL": "5",
            "RATE_INTERVAL": "20",
            "WEBSOCKET_SERVICE_URL": websocket_url,
            "BACKEND_WEB_SERVICE_URL": backend_url,
        }
        
        env_map = {
            "backend-web": self._format_env(backend_env),
            "websocket": self._format_env(websocket_env),
            "scheduler": self._format_env(scheduler_env),
        }
        
        self._service_envs = {
            "backend-web": dict(backend_env),
            "websocket": dict(websocket_env),
            "scheduler": dict(scheduler_env),
        }

        # macOS 打包（LOCAL_LOG_DIR 由 Electron 注入）时包体只读，.env 无法落盘，
        # 也不能往签名过的包里写文件；这些键已全量注入子进程环境，行为等价。
        if os.environ.get("LOCAL_LOG_DIR", "").strip():
            return

        for service_name, env_content in env_map.items():
            env_path = self.project_root / service_name / ".env"
            env_path.write_text(env_content, encoding="utf-8")
    
    def start_python_service(self, name: str, service_dir: str) -> bool:
        """
        启动一个Python子服务
        
        开发模式：用Python解释器直接执行子服务的main.py
        打包模式：用编译后的exe调用service_runner --service xxx
        PYTHONPATH设为项目根目录以确保common模块可被导入。
        
        Args:
            name: 服务名称（用于日志和管理）
            service_dir: 服务目录名（相对于项目根目录）
        Returns:
            True启动成功，False启动失败
        """
        try:
            cwd = self.project_root / service_dir
            main_py = cwd / "main.py"
            main_pyc = cwd / "main.pyc"
            
            if not main_py.exists() and not main_pyc.exists():
                self._service_errors[name] = f"找不到 {main_py} 或 {main_pyc}"
                return False
            entry_file = main_py if main_py.exists() else main_pyc
            
            # 设置环境变量，确保能找到common模块
            env = os.environ.copy()
            env.update(self._runtime_env)
            env.update(self._service_envs.get(name, {}))
            env["PYTHONPATH"] = str(self.project_root)
            # 确保使用UTF-8编码
            env["PYTHONIOENCODING"] = "utf-8"
            from launcher.browser_setup import ensure_playwright_browser_path
            browser_dir = ensure_playwright_browser_path()
            if browser_dir:
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_dir)
            
            # 创建日志目录
            # macOS 打包后 LOCAL_LOG_DIR 会指到 ~/Library/Logs/…：.app 内的包体是只读的
            # （且往签名过的包体里写文件会破坏 codesign），日志必须落在包外。
            log_dir_override = os.environ.get("LOCAL_LOG_DIR", "").strip()
            logs_dir = Path(log_dir_override) if log_dir_override else cwd / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            
            # 创建本地客户端数据目录
            local_data_dir = Path(env.get("LOCAL_CLIENT_DATA_DIR", self.project_root / "data"))
            local_dirs = [
                local_data_dir,
                local_data_dir / "uploads",
                local_data_dir / "cache",
                local_data_dir / "browser_profile",
            ]
            if not log_dir_override:
                local_dirs.append(self.project_root / "logs")
            for local_dir in local_dirs:
                local_dir.mkdir(parents=True, exist_ok=True)
            
            python_exe = self._get_python_exe()
            if not python_exe or not Path(python_exe).exists():
                self._service_errors[name] = "未找到可用的 Python 解释器"
                return False
            cmd = [python_exe, str(entry_file)]
            
            # 将子进程输出重定向到日志文件，避免GUI模式下句柄无效
            log_file = logs_dir / f"{name}.stdout.log"
            stdout_handle = open(str(log_file), "w", encoding="utf-8")
            
            # Windows下隐藏子进程窗口（防止弹出多余窗口）
            startupinfo = None
            creationflags = 0
            if sys.platform == "win32":
                creationflags = subprocess.CREATE_NO_WINDOW
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = 0  # SW_HIDE

            process = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                env=env,
                stdout=stdout_handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
                startupinfo=startupinfo,
            )
            
            # 等待短暂时间检查是否立即退出
            time.sleep(0.5)
            if process.poll() is not None:
                # 进程已退出，从日志文件读取错误信息
                stdout_handle.close()
                try:
                    error_output = log_file.read_text(encoding="utf-8", errors="replace")
                    self._service_errors[name] = error_output[:200] if error_output else "进程启动后立即退出"
                except Exception:
                    self._service_errors[name] = "进程启动后立即退出"
                return False
            
            # 保存文件句柄，进程停止时关闭
            self._log_handles[name] = stdout_handle
            
            self._processes[name] = process
            self._service_errors.pop(name, None)
            return True
        except Exception as e:
            self._service_errors[name] = str(e)
            return False
    
    def start_frontend_server(self, port: Optional[int] = None) -> bool:
        """
        启动前端静态文件服务器
        
        使用内置HTTP服务器托管frontend/dist目录，
        并提供API代理功能将/api/和/static/请求转发到后端。
        
        Args:
            port: 前端服务端口号
        Returns:
            True启动成功，False启动失败
        """
        dist_dir = self.project_root / "frontend" / "dist"
        if not dist_dir.exists():
            self._service_errors["frontend"] = f"前端dist目录不存在: {dist_dir}"
            return False
        if port is None:
            port = self._service_ports["frontend"]
        
        dist_dir_str = str(dist_dir)
        
        def _serve():
            """在子线程中运行静态文件服务器"""
            try:
                handler = functools.partial(FrontendHandler, dist_dir=dist_dir_str)
                self._frontend_server = FrontendHTTPServer(
                    ("127.0.0.1", port), handler
                )
                self._frontend_server.serve_forever()
            except Exception as e:
                self._service_errors["frontend"] = str(e)
        
        self._frontend_thread = threading.Thread(target=_serve, daemon=True)
        self._frontend_thread.start()
        if self._wait_for_http_ok(f"http://127.0.0.1:{port}/", timeout_seconds=5, interval=0.2):
            self._service_errors.pop("frontend", None)
            return True

        if "frontend" not in self._service_errors:
            self._service_errors["frontend"] = f"前端服务启动超时: http://127.0.0.1:{port}/"
        self._shutdown_frontend()
        return False
    
    def start_all(self, config: Optional[dict] = None) -> dict[str, bool]:
        """
        启动所有服务
        
        Args:
            config: 数据库和Redis配置信息
        Returns:
            各服务启动状态字典
        """
        # 先生成.env配置文件
        runtime = self._normalize_runtime_config(config)
        self._cleanup_stale_local_runtime()
        self.generate_env_files(runtime)
        
        results = {}
        
        # 启动3个Python后端服务，按依赖顺序启动
        services = [
            ("backend-web", "backend-web", self._service_ports["backend-web"]),
            ("websocket", "websocket", self._service_ports["websocket"]),
            ("scheduler", "scheduler", self._service_ports["scheduler"]),
        ]
        
        for index, (name, service_dir, port) in enumerate(services):
            results[name] = self.start_python_service(name, service_dir)
            
            if not results[name]:
                for pending_name, _pending_dir, _pending_port in services[index + 1:]:
                    results[pending_name] = False
                results["frontend"] = False
                return results
            
            # 等待服务健康检查通过（最多等待 30 秒）
            health_url = f"http://127.0.0.1:{port}/health"
            if not self._wait_for_http_ok(health_url, timeout_seconds=30, interval=0.5):
                self._service_errors[name] = f"健康检查超时: {health_url}"
                self._stop_process(name)
                results[name] = False
                for pending_name, _pending_dir, _pending_port in services[index + 1:]:
                    results[pending_name] = False
                results["frontend"] = False
                return results
        
        # 启动前端静态服务
        results["frontend"] = self.start_frontend_server(self._service_ports["frontend"])
        
        return results
    
    def stop_all(self) -> None:
        """
        停止所有服务进程
        
        先尝试正常终止子进程，再通过端口杀进程确保彻底停止。
        """
        self._stopped = True
        
        # 停止前端服务器（在子线程中shutdown，避免阻塞）
        if self._frontend_server:
            t = threading.Thread(target=self._shutdown_frontend, daemon=True)
            t.start()
            t.join(timeout=1)  # 最多等1秒
        
        # 终止所有Python子进程（包括子进程树）
        for name, process in self._processes.items():
            kill_process_tree(process.pid)
        
        # 等待进程退出
        for name, process in self._processes.items():
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        
        # 通过端口强杀残留进程，确保端口被释放
        for port in self._service_ports.values():
            kill_by_port(port)
        
        # 关闭日志文件句柄
        for name, handle in self._log_handles.items():
            try:
                handle.close()
            except Exception:
                pass
        self._log_handles.clear()
        
        self._processes.clear()
        self._stopped = False
    
    def _shutdown_frontend(self):
        """在子线程中关闭前端HTTP服务器，避免阻塞主流程"""
        try:
            self._frontend_server.shutdown()
        except Exception:
            pass
    
    def get_status(self) -> dict[str, str]:
        """
        获取所有服务的运行状态
        
        纯端口检测，不依赖_processes字典，
        即使stop_all清空了_processes也能正确检测。
        
        Returns:
            各服务状态字典，值为 "运行中" 或 "已停止"
        """
        # 所有服务及其端口（固定列表，不依赖_processes）
        status = {}
        for name, port in self._service_ports.items():
            status[name] = "运行中" if check_port(port) else "已停止"
        
        return status
    
    def get_errors(self) -> dict[str, str]:
        """
        获取各服务的错误信息
        
        Returns:
            服务名 -> 错误信息 的字典，无错误的服务不包含在内
        """
        return dict(self._service_errors)
