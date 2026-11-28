r"""
packaging/make_release.py - 生成 GitHub Release 需要的发布物（纯标准库）

产出（默认在 --out 目录）：
    update_v<版本>.zip          发布资产（客户端下载并安装这个）
    update_v<版本>.zip.sha256   归档/人工核对用
    latest.json                 备用清单（API 被限流时客户端可读它）

它做的三件事：
    1. 把 Nuitka 的 main.dist **内容**压成 ZIP（不带顶层目录，安装时直接替换程序目录）；
    2. 计算 SHA-256（GitHub 自己也会算 digest，但本地留一份方便核对）；
    3. 校验 --version 与 version.py 的 APP_VERSION 一致，防止"改了代码忘了改版本号"。

用法：
    python packaging/make_release.py --dist Schedule7.5/build_nuitka/main.dist --version 7.6 --out D:\build
    python packaging/make_release.py --dist ... --version v7.6 --notes _docs/changes/xxx.md

发布（在有 gh 的机器上）：
    gh release create v7.6 D:\build\update_v7.6.zip D:\build\latest.json ^
        --repo <owner>/<repo> --title "v7.6" --notes-file _docs\changes\xxx.md
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
import zipfile


def read_app_version():
    """从 Schedule7.5/version.py 读 APP_VERSION（不 import，避免拉起 PyQt）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "Schedule7.5", "version.py")
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not m:
        raise SystemExit(f"version.py 里没有找到 APP_VERSION：{path}")
    return m.group(1)


def normalize(v):
    m = re.search(r"(\d+(?:\.\d+)*)", str(v or ""))
    return m.group(1) if m else ""


def zip_dir(src_dir, zip_path, progress_every=500):
    """把 src_dir 的内容压到 zip 根目录（不带 src_dir 这一层）。"""
    files = []
    for base, _dirs, names in os.walk(src_dir):
        for n in names:
            files.append(os.path.join(base, n))
    total = len(files)
    if total == 0:
        raise SystemExit(f"目录是空的：{src_dir}")

    tmp = zip_path + ".part"
    if os.path.exists(tmp):
        os.remove(tmp)
    t0 = time.time()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for i, path in enumerate(files, 1):
            arc = os.path.relpath(path, src_dir).replace("\\", "/")
            zf.write(path, arc)
            if i % progress_every == 0 or i == total:
                print(f"  压缩 {i}/{total} ...", flush=True)
    os.replace(tmp, zip_path)
    print(f"  ZIP 完成：{zip_path}（{total} 个文件，{time.time() - t0:.1f}s）")
    return total


def sha256_file(path, bufsize=1024 * 1024):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(bufsize), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", required=True, help="main.dist 目录")
    ap.add_argument("--version", required=True, help="本次发布版本号，如 7.6 或 v7.6")
    ap.add_argument("--out", default="dist_release", help="输出目录")
    ap.add_argument("--notes", default="", help="可选的发布说明文件（写进 latest.json）")
    ap.add_argument("--min-version", default="7.6", help="允许自动更新的最低本地版本")
    args = ap.parse_args()

    dist = os.path.abspath(args.dist)
    if not os.path.isdir(dist):
        raise SystemExit(f"--dist 不是目录：{dist}")
    if not os.path.exists(os.path.join(dist, "main.exe")):
        raise SystemExit(f"目录里没有 main.exe，确定是 Nuitka 的 main.dist 吗？{dist}")

    version = normalize(args.version)
    build_version = read_app_version()
    if normalize(build_version) != version:
        raise SystemExit(
            f"版本号不一致：--version={version}，但 version.py 里 APP_VERSION={build_version}。\n"
            f"先改 Schedule7.5/version.py 再打包。"
        )

    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    zip_name = f"update_v{version}.zip"
    zip_path = os.path.join(out_dir, zip_name)

    print(f"构建目录：{dist}")
    print(f"版本号：{version}（与 version.py 一致）")
    zip_dir(dist, zip_path)

    size = os.path.getsize(zip_path)
    digest = sha256_file(zip_path)
    with open(zip_path + ".sha256", "w", encoding="utf-8") as f:
        f.write(f"{digest}  {zip_name}\n")

    notes = ""
    if args.notes:
        with open(args.notes, "r", encoding="utf-8") as f:
            notes = f.read()[:8000]

    latest = {
        "version": version,
        "asset": zip_name,
        "sha256": digest,
        "size": size,
        "min_version": normalize(args.min_version),
        "notes": notes,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    latest_path = os.path.join(out_dir, "latest.json")
    with open(latest_path, "w", encoding="utf-8") as f:
        json.dump(latest, f, ensure_ascii=False, indent=2)

    print("")
    print(f"发布包：{zip_path}")
    print(f"大小：{size / 1048576:.1f} MB")
    print(f"SHA-256：{digest}")
    print(f"清单：{latest_path}")
    print("")
    print("下一步（把 <owner>/<repo> 换成你的仓库）：")
    print(
        f'  gh release create v{version} "{zip_path}" "{latest_path}" '
        f'--repo <owner>/<repo> --title "v{version}" --notes-file <说明.md>'
    )
    print("如果没装 gh：打开仓库 Releases → Draft a new release → tag 填 v{0} → 上传这两个文件".format(version))


if __name__ == "__main__":
    sys.exit(main())
