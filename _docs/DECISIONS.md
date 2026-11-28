# 决策记录（DECISIONS）

> 已定的结论，**不要重新讨论**。新决策追加在末尾，并写清日期与理由。
> 与代码冲突时以代码为准，但要回来改这份文件。

---

## 2026-11-22 · 口径与工作流

| # | 决策 | 理由 | 影响面 |
|---|---|---|---|
| D1 | 版本口径统一为 **v7.5**，代码是唯一真相 | README/PPTX 部分内容停留在旧版本 | 全项目 |
| D2 | PPTX"网络层负责 HTTP/HTTPS 与云端数据同步"**确认是笔误** | 作者确认 | 文档待修 |
| D3 | 网络模块以 `Schedule7.5\network\` 为唯一基线 | 作者确认；`net_all2.0.py` 仅作参考 | 网络改动 |
| D4 | 壁纸配置器首版做**独立工具 + 导出 `style.json`** | 代价最小、不侵入主程序 | 新功能 |
| D5 | 版本控制用 **git**，构建产物/安装包不入库 | 212 MB 旧 exe 不能进历史 | 仓库 |
| D6 | 工作流：**一轮一个可验收任务**，先方案后动手 | 15,700 行项目通读必失败 | 全部对话 |

## 2026-11-22 · 工作区重构

| # | 决策 | 理由 |
|---|---|---|
| D7 | 顶层目录定为 `Schedule7.5 / _docs / packaging / tests / sandbox / archive` | 代码、文档、打包、素材、历史彻底分离 |
| D8 | **`Schedule7.5/` 目录名与内部结构一律不改** | 相对路径被 Nuitka 与 `Resource/` 依赖，改名等于自造 bug |
| D9 | `archive/`、`sandbox/` **只读** | 历史只用于查阅，避免误改 |
| D10 | `README/Setup文件.iss` 定为**现行打包脚本**（`packaging/Setup.iss`） | 它指向 `D:\Schedule7.5\build_nuitka`，与 README 第 11 节的打包流程一致；根目录那份指向已不存在的 `课表6.0\`，判为 v6.0 遗物 |
| D11 | 两份 `课表5.8.py` **都保留**（`archive/v5.8/` 下） | 行数同为 3891 但 SHA-256 不同（14 行差异），不是重复文件，不能删 |
| D12 | `课表壁纸2.0/` 随 v5.8 一起进 `archive/v5.8/` | 它是 v5.8 脚本用的科目图，7.5 已改用 `Resource/wallpaper_styles/` |
| D13 | 借鉴外部代码的许可证白名单：**MIT / Apache-2.0 / BSD**；**禁止 GPL / AGPL** | 本项目为 MIT + 署名附加条款，GPL 具有传染性 |

## 2026-11-22 · 规范体系

| # | 决策 | 理由 |
|---|---|---|
| D14 | 采用 **三层文档**：根 `AGENTS.md`（薄、每次必读）→ `_docs/*.md`（按需）→ 子目录 `AGENTS.md`（模块级，按需加载） | DSH 的 `dsh-agent-instructions` 只自动加载 AGENTS.md 链；薄入口才不会每轮烧上下文 |
| D15 | 新会话的验收方式：只说"按 AGENTS.md 开工"，我必须能答出项目/目录/禁区/当前任务/下一步 | 这是唯一能证明规范有效的测试 |
| D16 | 每轮结束必须更新 `AGENTS.md` 第 7 节 + `_docs/TODO.md` 的「进行中」 | 否则"立刻接手"就是空话 |

---

## 2026-11-27 · 换课与弹窗

| # | 决策 | 理由 |
|---|---|---|
| D17 | "仅当天"的换课存到 `config.json.daily_course_changes`，**按日期失效**，**绝不写课表文件** | 原实现两个分支都写同一个地方并落盘，必然永久生效；用户要求当天内重启仍保留 |
| D18 | 主窗口与横条窗口拆成 **基线**（`_base_class_dir`，落盘用）与 **视图**（`class_dir`，渲染用） | 一条数据不可能既"临时"又"永久"，物理分离才不会互相污染 |
| D19 | 空闲自动关闭**只对提示类窗口与设置窗口启用**；课表编辑、外观设置、欢迎向导、关机倒计时一律不启用 | 用户明确要求：配置类窗口被自动关掉是事故 |
| D20 | 自动关闭阈值：换课弹窗 **15s**、设置窗口 **45s**；**点击/按键/触摸**才归零，鼠标移动不算 | 学校一体机多数无鼠标；鼠标扫过不应续命 |
| D21 | 设置窗口**不做单例化**（用户决定） | 保持现状；副作用是误触会叠窗，已记入 TODO |
| D22 | **不做**改课表前的自动备份（用户决定） | "只改几个字符，能改错备份也会改错" |

> **D21 已被 D23 取代**（2026-11-27，用户明确要求解决叠窗与主窗口被挡住）。

## 2026-11-27 · 壁纸导入与工具窗口

| # | 决策 | 理由 |
|---|---|---|
| D23 | 设置 / 外观 / 壁纸管理等工具窗口统一：**parent=None + 非模态 + 置顶 + 同 key 复用**，统一走 `ui/window_registry.py` | 旧实现用 parent + `exec_()`，主窗口被属主关系绑住；一层层打开时互相挡住 |
| D24 | 用户导入的壁纸存 **`%APPDATA%\WwxAutoSchedule\wallpaper_styles\custom\`**，不写安装目录 `Resource/` | 安装目录可能只读；全量更新整目录替换会清掉用户壁纸；AppData 与 config/logs 口径一致 |
| D25 | 导入时按**当前主屏物理分辨率**居中裁切/缩放为 JPEG；文字字号/发光/描边按**背景图高度 ÷ 1600** 换算 | 用户壁纸分辨率不可控；固定字号只在特定分辨率下好看 |
| D26 | "仅渲染字体"新模式放在 T6 阶段 2，**先方案、再实现、逐步验收** | 涉及透明覆盖层、点击穿透、与主窗口/壁纸引擎的互斥关系，属于大改动 |

## 已验证的事实

| # | 结论 | 证据 |
|---|---|---|
| F7 | 当日覆盖逻辑 **11/11 通过**：当天重启仍生效、跨天自动失效、基线不被污染 | L2 无头测试（临时 APPDATA + 真实 `ConfigManager`） |

| # | 结论 | 证据 |
|---|---|---|
| F1 | Schedule7.5 实际 **15,655 行 / 44 个 py** | git numstat |
| F2 | `ui/topbar_window.py` 实际在 `ui/topbar/topbar_window.py` | 磁盘清单 |
| F3 | `core/file_utils.py`、`ui/dialogs/swap_with_day_dialog.py` 无 `.pyc`，疑似死代码 | `__pycache__` 对比 |
| F4 | 仓库基线 tag `v7.5-baseline` = commit `85311d6` | git tag |
| F5 | 许可证为 **MIT + 署名附加条款**（2,185 字节） | `packaging/LICENSE.txt` |
| F6 | 工作区重构 67 项全部被 git 识别为重命名，历史未断 | `git status` 输出 |

## 2026-11-27 · T4 局域网通信重写

| # | 决策 | 理由 | 影响面 |
|---|---|---|---|
| D23 | 消息/文件传输统一改走 **HTTP/1.1**（12346 消息、12347 文件），**端口号不变** | 自建 TCP 帧在粘包、并发写、交付确认上反复出错；HTTP 的 Content-Length/状态码/Range 是现成答案，且 stdlib 多线程服务足够 | `network/` 全部 |
| D24 | **不用 python-zeroconf**（LGPL-2.1，重授权未完成），继续 UDP 广播；网卡枚举用**可选** `ifaddr`（MIT，纯 Python），缺失自动降级 | 遵守 D13 许可红线；不引入原生依赖，Nuitka 风险不变 | `netinfo.py`、`broadcast_server.py` |
| D25 | **不用** python-socketio / pyzmq | socketio 需 eventlet/gevent/asyncio 桥接，且寻址/离线/去重仍要自写；pyzmq 含原生库与 LGPL 组件。净收益为负 | 选型文档 |
| D26 | 更新包下载 **保留 12347 与 `/<zip_name>` 根路径** | 旧版 7.5 客户端只会拼 `http://ip:port/zip`；不保留就无法滚动升级。**代价：新旧混跑期间实时聊天不通**（12346 协议变了），已在 HANDOFF 注明 | `http_server.py`、发布说明 |
| D27 | 消息可靠性 = **发送方持久化发件箱 + 接收方 message_id 去重**（至少一次投递） | 比"内存队列 + 长连接"更抗重启/断网；重复由去重兜住 | `outbox.py`、`message_server.py` |
| D28 | **app_version 只在更新脚本写 `applied.json` 后由新版本启动时更新**；下载成功不改版本号 | 旧版下载完就改版本号，更新失败也会"看起来成功"，导致永不重试 | `updater.py`、`main.py` |
| D29 | 12347 文件服务**常驻**（取消 600s 空闲自杀）；广播更新信息前必须 `/api/health` 自检通过 | "发布 10 分钟后下载被拒绝"和"广播了 404 地址"是两个高频故障 | `file_server.py`、`network_manager.py` |
| D30 | 更新脚本改为 `main.exe --run-updater <script>`，并**等待父进程真正退出**后再替换 | 打包后 `sys.executable` 是 main.exe；旧脚本 `sleep(2)` 时主程序还占着文件 | `main.py`、`updater.py` |

## 已验证的事实（T4）

| # | 结论 | 证据 |
|---|---|---|
| F8 | 局域网 L2 全绿：39 单元 + 3 更新脚本 + 3 冒烟（含双进程发现→HTTP 投递） | `tests/` 五个脚本 |
| F9 | `MessageType` 实测 **20 种**（不是 21） | `len(MessageType)` |
| F10 | 本机双网卡（192.168.1.11 WiFi / 192.168.1.12 有线）可被 `ifaddr` 正确枚举 | `netinfo.get_interfaces()` |
| F11 | GitHub 仅 `api.github.com` / `raw.githubusercontent.com` / PyPI 可达；`github.com` 与 codeload 不通 | 2026-11-27 实测（见选型文档第 0 节） |

## 2026-11-28 · T5 GitHub 自动更新与发布

| # | 决策 | 理由 | 影响面 |
|---|---|---|---|
| D31 | 客户端更新**只走 GitHub 官方域名**，不用第三方镜像 | 用户明确决定；实测 API 资产接口可绕开常被墙的 `github.com` | `update/` |
| D32 | 下载用 **API 资产接口 + 多路 Range 并发**，不用 `browser_download_url` | `github.com` 时常不通；单流被限速（34–300 KB/s，24 路约 1 MB/s） | `github_download.py` |
| D33 | 更新交互 **`download_only`**：下载完下次启动装 | 一体机上课时不能重启；无人值守也没人点弹窗 | `github_updater.py` |
| D34 | HTTPS 信任 **Windows 证书库**（`utils/net_tls.py`），不用 certifi-only | 学校 TLS 审计 / Watt Toolkit 会装自签根证书，certifi 必失败 | `net_tls.py` |
| D35 | 安装器**自研 C#**（离线 117 MB + 联网 335 KB），Inno/NSIS 弃用 | 本机/部分 Windows 上第三方安装器被环境拦截（Error 5），自研可控 | `packaging/installer/` |
| D36 | 发布以**本机 `publish_release.py` 为主**；Actions 需显式 `RELEASE_VIA_ACTIONS=true` | 可控、避免本机发布与 CI 重复构建 | `RELEASE.md`、workflow |
| D37 | 版本号唯一真相 = `version.py` 的 `APP_VERSION`，启动写回 config | 旧版 config 默认 `0.0.0`，新装机器会每次开机重复下载 | `version.py`、`main.py` |

## 已验证的事实（T5）

| # | 结论 | 证据 |
|---|---|---|
| F12 | v7.6 Release 资产齐全（更新包/离线包/联网包/latest.json/sha256） | GitHub API 查询 |
| F13 | 客户端链路真机实测：116.9 MB / 180.5 s / 663 KB/s / SHA-256 通过 | `tests/probe_github_download.py` |
| F14 | 打包后的 exe 能查到最新版并判定"已是最新" | 免安装版实跑日志 |
| F15 | 自研离线安装器在真机安装成功（用户验证） | 桌面安装测试 |

---

## 模板

```
## YYYY-MM-DD · 主题
| # | 决策 | 理由 | 影响面 |
```
