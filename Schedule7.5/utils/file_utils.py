"""
utils/file_utils.py
纯工具函数层：提供安全的文件、路径和 JSON 读写操作。
同时提供 FileUtils 类以兼容 UI 层的实例化调用。
增加日志记录
"""
import os
import sys
import json
from typing import Any, Dict

from utils.logger import get_logger

logger = get_logger(__name__)

# ================= 纯函数层 =================

def get_resource_path(relative_path: str) -> str:
    """
    获取资源文件路径（兼容 PyInstaller 和 Nuitka 打包后运行）。
    - PyInstaller（one-dir）：资源在 sys._MEIPASS 中
    - Nuitka（standalone）：资源在 exe 同级目录下
    - 开发环境：在项目根目录下
    """
    if getattr(sys, 'frozen', False):
        if hasattr(sys, '_MEIPASS'):
            base_path = sys._MEIPASS
        else:
            base_path = os.path.dirname(sys.executable)
    else:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def get_data_path(relative_path: str = "", see_and_create: bool = True) -> str:
    r"""
    获取 AppData 下的课表数据路径。
    路径：C:\Users\<用户名>\AppData\Roaming\WwxAutoSchedule\[relative_path]

    :param relative_path: 相对数据目录的子路径（如 'data_for_auto/data.json'）
    :param see_and_create: 是否自动创建目录。如果为 False，仅返回路径，不创建。
    :return: 完整的绝对路径
    """
    if sys.platform == "win32":
        appdata_root = os.getenv("APPDATA")
    else:
        appdata_root = os.path.join(os.path.expanduser("~"), ".config")

    app_data_folder = "WwxAutoSchedule"
    base_data_path = os.path.join(appdata_root, app_data_folder)

    if relative_path:
        full_path = os.path.join(base_data_path, relative_path)
    else:
        full_path = base_data_path

    if see_and_create:
        dir_to_create = os.path.dirname(full_path) if relative_path else full_path
        if dir_to_create:
            try:
                os.makedirs(dir_to_create, exist_ok=True)
            except Exception as e:
                logger.error(f"创建数据目录失败: {e}", exc_info=True)

    return full_path


def safe_read_json(path: str, default: Any = None) -> Any:
    """
    安全读取 JSON 文件，支持多种编码 (utf-8, utf-8-sig, gbk) 自动回退。
    :param path: JSON 文件路径
    :param default: 读取失败时的默认返回值
    :return: 解析后的 Python 对象，或 default
    """
    if not os.path.exists(path):
        return default

    encodings = ['utf-8', 'utf-8-sig', 'gbk']
    for encoding in encodings:
        try:
            with open(path, 'r', encoding=encoding) as f:
                return json.load(f)
        except UnicodeDecodeError:
            continue
        except json.JSONDecodeError as e:
            logger.error(f"JSON解析失败 [{path}]: {e}", exc_info=True)
            return default
        except Exception as e:
            logger.error(f"读取JSON文件失败 [{path}]: {e}", exc_info=True)
            return default

    logger.warning(f"无法解码JSON文件 [{path}]，所有编码尝试均失败")
    return default


def safe_write_json(path: str, data: Any) -> bool:
    """
    安全写入 JSON 文件，使用 utf-8 编码，自动创建父目录。
    :param path: JSON 文件路径
    :param data: 要写入的 Python 对象
    :return: 是否写入成功
    """
    try:
        dir_name = os.path.dirname(path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)

        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        return True
    except Exception as e:
        logger.error(f"写入JSON文件失败 [{path}]: {e}", exc_info=True)
        return False


# ================= 类封装层（兼容 UI 层调用） =================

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
        return os.path.join(get_data_path(), "last_schedule_path.json")

    def get_config_path(self) -> str:
        return os.path.join(get_data_path(), "config.json")

    def load_json(self, file_path: str, default: Any = None) -> Any:
        return safe_read_json(file_path, default)

    def save_json(self, file_path: str, data: Any) -> bool:
        return safe_write_json(file_path, data)

    def update_json_field(self, file_path: str, updates: Dict[str, Any]) -> bool:
        data = safe_read_json(file_path, default={})
        if not isinstance(data, dict):
            data = {}
        data.update(updates)
        return safe_write_json(file_path, data)