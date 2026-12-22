from __future__ import annotations

import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from campus_guard.bridge import ApiBridge
from campus_guard.ipc import (
    ALLOWED_RPC_METHODS,
    IPC_TOKEN_ENV,
    DaemonIPCServer,
    RemoteApiBridge,
    SingleInstanceGuard,
    UIChildControlServer,
    UIProcessManager,
    build_ui_subprocess_command,
    ipc_request,
    send_control_to_running_daemon,
)
from campus_guard.runtime import _parse_ui_window_args
from campus_guard.tray import PystrayTrayManager, build_tray_status


class TestIpcAndUiProcess(unittest.TestCase):
    def test_remote_bridge_exposes_only_callable_methods_and_matches_api_bridge(self) -> None:
        """验证 RemoteApiBridge 所有公开属性均为 callable，且覆盖 ApiBridge 全部公开业务方法。"""
        remote = RemoteApiBridge(ipc_port=12345, ipc_token="demo-token", window=MagicMock())
        public_remote = {attr for attr in dir(remote) if not attr.startswith("_")}
        for attr in public_remote:
            self.assertTrue(
                callable(getattr(remote, attr)),
                f"RemoteApiBridge.{attr} 必须是可调用方法以防止 pywebview 反射异常",
            )

        bridge = ApiBridge()
        excluded = {"set_window", "set_tray_manager", "set_shutdown_callback", "minimize_to_tray", "handle_close_choice", "close_app"}
        public_bridge = {attr for attr in dir(bridge) if not attr.startswith("_")}
        business_methods = public_bridge - excluded

        missing_in_whitelist = business_methods - set(ALLOWED_RPC_METHODS)
        self.assertEqual(missing_in_whitelist, set(), f"以下业务方法缺失在 ALLOWED_RPC_METHODS 中: {missing_in_whitelist}")

        missing_in_remote = (business_methods - {"save_close_action"}) - public_remote
        self.assertEqual(missing_in_remote, set(), f"以下业务方法缺失在 RemoteApiBridge 中: {missing_in_remote}")

    def test_daemon_ipc_server_rpc_auth_and_control(self) -> None:
        """端到端测试本机回环 IPC 的鉴权、白名单拦截、业务透传与控制指令。"""
        bridge = ApiBridge()
        opened = threading.Event()
        shutdown = threading.Event()

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "ipc_state.json"
            server = DaemonIPCServer(
                bridge=bridge,
                on_open_ui=opened.set,
                on_shutdown=shutdown.set,
                state_path=state_path,
            )
            port = server.start()
            try:
                self.assertTrue(state_path.exists())
                remote = RemoteApiBridge(ipc_port=port, ipc_token=server.token)

                # 1. 正常 RPC 透传
                matches = remote.search_universities("延安")
                self.assertTrue(len(matches) > 0)
                self.assertIn("延安大学", matches[0]["name"])

                state = remote.get_state()
                self.assertIn("version", state)
                self.assertIn("battery", state)

                # 2. 错误 Token 必须被 403 拒绝
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    ipc_request(port, "wrong-token", "/health")
                self.assertEqual(ctx.exception.code, 403)

                # 3. 非白名单内部方法必须被 403 拒绝
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    ipc_request(port, server.token, "/rpc", {"method": "set_window", "args": []})
                self.assertEqual(ctx2.exception.code, 403)

                # 4. 控制指令唤醒 UI
                ok = send_control_to_running_daemon("open_ui", retries=1, state_path=state_path)
                self.assertTrue(ok)
                self.assertTrue(opened.wait(timeout=2.0))

                # 5. tray 收起只销毁本地窗口，不触发主守护退出
                mock_win = MagicMock()
                remote.set_window(mock_win)
                with patch("campus_guard.bridge.save_config_raw") as mock_save, patch(
                    "campus_guard.bridge.load_config_raw", return_value={"close_action": "ask"}
                ), patch("campus_guard.bridge.update_runtime_config"):
                    res_tray = remote.handle_close_choice("tray", remember=True)
                self.assertTrue(res_tray["success"])
                self.assertEqual(res_tray["action"], "tray")
                mock_save.assert_called_once()
                time.sleep(0.15)
                mock_win.destroy.assert_called_once()
                self.assertFalse(shutdown.is_set())

                # 6. exit 选择触发主守护退出并销毁本地窗口
                mock_win2 = MagicMock()
                remote.set_window(mock_win2)
                res_exit = remote.handle_close_choice("exit", remember=False)
                self.assertTrue(res_exit["success"])
                self.assertEqual(res_exit["action"], "exit")
                self.assertTrue(shutdown.wait(timeout=2.0))
                time.sleep(0.15)
                mock_win2.destroy.assert_called_once()
            finally:
                server.stop()
            self.assertFalse(state_path.exists())

    def test_single_instance_guard_blocks_duplicate_instance(self) -> None:
        """验证单实例互斥锁阻止重复主守护启动，释放后可重新获取。"""
        unique_name = f"Local\\AutoCampusNet_Test_Mutex_{int(time.time() * 1000)}"
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / "ipc_state.json"
            g1 = SingleInstanceGuard(mutex_name=unique_name, state_path=state_path)
            g2 = SingleInstanceGuard(mutex_name=unique_name, state_path=state_path)
            try:
                self.assertTrue(g1.acquire())
                self.assertFalse(g2.acquire())
            finally:
                g1.release()
                g2.release()

            g3 = SingleInstanceGuard(mutex_name=unique_name, state_path=state_path)
            try:
                self.assertTrue(g3.acquire())
            finally:
                g3.release()

    def test_ui_process_manager_lazy_spawn_focus_and_respawn(self) -> None:
        """验证 UIProcessManager 按需拉起子进程、通过环境变量传 Token、防重拉起及退出后可重开。"""
        mgr = UIProcessManager(ipc_port=54321, ipc_token="secret-token-xyz")
        self.assertFalse(mgr.is_running())

        fake_proc1 = MagicMock()
        fake_proc1.pid = 43210
        fake_proc1.poll.return_value = None
        proc1_done = threading.Event()
        fake_proc1.wait.side_effect = lambda timeout=None: (proc1_done.wait(timeout), 0)[1]

        with (
            patch("campus_guard.ipc.subprocess.Popen", return_value=fake_proc1) as mock_popen,
            patch("campus_guard.ipc.focus_pid_window", return_value=True) as mock_focus,
        ):
            # 首次打开：拉起子进程，Token 必须在环境变量而不能出现在命令行参数中
            self.assertTrue(mgr.open_or_focus())
            mock_popen.assert_called_once()
            cmd = mock_popen.call_args[0][0]
            env = mock_popen.call_args[1]["env"]
            self.assertIn("--ui-window", cmd)
            self.assertIn("54321", cmd)
            self.assertNotIn("secret-token-xyz", " ".join(cmd))
            self.assertEqual(env.get(IPC_TOKEN_ENV), "secret-token-xyz")
            self.assertTrue(mgr.is_running())

            # 再次点击：子进程仍存活，直接前置不重复拉起
            self.assertTrue(mgr.open_or_focus())
            self.assertEqual(mock_popen.call_count, 1)
            mock_focus.assert_called_once_with(43210)

            # 模拟窗口关闭退出，再次点击应能重新按需拉起新子进程
            fake_proc1.poll.return_value = 0
            proc1_done.set()
            time.sleep(0.05)
            self.assertFalse(mgr.is_running())

            fake_proc2 = MagicMock()
            fake_proc2.pid = 43211
            fake_proc2.poll.return_value = None
            fake_proc2.wait.side_effect = lambda timeout=None: (time.sleep(0.05), 0)[1]
            mock_popen.return_value = fake_proc2
            self.assertTrue(mgr.open_or_focus())
            self.assertEqual(mock_popen.call_count, 2)

    def test_parse_ui_window_args_and_command_builder(self) -> None:
        cmd = build_ui_subprocess_command(ipc_port=55123, parent_pid=9988)
        is_ui, port, ppid = _parse_ui_window_args(cmd)
        self.assertTrue(is_ui)
        self.assertEqual(port, 55123)
        self.assertEqual(ppid, 9988)

        is_ui2, port2, ppid2 = _parse_ui_window_args(["--minimized"])
        self.assertFalse(is_ui2)
        self.assertEqual(port2, 0)
        self.assertIsNone(ppid2)

    def test_tray_dynamic_status_and_dedup_cache(self) -> None:
        """验证托盘动态颜色与悬停摘要生成，以及状态未变时不重复重建图标。"""
        net_online = SimpleNamespace(is_online=True, last_snapshot=SimpleNamespace(wifi_info="WiFi: YADX-STU"))
        bat_ac = SimpleNamespace(was_plugged=True)

        with patch("psutil.sensors_battery", return_value=SimpleNamespace(percent=88, power_plugged=True)):
            color, tip = build_tray_status(bat_ac, net_online)
        self.assertEqual(color, "green")
        self.assertIn("在线", tip)
        self.assertIn("YADX-STU", tip)
        self.assertIn("88%", tip)
        self.assertLessEqual(len(tip), 120)

        net_offline = SimpleNamespace(is_online=False, last_snapshot=None)
        color_red, tip_red = build_tray_status(bat_ac, net_offline)
        self.assertEqual(color_red, "red")
        self.assertIn("断网自愈中", tip_red)

        bat_unplugged = SimpleNamespace(was_plugged=False)
        with patch("psutil.sensors_battery", return_value=SimpleNamespace(percent=45, power_plugged=False)):
            color_yellow, tip_yellow = build_tray_status(bat_unplugged, net_online)
        self.assertEqual(color_yellow, "yellow")
        self.assertIn("电池 45%", tip_yellow)

        mgr = PystrayTrayManager(bridge=MagicMock())
        mgr.icon = MagicMock()
        mgr._running = True
        with patch("campus_guard.tray.create_tray_icon", return_value="IMG") as mock_icon:
            mgr.update_icon("green", "tip-1")
            mgr.update_icon("green", "tip-1")
            self.assertEqual(mock_icon.call_count, 1)
            mgr.update_icon("red", "tip-2")
            self.assertEqual(mock_icon.call_count, 2)

    def test_ui_child_hot_wakeup_and_mark_exiting_respawn(self) -> None:
        """验证热缓存隐藏态秒级唤醒、错误 Token 拦截，以及退出报备后立即重拉不再失灵。"""
        shown = threading.Event()
        quitted = threading.Event()
        token = "hot-wakeup-token"
        ctrl = UIChildControlServer(token=token, on_show=shown.set, on_quit=quitted.set)
        ctrl_port = ctrl.start()
        try:
            # 错误 Token 拒绝
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                ipc_request(ctrl_port, "wrong", "/ui_control", {"action": "show"})
            self.assertEqual(ctx.exception.code, 403)

            mgr = UIProcessManager(ipc_port=54321, ipc_token=token)
            fake_proc = MagicMock()
            fake_proc.pid = 77889
            fake_proc.poll.return_value = None
            proc_done = threading.Event()
            fake_proc.wait.side_effect = lambda timeout=None: (proc_done.wait(timeout), 0)[1]

            with (
                patch("campus_guard.ipc.subprocess.Popen", return_value=fake_proc) as mock_popen,
                patch("campus_guard.ipc.focus_pid_window", return_value=True),
            ):
                self.assertTrue(mgr.open_or_focus())
                mgr.register_ui(77889, ctrl_port)

                # 再次打开直接走热唤醒，不重新 Popen
                self.assertTrue(mgr.open_or_focus())
                self.assertEqual(mock_popen.call_count, 1)
                self.assertTrue(shown.wait(timeout=2.0))

                # 收到 ui_exiting 报备后，即使旧进程尚未完全 wait 结束，再点托盘也能立即重建新进程
                mgr.mark_exiting(77889)
                fake_proc2 = MagicMock()
                fake_proc2.pid = 77890
                fake_proc2.poll.return_value = None
                fake_proc2.wait.side_effect = lambda timeout=None: (time.sleep(0.05), 0)[1]
                mock_popen.return_value = fake_proc2
                self.assertTrue(mgr.open_or_focus())
                self.assertEqual(mock_popen.call_count, 2)
                proc_done.set()

            # quit 指令验证
            res_q = ipc_request(ctrl_port, token, "/ui_control", {"action": "quit"})
            self.assertTrue(res_q.get("ok"))
            self.assertTrue(quitted.wait(timeout=2.0))
        finally:
            ctrl.stop()

    def test_ui_child_entrypoint_avoids_heavy_backend_imports(self) -> None:
        """验证独立 UI 子进程入口不导入 telegram/httpx/cryptography/requests/psutil/PIL 等重型后台库。"""
        import subprocess
        import sys

        code = (
            "import sys; "
            "from campus_guard.ui import run_ui_child_entrypoint; "
            "heavy = [m for m in ('telegram', 'httpx', 'cryptography', 'requests', 'psutil', 'PIL', 'pystray') if m in sys.modules]; "
            "print(','.join(heavy))"
        )
        out = subprocess.check_output([sys.executable, "-c", code], text=True).strip()
        self.assertEqual(out, "", f"UI 子进程入口意外导入了后台重型模块: {out}")

    def test_is_target_main_window_title_excludes_gdi_plus_window(self) -> None:
        """验证主窗口标题精确匹配，严格排除 WinForms/GDI+ 隐藏消息窗口。"""
        from campus_guard.ipc import _is_target_main_window_title

        self.assertTrue(_is_target_main_window_title("AutoCampusNet"))
        self.assertFalse(_is_target_main_window_title("GDI+ Window (AutoCampusNet.exe)"))
        self.assertFalse(_is_target_main_window_title("GDI+ Window"))
        self.assertFalse(_is_target_main_window_title(""))


if __name__ == "__main__":
    unittest.main()
