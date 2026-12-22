# AutoCampusNet v2.4.5 发布说明 (Windows x64)

**AutoCampusNet** v2.4.5 进一步打磨后台日志洁净度与重连效率：为 Telegram Bot 唤醒与初始化增加 3 秒防抖/最小退避保护，并在校园网网关已确认“设备在线”但上游外网受阻时提前跳出单轮无效重复登录。

---

## 核心更新亮点

### 1. Telegram Bot 3 秒唤醒防抖与初始化退避保护
- `trigger_bot_health_check(network_restored=True)` 新增 3 秒防抖窗口，`_sleep_interruptible()` 增加 `min_delay` 冷却保护，消除开机刚启动代理端口时百毫秒内连撞两次 `ConnectError` 的噪音。

### 2. 网关确认“已在线”时提前跳出单轮无效登录
- 当 Dr.COM 网关确认当前设备已在线但外网仍不通时，单轮重连提前结束，不再重复提交第 2/3 次无效登录请求，并移除 `drcom.py` 中重复的一次在线复核请求；
- 新增 3 项单元测试，全量单元测试扩充至 **135 项**全部通过。

---

## 资产下载与使用方式

| 资产名称 | 平台架构 | 打包形式 | 运行方式 |
| :--- | :--- | :--- | :--- |
| `AutoCampusNet-v2.4.5-Windows-x64.zip` | Windows 10 / 11 (x64) | 绿色便携免安装 | 解压后双击 `AutoCampusNet.exe` 即可运行 |

> 完整变更记录请参阅 [CHANGELOG.md](https://github.com/Lunar-mh/AutoCampusNet/blob/main/CHANGELOG.md)。
