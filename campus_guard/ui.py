from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .battery import BatteryMonitor
from .bridge import ApiBridge
from .config import SETTINGS_SCHEMA as _SETTINGS_SCHEMA
from .ipc import DaemonIPCServer, RemoteApiBridge, UIProcessManager, ipc_request, is_pid_alive
from .logging_setup import get_logger
from .network import NetworkMonitor
from .paths import APP_DIR, WEB_DIST_PATH
from .telegram_bot import TelegramBot
from .tray import PystrayTrayManager, build_tray_status
from .version import APP_VERSION

log = get_logger()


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
) -> None:
    """运行在按需拉起的独立 UI 子进程中：仅在此时加载 .NET CLR 与 Edge WebView2。

    关闭窗口回到系统托盘时本进程直接退出，Windows 立即 100% 回收全部 WebView2 与 CLR 内存。
    """
    from .runtime import unblock_motw_files

    unblock_motw_files()
    import webview

    remote_bridge = RemoteApiBridge(ipc_port=ipc_port, ipc_token=ipc_token)
    target_url = _resolve_frontend_url()
    log.info("启动独立控制中心 UI 子进程 (IPC=127.0.0.1:%d)，加载资源: %s", ipc_port, target_url)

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
    remote_bridge.set_window(window)

    _last_close_time = 0.0
    _stop_watch = threading.Event()

    def _notify_frontend_close_prompt() -> None:
        try:
            window.evaluate_js("window.dispatchEvent(new CustomEvent('autocampusnet:close-requested'))")
        except Exception as err:
            log.debug("派发前端关闭确认弹窗失败，直接销毁 UI 子进程回到托盘: %s", err)
            remote_bridge._destroy_local_window()

    def on_closing():
        nonlocal _last_close_time
        if getattr(remote_bridge, "_force_closing", False):
            return True

        now = time.time()
        if now - _last_close_time < 0.35:
            return False
        _last_close_time = now

        close_action = remote_bridge.get_close_action()
        if close_action == "tray":
            log.info("根据配置收起至系统托盘并销毁 UI 子进程以释放内存")
            remote_bridge._force_closing = True
            return True

        if close_action == "exit":
            log.info("根据配置直接退出 AutoCampusNet 主守护与控制中心")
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
                remote_bridge._destroy_local_window()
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
        for handler in list(log.handlers):
            try:
                handler.flush()
            except Exception:
                pass


def launch_gui(
    battery: BatteryMonitor,
    network: NetworkMonitor,
    tg_bot: TelegramBot | None = None,
    start_minimized: bool = False,
) -> None:
    """启动纯 Python 系统托盘常驻守护，并通过独立子进程按需弹出 WebView2 桌面控制中心。

    静默托盘常驻期间不加载 .NET CLR 与 Edge WebView2，关闭窗口即彻底销毁 UI 子进程释放内存。
    """
    bridge = ApiBridge(battery, network, tg_bot)
    shutdown_event = threading.Event()
    bridge.set_shutdown_callback(shutdown_event.set)

    ipc_server = DaemonIPCServer(bridge=bridge, on_shutdown=shutdown_event.set)
    ipc_port = ipc_server.start()
    ui_manager = UIProcessManager(ipc_port=ipc_port, ipc_token=ipc_server.token)
    ipc_server.on_open_ui = ui_manager.open_or_focus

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
    "run_ui_window_process",
]
