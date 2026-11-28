"""
version.py - 程序版本与发布信息的唯一真相（单一事实来源）

为什么要有这个文件：
    旧版把版本号存在 config.json 的 app_version 里，默认 "0.0.0"，而唯一会改写它的是
    "更新成功后的回读"。结果全新安装的机器永远认为自己是 0.0.0，接入 GitHub 自动更新后
    会每次开机都判定"有新版本"、白下一次几十 MB 的包。

规则：
    1. 每次准备发布前，改这里并提交；`packaging/make_release.py` 会校验版本号一致。
    2. 运行时以本常量为准，启动时写回 config.json（局域网广播读的是 config）。
    3. GITHUB_REPO 是"发布仓库"（公开）。源码可以私有，但这个仓库必须公开，
       否则客户端拿不到 release 资产（私有仓库的资产要 token）。
"""

APP_VERSION = "7.6"

# 发布仓库：owner/repo（公开）
GITHUB_REPO = "Wei-Wei-Xuan/WwxAutoSchedule"

# 预留：stable / beta（beta 走 prerelease，暂未启用）
UPDATE_CHANNEL = "stable"
