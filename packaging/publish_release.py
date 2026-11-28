"""
packaging/publish_release.py - 把发布物上传到 GitHub Release（纯标准库 + 项目自带 TLS 层）

用法（本地或 CI 都行）：
    python packaging/publish_release.py --tag v7.6 --title "v7.6" ^
        --notes-file _docs/changes/2026-11-28-GitHub自动更新接入.md ^
        --asset dist/update_v7.6.zip dist/latest.json dist/WwxAutoSchedule_Setup_v7.6.exe

凭据（按顺序找）：
    1. 环境变量 GITHUB_TOKEN / GH_TOKEN（CI 用 secrets.GITHUB_TOKEN）
    2. git credential fill（本地已推送过就有）
不会把 token 打印到任何地方。

说明：
    * tag 已存在就复用那个 release，不重复创建；
    * 资产同名时默认跳过，加 --replace 会先删再传（不可变发布开启后会失败，这是预期）；
    * 传完打印每个资产的下载地址，方便立刻验证。
"""

import argparse
import os
import subprocess
import sys
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))

from utils import net_tls  # noqa: E402


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def get_token():
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        tok = os.environ.get(name)
        if tok:
            return tok.strip()
    try:
        p = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True, text=True, timeout=20,
        )
        for line in p.stdout.splitlines():
            if line.startswith("password="):
                return line.split("=", 1)[1].strip()
    except Exception:
        pass
    raise SystemExit("找不到 GitHub token：设置 GITHUB_TOKEN，或先在本仓库 git push 过（GCM 已存凭据）")


def repo_from_version():
    path = os.path.join(ROOT, "Schedule7.5", "version.py")
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith("GITHUB_REPO"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("version.py 里没有 GITHUB_REPO")


class GitHub:
    def __init__(self, token, repo):
        self.token = token
        self.repo = repo
        self.session = net_tls.new_session()
        self.api = "https://api.github.com"

    def _headers(self, extra=None):
        h = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "WwxAutoSchedule-release",
        }
        if extra:
            h.update(extra)
        return h

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (15, 300))
        return self.session.request(method, url, headers=self._headers(kwargs.pop("headers", None)), **kwargs)

    def create_or_get_release(self, tag, title, body, draft, prerelease,
                              generate_notes=False):
        payload = {
            "tag_name": tag,
            "name": title or tag,
            "body": body or "",
            "draft": bool(draft),
            "prerelease": bool(prerelease),
            "generate_release_notes": bool(generate_notes),
        }
        r = self.request("POST", f"{self.api}/repos/{self.repo}/releases", json=payload)
        if r.status_code == 201:
            log(f"已创建 release：{r.json().get('html_url')}")
            return r.json()
        if r.status_code == 422:
            log("release 已存在，复用")
            r2 = self.request("GET", f"{self.api}/repos/{self.repo}/releases/tags/{urllib.parse.quote(tag)}")
            if r2.status_code != 200:
                raise SystemExit(f"取已有 release 失败：{r2.status_code} {r2.text[:200]}")
            return r2.json()
        raise SystemExit(f"创建 release 失败：{r.status_code} {r.text[:300]}")

    def delete_asset(self, asset_id):
        return self.request("DELETE", f"{self.api}/repos/{self.repo}/releases/assets/{asset_id}")

    def upload_asset(self, upload_url, path, replace=False):
        name = os.path.basename(path)
        size = os.path.getsize(path)
        base = upload_url.split("{", 1)[0]
        url = f"{base}?name={urllib.parse.quote(name)}"

        if replace:
            r = self.request("GET", f"{self.api}/repos/{self.repo}/releases/tags/{urllib.parse.quote(self.tag)}")
            for a in (r.json().get("assets") or []) if r.status_code == 200 else []:
                if a.get("name") == name:
                    log(f"删除旧资产 {name}（id {a['id']}）")
                    self.delete_asset(a["id"])

        log(f"上传 {name}（{size / 1048576:.1f} MB）…")
        t0 = time.time()
        with open(path, "rb") as f:
            resp = self.session.post(
                url,
                headers=self._headers({"Content-Type": "application/octet-stream"}),
                data=f,
                timeout=(30, 1800),
            )
        if resp.status_code in (201, 200):
            data = resp.json()
            log(f"  完成（{time.time() - t0:.1f}s）：{data.get('browser_download_url')}")
            return data
        if resp.status_code == 422:
            msg = resp.text[:300]
            if "already_exists" in msg:
                log(f"  资产已存在，跳过：{name}（需要覆盖请加 --replace）")
                return None
            raise SystemExit(f"  上传失败 422：{msg}")
        raise SystemExit(f"  上传失败 {resp.status_code}：{resp.text[:300]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True, help="如 v7.6")
    ap.add_argument("--title", default="")
    ap.add_argument("--notes", default="")
    ap.add_argument("--notes-file", default="")
    ap.add_argument("--asset", nargs="+", required=True, help="要上传的文件")
    ap.add_argument("--repo", default="")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--prerelease", action="store_true")
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--generate-notes", action="store_true",
                    help="让 GitHub 根据提交历史自动生成发布说明")
    args = ap.parse_args()

    tag = args.tag if args.tag.startswith("v") else "v" + args.tag
    body = args.notes
    if args.notes_file:
        with open(args.notes_file, "r", encoding="utf-8") as f:
            body = f.read()

    repo = args.repo or repo_from_version()
    token = get_token()
    log(f"仓库 {repo}，tag {tag}，资产 {len(args.asset)} 个")

    gh = GitHub(token, repo)
    gh.tag = tag
    release = gh.create_or_get_release(tag, args.title or tag, body, args.draft,
                                       args.prerelease, args.generate_notes)
    upload_url = release["upload_url"]

    for path in args.asset:
        if not os.path.exists(path):
            raise SystemExit(f"资产不存在：{path}")
        gh.upload_asset(upload_url, path, replace=args.replace)

    log("完成。")
    log(f"release 页面：{release.get('html_url')}")


if __name__ == "__main__":
    main()
