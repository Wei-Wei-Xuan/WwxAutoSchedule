"""
utils/version_utils.py - 版本号解析与比较（纯标准库，不依赖 PyQt）

单独抽出来的原因：
    GitHub 的 tag 普遍是 "v7.6"，而旧实现按 '.' 切分后逐段 int()，
    "v7" 解析失败记 0 → (0,6,0)，比 7.5 还小 → 永远检测不到更新。
    这个坑必须在一个"谁都能 import 的纯模块"里修，updater 和 github_source 共用。
"""

import re

_VERSION_RE = re.compile(r'(\d+(?:\.\d+)*)')


def parse_version(version_str) -> tuple:
    """把任意版本字符串解析成 (major, minor, patch)。

    支持 "7.5" / "v7.6" / "V7.6.1" / "release-7.6" / "7.6.1-beta"。
    解析不到数字时返回 (0, 0, 0)。
    """
    if not version_str:
        return (0, 0, 0)
    m = _VERSION_RE.search(str(version_str))
    if not m:
        return (0, 0, 0)
    result = [int(p) for p in m.group(1).split('.')]
    while len(result) < 3:
        result.append(0)
    return tuple(result[:3])


def normalize_version(version_str) -> str:
    """"v7.6" -> "7.6"；解析不到数字返回空串。"""
    if not version_str:
        return ""
    m = _VERSION_RE.search(str(version_str))
    return m.group(1) if m else ""


def is_version_greater(version_a: str, version_b: str) -> bool:
    return parse_version(version_a) > parse_version(version_b)


def is_version_greater_or_equal(version_a: str, version_b: str) -> bool:
    return parse_version(version_a) >= parse_version(version_b)
