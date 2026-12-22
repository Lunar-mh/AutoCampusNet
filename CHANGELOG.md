# 变更日志 (Changelog)

本项目遵循 [Semantic Versioning 2.0.0](https://semver.org/lang/zh-CN/) 语义化版本规范。

---

## [2.4.6] - 2026-12-22

### 修复 (Fixed)
- **Dr.COM 重试日志与已在线消息学号脱敏** (`campus_guard/adapters/drcom.py`)：
  - 新增 `_mask_account()`，对双模账号重试日志及“网关确认已在线”提示中的学号统一打码（如 `,0,11***15` / `11***15`），杜绝导出日志时明文暴露学号。

### 优化 (Changed)
- **自动重连连续网关超时自动刷新假死 Wi-Fi** (`campus_guard/network.py`)：
  - 当自动重连连续 2 次连接认证网关超时时，若未开启 Clash TUN 且未开启 Windows 移动热点，则自动执行一次 `reconnect_wifi(force=True)` 刷新假死无线关联，显著缩短开机首连假死等待时间。
- **回归测试扩充** (`tests/test_adapters.py`、`tests/test_campus_guard.py`)：新增 2 项单元测试，全量单元测试扩充至 **137 项**全部通过。

---

## [2.4.5] - 2026-12-22

### 优化 (Changed)
- **Telegram Bot 唤醒防抖与初始化退避加固** (`campus_guard/bot_health.py`、`telegram_bot.py`)：
  - `trigger_bot_health_check(network_restored=True)` 新增 3 秒防抖窗口，防止开机启动代理瞬间被高频连续唤醒；
  - `_sleep_interruptible()` 新增 `min_delay` 最小退避保护（初始化失败后默认至少冷却 3 秒，同时保留停止请求即时退出），彻底消除毫秒级连续撞两次 `ConnectError` 的日志噪音。
- **校园网网关“已在线”早停重试优化** (`campus_guard/network.py`、`adapters/drcom.py`)：
  - 当 Dr.COM 网关已确认当前设备处于在线状态但直连公网仍不通时，单轮重连立即跳出循环，避免继续发起第 2/3 次无效登录并重复触发 `512`；
  - 顺手移除 `drcom.py` 中重复的一次后置 `_check_already_online()` HTTP 探测。
- **回归测试扩充** (`tests/test_campus_guard.py`)：新增 3 项单元测试，全量单元测试扩充至 **135 项**全部通过。

---

## [2.4.4] - 2026-12-22

### 修复 (Fixed)
- **修复热唤醒控制中心误显示 WinForms `GDI+ Window` 关不掉幽灵弹窗的问题** (`campus_guard/ipc.py`)：
  - 新增 `_is_target_main_window_title()` 精确匹配主窗口标题并排除 `GDI+` 隐藏消息窗口；
  - `focus_pid_window()` 增加 `GW_OWNER` 与 `WS_CAPTION` 过滤，确保不会误将 `.NET WinForms` 内部辅助窗口置前显示。
- **回归测试扩充** (`tests/test_ipc_and_ui_process.py`)：新增 `test_is_target_main_window_title_excludes_gdi_plus_window`，全量单元测试扩充至 132 项全部通过。

---

## [2.4.3] - 2026-12-21

### 优化 (Changed)
- **Clash TUN + Windows 移动热点共存深度加固** (`campus_guard/system.py`、`network.py`)：
  - 新增 `is_mobile_hotspot_active()` 检测本机 Windows 移动热点（ICS `192.168.137.x`）活跃状态；
  - 当移动热点活跃且物理网卡持有有效局域网 IP 时，前 2 次网络波动优先采用软探活/认证恢复，不盲目执行 `netsh wlan disconnect` 强断物理 Wi-Fi 而连带打断移动热点，连续失败 `>= 2` 次确认真假死后再兜底强刷。

### 修复 (Fixed)
- **修复 Clash TUN 代理外网已畅通时仍误判校园网离线的问题** (`campus_guard/network.py`)：
  - `NetworkMonitor.probe_connectivity()` 中当 `clash_tun=True` 且 `internet_proxy_ok=True` 时优先判定为 `ConnectivityState.ONLINE`（`网络在线 (通过代理/TUN)`），彻底消除 TUN 接管路由期间因校园网关探活受阻反复触发离线告警与重连调度。
- **回归测试扩充** (`tests/test_campus_guard.py`)：新增 3 项针对移动热点识别、TUN 代理畅通免误判及热点保护阈值的自动化测试，全量单元测试扩充至 131 项全部通过。

---

## [2.4.2] - 2026-12-17

### 优化 (Changed)
- **Clash TUN 虚拟网卡精准识别（自动排除 Tailscale）** (`campus_guard/system.py`、`network.py`)：
  - 新增 `is_clash_tun_active()` 遍历活跃网卡与 IPv4 地址，识别 `mihomo` / `clash` / `wintun` / `sing-box` 虚拟网卡及 `198.18.x.x` / `198.19.x.x` Fake-IP 网段，同时明确排除 `Tailscale` 虚拟网卡，避免误判。
  - `NetworkMonitor.probe_connectivity()` 综合出口 IP 与活跃 TUN 网卡状态判定 `clash_tun`，显著提升 TUN 场景识别准确度。

### 修复 (Fixed)
- **修复开启 Clash TUN 模式时偶发误断物理 Wi-Fi 的冲突** (`campus_guard/network.py`)：
  - 当物理 Wi-Fi 已连接且持有有效局域网 IP、同时检测到 `clash_tun=True` 时，避免仅因 TUN 接管路由导致瞬时网关探活受阻（`gateway_ok=False`）就触发 `netsh wlan disconnect` 强断物理 Wi-Fi。
- **回归测试扩充** (`tests/test_campus_guard.py`)：新增 2 项针对 Clash TUN 网卡识别（排除 Tailscale）及 TUN 活跃时不强断 Wi-Fi 的单元测试，全量单元测试扩充至 128 项全部通过。

---

## [2.4.1] - 2026-12-09

### 优化 (Changed)
- **独立 UI 子进程冷启动大幅提速** (`campus_guard.pyw`、`campus_guard/__init__.py`、`ui.py`)：
  - 为 `--ui-window` 独立控制中心子进程建立极早快路径，并将 `campus_guard/__init__.py` 与 `ui._SETTINGS_SCHEMA` 改为 PEP 562 按需懒加载，彻底免除 UI 子进程启动时导入 `telegram`、`httpx`、`cryptography`、`requests`、`psutil`、`PIL`、`pystray` 等后台重型依赖，同时跳过重复的 `unblock_motw_files()` 全目录扫描。
- **关窗热缓存 0.05s 秒开 + 3 分钟空闲自动释放内存** (`campus_guard/ipc.py`、`ui.py`)：
  - 新增 UI 子进程轻量本地热控端口 `UIChildControlServer`，收起窗口至托盘后先隐藏保活 3 分钟（期间再次点击托盘 ~0.05s 瞬间唤醒），超过 3 分钟无操作自动销毁 UI 子进程归零释放 ~370 MB WebView2 内存，兼顾极速体验与长期省内存。

### 修复 (Fixed)
- **修复关窗退出 2.5 秒拖尾导致立即重开托盘无响应的问题** (`campus_guard/ipc.py`、`ui.py`)：
  - UI 子进程退出前主动向主守护报备 `ui_exiting` 立即摘除旧句柄，并在 `webview.start()` 结束与日志刷盘后采用 `os._exit(0)` 秒级归还内存，彻底消除 WinForms/WebView2 销毁拖尾；`UIProcessManager.open_or_focus()` 在热唤醒和窗口前置均失败时自动兜底重建子进程。
- **回归测试扩充** (`tests/test_ipc_and_ui_process.py`)：新增热唤醒/退出报备重建测试及 UI 子进程零重型后台库导入守卫，全量单元测试扩充至 126 项全部通过。

---

## [2.4.0] - 2026-12-09

### 新增 (Added)
- **纯托盘轻量守护 + 按需独立 UI 子进程架构** (`campus_guard/ipc.py`、`ui.py`、`runtime.py`、`bridge.py`)：
  - 将后台守护进程与 Edge WebView2 桌面控制中心彻底进程解耦：开机 `--minimized` 或关窗收起至系统托盘时，主守护进程不加载 `.NET CLR` / `pythonnet` / `WebView2`，保持 **0 个 `msedgewebview2.exe` 进程常驻**，实机常驻内存由 ~453 MB 降至 ~81 MB（私有内存由 ~383 MB 降至 ~56 MB，降幅 **>82%**）；
  - 点击托盘「打开控制中心」时按需拉起独立 `--ui-window` 子进程，通过仅限本机 `127.0.0.1` 随机端口 + 一次性环境变量 Token（绕过系统代理）的 JSON-RPC 透明代理全部前端 `pywebview.api` 调用；
  - 点击窗口右上角 `×` 收起至托盘或主界面「静默后台常驻」立即销毁 UI 子进程并 100% 释放 WebView2 内存，点击 `—` 仍保留任务栏最小化秒开体验。
- **单实例互斥锁与跨进程唤醒** (`campus_guard/ipc.py`、`runtime.py`)：
  - 新增 Windows Named Mutex（`Local\AutoCampusNet_SingleInstance_Mutex`）单实例保护：开机双自启容灾不再产生重复守护进程，再次双击 `AutoCampusNet.exe` 自动唤醒并前置已有控制中心窗口。
- **系统托盘动态状态灯与实时悬停摘要** (`campus_guard/tray.py`、`ui.py`)：
  - 接通后台监控循环每 3 秒同步托盘指示灯颜色（绿=在线 / 黄=断电电池运行 / 红=断网自愈中 / 灰=监测中）与悬停状态摘要（含 Wi-Fi SSID 与电量百分比），内置去重缓存避免无意义重绘。

### 修复 (Fixed)
- **侧边栏品牌名称完整显示** (`frontend/src/components/Sidebar.tsx`)：适当放宽侧边栏宽度（`w-56`）并优化字距，修复 `AutoCampusNet` 标题在小视口下的截断问题。
- **回归测试扩充** (`tests/test_ipc_and_ui_process.py`)：新增 6 项涵盖本机 IPC 鉴权/白名单、`RemoteApiBridge` 反射契约、单实例互斥、按需 UI 子进程状态流转及动态托盘缓存的自动化测试，全量单元测试扩充至 124 项全部通过。

---

## [2.3.3] - 2026-12-09

### 优化 (Changed)
- **重连与门户探活提速 3~4 倍** (`campus_guard/system.py`、`network.py`)：
  - `check_internet()` 升级为三态 Captive Portal 校验，当 204/特征探针明确收到校园网 302 跳转或登录页劫持时立即短路返回，省去多余的百度 HTTPS 1.5s 串行超时；
  - 重连验证阶段跳过无效的代理外网 2s 超时等待，Wi-Fi 拿到有效 IP 后缩短空等至 0.3s，开机/断网重连总耗时大幅压缩。
- **不可自愈认证错误退避与防刷屏** (`campus_guard/auth.py`、`network.py`、`bridge.py`)：
  - 新增 `is_non_retryable_auth_error()` 识别账号欠费停机、密码错误、账号不存在、设备超限与时段限制等业务拒绝，命中后立即中止单轮 3 次轰炸，自动切换至 `60s → 120s → 240s → 300s` 指数退避，并对失败通知做里程碑降频且附带明确原因；
  - 保存配置或手动重连时通过 `reset_backoff()` 立即解除退避，续费或改密后秒级恢复。
- **日志单行化与开机降噪** (`campus_guard/telegram_bot.py`、`network.py`)：
  - 修复 `消息已排队（Bot 未就绪）` 截断多行文本导致断行与半截字乱码的问题，改为单行 80 字符摘要，并自动折叠队尾重复的失败通知；
  - 开机首次探测即离线时静默触发自动重连，不再发送无意义的瞬态断开告警。

### 修复 (Fixed)
- **彻底解决长时间断网/停机导致 Telegram Bot 永久失联的问题** (`campus_guard/telegram_bot.py`、`bot_health.py`)：
  - 移除初始化失败 30 次直接放弃退出的硬上限，改为网络状态门控 + 可中断指数退避守护（断网期静默等待，联网/代理就绪后通过事件立即唤醒启动）；
  - 网络恢复触发 `trigger_bot_health_check(network_restored=True)` 时在 5s 安全防抖后打破 120s 冷却立即重拉 polling。
- **消除重复触发两次代理联动的线程竞态** (`campus_guard/network.py`)：移除重连线程恢复在线时对 `_proxy_triggered_this_session` 的无条件清零覆盖，保证同一在线周期严格只执行一次代理联动。
- **修复 `WiFi: 正在识别.` 永久锁死签名缓存** (`campus_guard/system.py`)：Windows NLA 处于过渡期占位名时不再锁定永久签名缓存，优先显示最近重连成功的真实 SSID 并在 2s 后自动刷新。
- **回归测试扩充**：新增 7 项针对性自动化测试，全量单元测试扩充至 118 项全部通过。

---

## [2.3.2] - 2026-11-22

### 新增 (Added)
- **版本号单一真源同步** (`campus_guard/version.py`)：新增 `APP_VERSION = "2.3.2"` 唯一版本真源，前端侧边栏版本号由后端状态接口实时下发并同步至 `pyproject.toml`、`frontend/package.json` 及 Windows `AppUserModelID`，同时新增自动化防呆一致性单元测试。
- **点击窗口关闭按钮 (×) 选择弹窗** (`campus_guard/ui.py`、`bridge.py`、`frontend/src/App.tsx`)：拦截关闭事件并在界面弹出 iOS 浅色磨砂确认对话框，支持选择「最小化到托盘」「直接退出程序」及勾选「记住我的选择」，核心配置页同步新增 `close_action` 下拉开关，退出时优雅停止监控并清理系统托盘图标。
- **国内免代理消息通知配置与一键测试** (`campus_guard/bridge.py`、`frontend/src/components/SettingsView.tsx`)：在核心配置页补全飞书 Webhook、钉钉 Webhook 与加签密钥输入卡片，并新增 `test_domestic_notify` 测试推送接口。
- **品牌命名全面统一为 AutoCampusNet**：应用可执行文件（`AutoCampusNet.exe`）、打包配置（`AutoCampusNet.spec` / `AutoCampusNet.exe.config`）、发行包名称、界面标题、系统托盘、通知推送、诊断包及开机自启项全面统一为 `AutoCampusNet`（保留 `config.json` 与 `campus_guard.key` 兼容并自动迁移清理旧版 `AnLan` / `CampusGuard` 自启项）。
- **一键网络诊断与脱敏诊断包导出** (`campus_guard/diagnostics.py`、`runtime.py`、`bridge.py`、`LogView.tsx`)：新增 `--diagnose`、`--export-diagnostics` CLI 开关及界面「诊断包」按钮，生成自动遮蔽敏感凭据与日志的 `autocampusnet_diagnostic_*.zip`。
- **开源仓库标准件与 Release SHA256 校验** (`LICENSE`、`CONTRIBUTING.md`、`SECURITY.md`、`.github/workflows/ci.yml`)：补齐 MIT 协议与社区安全文档，CI 发布自动生成并上传 `SHA256SUMS.txt`。

### 修复 (Fixed)
- **Telegram Bot 热挂载、初始化竞态与冻结版 HTTPS/SSL 修复** (`campus_guard/telegram_bot.py`、`scripts/rthook_ssl_compat.py`)：
  - 保存 Telegram 凭据后立即在后台热启动或热重载 Bot，无需重启软件；修复 Bot 未就绪时测试握手误把消息写入本地队列并返回假成功的问题；
  - 为 `_health_check()` 增加 `_ready` 守卫并将 `register_bot_health_check()` 延后至就绪后注册，修复 Bot 初始化重试期被网络恢复事件提前触发健康检查导致的 `This Updater was not initialized via Updater.initialize!` 竞态告警；
  - 新增 PyInstaller 运行时 SSL 兼容钩子 `rthook_ssl_compat.py` 与 `ensure_frozen_ssl_compat()` 双保险，解决冻结环境下 `ssl.SSLContext` 相对路径 CA 文件缺失引发的 Bot 与 HTTPS 请求失败。
- **断网自愈精度强化** (`campus_guard/system.py`、`network.py`)：
  - 过滤 Windows 移动热点虚拟网卡（`本地连接*`、`192.168.137.*` 等），防止重连 Wi-Fi 时提前误判已拿到 IP 而退出等待；
  - 将 `check_internet()` 升级为严格 Captive Portal 204 / 特征正文 / HTTPS 证书并发校验，彻底消除高校未认证前放行 DNS 53 端口导致的假在线漏认证问题；
  - 为 Windows 下 `ping_check()` 补充 `CREATE_NO_WINDOW` 标志，彻底消除后台网关 ICMP 探测偶发闪烁终端黑框的问题。
- **日志异常脱敏与断网自愈提速** (`campus_guard/logging_setup.py`、`network.py`)：
  - 修复 `SensitiveDataFilter` 放过非字符串 `Exception` 日志参数导致 URL 中学号/密码意外落盘的隐患，并新增 `SanitizingFormatter` 对格式化日志输出执行最终兜底脱敏；
  - 首次检测到校园网网关不可达时立即触发 Wi-Fi 假死刷新，省去对不可达网关空等超时的时间；同时降噪断网瞬间的 Telegram 连通日志。
- **测试脱敏**：完成 111 项全量单元测试覆盖与测试占位数据脱敏。

---

## [2.3.1] - 2026-11-22

### 修复 (Fixed)
- **彻底修复下载便携包无法运行的问题**：
  - 修复 Windows 解压 GitHub 下载压缩包后因文件附带 `Zone.Identifier` (MOTW) 锁定标记导致的 `Failed to resolve Python.Runtime.Loader.Initialize` 启动报错；
  - 新增 `unblock_motw_files()` 启动前置自动解除锁定机制，并随包附带开启 `loadFromRemoteSources` 的 `AnLan.exe.config`；
  - 在 `AnLan.spec` 关闭 UPX 压缩，提升托管二进制与安全软件兼容性。
- **重连候选 SSID 兜底完善** (`campus_guard/network.py`)：合并家庭信任 SSID 与校园 SSID 候选，避免配置家庭 Wi-Fi 后开机在校园网场景下无法回退连接校园网。

### 新增 (Added)
- **开机自启静默最小化到系统托盘** (`--minimized`、`start_minimized_on_boot`)：开机自启自动隐藏主窗口并常驻托盘，保存配置时实时同步 Windows 自启注册表与计划任务。
- **校园网连通后自动启动 Clash 并开启系统代理** (`campus_guard/proxy_manager.py`)：
  - 支持自动探测本机 Clash Verge 等客户端路径与混合端口，或手动指定路径；
  - 确认校园网外网畅通后自动拉起 Clash、轮询等待端口监听就绪，并开启 Windows 系统代理（自动合入校园网内网段绕过规则）且广播 WinINet 立即生效；
  - 前端设置页新增「连网后自动启动代理（Clash 联动）」配置卡片（含一键探测与立即测试启动），托盘右键菜单同步新增「启动代理并开系统代理」快捷入口。
- **测试与脱敏**：新增 `tests/test_proxy_manager.py` 等单元测试，全量测试增至 92 项并完成仓库测试占位数据与本机路径脱敏。

---

## [2.3.0] - 2026-11-21

### 品牌与图标焕新 (Rebrand & Visuals)
- **正式更名为「安澜」**：取「愿河海安澜」之意，桌面端窗口标题、侧边栏、托盘菜单与提示、多通道消息通知及安装包产物全面升级为「安澜」（内部包名 `campus_guard` 与配置文件保持兼容），开机自启动自动迁移并清理旧 `CampusGuard` 遗留项。
- **全新水波应用图标** (`scripts/generate_icon.py`、`assets/app_icon.ico`)：重绘 iOS 连续圆角黛蓝底板与三道平缓水波图标（含 `16px`~`256px` 全尺寸）；托盘状态点同步升级为低饱和配色配白色描边环。

### 前端体验与浅色典雅重构 (UI Overhaul)
- **iOS 浅色典雅微透磨砂玻璃主题**：全面替代原有暗黑与紫粉渐变风格，采用柔和冷雾瓷白画布、磨砂玻璃卡片、单一典雅黛蓝主强调色与低饱和语义状态色，窗口初始底色同步为 `#eef2f7` 消除启动闪黑屏。
- **全局悬浮 Toast 与日志页布局修复** (`frontend/src/components/ToastContext.tsx`、`LogView.tsx`)：
  - 将全站提示迁移至右上角固定悬浮卡片，彻底解决导出日志时内联提示挤压按钮栏造成文字折行、标题截断及卡片顶跳的问题；
  - 重构日志页为「页头 + 固定单行工具栏 + 浅色瓷白日志流」，支持导出原地微反馈、行内二次确认清空、文本划选复制，并修复 `exportLogs()` 读取字段错位导致未导出全量日志的 Bug；
  - 重构配置页为独立固定顶栏与独立滚动表单区，消除滚动时卡片与标题栏重叠遮挡。

### 断网自动重连与零定位闪烁 (Reliability & Privacy)
- **彻底解决断网无法自动重连**：
  - 修复 `NetworkMonitor` 使用不可重入 `Lock()` 在 `_run_probe_and_handle` 持有锁时调用 `_trigger_reconnect()` 导致的同线程自死锁，改用 `RLock` 并将通知与重连调度移出锁外执行；
  - 修复 `ApiBridge.reconnect_wifi()` 解包 `bool` 返回值崩溃的 Bug，增强 `quick_connect()` 在断网时先强力拉起无线再认证；
  - 强化 `reconnect_wifi(force=True)`：先断开假死关联再连接，并将未获取有效 IP 时的假返回 `True` 修正为继续尝试下一候选配置；
  - 修复断网时 `get_local_ip()` 读取僵尸 IP 与 `get_local_mac()` 将蓝牙回退 MAC 永久写入缓存的问题；
  - 新增持续离线周期重连调度与并发端口网关探活。
- **彻底根除 Windows 定位图标闪烁** (`campus_guard/system.py`)：
  - 基于 `psutil` 无线网卡状态与 IPv4 签名锁定缓存，稳态挂机不再周期性触发外部查询；
  - 优先通过不触发位置权限的 Windows NLA（`Get-NetConnectionProfile`）获取当前网络配置名并自动剥离重名编号；
  - 扩充延安大学新校区 `172.30.` / `172.31.` 私网段，新增 Dr.COM 已在线 512 防误判与 Telegram Bot `/boost`、`/sniff` 指令。

---

## [2.2.2] - 2026-11-07

### 修复与优化 (Fixed & Improved)
- **Dr.COM 双模自动回退认证** (`campus_guard/adapters/drcom.py`)
  - 自动识别并提供「`,0,` 前缀」与「标准学号」双模候选探测；
  - 解决延安大学等高校部分账号因单向强制追加 `,0,` 前缀被服务端以 `512`（密码/凭据错误）拒绝的问题；
  - 增加对错误码 `512` 的明确排障指引，提示用户核实大小写或访问校网自助平台 `https://self.yau.edu.cn`。
- **全链路敏感凭据脱敏** (`campus_guard/logging_setup.py`)
  - 引入 `SensitiveDataFilter`，拦截并屏蔽文件日志与终端控制台中的 `user_password`、`password`、`pwd` 等字段明文；
  - 屏蔽 Telegram Bot Token 中的 secret hash，杜绝异常堆栈输出导致的凭据泄露。
- **Bot Polling 断网静默熔断与降噪** (`campus_guard/telegram_bot.py`)
  - 调整健康检查执行顺序，断网/离线状态下前置熔断退出，杜绝无网络时的无效探活；
  - 增加 120 秒重启冷却退避机制；
  - 将断网引发的 `httpx.ConnectError` 与 `NetworkError` 收敛为单行 Warning，彻底消除断网期间日志大段堆栈刷屏。
- **网络场景归属精准判定** (`campus_guard/network.py`)
  - 剔除 Wi-Fi 名称识别中过于宽泛的 `"wifi"`、`"wlan"`、`"tea"` 匹配词，避免手机热点（如 `HUAWEI-WiFi`）被误判为校园网；
  - 重连流程中增加即时二次探活，处于家庭网络或具备外网访问权限时直接判定在线并退出重连循环，防止非校园网络下持续请求内网认证服务器触发 `WinError 10065`。
- **前端调用超时保护** (`frontend/src/api.ts`)
  - 将一键联网超时阈值由 8s 放宽至 15s，网关嗅探放宽至 10s，预留充裕的双模验证与自愈重试时间。

---

## [2.2.1] - 2026-11-07

### 修复与优化 (Fixed & Improved)
- **Dr.COM 认证与注销 URL 规范化** (`campus_guard/adapters/drcom.py`)
  - 新增 `build_drcom_urls()` 解析函数，将输入或嗅探到的 `/login`、`/index.jsp` 等路径精准规整为标准端点 `/eportal/portal/login` 与 `/eportal/portal/logout`；
  - 自动补齐延安大学认证服务器缺失的 `:801` 端口，根除 404 Not Found (Nginx) 异常。
- **外网连通状态机优先级重构** (`campus_guard/network.py`)
  - 调整探测状态机判决分支：直连外网畅通时立即标记为 `ONLINE`，修复已能访问外网却因特定网关拦截探针被误报为「离线」的问题。
- **ICMP Ping 探活与多端口探测兜底** (`campus_guard/system.py`)
  - 网关探活增加跨平台 ICMP Ping 快速回退，并支持 80、801、8080 等多端口并发探测。
- **窗口关闭事件防抖** (`campus_guard/ui.py`)
  - 增加 1.0 秒防抖阈值，消除 Windows 快速连发 `WM_CLOSE` 导致的异常与假死。

---

## [2.2.0] - 2026-11-06

### 新增特性 (Added)
- **原生视窗架构重构**
  - 全面迁移至 Windows 原生 Edge Chromium WebView2 运行时，结合 React 19、Tailwind CSS 与 Twilight Crystal Glass（微光水晶）设计规范；
  - 注入硬件加速与平滑滚轮指令，消除界面卡顿；
  - 彻底私有化 `ApiBridge` 内部对象，杜绝 pywebview COM 反射遍历导致的递归与死锁。
- **零 DNS 延迟 Captive Portal 嗅探引擎**
  - 采用默认网关与纯 IP 并发探测，避开未认证状态下 DNS 解析超时导致的 30 秒系统卡死；
  - 支持首屏输入学号密码一键自动嗅探校园网类型并持久化配置。
- **全协议认证支持矩阵**
  - 内置城市热点 Dr.COM / ePortal、深澜 Srun 4000、锐捷 Ruijie 及通用 Web Portal 适配器。
- **多通道通知与远程中枢**
  - 新增飞书 Webhook 交互卡片与钉钉加签机器人推送；
  - 集成 Telegram 双向远程交互（查电量、截屏、锁屏与关机）；
  - 阶梯式电量预警与 20% 阈值延迟自动关机保护。
