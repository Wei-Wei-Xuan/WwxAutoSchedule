# 待办（TODO）

> 规则：一次只推进一项。完成的移到「已完成」并附 commit。
> **每次开新会话，我先读这里。**

---

## 进行中

（空 —— T4 已完成，等真机 L3 验收）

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
- [ ] `_replace_in_list` 只替换首个同名课 → 一天两节同名课时，显示变了、数据没变
- [ ] `SettingsWindow` 每次点击都 new 一个，误触会叠窗（用户决定暂不做单例）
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

- [x] 2026-11-27 · **"仅当天"换课永久生效** → 改为 config.json 当日覆盖层（`784e938`）
- [x] 2026-11-27 · **换课弹窗 15s / 设置窗口 45s 自动关闭**（`784e938`）
- [x] 2026-11-27 · 分析记录落盘 `_docs/changes/2026-11-27-换课与弹窗修复.md`
- [x] 2026-11-27 · 打包环境实测 → `_docs/BUILD.md`（Nuitka 4.1.3 ✅ / Inno Setup 未装 / 沙箱禁写 D: 与 %LOCALAPPDATA%）

- [x] 2026-11-22 · git 基线 `85311d6`
- [x] 2026-11-22 · `_docs/` 三件套
- [x] 2026-11-22 · 工作区分类归档 `a0ddfa1`（67 项全部识别为重命名）
- [x] 2026-11-22 · `AGENTS.md` + `_docs/WORKFLOW.md` 规范体系
