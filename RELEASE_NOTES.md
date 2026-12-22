# AutoCampusNet v2.4.6 发布说明 (Windows x64)

**AutoCampusNet** v2.4.6 修复 Dr.COM 重试日志中的学号明文输出问题，并在自动重连连续 2 次连接认证网关超时时自动刷新假死 Wi-Fi 链路（移动热点与 Clash TUN 活跃期间自动保护不断线）。

---

## 核心更新亮点

### 1. Dr.COM 日志与已在线提示学号脱敏
- 新增 `_mask_account()` 脱敏工具，备选账号重试日志与网关已在线提示统一打码显示，避免导出日志时泄露学号隐私。

### 2. 自动重连假死 Wi-Fi 自愈提速
- 自动重连连续 2 次连接认证网关超时时，在未开启移动热点与 Clash TUN 的前提下自动执行一次 `reconnect_wifi(force=True)` 刷新假死关联；
- 新增 2 项回归测试，全量单元测试扩充至 **137 项**全部通过。

---

## 资产下载与使用方式

| 资产名称 | 平台架构 | 打包形式 | 运行方式 |
| :--- | :--- | :--- | :--- |
| `AutoCampusNet-v2.4.6-Windows-x64.zip` | Windows 10 / 11 (x64) | 绿色便携免安装 | 解压后双击 `AutoCampusNet.exe` 即可运行 |

> 完整变更记录请参阅 [CHANGELOG.md](https://github.com/Lunar-mh/AutoCampusNet/blob/main/CHANGELOG.md)。
