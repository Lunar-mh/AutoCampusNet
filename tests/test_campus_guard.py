import importlib
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import campus_guard.config as config_module
import campus_guard.runtime as runtime
from campus_guard import Config, GuardState, build_auth_params, get_tray_color, is_authorized
from campus_guard.battery import BatteryMonitor, BatteryTracker
from campus_guard.config import update_runtime_config
from campus_guard.models import ConnectivityState
from campus_guard.network import NetworkMonitor
from campus_guard.system import is_clash_tun_ip
from campus_guard.telegram_bot import TelegramBot, bot_command_specs


class CampusGuardTests(unittest.TestCase):
    def test_build_auth_params_uses_drcom_get_fields(self):
        config = Config(
            telegram_bot_token="token",
            telegram_user_id=12345678,
            campus_auth_url="http://10.200.84.3:801/eportal/portal/login",
            campus_account="test_student_2024",
            campus_password="secret",
            wlan_ac_ip="10.255.250.74",
            check_interval_seconds=5,
            network_check_interval_seconds=30,
            low_battery_threshold=30,
            autostart=True,
        )

        params = build_auth_params(config, "10.1.2.3", "aabbccddeeff")

        self.assertEqual(params["login_method"], "1")
        self.assertEqual(params["user_account"], ",0,test_student_2024")
        self.assertEqual(params["user_password"], "secret")
        self.assertEqual(params["wlan_user_ip"], "10.1.2.3")
        self.assertEqual(params["wlan_user_mac"], "aabbccddeeff")
        self.assertEqual(params["wlan_ac_ip"], "10.255.250.74")
        self.assertIn("v", params)

    def test_authorized_only_rejects_other_users(self):
        update = SimpleNamespace(effective_user=SimpleNamespace(id=123))

        self.assertFalse(is_authorized(update, 12345678))

    def test_tray_color_red_when_network_down(self):
        state = GuardState(network_ok=False, power_plugged=True, battery_percent=80)

        self.assertEqual(get_tray_color(state), "red")

    def test_tray_color_yellow_on_battery_with_network_ok(self):
        state = GuardState(network_ok=True, power_plugged=False, battery_percent=80)

        self.assertEqual(get_tray_color(state), "yellow")

    def test_package_import_has_no_runtime_side_effects(self):
        module = importlib.import_module("campus_guard")

        self.assertTrue(hasattr(module, "Config"))
        self.assertNotIn("campus_guard.ui", importlib.sys.modules)
        self.assertNotIn("PyQt6", importlib.sys.modules)

    def test_config_defaults_match_target_thresholds(self):
        config = Config.from_mapping({})

        self.assertEqual(config.network_check_interval_seconds, 2)
        self.assertEqual(config.battery_warning_thresholds, (50, 30, 20))
        self.assertEqual(config.auto_shutdown_threshold, 20)
        self.assertEqual(config.auto_shutdown_delay, 60)

    def test_missing_config_is_created_from_example(self):
        with TemporaryDirectory() as tmp:
            app_dir = Path(tmp)
            config_path = app_dir / "config.json"
            example_path = app_dir / "config.example.json"
            example_path.write_text(
                '{"telegram_user_id": 0, "network_check_interval_seconds": 2}',
                encoding="utf-8",
            )

            with (
                patch.object(config_module, "APP_DIR", app_dir),
                patch.object(config_module, "CONFIG_PATH", config_path),
            ):
                data = config_module.load_config_raw()

            self.assertTrue(config_path.exists())
            self.assertEqual(data["telegram_user_id"], 0)
            self.assertEqual(data["network_check_interval_seconds"], 2)

    def test_clash_tun_detection(self):
        self.assertTrue(is_clash_tun_ip("198.18.0.12"))
        self.assertTrue(is_clash_tun_ip("198.19.1.2"))
        self.assertFalse(is_clash_tun_ip("10.1.2.3"))

    def test_network_probe_classifies_clash_tun_and_direct_outage(self):
        update_runtime_config({"campus_wifi_ssids": ["Campus"]})
        monitor = NetworkMonitor(lambda _: None, BatteryTracker())

        with (
            patch("campus_guard.network.is_wifi_link_up", return_value=True),
            patch("campus_guard.network.check_campus_gateway", return_value=True),
            patch("campus_guard.network.check_internet", return_value=False),
            patch("campus_guard.network.check_proxy_internet", return_value=True),
            patch("campus_guard.network.get_local_ip", return_value="198.18.1.2"),
            patch("campus_guard.network.get_wifi_info", return_value="Campus (80%)"),
        ):
            snapshot = monitor.probe_connectivity()

        self.assertEqual(snapshot.state, ConnectivityState.INTERNET_DOWN)
        self.assertTrue(snapshot.clash_tun)
        self.assertFalse(snapshot.internet_direct_ok)
        self.assertTrue(snapshot.internet_proxy_ok)

    def test_network_probe_online_when_direct_internet_ok_even_if_gateway_fails(self):
        update_runtime_config({"campus_wifi_ssids": ["Campus"]})
        monitor = NetworkMonitor(lambda _: None, BatteryTracker())

        with (
            patch("campus_guard.network.is_wifi_link_up", return_value=True),
            patch("campus_guard.network.check_campus_gateway", return_value=False),
            patch("campus_guard.network.check_internet", return_value=True),
            patch("campus_guard.network.check_proxy_internet", return_value=False),
            patch("campus_guard.network.get_local_ip", return_value="10.211.89.86"),
            patch("campus_guard.network.get_wifi_info", return_value="Campus (90%)"),
        ):
            snapshot = monitor.probe_connectivity()

        self.assertEqual(snapshot.state, ConnectivityState.ONLINE)
        self.assertTrue(snapshot.gateway_ok)
        self.assertTrue(snapshot.internet_direct_ok)

    def test_ping_check_fallback(self):
        from campus_guard.system import ping_check

        self.assertFalse(ping_check("0.0.0.0"))
        self.assertFalse(ping_check(""))

    def test_telegram_bot_health_check_keeps_running(self):
        import asyncio
        from campus_guard.telegram_bot import TelegramBot
        from unittest.mock import AsyncMock

        bot = TelegramBot(None, None, BatteryTracker())
        mock_app = MagicMock()
        mock_app.updater.running = True
        mock_app.bot.get_me = AsyncMock(return_value=SimpleNamespace(username="test_bot"))
        bot.app = mock_app
        bot._ready = True

        asyncio.run(bot._health_check())
        self.assertEqual(bot._consecutive_probe_failures, 0)
        mock_app.bot.get_me.assert_awaited_once()

    def test_telegram_bot_health_check_skips_when_network_offline(self):
        import asyncio
        from campus_guard.telegram_bot import TelegramBot
        from unittest.mock import AsyncMock

        mock_network = MagicMock()
        mock_network.is_online = False

        bot = TelegramBot(None, mock_network, BatteryTracker())
        mock_app = MagicMock()
        mock_app.updater.running = False  # updater not running
        mock_app.updater.start_polling = AsyncMock()
        bot.app = mock_app
        bot._ready = True

        # Because network.is_online is False, _health_check should return immediately without restarting polling
        asyncio.run(bot._health_check())
        mock_app.updater.start_polling.assert_not_called()

    def test_telegram_bot_health_check_skips_before_ready(self):
        import asyncio
        from campus_guard.telegram_bot import TelegramBot
        from unittest.mock import AsyncMock

        bot = TelegramBot(None, None, BatteryTracker())
        mock_app = MagicMock()
        mock_app.updater.running = False
        mock_app.updater.start_polling = AsyncMock()
        mock_app.bot.get_me = AsyncMock()
        bot.app = mock_app
        bot._ready = False

        asyncio.run(bot._health_check())
        mock_app.updater.start_polling.assert_not_called()
        mock_app.bot.get_me.assert_not_called()

    def test_sensitive_data_filter(self):
        import logging
        from campus_guard.logging_setup import SensitiveDataFilter

        sanitized = SensitiveDataFilter.sanitize(
            "Request failed: url=http://10.200.84.3:801/login?user_account=123&user_password=SecretPass123&v=10"
        )
        self.assertNotIn("SecretPass123", sanitized)
        self.assertNotIn("user_account=123", sanitized)
        self.assertIn("user_account=******", sanitized)
        self.assertIn("user_password=******", sanitized)

        token_sanitized = SensitiveDataFilter.sanitize(
            "Connecting to https://api.telegram.org/bot12345678:ABCdefGHIjkLMNopQRsTuVwXyz/getUpdates"
        )
        self.assertNotIn("ABCdefGHIjkLMNopQRsTuVwXyz", token_sanitized)
        self.assertIn("bot12345678:******", token_sanitized)

        # 验证传入 Exception 对象作为 %s 日志参数时也能被彻底脱敏
        from campus_guard.logging_setup import SanitizingFormatter

        err_obj = RuntimeError(
            "Max retries exceeded: /login?user_account=20230001&user_password=PlainPwd999&v=1"
        )
        record = logging.LogRecord(
            name="test",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg="连接失败: %s",
            args=(err_obj,),
            exc_info=None,
        )
        SensitiveDataFilter().filter(record)
        formatted = SanitizingFormatter("%(levelname)s %(message)s").format(record)
        self.assertNotIn("20230001", formatted)
        self.assertNotIn("PlainPwd999", formatted)
        self.assertIn("user_account=******", formatted)
        self.assertIn("user_password=******", formatted)


    def test_battery_thresholds_notify_once_and_shutdown_at_20(self):
        messages = []
        update_runtime_config(
            {
                "battery_warning_thresholds": [50, 30, 20],
                "auto_shutdown_threshold": 20,
                "auto_shutdown_delay": 60,
            }
        )
        monitor = BatteryMonitor(messages.append, BatteryTracker())
        monitor.was_plugged = True

        battery_49 = SimpleNamespace(power_plugged=False, percent=49, secsleft=3600)
        battery_29 = SimpleNamespace(power_plugged=False, percent=29, secsleft=1800)
        battery_19 = SimpleNamespace(power_plugged=False, percent=19, secsleft=900)

        with patch("campus_guard.battery.psutil.sensors_battery", return_value=battery_49):
            monitor.check()
        with patch("campus_guard.battery.psutil.sensors_battery", return_value=battery_29):
            monitor.check()
        with (
            patch("campus_guard.battery.psutil.sensors_battery", return_value=battery_19),
            patch("campus_guard.battery.subprocess.Popen") as popen,
        ):
            monitor.check()

        joined = "\n".join(messages)
        self.assertIn("阈值 50%", joined)
        self.assertIn("阈值 30%", joined)
        self.assertIn("阈值 20%", joined)
        popen.assert_called_once()
        self.assertEqual(popen.call_args.args[0], ["shutdown", "/s", "/f", "/t", "60"])

    def test_telegram_notification_queue_flushes_after_recovery(self):
        class FakeBot:
            def __init__(self):
                self.fail = True
                self.sent = []

            async def send_message(self, chat_id, text, parse_mode=None):
                if self.fail:
                    raise RuntimeError("offline")
                self.sent.append((chat_id, text, parse_mode))

        async def run_case():
            fake_bot = FakeBot()
            update_runtime_config({"telegram_user_id": 42})
            bot = TelegramBot(None, None, BatteryTracker())
            bot.app = SimpleNamespace(bot=fake_bot)

            await bot._send_or_queue("断网")
            self.assertEqual(bot._message_queue, ["断网"])

            fake_bot.fail = False
            await bot._flush_message_queue()
            self.assertEqual(bot._message_queue, [])
            self.assertEqual(fake_bot.sent[0][1], "断网")

        asyncio.run(run_case())

    def test_telegram_start_skips_when_token_is_missing(self):
        async def run_case():
            update_runtime_config({"telegram_bot_token": "", "telegram_user_id": 42})
            bot = TelegramBot(None, None, BatteryTracker())
            with patch.object(bot, "_build_app") as build_app:
                await bot.start()
            build_app.assert_not_called()

        asyncio.run(run_case())

    def test_bot_command_menu_uses_valid_commands_with_chinese_descriptions(self):
        commands = dict(bot_command_specs())

        self.assertIn("network", commands)
        self.assertIn("battery", commands)
        self.assertIn("cancel_shutdown", commands)
        self.assertIn("网络", commands["network"])
        self.assertIn("电量", commands["battery"])
        for command in commands:
            self.assertRegex(command, r"^[a-z0-9_]{1,32}$")

    def test_autostart_command_uses_exe_when_frozen(self):
        with (
            patch.object(
                runtime.sys,
                "executable",
                r"C:\Apps\CampusGuard\CampusGuard.exe",
            ),
            patch.object(runtime.sys, "frozen", True, create=True),
        ):
            command = runtime.build_autostart_command()

        self.assertEqual(command, r'"C:\Apps\CampusGuard\CampusGuard.exe"')

    def test_autostart_command_uses_pythonw_launcher_in_source_mode(self):
        with (
            patch.object(runtime.sys, "executable", r"C:\Python312\python.exe"),
            patch.object(runtime.sys, "frozen", False, create=True),
            patch("campus_guard.runtime.os.path.exists", return_value=True),
        ):
            command = runtime.build_autostart_command()

        self.assertIn(r'"C:\Python312\pythonw.exe"', command)
        self.assertIn("campus_guard.pyw", command)

    def test_ui_settings_schema_matches_config(self):
        from dataclasses import fields
        from campus_guard.models import Config
        from campus_guard.ui import _SETTINGS_SCHEMA

        config_fields = {f.name for f in fields(Config)}
        for key, _label, _group, _wtype, _extra in _SETTINGS_SCHEMA:
            self.assertIn(
                key,
                config_fields,
                f"UI 设置项 {key} 在 Config 数据类中未找到定义",
            )

    def test_network_mode_detection_campus_vs_home(self):
        from campus_guard.network import detect_is_campus_network

        # 1. 校园网 SSID 匹配
        update_runtime_config({
            "campus_wifi_ssids": ["Campus-WiFi", "EDUROAM"],
            "trusted_home_ssids": ["Home_5G", "Pixel_Hotspot"],
            "forced_network_mode": "auto",
        })
        self.assertTrue(detect_is_campus_network("Campus-WiFi (90%)", gateway_ok=False))
        self.assertTrue(detect_is_campus_network("eduroam", gateway_ok=False))

        # 2. 家庭网络 SSID 匹配
        self.assertFalse(detect_is_campus_network("Home_5G (85%)", gateway_ok=True))
        self.assertFalse(detect_is_campus_network("Pixel_Hotspot", gateway_ok=True))

        # 3. 强制模式覆盖
        update_runtime_config({"forced_network_mode": "home"})
        self.assertFalse(detect_is_campus_network("Campus-WiFi", gateway_ok=True))
        update_runtime_config({"forced_network_mode": "campus"})
        self.assertTrue(detect_is_campus_network("Home_5G", gateway_ok=False))

    def test_home_network_probe_skips_gateway_failure(self):
        update_runtime_config({
            "campus_wifi_ssids": ["Campus"],
            "trusted_home_ssids": ["MyHome"],
            "forced_network_mode": "auto",
        })
        monitor = NetworkMonitor(lambda _: None, BatteryTracker())

        with (
            patch("campus_guard.network.is_wifi_link_up", return_value=True),
            patch("campus_guard.network.check_campus_gateway", return_value=False),
            patch("campus_guard.network.check_internet", return_value=True),
            patch("campus_guard.network.check_proxy_internet", return_value=True),
            patch("campus_guard.network.get_local_ip", return_value="192.168.1.100"),
            patch("campus_guard.network.get_wifi_info", return_value="MyHome (95%)"),
        ):
            snapshot = monitor.probe_connectivity()

        # 在家庭网络下，即便校园网关不通，只要外网连通，状态仍是在线，且不判定为校园网
        self.assertEqual(snapshot.state, ConnectivityState.ONLINE)
        self.assertFalse(snapshot.is_campus_network)
        self.assertIn("家庭/免认证网络", snapshot.reason)

    def test_drcom_error_translation_and_logout_params(self):
        from campus_guard.auth import build_logout_params, parse_drcom_response

        # 验证常见 Dr.COM 错误代码映射
        ok, msg = parse_drcom_response('dr1003({"result":0,"msg":"ldap auth error"})')
        self.assertFalse(ok)
        self.assertIn("账号或密码错误", msg)

        ok, msg = parse_drcom_response('dr1003({"result":0,"msg":"balance error"})')
        self.assertFalse(ok)
        self.assertIn("账号已欠费停机", msg)

        # 验证数字错误代码 512 映射 (密码错误)
        ok, msg = parse_drcom_response('dr1003({"result":0,"msg":"512"})')
        self.assertFalse(ok)
        self.assertIn("密码错误", msg)

        # 验证注销参数
        config = Config(
            telegram_bot_token="token",
            telegram_user_id=12345,
            campus_auth_url="http://10.200.84.3:801/eportal/portal/login",
            campus_account="user1",
            campus_password="pwd",
            wlan_ac_ip="10.255.250.74",
        )
        params = build_logout_params(config, "10.0.0.1", "112233445566")
        self.assertEqual(params["callback"], "dr1004")
        self.assertEqual(params["user_account"], ",0,user1")
        self.assertEqual(params["wlan_user_ip"], "10.0.0.1")

    def test_bot_new_commands_in_specs(self):
        commands = dict(bot_command_specs())
        self.assertIn("logout", commands)
        self.assertIn("mode", commands)
        self.assertIn("wifi", commands)
        self.assertIn("注销", commands["logout"])
        self.assertIn("模式", commands["mode"])
        self.assertIn("Wi-Fi", commands["wifi"])

    def test_auto_detect_portal_config_success(self):
        from campus_guard.auth import auto_detect_portal_config

        mock_resp = Mock()
        mock_resp.status_code = 302
        mock_resp.headers = {
            "Location": "http://10.200.84.3:801/eportal/portal/login?wlanuserip=10.1.2.3&wlanacip=10.255.250.74"
        }
        mock_resp.text = ""

        with (
            patch("requests.Session.get", return_value=mock_resp),
            patch("campus_guard.auth.get_wifi_info", return_value="Campus-5G (95%)"),
            patch("campus_guard.auth.get_local_ip", return_value="10.1.2.3"),
            patch("campus_guard.auth.get_default_gateway", return_value=""),
        ):
            ok, msg, extracted = auto_detect_portal_config()

        self.assertTrue(ok)
        self.assertIn("成功捕获", msg)
        self.assertEqual(extracted.get("campus_wifi_ssid"), "Campus-5G")
        self.assertEqual(extracted.get("campus_auth_url"), "http://10.200.84.3:801/eportal/portal/login")
        self.assertEqual(extracted.get("campus_gateway"), "10.200.84.3")
        self.assertEqual(extracted.get("wlan_ac_ip"), "10.255.250.74")
        self.assertEqual(extracted.get("wlan_user_ip"), "10.1.2.3")

        # 验证当跳转主机为公共 IP (如 1.1.1.1) 时，被安全过滤器拦截排除，杜绝误识别
        mock_resp_1111 = Mock()
        mock_resp_1111.status_code = 302
        mock_resp_1111.headers = {"Location": "http://1.1.1.1/login"}
        mock_resp_1111.text = ""
        with (
            patch("requests.Session.get", return_value=mock_resp_1111),
            patch("campus_guard.auth.get_wifi_info", return_value="Campus-5G"),
            patch("campus_guard.auth.get_local_ip", return_value="10.1.2.3"),
            patch("campus_guard.auth.get_default_gateway", return_value="10.211.0.1"),
        ):
            ok, msg, extracted = auto_detect_portal_config()
        self.assertFalse(ok)

    def test_auto_detect_portal_config_when_no_redirect(self):
        from campus_guard.auth import auto_detect_portal_config

        mock_resp = Mock()
        mock_resp.status_code = 204
        mock_resp.headers = {}
        mock_resp.text = ""

        with (
            patch("requests.Session.get", return_value=mock_resp),
            patch("campus_guard.auth.get_wifi_info", return_value="HomeWiFi"),
            patch("campus_guard.auth.get_local_ip", return_value="192.168.1.5"),
        ):
            ok, msg, extracted = auto_detect_portal_config()

        self.assertFalse(ok)
        self.assertIn("未捕获到校园网重定向", msg)

    def test_unified_notifier_feishu_and_dingtalk(self):
        from campus_guard.notifier import UnifiedNotifier

        # 1. 飞书卡片自适应色彩与内容测试
        with patch("requests.post") as mock_post:
            mock_post.return_value.json.return_value = {"code": 0}
            success = UnifiedNotifier._send_feishu_card(
                "https://open.feishu.cn/webhook/mock",
                "⚠️ 网络连接异常断开，准备重连",
                "网络告警",
                "error",
            )
            self.assertTrue(success)
            payload = mock_post.call_args[1]["json"]
            self.assertEqual(payload["msg_type"], "interactive")
            self.assertEqual(payload["card"]["header"]["template"], "red")

        # 2. 钉钉加签与 Markdown 测试
        with patch("requests.post") as mock_post:
            mock_post.return_value.json.return_value = {"errcode": 0}
            success = UnifiedNotifier._send_dingtalk(
                "https://oapi.dingtalk.com/robot/send?access_token=test",
                "my_secret_token",
                "校园网已自动重新认证成功",
                "状态通报",
            )
            self.assertTrue(success)
            called_url = mock_post.call_args[0][0]
            self.assertIn("timestamp=", called_url)
            self.assertIn("sign=", called_url)
            payload = mock_post.call_args[1]["json"]
            self.assertEqual(payload["msgtype"], "markdown")

    def test_wifi_cache_prevents_frequent_location_polling(self):
        import campus_guard.system as sys_mod

        # 清除缓存
        sys_mod._wlan_cache = (0.0, "未知", -1)

        mock_stat = SimpleNamespace(isup=True)
        mock_stats = {"Wi-Fi": mock_stat}
        mock_proc = SimpleNamespace(
            returncode=0,
            stdout="    SSID                   : Campus-WiFi\n    信号                   : 88%\n".encode("gbk"),
            stderr=b"",
        )

        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value=mock_stats),
            patch("campus_guard.system.subprocess.run", return_value=mock_proc) as mock_subproc,
        ):
            # 第一次调用：应该执行 netsh
            info1 = sys_mod.get_wifi_info(force=False)
            self.assertIn("Campus-WiFi", info1)
            self.assertEqual(mock_subproc.call_count, 1)

            # 紧接着第二次调用：命中 120s 缓存，不应该重复调用 netsh（避免触发 Windows 定位提示）
            info2 = sys_mod.get_wifi_info(force=False)
            self.assertEqual(info2, info1)
            self.assertEqual(mock_subproc.call_count, 1)

            # 强制刷新：应该再次执行 netsh
            info3 = sys_mod.get_wifi_info(force=True)
            self.assertEqual(info3, info1)
            self.assertEqual(mock_subproc.call_count, 2)

    def test_trim_process_memory(self):
        from campus_guard.system import trim_process_memory

        result = trim_process_memory()
        self.assertTrue(result)

    def test_network_monitor_effective_interval(self):
        from campus_guard.network import NetworkMonitor
        from campus_guard.battery import BatteryTracker

        monitor = NetworkMonitor(lambda _: None, BatteryTracker())

        # 1. 稳定在线状态：自动拉长心跳至至少10秒节电
        monitor.is_online = True
        self.assertEqual(monitor.effective_check_interval(2), 10)
        self.assertEqual(monitor.effective_check_interval(15), 15)

        # 2. 掉线状态：瞬间切入急速模式（默认2秒）
        monitor.is_online = False
        self.assertEqual(monitor.effective_check_interval(10), 2)

        # 3. 正在重连中：急速冲刺
        monitor.is_online = True
        monitor._reconnecting = True
        self.assertEqual(monitor.effective_check_interval(10), 2)

    def test_continuous_offline_self_healing_reconnect(self):
        """验证网络持续处于离线状态时，掉线探针具备持续自愈重试调度能力，不会在首轮失败后停滞。"""
        import time
        from campus_guard.models import ConnectivitySnapshot
        reconnect_calls = []

        monitor = NetworkMonitor(lambda _: None, BatteryTracker())
        monitor._trigger_reconnect = lambda: reconnect_calls.append(time.time())

        # 模拟快照持续处于离线断网状态
        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.INTERNET_DOWN,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="直连外网不通",
            is_campus_network=True,
        )

        with patch.object(monitor, "probe_connectivity", return_value=offline_snap):
            # 1. 首次在线转离线：触发边缘自愈
            monitor.is_online = True
            monitor._run_probe_and_handle()
            self.assertEqual(len(reconnect_calls), 1)
            self.assertFalse(monitor.is_online)

            # 2. 持续离线但处于冷却中：不重复轰炸
            monitor._last_reconnect_attempt = time.time()  # 刚刚重试过
            monitor._run_probe_and_handle()
            self.assertEqual(len(reconnect_calls), 1)

            # 3. 冷却时间过去后，持续离线探针再次调度自愈重连
            monitor._last_reconnect_attempt = time.time() - 20  # 已过冷却时间
            monitor._run_probe_and_handle()
            self.assertEqual(len(reconnect_calls), 2)

    def test_gateway_check_prioritizes_auth_server_port(self):
        """验证网关探活优先探测 campus_auth_url 中的认证端点与端口，解决默认网关禁 ping 导致的误判。"""
        from campus_guard.system import check_campus_gateway

        update_runtime_config({
            "campus_auth_url": "http://10.200.84.3:801/eportal/portal/login",
            "campus_gateway": "10.211.0.1",
        })

        # 模拟：默认物理网关 10.211.0.1 不通，但认证网关 10.200.84.3:801 通
        def fake_tcp_check(host, port, timeout=0.8):
            if host == "10.200.84.3" and port == 801:
                return True
            return False

        with (
            patch("campus_guard.system.tcp_check", side_effect=fake_tcp_check),
            patch("campus_guard.system.ping_check", return_value=False),
            patch("campus_guard.system.get_default_gateway", return_value="10.211.0.1"),
        ):
            ok = check_campus_gateway()
            self.assertTrue(ok, "当认证网关 10.200.84.3:801 可达时，即使物理网关未开放端口，也必须判定网关可达")

    def test_auto_detect_portal_js_replace_redirect(self):
        """验证智能嗅探支持 HTML 中各种复杂 JS 跳转语法 (如 location.replace 与 top.self.location.href)。"""
        from campus_guard.auth import auto_detect_portal_config

        # 模拟深澜/Dr.COM 常见的 location.replace 页面
        js_replace_html = """
        <html><head><script type="text/javascript">
            location.replace("http://10.200.84.3:801/eportal/portal/login?wlanuserip=10.211.0.100&wlanacip=10.255.250.74");
        </script></head><body></body></html>
        """
        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.headers = {}
        mock_resp.text = js_replace_html
        mock_resp.url = "http://1.2.3.4/"

        with (
            patch("requests.Session.get", return_value=mock_resp),
            patch("campus_guard.auth.get_wifi_info", return_value="YADX-STU (88%)"),
            patch("campus_guard.auth.get_local_ip", return_value="10.211.0.100"),
            patch("campus_guard.auth.get_default_gateway", return_value="10.211.0.1"),
        ):
            ok, msg, extracted = auto_detect_portal_config()
            self.assertTrue(ok)
            self.assertEqual(extracted.get("wlan_user_ip"), "10.211.0.100")
            self.assertEqual(extracted.get("wlan_ac_ip"), "10.255.250.74")
            self.assertEqual(extracted.get("auth_protocol"), "drcom")

    def test_auto_detect_portal_smart_fallback_when_already_online(self):
        """验证当 Captive 探针未被 302 劫持时，通过 SSID 与认证服务器主动探活智能回退识别延安大学。"""
        from campus_guard.auth import auto_detect_portal_config

        # 探针均返回 204（未劫持）
        mock_resp = Mock()
        mock_resp.status_code = 204
        mock_resp.headers = {}
        mock_resp.text = ""

        with (
            patch("requests.Session.get", return_value=mock_resp),
            patch("campus_guard.auth.get_wifi_info", return_value="YADX-STU (92%)"),
            patch("campus_guard.auth.get_local_ip", return_value="10.211.0.100"),
            patch("campus_guard.auth.get_default_gateway", return_value="10.211.0.1"),
            patch("campus_guard.system.tcp_check", return_value=True),
        ):
            ok, msg, extracted = auto_detect_portal_config()
            self.assertTrue(ok)
            self.assertIn("延安大学", msg)
            self.assertEqual(extracted.get("university_id"), "yau")
            self.assertEqual(extracted.get("auth_protocol"), "drcom")
            self.assertEqual(extracted.get("campus_auth_url"), "http://10.200.84.3:801/eportal/portal/login")


    def test_yau_new_campus_ip_recognition(self):
        """验证延安大学新校区 172.30.x.x IP 网段可精准反推归属高校。"""
        from campus_guard.universities import get_university_manager

        mgr = get_university_manager()
        prof = mgr.infer_by_ssid_and_ip("未知", "172.30.212.26")
        self.assertIsNotNone(prof)
        self.assertEqual(prof.id, "yau")
        self.assertIn("延安大学", prof.name)

    def test_try_reconnect_forces_wifi_refresh_on_gateway_unreachable(self):
        """验证在网络离线且网关不可达（网卡假死）时，自愈重连强制触发 Wi-Fi 重连刷新链路。"""
        from campus_guard.battery import BatteryTracker
        from campus_guard.models import ConnectivitySnapshot, ConnectivityState
        from campus_guard.network import NetworkMonitor

        tracker = BatteryTracker()
        monitor = NetworkMonitor(lambda msg: None, tracker)
        monitor.retry_count = 1  # 已有连续失败记录

        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.GATEWAY_DOWN,
            wifi_ok=True,
            gateway_ok=False,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (85%)",
            clash_tun=False,
            reason="校园网网关不可达",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = offline_snap

        with (
            patch("campus_guard.network.is_mobile_hotspot_active", return_value=False),
            patch("campus_guard.network.reconnect_wifi") as mock_reconn,
            patch("campus_guard.network.campus_login", return_value=(True, "认证成功")),
            patch.object(monitor, "probe_connectivity", return_value=offline_snap),
        ):
            monitor._try_reconnect()
            # 确认调用了 reconnect_wifi 且 force=True
            self.assertTrue(mock_reconn.called)
            _args, kwargs = mock_reconn.call_args
            self.assertTrue(kwargs.get("force", False))

    def test_bot_boost_command_registered_and_executable(self):
        """验证 Telegram Bot 注册了 /boost 与 /sniff 指令且 _cmd_boost 正常执行。"""
        import asyncio
        from campus_guard.telegram_bot import TelegramBot, bot_command_specs

        specs = dict(bot_command_specs())
        self.assertIn("boost", specs)

        bot = TelegramBot(None, None, Mock())
        mock_update = Mock()
        mock_update.effective_user.id = 123456789
        mock_update.message.reply_text = Mock(return_value=asyncio.Future())
        mock_update.message.reply_text.return_value.set_result(None)

        with (
            patch.object(bot, "_is_authorized", return_value=True),
            patch("campus_guard.auth.auto_detect_portal_config", return_value=(True, "成功", {"university_name": "延安大学", "auth_protocol": "drcom"})),
            patch("campus_guard.auth.campus_login", return_value=(True, "登录成功")),
            patch("campus_guard.system.check_campus_gateway", return_value=True),
            patch("campus_guard.system.check_internet", return_value=True),
            patch("campus_guard.system.get_wifi_info", return_value="YADX-STU (90%)"),
            patch("campus_guard.system.get_local_ip", return_value="10.211.0.100"),
        ):
            asyncio.run(bot._cmd_boost(mock_update, Mock()))
            self.assertTrue(mock_update.message.reply_text.called)
            # 校验回复中包含自愈完成与延安大学
            calls = [c[0][0] for c in mock_update.message.reply_text.call_args_list]
            self.assertTrue(any("延安大学" in c for c in calls))

    def test_reconnect_wifi_force_parameter(self):
        """验证 reconnect_wifi 在 force=True 时绕过短路直接执行系统无线连接。"""
        from campus_guard.system import reconnect_wifi

        with (
            patch("campus_guard.system.get_wifi_info", return_value="YADX-STU (85%)"),
            patch("campus_guard.system.get_local_ip", return_value="10.211.0.100"),
            patch("campus_guard.system.get_saved_wifi_profiles", return_value=["YADX-STU", "Home"]),
            patch("campus_guard.system.is_wifi_link_up", return_value=False),
            patch("time.sleep"),
            patch("subprocess.run") as mock_run,
        ):
            mock_proc = Mock()
            mock_proc.returncode = 0
            mock_proc.stdout = b"Connection request was completed successfully."
            mock_proc.stderr = b""
            mock_run.return_value = mock_proc

            # force=False 时应短路
            res_no_force = reconnect_wifi("YADX-STU", force=False)
            self.assertTrue(res_no_force)
            self.assertFalse(mock_run.called)

            # force=True 时应真正执行 subprocess netsh connect
            res_forced = reconnect_wifi("YADX-STU", force=True)
            self.assertTrue(res_forced)
            self.assertTrue(mock_run.called)

    def test_probe_and_handle_initial_offline_triggers_reconnect_without_deadlock(self):
        """验证初始离线状态下 _run_probe_and_handle 不会自死锁，并能完整触发 Wi-Fi 重连与认证。"""
        import threading
        from campus_guard.battery import BatteryTracker
        from campus_guard.models import ConnectivitySnapshot, ConnectivityState
        from campus_guard.network import NetworkMonitor

        notifications = []
        monitor = NetworkMonitor(notifications.append, BatteryTracker())
        monitor._is_probing = True

        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.WIFI_DOWN,
            wifi_ok=False,
            gateway_ok=False,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="未知",
            wifi_info="未连接",
            clash_tun=False,
            reason="WiFi 链路断开",
            is_campus_network=True,
            active_interface="未知网卡",
        )
        online_snap = ConnectivitySnapshot(
            state=ConnectivityState.ONLINE,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=True,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="网络在线 (校园网)",
            is_campus_network=True,
            active_interface="WLAN",
        )

        reconnect_done = threading.Event()

        def fake_login():
            reconnect_done.set()
            return True, "认证成功"

        with (
            patch.object(monitor, "probe_connectivity", side_effect=[offline_snap, offline_snap, online_snap]),
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_reconn,
            patch("campus_guard.network.campus_login", side_effect=fake_login) as mock_login,
            patch.object(monitor, "_wait", return_value=False),
        ):
            t = threading.Thread(target=monitor._run_probe_and_handle, daemon=True)
            t.start()
            t.join(timeout=3.0)
            self.assertFalse(t.is_alive(), "检测到 _run_probe_and_handle 发生线程死锁！")
            self.assertFalse(monitor._is_probing)
            self.assertTrue(reconnect_done.wait(timeout=3.0), "未触发异步重连认证流程！")
            mock_reconn.assert_called()
            mock_login.assert_called()

    def test_probe_and_handle_online_to_offline_and_retry_without_deadlock(self):
        """验证在线→断网边缘触发以及冷却后持续离线周期调度均不死锁，且最终能恢复在线。"""
        import threading
        from campus_guard.battery import BatteryTracker
        from campus_guard.models import ConnectivitySnapshot, ConnectivityState
        from campus_guard.network import NetworkMonitor

        monitor = NetworkMonitor(lambda _msg: None, BatteryTracker())
        monitor.is_online = True

        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.GATEWAY_DOWN,
            wifi_ok=True,
            gateway_ok=False,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (88%)",
            clash_tun=False,
            reason="校园网网关不可达",
            is_campus_network=True,
            active_interface="WLAN",
        )
        online_snap = ConnectivitySnapshot(
            state=ConnectivityState.ONLINE,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=True,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="网络在线 (校园网)",
            is_campus_network=True,
            active_interface="WLAN",
        )

        # 第一次边缘触发：先让重连线程同步占位完成（模拟首次重连仍未成功）
        with (
            patch.object(monitor, "probe_connectivity", return_value=offline_snap),
            patch.object(monitor, "_trigger_reconnect") as mock_trig1,
        ):
            monitor._is_probing = True
            t1 = threading.Thread(target=monitor._run_probe_and_handle, daemon=True)
            t1.start()
            t1.join(timeout=3.0)
            self.assertFalse(t1.is_alive())
            self.assertFalse(monitor.is_online)
            self.assertFalse(monitor._is_probing)
            mock_trig1.assert_called_once()

        # 第二次持续离线冷却到期：再次自动调度自愈重连，并恢复在线
        monitor._reconnecting = False
        monitor._last_reconnect_attempt = 0.0
        with (
            patch.object(monitor, "probe_connectivity", side_effect=[offline_snap, online_snap]),
            patch.object(monitor, "_trigger_reconnect") as mock_trig2,
        ):
            monitor._is_probing = True
            t2 = threading.Thread(target=monitor._run_probe_and_handle, daemon=True)
            t2.start()
            t2.join(timeout=3.0)
            self.assertFalse(t2.is_alive())
            self.assertFalse(monitor._is_probing)
            mock_trig2.assert_called_once()

            monitor._is_probing = True
            t3 = threading.Thread(target=monitor._run_probe_and_handle, daemon=True)
            t3.start()
            t3.join(timeout=3.0)
            self.assertTrue(monitor.is_online)

    def test_get_local_mac_does_not_cache_fallback_bluetooth_mac(self):
        """验证断网回退的蓝牙 MAC 不会永久污染 _cached_mac，连上 WLAN 后能拿到真实 MAC。"""
        from campus_guard import system as sys_mod

        old_cache = sys_mod._cached_mac
        try:
            sys_mod._cached_mac = None
            with patch(
                "campus_guard.system.get_primary_interface_info",
                side_effect=[
                    ("未知网卡", "未知", "aa11bb22cc44"),
                    ("WLAN", "10.211.0.100", "aa11bb22cc33"),
                ],
            ):
                mac_offline = sys_mod.get_local_mac()
                self.assertIsNone(sys_mod._cached_mac)
                self.assertEqual(len(mac_offline), 12)

                mac_online = sys_mod.get_local_mac()
                self.assertEqual(mac_online, "aa11bb22cc33")
                self.assertEqual(sys_mod._cached_mac, "aa11bb22cc33")
        finally:
            sys_mod._cached_mac = old_cache

    def test_reconnect_wifi_returns_false_and_tries_next_ssid_on_no_ip(self):
        """验证第一个 SSID 未获取到有效 IP 时不会假返回 True，而是继续尝试下一个；全失败返回 False。"""
        from campus_guard.system import reconnect_wifi

        mock_proc = Mock()
        mock_proc.returncode = 0
        mock_proc.stdout = b"Connection request was completed successfully."
        mock_proc.stderr = b""

        # 前 24 次检查（第一个 SSID 超时 12s）无有效 IP，第 25 次（第二个 SSID）获取到有效 IP
        ip_seq = ["未知"] * 24 + ["10.211.0.100"]
        with (
            patch("campus_guard.system.get_config_dict", return_value={"campus_wifi_ssid": "YADX-TEA", "campus_wifi_ssids": ["YADX-STU"]}),
            patch("campus_guard.system.get_saved_wifi_profiles", return_value=["YADX-TEA", "YADX-STU"]),
            patch("campus_guard.system.is_wifi_link_up", return_value=False),
            patch("campus_guard.system.get_local_ip", side_effect=ip_seq),
            patch("time.sleep"),
            patch("subprocess.run", return_value=mock_proc) as mock_run,
        ):
            ok = reconnect_wifi(force=True)
            self.assertTrue(ok)
            self.assertEqual(mock_run.call_count, 2)
            self.assertIn("name=YADX-TEA", mock_run.call_args_list[0][0][0])
            self.assertIn("name=YADX-STU", mock_run.call_args_list[1][0][0])

        # 所有候选均拿不到有效 IP 时，应返回 False
        with (
            patch("campus_guard.system.get_config_dict", return_value={"campus_wifi_ssid": "YADX-STU", "campus_wifi_ssids": []}),
            patch("campus_guard.system.get_saved_wifi_profiles", return_value=["YADX-STU"]),
            patch("campus_guard.system.is_wifi_link_up", return_value=False),
            patch("campus_guard.system.get_local_ip", return_value="未知"),
            patch("time.sleep"),
            patch("subprocess.run", return_value=mock_proc),
        ):
            self.assertFalse(reconnect_wifi(force=True))

    def test_wifi_signature_prevents_polling_after_ttl_when_unchanged(self):
        """验证即使超过 120s TTL，只要 WLAN 状态与 IP 签名未变，就不再调外部进程（彻底消除定位闪烁）。"""
        import campus_guard.system as sys_mod

        old_cache = sys_mod._wlan_cache
        old_sig = sys_mod._wlan_sig_cache
        try:
            sys_mod._wlan_cache = (0.0, "未知", -1)
            sys_mod._wlan_sig_cache = None

            mock_stats = {"WLAN": SimpleNamespace(isup=True)}
            sig_seq = [
                (True, "WLAN", "10.211.0.101"),
                (True, "WLAN", "10.211.0.101"),  # 签名未变
                (True, "WLAN", "10.211.0.102"),  # IP 发生改变，自动刷新
            ]
            proc1 = SimpleNamespace(returncode=0, stdout=b"YADX-STU 6\r\n", stderr=b"")
            proc2 = SimpleNamespace(returncode=0, stdout=b"Home_5G\r\n", stderr=b"")

            with (
                patch("campus_guard.system._get_wlan_signature", side_effect=sig_seq),
                patch("campus_guard.system.sys.platform", "win32"),
                patch("campus_guard.system.get_config_dict", return_value={"campus_wifi_ssid": "YADX-STU"}),
                patch("campus_guard.system.subprocess.run", side_effect=[proc1, proc2]) as mock_run,
            ):
                info1 = sys_mod.get_wifi_info(force=False)
                self.assertIn("YADX-STU", info1)
                self.assertNotIn("6", info1)
                self.assertEqual(mock_run.call_count, 1)

                # 模拟时间过去 1 小时（远超 120s），但签名未变 -> 不得再次触发查询
                sys_mod._wlan_cache = (1.0, info1, 100)
                info2 = sys_mod.get_wifi_info(force=False)
                self.assertEqual(info2, info1)
                self.assertEqual(mock_run.call_count, 1)

                # 签名改变（IP 变更）-> 立即走无定位 NLA 刷新，且命令不是 netsh wlan
                info3 = sys_mod.get_wifi_info(force=False)
                self.assertIn("Home_5G", info3)
                self.assertEqual(mock_run.call_count, 2)
                for call_item in mock_run.call_args_list:
                    cmd_list = call_item[0][0]
                    self.assertNotEqual(cmd_list[0], "netsh")
        finally:
            sys_mod._wlan_cache = old_cache
            sys_mod._wlan_sig_cache = old_sig

    def test_setup_autostart_migrates_legacy_entries(self):
        """验证 setup_autostart 写入新 AutoCampusNet 自启项并清理旧 AnLan / CampusGuard 残留项。"""
        import sys
        import types
        from campus_guard import runtime

        mock_key = MagicMock()
        mock_winreg = types.SimpleNamespace(
            HKEY_CURRENT_USER="HKCU",
            KEY_SET_VALUE=2,
            REG_SZ=1,
            OpenKey=MagicMock(return_value=mock_key),
            SetValueEx=MagicMock(),
            DeleteValue=MagicMock(),
            CloseKey=MagicMock(),
        )
        with (
            patch("campus_guard.runtime.platform.system", return_value="Windows"),
            patch.dict(sys.modules, {"winreg": mock_winreg}),
            patch("campus_guard.runtime.subprocess.run") as mock_subproc,
        ):
            runtime.setup_autostart()
            mock_winreg.SetValueEx.assert_called_once()
            self.assertEqual(mock_winreg.SetValueEx.call_args[0][1], "AutoCampusNet")
            mock_winreg.DeleteValue.assert_any_call(mock_key, "AnLan")
            mock_winreg.DeleteValue.assert_any_call(mock_key, "CampusGuard")
            # 确认调用过清理旧计划任务
            schtasks_cmds = [c[0][0] for c in mock_subproc.call_args_list]
            self.assertTrue(any("/delete" in cmd and "AnLan" in cmd for cmd in schtasks_cmds))
            self.assertTrue(any("/delete" in cmd and "CampusGuard" in cmd for cmd in schtasks_cmds))

    def test_build_autostart_command_minimized_flag(self):
        with (
            patch.object(runtime.sys, "executable", r"C:\Apps\AutoCampusNet\AutoCampusNet.exe"),
            patch.object(runtime.sys, "frozen", True, create=True),
        ):
            self.assertEqual(
                runtime.build_autostart_command(minimized=False),
                r'"C:\Apps\AutoCampusNet\AutoCampusNet.exe"',
            )
            self.assertEqual(
                runtime.build_autostart_command(minimized=True),
                r'"C:\Apps\AutoCampusNet\AutoCampusNet.exe" --minimized',
            )

    def test_setup_autostart_appends_minimized_when_enabled(self):
        import sys
        import types
        from campus_guard import runtime

        mock_key = MagicMock()
        mock_winreg = types.SimpleNamespace(
            HKEY_CURRENT_USER="HKCU",
            KEY_SET_VALUE=2,
            REG_SZ=1,
            OpenKey=MagicMock(return_value=mock_key),
            SetValueEx=MagicMock(),
            DeleteValue=MagicMock(),
            CloseKey=MagicMock(),
        )
        with (
            patch("campus_guard.runtime.platform.system", return_value="Windows"),
            patch("campus_guard.runtime.get_config_dict", return_value={"autostart": True, "start_minimized_on_boot": True}),
            patch.dict(sys.modules, {"winreg": mock_winreg}),
            patch("campus_guard.runtime.subprocess.run"),
        ):
            runtime.setup_autostart()
            cmd_written = mock_winreg.SetValueEx.call_args[0][4]
            self.assertTrue(cmd_written.endswith("--minimized"))

    def test_version_consistency_across_manifests(self):
        """验证 APP_VERSION 与 pyproject.toml、frontend/package.json 保持完全同步。"""
        import json
        import re
        from pathlib import Path
        from campus_guard.version import APP_VERSION

        root = Path(__file__).resolve().parents[1]
        pyproject_text = (root / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject_text)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), APP_VERSION)

        pkg_json = json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg_json.get("version"), APP_VERSION)

    def test_telegram_bot_parse_user_id_and_ensure_started_skips_empty(self):
        from campus_guard.telegram_bot import TelegramBot, _parse_user_id

        self.assertEqual(_parse_user_id(""), 0)
        self.assertEqual(_parse_user_id(" 987654 "), 987654)
        self.assertEqual(_parse_user_id("invalid"), 0)
        self.assertEqual(_parse_user_id(True), 0)

        bot = TelegramBot(None, None, BatteryTracker())
        self.assertFalse(bot.is_ready)
        with patch.object(bot, "_config", return_value={"telegram_bot_token": "", "telegram_user_id": 0}):
            self.assertFalse(bot.ensure_started_in_background())

    def test_ensure_frozen_ssl_compat_recovers_from_missing_ca_file(self):
        """验证 ensure_frozen_ssl_compat 在缺少相对路径 CA 文件时能安全回退并创建 SSLContext。"""
        import ssl
        from campus_guard import runtime

        orig_new = ssl.SSLContext.__new__

        def failing_new(cls, protocol=None, *args, **kwargs):
            raise FileNotFoundError("missing relative ca file")

        try:
            ssl.SSLContext.__new__ = failing_new
            runtime.ensure_frozen_ssl_compat()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.assertIsInstance(ctx, ssl.SSLContext)
        finally:
            ssl.SSLContext.__new__ = orig_new

    def test_primary_interface_ignores_windows_hotspot_virtual_adapter(self):
        """验证 get_primary_interface_info 与 get_local_ip 会忽略 Windows 移动热点虚拟网卡 (192.168.137.1)。"""
        import socket
        import types
        from campus_guard import system as sys_mod

        hotspot_stats = types.SimpleNamespace(isup=True)
        wlan_down_stats = types.SimpleNamespace(isup=False)
        wlan_up_stats = types.SimpleNamespace(isup=True)
        addr_hotspot = [types.SimpleNamespace(family=socket.AF_INET, address="192.168.137.1")]
        addr_wlan = [types.SimpleNamespace(family=socket.AF_INET, address="10.211.0.100")]

        # 场景1: WLAN 断开且移动热点 '本地连接* 2' 在线 -> 不应返回热点 IP
        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value={"本地连接* 2": hotspot_stats, "WLAN": wlan_down_stats}),
            patch("campus_guard.system.psutil.net_if_addrs", return_value={"本地连接* 2": addr_hotspot, "WLAN": []}),
            patch("campus_guard.system.is_wifi_link_up", return_value=False),
            patch("campus_guard.system.socket.socket", side_effect=OSError("offline")),
        ):
            name, ip, _mac = sys_mod.get_primary_interface_info()
            self.assertNotEqual(name, "本地连接* 2")
            self.assertNotEqual(ip, "192.168.137.1")
            self.assertEqual(sys_mod.get_local_ip(), "未知")

        # 场景2: WLAN 恢复拿到校园 IP 后，即使热点仍在也优先并返回 WLAN
        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value={"本地连接* 2": hotspot_stats, "WLAN": wlan_up_stats}),
            patch("campus_guard.system.psutil.net_if_addrs", return_value={"本地连接* 2": addr_hotspot, "WLAN": addr_wlan}),
        ):
            name, ip, _mac = sys_mod.get_primary_interface_info()
            self.assertEqual(name, "WLAN")
            self.assertEqual(ip, "10.211.0.100")

    def test_check_internet_rejects_captive_portal_redirect_and_fake_200(self):
        """验证未认证校园网劫持 302 跳转或返回伪 200 登录页时，check_internet 严格返回 False。"""
        from campus_guard import system as sys_mod

        class FakeSession:
            def __init__(self):
                self.trust_env = True

            def get(self, url, allow_redirects=False, timeout=1.5):
                resp = MagicMock()
                if "generate_204" in url:
                    resp.status_code = 302
                    resp.text = ""
                else:
                    resp.status_code = 200
                    resp.text = "<html><title>Dr.COM Portal Login</title></html>"
                return resp

            def head(self, url, allow_redirects=False, verify=True, timeout=1.5):
                raise OSError("TLS handshake failed on captive portal")

        with patch("campus_guard.system.requests.Session", side_effect=FakeSession):
            self.assertFalse(sys_mod.check_internet())

    def test_check_internet_accepts_strict_204_probe(self):
        """验证标准 204 探针无重定向直接返回 204 时，check_internet 判定外网畅通。"""
        from campus_guard import system as sys_mod

        class OnlineSession:
            def __init__(self):
                self.trust_env = True

            def get(self, url, allow_redirects=False, timeout=1.5):
                resp = MagicMock()
                if "generate_204" in url:
                    resp.status_code = 204
                    resp.text = ""
                else:
                    resp.status_code = 200
                    resp.text = "Microsoft Connect Test"
                return resp

        with patch("campus_guard.system.requests.Session", side_effect=OnlineSession):
            self.assertTrue(sys_mod.check_internet())

    def test_ping_check_uses_create_no_window_on_windows(self):
        from campus_guard import system as sys_mod

        fake_proc = SimpleNamespace(returncode=0)
        with (
            patch.object(sys_mod.sys, "platform", "win32"),
            patch("campus_guard.system.subprocess.run", return_value=fake_proc) as mock_run,
        ):
            self.assertTrue(sys_mod.ping_check("10.200.84.3", timeout_ms=500))

        mock_run.assert_called_once()
        kwargs = mock_run.call_args.kwargs
        expected_flag = getattr(sys_mod.subprocess, "CREATE_NO_WINDOW", 0x08000000)
        self.assertEqual(kwargs.get("creationflags"), expected_flag)

    def test_try_reconnect_forces_wifi_refresh_on_first_gateway_unreachable(self):
        """验证即使在首次掉线 (retry_count=0)，只要网关不可达也立即刷新假死 Wi-Fi。"""
        from campus_guard.battery import BatteryTracker
        from campus_guard.models import ConnectivitySnapshot, ConnectivityState
        from campus_guard.network import NetworkMonitor

        monitor = NetworkMonitor(lambda msg: None, BatteryTracker())
        monitor.retry_count = 0
        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.GATEWAY_DOWN,
            wifi_ok=True,
            gateway_ok=False,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (85%)",
            clash_tun=False,
            reason="校园网网关不可达",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = offline_snap

        with (
            patch("campus_guard.network.is_mobile_hotspot_active", return_value=False),
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_reconn,
            patch("campus_guard.network.campus_login", return_value=(True, "认证成功")),
            patch.object(monitor, "probe_connectivity", return_value=offline_snap),
        ):
            monitor._try_reconnect()
            mock_reconn.assert_called_once()
            self.assertTrue(mock_reconn.call_args.kwargs.get("force", False))

    def test_non_retryable_auth_error_stops_burst_and_backs_off(self):
        """验证欠费停机/密码错误等不可自愈拒绝时：单轮不重试 3 次、进入 60s+ 退避且通知降频附带原因。"""
        import time
        from campus_guard.auth import is_non_retryable_auth_error
        from campus_guard.battery import BatteryTracker
        from campus_guard.models import ConnectivitySnapshot, ConnectivityState
        from campus_guard.network import NetworkMonitor

        self.assertTrue(is_non_retryable_auth_error("您的账号已停机，造成停机的可能原因：\n  1、用户欠费停机"))
        self.assertTrue(is_non_retryable_auth_error("密码错误 (512)"))
        self.assertFalse(is_non_retryable_auth_error("连接延安大学认证网关服务器超时，请检查校园 Wi-Fi 信号"))

        notifications = []
        monitor = NetworkMonitor(notifications.append, BatteryTracker())
        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.INTERNET_DOWN,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.208.251",
            wifi_info="YADX-STU (已连接)",
            clash_tun=False,
            reason="直连外网不通，可能需要重新认证校园网",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = offline_snap
        stop_msg = "您的账号已停机，造成停机的可能原因：\n  1、用户欠费停机"

        with (
            patch("campus_guard.network.campus_login", return_value=(False, stop_msg)) as mock_login,
            patch.object(monitor, "probe_connectivity", return_value=offline_snap),
            patch.object(monitor, "_wait", return_value=False),
        ):
            monitor._try_reconnect()
            self.assertEqual(mock_login.call_count, 1)
            self.assertTrue(monitor._non_retryable_error)
            self.assertEqual(monitor._non_retryable_streak, 1)
            self.assertEqual(len(notifications), 1)
            self.assertIn("您的账号已停机", notifications[0])

            # 第 2 轮仍为相同停机错误：单轮仍只试 1 次，且不重复推送轰炸
            monitor._try_reconnect()
            self.assertEqual(mock_login.call_count, 2)
            self.assertEqual(monitor._non_retryable_streak, 2)
            self.assertEqual(len(notifications), 1)

        # 验证处于 60s/120s 退避冷却中：30 秒后掉线探针不会再次调度重连
        monitor.is_online = False
        monitor._reconnecting = False
        monitor._last_reconnect_attempt = time.time() - 30
        with (
            patch.object(monitor, "probe_connectivity", return_value=offline_snap),
            patch.object(monitor, "_trigger_reconnect") as mock_trig,
        ):
            monitor._run_probe_and_handle()
            mock_trig.assert_not_called()

        # 调用 reset_backoff() 后立即解除退避
        monitor.reset_backoff()
        self.assertFalse(monitor._non_retryable_error)
        self.assertEqual(monitor._non_retryable_streak, 0)

    def test_proxy_launch_triggers_once_even_under_probe_and_reconnect_race(self):
        """验证主循环探测与重连线程并发判定在线时，同一会话严格只执行一次代理联动。"""
        import threading
        from campus_guard.battery import BatteryTracker
        from campus_guard.models import ConnectivitySnapshot, ConnectivityState
        from campus_guard.network import NetworkMonitor

        monitor = NetworkMonitor(lambda _msg: None, BatteryTracker())
        monitor.is_online = False
        online_snap = ConnectivitySnapshot(
            state=ConnectivityState.ONLINE,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=True,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (已连接)",
            clash_tun=False,
            reason="网络在线 (校园网)",
            is_campus_network=True,
            active_interface="WLAN",
        )
        offline_snap = ConnectivitySnapshot(
            state=ConnectivityState.INTERNET_DOWN,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.0.100",
            wifi_info="YADX-STU (已连接)",
            clash_tun=False,
            reason="直连外网不通",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = offline_snap

        launch_called = threading.Event()

        def fake_launch(_cfg):
            launch_called.set()
            return True, "代理运行中且系统代理已处于开启状态 (127.0.0.1:7897)"

        with (
            patch("campus_guard.network.get_config_dict", return_value={"auto_start_proxy": True, "campus_account": "u"}),
            patch("campus_guard.network.launch_proxy_and_enable", side_effect=fake_launch) as mock_launch,
            patch("campus_guard.network.campus_login", return_value=(True, "认证成功")),
            patch("campus_guard.network.trigger_bot_health_check"),
            patch.object(monitor, "_wait", return_value=False),
        ):
            # 1. 主循环抢先探测到在线并触发代理联动
            with patch.object(monitor, "probe_connectivity", return_value=online_snap):
                monitor._run_probe_and_handle()
            self.assertTrue(launch_called.wait(timeout=2.0))

            # 2. 重连线程随后完成认证并验证在线 -> 不得清零标记重复触发第二次代理联动
            with patch.object(monitor, "probe_connectivity", side_effect=[offline_snap, online_snap]):
                monitor._try_reconnect()

            self.assertEqual(mock_launch.call_count, 1)

    def test_check_internet_short_circuits_on_captive_redirect_without_baidu_fallback(self):
        """验证 Captive 204 探针明确收到 302 门户劫持时直接短路返回 False，不额外请求百度 HTTPS。"""
        from campus_guard import system as sys_mod

        head_calls = []

        class CaptiveSession:
            def __init__(self):
                self.trust_env = True

            def get(self, url, allow_redirects=False, timeout=1.5):
                resp = MagicMock()
                resp.status_code = 302
                resp.text = ""
                return resp

            def head(self, url, allow_redirects=False, verify=True, timeout=1.5):
                head_calls.append(url)
                resp = MagicMock()
                resp.status_code = 200
                return resp

        with patch("campus_guard.system.requests.Session", side_effect=CaptiveSession):
            self.assertFalse(sys_mod.check_internet())
            self.assertEqual(head_calls, [])

    def test_transient_wifi_identifying_not_pinned_in_signature_cache(self):
        """验证 NLA 返回『正在识别...』时不锁死永久签名缓存，优先显示最近重连 SSID 并在后续自动刷新。"""
        import time
        import campus_guard.system as sys_mod

        old_cache = sys_mod._wlan_cache
        old_sig = sys_mod._wlan_sig_cache
        old_last = sys_mod._last_connected_wifi
        try:
            sys_mod._wlan_cache = (0.0, "未知", -1)
            sys_mod._wlan_sig_cache = None
            sys_mod._last_connected_wifi = (time.time(), "YADX-STU")

            proc_identifying = SimpleNamespace(returncode=0, stdout="正在识别...\r\n".encode("gbk"), stderr=b"")
            proc_real = SimpleNamespace(returncode=0, stdout=b"YADX-STU\r\n", stderr=b"")

            with (
                patch("campus_guard.system._get_wlan_signature", return_value=(True, "WLAN", "10.211.0.105")),
                patch("campus_guard.system.sys.platform", "win32"),
                patch("campus_guard.system.subprocess.run", side_effect=[proc_identifying, proc_real]) as mock_run,
            ):
                info1 = sys_mod.get_wifi_info(force=False)
                self.assertEqual(info1, "YADX-STU (已连接)")
                # 过渡态绝不锁定永久签名缓存
                self.assertIsNone(sys_mod._wlan_sig_cache)
                self.assertEqual(mock_run.call_count, 1)

                # 模拟 2 秒短缓存过期后再次查询 -> 自动重检并锁入真实 NLA 名称
                sys_mod._wlan_cache = (time.time() - sys_mod.WLAN_CACHE_TTL - 1.0, info1, 100)
                info2 = sys_mod.get_wifi_info(force=False)
                self.assertEqual(info2, "YADX-STU (已连接)")
                self.assertEqual(sys_mod._wlan_sig_cache, (True, "10.211.0.105"))
                self.assertEqual(mock_run.call_count, 2)
        finally:
            sys_mod._wlan_cache = old_cache
            sys_mod._wlan_sig_cache = old_sig
            sys_mod._last_connected_wifi = old_last

    def test_telegram_bot_init_waits_and_recovers_after_prolonged_outage(self):
        """验证断网期间 Bot 初始化等待且不放弃，网络恢复后立即被唤醒完成启动。"""
        import asyncio
        from unittest.mock import AsyncMock
        from campus_guard.bot_health import trigger_bot_health_check
        from campus_guard.telegram_bot import TelegramBot

        mock_network = SimpleNamespace(is_online=False)
        bot = TelegramBot(None, mock_network, BatteryTracker())
        bot._init_retry_min_delay = 0.0

        init_attempts = {"count": 0}

        def build_fake_app():
            app = MagicMock()
            app.running = False
            app.updater.running = False

            async def fake_init():
                init_attempts["count"] += 1
                if init_attempts["count"] <= 2:
                    raise OSError("temporary connect error")

            app.initialize = AsyncMock(side_effect=fake_init)
            app.start = AsyncMock()
            app.stop = AsyncMock()
            app.shutdown = AsyncMock()
            app.updater.start_polling = AsyncMock()
            app.updater.stop = AsyncMock()
            app.bot.set_my_commands = AsyncMock()
            return app

        async def run_case():
            async def wake_and_stop():
                # 1. 断网期间确认未发起无效初始化
                await asyncio.sleep(0.15)
                self.assertEqual(init_attempts["count"], 0)
                # 2. 模拟网络恢复并唤醒
                mock_network.is_online = True
                trigger_bot_health_check(network_restored=True)
                # 等待重试并成功就绪
                for _ in range(40):
                    if bot._ready:
                        break
                    trigger_bot_health_check(network_restored=True)
                    await asyncio.sleep(0.05)
                self.assertTrue(bot._ready)
                self.assertEqual(init_attempts["count"], 3)
                bot._stop_requested = True
                bot._wake_event.set()

            with (
                patch("campus_guard.bot_health._WAKE_DEBOUNCE_SECONDS", 0.0),
                patch.object(bot, "_config", return_value={"telegram_bot_token": "tok", "telegram_user_id": 12345}),
                patch.object(bot, "_build_app", side_effect=build_fake_app),
                patch.object(bot, "_register_handlers"),
                patch.object(bot, "_schedule_daily_report"),
                patch.object(bot, "_schedule_weekly_report"),
            ):
                await asyncio.gather(bot.start(), wake_and_stop())

        asyncio.run(run_case())

    def test_telegram_bot_force_wake_bypasses_restart_cooldown(self):
        """验证网络恢复唤醒 (force_wake=True) 在满足 5s 防抖后可打破 120s 冷却立即重拉 polling。"""
        import asyncio
        import time
        from unittest.mock import AsyncMock
        from campus_guard.telegram_bot import TelegramBot

        bot = TelegramBot(None, SimpleNamespace(is_online=True), BatteryTracker())
        mock_app = MagicMock()
        mock_app.updater.running = False
        mock_app.updater.stop = AsyncMock()
        mock_app.updater.start_polling = AsyncMock()
        bot.app = mock_app
        bot._ready = True
        bot._last_restart_attempt = time.time() - 10.0  # 小于 120s 冷却，大于 5s 防抖

        # 常规健康检查：仍在 120s 冷却期内，不拉起
        asyncio.run(bot._health_check(force_wake=False))
        mock_app.updater.start_polling.assert_not_called()

        # 网络恢复唤醒：立即打破 120s 冷却拉起 polling
        asyncio.run(bot._health_check(force_wake=True))
        mock_app.updater.start_polling.assert_awaited_once()

    def test_telegram_queue_log_single_line_and_deduplicates_failure_notices(self):
        """验证排队日志单行输出无换行碎片，且连续重复的校园网重连失败通知自动折叠。"""
        from campus_guard.telegram_bot import TelegramBot

        bot = TelegramBot(None, None, BatteryTracker())

        with patch("campus_guard.telegram_bot.log") as mock_log:
            bot.send_notification("⚠️ 网络连接断开：WiFi 链路断开\n网卡: 未知网卡\nWiFi: 未连接\n" + "X" * 90)
            mock_log.info.assert_called_once()
            preview = mock_log.info.call_args[0][1]
            self.assertNotIn("\n", preview)
            self.assertLessEqual(len(preview), 80)

        bot._message_queue.clear()
        bot.send_notification("❌ 校园网重连失败\n已连续失败 1 次\n原因: 欠费停机")
        bot.send_notification("❌ 校园网重连失败\n已连续失败 2 次\n原因: 欠费停机")
        bot.send_notification("❌ 校园网重连失败\n已连续失败 3 次\n原因: 欠费停机")
        self.assertEqual(len(bot._message_queue), 1)
        self.assertIn("已连续失败 3 次", bot._message_queue[0])

    def test_is_clash_tun_active_detects_mihomo_and_ignores_tailscale(self):
        from campus_guard.system import is_clash_tun_active
        import socket

        fake_stats = {
            "Tailscale": SimpleNamespace(isup=True),
            "WLAN": SimpleNamespace(isup=True),
            "本地连接": SimpleNamespace(isup=True),
        }
        fake_addrs = {
            "Tailscale": [SimpleNamespace(family=socket.AF_INET, address="100.114.33.118")],
            "WLAN": [SimpleNamespace(family=socket.AF_INET, address="10.211.244.29")],
            "本地连接": [SimpleNamespace(family=socket.AF_INET, address="198.18.0.1")],
        }
        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value=fake_stats),
            patch("campus_guard.system.psutil.net_if_addrs", return_value=fake_addrs),
        ):
            self.assertTrue(is_clash_tun_active())

        fake_addrs_no_tun = {
            "Tailscale": [SimpleNamespace(family=socket.AF_INET, address="100.114.33.118")],
            "WLAN": [SimpleNamespace(family=socket.AF_INET, address="10.211.244.29")],
            "本地连接": [],
        }
        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value=fake_stats),
            patch("campus_guard.system.psutil.net_if_addrs", return_value=fake_addrs_no_tun),
        ):
            self.assertFalse(is_clash_tun_active())

    def test_try_reconnect_does_not_force_disconnect_wifi_when_clash_tun_active(self):
        from campus_guard.models import ConnectivitySnapshot

        monitor = NetworkMonitor(lambda _: None, BatteryTracker())
        tun_snap = ConnectivitySnapshot(
            state=ConnectivityState.GATEWAY_DOWN,
            wifi_ok=True,
            gateway_ok=False,
            internet_direct_ok=False,
            internet_proxy_ok=True,
            local_ip="10.211.244.29",
            wifi_info="YADX-STU (已连接)",
            clash_tun=True,
            reason="校园网网关不可达",
            is_campus_network=True,
            active_interface="WLAN",
        )
        online_snap = ConnectivitySnapshot(
            state=ConnectivityState.ONLINE,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=True,
            internet_proxy_ok=True,
            local_ip="10.211.244.29",
            wifi_info="YADX-STU (已连接)",
            clash_tun=True,
            reason="网络在线 (校园网)",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = tun_snap

        with (
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_wifi,
            patch.object(monitor, "probe_connectivity", return_value=online_snap),
            patch.object(monitor, "_wait", return_value=False),
        ):
            monitor._try_reconnect()

        mock_wifi.assert_not_called()

    def test_is_mobile_hotspot_active_detects_ics_subnet(self):
        from campus_guard.system import is_mobile_hotspot_active
        import socket

        fake_stats = {
            "本地连接* 2": SimpleNamespace(isup=True),
            "WLAN": SimpleNamespace(isup=True),
        }
        fake_addrs_on = {
            "本地连接* 2": [SimpleNamespace(family=socket.AF_INET, address="192.168.137.1")],
            "WLAN": [SimpleNamespace(family=socket.AF_INET, address="10.211.244.29")],
        }
        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value=fake_stats),
            patch("campus_guard.system.psutil.net_if_addrs", return_value=fake_addrs_on),
        ):
            self.assertTrue(is_mobile_hotspot_active())

        fake_addrs_off = {
            "本地连接* 2": [],
            "WLAN": [SimpleNamespace(family=socket.AF_INET, address="10.211.244.29")],
        }
        with (
            patch("campus_guard.system.psutil.net_if_stats", return_value=fake_stats),
            patch("campus_guard.system.psutil.net_if_addrs", return_value=fake_addrs_off),
        ):
            self.assertFalse(is_mobile_hotspot_active())

    def test_probe_connectivity_stays_online_when_clash_tun_and_proxy_ok(self):
        """验证开启 Clash TUN 且代理/TUN 外网畅通时，即便校园网关探活受阻也不误判离线。"""
        monitor = NetworkMonitor(lambda _: None, BatteryTracker())
        with (
            patch("campus_guard.network.get_local_ip", return_value="10.211.244.29"),
            patch("campus_guard.network.get_primary_interface_info", return_value=("WLAN", "10.211.244.29", "aa:bb")),
            patch("campus_guard.network.is_wifi_link_up", return_value=True),
            patch("campus_guard.network.get_wifi_info", return_value="YADX-STU (90%)"),
            patch("campus_guard.network.check_campus_gateway", return_value=False),
            patch("campus_guard.network.check_internet", return_value=False),
            patch("campus_guard.network.is_clash_tun_active", return_value=True),
            patch("campus_guard.network.check_proxy_internet", return_value=True),
            patch("campus_guard.network.detect_is_campus_network", return_value=True),
        ):
            snap = monitor.probe_connectivity()

        self.assertEqual(snap.state, ConnectivityState.ONLINE)
        self.assertTrue(snap.online)
        self.assertTrue(snap.clash_tun)

    def test_try_reconnect_protects_wifi_when_hotspot_active_until_retries_exceeded(self):
        """验证移动热点活跃且有有效 IP 时，前 2 次波动不强断物理 Wi-Fi，连续失败 >= 2 次才兜底强刷。"""
        from campus_guard.models import ConnectivitySnapshot

        monitor = NetworkMonitor(lambda _: None, BatteryTracker())
        hotspot_snap = ConnectivitySnapshot(
            state=ConnectivityState.GATEWAY_DOWN,
            wifi_ok=True,
            gateway_ok=False,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.244.29",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="校园网网关不可达",
            is_campus_network=True,
            active_interface="WLAN",
        )
        online_snap = ConnectivitySnapshot(
            state=ConnectivityState.ONLINE,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=True,
            internet_proxy_ok=True,
            local_ip="10.211.244.29",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="网络在线 (校园网)",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = hotspot_snap

        # 首次波动：保护热点不强断物理 Wi-Fi
        monitor.retry_count = 0
        with (
            patch("campus_guard.network.is_mobile_hotspot_active", return_value=True),
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_wifi,
            patch.object(monitor, "probe_connectivity", return_value=online_snap),
            patch.object(monitor, "_wait", return_value=False),
        ):
            monitor._try_reconnect()
        mock_wifi.assert_not_called()

        # 连续失败 2 次后：允许兜底强刷假死 Wi-Fi
        monitor.last_snapshot = hotspot_snap
        monitor.retry_count = 2
        with (
            patch("campus_guard.network.is_mobile_hotspot_active", return_value=True),
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_wifi2,
            patch.object(monitor, "probe_connectivity", return_value=online_snap),
            patch.object(monitor, "_wait", return_value=False),
        ):
            monitor._try_reconnect()
        mock_wifi2.assert_called_once()
        self.assertTrue(mock_wifi2.call_args.kwargs.get("force", False))

    def test_trigger_bot_health_check_debounces_burst_wakes(self):
        """验证 3 秒防抖窗口内连续触发网络恢复唤醒会被抑制，超过窗口后可再次唤醒。"""
        import threading
        from campus_guard import bot_health

        ev = threading.Event()
        old_ev = bot_health._bot_wake_event
        old_loop = bot_health._bot_loop
        old_fn = bot_health._bot_health_check_fn
        try:
            bot_health.register_bot_wake_event(ev)
            bot_health.register_bot_health_check(None, lambda **_: None)
            bot_health.reset_bot_wake_debounce()

            with (
                patch.object(bot_health, "_WAKE_DEBOUNCE_SECONDS", 3.0),
                patch.object(bot_health.time, "monotonic", side_effect=[100.0, 100.14, 103.5]),
            ):
                bot_health.trigger_bot_health_check(network_restored=True)
                self.assertTrue(ev.is_set())

                ev.clear()
                bot_health.trigger_bot_health_check(network_restored=True)
                self.assertFalse(ev.is_set())

                bot_health.trigger_bot_health_check(network_restored=True)
                self.assertTrue(ev.is_set())
        finally:
            bot_health._bot_wake_event = old_ev
            bot_health._bot_loop = old_loop
            bot_health._bot_health_check_fn = old_fn
            bot_health.reset_bot_wake_debounce()

    def test_telegram_bot_sleep_interruptible_respects_min_delay(self):
        """验证初始化退避等待在 min_delay 期间不会被唤醒事件提前打断，但停止请求可立即退出。"""
        import asyncio
        import time
        from campus_guard.telegram_bot import TelegramBot

        bot = TelegramBot(None, SimpleNamespace(is_online=True), BatteryTracker())

        async def run_case():
            async def wake_early():
                await asyncio.sleep(0.05)
                bot._wake_event.set()

            t0 = time.monotonic()
            res, _ = await asyncio.gather(
                bot._sleep_interruptible(5.0, min_delay=0.25),
                wake_early(),
            )
            elapsed = time.monotonic() - t0
            self.assertTrue(res)
            self.assertGreaterEqual(elapsed, 0.22)

            # 停止请求应立即打断 min_delay
            async def stop_early():
                await asyncio.sleep(0.05)
                bot._stop_requested = True

            t1 = time.monotonic()
            res2, _ = await asyncio.gather(
                bot._sleep_interruptible(5.0, min_delay=2.0),
                stop_early(),
            )
            elapsed2 = time.monotonic() - t1
            self.assertFalse(res2)
            self.assertLess(elapsed2, 0.8)

        asyncio.run(run_case())

    def test_reconnect_breaks_early_when_gateway_reports_already_online(self):
        """验证网关确认当前设备已在线但外网仍不通时，单轮重连提前跳出不再重复发起 3 次登录。"""
        from campus_guard.network import ConnectivitySnapshot, ConnectivityState, NetworkMonitor

        monitor = NetworkMonitor(lambda *_: None, BatteryTracker())
        down_snap = ConnectivitySnapshot(
            state=ConnectivityState.INTERNET_DOWN,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.244.29",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="已连校园网但外网不通",
            is_campus_network=True,
            active_interface="WLAN",
        )
        monitor.last_snapshot = down_snap

        with (
            patch("campus_guard.network.campus_login", return_value=(True, "网关确认当前设备已处于在线状态（账号: 12345）")) as mock_login,
            patch.object(monitor, "probe_connectivity", return_value=down_snap),
            patch.object(monitor, "_wait", return_value=False),
        ):
            monitor._try_reconnect()

        self.assertEqual(mock_login.call_count, 1)

    def test_reconnect_refreshes_stale_wifi_after_consecutive_gateway_timeouts(self):
        """验证连续 2 次连接认证网关超时后会自动刷新假死 Wi-Fi，但在移动热点活跃时保护不断线。"""
        from campus_guard.network import ConnectivitySnapshot, ConnectivityState, NetworkMonitor

        monitor = NetworkMonitor(lambda *_: None, BatteryTracker())
        down_snap = ConnectivitySnapshot(
            state=ConnectivityState.INTERNET_DOWN,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=False,
            internet_proxy_ok=False,
            local_ip="10.211.201.229",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="已连校园网但外网不通",
            is_campus_network=True,
            active_interface="WLAN",
        )
        online_snap = ConnectivitySnapshot(
            state=ConnectivityState.ONLINE,
            wifi_ok=True,
            gateway_ok=True,
            internet_direct_ok=True,
            internet_proxy_ok=True,
            local_ip="10.211.201.229",
            wifi_info="YADX-STU (90%)",
            clash_tun=False,
            reason="网络在线 (校园网)",
            is_campus_network=True,
            active_interface="WLAN",
        )
        cfg = {
            "campus_wifi_ssid": "YADX-STU",
            "campus_account": "123456",
            "reconnect_max_retries": 3,
            "reconnect_verify_delay_seconds": 0,
            "reconnect_fast_retry_seconds": 0,
        }

        # 场景 1：无移动热点 -> 连续 2 次超时后触发 force=True 刷新 Wi-Fi，第 3 次成功在线
        monitor.last_snapshot = down_snap
        with (
            patch("campus_guard.network.get_config_dict", return_value=cfg),
            patch("campus_guard.network.is_mobile_hotspot_active", return_value=False),
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_wifi,
            patch(
                "campus_guard.network.campus_login",
                side_effect=[
                    (False, "无法连接延安大学认证网关 (10.200.84.3)"),
                    (False, "无法连接延安大学认证网关 (10.200.84.3)"),
                    (True, "认证成功"),
                ],
            ),
            patch.object(monitor, "probe_connectivity", side_effect=[down_snap, online_snap]),
            patch.object(monitor, "_wait", return_value=False),
            patch("campus_guard.auth.auto_detect_portal_config", return_value=(False, "", {})),
        ):
            monitor._try_reconnect()
        mock_wifi.assert_called_once_with(force=True)
        self.assertTrue(monitor.is_online)

        # 场景 2：移动热点活跃 -> 不执行 force 断 Wi-Fi 刷新
        monitor.is_online = False
        monitor.last_snapshot = down_snap
        with (
            patch("campus_guard.network.get_config_dict", return_value=cfg),
            patch("campus_guard.network.is_mobile_hotspot_active", return_value=True),
            patch("campus_guard.network.reconnect_wifi", return_value=True) as mock_wifi_hs,
            patch(
                "campus_guard.network.campus_login",
                side_effect=[
                    (False, "无法连接延安大学认证网关 (10.200.84.3)"),
                    (False, "无法连接延安大学认证网关 (10.200.84.3)"),
                    (True, "认证成功"),
                ],
            ),
            patch.object(monitor, "probe_connectivity", side_effect=[down_snap, online_snap]),
            patch.object(monitor, "_wait", return_value=False),
            patch("campus_guard.auth.auto_detect_portal_config", return_value=(False, "", {})),
        ):
            monitor._try_reconnect()
        mock_wifi_hs.assert_not_called()


if __name__ == "__main__":
    unittest.main()

