"""
network/netinfo.py - 本机网络信息（T4 新增）

旧版有 6 处各写各的"获取本机 IP"：广播用路由法、文件服务用 gethostbyname、
日志服务又抄一遍。多网卡（有线 + 无线 + 虚拟网卡）时三者可能给出不同答案，
表现为"看得到在线，但消息/更新发不过去"。

本模块成为**唯一事实来源**：
- get_primary_ip()      主 IP（广播/下载 URL 都用它）
- get_broadcast_targets() 所有可用的广播地址（每张网卡一个定向广播 + 受限广播）
- get_local_ips()       本机全部 IPv4

实现策略：
1. 路由法（UDP connect 不发包）拿"默认出口"地址，最接近客户端能回连的地址；
2. 若装了 ifaddr（MIT，纯 Python，可选依赖）→ 用 GetAdaptersAddresses 拿每张网卡的
   掩码，算真正的定向广播地址，而不是旧版硬编码的 /24（x.x.x.255）；
3. 没装 ifaddr → 自动降级：路由地址 + 主机名解析结果，按 /24 推算，功能不缺失。

端口允许用环境变量覆盖（仅测试用）：
    WWX_LAN_UDP_PORT / WWX_LAN_API_PORT / WWX_LAN_FILE_PORT
"""

import os
import socket
import struct
import threading
import time
from typing import List

from utils.logger import get_logger

logger = get_logger(__name__)

# 端口（允许测试覆盖）
UDP_PORT = int(os.environ.get("WWX_LAN_UDP_PORT", "12345"))
API_PORT = int(os.environ.get("WWX_LAN_API_PORT", "12346"))
FILE_PORT = int(os.environ.get("WWX_LAN_FILE_PORT", "12347"))

_CACHE_TTL = 30.0
_cache_lock = threading.Lock()
_cache: dict = {"ts": 0.0, "primary": "127.0.0.1", "ifaces": [], "targets": []}


def _is_usable_ipv4(ip: str) -> bool:
    """过滤回环、链路本地(169.254)、未指定地址"""
    if not ip or ip == "0.0.0.0":
        return False
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        first = int(parts[0])
    except ValueError:
        return False
    if first == 127 or first == 0:
        return False
    if ip.startswith("169.254."):
        return False
    if ip.startswith("255."):
        return False
    return True


def _is_private_ipv4(ip: str) -> bool:
    """10/8、172.16/12、192.168/16 —— 校园局域网几乎都在这三段里"""
    if ip.startswith("10.") or ip.startswith("192.168."):
        return True
    if ip.startswith("172."):
        try:
            second = int(ip.split(".")[1])
        except (IndexError, ValueError):
            return False
        return 16 <= second <= 31
    return False


def mask_to_prefix(mask: str) -> int:
    """255.255.255.0 -> 24"""
    try:
        packed = struct.unpack("!I", socket.inet_aton(mask))[0]
    except OSError:
        return 24
    return bin(packed).count("1")


def prefix_to_mask(prefix: int) -> str:
    prefix = max(0, min(32, int(prefix)))
    packed = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF if prefix else 0
    return socket.inet_ntoa(struct.pack("!I", packed))


def compute_broadcast(ip: str, mask: str) -> str:
    """定向广播地址 = ip | ~mask"""
    try:
        ip_i = struct.unpack("!I", socket.inet_aton(ip))[0]
        mask_i = struct.unpack("!I", socket.inet_aton(mask))[0]
        return socket.inet_ntoa(struct.pack("!I", (ip_i & mask_i) | (~mask_i & 0xFFFFFFFF)))
    except OSError:
        return ""


def _route_ip() -> str:
    """路由法：connect 一个公网地址（不会真的发包），拿到本机出口 IP"""
    for target in ("8.8.8.8", "114.114.114.114", "223.5.5.5"):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.5)
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if _is_usable_ipv4(ip):
                return ip
        except Exception:
            pass
        finally:
            try:
                if sock:
                    sock.close()
            except Exception:
                pass
    return ""


def _hostname_ips() -> List[str]:
    """主机名解析（路由法失败时的兜底）"""
    result = []
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if _is_usable_ipv4(ip):
                result.append(ip)
    except Exception as e:
        logger.debug(f"[netinfo] 主机名解析失败：{e}")
    return result


def _read_ifaddr() -> List[dict]:
    """
    用 ifaddr 枚举网卡（可选依赖）。返回 [{name, ip, mask, prefix, broadcast}]
    未安装则返回 []，由调用方降级。
    """
    try:
        import ifaddr  # type: ignore
    except Exception:
        return []

    result = []
    try:
        for adapter in ifaddr.get_adapters():
            for ip_info in adapter.ips:
                raw_ip = ip_info.ip
                if isinstance(raw_ip, tuple):  # POSIX 上是 (ip, flowinfo, scope_id)
                    raw_ip = raw_ip[0]
                if not isinstance(raw_ip, str) or ":" in raw_ip:
                    continue  # 只要 IPv4
                if not _is_usable_ipv4(raw_ip):
                    continue
                # ifaddr 0.2.x 用 network_prefix（位），老版本/其他实现可能给 netmask
                prefix = getattr(ip_info, "network_prefix", None)
                mask = getattr(ip_info, "netmask", None)
                if prefix is None and mask:
                    prefix = mask_to_prefix(mask)
                if prefix is None:
                    prefix = 24
                mask = mask or prefix_to_mask(prefix)
                result.append({
                    "name": adapter.nice_name,
                    "ip": raw_ip,
                    "mask": mask,
                    "prefix": int(prefix),
                    "broadcast": compute_broadcast(raw_ip, mask),
                })
    except Exception as e:
        logger.warning(f"[netinfo] ifaddr 枚举失败，降级为启发式：{e}")
        return []
    return result


def _fallback_ifaces(primary: str) -> List[dict]:
    """无 ifaddr 时的兜底：只知道 IP，掩码按 /24 估"""
    ips = []
    if primary:
        ips.append(primary)
    for ip in _hostname_ips():
        if ip not in ips:
            ips.append(ip)
    return [{
        "name": "unknown",
        "ip": ip,
        "mask": "255.255.255.0",
        "prefix": 24,
        "broadcast": compute_broadcast(ip, "255.255.255.0"),
    } for ip in ips]


def _collect() -> None:
    """刷新缓存"""
    primary = _route_ip()
    ifaces = _read_ifaddr()          # 装了 ifaddr 才有内容
    if not ifaces:
        ifaces = _fallback_ifaces(primary)

    if not primary:
        # 路由法失败（例如纯内网无默认网关）：挑一个私有地址
        candidates = [i["ip"] for i in ifaces if _is_usable_ipv4(i["ip"])]
        private = [ip for ip in candidates if _is_private_ipv4(ip)]
        primary = (private or candidates or ["127.0.0.1"])[0]

    targets = ["255.255.255.255"]
    for item in ifaces:
        bc = item.get("broadcast")
        if bc and bc not in targets:
            targets.append(bc)

    with _cache_lock:
        _cache.update({"ts": time.time(), "primary": primary, "ifaces": ifaces, "targets": targets})


def _ensure_cache() -> None:
    with _cache_lock:
        fresh = (time.time() - _cache["ts"]) < _CACHE_TTL and _cache["primary"]
    if not fresh:
        _collect()


def refresh() -> None:
    """强制刷新（网络切换后调用）"""
    _collect()


def get_primary_ip() -> str:
    """本机主 IP；取不到时返回 127.0.0.1（调用方据此判断"网络不可用"）"""
    _ensure_cache()
    with _cache_lock:
        return _cache["primary"]


def get_local_ips() -> List[str]:
    _ensure_cache()
    with _cache_lock:
        return [i["ip"] for i in _cache["ifaces"]]


def get_interfaces() -> List[dict]:
    """返回副本，避免外部改缓存"""
    _ensure_cache()
    with _cache_lock:
        return [dict(i) for i in _cache["ifaces"]]


def get_broadcast_targets() -> List[str]:
    """广播目标列表：受限广播 255.255.255.255 + 每张网卡的定向广播"""
    _ensure_cache()
    with _cache_lock:
        return list(_cache["targets"])


def get_ip_for_peer(peer_ip: str) -> str:
    """
    给某个对端选一个"它够得着"的本机地址：同网段优先，否则主 IP。
    用于生成下载 URL（多网卡时避免给客户端一个不可达的地址）。
    """
    _ensure_cache()
    with _cache_lock:
        ifaces = [dict(i) for i in _cache["ifaces"]]
        primary = _cache["primary"]

    try:
        peer_i = struct.unpack("!I", socket.inet_aton(peer_ip))[0]
    except OSError:
        return primary

    for item in ifaces:
        try:
            ip_i = struct.unpack("!I", socket.inet_aton(item["ip"]))[0]
            mask_i = struct.unpack("!I", socket.inet_aton(item["mask"]))[0]
        except OSError:
            continue
        if (ip_i & mask_i) == (peer_i & mask_i) and _is_usable_ipv4(item["ip"]):
            return item["ip"]
    return primary


def has_network() -> bool:
    return get_primary_ip() != "127.0.0.1"
