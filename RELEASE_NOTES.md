# AutoCampusNet v2.4.3 发布说明 (Windows x64)

**AutoCampusNet** v2.4.3 进一步加固 **Clash TUN 模式与 Windows 移动热点共存体验**：彻底消除开启 TUN 且外网畅通时因网关探活受阻引发的误判重连，并新增移动热点活跃保护机制，防止瞬时网络波动误断物理 Wi-Fi 而连带掉热点。

---

## 核心更新亮点

### 1. Clash TUN 外网畅通免误判离线
- `probe_connectivity()` 在检测到活跃 Clash TUN 且代理外网探活已畅通时直接判定在线，不再因校园网网关探活瞬时受阻被误判为 `GATEWAY_DOWN` 或反复调度重连。

### 2. Windows 移动热点活跃防误断保护
- 新增 `is_mobile_hotspot_active()` 精准感知 Windows 移动热点（`192.168.137.x`）开启状态；
- 热点运行期间若遇到偶发波动，优先保留物理 Wi-Fi 链路不断连，仅在连续失败 2 次确认链路假死后才执行强刷，显著提升“电脑 TUN + 手机/平板连热点”并发稳定性。

### 3. 自动化测试覆盖扩充
- 新增 3 项针对移动热点识别、TUN 在线判定与热点保护阈值的单元测试，全量单元测试扩充至 **131 项**全部通过。

---

## 资产下载与使用方式

| 资产名称 | 平台架构 | 打包形式 | 运行方式 |
| :--- | :--- | :--- | :--- |
| `AutoCampusNet-v2.4.3-Windows-x64.zip` | Windows 10 / 11 (x64) | 绿色便携免安装 | 解压后双击 `AutoCampusNet.exe` 即可运行 |

> 完整变更记录请参阅 [CHANGELOG.md](https://github.com/Lunar-mh/AutoCampusNet/blob/main/CHANGELOG.md)。
