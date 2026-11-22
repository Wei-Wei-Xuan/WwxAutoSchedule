# packaging · 打包与安装

| 文件 | 状态 | 说明 |
|---|---|---|
| `Setup.iss` | ✅ **现行** | Inno Setup 脚本，指向 `D:\Schedule7.5\build_nuitka`，与 `README.md` 第 11 节的打包流程一致 |
| `Setup.v6.0-stale.iss` | ❌ 失效 | v6.0 遗物，`Source:` 指向已不存在的 `课表6.0\`，仅作历史保留 |
| `innosetup-6.7.3.exe` | 工具 | Inno Setup 编译器（10 MB，未入 git） |
| `LICENSE.txt` | 交付物 | MIT + 署名附加条款，安装时展示 |
| `PREINSTALL.txt` | 交付物 | 安装前提示（安全软件白名单等） |
| `POSTINSTALL.txt` | 交付物 | 安装后说明 |

## 打包流程

1. 把 `Schedule7.5\` 复制到**全英文路径**（如 `D:\Schedule7.5`）。中文路径下 Nuitka 必失败。
2. 在 Developer Command Prompt for VS 2022 中执行 `README.md` 第 11 节的 nuitka 命令。
3. 产物落在 `build_nuitka\main.dist\`。
4. 用 Inno Setup 打开 `Setup.iss`，编译。

## 注意

`Setup.iss` 里是**写死的绝对路径**（`D:\Schedule7.5\...`），换机器或换目录必须手工改第 34/36/47/48 行。
建议后续改为相对路径（记在 `_docs/TODO.md` 待确认项里）。
