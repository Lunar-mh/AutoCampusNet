<div align="center">
  <img src="assets/app_icon.png" width="88" alt="AutoCampusNet Logo" />
  <h1>AutoCampusNet</h1>
  <p>
    <strong>Windows 高校校园网全自动认证、断网自愈、Clash 代理联动与宿舍电源守护桌面应用</strong><br />
    以 <strong>延安大学 (YAU)</strong> 校园网 Dr.COM 体系为原型构建并默认适配，支持通过自动嗅探与适配器扩展至全国高校
  </p>

  <p>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/actions/workflows/ci.yml"><img src="https://github.com/Lunar-mh/AutoCampusNet/actions/workflows/ci.yml/badge.svg" alt="CI Status" /></a>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/releases/latest"><img src="https://img.shields.io/badge/Release-v2.4.6-2B5797?style=flat-square&logo=github" alt="Release" /></a>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/releases"><img src="https://img.shields.io/github/downloads/Lunar-mh/AutoCampusNet/total?style=flat-square&color=1F7A53&label=Downloads" alt="Downloads" /></a>
    <a href="https://github.com/Lunar-mh/AutoCampusNet/stargazers"><img src="https://img.shields.io/github/stars/Lunar-mh/AutoCampusNet?style=flat-square&color=CF8A27&logo=github" alt="Stars" /></a>
    <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D4?style=flat-square&logo=windows" alt="Platform" />
    <img src="https://img.shields.io/badge/Tests-132%20Passed-1F7A53?style=flat-square" alt="Tests" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-64748B?style=flat-square" alt="License" /></a>
  </p>

  <p>
    <a href="#核心特性">核心特性</a> ·
    <a href="#三步快速上手">快速上手</a> ·
    <a href="#隐私与安全承诺">安全与隐私</a> ·
    <a href="#协议与高校适配">协议支持</a> ·
    <a href="#进阶与开发者文档">进阶与开发</a> ·
    <a href="#开源与联系">联系我们</a>
  </p>

  <br />
  <img src="assets/screenshots/dashboard.png" width="880" alt="AutoCampusNet 守护中枢预览" />
</div>

<details>
  <summary><b>查看更多界面预览：核心配置中心 / 事件流日志</b></summary>
  <br />
  <table>
    <tr>
      <td align="center" width="50%">
        <img src="assets/screenshots/settings.png" alt="核心配置中心" />
        <br />
        <sub><b>核心配置中心</b>（高校预设 · 代理联动 · 电源与通知）</sub>
      </td>
      <td align="center" width="50%">
        <img src="assets/screenshots/logs.png" alt="事件流日志与诊断" />
        <br />
        <sub><b>事件流日志</b>（实时过滤 · 脱敏诊断包一键导出）</sub>
      </td>
    </tr>
  </table>
</details>

---

## 核心特性

告别校园网频繁掉线弹窗、开热点漏重连、代理抢跑断网、宿舍夜间突然断电等日常痛点：

* **极速自愈与真外网校验**：三态 Captive Portal 204 并发探针，命中校园网 302 门户劫持立即短路进入认证；自动过滤 Windows 移动热点（`192.168.137.*`）与虚拟网卡干扰，首次网关不可达即刷新假死 Wi-Fi。
* **智能退避与防刷屏**：精准区分网络波动与**账号欠费停机、密码错误、设备超限、受限时段**等业务拒绝；命中后中止无效轰炸并进入 `60s → 300s` 指数退避，失败通知按里程碑降频并附带明确原因。
* **Clash 代理顺序联动与 TUN / 移动热点共存**：仅在校园网打通真实外网后单次幂等拉起 Clash Verge / Mihomo 等客户端，端口就绪后开启系统代理并自动合并校园内网与 `*.edu.cn` 绕过规则；支持精准识别 Mihomo / Wintun / sing-box 虚拟网卡（自动排除 Tailscale）与 Windows 移动热点（`192.168.137.x`），在 TUN 代理畅通或热点活跃波动期免误判、不误断物理 Wi-Fi。
* **极轻量纯托盘常驻（内存直降 82%+ · 热缓存秒开）**：后台守护与 WebView2 控制中心彻底解耦，开机静默常驻时 **0 个 `msedgewebview2.exe` 进程、不加载 `.NET CLR`**；关窗收起至托盘后保留 3 分钟热缓存（期间再次点击托盘 ~0.05s 秒开），空闲超时自动销毁子进程归零释放约 370 MB 内存；内置单实例互斥防重与托盘绿/黄/红动态状态摘要。
* **宿舍断电保护**：实时监测交流供电切换与剩余电量，支持多梯度低电量预警（50% / 30% / 20%）与可随时取消的安全关机倒计时。
* **多通道通知与远程控制**：原生支持飞书富文本卡片、钉钉加签免代理直推；Telegram Bot 具备断网静默等待、永不放弃守护、联网秒级唤醒及 18 项双向远程指令。

> [!TIP]
> **延安大学 (YAU) 开箱即用默认适配**
> 本项目默认配置（`university_id = "yau"`）已内置延安大学校园网 Dr.COM 认证参数（`YADX-STU` / `YADX-TEA`、`http://10.200.84.3:801/eportal/portal/login` 及 `,0,` 双模前缀），填入学号密码即可直接运行；其他高校可在「核心配置」切换预设或一键自动嗅探网关。

---

## 三步快速上手

1. **下载便携包**：前往 [Releases](https://github.com/Lunar-mh/AutoCampusNet/releases/latest) 下载 `AutoCampusNet-v2.4.6-Windows-x64.zip`（附 `SHA256SUMS.txt` 可选校验完整性）。
2. **解压即运行**：解压至任意目录后双击 `AutoCampusNet.exe`（Windows 10/11 原生支持 WebView2，无需安装 Python 或 Node.js；首次启动自动解除下载 `Zone.Identifier` 安全锁定）。
3. **一键联网守护**：填写校园网账号密码并点击 **「一键极速联网」** 即可自动保存并常驻后台；如需自动开启代理，在 **「核心配置」** 中打开 Clash 联动并点击自动探测即可。

---

## 隐私与安全承诺

* **纯本地运行 · 零遥测**：软件完全在用户本机运行，不收集任何统计数据，绝不向第三方服务器上传账号、密码或网络配置。
* **本地对称加密存储**：账号密码、Telegram Token 与飞书/钉钉密钥均使用本机独立随机密钥（`campus_guard.key`）通过 Fernet 加密后写入 `config.json`。
* **日志与诊断全链路脱敏**：运行日志、异常堆栈及一键导出的诊断压缩包均经过双层过滤，自动遮蔽密码、学号、Token 与 Webhook 凭据。

---

## 协议与高校适配

| 协议体系 | 覆盖典型高校 / 网关特征 | 状态 |
| :--- | :--- | :--- |
| **Dr.COM / 城市热点** | ePortal / `10.200.84.3:801` / `,0,` 双模前缀与运营商后缀（**延安大学 YAU** 等） | ✅ 默认内置 |
| **Srun / 深澜 4000** | `srun_portal` / XEncode + HMAC-SHA1 动态签名 | ✅ 原生支持 |
| **Ruijie / 锐捷 ePortal** | `/eportal/InterFace.do` 动态表单参数提取 | ✅ 原生支持 |
| **Generic Portal** | 标准 HTTP 表单解析与正则自动提交 | ✅ 自动回退 |

欢迎通过 PR 为 [data/universities.json](data/universities.json) 补充更多高校预设，提交规范请参阅 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 进阶与开发者文档

### 自愈工作原理

```mermaid
flowchart LR
    A["监控探针 (在线 10s / 离线 2s)"] --> B["Wi-Fi 检测 (过滤热点与虚拟网卡)"]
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

### 命令行参数

```powershell
.\AutoCampusNet.exe --minimized            # 系统托盘静默启动（开机自启默认参数）
.\AutoCampusNet.exe --diagnose             # 终端只读输出网络、网关、Clash 与脱敏配置摘要
.\AutoCampusNet.exe --export-diagnostics   # 导出脱敏诊断压缩包 (autocampusnet_diagnostic_*.zip)
```

<details>
  <summary><b>展开查看：Telegram Bot 常用远程指令速查</b></summary>
  <br />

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
  <summary><b>展开查看：常见故障排查与核心配置参考 (<code>config.json</code>)</b></summary>
  <br />

| 常见现象 | 处理建议 |
| :--- | :--- |
| 下载解压后无法启动 | 随包已附带 `AutoCampusNet.exe.config` 并自动解除 `Zone.Identifier`；若仍被策略拦截，右键 exe 属性勾选「解除锁定」 |
| 开启移动热点后掉线不重连 | `v2.3.2+` 已自动过滤 `192.168.137.*` 热点虚拟网卡并启用严格 204 / HTTPS 校验 |
| 账号欠费或密码错误 | `v2.3.3+` 自动切换低频指数退避并在通知中标明原因；续费或保存新密码后立即恢复自动重连 |
| Telegram Bot 无法上线 | 在「核心配置」开启 Clash 联动（网络恢复或代理就绪后秒级唤醒），或改用飞书 / 钉钉国内免代理推送 |

完整配置模板请参阅 [config.example.json](config.example.json)：

* **网络与认证**：`forced_network_mode`（`auto` / `campus` / `home`）、`university_id`、`auth_protocol`、`campus_auth_url`、`campus_gateway`、`wlan_ac_ip`、`campus_wifi_ssid`、`campus_wifi_ssids`、`trusted_home_ssids`
* **代理联动**：`auto_start_proxy`、`proxy_exe_path`、`proxy_server`（默认 `127.0.0.1:7897`）、`auto_enable_system_proxy`、`proxy_bypass`、`proxy_wait_timeout_seconds`
* **托盘与电源**：`autostart`、`start_minimized_on_boot`、`close_action`（`ask` / `tray` / `exit`）、`low_battery_threshold`、`battery_warning_thresholds`、`auto_shutdown_threshold`、`auto_shutdown_delay`
* **通知凭据**：`telegram_bot_token`、`telegram_user_id`、`feishu_webhook_url`、`dingtalk_webhook_url`、`dingtalk_secret`

</details>

<details>
  <summary><b>展开查看：从源码运行、单元测试与本地打包</b></summary>
  <br />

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

# 3. 源码启动桌面应用
.\.venv\Scripts\python.exe campus_guard.pyw

# 4. 可选：打包 Windows 绿色便携版 (输出至 dist\AutoCampusNet)
powershell -ExecutionPolicy Bypass -File scripts/package_windows.ps1
```

</details>

---

## 开源与联系

* **项目文档**：[CHANGELOG.md](CHANGELOG.md) · [RELEASE_NOTES.md](RELEASE_NOTES.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [MIT License](LICENSE)
* **反馈与交流**：QQ `3202484369` · 邮箱 [lunar.mh722@gmail.com](mailto:lunar.mh722@gmail.com) · [GitHub Issues](https://github.com/Lunar-mh/AutoCampusNet/issues)
