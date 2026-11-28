"""
tests/probe_github_download.py —— GitHub Releases 更新链路可行性探针（独立脚本，不接入主程序）

它验证的是"客户端自动更新"要用到的完整链路：
  1) GET /repos/{repo}/releases/latest        → 版本号 / 资产 / SHA-256 / 大小
  2) GET /repos/{repo}/releases/assets/{id}   → 302 到 release-assets CDN
     （关键：不经过 github.com，很多网络里 github.com 不通、api.github.com 通）
  3) 多连接 Range 分段并发下载                → 单连接被限速时靠并发把带宽吃满
  4) SHA-256 校验                             → 与 asset.digest 对比

用法：
  python tests/probe_github_download.py --repo jqlang/jq
  python tests/probe_github_download.py --repo neovim/neovim --segments 16
  python tests/probe_github_download.py --repo <owner>/<repo> --asset update_v7.6.zip --segments 16

设计约束：
  * 只用 requests（项目已有依赖），不引入新库；
  * 每个分段各自开文件句柄、写各自区间，互不重叠；
  * 签名 URL 过期（403）时自动重新申请一次；
  * 失败重试 3 次，任何分段失败 → 整体失败（不产出半成品当成品）。
"""

import argparse
import hashlib
import math
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))

from utils import net_tls  # noqa: E402  （Windows 证书库：兼容 Watt Toolkit / 学校 TLS 审计）

API = "https://api.github.com"
UA = "WwxAutoSchedule-probe"
CHUNK = 256 * 1024
MAX_RETRY = 4


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def get_latest_release(repo, asset_pattern=None):
    url = f"{API}/repos/{repo}/releases/latest"
    with net_tls.new_session() as sess:
        r = sess.get(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"},
                     timeout=(8, 20))
    if r.status_code == 403 or r.status_code == 429:
        reset = r.headers.get("X-RateLimit-Reset", "?")
        raise SystemExit(f"API 限流（{r.status_code}），重置时间戳 {reset}")
    r.raise_for_status()
    data = r.json()

    assets = data.get("assets") or []
    if asset_pattern:
        assets = [a for a in assets if asset_pattern in a["name"]]
        if not assets:
            raise SystemExit(f"没有匹配 {asset_pattern!r} 的资产；现有：{[a['name'] for a in data.get('assets', [])]}")

    if not assets:
        raise SystemExit("这个 release 没有资产")

    # 选最大的那个（对课表项目来说就是唯一的 update_vX.Y.zip）
    asset = max(assets, key=lambda a: a["size"])
    return {
        "tag": data.get("tag_name", ""),
        "name": data.get("name", ""),
        "asset_name": asset["name"],
        "size": asset["size"],
        "digest": (asset.get("digest") or "").replace("sha256:", "").lower(),
        "asset_url": asset["url"],
        "browser_url": asset["browser_download_url"],
        "body": data.get("body") or "",
    }


def get_signed_url(asset_url):
    """asset API + application/octet-stream → 302 Location（CDN 签名地址）。"""
    with net_tls.new_session() as sess:
        r = sess.get(asset_url,
                     headers={"User-Agent": UA, "Accept": "application/octet-stream"},
                     timeout=(8, 20), allow_redirects=False)
    if r.status_code in (301, 302, 303, 307, 308):
        return r.headers["Location"]
    if r.status_code == 200:
        # 某些情况下 API 直接回内容（少见），这里不用
        raise SystemExit("资产接口直接返回 200，未按预期 302")
    raise SystemExit(f"资产接口返回 {r.status_code}：{r.text[:200]}")


class Downloader:
    def __init__(self, signed_url, size, path, segments):
        self.signed_url = signed_url
        self.size = size
        self.path = path
        self.segments = segments
        self.lock = threading.Lock()
        self.done = 0
        self.failed = []
        self._url_lock = threading.Lock()
        self._asset_url = None  # 由 run() 注入，用于签名过期后重取

    def refresh_url(self):
        with self._url_lock:
            self.signed_url = get_signed_url(self._asset_url)
            return self.signed_url

    def _write(self, f, offset, data):
        f.seek(offset)
        f.write(data)

    def worker(self, idx, start, end):
        """分段下载；失败/超时后就地从已写入偏移续传，不重下整段。"""
        got = 0
        attempt = 0
        expected = end - start + 1
        while got < expected and attempt < MAX_RETRY:
            attempt += 1
            try:
                sess = net_tls.new_session()
                try:
                    resp = sess.get(self.signed_url,
                                    headers={"User-Agent": UA,
                                             "Range": f"bytes={start + got}-{end}"},
                                    stream=True, timeout=(10, 25))
                    try:
                        if resp.status_code == 403:
                            log(f"分段 {idx}: 签名过期，重新申请")
                            self.refresh_url()
                            continue
                        if resp.status_code != 206:
                            raise IOError(f"HTTP {resp.status_code}")
                        with open(self.path, "r+b") as f:
                            for chunk in resp.iter_content(CHUNK):
                                if not chunk:
                                    continue
                                self._write(f, start + got, chunk)
                                got += len(chunk)
                                with self.lock:
                                    self.done += len(chunk)
                    finally:
                        resp.close()
                finally:
                    sess.close()
            except Exception as e:
                log(f"分段 {idx}: 第 {attempt} 次中断（{type(e).__name__}），已存 {got} B，续传")
                time.sleep(0.8 * attempt)
        if got < expected:
            with self.lock:
                self.failed.append(idx)


def download(release, out_path, segments):
    size = release["size"]
    signed = get_signed_url(release["asset_url"])
    log("CDN 地址已获取（不经过 github.com）")

    # 预分配：先占满大小，各线段写入自己的区间
    with open(out_path, "wb") as f:
        f.truncate(size)

    seg_count = max(1, min(segments, math.ceil(size / (256 * 1024))))
    seg_size = math.ceil(size / seg_count)
    dl = Downloader(signed, size, out_path, seg_count)
    dl._asset_url = release["asset_url"]

    t0 = time.time()
    threads = []
    for i in range(seg_count):
        start = i * seg_size
        end = min(size - 1, start + seg_size - 1)
        t = threading.Thread(target=dl.worker, args=(i, start, end), daemon=True)
        t.start()
        threads.append(t)

    while any(t.is_alive() for t in threads):
        time.sleep(2.0)
        elapsed = max(time.time() - t0, 0.001)
        with dl.lock:
            done = dl.done
        pct = done * 100 / size if size else 0
        log(f"进度 {done/1048576:6.1f}/{size/1048576:.1f} MB ({pct:5.1f}%)  "
            f"{done/1024/elapsed:6.0f} KB/s")

    elapsed = max(time.time() - t0, 0.001)
    if dl.failed:
        raise SystemExit(f"有 {len(dl.failed)} 个分段最终失败：{dl.failed}")
    log(f"下载完成：{size/1048576:.1f} MB，用时 {elapsed:.1f}s，"
        f"平均 {size/1024/elapsed:.0f} KB/s（{seg_count} 线程）")
    return elapsed


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="owner/repo（发布仓库）")
    ap.add_argument("--asset", default=None, help="资产名包含的子串，如 update_v7.6.zip")
    ap.add_argument("--segments", type=int, default=16, help="并发分段数（默认 16）")
    ap.add_argument("--out", default=None, help="保存路径")
    args = ap.parse_args()

    release = get_latest_release(args.repo, args.asset)
    log(f"最新发布：{release['tag']}  资产：{release['asset_name']}  "
        f"{release['size']/1048576:.1f} MB")
    log(f"服务端 SHA-256：{release['digest'] or '（缺失）'}")

    out = args.out or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "_tmp_github_probe",
        release["asset_name"])
    os.makedirs(os.path.dirname(out), exist_ok=True)

    download(release, out, args.segments)

    if release["digest"]:
        actual = sha256_file(out)
        ok = actual == release["digest"]
        log(f"SHA-256 校验：{'通过' if ok else '失败'}（{actual[:16]}…）")
        if not ok:
            sys.exit(2)
    else:
        log("服务端未提供 digest，跳过校验（正式方案里这种情况应拒绝更新）")

    log(f"文件：{os.path.abspath(out)}")


if __name__ == "__main__":
    main()
