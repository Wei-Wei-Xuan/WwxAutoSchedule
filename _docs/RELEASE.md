# 发布与更新流程（RELEASE）

> 本文是**发版唯一操作手册**。改完功能要发新版时，从头照做即可。
> 相关：`_docs/BUILD.md`（工具链）、`_docs/changes/2026-11-28-GitHub自动更新接入.md`（原理与实现）。
> 最后更新：2026-11-28

---

## 0. 先搞清楚三个包的区别

| 产物 | 谁用 | 大小 | 怎么产生 |
|---|---|---|---|
| `update_v<版本>.zip` | **已经装了课表的机器**（自动更新） | ~117 MB | `make_release.py` |
| `WwxAutoSchedule_Setup_v<版本>.exe` | **第一次装**的机器（离线） | ~117 MB | `make_setup.py` |
| `WwxAutoSchedule_WebSetup_v<版本>.exe` | **第一次装**、网络好的机器（联网） | ~335 KB | `make_web_setup.py` |
| `latest.json` | 备用清单（当前客户端不依赖） | 1 KB | `make_release.py` |

> 自动更新**只认 `update_v*.zip`**，安装包不参与自动更新。
> 每次发版：更新包必须传；两个安装包按需传（首装机器多就传离线包）。
> **8.0 起安装位置是 `C:\ProgramData\WwxAutoSchedule`**（安装器授予 Users Modify），
> 这是静默自更新能成功的前提；旧版装在 Program Files 的机器要先跑一次新安装包迁移。

---

## 1. 版本号规则（唯一真相）

1. **`Schedule7.5/version.py` 的 `APP_VERSION` 是唯一真相**：
   ```python
   APP_VERSION = "7.7"
   GITHUB_REPO = "Wei-Wei-Xuan/WwxAutoSchedule"
   ```
2. Release 的 tag 必须是 `v` + 同一个版本号（`v7.7`）；
3. 更新包资产必须命名为 `update_v7.7.zip`（正则 `^update_v\d+(\.\d+)*\.zip$`）；
4. `make_release.py` 会校验「tag 参数 == version.py」，不一致直接失败；
5. 客户端启动时把 `APP_VERSION` 写回 `config.json`，**不要手改 config 里的版本号**。

---

## 2. 发布前检查清单

- [ ] 功能改完，`cd Schedule7.5 && python main.py` 能启动
- [ ] `python -m compileall -q Schedule7.5` 通过
- [ ] 关键测试跑过：`python tests\test_github_source.py`、`test_github_download.py`、`test_updater_script.py`、`test_lan_network.py`
- [ ] `Schedule7.5/version.py` 的 `APP_VERSION` 已改成新版本号
- [ ] `GITHUB_REPO` 没被误改
- [ ] 发布说明写好（兼容性！新旧版本混跑聊天不通这条每次都要看情况写）
- [ ] 本机 `git status` 干净，改动已提交、已 push

---

## 3. 构建（Nuitka，约 14 分钟）

**必须在 `D:\WwxAutoSchedule` 这种纯 ASCII 路径下构建**（中文路径必失败）。

```powershell
cd D:\WwxAutoSchedule\Schedule7.5
python -m nuitka --standalone --msvc=latest --windows-console-mode=disable `
  --enable-plugin=pyqt5 `
  --include-data-dir=Resource=Resource `
  --include-data-file=icon.ico=icon.ico `
  --include-data-file=myfont.TTF=myfont.TTF `
  --include-data-file=about.html=about.html `
  --include-data-file=ui\schedule_creator_style.qss=ui\schedule_creator_style.qss `
  --include-package-data=certifi --include-package=ifaddr `
  --output-dir=build_nuitka --assume-yes-for-downloads `
  --windows-icon-from-ico=icon.ico main.py
```

产物：`Schedule7.5\build_nuitka\main.dist\`（约 181 MB / 129 个文件，`main.exe` 21.7 MB）。

> 首次更久（要编译依赖）；之后有 clcache 会快一些。**必须后台跑，不要同步等**。
> **`build_nuitka/` 是构建产物，不入库、发完可删**（2026-11-28 已清理过一次，521 MB）。

---

## 4. 生成发布物

```powershell
cd D:\WwxAutoSchedule

# 1) 更新包 + sha256 + latest.json（必须）
python packaging\make_release.py --dist Schedule7.5\build_nuitka\main.dist `
  --version 7.7 --out dist --notes _docs\releases\v7.7.md

# 2) 离线安装包（可选，首装机器多时做）
python packaging\make_setup.py --payload dist\update_v7.7.zip `
  --version 7.7 --out dist\WwxAutoSchedule_Setup_v7.7.exe --icon Schedule7.5\icon.ico

# 3) 联网安装包（可选，几百 KB）
python packaging\make_web_setup.py --version 7.7 `
  --out dist\WwxAutoSchedule_WebSetup_v7.7.exe --icon Schedule7.5\icon.ico
```

产物都在 `dist\`（已被 `.gitignore` 忽略，不入库）。

安装器源码：`packaging/installer/Installer.cs`（离线）、`WebInstaller.cs`（联网）、
`Uninstaller.cs`（卸载器）。改安装器逻辑后重新跑上面第 2/3 步即可，**不要再用 Inno Setup**。

---

## 5. 发布到 GitHub（两条路，二选一）

### 5.1 本机发布（推荐，最可控）

前提：本机已 push 过仓库（Git Credential Manager 里有凭据），或设置环境变量 `GITHUB_TOKEN`。

```powershell
cd D:\WwxAutoSchedule
python packaging\publish_release.py --tag v7.7 --title "v7.7" `
  --notes-file _docs\releases\v7.7.md `
  --asset dist\update_v7.7.zip dist\latest.json `
          dist\WwxAutoSchedule_Setup_v7.7.exe `
          dist\WwxAutoSchedule_WebSetup_v7.7.exe
```

- 脚本会：创建 release（已存在则复用）→ 逐个上传 → 打印每个资产的下载地址；
- 同名资产默认跳过；要覆盖加 `--replace`（会先删后传）；
- **上传 117 MB 约 4–6 分钟**，慢网可 `run_in_background`；
- 发布成功后，tag 会自动创建在默认分支当前提交上。

> ⚠️ 本机发布时**不要同时用 Actions 发同一个 tag**（会重复构建）。
> 工作流已加开关：仓库 Variables 里没有 `RELEASE_VIA_ACTIONS=true` 时，CI 任务直接跳过。

### 5.2 Actions 自动发布（可选，本机不在时）

前置（每仓库一次）：

1. 仓库 Settings → Secrets and variables → Actions → **Variables** → 新建
   `RELEASE_VIA_ACTIONS` = `true`；
2. 确认 Actions 允许运行（公开仓库标准 runner 免费）。

流程：

```powershell
cd D:\WwxAutoSchedule
# 改好 version.py，提交并 push
git add -A; git commit -m "release: v7.7"; git push
# 打 tag 并推
git tag v7.7; git push origin v7.7
```

推 tag 后 GitHub 在 windows-latest 上自动：Nuitka 编译 → 生成 zip/安装包 → 发布 Release。
耗时约 20–40 分钟，结果在 Actions 页面看。

> 想关闭 CI：把 `RELEASE_VIA_ACTIONS` 删掉或设为 `false`。

---

## 6. 发布后验证（必做，2 分钟）

```powershell
# 1) 看 release 资产
python -c "import requests,sys;sys.path.insert(0,r'Schedule7.5');from utils import net_tls;
s=net_tls.new_session();r=s.get('https://api.github.com/repos/Wei-Wei-Xuan/WwxAutoSchedule/releases/latest',headers={'User-Agent':'w'});
print(r.json()['tag_name']);[print(a['name'],a['size'],a.get('digest')) for a in r.json()['assets']]"

# 2) 用客户端代码自检（会真的读 release，不下载）
cd Schedule7.5
python -c "from update.github_source import fetch_latest; r=fetch_latest('Wei-Wei-Xuan/WwxAutoSchedule'); print(r.version, r.asset_name, r.sha256[:16])"
```

3. 到一台**已装旧版**的机器看日志（`%APPDATA%\WwxAutoSchedule\logs\app.log`）：
   - 启动 45 秒后出现 `[GitHub] 检查最新版本…`；
   - 发现新版后 `[GitHub下载] 开始下载…`；
   - 下载完 `[GitHub] 新版本 x 已下载，下次启动时自动安装`；
   - **重启后**出现 `[更新] 已确认新版本生效：x`。

---

## 7. 客户端更新机制（为什么“上传 release 就自动更新”）

```
程序启动
 ├─ 45 秒后首次检查，之后每 30 分钟 ±5 分钟（7.8 起；静默下载，下次启动安装）
 ├─ GET api.github.com/repos/<repo>/releases/latest
 ├─ 版本比较（本地 APP_VERSION / config.app_version）
 ├─ 发现新版 → GET /releases/assets/<id>（Accept: octet-stream）→ 302 到 CDN
 ├─ 24 路 Range 并发下载 → .part → SHA-256 校验（= release asset 的 digest）
 ├─ 写 update/meta.json + config.pending_version
 └─ **下次启动**：check_for_updates_local() 解压 → 备份 → 原子替换 → applied.json → 重启
```

关键点（改代码时别破坏）：

- 模式是 `download_only`：**下载不重启**，下次开机才装；
- 版本号只在 `applied.json` 出现后由新版本启动回读，**下载成功不改版本号**；
- 资产没有 `digest`（SHA-256）时**拒绝更新**；
- 直连 `github.com` 可能不通，客户端走 `api.github.com` 资产接口，**不要改回 `browser_download_url` 下载**；
- HTTPS 用 Windows 证书库（`utils/net_tls.py`），不要改成 certifi-only；
- 系统时间错（如 2022 年）会 TLS 失败，`utils/time_sync.py` 会在启动时校准。

---

## 8. 回滚

| 场景 | 做法 |
|---|---|
| 新版有 bug | 修好后发**更高版本**（客户端永不降级）；本地保留上一版 `update_vX.zip` |
| 只是某个功能坏了 | 设置页关掉 `github_update.enabled`，临时停用自动更新 |
| 安装包有问题 | 用 `publish_release.py --replace` 覆盖同名资产，或发新版本 |
| 误发 release | 删除该 Release（不可变发布开启后不能删资产，需发新版本） |

---

## 9. 常见故障对照表

| 现象 | 原因 | 处理 |
|---|---|---|
| 日志 `SSLError` | 证书链问题 | 已用系统证书库；检查系统时间 |
| 日志 `网络请求失败` / 超时 | GitHub 被墙 / DNS 污染 | 换网络；学校网络需放行 `api.github.com` 与 `release-assets.githubusercontent.com` |
| `403 / 限流` | 60 次/小时/IP 用满 | 等待自动冷却；不要频繁手动检查 |
| 下载很慢（<100 KB/s） | 单连接被限速 / 代理 | 客户端已用并发；安装器是单流，慢网用离线包 |
| `更新服务器暂不可达` | 局域网通道问题 | 与 GitHub 无关，查 12347 端口/防火墙 |
| 安装包双击报 `Error 5` | 安全软件/系统策略拦截临时目录 | **不要命令行硬试**，退出安全软件/重启后手动双击（见 AGENTS 5.1） |
| 装完版本号没变 | `applied.json` 没生成 | 看 `%APPDATA%\...\update\updater.log`；确认主程序已退出 |
| Actions 不跑 | `RELEASE_VIA_ACTIONS` 未开，或 tag 所在提交没有 workflow | 见 5.2 |

---

## 10. 一页速查（发版时照着敲）

```powershell
# 0) 改版本号
notepad Schedule7.5\version.py        # APP_VERSION = "7.7"

# 1) 构建（约 14 分钟，后台跑）
cd Schedule7.5
python -m nuitka --standalone --msvc=latest --windows-console-mode=disable --enable-plugin=pyqt5 `
  --include-data-dir=Resource=Resource --include-data-file=icon.ico=icon.ico `
  --include-data-file=myfont.TTF=myfont.TTF --include-data-file=about.html=about.html `
  --include-data-file=ui\schedule_creator_style.qss=ui\schedule_creator_style.qss `
  --include-package-data=certifi --include-package=ifaddr `
  --output-dir=build_nuitka --assume-yes-for-downloads --windows-icon-from-ico=icon.ico main.py
cd ..

# 2) 打包
python packaging\make_release.py --dist Schedule7.5\build_nuitka\main.dist --version 7.7 --out dist --notes _docs\releases\v7.7.md
python packaging\make_setup.py --payload dist\update_v7.7.zip --version 7.7 --out dist\WwxAutoSchedule_Setup_v7.7.exe --icon Schedule7.5\icon.ico
python packaging\make_web_setup.py --version 7.7 --out dist\WwxAutoSchedule_WebSetup_v7.7.exe --icon Schedule7.5\icon.ico

# 3) 发布 + 验证
python packaging\publish_release.py --tag v7.7 --title "v7.7" --notes-file _docs\releases\v7.7.md `
  --asset dist\update_v7.7.zip dist\latest.json dist\WwxAutoSchedule_Setup_v7.7.exe dist\WwxAutoSchedule_WebSetup_v7.7.exe
```
