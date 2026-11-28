"""
utils/net_tls.py - HTTPS 请求的 TLS 信任层（Windows 证书库优先）

背景（2026-11-28 实测）：
    本机装了 Watt Toolkit（Steam++）：它把 api.github.com 解析到 127.0.0.1，
    用自己签的 "SteamTools Certificate" 做 TLS 中间人，再把请求转发到 GitHub。
    git / 浏览器能正常用（它们信任 Windows 证书库），但 Python 的 requests 默认
    只信任 certifi 内置的公共 CA，于是报：
        SSLCertVerificationError: unable to get local issuer certificate

    学校网络里也常见类似情况：防火墙做 TLS 审计时会把自己签的根证书装进
    Windows 证书库。对这些环境，**用系统证书库校验**才是对的（浏览器就是这么做的），
    而 certifi 会一律失败。

所以 GitHub 通道的 HTTPS 统一走这里：
    * Windows：用 ssl.create_default_context() + load_default_certs()（系统根证书）；
    * 其它平台/构造失败：退回 requests 默认（certifi）。
    * **绝不 verify=False**。

顺带的好处：打包时不再依赖 certifi 的 cacert.pem 数据文件（那是个常见打包坑）。
"""

import ssl
import sys

import requests
from requests.adapters import HTTPAdapter

from utils.logger import get_logger

logger = get_logger(__name__)

# 全进程复用一个 SSLContext；requests 的 Session 共享它是安全的
_context = None


def system_context() -> ssl.SSLContext:
    global _context
    if _context is None:
        ctx = ssl.create_default_context()
        try:
            # Windows 上会把「受信任的根证书颁发机构」里的证书都加载进来
            ctx.load_default_certs()
        except Exception as e:
            logger.debug(f"[TLS] 加载系统根证书失败（继续用默认）：{e}")
        _context = ctx
    return _context


class SystemStoreAdapter(HTTPAdapter):
    """把 urllib3 的 SSL 上下文换成"系统证书库"版本。"""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = system_context()
        return super().init_poolmanager(*args, **kwargs)


def new_session() -> requests.Session:
    """创建一个信任 Windows 证书库的 Session；非 Windows 上等同普通 Session。"""
    session = requests.Session()
    if sys.platform == "win32":
        try:
            session.mount("https://", SystemStoreAdapter())
        except Exception as e:
            logger.warning(f"[TLS] 挂载系统证书库失败，改用默认 CA：{e}")
    return session


def probe_trust() -> str:
    """自检：返回当前信任来源，方便日志里一眼看出走的是哪套证书。"""
    if sys.platform != "win32":
        return "certifi/default"
    try:
        ctx = system_context()
        return f"windows-store({len(ctx.get_ca_certs())} 个根证书)"
    except Exception:
        return "certifi/default"
