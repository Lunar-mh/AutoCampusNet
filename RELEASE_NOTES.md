# AutoCampusNet v2.4.4 发布说明 (Windows x64)

**AutoCampusNet** v2.4.4 修复托盘热唤醒控制中心时偶发误显示 `.NET WinForms` 内部隐藏窗口 `GDI+ Window (AutoCampusNet.exe)` 且无法关闭的幽灵弹窗问题。

---

## 核心更新亮点

### 1. 彻底修复 `GDI+ Window` 幽灵弹窗
- `focus_pid_window()` 改为精确匹配控制中心主窗口标题，并过滤掉 `GDI+` 内部消息窗口、有 Owner 辅助窗口及无标题栏（`WS_CAPTION`）隐藏窗口；
- 新增单元测试覆盖主窗口标题过滤规则，全量单元测试扩充至 **132 项**全部通过。

---

## 资产下载与使用方式

| 资产名称 | 平台架构 | 打包形式 | 运行方式 |
| :--- | :--- | :--- | :--- |
| `AutoCampusNet-v2.4.4-Windows-x64.zip` | Windows 10 / 11 (x64) | 绿色便携免安装 | 解压后双击 `AutoCampusNet.exe` 即可运行 |

> 完整变更记录请参阅 [CHANGELOG.md](https://github.com/Lunar-mh/AutoCampusNet/blob/main/CHANGELOG.md)。
