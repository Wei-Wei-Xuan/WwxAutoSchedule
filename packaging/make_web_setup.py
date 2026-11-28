r"""
packaging/make_web_setup.py - 生成"小型联网安装器"（几十 KB）

它不含程序负载：运行时从 GitHub Release 下载最新的 update_vX.Y.zip，
校验 SHA-256 后解压安装。适合网络正常的机器，永远装最新版。

离线安装包用 packaging/make_setup.py（自带 117 MB 负载）。

用法：
    python packaging/make_web_setup.py --version 7.6 ^
        --out dist/WwxAutoSchedule_WebSetup_v7.6.exe --icon Schedule7.5/icon.ico
"""

import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
SRC = os.path.join(ROOT, "packaging", "installer")

REFS = [
    "System.dll",
    "System.Core.dll",
    "System.Windows.Forms.dll",
    "System.Drawing.dll",
    "System.IO.Compression.dll",
    "System.IO.Compression.FileSystem.dll",
    "System.Web.Extensions.dll",
    "System.Net.Http.dll",
]


def run(cmd):
    print(" ".join(cmd))
    p = subprocess.run(cmd, capture_output=True)
    out = (p.stdout or b"") + (p.stderr or b"")
    if p.returncode != 0:
        sys.stderr.write(out.decode("mbcs", errors="replace"))
        raise SystemExit(f"命令失败（{p.returncode}）")
    text = out.decode("mbcs", errors="replace").strip()
    if text:
        print(text)


def compile_cs(source, out_exe, extra=None, icon=None, refs=None):
    cmd = [CSC, "/nologo", "/target:winexe", "/optimize+", "/platform:anycpu",
           "/win32manifest:" + os.path.join(SRC, "app.manifest"),
           "/out:" + out_exe]
    cmd += ["/r:" + r for r in (refs or REFS)]
    if icon:
        cmd.append("/win32icon:" + icon)
    if extra:
        cmd.extend(extra)
    cmd.append(source)
    run(cmd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--icon", default="")
    args = ap.parse_args()

    version = args.version.lstrip("vV")
    work = os.path.join(ROOT, "_tmp_web_setup_build")
    os.makedirs(work, exist_ok=True)
    uninstaller = os.path.join(work, "uninstaller.exe")
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)

    print("编译卸载程序…")
    compile_cs(os.path.join(SRC, "Uninstaller.cs"), uninstaller, icon=args.icon)

    print("编译联网安装器…")
    compile_cs(os.path.join(SRC, "WebInstaller.cs"), out,
               extra=["/resource:" + uninstaller + ",Uninstaller.exe"], icon=args.icon)

    print(f"完成：{out}（{os.path.getsize(out)/1024:.0f} KB）")


if __name__ == "__main__":
    main()
