"""
tests/test_wallpaper_manager.py - 壁纸导入/裁切/清单 L2 测试

    cd D:\\WwxAutoSchedule
    python tests\\test_wallpaper_manager.py

覆盖：
1. 不同尺寸/格式图片导入后统一成当前屏幕分辨率（居中裁切、转 JPEG）
2. 重复图片去重、非图片文件忽略
3. style.json / wallpapers.json 落盘，引擎能识别 custom 风格
4. 删除、清单排序
5. 字号随背景高度等比换算
6. 壁纸窗口/设置窗口是独立非模态顶层窗口
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.chdir(os.path.join(ROOT, "Schedule7.5"))

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_TMP = tempfile.mkdtemp(prefix="wwx-wallpaper-test-")
os.environ["APPDATA"] = _TMP

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtGui import QColor, QImage, QImageReader, QPainter  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMainWindow  # noqa: E402

app = QApplication(sys.argv)

failures = []


def check(name, fn):
    try:
        result = fn()
        print(f"[PASS] {name}")
        return result
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[FAIL] {name}: {e}")
        failures.append(name)
        return None


def make_image(path, width, height, color="#3366AA"):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(color))
    painter = QPainter(image)
    painter.fillRect(width // 4, height // 4, width // 2, height // 2, QColor("#FFFFFF"))
    painter.end()
    assert image.save(path), path


def main():
    from core.wallpaper_manager import (
        WallpaperManager, get_style_dir, get_target_size,
    )
    from core.wallpaper_engine import WallpaperEngine, compute_font_point_size

    source_dir = os.path.join(_TMP, "sources")
    os.makedirs(source_dir, exist_ok=True)
    make_image(os.path.join(source_dir, "wide_4000x3000.jpg"), 4000, 3000, "#224466")
    make_image(os.path.join(source_dir, "tall_800x1200.png"), 800, 1200, "#AA6644")
    make_image(os.path.join(source_dir, "exact_1920x1080.bmp"), 1920, 1080, "#446622")
    with open(os.path.join(source_dir, "readme.txt"), "w", encoding="utf-8") as f:
        f.write("not an image")

    target_w, target_h = get_target_size()
    print(f"target size = {target_w}x{target_h}")

    manager = WallpaperManager()

    def do_import():
        return manager.import_files([source_dir])

    summary = check("批量导入图片（含文件夹递归/忽略非图片）", do_import)
    if summary:
        assert len(summary["imported"]) == 3, summary
        assert summary["ignored"] >= 1, summary

    def verify_files():
        files = sorted(
            f for f in os.listdir(get_style_dir()) if f.lower().endswith(".jpg")
        )
        assert files == ["bg_001.jpg", "bg_002.jpg", "bg_003.jpg"], files
        for name in files:
            reader = QImageReader(os.path.join(get_style_dir(), name))
            size = reader.size()
            assert (size.width(), size.height()) == (target_w, target_h), (
                name, size.width(), size.height()
            )
        assert os.path.exists(os.path.join(get_style_dir(), "style.json"))
        assert os.path.exists(os.path.join(get_style_dir(), "wallpapers.json"))
        return files

    files = check("输出统一为目标分辨率 + JPEG + style.json", verify_files)

    def verify_duplicate():
        again = manager.import_files([os.path.join(source_dir, "wide_4000x3000.jpg")])
        assert len(again["imported"]) == 0, again
        assert len(again["duplicates"]) == 1, again
        return True

    check("重复图片去重", verify_duplicate)

    def verify_engine():
        engine = WallpaperEngine()
        engine.styles_config = engine._load_all_styles()
        assert "custom" in engine.styles_config, list(engine.styles_config)
        assert len(engine.styles_config["custom"]["image_files"]) == 3
        return engine.styles_config["custom"]

    style_config = check("壁纸引擎识别 AppData custom 风格", verify_engine)

    def verify_list_order():
        items = manager.list_wallpapers()
        assert [i["file"] for i in items] == ["bg_001.jpg", "bg_002.jpg", "bg_003.jpg"]
        assert manager.has_wallpapers()
        return items

    check("清单按文件名排序（轮播顺序）", verify_list_order)

    def verify_delete():
        removed = manager.delete_wallpapers(["bg_002.jpg"])
        assert removed == 1, removed
        items = manager.list_wallpapers()
        assert [i["file"] for i in items] == ["bg_001.jpg", "bg_003.jpg"]
        assert not os.path.exists(os.path.join(get_style_dir(), "bg_002.jpg"))
        return True

    check("删除单张并同步清单", verify_delete)

    def verify_font_scale():
        assert compute_font_point_size(400, 1, 1600) == 400
        assert compute_font_point_size(400, 1, 1080) == 270
        assert compute_font_point_size(400, 1, 720) == 180
        assert compute_font_point_size(400, 2, 1600) == 360
        assert compute_font_point_size(400, 2, 1080) == 243
        return True

    check("字号按背景高度等比换算", verify_font_scale)

    def verify_render():
        engine = WallpaperEngine()
        engine.styles_config = engine._load_all_styles()
        assert "custom" in engine.styles_config
        config = dict(engine.styles_config["custom"])
        background = os.path.join(_TMP, "bg_1080.jpg")
        make_image(background, 1920, 1080, "#123456")
        output = os.path.join(_TMP, "render_1080.png")
        ok = engine._render_text_on_image(background, "数学\n下节 语文", config, output)
        assert ok, "render failed"
        reader = QImageReader(output)
        size = reader.size()
        assert (size.width(), size.height()) == (1920, 1080)
        return True

    check("文字渲染在 1080p 背景上不报错", verify_render)

    def verify_windows():
        from ui.settings import SettingsWindow
        from ui.wallpaper_import_window import WallpaperImportWindow

        dummy = QMainWindow()
        dummy._close_app = lambda: None
        settings = SettingsWindow(dummy, None)
        assert settings.parent() is None
        assert settings.isModal() is False
        assert int(settings.windowModality()) == int(Qt.NonModal)

        wallpaper = WallpaperImportWindow(None)
        assert wallpaper.parent() is None
        assert wallpaper.isModal() is False
        assert int(wallpaper.windowModality()) == int(Qt.NonModal)
        assert wallpaper.list_widget.count() == 2

        from ui.window_registry import open_tool_window
        first = open_tool_window("test-key", lambda: wallpaper)
        second = open_tool_window("test-key", lambda: None)
        assert first is second

        from ui.settings import open_settings_window
        s1 = open_settings_window(dummy)
        s2 = open_settings_window(dummy)
        assert s1 is s2
        assert s1.parent() is None and s1.isModal() is False
        s1.close()

        from ui.theme_preferences_window import ThemePreferencesWindow
        theme = ThemePreferencesWindow(parent=None, main_window=dummy)
        assert theme.parent() is None and theme.isModal() is False
        theme.close()

        wallpaper.close()
        settings.close()
        return True

    check("设置/壁纸窗口独立、非模态、同 key 复用", verify_windows)

    print()
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    sys.exit(code)
