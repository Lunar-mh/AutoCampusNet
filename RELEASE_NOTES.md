# AutoCampusNet v2.4.2 发布说明 (Windows x64)

**AutoCampusNet** v2.4.2 重点增强 **Clash / Mihomo TUN 模式兼容性**：精准识别活跃的 TUN 虚拟网卡（并自动排除 Tailscale 干扰），彻底解决开启 TUN 模式接管路由时因瞬时校园网关探活受阻而误触发物理 Wi-Fi 强断重连的冲突。

---

## 核心更新亮点

### 1. 精准识别活跃 Clash / Mihomo TUN 虚拟网卡
- 新增 `is_clash_tun_active()`，综合检测 `mihomo` / `clash` / `wintun` / `sing-box` 活跃接口与 `198.18.x.x` / `198.19.x.x` Fake-IP 网段，不再局限于单一出口 IP 判断；
- 自动排除 `Tailscale` 虚拟网卡，避免在同时使用组网工具时产生误判。

### 2. TUN 路由接管期间防误断物理 Wi-Fi
- 当物理 Wi-Fi 已连且持有有效 IP、同时检测到 `clash_tun=True` 时，不再仅因瞬时 `gateway_ok=False` 触发 `netsh wlan disconnect` 强行断开物理 Wi-Fi，保证开启 Clash TUN 与校园网守护平稳共存。

### 3. 自动化测试覆盖扩充
- 新增 2 项针对 TUN 识别与防误断保护的单元测试，全量单元测试扩充至 **128 项**全部通过。

---

## 资产下载与使用方式

| 资产名称 | 平台架构 | 打包形式 | 运行方式 |
| :--- | :--- | :--- | :--- |
| `AutoCampusNet-v2.4.2-Windows-x64.zip` | Windows 10 / 11 (x64) | 绿色便携免安装 | 解压后双击 `AutoCampusNet.exe` 即可运行 |

> 完整变更记录请参阅 [CHANGELOG.md](https://github.com/Lunar-mh/AutoCampusNet/blob/main/CHANGELOG.md)。
