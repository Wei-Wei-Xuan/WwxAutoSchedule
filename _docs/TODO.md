# 待办（TODO）

> 规则：一次只推进一项。完成的移到「已完成」并附 commit。
> **每次开新会话，我先读这里。**
> 发布流程见 `_docs/RELEASE.md`。

---

## 进行中

（空 —— v7.8 已完成并通过 L1/L2，等真机验收）

## 下一步（按优先级）

1. **真机验收 v7.8**：
   - 旧课表启动是否提示补录晚自习；保存后原课程不变；
   - 点两节同名课中的第二节改课，是否只改这一节；
   - 已过课程点击是否进入作业编辑；作业/常用语是否落盘；
   - 横版设置高度/缩放/透明度，鼠标穿透后托盘能否恢复；
   - 自动关机添加时段是否弹窗，触屏能否拖动/点击；
   - 自动更新 30 分钟内是否下载 7.8，重启后版本变 7.8。
2. **联网安装包**：双击 `WwxAutoSchedule_WebSetup_v7.8.exe`，确认能下载并装到 Program Files。
3. **开机校时任务**：真机确认 `schtasks /query /tn WwxAutoScheduleTimeSync` 存在。
4. （可选）**更新包瘦身**：117 MB 主要是 43 张壁纸；或做增量（zstd/bsdiff）。

---

## 已完成

### v7.8 · 用户 TODOList 全量修复（2026-12-04）

- 换课按位置、本周两天互换、日期/单双周校准、设置 25 秒、工具窗口非置顶。
- 壁纸回退与即时刷新、壁纸模式迁入壁纸管理、26 套浅色 + 调色板。
- 创建课表触屏、晚自习时间 + 旧 JSON 补录、晚自习/作业窗口 + 常用语。
- 已过课程配作业、查看今日作业、自动关机重做、横版缩放/穿透。
- 自动更新 6h→30min、手动检查加固、全局异常日志。
- 测试：`tests/test_78_features.py` 9 项全绿；壁纸/UI/更新回归通过。
- 说明：`_docs/releases/v7.8.md`、`_docs/changes/2026-12-04-v7.8-用户TODO修复.md`。
- 已发布：<https://github.com/Wei-Wei-Xuan/WwxAutoSchedule/releases/tag/v7.8>
  （update_v7.8.zip / Setup_v7.8.exe / WebSetup_v7.8.exe / latest.json）。

### T5 · GitHub Releases 跨网自动更新（v7.6 已发布）

- 方案：`_docs/design/T5-调研-GitHub自动更新.md`
- 实施：`_docs/changes/2026-11-28-GitHub自动更新接入.md`
- 新增：`version.py`、`utils/version_utils.py`、`utils/time_sync.py`、`utils/net_tls.py`、
  `update/github_source.py`、`update/github_download.py`、`update/github_updater.py`
- 安装器：`packaging/installer/*.cs`、`make_setup.py`（离线 117 MB）、
  `make_web_setup.py`（联网 335 KB）
- 发布：`packaging/make_release.py`、`publish_release.py`、
  `.github/workflows/release.yml`（开关 `RELEASE_VIA_ACTIONS`）
- 仓库/Release：<https://github.com/Wei-Wei-Xuan/WwxAutoSchedule/releases/tag/v7.6>
- 验证：28 个 L2 + 6 项冒烟全绿；真机下载 116.9 MB / 180 s / SHA-256 通过；
  用户真机安装离线包成功。

### T6 阶段 1 · 壁纸导入 + 工具窗口独立

- 详情：`_docs/changes/2026-11-27-壁纸导入与窗口独立.md`（L3 真机待验收）

### T4 · 局域网通信重写

- 详情：`_docs/changes/2026-11-27-局域网通信重写.md`（L3 真机待验收）

---

## 待确认 / 已知问题

- [x] `swap_course_dialog.py` 缺 `QFrame/QWidget` import（7.8 已修）
- [x] `_replace_in_list` 只替换首个同名课（7.8 改为按 index）
- [x] `ui/dialogs/swap_with_day_dialog.py` 是否已接入（7.8 已接入为“本周调课”）
- [ ] `SettingsWindow` 每次点击新建（用户决定暂不做单例）
- [ ] `core/file_utils.py`(29 行) 是否死代码
- [ ] `update/manifest_builder.py` 已废弃，是否删除
- [ ] 管理员密钥硬编码（`admin_auth.py:27`）——源码已公开，风险由用户接受
- [ ] `packaging/Setup.iss`（Inno）已弃用，是否删除
- [ ] README 第 6/11 章仍是旧版本描述，待同步
