# 待办（TODO）

> 规则：一次只推进一项。完成的移到「已完成」并附 commit。
> **每次开新会话，我先读这里。**

---

## 进行中

### T5 · GitHub Releases 自动更新 ✅ v7.6 已发布，链路已打通（待真机验收）

**已完成（2026-11-28）**

- 方案：`_docs/design/T5-调研-GitHub自动更新.md`（第 13 节）
- 实施记录：`_docs/changes/2026-11-28-GitHub自动更新接入.md`
- 新增：`version.py`、`utils/version_utils.py`、`utils/time_sync.py`、`utils/net_tls.py`、
  `update/github_source.py`、`update/github_download.py`、`update/github_updater.py`、
  `packaging/make_release.py`、`packaging/publish_release.py`
- 改动：`update/updater.py`（meta 写入 / 本地安装 / 剩余空间）、
  `core/config_manager.py`（github_update 默认值）、`main.py`（版本同步 / 调度 / 校时）、
  `ui/settings.py`（作者窗口三个按钮）
- 交互：`download_only`（下载完下次启动装），一体机晚上关机 → 第二天生效
- 无需镜像：走 `api.github.com` 资产接口 302 到 CDN，24 线程 110 MB/118 s
- TLS：`utils/net_tls.py` 用 Windows 证书库（本机 Watt Toolkit 自签证书 / 学校 TLS 审计都能过）
- 仓库：`https://github.com/Wei-Wei-Xuan/WwxAutoSchedule`（public，main）
- 代码已提交并推送（`1189108`，T5 + T6）
- **v7.6 已发布**：`https://github.com/Wei-Wei-Xuan/WwxAutoSchedule/releases/tag/v7.6`
  - `update_v7.6.zip`（116.9 MB，SHA-256 `05b8fe19…`）
  - `WwxAutoSchedule_Setup_v7.6.exe`（**117.2 MB，自研安装器**；用户已在真机安装成功）
  - `WwxAutoSchedule_WebSetup_v7.6.exe`（**335 KB，联网安装器**，安装时下最新版）
  - `latest.json` / `.sha256`
  - 客户端 `fetch_latest` 实测看到 7.6 + digest；24 线程分段下载实测通过（见 changes 第 12 节）
- **Actions 自动发布**：`.github/workflows/release.yml`（打 `v*` tag 即构建并发布）
- 测试：新增 28 个 L2 + 6 项冒烟；T4/T6 回归全绿

**待用户（L3）**

1. 真机装 `WwxAutoSchedule_Setup_v7.6.exe` → 看设置里版本号是否 7.6；
2. 改一行代码发 v7.7（或先打 tag 试 Actions）→ 客户端 6 小时内自动下载 → 重启后版本变新；
3. 校时计划任务在真机是否注册成功（本机沙箱禁 `schtasks`，只能到现场验）。

### T6 · 壁纸导入模块（阶段 1）✅ 代码完成，待 L3 真机验收

**已完成（2026-11-27）**

- 新增壁纸管理窗口：拖拽 / 多选图片 / 选择文件夹 / 缩略图列表 / 删除 / 保存并应用
- 导入时按当前屏幕物理分辨率裁切、缩放、转 JPEG，存到
  `%APPDATA%\WwxAutoSchedule\wallpaper_styles\custom\`
- `wallpaper_engine` 同时加载 AppData 用户风格 + Resource 内置风格，用户风格优先
- 文字字号/发光/描边按背景图高度等比换算（1600 高设计稿），解决不同分辨率文字大小不一致
- 工具窗口统一改为独立顶层 + 非模态 + 同 key 复用（设置 / 外观 / 壁纸管理）
- L1：编译 + pyflakes 通过
- L2：`tests/test_wallpaper_manager.py` 全绿，`smoke_ui_offscreen.py` 仍全绿
- 详情：`_docs/changes/2026-11-27-壁纸导入与窗口独立.md`

**待用户真机验收（L3）**

1. 设置窗口开着时主窗口仍可点击、可调课
2. 设置 → 壁纸管理两层窗口独立操作
3. 拖拽/文件夹/中文名/手机竖拍照片
4. 保存并应用后立即换壁纸、下一节课自动轮播下一张
5. 1366×768 / 1080p / 2K / 4K 文字占比一致
6. 打包后 AppData 用户壁纸与 Resource 内置风格都能读

**阶段 2（下一步，用户逐步监督）**

- [ ] "仅渲染字体"新模式：不修改当前桌面壁纸、不显示主窗口，只把课表文字渲染到屏幕上
  - 先出技术方案：透明置顶覆盖层 + 点击穿透 + 与主窗口/壁纸引擎的开关关系
  - 再实现、再验收，不一次做完

---

## 下一轮从这里开始

### T4 · 局域网通信模块优化 ✅ 代码已完成，待 L3 真机验收

**已完成（2026-11-27）**

- 调研与选型：`_docs/design/T4-调研-局域网选型.md`
- 重写：`network/` 全部 + `update/updater.py` + `main.py` + 3 处调用方
- 根因/改动/验证：`_docs/changes/2026-11-27-局域网通信重写.md`
- L1：54 py 全量编译 + 导入 + pyflakes 通过
- L2：`tests/` 下 5 个脚本全绿（39 单元 + 4 更新脚本 + 3 冒烟，含双进程联调）

**待用户真机验收（L3）**

1. 双机发现 / 聊天 / 离线补发 / 广播 ACK
2. 远端日志拉取
3. **推送更新全流程**（重点）
4. 断网后续传
5. 打包后更新脚本分支
6. 跨盘安装替换

**遗留小项（不阻塞验收）**

- [ ] 安装包增加 Windows 防火墙入站规则（12345/UDP、12346/TCP、12347/TCP）
- [ ] `README.md` 第 6 章网络架构描述仍是"TCP 自定义协议"，需同步为 HTTP
- [ ] 混合版本期间聊天不可用，需在发布说明里写清楚

---

### T5 · 自动更新模块优化 ★优先级 1（与 T4 同重量）

**阶段 1：调研**
- 候选：`python-tuf` / `tufup`（TUF 可信更新框架）、Sparkle 的 appcast 理念、`zsync`/`bsdiff`（增量）、`requests` 断点续传
- 目标形态：全量 ZIP（保底） + 增量/断点续传（加速） + 失败回滚（已具备）
- 现有实现：`Schedule7.5/update/updater.py`（1,015 行），已具备 SHA-256 校验、
  `.part` 断点续传、临时文件原子重命名、备份 2 份、蓝绿替换、`applied.json` 版本回读

**产出**：`_docs/design/T5-调研-自动更新选型.md`

**特别提醒**：`updater.py` 是唯一能把程序改坏的单点，任何改动都必须先有回滚方案。

---

## 小需求（排队）

- [ ] **T3 壁纸可视化配置器**（独立工具，导出 `style.json`）
  - 前置：对齐 `core/wallpaper_engine.py` 的 7 个字段渲染口径
  - 验收：调参 → 实时预览 → 导出 → 丢进 `Resource/wallpaper_styles/<新风格>/` 后主程序识别

## 待确认

- [ ] `swap_course_dialog.py` 缺 `QFrame` / `QWidget` 两个 import → 点"替换课程（修改数据）"必然 NameError（被 try/except 吞掉，表现为点了没反应）。**修只要 2 个词**
- [ ] `_replace_in_list` 只替换首个同名课 → 一天两节同名课时，显示变了、数据没变（用户决定不修）
- [x] ~~`SettingsWindow` 每次点击都 new 一个~~ → 2026-11-27 改为 `window_registry` 同 key 复用，不再叠窗
- [ ] `core/file_utils.py`(29 行) 是否死代码（无 `.pyc`，疑似从未 import）
- [ ] `ui/dialogs/swap_with_day_dialog.py`(183 行) 是否已接入（无 `.pyc`）
- [ ] README 缺 v6.2 / v6.5；多分辨率适配是 v5.1 还是 v5.6（三处矛盾）
- [x] `protocol.py` 消息类型实际数量 → 实测 **20 种**（旧文档称 21，T4 已更正）
- [ ] `nuitka-crash-report.xml`(578 KB) 的崩溃原因
- [ ] 管理员密钥硬编码（`2025010797@wwx`）是否改为可配置
- [ ] `update/manifest_builder.py`(106 行) 已废弃，是否删除
- [ ] `packaging/Setup.iss` 用绝对路径 `D:\Schedule7.5`，是否改为相对路径

---

## 已完成

- [x] 2026-11-27 · **T6 阶段 1：壁纸导入模块 + 工具窗口独立化**（未提交；L1/L2 通过，L3 待验收）
- [x] 2026-11-27 · **"仅当天"换课永久生效** → 改为 config.json 当日覆盖层（`784e938`）
- [x] 2026-11-27 · **换课弹窗 15s / 设置窗口 45s 自动关闭**（`784e938`）
- [x] 2026-11-27 · 分析记录落盘 `_docs/changes/2026-11-27-换课与弹窗修复.md`
- [x] 2026-11-27 · 打包环境实测 → `_docs/BUILD.md`（Nuitka 4.1.3 ✅ / Inno Setup 未装 / 沙箱禁写 D: 与 %LOCALAPPDATA%）

- [x] 2026-11-22 · git 基线 `85311d6`
- [x] 2026-11-22 · `_docs/` 三件套
- [x] 2026-11-22 · 工作区分类归档 `a0ddfa1`（67 项全部识别为重命名）
- [x] 2026-11-22 · `AGENTS.md` + `_docs/WORKFLOW.md` 规范体系
