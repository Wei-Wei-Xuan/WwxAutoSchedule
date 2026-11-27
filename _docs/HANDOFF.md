# 交接单（HANDOFF）

> **新会话、新工作区、新机器——先读这一页。**
> 生成时间：2026-11-27 ｜ 对应提交：`83755d1`

---

## 1. 一句话现状

项目 **v7.5**（Python 3.11 + PyQt5，约 15,700 行）已建好工程规范与 git 基线；
刚修完「仅当天换课永久生效」和「弹窗不自动关闭」两个 bug；
**下一步是局域网通信模块的调研（T4），尚未开始读网络代码。**

---

## 2. 已完成（按时间）

| 提交 | 内容 |
|---|---|
| `85311d6` | git 基线，165 文件入库，剔除 212 MB 旧 exe 与安装包 |
| `9a865c6` | 建立 `_docs/` 三件套 |
| `a0ddfa1` | 工作区分类归档（67 项全部识别为重命名，历史未断） |
| `2e3ef53` | `AGENTS.md` 入口 + `_docs/WORKFLOW.md` |
| `784e938` | 修复"仅当天"换课；换课/设置窗口空闲自动关闭 |
| `61662d7` / `83755d1` | 文档同步与落盘 |

---

## 3. 未验证事项（L3，只有用户能做）

换课修复的 5 条验收，**全部未在真机验证**：

1. 点课程 → 选课 → "仅更换当天" → 界面是否立即变
2. 关闭重开 → 当天仍是改后课程；**次日恢复原课程**
3. 弹窗放着不动 → 15 秒后自动消失；期间点击一次 → 重新计 15 秒
4. 设置窗口 45 秒自动关；但**打开课表编辑器后不应被关**
5. 触摸屏点击 → 计时归零（完全依赖 Qt 触摸合成，未验证）

细节见 `_docs/changes/2026-11-27-换课与弹窗修复.md`。

---

## 4. 下一步：T4 局域网通信

**第一步不写代码**，产出 `_docs/design/T4-调研-局域网选型.md`：

- 四个维度：设备发现（zeroconf/mDNS）· 消息层（socketio/ZeroMQ/asyncio）· 可靠性（序列号/去重/重连/离线队列）· 文件传输（断点续传）
- 每个候选标注 **许可证 + 可移植性 + 能否直接搬**
- 必须回答：现有 UDP 广播 + 自定义 TCP 协议，该**修补**还是**换芯**

**两个待用户拍板的问题（上轮已问，未答）**：
1. 是否限定纯 Python / 无原生依赖？（建议：是，Nuitka 打包时原生依赖是坑）
2. 若某候选是 GPL —— 只抄思路不抄代码，是否接受？

**参考资料**：`_docs/design/网络模块融入主程序指导方案.txt`、`_docs/design/网络模块测试说明.txt`、`archive/network-prototype/net_all2.0.py`
**现有代码**：`network/`（protocol 115 / network_manager 188 / broadcast 389 / message 315 / file 234 / client_manager 274 行）

---

## 5. 已知坑（别重复踩）

1. **`swap_course_dialog.py` 缺 `QFrame`/`QWidget` import** → 点"替换课程（修改数据）"必然 NameError，被 try/except 吞掉，表现为"点了没反应"。修只要 2 个词，**用户尚未批准**。
2. **`_replace_in_list` 只替换首个同名课** → 一天两节同名课时显示变了、数据没变。用户决定不修。
3. **`SettingsWindow` 每次点击新建实例** → 误触叠窗。用户决定不做单例。
4. **`packaging/Setup.iss` 是写死路径**（`D:\Schedule7.5\build_nuitka`），换目录必须改。
5. **Nuitka 必须 ASCII 路径**，且中文路径下必失败——这正是本次迁移到 D 盘的原因。
6. **`ui/dialogs/swap_with_day_dialog.py` 是死文件**（未导出、未引用），别被它误导。

---

## 6. 环境事实（2026-11-27 实测）

| 项 | 值 |
|---|---|
| Python | 3.11.5（`%LOCALAPPDATA%\Programs\Python\Python311\python.exe`） |
| PyQt5 | ✅ 已装 |
| Nuitka | ✅ 4.1.3 |
| C 编译器 | ✅ VS Community 2022（含 VC++ 工具链） |
| Inno Setup | ❌ **未安装**（只有 `packaging/innosetup-6.7.3.exe`） |
| 权限 | ✅ `danger-full-access`，D 盘与 `%LOCALAPPDATA%` 均可写 |
| D 盘剩余 | 131.8 GB |

打包完整命令见 `_docs/BUILD.md`。

---

## 7. 迁移说明

旧路径：`E:\Programming\Python\vibe coding课表项目26年暑假项目`
新路径：`D:\WwxAutoSchedule`

迁移方式：**复制**（不是移动），E 盘保留作为备份。

迁移后自检：
```powershell
cd D:\WwxAutoSchedule
git status          # 应为 CLEAN
git log --oneline   # 应有 7 个提交 + tag v7.5-baseline
```
两条都通过，说明复制完整。确认无误后再考虑删除 E 盘副本。

---

## 8. 新会话怎么开场

```
按 AGENTS.md 开工，继续 T4
```

我应当立刻能答出：项目是什么、主程序在哪、禁区、T4 是什么、下一步做什么。
**答不出 = 记录失效，回来改 `AGENTS.md` 第 7 节。**
