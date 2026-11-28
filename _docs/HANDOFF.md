# 交接单（HANDOFF）

> **新会话、新工作区、新机器——先读这一页。**
> 最后更新：2026-11-27 ｜ 状态：**T6 壁纸导入阶段 1 已完成（L1/L2 通过，L3 待真机）**；T6 阶段 2"仅渲染字体"待做

---

## 1. 一句话现状

项目 **v7.5**（Python 3.11 + PyQt5，约 **18,800 行 / 57 个 py**）。
刚完成 **T6 阶段 1：壁纸导入模块 + 工具窗口独立化**——新增壁纸管理窗口、
按屏幕分辨率自动裁切、文字字号随背景高度等比换算；设置/外观/壁纸窗口全部改为
独立非模态顶层窗口。L2 自动化测试全部通过。
**下一步是 T6 阶段 2："仅渲染字体"覆盖层模式（用户要逐步监督）。**

---

## 2. 已完成（按时间）

| 提交 | 内容 |
|---|---|
| `85311d6` | git 基线，165 文件入库 |
| `9a865c6` | `_docs/` 三件套 |
| `a0ddfa1` | 工作区分类归档 |
| `2e3ef53` | `AGENTS.md` 入口 + `WORKFLOW.md` |
| `784e938` | "仅当天"换课修复；换课/设置窗口空闲自动关闭 |
| `61662d7` / `83755d1` / `6c76b6f` | 文档同步、HANDOFF、打包结论 |
| （本次） | **T4 网络重写**：HTTP 传输 + 持久化发件箱 + 断点续传 + 更新链路修复 |
| （本次，未提交） | **T6 阶段 1**：壁纸导入窗口 + 分辨率归一 + 字号等比缩放 + 工具窗口非模态 |

T4 细节见 **`_docs/changes/2026-11-27-局域网通信重写.md`**，
选型见 **`_docs/design/T4-调研-局域网选型.md`**。
T6 阶段 1 见 **`_docs/changes/2026-11-27-壁纸导入与窗口独立.md`**。

---

## 3. 网络模块现状（最重要的一页）

### 端口
| 端口 | 协议 | 用途 |
|---|---|---|
| 12345/UDP | 广播 | 发现、心跳、管理员配置同步、广播 ACK、更新通知 |
| **12346/TCP** | **HTTP** | `POST /api/message`、`GET /api/health` |
| 12347/TCP | HTTP | `GET /files/<name>` 与 `/<name>`（兼容旧版），支持 Range 断点 |

### 关键文件
```
network/protocol.py         消息模型（实测 20 种，枚举值不可改）
network/netinfo.py          本机 IP / 网卡广播地址（ifaddr 可选，缺失自动降级）
network/client_manager.py   在线表（线程安全，touch_client 用消息续命）
network/outbox.py           持久化发件箱（%APPDATA%\WwxAutoSchedule\network\outbox.json）
network/http_server.py      ThreadingHTTPServer + Range/ETag
network/message_server.py   HTTP 投递 + 发件箱 + 去重
network/broadcast_server.py UDP 发现 + 管理员同步
network/file_server.py      12347 文件服务（常驻，不再 600s 自杀）
network/network_manager.py  装配；ensure_file_server() / get_file_url(peer_ip)
```

### 更新链路（已重做）
```
管理员上传 ZIP（.part 原子复制 + 复制后哈希校验 + meta 原子写）
  → ensure_file_server() 自检 /api/health 通过
  → ADMIN_STATUS 广播（含 version/sha/size/server_ip/server_ips）
  → 客户端 5s 内收到 → 多地址探测（Range: bytes=0-0，兼容旧服务端）
  → .part 断点续传（3 次退避）→ SHA-256 → 解压（zip-slip 防护/自动展平）
  → 启动更新脚本（打包后走 main.exe --run-updater）
  → 主程序 1.5s 后退出（main.py 新增）→ 脚本等父进程退出（上限 90s）
  → 跨盘先暂存到同盘 → 原子替换（旧目录带时间戳保留）→ 写 applied.json → 重启
  → 新版本启动读 applied.json 更新 app_version，5 秒后清理旧版本目录
```

---

## 4. 未验证事项（L3，只有用户能做）

### T4 网络 / 更新
1. 两台真机互发现、聊天、离线消息补发。
2. 管理员广播 → 客户端 ACK → 状态栏确认进度。
3. 远端日志：管理员拉取客户端日志。
4. **推送更新全流程**（上传→广播→下载→退出→替换→重启→版本号变新）。
5. 下载中断网 → 恢复后续传（`.part` 继续增长，不从头来）。
6. **打包后** `main.exe --run-updater` 分支（L2 用的是 python.exe）。
7. 跨盘安装（程序在 D:、`%APPDATA%` 在 C:）的暂存+替换。
8. 多网卡机器（有线+无线同时连）的更新下载地址选择。

### 上一轮遗留（换课/弹窗，仍未真机验收）
1. "仅更换当天"立即生效、次日恢复。
2. 换课弹窗 15s / 设置窗口 45s 自动关闭；打开课表编辑器不被关。

### T6 壁纸导入（阶段 1）
1. 设置窗口开着时主窗口仍可点击、可调课；两层窗口互不阻挡。
2. 拖拽单张/多张/整个文件夹；中文名；手机竖拍照片方向。
3. 保存并应用后立即换壁纸，下一节课自动轮播下一张。
4. 删除壁纸后不再出现。
5. 1366×768 / 1080p / 2K / 4K 下文字占比一致。
6. 打包后 AppData 用户壁纸与 Resource 内置风格都能读到。

---

## 5. 已知坑（别重复踩）

1. **新旧版本混跑时实时聊天不通**：12346 从裸 TCP 改成 HTTP。更新通道兼容
   （12347 + `/<zip>` 根路径），所以先让管理员推一版新客户端即可。
2. `swap_course_dialog.py` 缺 `QFrame`/`QWidget` import（点"替换课程"静默失败）。
3. `_replace_in_list` 只替换首个同名课（用户决定不修）。
4. **工具窗口不要再传 parent**：设置/外观/壁纸管理统一走 `ui/window_registry.py`；
   传了 parent 就会重新变成主窗口的属主窗口，主窗口点不动。
5. **用户壁纸在 AppData**：`%APPDATA%\WwxAutoSchedule\wallpaper_styles\custom\`，
   不在 `Resource/wallpaper_styles/`（安装目录更新会被整目录替换）。
6. 壁纸 `style.json` 的 `size` 是**按 1600 高设计稿**写的，渲染时会按背景高度换算；
   不要按某个固定分辨率去调字号。
7. `packaging/Setup.iss` 写死路径，换目录必须改。
8. **Nuitka 必须 ASCII 路径**。
9. `ui/dialogs/swap_with_day_dialog.py` 是死文件。
10. **不要**在 `base_window` 里给所有窗口加自动关闭（D19）。
11. `%APPDATA%\...\network\outbox.json` 是发件箱：排查"消息延迟"先看它。
12. `update/applied.json` 是版本生效标记：**只有它出现才代表更新成功**，
    别再在"下载完成"时就改 app_version。
13. `ifaddr` 是**可选**依赖：没装时 `netinfo` 走 `/24` 启发式，功能不缺失但多网卡精度低。

---

## 6. 环境事实（2026-11-27 实测）

| 项 | 值 |
|---|---|
| Python | 3.11.5（`%LOCALAPPDATA%\Programs\Python\Python311\python.exe`） |
| PyQt5 | ✅ 5.15.11 |
| requests / urllib3 | ✅ 2.32.3 / 2.4.0（已有依赖） |
| **ifaddr** | ✅ 已装 0.2.0（MIT，纯 Python；可选） |
| pyflakes | ✅ 4.1.0（静态检查用） |
| Nuitka | ✅ 4.1.3；C 编译器 ✅ VS 2022 |
| Inno Setup | ❌ 未安装（只有安装器） |
| 网络 | `github.com`/codeload **不通**；`api.github.com`、`raw.githubusercontent.com`、PyPI **通** |
| D 盘剩余 | 131.8 GB |

复跑 L2：
```powershell
cd D:\WwxAutoSchedule
python tests\test_lan_network.py
python tests\test_updater_script.py
python tests\smoke_network_manager.py
python tests\e2e_two_nodes.py
python tests\smoke_ui_offscreen.py
python tests\test_wallpaper_manager.py
```

---

## 7. 迁移说明（历史）

旧路径：`E:\Programming\Python\vibe coding课表项目26年暑假项目`
新路径：`D:\WwxAutoSchedule`（复制迁移，E 盘保留备份）。

---

## 8. 新会话怎么开场

```
按 AGENTS.md 开工，继续 T5
```

我应当立刻能答出：项目是什么、主程序在哪、禁区、T4 做了什么、T5 是什么。
**答不出 = 记录失效，回来改 `AGENTS.md` 第 7 节。**
