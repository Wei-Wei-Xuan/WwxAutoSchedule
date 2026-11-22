# Wwx 自动课表 7.5 完整说明文档

> **给开发者与 AI 助手的提示**
> - 新会话必读入口：**`AGENTS.md`**（铁律、目录、当前任务）
> - 工作流与开场白模板：**`_docs/WORKFLOW.md`**
> - 模块地图与人尽皆知的坑：**`_docs/PROJECT_MAP.md`**
> - 任务队列：**`_docs/TODO.md`**
> - 本文件描述功能与用法；**与代码冲突时以代码为准**。

---

## 1. 项目概述

Wwx 自动课表是一款面向中学班级的桌面课表辅助工具，支持竖版与横条两种显示模式，自动切换壁纸、显示当前课程、提供自动关机调度、局域网通信、管理员远程管理等丰富功能。

**版本 7.5 在 7.3/7.4 的基础上，进一步提升了稳定性，并完善了文档体系：**

| 优化项 | 说明 |
|--------|------|
| **壁纸风格精简** | 保留漫画风、中国风、赛博朋克风、宇宙风四种风格，移除冗余风格 |
| **日志系统增强** | 增加 `FlushingFileHandler`，每条日志立即落盘，避免崩溃时日志丢失 |
| **更新器健壮性** | 下载改用临时文件 + 原子重命名，解决文件占用问题；`UpdateWorker` 全局异常捕获；强制删除重试机制 |
| **资源清理完善** | `aboutToQuit` 超时保护，显式停止 `admin_auth` 和 `power_scheduler` 后台线程 |
| **网络模块稳定性** | `BroadcastServer`、`FileServer`、`MessageServer` 的 `stop()` 方法统一增加线程等待超时，确保资源彻底释放 |
| **管理员认证优化** | `AdminAuth.stop()` 方法正确停止 U 盘扫描定时器 |
| **文档完善** | 新增版本迭代历程、壁纸风格增添流程等章节 |

**版本号说明**：7.4 为内部优化版本（稳定性提升），7.5 为正式发布版本，包含 7.4 的所有改进。

---

## 2. 核心功能

| 功能模块 | 说明 |
|---------|------|
| **课表展示** | 竖版/横条两种窗口，实时显示当日课程及当前课程状态 |
| **壁纸引擎** | 支持漫画风、中国风、赛博朋克风、宇宙风四种风格，每节课自动切换 |
| **电源调度** | 可视化设置自动开关机时段，支持推迟、取消等交互 |
| **单双周支持** | 支持开学日期法或当前周数法判定单双周，课表自动切换 |
| **换课与调课** | 点击课程按钮可快速替换为其他课程，支持仅当天或全部周 |
| **倒计时工具** | 内置高考/中考及自定义日期倒计时 |
| **局域网通信** | UDP 广播发现、TCP 即时通讯、管理员认证、远程日志、消息同步 |
| **自动升级 (7.3+)** | 管理员上传全量 ZIP，客户端自动下载、验证、安装；支持离线启动时自动应用已下载更新；失败时自动回滚 |
| **意见反馈** | 普通用户可向管理员发送消息，管理员可群发、查看日志等 |

---

## 3. 快速开始

### 3.1 首次运行
- 程序自动检测是否为首次运行，弹出**欢迎向导**（7 步配置）。
- 向导引导您完成：班级选择 → 安全软件白名单 → 课表创建/导入 → 壁纸偏好 → 实用技巧 → 完成配置。

### 3.2 课表创建
- 在课表编辑器中填写年级、班级、课程时间（早读、上午、下午）、每日课程等内容。
- 支持导入现有课表 JSON 文件进行微调。
- 保存后程序自动重启，加载新课表。

### 3.3 日常使用
- **竖版窗口**：右侧显示课程按钮，点击可换课；点击“上午”弹出菜单（切换星期、替换课程、查看明日课表）；点击“下午”随机更换主题配色。
- **横条窗口**：顶部横条显示课程缩写，点击课程弹出下拉菜单换课；点击“上/下”按钮可切换星期或查看明日课表。
- 自动壁纸切换：根据当前课程或下一节课在壁纸上显示文字，放学后显示班级名称。

---

## 4. 配置文件与数据存储

所有用户数据均保存在 `%APPDATA%\WwxAutoSchedule\` 目录下（Windows），包括：

| 文件/目录 | 说明 |
|-----------|------|
| `config.json` | 统一配置管理（窗口模式、主题偏好、壁纸设置、电源调度、显示星期覆盖、**app_version**、**manual_admin** 等） |
| `last_schedule_path.json` | 记录当前使用的课表文件路径 |
| `messages.db` | SQLite 数据库，存储局域网聊天消息（管理员模式） |
| `logs/app.log` | 滚动日志文件（保留最近 7 天，使用 FlushingFileHandler 实时落盘） |
| `update/` | 升级相关文件 |
| `update/meta.json` | 升级元数据（版本号、ZIP文件名、SHA-256、大小、时间戳） |
| `update/update_v{version}.zip` | 全量升级包 |
| `update/download/` | 临时下载和解压目录 |
| `update/backup/` | 自动保留最近 2 次更新前的版本备份 |

### 4.1 `config.json` 主要字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `window_mode` | string | `"vertical"` 或 `"topbar"` |
| `app_version` | string | 当前程序版本号（如 `"7.5"`） |
| `display_week_override` | int | 手动覆盖的星期（0=自动） |
| `theme_preferences.font_weight` | string | `"light"`/`"medium"`/`"bold"` |
| `wallpaper.mode` | string | `"random"`/`"custom"` |
| `wallpaper.text_only` | bool | 是否仅渲染文字（保持原壁纸） |
| `wallpaper_enabled` | bool | 壁纸功能总开关 |
| `original_wallpaper` | string | 原始壁纸路径（用于恢复） |
| `power_schedule.enabled` | bool | 自动开关机启用状态 |
| `power_schedule.segments` | array | 时段列表 `[{start, end, state}]` |
| `manual_admin.is_set` | bool | 是否设置了固定管理员 |
| `manual_admin.admin_id` | string | 固定管理员 ID |
| `manual_admin.admin_ip` | string | 固定管理员 IP |
| `manual_admin.config_version` | int | 管理员配置版本号（同步用） |
| `class_name` | string | 班级名称 |

---

## 5. 模块详解

### 5.1 核心层（`core/`）

| 文件 | 职责 |
|------|------|
| `config_manager.py` | 配置读写、迁移、主题偏好、壁纸状态、星期覆盖、应用版本号管理、手动管理员配置 |
| `schedule_manager.py` | 课表加载/保存、单双周计算、当前/下一节课判定、放学状态判断 |
| `wallpaper_engine.py` | 壁纸风格加载、图片渲染、轮换管理，支持文字叠加 |
| `power_scheduler.py` | 后台线程检测关机时段，发射信号与主窗口交互 |
| `weather.py` | 通过 Open-Meteo API 获取天气信息 |

### 5.2 UI 层（`ui/`）

| 文件 | 职责 |
|------|------|
| `base_window.py` | 无边框窗口基类，封装标题栏、拖动、主题刷新 |
| `theme_manager.py` | 主题配色管理（内置 16 套 + 自定义），字体粗细控制 |
| `main_window.py` | 竖版主课表窗口，集成壁纸引擎、电源调度、换课逻辑 |
| `topbar_window.py` | 横条版主窗口，显示课程缩写、支持菜单操作 |
| `settings.py` | 设置窗口，含所有工具入口（课表编辑、倒计时、外观、电源、意见反馈） |
| `schedule_creator.py` | 一体化课表录入窗口，支持导入/微调 |
| `welcome_wizard.py` | 新用户 7 步配置向导，多进程启动课表编辑器 |
| `power_schedule_window.py` | 自动开关机可视化设置（时间轴拖拽） |
| `countdown.py` | 倒计时工具（添加/删除自定义日期） |
| `shutdown_dialog.py` | 关机倒计时确认对话框（30 秒倒计时） |
| `theme_preferences_window.py` | 外观设置（主题管理 + 壁纸设置） |
| `admin_window.py` | **管理员窗口**：上传新版本（ZIP + 版本号输入）、推送更新、远程日志、广播、管理员设置 |
| `admin_status_bar.py` | 管理员窗口顶部状态栏（广播确认进度、在线统计、配置版本号） |
| `feedback_window.py` | 意见反馈窗口（普通用户模式） |
| `dialogs/` | 独立对话框：切换星期、替换课程、查看明日课表等 |

### 5.3 硬件/系统层（`hardware/`）

| 文件 | 职责 |
|------|------|
| `system_utils.py` | 封装 Windows API：设置壁纸、开机自启（启动文件夹快捷方式）、获取空闲时间、推算考试日期、重启程序 |

### 5.4 工具层（`utils/`）

| 文件 | 职责 |
|------|------|
| `file_utils.py` | 资源/数据路径获取、JSON 安全读写（多编码回退） |
| `logger.py` | 统一日志系统（文件滚动、控制台输出；**7.5 新增 FlushingFileHandler**） |

### 5.5 网络通信（`network/`）

| 文件 | 职责 |
|------|------|
| `protocol.py` | 定义消息类型、JSON 格式 |
| `broadcast_server.py` | UDP 广播（在线宣告、心跳、离线宣告、管理员状态广播）。**7.5 改进**：`stop()` 等待线程结束，定时器停止健壮化 |
| `message_server.py` | TCP 点对点消息服务（单聊/群发、离线消息）。**7.5 改进**：`stop()` 等待所有线程结束 |
| `file_server.py` | HTTP 文件服务（管理员启动，提供升级 ZIP 文件）。**7.5 改进**：`stop()` 等待线程结束并取消自动关闭定时器 |
| `client_manager.py` | 维护在线客户端列表（含管理员标志、最后在线时间），支持固定管理员（primary_admin） |
| `network_manager.py` | 统筹启动/停止所有网络服务；**7.5 新增** `_auto_save_message()` 自动保存收到消息到数据库 |

### 5.6 管理员模块（`admin/`）

| 文件 | 职责 |
|------|------|
| `admin_auth.py` | U盘密钥验证（扫描可移动驱动器，校验 `课表.txt`）。**7.5 改进**：增加 `stop()` 方法停止扫描 |
| `message_store.py` | SQLite 消息持久化（存储、查询、标记已读、`is_synced` 同步标记） |
| `broadcast_manager.py` | 广播与 ACK 管理（发送广播、收集确认、超时重发 10 秒/最多 3 次，保留最近 10 条历史） |
| `log_service.py` | **后台日志服务**（静默响应 `ADMIN_LOG_REQUEST`，读取最近 7 天日志合并后通过 HTTP 提供下载，限制 5MB） |

### 5.7 自动升级（`update/`）

| 文件 | 职责 |
|------|------|
| `manifest_builder.py` | **【7.3 废弃】** 增量清单生成，不再被调用，仅作历史保留 |
| `updater.py` | **【7.3 完全重写，7.5 进一步增强】** 全量 ZIP 升级核心：<br>• `_download_full_zip()`：流式下载 + SHA-256 校验，**使用临时文件 + 原子重命名**<br>• `_extract_zip()`：解压到临时目录<br>• `_do_update()`：下载 → 解压 → 备份 → 替换<br>• `check_for_updates_local()`：基于 `meta.json` + 本地 ZIP 的启动自检，**增加哈希验证和残留清理**<br>• `apply_update()`：创建子进程脚本执行蓝绿部署<br>• **7.5 改进**：`UpdateWorker` 全局异常捕获；`_force_delete_file()` 重试 3 次；原子重命名失败后自动降级覆盖模式 |

---

## 6. 局域网通信与自动升级（详细）

### 6.1 通信架构
- **UDP 广播（端口 12345）**：在线宣告、心跳（5s）、离线宣告、管理员状态广播（含更新信息）。
- **TCP 消息（端口 12346）**：点对点消息、管理员广播（`ADMIN_BROADCAST`）、广播 ACK 确认、管理员同步、远程日志请求/响应。
- **HTTP 文件服务（端口 12347）**：管理员启动，提供全量 ZIP 升级包下载（支持断点续传）。

### 6.2 通信机制
- **防伪造**：UDP 广播包中可携带标识字段，接收方可根据发送方身份进行基础过滤（无加密签名）。
- **可靠传输**：TCP 消息为即时通信，管理员广播引入 `BROADCAST_ACK` 确认机制（10 秒超时，最多重发 3 次）。
- **离线消息**：目标离线时消息暂存，上线后自动推送。
- **升级安全**：升级包采用 SHA-256 校验，客户端验证哈希匹配后才进行安装；更新失败时自动回滚至备份版本。

### 6.3 管理员认证
- 插入 U 盘，扫描根目录下的 `课表.txt`，内容与硬编码密钥 `"2025010797@wwx"` 比对。
- 验证通过即进入管理员模式，自动弹出管理员窗口；移除 U 盘则自动退出管理员模式并关闭窗口。

### 6.4 消息存储
- SQLite 表 `messages` 存储所有聊天记录，支持未读计数、同步标记（`is_synced`）。
- **消息自动保存**：`NetworkManager._auto_save_message()` 确保即使未打开任何 UI 窗口，消息也会持久化到数据库。

### 6.5 广播管理
- 管理员发送广播后，`AdminBroadcastManager` 跟踪每个在线客户端的 ACK 确认状态。
- 10 秒内未收到 ACK 则重发，最多 3 次；30 秒超时放弃。
- 状态实时显示在管理员窗口顶部状态栏。

### 6.6 远程日志
- 管理员在管理员窗口选择目标班级，点击“远程日志”，选择保存目录后发送 `ADMIN_LOG_REQUEST`。
- 目标客户端（普通用户或管理员）的 `LogService` 静默响应，读取本地最近 7 天日志合并，通过 HTTP 文件服务器提供下载。
- 日志大小限制 5MB，超过则截断。

### 6.7 自动升级流程（7.5 全量ZIP版）

#### 管理员上传流程
1. **打包**：使用 Nuitka 打包，得到 `main.dist` 文件夹。
2. **压缩**：将 `main.dist` 压缩为 ZIP 文件。
3. **上传**：在管理员窗口点击“上传新版本”，选择 ZIP 文件，输入版本号。
4. **自动完成**：
   - 程序自动计算 ZIP 的 SHA-256 哈希。
   - 将 ZIP 重命名为 `update_v{版本号}.zip` 并复制到 `update/` 目录。
   - 生成 `meta.json`（含版本号、ZIP名、哈希、大小、时间戳）。
   - 更新本地 `config.json` 中的 `app_version`。
   - 启动文件服务器（若未启动）。
   - 启用“推送更新”按钮。

#### 客户端更新流程
1. **接收广播**：客户端收到 `ADMIN_STATUS` 广播，从中提取 `update_version`、`update_zip_name`、`update_sha256`、`server_ip`。
2. **版本比较**：若 `update_version` > 本地 `app_version`，启动后台更新线程。
3. **下载**：从 `http://{server_ip}:12347/{zip_name}` 下载完整 ZIP 到**临时文件** `update_v{version}.zip.tmp`，流式写入并实时校验 SHA-256；下载完成后**原子重命名**为最终 `.zip` 文件。
4. **解压**：将 ZIP 解压到 `update/download/new_version/`。
5. **备份**：调用 `_backup_current_version()` 备份当前程序目录到 `update/backup/`（保留最近 2 次）。
6. **原子替换**：启动子进程脚本，执行蓝绿部署：
   - 尝试 `os.rename(dst, old_dir)`（重试 3 次）。
   - 尝试 `os.rename(new_dir, dst)`（重试 3 次）。
   - 若失败，回滚 `old_dir -> dst`。
   - 若 `os.rename` 全部失败，降级为 `shutil.copytree` 覆盖模式。
   - 清理临时目录，启动新程序。
7. **标记完成**：更新成功后删除 `meta.json` 和 ZIP，更新本地 `app_version`。

#### 【7.5 增强】离线启动自检
1. 客户端离线启动时，检查 `update/meta.json` 是否存在。
2. 若存在且 `update/update_v{version}.zip` 存在且哈希匹配，且版本号高于本地版本。
3. 则直接进入解压 → 备份 → 替换流程（无需网络下载）。
4. 完成后清理元数据和 ZIP 文件。

---

## 7. 依赖关系图（更新至 7.5）

```
main.py (7.5 增加 aboutToQuit 超时保护，faulthandler 启用)
  ├── config.py
  ├── core/config_manager.py                 # 【7.3 新增 app_version；7.5 完善 manual_admin】
  ├── core/schedule_manager.py
  ├── ui/welcome_wizard.py (首次运行，7步配置)
  │    ├── ui/base_window.py
  │    ├── ui/schedule_creator.py
  │    └── hardware/system_utils.py
  ├── ui/schedule_creator.py (首次运行或未找到课表)
  │    ├── ui/base_window.py
  │    ├── ui/theme_manager.py
  │    └── hardware/system_utils.py
  ├── ui/main_window.py 或 ui/topbar_window.py (根据window_mode)
  │    ├── ui/base_window.py
  │    ├── ui/theme_manager.py
  │    ├── ui/settings.py
  │    │    ├── ui/power_schedule_window.py
  │    │    ├── ui/countdown.py
  │    │    ├── ui/theme_preferences_window.py
  │    │    └── ui/feedback_window.py          # 【7.3 适配新版 Updater】
  │    ├── core/wallpaper_engine.py
  │    ├── ui/dialogs/swap_course_dialog.py
  │    ├── ui/dialogs/switch_weekday_dialog.py
  │    ├── ui/dialogs/tomorrow_schedule_dialog.py
  │    ├── core/schedule_manager.py
  │    ├── core/config_manager.py
  │    ├── core/power_scheduler.py
  │    ├── ui/shutdown_dialog.py
  │    └── hardware/system_utils.py
  │
  ├── network/
  │    ├── broadcast_server.py                # 【7.5 改进 stop() 线程等待】
  │    ├── message_server.py                  # 【7.5 改进 stop() 线程等待】
  │    ├── file_server.py                     # 【7.5 改进 stop() 线程等待 + 取消定时器】
  │    ├── client_manager.py
  │    ├── protocol.py                        # 无加密，仅基础协议
  │    └── network_manager.py                 # 【7.5 新增 _auto_save_message】
  │
  ├── admin/
  │    ├── admin_auth.py                      # 【7.5 新增 stop()】
  │    ├── message_store.py
  │    ├── broadcast_manager.py
  │    └── log_service.py                     # 【7.5 新增】后台日志服务
  │
  ├── ui/
  │    ├── admin_window.py
  │    ├── admin_status_bar.py
  │    └── feedback_window.py
  │
  └── update/
       ├── manifest_builder.py                # 【7.3 废弃】不再被调用
       └── updater.py                         # 【7.3 重写，7.5 进一步增强】
```

**横向依赖**：
- 所有UI模块依赖 `ui/theme_manager.py` 和 `ui/base_window.py`。
- 所有Core模块不依赖UI，仅依赖 `utils/file_utils.py` 和 `config.py`。
- Hardware模块依赖 `utils/file_utils.py` 和 `config.py`（用于常量）。
- `power_scheduler.py` 依赖 `core/config_manager.py` 和 `PyQt5.QtCore`（信号）。
- `ui/dialogs/` 模块依赖主窗口传入的数据对象，不直接操作 Core 层。
- `core/wallpaper_engine.py` 依赖 `core/config_manager.py` 和 `hardware/system_utils.py`。
- **Network 模块**：依赖 `core/config_manager.py`、`utils/logger.py`，独立于 UI。
- **Admin 模块**：依赖 `network/`、`core/config_manager.py`、`utils/logger.py`。
- **Update 模块**：依赖 `utils/file_utils.py`、`utils/logger.py`。

---

## 8. 关键文件速查表（7.5 更新）

| 文件 | 核心类/函数 | 主要职责 |
|------|------------|---------|
| `main.py` | `main()` | 程序入口，加载字体，启动欢迎向导或主窗口；**7.5** aboutToQuit 超时保护，faulthandler |
| `config.py` | `CourseTimeConfig`, `DEFAULT_*` | 常量与数据模型 |
| `core/config_manager.py` | `ConfigManager` | 配置读写与迁移；**7.3** `get_app_version()`/`set_app_version()`；**7.5** `manual_admin` 管理 |
| `core/schedule_manager.py` | `ScheduleManager` | 课表加载/保存、单双周计算、课程状态判定 |
| `core/wallpaper_engine.py` | `WallpaperEngine` | 壁纸渲染与轮换引擎 |
| `core/weather.py` | `WeatherService` | 天气API请求 |
| `core/power_scheduler.py` | `PowerScheduler` | 电源调度后台引擎 |
| `ui/theme_manager.py` | `ThemeManager` | 主题管理、字体管理、QSS生成 |
| `ui/base_window.py` | `BaseWindow` | 无边框窗口、路径工具、拖动 |
| `ui/main_window.py` | `MainWindow` | 竖版主课表 |
| `ui/topbar_window.py` | `TopBarWindow` | 横条版主窗口 |
| `ui/welcome_wizard.py` | `WelcomeWizard` | 新用户7步欢迎向导 |
| `ui/schedule_creator.py` | `ScheduleCreatorWindow` | 新课表录入 |
| `ui/settings.py` | `SettingsWindow` | 设置窗口，含意见反馈入口 |
| `ui/countdown.py` | `CountdownWindow` | 独立倒计时工具 |
| `ui/power_schedule_window.py` | `PowerScheduleWindow` | 自动关机可视化设置 |
| `ui/shutdown_dialog.py` | `ShutdownDialog` | 关机倒计时确认对话框 |
| `ui/theme_preferences_window.py` | `ThemePreferencesWindow` | 外观设置 |
| `ui/admin_window.py` | `AdminWindow` | 管理员窗口；**7.3** 上传逻辑重写 |
| `ui/admin_status_bar.py` | `AdminStatusBar` | 管理员窗口顶部状态栏 |
| `ui/feedback_window.py` | `FeedbackWindow` | 意见反馈窗口 |
| `ui/dialogs/swap_course_dialog.py` | `SwapCourseDialog` | 替换课程对话框 |
| `ui/dialogs/switch_weekday_dialog.py` | `SwitchWeekdayDialog` | 切换星期对话框 |
| `ui/dialogs/tomorrow_schedule_dialog.py` | `TomorrowScheduleDialog` | 明日课表对话框 |
| `hardware/system_utils.py` | `set_wallpaper`, `set_autostart_shortcut` | 系统API封装；**7.2** 开机自启改为启动文件夹快捷方式 |
| `utils/file_utils.py` | `get_resource_path`, `safe_read_json` | 文件与路径工具 |
| `utils/logger.py` | `init_logging`, `get_logger` | 统一日志管理；**7.5** FlushingFileHandler |
| `network/protocol.py` | `Message`, `MessageType` | 通信协议（21种消息类型） |
| `network/broadcast_server.py` | `BroadcastServer` | UDP广播发现；**7.5** stop() 线程等待 |
| `network/message_server.py` | `MessageServer` | TCP消息服务；**7.5** stop() 线程等待 |
| `network/file_server.py` | `FileServer` | HTTP文件服务；**7.5** stop() 线程等待 + 取消定时器 |
| `network/client_manager.py` | `ClientManager` | 在线客户端管理 |
| `network/network_manager.py` | `NetworkManager` | 网络模块统一入口；**7.5** `_auto_save_message` |
| `admin/admin_auth.py` | `AdminAuth` | U盘密钥验证；**7.5** `stop()` |
| `admin/message_store.py` | `MessageStore` | SQLite消息存储（含同步标记） |
| `admin/broadcast_manager.py` | `AdminBroadcastManager` | 广播与ACK管理 |
| `admin/log_service.py` | `LogService` | **7.5 新增** 后台日志服务（静默响应远程日志请求） |
| `update/manifest_builder.py` | `ManifestBuilder` | **【7.3 废弃】** 增量清单生成，不再被调用 |
| `update/updater.py` | `Updater` | **【7.3 重写，7.5 增强】** 全量ZIP升级核心 |

---

## 9. 7.5 升级模块改进详解

### 9.1 改造背景（7.3）
原增量更新方案存在以下致命缺陷：
1. **离线自检缺文件**：离线启动时，若 `manifest.json` 存在但 `download/` 目录为空，会导致程序被“覆盖”为残缺版本。
2. **备份机制未启用**：`_backup_current_version()` 从未被调用，更新失败后无法回滚。
3. **清单残留循环损坏**：下载失败后 `manifest.json` 残留，重启再次触发损坏流程。

### 9.2 改造方案（7.3）
采用 **全量ZIP下载 + 原子替换** 策略：
- 管理员只需上传完整 ZIP 包，程序自动计算哈希、生成元数据。
- 客户端下载完整 ZIP，解压后整体替换程序目录。
- 天然解决文件增删问题，无需逐文件对比。

### 9.3 7.5 进一步改进
| 改进项 | 说明 |
|--------|------|
| **临时文件下载** | 下载时先写入 `.tmp` 文件，校验通过后原子重命名为目标 `.zip`，避免下载中途被误读取 |
| **强制删除重试** | `_force_delete_file()` 在删除失败时自动重试 3 次（间隔递增），解决文件被占用问题 |
| **UpdateWorker 异常捕获** | 工作线程增加全局 `try-except`，避免线程崩溃导致程序无响应 |
| **启动自检增强** | 增加 ZIP 哈希验证，损坏文件自动删除；版本比较后清理残留 |
| **日志落盘** | `FlushingFileHandler` 确保每条日志立即写入磁盘，便于调试更新失败原因 |

---

## 10. 维护与扩展建议

- **添加新主题**：在 `theme_manager.py` 的 `_builtin_themes` 中添加字典即可。
- **调整字体粗细**：在 `theme_preferences_window.py` 中修改 `font_weight_combo` 的选项。
- **适配其他操作系统**：`hardware/system_utils.py` 中的 Windows API 需替换为对应平台实现。
- **增加网络通信功能**：可在 `network/protocol.py` 中扩展新的 `MessageType`，并在对应服务器中处理。
- **支持跨网段通信**：需配置中继服务器或修改广播地址策略。

---

## 11. 打包流程

1. Windows 任务栏搜索框，直接输入：
   ```
   Developer Command Prompt for VS 2022
   ```
2. 跳转到指定目录，执行以下命令：
   ```
   cd /d "D:\Schedule7.5"
   ```
   **注意：要全英文路径，不能包含中文路径**
3. 执行以下命令：
   ```
   nuitka --standalone --msvc=latest --windows-console-mode=disable --enable-plugin=pyqt5 --include-data-dir=Resource=Resource --include-data-file=icon.ico=icon.ico --include-data-file=myfont.ttf=myfont.ttf --include-data-file=about.html=about.html --include-data-file=ui\schedule_creator_style.qss=ui\schedule_creator_style.qss --output-dir=build_nuitka --assume-yes-for-downloads --windows-icon-from-ico=icon.ico main.py
   ```
4. 打开 `SetUp.exe`，修改配置

---

## 12. 版本迭代历程

> 以下为 Wwx 自动课表从诞生至今的主要版本里程碑。早期版本（v0.5–v5.0）简要概述，后期版本（v5.0 起）详述新增功能与对应文件。

| 版本 | 核心变化 | 对应新增/重构文件 |
|------|---------|------------------|
| **v0.5** | TKinter 原型，基础课表显示，梦开始的地方 | 无（纯脚本） |
| **v1.0** | 设置面板、窗口位置记忆功能 | 无 |
| **v2.0** | 课前闪烁最小化（纯手工 for 循环实现） | 无 |
| **v2.5** | 收作业模式（实验性） | 无 |
| **v3.0** | 收作业模式打磨完善 | 无 |
| **v4.0** | 自动开关机（初步实现） | 无（后由 `core/power_scheduler.py` 替代） |
| **v5.0** | **PyQt5 全面重构**，全新现代化 UI 界面 | 整体架构迁移至 PyQt5 |
| **v5.1** | 多分辨率自适应，修复屏幕缩放问题 | `ui/main_window.py` 自适应算法 |
| **v5.2** | 课程时间校对全面修复，解决课前/课后逻辑混乱 | `core/schedule_manager.py` |
| **v5.3** | 天气集成、倒计时工具、简易计算器 | `core/weather.py`、`ui/countdown.py` |
| **v5.4** | 语音唤醒实验（后因准确率问题废弃） | 已移除 |
| **v5.5** | 修复心理/社团课显示问题，语音底层优化 | - |
| **v5.6** | **横条显示模式**（受 ClassIsLand 启发） | `ui/topbar_window.py` |
| **v5.7** | 自动关机可视化图形化重写 | `ui/power_schedule_window.py`、`core/power_scheduler.py` |
| **v5.8** | 课表录入界面完全重写（滚动、单双周、支持 11 节课） | `ui/schedule_creator.py` |
| **v6.0** | **里程碑**：代码拆分模块化重构（5000+ 行拆分）；主题增至 20 套 + 权重随机；倒计时融入主程序 | `ui/theme_manager.py`、`ui/theme_preferences_window.py`、`core/config_manager.py` |
| **v7.0** | 意见反馈系统（局域网通信基础） | `ui/feedback_window.py`、`ui/admin_window.py` |
| **v7.1** | 局域网通信（UDP 广播 + TCP 消息）；管理员 U 盘认证 | `network/`、`admin/` 模块 |
| **v7.2** | 开机自启改为启动文件夹快捷方式（避免被安全软件拦截） | `hardware/system_utils.py` |
| **v7.3** | 自动升级改为全量 ZIP + 原子替换；废弃增量更新 | `update/updater.py`（完全重写）、`ui/admin_window.py`（上传逻辑） |
| **v7.4** | 内部稳定性优化：日志实时落盘、各模块 stop() 超时保护、资源清理完善 | `logger.py`、`broadcast_server.py`、`file_server.py`、`message_server.py`、`admin_auth.py`、`main.py` |
| **v7.5** | **正式发布版**：壁纸风格精简为 4 种（漫画风、中国风、赛博朋克风、宇宙风）；文档完善 | 壁纸风格精简、README 完善 |

---

## 13. 壁纸风格增添流程

如需为程序增添新的壁纸风格，请按以下步骤操作：

### 13.1 创建风格文件夹
在 `Resource/wallpaper_styles/` 目录下新建一个文件夹，文件夹名称即为风格名称（建议使用英文，如 `NewStyle`）。

```
Resource/wallpaper_styles/
├── NewStyle/
│   ├── bg_01.jpg
│   ├── bg_02.jpg
│   └── style.json
```

### 13.2 放入图片文件
- 将风格所需的图片放入该文件夹。
- **命名规范**：`bg_01.jpg`、`bg_02.jpg`、`bg_03.png`…… 支持 `.jpg` 和 `.png` 格式。
- 图片数量不限，程序会自动轮换使用。

### 13.3 创建 `style.json` 配置文件
在文件夹中创建 `style.json`，配置文字渲染参数。当前使用的标准配置如下：

```json
{
    "text_color": "#00F5FF",
    "glow_color": "#00F5FF",
    "glow_width": 20,
    "border_color": "#FFFFFF",
    "border_width": 1,
    "size": 400,
    "weight": "bold"
}
```

**字段说明**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `text_color` | string | 文字颜色（十六进制，如 `#00F5FF`） |
| `glow_color` | string | 发光/描边颜色 |
| `glow_width` | int | 发光宽度（像素） |
| `border_color` | string | 文字边框颜色 |
| `border_width` | int | 文字边框宽度（像素） |
| `size` | int | 文字大小（像素） |
| `weight` | string | 字体粗细：`"light"` / `"medium"` / `"bold"` |

### 13.4 调试与验证
1. 运行程序，打开 **设置 → 外观设置**。
2. 在壁纸风格列表中，新风格应自动出现。
3. 选择该风格，点击 **立即应用**，验证壁纸渲染效果。
4. 若风格未出现，检查 `style.json` 是否包含所有必要字段，或重启程序后重试。

---

**版本**：7.5 | **更新日期**：2026年8月29日 | **作者**：Wwx 开发团队