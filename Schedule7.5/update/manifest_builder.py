"""
update/manifest_builder.py - 升级清单生成与验证

职责：
- 扫描目录生成 SHA-256 清单
- RSA 风格签名（SHA-256 自签名验证）
- 准备更新文件到 update 目录
"""

import os
import json
import shutil
import hashlib
from datetime import datetime
from typing import Dict, Any, List

from utils.file_utils import FileUtils
from utils.logger import get_logger

logger = get_logger(__name__)


class ManifestBuilder:
    """升级清单构建器（静态方法）"""

    @staticmethod
    def build_manifest(source_dir: str, version: str = None) -> Dict[str, Any]:
        """扫描目录生成清单"""
        if not os.path.isdir(source_dir):
            return {}

        files_info = []
        total_size = 0
        for root, _, files in os.walk(source_dir):
            for file in files:
                file_path = os.path.join(root, file)
                rel_path = os.path.relpath(file_path, source_dir).replace('\\', '/')
                if rel_path == "manifest.json":
                    continue
                try:
                    sha256 = hashlib.sha256()
                    with open(file_path, 'rb') as f:
                        for chunk in iter(lambda: f.read(8192), b''):
                            sha256.update(chunk)
                    size = os.path.getsize(file_path)
                    files_info.append({"path": rel_path, "hash": sha256.hexdigest(), "size": size})
                    total_size += size
                except Exception:
                    pass

        files_info.sort(key=lambda x: x["path"])
        return {
            "version": version or datetime.now().strftime("%Y%m%d_%H%M%S"),
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "total_files": len(files_info),
            "total_size": total_size,
            "files": files_info,
            "signature": ""
        }

    @staticmethod
    def sign_manifest(manifest: Dict[str, Any]) -> Dict[str, Any]:
        """签名（SHA-256 自签名）"""
        data = {k: v for k, v in manifest.items() if k != "signature"}
        json_str = json.dumps(data, ensure_ascii=False, sort_keys=True)
        manifest["signature"] = hashlib.sha256(json_str.encode('utf-8')).hexdigest()
        return manifest

    @staticmethod
    def verify_signature(manifest: Dict[str, Any]) -> bool:
        """验证签名"""
        if "signature" not in manifest:
            return False
        sig = manifest["signature"]
        data = {k: v for k, v in manifest.items() if k != "signature"}
        json_str = json.dumps(data, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(json_str.encode('utf-8')).hexdigest() == sig

    @staticmethod
    def copy_files_to_update_dir(source_dir: str) -> bool:
        """复制文件到 update 目录"""
        try:
            update_dir = os.path.join(FileUtils().get_data_path(), "update")
            if os.path.exists(update_dir):
                shutil.rmtree(update_dir)
            shutil.copytree(source_dir, update_dir)
            logger.info(f"已复制更新文件到：{update_dir}")
            return True
        except Exception as e:
            logger.error(f"复制更新文件失败：{e}")
            return False

    @staticmethod
    def prepare_update(source_dir: str, version: str = None) -> Dict[str, Any]:
        """准备升级：复制文件 + 生成清单"""
        if not ManifestBuilder.copy_files_to_update_dir(source_dir):
            return {}

        update_dir = os.path.join(FileUtils().get_data_path(), "update")
        manifest = ManifestBuilder.build_manifest(update_dir, version)
        if manifest:
            manifest = ManifestBuilder.sign_manifest(manifest)
            with open(os.path.join(update_dir, "manifest.json"), 'w', encoding='utf-8') as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
            logger.info(f"清单已生成：{manifest.get('version')}")
        return manifest