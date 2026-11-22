# utils/file_utils.py

import os
import sys
import json
from typing import Any, Dict

# 省略原有函数...

class FileUtils:
    """
    文件操作工具类。
    封装了上方的纯函数，以兼容 ui/base_window.py 等模块中的 self.file_utils.xxx() 调用方式。
    """
    def get_resource_path(self, relative_path: str) -> str:
        return get_resource_path(relative_path)

    def get_data_path(self, relative_path: str = "", see_and_create: bool = True) -> str:
        return get_data_path(relative_path, see_and_create)

    def get_last_schedule_path(self) -> str:
        """获取 last_schedule_path.json 的绝对路径（旧方式，逐步淘汰）"""
        return os.path.join(get_data_path(), "last_schedule_path.json")

    def get_config_path(self) -> str:
        """获取 config.json 的绝对路径（新方式）"""
        return os.path.join(get_data_path(), "config.json")

    # 其余方法保持不变...