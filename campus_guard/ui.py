from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .ipc import (
    IPC_TOKEN_ENV,
    UI_IDLE_RELEASE_SECONDS,
    DaemonIPCServer,
    RemoteApiBridge,
    UIChildControlServer,
    UIProcessManager,
    focus_pid_window,
    ipc_request,
    is_pid_alive,
)
from .logging_setup import get_logger, setup_logging
from .paths import APP_DIR, WEB_DIST_PATH
from .version import APP_VERSION

if TYPE_CHECKING:
    from .battery import BatteryMonitor
    from .network import NetworkMonitor
    from .telegram_bot import TelegramBot

log = get_logger()


def __getattr__(name: str) -> Any:
    """按需懒加载 _SETTINGS_SCHEMA，避免独立 UI 子进程启动时导入 config/cryptography。"""
    if name == "_SETTINGS_SCHEMA":
        from .config import SETTINGS_SCHEMA

        globals()["_SETTINGS_SCHEMA"] = SETTINGS_SCHEMA
        return SETTINGS_SCHEMA
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def parse_ui_window_args(argv: list[str]) -> tuple[bool, int, int | None]:
    """解析独立 UI 子进程启动参数: --ui-window --ipc-port <port> [--parent-pid <pid>]。"""
    if "--ui-window" not in argv:
        return False, 0, None
    ipc_port = 0
    parent_pid: int | None = None
    for idx, token in enumerate(argv):
        if token == "--ipc-port" and idx + 1 < len(argv):
            try:
                ipc_port = int(argv[idx + 1])
            except ValueError:
                ipc_port = 0
        elif token == "--parent-pid" and idx + 1 < len(argv):
            try:
                parent_pid = int(argv[idx + 1])
            except ValueError:
                parent_pid = None
    return True, ipc_port, parent_pid


def run_ui_child_entrypoint(argv: list[str]) -> None:
    """独立 UI 子进程极速入口：跳过所有后台重型依赖，直奔 WebView2 窗口启动。"""
    setup_logging()
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"LunarMH.AutoCampusNet.Desktop.{APP_VERSION}")
        except Exception:
            pass

    is_ui_child, ipc_port, parent_pid = parse_ui_window_args(argv)
    if not is_ui_child:
        return
    ipc_token = os.environ.get(IPC_TOKEN_ENV, "").strip()
    if ipc_port <= 0 or not ipc_token:
        log.error("UI 子进程缺少有效 IPC 端口或令牌，拒绝启动")
        return
    run_ui_window_process(ipc_port=ipc_port, ipc_token=ipc_token, parent_pid=parent_pid, fast_exit=True)


def _resolve_frontend_url() -> str:
    """定位打包或开发环境下的前端静态入口 HTML。"""
    html_file = WEB_DIST_PATH / "index.html"
    alt_file = APP_DIR / "web_dist" / "index.html"
    internal_file = APP_DIR / "_internal" / "campus_guard" / "web_dist" / "index.html"

    if html_file.exists():
        return str(html_file.resolve().as_uri())
    if alt_file.exists():
        return str(alt_file.resolve().as_uri())
    if internal_file.exists():
        return str(internal_file.resolve().as_uri())
    return "data:text/html;charset=utf-8," + (
        "<!DOCTYPE html><html><body style='background:#eef2f7;color:#18202c;font-family:sans-serif;padding:40px;'>"
        "<h2>AutoCampusNet 控制中心载入中...</h2>"
        "<p style='color:#526075;'>前端资源正在构建中，请在 frontend/ 目录下运行 npm run build 生成静态包。</p>"
        "</body></html>"
    )


def _resolve_icon_file() -> Path:
    """查找 AutoCampusNet 专属窗口图标路径。"""
    icon_file = APP_DIR / "assets" / "app_icon.ico"
    if not icon_file.exists():
        icon_file = APP_DIR / "_internal" / "assets" / "app_icon.ico"
    if not icon_file.exists():
        icon_file = Path(__file__).resolve().parent.parent / "assets" / "app_icon.ico"
    return icon_file


def run_ui_window_process(
    ipc_port: int,
    ipc_token: str,
    parent_pid: int | None = None,
    idle_release_seconds: int = UI_IDLE_RELEASE_SECONDS,
    fast_exit: bool = False,
) -> None:
    """运行在按需拉起的独立 UI 子进程中：仅在此时加载 .NET CLR 与 Edge WebView2。

    关闭窗口回到系统托盘时先进入热缓存隐藏态（3 分钟内再次点托盘 ~0.05s 秒开），
    超过空闲时长无操作则自动销毁子进程，由 Windows 100% 回收全部 WebView2 与 CLR 内存。
    """
    try:
        import webview
    except Exception:
        # 仅在首次加载失败时兜底清理下载安全锁（正常情况下主守护启动时已解锁，免去重复扫描几千个 DLL）
        from .runtime import unblock_motw_files

        unblock_motw_files()
        import webview

    _timer_lock = threading.Lock()
    _idle_timer: threading.Timer | None = None
    _stop_watch = threading.Event()
    _exiting_notified = False
    window_ref: dict[str, Any] = {"window": None}

    def _notify_daemon_exiting() -> None:
        nonlocal _exiting_notified
        if _exiting_notified:
            return
        _exiting_notified = True
        try:
            ipc_request(ipc_port, ipc_token, "/control", {"action": "ui_exiting", "pid": os.getpid()}, timeout=0.8)
        except Exception:
            pass

    def _cancel_idle_timer() -> None:
        nonlocal _idle_timer
        with _timer_lock:
            if _idle_timer is not None:
                _idle_timer.cancel()
                _idle_timer = None

    def _on_idle_timeout() -> None:
        log.info("控制中心隐藏空闲满 %d 秒，自动销毁 UI 子进程归零释放 WebView2 内存", int(idle_release_seconds))
        _notify_daemon_exiting()
        remote_bridge._destroy_local_window()

    def _hide_and_schedule_idle_release() -> None:
        nonlocal _idle_timer
        win = window_ref.get("window")
        if win is None:
            return
        if int(idle_release_seconds) <= 0:
            _notify_daemon_exiting()
            remote_bridge._destroy_local_window()
            return
        try:
            win.hide()
        except Exception:
            _notify_daemon_exiting()
            remote_bridge._destroy_local_window()
            return
        with _timer_lock:
            if _idle_timer is not None:
                _idle_timer.cancel()
            _idle_timer = threading.Timer(float(idle_release_seconds), _on_idle_timeout)
            _idle_timer.daemon = True
            _idle_timer.start()
        log.info(
            "控制中心已隐藏至系统托盘（%d 秒内再次打开将秒级唤醒，超时自动释放 WebView2 内存）",
            int(idle_release_seconds),
        )

    def _show_from_cache() -> None:
        _cancel_idle_timer()
        win = window_ref.get("window")
        if win is None:
            return
        try:
            win.show()
            win.restore()
        except Exception as err:
            log.debug("唤醒热缓存窗口异常: %s", err)
        focus_pid_window(os.getpid())

    def _quit_immediately() -> None:
        _cancel_idle_timer()
        _notify_daemon_exiting()
        remote_bridge._destroy_local_window()

    remote_bridge = RemoteApiBridge(
        ipc_port=ipc_port,
        ipc_token=ipc_token,
        on_hide_to_tray=_hide_and_schedule_idle_release,
        on_before_exit=_notify_daemon_exiting,
    )

    ui_ctrl = UIChildControlServer(token=ipc_token, on_show=_show_from_cache, on_quit=_quit_immediately)
    ui_ctrl_port = ui_ctrl.start()
    try:
        ipc_request(
            ipc_port,
            ipc_token,
            "/control",
            {"action": "register_ui", "pid": os.getpid(), "ui_port": ui_ctrl_port},
            timeout=1.5,
        )
    except Exception as err:
        log.debug("向主守护登记 UI 热唤醒端口失败: %s", err)

    target_url = _resolve_frontend_url()
    log.info("启动独立控制中心 UI 子进程 (IPC=127.0.0.1:%d, UI热控=%d)，加载资源: %s", ipc_port, ui_ctrl_port, target_url)

    window = webview.create_window(
        title="AutoCampusNet",
        url=target_url,
        js_api=remote_bridge,
        width=960,
        height=640,
        min_size=(840, 560),
        background_color="#eef2f7",
        hidden=False,
        frameless=False,
        easy_drag=True,
    )
    window_ref["window"] = window
    remote_bridge.set_window(window)

    _last_close_time = 0.0

    def _notify_frontend_close_prompt() -> None:
        try:
            window.evaluate_js("window.dispatchEvent(new CustomEvent('autocampusnet:close-requested'))")
        except Exception as err:
            log.debug("派发前端关闭确认弹窗失败，收起至托盘热缓存: %s", err)
            _hide_and_schedule_idle_release()

    def on_closing():
        nonlocal _last_close_time
        if getattr(remote_bridge, "_force_closing", False):
            _cancel_idle_timer()
            _notify_daemon_exiting()
            return True

        now = time.time()
        if now - _last_close_time < 0.35:
            return False
        _last_close_time = now

        close_action = remote_bridge.get_close_action()
        if close_action == "tray":
            _hide_and_schedule_idle_release()
            return False

        if close_action == "exit":
            log.info("根据配置直接退出 AutoCampusNet 主守护与控制中心")
            _cancel_idle_timer()
            _notify_daemon_exiting()
            remote_bridge._force_closing = True
            remote_bridge._send_control("shutdown", timeout=3.0)
            return True

        log.info("捕获窗口关闭事件，弹出关闭方式选择弹窗")
        threading.Thread(target=_notify_frontend_close_prompt, daemon=True).start()
        return False

    window.events.closing += on_closing

    def _watch_parent_daemon() -> None:
        """监控主守护进程存活：若主守护从托盘退出，本 UI 子进程自动随之退出。"""
        tick = 0
        while not _stop_watch.wait(3.0):
            tick += 1
            alive = True
            if parent_pid and not is_pid_alive(parent_pid):
                alive = False
            elif tick % 3 == 0:
                try:
                    res = ipc_request(ipc_port, ipc_token, "/health", None, timeout=2.0)
                    alive = bool(res.get("ok"))
                except Exception:
                    alive = False
            if not alive:
                log.info("检测到主守护进程已退出，自动关闭控制中心窗口")
                _quit_immediately()
                return

    threading.Thread(target=_watch_parent_daemon, daemon=True, name="ParentDaemonWatchdog").start()

    icon_file = _resolve_icon_file()

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"LunarMH.AutoCampusNet.Desktop.{APP_VERSION}")
        except Exception as e:
            log.debug("注册 AppUserModelID 异常: %s", e)

        current_args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
        gpu_args = (
            "--enable-gpu-rasterization "
            "--enable-zero-copy "
            "--ignore-gpu-blocklist "
            "--enable-smooth-scrolling "
            "--disable-features=msWebOOUI,msPdfOOUI"
        )
        if gpu_args not in current_args:
            os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"{current_args} {gpu_args}".strip()

    try:
        icon_arg = str(icon_file.resolve()) if icon_file.exists() else None
        gui_target = "edgechromium" if sys.platform == "win32" else None
        webview.start(debug=False, icon=icon_arg, gui=gui_target)
    except Exception as err:
        log.error("Webview UI 子进程运行时异常: %s", err)
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"AutoCampusNet 控制中心启动异常: {err}\n\n可能原因：缺失 pythonnet 或 Edge WebView2 运行时。\n请尝试在终端执行: pip install pythonnet",
                    "AutoCampusNet 错误",
                    0x10,
                )
            except Exception:
                pass
        raise
    finally:
        _stop_watch.set()
        _cancel_idle_timer()
        _notify_daemon_exiting()
        ui_ctrl.stop()
        for handler in list(log.handlers):
            try:
                handler.flush()
            except Exception:
                pass
        if fast_exit:
            # 绕过 WinForms/pythonnet/WebView2 COM 退出时 1~3 秒收尾拖尾，立即交还全部内存给操作系统
            os._exit(0)


def launch_gui(
    battery: BatteryMonitor,
    network: NetworkMonitor,
    tg_bot: TelegramBot | None = None,
    start_minimized: bool = False,
) -> None:
    """启动纯 Python 系统托盘常驻守护，并通过独立子进程按需弹出 WebView2 桌面控制中心。

    静默托盘常驻期间不加载 .NET CLR 与 Edge WebView2；关闭窗口后短期热缓存秒开，空闲超时自动彻底释放内存。
    """
    from .bridge import ApiBridge
    from .tray import PystrayTrayManager, build_tray_status

    bridge = ApiBridge(battery, network, tg_bot)
    shutdown_event = threading.Event()
    bridge.set_shutdown_callback(shutdown_event.set)

    ipc_server = DaemonIPCServer(bridge=bridge, on_shutdown=shutdown_event.set)
    ipc_port = ipc_server.start()
    ui_manager = UIProcessManager(ipc_port=ipc_port, ipc_token=ipc_server.token)
    ipc_server.on_open_ui = ui_manager.open_or_focus
    ipc_server.on_register_ui = ui_manager.register_ui
    ipc_server.on_ui_exiting = ui_manager.mark_exiting

    tray_mgr = PystrayTrayManager(
        bridge,
        on_open_callback=ui_manager.open_or_focus,
        on_exit_callback=shutdown_event.set,
    )
    bridge.set_tray_manager(tray_mgr)
    tray_mgr.start()

    # 初始化同步一次托盘状态指示灯与悬停提示
    color, tooltip = build_tray_status(battery, network)
    tray_mgr.update_icon(color, tooltip)

    if start_minimized:
        log.info("纯托盘轻量守护模式就绪（0 WebView2 进程常驻），点击托盘图标可随时打开控制中心")
    else:
        ui_manager.open_or_focus()

    try:
        while not shutdown_event.wait(3.0):
            if not battery.running and not network.running:
                break
            try:
                color, tooltip = build_tray_status(battery, network)
                tray_mgr.update_icon(color, tooltip)
            except Exception as err:
                log.debug("刷新托盘状态图标异常: %s", err)
    except KeyboardInterrupt:
        log.info("收到终端中断信号，准备优雅退出 AutoCampusNet")
    finally:
        try:
            battery.stop()
        except Exception:
            pass
        try:
            network.stop()
        except Exception:
            pass
        if tg_bot and hasattr(tg_bot, "stop_sync"):
            try:
                tg_bot.stop_sync(timeout=2.0)
            except Exception:
                pass
        try:
            tray_mgr.stop()
        except Exception:
            pass
        try:
            ui_manager.close_ui()
        except Exception:
            pass
        try:
            ipc_server.stop()
        except Exception:
            pass


__all__ = [
    "_SETTINGS_SCHEMA",
    "launch_gui",
    "parse_ui_window_args",
    "run_ui_child_entrypoint",
    "run_ui_window_process",
]
