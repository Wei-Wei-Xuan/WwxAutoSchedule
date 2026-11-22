# Wwx 自动课表 · 项目地图

> 最后核对：2026-11-22 ｜ 依据：`README.md`、`archive/presentation/` 内的 PPTX、`Schedule7.5/about.html`、磁盘清单、git 行数统计
> 标记：✅ 已核对源码或元数据 ｜ ⚠️ 文档声称但未验证 ｜ ❌ 已确认有误

---

## 0. 工作区布局（2026-11-22 重构后）

```
课表项目/
├── AGENTS.md              # 新会话唯一入口（必读，薄）
├── README.md              # 项目总览（原 README(global).md）
├── _docs/                 # 规范与记录
│   ├── PROJECT_MAP.md     # 本文件
│   ├── WORKFLOW.md        # 工作流细则
│   ├── DECISIONS.md       # 已定决策
│   ├── TODO.md            # 任务队列
│   ├── design/            # 网络模块设计与历史说明
│   └── assets/            # 文档配图
├── Schedule7.5/           # 主程序源码（唯一可改代码区）
├── packaging/             # Inno Setup 脚本与许可/说明文本
├── tests/                 # 手工测试脚本
├── sandbox/               # 无关 HTML 小游戏（只读）
└── archive/               # 历史归档（只读）
    ├── v5.8/              # 5.8 源码×2、旧壁纸、设计文档
    ├── network-prototype/ # net_all2.0.py（非基线）
    └── presentation/      # 分享用 PPTX
```

## 1. 一句话

Windows 桌面课表工具（Python 3.11 + PyQt5），面向中学班级：显示课表、按课切壁纸、定时开关机、局域网通信、管理员远程管控、全量 ZIP 自动升级。

## 2. 硬指标（✅ 来自 git 基线 85311d6）

| 项 | 值 |
|---|---|
| 当前版本 | v7.5（正式发布） |
| Schedule7.5 代码量 | **15,655 行 / 44 个 py**（不含 `__init__.py`） |
| 全工作区 py | 27,119 行 / 54 文件（含 5.8 旧版与网络测试版） |
| 仓库规模 | 165 个跟踪文件，约 160 MB（212 MB 的旧 exe 存于 `archive/v5.8/` 但未入库） |
| 基线标签 | `v7.5-baseline`（重构前完整状态），当前 HEAD 见 `git log` |
| 用户数据目录 | `%APPDATA%\WwxAutoSchedule\` |
| 打包链 | Nuitka standalone（**必须全英文路径**）→ Inno Setup `Setup.iss` |
| 通信端口 | UDP 12345 / TCP 12346 / HTTP 12347 |

## 3. 模块地图（行数为实测，是判断"改哪里风险大"的依据）

### 入口与常量
| 文件 | 行 | 职责 |
|---|---|---|
| `main.py` | 454 | 启动链、字体加载、向导/主窗口分支、aboutToQuit、离线更新自检 |
| `config.py` | 67 | `CourseTimeConfig` 等数据模型与默认常量 |

### core/ — 业务内核（**不依赖 UI**，最安全也最该先读）
| 文件 | 行 | 职责 |
|---|---|---|
| `config_manager.py` | 392 | config.json 读写/迁移、主题、壁纸状态、版本号、manual_admin |
| `wallpaper_engine.py` | 396 | 壁纸渲染与轮换（**壁纸配置器的口径来源**） |
| `schedule_manager.py` | 261 | 单双周、当前/下一节、放学判定 |
| `power_scheduler.py` | 232 | 电源调度后台线程 |
| `weather.py` | 117 | Open-Meteo 天气 |
| `file_utils.py` | 29 | ⚠️ README 未提及，且无对应 `.pyc`，**疑似死代码** |

### ui/ — 界面层（风险最高区）
| 文件 | 行 | 职责 |
|---|---|---|
| `schedule_creator.py` | 1104 | 课表录入（最大文件） |
| `main_window.py` | 1031 | 竖版主窗口 |
| `admin_window.py` | 1019 | 管理员窗口 |
| `welcome_wizard.py` | 913 | 7 步欢迎向导 |
| `theme_manager.py` | 908 | 主题 + 字体 + QSS |
| `theme_preferences_window.py` | 844 | 外观设置（**壁纸设置入口**） |
| `topbar/topbar_window.py` | 823 | 横条模式（❌ README 写作 `ui/topbar_window.py`） |
| `feedback_window.py` | 718 | 意见反馈 |
| `power_schedule_window.py` | 587 | 开关机可视化 |
| `settings.py` | 512 | 设置总入口 |
| `countdown.py` | 355 | 倒计时 |
| `shutdown_dialog.py` | 191 | 关机确认 |
| `base_window.py` | 177 | 无边框窗口基类（所有 UI 的公共基座） |
| `dialogs/swap_course_dialog.py` | 210 | 换课 |
| `dialogs/swap_with_day_dialog.py` | 183 | ⚠️ README 未列，**无 `.pyc`，疑似未接入** |
| `dialogs/tomorrow_schedule_dialog.py` | 131 | 明日课表 |
| `dialogs/switch_weekday_dialog.py` | 104 | 切换星期 |
| `admin_status_bar.py` | 77 | 管理员状态栏 |

### 其余
| 目录/文件 | 行 | 职责 |
|---|---|---|
| `network/broadcast_server.py` | 389 | UDP 广播、心跳、离线宣告 |
| `network/message_server.py` | 315 | TCP 消息、群发、离线消息 |
| `network/client_manager.py` | 274 | 在线客户端表 |
| `network/file_server.py` | 234 | HTTP 升级包分发 |
| `network/network_manager.py` | 188 | 网络统一入口 |
| `network/protocol.py` | 115 | 消息类型定义（⚠️ 称 21 种，待验证） |
| `admin/message_store.py` | 301 | SQLite 消息持久化 |
| `admin/log_service.py` | 240 | 远程日志后台服务 |
| `admin/broadcast_manager.py` | 209 | 广播 ACK 与重发 |
| `admin/admin_auth.py` | 169 | U 盘密钥认证 |
| `update/updater.py` | 684 | 全量 ZIP 升级、原子替换、回滚（**最危险的单点**） |
| `update/manifest_builder.py` | 106 | ❌ 已废弃但仍存在 |
| `hardware/system_utils.py` | 355 | Win32 封装：壁纸、自启、空闲检测、重启 |
| `utils/file_utils.py` | 146 | 资源路径、JSON 安全读写 |
| `utils/logger.py` | 95 | 日志（FlushingFileHandler） |

## 4. 资源

```
Schedule7.5/Resource/wallpaper_styles/
├── Chinese/    bg_01..10.jpg + style.json
├── Comic/      bg_01..09.jpg + style.json
├── Cyberpunk/  bg_01..10.jpg + style.json
└── Space/      bg_01..10.jpg + style.json
```
`style.json` 字段（✅ 来自 README 第 13 章，共 7 个）：
`text_color` / `glow_color` / `glow_width` / `border_color` / `border_width` / `size` / `weight`

单张壁纸 1.3–3.6 MB，四套共约 40 张。

## 5. 文档与代码的不一致清单

| # | 项目 | 文档说法 | 实际 | 状态 |
|---|---|---|---|---|
| 1 | 网络层能力 | PPTX 第 11 页："HTTP/HTTPS、云端数据同步" | 纯局域网 UDP/TCP + 本地 HTTP 文件服务，无云端 | ❌ 已确认笔误 |
| 2 | 横条窗口路径 | `ui/topbar_window.py` | `ui/topbar/topbar_window.py`（已改为包） | ❌ |
| 3 | 版本序列 | README 版本表无 v6.2 / v6.5 | about.html 与 PPTX 均列出这两版 | ⚠️ README 缺漏 |
| 4 | 多分辨率适配 | README / about：v5.1；PPTX：v5.6 | 待查 | ⚠️ 三处矛盾 |
| 5 | 新增文件 | README 未提 `core/file_utils.py`、`ui/dialogs/swap_with_day_dialog.py` | 磁盘存在 | ⚠️ 疑似死代码/未接入 |
| 6 | 消息类型数 | 21 种 | 待读 `protocol.py` | ⚠️ |
| 7 | 代码量 | "10000+ 行" | 实测 15,655 行 | ✅ 实际更多 |

## 6. 风险提示

1. **`update/updater.py`** 是唯一能把程序改坏的模块：涉及备份/替换/回滚，改动必须单独验证。
2. **UI 层占 8,000+ 行**，且无自动化测试，任何改动只能靠人工回归。
3. **打包必须全英文路径**（README 第 11 节明确），中文路径下 Nuitka 会失败 —— 本工作区路径含中文，`Schedule7.5` 目录本身不含中文，但父路径含中文，打包前需复制到 `D:\Schedule7.5` 之类的位置。
4. `nuitka-crash-report.xml`（578 KB）存在，说明打包曾崩溃，原因未查。
5. 管理员密钥硬编码在 `admin_auth.py`（README 公开了明文 `2025010797@wwx`），属设计缺陷，暂不改动但需记录。

## 7. 数据流（✅ 来自 README 第 6 章）

```
启动 → config.py 常量 → config_manager 读 config.json
     → 首次运行? welcome_wizard → schedule_creator → 重启
     → 否则 schedule_manager 加载课表 → main_window 或 topbar_window
     → network_manager 启动 UDP/TCP/HTTP
     → power_scheduler 线程待命
     → 收到 ADMIN_STATUS(update_version) → updater 下载/校验/替换/重启
```
