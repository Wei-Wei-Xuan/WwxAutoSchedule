# 交接单（HANDOFF）

> **新会话、新工作区、新机器——先读这一页。**
> 最后更新：2026-12-12 ｜ 状态：**v8.0 已完成 L1/L2 并打出本地离线安装包；未推 GitHub，待真机验收**

---

## 1. 一句话现状

项目 **v8.0**（Python 3.11 + PyQt5，约 21,000 行 / 65 个 py）。
已完成 **T4 局域网 HTTP 重写**、**T5 GitHub 跨网自动更新**、**T6 壁纸导入**、
**v7.8 晚自习/作业与换课修复**、**v8.0 晚自习横条 + 作业字幕 + 托盘常驻**。
GitHub 仓库公开：<https://github.com/Wei-Wei-Xuan/WwxAutoSchedule>（main）。
**发布流程见 `_docs/RELEASE.md`，发版前必读。**

### v8.0 本轮新增（2026-12-12，本地构建、未推送）

- 晚自习时段（含课间）自动竖版↔横版切换，不重启进程；启动时按状态直接选窗口。
- 晚自习横条：左时间 / 中滚动当天作业 / 右设置；无课程按钮。
- 作业字幕字号（14–72 pt）与速度（0–200 px/s）在「横版窗口设置」里调，保存立即生效。
- 未登记作业时显示「点这里配置」，点字幕直接打开作业窗口。
- 设置窗口第 2 行与两个托盘菜单都加了「配置今日作业」。
- 竖版/横条都常驻托盘，任务栏与 Alt+Tab 不再显示课表；×/— 改为收进托盘。
- 版本 8.0（程序/标题/托盘/安装器/About）。
- 自动更新死循环修复：安装位置改到 `C:\ProgramData\WwxAutoSchedule` + Users Modify；
  装前探权限、同版本最多装 2 次、成功即清 meta/zip、失败重启带 `--skip-auto-update`。
  详见 `_docs/changes/2026-12-12-自动更新死循环修复.md`。
- 测试：`tests/test_80_evening.py` 10 项 + `tests/test_updater_script.py` 11 项 + 回归全绿。
- 产物：`dist\update_v8.0.zip`、`dist\WwxAutoSchedule_Setup_v8.0.exe`（未做联网包）。

### v7.8 本轮新增/修复（2026-12-04）

- 换课/调课按“第几节”定位（修同名课只改第一节）；新增“本周两天互换”。
- 日期/单双周每秒校准；校时改对日期后课表与壁纸同步更新。
- 设置窗口 25 秒自动关闭；只有主窗口置顶，工具窗口可被遮挡。
- 壁纸删空自动回退内置风格；改课/切日期后壁纸即时刷新；壁纸模式迁入壁纸管理。
- 配色 26 套浅色 + 10 套模板 + 随机浅色 + 取色器；自定义只填 7 色。
- 创建课表触屏滚动/大按钮；晚自习时间 + 旧 JSON 补录提示。
- 新增 `ui/homework_window.py` + `core/homework_store.py`：次日课程、当日作业、`_` 占位符常用语。
- 已过课程可点击配作业；“查看明日课表”换成“查看今日作业”。
- 自动关机仅保留关机时段（修 `QFormLayout` 缺失导致添加无反应），触屏适配。
- 横版可调高度/缩放/透明度；鼠标穿透（`WS_EX_LAYERED | WS_EX_TRANSPARENT`）+ 托盘恢复。
- 自动更新 6h→30min；手动检查更新加固；全局异常日志。
- 测试：`tests/test_78_features.py` 9 项、壁纸/UI/更新回归全绿。

---

## 2. 版本与发布物（v7.8 待发布，发布后补资产大小/SHA-256）

| 项 | 值 |
|---|---|
| 仓库 | `Wei-Wei-Xuan/WwxAutoSchedule`（public） |
| Release | `v7.8`：<https://github.com/Wei-Wei-Xuan/WwxAutoSchedule/releases/tag/v7.8> |
| 更新包 | `update_v7.8.zip`，117.1 MB，SHA-256 `a0764f12f794be0d…` |
| 离线安装包 | `WwxAutoSchedule_Setup_v7.8.exe`，117.4 MB（自研安装器） |
| 联网安装包 | `WwxAutoSchedule_WebSetup_v7.8.exe`，335 KB（运行时下载最新版） |
| 备用清单 | `latest.json`、`update_v7.8.zip.sha256` |

已发布并验证资产：<https://github.com/Wei-Wei-Xuan/WwxAutoSchedule/releases/tag/v7.8>
（update_v7.8.zip 122,736,031 B / Setup 123,071,399 B / WebSetup 343,040 B）。
v7.6 的真机安装成功记录仍有效（自研安装器、快捷方式、壁纸功能都正常）。

---

## 3. 更新链路（最重要）

```
启动 45s 后首次检查，之后每 30min ±5min（7.8 起）
→ GET api.github.com/repos/<repo>/releases/latest
→ 版本比较（version.py 的 APP_VERSION / config.app_version）
→ asset 接口 302 到 CDN（不经过 github.com）
→ 24 路 Range 并发下载 → .part → SHA-256（= asset.digest）
→ 写 meta.json + pending_version
→ 下次启动 check_for_updates_local() 解压/备份/原子替换/applied.json → 重启
```

- 模式 **`download_only`**：下载不重启，下次开机装；
- 没有 `digest` 拒绝更新；下载成功**不改版本号**；
- 客户端 HTTPS 用 **Windows 证书库**（`utils/net_tls.py`），兼容 Watt Toolkit/学校 TLS 审计；
- 系统时间错会让 TLS 失败 → `utils/time_sync.py` 启动校时。

关键文件：`update/github_source.py`、`github_download.py`、`github_updater.py`、
`utils/net_tls.py`、`utils/time_sync.py`、`version.py`。

---

## 4. 安装包

| 类型 | 脚本 | 产物 | 说明 |
|---|---|---|---|
| 离线 | `packaging/make_setup.py` | 117 MB | `Installer.cs` 编译的 stub + 尾部附加 `update_vX.zip` |
| 联网 | `packaging/make_web_setup.py` | 335 KB | 运行时装最新版；单流下载，慢网慢 |
| 卸载 | `Uninstaller.cs` | — | 安装时写到 `{app}\uninstall.exe` |

**Inno Setup 已弃用**：在本机/部分 Windows 上创建临时目录或写 Program Files 被拒（Error 5），
NSIS 同样失败。安装器源码在 `packaging/installer/`。

---

## 5. 未验证 / 待真机（L3）

1. **联网安装包**双击安装（本机命令行令牌被降权，装不了 Program Files）；
2. **v7.7 自动更新全流程**：发新版 → 旧客户端 6 小时内自动下载 → 重启 → 版本变新；
3. 开机校时的 SYSTEM 计划任务是否注册成功（本机无法创建计划任务）；
4. 多机并发下载对学校出口的影响；
5. `smoke_ui_offscreen` / `test_wallpaper_manager` 的界面项仍需真机点一遍。

---

## 6. 已知坑（别重复踩）

1. **执行环境受限**：见 `AGENTS.md` 5.1——命令行起安装器/.NET/Nuitka onefile 会被拦，
   **立即交用户双击，别换工具硬试**。
2. **不要用 `browser_download_url` 下载**：它指向 `github.com`，很多网络不通；
   用资产接口 `Accept: application/octet-stream` 拿 302。
3. **不要用 certifi-only** 校验 HTTPS：学校 TLS 审计/加速器会失败，必须走系统证书库。
4. **版本号三处一致**：`version.py`、tag、资产名（`^update_v\d+(\.\d+)*\.zip$`）。
5. **下载成功不等于更新成功**：只有 `applied.json` 出现才算。
6. `%APPDATA%\WwxAutoSchedule\network\outbox.json` 是发件箱；消息延迟先看它。
7. `ifaddr` 可选；Nuitka 必须 ASCII 路径。
8. 新旧版本混跑时 12346 实时聊天不通（T4 协议变更），发布说明要写清。

---

## 7. 环境事实（2026-11-28 实测）

| 项 | 值 |
|---|---|
| Python | 3.11.5 |
| PyQt5 | 5.15.11 |
| Nuitka | 4.1.3（构建约 14 分钟，产物 181 MB） |
| 安装器编译 | .NET Framework 4.8 的 `csc.exe`（`C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`） |
| Inno Setup | 已装但**不可用**（环境拦截） |
| 网络 | `github.com` 时常不通；`api.github.com` 通；Watt Toolkit 会把 api.github.com 劫持到 127.0.0.1（自签证书） |
| 下载速度 | 单流 30–300 KB/s；24 线程并发约 1 MB/s |

复跑 L2：

```powershell
cd D:\WwxAutoSchedule
python tests\test_github_source.py
python tests\test_github_download.py
python tests\test_time_sync.py
python tests\smoke_github_updater.py
python tests\test_updater_script.py
python tests\test_lan_network.py
python tests\smoke_network_manager.py
python tests\e2e_two_nodes.py
python tests\smoke_ui_offscreen.py
python tests\test_wallpaper_manager.py
```

---

## 8. 下一步

1. 用户在真机试**联网安装包**；
2. 发 **v7.7**（随便改一处）验证自动更新，按 `_docs/RELEASE.md` 走；
3. 视情况验证开机校时任务；
4. 可选优化：更新包瘦身/增量（当前 117 MB，主要被 43 张壁纸占）。
