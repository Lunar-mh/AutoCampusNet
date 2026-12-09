from __future__ import annotations

import asyncio
import os
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

from .battery import BatteryMonitor, BatteryTracker
from .config import check_config_reload, encrypt_config_file, get_config_dict, initialize_runtime_config
from .logging_setup import get_logger, setup_logging
from .network import NetworkMonitor
from .paths import APP_DIR
from .system import get_disk_free_gb
from .telegram_bot import TelegramBot
from .version import APP_VERSION


log = get_logger()

# 开机自启项名称：使用 AutoCampusNet；旧版（AnLan / CampusGuard）名称仅用于迁移清理
AUTOSTART_NAME = "AutoCampusNet"
LEGACY_AUTOSTART_NAMES = ("AnLan", "CampusGuard")
LEGACY_AUTOSTART_NAME = "AnLan"


def check_disk_space(notify_callback) -> None:
    try:
        free_gb = get_disk_free_gb()
        log.debug("磁盘剩余空间: %.1f GB", free_gb)
        if free_gb < 2:
            msg = f"⚠️ 磁盘空间不足！C盘剩余 {free_gb:.1f} GB"
            log.warning(msg)
            notify_callback(msg)
    except Exception as err:
        log.error("磁盘空间检查失败: %s", err)


def monitor_loop(
    battery: BatteryMonitor,
    network: NetworkMonitor,
    config_check_interval: int = 60,
) -> None:
    cfg = get_config_dict()
    bat_interval = int(cfg.get("check_interval_seconds", 5))
    net_interval = int(cfg.get("network_check_interval_seconds", 2))
    disk_interval = 600
    next_battery_check = 0.0
    next_network_check = 0.0
    next_config_check = time.monotonic() + config_check_interval
    next_disk_check = time.monotonic() + disk_interval

    log.info(
        "监控循环启动: 电池检查=%ds, 网络检查=%ds, 磁盘检查=%ds",
        bat_interval,
        net_interval,
        disk_interval,
    )

    while battery.running and network.running:
        now = time.monotonic()
        try:
            if now >= next_battery_check:
                battery.check()
                next_battery_check = now + bat_interval
            if now >= next_network_check:
                network.check()
                current_net_interval = network.effective_check_interval(net_interval)
                next_network_check = now + current_net_interval
            if now >= next_config_check:
                check_config_reload()
                cfg = get_config_dict()
                bat_interval = int(cfg.get("check_interval_seconds", bat_interval))
                net_interval = int(cfg.get("network_check_interval_seconds", net_interval))
                next_config_check = now + config_check_interval
            if now >= next_disk_check:
                check_disk_space(battery.notify)
                next_disk_check = now + disk_interval
        except Exception as err:
            log.error("监控循环异常: %s", err, exc_info=True)

        # 动态深度睡眠：根据下一次最近任务的剩余时间自适应休眠，降低CPU唤醒与能耗
        next_deadline = min(next_battery_check, next_network_check, next_config_check, next_disk_check)
        sleep_secs = max(0.2, min(next_deadline - time.monotonic(), 5.0))
        time.sleep(sleep_secs)

    log.warning("监控循环已退出")


def unblock_motw_files(base_dir: Path | None = None) -> int:
    """在 Windows 下自动解除应用目录内二进制文件的 Zone.Identifier (MOTW) 锁定标记。
    防止从浏览器/GitHub 下载解压后因缺少解除锁定而触发 .NET CLR CAS 加载 Python.Runtime.dll 失败。
    """
    if sys.platform != "win32":
        return 0

    root = Path(base_dir) if base_dir is not None else Path(APP_DIR)
    if not root.exists():
        return 0

    target_suffixes = {".dll", ".exe", ".pyd"}
    unblocked_count = 0

    scan_roots: list[Path] = [root]
    internal_dir = root / "_internal"
    if internal_dir.is_dir():
        for dirpath, _dirnames, filenames in os.walk(internal_dir):
            dp = Path(dirpath)
            for fname in filenames:
                if Path(fname).suffix.lower() in target_suffixes:
                    ads_path = f"{dp / fname}:Zone.Identifier"
                    try:
                        os.remove(ads_path)
                        unblocked_count += 1
                    except OSError:
                        pass

    for top_dir in scan_roots:
        try:
            for item in top_dir.iterdir():
                if item.is_file() and item.suffix.lower() in target_suffixes:
                    ads_path = f"{item}:Zone.Identifier"
                    try:
                        os.remove(ads_path)
                        unblocked_count += 1
                    except OSError:
                        pass
        except OSError:
            pass

    if unblocked_count > 0:
        log.info("已自动解除 %d 个二进制文件的 Windows 下载安全锁定标记 (Zone.Identifier)", unblocked_count)
    return unblocked_count


def ensure_frozen_ssl_compat() -> None:
    """兼容冻结环境下的 ssl.SSLContext 初始化：
    当底层 ssl.py 尝试从 __file__ 相对路径读取附加 PEM 文件失败（如 zipimport 环境）时，
    安全回退至原生 _SSLContext.__new__，保证 httpx/requests 等 TLS 请求正常建立。
    """
    import ssl

    if getattr(ssl.SSLContext.__new__, "__name__", "") == "_safe_ssl_context_new":
        return

    orig_new = ssl.SSLContext.__new__

    def _safe_ssl_context_new(cls, protocol=None, *args, **kwargs):
        try:
            return orig_new(cls, protocol, *args, **kwargs)
        except FileNotFoundError:
            if protocol is None:
                protocol = ssl.PROTOCOL_TLS
            return ssl._SSLContext.__new__(cls, protocol)

    ssl.SSLContext.__new__ = _safe_ssl_context_new


def build_autostart_command(minimized: bool = False) -> str:
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}"'
    else:
        script_path = str(APP_DIR / "campus_guard.pyw")
        import ntpath
        p_module = ntpath if ("\\" in sys.executable or os.name == "nt") else os.path
        pythonw = p_module.join(p_module.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(pythonw):
            pythonw = sys.executable
        cmd = f'"{pythonw}" "{script_path}"'

    if minimized:
        return f"{cmd} --minimized"
    return cmd


def _remove_legacy_autostart() -> None:
    """清理改名前（AnLan / CampusGuard）遗留的自启项，避免开机重复拉起旧实例。"""
    if platform.system() != "Windows":
        return
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
        try:
            for legacy_name in LEGACY_AUTOSTART_NAMES:
                try:
                    winreg.DeleteValue(key, legacy_name)
                    log.info("已迁移并清理旧版开机自启项: %s", legacy_name)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
    except Exception:
        pass
    for legacy_name in LEGACY_AUTOSTART_NAMES:
        try:
            subprocess.run(
                ["schtasks", "/delete", "/tn", legacy_name, "/f"],
                capture_output=True,
                creationflags=0x08000000,
            )
        except Exception:
            pass


def setup_autostart() -> None:
    if platform.system() != "Windows":
        return
    cfg = get_config_dict()
    minimized = bool(cfg.get("start_minimized_on_boot", True))
    cmd = build_autostart_command(minimized=minimized)
    # 1. 优先使用 Windows 官方推荐 HKCU Run 注册表（100% 免管理员提权，开机登录桌面可靠启动托盘）
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
        winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, cmd)
        winreg.CloseKey(key)
        log.info("已成功注册 Windows 开机自启动 (HKCU Run): %s", cmd)
    except Exception as err:
        log.error("写入注册表自启动项失败: %s", err)

    # 2. 尝试配置用户级计划任务作为备用容灾（不使用 /rl highest 避免提权拦截）
    try:
        subprocess.run(
            [
                "schtasks",
                "/create",
                "/tn",
                AUTOSTART_NAME,
                "/tr",
                cmd,
                "/sc",
                "onlogon",
                "/f",
            ],
            capture_output=True,
            creationflags=0x08000000,
        )
    except Exception:
        pass

    # 3. 迁移：清理改名前遗留的旧自启项
    _remove_legacy_autostart()


def remove_autostart() -> None:
    if platform.system() != "Windows":
        return
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
        winreg.DeleteValue(key, AUTOSTART_NAME)
        winreg.CloseKey(key)
        log.info("已注销 Windows 自启动项")
    except Exception:
        pass
    try:
        subprocess.run(
            ["schtasks", "/delete", "/tn", AUTOSTART_NAME, "/f"],
            capture_output=True,
            creationflags=0x08000000,
        )
    except Exception:
        pass
    _remove_legacy_autostart()


def _parse_ui_window_args(argv: list[str]) -> tuple[bool, int, int | None]:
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


def _run_main() -> None:
    setup_logging()
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"LunarMH.AutoCampusNet.Desktop.{APP_VERSION}")
        except Exception:
            pass

    argv = list(sys.argv[1:])
    is_ui_child, ipc_port, parent_pid = _parse_ui_window_args(argv)
    if is_ui_child:
        from .ipc import IPC_TOKEN_ENV
        from .ui import run_ui_window_process

        ipc_token = os.environ.get(IPC_TOKEN_ENV, "").strip()
        if ipc_port <= 0 or not ipc_token:
            log.error("UI 子进程缺少有效 IPC 端口或令牌，拒绝启动")
            return
        run_ui_window_process(ipc_port=ipc_port, ipc_token=ipc_token, parent_pid=parent_pid)
        return

    args = set(argv)
    if "--diagnose" in args:
        initialize_runtime_config()
        from .diagnostics import collect_diagnostics, format_diagnostics_text

        print(format_diagnostics_text(collect_diagnostics()))
        return
    if "--export-diagnostics" in args:
        initialize_runtime_config()
        from .diagnostics import export_diagnostic_bundle

        bundle_path = export_diagnostic_bundle()
        print(f"脱敏诊断包已生成: {bundle_path}")
        return

    start_minimized = "--minimized" in args

    from .ipc import SingleInstanceGuard, send_control_to_running_daemon

    instance_guard = SingleInstanceGuard()
    if not instance_guard.acquire():
        if start_minimized:
            log.info("检测到已有 AutoCampusNet 守护实例在运行，跳过重复静默启动")
            return
        woken = send_control_to_running_daemon("open_ui")
        if woken:
            log.info("检测到已有 AutoCampusNet 实例在运行，已唤醒其控制中心窗口")
        else:
            log.warning("检测到已有 AutoCampusNet 实例在运行，但本机唤醒通信未响应")
        return

    try:
        log.info("=" * 40)
        log.info("AutoCampusNet v%s 启动（纯托盘轻量守护模式）", APP_VERSION)
        log.info("Python: %s", sys.version)
        log.info("应用路径: %s", APP_DIR)

        # 启动早期先解除 Windows 下载锁定流（Zone.Identifier），确保后续按需启动 UI 子进程顺畅
        unblock_motw_files()
        ensure_frozen_ssl_compat()

        initialize_runtime_config()
        encrypt_config_file()
        initialize_runtime_config()

        from .notifier import UnifiedNotifier

        tracker = BatteryTracker()
        tg_bot = TelegramBot(None, None, tracker)
        notifier = UnifiedNotifier(tg_bot)
        battery = BatteryMonitor(notifier.notify, tracker)
        network = NetworkMonitor(notifier.notify, tracker)
        tg_bot.battery = battery
        tg_bot.network = network

        if get_config_dict().get("autostart", True):
            setup_autostart()

        monitor_thread = threading.Thread(target=monitor_loop, args=(battery, network), daemon=True)
        monitor_thread.start()
        log.info("监控线程已启动")

        tg_bot.ensure_started_in_background()
        log.info("Telegram Bot 调度检查已完成")

        if start_minimized:
            log.info("检测到 --minimized 参数，以纯托盘零 WebView2 静默模式启动")

        from .ui import launch_gui

        log.info("启动纯托盘守护与按需控制中心管理器")
        launch_gui(battery, network, tg_bot, start_minimized=start_minimized)
    finally:
        instance_guard.release()


def main() -> None:
    try:
        _run_main()
    except Exception as err:
        import traceback

        tb = traceback.format_exc()
        try:
            log.critical("AutoCampusNet 启动异常: %s\n%s", err, tb)
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"AutoCampusNet 启动异常:\n{err}\n\n详细调用栈:\n{tb[:800]}",
                    "AutoCampusNet 错误拦截",
                    0x10,
                )
            except Exception:
                pass
        raise

