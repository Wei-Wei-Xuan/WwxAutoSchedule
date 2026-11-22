"""
update/updater.py - 自动升级核心（7.4 改进）
- 下载改用临时文件 + 原子重命名，解决文件占用问题
- 增加强制删除重试
- UpdateWorker 全局异常捕获
"""

import os
import sys
import json
import time
import shutil
import hashlib
import zipfile
import threading
import subprocess
from datetime import datetime
from typing import Dict, Any, List, Optional

from PyQt5.QtCore import QObject, pyqtSignal, QThread

from utils.file_utils import FileUtils
from utils.logger import get_logger

logger = get_logger(__name__)


def parse_version(version_str: str) -> tuple:
    if not version_str:
        return (0, 0, 0)
    parts = version_str.split('.')
    result = []
    for p in parts:
        try:
            result.append(int(p))
        except ValueError:
            import re
            num_match = re.search(r'^(\d+)', p)
            if num_match:
                result.append(int(num_match.group(1)))
            else:
                result.append(0)
    while len(result) < 3:
        result.append(0)
    return tuple(result[:3])


def is_version_greater(version_a: str, version_b: str) -> bool:
    return parse_version(version_a) > parse_version(version_b)


def is_version_greater_or_equal(version_a: str, version_b: str) -> bool:
    return parse_version(version_a) >= parse_version(version_b)


class UpdateWorker(QThread):
    progress = pyqtSignal(int, int)
    status = pyqtSignal(str)
    complete = pyqtSignal(bool, str)

    def __init__(self, version, zip_url, sha256, updater_instance):
        super().__init__()
        self.version = version
        self.zip_url = zip_url
        self.sha256 = sha256
        self.updater = updater_instance
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        """【7.4 改进】全局异常捕获"""
        try:
            self.updater._do_update(self.version, self.zip_url, self.sha256, self)
        except Exception as e:
            logger.critical(f"更新线程崩溃：{e}", exc_info=True)
            self.complete.emit(False, f"更新线程异常：{str(e)}")


class Updater(QObject):
    _instance = None

    update_progress = pyqtSignal(int, int)
    update_status = pyqtSignal(str)
    update_complete = pyqtSignal(bool, str)

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        super().__init__()
        self._initialized = True

        self._is_updating = False
        self._cancel_update = False
        self._update_lock = threading.Lock()
        self._worker = None

        data_dir = FileUtils().get_data_path()
        self.UPDATE_DIR = os.path.join(data_dir, "update")
        self.DOWNLOAD_DIR = os.path.join(self.UPDATE_DIR, "download")
        self.BACKUP_DIR = os.path.join(self.UPDATE_DIR, "backup")

        os.makedirs(self.DOWNLOAD_DIR, exist_ok=True)
        os.makedirs(self.BACKUP_DIR, exist_ok=True)

        self._config_mgr = None
        logger.info("更新器初始化完成（7.4 改进版）")

    def _get_config_mgr(self):
        if self._config_mgr is None:
            from core.config_manager import ConfigManager
            self._config_mgr = ConfigManager()
        return self._config_mgr

    def on_update_available(self, msg):
        if self._is_updating:
            logger.warning("已有更新正在进行，忽略")
            return

        content = msg.content
        if not isinstance(content, dict):
            return

        version = content.get("update_version")
        server_ip = content.get("server_ip")
        zip_name = content.get("update_zip_name")
        sha256 = content.get("update_sha256")
        port = content.get("server_port", 12347)

        if not all([version, server_ip, zip_name, sha256]):
            self.update_status.emit("更新通知信息不完整，缺少必要字段")
            logger.warning(f"更新通知信息不完整：{content}")
            return

        local_version = self._get_config_mgr().get_app_version()
        if is_version_greater_or_equal(local_version, version):
            logger.info(f"本地版本 {local_version} 不低于远程版本 {version}，跳过更新")
            return

        zip_url = f"http://{server_ip}:{port}/{zip_name}"
        self.update_status.emit(f"发现新版本：{version}，开始更新...")
        logger.info(f"更新服务器：{zip_url}")

        self._worker = UpdateWorker(version, zip_url, sha256, self)
        self._worker.progress.connect(self.update_progress)
        self._worker.status.connect(self.update_status)
        self._worker.complete.connect(self._on_worker_complete)
        self._worker.start()

    def check_for_updates_local(self) -> bool:
        meta_path = os.path.join(self.UPDATE_DIR, "meta.json")
        if not os.path.exists(meta_path):
            logger.debug("[启动自检] 未找到 meta.json")
            return False

        try:
            with open(meta_path, 'r', encoding='utf-8') as f:
                meta = json.load(f)

            version = meta.get("version")
            sha256_expected = meta.get("sha256")
            zip_name = meta.get("zip_name")

            if not all([version, sha256_expected, zip_name]):
                logger.warning("[启动自检] meta.json 数据不完整，删除残留")
                os.remove(meta_path)
                return False

            zip_path = os.path.join(self.UPDATE_DIR, zip_name)
            if not os.path.exists(zip_path):
                logger.warning(f"[启动自检] 本地ZIP不存在：{zip_path}，删除meta.json")
                os.remove(meta_path)
                return False

            logger.info(f"[启动自检] 验证本地ZIP哈希：{zip_name}")
            sha256_actual = self._calculate_file_sha256(zip_path)
            if sha256_actual != sha256_expected:
                logger.warning("[启动自检] ZIP 哈希不匹配，删除损坏文件")
                self._force_delete_file(zip_path)
                os.remove(meta_path)
                return False

            local_version = self._get_config_mgr().get_app_version()
            if is_version_greater_or_equal(local_version, version):
                logger.info(f"[启动自检] 本地版本 {local_version} 不低于 {version}，清理残留")
                self._force_delete_file(zip_path)
                os.remove(meta_path)
                return False

            logger.info(f"[启动自检] 发现本地已下载更新包，版本：{version}，开始应用...")
            self.update_status.emit(f"发现待应用更新：{version}，正在安装...")

            self._worker = UpdateWorker(version, None, sha256_expected, self)
            self._worker.progress.connect(self.update_progress)
            self._worker.status.connect(self.update_status)
            self._worker.complete.connect(self._on_worker_complete)
            self._worker.start()
            return True

        except json.JSONDecodeError as e:
            logger.warning(f"[启动自检] meta.json 解析失败：{e}，删除残留")
            try:
                os.remove(meta_path)
            except Exception:
                pass
            return False
        except Exception as e:
            logger.error(f"[启动自检] 检查失败：{e}", exc_info=True)
            return False

    def mark_update_processed(self):
        try:
            meta_path = os.path.join(self.UPDATE_DIR, "meta.json")
            if os.path.exists(meta_path):
                os.remove(meta_path)
                logger.debug("[启动自检] 已删除 meta.json")

            if os.path.exists(self.UPDATE_DIR):
                for f in os.listdir(self.UPDATE_DIR):
                    if f.startswith("update_v") and f.endswith(".zip"):
                        self._force_delete_file(os.path.join(self.UPDATE_DIR, f))
                        logger.debug(f"[启动自检] 已删除 {f}")
        except Exception as e:
            logger.warning(f"[启动自检] 清理残留失败：{e}")

    def _on_worker_complete(self, success, message):
        self._is_updating = False
        if success:
            self.mark_update_processed()
            if self._worker and self._worker.version:
                self._get_config_mgr().set_app_version(self._worker.version)
        self.update_complete.emit(success, message)
        self._worker = None

    def _do_update(self, version: str, zip_url: str, sha256: str, worker):
        zip_path = os.path.join(self.UPDATE_DIR, f"update_v{version}.zip")

        if zip_url:
            worker.status.emit(f"正在下载更新包（版本 {version}）...")
            logger.info(f"[更新] 开始下载：{zip_url}")
            if not self._download_full_zip(zip_url, sha256, zip_path, worker):
                worker.complete.emit(False, "下载失败，请检查网络连接")
                return
            logger.info(f"[更新] 下载完成：{zip_path}")
        else:
            if not os.path.exists(zip_path):
                worker.complete.emit(False, "本地更新包不存在")
                return
            logger.info(f"[更新] 使用本地ZIP：{zip_path}")

        worker.status.emit("正在解压更新包...")
        extract_dir = os.path.join(self.DOWNLOAD_DIR, "new_version")
        if not self._extract_zip(zip_path, extract_dir, worker):
            self._cleanup_zip(zip_path)
            worker.complete.emit(False, "解压失败，请检查磁盘空间")
            return
        logger.info(f"[更新] 解压完成：{extract_dir}")

        worker.status.emit("正在备份当前版本...")
        if not self._backup_current_version():
            logger.warning("[更新] 备份失败，但继续更新（原子替换将创建临时备份）")

        worker.status.emit("正在安装更新...")
        if self.apply_update(worker, extract_dir):
            worker.status.emit("更新安装完成，程序即将重启")
            worker.complete.emit(True, "更新成功")
        else:
            worker.status.emit("安装更新失败，请暂时关闭杀毒软件后重试")
            worker.complete.emit(False, "安装更新失败")

    def _download_full_zip(self, url: str, expected_sha256: str, save_path: str, worker) -> bool:
        try:
            import requests
            temp_path = save_path + ".tmp"
            if os.path.exists(temp_path):
                self._force_delete_file(temp_path)

            with requests.get(url, stream=True, timeout=60) as resp:
                resp.raise_for_status()
                total_size = int(resp.headers.get('content-length', 0))

                sha256_calc = hashlib.sha256()
                downloaded = 0

                with open(temp_path, 'wb') as f:
                    for chunk in resp.iter_content(chunk_size=8192):
                        if worker._cancel:
                            logger.warning("[下载] 用户取消下载")
                            f.close()
                            self._force_delete_file(temp_path)
                            return False
                        if chunk:
                            f.write(chunk)
                            sha256_calc.update(chunk)
                            downloaded += len(chunk)
                            if total_size > 0:
                                worker.progress.emit(downloaded, total_size)

                actual_sha256 = sha256_calc.hexdigest()
                if actual_sha256 != expected_sha256:
                    logger.error(f"[下载] 哈希不匹配：期望 {expected_sha256[:16]}...，实际 {actual_sha256[:16]}...")
                    self._force_delete_file(temp_path)
                    return False

                # 原子重命名
                if os.path.exists(save_path):
                    self._force_delete_file(save_path)
                os.rename(temp_path, save_path)
                logger.info(f"[下载] 下载成功，大小 {downloaded} 字节，哈希匹配")
                return True

        except requests.exceptions.ConnectionError:
            logger.error("[下载] 连接失败")
            self._cleanup_zip(save_path)
            return False
        except requests.exceptions.Timeout:
            logger.error("[下载] 下载超时")
            self._cleanup_zip(save_path)
            return False
        except Exception as e:
            logger.error(f"[下载] 异常：{e}", exc_info=True)
            self._cleanup_zip(save_path)
            return False

    def _force_delete_file(self, path: str, max_retries: int = 3):
        for attempt in range(max_retries):
            try:
                if os.path.exists(path):
                    os.remove(path)
                    logger.debug(f"[清理] 删除成功：{path}")
                return
            except PermissionError as e:
                logger.warning(f"[清理] 删除失败 (尝试 {attempt+1}/{max_retries})：{e}")
                time.sleep(0.5 * (attempt + 1))
            except Exception as e:
                logger.warning(f"[清理] 删除异常：{e}")
                time.sleep(0.5)
        logger.error(f"[清理] 删除最终失败：{path}")

    def _extract_zip(self, zip_path: str, dest_dir: str, worker) -> bool:
        try:
            if os.path.exists(dest_dir):
                shutil.rmtree(dest_dir)
            os.makedirs(dest_dir, exist_ok=True)

            with zipfile.ZipFile(zip_path, 'r') as zf:
                total_files = len(zf.namelist())
                for idx, file_info in enumerate(zf.infolist()):
                    if worker._cancel:
                        logger.warning("[解压] 用户取消解压")
                        shutil.rmtree(dest_dir, ignore_errors=True)
                        return False
                    zf.extract(file_info, dest_dir)
                    if total_files > 0:
                        worker.progress.emit(idx + 1, total_files)

            main_exe = os.path.join(dest_dir, "main.exe")
            if not os.path.exists(main_exe):
                logger.error(f"[解压] 解压后未找到 main.exe：{dest_dir}")
                shutil.rmtree(dest_dir, ignore_errors=True)
                return False

            logger.info(f"[解压] 解压成功，文件数：{total_files}")
            return True

        except zipfile.BadZipFile:
            logger.error("[解压] ZIP 文件损坏")
            self._cleanup_zip(zip_path)
            shutil.rmtree(dest_dir, ignore_errors=True)
            return False
        except Exception as e:
            logger.error(f"[解压] 失败：{e}", exc_info=True)
            shutil.rmtree(dest_dir, ignore_errors=True)
            return False

    def _cleanup_zip(self, zip_path: str):
        if zip_path and os.path.exists(zip_path):
            self._force_delete_file(zip_path)

    def _calculate_file_sha256(self, file_path: str) -> str:
        sha256 = hashlib.sha256()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                sha256.update(chunk)
        return sha256.hexdigest()

    def _backup_current_version(self) -> bool:
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            return False

        try:
            total, used, free = shutil.disk_usage(exe_dir)
            if free < 200 * 1024 * 1024:
                logger.error(f"[备份] 磁盘剩余空间不足 {free/(1024*1024):.0f}MB，跳过备份")
                return False
        except Exception:
            pass

        try:
            backup_dirs = []
            if os.path.exists(self.BACKUP_DIR):
                backup_dirs = [d for d in os.listdir(self.BACKUP_DIR) if os.path.isdir(os.path.join(self.BACKUP_DIR, d))]
                backup_dirs.sort(key=lambda d: os.path.getmtime(os.path.join(self.BACKUP_DIR, d)))
                while len(backup_dirs) > 2:
                    old = backup_dirs.pop(0)
                    shutil.rmtree(os.path.join(self.BACKUP_DIR, old))
                    logger.info(f"[备份] 删除旧备份：{old}")
        except Exception as e:
            logger.warning(f"[备份] 清理旧备份失败：{e}")

        try:
            new_backup = os.path.join(self.BACKUP_DIR, datetime.now().strftime("%Y%m%d_%H%M%S"))
            shutil.copytree(exe_dir, new_backup,
                            ignore=shutil.ignore_patterns('logs', '*.log', 'messages.db', 'wallpaper_cache'))
            logger.info(f"[备份] 已备份到：{new_backup}")
            return True
        except Exception as e:
            logger.error(f"[备份] 失败：{e}")
            return False

    def apply_update(self, worker, new_version_dir: str) -> bool:
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            logger.error("[应用更新] 无法获取程序目录")
            return False

        if getattr(sys, 'frozen', False):
            main_exe = sys.executable
        else:
            main_exe = os.path.abspath(sys.argv[0])

        logger.info(f"[应用更新] 程序目录：{exe_dir}")
        logger.info(f"[应用更新] 主程序：{main_exe}")
        logger.info(f"[应用更新] 新版本目录：{new_version_dir}")

        script = self._create_updater_script(exe_dir, main_exe, new_version_dir)
        if not script:
            logger.error("[应用更新] 创建更新脚本失败")
            return False

        try:
            log_file = os.path.join(self.UPDATE_DIR, "updater.log")
            with open(log_file, 'w', encoding='utf-8') as f:
                f.write(f"=== 更新子进程启动于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===\n")

            subprocess.Popen(
                [sys.executable, script],
                shell=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
                stdout=open(log_file, 'a', encoding='utf-8'),
                stderr=subprocess.STDOUT
            )
            logger.info(f"[应用更新] 子进程已启动，日志：{log_file}")
            return True
        except Exception as e:
            logger.error(f"[应用更新] 启动子进程失败：{e}")
            return False

    def _create_updater_script(self, target_dir: str, main_exe: str, new_version_dir: str) -> str:
        target_dir_repr = repr(target_dir)
        main_exe_repr = repr(main_exe)
        new_version_dir_repr = repr(new_version_dir)
        update_dir_repr = repr(self.UPDATE_DIR)

        script = f'''
import os, sys, shutil, time, subprocess
from datetime import datetime

LOG_FILE = os.path.join({update_dir_repr}, "updater.log")

def log(msg):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{{timestamp}}] {{msg}}"
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + "\\n")
    except:
        pass
    print(line)

def rename_with_retry(src, dst, max_retries=3, delay=1.0):
    for attempt in range(max_retries):
        try:
            os.rename(src, dst)
            log(f"  重命名成功: {{src}} -> {{dst}}")
            return True
        except Exception as e:
            log(f"  重命名失败 (尝试 {{attempt+1}}/{{max_retries}}): {{e}}")
            if attempt < max_retries - 1:
                time.sleep(delay)
    log(f"  重命名最终失败: {{src}} -> {{dst}}")
    return False

def main():
    log("=" * 60)
    log("更新子进程启动 (7.4 改进版)，等待父进程退出...")
    time.sleep(2)

    dst = {target_dir_repr}
    new_dir = {new_version_dir_repr}
    main_exe = {main_exe_repr}

    old_dir = dst + "_old"
    backup_dir = os.path.join({update_dir_repr}, "backup")

    log(f"目标目录: {{dst}}")
    log(f"新版本目录: {{new_dir}}")
    log(f"临时备份: {{old_dir}}")

    is_frozen = getattr(sys, 'frozen', False)
    log(f"环境: {{'打包' if is_frozen else '开发'}}")

    if not os.path.exists(dst):
        log(f"错误: 目标目录不存在 {{dst}}")
        return

    if not os.path.exists(new_dir):
        log(f"错误: 新版本目录不存在 {{new_dir}}")
        return

    main_name = os.path.basename(main_exe)
    new_main_path = os.path.join(new_dir, main_name)
    if not os.path.exists(new_main_path):
        log(f"错误: 新版本目录缺少 {{main_name}}")
        return

    if is_frozen:
        log("步骤1: 尝试原子替换 (蓝绿部署，带重试)")
        try:
            os.chdir(os.environ.get('TEMP', 'C:\\\\'))

            if os.path.exists(old_dir):
                shutil.rmtree(old_dir)
                log("  清理旧临时备份")

            rename_ok = False
            for attempt in range(3):
                log(f"  尝试原子替换 ({{attempt+1}}/3)")
                try:
                    if not rename_with_retry(dst, old_dir, max_retries=2, delay=0.5):
                        raise Exception("重命名 dst -> old_dir 失败")
                    if not rename_with_retry(new_dir, dst, max_retries=2, delay=0.5):
                        log("  B 失败，尝试回滚...")
                        rename_with_retry(old_dir, dst, max_retries=2, delay=0.5)
                        raise Exception("重命名 new_dir -> dst 失败")
                    rename_ok = True
                    break
                except Exception as e:
                    log(f"  原子替换尝试 {{attempt+1}} 失败: {{e}}")
                    if attempt < 2:
                        time.sleep(1)

            if not rename_ok:
                raise Exception("原子替换重试 3 次均失败")

            log("  原子替换成功")

            if os.path.exists(old_dir):
                shutil.rmtree(old_dir, ignore_errors=True)
                log("  清理临时备份完成")

            log("步骤2: 启动新程序")
            if os.path.exists(main_exe):
                subprocess.Popen([main_exe])
            else:
                log("错误: 新主程序不存在")
                if os.path.exists(old_dir):
                    log("尝试从临时备份恢复...")
                    rename_with_retry(old_dir, dst, max_retries=3, delay=1.0)
                    log("  已回滚")
            log("更新完成 (原子替换)")
            return

        except Exception as e:
            log(f"原子替换失败: {{e}}")
            try:
                if os.path.exists(old_dir) and not os.path.exists(dst):
                    rename_with_retry(old_dir, dst, max_retries=3, delay=1.0)
                    log("  回滚成功")
            except Exception as e2:
                log(f"  回滚失败: {{e2}}")

    log("步骤3: 切换到文件覆盖模式")
    try:
        if not os.path.exists(backup_dir) or len(os.listdir(backup_dir)) == 0:
            log("  创建完整备份...")
            backup_path = os.path.join(backup_dir, datetime.now().strftime("%Y%m%d_%H%M%S"))
            shutil.copytree(dst, backup_path, ignore=shutil.ignore_patterns('logs', '*.log', 'messages.db', 'wallpaper_cache'))
            log(f"  备份到: {{backup_path}}")

        log("  清理旧文件...")
        for item in os.listdir(dst):
            if item in ["logs", "wallpaper_cache", "messages.db"]:
                continue
            full_path = os.path.join(dst, item)
            try:
                if os.path.isdir(full_path):
                    shutil.rmtree(full_path)
                else:
                    os.remove(full_path)
            except Exception as e:
                log(f"    删除失败: {{item}} ({{e}})")

        log("  复制新文件...")
        for item in os.listdir(new_dir):
            src = os.path.join(new_dir, item)
            out = os.path.join(dst, item)
            try:
                if os.path.isdir(src):
                    shutil.copytree(src, out, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, out)
            except Exception as e:
                log(f"    复制失败: {{item}} ({{e}})")

        log("  覆盖完成")

        shutil.rmtree(new_dir, ignore_errors=True)
        log("  已清理临时目录")

        log("步骤4: 启动程序")
        if os.path.exists(main_exe):
            subprocess.Popen([main_exe])
        else:
            log("错误: 主程序不存在")

    except Exception as e:
        log(f"覆盖模式失败: {{e}}")
        log("提示: 如果更新失败，请暂时关闭杀毒软件后重试")

        try:
            backup_dirs = [d for d in os.listdir(backup_dir) if os.path.isdir(os.path.join(backup_dir, d))]
            if backup_dirs:
                backup_dirs.sort(key=lambda d: os.path.getmtime(os.path.join(backup_dir, d)), reverse=True)
                latest_backup = os.path.join(backup_dir, backup_dirs[0])
                log(f"尝试从备份恢复: {{latest_backup}}")
                for item in os.listdir(latest_backup):
                    src = os.path.join(latest_backup, item)
                    out = os.path.join(dst, item)
                    if os.path.isdir(src):
                        if os.path.exists(out):
                            shutil.rmtree(out)
                        shutil.copytree(src, out)
                    else:
                        if os.path.exists(out):
                            os.remove(out)
                        shutil.copy2(src, out)
                log("  恢复成功")
        except Exception as e2:
            log(f"  恢复失败: {{e2}}")

        if os.path.exists(main_exe):
            subprocess.Popen([main_exe])

    log("更新子进程结束")
    log("=" * 60)

if __name__ == "__main__":
    main()
'''
        script_dir = os.path.join(self.UPDATE_DIR)
        os.makedirs(script_dir, exist_ok=True)
        path = os.path.join(script_dir, "_updater.py")
        with open(path, 'w', encoding='utf-8') as f:
            f.write(script)
        logger.info(f"[更新脚本] 已生成：{path}")
        return path

    def _get_exe_dir(self) -> str:
        if getattr(sys, 'frozen', False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(sys.argv[0]))

    def cancel(self):
        if self._worker:
            self._worker.cancel()