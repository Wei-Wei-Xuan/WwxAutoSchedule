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

## 已验证的事实

| # | 结论 | 证据 |
|---|---|---|
| F1 | Schedule7.5 实际 **15,655 行 / 44 个 py** | git numstat |
| F2 | `ui/topbar_window.py` 实际在 `ui/topbar/topbar_window.py` | 磁盘清单 |
| F3 | `core/file_utils.py`、`ui/dialogs/swap_with_day_dialog.py` 无 `.pyc`，疑似死代码 | `__pycache__` 对比 |
| F4 | 仓库基线 tag `v7.5-baseline` = commit `85311d6` | git tag |
| F5 | 许可证为 **MIT + 署名附加条款**（2,185 字节） | `packaging/LICENSE.txt` |
| F6 | 工作区重构 67 项全部被 git 识别为重命名，历史未断 | `git status` 输出 |

---

## 模板

```
## YYYY-MM-DD · 主题
| # | 决策 | 理由 | 影响面 |
```
