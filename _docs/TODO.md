# 待办（TODO）

> 规则：一次只推进一项。完成的移到「已完成」并附 commit。
> **每次开新会话，我先读这里。**
> 发布流程见 `_docs/RELEASE.md`。

---

## 进行中

（空 —— v7.6 已发布，等真机规模化验收）

## 下一步（按优先级）

1. **真机验证联网安装包**：双击 `WwxAutoSchedule_WebSetup_v7.6.exe`，确认能下载并装到 Program Files。
2. **发 v7.7 验证自动更新全流程**：
   - 改一处小功能 → `version.py` 改 7.7 → 按 `_docs/RELEASE.md` 打包发布；
   - 已装 7.6 的机器 6 小时内自动下载，下次启动安装，版本变 7.7；
   - 重点看日志：`[GitHub] 发现新版本` → `已下载` → 重启后 `已确认新版本生效`。
3. **开机校时任务**：真机确认 `schtasks /query /tn WwxAutoScheduleTimeSync` 存在；
   确认断电重启后时间自动正确。
4. （可选）**更新包瘦身**：117 MB 主要是 43 张壁纸；或做增量（zstd/bsdiff）。

---

## 已完成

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

- [ ] `swap_course_dialog.py` 缺 `QFrame/QWidget` import（点"替换课程"静默失败）
- [ ] `_replace_in_list` 只替换首个同名课
- [ ] `SettingsWindow` 每次点击新建（用户决定暂不做单例）
- [ ] `core/file_utils.py`(29 行) 是否死代码
- [ ] `ui/dialogs/swap_with_day_dialog.py` 是否已接入（疑似死文件）
- [ ] `update/manifest_builder.py` 已废弃，是否删除
- [ ] 管理员密钥硬编码（`admin_auth.py:27`）——源码已公开，风险由用户接受
- [ ] `packaging/Setup.iss`（Inno）已弃用，是否删除
- [ ] README 第 6/11 章仍是旧版本描述，待同步
