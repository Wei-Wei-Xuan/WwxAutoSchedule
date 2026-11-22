import sys
import os
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QPushButton, QLabel, QSizePolicy)
from PyQt5.QtGui import (QPainter, QColor, QFont, QFontDatabase, QPen, QBrush,
                         QPixmap, QLinearGradient)
from PyQt5.QtCore import Qt, QRectF
import ctypes

# ============================================================
# 1. 配置区域（瘦金体字体路径，留空则自动使用系统楷体）
# ============================================================
FONT_TTF_PATH = "myfont.ttf"  # 例如: r"D:\fonts\ShouJinTi.ttf"

# ============================================================
# 2. 8种专为冷色赛博背景设计的瘦金体配色方案
#    (背景色模拟冷色赛博氛围，文字配色兼顾明显与融合)
# ============================================================
STYLES = [
    {
        "name": "1. 极光白霜",
        "desc": "纯白文字 + 青色发光外晕，与蓝紫背景自然融合",
        "text_color": "#FFFFFF",
        "glow_color": "#00F5FF",
        "glow_width": 20,
        "border_color": "#00F5FF",
        "border_width": 2,
        "bg_color": "#0a0a1a",  # 深邃黑蓝
        "size": 220,
        "weight": QFont.Bold
    },
    {
        "name": "2. 液态金属",
        "desc": "银灰渐变 + 极细青边，冷艳且清晰",
        "text_color": None,  # 使用渐变
        "gradient": ["#E0E0E0", "#A0A0A0"],
        "glow_color": "#0066FF",
        "glow_width": 15,
        "border_color": "#00CCFF",
        "border_width": 1,
        "bg_color": "#111122",
        "size": 200,
        "weight": QFont.Bold
    },
    {
        "name": "3. 霓虹粉紫",
        "desc": "洋红填充 + 青色外发光的经典赛博双色，绝对主角",
        "text_color": "#FF00FF",
        "glow_color": "#00F5FF",
        "glow_width": 25,
        "border_color": "#FFFFFF",
        "border_width": 1,
        "bg_color": "#0a0a1a",
        "size": 220,
        "weight": QFont.Black
    },
    {
        "name": "4. 暗夜鎏金",
        "desc": "暖金色在冷色背景上瞬间聚焦，高级奢华感",
        "text_color": "#FFD700",
        "glow_color": "#FF8C00",
        "glow_width": 18,
        "border_color": "#B8860B",
        "border_width": 3,
        "bg_color": "#1a1a2e",
        "size": 210,
        "weight": QFont.Bold
    },
    {
        "name": "5. 青蓝交融",
        "desc": "与背景同色系但高亮度，极度和谐又清晰可辨",
        "text_color": None,
        "gradient": ["#00F5FF", "#0088FF"],
        "glow_color": "#00F5FF",
        "glow_width": 20,
        "border_color": "#FFFFFF",
        "border_width": 1,
        "bg_color": "#050510",
        "size": 210,
        "weight": QFont.Bold
    },
    {
        "name": "6. 警示橙红",
        "desc": "冷色背景上最醒目的警示色，充满张力",
        "text_color": "#FF4500",
        "glow_color": "#FF0000",
        "glow_width": 15,
        "border_color": "#FFD700",
        "border_width": 2,
        "bg_color": "#0d0d1a",
        "size": 200,
        "weight": QFont.Black
    },
    {
        "name": "7. 祖母绿光",
        "desc": "幽绿在赛博都市中自带神秘氛围，与粉紫背景互补",
        "text_color": "#00FF7F",
        "glow_color": "#008000",
        "glow_width": 22,
        "border_color": "#00FF7F",
        "border_width": 2,
        "bg_color": "#120a1a",  # 深紫黑
        "size": 210,
        "weight": QFont.Bold
    },
    {
        "name": "8. 极简灰白",
        "desc": "去掉所有花哨特效，只用纯白+细灰边，最高级留白",
        "text_color": "#F0F0F0",
        "glow_color": None,
        "glow_width": 0,
        "border_color": "#4A4A4A",
        "border_width": 1,
        "bg_color": "#1a1a1a",
        "size": 200,
        "weight": QFont.Normal
    }
]

# ============================================================
# 3. 核心引擎：渲染壁纸并设置为桌面
# ============================================================
class WallpaperEngine:
    def __init__(self):
        self.cache_dir = os.path.join(os.environ['LOCALAPPDATA'], 'WwxWallpaper')
        os.makedirs(self.cache_dir, exist_ok=True)
        self.cache_path = os.path.join(self.cache_dir, 'current_wallpaper.png')
        self.font_family = self._load_font()

    def _load_font(self):
        """加载瘦金体TTF或回退到楷体"""
        if FONT_TTF_PATH and os.path.exists(FONT_TTF_PATH):
            font_id = QFontDatabase.addApplicationFont(FONT_TTF_PATH)
            if font_id != -1:
                families = QFontDatabase.applicationFontFamilies(font_id)
                if families:
                    print(f"✅ 加载瘦金体TTF: {families[0]}")
                    return families[0]
        # 回退
        db = QFontDatabase()
        for cand in ["STKaiti", "KaiTi", "SimSun", "Microsoft YaHei"]:
            if cand in db.families():
                print(f"✅ 使用系统字体: {cand}")
                return cand
        return "Arial"

    def apply_style(self, style_index, text="语文"):
        """根据样式索引生成壁纸并设为桌面"""
        style = STYLES[style_index]
        width, height = 1920, 1080

        # ---- 3.1 创建画布 ----
        pixmap = QPixmap(width, height)
        pixmap.fill(QColor(style["bg_color"]))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        # ---- 3.2 构建字体 ----
        font = QFont(self.font_family, style["size"], style["weight"])
        painter.setFont(font)

        # 计算居中
        metrics = painter.fontMetrics()
        text_rect = metrics.boundingRect(text)
        x = (width - text_rect.width()) / 2
        y = (height - text_rect.height()) / 2 + metrics.ascent()

        # ---- 3.3 外发光（多次偏移绘制半透明文字） ----
        if style["glow_color"] and style["glow_width"] > 0:
            glow_color = QColor(style["glow_color"])
            glow_color.setAlpha(80)
            painter.setPen(QPen(glow_color, style["glow_width"],
                                Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            # 用绘制文字实现发光（QPainter.drawText不支持strokePath的圆角，这里用drawText+偏移模拟）
            for i in range(1, 6):
                offset = i * 2
                painter.setPen(QPen(QColor(style["glow_color"]), 30 - i * 4,
                                    Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawText(QRectF(x + offset, y - metrics.ascent() + offset,
                                        text_rect.width(), text_rect.height()),
                                 Qt.AlignLeft | Qt.AlignTop, text)

        # ---- 3.4 文字填充 ----
        if style.get("gradient"):
            grad = QLinearGradient(0, height*0.3, 0, height*0.7)
            grad.setColorAt(0, QColor(style["gradient"][0]))
            grad.setColorAt(1, QColor(style["gradient"][1]))
            painter.setBrush(QBrush(grad))
            painter.setPen(QPen(QBrush(grad), 1))
        else:
            painter.setBrush(QBrush(QColor(style["text_color"])))
            painter.setPen(QPen(QColor(style["text_color"]), 1))

        # 画主文字（无边框先画一次）
        painter.drawText(QRectF(x, y - metrics.ascent(), text_rect.width(), text_rect.height()),
                         Qt.AlignLeft | Qt.AlignTop, text)

        # ---- 3.5 描边 ----
        if style["border_width"] > 0:
            pen = QPen(QColor(style["border_color"]), style["border_width"])
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)  # 只描边不填充
            painter.drawText(QRectF(x, y - metrics.ascent(), text_rect.width(), text_rect.height()),
                             Qt.AlignLeft | Qt.AlignTop, text)

        painter.end()

        # ---- 3.6 保存并设为壁纸 ----
        pixmap.save(self.cache_path, "PNG")
        SPI_SETDESKWALLPAPER = 20
        ctypes.windll.user32.SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, self.cache_path, 3)
        print(f"✅ 壁纸已更新: {self.cache_path} | 样式: {style['name']}")
        return self.cache_path

# ============================================================
# 4. PyQt5 预览窗口
# ============================================================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("瘦金体 · 赛博配色调试 (点击即换桌面壁纸)")
        self.setGeometry(150, 150, 900, 650)

        self.engine = WallpaperEngine()
        self.current_idx = 0

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)

        # ---- 4.1 预览标签（显示当前壁纸缩略图） ----
        self.preview_label = QLabel()
        self.preview_label.setMinimumHeight(400)
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setStyleSheet("border: 2px solid #00F5FF; background: #000000;")
        self.preview_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.preview_label)

        # ---- 4.2 信息栏 ----
        self.info_label = QLabel()
        self.info_label.setAlignment(Qt.AlignCenter)
        self.info_label.setStyleSheet(
            "font-size: 16px; padding: 12px; background: #1a1a2e; color: #00F5FF; border-radius: 8px;"
        )
        layout.addWidget(self.info_label)

        # ---- 4.3 按钮 ----
        btn_layout = QHBoxLayout()
        btn_prev = QPushButton("◀ 上一个")
        btn_prev.setStyleSheet("font-size: 16px; padding: 12px; background: #2c3e50; color: white; border-radius: 8px;")
        btn_prev.clicked.connect(self.prev_style)
        btn_layout.addWidget(btn_prev)

        btn_next = QPushButton("▶ 下一个 (立即设为壁纸)")
        btn_next.setStyleSheet("font-size: 16px; padding: 12px; background: #3498db; color: white; border-radius: 8px; font-weight: bold;")
        btn_next.clicked.connect(self.next_style)
        btn_layout.addWidget(btn_next)

        layout.addLayout(btn_layout)

        # 初始化渲染
        self.apply_current_style()

    def apply_current_style(self):
        """渲染当前样式并更新预览和桌面"""
        style = STYLES[self.current_idx]
        # 生成壁纸
        self.engine.apply_style(self.current_idx, text="语文")

        # 更新预览缩略图
        pixmap = QPixmap(self.engine.cache_path)
        if not pixmap.isNull():
            scaled = pixmap.scaled(self.preview_label.width(), self.preview_label.height(),
                                   Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.preview_label.setPixmap(scaled)

        # 更新信息
        total = len(STYLES)
        self.info_label.setText(
            f"【{style['name']}】{style['desc']}  "
            f"| 大小:{style['size']}  | 描边:{style['border_color']}({style['border_width']}px)  "
            f"| 发光:{style['glow_color'] if style['glow_color'] else '无'}  "
            f" ({self.current_idx+1}/{total})"
        )

    def next_style(self):
        self.current_idx = (self.current_idx + 1) % len(STYLES)
        self.apply_current_style()

    def prev_style(self):
        self.current_idx = (self.current_idx - 1) % len(STYLES)
        self.apply_current_style()

    def resizeEvent(self, event):
        # 窗口缩放时刷新预览
        super().resizeEvent(event)
        if hasattr(self, 'preview_label') and hasattr(self, 'engine'):
            if os.path.exists(self.engine.cache_path):
                pixmap = QPixmap(self.engine.cache_path)
                if not pixmap.isNull():
                    scaled = pixmap.scaled(self.preview_label.width(), self.preview_label.height(),
                                           Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    self.preview_label.setPixmap(scaled)

# ============================================================
# 5. 启动
# ============================================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())