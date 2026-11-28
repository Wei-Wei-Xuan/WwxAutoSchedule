r"""
packaging/make_setup.py - 生成自研安装包（单个 EXE）

结构：
    [csc 编译出的安装器 stub] + [update_v7.6.zip 负载] + [8 字节小端长度]

安装器（packaging/installer/Installer.cs）运行时读取自己尾部的长度，
把负载解到临时 zip，再解压到安装目录，创建快捷方式、写卸载项、放卸载程序。

用法：
    python packaging/make_setup.py --payload dist/update_v7.6.zip --version 7.6 ^
        --out dist/WwxAutoSchedule_Setup_v7.6.exe --icon Schedule7.5/icon.ico
"""

import argparse
import os
import struct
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


def compile_cs(source, out_exe, extra=None, icon=None):
    cmd = [CSC, "/nologo", "/target:winexe", "/optimize+", "/platform:anycpu",
           "/win32manifest:" + os.path.join(SRC, "app.manifest"),
           "/out:" + out_exe] + ["/r:" + r for r in REFS] + [source]
    if icon:
        cmd.insert(-1, "/win32icon:" + icon)
    if extra:
        cmd[1:1] = extra
    run(cmd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--payload", required=True, help="update_vX.Y.zip")
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--icon", default="")
    args = ap.parse_args()

    payload = os.path.abspath(args.payload)
    if not os.path.exists(payload):
        raise SystemExit(f"负载不存在：{payload}")
    if not os.path.exists(CSC):
        raise SystemExit(f"找不到 csc.exe：{CSC}")

    version = args.version.lstrip("vV")
    work = os.path.join(ROOT, "_tmp_setup_build")
    os.makedirs(work, exist_ok=True)
    uninstaller = os.path.join(work, "uninstaller.exe")
    stub = os.path.join(work, "installer_stub.exe")

    print("编译卸载程序…")
    compile_cs(os.path.join(SRC, "Uninstaller.cs"), uninstaller, icon=args.icon)

    print("编译安装器…")
    compile_cs(os.path.join(SRC, "Installer.cs"), stub,
               extra=["/resource:" + uninstaller + ",Uninstaller.exe"], icon=args.icon)

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    payload_size = os.path.getsize(payload)
    print(f"组装安装包（stub {os.path.getsize(stub)/1024:.0f} KB + 负载 {payload_size/1048576:.1f} MB）…")
    with open(out, "wb") as dst:
        with open(stub, "rb") as f:
            dst.write(f.read())
        with open(payload, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
        dst.write(struct.pack("<q", payload_size))

    print(f"完成：{out}（{os.path.getsize(out)/1048576:.1f} MB）")


if __name__ == "__main__":
    main()
