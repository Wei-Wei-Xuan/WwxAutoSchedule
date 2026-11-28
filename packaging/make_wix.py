"""
packaging/make_wix.py - 用 WiX 生成 MSI 安装包源码（.wxs）

⛔ 未采用（2026-11-28）：WiX v7 要求接受 OSMF EULA，MSI 路线未继续验证。
   实际使用自研 C# 安装器：packaging/installer/*.cs + make_setup.py / make_web_setup.py。
   本文件仅保留为探索记录。

为什么曾考虑 MSI：
    Inno Setup 在这台机器上（以及部分被安全软件/策略改过的 Windows）会在
    "创建目录/写文件"时被拒绝（Error 5），连 SYSTEM 计划任务里跑也一样。
    MSI 的文件操作由 Windows Installer 服务（SYSTEM）执行，绕开这类限制。

用法：
    python packaging/make_wix.py --dist Schedule7.5/build_nuitka/main.dist --version 7.6 ^
        --out dist/WwxAutoSchedule.wxs
    wix build dist/WwxAutoSchedule.wxs -o dist/WwxAutoSchedule_v7.6.msi -arch x64

生成的内容：
    * Program Files\\WwxAutoSchedule 下的全部文件（129 个，目录结构照搬）
    * 开始菜单 + 桌面快捷方式
    * 标准卸载项（MSI 自带）
"""

import argparse
import os
import re
import uuid

# 固定的 UpgradeCode（同一产品升级用，永远不要改）
UPGRADE_CODE = "8F1D6E42-7C3B-4A59-9E64-2B5A7C1D9081"
NS = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")


def gid(seed: str) -> str:
    return "{" + str(uuid.uuid5(NS, "wwxautoschedule/" + seed)).upper() + "}"


def esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))


def normalize(v):
    m = re.search(r"(\d+(?:\.\d+)*)", str(v or ""))
    return m.group(1) if m else "0.0"


class Node:
    def __init__(self, name=""):
        self.name = name
        self.dirs = {}
        self.files = []


def build_tree(root, files):
    tree = Node()
    for path in files:
        rel = os.path.relpath(path, root)
        parts = rel.split(os.sep)
        node = tree
        for p in parts[:-1]:
            node = node.dirs.setdefault(p, Node(p))
        node.files.append((parts[-1], path, rel))
    return tree


def dir_id(rel_dir):
    return "d_" + re.sub(r"[^A-Za-z0-9]", "_", rel_dir or "root")


def emit_node(node, rel_dir, lines, components, indent):
    for name, child in sorted(node.dirs.items()):
        crel = f"{rel_dir}\\{name}" if rel_dir else name
        lines.append(f'{indent}<Directory Id="{dir_id(crel)}" Name="{esc(name)}">')
        emit_node(child, crel, lines, components, indent + "  ")
        lines.append(f"{indent}</Directory>")
    for name, full, rel in sorted(node.files):
        cid = "c_" + re.sub(r"[^A-Za-z0-9]", "_", rel)
        fid = "f_" + re.sub(r"[^A-Za-z0-9]", "_", rel)
        lines.append(f'{indent}<Component Id="{cid}" Guid="{gid(rel)}">')
        lines.append(f'{indent}  <File Id="{fid}" Source="{esc(full)}" KeyPath="yes"/>')
        lines.append(f"{indent}</Component>")
        components.append(cid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--icon", default="")
    args = ap.parse_args()

    root = os.path.abspath(args.dist)
    if not os.path.exists(os.path.join(root, "main.exe")):
        raise SystemExit(f"不是 main.dist 目录：{root}")

    files = []
    for base, _dirs, names in os.walk(root):
        for n in names:
            files.append(os.path.join(base, n))
    files.sort()

    version = normalize(args.version)
    msi_version = version if version.count(".") >= 2 else version + ".0"

    lines = []
    components = []
    lines.append('<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">')
    lines.append('  <Package Name="Wwx 自动课表" Manufacturer="Wwx"')
    lines.append(f'           Version="{msi_version}" UpgradeCode="{UPGRADE_CODE}"')
    lines.append('           Scope="perMachine" Compressed="yes" InstallerVersion="500">')
    lines.append('    <MajorUpgrade DowngradeErrorMessage="已安装更新版本的 Wwx 自动课表，请先卸载。" />')
    lines.append('    <MediaTemplate EmbedCab="yes" CompressionLevel="high" />')
    if args.icon and os.path.exists(args.icon):
        lines.append(f'    <Icon Id="AppIcon" SourceFile="{esc(os.path.abspath(args.icon))}" />')
        lines.append('    <Property Id="ARPPRODUCTICON" Value="AppIcon" />')
    lines.append('    <Property Id="ARPHELPLINK" Value="https://github.com/Wei-Wei-Xuan/WwxAutoSchedule" />')
    lines.append('    <Property Id="ARPNOMODIFY" Value="1" />')

    # Feature 在 Directory 之前生成，但 ComponentRef 列表要等组件生成完，所以先占位
    feature_start = len(lines)
    lines.append("    <Feature Id=\"Main\" Title=\"Wwx 自动课表\" Level=\"1\">")
    lines.append("      <!--COMPONENT_REFS-->")
    lines.append("    </Feature>")
    lines.append("    <Feature Id=\"Shortcuts\" Title=\"快捷方式\" Level=\"1\">")
    lines.append("      <ComponentRef Id=\"StartMenuShortcut\" />")
    lines.append("      <ComponentRef Id=\"DesktopShortcut\" />")
    lines.append("    </Feature>")
    lines.append("  </Package>")
    lines.append("  <Fragment>")
    lines.append('    <StandardDirectory Id="ProgramFiles64Folder">')
    lines.append('      <Directory Id="INSTALLFOLDER" Name="WwxAutoSchedule">')
    emit_node(build_tree(root, files), "", lines, components, "        ")
    lines.append("      </Directory>")
    lines.append("    </StandardDirectory>")
    lines.append('    <StandardDirectory Id="CommonProgramsFolder">')
    lines.append('      <Directory Id="ProgramMenuDir" Name="Wwx 自动课表">')
    lines.append(f'        <Component Id="StartMenuShortcut" Guid="{gid("shortcut/startmenu")}">')
    lines.append('          <RegistryValue Root="HKLM" Key="Software\\WwxAutoSchedule" Name="StartMenuShortcut" Type="integer" Value="1" KeyPath="yes" />')
    lines.append('          <Shortcut Id="smShortcut" Name="Wwx 自动课表" Description="Wwx 自动课表"')
    lines.append('                    Target="[INSTALLFOLDER]main.exe" WorkingDirectory="INSTALLFOLDER"')
    lines.append('                    Icon="AppIcon" />')
    lines.append("        </Component>")
    lines.append("      </Directory>")
    lines.append("    </StandardDirectory>")
    lines.append('    <StandardDirectory Id="CommonDesktopFolder">')
    lines.append(f'      <Component Id="DesktopShortcut" Guid="{gid("shortcut/desktop")}">')
    lines.append('        <RegistryValue Root="HKLM" Key="Software\\WwxAutoSchedule" Name="DesktopShortcut" Type="integer" Value="1" KeyPath="yes" />')
    lines.append('        <Shortcut Id="dtShortcut" Name="Wwx 自动课表" Description="Wwx 自动课表"')
    lines.append('                  Target="[INSTALLFOLDER]main.exe" WorkingDirectory="INSTALLFOLDER"')
    lines.append('                  Icon="AppIcon" />')
    lines.append("      </Component>")
    lines.append("    </StandardDirectory>")
    lines.append("  </Fragment>")
    lines.append("</Wix>")

    # 把组件引用填进 Feature
    refs = ["      <ComponentRef Id=\"%s\" />" % c for c in components]
    lines[feature_start + 1:feature_start + 2] = refs

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"WXS 已生成：{args.out}（{len(files)} 个文件，{len(components)} 个组件）")


if __name__ == "__main__":
    main()
