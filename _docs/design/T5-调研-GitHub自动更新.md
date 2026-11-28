# T5 阶段 1 · GitHub Releases 自动更新调研

> 调研日期：2026-11-27 ｜ 作者：DSH（lead）
> 结论等级标注：**【实测】** 本机跑出来的数据 · **【文档】** GitHub 官方文档 · **【推断】** 基于前两者的判断
> 本文只做调研与方案，**未改动任何代码**。
>
> **⚠️ 2026-11-28 修订**：用户已决定「源码私有 + 单独公开一个发布仓库 + 客户端直连 GitHub + 不用任何第三方镜像 + 交互方式由我定」。
> 因此第 3 节的"必须走镜像或增量"、第 5 节的"先做管理员中转"**已作废**，以 **第 13 节** 为准。
> 新增实测：GitHub 的 **asset 接口可以 302 到 CDN，完全绕开 `github.com`**；**16 连接并发约 1 MB/s**（12 MB 包 18 秒下完并校验通过）。

---

## 0. 结论先行

| 问题 | 结论 |
|---|---|
| GitHub 能不能做自动更新？ | **能**，而且客户端只需要 2 个 HTTP 请求（查版本 + 下文件）。 |
| GitHub 是"自带自动更新"吗？ | **不是**。GitHub 只提供"发布 + 分发 + 元数据"，检查/下载/替换/回滚仍然是我们自己的代码——好在这部分 `update/updater.py` 已经写好了。 |
| 本机网络能用吗？ | **能，但要换下载入口**：`github.com` 今天完全不通，而 `api.github.com` + `release-assets` 通；单连接只有 34 KB/s，**16 连接并发约 1 MB/s**（12 MB / 18 s 实测）。见第 13 节。 |
| 改动大吗？ | **小**。现有的下载/断点/校验/替换链路可以原样复用，只需新增一个"发现新版本"的入口（下载器换成并发分段）。 |
| 最大的三个坑 | ① `app_version` 默认 `0.0.0`；② `v7.6` 会被解析成 `(0,6,0)`，比 7.5 还小；③ 公开源码会泄漏硬编码管理员密钥 `admin_auth.py:27`（本次已改为"源码私有 + 公开发布仓库"，风险消除）。 |
| 推荐路径 | 客户端直连：`api.github.com` 查版本 → asset 接口 302 → CDN 分段并发下载 → 校验 → 下次启动安装。约 2 个工作日。 |
| 需要你做的 | 注册/建仓/凭据/打包/真机验收/决策（见第 7 节）。代码、脚本、测试、文档我全包。 |

---

## 1. 你的理解哪里对、哪里需要修正

你说的"上传 release 就能自动更新"——**方向对，但中间少了一环**。

GitHub Releases 提供的是：

- 一个**稳定的下载地址**（`releases/download/<tag>/<asset>`）；
- 一个**永远指向最新版**的地址（`releases/latest/download/<asset>`）；
- 一份**结构化元数据**（版本、文件名、大小、SHA-256、发布说明）；
- **不限量的下载带宽**（【文档】[about-releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)：单个资产 < 2 GiB、单次发布 ≤ 1000 个资产，总大小与带宽不限）。

它**不**提供：

- 不提供"检查更新"的运行时（没有 SDK、没有推送）；
- 不提供签名信任链（除非开 attestations，本项目用不上）；
- 不提供灰度、回滚、强制升级策略——这些得自己定。

所以"高效的程序自动更新"= **GitHub 负责"发布与分发"** + **我们的客户端负责"检查与安装"**。后者这个项目已经有 80% 了（T4 刚重写过）。

---

## 2. GitHub 侧的机制（客户端要用的接口）

### 2.1 Releases 的数据结构

一个 release = 一个 git tag + 若干资产（asset）+ 一段 Markdown 说明。`GET /repos/{owner}/{repo}/releases/latest` 返回【实测】：

```json
{
  "tag_name": "jq-1.8.2",
  "name": "jq 1.8.2",
  "draft": false,
  "prerelease": false,
  "published_at": "2026-06-24T...",
  "body": "release notes (Markdown)",
  "assets": [
    {
      "name": "jq-1.8.2.tar.gz",
      "size": 1959950,
      "digest": "sha256:71b8d6e8f5fe81f6c6d0d110e3892251f6ce76ed095abd315e26e6e1193af3af",
      "browser_download_url": "https://github.com/jqlang/jq/releases/download/jq-1.8.2/jq-1.8.2.tar.gz"
    }
  ]
}
```

对我们有用的字段只有 6 个：`tag_name`、`assets[].name`、`assets[].size`、`assets[].digest`、`assets[].browser_download_url`、`body`。

**`digest` 是重点**：上传后 GitHub 会自己算 SHA-256 并放在这里【实测】。客户端直接拿它做校验，**不需要我们再单独维护一个哈希文件**，而且它对"镜像/代理换包"是天然免疫的。

> 注意：`digest` 可能是 `null`（老资产或 Git LFS 场景）。拿不到时必须有兜底（见 5.7），否则只能拒绝更新。

### 2.2 两条"查最新版"的通道

| 通道 | 地址 | 需要 API 配额 | 实测表现 |
|---|---|---|---|
| **A. REST API** | `https://api.github.com/repos/{o}/{r}/releases/latest` | 是（60 次/小时/IP） | 【实测】1.0–1.8 s，稳定，字段最全 |
| **B. 固定链接** | `https://github.com/{o}/{r}/releases/latest/download/latest.json` | **否** | 【实测】206/302 正常，但依赖 `github.com` 可达 |
| C. Atom 订阅 | `https://github.com/{o}/{r}/releases.atom` | 否 | 【实测】**29 秒 / 406 KB**，不可用，排除 |

通道 B 是个很好用的补位：**只要在每次发布时把 `latest.json` 作为资产传上去**，客户端就能用一个永不变化的 URL 拿到"最新版的版本号 + 哈希 + 资产名"，完全绕开 API 配额。代价是每次发布多传一个 1 KB 的小文件（脚本可自动生成）。

**推荐：A 为主、B 为备。**（理由：A 的 `digest` 是服务端算的，最可信；B 用于 API 被限流/被墙时兜底。）

### 2.3 下载：302 跳到 CDN，支持断点

`browser_download_url` 不是最终地址，它会 302 到 `release-assets.githubusercontent.com`【实测】：

```
GET https://github.com/{o}/{r}/releases/download/{tag}/{asset}
  → 302 → https://release-assets.githubusercontent.com/github-production-release-asset/...
```

- **Range 可用**：`Range: bytes=0-1023` 返回 `206` + `Content-Range: bytes 0-1023/1959950`【实测】，说明现有的 `.part` 断点续传**直接可用**。
- `requests` 跟随 302 时**会保留 Range 头**【实测，206 证明】。
- 第三方镜像（如 `gh-proxy.com`）同样透传 Range【实测，206】。

### 2.4 配额与限制（必须设计进去）

| 项 | 数值 | 影响 |
|---|---|---|
| 未认证 REST API | **60 次/小时/IP**【文档】 | 学校 NAT 后面几十台机器共享同一个出口 IP → **所有客户端加起来只有 60 次/小时** |
| 条件请求 304 | **仍然扣配额**【实测：先 200 剩 53，再 304 剩 52】 | "加 ETag 省配额"是错的，只能靠**降低检查频率** |
| 单资产大小 | < 2 GiB【文档】 | 我们的包 100 MB 级，无压力 |
| 单 release 资产数 | ≤ 1000【文档】 | 无所谓 |
| 总容量/带宽 | 不限【文档】 | 免费；这是 GitHub 相对自建服务器的最大优势 |
| git 单文件 | 100 MB | **只限制提交进仓库的文件**，release 资产不受此限 |

> **推论**：默认检查间隔必须 ≥ 6 小时并加随机抖动，否则 30 台机器同一天开机就会打满配额。粗算：30 台 × 4 次/天 = 120 次/天 ≈ 5 次/小时，安全；但早上 8:00 集中开机时若无抖动，30 次会挤在 10 分钟内——仍在 60 以内，但加上教师机、重试就会顶到上限。**抖动是必须的。**

### 2.5 不可变发布（2025-10 正式可用）

GitHub 现在支持 **Immutable Releases**：发布后资产和 tag 被锁定，并生成 Sigstore attestation【文档，[changelog](https://github.blog/changelog/2025-10-28-immutable-releases-are-now-generally-available/)】。

- 好处：防"发布后被替换"，供应链更干净；
- 代价：**发错了不能改**，只能发一个更高版本。而且草稿（draft）阶段仍可随意改。
- 建议：流程稳定后再在仓库设置里打开；刚上手时用 **draft → 自测 → publish** 的节奏。

### 2.6 安全边界（说清楚，别夸大）

| 威胁 | `digest` 能防吗 | 备注 |
|---|---|---|
| 下载被截断/损坏 | ✅ | 哈希不匹配就重下 |
| 第三方镜像投毒 | ✅ | 镜像只能改内容，改不了 API 给的哈希 |
| GitHub 账号被盗、发布恶意包 | ❌ | 靠 2FA + 不可变发布 + 你自己审查 |
| 客户端被内嵌 token 后被盗 | ❌ | **所以不要做私有仓库 + 内嵌 PAT 的方案** |

真正的"发布者身份"要靠 Sigstore attestations，验证要装 `gh`/`cosign`，对本项目是过度设计。**TUF（`python-tuf`/`tufup`）同理**：它需要独立的元数据服务器和密钥轮换，运维成本远大于收益；许可证虽然是 MIT，但不建议引入（结论与 D13/D25 一致：净收益为负）。

---

## 3. 本机网络实测（决定方案的关键数据）

### 3.1 可达性

| 目标 | 结果 |
|---|---|
| `api.github.com` | ✅ 200，1.0–1.8 s，多次稳定 |
| `github.com`（网页/下载入口） | ⚠️ 时好时坏：一次 HEAD 200/1.67 s，另一次 `ConnectTimeout` |
| `curl.exe` 访问 `github.com` | ❌ `SSL connect error (35)`，同一时刻 Python `requests` 正常 |
| `raw.githubusercontent.com` | ✅ 200，但**首字节 3–5 s** |
| `codeload.github.com` | ❌ SSL 握手失败 |
| `release-assets.githubusercontent.com` | ✅ 真实资产地址可达，支持 Range |
| `releases.atom` | ⚠️ 29 s / 406 KB，不可用 |
| `gh-proxy.com`（第三方镜像） | ✅ 206，支持 Range |
| `ghfast.top` / `ghproxy.net` / `gh.llkk.cc` / `github.moeyy.xyz` | ❌ 超时 |
| `ghp.ci` / `ghproxy.cc` | ❌ 连接/SSL 失败 |
| `ghproxy.homeboyc.cn` | ❌ 403 |
| `moeyy.cn/gh-proxy/` | ❌ 404（路径格式不对） |

> **镜像的可用性每天在变**，今天只有 `gh-proxy.com` 通过。所以镜像列表**不能写死在代码里只留一个**，必须"多备 + 可配置 + 运行时逐个探测"。

### 3.2 速度（同一时间段对比，排除"整体网慢"）

| 线路 | 实测速度 | 备注 |
|---|---|---|
| 国内 CDN（npmmirror） | **915 KB/s** | 基线：本机带宽正常 |
| GitHub release 直连 | **31–34 KB/s** | 352 MB 的包，30 秒只下了 1 MB |
| `gh-proxy.com` | **244 KB/s** | 约为直连的 7 倍 |
| `files.pythonhosted.org` | 102 KB/s | 参考 |

### 3.3 换算成"用户等待时间"（这是方案选择的依据）

| 包大小 | 直连 34 KB/s | 镜像 244 KB/s | 国内 CDN 915 KB/s |
|---|---|---|---|
| 60 MB | 30 分钟 | 4.2 分钟 | 1.1 分钟 |
| 80 MB | 40 分钟 | 5.5 分钟 | 1.5 分钟 |
| 120 MB | 60 分钟 | 8.4 分钟 | 2.2 分钟 |

> 结论【推断】（**已被 13.3 修正**：改用 API 资产接口 + 多连接并发后可达约 1 MB/s，直连可用；此段保留作为"单流下载"的对照数据）：**单流直连 GitHub 在教室场景不可接受**（会自动更新到一半、断网、重启）。必须满足以下至少一条：
> 1. 走镜像/代理（244 KB/s，5 分钟级，可接受）；
> 2. 做**增量更新**（把 80 MB 变成 5–15 MB，2 分钟级，最彻底）；
> 3. 用"管理员机下载 + 局域网分发"（客户端根本不碰外网）。
>
> 这三条正好对应后面的 P0.5 / P4 / P0。

> ⚠️ 这些数据是 2026-11-27 一个时间点的结果，换网络/换时段会变。落地前应在**教室真实网络**上复测一次，把结果填回本表。

---

## 4. 本项目现状盘点（哪些能直接用）

### 4.1 现有更新链路

```
管理员上传 ZIP → %APPDATA%\...\update\update_v{ver}.zip + meta.json
  → UDP ADMIN_STATUS 广播（含 version/sha256/size/server_ip）
  → 客户端 Updater.on_update_available()
  → _begin_update() 占位（去重 + 失败冷却 120s）
  → _pick_server() 逐地址探测（Range: bytes=0-0）
  → _download_with_resume()：.part 续传 → SHA-256
  → _extract_zip()（zip-slip 防护 + 自动展平）
  → _backup_current_version() → apply_update() → main.exe --run-updater
  → 脚本等父进程退出 → 原子替换 → applied.json
  → 新版本启动 apply_pending_version() 回读版本号
```

关键代码位置：

| 功能 | 位置 |
|---|---|
| 收到广播的入口 | `update/updater.py:217` `on_update_available()` |
| 并发占位/冷却 | `update/updater.py:176` `_begin_update()` |
| 下载线程 | `update/updater.py:101` `UpdateWorker` |
| 主流程 | `update/updater.py:357` `_do_update()` |
| 多地址探测 | `update/updater.py:428` `_pick_server()` / `:445` `_probe_server()` |
| 断点续传 | `update/updater.py:480` `_download_with_resume()` / `:513` `_download_once()` |
| 解压/备份/替换 | `update/updater.py:615` / `:714` / `:749` |
| 版本回读 | `update/updater.py:320` `apply_pending_version()` |
| 启动自检 | `update/updater.py:259` `check_for_updates_local()` |
| 广播内容组装 | `network/broadcast_server.py:437` `_build_update_info()` |
| ZIP 命名 | `ui/admin_window.py:768` `update_v{version}.zip` |

### 4.2 可以直接复用的部分（好消息）

`_do_update()` 只认三个参数：**版本号、URL 列表、SHA-256**。所以 GitHub 只需要扮演"提供这三个值"的角色，**下载/校验/解压/备份/替换/回滚全部零改动**。

`_pick_server()` 天生支持"多个候选地址按顺序探测"——把 GitHub 直连 + 若干镜像拼成一个列表传进去，**镜像回退是白送的**。

### 4.3 先修的三个"地雷"（动手前必须确认）

#### 地雷 1：新装机的版本号是 `0.0.0`

`core/config_manager.py:68` / `:118` 把 `app_version` 默认成 `"0.0.0"`，而**唯一**写它的地方是 `updater.py:332`（更新成功后回读）。

后果：全新安装的机器永远认为自己是 0.0.0 → 一检查就"发现新版本" → 下载 80 MB → 装完变成真版本号。**每次重装/换机都白下一次 80 MB**，且首次启动就可能触发重启。

修法：加一个**编译期版本常量**（如 `Schedule7.5/version.py` 里 `APP_VERSION = "7.6"`），启动时如果 `config.app_version` 低于它或等于 `0.0.0`，就写回常量。顺带把 `ui/settings.py:234` 硬编码的"版本号：7.5"改成读这个常量。

#### 地雷 2：`v7.6` 会被当成 `0.6.0`

`update/updater.py:68` 的 `parse_version()` 用 `int(p)`，遇到 `"v7"` 直接失败，正则 `^(\d+)` 也匹配不到开头的 `v`，于是返回 0。**实测**：

```
7.5        -> (7, 5, 0)
v7.6       -> (0, 6, 0)     ← 比 7.5 还小！
is_version_greater("v7.6","7.5") == False
```

而 GitHub 的 tag **几乎必然是 `v7.6`**。如果不处理，客户端会永远认为"没有新版本"。

修法：在 GitHub 侧先规范化（`re.search(r'\d+(\.\d+)*', tag)`），或直接把 `parse_version()` 改成"取字符串里第一段数字"。后者更稳，且对局域网路径（管理员手输 `7.6`）无副作用。

#### 地雷 3：公开仓库 = 管理员密钥公开

`admin/admin_auth.py:27`：`ADMIN_KEY = "2025010797@wwx"`，`KEY_FILE_NAME = "课表.txt"`——**任何人在 U 盘根目录放一个内容为这串字符的 `课表.txt`，插到教室电脑上就是管理员**。

源码一旦公开（GitHub 公开仓库 = 全世界可读），这套管理员认证等于失效。而且这串字符看起来像学号+姓名缩写，带个人信息。

**三选一（推荐 a）**：
- a) 源码放进**私有仓库**，只把发布仓库（只存 ZIP + latest.json）公开；
- b) 公开源码，但先把密钥改成"首次运行生成随机值 + 存 config"或读环境变量/配置文件；
- c) 公开源码，接受风险（**不建议**，等于把管理员权限送人）。

> 顺带：`git log` 里的作者邮箱 `2196916753@qq.com` 会随提交一起公开。不想暴露的话，push 前改成 GitHub 的 `noreply` 邮箱（只影响之后的提交）。

### 4.4 打包侧的两个注意点

1. **ZIP 结构必须和现有管理员上传的一致**（`main.dist` 的内容，可带一层顶级目录，`_extract_zip()` 会自动展平）。**绝不能用 GitHub 自动生成的 "Source code (zip)"**，那是源码不是构建产物。
2. **`requests` 的 CA 证书**：Nuitka standalone 打包后，`requests` 依赖 `certifi` 的 `cacert.pem`。压缩包里若缺这个数据文件，运行期会 `SSLError`，而且在源码环境下测不出来。打包后**必须**在干净机器上验证一次 HTTPS 请求；必要时给 Nuitka 加 `--include-package-data=certifi`。

---

## 5. 推荐方案

### 5.1 总体架构：双通道，局域网优先（**已作废，见 13.4：只保留一条 GitHub 直连通道**）

```
                    ┌──────────────────────────────┐
                    │ GitHub Releases（公网）        │
                    │  update_v7.6.zip + latest.json│
                    └───────────┬──────────────────┘
                                │ ① 管理员机拉取（或客户端直连）
                    ┌───────────▼──────────────────┐
                    │ 管理员机                        │
                    │  下载 → 校验 → 写 meta.json     │
                    └───────────┬──────────────────┘
                                │ ② 现有 UDP 广播 + 12347 HTTP
        ┌───────────────────────┼───────────────────────┐
        ▼                       ▼                       ▼
   教室机 A                 教室机 B                 教师家用机
（只走局域网）           （只走局域网）          （无局域网 → ③ 直连 GitHub）
```

- **通道 1（保留）**：局域网广播 + 12347 下载。最快、最可控，教室场景首选。
- **通道 2（新增，管理员侧）**：管理员机从 GitHub 拉包，然后**走通道 1 分发**。客户端**零改动**。
- **通道 3（新增，客户端侧）**：没有局域网时，客户端自己查 GitHub。

**先做 2，再做 3。** 因为 2 的风险几乎为零（不碰客户端）、当天就能用；而 3 才需要改客户端、处理配额和慢网。

### 5.2 通道 2：管理员机"从 GitHub 拉包"（P0.5，建议先做）

在 `ui/admin_window.py` 现有"上传新版本 / 推送更新"旁边加一个按钮 **「从 GitHub 获取更新」**：

1. 弹出输入框：仓库（默认读配置）+ 版本（可选，留空取 latest）；
2. 调 GitHub API 拿到 `tag_name / digest / asset / size`；
3. 后台线程下载到 `%APPDATA%\...\update\update_v{ver}.zip`（`.part` + 断点，复用 `_download_with_resume` 的思路，但**不要**走 `Updater` 的全局占位——管理员是主动操作）；
4. SHA-256 对比 `digest`；
5. 写 `meta.json`（和 `admin_window.py:804` 现在生成的一模一样）；
6. 调 `_broadcast_server.send_admin_status_now()` 广播。

**改动量**：新增约 120–150 行（一个下载线程 + 一个对话框），不动 `updater.py`、不动任何客户端逻辑。
**收益**：管理员不用再"手动去 GitHub 下载 → 手动改名 → 手动上传"，一键完成；客户端完全无感。

> 注意：管理员机也必须能访问 GitHub（或用镜像）。如果管理员机也上不了外网，那 GitHub 方案对这一批机器就没意义，只能靠 U 盘/网盘，这是物理限制。

### 5.3 通道 3：客户端直连（P2）

#### 新增模块 `Schedule7.5/update/github_source.py`（草案）

```python
from dataclasses import dataclass

API = "https://api.github.com/repos/{repo}/releases/latest"
LATEST_DL = "https://github.com/{repo}/releases/latest/download/{name}"

@dataclass
class RemoteRelease:
    version: str        # 规范化后的 "7.6"
    tag: str            # "v7.6"（原样，仅用于日志）
    asset_name: str     # "update_v7.6.zip"
    urls: list          # [github 直链, 镜像1, 镜像2, ...]
    sha256: str         # 小写十六进制；拿不到则为 ""
    size: int
    notes: str
    source: str         # "api" / "manifest"

class GitHubReleaseSource:
    def __init__(self, repo: str, mirrors: list[str], timeout=(5, 12)):
        ...

    def fetch(self) -> RemoteRelease | None:
        try:
            return self._fetch_api()
        except RateLimited:
            self._save_cooldown()          # 按 X-RateLimit-Reset 睡到重置
            return None
        except Exception:
            return self._fetch_manifest()  # 兜底：latest/download/latest.json
```

要点：

- **选资产**：正则 `^update_v(?P<v>\d+(?:\.\d+)*)\.zip$`，且只接受 `assets[]` 里匹配的那一个；匹配不到就放弃（宁可不更新，也不要下错包）。
- **取哈希**：`digest` 去掉 `sha256:` 前缀；为空时读 `latest.json` 里的 `sha256`；两者都没有 → **拒绝更新**（fail closed）。
- **URL 列表**：`[browser_download_url] + [m + browser_download_url for m in mirrors]`。镜像前缀直接拼（`gh-proxy.com/https://github.com/...`，实测可用）。
- **错误分类**：403/429 → 读 `X-RateLimit-Reset` 冷却；404 → 仓库/发布不存在；SSL/超时 → 换镜像重试。

#### 接线（对 `updater.py` 的最小改动）

把 `on_update_available()` 里"拿到版本/URL/哈希之后"那段抽成一个公共方法：

```python
def notify_update_available(self, version, urls, sha256, size=0, source="lan"):
    local = self._get_config_mgr().get_app_version()
    if is_version_greater_or_equal(local, version):
        return False
    if not self._begin_update(version):
        return False
    self.update_status.emit(f"发现新版本 {version}（{source}），正在连接…")
    self._worker = UpdateWorker(version, urls[0], sha256, self,
                                expected_size=size, alt_urls=urls[1:])
    self._worker.progress.connect(self.update_progress)
    self._worker.status.connect(self.update_status)
    self._worker.complete.connect(self._on_worker_complete)
    self._worker.start()
    return True
```

`on_update_available()` 改成先解析广播字段、再调它。**行为不变，只是多了一个入口。**

#### 触发与节流（`main.py`）

- 启动后 **45 s** 首次检查（避开启动高峰，也让局域网广播先到）；
- 之后每 **6 h ± 30 min** 检查一次（抖动 = `random.uniform(-30, 30)` 分钟）；
- 持久化 `last_check_at`：重启不会立刻重查（教室机器每天开关机，否则一天 10 次）；
- `Updater.is_updating()` 为真时跳过；
- 403/429 时按 `X-RateLimit-Reset` 冷却 1–3 h；
- 失败指数退避（1 次失败 → 2 h，再失败 → 6 h），成功复位。

#### 交互策略（建议默认"下载完，重启生效"）

| 模式 | 行为 | 适用 |
|---|---|---|
| `silent` | 下载 → 立即安装 → 自动重启 | 无人值守的展示机（**有上课重启风险**） |
| `download_only` | 下载 → 写 `meta.json` → 提示"重启后生效" → 下次启动自检安装 | **推荐默认**：不打断上课，`check_for_updates_local()` 现成可用 |
| `prompt` | 下载 → 弹窗询问"现在重启安装？" | 教师机 |

`download_only` 的实现几乎为零成本：下载完不调 `apply_update()`，改成写 `meta.json`（`admin_window.py:804` 那段格式），下次启动 `check_for_updates_local()` 会自动接管。

> 注意：`check_for_updates_local()` 要求 `meta.json` 里有 `version/sha256/zip_name` 且 ZIP 在 `update/` 根目录。GitHub 下载的包正好叫 `update_v{ver}.zip`，字段齐全，可以直接复用。

#### 配置项（`config_manager.py` 新增默认值）

```json
"github_update": {
  "enabled": false,
  "repo": "owner/WwxAutoSchedule",
  "interval_hours": 6,
  "jitter_minutes": 30,
  "mode": "download_only",
  "mirrors": ["https://gh-proxy.com/"],
  "skipped_version": "",
  "last_check_at": "",
  "last_error": ""
}
```

`enabled` 默认 **false**：先让已部署的机器稳定，再由管理员决定什么时候开。

#### UI（P3，最小改动）

在 `ui/settings.py:219` 的"作者信息"窗口里加两行：**当前版本（读常量）+「检查更新」按钮**。按钮做的事和定时检查一样，只是把结果显示出来。管理员的入口在 `admin_window.py`（通道 2 的按钮）。

### 5.4 完整失败/降级矩阵

| 情况 | 行为 | 用户感知 |
|---|---|---|
| `api.github.com` 超时 | 试 2 次 → 换 `latest/download/latest.json` → 都失败则记日志，2 h 后重试 | 无感 |
| API 403/429 | 读 `X-RateLimit-Reset`，冷却到重置后再试 | 无感 |
| 直链下不动（34 KB/s） | `_download_with_resume` 会一直续传；> 10 分钟无进展 → 切镜像 | 状态栏显示"下载中断，正在换镜像" |
| 镜像返回 404/403 | 试下一个镜像 | 无感 |
| 所有地址都失败 | 保留 `.part`，120 s 冷却后重试 | "稍后会自动重试" |
| 哈希不匹配 | 删 `.part`，换地址重下（最多 3 次） | "更新包校验失败" |
| GitHub 完全不可达 | 局域网通道不受影响 | 无感 |
| 机器时间是错的 | TLS 校验失败 → 报错退出 | 需要修系统时间（这是好事，别关校验） |

---

## 6. 发布流程（工程化）

### 6.1 版本号规则

- tag：`v7.6`、`v7.6.1`（客户端会规范化，带不带 `v` 都能吃）；
- 资产名：`update_v7.6.zip`（**必须**匹配 `^update_v<数字>\.zip$`，不要用中文、不要用空格）；
- 代码里的 `APP_VERSION` 常量、`settings` 显示、release 标题三处保持一致。

### 6.2 一次发布要做的事

```powershell
# 1) 构建（用户执行；沙箱禁止 Nuitka 写缓存）
cd D:\WwxAutoSchedule\Schedule7.5
python -m nuitka --standalone --msvc=latest --windows-console-mode=disable `
  --enable-plugin=pyqt5 `
  --include-data-dir=Resource=Resource `
  --include-data-file=icon.ico=icon.ico `
  --include-data-file=myfont.TTF=myfont.TTF `
  --include-data-file=about.html=about.html `
  --include-data-file=ui\schedule_creator_style.qss=ui\schedule_creator_style.qss `
  --output-dir=build_nuitka --assume-yes-for-downloads `
  --windows-icon-from-ico=icon.ico main.py

# 2) 打 ZIP + 算 sha256（脚本由我提供：packaging\make_release.py）
python ..\packaging\make_release.py --dist build_nuitka\main.dist --version 7.6 --out D:\build

# 3) 发布（任选其一）
gh release create v7.6 D:\build\update_v7.6.zip `
  --title "v7.6" --notes-file _docs\changes\2026-11-27-xxx.md

# 或者网页：Releases → Draft a new release → 选/建 tag → 上传 zip → 写说明 → Publish
```

`make_release.py` 会产出三样东西：

| 文件 | 用途 |
|---|---|
| `update_v7.6.zip` | 发布资产（客户端下载） |
| `update_v7.6.zip.sha256` | 归档/人工核对 |
| `latest.json` | 通道 B 的兜底清单（`{"version","asset","sha256","size","notes","min_version"}`） |

`latest.json` 也要作为资产上传，客户端才能用 `releases/latest/download/latest.json` 免配额检查。

### 6.3 可选：GitHub Actions 自动构建

`.github/workflows/release.yml` 骨架（由我写，你决定要不要）：

```yaml
name: release
on:
  push:
    tags: ['v*']
permissions:
  contents: write
jobs:
  build:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - run: pip install pyqt5 nuitka ifaddr
      - run: python -m nuitka --standalone --msvc=latest ... main.py
        working-directory: Schedule7.5
      - run: python packaging/make_release.py --dist Schedule7.5/build_nuitka/main.dist --version ${{ github.ref_name }} --out build
      - uses: softprops/action-gh-release@v2
        with:
          files: |
            build/update_*.zip
            build/latest.json
```

取舍：

| | 手工发布 | Actions 自动 |
|---|---|---|
| 首次配置 | 0 | 半天（Nuitka 在 runner 上要装 PyQt5、编译 15–40 分钟） |
| 每次发布 | 10–30 分钟（构建）+ 2 分钟上传 | 打个 tag 就走，但等 CI 20–40 分钟 |
| 私有仓库成本 | 0 | 消耗 Actions 配额（Windows runner 单价更高；公开仓库免费） |
| 失败排查 | 本地可控 | 看 CI 日志，Nuitka 问题更难查 |

**建议：先手工，跑通 2–3 次后再考虑 Actions。**（`actions/upload-release-asset` 已归档弃用，用 `softprops/action-gh-release` 或 `gh release upload`。）

### 6.4 发布前检查清单

- [ ] `APP_VERSION` 已改，`settings` 显示已改
- [ ] 构建产物在**干净机器**上能启动（不是开发机）
- [ ] **HTTPS 请求能通**（验证 certifi 打进去了：启动日志里没有 SSLError）
- [ ] ZIP 里是 `main.dist` 的内容，不是源码
- [ ] `update_v{ver}.zip` 命名合规，大小/哈希与 `latest.json` 一致
- [ ] release 说明写清**兼容性**（如 T4：新旧版本混跑实时聊天不通）
- [ ] 先发 **draft**，自己用 `curl` 验证一次下载 + Range，再 publish
- [ ] 保留上一版 ZIP 在本地（回滚用）

### 6.5 回滚

- 客户端**永不降级**（`is_version_greater_or_equal`），所以"回滚"= **发一个版本号更高的旧代码包**（如 v7.6.1 = v7.5 的内容）。
- 不可变发布开启后，已发布的资产不能替换；不要试图"改一下再传"。
- 本地必须留最近 2 个版本的 ZIP（现有 `_backup_current_version()` 留 2 份备份，方向一致）。

---

## 7. 分工：我能做 / 你必须做

### 7.1 我能做的（不需要你操作）

| 事项 | 产出 | 验证等级 |
|---|---|---|
| 版本号基线改造（常量 + 迁移 + 显示） | `version.py`、`config_manager.py`、`settings.py` | L1/L2 |
| `parse_version` 兼容 `v` 前缀 | `updater.py` | L2（含现有测试回归） |
| GitHub 检查器 + 触发 + 节流 | `update/github_source.py`、`main.py`、`config_manager.py` | L2（mock HTTP，不依赖真网） |
| 管理员"从 GitHub 拉包"按钮 | `ui/admin_window.py` + 下载线程 | L1/L2 |
| 镜像回退 + 分段下载 | `updater.py` | L2 |
| 发布脚本（ZIP + sha256 + latest.json） | `packaging/make_release.py` | 本机可跑 |
| Actions workflow | `.github/workflows/release.yml` | 你启用后才验证 |
| 发布前安全扫描 | 报告（已发现 `ADMIN_KEY`） | — |
| 文档：README 发布章节、回滚手册、检查清单 | `_docs/` | — |
| L2 测试 | `tests/test_github_source.py` 等 | 全绿 |

### 7.2 你必须做的（我做不了/不该做）

| 事项 | 为什么是你 | 大概耗时 |
|---|---|---|
| 注册 GitHub 账号、邮箱验证、开 2FA | 涉及你的身份与凭据 | 15 分钟 |
| 建仓库、选公开/私有 | 这是"源码要不要公开"的决策 | 5 分钟 |
| 决定管理员密钥怎么处理 | 安全决策 + 可能影响已部署机器 | 30 分钟讨论 |
| `gh auth login` / 首次 `git push` | 需要你的账号；我不会接触 token | 20 分钟（163 MB，见 8.2） |
| 打包（Nuitka） | 沙箱禁止写 `%LOCALAPPDATA%\Nuitka` 缓存（`_docs/BUILD.md` 实测） | 10–30 分钟 |
| 发布 release | 用你的账号（或授权 Actions） | 5 分钟 |
| 真机验收 | 需要教室网络/双机/跨网环境 | 1–2 小时 |
| 决定交互模式、发布节奏 | 产品决策 | 10 分钟 |

### 7.3 我需要你提供的三个输入

1. 仓库地址与可见性（公开 / 私有 + 发布仓库）；
2. 是否接受第三方镜像 `gh-proxy.com` 作为回退（不信任就只能接受慢/增量）；
3. 先做通道 2（管理员拉取）还是直接通道 3（客户端直连）。

---

## 8. 手把手：从零到第一次自动更新

### Step 0 · 先处理密钥（公开仓库前必做，约 30 分钟）

三选一（见 4.3 地雷 3）。选 b 的话，我改代码；选 a 的话，什么都不用改，但仓库要私有。

### Step 1 · 建账号与仓库（你，约 20 分钟）

1. https://github.com/signup → 邮箱验证 → **Settings → Password and authentication → 开 2FA**（必须，防止账号被盗后发恶意更新）；
2. https://github.com/new → Repository name 例：`WwxAutoSchedule` → 选 Public/Private → **不要**勾 "Add a README"（避免首次 push 冲突）；
3. 如果源码私有：再建一个 **Public** 的 `WwxAutoSchedule-releases`（只放资产）。

> 为什么"私有源码 + 公开发布仓库"可行：Releases 的资产属于仓库，私有仓库的资产**必须带 token 才能下载**，客户端不能内嵌 token。所以发布仓库必须是公开的。

### Step 2 · 首次推送（你，20 分钟起）

```powershell
cd D:\WwxAutoSchedule

# 先看有没有未提交的改动（当前 T6 壁纸改动还在工作区）
git status --short

git remote add origin https://github.com/<你的用户名>/WwxAutoSchedule.git
git branch -M main
git push -u origin main
```

- 认证：Git 已配 `credential.helper=manager`，首次会弹浏览器登录；
- **体积**：当前已跟踪 **163 MB / 187 个文件**（`Schedule7.5` 80.6 MB、`archive` 75.5 MB）。最大单文件 5.4 MB，低于 GitHub 100 MB 限制；
- 速度未知（`github.com` 时好时坏）。建议后台跑、有线网络；如果太慢，可以先只建"发布仓库"（3 个小文件），源码仓库改天再推——**更新功能不依赖源码仓库**。
- `archive/`（75 MB 历史版本 + PPT）要不要上 GitHub，你定；里面有演示 PPT，公开前建议看一眼有没有不想公开的内容。

### Step 3 · 打包（你，10–30 分钟）

按 `_docs/BUILD.md` 第 3.1 节命令。产物 `Schedule7.5\build_nuitka\main.dist\`。

### Step 4 · 生成发布物（我提供脚本，你运行）

```powershell
cd D:\WwxAutoSchedule
python packaging\make_release.py --dist Schedule7.5\build_nuitka\main.dist --version 7.6 --out D:\build
# 产出：D:\build\update_v7.6.zip / .sha256 / latest.json
```

### Step 5 · 发布（你，5 分钟）

网页：仓库 → Releases → **Draft a new release** → Tag `v7.6` → 上传 `update_v7.6.zip` 和 `latest.json` → 说明里写变更与兼容性 → **先存草稿**。

命令行（装了 `gh` 之后，`winget install --id GitHub.cli`）：

```powershell
gh release create v7.6 D:\build\update_v7.6.zip D:\build\latest.json `
  --draft --title "v7.6" --notes-file _docs\changes\2026-11-27-xxx.md
```

### Step 6 · 发布前验证（你，2 分钟）

> ⚠️ 本机实测 `curl.exe` 对 `github.com` 报 `SSL connect error (35)`，而 Python `requests` 正常。
> 所以**验证用 Python，不要用 curl**（这个差异本身就是"打包后必须验证 HTTPS"的理由）。

```powershell
python -c @"
import requests
u='https://api.github.com/repos/<user>/WwxAutoSchedule/releases/latest'
r=requests.get(u,headers={'User-Agent':'w'},timeout=15)
print(r.status_code, r.json().get('tag_name'))
for a in r.json()['assets']:
    print(a['name'], a['size'], a.get('digest'))
"@

python -c @"
import requests
u='https://github.com/<user>/WwxAutoSchedule/releases/latest/download/update_v7.6.zip'
r=requests.get(u,headers={'User-Agent':'w','Range':'bytes=0-1023'},timeout=20,stream=True)
print(r.status_code, r.headers.get('Content-Range'))   # 期望 206 + bytes 0-1023/总大小
"@
```

镜像同理，把 URL 换成 `https://gh-proxy.com/<github 原 URL>`，同样应返回 `206`。

### Step 7 · 接入客户端（我，P1–P3）

### Step 8 · 真机验收（你）

1. 一台**能上外网**的机器：开 `enabled` → 手动"检查更新" → 看到版本 → 下载 → 重启 → 版本号变新；
2. 一台**只能上局域网**的机器：管理员通道照旧工作（确认没被破坏）；
3. 慢网/断网：下载中断 → 恢复 → 续传（`.part` 增长，不从头来）；
4. 镜像失效：把 `mirrors` 改成一个坏地址，确认直连仍能完成或报错清晰；
5. 新装机：确认版本号**不是 0.0.0**，不会无故下载。

---

## 9. 风险清单

| 风险 | 概率 | 影响 | 对策 |
|---|---|---|---|
| GitHub 直连慢/间歇不可达 | 高 | 更新失败/超时 | 镜像回退 + 增量 + 管理员代理 |
| 学校 NAT 打满 60 次/小时 | 中 | 检查失败 | 6 h + 抖动 + 持久化 + `X-RateLimit-Reset` |
| 镜像今天能用明天挂 | 高 | 回退失效 | 多镜像 + 运行时探测 + 配置可改（不写死） |
| 公开仓库泄漏管理员密钥 | **高** | 权限被绕过 | Step 0 必须先处理 |
| 打包后 `requests` 无 CA | 中 | 所有 HTTPS 失败 | 构建后真机验证；`--include-package-data=certifi` |
| 新装版本号 0.0.0 | **必然** | 每次重装白下 80 MB | 版本常量迁移 |
| tag `v7.6` 解析成 0.6.0 | **必然** | 永远检测不到更新 | 规范化/改 `parse_version` |
| 更新后程序起不来 | 低 | 教室黑屏 | 现有备份 + 原子替换；后续可加"启动健康检查自动回滚" |
| 上课时自动重启 | 中 | 教学事故 | 默认 `download_only`，重启时安装 |
| 账号被盗发恶意包 | 低 | 严重 | 2FA + 不可变发布 + 发布前自查 |
| 系统时间错误导致 TLS 失败 | 低 | 更新不可用 | 报错提示修时间；**不要**关校验 |
| Actions 配额/构建超时 | 中 | 发布流程卡住 | 手工发布为主，Actions 为辅 |

---

## 10. 分阶段落地计划（**已由 13.9 取代：P0.5 取消**）

| 阶段 | 内容 | 谁 | 估时 | 验收 |
|---|---|---|---|---|
| **P0** | 密钥决策 + 建仓 + 首次发布（手工放一个 ZIP） | 你（我给命令） | 1–2 h | release 页面能下载到 ZIP |
| **P1** | 版本常量 + tag 规范化 + 回归测试 | 我 | 2–3 h | L2 全绿，`v7.6 > 7.5` |
| **P0.5** | 管理员"从 GitHub 拉包"按钮 | 我 | 4–6 h | 管理员一键拉取并广播，客户端零改动收到更新 |
| **P2** | 客户端 `github_source.py` + 触发 + 节流 + `download_only` | 我 | 6–8 h | mock 测试 + 一台真机自动更新 |
| **P3** | 设置 UI：版本显示 / 检查按钮 / 镜像配置 | 我 | 3–4 h | 界面可操作 |
| **P4** | 镜像优选 + 分段并发 + 增量补丁（zstd/bsdiff） | 我 | 1–2 天 | 80 MB → 5–15 MB，速度可接受 |

**MVP = P0 + P1 + P0.5 + P2 + P3，约 2 个工作日**（我这边）+ 你 2–3 小时操作 + 1 次真机验收。

> P4 的增量更新是 T5 原来的目标，但它会把"更新器"这个唯一能改坏程序的单点再放大一倍。**建议单独一轮、单独回滚方案、单独测试**，不要和 GitHub 接入混在一起。

---

## 11. 待你决策（5 个问题）

> **2026-11-28 已答**：① 源码私有 + 单独公开发布仓库；② 直接做客户端直连（跳过管理员中转）；③ 交互听我的 → `download_only`；④ **不接受任何第三方镜像**；⑤ Actions 暂不做（先手工发布）。
> 剩余待确认见 **13.10**。

1. **源码公开还是私有？** 决定要不要先改管理员密钥、要不要额外建发布仓库。
2. **先做通道 2（管理员拉取）还是通道 3（客户端直连）？** 我建议先 2。
3. **更新交互默认哪种？** `download_only`（推荐）/ `prompt` / `silent`。
4. **接不接受第三方镜像 `gh-proxy.com`？** 不接受就只剩"慢"和"增量"两条路。
5. **要不要 GitHub Actions 自动构建？** 建议先手工跑 2–3 次。

---

## 12. 附录

### A. 本次实测的原始数据（2026-11-27 22:10–22:20，本机）

| 测试 | 结果 |
|---|---|
| `GET api.github.com/repos/jqlang/jq/releases/latest` | 200，1.75 s，`X-RateLimit-Limit: 60` |
| 同请求 + `If-None-Match` | 304，**剩余配额 53 → 52** |
| `HEAD https://github.com/` | 200，1.67 s；另一次 `ConnectTimeout` |
| `HEAD https://codeload.github.com/...` | SSLError |
| `HEAD https://raw.githubusercontent.com/...` | 200，4.75 s |
| `curl.exe -I github.com/...` | SSL 35（同时刻 Python 正常） |
| `GET release asset`（`Range: bytes=0-1023`） | 206，`Content-Range: bytes 0-1023/1959950`，302 → `release-assets.githubusercontent.com` |
| 资产直连限速 | 34 KB/s（1 MB / 30.4 s）；31 KB/s（2.3 MB / 73.5 s） |
| `gh-proxy.com` 前缀 | 206，244 KB/s（5 MB / 21 s） |
| `releases/latest/download/<asset>` | 206，可用，镜像前缀同样可用 |
| `releases.atom` | 200，**28.9 s / 406 KB** |
| npmmirror 基线 | 915 KB/s |
| 版本解析 | `v7.6 → (0,6,0)`，`is_version_greater("v7.6","7.5") == False` |
| 仓库体积 | 已跟踪 187 文件 / 162.9 MB；最大单文件 5.39 MB |

### B. 复现脚本（可直接跑）

```python
import requests, time
H = {"User-Agent": "WwxAutoSchedule-probe"}
r = requests.get("https://api.github.com/repos/jqlang/jq/releases/latest", headers=H, timeout=15)
print(r.status_code, r.headers.get("X-RateLimit-Remaining"))
a = max(r.json()["assets"], key=lambda x: x["size"])
print(a["name"], a["size"], a.get("digest"))

t = time.time(); got = 0
with requests.get(a["browser_download_url"], headers=H, stream=True, timeout=(10, 20)) as resp:
    print(resp.status_code, resp.url.split("/")[2])
    for c in resp.iter_content(262144):
        got += len(c)
        if got >= 5 * 1024 * 1024 or time.time() - t > 25:
            break
print(f"{got/1048576:.2f} MB / {time.time()-t:.1f} s")
```

### C. 参考资料

- [GitHub REST API 速率限制](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)（60 次/小时/IP）
- [About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)（2 GiB/资产、1000 资产/release、不限带宽）
- [REST API: releases](https://docs.github.com/en/rest/releases/releases) / [release assets](https://docs.github.com/en/rest/releases/assets)
- [Immutable releases 正式可用（2025-10-28）](https://github.blog/changelog/2025-10-28-immutable-releases-are-now-generally-available/)
- [`gh release create` 手册](https://cli.github.com/manual/gh_release_create)
- [`softprops/action-gh-release`](https://github.com/softprops/action-gh-release)（替代已归档的 `actions/upload-release-asset`）
- [GitHub Actions 计费](https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-actions/about-billing-for-github-actions)

### D. 与既有决策的关系

- **不违反 D13**：本文不引入任何 GPL/AGPL 组件。`gh-proxy.com` 只是 HTTP 中转，不是代码依赖。
- **不改 D26/D28**：局域网通道与 `applied.json` 语义完全保留。
- **T5 原目标（增量/TUF/断点）**：本文把它降级为 P4 的"增量"一项，**明确不建议引入 TUF**（见 2.6）。
- 与 **T6**（壁纸导入）无冲突：本文未改任何代码；`_docs/TODO.md` 只追加了一条调研记录。

---

# 13. 2026-11-28 修订：客户端直连 GitHub（最终方案）

## 13.1 你定的四件事，以及它带来的变化

| 你的决定 | 影响 |
|---|---|
| **源码私有 + 单独一个公开"发布仓库"**（只放资产） | 管理员密钥泄漏风险解除；发布仓库里**不放任何源码**，只有一个 README 用来承载 tag。**（2026-11-28 追加：用户改为直接公开主仓库，不单独建发布仓库；密钥风险由用户接受。客户端逻辑两种方式都一样，只差 `GITHUB_REPO` 指向哪个仓库。）** |
| **客户端定时检查 + 直连 + 自动更新** | 不需要"管理员中转"（原 P0.5 取消）；客户端要能上外网 |
| **不用任何第三方镜像** | 只走 GitHub 官方域名；**下面 13.2 证明这条路能跑起来** |
| **交互方式听我的** | 定为 `download_only`：后台下载 → 提示"重启生效" → 下次启动安装（理由见 13.7） |

## 13.2 关键发现：可以完全绕开 `github.com`

昨天（11-27 夜）`github.com` 是通的，今天（11-28 14:29）**完全不通**：

| 主机 | 2026-11-28 14:29 实测 |
|---|---|
| `api.github.com` | ✅ 200，0.2 s |
| `github.com` | ❌ ConnectTimeout（8 s 超时） |
| `release-assets.githubusercontent.com` | ✅ 可达（根路径 404，TLS 正常） |
| `raw.githubusercontent.com` | ❌ ConnectTimeout |
| `codeload.github.com` | ❌ SSLError |

**但是**：`browser_download_url` 虽然是 `github.com/...`，我们**不必用它**。改用 API 的资产管理接口：

```
GET https://api.github.com/repos/{owner}/{repo}/releases/assets/{asset_id}
    Accept: application/octet-stream
→ 302 Location: https://release-assets.githubusercontent.com/github-production-release-asset/...
→ 对该 CDN 地址发 Range: bytes=a-b → 206
```

实测：**在 `github.com` 完全不可达的情况下，这条链路正常下载**。

意义很大：很多学校网络屏蔽的是 `github.com` 网页，而 `api.github.com` 走的是另一条线路。**这条路径让"只接受 GitHub"从"理论上可行"变成"当前网络里就可行"**。

> 限制：私有仓库的资产必须带 token，所以**发布仓库必须是公开的**——这不影响源码私有。

## 13.3 单连接慢，但多连接能跑满

单连接被限速，多连接接近线性叠加（同一时刻、同一资产、`Range` 分段）：

| 并发数 | 实测吞吐 | 场景 |
|---|---|---|
| 1 | 34 KB/s（11-27 夜）/ 约 300 KB/s（11-28 午） | 现有 `_download_once()` 的单流下载 |
| 8 | 538 KB/s（16 MB / 30.4 s） | |
| 16 | 984 KB/s（25.2 MB / 26.2 s） | |
| 24 | **954 KB/s（110 MB / 118.1 s，SHA-256 通过）** | 端到端脚本实测 |

用新写的探针脚本 `tests/probe_github_download.py` 跑完整链路（查版本 → 302 → 分段并发 → 校验）：

| 测试对象 | 大小 | 耗时 | 平均 | 校验 |
|---|---|---|---|---|
| `jqlang/jq` | 2.3 MB | 4.0 s（8 线程） | 595 KB/s | ✅ |
| `neovim/neovim` | 12.0 MB | 18.0 s（16 线程） | 683 KB/s | ✅ |
| `PowerShell/PowerShell` | **110.0 MB** | **118.1 s（24 线程）** | **954 KB/s** | ✅ |

**结论：80 MB 的更新包约 1.5 分钟，120 MB 约 2 分钟。不需要镜像，暂时也不需要增量。**

> 代价与注意：
> 1. 分段并发意味着更新器要新增"分段下载器"（约 200 行），**只给 GitHub 通道用**，局域网单流下载保持不动；
> 2. 实测出现过单个分段卡死 70 秒（读超时），所以分段必须**可续传**（从已写偏移继续，不重下整段）、读超时 20–25 s、失败 4 次才判失败；
> 3. 一次 302 拿到的签名地址**可以被所有分段复用**（实测 16 路同时 206），所以下载本身**几乎不消耗 API 配额**；签名约 40 分钟过期（URL 里的 `se` 参数），过期后重新 302 即可（多 1 次 API 请求）。

## 13.4 修订后的数据流

```
客户端启动（45 s 后）
  → GET api.github.com/repos/{owner}/{release-repo}/releases/latest     [1 次 API]
  → 解析 tag_name（规范化 v7.6 → 7.6）、assets[]、digest、size
  → 与本地 APP_VERSION 比较；不新 → 结束
  → GET /releases/assets/{id}  (Accept: octet-stream)                  [1 次 API]
  → 302 到 release-assets CDN
  → 24 路 Range 并发下载到 update_v{ver}.zip.part（每段可续传）
  → 全部完成 → 校验 SHA-256（= asset.digest）→ 原子改名为 .zip
  → 写 meta.json（复用 admin_window.py:804 的格式）
  → 提示"新版本已就绪，下次启动生效"
  → 下次启动：check_for_updates_local() → 解压 → 备份 → 原子替换 → 重启
  → 新版本启动：APP_VERSION 常量即新版本号，写回 config
```

注意最后两步：**安装链路一行不改**，只是把"下载"换成了分段并发。

## 13.5 发布仓库怎么建、怎么发

1. 建 **public** 仓库，例如 `WwxAutoSchedule-releases`；
2. 建一个 `README.md` 并提交（**必须有一个 commit，tag/release 才有挂靠点**；里面写"本仓库只存放发布包，源码不公开"）；
3. 每次发布：

```powershell
# 本地打包 → 生成 update_v7.6.zip / latest.json（脚本我写）
python packaging\make_release.py --dist Schedule7.5\build_nuitka\main.dist --version 7.6 --out D:\build

# 发布到"发布仓库"（gh 支持 --repo 指定别的仓库）
gh release create v7.6 D:\build\update_v7.6.zip D:\build\latest.json `
  --repo <你的用户名>/WwxAutoSchedule-releases `
  --title "v7.6" --notes-file _docs\changes\2026-11-27-xxx.md
```

4. 客户端只需要常量里的 `owner/repo`（写死在代码里，**不要做成用户可改的配置**，防止被改成恶意仓库）。

> `latest.json` 仍然建议上传：它不是主通道（主通道是 API），而是"API 被限流时"的兜底，成本 1 KB。

## 13.6 配额算一遍（学校 NAT 场景）

| 场景 | 请求量 | 结论 |
|---|---|---|
| 30 台 × 每天 4 次检查 | 120 次/天 ≈ 5 次/小时 | 安全（上限 60/小时） |
| 30 台早上 8:00 同时开机 | 30 次集中在几分钟 | 安全，但**必须加抖动**（启动延迟 45 s–5 min 随机） |
| 一次更新（30 台全下） | +30 次（302） | 安全 |
| 断点续传 | 每次恢复 +1 次 | 安全 |

策略：`last_check_at` 持久化（重启不重查）+ 6 h 间隔 ±60 min 抖动 + 429/403 时按 `X-RateLimit-Reset` 冷却。

**带宽也要算**：30 台同时下载 80 MB = 2.4 GB。学校 100 Mbps 出口约 3–4 分钟才能过完，单台 24 连接会把出口打满、互相拖慢。建议：
- 每台并发 **8–16**（不要 24），够用且温和；
- 检测到新版本后**随机延迟 0–10 分钟**再开始下载，避免全校同一秒起跑；
- 一台机器下载失败/超时会自动续传，不需要"抢跑"。

## 13.7 交互：为什么定 `download_only`

| 模式 | 问题 |
|---|---|
| `silent`（下完立即装+重启） | **上课时重启 = 教学事故**，一体机不可接受 |
| `prompt`（弹窗问） | 无人值守的机器没人点，等于不更新 |
| **`download_only`** | 下载在后台静默进行；下载完只在界面提示；**下次启动自动装**。不打断任何上课 |

代价见 13.10 的问题 1：如果一体机常年不关机，"下次启动"就永远不来。

## 13.8 GitHub Actions 是什么（回答你的问题）

Actions 是 GitHub 自带的"云端构建服务器"：你把代码推上去，GitHub 开一台 Windows 虚拟机，自动跑命令（装 Python、Nuitka 编译、打 ZIP），然后自动把 ZIP 传到 Release。**这样你连打包都不用在本机跑。**

但对你现在的情况，**我不建议先上 Actions**：

1. 源码是私有的、发布仓库是公开的，跨仓库上传要额外配一个 token/权限，配错了会静默失败；
2. Nuitka + PyQt5 在云端首次构建通常 20–40 分钟，出问题只能看日志，比本地难查；
3. 你本来就要在本机验证一次"打出来的包能不能跑"，多这一步不省事。

**建议：先手工 `gh release create` 发 2–3 次，流程顺了再考虑 Actions。** 到那时我写 workflow，你只需要打个 tag。

## 13.9 修订后的工作量

| 阶段 | 内容 | 估时 | 验收 |
|---|---|---|---|
| **P1** | 版本常量 `APP_VERSION` + 启动同步 + `parse_version` 兼容 `v` 前缀 + 设置页显示 | 2–3 h | L2：`v7.6 > 7.5`、新装版本号正确 |
| **P2** | `github_source.py`（查版本/选资产/取 digest）+ `github_download.py`（分段并发/续传）+ 接线 + 6 h 定时 + `download_only` | 8–10 h | L2：mock + 真仓库下载校验 |
| **P3** | 设置页"检查更新"按钮 + 状态提示 + 失败退避 | 3–4 h | 界面可操作 |
| **P4**（可选） | 增量补丁（zstd/bsdiff） | 1–2 天 | 包体积降到 5–15 MB |

**MVP = P1 + P2 + P3 ≈ 2 个工作日**。原 P0.5（管理员中转）取消。

> **实施状态（2026-11-28）**：P1–P3 已全部完成（新增 6 个模块 + 发布脚本 + 28 个 L2 用例 + 6 项接线冒烟，T4/T6 回归全绿）。
> 详见 `_docs/changes/2026-11-28-GitHub自动更新接入.md`。P4（增量）未做——实测 24 线程已有 ~1 MB/s，暂不需要。

## 13.10 还需要你确认的两件事

1. **一体机晚上关机吗？**
   - 每天关机 → `download_only` 足够（第二天开机自动装）；
   - 常年不关 → 需要一个"夜间自动安装"开关（例如 02:00–06:00 之间自动重启安装），否则永远装不上。**这个必须你回答，我不能猜。**
2. **发布仓库的准确名字**（`owner/repo`），我要写进客户端常量。

其余细节（版本号规则、资产命名、发布说明模板、回滚手册）我按第 6 节执行，不再需要你决策。

