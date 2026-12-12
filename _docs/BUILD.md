# 打包构建（BUILD）

> 实测日期：2026-11-27（2026-11-28 更新安装器部分）｜ 结论基于真机探测，不是推断。
> 目的：下次要打包时，读这一份就够，不必重新摸索。
> **发版完整流程见 `_docs/RELEASE.md`，本文只讲工具链与命令。**

---

## 一、工具链现状

| 组件 | 状态 | 位置 / 版本 |
|---|---|---|
| Python | ✅ | 3.11.5 `C:\Users\Administrator\AppData\Local\Programs\Python\Python311\python.exe` |
| PyQt5 | ✅ | 已装在同环境 site-packages |
| **Nuitka** | ✅ | **4.1.3**（Python→C 转译 + 编译） |
| C 编译器 | ✅ | Visual Studio **Community 2022**（含 VC++ 工具链，vswhere 可检出） |
| **csc（.NET Framework 4.8）** | ✅ | `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`，用于编译自研安装器 |
| **Inno Setup** | ⛔ **已弃用** | 装了但生成物在本机/部分 Windows 上装不上（Error 5）；不要再用 |
| **NSIS** | ⛔ **已弃用** | 同上，进程退出 0 但什么都没装 |
| D 盘 | ✅ 存在 | 可用于 ASCII 构建路径 |

> 2026-11-28 起，安装包由 **自研 C# 安装器** 生成：
> `packaging/installer/Installer.cs`（离线）、`WebInstaller.cs`（联网）、`Uninstaller.cs`（卸载），
> 编译脚本 `packaging/make_setup.py` / `make_web_setup.py`。详见 `_docs/RELEASE.md` 第 4 节。

---

## 二、两个硬障碍

### 2.1 中文路径

> **2026-11-27 已解决**：工作区迁移到 `D:\WwxAutoSchedule`，路径全 ASCII，
> 可以直接在原位构建，不再需要复制到别的目录。

（历史背景）README 第 11 节明确要求全英文路径。迁移前的旧路径
`E:\Programming\Python\vibe coding课表项目26年暑假项目\` 含中文和空格，
Nuitka 必失败，所以当时需要先 `robocopy` 到 `D:\Schedule7.5` 之类的位置。

现在源码位于 `D:\WwxAutoSchedule\Schedule7.5`，已经是纯 ASCII，可直接构建。

`main.py` 里的相对路径（`icon.ico`、`myfont.TTF`、`about.html`、`Resource\`）都相对于脚本目录，复制后能正常工作。

### 2.2 沙箱写权限（当前最实际的卡点）

实测结果（2026-11-27）：

| 路径 | 写入 | 后果 |
|---|---|---|
| `D:\_dsh_probe.txt` | ❌ 拒绝访问 | 无法建构建目录 |
| `%LOCALAPPDATA%\Nuitka\` | ❌ 拒绝访问 | **Nuitka 无法写编译器缓存** |
| `%TEMP%` | ❌ 拒绝访问 | 无法解压/中转 |
| 工作区内 | ✅ 允许 | 仅此一处 |

证据：`python -m nuitka --version` 直接抛

```
SConsLockFailure: Timeout waiting for lock on
C:\Users\Administrator\AppData\Local\Nuitka\Nuitka\Cache\scons-msvc-config\content-14.3.json
```

不是 Nuitka 坏了，是它写不了缓存目录。

**结论：在默认 `workspace-write` 权限下，Nuitka 构建与 Inno Setup 安装都必然失败。**

---

## 三、构建步骤（拿到权限后照做）

### 3.1 Nuitka（生成 main.dist）

```powershell
cd /d "D:\WwxAutoSchedule\Schedule7.5"
python -m nuitka --standalone --msvc=latest --windows-console-mode=disable `
  --enable-plugin=pyqt5 `
  --include-data-dir=Resource=Resource `
  --include-data-file=icon.ico=icon.ico `
  --include-data-file=myfont.TTF=myfont.TTF `
  --include-data-file=about.html=about.html `
  --include-data-file=ui\schedule_creator_style.qss=ui\schedule_creator_style.qss `
  --output-dir=build_nuitka --assume-yes-for-downloads `
  --windows-icon-from-ico=icon.ico main.py
```

产物：`D:\WwxAutoSchedule\Schedule7.5\build_nuitka\main.dist\`

**耗时**：PyQt5 standalone 通常 **10–30 分钟**（首次更久，要下载/编译依赖）。必须用后台任务跑，不能同步等。

> 注意：README 写的是 `--include-data-file=myfont.ttf`（小写），实际文件名是 `myfont.TTF`。Windows 不区分大小写，无影响。

### 3.2 Inno Setup（生成安装包）

```powershell
# 静默安装（装到非系统盘，避开 Program Files 权限）
.\innosetup-6.7.3.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="D:\InnoSetup6"

# 编译
D:\InnoSetup6\ISCC.exe /Qp packaging\Setup.iss
```

`packaging/Setup.iss` 里是**写死的绝对路径**（`D:\Schedule7.5\build_nuitka`），换目录必须同步改第 34/36/47/48 行。

---

## 四、三个可行方案

| 方案 | 做法 | 前提 | 评价 |
|---|---|---|---|
| **A** | 批准一次 `danger-full-access`，由 AI 全流程执行 | 用户点一次授权 | 一步到位，但要等 10–30 分钟且占用会话 |
| **B** | AI 写 `packaging\build.ps1` 一键脚本，用户双击运行 | 无 | **推荐**：脚本固化，用户以后一句话搞定，不受沙箱限制 |
| **C** | AI 只做静态检查（语法、路径、依赖完整性），构建交给用户 | 无 | 最保守，但无法验证"真能打包" |

---

## 五、可以做的静态检查（不需要构建权限）

0. **网络/更新模块的 L2 测试**（不依赖打包，先跑这个）：
   ```powershell
   cd D:\WwxAutoSchedule
   python tests\test_lan_network.py
   python tests\test_updater_script.py
   python tests\smoke_network_manager.py
   python tests\e2e_two_nodes.py
   python tests\smoke_ui_offscreen.py
   ```
1. `py_compile` 全部 py 文件
2. 检查 `--include-data-file` 列出的文件是否都存在
3. 检查 `main.py` 里是否有硬编码的绝对路径
4. 检查 `Resource/` 是否被代码以相对路径引用完整
5. 检查 `Setup.iss` 的 `Source:` 目标是否存在

这些能提前排掉大部分"打包后才炸"的问题。

---

## 六、T4 之后打包注意事项

1. **可选依赖 `ifaddr`**（MIT，纯 Python）：装了会让多网卡广播地址更准；
   没装 `network/netinfo.py` 会自动降级为 `/24` 启发式，功能不缺失。
   建议构建机执行 `python -m pip install ifaddr`，Nuitka 会自动收集。
2. **新增了 `--run-updater` 入口**：打包后更新脚本由 `main.exe --run-updater <script>`
   执行（旧版用 `sys.executable` 指向 python.exe，打包后是 main.exe，脚本从未执行）。
   打包后必须真机验证一次更新流程，确认 `%APPDATA%\...\update\updater.log` 有内容。
3. **端口未变**：12345/UDP、12346/TCP（现在是 HTTP）、12347/TCP。
   如安装包含防火墙规则，按这三个端口放行即可。
4. **HTTPS 信任（T5 新增）**：GitHub 自动更新走 `utils/net_tls.py`，
   **用 Windows 系统证书库**（`ssl.create_default_context` + `load_default_certs`），
   不再依赖 certifi 的 `cacert.pem`。这样在学校 TLS 审计 / Watt Toolkit 等
   装了自签根证书的环境也能用。打包后仍要看一眼日志有没有 `SSLError`。
5. **版本号（T5 新增）**：发布前改 `Schedule7.5/version.py` 的 `APP_VERSION` 和
   `GITHUB_REPO`；`packaging/make_release.py` 会校验版本号与 `--version` 一致。

---

## 七、安装包（2026-11-28 起：自研，替代 Inno）

```powershell
# 离线安装包（117 MB，stub + 尾部附加 update zip）
python packaging\make_setup.py --payload dist\update_v7.6.zip --version 7.6 ^
  --out dist\WwxAutoSchedule_Setup_v7.6.exe --icon Schedule7.5\icon.ico

# 联网安装包（335 KB，安装时下载最新版）
python packaging\make_web_setup.py --version 7.6 ^
  --out dist\WwxAutoSchedule_WebSetup_v7.6.exe --icon Schedule7.5\icon.ico
```

- 编译用 .NET Framework 的 `csc.exe`（脚本里写死路径，Win10/11 自带）；
- 安装器默认写 `C:\ProgramData\WwxAutoSchedule`（8.0 起；为了普通用户能自更新），
  再 `icacls` 授予 Users Modify，创建开始菜单/桌面快捷方式与 HKLM 卸载项；
- 安装/卸载必须在正常用户双击（或管理员）上下文验证；
  本工作区命令行启动的进程会被降权，装不了系统目录（见 `AGENTS.md` 5.1）。

---

## 八、构建目录清理

- `Schedule7.5/build_nuitka/` 约 **521 MB**，是构建缓存 + 产物，**不入库，发完可删**；
- `dist/` 是发布物（更新包/安装包），**不入库**，按需保留；
- 临时探针/测试产物统一用 `_tmp_` 前缀，`.gitignore` 已忽略，可整批删除。
