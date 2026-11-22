"""
update - 自动升级模块

包含：
- manifest_builder: 升级清单生成与验证
- updater: 下载、备份、原子替换、回滚
"""

from .manifest_builder import ManifestBuilder
from .updater import Updater

__all__ = [
    "ManifestBuilder",
    "Updater",
]