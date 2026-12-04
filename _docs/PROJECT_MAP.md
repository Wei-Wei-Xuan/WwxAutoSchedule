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
| Schedule7.5 代码量 | **18,820 行 / 57 个 py**（2026-11-27 T6 壁纸导入阶段 1 后实测，含 `__init__.py`） |
| 全工作区 py | 27,119 行 / 54 文件（含 5.8 旧版与网络测试版；该行未随 T4 重算） |
| 仓库规模 | 165 个跟踪文件，约 160 MB（212 MB 的旧 exe 存于 `archive/v5.8/` 但未入库） |
| 基线标签 | `v7.5-baseline`（重构前）、`net-rewrite-base`（T4 网络重写前） |
| 用户数据目录 | `%APPDATA%\WwxAutoSchedule\` |
| 打包链 | Nuitka standalone（**必须全英文路径**）→ Inno Setup `Setup.iss` |
| 通信端口 | UDP 12345（发现）/ **HTTP 12346（消息）** / HTTP 12347（文件） |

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
| `wallpaper_engine.py` | 423 | 壁纸渲染与轮换；字号按背景高度换算；读 AppData + Resource 风格 |
| `wallpaper_manager.py` | 414 | 用户壁纸导入、目标分辨率裁切、清单与去重（2026-11-27 新增） |
| `schedule_manager.py` | 约 400 | 单双周、当前/下一节（含晚自习）、放学判定 |
| `homework_store.py` | 约 170 | 作业本/常用语 JSON（7.8 新增） |
| `power_scheduler.py` | 232 | 电源调度后台线程 |
| `weather.py` | 117 | Open-Meteo 天气 |
| `file_utils.py` | 29 | ⚠️ README 未提及，且无对应 `.pyc`，**疑似死代码** |

### ui/ — 界面层（风险最高区）
| 文件 | 行 | 职责 |
|---|---|---|
| `schedule_creator.py` | 1104 | 课表录入（最大文件） |
| `main_window.py` | 1111 | 竖版主窗口 |
| `admin_window.py` | 1019 | 管理员窗口 |
| `welcome_wizard.py` | 913 | 7 步欢迎向导 |
| `theme_manager.py` | 908 | 主题 + 字体 + QSS |
| `topbar/topbar_window.py` | 896 | 横条模式（❌ README 写作 `ui/topbar_window.py`） |
| `theme_preferences_window.py` | 806 | 外观设置；自定义壁纸入口转到壁纸管理窗口 |
| `settings.py` | 590 | 设置总入口；工具窗口统一非模态打开 |
| `wallpaper_import_window.py` | 约 700 | 壁纸管理：模式/内置风格/自定义导入删除（7.8 扩展） |
| `homework_window.py` | 约 500 | 晚自习窗口：次日课程、当日作业、常用语（7.8 新增） |
| `feedback_window.py` | 718 | 意见反馈 |
| `power_schedule_window.py` | 587 | 开关机可视化 |
| `countdown.py` | 355 | 倒计时 |
| `shutdown_dialog.py` | 191 | 关机确认 |
| `base_window.py` | 177 | 无边框窗口基类（所有 UI 的公共基座） |
| `window_registry.py` | 116 | 工具窗口非模态/单例/定位（2026-11-27 新增） |
| `dialogs/swap_course_dialog.py` | 210 | 换课 |
| `dialogs/swap_with_day_dialog.py` | 183 | ⚠️ README 未列，**无 `.pyc`，疑似未接入** |
| `dialogs/tomorrow_schedule_dialog.py` | 131 | 明日课表 |
| `dialogs/switch_weekday_dialog.py` | 104 | 切换星期 |
| `admin_status_bar.py` | 77 | 管理员状态栏 |

### network/ — 局域网通信（2026-11-27 T4 重写）
| 文件 | 行 | 职责 |
|---|---|---|
| `network/http_server.py` | 453 | ThreadingHTTPServer：`/api/health`、`POST /api/message`、`/files/*`、Range/ETag/416 |
| `network/broadcast_server.py` | 515 | UDP 发现、心跳、管理员配置同步、广播 ACK、更新信息广播 |
| `network/message_server.py` | 359 | HTTP 消息投递、持久化发件箱、去重（原 TCP 消息服务） |
| `network/client_manager.py` | 325 | 在线客户端表（线程安全） |
| `network/netinfo.py` | 284 | 本机 IP / 网卡掩码 / 广播地址（唯一事实来源，`ifaddr` 可选） |
| `network/network_manager.py` | 242 | 网络统一入口、文件服务自检、统一下载 URL |
| `network/outbox.py` | 215 | 持久化发件箱（退避重试，重启不丢） |
| `network/protocol.py` | 157 | 消息模型（实测 20 种，枚举值不变） |
| `network/file_server.py` | 131 | 12347 文件服务（更新包/日志，常驻） |

### admin/update/其余
| 目录/文件 | 行 | 职责 |
|---|---|---|
| `admin/message_store.py` | 301 | SQLite 消息持久化 |
| `admin/log_service.py` | 236 | 远程日志后台服务 |
| `admin/broadcast_manager.py` | 209 | 广播 ACK 与重发 |
| `admin/admin_auth.py` | 169 | U 盘密钥认证 |
| `update/updater.py` | 1015 | 全量 ZIP 升级、断点续传、原子替换、回滚（**最危险的单点**） |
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
| 6 | 消息类型数 | 20 种 | `len(MessageType)` 实测（T4） | ✅ 已确认，旧文档"21"有误 |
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
     → network_manager 启动 UDP 发现 + HTTP 消息(12346) + 按需 HTTP 文件(12347)
     → power_scheduler 线程待命
     → 收到 ADMIN_STATUS(update_version) → updater 探测/断点下载/校验/等父进程退出/替换/重启
```

## 8. T5 新增模块（GitHub 自动更新 + 安装器，2026-11-28）

| 文件 | 职责 |
|---|---|
| `Schedule7.5/version.py` | **版本唯一真相**：`APP_VERSION` / `GITHUB_REPO` |
| `Schedule7.5/utils/version_utils.py` | 版本解析/比较（支持 `v7.6`） |
| `Schedule7.5/utils/net_tls.py` | HTTPS 信任层：Windows 证书库优先（兼容 Watt Toolkit / 学校 TLS 审计） |
| `Schedule7.5/utils/time_sync.py` | 开机校时（明文 HTTP 判偏差 + w32tm + SYSTEM 计划任务） |
| `Schedule7.5/update/github_source.py` | 查 latest、选 `update_v*.zip`、取 digest、302 签名地址 |
| `Schedule7.5/update/github_download.py` | 24 路 Range 并发、.part 断点、SHA-256、取消 |
| `Schedule7.5/update/github_updater.py` | 6h 调度、限流冷却、`download_only`、与局域网更新互斥 |
| `Schedule7.5/update/updater.py` | T5 追加：`write_update_meta` / `install_local_package` / `get_free_space`（约 1,090 行） |
| `packaging/make_release.py` | 打更新 ZIP + sha256 + latest.json |
| `packaging/make_setup.py` | 编译离线安装器（stub + 附加负载） |
| `packaging/make_web_setup.py` | 编译联网安装器（335 KB） |
| `packaging/publish_release.py` | 创建 Release + 上传资产（token 来自 env 或 git 凭据） |
| `packaging/installer/Installer.cs` | 离线安装器（WinForms，解压/快捷方式/卸载项） |
| `packaging/installer/WebInstaller.cs` | 联网安装器（下载最新版再安装） |
| `packaging/installer/Uninstaller.cs` | 卸载器（安装时写到 `{app}\uninstall.exe`） |
| `packaging/Setup.iss` | Inno 脚本，**已弃用**（保留参考） |
| `.github/workflows/release.yml` | Actions 自动构建发布（默认关闭，变量 `RELEASE_VIA_ACTIONS`） |

> 发布流程见 `_docs/RELEASE.md`；客户端更新链路见 `_docs/HANDOFF.md` 第 3 节。
