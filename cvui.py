"""PingPlot 的小型 UI 构件与样式常量（Qt 依赖，但不依赖主窗口）。

阶段 D 拆分第五刀的一部分：对话框和画布都要用的几样东西集中在这里——
线型表与 Qt 画笔映射、网格/刻度选项、统一的"确定/取消"按钮盒、预设色板。
curveview.py 以原名 import 回来，cv._ok_cancel / cv.LINE_STYLES 等引用不变。

主题色在这里也留一份全局名（和 curveview 同样的写法），靠 cvtheme 的
刷新回调在切主题时同步，避免"复制出去的那份永远停在浅色"。
"""
from __future__ import annotations

import math
import os
from functools import lru_cache

import cvqt  # noqa: F401  (Win7 兼容：须在 pyqtgraph 之前)
import pyqtgraph as pg
import cvinput
import cvtheme
import cvi18n as i18n
from PySide6.QtCore import QFileInfo, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QIcon, QImage, QPainter, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QDialogButtonBox,
                               QFileIconProvider, QWidget)

# SVG 矢量导出依赖 QtSvg；万一环境缺模块，栅格导出不受影响，只是少一个格式。
try:
    from PySide6.QtSvg import QSvgGenerator
    HAVE_SVG = True
except ImportError:            # pragma: no cover
    QSvgGenerator = None       # type: ignore[assignment]
    HAVE_SVG = False

# ---------------------------------------------------------------- 主题色（会刷新）
# 显式逐个赋值而不是 globals().update()：linter 才看得见这些名字。
_TOK = cvtheme.current_tokens()
FG = _TOK["FG"]
FG_MUTED = _TOK["FG_MUTED"]
FG_FAINT = _TOK["FG_FAINT"]
PLOT_BG = _TOK["PLOT_BG"]
PLOT_FG = _TOK["PLOT_FG"]
ACCENT = _TOK["ACCENT"]
BORDER = _TOK["BORDER"]
PANEL_BG = _TOK["PANEL_BG"]
SEL_BG = _TOK["SEL_BG"]
PALETTE: list[str] = _TOK["PALETTE"]
_TOKEN_KEYS = ("FG", "FG_MUTED", "FG_FAINT", "PLOT_BG", "PLOT_FG",
               "ACCENT", "BORDER", "PANEL_BG", "SEL_BG")


cvtheme.watch_tokens(globals(), _TOKEN_KEYS, palette=True)

# 曲线线型（显示名, 内部名）与 Qt 画笔的映射
# (词表 key, 内部值)：内部值是 Qt 线型的分派键，写进工程文件、永不翻译。
LINE_STYLES = (
    ("ls.solid", "solid"),
    ("ls.dash", "dash"),
    ("ls.dot", "dot"),
    ("ls.dashdot", "dashdot"),
    ("ls.dashdotdot", "dashdotdot"),
)
_LS2QT = {
    "solid": Qt.SolidLine, "dash": Qt.DashLine, "dot": Qt.DotLine,
    "dashdot": Qt.DashDotLine, "dashdotdot": Qt.DashDotDotLine,
}


def _ok_cancel(parent, ok_key: str = "btn.ok") -> QDialogButtonBox:
    """统一的"确定/取消"按钮盒（17 处对话框共用一套文案）。

    参数是稳定 key 而不是字面文案：文本绑在按钮自己身上，切语言时跟着变。
    要换"确定"字样的调用点传 ``"btn.apply"`` / ``"btn.load"`` 之类，
    不再往这里塞中文字符串——塞了就等于绕开新机制、回到按内容匹配的老路。
    """
    cvinput.install()                 # 数字输入框整值复制/粘贴（幂等）
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent)
    i18n.set_text(box.button(QDialogButtonBox.Ok), ok_key)
    i18n.set_text(box.button(QDialogButtonBox.Cancel), "btn.cancel")
    return box

def _preset_colors() -> tuple[str, ...]:
    """预设色板：当前主题的调色板 + 前景/灰阶/底色（切主题后跟着变）。"""
    return tuple(PALETTE) + (PLOT_FG, FG_MUTED, FG_FAINT, PLOT_BG)

# (词表 key, 内部值)：显示名由 key 决定，内部值写进工程文件、永不翻译。
GRID_CHOICES = (
    ("choice.none", "none"),
    ("grid.major", "major"),
    ("grid.both", "both"),
)

TICK_CHOICES = (
    ("choice.none", "none"),
    ("tick.major", "major"),
    ("tick.both", "both"),
)


# ---------------------------------------------------------------- 通用绘制小件
def _activate_tree(w: QWidget) -> None:
    """自顶向下把布局强制跑一遍。"""
    lay = w.layout()
    if lay is not None:
        lay.activate()
    for child in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
        if child.layout() is not None:
            _activate_tree(child)


def _edge_is_clean(img: QImage) -> bool:
    """导出图最外圈应当只剩我们填的白底；不是就说明内容溢出、被裁掉了。"""
    bg = QColor(PLOT_BG).rgb()
    last_x, last_y = img.width() - 1, img.height() - 1
    for x in range(img.width()):
        if img.pixel(x, 0) != bg or img.pixel(x, last_y) != bg:
            return False
    for y in range(img.height()):
        if img.pixel(0, y) != bg or img.pixel(last_x, y) != bg:
            return False
    return True


def _draw_glyph(p: QPainter, kind: str) -> None:
    """在 16×16 的坐标系里画图标线条（调用方已经 scale 好了）。"""
    if kind == "up":
        p.drawLine(QPointF(8.0, 12.6), QPointF(8.0, 4.0))
        p.drawLine(QPointF(4.2, 7.8), QPointF(8.0, 4.0))
        p.drawLine(QPointF(11.8, 7.8), QPointF(8.0, 4.0))
    elif kind == "folder":
        p.drawRoundedRect(QRectF(2.0, 5.2, 12.0, 8.0), 1.6, 1.6)
        p.drawLine(QPointF(2.0, 5.6), QPointF(2.0, 4.2))
        p.drawLine(QPointF(2.0, 4.2), QPointF(5.4, 4.2))
        p.drawLine(QPointF(5.4, 4.2), QPointF(7.0, 5.6))
    elif kind == "filter":                  # 漏斗：筛选
        p.drawLine(QPointF(2.8, 3.6), QPointF(13.2, 3.6))
        p.drawLine(QPointF(13.2, 3.6), QPointF(9.4, 8.4))
        p.drawLine(QPointF(2.8, 3.6), QPointF(6.6, 8.4))
        p.drawLine(QPointF(6.6, 8.4), QPointF(6.6, 13.2))
        p.drawLine(QPointF(9.4, 12.0), QPointF(9.4, 8.4))
        p.drawLine(QPointF(6.6, 13.2), QPointF(9.4, 12.0))
    elif kind == "spectrum":                # 正弦：频谱
        pts = [QPointF(2.4 + i * 0.55, 8.0 - 3.3 * math.sin(i * 0.9))
               for i in range(21)]
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
    elif kind == "copy":                    # 两张叠起来的纸：复制
        p.drawRoundedRect(QRectF(5.4, 2.6, 8.0, 8.8), 1.4, 1.4)
        p.drawRoundedRect(QRectF(2.6, 5.4, 8.0, 8.8), 1.4, 1.4)
    elif kind == "trash":                   # 垃圾桶：清空
        p.drawLine(QPointF(3.0, 4.4), QPointF(13.0, 4.4))
        p.drawLine(QPointF(6.2, 4.4), QPointF(6.2, 2.9))
        p.drawLine(QPointF(6.2, 2.9), QPointF(9.8, 2.9))
        p.drawLine(QPointF(9.8, 2.9), QPointF(9.8, 4.4))
        p.drawRoundedRect(QRectF(4.2, 4.8, 7.6, 8.4), 1.2, 1.2)
        p.drawLine(QPointF(6.4, 6.8), QPointF(6.4, 11.2))
        p.drawLine(QPointF(9.6, 6.8), QPointF(9.6, 11.2))
    elif kind == "fit":                     # 四角括号：自动缩放/铺满
        for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            cx = 8.0 + sx * 5.6
            cy = 8.0 + sy * 5.6
            p.drawLine(QPointF(cx, cy), QPointF(cx - sx * 3.2, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy - sy * 3.2))
    elif kind == "grid":                    # 田字格：调整每行/每列格数
        p.drawRoundedRect(QRectF(2.6, 2.6, 10.8, 10.8), 1.2, 1.2)
        p.drawLine(QPointF(8.0, 2.6), QPointF(8.0, 13.4))
        p.drawLine(QPointF(2.6, 8.0), QPointF(13.4, 8.0))
    elif kind == "cursor":                  # 竖线 + 读数小框：游标显示效果
        p.drawLine(QPointF(4.6, 2.6), QPointF(4.6, 13.4))
        p.drawRoundedRect(QRectF(7.0, 4.4, 6.8, 5.2), 1.0, 1.0)
    elif kind == "bookmark":                # 书签：上宽下尖
        p.drawLine(QPointF(4.4, 2.6), QPointF(11.6, 2.6))
        p.drawLine(QPointF(4.4, 2.6), QPointF(4.4, 13.4))
        p.drawLine(QPointF(11.6, 2.6), QPointF(11.6, 13.4))
        p.drawLine(QPointF(4.4, 13.4), QPointF(8.0, 10.2))
        p.drawLine(QPointF(11.6, 13.4), QPointF(8.0, 10.2))
    elif kind == "pin":                     # 竖线 + 圆点：时间点标记
        p.drawLine(QPointF(8.0, 5.4), QPointF(8.0, 13.4))
        p.drawEllipse(QPointF(8.0, 4.6), 2.2, 2.2)
    elif kind == "data":                    # 数据文件：一张小表
        p.drawRoundedRect(QRectF(2.2, 3.4, 11.6, 9.2), 1.5, 1.5)
        p.drawLine(QPointF(2.2, 6.6), QPointF(13.8, 6.6))
        p.drawLine(QPointF(6.4, 6.6), QPointF(6.4, 12.6))
    elif kind == "project":                 # 绘图工程 json：一对花括号
        p.drawRoundedRect(QRectF(2.0, 3.0, 12.0, 10.0), 1.6, 1.6)
        p.drawLine(QPointF(6.6, 4.6), QPointF(5.0, 4.6))
        p.drawLine(QPointF(5.0, 4.6), QPointF(5.0, 6.6))
        p.drawLine(QPointF(3.8, 6.6), QPointF(5.0, 6.6))
        p.drawLine(QPointF(3.8, 9.4), QPointF(5.0, 9.4))
        p.drawLine(QPointF(5.0, 9.4), QPointF(5.0, 11.4))
        p.drawLine(QPointF(6.6, 11.4), QPointF(5.0, 11.4))
        p.drawLine(QPointF(9.4, 4.6), QPointF(11.0, 4.6))
        p.drawLine(QPointF(11.0, 4.6), QPointF(11.0, 6.6))
        p.drawLine(QPointF(12.2, 6.6), QPointF(11.0, 6.6))
        p.drawLine(QPointF(12.2, 9.4), QPointF(11.0, 9.4))
        p.drawLine(QPointF(11.0, 9.4), QPointF(11.0, 11.4))
        p.drawLine(QPointF(9.4, 11.4), QPointF(11.0, 11.4))
    else:                                   # 其它文件：一张带字行的纸
        p.drawRoundedRect(QRectF(3.4, 2.4, 9.2, 11.2), 1.5, 1.5)
        for y in (5.9, 8.0, 10.1):
            p.drawLine(QPointF(5.6, y), QPointF(10.4, y))


APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _app_icon_pixmap(px: int) -> QPixmap:
    """按像素尺寸绘制应用图标：深蓝圆角底 + 白色坐标轴 + 一条青蓝曲线。

    窗口图标与 exe/快捷方式图标共用这一份绘制逻辑——打包用的 .ico 由
    tools/make_icon.py 调本函数逐尺寸渲染后合成，保证两处完全一致。
    """
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(px / 64.0, px / 64.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1f4e79"))
        p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
        pen = QPen(QColor("#ffffff"), 3.2)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        # 坐标轴
        p.drawLine(QPointF(15, 46), QPointF(49, 46))
        p.drawLine(QPointF(15, 46), QPointF(15, 16))
        # 曲线
        curve = QPen(QColor("#7fd4ff"), 3.6)
        curve.setCapStyle(Qt.RoundCap)
        p.setPen(curve)
        pts = []
        for i in range(25):
            t = i / 24.0
            x = 15 + 34 * t
            y = 40 - 16 * t - 7 * math.sin(t * 6.28)
            pts.append(QPointF(x, y))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#7fd4ff"))
        p.drawEllipse(pts[-1], 2.6, 2.6)
    finally:
        p.end()
    return pm


def _app_icon() -> QIcon:
    """应用图标（多尺寸 QIcon，供窗口/任务栏使用）。"""
    icon = QIcon()
    for px in APP_ICON_SIZES:
        icon.addPixmap(_app_icon_pixmap(px))
    return icon


@lru_cache(maxsize=256)
def _alpha_brush(color: str, alpha: int) -> QBrush:
    """把某个主题色做成半透明填充（图内读数框、图例底）。

    按 (颜色, 透明度) 缓存：游标每移动一次都要用，QBrush 本身不可变，
    反复新建纯属浪费（pyqtgraph 的符号位图缓存也会因此失效）。
    """
    col = QColor(color)
    col.setAlpha(int(alpha))
    return pg.mkBrush(col)


def _label_brush(alpha: int = 245) -> QBrush:
    """图内文字块的底：跟随画布色，暗色主题自动变成半透明深底。"""
    return _alpha_brush(PLOT_BG, alpha)


def _sel_brush(alpha: int = 245) -> QBrush:
    """选中态文字块的底（时间点标签被选中时）。"""
    return _alpha_brush(SEL_BG, alpha)


def _luma(color: str) -> float:
    """0~1 的相对亮度（sRGB 加权），判断"这个色在底上还能不能看清"。"""
    col = QColor(color)
    if not col.isValid():
        return 0.5
    return (0.2126 * col.redF() + 0.7152 * col.greenF()
            + 0.0722 * col.blueF())


def _readable_ink(color: str) -> str:
    """在画布底色上读不清的颜色（暗色主题下的近黑标注等）换成前景色。"""
    try:
        if abs(_luma(color) - _luma(PLOT_BG)) < 0.22:
            return PLOT_FG
    except (TypeError, ValueError):
        return PLOT_FG
    return color


def _glyph_icon(kind: str, size: int = 16, color: str | None = None) -> QIcon:
    """自绘的小图标：文件夹 / 表格 / 纸张 / 向上箭头。

    color 默认取当前主题的 FG_MUTED —— 不能写成默认参数 FG_MUTED，那样会在
    导入时就把浅色主题的颜色定死，切到暗色后图标几乎看不见。
    """
    color = color or FG_MUTED
    key = (str(kind), int(size), str(color))
    hit = _GLYPH_CACHE.get(key)
    if hit is not None:
        return hit
    icon = QIcon()
    for px in (size, size * 2, size * 3):
        pm = QPixmap(px, px)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(px / float(size), px / float(size))
            pen = QPen(QColor(color), 1.3)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            _draw_glyph(p, kind)
        finally:
            p.end()
        icon.addPixmap(pm)
    if len(_GLYPH_CACHE) > 96:        # 主题/尺寸组合不会多，兜个底
        _GLYPH_CACHE.clear()
    _GLYPH_CACHE[key] = icon
    return icon


# 同一 (形状, 尺寸, 颜色) 只画一次：列目录时几百个文件各要一个图标，
# 每画一个都是三张 QPixmap，不缓存的话翻目录和换主题都会明显发顿。
_GLYPH_CACHE: dict[tuple[str, int, str], QIcon] = {}

# 文件区按文件类型显示系统图标：QFileIconProvider 按扩展名返回操作系统
# 关联的真实图标（表格 / 文本 / 压缩包 / 图片…）。按扩展名缓存，避免翻目录时
# 反复查系统。无头/无主题环境（如自测 offscreen）系统图标为空，回退到自绘 glyph。
_FILE_ICON_PROVIDER: QFileIconProvider | None = None
_FILE_ICON_CACHE: dict[tuple[str, int, str], QIcon] = {}


def _file_icon(path: str, fallback_kind: str = "data", size: int = 16,
               color: str | None = None) -> QIcon:
    """文件/文件夹的系统关联图标；系统给不出时回退到自绘图标。

    path 用真实路径（带扩展名），系统据此选图标；缓存按扩展名（小写）、尺寸与
    回退色，同类型文件共享一张。文件夹传实际目录路径即可拿到系统文件夹图标。
    回退色进 key 是为了切主题后 glyph 能按新前景色重画（系统图标不受影响）。
    """
    global _FILE_ICON_PROVIDER
    ext = os.path.splitext(path)[1].lower() or "<none>"
    key = (ext, int(size), str(color))
    hit = _FILE_ICON_CACHE.get(key)
    if hit is not None:
        return hit
    if _FILE_ICON_PROVIDER is None:
        _FILE_ICON_PROVIDER = QFileIconProvider()
    icon = _FILE_ICON_PROVIDER.icon(QFileInfo(path))
    if icon.isNull():
        icon = _glyph_icon(fallback_kind, size, color)
    if len(_FILE_ICON_CACHE) > 256:     # 扩展名种类有限，兜底防无限增长
        _FILE_ICON_CACHE.clear()
    _FILE_ICON_CACHE[key] = icon
    return icon


# 坐标轴长线画在 ViewBox 边界外几个像素（pyqtgraph 的固定约定），方框跟着外移
BOX_OUT = 1.0


# 独立 Y 轴曲线映射进左轴时，上下各留的余量（占左轴范围的比例）。给 0 会让
# 峰谷正好压在绘图区上下边界上，看着像被裁掉了。
INDEP_INSET = 0.04


# ---------------------------------------------------------------- 布局常量
# 子图布局上限
MAX_ROWS = 8
MAX_COLS = 8
# 新窗口 / 新建绘图区的默认布局：2×2。新建的单图用途（放大看、频谱等）
# 会在调用处显式传 1×1，不受这里影响。
DEFAULT_ROWS = 2
DEFAULT_COLS = 2

# 联动固定为"横轴同步"
LINK_MODE_X = 1



def _restyle_glyph_buttons(root: QWidget, color: str) -> None:
    """把 root 下所有自绘小图标的按钮按新前景色重画。

    图标是 QPainter 画的位图，颜色在 setIcon 那一刻就固定了：浅色主题的近黑
    箭头换到暗色主题上等于消失了，必须重画一遍。
    """
    # QToolButton 不是 QPushButton 的子类（只到 QAbstractButton），而工具条
    # 里带下拉菜单的图标按钮都是 QToolButton——按基类遍历才能一起换色。
    for btn in root.findChildren(QAbstractButton):
        kind = btn.property("glyphKind")
        if not kind:
            continue
        size = btn.iconSize().width() or 16
        btn.setIcon(_glyph_icon(str(kind), size, color))
