from __future__ import annotations

import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from .logging_setup import get_logger
from .paths import APP_DIR
from .version import APP_VERSION

log = get_logger()

IPC_TOKEN_ENV = "AUTOCAMPUSNET_IPC_TOKEN"
IPC_HEADER_TOKEN = "X-AutoCampusNet-Token"
SINGLE_INSTANCE_MUTEX_NAME = "Local\\AutoCampusNet_SingleInstance_Mutex"
# 关闭窗口收起至托盘后的热缓存保活时长（秒）：期间再次点击托盘 ~0.05s 秒开，超时自动销毁 UI 子进程归零释放内存
UI_IDLE_RELEASE_SECONDS = 180

# 仅允许通过本机 IPC 转发给主守护进程 ApiBridge 的白名单方法
ALLOWED_RPC_METHODS: frozenset[str] = frozenset(
    {
        "get_state",
        "get_config",
        "save_config",
        "reconnect_wifi",
        "auth_campus",
        "logout_campus",
        "detect_proxy_client",
        "launch_proxy_now",
        "auto_sniff",
        "quick_setup",
        "quick_connect",
        "search_universities",
        "get_logs",
        "export_logs",
        "export_diagnostic_bundle",
        "open_log_folder",
        "clear_logs",
        "lock_screen",
        "take_screenshot",
        "test_telegram_bot",
        "test_domestic_notify",
        "save_close_action",
    }
)


def _build_direct_opener() -> urllib.request.OpenerDirector:
    """构建彻底绕过系统代理的 HTTP Opener，确保本机 127.0.0.1 通信不受 Clash 等代理干扰。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


_DIRECT_OPENER = _build_direct_opener()


def get_ipc_state_path() -> Path:
    """返回本机守护进程 IPC 端点发现文件路径（位于当前用户私有临时目录，不污染便携目录）。"""
    return Path(tempfile.gettempdir()) / "AutoCampusNet" / "ipc_state.json"


def write_ipc_state(port: int, token: str, state_path: Path | None = None) -> Path:
    path = state_path or get_ipc_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "port": int(port),
        "token": token,
        "version": APP_VERSION,
        "updated_at": time.time(),
    }
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, path)
    return path


def read_ipc_state(state_path: Path | None = None) -> dict[str, Any] | None:
    path = state_path or get_ipc_state_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("port") and data.get("token"):
            return data
    except Exception:
        pass
    return None


def cleanup_ipc_state(expected_pid: int | None = None, state_path: Path | None = None) -> None:
    path = state_path or get_ipc_state_path()
    if not path.exists():
        return
    try:
        if expected_pid is not None:
            data = read_ipc_state(path)
            if data and int(data.get("pid", -1)) != int(expected_pid):
                return
        path.unlink(missing_ok=True)
    except Exception:
        pass


def ipc_request(
    port: int,
    token: str,
    endpoint: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """向本机守护 IPC 服务发起认证请求（始终直连 127.0.0.1，绕过系统代理）。"""
    url = f"http://127.0.0.1:{int(port)}{endpoint}"
    headers = {
        IPC_HEADER_TOKEN: token,
        "Content-Type": "application/json; charset=utf-8",
    }
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    method = "GET" if payload is None else "POST"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}


def send_control_to_running_daemon(
    action: str = "open_ui",
    retries: int = 4,
    retry_delay: float = 0.2,
    state_path: Path | None = None,
) -> bool:
    """向已在运行的主守护进程发送控制指令（如唤醒控制中心窗口）。"""
    for attempt in range(max(1, retries)):
        state = read_ipc_state(state_path)
        if state:
            try:
                res = ipc_request(
                    int(state["port"]),
                    str(state["token"]),
                    "/control",
                    {"action": action},
                    timeout=3.0,
                )
                if res.get("ok"):
                    return True
            except Exception as err:
                log.debug("向已有守护进程发送 %s 指令失败 (第 %d 次): %s", action, attempt + 1, err)
        if attempt + 1 < retries:
            time.sleep(retry_delay)
    return False


def is_pid_alive(pid: int) -> bool:
    """跨平台轻量检测目标 PID 是否仍在运行。"""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            SYNCHRONIZE = 0x00100000
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == STILL_ACTIVE
                return False
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _is_target_main_window_title(title: str, title_hint: str = "AutoCampusNet") -> bool:
    """精确匹配控制中心主窗口标题，严格排除 WinForms/GDI+ 等内部隐藏消息窗口。"""
    cleaned = str(title or "").strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    if lowered.startswith("gdi+") or "gdi+ window" in lowered:
        return False
    return lowered == str(title_hint or "AutoCampusNet").strip().lower()


def focus_pid_window(pid: int, title_hint: str = "AutoCampusNet") -> bool:
    """在 Windows 下将指定 UI 子进程的主窗口从最小化/后台恢复并前置。"""
    if sys.platform != "win32" or pid <= 0:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        matched_hwnds: list[int] = []

        GW_OWNER = 4
        GWL_STYLE = -16
        WS_CAPTION = 0x00C00000
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(hwnd, _lparam):
            proc_id = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
            if proc_id.value != pid:
                return True
            if user32.GetWindow(hwnd, GW_OWNER):
                return True
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            if not (style & WS_CAPTION):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if _is_target_main_window_title(buf.value or "", title_hint):
                matched_hwnds.append(int(hwnd))
                return False
            return True

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        if not matched_hwnds:
            return False

        hwnd = matched_hwnds[0]
        SW_SHOW = 5
        SW_RESTORE = 9
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)
        try:
            user32.AllowSetForegroundWindow(int(pid))
        except Exception:
            pass
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception as err:
        log.debug("前置 UI 子进程窗口失败 (pid=%s): %s", pid, err)
        return False


class SingleInstanceGuard:
    """基于 Windows Named Mutex 的单实例守护锁（非 Windows 平台回退 IPC 探活）。"""

    def __init__(self, mutex_name: str = SINGLE_INSTANCE_MUTEX_NAME, state_path: Path | None = None) -> None:
        self.mutex_name = mutex_name
        self.state_path = state_path
        self._handle: Any = None
        self.acquired: bool = False

    def acquire(self) -> bool:
        """尝试获取单实例互斥锁；返回 True 表示当前是首个主守护实例，False 表示已有实例在运行。"""
        if sys.platform == "win32":
            try:
                import ctypes

                ERROR_ALREADY_EXISTS = 183
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                ctypes.set_last_error(0)
                handle = kernel32.CreateMutexW(None, False, self.mutex_name)
                last_err = ctypes.get_last_error()
                if not handle:
                    log.warning("创建单实例互斥锁失败 (err=%s)，放行启动", last_err)
                    self.acquired = True
                    return True
                if last_err == ERROR_ALREADY_EXISTS:
                    kernel32.CloseHandle(handle)
                    self.acquired = False
                    return False
                self._handle = handle
                self.acquired = True
                return True
            except Exception as err:
                log.warning("检查 Windows 单实例互斥锁异常: %s", err)
                self.acquired = True
                return True

        # 非 Windows 平台：使用 fcntl 非阻塞文件锁确保原子单实例互斥，失败时回退 IPC 探活
        lock_base = self.state_path or get_ipc_state_path()
        lock_path = lock_base.with_suffix(".lock")
        try:
            import fcntl

            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_fp = open(lock_path, "a+", encoding="utf-8")
            try:
                fcntl.flock(lock_fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lock_fp.close()
                self.acquired = False
                return False
            self._handle = lock_fp
            self.acquired = True
            return True
        except Exception:
            state = read_ipc_state(self.state_path)
            if state:
                try:
                    res = ipc_request(int(state["port"]), str(state["token"]), "/health", None, timeout=1.0)
                    if res.get("ok"):
                        self.acquired = False
                        return False
                except Exception:
                    pass
            self.acquired = True
            return True

    def release(self) -> None:
        if sys.platform == "win32" and self._handle:
            try:
                import ctypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            finally:
                self._handle = None
        elif self._handle is not None:
            try:
                import fcntl

                try:
                    fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass
                self._handle.close()
            except Exception:
                pass
            finally:
                self._handle = None
        self.acquired = False


class DaemonIPCServer:
    """运行在纯 Python 主守护进程中的本机回环 JSON-RPC + 控制服务。"""

    def __init__(
        self,
        bridge: Any,
        on_open_ui: Callable[[], None] | None = None,
        on_shutdown: Callable[[], None] | None = None,
        on_register_ui: Callable[[int, int], None] | None = None,
        on_ui_exiting: Callable[[int], None] | None = None,
        token: str | None = None,
        state_path: Path | None = None,
    ) -> None:
        self.bridge = bridge
        self.on_open_ui = on_open_ui
        self.on_shutdown = on_shutdown
        self.on_register_ui = on_register_ui
        self.on_ui_exiting = on_ui_exiting
        self.token = token or secrets.token_hex(24)
        self.state_path = state_path
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> int:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(encoded)

            def _is_authorized(self) -> bool:
                provided = str(self.headers.get(IPC_HEADER_TOKEN, "") or "")
                return bool(provided) and hmac.compare_digest(provided, parent.token)

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0:
                    return {}
                if length > 4 * 1024 * 1024:
                    raise ValueError("IPC payload too large")
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                parsed = json.loads(raw) if raw else {}
                if not isinstance(parsed, dict):
                    raise ValueError("IPC payload must be a JSON object")
                return parsed

            def do_GET(self) -> None:  # noqa: N802
                if not self._is_authorized():
                    self._send_json(403, {"ok": False, "error": "unauthorized"})
                    return
                if self.path == "/health":
                    self._send_json(200, {"ok": True, "pid": os.getpid(), "version": APP_VERSION})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._is_authorized():
                    self._send_json(403, {"ok": False, "error": "unauthorized"})
                    return

                try:
                    body = self._read_json()
                except Exception as err:
                    self._send_json(400, {"ok": False, "error": f"bad_request: {err}"})
                    return

                if self.path == "/control":
                    action = str(body.get("action", "")).strip().lower()
                    if action == "open_ui":
                        if parent.on_open_ui:
                            threading.Thread(target=parent.on_open_ui, daemon=True).start()
                        self._send_json(200, {"ok": True, "action": "open_ui"})
                        return
                    if action == "shutdown":
                        self._send_json(200, {"ok": True, "action": "shutdown"})
                        if parent.on_shutdown:
                            threading.Thread(target=parent.on_shutdown, daemon=True).start()
                        return
                    if action == "register_ui":
                        ui_pid = int(body.get("pid", 0) or 0)
                        ui_port = int(body.get("ui_port", 0) or 0)
                        if ui_pid > 0 and ui_port > 0 and parent.on_register_ui:
                            parent.on_register_ui(ui_pid, ui_port)
                        self._send_json(200, {"ok": True, "action": "register_ui"})
                        return
                    if action == "ui_exiting":
                        ui_pid = int(body.get("pid", 0) or 0)
                        if ui_pid > 0 and parent.on_ui_exiting:
                            parent.on_ui_exiting(ui_pid)
                        self._send_json(200, {"ok": True, "action": "ui_exiting"})
                        return
                    self._send_json(400, {"ok": False, "error": f"unknown_action: {action}"})
                    return

                if self.path == "/rpc":
                    method_name = str(body.get("method", "")).strip()
                    if method_name not in ALLOWED_RPC_METHODS:
                        self._send_json(403, {"ok": False, "error": f"method_not_allowed: {method_name}"})
                        return
                    func = getattr(parent.bridge, method_name, None)
                    if not callable(func):
                        self._send_json(404, {"ok": False, "error": f"method_missing: {method_name}"})
                        return
                    args = body.get("args", [])
                    kwargs = body.get("kwargs", {})
                    if not isinstance(args, list) or not isinstance(kwargs, dict):
                        self._send_json(400, {"ok": False, "error": "invalid_args"})
                        return
                    try:
                        result = func(*args, **kwargs)
                        self._send_json(200, {"ok": True, "result": result})
                    except Exception as err:
                        log.error("IPC RPC 执行 %s 异常: %s", method_name, err)
                        self._send_json(500, {"ok": False, "error": str(err)})
                    return

                self._send_json(404, {"ok": False, "error": "not_found"})

        class _SilentThreadingHTTPServer(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._server = _SilentThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        write_ipc_state(self.port, self.token, state_path=self.state_path)

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.25},
            daemon=True,
            name="DaemonIPCServer",
        )
        self._thread.start()
        log.info("本机守护 IPC 服务已就绪: 127.0.0.1:%d", self.port)
        return self.port

    def stop(self) -> None:
        cleanup_ipc_state(expected_pid=os.getpid(), state_path=self.state_path)
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None


def build_ui_subprocess_command(ipc_port: int, parent_pid: int | None = None) -> list[str]:
    """构造按需拉起独立 UI 窗口子进程的命令行参数（不含敏感 Token，Token 通过环境变量传入）。"""
    ppid = int(parent_pid if parent_pid is not None else os.getpid())
    if getattr(sys, "frozen", False):
        return [
            sys.executable,
            "--ui-window",
            "--ipc-port",
            str(int(ipc_port)),
            "--parent-pid",
            str(ppid),
        ]

    script_path = str(APP_DIR / "campus_guard.pyw")
    exe = sys.executable
    if sys.platform == "win32":
        pythonw = str(Path(exe).with_name("pythonw.exe"))
        if os.path.exists(pythonw):
            exe = pythonw
    return [
        exe,
        script_path,
        "--ui-window",
        "--ipc-port",
        str(int(ipc_port)),
        "--parent-pid",
        str(ppid),
    ]


class UIChildControlServer:
    """运行在 UI 子进程内的轻量控制监听服务，用于主守护 ~0.05s 秒级唤醒隐藏窗口或优雅关闭子进程。"""

    def __init__(
        self,
        token: str,
        on_show: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self.token = token
        self.on_show = on_show
        self.on_quit = on_quit
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> int:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, status: int, body: dict[str, Any]) -> None:
                encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(encoded)

            def do_POST(self) -> None:  # noqa: N802
                provided = str(self.headers.get(IPC_HEADER_TOKEN, "") or "")
                if not provided or not hmac.compare_digest(provided, parent.token):
                    self._send_json(403, {"ok": False, "error": "unauthorized"})
                    return
                if self.path != "/ui_control":
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
                    body = json.loads(raw) if raw else {}
                    action = str(body.get("action", "")).strip().lower()
                except Exception as err:
                    self._send_json(400, {"ok": False, "error": str(err)})
                    return

                if action == "show":
                    if parent.on_show:
                        threading.Thread(target=parent.on_show, daemon=True).start()
                    self._send_json(200, {"ok": True, "action": "show"})
                    return
                if action == "quit":
                    self._send_json(200, {"ok": True, "action": "quit"})
                    if parent.on_quit:
                        threading.Thread(target=parent.on_quit, daemon=True).start()
                    return
                self._send_json(400, {"ok": False, "error": f"unknown_action: {action}"})

        class _SilentServer(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._server = _SilentServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.25},
            daemon=True,
            name="UIChildControlServer",
        )
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None


class UIProcessManager:
    """按需拉起、秒级唤醒热缓存与超时回收独立 WebView2 控制中心子进程。"""

    def __init__(self, ipc_port: int, ipc_token: str) -> None:
        self.ipc_port = int(ipc_port)
        self.ipc_token = ipc_token
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[Any] | None = None
        self._ui_port: int = 0
        self._spawned_at: float = 0.0

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def register_ui(self, pid: int, ui_port: int) -> None:
        """记录活跃 UI 子进程的本地控制端口，支持后续 0.05s 秒级唤醒。"""
        with self._lock:
            if self._proc is not None and self._proc.pid == int(pid) and self._proc.poll() is None:
                self._ui_port = int(ui_port)
                log.debug("已登记控制中心 UI 子进程热唤醒端口: PID=%d, port=%d", pid, ui_port)

    def mark_exiting(self, pid: int) -> None:
        """收到 UI 子进程正在退出报备后立即摘除句柄，杜绝退出收尾期间再点托盘无响应。"""
        with self._lock:
            if self._proc is not None and self._proc.pid == int(pid):
                self._proc = None
                self._ui_port = 0
                self._spawned_at = 0.0

    def open_or_focus(self) -> bool:
        """若控制中心窗口存在（含热缓存隐藏态）则秒级显示前置；否则按需拉起全新 UI 子进程。"""
        existing_pid: int | None = None
        existing_port: int = 0
        spawn_age: float = 999.0

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                existing_pid = self._proc.pid
                existing_port = self._ui_port
                spawn_age = time.monotonic() - self._spawned_at

        # 1. 若已登记热唤醒端口，优先通过本机回环瞬间唤醒（支持隐藏态 0.05s 秒开）
        if existing_pid is not None and existing_port > 0:
            try:
                res = ipc_request(existing_port, self.ipc_token, "/ui_control", {"action": "show"}, timeout=1.0)
                if res.get("ok"):
                    log.info("已秒级唤醒热缓存控制中心窗口 (PID=%d)", existing_pid)
                    focus_pid_window(existing_pid)
                    return True
            except Exception as err:
                log.debug("热唤醒 UI 子进程 (PID=%d) 失败，准备检测窗口或重建: %s", existing_pid, err)

        # 2. 若未登记端口或刚热唤醒失败，检查窗口是否存在或尚处于冷启动保护窗口内
        if existing_pid is not None:
            if focus_pid_window(existing_pid):
                log.info("控制中心窗口已存在 (PID=%d)，已恢复并前置显示", existing_pid)
                return True
            if existing_port == 0 and spawn_age < 3.0:
                log.debug("控制中心 UI 子进程 (PID=%d) 正在启动中，跳过重复拉起", existing_pid)
                return True
            # 超过初始化窗口仍找不到窗口句柄且热控制失败 -> 说明旧进程正在退出或僵死，清理后立即重建
            with self._lock:
                if self._proc is not None and self._proc.pid == existing_pid:
                    self._proc = None
                    self._ui_port = 0
                    self._spawned_at = 0.0

        # 3. 拉起全新 UI 子进程
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return True
            cmd = build_ui_subprocess_command(self.ipc_port, os.getpid())
            env = os.environ.copy()
            env[IPC_TOKEN_ENV] = self.ipc_token
            try:
                proc = subprocess.Popen(cmd, env=env, close_fds=(sys.platform != "win32"))
                self._proc = proc
                self._ui_port = 0
                self._spawned_at = time.monotonic()
                log.info("已按需拉起独立控制中心 UI 子进程 (PID=%d)", proc.pid)
            except Exception as err:
                log.error("拉起控制中心 UI 子进程失败: %s", err)
                self._proc = None
                self._ui_port = 0
                return False

        threading.Thread(
            target=self._reap_process,
            args=(proc,),
            daemon=True,
            name="UIProcessReaper",
        ).start()
        return True

    def _reap_process(self, proc: subprocess.Popen[Any]) -> None:
        try:
            code = proc.wait()
            log.info("控制中心 UI 子进程已退出 (PID=%d, code=%s)，WebView2 内存已完全释放", proc.pid, code)
        except Exception:
            pass
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    self._ui_port = 0
                    self._spawned_at = 0.0

    def close_ui(self, wait_timeout: float = 1.5) -> None:
        """在主守护退出时确保 UI 子进程随之退出，不残留孤儿窗口。"""
        with self._lock:
            proc = self._proc
            ui_port = self._ui_port
        if ui_port > 0:
            try:
                ipc_request(ui_port, self.ipc_token, "/ui_control", {"action": "quit"}, timeout=0.8)
            except Exception:
                pass
        if proc is None or proc.poll() is not None:
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    self._ui_port = 0
            return
        try:
            proc.wait(timeout=wait_timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    self._ui_port = 0
                    self._spawned_at = 0.0


class RemoteApiBridge:
    """运行在独立 UI 子进程中的 pywebview js_api 代理。

    所有公开属性均为可调用方法，满足 pywebview 反射安全约束；
    业务接口透明经本机回环 IPC 转发给主守护进程，窗口收起/销毁在子进程本地即时完成。
    """

    def __init__(
        self,
        ipc_port: int,
        ipc_token: str,
        window: Any = None,
        on_hide_to_tray: Callable[[], None] | None = None,
        on_before_exit: Callable[[], None] | None = None,
    ) -> None:
        self._ipc_port = int(ipc_port)
        self._ipc_token = ipc_token
        self._window = window
        self._on_hide_to_tray = on_hide_to_tray
        self._on_before_exit = on_before_exit
        self._force_closing: bool = False

    def set_window(self, window: Any) -> None:
        self._window = window

    def _call_rpc(self, method: str, *args: Any, timeout: float = 25.0, **kwargs: Any) -> Any:
        res = ipc_request(
            self._ipc_port,
            self._ipc_token,
            "/rpc",
            {"method": method, "args": list(args), "kwargs": kwargs},
            timeout=timeout,
        )
        if not res.get("ok"):
            raise RuntimeError(str(res.get("error", "IPC 调用失败")))
        return res.get("result")

    def _send_control(self, action: str, timeout: float = 3.0, extra: dict[str, Any] | None = None) -> bool:
        try:
            payload: dict[str, Any] = {"action": action}
            if extra:
                payload.update(extra)
            res = ipc_request(self._ipc_port, self._ipc_token, "/control", payload, timeout=timeout)
            return bool(res.get("ok"))
        except Exception as err:
            log.debug("向主守护发送控制指令 %s 失败: %s", action, err)
            return False

    def _destroy_local_window(self) -> None:
        self._force_closing = True
        if self._on_before_exit:
            try:
                self._on_before_exit()
            except Exception:
                pass
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass

    def get_close_action(self) -> str:
        """查询当前窗口关闭行为偏好（ask / tray / exit）。"""
        try:
            cfg = self._call_rpc("get_config", timeout=3.0)
            if isinstance(cfg, dict):
                val = str(cfg.get("close_action", "ask")).strip().lower()
                if val in ("ask", "tray", "exit"):
                    return val
        except Exception:
            pass
        return "ask"

    # ---------------- 透传给主守护进程的业务接口 ----------------

    def get_state(self) -> dict[str, Any]:
        return self._call_rpc("get_state", timeout=5.0)

    def get_config(self) -> dict[str, Any]:
        return self._call_rpc("get_config", timeout=5.0)

    def save_config(self, new_config: dict[str, Any]) -> dict[str, Any]:
        return self._call_rpc("save_config", new_config, timeout=10.0)

    def reconnect_wifi(self) -> dict[str, Any]:
        return self._call_rpc("reconnect_wifi", timeout=30.0)

    def auth_campus(self) -> dict[str, Any]:
        return self._call_rpc("auth_campus", timeout=30.0)

    def logout_campus(self) -> dict[str, Any]:
        return self._call_rpc("logout_campus", timeout=20.0)

    def detect_proxy_client(self) -> dict[str, Any]:
        return self._call_rpc("detect_proxy_client", timeout=10.0)

    def launch_proxy_now(self, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._call_rpc("launch_proxy_now", overrides, timeout=30.0)

    def auto_sniff(self) -> dict[str, Any]:
        return self._call_rpc("auto_sniff", timeout=30.0)

    def quick_setup(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._call_rpc("quick_setup", payload, timeout=30.0)

    def quick_connect(self, account: str = "", password: str = "") -> dict[str, Any]:
        return self._call_rpc("quick_connect", account, password, timeout=45.0)

    def search_universities(self, keyword: str) -> list[dict[str, Any]]:
        return self._call_rpc("search_universities", keyword, timeout=5.0)

    def get_logs(self, max_lines: int = 120) -> list[str]:
        return self._call_rpc("get_logs", max_lines, timeout=5.0)

    def export_logs(self) -> dict[str, Any]:
        return self._call_rpc("export_logs", timeout=10.0)

    def export_diagnostic_bundle(self) -> dict[str, Any]:
        return self._call_rpc("export_diagnostic_bundle", timeout=20.0)

    def open_log_folder(self) -> dict[str, Any]:
        return self._call_rpc("open_log_folder", timeout=10.0)

    def clear_logs(self) -> dict[str, Any]:
        return self._call_rpc("clear_logs", timeout=5.0)

    def lock_screen(self) -> dict[str, Any]:
        return self._call_rpc("lock_screen", timeout=5.0)

    def take_screenshot(self) -> dict[str, Any]:
        return self._call_rpc("take_screenshot", timeout=10.0)

    def test_telegram_bot(self) -> dict[str, Any]:
        return self._call_rpc("test_telegram_bot", timeout=15.0)

    def test_domestic_notify(self, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._call_rpc("test_domestic_notify", overrides, timeout=15.0)

    # ---------------- 本地窗口销毁与主守护协同控制 ----------------

    def minimize_to_tray(self) -> None:
        """收起控制中心至系统托盘：优先进入热缓存隐藏态（超时自动销毁释放内存），否则立即销毁窗口。"""
        if self._on_hide_to_tray:
            threading.Timer(0.03, self._on_hide_to_tray).start()
            return
        log.info("收起控制中心至系统托盘，正在销毁 UI 子进程释放 WebView2 内存")
        self._force_closing = True
        threading.Timer(0.05, self._destroy_local_window).start()

    def handle_close_choice(self, action: str, remember: bool = False) -> dict[str, Any]:
        """处理前端关闭选择弹窗：tray 收起至托盘（热缓存+自动释放）；exit 通知主守护完全退出。"""
        normalized = str(action or "").strip().lower()
        if normalized not in ("tray", "exit"):
            return {"success": False, "message": "无效的关闭操作"}

        if remember:
            try:
                self._call_rpc("save_close_action", normalized, timeout=5.0)
            except Exception as err:
                log.warning("保存关闭偏好失败: %s", err)

        if normalized == "tray":
            if self._on_hide_to_tray:
                threading.Timer(0.05, self._on_hide_to_tray).start()
                return {"success": True, "action": "tray", "message": "已收起至系统托盘"}
            log.info("用户选择最小化到系统托盘，即将销毁 UI 子进程释放内存")
            self._force_closing = True
            threading.Timer(0.08, self._destroy_local_window).start()
            return {"success": True, "action": "tray", "message": "已收起至系统托盘并释放界面内存"}

        log.info("用户选择直接退出 AutoCampusNet，通知主守护进程优雅停止")
        self._force_closing = True
        self._send_control("shutdown", timeout=3.0)
        threading.Timer(0.08, self._destroy_local_window).start()
        return {"success": True, "action": "exit", "message": "正在退出 AutoCampusNet"}

    def close_app(self) -> None:
        """退出整个 AutoCampusNet 应用。"""
        self._force_closing = True
        self._send_control("shutdown", timeout=3.0)
        self._destroy_local_window()


__all__ = [
    "ALLOWED_RPC_METHODS",
    "DaemonIPCServer",
    "IPC_HEADER_TOKEN",
    "IPC_TOKEN_ENV",
    "RemoteApiBridge",
    "SINGLE_INSTANCE_MUTEX_NAME",
    "SingleInstanceGuard",
    "UIChildControlServer",
    "UIProcessManager",
    "UI_IDLE_RELEASE_SECONDS",
    "build_ui_subprocess_command",
    "cleanup_ipc_state",
    "focus_pid_window",
    "get_ipc_state_path",
    "ipc_request",
    "is_pid_alive",
    "read_ipc_state",
    "send_control_to_running_daemon",
    "write_ipc_state",
]
