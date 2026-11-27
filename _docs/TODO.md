# 待办（TODO）

> 规则：一次只推进一项。完成的移到「已完成」并附 commit。
> **每次开新会话，我先读这里。**

---

## 进行中

（空 —— 本轮只做工作区与规范建设，未开始编码任务）

## 下一轮从这里开始

### T4 · 局域网通信模块优化 ★优先级 1

**阶段 1：调研（先不写代码，产出一张选型表）**

在 GitHub 上找 Python 局域网通信的成熟实现，按下面四个维度对比：

| 维度 | 现状（v7.5） | 待调研方向 |
|---|---|---|
| 设备发现 | 手写 UDP 广播 + 5s 心跳 | `zeroconf`（mDNS/DNS-SD）、多网卡枚举（`netifaces`）、广播风暴抑制 |
| 消息层 | 手写 TCP 长度前缀协议（`protocol.py`，21 种消息） | `python-socketio`、ZeroMQ、WebSocket、asyncio 方案 |
| 可靠性 | ACK + 10s 超时重发 3 次（广播） | 序列号去重、有序投递、断线重连、离线队列上限 |
| 文件传输 | 本地 HTTP 服务（12347） | 断点续传、分块校验、限速 |

**产出**：`_docs/design/T4-调研-局域网选型.md`
- 候选项目 × 许可证 × 可移植性 × 风险
- 明确"哪些能直接搬、哪些只能抄思路"
- **不含任何代码改动**

**参考资料（已归档）**：
- `_docs/design/网络模块融入主程序指导方案.txt`
- `_docs/design/网络模块测试说明.txt`
- `archive/network-prototype/net_all2.0.py`（3,295 行独立测试版，仅参考）
- 现行代码：`Schedule7.5/network/`（protocol 115 / network_manager 188 / broadcast 389 / message 315 / file 234 / client_manager 274 行）

**许可证红线**：只允许 MIT / Apache-2.0 / BSD；**禁止 GPL / AGPL**。

---

### T5 · 自动更新模块优化 ★优先级 2（与 T4 同重量）

**阶段 1：调研**
- 候选：`python-tuf` / `tufup`（TUF 可信更新框架）、Sparkle 的 appcast 理念、`zsync`/`bsdiff`（增量）、`requests` 断点续传
- 目标形态：全量 ZIP（保底） + 增量/断点续传（加速） + 失败回滚（已具备）
- 现有实现：`Schedule7.5/update/updater.py`（684 行），已具备 SHA-256 校验、临时文件原子重命名、备份 2 份、蓝绿替换

**产出**：`_docs/design/T5-调研-自动更新选型.md`

**特别提醒**：`updater.py` 是唯一能把程序改坏的单点，任何改动都必须先有回滚方案。

---

## 小需求（排队）

- [ ] **T3 壁纸可视化配置器**（独立工具，导出 `style.json`）
  - 前置：对齐 `core/wallpaper_engine.py` 的 7 个字段渲染口径
  - 验收：调参 → 实时预览 → 导出 → 丢进 `Resource/wallpaper_styles/<新风格>/` 后主程序识别

## 待确认

- [ ] `swap_course_dialog.py` 缺 `QFrame` / `QWidget` 两个 import → 点"替换课程（修改数据）"必然 NameError（被 try/except 吞掉，表现为点了没反应）。**修只要 2 个词**
- [ ] `_replace_in_list` 只替换首个同名课 → 一天两节同名课时，显示变了、数据没变
- [ ] `SettingsWindow` 每次点击都 new 一个，误触会叠窗（用户决定暂不做单例）
- [ ] `core/file_utils.py`(29 行) 是否死代码（无 `.pyc`，疑似从未 import）
- [ ] `ui/dialogs/swap_with_day_dialog.py`(183 行) 是否已接入（无 `.pyc`）
- [ ] README 缺 v6.2 / v6.5；多分辨率适配是 v5.1 还是 v5.6（三处矛盾）
- [ ] `protocol.py` 消息类型实际数量（README 称 21 种）
- [ ] `nuitka-crash-report.xml`(578 KB) 的崩溃原因
- [ ] 管理员密钥硬编码（`2025010797@wwx`）是否改为可配置
- [ ] `update/manifest_builder.py`(106 行) 已废弃，是否删除
- [ ] `packaging/Setup.iss` 用绝对路径 `D:\Schedule7.5`，是否改为相对路径

---

## 已完成

- [x] 2026-11-27 · **"仅当天"换课永久生效** → 改为 config.json 当日覆盖层（`784e938`）
- [x] 2026-11-27 · **换课弹窗 15s / 设置窗口 45s 自动关闭**（`784e938`）
- [x] 2026-11-27 · 分析记录落盘 `_docs/changes/2026-11-27-换课与弹窗修复.md`
- [x] 2026-11-27 · 打包环境实测 → `_docs/BUILD.md`（Nuitka 4.1.3 ✅ / Inno Setup 未装 / 沙箱禁写 D: 与 %LOCALAPPDATA%）

- [x] 2026-11-22 · git 基线 `85311d6`
- [x] 2026-11-22 · `_docs/` 三件套
- [x] 2026-11-22 · 工作区分类归档 `a0ddfa1`（67 项全部识别为重命名）
- [x] 2026-11-22 · `AGENTS.md` + `_docs/WORKFLOW.md` 规范体系
