# AutoCampusNet v2.4.1 发布说明 (Windows x64)

**AutoCampusNet** v2.4.1 针对 `v2.4.0` 独立 UI 子进程架构进行深度速度优化：**彻底斩断 UI 子进程冷启动的后台重型依赖导入**，引入 **3 分钟热缓存秒开（~0.05s）+ 超时自动归零释放 ~370 MB 内存** 机制，并修复关窗退出拖尾期间重开托盘偶发无响应的问题。

---

## 核心更新亮点

### 1. UI 子进程冷启动极速瘦身（0 重型后台库导入）
- 为 `--ui-window` 独立窗口子进程建立入口快路径与模块懒加载，启动控制中心时不再导入 `telegram`、`httpx`、`cryptography`、`requests`、`psutil`、`PIL`、`pystray` 等重型模块，也不再重复扫描几千个 DLL 的 `Zone.Identifier` 安全锁，冷启动显著提速。

### 2. 热缓存 0.05s 秒开 + 3 分钟空闲自动释放 ~370 MB
- **开机依然 0 WebView2**：开机 `--minimized` 静默常驻时保持仅 1 个纯 Python 守护进程（~79 MB WS / ~54 MB 私有内存，0 个 `msedgewebview2.exe`）；
- **频繁开关秒级响应**：打开控制中心后关闭至托盘，默认先隐藏保活 3 分钟，期间再次点击托盘通过本地热控端口 ~0.05 秒瞬间唤醒；
- **空闲自动归零回收**：超过 3 分钟未再打开窗口，UI 子进程自动销毁退出，Windows 立即 100% 回收全部 WebView2 与 `.NET CLR` 内存。

### 3. 根治关窗拖尾与快速重开无响应
- UI 子进程在真正退出前先向主守护报备 `ui_exiting` 立即摘除旧句柄，并在刷盘后秒级退出消除 1~3 秒收尾拖尾，避免在关闭后立即再点托盘时“点了没反应”。

---

## 资产下载与使用方式

| 资产名称 | 平台架构 | 打包形式 | 运行方式 |
| :--- | :--- | :--- | :--- |
| `AutoCampusNet-v2.4.1-Windows-x64.zip` | Windows 10 / 11 (x64) | 绿色便携免安装 | 解压后双击 `AutoCampusNet.exe` 即可运行 |

> 完整变更记录请参阅 [CHANGELOG.md](https://github.com/Lunar-mh/AutoCampusNet/blob/main/CHANGELOG.md)。
