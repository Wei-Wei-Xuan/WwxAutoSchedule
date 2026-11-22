# 待办（TODO）

> 规则：一次只推进一项；完成的移到「已完成」并附 commit。

---

## 进行中

- [ ] **T1 网络模块对照表**（只读，不改代码）
  - 读 `network/protocol.py`(115 行) + `network/network_manager.py`(188 行)
  - 产出：消息类型 × 收发方 × 端口 × 触发条件；与 README 第 6 章的差异
  - 验收：一张表 + 一份差异清单，无代码改动

## 下一步

- [ ] **T2 局域网通信模块更新**（范围待 T1 结果确定）
  - 前置：T1 完成，明确要改哪几条消息 / 哪个服务
- [ ] **T3 壁纸可视化配置器 v0.1**（独立工具）
  - 前置：先对齐 `core/wallpaper_engine.py` 的 7 个 `style.json` 字段渲染口径
  - 验收：改参数 → 实时预览 → 导出 style.json → 丢进 `Resource\wallpaper_styles\<新风格>\` 后主程序能识别
  - 不做：不改主程序代码

## 待确认（不排期）

- [ ] `core/file_utils.py` 是否死代码（无 `.pyc`，疑似从未 import）
- [ ] `ui/dialogs/swap_with_day_dialog.py` 是否已接入（无 `.pyc`）
- [ ] README 缺 v6.2 / v6.5；多分辨率适配是 v5.1 还是 v5.6（三处矛盾）
- [ ] `protocol.py` 消息类型实际数量（README 称 21 种）
- [ ] `nuitka-crash-report.xml`(578 KB) 的崩溃原因
- [ ] 管理员密钥硬编码（`2025010797@wwx`）是否要改为可配置
- [ ] `update/manifest_builder.py`(106 行) 已废弃，是否删除

---

## 已完成

- [x] 2026-11-22 · git 基线 `85311d6`：165 文件入库，忽略 exe/安装包/构建产物
- [x] 2026-11-22 · `_docs/` 三件套建立（PROJECT_MAP / DECISIONS / TODO）
