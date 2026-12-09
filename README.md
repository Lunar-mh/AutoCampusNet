<div align="center">
  <img src="assets/app_icon.png" width="88" alt="AutoCampusNet Logo" />
  <h1>AutoCampusNet</h1>
  <p>
    <strong>Windows 高校校园网全自动认证、断网自愈、Clash 代理联动与宿舍电源守护桌面应用</strong><br />
    以 <strong>延安大学 (YAU)</strong> 校园网 Dr.COM 体系为原型构建并默认适配，可通过自动嗅探与协议适配器扩展至全国高校
  </p>

  <p>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/actions/workflows/ci.yml"><img src="https://github.com/Lunar-mh/AutoCampusNet/actions/workflows/ci.yml/badge.svg" alt="CI Status" /></a>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/releases/latest"><img src="https://img.shields.io/badge/Release-v2.3.3-2B5797?style=flat-square&logo=github" alt="Release" /></a>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/releases"><img src="https://img.shields.io/github/downloads/Lunar-mh/AutoCampusNet/total?style=flat-square&color=1F7A53&label=Downloads" alt="Downloads" /></a>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/stargazers"><img src="https://img.shields.io/github/stars/Lunar-mh/AutoCampusNet?style=flat-square&color=CF8A27&logo=github" alt="Stars" /></a>
    <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D4?style=flat-square&logo=windows" alt="Platform" />
    <img src="https://img.shields.io/badge/Tests-118%20Passed-1F7A53?style=flat-square" alt="Tests" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-64748B?style=flat-square" alt="License" /></a>
  </p>

  <p>
    <a href="#核心能力">核心能力</a> ·
    <a href="#自愈工作流">自愈工作流</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#协议与高校适配">协议与高校适配</a> ·
    <a href="#诊断与配置">诊断与配置</a> ·
    <a href="#开源与联系">开源与联系</a>
  </p>
</div>

---

## 核心能力

| 能力模块 | 核心特性与工程设计 |
| :--- | :--- |
| **极速自愈与真外网校验** | 三态 Captive Portal 204 并发校验，命中校园网 302 劫持立即短路进入认证；自动过滤移动热点（`192.168.137.*`）与虚拟网卡干扰，首次网关不可达即刷新假死 Wi-Fi |
| **智能退避与防刷屏** | 自动识别欠费停机、密码错误、设备超限与时段受限等不可自愈业务拒绝，中止无效重试并切换 `60s → 300s` 指数退避，失败通知按里程碑降频并附带具体原因 |
| **Clash 代理顺序联动** | 仅在校园网打通真外网后单次幂等拉起 Clash Verge / Mihomo 等代理客户端，端口就绪后开启 Windows 系统代理并自动合并内网与 `*.edu.cn` 绕过规则 |
| **无打扰托盘常驻** | 基于网卡状态签名缓存与 Windows NLA 静默查询（内置 `"正在识别..."` 过渡态防锁死），消除任务栏定位图标闪烁与黑框闪现；支持 `--minimized` 静默开机自启与关闭弹窗选择 |
| **宿舍断电保护** | 实时监测交流供电切换与剩余电量，支持多梯度低电量预警（50% / 30% / 20%）与可随时取消的安全关机倒计时 |
| **多通道通知与远程控制** | 原生支持飞书卡片、钉钉加签免代理直推；Telegram Bot 支持断网静默等待、永不放弃守护、联网秒级唤醒及 18 项双向远程指令 |
| **本地加密与全链路脱敏** | 账号密码、Token 与 Webhook 使用本地 Fernet 对称加密（`config.json` + `campus_guard.key`），日志与异常堆栈双层自动遮蔽敏感参数，支持一键导出脱敏诊断包 |

---

## 自愈工作流

```mermaid
flowchart LR
    A["监控探针 (在线 10s / 离线 2s)"] --> B["Wi-Fi 链路检测 (过滤热点与虚拟网卡)"]
    B -->|"链路断开 / 网关假死"| C["Wi-Fi 自动重连 (等待真实 DHCP IP)"]
    B -->|"链路正常"| D["三态 204 门户校验"]
    C --> D
    D -->|"302 / 门户劫持 (短路)"| E["多协议认证引擎 (Dr.COM / Srun / Ruijie)"]
    D -->|"真外网畅通"| H["单次幂等拉起 Clash 并开启系统代理"]
    E -->|"认证成功"| H
    E -->|"停机 / 密码错误"| F["中止本轮重试 · 指数退避 60s → 300s"]
    E -->|"网关超时"| G["Zero-DNS 嗅探校准并快速重试"]
    H --> I["唤醒 Telegram Bot & 飞书 / 钉钉推送"]
```

---

## 快速开始

### 方式一：绿色便携版（推荐）

1. 前往 [Releases](https://github.com/Lunar-mh/AutoCampusNet/releases/latest) 下载 `AutoCampusNet-v2.3.3-Windows-x64.zip`（附 `SHA256SUMS.txt` 可校验完整性）。
2. 解压至任意目录，直接双击运行 `AutoCampusNet.exe`（Windows 10/11 原生支持 WebView2，无需安装 Python 或 Node.js；启动自动解除下载 `Zone.Identifier` 锁定）。
3. **延安大学 (YAU)** 用户已开箱预设 `YADX-STU` / `YADX-TEA` 与 `10.200.84.3:801`，输入学号密码点击 **「一键极速联网」** 即可完成加密保存与自动守护；其他高校可在界面选择预设或触发自动嗅探。
4. 如需校园网连通后自动启动代理，在 **「核心配置」** 中开启 Clash 联动并点击自动探测即可。

### 方式二：从源码运行与打包

> 环境要求：Windows 10/11 (x64)、Python `3.12+`、Node.js `20+`

```powershell
git clone https://github.com/Lunar-mh/AutoCampusNet.git
cd AutoCampusNet

# 1. 构建单文件前端资源（须在 frontend 目录内执行）
Push-Location frontend; npm install; npm run build; Pop-Location

# 2. 创建虚拟环境、安装依赖并运行全量单元测试 (118 项)
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v

# 3. 启动桌面应用
.\.venv\Scripts\python.exe campus_guard.pyw

# 4. 可选：构建 Windows 绿色便携发布目录 (dist\AutoCampusNet)
powershell -ExecutionPolicy Bypass -File scripts/package_windows.ps1
```

---

## 协议与高校适配

| 协议体系 | 覆盖典型高校 / 网关特征 | 状态 |
| :--- | :--- | :--- |
| **Dr.COM / 城市热点** | ePortal / `10.200.84.3:801` / `,0,` 双模前缀与运营商后缀（**延安大学 YAU** 等） | ✅ 默认内置 |
| **Srun / 深澜 4000** | `srun_portal` / XEncode + HMAC-SHA1 动态签名 | ✅ 原生支持 |
| **Ruijie / 锐捷 ePortal** | `/eportal/InterFace.do` 动态表单参数提取 | ✅ 原生支持 |
| **Generic Portal** | 标准 HTTP 表单解析与正则自动提交 | ✅ 自动回退 |

> 默认配置（`university_id = "yau"`）以 **延安大学 (YAU)** 校园网为原型。欢迎提交 PR 为 [data/universities.json](data/universities.json) 补充更多高校预设，提交规范见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 诊断与配置

### 命令行工具

```powershell
.\AutoCampusNet.exe --minimized            # 以系统托盘静默模式启动（开机自启默认参数）
.\AutoCampusNet.exe --diagnose             # 终端只读输出网络、网关、Clash 与脱敏配置摘要
.\AutoCampusNet.exe --export-diagnostics   # 生成脱敏诊断压缩包 (autocampusnet_diagnostic_*.zip)
```

界面 **「运行日志」** 页同样提供一键 **「诊断包」** 与 **「导出日志」** 按钮，提交 Issue 时附带诊断包即可快速定位问题（已自动遮蔽密码、学号、Token 与 Webhook）。

<details>
<summary>展开查看：Telegram Bot 常用远程指令速查</summary>

| 指令 | 说明 | 指令 | 说明 |
| :--- | :--- | :--- | :--- |
| `/status` | 查看电量、电源与网络综合状态 | `/boost` | 自动嗅探网关并一键自愈连通 |
| `/network` | 查看网卡、网关、外网与 Clash/TUN 详情 | `/battery` | 查看电量、续航与自动关机阈值 |
| `/reconnect` | 手动触发校园网重连认证 | `/logout` | 注销当前校园网登录会话 |
| `/mode` | 查看或切换网络模式（自动 / 校园 / 家庭） | `/wifi` | 扫描周围可见 Wi-Fi 信号 |
| `/screenshot` | 远程截取当前电脑屏幕（需二次确认） | `/lock` | 立即锁定 Windows 屏幕 |
| `/shutdown` | 发起远程关机倒计时（需二次确认） | `/cancel_shutdown` | 取消进行中的关机倒计时 |
| `/ip` / `/ping` | 查看局域网与公网 IP / 测试连通延迟 | `/log` / `/restart` | 查看最近运行日志 / 远程重启程序 |

</details>

<details>
<summary>展开查看：常见故障排查与核心配置键名 (<code>config.json</code>)</summary>

| 常见现象 | 处理建议 |
| :--- | :--- |
| 下载解压后无法启动 | 随包已附带 `AutoCampusNet.exe.config` 并自动解除 `Zone.Identifier`；若仍被系统策略拦截，右键 exe 属性勾选「解除锁定」 |
| 开启移动热点后掉线不重连 | `v2.3.2+` 已自动过滤 `192.168.137.*` 热点虚拟网卡并启用严格 204 / HTTPS 校验 |
| 账号欠费或密码错误 | `v2.3.3+` 自动进入低频指数退避并在通知中提示原因；续费或更新密码保存后立即恢复自动重连 |
| Telegram Bot 无法上线 | 在「核心配置」开启 Clash 联动（网络恢复或代理就绪后秒级自动唤醒），或改用飞书 / 钉钉国内免代理推送 |

完整模板请参阅 [config.example.json](config.example.json)，主要配置项如下：

* **网络与认证**：`forced_network_mode`（`auto` / `campus` / `home`）、`university_id`、`auth_protocol`、`campus_auth_url`、`campus_gateway`、`wlan_ac_ip`、`campus_wifi_ssid`、`campus_wifi_ssids`、`trusted_home_ssids`
* **代理联动**：`auto_start_proxy`、`proxy_exe_path`、`proxy_server`（默认 `127.0.0.1:7897`）、`auto_enable_system_proxy`、`proxy_bypass`、`proxy_wait_timeout_seconds`
* **托盘与电源**：`autostart`、`start_minimized_on_boot`、`close_action`（`ask` / `tray` / `exit`）、`low_battery_threshold`、`battery_warning_thresholds`、`auto_shutdown_threshold`、`auto_shutdown_delay`
* **通知凭据**：`telegram_bot_token`、`telegram_user_id`、`feishu_webhook_url`、`dingtalk_webhook_url`、`dingtalk_secret`

</details>

---

## 开源与联系

* **项目文档**：[CHANGELOG.md](CHANGELOG.md) · [RELEASE_NOTES.md](RELEASE_NOTES.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [MIT License](LICENSE)
* **反馈与交流**：QQ `3202484369` · 邮箱 [lunar.mh722@gmail.com](mailto:lunar.mh722@gmail.com) · [GitHub Issues](https://github.com/Lunar-mh/AutoCampusNet/issues)
