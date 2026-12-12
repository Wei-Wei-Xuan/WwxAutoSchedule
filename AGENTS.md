# Wwx 自动课表 · 项目说明

> 这是新会话的**唯一入口**。读完本文件，再按需读 `_docs/` 里的细节。
> 最后更新：2026-11-27 ｜ 维护人：Wwx ｜ 维护方式：每次任务结束更新第 7 节。

## 1. 这是什么

面向中学班级的 Windows 桌面课表工具。Python 3.11 + PyQt5，约 **21,000 行 / 62 个 py**。
功能：双模课表（竖版/横条）、四风格壁纸引擎、电源调度、单双周、换课调课、本周两天互换、晚自习/作业窗口、局域网通信、管理员远程管控、全量 ZIP 自动升级、GitHub 静默更新、意见反馈。
当前版本 **v8.0**（7.8 完成晚自习/作业、日期校准、换课修复、横版缩放/穿透；
8.0 完成晚自习自动横版、作业滚动字幕、托盘常驻、去任务栏图标）。代码是唯一真相，
README 与 PPT 部分内容停留在旧版本。

## 2. 目录

| 路径 | 说明 | 可写 |
|---|---|---|
| `Schedule7.5/` | 主程序源码，**唯一该改代码的地方** | ✅ |
| `_docs/` | 项目地图、工作流、决策、待办、设计文档 | ✅ |
| `packaging/` | 安装器源码（C#）、Nuitka/发布脚本、Inno 遗留文件 | ✅ |
| `tests/` | L2 自动化测试（网络 / 更新 / UI 冒烟）+ 手工测试脚本 | ✅ |
| `sandbox/` | 与项目无关的 HTML 小游戏 | ❌ |
| `archive/` | 历史版本与旧素材，**只读** | ❌ |

主程序分层：`core`(业务) / `ui`(界面) / `network` / `admin` / `update` / `hardware` / `utils`。
完整模块表、行数、端口、数据流见 **`_docs/PROJECT_MAP.md`**。

## 3. 启动与打包

```bash
cd Schedule7.5 && python main.py          # 需要 PyQt5
```
- 打包：Nuitka standalone，**必须全英文路径**（中文路径必失败）。命令见 `README.md` 第 11 节。
- **发版完整流程见 `_docs/RELEASE.md`**（构建 → 三种安装包 → 上传 → 验证 → 回滚）。
- 用户数据：`%APPDATA%\WwxAutoSchedule\`（config.json / logs / update / messages.db）
- 运行期诊断入口：`%APPDATA%\WwxAutoSchedule\logs\app.log`（实时落盘）

## 4. 铁律

1. **不改 `Schedule7.5/` 内部目录结构**——相对路径被 Nuitka 打包与 `Resource/` 依赖。
2. **`archive/`、`sandbox/` 只读**，不要"顺便整理"。
3. **不顺手重构、不实现没被要求的功能**；改动范围等于任务范围。
4. **不删除文件**；需要删先问。
5. 不改 `Resource/` 下已有图片，不动许可证文本。
6. 借鉴外部代码必须先看许可证：**只允许 MIT / Apache-2.0 / BSD**，**禁止 GPL / AGPL**（本项目是 MIT + 署名条款，GPL 会传染）。

## 5. 工作方式

- **一轮一个可验收任务**。先给方案（改哪个文件/函数），确认后再动手。
- 改完报 **`文件:行`** 级 diff 摘要，并说明验证等级：
  - **L1** 语法/导入检查（我独立完成）
  - **L2** 纯逻辑无头调用（我独立完成）
  - **L3** 真机界面 / 双机联调 / 打包（需用户配合）
- 读代码先 `grep` 定位再读片段；**禁止整树通读**。
- 每轮结束更新 `_docs/TODO.md` 的「进行中」与本文件第 7 节。

### 5.1 执行环境的硬限制（2026-11-28 实测，**遇到就停，别重试**）

本工作区被 Windows 安全功能监视，**从这边命令行启动的子进程**可能被降权/拦截：

- Inno Setup / NSIS 安装器：创建临时目录或写 Program Files 报 `Error 5 拒绝访问`；
- .NET 程序：进程被降到"中完整性"，写 `C:\Program Files` 被拒；
- Nuitka onefile：往 `%TEMP%` 解压自己的 DLL 被拒；
- `schtasks` 创建计划任务也可能被拒。

**但用户双击安装包是正常令牌，实测可以安装成功。**

规则：
1. 出现"命令行能写 D 盘、不能写 C 盘 / 临时目录 / HKLM"这类现象，**立即停止**，
   把错误原文交给用户，请他手动双击 / 复制 / 安装；
2. 不要为了绕过限制连续换工具（Inno→NSIS→MSI→自研）反复烧时间；
3. 需要写系统目录、注册表、计划任务的操作，直接请用户确认后手动做。

## 6. 细节入口

**新会话 / 换工作区后，先读 `_docs/HANDOFF.md`**（一页看懂现状、未验证项、下一步、已知坑）。

| 文件 | 内容 |
|---|---|
| `_docs/HANDOFF.md` | **交接单**：现状、进度、未验证事项、已知坑、环境事实、迁移说明 |
| `_docs/PROJECT_MAP.md` | 模块地图、行数、端口、数据流、文档与代码的不一致清单 |
| `_docs/WORKFLOW.md` | 工作流细则、开场白模板、回滚方法、常见坑 |
| `_docs/DECISIONS.md` | 已定决策，**不要重新讨论** |
| `_docs/TODO.md` | 当前任务、下一步、待确认事项 |
| `_docs/design/` | 网络模块相关设计与历史说明 |
| `_docs/changes/` | 历次修复的根因、设计、验证与未验证点（**复查时先读这里，别重读源码**） |
| `_docs/BUILD.md` | 打包工具链现状、沙箱限制、Nuitka 与 Inno Setup 的确切命令 |
| `_docs/RELEASE.md` | **发版操作手册**：版本号、构建、三种安装包、发布、验证、回滚、故障表 |

## 7. 当前状态

> **工作区已迁移**：2026-11-27 从 `E:\Programming\Python\vibe coding课表项目26年暑假项目`
> 复制到 **`D:\WwxAutoSchedule`**（全 ASCII，满足 Nuitka 要求），E 盘保留为备份。

- **上次完成（T4）**：局域网通信模块整体重写
  1. 传输层：自建 TCP 帧 → **HTTP**（12346 消息 / 12347 文件，端口不变）；
  2. 可靠性：持久化发件箱 + `message_id` 去重 + 指数退避；
  3. 文件：`ThreadingHTTPServer` + Range/ETag/416 断点续传，服务常驻；
  4. 更新链路：并发去重、`.part` 续传、服务端探测、多网卡择优、SHA-256、
     `main.exe --run-updater`、等父进程退出、跨盘暂存、`applied.json` 版本回读；
  5. 取证/根因/验证：`_docs/changes/2026-11-27-局域网通信重写.md`；
     选型：`_docs/design/T4-调研-局域网选型.md`。
  L1/L2 全绿；**L3 真机验收待用户**（双机、推送更新全流程、断网续传、打包后分支）。
- **本轮完成（T6 阶段 1）**：壁纸导入模块 + 工具窗口独立化
  1. 新增 `ui/wallpaper_import_window.py`：拖拽 / 多选 / 文件夹 / 列表 / 删除 / 应用；
  2. 新增 `core/wallpaper_manager.py`：按屏幕物理分辨率裁切、缩放、转 JPEG，存 AppData；
  3. `wallpaper_engine` 同时读 AppData + Resource 风格，字号按背景高度等比换算；
  4. 设置/外观/壁纸窗口统一走 `ui/window_registry.py`：独立、非模态、同 key 复用；
  5. 验证：`tests/test_wallpaper_manager.py` 全绿；详情
     `_docs/changes/2026-11-27-壁纸导入与窗口独立.md`。**L3 真机待验收**。
- **本轮完成（T5）**：GitHub Releases 跨网自动更新
  1. 新增 `version.py`（APP_VERSION/GITHUB_REPO，版本唯一真相）、`utils/version_utils.py`；
  2. 新增 `update/github_source.py`（查 latest / 选资产 / digest）、
     `update/github_download.py`（**分段并发 + 断点续传 + SHA-256**）、
     `update/github_updater.py`（6h 调度 / download_only / 限流冷却）；
  3. 关键实测：`github.com` 不通时，走 `api.github.com` 资产接口 302 到 CDN 仍可下载；
     24 线程 110 MB / 118 s（954 KB/s）；
  4. 新增 `utils/time_sync.py`（开机校时）与 `utils/net_tls.py`（Windows 证书库优先，
     兼容 Watt Toolkit / 学校 TLS 审计；时间错或证书错都会让 HTTPS 直接失败）；
  5. 设置页「作者及更多」新增：检查更新 / 同步时间 / 开机自动校时；
  6. 发布脚本 `packaging/make_release.py`（ZIP + sha256 + latest.json）；
  7. 验证：新增 28+6 个 L2/冒烟测试全绿，T4/T6 回归全绿。**L3 真机待验收**；
     详情 `_docs/changes/2026-11-28-GitHub自动更新接入.md`。
  8. **v7.6 已发布**：Release 含 `update_v7.6.zip`（116.9 MB）、
     `WwxAutoSchedule_Setup_v7.6.exe`（**117.2 MB 自研离线安装器，用户真机安装成功**）、
     `WwxAutoSchedule_WebSetup_v7.6.exe`（**335 KB 联网安装器**）；
     客户端实测 116.9 MB / 180 s / SHA-256 通过；
     `.github/workflows/release.yml` 已就位（推 `v*` tag 自动构建发布）。
  9. **安装器教训**：Inno/NSIS 在本工作区被环境拦截（见 5.1），改用
     `packaging/installer/*.cs` 自研安装器（csc 编译 + 负载附加），源码与打包脚本已入库。
* **本轮完成（v7.8，2026-12-04）**：按 `TODOList(user).txt` 完成 14 组修复/新增。
  1. 换课/调课按“第几节”定位，修同名课只改第一节；新增“本周两天互换”。
  2. 日期/单双周每秒校准，校时改对日期后课表与壁纸同步刷新。
  3. 设置窗口 25 秒自动关闭；只有主窗口置顶，工具窗口可被遮挡。
  4. 壁纸删空自动回退内置风格；改课/切日期后壁纸即时重算；壁纸模式迁入壁纸管理。
  5. 配色扩到 26 套浅色；自定义配色只填 7 色，新增模板/随机浅色/取色器。
  6. 创建课表触屏滚动 + 大号翻页按钮；新增晚自习时间与旧 JSON 补录提示。
  7. 新增晚自习/作业窗口（次日课程、当日作业、`_` 占位符常用语）。
  8. 已过课程可点击配作业；“查看明日课表”换成“查看今日作业”。
  9. 自动关机仅保留关机时段，修“添加没反应”，触屏适配。
  10. 横版窗口可调高度/缩放/透明度，支持鼠标穿透（ClassIsland 同思路）+ 托盘恢复。
  11. 自动更新 6h→30min，手动检查更新加固，新增全局异常日志。
  12. 版本 7.8；About HTML 补 7.6/7.7/7.8；更新包/离线安装包重新打。
* **本轮完成（v8.0，2026-12-12）**：晚自习横条 + 作业字幕 + 托盘常驻。
  1. `ScheduleManager.get_evening_span/is_in_evening_study`：晚自习跨度含课间；
     `ui/evening_switch.py` 不重启进程直接换窗口，2 秒防抖，旧窗口只 hide+停定时器；
  2. 竖版/白天横条每 5 秒检查晚自习，启动时 `main.py` 也按状态直接建窗口；
  3. `TopBarWindow(evening_mode=True)`：左时间 / 中滚动作业 / 右设置，无课程按钮；
     `ui/marquee.py` 自绘循环字幕（悬停暂停、点击配作业、字号/速度可调且立即生效）；
  4. 空作业显示「点这里配置」；设置窗口第 2 行 + 两个托盘菜单都有「配置今日作业」；
  5. `ui/tray_utils.py` 用 `WS_EX_TOOLWINDOW` 去掉任务栏图标，竖版/横条都常驻托盘，
     `setQuitOnLastWindowClosed(False)`；
  6. 版本 8.0（程序/标题/托盘/安装器/About）；`tests/test_80_evening.py` 10 项 + 回归全绿；
     详情 `_docs/changes/2026-12-12-晚自习横条与托盘.md`，说明 `_docs/releases/v8.0.md`。
  7. 当轮按用户要求只打了本地离线安装包（未推送、未做联网包）；第 10 条已补发。
  8. 补充（同日第二轮）：横条时间右侧「- 距下课/距上课 mm:ss」、上沿 2 px 进度线
     （`ui/progress_line.py`）；作业字幕颜色可调；「作者及更多」不再自动开浏览器。
  9. 自动更新死循环修复（同日第三轮）：根因是装在 Program Files 的普通用户无权替换目录，
     且失败后脚本无条件重启旧版、meta/包不清理；改为安装到 `C:\ProgramData\WwxAutoSchedule`
     + `icacls` 授予 Users Modify，装前探测目录可写，同版本最多自动装 2 次（失败隔离包并
     置 `skipped_version`），确认生效后立即清 meta/zip/计数，失败重启带 `--skip-auto-update`。
     详情 `_docs/changes/2026-12-12-自动更新死循环修复.md`；`tests/test_updater_script.py` 11 项。
  10. **发布 v8.0 到 GitHub（2026-12-12，用户要求联网安装）**：推 `main`，
      创建 Release `v8.0`，上传 `update_v8.0.zip` / `latest.json` /
      `WwxAutoSchedule_Setup_v8.0.exe` / `WwxAutoSchedule_WebSetup_v8.0.exe`。
      联网安装器每次都读 `releases/latest` 下载最新 `update_v*.zip`，所以以后
      只需保留同一个 WebSetup 链接；它本身也带 8.0 的 ProgramData + ACL 修复。
* **下一任务**：真机验收 v8.0（晚自习切换、字幕、托盘、作业入口），
  以及用联网安装器装一次并验证自动更新链路。
* **未完成的小需求**：壁纸可视化配置器（独立工具，导出 `style.json`）。
* **网络注意**：7.6+ 使用同一套 HTTP 协议；更早的 7.5 及以前实时聊天不通，
  发布说明必须写清。`ifaddr` 是可选依赖（MIT），没装也能跑。
