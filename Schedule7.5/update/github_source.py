"""
update/github_source.py - 从 GitHub Releases 查询最新版本（纯逻辑，方便单测）

设计要点：
    1. 只依赖 api.github.com。**不要用 browser_download_url 下载**：
       它指向 github.com，很多学校网络把 github.com 封了，
       而 api.github.com 的资产接口会 302 到 release-assets CDN，可以绕开。
    2. 资产命名必须匹配 `update_v<版本号>.zip`，且版本号要和 tag 一致；
       匹配不到就报错，**绝不"猜"一个包下来装**。
    3. SHA-256 优先用服务端的 asset.digest；拿不到就返回空串，
       由调用方拒绝更新（fail closed），不允许"没有校验也装"。
"""

import re
from dataclasses import dataclass
from typing import Optional

import requests

from utils.version_utils import normalize_version, parse_version
from utils.logger import get_logger
from utils import net_tls

logger = get_logger(__name__)

API_BASE = "https://api.github.com"
USER_AGENT = "WwxAutoSchedule-Updater"
TIMEOUT = (6, 20)

# 发布资产命名规范：update_v7.6.zip（大小写不敏感）
ASSET_RE = re.compile(r"^update_v(?P<ver>\d+(?:\.\d+)*)\.zip$", re.IGNORECASE)


class GitHubError(Exception):
    """GitHub 通道的可预期错误（网络/格式/仓库不存在）。"""


class RateLimited(GitHubError):
    """触发 GitHub API 限流。reset_at 是 UTC 时间戳（秒），可能为 None。"""

    def __init__(self, message: str, reset_at: Optional[int] = None):
        super().__init__(message)
        self.reset_at = reset_at


class NotFound(GitHubError):
    """仓库或 release 不存在（404）。"""


@dataclass
class ReleaseInfo:
    version: str          # 规范化版本，如 "7.6"
    tag: str              # 原始 tag，如 "v7.6"
    asset_name: str       # "update_v7.6.zip"
    asset_id: int
    asset_url: str        # api.github.com/.../releases/assets/<id>（下载用这个）
    browser_url: str      # github.com/...（仅展示，不要拿来下）
    sha256: str           # 小写十六进制；服务端没给则为空串
    size: int
    notes: str
    published_at: str
    source: str = "github"

    def is_newer_than(self, local_version: str) -> bool:
        return parse_version(self.version) > parse_version(local_version)


def pick_asset(assets) -> tuple:
    """
    从 assets[] 里挑出发布包。返回 (asset_dict, 版本号)；没有返回 (None, "")。
    只认 update_vX.Y(.Z).zip，避免把源码包/哈希文件当更新包。
    """
    for a in assets or []:
        name = str(a.get("name") or "")
        m = ASSET_RE.match(name)
        if m:
            return a, normalize_version(m.group("ver"))
    return None, ""


def build_release(data: dict) -> ReleaseInfo:
    """把 /releases/latest 的 JSON 转成 ReleaseInfo，并做一致性校验。"""
    if not isinstance(data, dict):
        raise GitHubError("release 数据格式不对")

    tag = str(data.get("tag_name") or "").strip()
    tag_version = normalize_version(tag)
    if not tag_version:
        raise GitHubError(f"tag 里没有版本号：{tag!r}")

    asset, asset_version = pick_asset(data.get("assets"))
    if not asset:
        names = [a.get("name") for a in (data.get("assets") or [])]
        raise GitHubError(f"没有 update_v*.zip 资产（现有：{names}）")

    if asset_version and asset_version != tag_version:
        # 防止"tag v7.6 里放的是 7.5 的包"这种发布事故
        raise GitHubError(f"资产版本 {asset_version} 与 tag 版本 {tag_version} 不一致")

    digest = str(asset.get("digest") or "").strip().lower()
    sha256 = digest[len("sha256:"):] if digest.startswith("sha256:") else ""
    if digest and not sha256:
        logger.warning(f"[GitHub] digest 不是 sha256 格式，忽略：{digest}")

    size = int(asset.get("size") or 0)
    if size <= 0:
        raise GitHubError("资产大小为 0，数据异常")

    asset_url = str(asset.get("url") or "")
    if not asset_url.startswith(("http://", "https://")) or "/releases/assets/" not in asset_url:
        raise GitHubError(f"资产接口地址异常：{asset_url!r}")

    return ReleaseInfo(
        version=asset_version or tag_version,
        tag=tag,
        asset_name=str(asset.get("name") or ""),
        asset_id=int(asset.get("id") or 0),
        asset_url=asset_url,
        browser_url=str(asset.get("browser_download_url") or ""),
        sha256=sha256,
        size=size,
        notes=str(data.get("body") or "")[:4000],
        published_at=str(data.get("published_at") or ""),
    )


def fetch_latest(repo: str, api_base: str = API_BASE, timeout=TIMEOUT,
                 session=None, user_agent: str = USER_AGENT) -> ReleaseInfo:
    """
    查最新 release。异常分类：
        RateLimited → 调用方按 reset_at 冷却；
        NotFound    → 仓库/发布不存在（可能还没发第一个版本）；
        GitHubError → 其他。
    """
    if not repo or "/" not in repo:
        raise GitHubError(f"仓库地址无效：{repo!r}（应为 owner/repo）")

    url = f"{api_base.rstrip('/')}/repos/{repo.strip('/')}/releases/latest"
    headers = {
        "User-Agent": user_agent,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    getter = session.get if session is not None else None
    try:
        if getter is not None:
            resp = getter(url, headers=headers, timeout=timeout)
        else:
            # 用系统证书库（兼容 Watt Toolkit / 学校 TLS 审计），见 utils/net_tls.py
            with net_tls.new_session() as sess:
                resp = sess.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as e:
        raise GitHubError(f"网络请求失败：{type(e).__name__}: {e}") from e

    if resp.status_code == 404:
        raise NotFound(f"仓库或 release 不存在：{repo}")
    if resp.status_code in (403, 429):
        reset_at = None
        try:
            reset_at = int(resp.headers.get("X-RateLimit-Reset"))
        except (TypeError, ValueError):
            pass
        remaining = resp.headers.get("X-RateLimit-Remaining")
        raise RateLimited(
            f"GitHub API 限流（HTTP {resp.status_code}，剩余 {remaining}），"
            f"重置时间戳 {reset_at}",
            reset_at=reset_at,
        )
    if resp.status_code != 200:
        raise GitHubError(f"GitHub API 返回 HTTP {resp.status_code}：{resp.text[:160]}")

    try:
        data = resp.json()
    except ValueError as e:
        raise GitHubError(f"GitHub 返回的不是 JSON：{e}") from e

    release = build_release(data)
    logger.info(
        f"[GitHub] 最新版本 {release.version}（tag {release.tag}，"
        f"{release.asset_name}，{release.size} B，sha256={'有' if release.sha256 else '无'}）"
    )
    return release


def fetch_signed_url(asset_url: str, timeout=TIMEOUT, session=None,
                     user_agent: str = USER_AGENT) -> str:
    """
    资产接口 + Accept: application/octet-stream → 302 的 CDN 签名地址。
    这个地址可以被多个分段并发复用（实测 16 路同时 206），有效期约 40 分钟。
    """
    headers = {
        "User-Agent": user_agent,
        "Accept": "application/octet-stream",
    }
    getter = session.get if session is not None else None
    try:
        if getter is not None:
            resp = getter(asset_url, headers=headers, timeout=timeout, allow_redirects=False)
        else:
            with net_tls.new_session() as sess:
                resp = sess.get(asset_url, headers=headers, timeout=timeout,
                                allow_redirects=False)
    except requests.RequestException as e:
        raise GitHubError(f"获取下载地址失败：{type(e).__name__}: {e}") from e
    if resp.status_code in (301, 302, 303, 307, 308):
        location = resp.headers.get("Location") or ""
        if not location:
            raise GitHubError("302 响应没有 Location")
        return location
    if resp.status_code == 200:
        raise GitHubError("资产接口直接返回了内容（预期 302），接口行为变了")
    raise GitHubError(f"资产接口返回 HTTP {resp.status_code}：{resp.text[:160]}")
