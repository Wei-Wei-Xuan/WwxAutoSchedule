# 待办（TODO）

> 规则：一次只推进一项。完成的移到「已完成」并附 commit。
> **每次开新会话，我先读这里。**
> 发布流程见 `_docs/RELEASE.md`。

---

## 进行中

**v8.0（2026-12-12）**：晚自习自动横版 + 作业滚动字幕 + 托盘常驻 + 自动更新死循环修复，
已打包并发布到 GitHub Release `v8.0`（更新包 / 离线包 / 联网包）。真机验收项：

1. 把晚自习时间改到当前时刻，看竖版是否自动换成横条（不重启）；
2. 横条上是否只有「时间 / 滚动作业 / 设置」，字幕能否看清、悬停暂停；
3. 设置 → 横版窗口设置里改字号/速度，是否立即生效；
4. 作业清空时中间是否提示「点这里配置」，点击能否打开作业窗口；
5. 设置 → 配置今日作业、托盘菜单 → 配置今日作业 是否都能打开；
6. 任务栏（和 Alt+Tab）里是否已经没有课表图标，托盘双击能否恢复；
7. 晚自习结束后是否自动换回竖版（或白天的横条）；
8. 横条时间右边的「- 距下课 / 距上课 mm:ss」是否跟随上课、课间正确切换；
9. 横条上沿 2 像素进度线是否看得见、是否按本节/课间进度增长；
10. 设置里改作业字幕颜色是否立即生效；「作者及更多」是否不再自动弹浏览器；
11. **自动更新**：先运行新版安装包（会把程序迁到 `C:\ProgramData\WwxAutoSchedule`），
    再发一个更高的测试版本，确认「下载 → 重启 → 替换 → 版本号变化 → 不再重启」；
12. 故意把程序装到 Program Files，再次检查是否只提示“无法写入”而**不再无限重启**。

## 下一步（按优先级）

1. **真机验收 v8.0**（上面 7 项）。
2. **v7.8 遗留验收**：换课按节次、日期校准、自动关机、鼠标穿透、自动更新。
3. **开机校时任务**：真机确认 `schtasks /query /tn WwxAutoScheduleTimeSync` 存在。
4. （可选）**更新包瘦身**：117 MB 主要是 43 张壁纸；或做增量（zstd/bsdiff）。
5. （可选）**发 v8.0 到 GitHub**：用户明确要求本次不推送，需要时再走 `_docs/RELEASE.md`。

---

## 已完成

### v8.0 · 晚自习横条、作业字幕与托盘（2026-12-12）

- 晚自习时段自动竖版↔横版切换（不重启），启动时直接按状态选窗口。
- 横条排版：左时间 / 中滚动作业 / 右设置；作业字幕字号与速度可调、立即生效。
- 未登记作业时显示「点这里配置」；设置与托盘菜单都加了「配置今日作业」。
- 竖版与横条都只留托盘、去掉任务栏图标；×/— 收进托盘。
- 版本号 8.0（程序/标题/托盘/安装器/About）。
- 测试：`tests/test_80_evening.py` 10 项 + 7.8/UI 回归全绿。
- 说明：`_docs/releases/v8.0.md`、`_docs/changes/2026-12-12-晚自习横条与托盘.md`。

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
