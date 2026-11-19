"""PingPlot — 基于 pyqtgraph 的通用曲线查看器（源码文件名沿用 curveview.py）。

单文件应用：读 CSV/文本/Excel → 左栏勾列 → 多子图对比；支持 A/B 游标区间统计、
频谱、3D 折线（自绘正交投影，不依赖 OpenGL）、筛选/真值、工程保存与图片导出。

时间列有三种：日期列、epoch 秒/毫秒、以及"时分秒+毫秒"打包整数（如
55246050 = 05:52:46.050），统一换算成北京时间显示。

    python curveview.py                        # 空窗口
    python curveview.py --csv a.csv            # 自动识别时间列
    python curveview.py --csv a.csv --rows 2 --cols 1
"""

from __future__ import annotations

import argparse
import ast
import time
import itertools
import cvstats
import cvxlsx
import cvprocess
import cvconfig
import cvi18n as i18n
from cvstream import (decode_bytes as _decode_bytes,
                      split_line as _split_line,
                      split_text_rows as _split_text_rows,
                      split_text_rows_ex as _split_text_rows_ex,
                      guess_encoding as _guess_encoding)
import csv as csvmod
import json
import difflib
import keyword
import math
import os
import re
import sys
import unicodedata
import zlib
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pyqtgraph as pg
from pyqtgraph.graphicsItems.LegendItem import ItemSample as _LegendSample
from pyqtgraph.graphicsItems.ScatterPlotItem import drawSymbol as _draw_symbol
from pyqtgraph.icons import invisibleEye as _invisible_eye

# SVG 矢量导出依赖 QtSvg；万一环境缺模块，栅格导出不受影响，只是少一个格式
try:
    from PySide6.QtSvg import QSvgGenerator
    HAVE_SVG = True
except ImportError:            # pragma: no cover
    QSvgGenerator = None       # type: ignore[assignment]
    HAVE_SVG = False
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QMarginsF,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QImage,
    QImageWriter,
    QDrag,
    QKeySequence,
    QPainter,
    QPageSize,
    QPalette,
    QPdfWriter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsItem,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

import cvtheme
from cvmodel import Annotation, PlotStyle

# 主题 token 逐个绑成本模块的全局名：绘制代码直接写 PLOT_BG / DIM_LINE。
# 切主题时 apply_theme() 用 globals().update() 覆盖这些名字，**之后新建**的图元
# 就自动用新颜色；已经画出来的旧图元由各画布的 refresh_theme() 重设。
# （显式逐个赋值而不是 globals().update() 了事：这样 linter 能看见这些名字，
#  否则全文件几十处引用都会被报成未定义。）
_T = cvtheme.tokens(cvtheme.DEFAULT_THEME)
THEME_NAME = _T["THEME_NAME"]
THEME_DARK = _T["THEME_DARK"]
UI_BG = _T["UI_BG"]
PANEL_BG = _T["PANEL_BG"]
BORDER = _T["BORDER"]
FG = _T["FG"]
FG_MUTED = _T["FG_MUTED"]
FG_FAINT = _T["FG_FAINT"]
PLOT_BG = _T["PLOT_BG"]
PLOT_FG = _T["PLOT_FG"]
GRID = _T["GRID"]
CURSOR = _T["CURSOR"]
ACCENT = _T["ACCENT"]
HOVER_BG = _T["HOVER_BG"]
PRESS_BG = _T["PRESS_BG"]
SEL_BG = _T["SEL_BG"]
SEL_FG = _T["SEL_FG"]
SEL_TEXT = _T["SEL_TEXT"]
SEL_INK = _T["SEL_INK"]
ALT_ROW = _T["ALT_ROW"]
HEADER_BG = _T["HEADER_BG"]
HEADER_LINE = _T["HEADER_LINE"]
HOVER_BORDER = _T["HOVER_BORDER"]
FOCUS_BORDER = _T["FOCUS_BORDER"]
DISABLED_BG = _T["DISABLED_BG"]
DISABLED_BORDER = _T["DISABLED_BORDER"]
DIM_LINE = _T["DIM_LINE"]
ANN_BORDER = _T["ANN_BORDER"]
MARKER_OUTLINE = _T["MARKER_OUTLINE"]
AXIS_CHIP_BG = _T["AXIS_CHIP_BG"]
AXIS_CHIP_FG = _T["AXIS_CHIP_FG"]
LEGEND_BG = _T["LEGEND_BG"]
LEGEND_ALPHA = _T["LEGEND_ALPHA"]
EVENT_COLOR = _T["EVENT_COLOR"]
AB_A = _T["AB_A"]
AB_B = _T["AB_B"]
PALETTE: list[str] = _T["PALETTE"]
QSS = cvtheme.qss(cvtheme.DEFAULT_THEME)
del _T

# ---------------------------------------------------------------- 版本与标识
# 全工程唯一的版本来源：exe 文件属性、安装包、窗口标题、便携包命名都从这里取。
# 发版只改 APP_VERSION 这一处，两个打包脚本会自动读取。
APP_NAME = "PingPlot"
APP_VERSION = "1.2.16"     # 1.2.16：修排查报告确定性bug——M1译文碰撞往返错乱(词典消歧)、M4保护集合只增不减(重建)、M5移除组真值/独立轴残留(清理)；#2#3两处np.unique全排序；CI lint全模块+pyproject版本同步+去重_group_state
# 产品名即标题，不挂副标题：这是通用曲线查看器，不限定行业场景。
APP_TITLE = APP_NAME

DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d",
    "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S.%f", "%Y/%m/%d %H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f",
)

# 少于等于这个唯一值的列，视为常量/状态位，默认跳过。
# build_series 用 min/max 等价实现（见该处注释）；改大此值需同步改判断逻辑。
CONST_UNIQUE_MAX = 1

# 子图 X 轴选择器的两个哨兵值
X_AUTO = ""              # 跟随各文件自动识别的时间列
X_INDEX = "\x00index"    # 行号

# 导出图片可选的格式（栅格部分的实际可用性在运行时按 QImageWriter 探测）
EXPORT_FILTERS = (
    ("PNG 图片 (*.png)", "png"),
    ("SVG 矢量图 (*.svg)", "svg"),
    ("PDF 文档 (*.pdf)", "pdf"),
    ("JPEG 图片 (*.jpg *.jpeg)", "jpg"),
    ("BMP 图片 (*.bmp)", "bmp"),
    ("TIFF 图片 (*.tif *.tiff)", "tif"),
    ("WebP 图片 (*.webp)", "webp"),
)
_EXT2FMT = {
    "png": "png", "jpg": "jpg", "jpeg": "jpg", "bmp": "bmp",
    "tif": "tif", "tiff": "tif", "webp": "webp",
    "svg": "svg", "pdf": "pdf",
}

# 关窗提示 / 自动保存 / 崩溃恢复：自测与截图脚本可关掉，避免弹框和残留文件
ASK_BEFORE_CLOSE = True
AUTOSAVE_ENABLED = True
RECOVERY_PROMPT = True


def _remove_recovery() -> None:
    try:
        os.remove(_recovery_path())
    except OSError:
        pass


def _recovery_path() -> str:
    return cvconfig.recovery_path()


# ---------------------------------------------------------------- 界面偏好
def _settings_path() -> str:
    """界面偏好（主题等）存放位置：和崩溃恢复文件同一个目录，不进注册表。"""
    return cvconfig.settings_path()


def load_settings() -> dict:
    """读偏好文件；文件缺失或损坏都当空配置，绝不让它拦住启动。"""
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(**kw) -> None:
    """合并写入偏好文件（只覆盖本次给的键）。"""
    data = load_settings()
    data.update(kw)
    try:
        os.makedirs(os.path.dirname(_settings_path()), exist_ok=True)
        with open(_settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _remap_palette_colors(win, old: list[str], new: list[str]) -> None:
    """把"取自旧调色板"的曲线色按索引换成新主题同位置的色。

    只动调色板成员：用户自己挑的颜色（公司标准色、报告里指定的红）原样保留，
    来回切主题也就不会把颜色越改越偏。暗色主题的调色板整组提亮，正是靠这一步
    让浅色主题下分配的深色曲线在暗底上依然看得清。
    """
    if not old or not new:
        return
    lut = {c.lower(): new[i % len(new)] for i, c in enumerate(old)}

    def conv(color: str) -> str:
        return lut.get(str(color).lower(), color)

    color_of = getattr(win, "_color_of", None)
    if isinstance(color_of, dict):
        for key, val in list(color_of.items()):
            color_of[key] = conv(val)
    for grp in getattr(win, "_groups", []) or []:
        for ser in grp.series:
            ser.color = conv(ser.color)
    for area in win.areas():
        for sp in area.subplots:
            cmap = getattr(sp.canvas, "_color", None)
            if isinstance(cmap, dict):
                for key, val in list(cmap.items()):
                    cmap[key] = conv(val)
            view = sp.view3d
            if view is not None:
                view._curves = [(n, conv(c), pts) for n, c, pts in view._curves]


def apply_theme(name: str, app: QApplication | None = None,
                win: "MainWindow | None" = None) -> str:
    """切换界面主题。

    三步：①把新配色灌进本模块的全局名（之后新建的图元自动用新色）；
    ②换掉整个应用的 QSS 与 pyqtgraph 的全局背景/前景；③让窗口把已经画出来的
    旧图元刷一遍（底色、坐标轴、图例、标注……）。曲线颜色不在其中——那是数据
    的身份，不属于主题，只有"当初从调色板自动分配的"才按索引跟着换一档明度。
    """
    global THEME_NAME, QSS
    old_palette = list(PALETTE)
    THEME_NAME = name if name in cvtheme.THEMES else cvtheme.DEFAULT_THEME
    globals().update(cvtheme.tokens(THEME_NAME))
    QSS = cvtheme.qss(THEME_NAME)
    app = app if app is not None else QApplication.instance()
    if app is not None:
        # 只在还不是 Fusion 时重设：setStyle 会把整棵树重新 polish 一遍，
        # 多子图时一次就是一百多毫秒，而它换不来任何视觉变化。
        if str(app.style().objectName()).lower() != "fusion":
            app.setStyle("Fusion")
        # 样式表只挂在主窗口上。挂到 QApplication 上时 Qt 要重算每个顶层窗口、
        # 每个控件，九个子图时一次要六七百毫秒（哪怕只改一条 QToolTip 规则也
        # 一样贵）；挂在窗口上只要一百来毫秒，而对话框、菜单、下拉列表都以
        # 主窗口为父，照样吃得到这张表。
        if win is not None:
            win.setStyleSheet(QSS)
        # tooltip 是独立顶层窗口，挂在主窗口上的表管不到它，走调色板
        # （setPalette 只要几毫秒，比再来一张应用级样式表便宜两个数量级）。
        _apply_tooltip_palette(app)
    pg.setConfigOption("background", PLOT_BG)
    pg.setConfigOption("foreground", PLOT_FG)
    if win is not None:
        _remap_palette_colors(win, old_palette, PALETTE)
        win.refresh_theme()
    return THEME_NAME


def _apply_tooltip_palette(app: QApplication) -> None:
    """主题色同步到 tooltip：它不吃窗口级样式表，只认调色板。"""
    pal = app.palette()
    pal.setColor(QPalette.ToolTipBase, QColor(PANEL_BG))
    pal.setColor(QPalette.ToolTipText, QColor(FG))
    app.setPalette(pal)


def _restyle_glyph_buttons(root: QWidget, color: str) -> None:
    """把 root 下所有自绘小图标的按钮按新前景色重画。

    图标是 QPainter 画的位图，颜色在 setIcon 那一刻就固定了：浅色主题的近黑
    箭头换到暗色主题上等于消失了，必须重画一遍。
    """
    for btn in root.findChildren(QPushButton):
        kind = btn.property("glyphKind")
        if not kind:
            continue
        size = btn.iconSize().width() or 16
        btn.setIcon(_glyph_icon(str(kind), size, color))


# 子图布局上限
MAX_ROWS = 8
MAX_COLS = 8

# 导出图片时，绘图区小于这个尺寸就没有导出价值（说明窗口/分隔条把画布压没了）
MIN_EXPORT_W = 120
MIN_EXPORT_H = 90

# 坐标轴长线画在 ViewBox 边界外几个像素（pyqtgraph 的固定约定），方框跟着外移
BOX_OUT = 1.0

# 联动固定为"横轴同步"
LINK_MODE_X = 1

# 独立 Y 轴曲线映射进左轴时，上下各留的余量（占左轴范围的比例）。给 0 会让
# 峰谷正好压在绘图区上下边界上，看着像被裁掉了。
INDEP_INSET = 0.04

# 文件列表里"能载入"的扩展名。其余文件照样列出来，只是灰着、双击不载入——
# 目录里一半是说明文档和 log，藏起来反而让人以为文件没了。
DATA_EXTS = (".csv", ".txt", ".tsv", ".dat", ".tab", ".xlsx", ".xlsm")

# 曲线线型（显示名, 内部名）与 Qt 画笔的映射
LINE_STYLES = (
    ("实线", "solid"),
    ("虚线", "dash"),
    ("点线", "dot"),
    ("点划线", "dashdot"),
    ("双点划线", "dashdotdot"),
)
_LS2QT = {
    "solid": Qt.SolidLine, "dash": Qt.DashLine, "dot": Qt.DotLine,
    "dashdot": Qt.DashDotLine, "dashdotdot": Qt.DashDotDotLine,
}

# 数据点标记的形状：键 -> 显示名。以 _open 结尾的是空心版——pyqtgraph 里
# symbol 不变、笔刷给 None 就是空心，所以只是多一个键，不是另一套 symbol。
MARKER_STYLES = (
    ("空心圆", "o_open"),
    ("实心圆", "o"),
    ("方块", "s"),
    ("三角", "t"),
    ("菱形", "d"),
    ("叉", "x"),
    ("十字", "+"),
)
MARK_UNSET = "（自动）"          # 下拉里"交给自动分配"那一项
# 当前可视范围里超过这么多采样点，标记就画不成"点"、只会连成一条粗带，
# 索性直接不显示（见 open_style_dialog）。只数**当前横轴窗口里**的点，
# 不数全量数据——十万行的曲线缩到一小段，照样只有几百个点。
# 3000 ≈ "一格 800~1200px 宽时曲线比像素还密"。
MARK_POINT_MAX = 3000
_MARK_KEYS = tuple(k for _t, k in MARKER_STYLES)   # 校验用：认不认得出这个形状
# 自动分配的顺序：空心圆/方块/三角比实心圆更"透气"，密集数据下先给它们
_MARK_CYCLE = ("o_open", "s", "t", "d", "o", "x", "+")


def _mark_parts(mark: str) -> tuple[str, bool]:
    """标记键 -> (pyqtgraph symbol, 是否实心)。认不出的键退回空心圆。"""
    if not mark:
        return "o", False
    if mark.endswith("_open"):
        return (mark[:-5] or "o"), False
    return mark, True


def _next_free_mark(used) -> str:
    """在"已经被占用"的形状里挑一个还没用过的，按 _MARK_CYCLE 顺序轮换。

    七个形状全被占了就按已用数量错开——总比所有曲线挤在一个圆上好。
    """
    used = {m for m in used if m}
    for m in _MARK_CYCLE:
        if m not in used:
            return m
    return _MARK_CYCLE[len(used) % len(_MARK_CYCLE)]


class _MarkLegendSample(_LegendSample):
    """图例样例：一小段线 + 这条曲线的标记形状。

    pyqtgraph 自带的 ItemSample 只在曲线**当前真的带 symbol** 时才画点，
    于是关掉标记、或点数超限被临时隐藏时，图例就只剩一根线——看图例根本
    分不出谁是谁。形状是曲线的身份，所以图例里始终按 `_legend_mark` 画出来，
    和"曲线上画不画点"解耦。
    """

    def paint(self, p, *args) -> None:               # noqa: N802 (Qt 命名)
        item = self.item
        if not item.isVisible():
            p.drawPixmap(QPoint(1, 1), _invisible_eye.qicon.pixmap(18, 18))
            return
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(pg.mkPen(item.opts.get("pen")))
        p.drawLine(0, 11, 20, 11)
        info = getattr(item, "_legend_mark", None)
        if info:
            symbol, size, pen, brush = info
            p.save()
            try:
                p.translate(10, 11)
                _draw_symbol(p, symbol, size, pen, brush)
            finally:
                p.restore()


# 底部 AB 统计表的列（标题, 字段名）
# 标题尽量短：列多（21 列），长名字会把表撑出横向滚动条。
AB_COLUMNS = (
    ("子图", "sub"), ("曲线", "name"),
    ("起点", "t0"), ("终点", "t1"), ("间隔", "span"),
    ("数据量", "n"), ("初值", "y0"), ("终值", "y1"),
    ("增量", "delta"),
    ("峰值", "vmax"), ("谷值", "vmin"),
    ("峰值点", "vmax_x"), ("谷值点", "vmin_x"),
    ("均值", "mean"), ("中位数", "median"), ("标准差", "std"),
    ("峰峰值", "p2p"), ("斜率", "slope"),
    ("RMSE", "rmse"),
    ("主频", "fdom"), ("积分", "integ"),
)


def _fmt_axis_time(v: float) -> str:
    """日期轴的 A/B 文本：零点值只写日期，其它写时分秒（带 2 位小数）。"""
    dt = datetime.fromtimestamp(float(v), tz=timezone.utc)
    if (dt.hour, dt.minute, dt.second, dt.microsecond) == (0, 0, 0, 0):
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%H:%M:%S.%f")[:-4]


def _fmt_ab_x(v: float, kind: str, bj: bool = False,
             date_only: bool = False) -> str:
    """AB 面板里的"时间"格，和图上刻度行的时间块**同格式**（2 位小数）。"""
    if kind == "time":
        if bj:
            return _fmt_clock(v)
        if date_only:
            return datetime.fromtimestamp(float(v), tz=timezone.utc).strftime("%Y-%m-%d")
        return _fmt_axis_time(v)
    if kind == "value":
        return _fmt_value(v, 2)
    return f"#{int(round(v))}"


def _ab_field(d: dict, key: str, *, for_excel: bool,
              kind: str, bj: bool, donly: bool):
    """按 AB_COLUMNS 的单个 key 从统计字典取一个字段。

    两处调用（Excel 导出 / 表格填充）原先各手写 21 字段，字段顺序与格式化
    容易漂移（优化项 #7）。这里统一字段取值规则，同时保留两条路径既有的
    None 语义差异：Excel 路径数值列保留原值/None，表格路径 None 显示 "—"、
    数值列格式化为字符串。时间列两条路径都走同一格式化器。
    """
    v = d.get(key)
    # 时间与间隔列：两条路径都格式化为字符串；None 时 Excel 给 None、表格给 "—"
    if key == "t0":
        return _fmt_ab_x(d["t0"], kind, bj, donly)
    if key in ("t1", "vmax_x", "vmin_x"):
        if for_excel:
            return (_fmt_ab_x(v, kind, bj, donly)
                    if v is not None else None)
        return "—" if v is None else _fmt_ab_x(v, kind, bj, donly)
    if key == "span":
        return (_fmt_ab_span(d["span"], kind) if d.get("span") is not None
                else (None if for_excel else "—"))
    # sub/name：文本原样
    if key in ("sub", "name"):
        return v
    # 数值列
    if v is None:
        return None if for_excel else "—"
    if key == "n":
        return v if for_excel else _fmt_count(v)
    if key == "fdom":
        return v if for_excel else _fmt_stat(v) + " Hz"
    return v if for_excel else _fmt_stat(v)


# 北京时间（UTC+8，无夏令时）。只用于"北京时间列当横轴"这一种情况。
BJ_TZ = timezone(timedelta(hours=8))


def _is_bj_time_col(name: str) -> bool:
    """列名是不是"北京/本地时间"：BJTimeInt、BJTime、北京时间…（UTCTime 不算）。"""
    s = (name or "").strip().lower()
    if "bj" in s:
        return True
    if "北京" in (name or "") or "本地时间" in (name or ""):
        return True
    return any(k in s for k in ("localtime", "loc_time", "local_time"))


def _fmt_clock(v: float, with_ms: bool | None = None) -> str:
    """北京时间 → hh:mm:ss（时分秒之间加冒号：缺省正是"hhmmss"的要求，"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    try:
        dt = datetime.fromtimestamp(float(v), tz=BJ_TZ)
    except (OverflowError, OSError, ValueError):
        return "—"
    text = dt.strftime("%H:%M:%S")
    if dt.microsecond and (with_ms is None or with_ms):
        text += f".{dt.microsecond // 1000:03d}"
    return text


def _packed_sod(v: float) -> float | None:
    """把一个"打包时刻"整数解析成当日秒数（含毫秒）；不是合法时刻返回 None。"""
    n = int(round(v))
    if n <= 0:
        return None
    digits = str(n)

    def mk(h, mi, s, ms):
        if 0 <= h < 24 and 0 <= mi < 60 and 0 <= s < 60 and 0 <= ms < 1000:
            return h * 3600 + mi * 60 + s + ms / 1000.0
        return None

    L = len(digits)
    cands = []
    if L <= 4:
        # 零点过后不到 10 秒：前导 0 全丢了（000000050 → 50，000000001000 → 1000），
        # 这个量级只可能是"当日毫秒数"
        cands.append(mk(0, 0, n // 1000, n % 1000))
    if L >= 9:                                  # HHMMSSmmm
        cands.append(mk(n // 10_000_000, (n // 100_000) % 100,
                        (n // 1_000) % 100, n % 1000))
    if L == 8:                                  # HHMMSScc 或 HMMSSmmm
        cands.append(mk(n // 1_000_000, (n // 10_000) % 100,
                        (n // 100) % 100, (n % 100) * 10))
        cands.append(mk(n // 10_000_000, (n // 100_000) % 100,
                        (n // 1_000) % 100, n % 1000))
    if L == 7:                                  # HMMSScc
        cands.append(mk(n // 1_000_000, (n // 10_000) % 100,
                        (n // 100) % 100, (n % 100) * 10))
    if L == 6:                                  # HHMMSS
        cands.append(mk(n // 10_000, (n // 100) % 100, n % 100, 0))
    if L == 5:                                  # HMMSS
        cands.append(mk(n // 10_000, (n // 100) % 100, n % 100, 0))
    for c in cands:
        if c is not None:
            return c
    return None


def _tod_to_epoch(sod: np.ndarray) -> np.ndarray:
    """当日秒数 → epoch 秒（锚在固定日期 2000-01-01 的北京零点）。"""
    base = datetime(2000, 1, 1, tzinfo=BJ_TZ).timestamp()
    out = np.full(sod.shape, np.nan)
    day = 0.0
    prev = None
    for i, v in enumerate(sod):
        if not np.isfinite(v):
            continue
        if prev is not None and v - prev < -43200.0:
            day += 86400.0
        prev = v
        out[i] = base + day + v
    return out


def _bj_time_array(vals: np.ndarray) -> np.ndarray:
    """把"北京时间"列换成 epoch 秒（含时区，可直接按 hh:mm:ss 显示）。"""
    a = np.asarray(vals, dtype=float)
    out = np.full(a.shape, np.nan)
    fin = a[np.isfinite(a) & (a > 0)]
    if fin.size == 0:
        return out
    med = float(np.median(fin))
    txt = f"{int(round(med))}"
    packed = (1e13 <= med < 1e17 and len(txt) in (14, 17)
              and 1990 <= int(txt[:4]) <= 2100)
    if packed:
        for i, v in enumerate(a):
            if not np.isfinite(v) or v <= 0:
                continue
            s = f"{int(round(v))}"
            if len(s) == 13:            # 到秒的 14 位被误写成 13 位（丢了一位）
                s = s.zfill(14)
            try:
                if len(s) >= 17:
                    dt = datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]),
                                  int(s[8:10]), int(s[10:12]), int(s[12:14]),
                                  int(s[14:17]) * 1000, tzinfo=BJ_TZ)
                else:
                    dt = datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]),
                                  int(s[8:10]), int(s[10:12]), int(s[12:14]),
                                  tzinfo=BJ_TZ)
                out[i] = dt.timestamp()
            except ValueError:
                continue
        return out

    # 只有时分秒的打包时刻（BJTimeInt 的常见写法）：按位数解析
    if 0 < med < 1e9 and len(txt) <= 9:
        sod = np.array([_packed_sod(v) if np.isfinite(v) else np.nan for v in a],
                       dtype=float)
        if np.isfinite(sod).any():
            return _tod_to_epoch(sod)

    if med >= 1e14:
        div = 1e6                  # 微秒
    elif med >= 1e11:
        div = 1e3                  # 毫秒
    else:
        div = 1.0                  # 秒
    return a / div


def group_time_arr(g: Group) -> tuple[np.ndarray, str]:
    """该数据源的"时间轴"数组与标签：所有跨子图的时间对齐都走它。"""
    idx = resolve_x(g, getattr(g, "x_col", X_AUTO))
    arr, kind, label = g.x_arr(idx)
    if kind == "time" or (kind == "value" and _timeish(label)):
        return arr, label
    if g.x_idx is not None:
        arr2, kind2, label2 = g.x_arr(g.x_idx)
        if kind2 == "time" or (kind2 == "value" and _timeish(label2)):
            return arr2, label2
    for i in list(g.times)[:1]:
        arr3, _k, label3 = g.x_arr(i)
        return arr3, label3
    return np.arange(g.rows, dtype=np.float64), "序号"


def _x_sel_meta(g: Group, sel: str) -> tuple[int | None, str]:
    """把子图的横轴选择解析成 (列下标, kind)，不取数组。"""
    idx = resolve_x(g, sel)
    arr = g._xcache.get(idx)
    if arr is not None:
        return idx, arr[1]
    return idx, x_values(g, idx)[1]


def _fmt_ab_span(v: float, kind: str) -> str:
    if kind == "time":
        v = abs(v)
        # 超过一天就别再写成 192:00:00.000：日期轴的间隔按"天"读才直观
        if v >= 86400:
            days = v / 86400.0
            if abs(days - round(days)) < 1e-6:
                return f"{int(round(days))} 天"
            return f"{days:.2f} 天"
        if v < 60:
            return f"{v:.3f} s"
        m, s = divmod(v, 60)
        if m < 60:
            return f"{int(m)}:{s:06.3f}"
        h, m = divmod(int(m), 60)
        return f"{h}:{int(m):02d}:{s:06.3f}"
    return _fmt_value(v)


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
    elif kind == "data":                    # 数据文件：一张小表
        p.drawRoundedRect(QRectF(2.2, 3.4, 11.6, 9.2), 1.5, 1.5)
        p.drawLine(QPointF(2.2, 6.6), QPointF(13.8, 6.6))
        p.drawLine(QPointF(6.4, 6.6), QPointF(6.4, 12.6))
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


def _ok_cancel(parent, ok_text: str = "确定") -> QDialogButtonBox:
    """统一的"确定/取消"按钮盒（六七个对话框共用一套文案）。"""
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent)
    box.button(QDialogButtonBox.Ok).setText(ok_text)
    box.button(QDialogButtonBox.Cancel).setText("取消")
    return box


def _alpha_brush(color: str, alpha: int) -> QBrush:
    """把某个主题色做成半透明填充（图内读数框、图例底）。"""
    col = QColor(color)
    col.setAlpha(int(alpha))
    return pg.mkBrush(col)


def _label_brush(alpha: int = 245) -> QBrush:
    """图内文字块的底：跟随画布色，暗色主题自动变成半透明深底。"""
    return _alpha_brush(PLOT_BG, alpha)


def _preset_colors() -> tuple[str, ...]:
    """预设色板：当前主题的调色板 + 前景/灰阶/底色（切主题后跟着变）。"""
    return tuple(PALETTE) + (PLOT_FG, FG_MUTED, FG_FAINT, PLOT_BG)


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


# 同一 (形状, 尺寸, 颜色) 只画一次：列目录时几百个文件各要一个图标，
# 每画一个都是三张 QPixmap，不缓存的话翻目录和换主题都会明显发顿。
_GLYPH_CACHE: dict[tuple[str, int, str], QIcon] = {}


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


def _filter_ext(text: str) -> str | None:
    """从文件对话框返回的过滤器串里取出扩展名，如 'BMP 图片 (*.bmp)' → 'bmp'。"""
    for token in text.replace(")", " ").replace("(", " ").split():
        if token.startswith("*.") and len(token) > 2:
            ext = token[2:].lower()
            return _EXT2FMT.get(ext)
    return None


# ------------------------------------------------------------------ 数据层


@dataclass
class Series:
    """一条曲线。"""

    key: str
    uid: str
    idx: int
    name: str
    y: np.ndarray
    color: str = PALETTE[0]
    # 自定义图例名（"更改曲线"里逐条改）："" = 用列名。只影响图例文字，
    # 不改曲线的列名/数据组归属，导出仍按原列名。
    legend: str = ""
    # 线型（solid/dash/dot/…）：默认实线，可经工作区右键逐条改
    lstyle: str = "solid"
    # 数据点标记形状（见 MARKER_STYLES）。"" = 还没定，载入后由
    # _assign_colors 按同一份数据内不重样的顺序补上（像颜色一样逐条区分）。
    mark: str = ""
    # 这条曲线自己的横轴列（"更改曲线"里逐行选）。None = 跟随子图；
    # "" = 用该文件自动识别的时间列；"\x00index" = 行号；其余是列名。
    xsel: str | None = None
    # 有效值的上下界，载入时算一次。工作区树的 tooltip 每次重建都要显示范围，
    # 原来在那里现算 nanmin/nanmax：几十列 × 上万行，一勾一选就白扫一遍。
    lo: float = 0.0
    hi: float = 0.0

    def __len__(self) -> int:
        return int(self.y.size)


@dataclass
class Group:
    """一个数据文件对应的曲线组。"""

    uid: str
    path: str
    short: str                          # 文件名（去扩展名）
    rows: int = 0                       # 数据行数（首列可能是文本，不能靠 num[0] 取长度）
    tag: str = ""                       # 界面显示名（剥掉公共前缀后）
    header: list[str] = field(default_factory=list)
    num: list[np.ndarray | None] = field(default_factory=list)
    times: dict[int, np.ndarray] = field(default_factory=dict)   # 日期列解析缓存
    candidates: list[tuple[int, str]] = field(default_factory=list)   # 单调列：自动挑轴的候选
    x_any: list[tuple[int, str]] = field(default_factory=list)        # 全部可当横轴的列
    x_idx: int | None = None            # 默认横轴（自动识别的时间列）
    x_kind: str = "index"               # index | value | time
    x_label: str = "序号"
    # "data"=来自文件；"spectrum"=由频谱分析生成（不能再被频谱一次）
    kind: str = "data"
    series: list[Series] = field(default_factory=list)
    skipped: int = 0
    # 工作区里给这组数据选的"统一横轴"（列名；X_AUTO=跟随自动时间列）。
    # 改它等于把整组数据的 X 换掉：所有"没自定义横轴"的子图跟着变。
    x_col: str = X_AUTO
    # 用户新增的自定义数据：(列名, 表达式)，工程文件里按这个顺序重算
    exprs: list[tuple[str, str]] = field(default_factory=list)
    processed: list[dict] = field(default_factory=list)
    streamed: bool = False      # 是否走了流式读取
    # 宽表载入时用户选中的列（None = 全列）。随工程保存，重新载入时免弹框、
    # 且列选择不丢（优化项 M2）。保存时可据此判断该组是否曾做过列裁剪。
    kept_columns: list[str] | None = None
    _xcache: dict = field(default_factory=dict, repr=False)

    # -- 横轴 ----------------------------------------------------------
    def x_arr(self, x_idx: int | None) -> tuple[np.ndarray, str, str]:
        """取横轴数组，按列缓存（换轴频繁，避免每次重新解析日期列）。"""
        got = self._xcache.get(x_idx)
        if got is None:
            got = x_values(self, x_idx)
            self._xcache[x_idx] = got
        return got

    def xy(self, col: int, x_idx: int | None,
           mask: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """取第 col 列在当前横轴下的 (x, y)，两侧非有限值的行一起剔除。"""
        x, kind, _ = self.x_arr(x_idx)
        a = self.num[col]
        if a is None:
            return np.empty(0), np.empty(0)
        m = np.isfinite(a)
        if kind != "index":
            m &= np.isfinite(x)
        if mask is not None and mask.size == a.size:
            m &= mask
        return x[m], a[m]

    def gap_positions(self, col: int, x_idx: int | None,
                      mask: np.ndarray | None = None) -> np.ndarray | None:
        """筛选在数据里"挖掉"的区段，相对于 xy() 返回数组的断点下标。"""
        if mask is None or mask.all():
            return None
        x, kind, _ = self.x_arr(x_idx)
        a = self.num[col]
        if a is None:
            return None
        m = np.isfinite(a)
        if kind != "index":
            m &= np.isfinite(x)
        if mask.size == a.size:
            m &= mask
        idx = np.flatnonzero(m)
        if idx.size < 2:
            return None
        gaps = np.flatnonzero(np.diff(idx) > 1) + 1
        return gaps if gaps.size else None


def _parse_time(text: str) -> float | None:
    text = text.strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
            return dt.replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


_NULL_TOKENS = {
    "", "-", "--", "---", "na", "n/a", "#n/a", "nan", "null", "none", "nil",
    "...", "—", "－", "inf", "-inf", "∞",
}
# Excel 内置的日期/时间格式编号（14~22、27~36、45~47、50~58）
_DATE_FMT_IDS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 27, 28, 29, 30, 31, 32,
                 33, 34, 35, 36, 45, 46, 47, 50, 51, 52, 53, 54, 55, 56, 57, 58}


def _clean_cell(raw: object) -> str:
    """清一个单元格：去 BOM/零宽/引号，全角转半角，空白压成一个空格。"""
    if raw is None:
        return ""
    s = str(raw)
    if s.startswith("\ufeff"):
        s = s[1:]
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u200b", "").replace("\xa0", " ").replace("\u3000", " ")
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    return re.sub(r"\s+", " ", s)


def _as_float(text: object, comma_decimal: bool = False) -> float | None:
    """宽松转数字：千分位、全角数字、括号负数、百分号、多种空值标记。"""
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    if not comma_decimal:
        # 快路径：干净数字直接交给 float（几十万单元格时差一倍以上）
        try:
            v = float(raw)
            return v if math.isfinite(v) else None
        except ValueError:
            pass
    s = _clean_cell(raw)
    if not s or s.casefold() in _NULL_TOKENS:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    s = s.replace("_", "").replace(" ", "")
    if comma_decimal:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    if s.endswith("%"):
        s = s[:-1]
    try:
        v = float(s)
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    return -v if neg else v


def _numeric_column(cells: list[str]) -> np.ndarray | None:
    """整列转 float，坏值置 NaN；有效值太少返回 None。"""
    n = len(cells)
    if not n:
        return None
    out = np.empty(n, dtype=np.float64)
    ok = 0
    for i, c in enumerate(cells):
        v = _as_float(c)
        if v is None:
            out[i] = np.nan
        else:
            out[i] = v
            ok += 1
    if ok < max(1, int(n * 0.1)):
        # 欧洲式小数逗号（1.234,56）整列再试一遍
        alt = np.empty(n, dtype=np.float64)
        ok2 = 0
        for i, c in enumerate(cells):
            v = _as_float(c, comma_decimal=True)
            if v is None:
                alt[i] = np.nan
            else:
                alt[i] = v
                ok2 += 1
        if ok2 > ok:
            return alt if ok2 else None
    return out if ok else None


def _row_is_data(row: list[str]) -> bool:
    """这一行像数据（过半能解析成数字/时间），而不是表头文字。"""
    cells = [c for c in row if c]
    if not cells:
        return False
    hit = sum(1 for c in cells
              if _as_float(c) is not None or _as_float(c, True) is not None
              or _parse_time(c) is not None)
    return hit / len(cells) >= 0.6


def _unique_header(names: list[str], width: int) -> list[str]:
    """表头清洗：去空、补列名、重名加 _2；顺便把多余的列补上名字。"""
    out: list[str] = []
    seen: dict[str, int] = {}
    for i in range(width):
        s = _clean_cell(names[i]) if i < len(names) else ""
        s = s.strip("\"'").strip()
        if not s or s.casefold() in _NULL_TOKENS:
            s = f"列{i + 1}"
        key = s.casefold()
        if key in seen:
            seen[key] += 1
            s = f"{s}_{seen[key]}"
        else:
            seen[key] = 1
        out.append(s)
    return out


def _finalize_table(rows: list[list[str]]) -> tuple[list[str], list[list[str]]]:
    """原始二维表 → (干净表头, 数据行)：跳前置杂行、判无表头、补列、裁空列。"""
    rows = [[(c or "").strip() for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    # 表头前常见的单格杂行（"sep=;"、"设备: XYZ"）：先削掉
    while len(rows) > 1 and sum(1 for c in rows[0] if c) <= 1:
        rows.pop(0)
    if not rows:
        raise ValueError("文件里没有可用的表格数据")
    widths = [len(r) for r in rows]
    maxw = max(widths)
    # 表头前的"设备/导出时间"这类杂行通常只有一列：从第一行够宽的地方开始
    start = next((i for i, w in enumerate(widths) if w >= max(2, int(maxw * 0.6))), 0)
    rows = rows[start:]
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    # 末尾整列为空（多余的分隔符）就裁掉
    while width > 1 and all(not r[width - 1] for r in rows):
        width -= 1
        rows = [r[:width] for r in rows]

    if _row_is_data(rows[0]):
        header = [f"列{i + 1}" for i in range(width)]
        body = rows
    else:
        header = _unique_header(rows[0], width)
        body = rows[1:]
    if not body:
        raise ValueError("只有表头，没有数据行")
    return header, body


def _excel_date_text(serial: str) -> str:
    """Excel 日期序列号 → 'YYYY-MM-DD HH:MM:SS'（纯时间则只留时分秒）。"""
    try:
        val = float(serial)
    except (TypeError, ValueError):
        return serial
    try:
        dt = datetime(1899, 12, 30) + timedelta(days=val)
    except (OverflowError, ValueError):
        return serial
    if 0 <= val < 1:
        return dt.strftime("%H:%M:%S")
    if dt.hour or dt.minute or dt.second:
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return dt.strftime("%Y-%m-%d")


def _is_date_code(code: str) -> bool:
    """numFmt 的格式串是不是日期/时间（排除把 y/m/d 当普通字符的写法）。"""
    code = re.sub(r'"[^"]*"', "", code)
    code = re.sub(r"\[[^\]]*\]", "", code)
    code = code.replace("\\", "")
    return bool(re.search(r"[yYmMdDhHsS]", code)) and "%" not in code


def _col_index(ref: str) -> int:
    """'AB12' → 27（0 基列号）；没有列字母时返回 -1。"""
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + (ord(ch.upper()) - 64)
        elif n:
            break
    return n - 1


def _xlsx_row_cells(row, shared: list[str], date_styles: set[int]) -> list[str]:
    """一行 XML → 字符串列表（按列号补空）。"""
    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    cells: dict[int, str] = {}
    for c in row:
        if local(c.tag) != "c":
            continue
        idx = _col_index(c.get("r", ""))
        if idx < 0:
            idx = len(cells)
        typ = c.get("t", "n")
        text = ""
        if typ == "inlineStr":
            text = "".join(t.text or "" for t in c.iter() if local(t.tag) == "t")
        else:
            v = next((x for x in c if local(x.tag) == "v"), None)
            raw = (v.text if v is not None else "") or ""
            if typ == "s":
                try:
                    text = shared[int(raw)]
                except (ValueError, IndexError):
                    text = ""
            elif typ == "b":
                text = "1" if raw == "1" else "0"
            elif typ in ("str", "e"):
                text = raw
            else:
                text = raw
                try:
                    style = int(c.get("s", "0"))
                except ValueError:
                    style = 0
                if style in date_styles and raw:
                    text = _excel_date_text(raw)
        if text:
            cells[idx] = text
    if not cells:
        return []
    width = max(cells) + 1
    return [cells.get(i, "") for i in range(width)]


def _xlsx_meta(path: str):
    """读 workbook/rels/sharedStrings/styles；返回 (sheets, shared, date_styles)。"""
    import zipfile
    from xml.etree import ElementTree as ET

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError(f"{os.path.basename(path)}：不是有效的 xlsx")
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels: dict[str, str] = {}
        rel_path = "xl/_rels/workbook.xml.rels"
        if rel_path in names:
            for r in ET.fromstring(z.read(rel_path)):
                rels[r.get("Id", "")] = r.get("Target", "")
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")):
                shared.append("".join(t.text or "" for t in si.iter()
                                      if local(t.tag) == "t"))
        date_styles: set[int] = set()
        if "xl/styles.xml" in names:
            st = ET.fromstring(z.read("xl/styles.xml"))
            custom = {nf.get("numFmtId", ""): nf.get("formatCode", "")
                      for nf in st.iter() if local(nf.tag) == "numFmt"}
            cellxfs = next((e for e in st.iter() if local(e.tag) == "cellXfs"), None)
            xfs = list(cellxfs) if cellxfs is not None else []
            for idx, xf in enumerate(xfs):
                fid = xf.get("numFmtId", "0")
                if fid in {str(i) for i in _DATE_FMT_IDS} or _is_date_code(custom.get(fid, "")):
                    date_styles.add(idx)
        sheets: list[tuple[str, str]] = []
        for sh in wb.iter():
            if local(sh.tag) != "sheet":
                continue
            rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", "")
            target = rels.get(rid, "").lstrip("/")
            if target and not target.startswith("xl/"):
                target = "xl/" + target
            if target in names:
                sheets.append((sh.get("name", ""), target))
        return sheets, shared, date_styles


def _iter_xlsx_rows(z, target: str, shared: list[str], date_styles: set[int]):
    """逐行迭代 worksheet XML，不建整表。"""
    from xml.etree import ElementTree as ET

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    with z.open(target) as fh:
        for _event, elem in ET.iterparse(fh, events=("end",)):
            if local(elem.tag) != "row":
                continue
            cells = _xlsx_row_cells(elem, shared, date_styles)
            elem.clear()
            if cells:
                yield cells


def _xlsx_peek_header(path: str) -> tuple[list[str], str, int]:
    """只读每张表前 80 行取表头，供列选择使用。"""
    import zipfile

    sheets, shared, styles = _xlsx_meta(path)
    with zipfile.ZipFile(path) as z:
        for name, target in sheets:
            rows: list[list[str]] = []
            try:
                for row in _iter_xlsx_rows(z, target, shared, styles):
                    rows.append(row)
                    if len(rows) >= 80:
                        break
            except (KeyError, OSError, ValueError):
                continue
            if not rows:
                continue
            try:
                header, _body = _finalize_table(rows)
                return header, name, len(sheets)
            except ValueError:
                continue
    raise ValueError(f"{os.path.basename(path)}：工作簿里没有数据")


def _time_column(cells: list[str]) -> np.ndarray | None:
    """整列按日期解析；成功比例够高才认，否则 None。"""
    probe = [c for c in cells[:60] if c.strip()]
    if not probe:
        return None
    parsed = [_parse_time(c) for c in probe]
    hit = sum(p is not None for p in parsed)
    if hit < max(1, int(len(parsed) * 0.9)):
        return None
    out = np.array([_parse_time(c) if c.strip() else np.nan for c in cells], dtype=np.float64)
    return out if np.isfinite(out).any() else None


def _looks_monotonic(a: np.ndarray | None) -> bool:
    """判断一列数值是否像时间/序号轴：单调、无缺失、几乎无重复。"""
    if a is None or a.size < 3:
        return False
    if not np.isfinite(a).all():
        return False
    d = np.diff(a)
    # d 全正或全负 => 严格单调 => 不可能有重复值，无需再 np.unique 全排序验证
    return bool(np.all(d > 0) or np.all(d < 0))


def _read_table(path: str, keep: set[str] | None = None) -> tuple[list[str], list[list[str]], str]:
    """读任意支持的数据文件 → (表头, 数据行, 备注)；keep 为列裁剪集合。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xls":
        raise ValueError(f"{os.path.basename(path)}：旧版 .xls 不支持，"
                         "请另存为 .xlsx 或 CSV")
    with open(path, "rb") as fh:
        rows = _split_text_rows(_decode_bytes(fh.read()))
    header, body = _finalize_table(rows)
    if keep is not None:
        idx = [i for i, n in enumerate(header) if n in keep]
        if not idx:
            raise ValueError("没有选择任何列")
        header = [header[i] for i in idx]
        body = [[row[i] if i < len(row) else "" for i in idx] for row in body]
    return header, body, ""


def available_columns(path: str) -> list[str]:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _xlsx_peek_header(path)[0]
    header, _body, _note = _read_table(path)
    return header


def peek_columns(path: str) -> list[str]:
    """只读表头（文本读 128KB 样本；xlsx 仍走整表解析）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _xlsx_peek_header(path)[0]
    if ext == ".xls":
        return available_columns(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(131072)
        text, _enc = _guess_encoding(raw)
        rows, _delim = _split_text_rows_ex(text)
        if rows:
            header, _body = _finalize_table(rows)
            return header
    except (OSError, ValueError, UnicodeError):
        pass
    return available_columns(path)


def _color_for(name: str) -> str:
    """按列名取色：同一列名在不同文件里颜色一致，方便跨文件对比。"""
    return PALETTE[zlib.crc32(name.lower().encode("utf-8")) % len(PALETTE)]


def _pick_default_x(cands: list[tuple[int, str]], header: list[str]) -> int | None:
    """默认 X 轴：优先时间味儿的列名，其次第一个候选。"""
    if not cands:
        return None
    for kw in ("systime", "gpstime", "timestamp", "utctime", "time", "utc"):
        for i, _ in cands:
            if kw in header[i].lower():
                return i
    return cands[0][0]


def x_date_only(g: Group, idx: int | None) -> bool:
    """该横轴列是不是纯日期（解析出来全落在 UTC 零点）。"""
    if idx is None or idx not in g.times:
        return False
    t = g.times[idx]
    fin = t[np.isfinite(t)]
    return fin.size >= 2 and bool(np.all(np.mod(fin, 86400.0) == 0.0))


def x_values(g: Group, idx: int | None) -> tuple[np.ndarray, str, str]:
    """取某一列的 X 值，返回 (数组, kind, 轴标签)。"""
    if idx is None:
        return np.arange(g.rows, dtype=np.float64), "index", "序号"
    if idx in g.times:
        return g.times[idx], "time", g.header[idx]
    a = g.num[idx]
    if a is None:
        return np.arange(g.rows, dtype=np.float64), "index", "序号"
    name = g.header[idx] if idx < len(g.header) else ""
    if _is_bj_time_col(name):
        # 北京时间列不要求单调：打包时刻跨零点会从 235959 跳回 000001，
        # 单调性判断会把它当成"不能当时轴"；_tod_to_epoch 自己会补一天。
        t = _bj_time_array(a)
        if np.isfinite(t).any():
            return t, "time", name
    return a, "value", name


def resolve_x(g: Group, sel: str) -> int | None:
    """把子图的横轴选择解析成该文件的列下标。找不到就退回文件默认横轴。"""
    if sel == X_INDEX:
        return None
    if not sel:
        sel = getattr(g, "x_col", X_AUTO)
    if not sel:
        return g.x_idx
    for i, n in g.x_any:
        if n == sel:
            return i
    return g.x_idx


def set_group_x(g: Group, sel: str) -> bool:
    """设置该组数据的统一横轴（列名；"" 退回自动时间列）。返回是否真的变了。"""
    sel = sel or X_AUTO
    if sel and sel != X_INDEX and not any(n == sel for _i, n in g.x_any):
        return False
    if sel == g.x_col:
        return False
    g.x_col = sel
    return True


def group_x_choices(g: Group) -> list[tuple[str, str]]:
    """工作区里"统一横轴"可选的值：(显示名, 选择值)。"""
    # 叫"该文件默认横轴"而不是"时间列"：文件若指定过统一横轴，"" 解析出来
    # 就是那一列，不一定是时间列。
    out: list[tuple[str, str]] = [("自动（该文件默认横轴）", X_AUTO),
                                  ("序号（行号）", X_INDEX)]
    out.extend((n, n) for _i, n in g.x_any)
    return out


def group_x_label(g: Group) -> str:
    """该组当前统一横轴的人类可读名字（树里作 tooltip）。"""
    sel = getattr(g, "x_col", X_AUTO)
    if not sel:
        _, kind, label = x_values(g, g.x_idx)
        return f"自动：{label}" + ("（北京时间）" if kind == "time" and _is_bj_time_col(label) else "")
    if sel == X_INDEX:
        return "序号"
    return sel


def build_series(g: Group) -> None:
    """重建该组的曲线列表（只挑可用列，不涉及横轴）。"""
    g.skipped = 0
    g.series = []
    for i, a in enumerate(g.num):
        if a is None:
            continue
        fin = np.isfinite(a)
        if not fin.any():
            continue
        vals = a[fin]
        # 常量列判断（CONST_UNIQUE_MAX=1）：所有值相等即跳过。
        # 用 min/max 等价替代 np.unique 的全排序，大文件每列省一次 O(n log n)。
        if vals.min() == vals.max():
            g.skipped += 1
            continue
        g.series.append(
            Series(
                key=f"{g.uid}/{i}", uid=g.uid, idx=i,
                name=g.header[i], y=a, color=_color_for(g.header[i]),
                lo=float(vals.min()), hi=float(vals.max()),
            )
        )


_EXPR_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant,
    ast.Compare, ast.BoolOp, ast.IfExp, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod,
    ast.USub, ast.UAdd, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.And, ast.Or, ast.Not,
)


def _eval_derived(g: Group, expr: str) -> np.ndarray:
    """把用户表达式算成与 g.rows 等长的数组（受限 AST，不执行任意代码）。"""
    expr = (expr or "").strip()
    if not expr:
        raise ValueError("表达式为空")
    ns: dict[str, object] = {}
    for i, name in enumerate(g.header):
        arr = g.num[i] if i < len(g.num) else None
        if arr is not None and name.isidentifier() and not keyword.iskeyword(name):
            ns[name] = arr

    def col(name: str):
        i = next((i for i, h in enumerate(g.header) if h == name), None)
        if i is None or g.num[i] is None:
            raise ValueError(f"没有数值列：{name}")
        return g.num[i]

    def xbase() -> np.ndarray:
        try:
            arr = np.asarray(g.x_arr(g.x_idx)[0], dtype=float)
            if arr.size == g.rows:
                return arr
        except Exception:
            pass
        return np.arange(g.rows, dtype=float)

    def deriv(v, x=None):
        y = np.asarray(v, dtype=float)
        xx = np.asarray(x if x is not None else xbase(), dtype=float)
        if y.size < 2 or xx.size != y.size:
            return np.full(g.rows, np.nan)
        try:
            return np.gradient(y, xx, edge_order=1)
        except (TypeError, ValueError):
            return np.full(g.rows, np.nan)

    def integ(v, x=None):
        y = np.asarray(v, dtype=float)
        xx = np.asarray(x if x is not None else xbase(), dtype=float)
        if y.size < 2 or xx.size != y.size:
            return np.full(g.rows, np.nan)
        dx = np.diff(xx)
        return np.concatenate(([0.0], np.cumsum(dx * (y[1:] + y[:-1]) / 2.0)))

    def smooth(v, n=5):
        y = np.asarray(v, dtype=float)
        k = int(n)
        if k < 3:
            return y.copy()
        k = min(k, 101)
        k += 1 if k % 2 == 0 else 0
        pad = k // 2
        if y.size < 2:
            return y.copy()
        padded = np.pad(y, pad, mode="edge")
        return np.convolve(padded, np.ones(k) / k, mode="valid")

    funcs = {
        "col": col, "deriv": deriv, "integ": integ, "smooth": smooth,
        "sin": np.sin, "cos": np.cos, "tan": np.tan,
        "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan,
        "sqrt": np.sqrt, "abs": np.abs, "exp": np.exp,
        "log": np.log, "log10": np.log10, "where": np.where,
        "clip": np.clip, "minimum": np.minimum, "maximum": np.maximum,
        "pi": np.pi, "e": np.e,
    }
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _EXPR_NODES):
            raise ValueError(f"表达式里不允许：{type(node).__name__}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in funcs:
                raise ValueError("只能调用 sin/cos/col/deriv/smooth 等内置函数")
    try:
        val = eval(compile(tree, "<表达式>", "eval"),
                   {"__builtins__": {}}, {**ns, **funcs})
    except ValueError:
        raise
    except Exception as exc:            # noqa: BLE001
        raise ValueError(f"表达式算不了：{exc}") from exc
    arr = np.asarray(val, dtype=float)
    if arr.ndim == 0:
        arr = np.full(g.rows, float(arr))
    if arr.shape != (g.rows,):
        raise ValueError(f"结果长度 {arr.shape} 与数据行数 {g.rows} 不一致")
    return arr


STREAM_MIN_BYTES = 1_500_000
COLUMN_PICK_THRESHOLD = 200


def _assemble_group(uid: str, path: str, short: str, header: list[str],
                    num_flags: list[bool], time_flags: list[bool],
                    buckets: list[list[float]], nrows: int) -> Group | None:
    """把逐列解析结果组装成 Group，并选默认 X。流式/文本/xlsx 共用。"""
    ncol = len(header)
    num: list[np.ndarray | None] = [None] * ncol
    times: dict[int, np.ndarray] = {}
    for i in range(ncol):
        if num_flags[i]:
            arr = np.asarray(buckets[i], dtype=float)
            if arr.size == nrows:
                num[i] = arr
        elif time_flags[i]:
            arr = np.asarray(buckets[i], dtype=float)
            if arr.size == nrows:
                times[i] = arr
    if not any(a is not None for a in num):
        return None
    g = Group(uid=uid, path=path, short=short, rows=nrows,
              header=header, num=num, times=times, streamed=True)
    for i in range(ncol):
        if num[i] is not None:
            if _looks_monotonic(num[i]):
                g.candidates.append((i, header[i]))
        elif i in times:
            g.candidates.append((i, f"{header[i]}（日期）"))
    g.x_idx = _pick_default_x(g.candidates, header)
    date_label = {i: n for i, n in g.candidates if i in g.times}
    for i in range(ncol):
        if i in g.times:
            g.x_any.append((i, date_label.get(i, f"{header[i]}（日期）")))
        elif num[i] is not None:
            g.x_any.append((i, header[i]))
    build_series(g)
    if not g.series:
        return None
    g._xcache[g.x_idx] = x_values(g, g.x_idx)
    g.x_kind, g.x_label = g._xcache[g.x_idx][1], g._xcache[g.x_idx][2]
    g.x_col = X_AUTO
    return g


def _load_group_stream(path: str, uid: str, keep: set[str] | None = None) -> Group | None:
    """大文本文件的流式读取：样本判表头/分隔符，逐行只落数值/时间列。

    数值列不再保存整份字符串；解析失败（脏表头/多行引号等）返回 None，
    由调用方回退到原来的整表读取。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        return None
    try:
        if os.path.getsize(path) < STREAM_MIN_BYTES:
            return None
        with open(path, "rb") as fh:
            raw = fh.read(131072)
    except OSError:
        return None
    if not raw:
        return None
    sample_text, enc = _guess_encoding(raw)
    rows, delim = _split_text_rows_ex(sample_text)
    if not rows:
        return None
    try:
        header, body = _finalize_table(rows)
    except ValueError:
        return None
    all_header = list(header)
    keep_idx = [i for i, n in enumerate(all_header)
                if keep is None or n in keep]
    if not keep_idx:
        return None
    header = [all_header[i] for i in keep_idx]
    ncol = len(header)
    if ncol < 1:
        return None
    skip = len(rows) - len(body)
    if skip < 0:
        return None
    sample_cols = [[(r[i] if i < len(r) else "") for r in body[:200]]
                   for i in keep_idx]
    num_flags = [_numeric_column(c) is not None for c in sample_cols]
    time_flags = [False if num_flags[i] else (_time_column(sample_cols[i]) is not None)
                  for i in range(ncol)]
    if not any(num_flags):
        return None
    buckets: list[list[float]] = [[] for _ in range(ncol)]
    nrows = 0
    seen = 0
    try:
        with open(path, encoding=enc, errors="replace", newline="") as fh:
            for line in fh:
                if not line.strip() or line.lstrip().startswith(("#", "//")):
                    continue
                if seen < skip:
                    seen += 1
                    continue
                cells = _split_line(line.rstrip("\r\n"), delim)
                if not any(cells):
                    continue
                if len(cells) < ncol:
                    cells += [""] * (ncol - len(cells))
                for j, i in enumerate(keep_idx):
                    cell = cells[i] if i < len(cells) else ""
                    if num_flags[j]:
                        v = _as_float(cell)
                        buckets[j].append(np.nan if v is None else float(v))
                    elif time_flags[j]:
                        v = _parse_time(cell)
                        buckets[j].append(np.nan if v is None else float(v))
                nrows += 1
    except (OSError, UnicodeError):
        return None
    if nrows < 2:
        return None
    base = os.path.basename(path)
    short = os.path.splitext(base)[0]
    return _assemble_group(uid, path, short, header, num_flags,
                           time_flags, buckets, nrows)


def _load_group_xlsx(path: str, uid: str, keep: set[str] | None = None) -> Group:
    """xlsx 流式载入：只按选中列落数组，不把 1.7GB XML 变成整表字符串。"""
    import zipfile

    sheets, shared, styles = _xlsx_meta(path)
    with zipfile.ZipFile(path) as z:
        for sheet_name, target in sheets:
            it = _iter_xlsx_rows(z, target, shared, styles)
            sample: list[list[str]] = []
            try:
                for row in it:
                    sample.append(row)
                    if len(sample) >= 120:
                        break
            except (KeyError, OSError, ValueError):
                continue
            if not sample:
                continue
            try:
                header, body = _finalize_table(sample)
            except ValueError:
                continue
            all_header = list(header)
            keep_idx = [i for i, n in enumerate(all_header)
                        if keep is None or n in keep]
            if not keep_idx:
                continue
            header = [all_header[i] for i in keep_idx]
            ncol = len(header)
            sample_cols = [[(r[i] if i < len(r) else "") for r in body[:200]]
                           for i in keep_idx]
            num_flags = [_numeric_column(c) is not None for c in sample_cols]
            time_flags = [False if num_flags[i] else (_time_column(sample_cols[i]) is not None)
                          for i in range(ncol)]
            if not any(num_flags):
                continue
            buckets: list[list[float]] = [[] for _ in range(ncol)]
            nrows = 0
            for row in itertools.chain(body, it):
                cells = list(row)
                if len(cells) < len(all_header):
                    cells += [""] * (len(all_header) - len(cells))
                for j, i in enumerate(keep_idx):
                    cell = cells[i] if i < len(cells) else ""
                    if num_flags[j]:
                        v = _as_float(cell)
                        buckets[j].append(np.nan if v is None else float(v))
                    elif time_flags[j]:
                        v = _parse_time(cell)
                        buckets[j].append(np.nan if v is None else float(v))
                nrows += 1
            if nrows < 2:
                continue
            short = os.path.splitext(os.path.basename(path))[0]
            if len(sheets) > 1:
                short += f" [{sheet_name}]"
            g = _assemble_group(uid, path, short, header, num_flags,
                                time_flags, buckets, nrows)
            if g is not None:
                return g
    raise ValueError(f"{os.path.basename(path)}：没有找到可用的数值列")


def load_group(path: str, uid: str, keep: set[str] | None = None) -> Group:
    """读一个数据文件成一个组；大文本走流式，其余走整表解析。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _load_group_xlsx(path, uid, keep)
    gfast = _load_group_stream(path, uid, keep)
    if gfast is not None:
        return gfast
    header, body, note = _read_table(path, keep)
    ncol = len(header)
    cols = [[row[i] for row in body] for i in range(ncol)]
    num = [_numeric_column(c) for c in cols]

    base = os.path.basename(path)
    short = os.path.splitext(base)[0]
    if note:
        short = f"{short} [{note}]"
    g = Group(
        uid=uid, path=path, short=short, rows=len(body),
        header=header, num=num,
    )

    # 候选 X 列：单调数值列 + 可解析的日期列
    for i in range(ncol):
        if num[i] is not None:
            if _looks_monotonic(num[i]):
                g.candidates.append((i, header[i]))
        else:
            probe = cols[i][:8]
            if any(("-" in c) or ("/" in c) or (":" in c) for c in probe):
                t = _time_column(cols[i])
                if t is not None:
                    g.times[i] = t
                    g.candidates.append((i, f"{header[i]}（日期）"))

    g.x_idx = _pick_default_x(g.candidates, header)
    # 所有能当横轴的列（按原始列序，日期列用带"（日期）"的标签区分）。
    # g.candidates 只留单调列供"自动挑轴"用，是候选集的子集。
    g.x_any = []
    date_label = {i: n for i, n in g.candidates if i in g.times}
    for i in range(ncol):
        if i in g.times:
            g.x_any.append((i, date_label[i]))
        elif num[i] is not None:
            g.x_any.append((i, header[i]))
    build_series(g)
    if not g.series:
        raise ValueError(f"{base}: 没找到可画的数值列（用 --list-columns 看列名）")
    g._xcache[g.x_idx] = x_values(g, g.x_idx)
    g.x_kind, g.x_label = g._xcache[g.x_idx][1], g._xcache[g.x_idx][2]
    g.x_col = X_AUTO
    return g


def _human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _short_mtime(ts: float) -> str:
    """文件列表里的修改时间：今年的只写"月-日 时:分"，往年的带上年份。

    列宽就那么点，写全 "2026-11-18 21:05" 会把文件名挤掉一半；完整的时刻
    放在条目的 tooltip 里。
    """
    try:
        dt = datetime.fromtimestamp(float(ts))
    except (OSError, OverflowError, ValueError):
        return ""
    if dt.year == datetime.now().year:
        return dt.strftime("%m-%d %H:%M")
    return dt.strftime("%Y-%m-%d")


def _full_mtime(ts: float) -> str:
    """完整的修改时刻（tooltip 用）：列表里那列只写得出"月-日 时:分"。"""
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "—"


# 万分隔用的窄空格：中文报表里千分位的逗号容易被误读成小数点，
# 也和外文数字习惯混着看；按 4 位一组（万位）分开更清楚
_NARROW_SP = "\u2009"


def _group4(text: str) -> str:
    """整数部分每 4 位插一个窄空格（万分隔）；负号与小数部分原样保留。"""
    neg = text.startswith("-")
    body = text[1:] if neg else text
    ip, dot, fp = body.partition(".")
    groups: list[str] = []
    while len(ip) > 4:
        groups.insert(0, ip[-4:])
        ip = ip[:-4]
    groups.insert(0, ip)
    out = _NARROW_SP.join(groups)
    if dot:
        out += "." + fp
    return ("-" + out) if neg else out


def _fmt_value(v: float, digits: int = 2) -> str:
    """读数格式：默认 2 位小数；太小/太大改用科学计数，整数部分万分隔。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v == 0 or 1e-2 <= abs(v) < 1e5:
        return _group4(f"{v:.{digits}f}")
    m, e = f"{v:.4e}".split("e")
    return f"{m}e{int(e)}"


def _fmt_stat(v) -> str:
    """底部统计的数值：最多 2 位小数；极端值用 2 位小数的科学计数。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v != 0 and (abs(v) >= 1e6 or abs(v) < 1e-3):
        return f"{v:.2e}"
    text = f"{v:.2f}".rstrip("0").rstrip(".")
    return _group4(text if text else "0")


def _fmt_small_at_least(v: float, digits: int = 2) -> str:
    """底栏的主频/积分：**至少** digits 位小数，不转科学计数。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v == 0 or abs(v) >= 1.0:
        return _group4(f"{v:.{digits}f}")
    need = digits - math.floor(math.log10(abs(v))) - 1
    return _group4(f"{v:.{max(digits, min(6, need))}f}")


def _fmt_label(v: float) -> str:
    """图上读数框（AB 读数、悬停读数）：与底栏口径一致。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    return _fmt_small_at_least(v, 2) if abs(float(v)) < 1.0 else _fmt_value(v, 2)


def _html_escape(text: str) -> str:
    """用户输入的名字进 TextItem 的 HTML 前先转义，避免 < & 之类把排版打乱。"""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _fmt_count(n: float) -> str:
    """计数（数据量）：整数 + 万分隔。"""
    return _group4(f"{int(round(n))}")


def _timeish(name: str) -> bool:
    """列名看起来是不是"时间（秒）"：频谱换算 Hz 与否靠它判断。"""
    s = (name or "").strip().lower()
    if s in ("t", "s", "sec", "secs", "second", "seconds"):
        return True
    return any(k in s for k in ("time", "时间", "秒"))


# ------------------------------------------------------------------ 绘图样式


GRID_CHOICES = (
    ("不显示", "none"),
    ("显示主网格线", "major"),
    ("显示主次网格线", "both"),
)

TICK_CHOICES = (
    ("不显示", "none"),
    ("显示主刻度线", "major"),
    ("显示主次刻度线", "both"),
)


# ------------------------------------------------------------------ 绘图层


class FrameItem(QGraphicsItem):
    """子图的方框：始终压在坐标轴线上，和它是一条线。"""

    def __init__(self, vb: pg.ViewBox, pen: QPen) -> None:
        super().__init__()
        self._vb = vb
        self._pen = pen
        self.setZValue(5)          # 压在坐标轴（z=0）上面

    def frame_rect(self) -> QRectF:
        return self._vb.geometry().adjusted(-BOX_OUT, -BOX_OUT, BOX_OUT, BOX_OUT)

    def boundingRect(self) -> QRectF:      # noqa: N802 (Qt 接口)
        # 四周留余量：几何微调时 Qt 不至于漏刷新
        return self.frame_rect().adjusted(-4, -4, 4, 4)

    def invalidate_geometry(self) -> None:
        """ViewBox 改了大小之后必须走一遍。"""
        self.prepareGeometryChange()
        self.update()

    def paint(self, p: QPainter, *args) -> None:
        p.setPen(self._pen)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.drawRect(self.frame_rect())

    def set_frame_pen(self, pen: QPen) -> None:
        self._pen = pen
        self.update()


class _OneStepSpinBox(QSpinBox):
    """按一次箭头只走一格：长按/布局卡顿时不让自动重复多跳。"""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._mouse_down = False
        self._stepped = False

    def mousePressEvent(self, ev) -> None:      # noqa: N802
        if ev.button() == Qt.LeftButton:
            self._mouse_down = True
            self._stepped = False
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:    # noqa: N802
        super().mouseReleaseEvent(ev)
        self._mouse_down = False

    def stepBy(self, steps: int) -> None:
        if self._mouse_down and self._stepped:
            return
        super().stepBy(steps)
        if self._mouse_down:
            self._stepped = True


class _NoZeroTicksMixin:
    """tickLength=0 时 pyqtgraph 仍会 drawLine 一组零长度线段。"""

    def drawPicture(self, p, axisSpec, tickSpecs, textSpecs):      # noqa: N802
        ticks = [t for t in tickSpecs if t[1] != t[2]]
        super().drawPicture(p, axisSpec, ticks, textSpecs)


class _ValueAxisItem(_NoZeroTicksMixin, pg.AxisItem):
    """普通数值轴：同样跳过零长度刻度线。"""


class _ClockAxisItem(_NoZeroTicksMixin, pg.AxisItem):
    """北京时间的横轴：刻度画成 hh:mm:ss（数值是 epoch 秒，由 _bj_time_array 换好）。"""

    def tickStrings(self, values, scale, spacing):      # noqa: N802 (pyqtgraph 接口)
        # 刻度间距 ≥ 1 秒时不写毫秒：整排 ".050" 只是噪音
        return [_fmt_clock(v, with_ms=(spacing < 1.0)) if np.isfinite(v) else ""
                for v in values]


class _DateAxisItem(_NoZeroTicksMixin, pg.DateAxisItem):
    """日期轴：只多一件事——关掉刻度线时不要留零长度的小方块。"""


class RubberViewBox(pg.ViewBox):
    """左键框选缩放，右键拖动平移。"""

    zoom_done = Signal()        # 框选松手：范围已定，可以按新窗口重算 Y

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.panned = False     # 右键这次是否真的拖动过（用来压掉松手后的菜单）
        # 框选时那块"橡皮筋"默认是亮黄色实心，白底上很刺眼；换成强调色的
        # 虚框 + 极淡填充。pen/brush 只在创建时设一次，拖动时 pyqtgraph 只改几何。
        fill = QColor(ACCENT)
        fill.setAlpha(28)
        self.rbScaleBox.setPen(pg.mkPen(ACCENT, width=1, style=Qt.DashLine))
        self.rbScaleBox.setBrush(pg.mkBrush(fill))

    def mouseDragEvent(self, ev, axis=None) -> None:      # noqa: N802
        if ev.button() & Qt.RightButton:
            ev.accept()
            if ev.isStart():
                self.panned = False
            if (ev.pos() - ev.buttonDownPos(Qt.RightButton)).manhattanLength() > 2:
                self.panned = True
            self._pan_by(ev, axis)
            return
        # RectMode 下左键/中键是框选；松手那一刻才真正改范围
        rubber = self.state["mouseMode"] == self.RectMode and axis is None
        super().mouseDragEvent(ev, axis)
        if rubber and ev.isFinish():
            self.zoom_done.emit()

    def _pan_by(self, ev, axis) -> None:
        """按鼠标位移平移视图。"""
        dif = (ev.pos() - ev.lastPos()) * -1
        mask = np.array(self.state["mouseEnabled"], dtype=np.float64)
        if axis is not None:
            mask[1 - axis] = 0.0
        inv, ok = self.childGroup.transform().inverted()
        if not ok:
            return
        d = inv.map(QPointF(dif.x() * mask[0], dif.y() * mask[1])) - inv.map(QPointF(0.0, 0.0))
        self._resetTarget()
        self.translateBy(x=d.x() if mask[0] else None,
                         y=d.y() if mask[1] else None)
        self.sigRangeChangedManually.emit(self.state["mouseEnabled"])


class PlotCanvas(pg.PlotWidget):
    """一个子图的画布：只负责画、缩放、十字光标，数据由 SubPlot 驱动。"""

    hovered = Signal(object, float, dict)   # 本画布, x, {显示名: 原始 y}
    activated = Signal(object)              # 本画布被点击（用于切换活动子图）
    range_changed = Signal(object, str, float, float)   # 本画布, "x"/"y", lo, hi
    ab_dragged = Signal(object, str, float)             # 本画布, "a"/"b", 新 x
    event_dragged = Signal(object, int, float)          # 本画布, 时间点索引, 新 x
    event_selected = Signal(object, int)                # 本画布, 时间点索引（方向键微调用）

    def __init__(self, parent: QWidget | None = None) -> None:
        # 用自定义 ViewBox：左键框选缩放、右键拖动平移（见 RubberViewBox）
        super().__init__(parent=parent, viewBox=RubberViewBox())
        self.setFocusPolicy(Qt.StrongFocus)
        self.setBackground(PLOT_BG)
        self._plot = self.getPlotItem()
        self._plot.setMenuEnabled(False)
        self._plot.vb.setZValue(10)
        self._plot.vb.setMouseEnabled(x=True, y=True)
        self._plot.vb.setMouseMode(pg.ViewBox.RectMode)
        # 贴着格子边画：默认 (1,1,1,1) 的内边距会让坐标轴上留下一条 1px 缝，
        # 看起来跟格子边界"没对齐"。上/右留 2px 是给外移的框线腾地方：
        # 只留 1px 时框线的上边正好压在控件第 0 行，半个像素落在视口外，
        # 高 DPI 屏上就"看不见上边线"；留 2px 后它落在第 1 行，完整可见，
        # 而轴线也随之落到第 1 行，两者依旧严丝合缝。
        self._plot.layout.setContentsMargins(0, int(BOX_OUT) * 2, int(BOX_OUT) * 2, 0)

        # 重绘策略：只刷真正变了的区域（MinimalViewportUpdate 也是 Qt 默认）。
        # 不要开 DontSavePainterState —— 那会让 pyqtgraph 的 item 之间串掉
        # painter 状态，自绘的坐标方框直接画不出来（试过，整条上边线消失）。
        self.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
        self.setFrameShape(QFrame.NoFrame)
        # 不给画布挂 tooltip（"左键框选缩放 · 右键拖动平移…"）：悬停弹出来的
        # 那条黑底气泡总在图上飘，挡刻度也挡曲线，交互习惯一两次就记住了。

        self._style = PlotStyle()
        self._curves: dict[str, pg.PlotDataItem] = {}
        self._data: dict[str, tuple[np.ndarray, np.ndarray]] = {}   # 原始数组（裁剪前）
        self._disp: dict[str, np.ndarray] = {}   # 显示用 y（归一化/堆叠后）
        self._base_disp: dict[str, np.ndarray] = {}  # 映射右轴前的显示 y
        self._breaks: dict[str, np.ndarray | None] = {}
        # 独立 Y 轴：每条曲线在左侧单独一条彩色轴
        self._indep_keys: set[str] = set()
        self._indep_raw: dict[str, tuple[float, float]] = {}
        self._indep_maps: dict[str, tuple[float, float, float, float]] = {}
        self._applying_indep = False
        self._meta: dict[str, tuple[str, str]] = {}     # key -> (列名, 组显示名)
        self._color: dict[str, str] = {}
        self._lstyle: dict[str, str] = {}               # key -> 线型
        self._mark: dict[str, str] = {}                 # key -> 标记形状
        self._yrange: dict[str, tuple[float, float]] = {}
        self._xrange: dict[str, tuple[float, float]] = {}
        self._drawn: dict[str, tuple] = {}   # key -> 上次喂进来的 (横轴, 颜色, 名, 组名)
        self._xsorted: dict[str, bool] = {}  # x 是否单调递增（决定能否用 searchsorted）
        self._legend_sig: tuple = ()
        self._highlight: str | None = None
        self._log_on = False
        self._stacked = False
        self._title = ""
        self._xkind, self._xlabel = None, ""
        # 人工指定的轴标题（"更改标题"里填的）。空串 = 用自动那个
        # （横轴是所选的列名，纵轴按样式/堆叠状态）。
        self._xtitle, self._ytitle = "", ""
        # A/B 区间分析的标记（懒建：不开分析就不占内存/不出现在图里）
        self._ab_a: pg.InfiniteLine | None = None
        self._ab_b: pg.InfiniteLine | None = None
        self._ab_marks = None       # 非时间轴上的对应数据点
        self._ab_points: list[tuple[float, float, str]] = []
        self._ab_mode = "two"       # 画布侧只认 A-B（单线 A 已取消）
        self._hover_labels: dict[str, pg.TextItem] = {}   # 悬停读数（按曲线复用）
        self._ann_items: list[dict] = []
        self._selected_ann: dict | None = None
        self._event_items: list[dict] = []   # 时间点竖线（全区共享，各格各画一条）
        self._selected_event: int | None = None   # 当前选中时间点（方向键微调对象）
        # 鼠标悬停在某条竖线上时，方向键就递给那条线（悬停优先于"上次拖过"）；
        # _last_touch 记录最后一次交互对象，离开竖线后方向键仍按它走。
        self._hover_ab: str | None = None
        self._hover_event: int | None = None
        self._last_touch = "ab"
        self._event_dragging = False         # 拖时间点竖线期间：藏掉悬停十字线
        self._event_drag_timer = QTimer(self)
        self._event_drag_timer.setSingleShot(True)
        self._event_drag_timer.setInterval(250)
        self._event_drag_timer.timeout.connect(
            lambda: setattr(self, "_event_dragging", False))
        self._event_sync = False             # 广播同步时屏蔽 sigPositionChanged
        self._ann_drag: dict | None = None
        self._ann_drag_off = None
        self._measure_items: list[object] = []
        self._extreme_items: list[object] = []
        self._extremes_on = False   # 峰谷值开关：开着时随缩放自动重标
        self._hover_last = 0.0
        self._ab_texts: list = []       # 图内的读数方框
        self._ab_axis_texts: list = []  # 轴刻度行的时间/间隔块（场景项）
        self._ab_axis_pos: list = []    # [(textitem, 数据 x)]
        self._ab_on = False
        self._ab_sync = False       # 程序性 setPos 期间屏蔽拖动回调
        self._ab_last = "a"         # 键盘微调默认 A；拖过哪条就记住哪条
        self._ab_snap_key = None
        self._ab_snap_xs: np.ndarray | None = None
        # 纵轴范围一变，贴在轴线上的时间标签就得跟着挪；拖动时每帧都重建太费
        self._ab_view_timer = QTimer(self)
        self._ab_view_timer.setSingleShot(True)
        self._ab_view_timer.setInterval(120)
        self._ab_view_timer.timeout.connect(self._refresh_ab_marks)

        # 左轴也要用我们自己的 AxisItem：PlotWidget 默认那条在 tickLength=0 时
        # 仍会画出零长度刻度（渲染成贴着轴的小方块），而且线宽改不了
        axis_l = _ValueAxisItem("left")
        axis_l.setPen(pg.mkPen(GRID, width=1))
        axis_l.setTextPen(pg.mkPen(PLOT_FG))
        axis_l.enableAutoSIPrefix(False)
        self._plot.setAxisItems({"left": axis_l})

        self._plot.vb.sigYRangeChanged.connect(self._sync_indeps_to_view)
        self._plot.showAxis("right", False)

        axis = self._new_axis("bottom", "index")
        self._plot.setAxisItems({"bottom": axis})
        self._xkind = "index"
        self._x_date_only = False

        # 「A」是 pyqtgraph 的自动缩放小按钮：鼠标一进子图，它就浮在左下角。
        # 这里缩放全靠框选/滚轮/工具条，那个按钮只会挡住曲线和刻度。
        self._plot.hideButtons()

        self._vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(CURSOR, width=1))
        self._dots = pg.ScatterPlotItem(size=9, pen=pg.mkPen(PLOT_BG, width=1.5))
        # 兄弟子图的"移动点"（自定义横轴 / 3D 之外的同区子图）：按时间行打点
        self._markdot = pg.ScatterPlotItem(size=9, symbol="o")
        self._markdot.setZValue(21)
        self._markdot.setVisible(False)
        self.addItem(self._markdot, ignoreBounds=True)
        self._tseries: dict[str, np.ndarray] = {}   # key -> 与 _data 逐行对齐的时间列
        # 兄弟子图的竖向参考线：光标联动用，自身的光标走 _vline
        self._guide = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen(DIM_LINE, width=1, style=Qt.DashLine)
        )
        for item in (self._vline, self._dots, self._guide):
            item.setZValue(20)
            item.setVisible(False)
            self.addItem(item, ignoreBounds=True)

        # 图例（画在图内，不进 UI 控件）。一条也显示——名字统一放这里，
        # 纵轴标题就不再随变量名长短变宽（那会让并排的子图宽度参差不齐）。
        # 半透明白底 + 可拖动：图例挡曲线时直接拖走，比去改布局快。
        self._legend = self._plot.addLegend(
            offset=(10, 6), labelTextColor=QColor(PLOT_FG), labelTextSize="9pt",
            brush=_alpha_brush(LEGEND_BG, LEGEND_ALPHA),
            pen=pg.mkPen(BORDER, width=1),
            sampleType=_MarkLegendSample,
        )
        self._legend.setZValue(18)
        self._legend.setFlag(QGraphicsItem.ItemIsMovable, True)
        self._legend.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self._legend.setVisible(False)

        # 主/次网格都自己铺（NaN 断开的折线，跟着视野重算）。
        # 不用 AxisItem.setGrid：它会把刻度线延长成网格，刻度线被换成网格
        # 那种淡色，于是"一开网格刻度线就看不见了"；而且线宽无法随子图缩放。
        self._grid_item = pg.PlotDataItem(pen=pg.mkPen(None), connect="finite")
        self._grid_item.setZValue(-6)
        self._grid_item.setVisible(False)
        self.addItem(self._grid_item, ignoreBounds=True)
        self._minor_grid_item = pg.PlotDataItem(pen=pg.mkPen(None), connect="finite")
        self._minor_grid_item.setZValue(-5)
        self._minor_grid_item.setVisible(False)
        self.addItem(self._minor_grid_item, ignoreBounds=True)
        self._tick_sig: dict[str, tuple] = {}
        self._legend_dragging = False
        self._legend_last = None

        self.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self.setFocusPolicy(Qt.StrongFocus)
        self._box = FrameItem(self._plot.vb, pg.mkPen(None))
        self._box.setParentItem(self._plot)

        # 方框几何跟着 ViewBox 走。这两个信号少了任何一个，加曲线（左轴变宽、
        # 底轴变高 → ViewBox 重排）之后框线就会停在旧位置不刷新。
        self._plot.vb.sigResized.connect(self._box.invalidate_geometry)
        self._plot.geometryChanged.connect(lambda *_a: self._box.invalidate_geometry())

        # 缩放/拖动期间：暂关抗锯齿、别广播参考线。见 _mark_busy()。
        self._busy = False
        self._grid_dirty = False
        self._busy_timer = QTimer(self)
        self._busy_timer.setSingleShot(True)
        self._busy_timer.setInterval(220)
        self._busy_timer.timeout.connect(self._end_busy)
        # 缩放（滚轮/框选）之后按新窗口重算 Y：手一停就对齐一次，
        # 拖动过程中不跟着算，免得每一帧都多一趟全量扫描。
        self._yfit_timer = QTimer(self)
        self._yfit_timer.setSingleShot(True)
        self._yfit_timer.setInterval(60)
        self._yfit_timer.timeout.connect(self.fit_y_to_view)
        self._plot.vb.zoom_done.connect(self._arm_yfit)
        # 峰谷值开着时随视野重标：拖动中先攒着，手停再算一趟（和 yfit 同节奏）
        self._extreme_timer = QTimer(self)
        self._extreme_timer.setSingleShot(True)
        self._extreme_timer.setInterval(80)
        self._extreme_timer.timeout.connect(self._re_mark_extremes)
        # 标记点数预算：视野一变就排队数点，手停再算一趟（同 yfit 节奏）
        self._mark_budget_ok = True
        self._mark_timer = QTimer(self)
        self._mark_timer.setSingleShot(True)
        self._mark_timer.setInterval(140)
        self._mark_timer.timeout.connect(self._sync_mark_budget)
        self._plot.vb.sigXRangeChanged.connect(self._on_x_range)
        self._plot.vb.sigYRangeChanged.connect(self._on_y_range)
        # 视窗变了（平移/缩放/改尺寸）→ 轴刻度行上的时间块要重新贴位。
        # 轴下的小块是场景项（不是 ViewBox 子项），不会跟着自动走。
        self._plot.vb.sigYRangeChanged.connect(self._on_ab_view_change)
        self._plot.vb.sigXRangeChanged.connect(self._on_ab_view_change)
        self._plot.vb.sigResized.connect(self._on_ab_view_change)
        self.viewport().installEventFilter(self)

        self.apply_style(self._style)

    # -- 交互态（缩放/拖动） -------------------------------------------
    def _on_x_range(self, _vb, rng) -> None:
        self.range_changed.emit(self, "x", float(rng[0]), float(rng[1]))
        self._sync_ticks("x")
        self._refresh_grids()
        self._arm_extreme_remark()
        self._arm_mark_budget()      # 视野里点数变了，标记该不该画要重新判断
        # 时间点那一列（名字/读数/时刻块）跟着竖线的像素位置走，X 缩放后重排
        self._refresh_event_label_y()

    def _on_y_range(self, _vb, rng) -> None:
        self.range_changed.emit(self, "y", float(rng[0]), float(rng[1]))
        self._sync_ticks("y")
        self._refresh_grids()
        self._arm_extreme_remark()
        self._refresh_event_label_y()

    def _arm_extreme_remark(self) -> None:
        """峰谷值开着 → 视野变了就排队重标；关着就不折腾。"""
        if self._extremes_on:
            self._extreme_timer.start()

    def _re_mark_extremes(self) -> None:
        """防抖到期：只重标、不切开关。"""
        if self._extremes_on:
            self.mark_extremes()

    def _mark_busy(self) -> None:
        """进入"正在缩放"状态：关抗锯齿（渲染快 3~4 倍），停掉参考线广播。"""
        self._busy_timer.start()
        if self._busy:
            return
        self._busy = True
        self._set_curves_antialias(False)

    def wheelEvent(self, ev) -> None:          # noqa: N802 (Qt 命名)
        self._mark_busy()
        super().wheelEvent(ev)
        self._busy_timer.start()
        self._arm_yfit()

    def eventFilter(self, obj, ev) -> bool:    # noqa: N802
        """缩放/拖动的起止与"点一下切活动子图"都从 viewport 上抓。"""
        if obj is self.viewport():
            t = ev.type()
            if t == QEvent.MouseButtonPress:
                if ev.button() == Qt.LeftButton:
                    # 图例可拖动：按在图上时自己接管，别让 ViewBox 开始框选
                    if self._legend.isVisible() and \
                            self._legend.sceneBoundingRect().contains(
                                self.mapToScene(ev.position().toPoint())):
                        self._legend_dragging = True
                        self._legend_last = self.mapToScene(ev.position().toPoint())
                        return True
                    self.activated.emit(self)
                else:
                    # 新的右键动作：先当"没拖过"，否则上一次平移会把
                    # 这一次的右键菜单吃掉
                    self._plot.vb.panned = False
                self._mark_busy()
                self._busy_timer.start()
            elif t in (QEvent.MouseButtonDblClick, QEvent.Wheel):
                self._mark_busy()
                self._busy_timer.start()
            elif t == QEvent.MouseMove:
                if self._legend_dragging and (ev.buttons() & Qt.LeftButton):
                    now = self.mapToScene(ev.position().toPoint())
                    parent = self._legend.parentItem()
                    if parent is not None and self._legend_last is not None:
                        d = parent.mapFromScene(now) - parent.mapFromScene(self._legend_last)
                        # 不能直接 setPos：图例挂在 GraphicsWidgetAnchor 上，
                        # 每次几何变化都会按锚点重置位置（setPos 当场就被盖掉）。
                        # 走 autoAnchor：它会把"最近的角"重新锚到新位置。
                        self._legend.autoAnchor(self._legend.pos() + d)
                    self._legend_last = now
                    return True
                if ev.buttons() & (Qt.LeftButton | Qt.RightButton):
                    self._busy_timer.start()
                    # 拖动中不刷视图：帧率掉一半，像素细节反而看不清
                    self._hide_cursor()
                    self.hovered.emit(self, float("nan"), {})
                else:
                    self._update_ab_cursor(ev.position())
                    # 悬停读数与十字光标：鼠标一动就更新（原来只在 viewport 里
                    # 单独处理按下/松开，移动根本没进来）
                    self._on_mouse_moved(ev.position())
            elif t == QEvent.MouseButtonRelease:
                if self._legend_dragging:
                    self._legend_dragging = False
                    self._legend_last = None
                    return True
                self._busy_timer.start()
            elif t == QEvent.Leave:
                self.unsetCursor()
                self._hide_cursor()
                self.hovered.emit(self, float("nan"), {})
        return super().eventFilter(obj, ev)

    def take_panned(self) -> bool:
        """右键拖动过就返回 True（并清掉标记）：这一下不该弹菜单。"""
        vb = self._plot.vb
        moved = bool(getattr(vb, "panned", False))
        vb.panned = False
        return moved

    def _refresh_grids(self) -> None:
        """拖动/缩放中先不重铺网格：手一停（_end_busy）再补一次。

        网格只是背景，挪动时晚 200ms 对齐没人看得出来；但每帧重算刻度值
        再 setData 一遍，几十条线也够占一帧的几毫秒。
        """
        if self._busy:
            self._grid_dirty = True
        else:
            self._update_grids()

    def _end_busy(self) -> None:
        if not self._busy:
            return
        self._busy = False
        self._set_curves_antialias(True)
        if getattr(self, "_grid_dirty", False):
            self._grid_dirty = False
            self._update_grids()

    def is_busy(self) -> bool:
        return self._busy

    def _set_curves_antialias(self, on: bool) -> None:
        """on=True 恢复成全局默认（通常开着），False 走快速路径。"""
        want = bool(pg.getConfigOption("antialias")) if on else False
        for item in self._curves.values():
            item.opts["antialias"] = want
            curve = getattr(item, "curve", None)
            if curve is not None:
                curve.opts["antialias"] = want
                curve.update()
            sc = getattr(item, "scatter", None)
            if sc is not None:
                sc.opts["antialias"] = want
                sc.update()

    # -- 样式 ----------------------------------------------------------
    def _new_axis(self, side: str, kind: str) -> pg.AxisItem:
        # 北京时间的列（BJTimeInt）在数值上是一个巨大的时间戳，要按 hh:mm:ss 读
        if kind == "time" and _is_bj_time_col(getattr(self, "_xlabel", "")):
            axis = _ClockAxisItem(side)
        elif kind == "time":
            axis = _DateAxisItem(orientation=side)
        else:
            axis = _ValueAxisItem(side)
        axis.setPen(pg.mkPen(GRID, width=1))
        axis.setTextPen(pg.mkPen(PLOT_FG))
        # 关掉 SI 前缀：轴标题里没有单位，光一个 (×0.001) 只会让人看不懂；
        # 更要紧的是底部读数始终是原始值，轴上一缩就对不上了。
        axis.enableAutoSIPrefix(False)
        return axis

    def left_axis(self) -> pg.AxisItem:
        return self._plot.getAxis("left")

    def _base_left_need(self) -> int:
        """主左轴本身需要多宽（不含独立轴）。"""
        ax = self.left_axis()
        if not ax.isVisible():
            return 0
        style = ax.style
        fm = QFontMetrics(style["tickFont"])
        h = max(40.0, float(ax.geometry().height()))
        y0, y1 = self._plot.vb.viewRange()[1]
        widest = 0
        try:
            # 对数轴的刻度是 10 的幂，tickValues/tickStrings 内部会自己换算
            for spacing, vals in ax.tickValues(y0, y1, h):
                for text in ax.tickStrings(vals, ax.autoSIPrefixScale * ax.scale, spacing):
                    if text:
                        widest = max(widest, fm.horizontalAdvance(text))
        except (ValueError, TypeError, IndexError):
            widest = 0
        if widest <= 0:
            widest = int(ax.textWidth)
        # 显示中的纵轴标题：自定义标题在 _ytitle（右击"更改标题"填的），
        # 样式里的默认标题在 _style.y_label。任一非空都要给它留宽度，
        # 否则固定轴宽时 pyqtgraph 不占位，标题就压在刻度数字上。
        title_on = self._ytitle or (self._style.y_label if self._style.axis_labels else "")
        if title_on and getattr(ax, "label", None) is not None:
            try:
                widest += int(ax.label.boundingRect().height() * 0.8)
            except RuntimeError:
                pass
        return int(widest + max(0, int(style["tickLength"]))
                   + int(style["tickTextOffset"][0]) + 4)

    def left_axis_need(self) -> int:
        """主左轴 + 每条独立轴占一条竖带。"""
        n = len(self._visible_indep_keys()) if hasattr(self, "_curves") else 0
        return self._base_left_need() + (56 * n + 6 if n else 0)

    def paintEvent(self, ev) -> None:        # noqa: N802
        super().paintEvent(ev)
        self._paint_indep_strips()

    def _indep_ticks(self, rlo: float, rhi: float) -> tuple[np.ndarray, str]:
        """1/2/5×10^k 的规整刻度（和原纵轴同一套审美），整数优先。"""
        span = float(rhi) - float(rlo)
        if not np.isfinite(span) or span <= 0:
            return np.array([]), "{:.0f}"
        raw = span / 5.0
        mag = 10.0 ** np.floor(np.log10(raw))
        norm = raw / mag
        nice = 1.0 if norm <= 1.0 else (2.0 if norm <= 2.0 else
                                        (5.0 if norm <= 5.0 else 10.0))
        step = nice * mag
        start_v = np.ceil(rlo / step) * step
        ticks = np.arange(start_v, rhi + step * 0.5, step)
        ticks = ticks[(ticks >= rlo - 1e-9) & (ticks <= rhi + 1e-9)]
        if step >= 1.0:
            fmt = "{:.0f}"
        else:
            dec = max(1, int(np.ceil(-np.log10(step))))
            fmt = "{:." + str(min(4, dec)) + "f}"
        return ticks, fmt

    def _indep_label(self, key: str) -> str:
        """独立轴名称：和图例完全同一套前缀规则。"""
        name, tag = self._meta.get(key, (key, ""))
        return f"{tag}/{name}" if (self._style.legend_tag and tag) else name

    def _paint_indep_strips(self) -> None:
        """在主左轴左侧画多条独立 Y 轴：曲线颜色 + 曲线名。"""
        if not hasattr(self, "_plot") or not hasattr(self, "_curves"):
            return
        keys = self._visible_indep_keys()
        if not keys:
            return
        r = self._plot.vb.sceneBoundingRect()
        tl = self.mapFromScene(r.topLeft())
        br = self.mapFromScene(r.bottomRight())
        left, top, bottom = tl.x(), tl.y(), br.y()
        if bottom <= top:
            return
        base = max(24, self._base_left_need())
        strip = 56
        fam = self._style.font_family or QApplication.font().family()
        tick_font = QFont(fam)
        tick_font.setPointSize(self.eff_font_pt())
        tick_font.setBold(self._style.font_bold)
        tick_font.setItalic(self._style.font_italic)
        name_font = QFont(tick_font)
        fm = QFontMetrics(tick_font)
        nfm = QFontMetrics(name_font)
        (lo, hi) = self._plot.vb.viewRange()[1]
        if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
            return
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing, True)
        try:
            for i, key in enumerate(keys):
                color = QColor(self._color.get(key, PLOT_FG))
                x = left - base - i * strip - 8
                p.setPen(QPen(color, 1.2))
                p.drawLine(int(x), int(top), int(x), int(bottom))
                rng = self._indep_raw.get(key)
                if rng is None:
                    continue
                rlo, rhi = rng
                if abs(rhi - rlo) < 1e-12:
                    continue
                p.setFont(tick_font)
                p.setPen(QPen(color, 1))
                ticks, fmt = self._indep_ticks(rlo, rhi)
                tick_w = 0
                texts: list[tuple[float, str]] = []
                for v in ticks:
                    vv = 0.0 if abs(float(v)) < 1e-6 else float(v)
                    text = fmt.format(vv)
                    texts.append((float(v), text))
                    tick_w = max(tick_w, fm.horizontalAdvance(text))
                for v, text in texts:
                    disp = lo + (v - rlo) * (hi - lo) / (rhi - rlo)
                    yy = top + (hi - disp) / (hi - lo) * (bottom - top)
                    if yy < top + 1 or yy > bottom - 1:
                        continue
                    p.drawLine(int(x) - 3, int(yy), int(x), int(yy))
                    p.drawText(int(x) - 6 - fm.horizontalAdvance(text),
                               int(yy + fm.ascent() * 0.35), text)
                # 曲线名竖排在轴带左侧中央：名字再长也不会横向越界
                avail = max(20, int(bottom - top - 16))
                label = nfm.elidedText(self._indep_label(key), Qt.ElideRight, avail)
                # 名称贴紧刻度左缘，而不是固定在轴带最左端
                cx = max(8.0 + nfm.height() / 2.0,
                         x - 8 - tick_w - 7)
                p.save()
                p.translate(cx, (top + bottom) / 2.0)
                p.rotate(-90)
                p.setFont(name_font)
                p.setPen(QPen(color, 1))
                p.drawText(int(-nfm.horizontalAdvance(label) / 2.0),
                           int(nfm.ascent() * 0.35), label)
                p.restore()
        finally:
            p.end()

    def _base_font_pt(self) -> float:
        """相对字号的基准（pt）：随子图尺寸走。"""
        d = max(120, min(self.width(), self.height()))
        return max(7.0, min(15.0, 1.15 * d ** 0.34))

    def _base_lw(self) -> float:
        """相对线宽的基准（px）：随子图尺寸走，粗细观感一致。"""
        d = max(120, min(self.width(), self.height()))
        return max(2.4, min(7.8, 3.6 * (d / 500.0) ** 0.34))

    def eff_font_pt(self) -> int:
        return max(6, round(self._base_font_pt() * self._style.font_size / 100.0))

    def eff_line_width(self) -> float:
        return max(0.3, round(self._base_lw() * self._style.line_width / 100.0, 2))

    def apply_style(self, style: PlotStyle) -> None:
        """字体、网格、边框、轴标签、对数、线宽，一次全套。"""
        self._style = replace(style)
        fam = style.font_family or QApplication.font().family()
        tick_font = QFont(fam)
        tick_font.setPointSize(self.eff_font_pt())
        tick_font.setBold(style.font_bold)
        tick_font.setItalic(style.font_italic)

        axis_lw = max(1.0, self._rel_lw())
        for side in ("left", "bottom"):
            ax = self._plot.getAxis(side)
            # 日期轴的月/日/时是多级文字（maxTextLevel 掐成 0 会一个都不显示）；
            # 数值轴和北京时间轴只有一级，保持 0 免得次刻度也标数字。
            date_axis = (isinstance(ax, pg.DateAxisItem)
                         and not isinstance(ax, _ClockAxisItem))
            ax.setStyle(tickFont=tick_font, tickTextOffset=3,
                        maxTextLevel=2 if date_axis else 0)
            ax.setPen(pg.mkPen(GRID, width=axis_lw))
            ax.setTextPen(pg.mkPen(PLOT_FG))
            ax.enableAutoSIPrefix(False)

        gx, gy = style.with_grid_lines()
        self._apply_grid(gx, gy, style.grid_alpha)
        self._sync_ticks()
        self._update_grids()
        self._apply_box_pen()

        # 轴标题的字号/字形跟随样式；不显示时传空串。
        # 注意：轴标题和图例走两条渲染路径——AxisItem.labelString() 把这里的
        # 键值对直接拼成 <span style='k: v'>，必须是 CSS 键名（font-size 等）；
        # 而 LegendItem 的 LabelItem.setText 只认 family/size/bold/italic。
        # 拿错了键名 Qt 富文本不认，会退回默认的大号衬线体。
        # 字体名里常有空格，CSS 里要引起来；外层属性用的是单引号，
        # 内层只能用双引号——单引号会把 style 属性拦腰截断
        self._label_kw = {
            "font-family": f'"{fam}"',
            "font-size": f"{max(7, self.eff_font_pt() + 1)}pt",
            "color": PLOT_FG,
            "font-weight": "bold" if style.font_bold else "normal",
            "font-style": "italic" if style.font_italic else "normal",
        }
        self._legend.setLabelTextSize(f"{max(7, self.eff_font_pt())}pt")
        # 图例显示名变了要当场重建（见 _refresh_legend 的签名：里面直接放着
        # 最终那行字，名字一改签名一定不同，不必在这里无脑清缓存——换主题、
        # 调字号都会走到这里，无条件重建会让每次换主题多花好几百毫秒）。
        self._refresh_labels()
        self.set_title(self._title)     # 标题字号跟着样式走

        log_now = bool(style.log_y)
        if log_now != self._log_on:
            self._log_on = log_now
            self._plot.setLogMode(x=False, y=log_now)
        if log_now:
            self._plot.enableAutoRange(axis="y")
        self._apply_pens()
        self._apply_symbols()        # 数据点标记：开关/形状/大小都跟着样式重设
        # 刚打开标记时立刻按当前视野判一次点数（别让密集标记先闪一帧）
        self._sync_mark_budget()
        self._refresh_vline_pens()   # 标记竖线宽随子图尺寸/样式更新

    def refresh_theme(self) -> None:
        """切主题后就地重刷：底色、坐标轴、图例、标记、标注与读数框。

        曲线颜色刻意不动——那是数据的身份，不属于界面主题；只有底色、文字、
        辅助线与方框跟着换。否则每换一次主题，用户认曲线的颜色就全乱了。
        """
        self.setBackground(PLOT_BG)
        self.apply_style(self._style)        # 轴笔/字色、网格、框线、标题、曲线笔
        self._legend.setLabelTextColor(QColor(PLOT_FG))
        self._legend.setBrush(_alpha_brush(LEGEND_BG, LEGEND_ALPHA))
        self._legend.setPen(pg.mkPen(BORDER, width=1))
        self._dots.setPen(pg.mkPen(MARKER_OUTLINE, width=1.5))
        self._refresh_vline_pens()
        # 时间点竖线的名字框、读数框与时刻块
        size = max(7, self.eff_font_pt() - 1)
        for entry in self._event_items:
            lab = entry.get("label")
            if lab is not None:
                lab.fill = _label_brush(235)
                lab.update()
            for item in entry.get("readings") or []:
                item.fill = _label_brush(235)
                item.update()
            dots = entry.get("dots")
            if dots is not None:
                dots.setPen(pg.mkPen(MARKER_OUTLINE, width=1.2))
            ax = entry.get("axis")
            if ax is not None:
                ax.fill = _alpha_brush(AXIS_CHIP_BG, 245)
                ax.setHtml(f"<span style='font-size:{size}pt; color:{AXIS_CHIP_FG}'>"
                           f"{self._ab_fmt_x(entry['x'])}</span>")
                ax.fill = _alpha_brush(AXIS_CHIP_BG, 245)
                ax.update()
        # 文字标注：选中态保留强调色边框
        for entry in self._ann_items:
            sel = entry is self._selected_ann
            lab = entry["label"]
            lab.border = pg.mkPen(ACCENT if sel else ANN_BORDER,
                                  width=2.0 if sel else 1.0)
            lab.fill = _sel_brush(245) if sel else _label_brush(245)
            lab.setHtml(self._ann_html(entry["ann"]))
            lab.update()
        for lab in self._hover_labels.values():
            lab.fill = _label_brush(235)
            lab.update()
        if self._extremes_on:
            self.mark_extremes()             # 峰谷值文字块按新底色重建
        self._refresh_ab_marks()             # A/B 读数框、轴下时间块
        self.update()

    def _size_key(self) -> tuple[int, int]:
        return (self.width(), self.height())

    def _rel_lw(self) -> float:
        """线宽基准（px）：随子图尺寸走，和字号用同一个指数。"""
        key = self._size_key()
        if getattr(self, "_lw_key", None) != key:
            d = max(120.0, float(min(key)))
            self._lw_key = key
            self._lw_val = max(1.0, min(2.6, 1.5 * (d / 500.0) ** 0.34))
        return self._lw_val

    def _vline_lw(self) -> float:
        """标记竖线统一线宽（px）：随子图大小相对调整，至少 1.2 保证可见。"""
        return max(1.2, self._rel_lw())

    def _refresh_vline_pens(self) -> None:
        """子图尺寸/样式变化后，重设所有标记竖线的 pen（颜色不变，只调宽）。"""
        lw = self._vline_lw()
        # 十字光标（实时辅助线）与兄弟图参考线
        for attr in ("_vline", "_guide"):
            item = getattr(self, attr, None)
            if item is not None:
                col = CURSOR if attr == "_vline" else DIM_LINE
                item.setPen(pg.mkPen(col, width=lw))
        # A/B 游标记线：实线，hover 加粗
        for attr, col in (("_ab_a", AB_A), ("_ab_b", AB_B)):
            line = getattr(self, attr, None)
            if line is not None:
                line.setPen(pg.mkPen(col, width=lw, style=Qt.SolidLine))
                line.setHoverPen(pg.mkPen(col, width=lw * 2.0))
        # 时间点竖线：间隔较大的虚线；简化模式保持透明（只留交点圆点与读数框）
        for entry in self._event_items:
            col = QColor(entry.get("color", EVENT_COLOR))
            if entry.get("simple"):
                col.setAlpha(0)
            entry["line"].setPen(pg.mkPen(col, width=lw, dash=[9, 6]))
            dots = entry.get("dots")
            if dots is not None:
                dots.setPen(pg.mkPen(MARKER_OUTLINE, width=1.2))

    def _tick_len_px(self) -> int:
        """刻度线长度（px）：小格子短一点，单格长一点。"""
        key = self._size_key()
        if getattr(self, "_tk_key", None) != key:
            d = max(120.0, float(min(key)))
            self._tk_key = key
            self._tk_val = int(round(max(4.0, min(9.0, 7.0 * (d / 500.0) ** 0.34))))
        return self._tk_val

    def _apply_grid(self, gx: bool, gy: bool, alpha: float) -> None:
        """网格自己画（见 _update_grids）；这里只关掉 AxisItem 自带的网格。"""
        for side in ("bottom", "left"):
            self._plot.getAxis(side).setGrid(False)
        self._update_grids()

    def _axis_span(self, side: str):
        """该轴当前的 (lo, hi, 像素长度)：算刻度密度用。"""
        lo, hi = self._plot.vb.viewRange()[0 if side == "bottom" else 1]
        ax = self._plot.getAxis(side)
        geo = ax.geometry()
        length = geo.width() if side == "bottom" else geo.height()
        return float(lo), float(hi), max(40.0, float(length))

    @staticmethod
    def _nice_major(span: float, length_px: float) -> float:
        """按视野跨度与像素长度挑一个"好看"的主刻度间距（1/2/2.5/5 ×10^k）。"""
        if not np.isfinite(span) or span <= 0 or length_px <= 0:
            return 0.0
        target = max(2.0, length_px / 80.0)      # 大约每 80px 一个主刻度
        raw = span / target
        mag = 10.0 ** math.floor(math.log10(raw))
        step = mag
        for m in (1.0, 2.0, 2.5, 5.0, 10.0):
            step = m * mag
            if span / step <= target:
                break
        return step

    def _sync_ticks(self, axis: str | None = None) -> None:
        """按样式设置刻度线级别：无 / 主 / 主+次。"""
        mode = getattr(self._style, "ticks", "major")
        tick_len = self._tick_len_px()
        sides = ("bottom",) if axis == "x" else ("left",) if axis == "y" else ("bottom", "left")
        for side in sides:
            ax = self._plot.getAxis(side)
            lo, hi, length = self._axis_span(side)
            if isinstance(ax, pg.DateAxisItem) and not isinstance(ax, _ClockAxisItem):
                # 日期轴自己算刻度（且首帧前没有 fontMetrics），只控制长度
                sig = (mode, "date", tick_len)
                if self._tick_sig.get(side) == sig:
                    continue
                self._tick_sig[side] = sig
                ax.setStyle(tickLength=0 if mode == "none" else tick_len)
                continue
            major = self._nice_major(abs(float(hi) - float(lo)), length)
            sig = (mode, round(major, 9), int(length // 8), tick_len)
            if self._tick_sig.get(side) == sig:
                continue
            self._tick_sig[side] = sig
            if mode == "none":
                ax.setStyle(tickLength=0)
                ax.setTickSpacing()
                continue
            ax.setStyle(tickLength=tick_len)
            if major <= 0 or not np.isfinite(major):
                ax.setTickSpacing()
            elif mode == "both":
                ax.setTickSpacing(levels=[(major, 0.0), (major / 5.0, 0.0)])
            else:
                ax.setTickSpacing(levels=[(major, 0.0)])

    def _tick_levels(self, side: str):
        """该轴当前的 (主刻度值表, 次刻度值表)；取不到就给空表。"""
        ax = self._plot.getAxis(side)
        lo, hi, length = self._axis_span(side)
        try:
            levels = ax.tickValues(lo, hi, length)
        except (ValueError, TypeError, AttributeError):
            levels = []
        major = [float(v) for v in levels[0][1]] if levels else []
        if len(levels) >= 2:
            minor = [float(v) for v in levels[1][1]]
        elif levels:
            step = float(levels[0][0]) / 5.0
            first = np.ceil(lo / step) * step
            minor = [float(v) for v in np.arange(first, hi + step * 0.5, step)]
        else:
            minor = []
        return major, minor

    def _update_grids(self) -> None:
        """自己铺主/次网格线。"""
        if not hasattr(self, "_grid_item"):
            return
        mode = getattr(self._style, "grid", "major")
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        if mode == "none":
            for it in (self._grid_item, self._minor_grid_item):
                it.setVisible(False)
            return

        bx, mx = self._tick_levels("bottom")
        by, my = self._tick_levels("left")
        lw = self._rel_lw()
        alpha = float(getattr(self._style, "grid_alpha", 0.25))

        def segments(xs, ys):
            px: list[float] = []
            py: list[float] = []
            for x in xs:
                if x0 <= x <= x1:
                    px += [x, x, np.nan]
                    py += [y0, y1, np.nan]
            for y in ys:
                if y0 <= y <= y1:
                    px += [x0, x1, np.nan]
                    py += [y, y, np.nan]
            return px, py

        def paint(item, xs, ys, a, width):
            px, py = segments(xs, ys)
            col = QColor(GRID)
            col.setAlphaF(max(0.04, min(0.9, a)))
            item.setPen(pg.mkPen(col, width=max(0.6, width)))
            if px:
                item.setData(px, py)
            item.setVisible(bool(px))

        paint(self._grid_item, bx, by, alpha, lw * 0.9)
        if mode == "both":
            paint(self._minor_grid_item, mx, my, alpha * 0.55, lw * 0.6)
        else:
            self._minor_grid_item.setVisible(False)

    def _apply_box_pen(self) -> None:
        """坐标框线：这条线就是子图的边界，灰色即可。"""
        # ViewBox 自带的 border 以边界为中线，贴不准轴线，关掉
        self._plot.vb.border = None
        self._plot.vb.borderRect.setPen(pg.mkPen(None))
        pen = pg.mkPen(GRID, width=1)
        self._box.set_frame_pen(pen if self._style.box else pg.mkPen(None))

    def _visible_items(self) -> list[tuple[str, pg.PlotDataItem]]:
        return [(k, it) for k, it in self._curves.items() if it.isVisible()]

    def _refresh_labels(self) -> None:
        """轴标题：纵轴默认留空，横轴用所选的列名；人工填过的优先。"""
        kw = getattr(self, "_label_kw", {})
        show = self._style.axis_labels
        if self._stacked:
            left = "归一化（堆叠）" if show else ""
        else:
            left = self._style.y_label if show else ""
        if self._ytitle:
            # 人工写的标题就是用户明确要显示的东西，不受"轴标题"开关牵制
            left = self._ytitle
        bottom = self._xtitle or (self._xlabel if show else "")
        self._plot.setLabel("left", left, **kw)
        self._plot.setLabel("bottom", bottom, **kw)
        axis = self._plot.getAxis("left")
        if axis is not None:
            axis.setStyle(showValues=not self._stacked)
        self._refresh_legend()

    def set_axis_titles(self, x_title: str = "", y_title: str = "") -> None:
        """人工指定的横/纵轴标题；空串表示回到自动那个。"""
        self._xtitle = (x_title or "").strip()
        self._ytitle = (y_title or "").strip()
        self._refresh_labels()

    def auto_axis_titles(self) -> tuple[str, str]:
        """当前自动算出来的 (横轴标题, 纵轴标题)：对话框里做占位提示用。"""
        if self._stacked:
            left = "归一化（堆叠）"
        else:
            left = self._style.y_label or ""
        return self._xlabel or "", left

    def _refresh_legend(self) -> None:
        """图例跟着可见集合走，一条也显示；集合没变就不动它。"""
        items = self._visible_items()
        tag_on = bool(self._style.legend_tag)
        st = self._style
        # 签名里放**有效字号**而不是百分比：布局变了有效 pt 跟着变，
        # 百分比不变——签名若用百分比，图例会在早退分支里保留旧字号，
        # 先后两次重建的条目就会一大小小
        style_sig = (st.font_family, round(self.eff_font_pt(), 1),
                     st.font_bold, st.font_italic)
        # 签名里直接放"要显示的那行字"，而不是只放 tag_on 开关：显示名的
        # 来源有两处（开关、以及数据名本身什么时候才拿得到），只比开关时
        # 一旦这两处不同步就会漏重建——图例看着不动，非要等下一次缩放
        # 触发的 refresh 才刷新。
        pairs: list[tuple[str, pg.PlotDataItem, str]] = []
        for k, item in items:
            name, tag = self._meta.get(k, (k, ""))
            pairs.append((k, item, f"{tag}/{name}" if (tag_on and tag) else name))
        sig = (style_sig, tuple((k, text) for k, _it, text in pairs))
        if sig == self._legend_sig and self._legend.isVisible() == bool(items):
            return
        self._legend_sig = sig
        self._legend.clear()
        if not items:
            self._legend.setVisible(False)
            return
        for _k, item, text in pairs:
            self._legend.addItem(item, text)
        # 图例文字的字体/字形/字号。注意 LabelItem.setText 只认
        # family / size / bold / italic 这四个键（"font-family" 那种
        # CSS 键名放进去永远不渲染）；且 opts 改完必须重新 setText
        # 才会重建 HTML——只 setAttr 不 setText 是改不动显示的。
        fam = st.font_family or QApplication.font().family()
        size_css = f"{max(7, self.eff_font_pt())}pt"
        for _sample, label in self._legend.items:
            label.setAttr("family", fam)
            label.setAttr("size", size_css)
            label.setAttr("bold", bool(st.font_bold))
            label.setAttr("italic", bool(st.font_italic))
            label.setText(label.text)
        self._legend.setVisible(True)
        # 文字变长变短都要立刻重排：只靠 update() 时，图例盒子的尺寸有时
        # 要等下一次视野变化才跟着改，看着就像"设置没生效"。
        layout = getattr(self._legend, "layout", None)
        if layout is not None:
            layout.activate()
        self._legend.update()

    def set_title(self, text: str) -> None:
        """子图标题。默认空——不显示"子图 3"这种占位字样，只在人工命名后出现。"""
        self._title = (text or "").strip()
        if not self._title:
            # 必须用 setTitle(None)：传空串时 pyqtgraph 仍把标题行定死成 30px，
            # 图上就空出一条白带，坐标框上边也就碰不到格子边了。
            # （setTitle(None) 才会把 row0 固定高度和 LabelItem 上限一起清 0。）
            self._plot.setTitle(None)
            return
        size = max(8, self.eff_font_pt() + 3)
        self._plot.setTitle(self._title, color=PLOT_FG, size=f"{size}pt",
                            bold=self._style.font_bold,
                            italic=self._style.font_italic)

    def set_x_axis(self, kind: str, label: str,
                    date_only: bool = False) -> None:
        """切换横轴类型（序号/数值/日期）。类型不变时只更新标签。"""
        self._xlabel = label
        self._x_date_only = bool(date_only) and kind == "time"
        if kind != self._xkind:
            axis = self._new_axis("bottom", kind)
            self._plot.setAxisItems({"bottom": axis})
            self._xkind = kind
            self.apply_style(self._style)     # 新轴要重新上样式
        else:
            self._refresh_labels()

    # -- 曲线 ----------------------------------------------------------
    def _pen(self, key: str):
        w = self.eff_line_width()
        color = QColor(self._color.get(key, PALETTE[0]))
        ls = _LS2QT.get(self._lstyle.get(key, "solid"), Qt.SolidLine)
        if self._highlight is None:
            return pg.mkPen(color, width=w, style=ls)
        if key == self._highlight:
            return pg.mkPen(color, width=w * 2.0, style=ls)
        color.setAlphaF(0.14)
        return pg.mkPen(color, width=max(0.6, w * 0.7), style=ls)

    def _apply_pens(self) -> None:
        for k, item in self._curves.items():
            item.setPen(self._pen(k))

    # -- 数据点标记 ----------------------------------------------------
    # 直接用 PlotDataItem 自带的 symbol：一个 item 一条曲线，开关/形状/大小
    # 都随 setData 一起走，不用另铺散点层，也不必维护"图层跟显隐"。
    def eff_mark_size(self) -> float:
        """标记直径（px）：跟线宽用同一条缩放曲线，多格布局下大小才协调。"""
        # 2.7 倍线宽：100% 时约 9~10px。自带 symbol 是逐点画的，太小就只剩
        # "线上的毛刺"，形状白搭；这个口径一眼能分出方/圆/三角/菱形。
        return max(3.0, round(self._base_lw() * 2.7
                              * self._style.mark_size / 100.0, 2))

    def _mark_of(self, key: str) -> str:
        """这条曲线该画什么形状：显式设过就用，没设过在本格里轮换。

        轮换只在"没被显式占用的形状"里转，所以后加进来的曲线（更改曲线里
        添加、派生、频谱……来不及走 _assign_colors）也不会全挤在同一个
        空心圆上。排在前面的自动曲线先挑，去掉一条不会让后面的全体跳档。
        """
        m = self._mark.get(key)
        if m:
            return m
        keys = list(self._curves)
        pos = keys.index(key) if key in keys else 0
        taken = {self._mark.get(k) for k in keys if self._mark.get(k)}
        free = [s for s in _MARK_CYCLE if s not in taken] or list(_MARK_CYCLE)
        i = sum(1 for k in keys[:pos] if not self._mark.get(k))
        return free[i % len(free)]

    def _apply_symbol(self, key: str) -> None:
        """把当前标记样式落到一条曲线上；总开关关掉就是清空 symbol。

        "画不画点"分两层：`_style.marks` 是用户的开关，`_mark_budget_ok` 是
        当前视野的点数是否还在上限内（缩放时实时更新）。图例里的形状不看
        第二层——无论点有没有被临时藏起来，图例都按形状画。
        """
        item = self._curves.get(key)
        if item is None:
            return
        if not self._style.marks:
            item._legend_mark = None
            if item.opts.get("symbol") is not None:
                item.setSymbol(None)
            return
        symbol, filled = _mark_parts(self._mark_of(key))
        color = QColor(self._color.get(key, PALETTE[0]))
        pen = pg.mkPen(MARKER_OUTLINE if filled else color,
                       width=max(1.0, self._rel_lw() * 0.8))
        brush = pg.mkBrush(color if filled else None)
        # 图例样例只有 20px 高，按曲线上那套直径会顶出框；压到 7~12px
        item._legend_mark = (symbol,
                             min(12.0, max(7.0, self.eff_mark_size() * 0.9)),
                             pen, brush)
        if not self._mark_budget_ok:
            if item.opts.get("symbol") is not None:
                item.setSymbol(None)
            return
        item.setSymbol(symbol)
        item.setSymbolSize(self.eff_mark_size())
        item.setSymbolBrush(brush)
        item.setSymbolPen(pen)

    def _apply_symbols(self) -> None:
        for key in list(self._curves):
            self._apply_symbol(key)
        legend = getattr(self, "_legend", None)
        if legend is not None:
            legend.update()          # 样例的线/形状是 paint 时现读的，催一次重绘

    # -- 标记点数预算（随视野实时判断） --------------------------------
    def _arm_mark_budget(self) -> None:
        """视野/数据变了：排队数一次点，超上限就把点藏起来，缩回去再放出来。"""
        if self._style.marks and hasattr(self, "_mark_timer"):
            self._mark_timer.start()

    def _sync_mark_budget(self) -> None:
        """按**当前可视范围**的点数决定这一屏画不画标记。"""
        if not self._style.marks:
            self._mark_budget_ok = True
            return
        n = self.visible_point_count()
        ok = n <= MARK_POINT_MAX
        if ok == self._mark_budget_ok:
            return
        self._mark_budget_ok = ok
        self._apply_symbols()
        if not ok:
            win = self.window()
            if hasattr(win, "_flash"):
                win._flash(
                    f"当前视野约 {n:,} 个点，超过标记上限 "
                    f"{MARK_POINT_MAX:,}，已暂时隐藏数据点标记（放大后自动恢复）",
                    6000,
                )

    def y_view(self) -> tuple[float, float]:
        """当前纵轴显示范围：改样式前存一下，改完原样还回去。"""
        _x, (lo, hi) = self._plot.vb.viewRange()
        return float(lo), float(hi)

    def restore_y_view(self, span: tuple[float, float]) -> None:
        """把纵轴放回改样式之前的范围（横轴不动，也不重算量程）。"""
        lo, hi = span
        if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
            return
        cur = self.y_view()
        if abs(cur[0] - lo) < 1e-12 and abs(cur[1] - hi) < 1e-12:
            return
        self._plot.setYRange(lo, hi, padding=0)

    def visible_point_count(self) -> int:
        """**当前横轴窗口里**、可见曲线上的采样点数。

        数据点标记是逐点画的，要不要开只看"眼下这一屏有多少个点"——
        全部数据的点数没有意义：十万行的数据缩到一段里，照样只有几百个点。
        """
        (x0, x1) = self._plot.vb.viewRange()[0]
        if not (np.isfinite(x0) and np.isfinite(x1)):
            return 0
        if x1 < x0:
            x0, x1 = x1, x0
        total = 0
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None:
                continue
            xs = np.asarray(pair[0], dtype=float)
            ys = np.asarray(self._disp.get(key, pair[1]), dtype=float)
            n = min(xs.size, ys.size)
            if n == 0:
                continue
            xs, ys = xs[:n], ys[:n]
            if self._xsorted.get(key, False):
                # 绝大多数数据是按时间递增的，二分比全量比较快得多
                i0 = int(np.searchsorted(xs, x0, side="left"))
                i1 = int(np.searchsorted(xs, x1, side="right"))
                total += int(np.count_nonzero(np.isfinite(ys[i0:i1])))
            else:
                win = (xs >= x0) & (xs <= x1)
                total += int(np.count_nonzero(win & np.isfinite(ys)))
        return total

    def set_curve(
        self, key: str, x: np.ndarray, y: np.ndarray, color: str,
        name: str, tag: str = "", sig: tuple | None = None,
        lstyle: str = "solid", breaks: np.ndarray | None = None,
        disp: np.ndarray | None = None, mark: str = "",
    ) -> None:
        """喂一条曲线（有就更新、没有就新建）。"""
        if y.size == 0:
            self.hide_curve(key)
            return
        self._color[key] = color
        self._lstyle[key] = lstyle
        self._mark[key] = mark
        if self._meta.get(key) != (name, tag):
            # 显示名（列名 / 数据组名）变了：把图例签名作废，下一次刷新一定重建。
            # 只在这一处作废，是因为换主题、改字号都会经过 apply_style，那里
            # 无脑清签名会让每次换主题白白重建一遍图例。
            self._legend_sig = ()
        self._meta[key] = (name, tag)
        item = self._curves.get(key)
        if item is None:
            # 顺序要紧：先建空 item 入图，再 setData。
            # 带着数据 addItem 时，itemChange 会在父链连到 ViewBox 之前就触发
            # viewRangeChanged → _getDisplayDataset，此时 getViewBox() 退化成
            # 返回 PlotWidget，而它没有 autoRangeEnabled，直接 AttributeError。
            item = pg.PlotDataItem()
            self.addItem(item)
            item.setDownsampling(auto=True, method="peak")
            item.setClipToView(True)
            self._curves[key] = item
            if self._busy:
                # 正在缩放时新建的曲线也要走快速路径，否则一帧就回到 200ms
                self._set_curves_antialias(False)
        yd_src = np.asarray(y if disp is None else disp, dtype=float)
        self._base_disp[key] = yd_src
        self._breaks[key] = breaks
        if breaks is not None and len(breaks) and x.size:
            # 断点处插 NaN：pyqtgraph 在非有限点上断开折线，不会把被筛掉的
            # 那段连成一条假直线。插入的是副本，_data 仍存紧凑数组。
            xd = np.insert(np.asarray(x, dtype=float), breaks, np.nan)
            yd = np.insert(yd_src, breaks, np.nan)
        else:
            xd, yd = x, yd_src
        item.setData(xd, yd, pen=self._pen(key))
        item.setVisible(True)
        if self._busy:
            # setData 会拿 PlotDataItem 自己的 opts 覆盖 curve.opts，
            # 缩放中刷新曲线就得补一刀，否则抗锯齿又开回来了。
            item.opts["antialias"] = False
            curve = getattr(item, "curve", None)
            if curve is not None:
                curve.opts["antialias"] = False
        # 记原始数组：clipToView 打开时 item.getData() 只给可视窗口内的片段，
        # 拿它算读数会在窗口边缘取错点。
        self._data[key] = (x, y)
        self._disp[key] = yd_src
        # setData 之后补一刀 symbol：新 item 还没设过，旧 item 也可能因为
        # 形状/大小/开关变了要与时俱进。
        self._apply_symbol(key)
        self._arm_mark_budget()
        finite = yd_src[np.isfinite(yd_src)]
        if finite.size:
            self._yrange[key] = (float(finite.min()), float(finite.max()))
        else:
            self._yrange[key] = (0.0, 1.0)
        self._xrange[key] = (float(np.min(x)), float(np.max(x)))
        self._xsorted[key] = bool(x.size < 3 or np.all(np.diff(x) >= 0))
        self._drawn[key] = sig

    def disp_y(self, key: str, x: float, raw: float) -> float:
        """取某条曲线在 x 附近的显示 y（归一化/堆叠后）；查不到就回原始值。"""
        pair = self._data.get(key)
        arr = self._disp.get(key)
        if pair is None or arr is None or pair[0].size == 0 or arr.size != pair[0].size:
            return raw
        xs = pair[0]
        i = int(np.searchsorted(xs, x))
        i = min(max(i, 0), xs.size - 1)
        if i > 0 and abs(xs[i - 1] - x) < abs(xs[i] - x):
            i -= 1
        v = float(arr[i])
        return v if np.isfinite(v) else raw

    def _visible_indep_keys(self) -> list[str]:
        return [k for k, it in self._curves.items()
                if k in self._indep_keys and it.isVisible()]

    def set_indep_keys(self, keys) -> None:
        """指定哪些曲线各用一条左侧独立 Y 轴；空集合就没有独立轴。"""
        keys = set(keys or ())
        if keys == self._indep_keys:
            return
        self._indep_keys = keys
        # 不再独立的曲线恢复原始/归一化显示，否则会停在旧映射上
        for k, base in list(self._base_disp.items()):
            if k not in keys:
                self._set_display(k, base)
        self._indep_raw.clear()
        self._indep_maps.clear()
        self.left_axis().setWidth(self.left_axis_need())
        self.viewport().update()
        self._refresh_labels()

    # 兼容旧调用（v46 的右轴 API）
    def _indep_span(self, key: str, fit: bool) -> tuple[float, float] | None:
        arr = self._base_disp.get(key)
        pair = self._data.get(key)
        if arr is None or pair is None:
            return None
        if fit:
            (x0, x1), _ = self._plot.vb.viewRange()
            i0, i1 = self._span_in(key, pair[0], x0, x1)
            if i1 <= i0:
                return None
            seg = arr[i0:i1]
        else:
            seg = arr
        seg = seg[np.isfinite(seg)]
        if not seg.size:
            return None
        return float(seg.min()), float(seg.max())

    def _set_display(self, key: str, disp: np.ndarray) -> None:
        item = self._curves.get(key)
        pair = self._data.get(key)
        if item is None or pair is None:
            return
        x, _raw = pair
        breaks = self._breaks.get(key)
        if breaks is not None and len(breaks) and x.size:
            xd = np.insert(np.asarray(x, dtype=float), breaks, np.nan)
            yd = np.insert(np.asarray(disp, dtype=float), breaks, np.nan)
        else:
            xd, yd = x, disp
        item.setData(xd, yd, pen=self._pen(key))
        self._disp[key] = np.asarray(disp, dtype=float)
        self._apply_symbol(key)
        finite = disp[np.isfinite(disp)]
        if finite.size:
            self._yrange[key] = (float(finite.min()), float(finite.max()))

    def _paint_indeps(self, target: tuple[float, float]) -> None:
        """把每条独立轴曲线映射进当前左轴显示范围（两头各让开一点）。"""
        if not self._indep_keys:
            return
        lo, hi = target
        # 独立轴的曲线是"映射进别人定好的范围"的：直接贴到 lo/hi 上，峰谷就
        # 顶在绘图区上下边界上，看着像被切了一半。留 4% 的余量（和普通曲线
        # 自动量程的留边一致），对齐之后每条曲线的上下都有一点呼吸。
        gap = (hi - lo) * INDEP_INSET
        if (hi - lo) > 3 * gap:
            lo, hi = lo + gap, hi - gap
        span = hi - lo
        for key in self._visible_indep_keys():
            rng = self._indep_raw.get(key)
            base = self._base_disp.get(key)
            if rng is None or base is None:
                continue
            rlo, rhi = rng
            rspan = rhi - rlo
            self._indep_maps[key] = (rlo, rhi, lo, hi)
            if abs(rspan) < 1e-12:
                self._set_display(key, np.full_like(base, (lo + hi) / 2.0))
            else:
                self._set_display(key, lo + (base - rlo) * (span / rspan))
        self.viewport().update()

    def apply_indep_axes(self, fit_window: bool = False) -> bool:
        """左轴按普通曲线定量程；每条独立轴曲线各自映射进左轴坐标。"""
        visible = [k for k, it in self._curves.items() if it.isVisible()]
        indeps = [k for k in visible if k in self._indep_keys]
        if not indeps:
            self._indep_maps.clear()
            self.viewport().update()
            return False
        lefts = [k for k in visible if k not in self._indep_keys]
        lspans = [(k, self._indep_span(k, fit_window)) for k in lefts]
        lspans = [(k, r) for k, r in lspans if r is not None]
        ispans = [(k, self._indep_span(k, fit_window)) for k in indeps]
        ispans = [(k, r) for k, r in ispans if r is not None]
        if not ispans:
            return False
        self._indep_raw = {k: r for k, r in ispans}
        if lspans:
            lo = min(r[0] for _k, r in lspans)
            hi = max(r[1] for _k, r in lspans)
        else:
            lo = min(r[0] for _k, r in ispans)
            hi = max(r[1] for _k, r in ispans)
        if hi - lo < 1e-12:
            lo, hi = lo - 1.0, hi + 1.0
        if lspans:
            # 有普通曲线时，量程由它们定（上下各留 4%，和 _auto_y 一致）；
            # 独立轴的曲线靠 _paint_indeps 里的 INSET 自己让开，不再额外加垫。
            pad = (hi - lo) * 0.04
            lo, hi = lo - pad, hi + pad
        self._applying_indep = True
        try:
            self._plot.setYRange(lo, hi, padding=0)
            self._paint_indeps((lo, hi))
        finally:
            self._applying_indep = False
        self._refresh_labels()
        return True

    # 兼容旧调用（v46 的右轴 API）
    def _sync_indeps_to_view(self, *_args) -> None:
        """用户缩放/平移纵轴后，独立轴曲线跟着填满当前显示范围。"""
        if self._applying_indep or not self._indep_keys:
            return
        (lo, hi) = self._plot.vb.viewRange()[1]
        if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
            return
        self._applying_indep = True
        try:
            self._paint_indeps((float(lo), float(hi)))
        finally:
            self._applying_indep = False

    # 兼容旧调用（v46 的右轴 API）
    def has_curve(self, key: str, sig: tuple) -> bool:
        """这条曲线是否已经按同一份数据喂过了。"""
        return self._drawn.get(key) == sig and key in self._curves

    def show_curve(self, key: str) -> None:
        """把已有的曲线重新亮出来（数据没变，不必重喂）。"""
        item = self._curves.get(key)
        if item is not None and not item.isVisible():
            item.setVisible(True)
            self._apply_symbol(key)      # 形状可能在这期间被改过

    def hide_curve(self, key: str) -> None:
        """只切可见性，量程缓存留着——再勾回来时不必重新切片。"""
        item = self._curves.get(key)
        if item is not None:
            item.setVisible(False)

    def drop_curves(self, keys: set[str] | None = None) -> None:
        """删掉曲线（会话结束/组被移除时）。keys 为 None 表示全删。"""
        targets = list(self._curves) if keys is None else [k for k in keys if k in self._curves]
        for k in targets:
            item = self._curves.pop(k, None)
            if item is not None:
                self.removeItem(item)
            self._meta.pop(k, None)
            self._color.pop(k, None)
            self._lstyle.pop(k, None)
            self._mark.pop(k, None)
            self._data.pop(k, None)
            self._disp.pop(k, None)
            self._base_disp.pop(k, None)
            self._breaks.pop(k, None)
            self._yrange.pop(k, None)
            self._xrange.pop(k, None)
            self._drawn.pop(k, None)
            self._xsorted.pop(k, None)
        self._highlight = None if self._highlight in targets else self._highlight
        self._hide_cursor()

    def clear_data(self) -> None:
        """清掉所有曲线。"""
        self.drop_curves(None)

    def visible_keys(self) -> list[str]:
        return [k for k, it in self._curves.items() if it.isVisible()]

    # -- 量程 ----------------------------------------------------------
    def _auto_x(self) -> None:
        """显式设定 X 范围。"""
        rs = [r for k, r in self._xrange.items()
              if (it := self._curves.get(k)) is not None and it.isVisible()]
        if not rs:
            return
        lo = min(r[0] for r in rs)
        hi = max(r[1] for r in rs)
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return
        if hi <= lo:
            hi = lo + 1.0
        pad = (hi - lo) * 0.01
        self._plot.setXRange(lo - pad, hi + pad, padding=0)

    def _set_y_span(self, lo: float, hi: float, pad: float) -> None:
        """把纵轴定到 [lo, hi]（再按比例留边）。对数轴自己换算成 log10。"""
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return
        if self._style.log_y:
            if hi <= 0:
                return
            self._plot.setYRange(float(np.log10(max(lo, hi * 1e-9))),
                                 float(np.log10(hi)), padding=0)
            return
        if hi - lo < 1e-12:
            lo, hi = lo - 1.0, hi + 1.0
        d = (hi - lo) * pad
        self._plot.setYRange(lo - d, hi + d, padding=0)

    def set_empty_y(self) -> None:
        """空白画布的默认纵轴：上下各留 3%。

        刻度文字是垂直居中画在刻度值上的，范围正好 0..1 时最上（最下）那个
        数字有一半越过绘图区边缘、被裁掉半截——空白子图看起来像"1 跑出去了"。
        """
        self._plot.setYRange(-0.03, 1.03, padding=0)

    def _auto_y(self) -> None:
        self._refresh_labels()      # 图例跟着可见集合走
        if not self._curves:
            self.set_empty_y()
            return
        if self._indep_keys and self.apply_indep_axes():
            return
        if self._style.log_y:
            self._plot.enableAutoRange(axis="y")
            return
        rs = [r for k, r in self._yrange.items()
              if (it := self._curves.get(k)) is not None and it.isVisible()]
        if not rs:
            # 没有可见曲线（默认全不选就是这种状态）。这里也要显式设范围，
            # 否则 ViewBox 的 autoRange 还开着，会按隐藏 item 算出 6e+07 那种
            # 毫无意义的纵轴刻度。
            self.set_empty_y()
            return
        self._set_y_span(min(r[0] for r in rs), max(r[1] for r in rs), 0.04)

    def _arm_yfit(self) -> None:
        """缩放手一停，按新窗口重算纵轴。"""
        if self._visible_items():
            self._yfit_timer.start()

    def fit_y_to_view(self) -> None:
        """把纵轴对到"当前横轴窗口里真的有数据"的那一段。"""
        if not self._visible_items():
            return
        if self._indep_keys and self.apply_indep_axes(fit_window=True):
            return
        (x0, x1), _ = self._plot.vb.viewRange()
        if not (np.isfinite(x0) and np.isfinite(x1)) or x1 <= x0:
            return
        log = bool(self._style.log_y)
        lo, hi = np.inf, -np.inf
        for key, _item in self._visible_items():
            pair = self._data.get(key)
            if pair is None:
                continue
            xs, _raw_y = pair
            ys = self._disp.get(key, _raw_y)
            i0, i1 = self._span_in(key, xs, x0, x1)
            if i1 <= i0:
                continue
            seg = ys[i0:i1]
            if log:
                seg = seg[seg > 0]
                if not seg.size:
                    continue
            lo = min(lo, float(seg.min()))
            hi = max(hi, float(seg.max()))
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return
        self._set_y_span(lo, hi, 0.06)

    def _span_in(self, key: str, xs: np.ndarray, lo: float, hi: float) -> tuple[int, int]:
        """[lo, hi] 落在数组里的下标区间（左闭右开）。"""
        if self._xsorted.get(key):
            return int(np.searchsorted(xs, lo, "left")), int(np.searchsorted(xs, hi, "right"))
        idx = np.flatnonzero((xs >= lo) & (xs <= hi))
        return (int(idx[0]), int(idx[-1]) + 1) if idx.size else (0, 0)

    def auto_range(self) -> None:
        self._auto_x()
        self._auto_y()

    # -- 高亮 ----------------------------------------------------------
    def set_stacked(self, on: bool) -> None:
        """堆叠时纵轴刻度数字会变成叠加坐标，没有意义：藏掉并改写轴名。"""
        on = bool(on)
        if on == self._stacked:
            return
        self._stacked = on
        self._refresh_labels()

    def _ann_at(self, pos):
        """视口坐标命中的标注（按显示顺序倒序，后加的更靠前）。"""
        p = self.mapToScene(pos)
        for entry in reversed(self._ann_items):
            if entry["group"].sceneBoundingRect().contains(p):
                return entry
        return None

    def _select_annotation(self, entry) -> None:
        if self._selected_ann is entry:
            return
        if self._selected_ann is not None:
            old = self._selected_ann
            old["label"].border = pg.mkPen(ANN_BORDER, width=1.0)
            old["label"].fill = _label_brush(245)
            old["label"].update()
        self._selected_ann = entry
        if entry is not None:
            entry["label"].border = pg.mkPen(ACCENT, width=2.0)
            entry["label"].fill = _sel_brush(245)
            entry["label"].update()

    def set_annotation_text(self, entry, text: str) -> None:
        """改标注文字（双击编辑走这里，测试也可直接调用）。"""
        text = (text or "").strip()
        if not text:
            return
        entry["ann"].text = text
        entry["label"].setHtml(self._ann_html(entry["ann"]))
        owner = getattr(self, "owner_sub", None)
        if owner is not None:
            owner.changed.emit()

    def _edit_annotation(self, entry) -> None:
        w = self.window()
        if hasattr(w, "_record_undo"):
            w._record_undo()
        text, ok = QInputDialog.getText(
            w, "编辑文字标注", "文字：", text=entry["ann"].text)
        if ok and text.strip():
            self.set_annotation_text(entry, text)

    def clear_measure(self) -> None:
        """清掉测量/峰谷值留下的图元。峰谷值开关复用本方法收尾。"""
        self._extremes_on = False
        self._extreme_timer.stop()
        for item in self._measure_items:
            try:
                self._plot.vb.removeItem(item)
            except RuntimeError:
                pass
        self._measure_items = []
        self._extreme_items = []

    def _visible_range(self) -> tuple[float, float]:
        (x0, x1), _ = self._plot.vb.viewRange()
        return float(x0), float(x1)

    def _fmt_x_value(self, v: float) -> str:
        return _fmt_ab_x(float(v), self._xkind,
                         _is_bj_time_col(self._xlabel),
                         bool(getattr(self, "_x_date_only", False)))

    def mark_extremes(self) -> None:
        """在当前可视 X 范围内标出每条可见曲线的最大/最小值及坐标。"""
        # 重标先彻底清旧项：既要从画布移除，也要从 _measure_items 摘掉，
        # 否则缩放式重复标记会让 _measure_items 越攒越多（内存泄漏）。
        for item in self._extreme_items:
            try:
                self._plot.vb.removeItem(item)
            except RuntimeError:
                pass
            if item in self._measure_items:
                self._measure_items.remove(item)
        self._extreme_items = []
        x0, x1 = self._visible_range()
        lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
        xs, ys, brushes = [], [], []
        labels = []
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            x, y = pair
            m = (x >= lo) & (x <= hi) & np.isfinite(y)
            if not m.any():
                continue
            for idx, col, tag in ((int(np.nanargmax(np.where(m, y, np.nan))), AB_A, "max"),
                                  (int(np.nanargmin(np.where(m, y, np.nan))), AB_B, "min")):
                xv, yv = float(x[idx]), float(y[idx])
                xs.append(xv)
                ys.append(yv)
                brushes.append(pg.mkBrush(col))
                labels.append((xv, yv, col, tag))
        if not xs:
            return
        dot = pg.ScatterPlotItem(x=xs, y=ys, size=10, symbol="t",
                                 brush=brushes, pen=pg.mkPen(MARKER_OUTLINE, width=1.0))
        self._plot.vb.addItem(dot, ignoreBounds=True)
        self._measure_items.append(dot)
        self._extreme_items.append(dot)
        (vx0, vx1), (vy0, vy1) = self._plot.vb.viewRange()
        xw, yh = max(1e-12, vx1 - vx0), max(1e-12, vy1 - vy0)
        # 文本与三角标记之间留一点空隙，别让文本框压住箭头。
        # 方向朝视野内侧（靠近右缘放左边、靠近左边放右边；y 同理）。
        pad_x, pad_y = xw * 0.015, yh * 0.025
        for xv, yv, col, tag in labels:
            left = xv > vx0 + xw * 0.82
            low = yv > vy0 + yh * 0.82
            ax, ay = (1 if left else 0), (0 if low else 1)
            tx = xv - pad_x if left else xv + pad_x
            ty = yv - pad_y if low else yv + pad_y
            text = f"{tag} ({self._fmt_x_value(xv)}, {_fmt_value(yv, 2)})"
            size = max(7, int(round(self.eff_font_pt() - 2)))
            t = pg.TextItem(
                html=f"<span style='font-size:{size}pt'>{text}</span>",
                color=PLOT_FG,
                anchor=(ax, ay),
                fill=_label_brush(240),
                border=pg.mkPen(col, width=1.0))
            t.setZValue(1000)
            t.setPos(tx, ty)
            self._plot.vb.addItem(t, ignoreBounds=True)
            self._measure_items.append(t)
            self._extreme_items.append(t)

    def toggle_extremes(self) -> None:
        """峰谷值开关：已开则清除，否则标出可视范围峰谷并随缩放自动重标。

        右键主菜单「峰谷值」只暴露这一个开关；点一次出标记、再点一次收起。
        """
        if self._extremes_on:
            self.clear_measure()
        else:
            self._extremes_on = True
            self.mark_extremes()

    def _ann_html(self, ann: Annotation) -> str:
        label = (ann.text or "标注").replace("\n", "<br>")
        size = max(8, int(round(self.eff_font_pt() - 1)))
        # 文字色若在当前画布底上读不清（暗色主题里的近黑标注），自动换成前景色
        return (f"<span style='color:{_readable_ink(ann.color)}; "
                f"font-size:{size}pt'>{label}</span>")

    def _make_ann_group(self, ann: Annotation):
        """纯文字标注：画布底色 + 细边框，可拖动。"""
        text = pg.TextItem("", color=_readable_ink(ann.color), anchor=(0, 0.5),
                           fill=_label_brush(245),
                           border=pg.mkPen(ANN_BORDER, width=1.0))
        text.setHtml(self._ann_html(ann))
        text.setPos(ann.x, ann.y)
        text.setZValue(1000)
        text.setFlag(QGraphicsItem.ItemIsMovable, True)
        text.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self._plot.vb.addItem(text, ignoreBounds=True)
        return text, text

    def add_annotation(self, kind: str = "text", text: str = "",
                       x: float | None = None, y: float | None = None,
                       color: str | None = None, angle: float = -45.0,
                       dx: float | None = None, dy: float | None = None) -> None:
        """加文字标注；kind 只为兼容旧调用，非 text 一律忽略。"""
        if kind != "text":
            return
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        if x is None:
            x = (x0 + x1) / 2.0
        if y is None:
            y = (y0 + y1) / 2.0
        ann = Annotation("text", text, float(x), float(y),
                         color or PLOT_FG, float(angle), 0.0, 0.0)
        group, label = self._make_ann_group(ann)
        entry = {"ann": ann, "group": group, "label": label}
        self._ann_items.append(entry)
        self._select_annotation(entry)
        self.setFocus()

    def clear_annotations(self) -> None:
        for entry in self._ann_items:
            try:
                self._plot.vb.removeItem(entry["group"])
            except RuntimeError:
                pass
        self._ann_items = []
        self._selected_ann = None

    def set_annotations(self, states: list[dict] | None) -> None:
        self.clear_annotations()
        for d in states or []:
            if str(d.get("kind", "text")) != "text":
                continue
            self.add_annotation("text", str(d.get("text", "")),
                                float(d.get("x", 0.0)), float(d.get("y", 0.0)),
                                str(d.get("color", PLOT_FG)))

    def annotation_state(self) -> list[dict]:
        out: list[dict] = []
        for entry in self._ann_items:
            ann, group = entry["ann"], entry["group"]
            try:
                pt = self._plot.vb.mapSceneToView(group.scenePos())
                x, y = float(pt.x()), float(pt.y())
            except RuntimeError:
                x, y = ann.x, ann.y
            out.append({"kind": "text", "text": ann.text,
                        "x": x, "y": y, "color": ann.color})
        return out

    # -- 时间点标记（全区共享的时刻竖线）---------------------------------
    # 时间点竖线颜色来自主题（模块级 EVENT_COLOR），切主题时随全局名更新

    def clear_events(self) -> None:
        for entry in self._event_items:
            # 线/交点圆点在 PlotItem 里（数据坐标）；名字块、时刻块挂在 scene 上
            # （贴像素位置）；读数框在 ViewBox 里（贴曲线交点，与 A-B 的 A 一致）。
            for item in (entry.get("line"), entry.get("dots")):
                if item is None:
                    continue
                try:
                    self.removeItem(item)
                except RuntimeError:
                    pass
            for item in (entry.get("label"), entry.get("axis")):
                if item is None:
                    continue
                try:
                    self.scene().removeItem(item)
                except RuntimeError:
                    pass
            for item in entry.get("readings") or []:
                try:
                    self.removeItem(item)
                except RuntimeError:
                    pass
        self._event_items = []

    def set_events(self, states: list[dict] | None) -> None:
        """按状态重建时间点标记。

        两种形态，读数与时刻的样式都照着 A-B 游标的 A 来：
        - 常规（默认）：虚线 + 曲线交点圆点 + 贴点读数框 + 轴刻度行时刻块 +
          顶部名字块；读数关掉时只留线、圆点与时刻块。
        - `simple=True`（简化）：不画整条线、不画轴下时刻块与顶部名字块，只在
          曲线交点留圆点，读数框换成三行——名称 / X: … / Y: …。简化形态也能
          关读数，关掉后就只剩交点圆点。

        每条时间点的开关缺省都按"显示"处理，旧工程不需要迁移；`name` 为空时不
        写名字（简化形态里退成曲线名，免得第一行空着）。

        拖动走 sigPositionChanged → event_dragged 广播到全区；_event_sync
        防止广播回来时再次触发（与 A/B 竖线同一套路）。
        """
        self.clear_events()
        for idx, d in enumerate(states or []):
            try:
                x = float(d.get("x"))
            except (TypeError, ValueError):
                continue
            if not np.isfinite(x):
                continue
            name = str(d.get("name", ""))
            color = str(d.get("color") or EVENT_COLOR)
            simple = bool(d.get("simple", False))
            # 读数开关独立生效：简化形态也能关（关掉后只剩交点圆点）
            show_readings = bool(d.get("readings", True))
            lw = self._vline_lw()
            line = pg.InfiniteLine(
                pos=x, angle=90, movable=True,
                pen=pg.mkPen(color, width=lw, dash=[9, 6]),
                hoverPen=pg.mkPen(color, width=lw * 1.8, dash=[9, 6]))
            line.setZValue(24)
            if simple:
                # 平时完全透明、悬停才浮出虚线：画面干净，但命中区域仍在线上
                pen_c = QColor(color)
                pen_c.setAlpha(0)
                line.setPen(pg.mkPen(pen_c, width=lw, dash=[9, 6]))
                hover_c = QColor(color)
                hover_c.setAlpha(150)
                line.setHoverPen(pg.mkPen(hover_c, width=lw, dash=[9, 6]))
            self.addItem(line, ignoreBounds=True)
            line.sigPositionChanged.connect(
                lambda _ln, k=idx: self._on_event_line_moved(k))
            line.sigClicked.connect(
                lambda _ln, _ev, k=idx: self._on_event_line_clicked(k))

            # 曲线交点圆点：和 A-B 的 A 一样，在时间点处每条曲线上打一个实心点
            dots = pg.ScatterPlotItem(size=7, symbol="o")
            dots.setZValue(26)
            self.addItem(dots, ignoreBounds=True)

            size = max(8, self.eff_font_pt() - 1)
            txt = pg.TextItem(
                "", anchor=(0, 0), fill=_label_brush(235),
                border=pg.mkPen(color, width=1.0))
            txt.setHtml(
                f"<span style='color:{color};font-size:{size}pt'>"
                f"{_html_escape(name)}</span>")
            txt.setZValue(1001)
            txt.setVisible(bool(name) and not simple)
            self.scene().addItem(txt)

            # 曲线读数：与 A-B 的 A 同一套取点逻辑，每条可见曲线一个小方框
            readings: list[pg.TextItem] = []
            if show_readings:
                readings = [self._event_reading_item(key, simple)
                            for key, _px, _py in self.ab_points_at(x)]
            # 时刻块只挂在轴刻度行；简化形态的时刻写在读数框里
            ax = None if simple else self._event_axis_text(self._ab_fmt_x(x))
            entry = {"line": line, "dots": dots, "label": txt, "axis": ax,
                     "readings": readings, "name": name, "x": x, "color": color,
                     "simple": simple, "show_readings": show_readings}
            self._event_items.append(entry)
            self._refresh_event_readings(entry)
            self._place_event_column(entry)
            self._place_event_axis(entry)
        self._place_event_columns()

    def _event_reading_item(self, key: str, simple: bool = False) -> pg.TextItem:
        """时间点处的读数小框（底色/边框与 A-B 的 A 读数框一样，字用曲线自己的颜色）。"""
        color = self._color.get(key, PALETTE[0])
        size = max(7, self.eff_font_pt() - 1)
        t = pg.TextItem(
            html=f"<span style='font-size:{size}pt; color:{color}'></span>",
            anchor=(0, 0.5) if simple else (1, 0.5),
            fill=_label_brush(235),
            border=pg.mkPen(color, width=1.0))
        t.setZValue(27)
        self.addItem(t, ignoreBounds=True)
        return t

    def _refresh_event_readings(self, entry: dict) -> None:
        """重算时间点处的交点圆点与读数框（文本与位置都随视野/数据走）。

        常规形态照抄 A-B 的 A：读数框贴在曲线交点旁，靠边时自动翻到另一侧；
        简化形态换成三行——名称 / X: … / Y: …，框里自带时刻，所以不再
        单独画轴下的时刻块。
        """
        x = float(entry.get("x", 0.0))
        pairs = self.ab_points_at(x)
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        span = max(1e-12, x1 - x0)
        vspan = max(1e-12, y1 - y0)
        simple = bool(entry.get("simple", False))
        dots = entry.get("dots")
        if dots is not None:
            xs, ys, brushes = [], [], []
            for key, px, py in pairs:
                xs.append(px)
                ys.append(self.disp_y(key, px, py))
                brushes.append(pg.mkBrush(self._color.get(key, PALETTE[0])))
            dots.setData(x=xs, y=ys, brush=brushes,
                         pen=pg.mkPen(MARKER_OUTLINE, width=1.2))
            dots.setVisible(bool(xs))
        items = entry.get("readings") or []
        if not entry.get("show_readings") or len(items) != len(pairs):
            # 曲线集合刚变过（增删/显隐），等 _sync_events_here 重建，别硬配
            return
        size = max(7, self.eff_font_pt() - 1)
        name = str(entry.get("name", ""))
        x_txt = self._ab_fmt_x(x)
        for item, (key, px, py) in zip(items, pairs):
            color = self._color.get(key, PALETTE[0])
            dy = self.disp_y(key, px, py)
            fy = (dy - y0) / vspan
            fx = (px - x0) / span
            if simple:
                head = name or self._meta.get(key, (key, ""))[0]
                lines = [head, f"X: {x_txt}", f"Y: {_fmt_label(py)}"]
            else:
                lines = [_fmt_label(py)]
            # 文本没变就不重设 HTML：平移/缩放时每帧重建 QTextDocument 太费
            if item.toPlainText() != "\n".join(lines):
                item.setHtml("<br>".join(
                    f"<span style='font-size:{size}pt; color:{color}'>"
                    f"{_html_escape(t)}</span>" for t in lines))
            if simple:
                # 贴点右侧；靠右边缘翻到左边，靠上下边缘时让框挂在点另一侧
                side = 1.0 if fx > 0.9 else 0.0
                ay = 0.0 if fy > 0.88 else (1.0 if fy < 0.12 else 0.5)
                item.setAnchor((side, ay))
                item.setPos(px + (-span * 0.008 if side else span * 0.008),
                            dy + (-vspan * 0.02 if fy > 0.88 else 0.0))
            else:
                ay = 0.0 if fy > 0.9 else (1.0 if fy < 0.16 else 0.5)
                item.setAnchor((1.0, ay))
                item.setPos(px - span * 0.006,
                            dy + (vspan * 0.05 if fy < 0.16 else 0.0))
            item.setVisible(True)

    def _event_axis_text(self, text: str) -> pg.TextItem:
        """贴横轴刻度行的时刻块（与 A-B 的 A 时刻块同一位置、同一样式）。"""
        size = max(7, self.eff_font_pt() - 1)
        t = pg.TextItem(
            html=f"<span style='font-size:{size}pt; color:{AXIS_CHIP_FG}'>{text}</span>",
            anchor=(0.5, 0.0), fill=_alpha_brush(AXIS_CHIP_BG, 245))
        t.setZValue(60)
        self.scene().addItem(t)
        return t

    def _place_event_column(self, entry: dict) -> None:
        """顶部名字块贴绘图区左上角，跟着竖线的像素位置走。

        用 scene 坐标而不是数据坐标：文字高度是像素，缩放时不会跟着拉长。
        简化形态不画名字块——名字并进了读数框第一行。
        """
        label = entry.get("label")
        if label is None:
            return
        show = bool(entry.get("name")) and not entry.get("simple")
        label.setVisible(show)
        if not show:
            return
        rect = self._plot.vb.sceneBoundingRect()
        p = self._plot.vb.mapViewToScene(QPointF(float(entry.get("x", 0.0)), 0.0))
        label.setPos(p.x() + 9, rect.top() + 3)

    def _place_event_axis(self, entry: dict) -> None:
        """时刻块贴横轴刻度行（与 A-B 的 A 时刻块同一位置）。"""
        ax = entry.get("axis")
        if ax is None:
            return
        (_x0, _x1), (y0, _y1) = self._plot.vb.viewRange()
        p = self._plot.vb.mapViewToScene(
            QPointF(float(entry.get("x", 0.0)), float(y0)))
        ax.setPos(p.x(), p.y() + 2)

    def _place_event_columns(self) -> None:
        for entry in self._event_items:
            self._place_event_column(entry)
            self._place_event_axis(entry)

    def _move_event_line(self, index: int, x: float) -> None:
        """就地移动某条时间点竖线（不重建 item）。

        拖动时必须走这里：若重建竖线，正在被鼠标 grab 的那条会被
        removeItem，grab 立刻断掉，后续 mouseMove 全部落空——表现为
        "拖一下就卡住"。A/B 竖线也是这个套路（只 setPos，不重建）。
        """
        if not (0 <= index < len(self._event_items)) or not np.isfinite(x):
            return
        entry = self._event_items[index]
        self._event_sync = True
        try:
            entry["line"].setPos(float(x))
            entry["x"] = float(x)
        finally:
            self._event_sync = False
        # 时刻块文本随位置变（只有真的变了才重排，省得拖动时每帧闪）
        ax = entry.get("axis")
        if ax is not None:
            new_text = self._ab_fmt_x(float(x))
            if ax.toPlainText() != new_text:
                self._event_axis_set_text(ax, new_text)
        self._refresh_event_readings(entry)
        self._place_event_column(entry)
        self._place_event_axis(entry)

    def _event_axis_set_text(self, item: pg.TextItem, text: str) -> None:
        size = max(7, self.eff_font_pt() - 1)
        item.setHtml(
            f"<span style='font-size:{size}pt; color:{AXIS_CHIP_FG}'>{text}</span>")

    def _on_event_line_moved(self, index: int) -> None:
        if getattr(self, "_event_sync", False):
            return
        if not (0 <= index < len(self._event_items)):
            return
        entry = self._event_items[index]
        x = float(entry["line"].value())
        if not np.isfinite(x):
            return
        # 拖动期间收掉悬停十字线与读数：不然两套竖线/读数叠在一起
        self._event_dragging = True
        self._event_drag_timer.start()
        self._hide_cursor()
        self._selected_event = index
        self._last_touch = "event"
        entry["x"] = x
        ax = entry.get("axis")
        if ax is not None:
            new_text = self._ab_fmt_x(x)
            if ax.toPlainText() != new_text:
                self._event_axis_set_text(ax, new_text)
        self._refresh_event_readings(entry)
        self._place_event_column(entry)
        self._place_event_axis(entry)
        self._selected_event = index
        self.event_dragged.emit(self, index, x)

    def _on_event_line_clicked(self, index: int) -> None:
        """点中时间点竖线 → 记为当前时间点，左右方向键即可微调。"""
        self._selected_event = index
        self._last_touch = "event"
        if 0 <= index < len(self._event_items):
            self.event_selected.emit(self, index)

    def _refresh_event_label_y(self) -> None:
        """缩放/平移后重排：名字块、轴下时刻块、交点圆点与读数框。"""
        if not self._event_items:
            return
        for entry in self._event_items:
            self._place_event_column(entry)
            self._place_event_axis(entry)
            self._refresh_event_readings(entry)

    def delete_selected_annotation(self) -> None:
        entry = getattr(self, "_selected_ann", None)
        if entry is None:
            return
        win = self.window()
        if hasattr(win, "_record_undo"):
            win._record_undo()
        try:
            self._plot.vb.removeItem(entry["group"])
        except RuntimeError:
            pass
        if entry in self._ann_items:
            self._ann_items.remove(entry)
        self._selected_ann = None
        owner = getattr(self, "owner_sub", None)
        if owner is not None:
            owner.changed.emit()

    def keyPressEvent(self, ev) -> None:      # noqa: N802
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self._selected_ann is not None:
            self.delete_selected_annotation()
            ev.accept()
            return
        if ev.key() in (Qt.Key_Left, Qt.Key_Right):
            direction = -1 if ev.key() == Qt.Key_Left else 1
            area = getattr(getattr(self, "owner_sub", None), "owner_area", None)
            target = self._arrow_target()
            if area is not None and target is not None:
                kind, which = target
                if kind == "event":
                    if area.move_event_key(direction, int(which)):
                        ev.accept()
                        return
                elif area.ab_on:
                    # Shift 仍按老习惯改成微调 B
                    which = "b" if ev.modifiers() & Qt.ShiftModifier else str(which)
                    area.move_ab_key(direction, which)
                    ev.accept()
                    return
        super().keyPressEvent(ev)

    def mousePressEvent(self, ev) -> None:    # noqa: N802
        self.setFocus()
        pos = ev.position().toPoint()
        entry = self._ann_at(pos)
        if entry is not None and ev.button() == Qt.LeftButton:
            self._select_annotation(entry)
            p = self.mapToScene(pos)
            self._ann_drag = entry
            self._ann_drag_off = p - entry["group"].scenePos()
            ev.accept()
            return
        self._select_annotation(None)
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:     # noqa: N802
        if self._ann_drag is not None and self._ann_drag_off is not None:
            group = self._ann_drag["group"]
            target = self.mapToScene(ev.position().toPoint()) - self._ann_drag_off
            # setPos 用的是父坐标；ViewBox 的 childGroup 不是场景坐标，
            # 直接塞场景坐标会让 y 方向翻转/贴底。
            parent = group.parentItem()
            group.setPos(parent.mapFromScene(target) if parent is not None else target)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        if self._ann_drag is not None:
            entry = self._ann_drag
            pt = self._plot.vb.mapSceneToView(entry["group"].scenePos())
            entry["ann"].x, entry["ann"].y = float(pt.x()), float(pt.y())
            self._ann_drag = None
            self._ann_drag_off = None
            owner = getattr(self, "owner_sub", None)
            if owner is not None:
                owner.changed.emit()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:      # noqa: N802
        entry = self._ann_at(ev.position().toPoint())
        if entry is not None:
            self._ann_drag = None
            self._select_annotation(entry)
            self._edit_annotation(entry)
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def set_highlight(self, key: str | None) -> None:
        """提亮一条、压暗其余。几十条曲线同图时靠这个看清单条。"""
        self._highlight = key
        self._apply_pens()

    def mark_at_time(self, tval: float) -> None:
        """在"时间 tval"对应的一行上打点（自定义横轴 / 兄弟子图的移动点）。"""
        xs, ys, brushes = [], [], []
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            tarr = self._tseries.get(key)
            if tarr is None or tarr.size != pair[0].size:
                continue
            m = np.isfinite(tarr)
            if not m.any():
                continue
            idx = np.flatnonzero(m)
            tv = tarr[idx]
            j = int(np.searchsorted(tv, tval))
            j = min(max(j, 0), tv.size - 1)
            if j > 0 and abs(tv[j - 1] - tval) < abs(tv[j] - tval):
                j -= 1
            row = int(idx[j])
            xs.append(float(pair[0][row]))
            ys.append(self.disp_y(key, pair[0][row], float(pair[1][row])))
            brushes.append(pg.mkBrush(self._color.get(key, PALETTE[0])))
        self._markdot.setData(x=xs, y=ys, brush=brushes,
                              pen=pg.mkPen(PLOT_BG, width=1.2))
        self._markdot.setVisible(bool(xs))

    def clear_mark(self) -> None:
        if getattr(self, "_markdot", None) is not None:
            self._markdot.setVisible(False)

    def mark_time_series(self, ts: dict[str, np.ndarray]) -> None:
        """每条曲线对应的"时间列"数组（和 _data 里的行一一对应），打点用。"""
        self._tseries = dict(ts)

    # -- 光标 ----------------------------------------------------------
    def _hide_cursor(self) -> None:
        for item in (self._vline, self._dots):
            item.setVisible(False)
        self.clear_mark()
        for lab in getattr(self, "_hover_labels", {}).values():
            lab.setVisible(False)

    def show_guide(self, x: float | None) -> None:
        """兄弟子图的参考线；None 表示隐藏。"""
        if x is None or not np.isfinite(x):
            self._guide.setVisible(False)
            return
        self._guide.setPos(float(x))
        self._guide.setVisible(True)

    # -- A/B 区间标记 ---------------------------------------------------
    # A/B 的颜色来自主题（模块级 AB_A / AB_B），切主题时随全局名一起更新

    def _ensure_ab(self) -> None:
        """懒建 A/B 标记：时间轴上是两条可拖动竖线，其它轴上换成两个点。"""
        if self._ab_a is not None:
            return
        for which, color in (("a", AB_A), ("b", AB_B)):
            # 实线：MATLAB 的区间标尺就是实线，虚线在密集振荡的数据上会被
            # 看成"数据本身的走势"
            line = pg.InfiniteLine(
                angle=90, movable=True,
                pen=pg.mkPen(color, width=1.2, style=Qt.SolidLine),
                hoverPen=pg.mkPen(color, width=2.4),
            )
            line.setZValue(25)
            line.setVisible(False)
            self.addItem(line, ignoreBounds=True)
            line.sigPositionChanged.connect(lambda _ln, w=which: self._on_ab_move(w))
            setattr(self, f"_ab_{which}", line)
        # 非时间轴上的"对应数据点"（圆点，颜色随曲线）
        self._ab_marks = pg.ScatterPlotItem(size=9, symbol="o")
        self._ab_marks.setZValue(26)
        self._ab_marks.setVisible(False)
        self.addItem(self._ab_marks, ignoreBounds=True)
        # 竖线与曲线的交点圆点（MATLAB 那样：点上打一个标记）
        # 拖竖线期间要屏蔽"鼠标悬停读数"，否则两套竖线/读数糊在一起
        self._ab_dragging = False
        self._ab_drag_timer = QTimer(self)
        self._ab_drag_timer.setSingleShot(True)
        self._ab_drag_timer.setInterval(250)
        self._ab_drag_timer.timeout.connect(lambda: setattr(self, "_ab_dragging", False))
        self._ab_dots = pg.ScatterPlotItem(size=7, symbol="o")
        self._ab_dots.setZValue(26)
        self._ab_dots.setVisible(False)
        self.addItem(self._ab_dots, ignoreBounds=True)
        self._ab_texts: list[pg.TextItem] = []

    def _update_ab_cursor(self, pos) -> None:
        """鼠标靠近 A/B 或时间点竖线时换成左右双箭头：提示"这里可以拖"。

        同时记下悬停的是哪条线——方向键优先递给它，这样不用先拖一下才能微调。
        """
        scene_pos = self.mapToScene(pos.toPoint())
        (x0, x1), (y0, _y1) = self._plot.vb.viewRange()
        if x1 <= x0:
            self._hover_ab = None
            self._hover_event = None
            self.unsetCursor()
            return
        near_ab: str | None = None
        near_ev: int | None = None
        # A/B 游标线（开启且可见才算）
        if self._ab_on and self._ab_a is not None and self._ab_a.isVisible():
            for which, line in (("a", self._ab_a), ("b", self._ab_b)):
                if line is None or not line.isVisible():
                    continue
                p = self._plot.vb.mapViewToScene(QPointF(float(line.value()), y0))
                if abs(p.x() - scene_pos.x()) <= 6:
                    near_ab = which
                    break
        # 时间点竖线（全区共享，各格都画）
        if near_ab is None:
            for i, entry in enumerate(self._event_items):
                line = entry.get("line")
                if line is None or not line.isVisible():
                    continue
                p = self._plot.vb.mapViewToScene(
                    QPointF(float(line.value()), y0))
                if abs(p.x() - scene_pos.x()) <= 6:
                    near_ev = i
                    break
        self._hover_ab = near_ab
        self._hover_event = near_ev
        if near_ab is not None:
            self._ab_last = near_ab
            self._last_touch = "ab"
        elif near_ev is not None:
            self._selected_event = near_ev
            self._last_touch = "event"
        if near_ab is not None or near_ev is not None:
            self.setCursor(Qt.SplitHCursor)
            # 只有拖过竖线画布才有焦点，悬停后按方向键才"能生效"；
            # 悬停到竖线上就顺手把焦点收过来，免得按了没反应。
            if not self.hasFocus():
                self.setFocus(Qt.MouseFocusReason)
        else:
            self.unsetCursor()

    def _arrow_target(self) -> tuple[str, str | int] | None:
        """左右方向键该递给谁：悬停的线 → 最后动过的那一类 → A/B。"""
        if self._hover_event is not None:
            return ("event", self._hover_event)
        if self._hover_ab is not None:
            return ("ab", self._hover_ab)
        if self._last_touch == "event" and self._selected_event is not None:
            return ("event", self._selected_event)
        return ("ab", getattr(self, "_ab_last", "a"))

    def _on_ab_move(self, which: str) -> None:
        if self._ab_sync:
            return
        line = self._ab_a if which == "a" else self._ab_b
        if line is None or not line.isVisible():
            return
        self._ab_last = which
        self._last_touch = "ab"
        # 拖动期间把悬停竖线/读数收掉（它们会跟游标线抢画面）
        self._ab_dragging = True
        self._ab_drag_timer.start()
        self._hide_cursor()
        self.ab_dragged.emit(self, which, float(line.value()))

    def set_ab_pos(self, a: float, b: float) -> None:
        """程序性定位（含开启时自动定位、拖动后同步到兄弟子图）。"""
        self._ensure_ab()
        self._ab_mode = "two"
        self._ab_sync = True
        try:
            self._ab_a.setPos(float(a))
            self._ab_b.setPos(float(b))
        finally:
            self._ab_sync = False
        self._ab_on = True
        self._refresh_ab_marks()

    def hide_ab(self) -> None:
        self._ab_on = False
        for line in (self._ab_a, self._ab_b):
            if line is not None:
                line.setVisible(False)
        if self._ab_marks is not None:
            self._ab_marks.setVisible(False)
        if getattr(self, "_ab_dots", None) is not None:
            self._ab_dots.setVisible(False)
        self._clear_ab_texts()

    def ab_values(self) -> tuple[float, float] | None:
        if self._ab_a is None or not self._ab_on:
            return None
        return float(self._ab_a.value()), float(self._ab_b.value())

    def _ab_fmt_x(self, x: float) -> str:
        """横轴刻度式的时间/数值文本（贴在轴下方，和刻度数字同一观感）。"""
        if self._xkind == "time":
            if _is_bj_time_col(self._xlabel):
                return _fmt_clock(x)
            if self._x_date_only:
                return datetime.fromtimestamp(float(x), tz=timezone.utc).strftime("%Y-%m-%d")
            return _fmt_axis_time(x)
        if self._xkind == "value":
            return _fmt_value(x, 2)
        return f"#{int(round(x))}"

    def ab_readings_at(self, x: float) -> list[tuple[str, float]]:
        """竖线处的各曲线读数（取最近点，与十字光标同一套逻辑）。"""
        out: list[tuple[str, float]] = []
        for key, _px, py in self.ab_points_at(x):
            name, tag = self._meta.get(key, (key, ""))
            out.append((f"{tag}/{name}" if tag else name, py))
        return out

    def ab_points_at(self, x: float) -> list[tuple[str, float, float]]:
        """竖线附近每条曲线的最近点：(key, 该点的 x, 该点的 y)。"""
        out: list[tuple[str, float, float]] = []
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            xs, ys = pair
            i = int(np.searchsorted(xs, x))
            i = min(max(i, 0), xs.size - 1)
            if i > 0 and abs(xs[i - 1] - x) < abs(xs[i] - x):
                i -= 1
            out.append((key, float(xs[i]), float(ys[i])))
        return out

    def _ab_text_item(self, text: str, color: str, anchor=(0, 0.5),
                      fill=None, border=None, z: float = 27) -> pg.TextItem:
        """图画区里的 AB 小字（读数方框）。"""
        size = max(7, self.eff_font_pt() - 1)
        t = pg.TextItem(
            html=f"<span style='font-size:{size}pt; color:{color}'>{text}</span>",
            anchor=anchor, fill=fill, border=border)
        t.setZValue(z)
        self.addItem(t, ignoreBounds=True)
        self._ab_texts.append(t)
        return t

    def _ab_axis_text(self, text: str, fill, color: str | None = None) -> pg.TextItem:
        """贴在横轴刻度行的小方块（时间/间隔）。"""
        size = max(7, self.eff_font_pt() - 1)
        ink = color or AXIS_CHIP_FG
        t = pg.TextItem(
            html=f"<span style='font-size:{size}pt; color:{ink}'>{text}</span>",
            anchor=(0.5, 0.0), fill=fill)
        t.setZValue(60)
        self.scene().addItem(t)
        self._ab_axis_texts.append(t)
        return t

    def _place_ab_axis_texts(self) -> None:
        """把轴下小方块对齐到刻度行（数据 x → 场景 x，轴线上方几像素）。"""
        if not getattr(self, "_ab_axis_pos", None):
            return
        (_x0, _x1), (y0, _y1) = self._plot.vb.viewRange()
        for t, xv in self._ab_axis_pos:
            p = self._plot.vb.mapViewToScene(QPointF(float(xv), float(y0)))
            t.setPos(p.x(), p.y() + 2)

    def _clear_ab_texts(self) -> None:
        for t in getattr(self, "_ab_texts", []):
            self.removeItem(t)
        self._ab_texts = []
        for t in getattr(self, "_ab_axis_texts", []):
            try:
                self.scene().removeItem(t)
            except RuntimeError:
                pass
        self._ab_axis_texts = []
        self._ab_axis_pos = []

    def set_ab_points(self, points: list[tuple[float, float, str]]) -> None:
        """非时间横轴用的"对应数据点"：(x, y, 颜色)。"""
        self._ab_points = list(points or [])
        if self._ab_on:
            self._refresh_ab_marks()

    def _ab_is_time_axis(self) -> bool:
        """横轴是不是"时间"：日期列算，SysTime/时间 这类秒数数值列也算。"""
        return self._xkind == "time" or (self._xkind == "value"
                                         and _timeish(self._xlabel))

    def _refresh_ab_marks(self) -> None:
        """按横轴类型重建 A/B 标记。"""
        if not self._ab_on or self._ab_a is None:
            return
        self._clear_ab_texts()
        a = float(self._ab_a.value())
        b = float(self._ab_b.value())
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        span = max(1e-12, x1 - x0)
        vspan = max(1e-12, y1 - y0)
        time_axis = self._ab_is_time_axis()
        self._ab_a.setVisible(time_axis)
        self._ab_b.setVisible(time_axis)
        self._ab_dots.setVisible(False)

        if time_axis:
            self._ab_marks.setVisible(False)
            dots: list[tuple[float, float, str]] = []
            # A 的读数在线左侧、B 的在线右侧（按用户要求固定，不再自动翻边）
            for x, side in ((a, 1.0), (b, 0.0)):
                for key, px, py in self.ab_points_at(x):
                    color = self._color.get(key, PALETTE[0])
                    dy = self.disp_y(key, px, py)
                    dots.append((px, dy, color))
                    fy = (dy - y0) / vspan
                    ax_y = 0.0 if fy > 0.9 else (1.0 if fy < 0.16 else 0.5)
                    r = self._ab_text_item(
                        _fmt_label(py), color, anchor=(side, ax_y),
                        fill=_label_brush(235),
                        border=pg.mkPen(color, width=1.0), z=27)
                    off = -span * 0.006 if side else span * 0.006
                    r.setPos(px + off, dy + (vspan * 0.05 if fy < 0.16 else 0.0))
            if dots:
                self._ab_dots.setData(
                    x=[d[0] for d in dots], y=[d[1] for d in dots],
                    brush=[pg.mkBrush(d[2]) for d in dots],
                    pen=pg.mkPen(MARKER_OUTLINE, width=1.2),
                )
            self._ab_dots.setVisible(bool(dots))
            # 轴刻度行：A、B 的时间块，中间夹一个"间隔"块
            style = _alpha_brush(AXIS_CHIP_BG, 245)
            for x in (a, b):
                self._ab_axis_pos.append((self._ab_axis_text(self._ab_fmt_x(x), style), x))
            # 中间写区间长度：只要数字（"间隔"两字省掉），三块允许叠在一起
            mid = (a + b) / 2.0
            span_txt = (_fmt_ab_span(b - a, self._xkind) if self._xkind == "time"
                        else _fmt_value(b - a, 2))
            self._ab_axis_pos.append((self._ab_axis_text(span_txt, style), mid))
            self._place_ab_axis_texts()
        else:
            # 非时间横轴：不画竖线，只把 A/B 对应的数据点标出来
            self._ab_marks.setVisible(True)
            pts = list(self._ab_points)
            if pts:
                self._ab_marks.setData(
                    x=[p[0] for p in pts],
                    y=[p[1] for p in pts],
                    brush=[pg.mkBrush(p[2]) for p in pts],
                    pen=pg.mkPen(MARKER_OUTLINE, width=1.2),
                )
            else:
                self._ab_marks.setData(x=[], y=[])

    def _on_ab_view_change(self, *_a) -> None:
        """纵轴范围变了：轴下的时间标签要跟着贴到新的轴线上。"""
        if self._event_items:
            self._refresh_event_label_y()
        if not getattr(self, "_ab_on", False):
            return
        self._ab_view_timer.start()

    def _on_mouse_moved(self, pos) -> None:
        """十字光标与读数。鼠标事件本身走 viewport 的事件过滤器。"""
        now = time.monotonic()
        if len(self._curves) > 30 and now - self._hover_last < 0.012:
            return
        self._hover_last = now
        if getattr(self, "_ab_dragging", False) or getattr(
                self, "_event_dragging", False):
            self._hide_cursor()
            return
        if not self._curves or not self._plot.sceneBoundingRect().contains(pos):
            self._hide_cursor()
            self.hovered.emit(self, float("nan"), {})
            return

        pt = self._plot.vb.mapSceneToView(pos)
        xd = float(pt.x())

        values: dict[str, float] = {}
        xs, ys, brushes = [], [], []
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None:
                continue
            xd_arr, yd_arr = pair
            if xd_arr.size == 0:
                continue
            i = int(np.searchsorted(xd_arr, xd))
            i = min(max(i, 0), xd_arr.size - 1)
            if i > 0 and abs(xd_arr[i - 1] - xd) < abs(xd_arr[i] - xd):
                i -= 1
            yd = float(yd_arr[i])           # 读数永远是原始工程值
            name, tag = self._meta.get(key, (key, ""))
            values[f"{tag}/{name}" if tag else name] = yd
            xs.append(float(xd_arr[i]))
            ys.append(self.disp_y(key, xd_arr[i], yd))
            brushes.append(pg.mkBrush(self._color.get(key, PALETTE[0])))

        self._vline.setPos(xd)
        self._vline.setVisible(True)
        self._dots.setData(x=xs, y=ys, brush=brushes)
        self._dots.setVisible(bool(xs))
        self._sync_hover_labels(xd)
        self.hovered.emit(self, xd, values)

    def _sync_hover_labels(self, xd: float) -> None:
        """鼠标处的读数：和 A 游标同样的白底彩框，跟着曲线走、移开就隐藏。"""
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        span = max(1e-12, x1 - x0)
        vspan = max(1e-12, y1 - y0)
        seen: set[str] = set()
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            xs_arr, ys_arr = pair
            i = int(np.searchsorted(xs_arr, xd))
            i = min(max(i, 0), xs_arr.size - 1)
            if i > 0 and abs(xs_arr[i - 1] - xd) < abs(xs_arr[i] - xd):
                i -= 1
            px, raw_py = float(xs_arr[i]), float(ys_arr[i])
            py = self.disp_y(key, px, raw_py)
            color = self._color.get(key, PALETTE[0])
            lab = self._hover_labels.get(key)
            if lab is None:
                lab = pg.TextItem("", anchor=(0, 0.5),
                                  fill=_label_brush(235),
                                  border=pg.mkPen(color, width=1.0))
                lab.setZValue(29)
                self.addItem(lab, ignoreBounds=True)
                self._hover_labels[key] = lab
            size = max(7, self.eff_font_pt() - 1)
            lab.setHtml(f"<span style='font-size:{size}pt; color:{color}'>"
                        f"{_fmt_label(raw_py)}</span>")
            fy = (py - y0) / vspan
            fx = (px - x0) / span
            ax_x = 1.0 if fx > 0.9 else 0.0
            ax_y = 0.0 if fy > 0.9 else (1.0 if fy < 0.1 else 0.5)
            lab.setAnchor((ax_x, ax_y))
            lab.setPos(px + (-span * 0.006 if ax_x else span * 0.006),
                       py + (vspan * 0.045 if fy < 0.1 else 0.0))
            lab.setVisible(True)
            seen.add(key)
        for key, lab in self._hover_labels.items():
            if key not in seen:
                lab.setVisible(False)


# ------------------------------------------------------------------ 选轴对话框


class AxisDialog(QDialog):
    """挑横轴变量：一个筛选框 + 一个固定大小的列表。"""

    def __init__(self, items: list[tuple[str, str]], current: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择横轴变量")
        self.resize(330, 430)
        self.setMinimumSize(280, 300)

        self.selected = current
        self._items = list(items)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("输入关键字筛选…（回车选第一条）")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        self.edit.returnPressed.connect(self._accept_first)
        lay.addWidget(self.edit)

        self.listw = QListWidget(self)
        self.listw.setUniformItemSizes(True)
        self.listw.itemDoubleClicked.connect(lambda _i: self._accept())
        lay.addWidget(self.listw, 1)

        self.count_label = QLabel("", self)
        self.count_label.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(self.count_label)

        box = _ok_cancel(self)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._populate()
        self.edit.setFocus()

    def _populate(self) -> None:
        key = self.edit.text().strip().lower()
        keep = self.listw.currentItem()
        keep_val = keep.data(Qt.UserRole) if keep is not None else self.selected

        self.listw.clear()
        shown = 0
        for label, val in self._items:
            if key and key not in label.lower():
                continue
            # 当前生效的那条打勾并加粗，一眼能看出"现在是什么"
            item = QListWidgetItem(("✓ " if val == self.selected else "   ") + label)
            item.setData(Qt.UserRole, val)
            if val == self.selected:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.listw.addItem(item)
            shown += 1
            if val == keep_val:
                self.listw.setCurrentItem(item)

        self.count_label.setText(f"共 {shown} 条候选")
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)

    def _refilter(self, _text: str) -> None:
        self._populate()

    def _accept_first(self) -> None:
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)
        self._accept()

    def _accept(self) -> None:
        item = self.listw.currentItem()
        if item is not None:
            self.selected = item.data(Qt.UserRole)
        self.accept()


class AddCurveDialog(QDialog):
    """添加曲线：一行两列——左边选数据组，右边选列名。

    要的是"选一条曲线"这件小事，不该把整个工作区的列摊成一张表让人滚。
    组多的时侯先在左列挑文件，右列就只剩这个文件的列；键盘上下键能直接选。
    """

    def __init__(self, rows: list[tuple[str, str, str]],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("添加曲线")
        self.selected = ""
        self._rows = list(rows)          # (数据组, 列名, key)
        self._tag = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.setColumnStretch(1, 1)

        self.gcombo = QComboBox(self)
        self.gcombo.setToolTip("曲线取自哪个数据文件（数据组）")
        self.gcombo.currentIndexChanged.connect(self._on_group)
        self.ncombo = QComboBox(self)
        self.ncombo.setToolTip("该数据组里的哪一列")
        # 长文件名不该把窗口撑到半屏：按"最短内容长度"定宽，长名字靠 tooltip
        for _c in (self.gcombo, self.ncombo):
            _c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            _c.setMinimumContentsLength(20)
        for r, (cap, w) in enumerate((("数据组", self.gcombo), ("列名", self.ncombo))):
            lab = QLabel(cap, self)
            lab.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
            form.addWidget(lab, r, 0)
            form.addWidget(w, r, 1)
        lay.addLayout(form)

        self.count_label = QLabel("", self)
        self.count_label.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        self.count_label.setWordWrap(True)
        lay.addWidget(self.count_label)
        lay.addStretch(1)

        box = _ok_cancel(self)
        box.button(QDialogButtonBox.Ok).setText("添加")
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._fill_groups()
        self.gcombo.setFocus()

    def _fill_groups(self) -> None:
        """左列：每个数据组一行（保持传入顺序）。有几条候选就报几列。"""
        seen: dict[str, int] = {}
        for tag, _name, _key in self._rows:
            seen[tag] = seen.get(tag, 0) + 1
        self.gcombo.blockSignals(True)
        self.gcombo.clear()
        for tag, n in seen.items():
            self.gcombo.addItem(i18n.t(f"{tag}（{n} 列）"), tag)
        self.gcombo.blockSignals(False)
        if seen:
            self.gcombo.setCurrentIndex(0)
            self._fill_names(self.gcombo.currentData() or "")
        else:
            self._fill_names("")

    def _fill_names(self, tag: str) -> None:
        """右列：换组就换一组列名，默认选第一条。"""
        self._tag = str(tag or "")
        self.ncombo.clear()
        for t, name, key in self._rows:
            if t == self._tag:
                self.ncombo.addItem(name, key)
        if self.ncombo.count():
            self.ncombo.setCurrentIndex(0)
        total = sum(1 for t, _n, _k in self._rows if t == self._tag)
        self.count_label.setText(
            f"这一组 {total} 列 · 工作区共 {len(self._rows)} 条候选"
            if self._tag else f"共 {len(self._rows)} 条候选")
        self.gcombo.setToolTip(f"{self._tag}\n曲线取自这个数据文件" if self._tag else "")

    def _on_group(self, _idx: int) -> None:
        self._fill_names(self.gcombo.currentData() or "")

    def _accept(self) -> None:
        val = self.ncombo.currentData()
        if val:
            self.selected = str(val)
            self.accept()

    # 供别的代码/测试按"列名"取当前选择
    def current_key(self) -> str:
        return str(self.ncombo.currentData() or "")


# ------------------------------------------------------------------ 曲线样式 / 数据筛选


@dataclass
class FilterRule:
    """一条数据筛选规则：列名 + 比较 + 参数（介于用 v1、v2，其余只用 v1）。"""

    col: str
    op: str            # eq ne gt ge lt le between notbetween
    v1: float = 0.0
    v2: float = 0.0
    by_group: dict[str, str] = field(default_factory=dict)

    OPS = {
        "eq": "等于", "ne": "不等于",
        "gt": "大于", "ge": "大于等于",
        "lt": "小于", "le": "小于等于",
        "between": "介于", "notbetween": "不介于",
    }

    def col_for(self, g: Group) -> str | None:
        """这条规则在该组数据里用哪一列；None = 该组没有对应列，规则不生效。"""
        got = self.by_group.get(g.uid) if self.by_group else None
        if got:
            return got
        if self.col and self.col in g.header:
            return self.col
        return None

    def apply(self, a: np.ndarray) -> np.ndarray:
        """对一列数值算行掩码（NaN 行一律 False）。"""
        ok = np.isfinite(a)
        with np.errstate(invalid="ignore"):
            if self.op == "eq":
                m = a == self.v1
            elif self.op == "ne":
                m = a != self.v1
            elif self.op == "gt":
                m = a > self.v1
            elif self.op == "ge":
                m = a >= self.v1
            elif self.op == "lt":
                m = a < self.v1
            elif self.op == "le":
                m = a <= self.v1
            elif self.op == "notbetween":
                m = (a < self.v1) | (a > self.v2)
            else:                                   # between（默认）
                m = (a >= self.v1) & (a <= self.v2)
        return m & ok

    def describe(self, col: str | None = None) -> str:
        name = self.OPS.get(self.op, self.op)
        col = self.col if col is None else col
        if self.op in ("between", "notbetween"):
            return f"{col} {name} [{_fmt_value(self.v1)}, {_fmt_value(self.v2)}]"
        return f"{col} {name} {_fmt_value(self.v1)}"


class CurveStyleDialog(QDialog):
    """单条曲线的颜色、线型与数据点形状：预设色板 + 预设线型，点一下就选。"""

    def __init__(self, name: str, color: str, lstyle: str, parent=None,
                 mark: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"曲线样式 — {name}")
        self.setMinimumWidth(360)
        self._color = color
        self._lstyle = lstyle if lstyle in _LS2QT else "solid"
        # 认不出的形状（旧工程/手改的 json）退回第一档，不让按钮全部失去选中态
        self._mark = mark if any(mark == k for _t, k in MARKER_STYLES) else _MARK_CYCLE[0]
        self._color_btns: dict[str, QPushButton] = {}
        self._style_btns: dict[str, QPushButton] = {}
        self._mark_btns: dict[str, QPushButton] = {}

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        cap1 = QLabel("颜色")
        cap1.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap1)

        grid = QGridLayout()
        grid.setSpacing(6)
        for i, hex_color in enumerate(_preset_colors()):
            b = QPushButton()
            b.setFixedSize(26, 26)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(hex_color)
            b.setStyleSheet(
                f"QPushButton {{ background: {hex_color}; border: 1px solid {BORDER};"
                f" border-radius: 6px; }}")
            b.clicked.connect(lambda _c=False, h=hex_color: self._set_color(h))
            grid.addWidget(b, i // 8, i % 8)
            self._color_btns[hex_color] = b
        lay.addLayout(grid)

        cap2 = QLabel("线型")
        cap2.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap2)

        row = QHBoxLayout()
        row.setSpacing(6)
        for text, key in LINE_STYLES:
            b = QPushButton()
            b.setFixedSize(54, 28)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(text)
            b.setIcon(_line_icon(key))
            b.setIconSize(QSize(44, 14))
            b.clicked.connect(lambda _c=False, k=key: self._set_lstyle(k))
            row.addWidget(b)
            self._style_btns[key] = b
        row.addStretch(1)
        lay.addLayout(row)

        cap3 = QLabel("数据点形状")
        cap3.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap3)

        mrow = QHBoxLayout()
        mrow.setSpacing(6)
        for text, key in MARKER_STYLES:
            b = QPushButton()
            b.setFixedSize(40, 28)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(text)
            b.setIcon(_mark_icon(key))
            b.setIconSize(QSize(28, 16))
            b.clicked.connect(lambda _c=False, k=key: self._set_mark(k))
            mrow.addWidget(b)
            self._mark_btns[key] = b
        mrow.addStretch(1)
        lay.addLayout(mrow)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._sync()

    # -- 选择 ----------------------------------------------------------
    def _set_color(self, hex_color: str) -> None:
        self._color = hex_color
        self._sync()

    def _set_lstyle(self, key: str) -> None:
        self._lstyle = key
        self._sync()

    def _set_mark(self, key: str) -> None:
        self._mark = key
        self._sync()

    def _sync(self) -> None:
        """选中的色块加一圈深色描边（其余保持细边），线型/形状按钮同理。"""
        for hex_color, b in self._color_btns.items():
            on = hex_color.lower() == self._color.lower()
            b.setStyleSheet(
                f"QPushButton {{ background: {hex_color};"
                f" border: {3 if on else 1}px solid "
                f"{'#274a76' if on else BORDER}; border-radius: 6px; }}")
        for key, b in self._style_btns.items():
            on = key == self._lstyle
            b.setStyleSheet(
                f"QPushButton {{ background: {'#dfe9f7' if on else '#ffffff'};"
                f" border: 1px solid {'#86aee2' if on else BORDER};"
                f" border-radius: 6px; }}")
        for key, b in self._mark_btns.items():
            on = key == self._mark
            b.setStyleSheet(
                f"QPushButton {{ background: {'#dfe9f7' if on else '#ffffff'};"
                f" border: 1px solid {'#86aee2' if on else BORDER};"
                f" border-radius: 6px; }}")

    def result_style(self) -> tuple[str, str]:
        return self._color, self._lstyle

    def result_mark(self) -> str:
        """单独取形状：result_style 保持两元组，旧调用方不用改。"""
        return self._mark


def _mark_icon(mark: str) -> QIcon:
    """标记形状小图标：30×18 的方格，按目标形状画一个。"""
    pm = QPixmap(30, 18)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    symbol, filled = _mark_parts(mark)
    p.setPen(QPen(QColor(FG), 1.6))
    p.setBrush(QColor(FG) if filled else Qt.NoBrush)
    cx, cy, r = 15.0, 9.0, 5.0
    if symbol == "o":
        p.drawEllipse(QPointF(cx, cy), r, r)
    elif symbol == "s":
        p.drawRect(QRectF(cx - r, cy - r, 2 * r, 2 * r))
    elif symbol == "t":
        p.drawPolygon(QPolygonF([QPointF(cx, cy - r - 1.0),
                                 QPointF(cx + r + 1.0, cy + r),
                                 QPointF(cx - r - 1.0, cy + r)]))
    elif symbol == "d":
        p.drawPolygon(QPolygonF([QPointF(cx, cy - r - 1.0),
                                 QPointF(cx + r, cy),
                                 QPointF(cx, cy + r + 1.0),
                                 QPointF(cx - r, cy)]))
    elif symbol == "x":
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
        p.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
    else:                                   # "+" 以及任何没认出来的形状
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - r - 1.0, cy), QPointF(cx + r + 1.0, cy))
        p.drawLine(QPointF(cx, cy - r - 1.0), QPointF(cx, cy + r + 1.0))
    p.end()
    return QIcon(pm)


def _line_icon(key: str) -> QIcon:
    """线型小图标：一条 44×14 的线，按目标线型画。"""
    pm = QPixmap(44, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(FG), 2.0)
    pen.setStyle(_LS2QT.get(key, Qt.SolidLine))
    p.setPen(pen)
    p.drawLine(2, 7, 42, 7)
    p.end()
    return QIcon(pm)


def _dedupe_rules(rules: list[FilterRule]) -> list[FilterRule]:
    out: list[FilterRule] = []
    seen: set[tuple] = set()
    for r in rules:
        k = (r.col, r.op, round(r.v1, 12), round(r.v2, 12), tuple(sorted(r.by_group.items())))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


class _ColumnList(QListWidget):
    """左栏：支持 Shift/Ctrl 和按住左键拖过一段连续多选。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSelectionMode(QListWidget.ExtendedSelection)
        self.setUniformItemSizes(True)
        self._anchor = -1
        self._drag = False

    def mousePressEvent(self, ev) -> None:      # noqa: N802
        idx = self.indexAt(ev.position().toPoint())
        self._anchor = idx.row() if idx.isValid() else -1
        mods = ev.modifiers()
        self._drag = (idx.isValid() and not (mods & (Qt.ShiftModifier | Qt.ControlModifier)))
        if self._drag:
            self.clearSelection()
            self.setCurrentRow(self._anchor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:       # noqa: N802
        if not self._drag or self._anchor < 0:
            super().mouseMoveEvent(ev)
            return
        idx = self.indexAt(ev.position().toPoint())
        if idx.isValid():
            lo, hi = sorted((self._anchor, idx.row()))
            self.clearSelection()
            for r in range(lo, hi + 1):
                self.item(r).setSelected(True)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:    # noqa: N802
        self._drag = False
        super().mouseReleaseEvent(ev)


class ColumnSelectDialog(QDialog):
    """宽表载入前的列选择：左栏候选、右栏已选，支持批量移动。"""

    def __init__(self, header: list[str], path: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择要载入的列")
        self.resize(720, 580)
        self._all = list(header)
        lay = QVBoxLayout(self)
        tip = QLabel(f"{os.path.basename(path)} 共 {len(header)} 列（超过 "
                     f"{COLUMN_PICK_THRESHOLD} 列）。\n"
                     "左栏可 Shift/Ctrl 多选，或按住左键拖过一段；双击/箭头加入右栏。"
                     "未选列不解析、不占内存。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("在左栏筛选列…")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        lay.addWidget(self.edit)

        body = QHBoxLayout()
        left_box = QVBoxLayout()
        left_box.addWidget(QLabel("可选列"))
        self.available = _ColumnList()
        for name in self._all:
            it = QListWidgetItem(name)
            it.setSizeHint(QSize(0, 22))
            self.available.addItem(it)
        left_box.addWidget(self.available, 1)
        body.addLayout(left_box, 1)

        mid = QVBoxLayout()
        mid.addStretch(1)
        self.btn_add = QPushButton("加入 →")
        self.btn_remove = QPushButton("← 移回")
        self.btn_all = QPushButton("全部加入 ⇉")
        self.btn_none = QPushButton("全部移回 ⇇")
        self.btn_add.clicked.connect(self._move_right)
        self.btn_remove.clicked.connect(self._move_left)
        self.btn_all.clicked.connect(self._move_all)
        self.btn_none.clicked.connect(self._move_none)
        for b in (self.btn_add, self.btn_remove, self.btn_all, self.btn_none):
            mid.addWidget(b)
        mid.addStretch(1)
        body.addLayout(mid)

        right_box = QVBoxLayout()
        right_box.addWidget(QLabel("已选列"))
        self.selected = _ColumnList()
        right_box.addWidget(self.selected, 1)
        body.addLayout(right_box, 1)
        lay.addLayout(body, 1)

        self.count_label = QLabel()
        lay.addWidget(self.count_label)
        self.available.itemDoubleClicked.connect(lambda _it: self._move_right())
        self.selected.itemDoubleClicked.connect(lambda _it: self._move_left())
        self._update_count()
        box = _ok_cancel(self, "载入")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _move_right(self) -> None:
        for it in list(self.available.selectedItems()):
            self.available.takeItem(self.available.row(it))
            self.selected.addItem(it)
        self._update_count()

    def _move_left(self) -> None:
        for it in list(self.selected.selectedItems()):
            self.selected.takeItem(self.selected.row(it))
            self.available.addItem(it)
        self._update_count()

    def _move_all(self) -> None:
        while self.available.count():
            self.selected.addItem(self.available.takeItem(0))
        self._update_count()

    def _move_none(self) -> None:
        while self.selected.count():
            self.available.addItem(self.selected.takeItem(0))
        self._update_count()

    def _update_count(self) -> None:
        self.count_label.setText(f"已选 {self.selected.count()} / {len(self._all)} 列")

    def _refilter(self, text: str) -> None:
        key = text.strip().lower()
        for i in range(self.available.count()):
            it = self.available.item(i)
            it.setHidden(bool(key) and key not in it.text().lower())

    def selected_columns(self) -> list[str]:
        return [self.selected.item(i).text() for i in range(self.selected.count())]


class BookmarkDialog(QDialog):
    """A-B 区间书签：双击/应用切换，名称可改，删除不需要的。"""

    def __init__(self, area, parent=None) -> None:
        super().__init__(parent)
        self.area = area
        self.setWindowTitle("区间书签")
        self.resize(460, 300)
        self._filling = False           # 屏蔽填表时触发的 itemChanged
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["名称", "开始", "结束", "间隔"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 只有名称列可编辑；起止/间隔是只读快照，改了没有意义
        self.table.setEditTriggers(QTableWidget.DoubleClicked
                                   | QTableWidget.EditKeyPressed)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(self._on_double)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b_apply = QPushButton("应用")
        b_rename = QPushButton("重命名")
        b_del = QPushButton("删除")
        b_close = QPushButton("关闭")
        b_apply.clicked.connect(self._apply)
        b_rename.clicked.connect(self._rename)
        b_del.clicked.connect(self._delete)
        b_close.clicked.connect(self.reject)
        row.addWidget(b_apply)
        row.addWidget(b_rename)
        row.addWidget(b_del)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        bms = self.area.ab_bookmarks
        self._filling = True
        try:
            self.table.setRowCount(len(bms))
            for i, bm in enumerate(bms):
                self.table.setItem(i, 0, QTableWidgetItem(str(bm.get("name", ""))))
                for j, v in enumerate((bm.get("a"), bm.get("b")), start=1):
                    item = QTableWidgetItem(_fmt_value(float(v), 2))
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    self.table.setItem(i, j, item)
                span = abs(float(bm.get("b", 0)) - float(bm.get("a", 0)))
                item = QTableWidgetItem(_fmt_value(span, 3))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, 3, item)
        finally:
            self._filling = False

    def _index(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _on_double(self, index) -> None:
        # 名称列交给编辑器，其余列双击＝应用并定位
        if index.column() == 0:
            return
        self._apply()

    def _rename(self) -> None:
        i = self._index()
        if i >= 0:
            self.table.setCurrentCell(i, 0)
            self.table.editItem(self.table.item(i, 0))

    def _on_item_changed(self, item) -> None:
        """名称列编辑落定 → 写回书签并通知工程已改；空名回退旧值。"""
        if self._filling or item.column() != 0:
            return
        i = item.row()
        if not (0 <= i < len(self.area.ab_bookmarks)):
            return
        name = item.text().strip()
        if not name:
            self._filling = True
            item.setText(str(self.area.ab_bookmarks[i].get("name", "")))
            self._filling = False
            return
        if name == self.area.ab_bookmarks[i].get("name", ""):
            return
        self.area.ab_bookmarks[i]["name"] = name
        self.area.changed.emit()

    def _apply(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.goto_ab_bookmark(i)
            self.accept()

    def _delete(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.delete_ab_bookmark(i)
            self._fill()


class AddEventDialog(QDialog):
    """添加时间点：名称（可空）、时刻，或按条件取第一个满足点。

    条件与「筛选数据」同一套：列 + 运算符 + 阈值。区别只是这里不裁剪数据，
    只在命中行里取第一行的横轴值当时间点的时刻。
    """

    def __init__(self, area, x0: float, parent=None) -> None:
        super().__init__(parent)
        self.area = area
        self.x_value = float(x0)
        self._col = ""
        self.setWindowTitle("添加时间点")
        self.resize(470, 260)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(6)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("可留空：竖线旁不显示名字")
        form.addRow("名称", self.name_edit)

        self.x_edit = QLineEdit(_fmt_value(self.x_value, 4))
        self.x_edit.setToolTip("时间点在横轴上的位置；勾选条件时以条件算出的点为准")
        form.addRow("时刻", self.x_edit)

        self.chk_cond = QCheckBox("按条件定位：取第一个满足条件的点")
        self.chk_cond.toggled.connect(self._sync_cond_enabled)
        form.addRow(self.chk_cond)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.col_btn = QPushButton("选择列…")
        self.col_btn.clicked.connect(self._pick_col)
        self.op_combo = QComboBox()
        for key, label in FilterRule.OPS.items():
            self.op_combo.addItem(label, key)
        self.op_combo.currentIndexChanged.connect(self._update_preview)
        self.v1 = QDoubleSpinBox()
        self.v2 = QDoubleSpinBox()
        for sp in (self.v1, self.v2):
            sp.setRange(-1e12, 1e12)
            sp.setDecimals(3)
            sp.setFixedWidth(86)
            sp.setKeyboardTracking(False)   # 别每敲一个字符就扫一遍数据
            sp.valueChanged.connect(self._update_preview)
        row.addWidget(self.col_btn, 1)
        row.addWidget(self.op_combo)
        row.addWidget(self.v1)
        row.addWidget(self.v2)
        form.addRow("条件", row)

        self.chk_readings = QCheckBox("显示曲线读数")
        self.chk_readings.setToolTip("读数框贴曲线交点，时刻块贴横轴刻度行（与 A-B 的 A 一致）")
        self.chk_readings.setChecked(True)
        self.chk_simple = QCheckBox("简化显示（不画竖线）")
        self.chk_simple.setToolTip("不画竖线与轴下时刻块，读数框换成三行："
                                   "名称 / X: … / Y: …")
        self.chk_simple.toggled.connect(self._sync_simple)
        flags = QHBoxLayout()
        flags.addWidget(self.chk_readings)
        flags.addWidget(self.chk_simple)
        flags.addStretch(1)
        form.addRow("显示", flags)
        lay.addLayout(form)

        self.hint = QLabel("")
        self.hint.setObjectName("hintLabel")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint, 1)

        box = _ok_cancel(self)
        box.button(QDialogButtonBox.Ok).setText("添加")
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._cols, _g = area.event_source()
        if self._cols:
            self._col = self._cols[0]
            self.col_btn.setText(self._col)
        else:
            self.chk_cond.setEnabled(False)
            self.hint.setText("当前没有可用的数据列，只能按时刻添加。")
        self._sync_cond_enabled(False)

    # -- 条件 ----------------------------------------------------------
    def _sync_cond_enabled(self, on: bool) -> None:
        for w in (self.col_btn, self.op_combo, self.v1, self.v2):
            w.setEnabled(bool(on))
        self._update_preview()

    def _sync_simple(self, on: bool) -> None:
        """简化形态只影响时刻块的画法；读数是否显示仍由读数开关自己决定。"""
        self.chk_readings.setToolTip(
            "简化形态：读数框换成三行（名称 / X / Y）；关掉后只剩交点圆点"
            if on else
            "读数框贴曲线交点，时刻块贴横轴刻度行（与 A-B 的 A 一致）")

    def _pick_col(self) -> None:
        if not self._cols:
            return
        dlg = FilterRuleDialog(self._cols, self._col, self)
        if dlg.exec() == QDialog.Accepted and dlg.selected:
            self._col = dlg.selected
            self.col_btn.setText(self._col)
            self._update_preview()

    def _eval(self) -> float | None:
        if not self._col:
            return None
        op = str(self.op_combo.currentData() or "gt")
        return self.area.first_x_where(
            self._col, op, float(self.v1.value()), float(self.v2.value()))

    def _update_preview(self, *_a) -> None:
        if not self.chk_cond.isChecked():
            self.hint.setText("")
            return
        if not self._col:
            self.hint.setText("先选一列。")
            return
        x = self._eval()
        self.hint.setText("没有采样点满足该条件，阈值调一调再试。"
                          if x is None else f"第一个满足条件的点：{_fmt_value(x, 4)}")

    def _accept(self) -> None:
        if self.chk_cond.isChecked():
            x = self._eval()
            if x is None:
                self.hint.setText("没有采样点满足该条件，请调整阈值。")
                return
            self.x_value = float(x)
        else:
            try:
                x = float(self.x_edit.text().strip())
            except ValueError:
                self.hint.setText("时刻需要是数字。")
                return
            if not np.isfinite(x):
                self.hint.setText("时刻需要是有限数值。")
                return
            self.x_value = x
        self.accept()

    def event_name(self) -> str:
        return self.name_edit.text().strip()

    def readings_on(self) -> bool:
        return self.chk_readings.isChecked()

    def simple_on(self) -> bool:
        return self.chk_simple.isChecked()


class EventDialog(QDialog):
    """时间点管理：切换到时刻，改名字，删除。"""

    def __init__(self, area, parent=None) -> None:
        super().__init__(parent)
        self.area = area
        self.setWindowTitle("时间点管理")
        self.resize(560, 320)
        self._filling = False
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["名称", "时刻", "读数", "简化"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 名称那一格双击才改名；读数/简化是勾选框，不进入文字编辑
        self.table.setEditTriggers(QTableWidget.DoubleClicked
                                   | QTableWidget.EditKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for _c in (1, 2, 3):
            hh.setSectionResizeMode(_c, QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(self._on_double)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b_add = QPushButton("添加…")
        b_goto = QPushButton("定位")
        b_rename = QPushButton("重命名")
        b_del = QPushButton("删除")
        b_close = QPushButton("关闭")
        b_add.clicked.connect(self._add)
        b_goto.clicked.connect(self._goto)
        b_rename.clicked.connect(self._rename)
        b_del.clicked.connect(self._delete)
        b_close.clicked.connect(self.reject)
        for b in (b_add, b_goto, b_rename, b_del):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        self._filling = True
        try:
            self.table.setRowCount(len(self.area.event_marks))
            for i, ev in enumerate(self.area.event_marks):
                name_item = QTableWidgetItem(str(ev.get("name", "")))
                self.table.setItem(i, 0, name_item)
                x_item = QTableWidgetItem(_fmt_value(float(ev.get("x", 0.0)), 2))
                x_item.setFlags(x_item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, 1, x_item)
                self.table.setItem(
                    i, 2, self._flag_item(bool(ev.get("readings", True))))
                self.table.setItem(
                    i, 3, self._flag_item(bool(ev.get("simple", False))))
        finally:
            self._filling = False

    def _index(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _on_double(self, index) -> None:
        if index.column() == 0:
            return
        self._goto()

    @staticmethod
    def _flag_item(on: bool) -> QTableWidgetItem:
        """只带勾选框的格子（不能输入文字）。"""
        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        return it

    def _on_item_changed(self, item) -> None:
        if self._filling:
            return
        i = item.row()
        if not (0 <= i < len(self.area.event_marks)):
            return
        ev = self.area.event_marks[i]
        if item.column() == 0:
            # 允许清空：空名只是"竖线旁不写名字"，时间点本身还在
            name = item.text().strip()
            if name != str(ev.get("name", "")):
                self.area.rename_event(i, name)
        elif item.column() == 2:
            on = item.checkState() == Qt.Checked
            if on != bool(ev.get("readings", True)):
                self.area.set_event_flag(i, "readings", on)
        elif item.column() == 3:
            on = item.checkState() == Qt.Checked
            if on != bool(ev.get("simple", False)):
                self.area.set_event_flag(i, "simple", on)

    def _add(self) -> None:
        self.area._add_event_here()
        self._fill()

    def _goto(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.goto_event(i)

    def _rename(self) -> None:
        i = self._index()
        if i >= 0:
            self.table.setCurrentCell(i, 0)
            self.table.editItem(self.table.item(i, 0))

    def _delete(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.delete_event(i)
            self._fill()


class FilterRuleDialog(QDialog):
    """挑一条筛选规则的列名：和「设置横轴」同一个样子。"""

    def __init__(self, columns: list[str], current: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择筛选变量")
        self.resize(330, 430)
        self.setMinimumSize(280, 300)
        self.selected = current
        self._items = [(n, n) for n in columns]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("输入关键字筛选…（回车选第一条）")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        self.edit.returnPressed.connect(self._accept_first)
        lay.addWidget(self.edit)

        self.listw = QListWidget(self)
        self.listw.setUniformItemSizes(True)
        self.listw.itemDoubleClicked.connect(lambda _i: self._accept())
        # 列表本身就是滚动栏：对话框高度压到 430，列名再多也只在这个框里滚
        self.listw.setMinimumHeight(200)
        lay.addWidget(self.listw, 1)

        self.count_label = QLabel("", self)
        self.count_label.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(self.count_label)

        box = _ok_cancel(self)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._populate()
        self.edit.setFocus()

    def _populate(self) -> None:
        key = self.edit.text().strip().lower()
        self.listw.clear()
        shown = 0
        for label, val in self._items:
            if key and key not in label.lower():
                continue
            item = QListWidgetItem(("✓ " if val == self.selected else "   ") + label)
            item.setData(Qt.UserRole, val)
            if val == self.selected:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.listw.addItem(item)
            shown += 1
        self.count_label.setText(f"共 {shown} 条候选")
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)

    def _refilter(self, _text: str) -> None:
        self._populate()

    def _accept_first(self) -> None:
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)
        self._accept()

    def _accept(self) -> None:
        item = self.listw.currentItem()
        if item is not None:
            self.selected = item.data(Qt.UserRole)
        self.accept()


class ColumnPickerButton(QPushButton):
    """一个按钮，点开就是"关键字过滤 + 滚动列表"的选列对话框。"""

    def __init__(self, columns: list[str], current: str = "", parent=None,
                 title: str = "选择列") -> None:
        super().__init__(parent)
        self._columns = list(columns)
        self.value = current
        self._title = title
        self.setCursor(Qt.PointingHandCursor)
        # 描边 + 末尾小三角：平铺样式的按钮放在表格里会像一段文字，看不出能点
        self.setStyleSheet(
            f"QPushButton {{ border: 1px solid {BORDER}; border-radius: 4px;"
            f" background: {PANEL_BG}; color: {FG}; padding: 2px 6px;"
            f" text-align: left; }}"
            f"QPushButton:hover {{ border-color: {ACCENT}; }}"
        )
        self.setFixedHeight(26)
        self.clicked.connect(self._open)
        self._sync_text()

    def _sync_text(self) -> None:
        self.setText(self.value or "（选择列…）")
        self.setToolTip("点击选择列（可输入关键字筛选）：" + (self.value or "未选"))

    def _open(self) -> None:
        dlg = FilterRuleDialog(self._columns, self.value, self, )
        dlg.setWindowTitle(self._title)
        if dlg.exec() == QDialog.Accepted and dlg.selected:
            self.value = dlg.selected
            self._sync_text()

    def currentText(self) -> str:           # 与 QComboBox 同名，读回规则时不用分支
        return self.value

class FilterDialog(QDialog):
    """数据筛选规则编辑器（条件之间是与的关系）。"""

    def __init__(self, columns: list[str], rules: list[FilterRule], parent=None,
                 source_name: str = "",
                 sources: list[tuple[str, str, list[str]]] | None = None,
                 source_uid: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("数据筛选（整区跨数据源，按横轴区间生效）")
        self.setMinimumSize(560, 390)
        self._columns = list(columns)
        self._source_name = source_name
        self._sources = list(sources or [])
        self._source_uid = source_uid or (self._sources[0][0] if self._sources else "")
        self._saved_rules: dict[str, list[FilterRule]] = {
            self._source_uid: list(rules)}

        lay = QVBoxLayout(self)
        if self._sources:
            row_src = QHBoxLayout()
            row_src.addWidget(QLabel("筛选依据数据源："))
            self.source_combo = QComboBox()
            for uid, tag, _cols in self._sources:
                self.source_combo.addItem(tag, uid)
            at = max(0, self.source_combo.findData(self._source_uid))
            self.source_combo.setCurrentIndex(at)
            self.source_combo.currentIndexChanged.connect(self._switch_source)
            row_src.addWidget(self.source_combo, 1)
            lay.addLayout(row_src)
        tip = QLabel("规则在所选数据源上计算，转成横轴区间后作用于整个绘图区的"
                     "所有数据源；没有该横轴列的数据源会跳过、不筛选。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["选", "列", "条件", "值 1", "值 2"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 值 1 / 值 2 平分剩余宽度；原来只让最后一列 stretch，值 2 比值 1 宽出一截
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.resizeSection(0, 34)
        hh.resizeSection(1, 190)
        hh.resizeSection(2, 110)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_add = QPushButton("添加条件")
        self.btn_del = QPushButton("删除所选")
        self.btn_add.clicked.connect(lambda: self._add_rule(FilterRule(self._columns[0] if self._columns else "", "between")))
        self.btn_del.clicked.connect(self._del_selected)
        row.addWidget(self.btn_add)
        row.addWidget(self.btn_del)
        row.addStretch(1)
        lay.addLayout(row)

        box = _ok_cancel(self, "应用")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._rebuild_rules(rules)

    def _rebuild_rules(self, rules: list[FilterRule]) -> None:
        self.table.setRowCount(0)
        for r in rules:
            self._add_rule(r)
        if self.table.rowCount() == 0 and self._columns:
            self._add_rule(FilterRule(self._columns[0], "between"))

    def _switch_source(self, _idx: int) -> None:
        """切换依据数据源：保存当前规则，换成该源的列和它自己的草稿。"""
        if self._source_uid:
            self._saved_rules[self._source_uid] = self.rules()
        uid = self.source_combo.currentData()
        self._source_uid = str(uid)
        cols = next((c for u, _t, c in self._sources if u == uid), [])
        self._columns = list(cols)
        self._source_name = next((t for u, t, _c in self._sources if u == uid), "")
        self._rebuild_rules(self._saved_rules.get(self._source_uid, []))

    def selected_uid(self) -> str:
        return self._source_uid

    def _add_rule(self, rule: FilterRule) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)

        # 第一列是"选"：格子里全是下拉框/数字框，点行选中很容易点到控件上，
        # 想删某一条条件得先能勾上它。勾选只用于删除，不影响规则本身是否生效。
        pick = QTableWidgetItem()
        pick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        pick.setCheckState(Qt.Unchecked)
        pick.setToolTip("勾选后可点「删除所选」")
        self.table.setItem(r, 0, pick)

        col_combo = ColumnPickerButton(self._columns, rule.col, self,
                                       "选择筛选变量")
        self.table.setCellWidget(r, 1, col_combo)

        op_combo = QComboBox()
        for key, text in FilterRule.OPS.items():
            op_combo.addItem(text, key)
        op_combo.setCurrentIndex(list(FilterRule.OPS).index(rule.op) if rule.op in FilterRule.OPS else list(FilterRule.OPS).index("between"))
        self.table.setCellWidget(r, 2, op_combo)

        # 小数位默认 3：6 位的 "0.000000" 在窄格子里又长又难读
        v1 = QDoubleSpinBox()
        v1.setRange(-1e12, 1e12)
        v1.setDecimals(3)
        v1.setSingleStep(0.1)
        v1.setValue(rule.v1)
        self.table.setCellWidget(r, 3, v1)

        v2 = QDoubleSpinBox()
        v2.setRange(-1e12, 1e12)
        v2.setDecimals(3)
        v2.setSingleStep(0.1)
        v2.setValue(rule.v2)
        self.table.setCellWidget(r, 4, v2)

        op_combo.currentIndexChanged.connect(lambda _i, c=v2: self._sync_op(row=op_combo, v2=c))
        self._sync_op(op_combo, v2)
        self.table.resizeRowToContents(r)

    def _sync_op(self, row: QComboBox, v2: QDoubleSpinBox) -> None:
        op = row.currentData()
        two = op in ("between", "notbetween")
        v2.setEnabled(two)
        v2.setToolTip("介于/不介于的第二个值" if two else "仅介于/不介于需要第二个值")

    def _del_selected(self) -> None:
        """删掉勾选的条件；一个都没勾时退回"当前行"的选择。"""
        rows = [r for r in range(self.table.rowCount())
                if (it := self.table.item(r, 0)) is not None
                and it.checkState() == Qt.Checked]
        if not rows:
            rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in sorted(rows, reverse=True):
            self.table.removeRow(r)

    def rules(self) -> list[FilterRule]:
        out = []
        for r in range(self.table.rowCount()):
            col_w = self.table.cellWidget(r, 1)
            op_w = self.table.cellWidget(r, 2)
            v1 = self.table.cellWidget(r, 3)
            v2 = self.table.cellWidget(r, 4)
            col = col_w.currentText().strip() if col_w else ""
            op = op_w.currentData() if op_w else "between"
            if not col:
                continue
            out.append(FilterRule(col=col, op=op,
                                  v1=float(v1.value()), v2=float(v2.value())))
        return out


class TruthDialog(QDialog):
    """每条曲线各自的真值（均方根误差的参考）。"""

    def __init__(self, curves: list[tuple[str, str]], columns: list[str],
                 modes: dict[str, tuple[str, object]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("真值设置（均方根误差的参考）")
        self.setMinimumSize(620, 420)
        self._columns = list(columns)
        self._rows: list[tuple[str, str, QComboBox, QDoubleSpinBox]] = []
        self._pick_prev = ""

        lay = QVBoxLayout(self)
        tip = QLabel("每条曲线单独设真值；不设的曲线，均方根误差显示「—」。"
                     "常量与所选列都按 AB 区间内的同一批行对齐。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("过滤曲线…")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        lay.addWidget(self.edit)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["曲线", "真值来源", "常量值"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.resizeSection(1, 190)
        hh.resizeSection(2, 120)
        lay.addWidget(self.table, 1)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        for key, label in curves:
            self._add_row(key, label, modes.get(key, ("none", None)))

    def _add_row(self, key: str, label: str, mode: tuple[str, object]) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)

        it = QTableWidgetItem(label)
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setData(Qt.UserRole, key)
        self.table.setItem(r, 0, it)

        combo = QComboBox()
        combo.addItem("不设（RMSE 显示 —）", ("none", None))
        combo.addItem("手动输入常量", ("const", None))
        # 选列走"搜索列名…"：列多时下拉会排到屏幕外（和设置横轴同一套窗口）
        combo.addItem("选数据列（可搜索）…", ("pick", None))
        kind, val = mode
        idx = 0
        if kind == "col" and val:
            # 当前选中的列直接作为一个下拉项显示，免得每次都要再点开搜索框
            combo.addItem(f"列：{val}", ("col", val))
            idx = combo.count() - 1
        elif kind == "const":
            idx = 1
        combo.setCurrentIndex(idx)
        self.table.setCellWidget(r, 1, combo)

        spin = QDoubleSpinBox()
        spin.setRange(-1e12, 1e12)
        spin.setDecimals(3)
        spin.setSingleStep(0.1)
        spin.setValue(float(val) if kind == "const" and val is not None else 0.0)
        spin.setEnabled(kind == "const")
        self.table.setCellWidget(r, 2, spin)
        # 连接必须放在 spin 建好之后：setCurrentIndex 会同步发一次信号，
        # 早连的话回调里 local 变量 spin 还不存在（UnboundLocalError）
        combo.currentIndexChanged.connect(
            lambda _i, c=combo, s=spin: self._on_mode_changed(c, s))

        self._rows.append((key, label.lower(), combo, spin))

    def _on_mode_changed(self, combo: QComboBox, spin: QDoubleSpinBox) -> None:
        """切到「选数据列…」：弹搜索窗口，选完折回下拉的展示项。"""
        data = combo.currentData()
        if data and data[0] == "pick":
            prev = self._pick_prev or (self._columns[0] if self._columns else "")
            dlg = FilterRuleDialog(self._columns, prev, self)
            dlg.setWindowTitle("选择真值来源列")
            combo.blockSignals(True)
            if dlg.exec() == QDialog.Accepted and dlg.selected:
                self._pick_prev = dlg.selected
                combo.setItemData(combo.currentIndex(), ("col", dlg.selected))
                combo.setItemText(combo.currentIndex(), f"列：{dlg.selected}")
            else:
                # 取消：退回上一个有效选择（不设/常量/某列），不留一个悬空的"选…"
                back = next((i for i in range(combo.count())
                             if (d := combo.itemData(i)) and d[0] in ("none", "const", "col")),
                            1)
                combo.setCurrentIndex(back)
            combo.blockSignals(False)
            self._pick_prev = ""
        data = combo.currentData()
        spin.setEnabled(bool(data) and data[0] == "const")

    def _refilter(self, text: str) -> None:
        key = text.strip().lower()
        for r, (_k, label, _c, _s) in enumerate(self._rows):
            self.table.setRowHidden(r, bool(key) and key not in label)

    def modes(self) -> dict[str, tuple[str, object]]:
        """读回设定：没设真值的曲线不写进字典（默认就是 none）。"""
        out: dict[str, tuple[str, object]] = {}
        for key, _label, combo, spin in self._rows:
            kind, val = combo.currentData()
            if kind == "const":
                out[key] = ("const", float(spin.value()))
            elif kind == "col":
                out[key] = ("col", val)
        return out


# ------------------------------------------------------------------ 频谱辅助


SPECTRUM_WINDOWS = (
    ("矩形（无窗）", "rect"),
    ("汉宁窗", "hann"),
    ("汉明窗", "hamming"),
    ("布莱克曼窗", "blackman"),
    ("平顶窗", "flattop"),
)
SPECTRUM_DETRENDS = (("去线性趋势", "linear"), ("去均值", "mean"), ("不处理", "none"))
SPECTRUM_OUTPUTS = (
    ("幅值谱", "amp"),
    ("功率谱", "power"),
    ("功率谱密度 PSD", "psd"),
    ("幅值 (dB)", "db"),
)


@dataclass
class SpectrumOptions:
    window: str = "hann"
    detrend: str = "linear"
    output: str = "amp"
    segments: int = 1
    overlap: float = 0.5

    def to_dict(self) -> dict:
        return {"window": self.window, "detrend": self.detrend,
                "output": self.output, "segments": int(self.segments),
                "overlap": float(self.overlap)}

    @classmethod
    def from_dict(cls, d: dict | None) -> "SpectrumOptions":
        d = d or {}
        o = cls()
        if d.get("window") in {k for _t, k in SPECTRUM_WINDOWS}:
            o.window = str(d["window"])
        if d.get("detrend") in {k for _t, k in SPECTRUM_DETRENDS}:
            o.detrend = str(d["detrend"])
        if d.get("output") in {k for _t, k in SPECTRUM_OUTPUTS}:
            o.output = str(d["output"])
        try:
            o.segments = max(1, min(32, int(d.get("segments", 1))))
            o.overlap = max(0.0, min(0.9, float(d.get("overlap", 0.5))))
        except (TypeError, ValueError):
            pass
        return o


class SpectrumDialog(QDialog):
    """频谱增强选项：窗、去趋势、输出类型、Welch 分段平均。"""

    def __init__(self, opt: SpectrumOptions, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("频谱分析设置")
        self.setMinimumWidth(380)
        form = QFormLayout(self)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)
        self.win = QComboBox()
        for text, key in SPECTRUM_WINDOWS:
            self.win.addItem(text, key)
        self.win.setCurrentIndex(max(0, self.win.findData(opt.window)))
        form.addRow("窗函数", self.win)
        self.detr = QComboBox()
        for text, key in SPECTRUM_DETRENDS:
            self.detr.addItem(text, key)
        self.detr.setCurrentIndex(max(0, self.detr.findData(opt.detrend)))
        form.addRow("去趋势", self.detr)
        self.out = QComboBox()
        for text, key in SPECTRUM_OUTPUTS:
            self.out.addItem(text, key)
        self.out.setCurrentIndex(max(0, self.out.findData(opt.output)))
        form.addRow("输出", self.out)
        self.seg = QSpinBox()
        self.seg.setRange(1, 32)
        self.seg.setValue(max(1, int(opt.segments)))
        self.seg.setToolTip("1 = 整段；>1 用 Welch 分段平均（重叠 50%）")
        form.addRow("分段平均段数", self.seg)
        self.ov = QComboBox()
        for text, val in (("50%", 0.5), ("0%", 0.0), ("75%", 0.75)):
            self.ov.addItem(text, val)
        self.ov.setCurrentIndex(max(0, self.ov.findData(opt.overlap)))
        form.addRow("分段重叠", self.ov)
        tip = QLabel("分段 >1 时按 Welch 平均，频谱更平滑、频率分辨率下降。\n"
                     "PSD 单位是 值²/Hz；dB 以 1 为参考。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        form.addRow("", tip)
        box = _ok_cancel(self, "分析")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self.seg.valueChanged.connect(
            lambda v: self.ov.setEnabled(int(v) > 1))
        self.ov.setEnabled(self.seg.value() > 1)

    def options(self) -> SpectrumOptions:
        return SpectrumOptions(
            window=self.win.currentData(),
            detrend=self.detr.currentData(),
            output=self.out.currentData(),
            segments=self.seg.value(),
            overlap=float(self.ov.currentData()),
        )


def _spectrum_window(name: str, n: int) -> np.ndarray:
    n = max(2, int(n))
    if name == "hann":
        return np.hanning(n)
    if name == "hamming":
        return np.hamming(n)
    if name == "blackman":
        return np.blackman(n)
    if name == "flattop":
        k = np.arange(n)
        a = (0.21557895, 0.41663158, 0.277263158,
             0.083578947, 0.006947368)
        w = np.full(n, a[0])
        for j in range(1, 5):
            w += (-1) ** j * a[j] * np.cos(2 * np.pi * j * k / (n - 1))
        return w
    return np.ones(n)


def _spectrum_compute(x, y, opt: SpectrumOptions):
    """返回 (freq, value, ylabel)；支持窗、去趋势、Welch 分段平均、PSD/dB。"""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if x.size < 8:
        return np.empty(0), np.empty(0), "幅值"
    if not bool(np.all(np.diff(x) >= 0)):
        o = np.argsort(x)
        x, y = x[o], y[o]
    dx = float(np.median(np.diff(x)))
    if not np.isfinite(dx) or dx <= 0:
        return np.empty(0), np.empty(0), "幅值"
    fs = 1.0 / dx
    n = int(y.size)
    nseg = max(1, min(int(opt.segments), max(1, n // 32)))
    ov = float(opt.overlap)
    if nseg > 1:
        seg_len = int(n / (1 + (nseg - 1) * (1 - ov)))
        seg_len = max(32, min(seg_len, n))
        step = max(1, int(seg_len * (1 - ov)))
    else:
        seg_len = n
        step = n
    if seg_len < 8:
        return np.empty(0), np.empty(0), "幅值"
    starts = []
    pos = 0
    while pos + seg_len <= n and len(starts) < nseg:
        starts.append(pos)
        pos += step
    if not starts:
        starts = [0]
        seg_len = n
    w = _spectrum_window(opt.window, seg_len)
    cg = float(np.sum(w))
    ps = float(np.sum(w * w))
    freqs = np.fft.rfftfreq(seg_len, d=dx)
    vals: list[np.ndarray] = []
    for st in starts:
        xs = x[st:st + seg_len]
        ys = y[st:st + seg_len].astype(float)
        if opt.detrend == "mean":
            ys = ys - float(np.mean(ys))
        elif opt.detrend == "linear" and ys.size > 2:
            k, b = np.polyfit(xs, ys, 1)
            ys = ys - (k * xs + b)
        spec = np.fft.rfft(ys * w)
        if opt.output == "amp":
            v = np.abs(spec) / max(cg, 1e-12)
            if seg_len % 2 == 0:
                v[1:-1] *= 2.0
            else:
                v[1:] *= 2.0
        elif opt.output == "power":
            v = (np.abs(spec) ** 2) / max(cg * cg, 1e-12)
            if seg_len % 2 == 0:
                v[1:-1] *= 2.0
            else:
                v[1:] *= 2.0
        elif opt.output == "psd":
            v = 2.0 * (np.abs(spec) ** 2) / max(fs * ps, 1e-12)
            if seg_len % 2 == 0:
                v[0] *= 0.5
                if seg_len % 2 == 0 and v.size > 1:
                    v[-1] *= 0.5
            else:
                v[0] *= 0.5
        else:
            v = np.abs(spec) / max(cg, 1e-12)
            if seg_len % 2 == 0:
                v[1:-1] *= 2.0
            else:
                v[1:] *= 2.0
            floor = max(float(np.max(v)) * 1e-6, 1e-15)
            v = 20.0 * np.log10(np.maximum(v, floor))
        vals.append(v)
    out = np.mean(np.vstack(vals), axis=0)
    label = {"amp": "幅值", "power": "功率", "psd": "功率谱密度", "db": "幅值 (dB)"}[opt.output]
    return freqs, out, label


# ------------------------------------------------------------------ 3D 视图


class TitleDialog(QDialog):
    """子图标题 + 横轴标题 + 纵轴标题，一处改完。

    留空 = 用自动的那个（占位文字写的就是自动值），所以"清空"不是把标题
    弄没，而是交还给数据自己说话。
    """

    def __init__(self, title: str, x_title: str, y_title: str,
                 auto_x: str, auto_y: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("更改标题")
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(8)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)
        self.title_edit = QLineEdit(title or "", self)
        self.title_edit.setPlaceholderText("（不显示标题）")
        self.title_edit.setClearButtonEnabled(True)
        form.addRow("子图标题", self.title_edit)

        self.x_edit = QLineEdit(x_title or "", self)
        self.x_edit.setPlaceholderText(f"自动：{auto_x or '（空）'}")
        self.x_edit.setClearButtonEnabled(True)
        form.addRow("横轴标题", self.x_edit)

        self.y_edit = QLineEdit(y_title or "", self)
        self.y_edit.setPlaceholderText(f"自动：{auto_y or '（空）'}")
        self.y_edit.setClearButtonEnabled(True)
        form.addRow("纵轴标题", self.y_edit)
        lay.addLayout(form)

        tip = QLabel("留空即用括号里的自动标题（横轴是所选列名，纵轴按样式）。"
                     "填了以填的为准，导出图片时一起带上。", self)
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(tip)

        box = _ok_cancel(self, "确定")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def result_titles(self) -> tuple[str, str, str]:
        return (self.title_edit.text().strip(),
                self.x_edit.text().strip(),
                self.y_edit.text().strip())


# "更改曲线"表格的列：一个控件里把"画哪几条 + 各自对着什么画"全说清。
# 颜色这一列用户没点名，但去掉就没地方改单条颜色了（右键那条路太深），
# 所以留在 Y 轴与线型之间，其余顺序与需求一致。
CC_COLUMNS = ("显示", "数据组", "X 轴", "Y 轴", "图例名", "颜色", "线型", "标记", "独立Y", "删除")
(CC_SHOW, CC_GROUP, CC_X, CC_Y, CC_LEGEND, CC_COLOR, CC_LINE,
 CC_MARK, CC_INDEP, CC_DEL) = range(len(CC_COLUMNS))


class CurveConfigDialog(QDialog):
    """更改曲线：一张表，一行一条曲线。

    以前 X 轴单独一页、Y 轴另一页，改一条曲线的颜色要来回切页；现在合并
    成一张表——"数据组"和"Y 轴"各占一列，不再把"组名/列名"拼进同一个格子
    （拼在一起时长文件名会把列名挤没），X 轴也能逐条选。

    本窗口只收集意图，点确定后由 SubPlot.apply_curve_config 一次性落地，
    这样取消就是真的什么都没改。
    """

    def __init__(self, sp: "SubPlot", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sp = sp
        self.setWindowTitle(f"更改曲线 — {sp.display_name()}")
        self.resize(1100, 560)
        self.setMinimumSize(780, 420)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 本子图的基准横轴：各行的 X 选"跟随子图"时就用它
        head = QHBoxLayout()
        head.setSpacing(8)
        lbl = QLabel("本子图横轴", self)
        lbl.setToolTip("各行的 X 轴选「跟随子图」时用这一列")
        head.addWidget(lbl)
        self.x_base = QComboBox(self)
        for text, val in sp.x_candidates():
            self.x_base.addItem(text, val)
        self.x_base.setCurrentIndex(max(0, self.x_base.findData(sp.x_sel)))
        self.x_base.setMinimumWidth(220)
        self.x_base.setToolTip("只影响 X 轴选「跟随子图」的行；逐行选了的各行各用各的")
        head.addWidget(self.x_base)
        head.addStretch(1)
        self.count = QLabel("", self)
        self.count.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        head.addWidget(self.count)
        root.addLayout(head)

        self.table = QTableWidget(0, len(CC_COLUMNS), self)
        self.table.setHorizontalHeaderLabels(list(CC_COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        hh = self.table.horizontalHeader()
        # 全部列统一 Interactive：拖哪一列只改那一列，绝不挤窄别的列。
        # 旧版把 Y 轴设成 Stretch，它只能吸收"剩余宽度"——其余列一占满，
        # 打开时 Y 轴就只剩 ~60px，且拖动任意列都会把它越挤越窄。现在给
        # Y 轴固定初始宽度（够放下下拉框），窗口同步加宽以容纳所有列。
        hh.setStretchLastSection(False)
        # 删除列要留出按钮 + 单元格内边距：高分屏上少 12px 就开始截字
        for col, width in ((CC_SHOW, 46), (CC_GROUP, 168), (CC_X, 150),
                           (CC_Y, 168), (CC_LEGEND, 130), (CC_COLOR, 46),
                           (CC_LINE, 104), (CC_MARK, 96), (CC_INDEP, 60),
                           (CC_DEL, 78)):
            hh.setSectionResizeMode(col, QHeaderView.Interactive)
            hh.resizeSection(col, width)
        root.addWidget(self.table, 1)

        bar = QHBoxLayout()
        add = QPushButton("＋ 添加曲线…", self)
        add.setToolTip("从工作区已有数据里挑一条加到本子图")
        add.clicked.connect(self._add_curve)
        bar.addWidget(add)
        bar.addStretch(1)
        root.addLayout(bar)

        tip = QLabel("“显示”取消勾选＝隐藏（仍在表里，可随时勾回）；“删除”才真正"
                     "从本子图移除。「数据组 / 列名 / X 轴」三列点开就能改，改完"
                     "整行换成那条曲线；X 轴选「跟随子图」= 用上排那个基准横轴。"
                     "颜色/线型/标记是整条曲线的属性，别处引用到同一条也会跟着变。",
                     self)
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        root.addWidget(tip)

        box = _ok_cancel(self, "应用")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

        self.entries: list[dict] = []
        self._seed()
        self._sync_count()

    # -- 表格 ----------------------------------------------------------
    def selected_x(self) -> str:
        """本子图的基准横轴（各行"跟随子图"时用它）。"""
        data = self.x_base.currentData()
        return self.sp.x_sel if data is None else str(data)

    def _seed(self) -> None:
        """列出"属于本子图"的曲线 = 现有可见 + 已隐藏的。"""
        groups = list(getattr(self.sp, "_groups", []) or [])
        by_key = {s.key: (g, s) for g in groups for s in g.series}
        order: list[str] = []
        for key in list(self.sp.visible) + [k for k in self.sp.hidden_keys
                                            if k not in self.sp.visible]:
            if key in by_key and key not in order:
                order.append(key)
        order.sort(key=lambda k: by_key[k][0].uid + f"/{by_key[k][1].idx:04d}")
        for key in order:
            g, s = by_key[key]
            self._add_row(g, s, shown=key in self.sp.visible,
                          indep=key in self.sp.indep_keys)

    def _add_row(self, g: Group, s: Series, shown: bool = True,
                 indep: bool = False) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        entry = {"key": s.key, "row": row, "group": g, "series": s}

        chk = QTableWidgetItem()
        chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        chk.setCheckState(Qt.Checked if shown else Qt.Unchecked)
        self.table.setItem(row, CC_SHOW, chk)
        entry["chk"] = chk

        # 数据组 / Y 轴 / X 轴：三个都能点开改。以前前两个是死文字，选错了
        # 只能删掉重加；现在点一下就能换文件（换同名列）或换列，整行跟着走。
        gcombo = QComboBox()
        for gr in (getattr(self.sp, "_groups", []) or []):
            gcombo.addItem(gr.tag or gr.short, gr.uid)
        gcombo.setToolTip("这条曲线来自哪个文件；换了会取该文件里的同名那一列")
        gcombo.setCurrentIndex(max(0, gcombo.findData(g.uid)))
        gcombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=gcombo: self._on_group_pick(e, c.currentData()))
        self.table.setCellWidget(row, CC_GROUP, gcombo)
        entry["gcombo"] = gcombo

        ycombo = QComboBox()
        ycombo.setToolTip("这条曲线画哪一列（纵轴数据）")
        ycombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=ycombo: self._on_series_pick(e, c.currentData()))
        self.table.setCellWidget(row, CC_Y, ycombo)
        entry["ycombo"] = ycombo

        combo = QComboBox()
        combo.setToolTip("这条曲线的横轴列；“跟随子图”= 用上排的基准横轴")
        self.table.setCellWidget(row, CC_X, combo)
        entry["xcombo"] = combo
        self._fill_series_combos(entry, g, s)

        # 图例名：留空＝用列名；填了只改图例文字，导出仍按原列名
        nameedit = QLineEdit(s.legend or "", self.table)
        nameedit.setPlaceholderText(s.name)
        nameedit.setToolTip(
            "这一条在图例里显示的名字；留空＝用列名。"
            "只改图例文字，不影响导出与数据组归属")
        self.table.setCellWidget(row, CC_LEGEND, nameedit)
        entry["nameedit"] = nameedit

        btn = QPushButton()
        btn.setFixedSize(26, 22)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("改颜色")
        self._paint_swatch(btn, s.color)
        btn.clicked.connect(lambda _c=False, e=entry: self._pick_color(e))
        self.table.setCellWidget(row, CC_COLOR, btn)
        entry["color"] = s.color
        entry["btn"] = btn

        lcombo = QComboBox()
        for text, val in LINE_STYLES:
            lcombo.addItem(text, val)
        lcombo.setCurrentIndex(max(0, lcombo.findData(s.lstyle)))
        lcombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=lcombo: e.update(lstyle=c.currentData()))
        self.table.setCellWidget(row, CC_LINE, lcombo)
        entry["lstyle"] = s.lstyle
        entry["lcombo"] = lcombo

        mcombo = QComboBox()
        mcombo.addItem(MARK_UNSET, "")
        for text, mkey in MARKER_STYLES:
            mcombo.addItem(_mark_icon(mkey), text, mkey)
        mcombo.setCurrentIndex(max(0, mcombo.findData(s.mark or "")))
        mcombo.setToolTip("数据点标记的形状（总开关在「绘图样式 → 数据点」）")
        mcombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=mcombo: e.update(mark=c.currentData() or ""))
        self.table.setCellWidget(row, CC_MARK, mcombo)
        entry["mark"] = s.mark
        entry["mcombo"] = mcombo

        ichk = QTableWidgetItem()
        ichk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        ichk.setCheckState(Qt.Checked if indep else Qt.Unchecked)
        self.table.setItem(row, CC_INDEP, ichk)
        entry["indep"] = ichk

        dele = QPushButton("删除")
        dele.setFixedSize(58, 24)
        dele.setToolTip("从本子图移除（工作区数据保留）")
        dele.clicked.connect(lambda _c=False, e=entry: self._delete_row(e))
        self.table.setCellWidget(row, CC_DEL, dele)
        entry["deleted"] = False
        self.entries.append(entry)

    def _sync_count(self) -> None:
        n = sum(1 for e in self.entries if not e["deleted"])
        self.count.setText(f"共 {n} 条曲线")

    # -- 逐行换曲线（数据组 / 列名 / X 轴） ----------------------------
    def _fill_series_combos(self, entry: dict, g: Group, s: Series) -> None:
        """把这一行的「数据组 / 列名 / X 轴」三个下拉灌成 g、s 的现场值。

        灌值期间一律屏蔽信号：这里是"照着现场摆控件"，不是用户在选，
        不屏蔽会自己触发一轮换绑，把别的行也搅乱。
        """
        gcombo = entry["gcombo"]
        gi = gcombo.findData(g.uid)
        if gi < 0:                      # 该组不在下拉里（理论上不会）也补上
            gcombo.blockSignals(True)
            gcombo.addItem(g.tag or g.short, g.uid)
            gi = gcombo.count() - 1
            gcombo.blockSignals(False)
        if gi != gcombo.currentIndex():
            gcombo.blockSignals(True)
            gcombo.setCurrentIndex(gi)
            gcombo.blockSignals(False)
        gcombo.setToolTip(f"{g.path}\n{len(g.series)} 列")

        ycombo = entry["ycombo"]
        ycombo.blockSignals(True)
        ycombo.clear()
        for t in g.series:
            ycombo.addItem(t.name, t.key)
        yi = ycombo.findData(s.key)
        ycombo.setCurrentIndex(yi if yi >= 0 else 0)
        ycombo.blockSignals(False)
        ycombo.setToolTip(f"{s.name}：{len(s)} 点，范围 {s.lo:.6g} ~ {s.hi:.6g}")

        xcombo = entry["xcombo"]
        xcombo.blockSignals(True)
        xcombo.clear()
        xcombo.addItem("跟随子图", None)
        for text, val in group_x_choices(g):
            xcombo.addItem(text, val)
        xi = 0 if s.xsel is None else xcombo.findData(s.xsel)
        xcombo.setCurrentIndex(xi if xi >= 0 else 0)
        xcombo.blockSignals(False)

        nameedit = entry.get("nameedit")
        if nameedit is not None:
            nameedit.setText(s.legend or "")
            nameedit.setPlaceholderText(s.name)

    def _on_group_pick(self, entry: dict, uid: str) -> None:
        """换数据组：优先取同名列，该组没有同名列就取第一列。"""
        g = next((gr for gr in (getattr(self.sp, "_groups", []) or [])
                  if gr.uid == uid), None)
        if g is None or not g.series:
            return
        cur = entry["series"]
        s = next((t for t in g.series if t.name == cur.name), g.series[0])
        self._rebind(entry, g, s)

    def _on_series_pick(self, entry: dict, key: str) -> None:
        """换列名：这一行直接改画另一条曲线。"""
        if not key:
            return
        hit = next(((gr, t) for gr in (getattr(self.sp, "_groups", []) or [])
                    for t in gr.series if t.key == key), None)
        if hit is None:
            return
        self._rebind(entry, *hit)

    def _rebind(self, entry: dict, g: Group, s: Series) -> None:
        """把一行换到另一条曲线上；颜色/线型/形状/横轴跟着新曲线走。

        同一条曲线在本格只占一行：别的行还占着它，就把那一行撤掉——两行
        画同一条曲线，删哪一行都删不干净，留着只会让人以为删不掉。
        """
        if entry["deleted"] or (entry["key"] == s.key and entry["group"] is g):
            return
        for other in self.entries:
            if other is not entry and not other["deleted"] and other["key"] == s.key:
                other["deleted"] = True
                self.table.hideRow(other["row"])
        entry["key"], entry["group"], entry["series"] = s.key, g, s
        self._fill_series_combos(entry, g, s)
        entry["color"] = s.color
        self._paint_swatch(entry["btn"], s.color)
        entry["lstyle"] = s.lstyle
        lc = entry["lcombo"]
        lc.blockSignals(True)
        lc.setCurrentIndex(max(0, lc.findData(s.lstyle)))
        lc.blockSignals(False)
        # 形状：新曲线的形状若和本表里别人撞了，先给它留一个空位
        marks = {str(e.get("mark") or "") for e in self.entries
                 if e is not entry and not e["deleted"]}
        mark = s.mark if (s.mark and s.mark not in marks) else _next_free_mark(marks)
        entry["mark"] = mark
        mc = entry["mcombo"]
        mc.blockSignals(True)
        mc.setCurrentIndex(max(0, mc.findData(mark)))
        mc.blockSignals(False)
        self._sync_count()

    def _add_curve(self) -> None:
        """从工作区已有曲线里挑一条加进来（一行两列：先挑数据组，再挑列名）。"""
        existing = {e["key"] for e in self.entries if not e["deleted"]}
        rows: list[tuple[str, str, str]] = []
        for g in self.sp._groups:
            for s in g.series:
                if s.key in existing or not s.name:
                    continue
                rows.append((g.tag or g.short, s.name, s.key))
        if not rows:
            QMessageBox.information(self, "添加曲线", "工作区里没有可添加的曲线了")
            return
        dlg = AddCurveDialog(rows, self)
        if dlg.exec() != QDialog.Accepted or not dlg.selected:
            return
        hit = next(((g, s) for g in self.sp._groups for s in g.series
                    if s.key == dlg.selected), None)
        if hit is None:
            return
        g, s = hit
        # 新加进来的曲线：没形状的要定一个，形状撞了也要换——别组数据是
        # 各自从"空心圆"发起来的，两组混在一格就全是同一个 symbol。
        used = {str(e.get("mark") or "") for e in self.entries
                if not e["deleted"]}
        used |= {t.mark for gr in self.sp._groups for t in gr.series
                 if t.mark and t.key in self.sp.visible}
        if not s.mark or s.mark in used:
            s.mark = _next_free_mark(used)
        self._add_row(g, s, shown=True, indep=False)
        self._sync_count()

    # -- 颜色 ----------------------------------------------------------
    @staticmethod
    def _paint_swatch(btn: QPushButton, hex_color: str) -> None:
        btn.setStyleSheet(
            f"QPushButton {{ background:{hex_color};"
            f" border:1px solid {BORDER}; border-radius:4px; }}")

    def _color_menu(self, entry: dict) -> QMenu:
        """色板：一格一色，点一下就换。"""
        m = QMenu(self)
        panel = QWidget(m)
        grid = QGridLayout(panel)
        grid.setSpacing(5)
        for i, hex_color in enumerate(_preset_colors()):
            sw = QPushButton()
            sw.setFixedSize(26, 26)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(hex_color)
            sw.setStyleSheet(
                f"QPushButton {{ background:{hex_color};"
                f" border:1px solid {BORDER}; border-radius:6px; }}")
            sw.clicked.connect(
                lambda _c=False, h=hex_color, e=entry, w=m: self._set_color(e, h, w))
            grid.addWidget(sw, i // 8, i % 8)
        act = QWidgetAction(m)
        act.setDefaultWidget(panel)
        m.addAction(act)
        return m

    def _set_color(self, entry: dict, hex_color: str, menu: QMenu) -> None:
        entry["color"] = hex_color
        self._paint_swatch(entry["btn"], hex_color)
        menu.hide()

    def _pick_color(self, entry: dict) -> None:
        btn = entry["btn"]
        m = self._color_menu(entry)
        m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _delete_row(self, entry: dict) -> None:
        entry["deleted"] = True
        self.table.hideRow(entry["row"])
        self._sync_count()

    def result_rows(self) -> list[dict]:
        """读回每条曲线的最终意图（读控件现场值，不依赖信号是否触发过）。"""
        out = []
        for e in self.entries:
            out.append({
                "key": e["key"],
                "deleted": bool(e["deleted"]),
                "shown": e["chk"].checkState() == Qt.Checked,
                "indep": e["indep"].checkState() == Qt.Checked,
                "color": str(e["color"]),
                "lstyle": str(e["lstyle"]),
                "mark": str(e.get("mark") or ""),
                "legend": str(e["nameedit"].text()).strip()
                if e.get("nameedit") is not None else "",
                # None = 跟随子图；"" = 该文件自动时间列；X_INDEX = 行号
                "xsel": e["xcombo"].currentData(),
            })
        return out


class Plot3DDialog(QDialog):
    """选 3D 曲线用的 X / Y / Z 三列（一条三维折线）。"""

    def __init__(self, columns: list[str], cur: tuple[str, str, str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("3D 曲线（指定 X / Y / Z 列）")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)

        # 三个轴都走"按钮 + 可搜索滚动列表"（和筛选/真值选列同一个窗口），
        # 列多的时候不用在长下拉里翻
        self.pickers: list[ColumnPickerButton] = []
        for i, title in enumerate(("X 轴列", "Y 轴列", "Z 轴列")):
            cur_col = cur[i] if cur[i] in columns else (
                columns[min(i, len(columns) - 1)] if columns else "")
            btn = ColumnPickerButton(columns, cur_col, self, f"选择{title}")
            form.addRow(title, btn)
            self.pickers.append(btn)
        lay.addLayout(form)

        tip = QLabel("一条三维折线：X/Y/Z 各取一列，按当前筛选后的行画。"
                     "左键拖动旋转、滚轮缩放，右键可切回 2D。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def result_cols(self) -> tuple[str, str, str]:
        return tuple(p.currentText() for p in self.pickers)  # type: ignore[return-value]


class Curve3DView(pg.PlotWidget):
    """子图的 3D 曲线视图：正交投影自己算，不依赖 OpenGL。"""

    # 立方体 12 条棱（顶点按 x,y,z ∈ {0,1} 编号）
    _EDGES = ((0, 1), (0, 2), (1, 3), (2, 3), (4, 5), (4, 6),
              (5, 7), (6, 7), (0, 4), (1, 5), (2, 6), (3, 7))

    # 三维框的配色：黑框、浅灰网格、刻度字。跟主题走，refresh_theme() 会更新
    C_BOX = "#1a1a1a"
    C_GRID = "#d0d0d0"
    C_TEXT = "#111111"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setBackground(PLOT_BG)
        self._apply_theme_colors()
        self._plot = self.getPlotItem()
        self._plot.hideAxis("left")
        self._plot.hideAxis("bottom")
        self._plot.hideButtons()
        self._plot.setMenuEnabled(False)
        self._plot.vb.setMouseEnabled(x=False, y=False)
        # 不锁等比例：盒子随子图宽高拉伸成长方体（以前锁死是立方体）\n        self._plot.vb.setAspectLocked(False)
        # 视野比 [-1,1] 的盒子留出一圈：刻度数字与轴名现在画在盒外，
        # 1.7 会把最外侧那排文字裁掉（TextItem 的 ignoreBounds 不参与自动量程）
        self._plot.setRange(xRange=(-2.1, 2.1), yRange=(-2.1, 2.1), padding=0)

        # 构造时的父对象才是"所属子图"：加进 QStackedWidget 后 parent() 会变成 stack
        self.owner_sub = parent
        # MATLAB 默认视角（az≈-37.5°, el≈30°），画出来才像教科书里的三维图
        self._yaw = 37.5
        self._pitch = 30.0
        self._zoom = 1.0
        self._panx = 0.0
        self._pany = 0.0
        self._pan_drag: tuple[float, float] | None = None
        self._curves: list[tuple[str, str, np.ndarray]] = []   # (名, 颜色, N×3 归一化)
        self._real_ranges: list[tuple[float, float]] = []
        # A/B 对应的三维点：[(x, y, z, 颜色)]，两条线各一组
        self._ab_pts: tuple[list, list] = ([], [])
        # 鼠标移动点（同区别的格子移动时带过来）：[(x, y, z, 颜色)]
        self._hover_pts: list = []
        self._ranges: list[str] = []
        self._axis_names: tuple[str, str, str] = ("X", "Y", "Z")
        self._items: list = []
        self._labels: list = []
        self._drag: tuple[float, float] | None = None
        self._resize_pending = False

        self.viewport().installEventFilter(self)
        # 3D 页也要能弹子图菜单（清空/切回 2D/设置横轴都在里面）
        self.viewport().setContextMenuPolicy(Qt.CustomContextMenu)
        self.viewport().customContextMenuRequested.connect(self._on_context_menu)

    def _apply_theme_colors(self) -> None:
        """三维框三组颜色取当前主题：框=坐标框色，网格=淡线，字=前景。"""
        self.C_BOX = GRID
        self.C_GRID = DIM_LINE
        self.C_TEXT = PLOT_FG

    def refresh_theme(self) -> None:
        """切主题后重设底色与框线，再整幅重画（曲线色不动，那是数据身份）。"""
        self._apply_theme_colors()
        self.setBackground(PLOT_BG)
        if getattr(self, "_curves", None):
            self._redraw()

    def set_view(self, preset: str) -> None:
        """三维视角预设：iso 等轴 / xy / xz / yz；顺手复位缩放和平移。"""
        preset = (preset or "iso").lower()
        angles = {"iso": (37.5, 30.0), "xy": (0.0, 90.0),
                  "xz": (0.0, 0.0), "yz": (90.0, 0.0)}
        if preset not in angles:
            preset = "iso"
        self._yaw, self._pitch = angles[preset]
        self._zoom = 1.0
        self._panx = self._pany = 0.0
        if self._curves:
            self._redraw()

    def reset_view(self) -> None:
        self.set_view("iso")

    def pan_by(self, dx: float, dy: float) -> None:
        self._panx += float(dx)
        self._pany += float(dy)
        if self._curves:
            self._redraw()

    # -- 数据 ----------------------------------------------------------
    def set_data(self, x_name: str, y_name: str, z_name: str,
                 curves: list[tuple]) -> None:
        """curves: [(显示名, x, y, z, 颜色[, 时间列])]，共用一套归一化尺度。"""
        self._curves = []
        self._ranges = []
        if not curves:
            self._redraw()
            return
        def rng(v):
            lo, hi = float(np.min(v)), float(np.max(v))
            if hi - lo < 1e-12:
                lo, hi = lo - 0.5, lo + 0.5
            return lo, hi
        xy = [rng(np.concatenate([c[1] for c in curves])),
              rng(np.concatenate([c[2] for c in curves])),
              rng(np.concatenate([c[3] for c in curves]))]
        self._ranges = [f"{x_name} {xy[0][0]:.4g}~{xy[0][1]:.4g}",
                        f"Y {xy[1][0]:.4g}~{xy[1][1]:.4g}",
                        f"{z_name} {xy[2][0]:.4g}~{xy[2][1]:.4g}"]
        for rec in curves:
            label, x, y, z, color = rec[:5]
            P = np.empty((x.size, 3), dtype=float)
            for i, a in enumerate((x, y, z)):
                lo, hi = xy[i]
                P[:, i] = (np.asarray(a, dtype=float) - lo) / (hi - lo) * 2.0 - 1.0
            self._curves.append((label, color, P))
        self._real_ranges = xy
        self._axis_names = (x_name, y_name, z_name)
        self._redraw()

    # -- 投影与重绘 ----------------------------------------------------
    def _norm_triples(self, triples: list) -> np.ndarray:
        """把真实 (x,y,z) 按三轴量程折到 [-1, 1]，和曲线用同一把尺。"""
        P = np.zeros((len(triples), 3), dtype=float)
        for i, t in enumerate(triples):
            for j in range(3):
                lo, hi = self._real_ranges[j]
                P[i, j] = (float(t[j]) - lo) / (hi - lo) * 2.0 - 1.0
        return P

    def clear_data(self) -> None:
        """清掉曲线与 A/B 点（"清空本子图"时用）。"""
        self._curves = []
        self._ab_pts = ([], [])
        self._real_ranges = []
        self._redraw()

    def set_ab_points(self, pts_a: list, pts_b: list) -> None:
        """A/B 两个时刻在三维里的对应点：[(x, y, z, 颜色)]。"""
        self._ab_pts = (list(pts_a or []), list(pts_b or []))
        if self._curves:
            self._redraw()

    def set_hover_point(self, pts: list) -> None:
        """鼠标移动点在三维里的对应点：[(x, y, z, 颜色)]；空列表 = 隐藏。"""
        self._hover_pts = list(pts or [])
        if self._curves:
            self._redraw()

    def clear_marks(self) -> None:
        """鼠标移出绘图区：把移动点收起来（A/B 点不受影响）。"""
        if self._hover_pts:
            self.set_hover_point([])

    def _project(self, P: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        yaw = np.radians(self._yaw)
        pitch = np.radians(self._pitch)
        cy, sy = np.cos(yaw), np.sin(yaw)
        cp, sp = np.cos(pitch), np.sin(pitch)
        X = P[:, 0] * cy - P[:, 1] * sy
        Y = P[:, 0] * sy + P[:, 1] * cy
        sx = X * self._zoom + self._panx
        sy2 = (P[:, 2] * cp - Y * sp) * self._zoom + self._pany
        depth = Y * cp + P[:, 2] * sp
        return sx, sy2, depth

    def _clear_items(self) -> None:
        for it in self._items:
            self._plot.removeItem(it)
        self._items.clear()
        for t in self._labels:
            self._plot.removeItem(t)
        self._labels.clear()

    def _redraw(self) -> None:
        """MATLAB 观感的三维框：黑框 + 三面浅灰网格 + 盒外水平刻度 + 轴名。"""
        self._clear_items()
        # 网格（最底层）：地面 + 两块背墙，位置跟着"好看"的刻度值走
        self._seg_item(self._grid_segments(), pg.mkPen(self.C_GRID, width=1.1))
        # 坐标框：12 条棱全部画黑（MATLAB 的 box on），不再分"轴边/淡边"
        self._seg_item(self._box_segments(), pg.mkPen(self.C_BOX, width=1.5))
        # 刻度短线：黑色小挑檐，长度按屏幕算，缩放时不会忽长忽短
        marks = [(px, py, px + dx * 0.035, py + dy * 0.035)
                 for _axis, _txt, px, py, dx, dy in self._edge_ticks()]
        self._screen_seg_item(marks, pg.mkPen(self.C_BOX, width=1.0))
        # 曲线：按平均深度从远到近画（近的压在上面）
        ordered = sorted(self._curves,
                         key=lambda c: float(np.mean(self._project(c[2])[2])))
        for _label, color, P in ordered:
            sx, sy2, _d = self._project(P)
            self._items.append(self._plot.plot(
                sx, sy2, pen=pg.mkPen(color, width=max(2.0, self.eff_line_width()))))
        # A/B 对应的三维点（和 2D 的"非时间横轴"一个意思：标出这两个时刻）
        for pts, color in ((self._ab_pts[0], AB_A), (self._ab_pts[1], AB_B)):
            if not pts:
                continue
            P = self._norm_triples([p[:3] for p in pts])
            sx, sy2, _d = self._project(P)
            item = pg.ScatterPlotItem(
                size=10, symbol="o", brush=pg.mkBrush(color),
                pen=pg.mkPen(MARKER_OUTLINE, width=1.4))
            item.setData(x=sx, y=sy2)
            self._plot.addItem(item, ignoreBounds=True)
            self._items.append(item)
        # 鼠标移动点：同区别的格子在动时，把对应行画成实心小圆
        if self._hover_pts:
            P = self._norm_triples([p[:3] for p in self._hover_pts])
            sx, sy2, _d = self._project(P)
            # 先建空点集再 setData：ScatterPlotItem 构造时就带 brush 列表会按
            # "点数为 0"校验，直接抛 Number of brushes does not match
            item = pg.ScatterPlotItem(size=9, symbol="o",
                                      pen=pg.mkPen(MARKER_OUTLINE, width=1.0))
            item.setData(x=sx, y=sy2,
                         brush=[pg.mkBrush(p[3]) for p in self._hover_pts])
            item.setZValue(26)
            self._plot.addItem(item, ignoreBounds=True)
            self._items.append(item)
        # 刻度数字（水平；MATLAB 三维视图里刻度不跟轴转）与三轴名字。
        # 先放轴名（"这图讲什么"的锚点），再把会压到别人身上的刻度数字丢掉：
        # 小格子或斜视角下刻度会挤在一起，MATLAB 同样会自动少标几个。
        tick_pt = self._font_pt(0.95)
        name_pt = self._font_pt(1.1)
        boxes = []
        for text, pos, anchor, angle in self._axis_labels():
            box = self._text_box(text, pos, anchor, name_pt, angle)
            if box is not None:
                boxes.append(box)
            self._text_item(text, pos, anchor, angle, name_pt)
        for text, pos, anchor, angle in self._tick_labels():
            box = self._text_box(text, pos, anchor, tick_pt, angle)
            if box is not None and any(self._boxes_overlap(box, b) for b in boxes):
                continue
            if box is not None:
                boxes.append(box)
            self._text_item(text, pos, anchor, angle, tick_pt)

    def contextMenuEvent(self, ev) -> None:      # noqa: N802
        """3D 页右键 → 子图菜单（ViewBox 关了自带菜单，事件不会自己往上冒）。"""
        owner = getattr(self, "owner_sub", None)
        if owner is not None and hasattr(owner, "_build_menu"):
            owner._build_menu().exec(ev.globalPos())
            ev.accept()
            return
        super().contextMenuEvent(ev)

    def _on_context_menu(self, pos) -> None:
        """3D 页右键 → 弹所属子图的菜单（更改曲线/清空/切回 2D 等）。"""
        owner = getattr(self, "owner_sub", None)
        if owner is None or not hasattr(owner, "_build_menu"):
            return
        menu = owner._build_menu()
        menu.exec(self.viewport().mapToGlobal(pos))

    @staticmethod
    def _corner_points() -> np.ndarray:
        """立方体 8 个角：索引 = x*4 + y*2 + z（与 _EDGES 的编号一致）。"""
        return np.array([[x, y, z] for x in (-1.0, 1.0)
                         for y in (-1.0, 1.0) for z in (-1.0, 1.0)], dtype=float)

    def _box_segments(self) -> list:
        """坐标框的 12 条棱（MATLAB 的 box on 是整框都画，不再分深/浅边）。"""
        corners = self._corner_points()
        return [(corners[i], corners[j]) for i, j in self._EDGES]

    def _front_corner(self) -> int:
        """离视点最近的底角（depth 最大）：X/Y 两条轴的刻度都从这里出发。"""
        corners = self._corner_points()
        _sx, _sy, depth = self._project(corners)
        bottom = [i for i in range(len(corners)) if corners[i][2] < 0]
        return max(bottom, key=lambda i: float(depth[i]))

    @staticmethod
    def _nice_ticks(lo: float, hi: float, target: int = 6) -> list[float]:
        """按 1 / 2 / 2.5 / 5 序列取"好看"的刻度值（1000、2000…），最多 target 个。"""
        span = float(hi - lo)
        if not np.isfinite(span) or span <= 0:
            return []
        mag = 10.0 ** math.floor(math.log10(span / max(2.0, target - 1.0)))
        step = mag
        for m in (1.0, 2.0, 2.5, 5.0, 10.0):
            step = m * mag
            if span / step <= target:
                break
        v = math.ceil(lo / step) * step
        out: list[float] = []
        # 浮点累加会漂（0.30000000000000004），round 到 10 位再收
        while v <= hi + step * 1e-6 and len(out) < 64:
            out.append(round(v, 10))
            v += step
        return out

    @staticmethod
    def _tick_text(value: float, step: float) -> str:
        """刻度数字：整数不带小数点（9530 而不是 9530.00），小数按步长定位数。"""
        if step >= 1.0:
            return f"{value:.0f}"
        if step >= 0.1:
            return f"{value:.1f}"
        if step >= 0.01:
            return f"{value:.2f}"
        return f"{value:.3g}"

    def _norm_t(self, axis: int, value: float) -> float:
        """真实值 → [-1, 1] 归一化坐标（和曲线的投影共用一把尺）。"""
        lo, hi = self._real_ranges[axis]
        span = hi - lo
        return (float(value) - lo) / span * 2.0 - 1.0 if span else 0.0

    def _edge_defs(self) -> dict:
        """三条带刻度的轴边：X/Y 走"近底角"的两条底边，Z 走最左边的竖边。"""
        corners = self._corner_points()
        front = self._front_corner()
        fx, fy = float(corners[front][0]), float(corners[front][1])
        sx, _sy, _d = self._project(corners)
        verts = [i for i in range(8) if corners[i][2] < 0]
        left = min(verts, key=lambda i: float(sx[i]))
        cx, cy = float(corners[left][0]), float(corners[left][1])
        return {
            0: ((-1.0, fy, -1.0), (1.0, fy, -1.0)),
            1: ((fx, -1.0, -1.0), (fx, 1.0, -1.0)),
            2: ((cx, cy, -1.0), (cx, cy, 1.0)),
        }

    def _edge_frame(self, p0, p1) -> tuple[np.ndarray, np.ndarray]:
        """屏幕上的边：方向单位向量 + 指向盒外的法向（用于刻度与文字偏移）。"""
        sx, sy2, _d = self._project(np.array([p0, p1], dtype=float))
        d = np.array([float(sx[1] - sx[0]), float(sy2[1] - sy2[0])])
        n = float(np.hypot(d[0], d[1]))
        if n < 1e-9:
            return np.array([1.0, 0.0]), np.array([0.0, 1.0])
        d = d / n
        perp = np.array([-d[1], d[0]])
        cx, cy, _ = self._project(np.array([[0.0, 0.0, 0.0]]))
        mid = np.array([float(sx[0] + sx[1]) / 2.0, float(sy2[0] + sy2[1]) / 2.0])
        if float(perp @ (mid - np.array([float(cx[0]), float(cy[0])]))) < 0:
            perp = -perp
        return d, perp

    def _tick_target(self) -> int:
        """每个轴标几个刻度：格子越小标得越少（否则 6×3 个数字在 2×2 里会叠）。"""
        d = max(120, min(self.width(), self.height()))
        if d < 240:
            return 4
        return 5 if d < 360 else 6

    def _axis_ticks(self, axis: int) -> list[float]:
        """该轴这一屏要标的刻度值（网格线与刻度数字共用同一份）。"""
        lo, hi = self._real_ranges[axis]
        return self._nice_ticks(lo, hi, self._tick_target())

    def _edge_ticks(self) -> list[tuple[int, str, float, float, float, float]]:
        """每条刻度：(轴, 数字, 屏幕x, 屏幕y, 朝外dx, 朝外dy)。"""
        out: list[tuple[int, str, float, float, float, float]] = []
        if len(self._real_ranges) != 3:
            return out
        edges = self._edge_defs()
        for axis in range(3):
            lo, hi = self._real_ranges[axis]
            ticks = self._axis_ticks(axis)
            if not ticks:
                continue
            step = (ticks[1] - ticks[0]) if len(ticks) > 1 else (hi - lo)
            p0, p1 = edges[axis]
            _d, perp = self._edge_frame(p0, p1)
            sx, sy2, _dd = self._project(np.array([p0, p1], dtype=float))
            for v in ticks:
                u = (self._norm_t(axis, v) + 1.0) / 2.0
                px = float(sx[0] + (sx[1] - sx[0]) * u)
                py = float(sy2[0] + (sy2[1] - sy2[0]) * u)
                out.append((axis, self._tick_text(v, step), px, py,
                            float(perp[0]), float(perp[1])))
        return out

    @staticmethod
    def _anchor_for(dx: float, dy: float) -> tuple[float, float]:
        """文字往哪边偏，就用哪边的锚点（右偏左对齐、左偏右对齐、下偏顶对齐）。"""
        if abs(dx) >= abs(dy):
            return (0.0, 0.5) if dx > 0 else (1.0, 0.5)
        return (0.5, 1.0) if dy > 0 else (0.5, 0.0)

    def _tick_labels(self) -> list[tuple[str, tuple[float, float],
                                         tuple[float, float], float]]:
        """刻度数字：贴轴外 0.10、**水平**（MATLAB 三维视图里刻度不跟轴转）。"""
        rows = []
        for axis, text, px, py, dx, dy in self._edge_ticks():
            rows.append((axis, text, px + dx * 0.10, py + dy * 0.10, dx, dy))
        x_pts = [(r[2], r[3]) for r in rows if r[0] == 0]
        out: list[tuple[str, tuple[float, float], tuple[float, float], float]] = []
        for axis, text, lx, ly, dx, dy in rows:
            if axis == 1 and any((lx - px) ** 2 + (ly - py) ** 2 < 0.0324
                                 for px, py in x_pts):
                continue
            out.append((text, (lx, ly), self._anchor_for(dx, dy), 0.0))
        return out

    def _axis_labels(self) -> list[tuple[str, tuple[float, float],
                                         tuple[float, float], float]]:
        """三轴名字：X/Y 在底边中段外侧，Z 在最左竖边外侧竖排（MATLAB 版式）。"""
        out: list[tuple[str, tuple[float, float], tuple[float, float], float]] = []
        if len(self._axis_names) != 3:
            return out
        edges = self._edge_defs()
        for axis in range(3):
            p0, p1 = edges[axis]
            _d, perp = self._edge_frame(p0, p1)
            sx, sy2, _dd = self._project(np.array([p0, p1], dtype=float))
            mx = float((sx[0] + sx[1]) / 2.0)
            my = float((sy2[0] + sy2[1]) / 2.0)
            if axis == 2:
                # 竖轴名字离刻度数字再远一点，旋转 90° 自下而上读
                out.append((self._axis_names[axis],
                            (mx + float(perp[0]) * 0.50, my + float(perp[1]) * 0.50),
                            (0.5, 0.5), 90.0))
            else:
                out.append((self._axis_names[axis],
                            (mx + float(perp[0]) * 0.40, my + float(perp[1]) * 0.40),
                            self._anchor_for(float(perp[0]), float(perp[1])), 0.0))
        return out

    def _grid_segments(self) -> list[tuple[tuple[float, float, float],
                                          tuple[float, float, float]]]:
        """网格：地面 + 两块背墙（MATLAB 的 grid on 只铺这三面）。"""
        if len(self._real_ranges) != 3:
            return []
        corners = self._corner_points()
        front = self._front_corner()
        wx = -float(corners[front][0])      # 远墙 x
        wy = -float(corners[front][1])      # 远墙 y
        segs = []
        for axis in range(3):
            for v in self._axis_ticks(axis):
                t = self._norm_t(axis, v)
                if t <= -0.999 or t >= 0.999:
                    continue     # 和坐标框的棱重合，不重复画
                if axis == 0:
                    segs.append(((t, wy, -1.0), (t, wy, 1.0)))          # 背墙竖线
                    segs.append(((t, -1.0, -1.0), (t, 1.0, -1.0)))      # 地面
                elif axis == 1:
                    segs.append(((wx, t, -1.0), (wx, t, 1.0)))
                    segs.append(((-1.0, t, -1.0), (1.0, t, -1.0)))
                else:
                    segs.append(((-1.0, wy, t), (1.0, wy, t)))          # 背墙横线
                    segs.append(((wx, -1.0, t), (wx, 1.0, t)))
        return segs

    def _font_pt(self, scale: float = 1.0) -> int:
        """3D 字号跟所属子图的相对字号走（与 2D 刻度同一套基准）。"""
        canvas = getattr(getattr(self, "owner_sub", None), "canvas", None)
        base = canvas.eff_font_pt() if canvas is not None else 9
        return max(6, int(round(base * scale)))

    def _font_family(self) -> str:
        """绘图样式里选的字体；"" = 跟随应用默认（和 2D 刻度一致）。"""
        canvas = getattr(getattr(self, "owner_sub", None), "canvas", None)
        st = getattr(canvas, "_style", None)
        return getattr(st, "font_family", "") or QApplication.font().family()

    def _text_box(self, text: str, pos, anchor, pt: int,
                  angle: float = 0.0) -> tuple[float, float, float, float] | None:
        """文字在绘图坐标里占的框 (左, 下, 右, 上)，按字体度量估算。"""
        vw = self.viewport().width()
        if vw < 150:
            return None
        fm = QFontMetrics(QFont(self._font_family(), pt))
        (x0, x1), _yr = self._plot.vb.viewRange()
        scale = (x1 - x0) / float(vw)
        w = fm.horizontalAdvance(text) * scale
        h = fm.height() * scale
        if abs(angle) >= 45.0:
            w, h = h, w        # 竖排的轴名：宽高互换
        ax, ay = anchor
        left = float(pos[0]) - ax * w
        bottom = float(pos[1]) - (1.0 - ay) * h
        return left, bottom, left + w, bottom + h

    @staticmethod
    def _boxes_overlap(a, b, pad: float = 0.015) -> bool:
        """两个框是否相交（pad 是留白；小格子里宁可少标一个数字也不叠字）。"""
        return not (a[2] + pad < b[0] or a[0] - pad > b[2]
                    or a[3] + pad < b[1] or a[1] - pad > b[3])

    def _seg_item(self, segments: list, pen) -> None:
        """把一组三维线段合成**一个**图元（NaN 断开）。"""
        xs: list[float] = []
        ys: list[float] = []
        for p0, p1 in segments:
            sx, sy2, _d = self._project(np.array([p0, p1], dtype=float))
            xs += [float(sx[0]), float(sx[1]), np.nan]
            ys += [float(sy2[0]), float(sy2[1]), np.nan]
        if not xs:
            return
        self._items.append(self._plot.plot(xs, ys, pen=pen, connect="finite"))

    def _screen_seg_item(self, segments: list, pen) -> None:
        """屏幕坐标的线段（刻度短线：长度不随盒子的缩放变）。"""
        xs: list[float] = []
        ys: list[float] = []
        for x0, y0, x1, y1 in segments:
            xs += [x0, x1, np.nan]
            ys += [y0, y1, np.nan]
        if not xs:
            return
        self._items.append(self._plot.plot(xs, ys, pen=pen, connect="finite"))

    def _text_item(self, text: str, pos, anchor, angle: float, pt: int):
        """图上的字。TextItem 走 html= 分支时 color= 会被忽略，颜色要进 span。"""
        safe = (text.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))
        t = pg.TextItem(
            html=f"<span style='color:{self.C_TEXT}; font-size:{pt}pt'>{safe}</span>",
            anchor=anchor, angle=angle)
        t.setPos(*pos)
        self._plot.addItem(t, ignoreBounds=True)
        self._labels.append(t)
        return t

    def eff_line_width(self) -> float:
        d = max(120, min(self.width(), self.height()))
        return max(0.8, min(6.0, 3.0 * (d / 500.0) ** 0.34))

    # -- 交互 ----------------------------------------------------------
    def resizeEvent(self, ev) -> None:      # noqa: N802
        """尺寸变了要重算刻度数量（_tick_target 按格子大小给 4~6 个）。"""
        super().resizeEvent(ev)
        # pyqtgraph 在 __init__ 里就会先调一次 resizeEvent(None)，那时属性还没建
        if getattr(self, "_curves", None) and not getattr(self, "_resize_pending", False):
            self._resize_pending = True
            QTimer.singleShot(0, self._redraw_after_resize)

    def _redraw_after_resize(self) -> None:
        self._resize_pending = False
        self._redraw()

    def eventFilter(self, obj, ev) -> bool:      # noqa: N802
        if obj is self.viewport():
            t = ev.type()
            if t == QEvent.MouseButtonPress and ev.button() == Qt.RightButton:
                # QGraphicsView 会把右键吃掉（场景里当交互处理），根本不会生成
                # QContextMenuEvent，所以在这里直接弹菜单
                self._on_context_menu(ev.position().toPoint())
                return True
            if t == QEvent.MouseButtonDblClick and ev.button() == Qt.LeftButton:
                self.reset_view()
                return True
            if t == QEvent.MouseButtonPress and ev.button() == Qt.MiddleButton:
                self._pan_drag = (ev.position().x(), ev.position().y())
                self.setCursor(Qt.SizeAllCursor)
            elif t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._drag = (ev.position().x(), ev.position().y())
                self.setCursor(Qt.ClosedHandCursor)
            elif t == QEvent.MouseMove and self._pan_drag is not None:
                dx = ev.position().x() - self._pan_drag[0]
                dy = ev.position().y() - self._pan_drag[1]
                self._pan_drag = (ev.position().x(), ev.position().y())
                self.pan_by(dx * 0.004, -dy * 0.004)
            elif t == QEvent.MouseMove and self._drag is not None:
                dx = ev.position().x() - self._drag[0]
                dy = ev.position().y() - self._drag[1]
                self._drag = (ev.position().x(), ev.position().y())
                self._yaw += dx * 0.5
                self._pitch = max(-89.0, min(89.0, self._pitch + dy * 0.4))
                self._redraw()
            elif t in (QEvent.MouseButtonRelease, QEvent.Leave):
                self._drag = None
                self._pan_drag = None
                self.unsetCursor()
            elif t == QEvent.ContextMenu:
                self._on_context_menu(ev.pos())
                return True
            elif t == QEvent.Wheel:
                step = 1.1 if ev.angleDelta().y() > 0 else 1 / 1.1
                self._zoom = max(0.4, min(3.0, self._zoom * step))
                self._redraw()
                return True
        return super().eventFilter(obj, ev)


# ------------------------------------------------------------------ 子图

_SUBPLOT_MIME = "application/x-curveview-subplot"


class _DragGrip(QToolButton):
    """子图右上角的小把手：按住拖到另一格就交换位置。"""

    def __init__(self, owner: "SubPlot") -> None:
        super().__init__(owner)
        self._owner = owner
        self._press: QPoint | None = None
        self.setObjectName("dragGrip")
        self.setText("⠿")
        self.setToolTip("按住拖到另一个子图：交换位置")
        self.setCursor(Qt.OpenHandCursor)
        self.setFixedSize(20, 20)

    def mousePressEvent(self, ev) -> None:      # noqa: N802
        if ev.button() == Qt.LeftButton:
            self._press = ev.position().toPoint()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:       # noqa: N802
        if self._press is None:
            return
        if (ev.position().toPoint() - self._press).manhattanLength() < 6:
            return
        self._press = None
        area = getattr(self._owner, "owner_area", None)
        if area is None:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(_SUBPLOT_MIME, str(id(self._owner)).encode())
        drag.setMimeData(mime)
        pix = self._owner.grab()
        drag.setPixmap(pix.scaled(180, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        drag.setHotSpot(QPoint(90, 60))
        drag.exec(Qt.MoveAction)

    def mouseReleaseEvent(self, ev) -> None:    # noqa: N802
        self._press = None
        super().mouseReleaseEvent(ev)


class SubPlot(QFrame):
    """绘图区里的一格：一个画布 + 一组可见曲线 + 自己的横轴与样式。"""

    activated = Signal(object)
    changed = Signal()          # 勾选集合变了（工作区树要重建）
    x_changed = Signal(object)  # 只换了横轴（树不用动）；带上是哪一格
    axes_dirty = Signal()       # 纵轴宽度可能变了（同列子图要重新取齐）

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("subFrame")
        self.setProperty("active", False)
        self._styled_active = False      # 已应用到样式表的活动态（避免重复 polish）
        self.setMinimumHeight(120)

        self.title_text = ""            # 人工命名的标题；空 = 图上不写任何标题
        # 人工作品的横/纵轴标题（"更改标题"里填）；空 = 用自动那个
        self.x_title = ""
        self.y_title = ""
        self._auto_name = "子图"        # 只在状态栏/提示里用，绝不画到图上
        self._groups: list[Group] = []
        self.visible: set[str] = set()
        # 数据筛选（全区统一）：_fmask 按组 uid 存行掩码，_filter_ver 变了
        # 才重新切片——勾选勾掉时不必每条曲线都重算
        self._fmask: dict[str, np.ndarray] = {}
        self._filter_ver: int = 0
        # 注意别叫 style：QWidget.style() 是同名方法，赋值会被实例属性遮住，
        # 后面 st = self.style() 就变成"调用一个 PlotStyle"，直接 TypeError。
        self.pstyle = PlotStyle()
        self.x_sel: str = X_AUTO
        # 纵轴显示方式：raw 原始 / norm 0-1；stack 叠加偏移
        self.view_mode: str = "raw"
        self.stack: bool = False
        self.indep_keys: set[str] = set()   # 走独立 Y 轴的曲线
        # "属于本子图但暂时隐藏"的曲线：visible 只管画不画，hidden_keys 记住它还在
        # 这张表里。没有它的话，隐藏=移出 visible，下次开对话框那条曲线就消失了，
        # 和"删除"没区别（v77 被弃用的原因之一就是这两个概念混在一起）。
        self.hidden_keys: set[str] = set()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.canvas = PlotCanvas(self)
        # 第 0 页是普通 2D 画布；第 1 页按需创建 3D 曲线视图（见 _ask_3d）
        self.view3d: Curve3DView | None = None
        self._in_3d = False
        self._3d_cols: tuple[str, str, str] | None = None
        self._3d_curves: list = []
        self._ab3d: float | None = None
        self._ab3d_b: float | None = None
        self._stack = QStackedWidget(self)
        self._stack.addWidget(self.canvas)
        self.canvas.owner_sub = self       # 状态栏读数要写"子图 N"（父级已是 stack）
        lay.addWidget(self._stack, 1)
        self.grip = _DragGrip(self)
        self.grip.raise_()
        self.setAcceptDrops(True)

        # 字号/线宽是相对值：格子大小一变（布局调整、拉分隔条、窗口缩放），
        # 基准就得重算。resize 一时storm一次，去抖 150ms 再重套样式。
        self._restyle_timer = QTimer(self)
        self._restyle_timer.setSingleShot(True)
        self._restyle_timer.setInterval(150)
        self._restyle_timer.timeout.connect(self._restyle_after_resize)
        # 连续勾选/批量改动时合并成一次刷新（0ms 合并同一事件循环里的多次调用）
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(0)
        self._refresh_timer.timeout.connect(self._do_delayed_refresh)
        self._refresh_pending = False

        self.canvas.activated.connect(lambda: self.activated.emit(self))
        # 右键出菜单：菜单是弹出窗口，永远不在渲染结果里
        self.canvas.setContextMenuPolicy(Qt.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._show_menu)

    def resizeEvent(self, ev) -> None:      # noqa: N802
        super().resizeEvent(ev)
        grip = getattr(self, "grip", None)
        if grip is not None:
            grip.move(max(2, self.width() - grip.width() - 4), 4)
            grip.raise_()
        self._restyle_timer.start()

    def _set_drop_target(self, on: bool) -> None:
        if bool(self.property("dropTarget")) == bool(on):
            return
        self.setProperty("dropTarget", bool(on))
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, ev) -> None:      # noqa: N802
        if ev.mimeData().hasFormat(_SUBPLOT_MIME):
            ev.acceptProposedAction()
            self._set_drop_target(True)
        else:
            ev.ignore()

    def dragMoveEvent(self, ev) -> None:       # noqa: N802
        if ev.mimeData().hasFormat(_SUBPLOT_MIME):
            ev.acceptProposedAction()

    def dragLeaveEvent(self, ev) -> None:      # noqa: N802
        self._set_drop_target(False)

    def dropEvent(self, ev) -> None:           # noqa: N802
        self._set_drop_target(False)
        if not ev.mimeData().hasFormat(_SUBPLOT_MIME):
            return
        try:
            sid = int(bytes(ev.mimeData().data(_SUBPLOT_MIME)).decode())
        except (TypeError, ValueError):
            return
        area = getattr(self, "owner_area", None)
        if area is None:
            return
        src = next((sp for sp in area.subplots if id(sp) == sid), None)
        if src is None or src is self:
            return
        area.swap_subplots(src, self)
        ev.acceptProposedAction()

    def _restyle_after_resize(self) -> None:
        self.canvas.apply_style(self.canvas._style)
        if self._in_3d and self.view3d is not None:
            self.view3d._redraw()
        # 字号变了，左轴刻度的宽度可能跟着变：同列子图要重新取齐
        self.axes_dirty.emit()

    # -- 右键菜单 ------------------------------------------------------
    def set_indep_keys(self, keys) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        keys = set(keys or ())
        if keys == self.indep_keys:
            return
        self.indep_keys = keys
        self.canvas.set_indep_keys(keys)
        self.refresh()
        self.changed.emit()
        self.axes_dirty.emit()

    def _notify(self, text: str) -> None:
        """子图没有状态栏，借 owner_area 的提示；没有就弹一下。"""
        area = getattr(self, "owner_area", None)
        if area is not None:
            area._notify(text)
        else:
            QMessageBox.information(self, "独立 Y 轴", text)

    def refresh_later(self) -> None:
        """把刷新合并到下一轮事件循环，避免快速勾选时每一下都重绘。"""
        self._refresh_pending = True
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _do_delayed_refresh(self) -> None:
        if self._refresh_pending:
            self._refresh_pending = False
            self.refresh()

    def _add_text_annotation(self) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        text, ok = QInputDialog.getText(self, "添加文字标注", "文字：")
        if ok and text.strip():
            self.canvas.add_annotation("text", text.strip())
            self.changed.emit()

    def _build_menu(self) -> QMenu:
        """子图的全部操作。做成菜单而不是常驻控件：弹出窗口不会进截图/导出图。

        主菜单不画分隔线：去掉"设置横轴/独立 Y 轴"后各组只剩一两项，
        横线反把菜单切得零碎。"显示方式"子菜单内部那条仍保留。
        """
        m = QMenu(self)
        m.addAction("更改曲线…", self._edit_curves)
        if self._in_3d:
            view = m.addMenu("3D 视角")
            view.addAction("等轴（iso）", lambda: self.view3d.set_view("iso"))
            view.addAction("XY 平面", lambda: self.view3d.set_view("xy"))
            view.addAction("XZ 平面", lambda: self.view3d.set_view("xz"))
            view.addAction("YZ 平面", lambda: self.view3d.set_view("yz"))
            view.addAction("复位视角", self.view3d.reset_view)
            m.addAction("转为二维曲线（保留 X/Y 轴）", self._back_to_2d_keep_xy)
        else:
            m.addAction("3D 曲线（指定 X / Y / Z 列）…", self._ask_3d)
        disp = m.addMenu("显示方式")
        for text, mode in (("原始值", "raw"), ("归一化 0-1", "norm")):
            act = disp.addAction(text)
            act.setCheckable(True)
            act.setChecked(self.view_mode == mode)
            act.triggered.connect(lambda _c=False, m=mode: self.set_view_mode(m))
        disp.addSeparator()
        act_st = disp.addAction("堆叠显示（各曲线错开）")
        act_st.setCheckable(True)
        act_st.setChecked(self.stack)
        act_st.triggered.connect(lambda c=False: self.set_stack(c))
        # 测量简化为「峰谷值」单一开关，直接放主菜单、不再套子菜单：
        # 点一次标出峰谷值、再点一次清除。两点差值/定位最大最小等底层
        # 方法保留作编程入口，但不再挂菜单。
        m.addAction("峰谷值", self.canvas.toggle_extremes)
        m.addAction("添加文字标注…", self._add_text_annotation)
        m.addAction("更改标题…", self._ask_titles)
        m.addAction("清空本子图", self.clear_curves)
        m.addAction("复制子图到剪贴板", self._copy_self)
        # 复制逻辑的入口（截图脚本直接调方法，所以没露馅）。
        # 3D 页的右键也转发到这里，格子看大图不用先切回 2D。
        m.addAction("复制到新绘图区（放大观察）", self._copy_to_new_area)
        m.addAction("导出子图…", self._export_self)
        return m

    def _show_menu(self, pos) -> None:
        # 刚用右键拖过图：这一下是平移的收尾，不该弹菜单
        if self.canvas.take_panned():
            return
        self.activated.emit(self)               # 右键即切换活动子图
        self._build_menu().exec(self.canvas.viewport().mapToGlobal(pos))

    def x_label(self) -> str:
        """当前横轴的人类可读名字（菜单里显示用）。"""
        if self.x_sel == X_AUTO:
            return "时间列（自动）"
        if self.x_sel == X_INDEX:
            return "序号"
        return self.x_sel or "时间列（自动）"

    def x_candidates(self) -> list[tuple[str, str]]:
        """横轴候选：(显示名, 选择值)。"""
        out: list[tuple[str, str]] = [("时间列（自动）", X_AUTO), ("序号（行号）", X_INDEX)]
        cols: list[str] = []
        for g in self._groups:
            for _, n in g.x_any:
                if n not in cols:
                    cols.append(n)
        out.extend((n, n) for n in cols)
        return out

    # -- 3D 视图 -------------------------------------------------------
    def _col_index(self, g: Group, name: str) -> int | None:
        for i, n in enumerate(g.header):
            if n == name:
                return i
        for i, n in g.x_any:
            if n == name:
                return i
        return None

    def _col_values(self, g: Group, idx: int):
        return g.times[idx] if idx in g.times else g.num[idx]

    def _3d_columns(self) -> list[str]:
        cols: list[str] = []
        for g in self._groups:
            for n in g.header:
                if n and n not in cols:
                    cols.append(n)
        return cols

    def _build_3d_curves(self, x_name: str, y_name: str, z_name: str) -> list:
        """一条三维折线：X/Y/Z 各取一列（含这三列的每个文件画一条）。"""
        out = []
        for g in self._groups:
            xi = self._col_index(g, x_name)
            yi = self._col_index(g, y_name)
            zi = self._col_index(g, z_name)
            if xi is None or yi is None or zi is None:
                continue
            xv = self._col_values(g, xi)
            yv = self._col_values(g, yi)
            zv = self._col_values(g, zi)
            if xv is None or yv is None or zv is None:
                continue
            mask = self._fmask.get(g.uid)
            m = np.isfinite(xv) & np.isfinite(yv) & np.isfinite(zv)
            if mask is not None and mask.size == m.size:
                m &= mask
            if int(m.sum()) < 2:
                continue
            tarr = group_time_arr(g)[0][m]
            out.append((y_name, xv[m], yv[m], zv[m], _color_for(y_name), tarr))
        return out

    def _ask_3d(self) -> None:
        cols = self._3d_columns()
        if not cols:
            return
        cur = list(self._3d_cols) if self._3d_cols else []
        if len(cur) == 3:
            x_cur, y_cur, z_cur = cur
        else:
            x_cur = self.canvas._xlabel if self.canvas._xlabel in cols else cols[0]
            names = [s.name for g in self._groups for s in g.series
                     if s.key in self.visible]
            y_cur = names[0] if names and names[0] in cols else (
                cols[1] if len(cols) > 1 else cols[0])
            z_cur = next((c for c in cols if c not in (x_cur, y_cur)), cols[0])
        dlg = Plot3DDialog(cols, (x_cur, y_cur, z_cur), self)
        if dlg.exec() != QDialog.Accepted:
            return
        x, y, z = dlg.result_cols()
        if not self._show_3d(x, y, z):
            win = self.window()
            if hasattr(win, "_flash"):
                win._flash("这三列没有可用数据，换 X/Y/Z 试试", 6000)

    def _show_3d(self, x_name: str, y_name: str, z_name: str) -> bool:
        """按 X/Y/Z 三列切到 3D 页；没有可用数据返回 False。"""
        curves = self._build_3d_curves(x_name, y_name, z_name)
        if not curves:
            return False
        if self.view3d is None:
            self.view3d = Curve3DView(self)
            self._stack.addWidget(self.view3d)
        self._3d_cols = (x_name, y_name, z_name)
        self._3d_curves = curves
        self.view3d.set_data(x_name, y_name, z_name, curves)
        self._stack.setCurrentWidget(self.view3d)
        self._in_3d = True
        area = getattr(self, "owner_area", None)
        if area is not None and area.ab_on:
            self.set_ab3d(area.ab_a, area.ab_b)
        elif self._ab3d is not None:
            self.set_ab3d(self._ab3d, self._ab3d_b)
        return True

    def set_ab3d(self, a: float | None, b: float | None) -> None:
        """游标在 3D 里标成点：A 红、B 蓝。"""
        self._ab3d, self._ab3d_b = a, b
        if not self._in_3d or self.view3d is None:
            return
        if a is None or not np.isfinite(a):
            self.view3d.set_ab_points([], [])
            return
        self.view3d.set_ab_points(
            self._3d_marks_at(a),
            self._3d_marks_at(b) if (b is not None and np.isfinite(b)) else [])

    def _3d_marks_at(self, tval: float) -> list:
        out = []
        for rec in getattr(self, "_3d_curves", []):
            x, y, z, color = rec[1], rec[2], rec[3], rec[4]
            tarr = rec[5] if len(rec) > 5 else None
            if tarr is None or tarr.size == 0 or not np.isfinite(tval):
                continue
            i = int(np.searchsorted(tarr, tval))
            i = min(max(i, 0), tarr.size - 1)
            if i > 0 and abs(tarr[i - 1] - tval) < abs(tarr[i] - tval):
                i -= 1
            out.append((float(x[i]), float(y[i]), float(z[i]), color))
        return out

    def mark_at_time(self, tval: float) -> None:
        """别的子图里鼠标移动时：在三维折线的对应行上打一个移动点。"""
        if self.view3d is None or not self._in_3d:
            return
        self.view3d.set_hover_point(self._3d_marks_at(tval))

    def clear_mark(self) -> None:
        if self.view3d is not None and self._in_3d:
            self.view3d.clear_marks()

    def _copy_to_new_area(self) -> None:
        """把本格复制到一个新的 1×1 绘图区，方便放大看。"""
        win = self.window()
        if hasattr(win, "copy_subplot_to_new_area"):
            win.copy_subplot_to_new_area(self)

    def _back_to_2d(self) -> None:
        self._in_3d = False
        self._stack.setCurrentWidget(self.canvas)

    def _back_to_2d_keep_xy(self) -> None:
        """3D 转回二维时，把 3D 的 X / Y 列直接当成二维图的横轴与曲线。"""
        if self._3d_cols:
            x_name, y_name, _z = self._3d_cols
            keys = {s.key for g in self._groups for s in g.series if s.name == y_name}
            if keys:
                self.visible = keys
            self.x_sel = x_name
            self.refresh()
            self.canvas.auto_range()
        self._back_to_2d()

    def _edit_curves(self) -> None:
        """打开"更改曲线"：一张表里管显示/X/Y/线型/标记/独立轴/删除。"""
        dlg = CurveConfigDialog(self, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.apply_curve_config(dlg.result_rows(), dlg.selected_x())

    def apply_curve_config(self, y_rows: list[dict],
                           x_sel: str | None = None) -> None:
        """一次性落地"更改曲线"的意图；撤销只记一步。

        两条关键约定：
        - 取消显示 = 从 visible 移到 hidden_keys（还在这张表里，不是删除）；
        - 删除 = visible / hidden_keys / indep / 真值引用全清掉。
        颜色/线型/形状/逐条横轴都是 Series 级（全局），所以别的子图引用到
        同一条也要刷新。
        """
        win = self.window()
        if hasattr(win, "_record_undo"):
            win._record_undo()

        old_visible = set(self.visible)
        old_hidden = set(self.hidden_keys)
        old_indep = set(self.indep_keys)
        area = getattr(self, "owner_area", None)

        new_visible: set[str] = set()
        new_hidden: set[str] = set()
        new_indep: set[str] = set()
        touched_styles: set[str] = set()
        # 标记形状"本格内轮流用"：留空（下拉选"自动"）的当场补一个本格还
        # 没用过的，否则新添加的曲线会和已有曲线挤在同一个 symbol 上。
        used_marks = {str(r.get("mark") or "") for r in y_rows if r.get("mark")}
        for row in y_rows:
            if row.get("deleted") or row.get("mark"):
                continue
            row["mark"] = _next_free_mark(used_marks)
            used_marks.add(row["mark"])
        for row in y_rows:
            key = row["key"]
            if row.get("deleted"):
                continue
            if row.get("shown"):
                new_visible.add(key)
            else:
                new_hidden.add(key)
            if row.get("shown") and row.get("indep"):
                new_indep.add(key)
            hit = next((s for g in self._groups for s in g.series if s.key == key), None)
            if hit is not None:
                color = str(row.get("color", hit.color))
                lstyle = str(row.get("lstyle", hit.lstyle))
                mark = str(row.get("mark", hit.mark))
                legend = str(row.get("legend", hit.legend)).strip()
                xsel = row.get("xsel", hit.xsel)
                if (color != hit.color or lstyle != hit.lstyle
                        or mark != hit.mark or xsel != hit.xsel
                        or legend != hit.legend):
                    hit.color, hit.lstyle = color, lstyle
                    hit.mark = mark
                    hit.xsel = xsel
                    hit.legend = legend
                    touched_styles.add(key)

        self.visible = new_visible
        self.hidden_keys = new_hidden
        self.indep_keys = new_indep
        if area is not None:
            for key in old_visible | old_hidden | old_indep:
                if key not in new_visible and key not in new_hidden:
                    area.truth_modes.pop(key, None)

        if x_sel is not None and x_sel != self.x_sel:
            self.set_x(x_sel)
        else:
            self.refresh()
        # 样式是 Series 全局的：别处引用到的同一条也要重喂，树上的色块也要换
        for key in touched_styles:
            for a in (win.areas() if hasattr(win, "areas") else []):
                for sp in a.subplots:
                    if key in sp.visible:
                        sp.refresh()
        if hasattr(win, "_rebuild_tree"):
            win._rebuild_tree()
        self.changed.emit()
        self.axes_dirty.emit()

    def set_x(self, sel: str) -> None:
        """设定本子图的横轴。只影响这一格，别的子图各用各的。"""
        if sel == self.x_sel:
            return
        self.x_sel = sel
        self.refresh()
        self.canvas.auto_range()
        # 时间点的时刻块格式随横轴类型变（时间/数值），重建一次以刷新文本
        area = getattr(self, "owner_area", None)
        if area is not None and hasattr(area, "_sync_events_all"):
            area._sync_events_all()
        # 不发 changed：勾选集合没变，重建工作区树只会白丢滚动位置；
        # 更糟的是外部正拿着的 QTreeWidgetItem 会被这次重建删掉。
        self.x_changed.emit(self)

    def _ask_rename(self) -> None:
        """兼容旧调用：等同于打开"更改标题"。"""
        self._ask_titles()

    def _ask_titles(self) -> None:
        """一扇窗改三样：子图标题、横轴标题、纵轴标题。"""
        auto_x, auto_y = self.canvas.auto_axis_titles()
        dlg = TitleDialog(self.title_text, self.x_title, self.y_title,
                          auto_x, auto_y, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.set_titles(*dlg.result_titles())
        self.changed.emit()      # 左侧"作用于"提示要同步

    def set_titles(self, title: str, x_title: str = "", y_title: str = "") -> None:
        """落地三个标题。空串表示回到自动（横轴用列名、纵轴按样式）。"""
        self.title_text = (title or "").strip()
        self.x_title = (x_title or "").strip()
        self.y_title = (y_title or "").strip()
        self.canvas.set_title(self.title_text)
        self.canvas.set_axis_titles(self.x_title, self.y_title)
        # 纵轴标题变了 → 这一格需要的左边距变了 → 同列子图重新取齐，
        # 否则自定义标题会压在刻度数字上（见 canvas._base_left_need）
        self.axes_dirty.emit()

    def _export_self(self) -> None:
        win = self.window()
        if hasattr(win, "export_subplot"):
            win.export_subplot(self)

    def _copy_self(self) -> None:
        win = self.window()
        if hasattr(win, "copy_subplot_image"):
            win.copy_subplot_image(self)

    # -- 组与横轴 ------------------------------------------------------
    @property
    def name(self) -> str:
        """人工标题，没命名时是空串（图上什么都不写）。"""
        return self.title_text

    def display_name(self) -> str:
        """给状态栏、提示文案用的名字：没命名就退回"子图 N"。"""
        return self.title_text or self._auto_name

    def set_name(self, text: str) -> None:
        self.title_text = (text or "").strip()
        self.canvas.set_title(self.title_text)

    def set_auto_name(self, index: int) -> None:
        self._auto_name = f"子图 {index}"

    def update_groups(self, groups: list[Group]) -> None:
        self._groups = groups
        self.refresh()

    def set_filter(self, masks: dict[str, np.ndarray], ver: int) -> None:
        """接收绘图区的行掩码（按组 uid）。ver 变了就说明筛选条件动过，"""
        self._fmask = masks
        self._filter_ver = ver

    def _eff_xsel(self, s: Series) -> str:
        """这条曲线实际用的横轴选择：自己设过就用，没设过就跟随子图。"""
        return self.x_sel if s.xsel is None else s.xsel

    def x_date_only(self) -> bool:
        """当前横轴是不是纯日期列（用于 A/B、状态栏显示日期而不是时刻）。"""
        kind, label = self.x_axis_meta()
        if kind != "time" or _is_bj_time_col(label):
            return False
        for g in self._groups:
            for s in g.series:
                if s.key in self.visible:
                    return x_date_only(g, resolve_x(g, self._eff_xsel(s)))
        return bool(self._groups) and x_date_only(
            self._groups[0], resolve_x(self._groups[0], self.x_sel))

    def x_axis_meta(self) -> tuple[str, str]:
        """本子图当前的横轴类型与标签：多文件/多条不同轴时给中性标签。"""
        labels, kinds = [], []
        for g in self._groups:
            for s in g.series:
                if s.key not in self.visible:
                    continue
                _, kind, label = g.x_arr(resolve_x(g, self._eff_xsel(s)))
                kinds.append(kind)
                labels.append(label)
        if not labels:
            for g in self._groups:
                _, kind, label = g.x_arr(resolve_x(g, self.x_sel))
                kinds.append(kind)
                labels.append(label)
        if not labels:
            return "index", "序号"
        if len(set(labels)) == 1 and len(set(kinds)) == 1:
            return kinds[0], labels[0]
        # 同一格里混了"秒"和"日期"这类不同轴时，量级能差出 6 个数量级，
        # 图会被压平。轴标题上直接写出来，省得人去猜为什么是平的。
        words = {"index": "序号", "time": "日期", "value": "数值"}
        mixed = "/".join(dict.fromkeys(words.get(k, k) for k in kinds))
        return "value", f"X（各曲线不同：{mixed}）"

    # -- 刷新 ----------------------------------------------------------
    def refresh(self) -> None:
        """按当前可见集合与横轴重建画布内容。"""
        if not self._groups:
            self.canvas.clear_data()
            self.canvas.set_x_axis("index", "序号")
            self.canvas.set_empty_y()
            self._sync_events_here()
            return

        self.canvas.set_stacked(self.stack)
        self.canvas.set_indep_keys(self.indep_keys)
        was_empty = not self.canvas.visible_keys()
        vis_before = set(self.canvas.visible_keys())
        y_before = self.canvas.y_view()
        yranges_before = dict(self.canvas._yrange)
        old_axis = (self.canvas._xkind, self.canvas._xlabel)
        kind, label = self.x_axis_meta()
        self.canvas.set_x_axis(kind, label, self.x_date_only())
        axis_changed = (self.canvas._xkind, self.canvas._xlabel) != old_axis
        multi = len(self._groups) > 1
        alive: set[str] = set()
        # 这份数据的统一横轴动过：所有"跟随自动"的曲线必须重切（签名里带上它）
        xgen = {id(g): getattr(g, "x_col", X_AUTO) for g in self._groups}
        feeds: list[tuple] = []
        for g in self._groups:
            tag = (g.tag or g.short) if multi else ""
            for s in g.series:
                alive.add(s.key)
                xi = resolve_x(g, self._eff_xsel(s))
                if s.key not in self.visible:
                    self.canvas.hide_curve(s.key)
                    continue
                sig = (xi, s.color, s.lstyle, s.mark, s.name, s.legend, tag,
                       self._filter_ver, xgen[id(g)], self.view_mode, self.stack)
                if self.canvas.has_curve(s.key, sig):
                    self.canvas.show_curve(s.key)
                    continue
                mask = self._fmask.get(g.uid)
                x, y = g.xy(s.idx, xi, mask)
                feeds.append((s, x, y, g.gap_positions(s.idx, xi, mask), tag, sig))
        for i, (s, x, y, gaps, tag, sig) in enumerate(feeds):
            disp = self._display_y(y, i)
            # 图例名：自定义了的用它，否则用列名（图例与独立轴标题都读 _meta）
            self.canvas.set_curve(s.key, x, y, s.color, s.legend or s.name, tag, sig,
                                  s.lstyle, gaps, disp, mark=s.mark)
        self.canvas.drop_curves(set(self.canvas._curves) - alive)
        # 每条曲线"这一行是什么时刻"：自定义横轴/兄弟子图要靠它打移动点
        self.canvas.mark_time_series(self._time_arrays_for(alive))
        self.canvas._auto_y()
        # 只改了颜色/线型/标记这类"外观"时不要动缩放：可见集合和每条曲线的
        # 量程都没变，纵轴就原样还回去。否则用户放大看细节，一改样式就跳回
        # 全局范围（改数据、换筛选、切显隐才会真的重算）。
        if (vis_before and not was_empty and not axis_changed
                and not self.indep_keys      # 独立轴的映射是按新范围算的，别硬还原
                and vis_before == set(self.canvas.visible_keys())
                and dict(self.canvas._yrange) == yranges_before):
            self.canvas.restore_y_view(y_before)
        # 从空图变成有图、或者换了横轴：视野必须按新数据重设。
        # 换轴时单位可能从"秒"跳到"epoch 秒"（北京时间列），不重设的话
        # 曲线和 A/B 竖线全都落在视野外——看着就是"AB 失效了"。
        if self.canvas.visible_keys() and (was_empty or axis_changed):
            self.canvas._auto_x()
        if self.canvas._ab_on:
            # 换轴/换筛选后横轴单位变了，竖线标签（时间/序号）要重新格式化
            self.canvas._refresh_ab_marks()
        if self._in_3d and self._3d_cols and self.view3d is not None:
            # 3D 页也跟着勾选/筛选更新：数据换一批就重画
            cur = self._build_3d_curves(*self._3d_cols)
            if cur:
                self._3d_curves = cur
                self.view3d.set_data(*self._3d_cols, cur)
                self.set_ab3d(self._ab3d, self._ab3d_b)
        self._sync_events_here()
        self.axes_dirty.emit()      # 刻度位数变了，同列子图要重新取齐

    def _ensure_mark(self, key: str) -> bool:
        """这条曲线在本格的形状要是空的、或和别的可见曲线撞了，就换一个空位。

        为什么必须在本格判断：形状是按"每份数据内部不重样"分的，十个同结构
        的文件各有一个 o_open——它们一起勾进同一格时，看上去就是一串一模
        一样的空心圆，分不出谁是谁。加进来的时候顺手让一次位，比事后去
        「更改曲线」里逐条改省事。
        """
        s = next((t for g in self._groups for t in g.series if t.key == key), None)
        if s is None:
            return False
        used = {t.mark for g in self._groups for t in g.series
                if t.mark and t.key != key and t.key in self.visible}
        if s.mark and s.mark not in used:
            return False
        s.mark = _next_free_mark(used)
        return True

    def _sync_events_here(self) -> None:
        """曲线集合变了：重建本格的时间点读数（数量、颜色都要跟可见曲线对上）。

        加了守卫：只有可见集合真的变了才重建，纯粹换样式/缩放不会闪一下。
        """
        area = getattr(self, "owner_area", None)
        marks = getattr(area, "event_marks", None) if area is not None else None
        if not marks or not hasattr(self.canvas, "set_events"):
            return
        keys = tuple(self.canvas.visible_keys())
        if keys == getattr(self.canvas, "_ev_keys", None):
            return
        self.canvas._ev_keys = keys
        self.canvas._event_sync = True
        try:
            self.canvas.set_events(marks)
        finally:
            self.canvas._event_sync = False

    def _display_y(self, y: np.ndarray, index: int) -> np.ndarray:
        """按显示方式把原始 y 变成画布 y；读数/AB 仍用原始值。"""
        mode = self.view_mode if self.view_mode in ("raw", "norm") else "raw"
        if mode == "raw" and not self.stack:
            return y
        ys = np.asarray(y, dtype=float)
        finite = np.isfinite(ys)
        lo = float(np.nanmin(ys)) if finite.any() else 0.0
        hi = float(np.nanmax(ys)) if finite.any() else 1.0
        base = (ys - lo) / (hi - lo) if hi - lo > 1e-12 else np.zeros_like(ys)
        return base + (index * 1.15 if self.stack else 0.0)

    def set_view_mode(self, mode: str) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        if mode not in ("raw", "norm") or mode == self.view_mode:
            return
        self.view_mode = mode
        self.refresh()
        self.changed.emit()
        self.axes_dirty.emit()

    def set_stack(self, on: bool) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        on = bool(on)
        if on == self.stack:
            return
        self.stack = on
        self.canvas.set_stacked(on)
        self.refresh()
        self.changed.emit()
        self.axes_dirty.emit()

    def _time_arrays_for(self, keys: set[str]) -> dict[str, np.ndarray]:
        """可见曲线的"时间列"数组（和画布里的 _data 逐行对齐）。"""
        out: dict[str, np.ndarray] = {}
        for g in self._groups:
            tarr = None
            for s in g.series:
                if s.key not in keys:
                    continue
                if tarr is None:
                    tarr = group_time_arr(g)[0]
                mask = self._fmask.get(g.uid)
                # 与 g.xy() 完全同一套过滤：y 非有限 / x 非有限 / 被筛选的行
                xi = resolve_x(g, self._eff_xsel(s))
                xa, xkind, _ = g.x_arr(xi)
                m = np.isfinite(s.y)
                if xkind != "index":
                    m &= np.isfinite(xa)
                if mask is not None and mask.size == s.y.size:
                    m &= mask
                out[s.key] = tarr[m]
        return out

    def clear_curves(self) -> None:
        self.visible.clear()
        self.hidden_keys.clear()
        # 3D 页是按列画的，不跟着勾选走；"清空本子图"至少要把它一起清掉，
        # 否则右键点了清空，画面上那根 3D 线还杵着，看着像没生效
        self._3d_curves = []
        self._3d_cols = None
        if self.view3d is not None:
            self.view3d.clear_data()
        self.refresh()          # 里面会重算量程
        self._back_to_2d()      # 清空后回到普通 2D 样式（不再停在空的 3D 页）
        self.changed.emit()

    def autoscale(self) -> None:
        self.canvas.auto_range()

    # -- 样式 ----------------------------------------------------------
    def set_style(self, style: PlotStyle) -> None:
        log_before = bool(self.canvas._style.log_y)
        y_before = self.canvas.y_view()
        self.pstyle = replace(style)
        self.canvas.apply_style(self.pstyle)
        if bool(style.log_y) != log_before:
            # 换对数轴是换了量纲，旧范围没意义，只能按数据重算
            self.canvas._auto_y()
        else:
            # 其余样式（线宽、标记、网格、字号……）不该动缩放：
            # 用户缩放/平移过的视野要原样留着。
            self.canvas.restore_y_view(y_before)
        self.axes_dirty.emit()      # 字号变了，纵轴所需宽度也跟着变

    def set_active(self, on: bool) -> None:
        """活动态 = 整格 2px 强调色外框（样式在 QSS 的 subFrame[active] 里）。"""
        on = bool(on)
        if self._styled_active == on:
            return
        self._styled_active = on
        self.setProperty("active", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def refresh_theme(self) -> None:
        """切主题：画布/3D 视图重刷，自绘图标按新前景色重画，外框重新配样式。"""
        self.canvas.refresh_theme()
        if self.view3d is not None:
            self.view3d.refresh_theme()
        _restyle_glyph_buttons(self, FG)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()


# ------------------------------------------------------------------ 绘图区


class PlotArea(QWidget):
    """一个绘图区（一个 tab）：格状子图布局 + 自己的工具条。"""

    changed = Signal()
    ab_stats = Signal(object)          # AB 区间统计行（列表），发给主窗口底栏

    def __init__(self, name: str = "绘图区 1", rows: int = 1, cols: int = 1,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.area_name = name
        self._groups: list[Group] = []
        self.subplots: list[SubPlot] = []
        self.active: SubPlot | None = None
        self.rows = max(1, min(MAX_ROWS, rows))
        self.cols = max(1, min(MAX_COLS, cols))
        # 布局：等分网格（rows×cols），或自定义每行/每列的格数；超出当前格数的
        # 子图不销毁，收进 _parked，恢复布局时原样放回来
        self.row_counts: list[int] | None = None
        self.col_counts: list[int] | None = None
        self._parked: list[SubPlot] = []
        self.cells: list[tuple[int, int, int, int]] = []
        self._grid_dims = (1, 1)
        self.default_style = PlotStyle()

        # 数据筛选：**按数据源各存一套规则**（列名跟着各自的文件走）。
        # v56：整区一套跨数据源规则，作用在"筛选依据数据源"上，再转成横轴区间
        self.filter_rules: list[FilterRule] = []
        self._filter_source_path: str = ""
        self._filter_x_sel: str = X_AUTO
        self._filter_ver = 0
        self._masks: dict[str, np.ndarray] = {}   # 最近一次算出的行掩码（按组）

        # AB 区间分析：全区共享一对位置，每格各画一对标记
        self.ab_mode = "off"       # off | two（单线 A 已取消）
        self.ab_bookmarks: list[dict] = []
        # 时间点标记：全区共享一批时刻点，每格画一条竖线（起飞/着陆/拉杆…）
        self.event_marks: list[dict] = []
        self.ab_on = False
        self.ab_a, self.ab_b = 0.0, 1.0
        # 均方根误差的真值：**每条曲线各一套**（key -> ("const", 数值) /
        # ("col", 列名)）；没设的曲线就是 "none"，表里显示"—"
        self.truth_modes: dict[str, tuple[str, object]] = {}
        # 由别的区派生出来的（目前只有频谱）：工程里只存来源参数，载入时重建
        self.derived: dict | None = None
        self._ab_sync = False
        self._ab_timer = QTimer(self)
        self._ab_timer.setSingleShot(True)
        self._ab_timer.setInterval(160)
        self._ab_timer.timeout.connect(self._emit_ab_stats)

        # 子图联动：0 不联动 / 1 横轴同步 / 2 横纵同步。默认横轴同步——
        # 多格对比同一段时间是最常见的用法。
        self.link_mode = LINK_MODE_X     # 保留属性：横轴同步是唯一模式
        self._link_guard = False
        self._link_src = None
        self._link_user = False
        self._link_pending = None
        self._link_timer = QTimer(self)
        self._link_timer.setSingleShot(True)
        self._link_timer.setInterval(16)        # 合并拖动过程中的高频信号
        self._link_timer.timeout.connect(self._apply_link)

        # 行列微调：等手停下来再重排。连点箭头时不会一格一格地重建子图。
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.setInterval(130)
        self._layout_timer.timeout.connect(self._apply_layout_from_spins)

        # 纵轴取齐：合并勾选/换轴/改字号/改窗口大小引起的一串变化，只算一次
        self._align_busy = False
        self._align_timer = QTimer(self)
        self._align_timer.setSingleShot(True)
        self._align_timer.setInterval(60)
        self._align_timer.timeout.connect(self.align_left_axes)

        # 活动格的高亮可以单独收起（点绘图区以外的地方），但"当前子图"这个
        # 目标要留着——勾选复选框始终作用于它。
        self._glow = True

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.header = self._build_header()
        outer.addWidget(self.header)

        body = QWidget()
        body.setObjectName("areaBody")
        self.grid = QGridLayout(body)
        self.grid.setContentsMargins(6, 6, 6, 6)
        self.grid.setSpacing(5)
        self.body = body
        outer.addWidget(body, 1)

        self.set_layout(self.rows, self.cols)

    # -- 头部工具条 ----------------------------------------------------
    def _build_header(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("areaHeader")
        h = QHBoxLayout(bar)
        # 上下只留 3px：按钮做成无边框的平铺样式（objectName=flatBtn），
        # 圆角贴着分隔线也不会出现"按钮和线之间夹一条白缝"的观感。
        h.setContentsMargins(10, 5, 10, 5)
        h.setSpacing(6)

        def cap(text: str) -> QLabel:
            lb = QLabel(i18n.t(text))
            lb.setObjectName("capLabel")     # 颜色交给 QSS，切主题自动生效
            return lb

        # —— 绘图区选择：tab 栏已隐藏，切换/新增/关闭/改名都走这组控件 ——
        def nav(text: str, tip: str, w: int, fs: int) -> QToolButton:
            b = QToolButton()
            b.setText(text)
            b.setToolTip(i18n.t(tip))
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(w, 24)
            b.setObjectName("arrowBtn")
            font = QFont(b.font())
            font.setPixelSize(fs)
            b.setFont(font)
            return b

        self.btn_prev_area = nav("‹", "上一个绘图区", 20, 14)
        h.addWidget(self.btn_prev_area)

        self.area_combo = QComboBox()
        self.area_combo.setFixedHeight(24)
        self.area_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.area_combo.setMinimumContentsLength(6)
        self.area_combo.setToolTip(
            i18n.t("切换绘图区\n右键：重命名 / 新建 / 关闭")
        )
        self.area_combo.setContextMenuPolicy(Qt.CustomContextMenu)
        h.addWidget(self.area_combo)

        self.btn_next_area = nav("›", "下一个绘图区", 20, 14)
        h.addWidget(self.btn_next_area)
        self.btn_add_area = nav("+", "新建绘图区", 24, 16)
        h.addWidget(self.btn_add_area)
        self.btn_close_area = nav("×", "关闭本绘图区（至少保留一个）", 24, 15)
        h.addWidget(self.btn_close_area)


        h.addWidget(cap(i18n.t("布局")))
        def layout_spin(value: int, limit: int, tip: str) -> QSpinBox:
            sp = _OneStepSpinBox()
            sp.setRange(1, limit)
            sp.setValue(value)
            sp.setFixedSize(46, 24)
            sp.setToolTip(i18n.t(tip))
            sp.setKeyboardTracking(False)
            sp.setAccelerated(False)
            sp.valueChanged.connect(self._on_layout_spin)
            return sp

        self.spin_rows = layout_spin(self.rows, MAX_ROWS, "子图行数")
        self.spin_cols = layout_spin(self.cols, MAX_COLS, "子图列数")
        h.addWidget(self.spin_rows)
        h.addWidget(cap("×"))
        h.addWidget(self.spin_cols)

        # 有下拉菜单的一律写成文字（不带下拉的小按钮才用图标）：
        # 「调整栏数」点开是三种自定义布局，写成图标没人猜得到是干什么的。
        self.btn_layout = QToolButton()
        self.btn_layout.setText(i18n.t("调整栏数"))
        self.btn_layout.setAutoRaise(True)
        self.btn_layout.setCursor(Qt.PointingHandCursor)
        self.btn_layout.setFixedHeight(24)
        self.btn_layout.setObjectName("chipMuted")
        self.btn_layout.setPopupMode(QToolButton.InstantPopup)
        self.btn_layout.setToolTip(
            "自定义布局：每行/每列的格数可以不同\n拖子图右上角的 ⠿ 还能交换位置")
        menu = QMenu(self.btn_layout)
        menu.addAction("自定义每行列数…", lambda: self._ask_layout_counts(True))
        menu.addAction("自定义每列行数…", lambda: self._ask_layout_counts(False))
        menu.addAction("恢复等分网格", lambda: self.set_layout(self.rows, self.cols))
        self.btn_layout.setMenu(menu)
        h.addWidget(self.btn_layout)

        # 联动不再做成可选项（下拉太占地方）：横轴同步是唯一模式。
        # 横纵一起同步会把量纲完全不同的格子（高度/过载/迎角）压到一条
        # 纵向量程上，从来没人想看；不同横轴的格子也不会互相拉扯
        # （见 _apply_link 里按横轴标签过滤）。


        # —— 数据分析：筛选 / 频谱 / 游标（小图标按钮，悬停看说明）——
        self.btn_filter = self._icon_btn(
            "filter", "筛选数据（整区跨数据源，按横轴区间生效）")
        self.btn_filter.clicked.connect(self._open_filter_dialog)
        h.addWidget(self.btn_filter)

        self.btn_spec = self._icon_btn(
            "spectrum",
            "对当前子图的可见曲线做单边幅值谱，另开一个「频谱」绘图区\n"
            "AB 分析开启时只对 [A, B] 区间做谱")
        self.btn_spec.clicked.connect(self._ask_spectrum)
        h.addWidget(self.btn_spec)

        # 游标只有 A-B 一档（单线 A 已取消）：点一下开启，再点一下关闭
        self._ab_btns: dict[str, QToolButton] = {}
        for key, text, tip in (
            ("two", "A-B", "双线 A-B：点一下开启，再点一下关闭\n区间统计（拖动竖线，其它子图跟着走）"),
        ):
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setAutoRaise(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(24)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, k=key: self._toggle_ab_mode(k))
            b.setObjectName("chipBtn")       # 开关态配色在 QSS 里，跟主题走
            self._ab_btns[key] = b
            h.addWidget(b)

        self.btn_bm = QToolButton()
        self.btn_bm.setText(i18n.t("书签"))
        self.btn_bm.setAutoRaise(True)
        self.btn_bm.setCursor(Qt.PointingHandCursor)
        self.btn_bm.setFixedHeight(24)
        self.btn_bm.setToolTip("保存/切换常用的 A-B 区间")
        self.btn_bm.setObjectName("chipMuted")
        self.btn_bm.setPopupMode(QToolButton.InstantPopup)
        bm_menu = QMenu(self.btn_bm)
        bm_menu.addAction("保存当前 A-B…", self._save_ab_bookmark)
        bm_menu.addAction("管理书签…", self._manage_ab_bookmarks)
        bm_menu.addSeparator()
        bm_menu.aboutToShow.connect(lambda: self._fill_bm_menu(bm_menu))
        self.btn_bm.setMenu(bm_menu)
        self._bm_menu = bm_menu
        h.addWidget(self.btn_bm)

        # 时间点：添加（当前 A 处）/管理/点名字定位，跨所有子图画竖线
        self.btn_ev = QToolButton()
        self.btn_ev.setText(i18n.t("时间点"))
        self.btn_ev.setAutoRaise(True)
        self.btn_ev.setCursor(Qt.PointingHandCursor)
        self.btn_ev.setFixedHeight(24)
        self.btn_ev.setToolTip("在时刻点上打标记（起飞/着陆/拉杆…），各子图同步竖线")
        self.btn_ev.setObjectName("chipMuted")
        self.btn_ev.setPopupMode(QToolButton.InstantPopup)
        ev_menu = QMenu(self.btn_ev)
        ev_menu.addAction("添加时间点", self._add_event_here)
        ev_menu.addAction("管理时间点…", self._manage_events)
        ev_menu.addAction("清空时间点", self.clear_all_events)
        ev_menu.addSeparator()
        ev_menu.aboutToShow.connect(lambda: self._fill_event_menu(ev_menu))
        self.btn_ev.setMenu(ev_menu)
        self._ev_menu = ev_menu
        h.addWidget(self.btn_ev)

        h.addStretch(1)

        self.btn_copy = self._icon_btn(
            "copy",
            "复制整个绘图区到剪贴板：2 倍分辨率位图"
            + ("＋SVG 矢量" if HAVE_SVG else "")
            + "，可直接粘贴进 Word/WPS")
        h.addWidget(self.btn_copy)

        self.btn_clear = self._icon_btn(
            "trash", "清空本区：清掉本绘图区所有子图的曲线（数据仍留在工作区）")
        self.btn_clear.clicked.connect(self.clear_all_curves)
        h.addWidget(self.btn_clear)

        self.btn_scale = self._icon_btn(
            "fit", "自动缩放：把本绘图区所有子图缩放到各自数据的范围")
        self.btn_scale.clicked.connect(self._autoscale_all)
        h.addWidget(self.btn_scale)

        return bar

    @staticmethod
    def _icon_btn(kind: str, tip: str) -> QPushButton:
        """头部/工具条的纯图标按钮：悬停给说明，不占文字宽。"""
        b = QPushButton()
        b.setObjectName("flatBtn")
        b.setProperty("glyphKind", kind)    # 切主题时按新前景色重画图标
        b.setIcon(_glyph_icon(kind, 16, FG))
        b.setIconSize(QSize(16, 16))
        b.setFixedSize(26, 24)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolTip(tip)
        return b

    @staticmethod
    def _arrow_style(btn: QToolButton) -> None:
        """‹/› 循环切换按钮：无底色，悬停浮浅底（配色在 QSS，跟主题走）。"""
        btn.setObjectName("arrowBtn")
        font = QFont(btn.font())
        font.setPixelSize(15)
        btn.setFont(font)

    # -- 布局 ----------------------------------------------------------
    @staticmethod
    def _lcm(a: int, b: int) -> int:
        a, b = abs(int(a)), abs(int(b))
        x, y = a, b
        while y:
            x, y = y, x % y
        return max(1, a * b // max(1, x))

    def _layout_cells(self) -> tuple[list[tuple[int, int, int, int]], int, int]:
        """按当前布局算每个子图的 (行, 列, rowspan, colspan) 与网格尺寸。

        等分网格之外支持两种"不规则"：
        - row_counts=[2,3,1]：每行 2/3/1 格，行内等宽；
        - col_counts=[1,2]：每列 1/2 格，列内等高。
        实现上取各格数的 lcm 当网格数，每格跨 lcm/n 个单元。
        """
        if self.row_counts:
            L = 1
            for n in self.row_counts:
                L = self._lcm(L, n)
            cells: list[tuple[int, int, int, int]] = []
            for r, n in enumerate(self.row_counts):
                span = L // n
                for k in range(n):
                    cells.append((r, k * span, 1, span))
            return cells, len(self.row_counts), L
        if self.col_counts:
            L = 1
            for n in self.col_counts:
                L = self._lcm(L, n)
            cells = []
            for c, n in enumerate(self.col_counts):
                span = L // n
                for k in range(n):
                    cells.append((k * span, c, span, 1))
            return cells, L, len(self.col_counts)
        cells = [(i // self.cols, i % self.cols, 1, 1)
                 for i in range(self.rows * self.cols)]
        return cells, self.rows, self.cols

    def _view_of(self, sp: "SubPlot"):
        try:
            (x0, x1), (y0, y1) = sp.canvas._plot.vb.viewRange()
            return (float(x0), float(x1), float(y0), float(y1))
        except (AttributeError, RuntimeError, ValueError):
            return None

    def _new_subplot(self) -> "SubPlot":
        sp = SubPlot()
        # 新格子沿用当前子图的样式与横轴：新开一格不该突然变回默认外观
        src = self.active
        sp.pstyle = replace(src.pstyle if src is not None else self.default_style)
        if src is not None:
            sp.x_sel = src.x_sel
        sp.canvas.apply_style(sp.pstyle)
        sp.activated.connect(self.set_active)
        sp.owner_area = self
        sp.changed.connect(self._on_sub_changed)
        sp.x_changed.connect(self._on_x_changed)
        sp.axes_dirty.connect(self._queue_align)
        sp.canvas.hovered.connect(self._on_hover)
        sp.canvas.range_changed.connect(self._on_canvas_range)
        sp.canvas.ab_dragged.connect(self._on_ab_dragged)
        sp.canvas.event_dragged.connect(self._on_event_dragged)
        sp.canvas.event_selected.connect(self._on_event_selected)
        sp.update_groups(self._groups)
        if self.event_marks and hasattr(sp.canvas, "set_events"):
            sp.canvas.set_events(self.event_marks)
        return sp

    def set_layout(self, rows: int, cols: int, confirm: bool = True) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        """等分网格。confirm 保留兼容：现在的多余子图只是收起，不删除。"""
        self.row_counts = None
        self.col_counts = None
        self.rows = max(1, min(MAX_ROWS, int(rows)))
        self.cols = max(1, min(MAX_COLS, int(cols)))
        self._apply_layout()

    def set_row_counts(self, counts: list[int]) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        """自定义每行的格数，如 [2, 3, 1]；行内等宽。"""
        vals = [max(1, min(MAX_COLS, int(c))) for c in counts if int(c) > 0][:MAX_ROWS]
        if not vals:
            return
        self.row_counts = vals
        self.col_counts = None
        self.rows, self.cols = len(vals), max(vals)
        self._apply_layout()

    def set_col_counts(self, counts: list[int]) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        """自定义每列的格数，如 [1, 2]；列内等高。"""
        vals = [max(1, min(MAX_ROWS, int(c))) for c in counts if int(c) > 0][:MAX_COLS]
        if not vals:
            return
        self.col_counts = vals
        self.row_counts = None
        self.rows, self.cols = max(vals), len(vals)
        self._apply_layout()

    def _apply_layout(self) -> None:
        cells, grows, gcols = self._layout_cells()
        n = len(cells)
        restored: list[SubPlot] = []

        # 少了：收起而不是删掉，恢复布局时原样放回
        if len(self.subplots) > n:
            extras = self.subplots[n:]
            for sp in extras:
                self.grid.removeWidget(sp)
                sp._parked_view = self._view_of(sp)
                sp.hide()
            self._parked = extras + self._parked
            self.subplots = self.subplots[:n]

        while len(self.subplots) < n:
            if self._parked:
                sp = self._parked.pop(0)
                restored.append(sp)
            else:
                sp = self._new_subplot()
            self.subplots.append(sp)
            sp.show()

        # 重排：先全部摘下来再按格子放（同一个 widget 不能同时在两个 cell）
        for sp in self.subplots:
            self.grid.removeWidget(sp)
        old_r, old_c = self._grid_dims
        for i in range(max(MAX_ROWS, grows, old_r)):
            self.grid.setRowStretch(i, 0)
        for i in range(max(MAX_COLS, gcols, old_c)):
            self.grid.setColumnStretch(i, 0)
        for idx, sp in enumerate(self.subplots):
            r, c, rs, cs = cells[idx]
            self.grid.addWidget(sp, r, c, rs, cs)
            # 只更新内部编号：人工命名的标题不能被重排布局冲掉
            sp.set_auto_name(idx + 1)
        for i in range(grows):
            self.grid.setRowStretch(i, 1)
        for i in range(gcols):
            self.grid.setColumnStretch(i, 1)
        self._grid_dims = (grows, gcols)
        self.cells = cells

        for sp in restored:
            sp.update_groups(self._groups)
            view = getattr(sp, "_parked_view", None)
            if view is not None:
                sp.canvas._plot.vb.setRange(
                    xRange=(view[0], view[1]), yRange=(view[2], view[3]), padding=0)

        keep = self.active if self.active in self.subplots else (
            self.subplots[0] if self.subplots else None)
        self.set_active(keep)
        self._sync_spins()
        self.sync_link_now()
        self._queue_align()     # 新的行列意味着新的列分组
        if self.filter_rules:
            self._push_filter()
        if self.ab_on:          # 新格子也要有线，且位置跟全区一致
            self._sync_ab_all()
        self.changed.emit()

    def swap_subplots(self, a: "SubPlot", b: "SubPlot") -> bool:
        """交换两格的位置（数据、横轴、样式、3D 状态全跟着走）。"""
        if a is b or a not in self.subplots or b not in self.subplots:
            return False
        i, j = self.subplots.index(a), self.subplots.index(b)
        self.subplots[i], self.subplots[j] = self.subplots[j], self.subplots[i]
        self._apply_layout()
        self.set_active(a)
        return True

    def _ask_layout_counts(self, by_row: bool) -> None:
        cur = self.row_counts if by_row else self.col_counts
        if cur:
            default = ",".join(str(v) for v in cur)
        else:
            default = ",".join(["1"] * (self.rows if by_row else self.cols))
        what = "每行" if by_row else "每列"
        text, ok = QInputDialog.getText(
            self, "自定义布局",
            f"{what}格数（逗号分隔，如 2,3,1）：", text=default)
        if not ok or not text.strip():
            return
        vals = [int(t) for t in re.split(r"[,，\s]+", text.strip()) if t.isdigit()]
        if not vals:
            return
        if by_row:
            self.set_row_counts(vals)
        else:
            self.set_col_counts(vals)

    # -- 纵轴取齐 ------------------------------------------------------
    def _queue_align(self) -> None:
        """稍后再算：勾选一条曲线会连着触发好几轮 refresh，没必要每轮都对齐。"""
        self._align_timer.start()

    def align_left_axes(self) -> None:
        """整片绘图区的子图共用一条左边距，纵轴落在同一条竖线上。"""
        if not self.subplots or self._align_busy:
            return
        self._align_busy = True
        try:
            need = max([sp.canvas.left_axis_need() for sp in self.subplots] + [0])
            if need <= 0:
                return
            need = max(26, min(200, need))
            for sp in self.subplots:
                ax = sp.canvas.left_axis()
                if ax.fixedWidth != need:
                    ax.setWidth(need)
        finally:
            self._align_busy = False

    def resizeEvent(self, ev) -> None:      # noqa: N802
        super().resizeEvent(ev)
        # 轴的长度变了 → 刻度条数变了 → 最宽的那条可能也变了
        self._queue_align()
        # 标记竖线宽随子图尺寸相对调整：等布局落定再刷（一次节流）
        if not getattr(self, "_vline_lw_pending", False):
            self._vline_lw_pending = True
            QTimer.singleShot(0, self._refresh_vlines_after_resize)

    def _refresh_vlines_after_resize(self) -> None:
        self._vline_lw_pending = False
        for sp in self.subplots:
            if hasattr(sp.canvas, "_refresh_vline_pens"):
                sp.canvas._refresh_vline_pens()

    def _sync_spins(self) -> None:
        for w, v in ((self.spin_rows, self.rows), (self.spin_cols, self.cols)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)

    def _on_layout_spin(self, _v: int) -> None:
        # 只重排一次：连点箭头时把中间值全部吞掉，等 130ms 手停下来再动布局。
        # 顺带解决了"点一下跳两格"——重建子图期间鼠标事件会被二次派发。
        self._layout_timer.start()

    def _apply_layout_from_spins(self) -> None:
        r, c = self.spin_rows.value(), self.spin_cols.value()
        if (r, c) != (self.rows, self.cols):
            self.set_layout(r, c)

    # -- 联动缩放（固定横轴同步）---------------------------------------
    def _on_canvas_range(self, canvas, axis: str, lo: float, hi: float) -> None:
        """只做横轴同步：纵向量纲各不相同，横纵一起对齐没有意义。"""
        if self._link_guard or axis != "x":
            return
        self._link_src = canvas
        # 源是"人正在拖"才算交互：程序性刷新（勾选曲线后的自动量程）
        # 不该把整排子图都切成低画质。
        self._link_user = canvas.is_busy()
        self._link_pending = (axis, lo, hi)
        if not self._link_timer.isActive():
            self._link_timer.start()

    def _link_targets(self, src) -> list[SubPlot]:
        """能跟着 src 一起缩放的子图：横轴与 src 是同一个量。"""
        label = getattr(src, "_xlabel", "")
        out: list[SubPlot] = []
        for sp in self.subplots:
            if sp.canvas is src:
                continue
            if sp.canvas._xlabel != label and (sp.x_sel != X_AUTO
                                               or sp.canvas.visible_keys()):
                continue
            out.append(sp)
        return out

    def _apply_link(self) -> None:
        """把源子图的范围广播给横轴相同的兄弟子图。"""
        pend, self._link_pending = self._link_pending, None
        if pend is None or self._link_guard:
            return
        _axis, lo, hi = pend
        if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
            return
        self._link_guard = True
        try:
            for sp in self._link_targets(self._link_src):
                vb = sp.canvas.getPlotItem().vb
                vb.setXRange(lo, hi, padding=0)
                # 被联动的格子也在"动"，一样走快速路径，否则它们仍按抗锯齿
                # 一帧一帧地画，联动反而比单格更卡。
                if self._link_user:
                    sp.canvas._mark_busy()
                    # 横轴一起缩放了，纵轴也得按新窗口重新取范围：
                    # 否则兄弟子图里峰值的尖顶会跑出画面（只剩一段平线）
                    sp.canvas._arm_yfit()
        finally:
            self._link_guard = False

    def sync_link_now(self) -> None:
        """按当前活动子图对齐其余子图（新开格子、切区时调用）。"""
        src = self.active
        if src is None or not src.canvas.visible_keys():
            src = next((sp for sp in self.subplots if sp.canvas.visible_keys()), None)
        if src is None:
            return
        (x0, x1), _y = src.canvas.getPlotItem().vb.viewRange()
        self._link_src = src.canvas
        self._link_pending = ("x", x0, x1)
        self._apply_link()

    def _interacting(self) -> bool:
        """有没有子图正在缩放/拖动（它们会自己恢复）。"""
        return any(sp.canvas.is_busy() for sp in self.subplots)

    def refresh_theme(self) -> None:
        """切主题：本区每个子图逐个重刷，工具条图标也按新前景色重画。"""
        for sp in self.subplots:
            sp.refresh_theme()
        _restyle_glyph_buttons(self, FG)
        self.update()

    def set_active(self, sp: SubPlot | None) -> None:
        if sp is not None and sp not in self.subplots:
            return
        moved = sp is not self.active
        # 数据源可能跟着换（同区里挂了多个文件）：筛选条件要按新数据源的列名
        # 重新解析，所以换数据源也算"变了"，即使点的是同一个格子。
        src_changed = self.data_source_of(sp) is not self.data_source_of(self.active)
        # 点同一个子图不该再来一遍：changed 会引发工作区树整棵重建，
        # 而"在已经活动的格子里点一下"是最频繁的鼠标动作。
        # 例外是高亮被收起之后（见 clear_active_highlight），这时要把它亮回来。
        if not moved and not src_changed and self._glow:
            return
        self.active = sp
        self._glow = True
        for s in self.subplots:
            s.set_active(s is sp)
        if src_changed:
            self.on_active_source_changed()
        if moved:
            self.changed.emit()

    def clear_active_highlight(self) -> None:
        """点绘图区以外的地方：只收起高亮，不丢"当前子图"这个目标。"""
        if not self._glow:
            return
        self._glow = False
        for s in self.subplots:
            s.set_active(False)

    # -- 数据 ----------------------------------------------------------
    def set_groups(self, groups: list[Group]) -> None:
        self._groups = groups
        # 换了数据：掩码要按新的列/行重算，版本号也变（签名失效，曲线重切）
        self._filter_ver += 1
        # v56：整区一套规则，换数据源不重算/不清空；源路径仍在
        masks = self._compute_filter_masks()
        for sp in self.subplots:
            sp.set_filter(masks, self._filter_ver)
            sp.update_groups(groups)
        if self._parked:
            alive = {s.key for g in groups for s in g.series}
            for sp in self._parked:
                sp.set_filter(masks, self._filter_ver)
                sp._groups = groups
                sp.visible &= alive
                sp.hidden_keys &= alive
        self._sync_filter_btn()
        self._sync_analysis_buttons()

    # -- 数据筛选（按数据源） ------------------------------------------
    def data_source_of(self, sp: SubPlot | None) -> Group | None:
        """子图的数据源：它画着的曲线里最"主要"的那一组（按文件顺序，不是按勾选顺序）。"""
        if sp is None:
            return None
        keys = set(sp.canvas.visible_keys()) or set(sp.visible)
        for g in self._groups:
            if any(s.key in keys for s in g.series):
                return g
        return self._groups[0] if self._groups else None

    def filter_source(self) -> Group | None:
        """当前子图的数据源（筛选对话框的默认依据源）。"""
        return self.data_source_of(self.active) if self.active is not None \
            else (self._groups[0] if self._groups else None)

    def filter_columns(self) -> list[str]:
        """当前子图数据源的列名（筛选/真值对话框的候选）。"""
        g = self.filter_source()
        if g is not None:
            return [n for n in g.header if n]
        cols: list[str] = []
        for g in self._groups:
            for n in g.header:
                if n and n not in cols:
                    cols.append(n)
        return cols

    @staticmethod
    def _x_col_for(g: Group, sel: str) -> tuple[int | None, bool]:
        """把横轴选择落到某组：返回 (列下标/None, 是否有这一列)。"""
        if sel == X_INDEX:
            return None, True
        if sel in ("", X_AUTO):
            return g.x_idx, True
        for i, n in g.x_any:
            if n == sel:
                return i, True
        return None, False

    def _compute_filter_masks(self) -> dict[str, np.ndarray]:
        """整区筛选：源数据规则 → 横轴区间 → 各源按自己的横轴取值裁剪。

        没有当前横轴列的数据源跳过（全 True），不参与筛选。
        """
        masks = {g.uid: np.ones(g.rows, dtype=bool) for g in self._groups}
        if not self.filter_rules or not self._filter_source_path:
            self._masks = masks
            return masks
        src = next((g for g in self._groups
                    if os.path.abspath(g.path) == self._filter_source_path), None)
        if src is None:
            self._masks = masks
            return masks
        # 1) 在源数据上算条件命中行；列不存在/非数值的规则跳过
        hit = np.ones(src.rows, dtype=bool)
        used = 0
        for r in self.filter_rules:
            idx = next((i for i, n in enumerate(src.header) if n == r.col), None)
            if idx is None or src.num[idx] is None:
                continue
            hit &= r.apply(src.num[idx])
            used += 1
        if not used:
            self._masks = masks
            return masks
        sel = self._filter_x_sel
        xi, ok = self._x_col_for(src, sel)
        if not ok:
            self._masks = masks
            return masks
        xs, kind, _ = src.x_arr(xi)
        hit &= np.isfinite(xs)
        idx = np.flatnonzero(hit)
        if idx.size == 0:
            masks = {g.uid: np.zeros(g.rows, dtype=bool) for g in self._groups}
            self._masks = masks
            return masks
        # 2) 命中行 → 连续 x 区间
        splits = np.where(np.diff(idx) > 1)[0]
        starts = np.r_[0, splits + 1]
        ends = np.r_[splits, idx.size - 1]
        intervals: list[tuple[float, float]] = []
        for a, b in zip(starts, ends):
            seg = xs[idx[a:b + 1]]
            lo, hi = float(np.nanmin(seg)), float(np.nanmax(seg))
            if np.isfinite(lo) and np.isfinite(hi):
                intervals.append((min(lo, hi), max(lo, hi)))
        intervals.sort()
        merged: list[tuple[float, float]] = []
        for lo, hi in intervals:
            if merged and lo <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))
        if len(merged) > 2000:          # 极端碎片化：退化成整体范围，避免卡死
            merged = [(min(lo for lo, _ in merged), max(hi for _, hi in merged))]
        # 3) 每个数据源按自己的横轴裁
        for g in self._groups:
            gxi, has = self._x_col_for(g, sel)
            if not has:
                continue                    # 没有当前横轴列：跳过该源
            gx, gkind, _ = g.x_arr(gxi)
            if gkind != kind:
                continue                    # 横轴类型不一致：跳过
            m = np.zeros(g.rows, dtype=bool)
            finite = np.isfinite(gx)
            if merged:
                m = finite & ((gx >= merged[0][0]) & (gx <= merged[0][1]))
                for lo, hi in merged[1:]:
                    m |= finite & (gx >= lo) & (gx <= hi)
            masks[g.uid] = m
        self._masks = masks
        return masks

    def _push_filter(self, masks: dict[str, np.ndarray] | None = None) -> None:
        masks = masks if masks is not None else self._compute_filter_masks()
        for sp in self.subplots:
            sp.set_filter(masks, self._filter_ver)
            sp.refresh()

    def _open_filter_dialog(self) -> None:
        g = self.filter_source()
        if self._filter_source_path:
            hit = next((gr for gr in self._groups
                        if os.path.abspath(gr.path) == self._filter_source_path), None)
            if hit is not None:
                g = hit
        cols = [n for n in g.header if n] if g is not None else self.filter_columns()
        if not cols:
            self._notify("还没有可筛选的数据列，先载入数据")
            return
        sources = [(gr.uid, gr.tag, [n for n in gr.header if n])
                   for gr in self._groups]
        src_uid = g.uid if g is not None else (
            sources[0][0] if sources else "")
        dlg = FilterDialog(cols, list(self.filter_rules), self,
                           source_name=g.tag if g is not None else "",
                           sources=sources, source_uid=src_uid)
        if dlg.exec() != QDialog.Accepted:
            return
        src = next((gr for gr in self._groups if gr.uid == dlg.selected_uid()), g)
        self.apply_filter_rules(dlg.rules(), source=src)

    def apply_filter_rules(self, rules: list[FilterRule],
                           source: Group | None = None) -> None:
        """整区一套规则：规则在 source 上算，转成横轴区间作用于所有数据源。"""
        win = self.window()
        if hasattr(win, "_record_undo") and (rules or self.filter_rules):
            win._record_undo()
        rules = _dedupe_rules([r for r in rules if r.col])
        src = source or self.filter_source()
        self.filter_rules = rules
        self._filter_source_path = os.path.abspath(src.path) if src is not None else ""
        sp = self.active or (self.subplots[0] if self.subplots else None)
        if sp is not None and sp._in_3d and sp._3d_cols:
            # 3D 页：横轴条件按 3D 的 X 列算，再按行掩码裁三维点
            self._filter_x_sel = sp._3d_cols[0]
        else:
            self._filter_x_sel = sp.x_sel if sp is not None else X_AUTO
        self._filter_ver += 1
        masks = self._compute_filter_masks()
        self._push_filter(masks)
        self._sync_filter_btn()
        if src is not None and rules:
            kept = int(masks.get(src.uid, np.array([], dtype=bool)).sum())
            self._notify(f"跨数据源筛选（依据 {src.tag}）：{len(rules)} 个条件，"
                         f"{src.tag} 命中 {kept}/{src.rows} 行；"
                         "其他数据源按横轴区间同步裁剪")
        elif src is not None:
            self._notify("已清除筛选")
        self.changed.emit()

    def on_active_source_changed(self) -> None:
        """换活动子图/数据源：筛选是整区一套，不跟着换，只刷新按钮和 AB。"""
        self._sync_filter_btn()
        self._ab_update()

    def _sync_filter_btn(self) -> None:
        src = next((g for g in self._groups
                    if os.path.abspath(g.path) == self._filter_source_path), None)
        n = len(self.filter_rules)
        tip = ("整区跨数据源筛选：规则在“筛选依据数据源”上计算，转成横轴区间后"
               "作用于本区所有数据源；没有该横轴列的数据源跳过。")
        if n:
            tip = f"已设 {n} 个筛选条件\n" + tip
            tip += "\n依据数据源：" + (src.tag if src is not None else "—")
            tip += f"\n横轴：{self._filter_x_sel or '自动时间列'}"
            tip += "\n条件：\n" + "\n".join("· " + r.describe() for r in self.filter_rules)
        self.btn_filter.setToolTip(tip)

    # -- AB 区间分析 ----------------------------------------------------
    def set_ab_mode(self, mode: str) -> None:
        """切换游标：off 无 / two 双线 A-B。

        单线 A 已取消；旧工程里存的 "one" 按 A-B 打开（A/B 位置原样保留）。
        """
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        mode = "two" if mode in ("one", "two") else "off"
        if mode == self.ab_mode:
            return
        was = self.ab_mode
        self.ab_mode = mode
        self.ab_on = mode != "off"
        self._sync_ab_button()
        if mode != "off":
            if was == "off":
                # 非时间横轴上重开 A-B 别拿该轴的值去重设：A/B 是时间窗口，
                # 按 Mach/Roll 的视野重算会落到时间列之外，统计整块变空。
                sp = self.active or (self.subplots[0] if self.subplots else None)
                keep = (sp is not None and not sp.canvas._ab_is_time_axis()
                        and np.isfinite(self.ab_a) and np.isfinite(self.ab_b))
                if not keep:
                    self.ab_a, self.ab_b = self._default_ab()
            self._sync_ab_all()
            self._emit_ab_stats()
            self._notify("双线 A-B：区间统计（拖动任一格的竖线，其它子图跟着走）")
        else:
            for sp in self.subplots:
                sp.canvas.hide_ab()
                sp.set_ab3d(None, None)
            self.ab_stats.emit(None)
            self._notify("已关闭游标")

    def set_ab_enabled(self, on: bool) -> None:
        """兼容旧调用：开=双线模式，关=无游标。"""
        self.set_ab_mode("two" if on else "off")

    # -- 时间点标记 -----------------------------------------------------
    def _sync_events_all(self) -> None:
        """把全区时间点竖线下发到每一格（2D 画布）。

        用于增/删/改名/改色/工程加载等需要重建 item 的场合。
        拖动定位走 _sync_event_pos（只 setPos，不重建），否则 grab 会断。
        """
        for sp in self.subplots:
            if hasattr(sp.canvas, "set_events"):
                sp.canvas._event_sync = True
                try:
                    sp.canvas.set_events(self.event_marks)
                    # 保留选中态：重建后选中索引仍有效
                    sp.canvas._selected_event = getattr(sp.canvas, "_selected_event", None)
                finally:
                    sp.canvas._event_sync = False

    def _sync_event_pos(self, index: int, x: float) -> None:
        """拖动中只把某条时间点竖线的位置广播到各格，不重建 item。"""
        for sp in self.subplots:
            canvas = sp.canvas
            if hasattr(canvas, "_move_event_line"):
                canvas._move_event_line(index, x)
            if hasattr(sp, "move_event_3d"):
                # 3D 子图没有竖线，但也把时间点时刻同步过去（若实现了的话）
                try:
                    sp.move_event_3d(index, x)
                except Exception:
                    pass

    def _on_event_dragged(self, canvas, index: int, x: float) -> None:
        """某一格的时间点竖线被拖动：更新数据并广播位置给所有格。"""
        if not (0 <= index < len(self.event_marks)) or not np.isfinite(x):
            return
        x = float(self._snap_event_x(x))
        self.event_marks[index]["x"] = x
        self._sync_event_pos(index, x)
        self.changed.emit()

    def _on_event_selected(self, canvas, index: int) -> None:
        """点中某格的时间点竖线：把选中索引同步到所有格（供方向键微调）。"""
        for sp in self.subplots:
            if hasattr(sp.canvas, "_selected_event"):
                sp.canvas._selected_event = index

    def _snap_event_x(self, x: float) -> float:
        """拖动/微调时吸附到最近的数据点，没有候选就保留原值。"""
        xs = self._ab_snap_candidates()
        if xs.size == 0:
            return float(x)
        i = int(np.searchsorted(xs, x))
        i = min(max(i, 0), xs.size - 1)
        if i > 0 and abs(xs[i - 1] - x) < abs(xs[i] - x):
            i -= 1
        return float(xs[i])

    def move_event_key(self, direction: int, index: int) -> bool:
        """左右方向键：把时间点移到相邻真实数据点。返回是否移动成功。"""
        if not (0 <= index < len(self.event_marks)):
            return False
        xs = self._ab_snap_candidates()
        if xs.size == 0:
            return False
        cur = float(self.event_marks[index].get("x", 0.0))
        i = int(np.searchsorted(xs, cur))
        i = min(max(i, 0), xs.size - 1)
        if i > 0 and abs(xs[i - 1] - cur) < abs(xs[i] - cur):
            i -= 1
        ni = max(0, min(xs.size - 1, i + (1 if direction > 0 else -1)))
        if ni == i:
            return False
        self.event_marks[index]["x"] = float(xs[ni])
        self._sync_events_all()
        self.changed.emit()
        return True

    def add_event(self, name: str, x: float, color: str = "",
                  readings: bool = True, simple: bool = False) -> None:
        """加一个时间点。名字可以留空（竖线旁就不写名字）。

        `readings` 控制是否在竖线旁列各曲线读数；`simple` 控制是否不画竖线、
        顶部名字块与轴下时刻块，只在交点旁留一个读数框。
        """
        name = (name or "").strip()
        try:
            x = float(x)
        except (TypeError, ValueError):
            return
        if not np.isfinite(x):
            return
        # 同名（且非空）原地更新（保留位置）：重新打点不该让时间点在下拉里跳到末尾
        if name:
            for e in self.event_marks:
                if e.get("name") == name:
                    e["x"] = x
                    if color:
                        e["color"] = str(color)
                    e["readings"] = bool(readings)
                    e["simple"] = bool(simple)
                    self._sync_events_all()
                    self.changed.emit()
                    return
        self.event_marks.append({"name": name, "x": x,
                                 "color": str(color) or EVENT_COLOR,
                                 "readings": bool(readings),
                                 "simple": bool(simple)})
        self._sync_events_all()
        self.changed.emit()

    def delete_event(self, index: int) -> None:
        if 0 <= index < len(self.event_marks):
            del self.event_marks[index]
            self._sync_events_all()
            self.changed.emit()

    def rename_event(self, index: int, name: str) -> None:
        """改名；允许空名（竖线旁不显示名字，读数照旧）。"""
        name = (name or "").strip()
        if 0 <= index < len(self.event_marks):
            self.event_marks[index]["name"] = name
            self._sync_events_all()
            self.changed.emit()

    def set_event_flag(self, index: int, key: str, on: bool) -> None:
        """切换某条时间点的显示开关（readings / simple）。"""
        if 0 <= index < len(self.event_marks) and key in ("readings", "simple"):
            self.event_marks[index][key] = bool(on)
            self._sync_events_all()
            self.changed.emit()

    # -- 时间点定位：按筛选规则取第一个满足条件的采样点 -------------------
    def event_source(self) -> tuple[list[str], Group | None]:
        """时间点定位用的数据源：优先活动子图的数据，退回本区第一组。"""
        sp = self.active if self.active in self.subplots else (
            self.subplots[0] if self.subplots else None)
        g = None
        if sp is not None and getattr(sp, "_groups", None):
            g = sp._groups[0]
        if g is None and self._groups:
            g = self._groups[0]
        if g is None:
            return [], None
        cols = [n for i, n in enumerate(g.header)
                if i < len(g.num) and g.num[i] is not None]
        return cols, g

    def first_x_where(self, col: str, op: str, v1: float, v2: float,
                      g: Group | None = None) -> float | None:
        """第一个满足条件的采样点的横轴值（用活动子图的横轴）。

        条件语义与「筛选数据」完全一致：同一套运算符（等于/大于/介于…），
        NaN 行一律不算命中。
        """
        if g is None:
            _cols, g = self.event_source()
        if g is None or col not in g.header:
            return None
        idx = g.header.index(col)
        if idx >= len(g.num) or g.num[idx] is None:
            return None
        hit = FilterRule(col, op, float(v1), float(v2)).apply(g.num[idx])
        rows = np.flatnonzero(hit)
        if rows.size == 0:
            return None
        sp = self.active if self.active in self.subplots else (
            self.subplots[0] if self.subplots else None)
        xi = resolve_x(g, sp.x_sel if sp is not None else X_AUTO)
        xs, _kind, _label = g.x_arr(xi)
        for r in rows:
            if int(r) < xs.size:
                x = float(xs[int(r)])
                if np.isfinite(x):
                    return x
        return None

    def goto_event(self, index: int) -> None:
        """把各格视野移到该时刻（保持当前横轴跨度）。"""
        if not (0 <= index < len(self.event_marks)):
            return
        x = float(self.event_marks[index].get("x", 0.0))
        if not np.isfinite(x):
            return
        for sp in self.subplots:
            vb = sp.canvas.getPlotItem().vb
            (x0, x1), _yr = vb.viewRange()
            span = abs(x1 - x0) if np.isfinite(x0) and np.isfinite(x1) else 0.0
            if span < 1e-12:
                span = max(abs(x), 1.0) * 0.2
            pad = span * 0.06
            vb.setXRange(x - span / 2 - pad, x + span / 2 + pad, padding=0)
            sp.canvas._arm_yfit()

    def _add_event_here(self) -> None:
        """在当前 A 游标处打点；没开游标就用活动格的视野中心。"""
        if self.ab_on and np.isfinite(self.ab_a):
            x = float(self.ab_a)
        elif self.active is not None:
            (x0, x1), _yr = self.active.canvas.getPlotItem().vb.viewRange()
            x = (float(x0) + float(x1)) / 2.0
        else:
            x = 0.0
        dlg = AddEventDialog(self, x, self.window())
        if dlg.exec() == QDialog.Accepted:
            self.add_event(dlg.event_name(), dlg.x_value,
                           readings=dlg.readings_on(), simple=dlg.simple_on())

    def _fill_event_menu(self, menu: QMenu) -> None:
        """时间点下拉：保留前 4 项（添加/管理/清空/分隔），其后填各时间点。"""
        while len(menu.actions()) > 4:
            menu.removeAction(menu.actions()[-1])
        for i, ev in enumerate(self.event_marks):
            # 空名字的时间点在下拉里用序号顶替，否则会出现一条看不见的空白项
            label = str(ev.get("name") or "").strip() or f"时间点 {i + 1}"
            menu.addAction(label,
                           lambda _=False, k=i: self.goto_event(k))

    def clear_all_events(self, confirm: bool = True) -> None:
        """清空本区所有时间点（清空前问一句；撤销栈里能回退）。"""
        n = len(self.event_marks)
        if not n:
            self._notify("当前没有时间点")
            return
        if confirm:
            ans = QMessageBox.question(
                self.window(), "清空时间点",
                f"删除全部 {n} 个时间点？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        self.event_marks = []
        self._sync_events_all()
        self.changed.emit()
        self._notify(f"已清空 {n} 个时间点")

    def _manage_events(self) -> None:
        dlg = EventDialog(self, self.window())
        dlg.exec()

    def _fill_bm_menu(self, menu: QMenu) -> None:
        # 清掉旧的动态项（保留前 3 项和分隔符）
        while len(menu.actions()) > 3:
            menu.removeAction(menu.actions()[-1])
        for i, bm in enumerate(self.ab_bookmarks):
            # 下拉只放名字：起止/时长在管理窗里看，菜单窄、放长了会被截掉
            menu.addAction(str(bm.get("name", "")),
                           lambda _=False, k=i: self.goto_ab_bookmark(k))

    def save_ab_bookmark(self, name: str) -> None:
        name = (name or "").strip()
        if not name:
            return
        self.ab_bookmarks = [b for b in self.ab_bookmarks if b.get("name") != name]
        self.ab_bookmarks.append({"name": name, "a": float(min(self.ab_a, self.ab_b)),
                                  "b": float(max(self.ab_a, self.ab_b))})
        self.changed.emit()
        self._notify(f"已保存区间书签：{name}")

    def apply_ab_bookmark(self, index: int) -> None:
        if not (0 <= index < len(self.ab_bookmarks)):
            return
        bm = self.ab_bookmarks[index]
        self.set_ab_mode("two")
        self.set_ab(float(bm["a"]), float(bm["b"]))
        self._notify(f"已切换到书签：{bm['name']}")

    def zoom_to_ab(self) -> None:
        """把各子图视野收到 A-B 区间；非时间横轴按对应数据点算。

        只挪游标数字的话，切书签在图上看不出变化——这一跳才是"切换"的体感。
        """
        lo, hi = min(self.ab_a, self.ab_b), max(self.ab_a, self.ab_b)
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return
        for sp in self.subplots:
            if sp.canvas._ab_is_time_axis():
                a, b = lo, hi
            else:
                xs = [p[0] for p in self._ab_point_marks(sp) if np.isfinite(p[0])]
                if not xs:
                    continue
                a, b = min(xs), max(xs)
            span = abs(b - a)
            pad = span * 0.04 if span > 1e-12 else max(abs(a), 1.0) * 0.01
            sp.canvas.getPlotItem().vb.setXRange(a - pad, b + pad, padding=0)
            sp.canvas._arm_yfit()

    def goto_ab_bookmark(self, index: int) -> None:
        """应用书签并把视野一起带过去（菜单/管理窗/快捷键都走这里）。"""
        if not (0 <= index < len(self.ab_bookmarks)):
            return
        self.apply_ab_bookmark(index)
        self.zoom_to_ab()

    def delete_ab_bookmark(self, index: int) -> None:
        if 0 <= index < len(self.ab_bookmarks):
            del self.ab_bookmarks[index]
            self.changed.emit()

    def _save_ab_bookmark(self) -> None:
        if not self.ab_on or self.ab_mode != "two":
            self._notify("先打开 A-B 双游标，再保存区间书签")
            return
        name, ok = QInputDialog.getText(self, "保存区间书签", "名称：",
                                        text=f"区间 {len(self.ab_bookmarks) + 1}")
        if ok:
            self.save_ab_bookmark(name)

    def _manage_ab_bookmarks(self) -> None:
        dlg = BookmarkDialog(self, self)
        dlg.exec()

    def _toggle_ab_mode(self, key: str) -> None:
        """A-B 是开关：再点一次当前档就回到"无游标"。"""
        self.set_ab_mode("off" if self.ab_mode == key else key)

    def _sync_ab_button(self) -> None:
        """A-B 按钮：只点亮当前模式；无游标时不亮。"""
        for key, btn in getattr(self, "_ab_btns", {}).items():
            btn.setChecked(key == self.ab_mode)

    def _default_ab(self, sp=None) -> tuple[float, float]:
        """按某格当前显示范围定 A/B（20% / 80%）；没视野就退到数据范围。"""
        sp = sp or self.active or (self.subplots[0] if self.subplots else None)
        lo = hi = None
        if sp is not None:
            (x0, x1), _ = sp.canvas.getPlotItem().vb.viewRange()
            if np.isfinite(x0) and np.isfinite(x1) and x1 > x0:
                lo, hi = float(x0), float(x1)
            else:
                rs = [r for k, r in sp.canvas._xrange.items()
                      if (it := sp.canvas._curves.get(k)) is not None and it.isVisible()]
                if rs:
                    lo, hi = min(r[0] for r in rs), max(r[1] for r in rs)
        if lo is None or hi is None or hi <= lo:
            lo, hi = 0.0, 1.0
        span = hi - lo
        return lo + span * 0.2, lo + span * 0.8

    def _sync_ab_all(self) -> None:
        if self._ab_sync:
            return
        self._ab_sync = True
        try:
            for sp in self.subplots:
                if self.ab_on:
                    # 非时间横轴的格子要用"对应数据点"，先算好再定位
                    sp.canvas.set_ab_points(self._ab_point_marks(sp))
                    sp.canvas.set_ab_pos(self.ab_a, self.ab_b)
                    sp.set_ab3d(self.ab_a, self.ab_b)
                else:
                    sp.canvas.hide_ab()
                    sp.set_ab3d(None, None)
        finally:
            self._ab_sync = False

    def _ab_point_marks(self, sp) -> list[tuple[float, float, str]]:
        """A/B 时刻对应的数据点在每一格里的坐标（只在非时间横轴用）。"""
        out: list[tuple[float, float, str]] = []
        for key in sp.canvas.visible_keys():
            g = self._group_of_key(key)
            if g is None:
                continue
            s = next((x for x in g.series if x.key == key), None)
            if s is None:
                continue
            tarr = group_time_arr(g)[0]
            xi = resolve_x(g, sp._eff_xsel(s))
            xarr = g.x_arr(xi)[0]
            # 只认"真的会画出来"的行：筛选掉的和 NaN 行不标点
            ok = np.isfinite(tarr) & np.isfinite(s.y) & np.isfinite(xarr)
            fm = self._masks.get(g.uid)
            if fm is not None and fm.size == ok.size:
                ok &= fm
            idx = np.flatnonzero(ok)
            if not idx.size:
                continue
            tvalid = tarr[idx]
            for val, color in ((self.ab_a, AB_A),
                               (self.ab_b, AB_B)):
                if not np.isfinite(val):
                    continue
                j = int(np.searchsorted(tvalid, val))
                j = min(max(j, 0), tvalid.size - 1)
                if j > 0 and abs(tvalid[j - 1] - val) < abs(tvalid[j] - val):
                    j -= 1
                row = int(idx[j])
                out.append((float(xarr[row]), float(s.y[row]), color))
        return out

    def _ab_snap_candidates(self) -> np.ndarray:
        """当前区可见曲线实际的横轴取值（时间轴用时间；非时间轴用时间列）。"""
        sp = self.active
        if sp is None or not sp.canvas.visible_keys():
            sp = next((q for q in self.subplots if q.canvas.visible_keys()), None)
        if sp is None:
            return np.empty(0)
        keys = tuple(sorted(sp.canvas.visible_keys()))
        key = (id(sp), sp.x_sel, self._filter_ver, keys)
        if (key == getattr(self, "_ab_snap_key", None)
                and getattr(self, "_ab_snap_xs", None) is not None):
            return self._ab_snap_xs
        vals: list[np.ndarray] = []
        time_axis = sp.canvas._ab_is_time_axis()
        for k in keys:
            g = self._group_of_key(k)
            if g is None:
                continue
            s = next((x for x in g.series if x.key == k), None)
            if s is None or s.y is None:
                continue
            if time_axis:
                xi = resolve_x(g, sp._eff_xsel(s))
                xv = g.x_arr(xi)[0]
            else:
                xv = group_time_arr(g)[0]
            m = np.isfinite(s.y) & np.isfinite(xv)
            fm = self._masks.get(g.uid)
            if fm is not None and fm.size == m.size:
                m &= fm
            if m.any():
                vals.append(np.asarray(xv[m], dtype=float))
        if not vals:
            arr = np.empty(0)
        else:
            arr = np.unique(np.concatenate(vals))
            arr = arr[np.isfinite(arr)]
        self._ab_snap_key = key
        self._ab_snap_xs = arr
        return arr

    def _snap_ab_drag(self, which: str, x: float) -> float:
        """拖动时吸附到相邻数据点；没有候选或越界就保留原值。"""
        xs = self._ab_snap_candidates()
        if xs.size == 0:
            return float(x)
        if which == "a":
            allowed = xs[xs < self.ab_b]
        else:
            allowed = xs[xs > self.ab_a]
        if allowed.size == 0:
            return float(x)
        i = int(np.searchsorted(allowed, x))
        if i <= 0:
            return float(allowed[0])
        if i >= allowed.size:
            return float(allowed[-1])
        left, right = allowed[i - 1], allowed[i]
        return float(left if abs(x - left) <= abs(right - x) else right)

    def move_ab_key(self, direction: int, which: str = "a") -> None:
        """左右方向键：把 A/B 移到相邻的真实数据点。"""
        if not self.ab_on:
            return
        xs = self._ab_snap_candidates()
        if xs.size == 0:
            return
        cur = self.ab_a if which == "a" else self.ab_b
        i = int(np.searchsorted(xs, cur))
        i = min(max(i, 0), xs.size - 1)
        if i > 0 and abs(xs[i - 1] - cur) < abs(xs[i] - cur):
            i -= 1
        i = max(0, min(xs.size - 1, i + (1 if direction > 0 else -1)))
        nv = float(xs[i])
        if which == "a":
            if nv >= self.ab_b:
                return
            self.ab_a = nv
        else:
            if nv <= self.ab_a:
                return
            self.ab_b = nv
        self._sync_ab_all()
        self._ab_timer.start()
        self.changed.emit()

    def _on_ab_dragged(self, _canvas, which: str, x: float) -> None:
        """某一格的竖线被拖动：更新值，再把位置广播给所有格。"""
        if self._ab_sync or not self.ab_on or not np.isfinite(x):
            return
        eps = max(1e-9, abs(self.ab_b - self.ab_a) * 1e-6)
        x = self._snap_ab_drag(which, float(x))
        if which == "a":
            self.ab_a = min(float(x), self.ab_b - eps)
        else:
            self.ab_b = max(float(x), self.ab_a + eps)
        self._sync_ab_all()
        self._ab_timer.start()      # 拖动中每帧都算统计太费，手停 160ms 再算

    def set_ab(self, a: float, b: float) -> None:
        """程序性设定区间（测试与"按当前视野重设"都走这里）。"""
        self.ab_a, self.ab_b = float(min(a, b)), float(max(a, b))
        if self.ab_on:
            self._sync_ab_all()
            self._emit_ab_stats()

    def _ab_rows(self) -> list[dict]:
        """统计每一格每条曲线在 [A, B] 内的指标（一个曲线一行）。"""
        lo = min(self.ab_a, self.ab_b)
        hi = max(self.ab_a, self.ab_b)
        rows: list[dict] = []
        for sp in self.subplots:
            kind, _xlabel = sp.x_axis_meta()
            for key in sp.canvas.visible_keys():
                g = self._group_of_key(key)
                if g is None:
                    continue
                s = next((x for x in g.series if x.key == key), None)
                if s is None:
                    continue
                gxi = resolve_x(g, sp._eff_xsel(s))
                x_all, xkind, _ = g.x_arr(gxi)
                col = g.num[s.idx]
                if col is None:
                    continue
                # AB 是"时间区间"：横轴不是时间的格子（经度/Roll…）要按文件
                # 自己的时间列选行，否则拿 Roll 的 -40~40 去套 800~1600 只会空
                time_axis = (xkind == "time"
                             or (xkind == "value" and _timeish(sp.canvas._xlabel)))
                if time_axis:
                    tsel = x_all
                else:
                    tsel = group_time_arr(g)[0]
                m = np.isfinite(col) & np.isfinite(tsel)
                if time_axis:
                    m &= np.isfinite(x_all)
                fm = self._masks.get(g.uid)
                if fm is not None and fm.size == col.size:
                    m &= fm
                m &= (tsel >= lo) & (tsel <= hi)
                if not m.any():
                    continue
                y = col[m]
                t_win = tsel[m]
                # 时间列可能有回绕/乱序：排序后再算间隔与积分，否则会出现负步长
                order = None
                if t_win.size > 2 and not bool(np.all(np.diff(t_win) >= 0)):
                    order = np.argsort(t_win)
                    t_win = t_win[order]
                    y = y[order]
                n = int(y.size)
                dx = np.diff(t_win) if n > 1 else np.empty(0)
                # 峰值点/谷值点：取到极值的那一行的横轴值（时间轴就是时刻，
                # 数值轴就是该轴上的值），跟着坐标系类型一起格式化
                if time_axis:
                    x_win = t_win
                else:
                    x_win = (x_all[m] if x_all.size == m.size
                             else np.arange(n, dtype=float))
                    if order is not None:
                        x_win = x_win[order]
                imax = int(np.argmax(y))
                imin = int(np.argmin(y))
                # 梯形积分自己算，不依赖 np.trapz（NumPy 2 已改名 trapezoid）
                integ = float(np.sum(dx * (y[1:] + y[:-1]) / 2.0)) if n > 1 else 0.0
                # 主频：去线性趋势后取谱峰（直流不算，否则永远是 0）
                fdom = None
                if n >= 8 and dx.size:
                    dtm = float(np.median(dx))
                    if np.isfinite(dtm) and dtm > 0:
                        seg = y - np.polyval(np.polyfit(t_win, y, 1), t_win)
                        spec = np.abs(np.fft.rfft(seg))
                        freqs = np.fft.rfftfreq(n, d=dtm)
                        if freqs.size > 1:
                            fdom = float(freqs[1 + int(np.argmax(spec[1:]))])
                extra = cvstats.summarize(t_win, y)
                name, tag = sp.canvas._meta.get(key, (key, ""))
                rows.append({
                    "sub": sp.display_name(),
                    "name": f"{tag}/{name}" if tag else name,
                    "xkind": kind,
                    "bj": _is_bj_time_col(sp.canvas._xlabel),
                    "date_only": bool(getattr(sp.canvas, "_x_date_only", False)),
                    # 时间和间隔用**游标位置**（图上写的就是这两个数），
                    # 数值仍取最近采样点——两边必须能对上
                    "t0": float(self.ab_a), "t1": float(self.ab_b),
                    "span": float(abs(self.ab_b - self.ab_a)), "n": n,
                    "y0": float(y[0]), "y1": float(y[-1]),
                    "delta": extra["delta"],
                    "dt": float(dx.mean()) if dx.size else 0.0,
                    "vmax": float(y.max()), "vmin": float(y.min()),
                    "vmax_x": float(x_win[imax]), "vmin_x": float(x_win[imin]),
                    "mean": float(y.mean()),
                    "median": extra["median"], "p2p": extra["p2p"],
                    "slope": extra["slope"],
                    "std": float(y.std(ddof=1)) if n > 1 else 0.0,
                    "rmse": self._rmse_for(g, key, m, order, y),
                    "fdom": fdom,
                    "integ": integ,
                })
        return rows

    def ab_curve_list(self) -> list[tuple[str, str]]:
        """当前区"有画出来"的曲线：(key, 显示名)，供真值对话框用。"""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for sp in self.subplots:
            for key in sp.canvas.visible_keys():
                if key in seen:
                    continue
                seen.add(key)
                name, tag = sp.canvas._meta.get(key, (key, ""))
                out.append((key, f"{tag}/{name}" if tag else name))
        return out

    def _group_of_key(self, key: str):
        for g in self._groups:
            if any(s.key == key for s in g.series):
                return g
        return None

    def _rmse_for(self, g: Group, key: str, mask: np.ndarray,
                  order: np.ndarray | None, y: np.ndarray) -> float | None:
        """均方根误差：需要**这条曲线自己的**真值（常量，或同文件某一列）。"""
        mode, val = self.truth_modes.get(key, ("none", None))
        if mode == "const":
            ref = np.full(y.size, float(val))
        elif mode == "col":
            ci = next((i for i, n in enumerate(g.header) if n == val), None)
            if ci is None or g.num[ci] is None:
                return None
            ref = g.num[ci][mask]
            if order is not None:
                ref = ref[order]
        else:
            return None
        ok = np.isfinite(ref)
        if not ok.any() or ok.size != y.size:
            return None
        return float(np.sqrt(np.mean((y[ok] - ref[ok]) ** 2)))

    def _emit_ab_stats(self) -> None:
        """把统计行发给主窗口底栏。"""
        if self.ab_mode != "two":
            # 只有 A-B 有区间统计：无游标时收起底栏
            self.ab_stats.emit(None)
            return
        self.ab_stats.emit(self._ab_rows() if self.ab_on else [])

    def _ab_update(self) -> None:
        """曲线/筛选/横轴变了：AB 标记与统计都要跟着重算（关着就什么都不做）。"""
        if self.ab_on:
            self._sync_ab_all()
            self._emit_ab_stats()

    def _on_x_changed(self, sp=None) -> None:
        """某格换了横轴：只在**新横轴也是时间**时重设 A/B。"""
        if not self.ab_on:
            return
        sp = sp or self.active or (self.subplots[0] if self.subplots else None)
        if sp is not None and sp.canvas._ab_is_time_axis():
            self.ab_a, self.ab_b = self._default_ab(sp)
        self._sync_ab_all()
        self._emit_ab_stats()

    def rescale_ab(self) -> None:
        """数据源的统一横轴变了（组级换轴）：新横轴是时间时才重设 A/B。"""
        sp = self.active or (self.subplots[0] if self.subplots else None)
        if self.ab_on and sp is not None and not sp.canvas._ab_is_time_axis():
            return
        self._on_x_changed(sp)

    # -- 单边谱 --------------------------------------------------------
    def is_spectrum_area(self) -> bool:
        """本绘图区是不是"频谱"区（里面的曲线都是谱线）。"""
        if not self._groups:
            return False
        return all(g.kind == "spectrum" for g in self._groups)

    def _ask_spectrum(self) -> None:
        sp = self.active or next(
            (s for s in self.subplots if s.canvas.visible_keys()), None)
        if sp is None or not sp.canvas.visible_keys():
            self._notify("当前子图没有曲线，无法做频谱")
            return
        dlg = SpectrumDialog(SpectrumOptions(), self)
        if dlg.exec() == QDialog.Accepted:
            self.make_spectrum(dlg.options())

    def make_spectrum(self, options: SpectrumOptions | None = None) -> None:
        """对当前子图的可见曲线做频谱，另开一个「频谱」绘图区。"""
        if self.is_spectrum_area():
            self._notify("这已经是频谱图，不能再做一次频谱分析")
            return
        sp = self.active or next(
            (s for s in self.subplots if s.canvas.visible_keys()), None)
        if sp is None or not sp.canvas.visible_keys():
            self._notify("当前子图没有曲线，无法做频谱")
            return
        opt = options or SpectrumOptions()
        lo = hi = None
        if self.ab_on:
            lo, hi = min(self.ab_a, self.ab_b), max(self.ab_a, self.ab_b)
        kind, xlabel = sp.x_axis_meta()
        if kind == "time" or _timeish(xlabel):
            # SysTime/t 这类以秒为单位的数值轴，频率就是 Hz
            freq_label = "频率 (Hz)"
        elif kind == "value" and xlabel:
            freq_label = f"频率 (1/{xlabel})"
        else:
            freq_label = "频率 (1/采样)"
        win = self.window()
        if not hasattr(win, "add_area"):
            return

        curves: list[tuple[str, str, np.ndarray, np.ndarray, str]] = []
        for key in sp.canvas.visible_keys():
            pair = sp.canvas._data.get(key)
            if pair is None:
                continue
            xs, ys = pair
            m = np.ones(xs.size, dtype=bool)
            if lo is not None:
                m = (xs >= lo) & (xs <= hi)
            x, y = xs[m], ys[m]
            if x.size < 8:
                continue
            if not bool(np.all(np.diff(x) >= 0)):
                o = np.argsort(x)
                x, y = x[o], y[o]
            dx = float(np.median(np.diff(x)))
            if not np.isfinite(dx) or dx <= 0:
                continue
            # 先摘掉线性趋势：一段飞行数据里缓慢的漂移/斜坡会在 0 Hz 附近
            # 堆出一根几十倍于交流成分的巨柱，把真正关心的振荡峰压成一条平线
            freqs, amp, ylabel = _spectrum_compute(x, y, opt)
            if freqs.size < 2 or amp.size != freqs.size:
                continue
            name, tag = sp.canvas._meta.get(key, (key, ""))
            curves.append((name, tag, freqs, amp,
                           sp.canvas._color.get(key, PALETTE[0])))
        if not curves:
            self._notify("没有足够的数据点做频谱（每条至少 8 点）")
            return

        # 图例只写列名；只有不同文件里同名时才补上文件名，谱图里没有"幅值/
        # 文件"这类前缀的分辨需求
        dup = {n for n, *_ in curves if [c[0] for c in curves].count(n) > 1}
        y_label = {"amp": "幅值", "power": "功率",
                   "psd": "功率谱密度", "db": "幅值 (dB)"}[opt.output]

        groups: list[Group] = []
        for name, tag, freqs, amp, color in curves:
            label = f"{tag}/{name}" if (tag and name in dup) else name
            uid = win._next_uid() if hasattr(win, "_next_uid") else f"spec{name}"
            g = Group(uid=uid, path="", short=label, rows=int(freqs.size),
                      header=[freq_label, y_label], num=[freqs, amp],
                      tag="", series=[], kind="spectrum")
            g.x_idx = 0
            g.x_kind, g.x_label = "value", freq_label
            g.x_any = [(0, freq_label)]
            g._xcache[0] = (freqs, "value", freq_label)
            g.series = [Series(
                key=f"{uid}/1", uid=uid, idx=1, name=label, y=amp,
                color=color, lo=float(amp.min()), hi=float(amp.max()),
            )]
            groups.append(g)

        area = win.add_area(f"频谱 · {sp.display_name()}")
        try:
            area.derived = {
                "kind": "spectrum",
                "source": win.areas().index(self),
                "sub": self.subplots.index(sp),
                "x": sp.x_sel,
                "ab": [lo, hi] if lo is not None else None,
                "spectrum": opt.to_dict(),
            }
        except ValueError:
            area.derived = None
        area.set_groups(groups)
        # 图例只留曲线名；纵轴写上"幅值"——频谱图没有单位说明就基本没法读
        area.apply_style(replace(sp.pstyle, legend_tag=False, log_y=False,
                                 y_label=y_label))
        for s2 in area.subplots:
            s2.x_sel = freq_label
            s2.visible = {s.key for g in groups for s in g.series}
            s2.refresh()
            s2.autoscale()
        span_note = "（取 A-B 区间）" if lo is not None else "（取全部数据）"
        seg_note = f"，{opt.segments} 段平均" if opt.segments > 1 else ""
        self._notify(f"已生成 {len(groups)} 条频谱{span_note}{seg_note}，见新绘图区")


    # -- 工具条动作 ----------------------------------------------------
    def _autoscale_all(self) -> None:
        """每格按自己的数据缩放。"""
        was = self.link_mode
        self._link_guard = True
        try:
            for sp in self.subplots:
                sp.autoscale()
        finally:
            self._link_guard = False
        if was:
            self.sync_link_now()

    def _sync_analysis_buttons(self) -> None:
        """频谱区里「频谱」按钮置灰：谱线不能再做一次谱。"""
        spec = self.is_spectrum_area()
        self.btn_spec.setEnabled(not spec)
        self.btn_spec.setToolTip(
            "这已经是频谱图，不能再做频谱分析" if spec else
            "对当前子图的可见曲线做单边幅值谱，另开一个「频谱」绘图区\n"
            "AB 分析开启时只对 [A, B] 区间做谱"
        )

    def _on_sub_changed(self) -> None:
        self.changed.emit()
        self._ab_update()       # AB 开着时统计要跟着曲线/筛选变化重算

    def clear_all_curves(self) -> None:
        """一键清掉本区所有子图的曲线。"""
        hit = sum(len(sp.visible) for sp in self.subplots)
        if not hit:
            self._notify("本绘图区没有曲线可清")
            return
        for sp in self.subplots:
            sp.visible.clear()
            sp.hidden_keys.clear()
            sp.refresh()
            if sp._in_3d:
                sp._back_to_2d()      # 清空后不再停在空的 3D 页
        self.changed.emit()
        self._notify(f"已清空本区 {hit} 条曲线")

    def _notify(self, text: str) -> None:
        """借用主窗口状态栏的临时提示（绘图区自己没有状态栏）。"""
        win = self.window()
        if hasattr(win, "_flash"):
            win._flash(text, 4000)

    # -- 光标联动 ------------------------------------------------------
    def _on_hover(self, canvas: PlotCanvas, x: float, values: dict) -> None:
        """鼠标在某一格里移动：同区其它子图也标出"移动点"。"""
        if self._interacting():
            # 缩放/拖动中不刷兄弟子图：每一帧多几次整幅重绘，拖起来就一顿一顿
            win = self.window()
            if hasattr(win, "_on_cursor"):
                win._on_cursor(canvas, x, values)
            return
        owner = getattr(canvas, "owner_sub", None)
        tval = self._hover_time(owner, x) if np.isfinite(x) else None
        for sp in self.subplots:
            if sp.canvas is canvas:
                continue
            same_axis = self._same_x_axis(owner, sp) and not sp._in_3d
            if same_axis:
                sp.canvas.show_guide(None if not values else x)
                sp.canvas.clear_mark()
            elif tval is not None and np.isfinite(tval):
                sp.canvas.show_guide(None)
                if sp._in_3d:
                    # 3D 页没有竖线，标在折线的对应行上（三维点）
                    sp.mark_at_time(tval)
                else:
                    sp.canvas.mark_at_time(tval)
            else:
                sp.canvas.show_guide(None)
                sp.canvas.clear_mark()
                if sp._in_3d:
                    sp.clear_mark()
        win = self.window()
        if hasattr(win, "_on_cursor"):
            win._on_cursor(canvas, x, values)

    @staticmethod
    def _same_x_axis(a: SubPlot | None, b: SubPlot) -> bool:
        """两格的横轴是不是同一个（同类型 + 同标签）：联动只在这个范围内。"""
        if a is None:
            return False
        ka, la = a.x_axis_meta()
        kb, lb = b.x_axis_meta()
        return ka == kb and la == lb

    def _hover_time(self, sp: SubPlot | None, x: float) -> float | None:
        """鼠标所在的那个 x 换算成"时间"（epoch 秒）。"""
        if sp is None or not np.isfinite(x):
            return None
        kind, _label = sp.x_axis_meta()
        if kind == "time":
            return float(x)
        keys = sp.canvas.visible_keys()
        for key in keys:
            g = self._group_of_key(key)
            if g is None:
                continue
            srow = next((t for t in g.series if t.key == key), None)
            xi = resolve_x(g, sp._eff_xsel(srow) if srow else sp.x_sel)
            xarr, xkind, _ = g.x_arr(xi)
            if xkind == "time":
                return float(x)
            tarr = group_time_arr(g)[0]
            if tarr.size == 0 or xarr.size != tarr.size:
                return None
            m = np.isfinite(xarr)
            if not m.any():
                return None
            idx = np.flatnonzero(m)
            xs = xarr[idx]
            j = int(np.searchsorted(xs, x))
            j = min(max(j, 0), xs.size - 1)
            if j > 0 and abs(xs[j - 1] - x) < abs(xs[j] - x):
                j -= 1
            t = float(tarr[idx[j]])
            return t if np.isfinite(t) else None
        return None

    # -- 样式 ----------------------------------------------------------
    def apply_style(self, style: PlotStyle, targets: list[SubPlot] | None = None) -> None:
        for sp in (targets if targets is not None else self.subplots):
            sp.set_style(style)
        if targets is None:
            self.default_style = replace(style)

    # -- 导出辅助 ------------------------------------------------------
    def set_export_mode(self, on: bool) -> None:
        """导出前处理"交互态"：光标、参考线、活动子图的蓝边都不该印进图里。"""
        if on:
            # 出图前把纵轴宽度对齐一次：导出的那一刻布局会被重新激活，
            # 万一还停在"没算过"的状态，图上就会出现参差的左边界。
            self.align_left_axes()
            self._keep_active = self.active
            self._keep_glow = self._glow
            for sp in self.subplots:
                # 交互期曲线走的是"关抗锯齿"的快速路径，出图必须切回来
                sp.canvas._end_busy()
                sp.canvas._hide_cursor()
                sp.canvas.show_guide(None)
                grip = getattr(sp, "grip", None)
                if grip is not None:
                    grip.setVisible(False)      # 拖拽把手不印进导出的图
                sp.set_active(False)        # 活动格的强调色外框不该印进图里
        else:
            keep = getattr(self, "_keep_active", None)
            glow = getattr(self, "_keep_glow", True)
            for sp in self.subplots:
                sp.set_active(glow and sp is keep)
                grip = getattr(sp, "grip", None)
                if grip is not None:
                    grip.setVisible(True)


# ------------------------------------------------------------------ 样式对话框


# 字体家族名里的粗细/斜体后缀：去掉最后一个词后若仍是另一个家族，
# 且该词在这些后缀里，就认定是变体（如 "Segoe UI" + "Semibold"）
_VARIANT_TAILS = {
    "bold", "semibold", "semilight", "light", "regular", "italic", "oblique",
    "black", "thin", "heavy", "medium", "extralight", "extrabold",
    "demibold", "narrow", "condensed",
}


def _font_families_for_dialog() -> list[str]:
    """样式对话框的字体清单：全部字体、剔除变体家族、中文字体排前。"""
    all_fams = list(QFontDatabase.families())
    cn_fams = list(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    if len(all_fams) < 2:                 # offscreen 等无字体环境
        return list(dict.fromkeys(cn_fams or [QApplication.font().family()]))
    fam_set = set(all_fams)
    cn_set = set(cn_fams)

    def is_variant(f: str) -> bool:
        parts = f.split(" ")
        if len(parts) < 2:
            return False
        return (" ".join(parts[:-1]) in fam_set
                and parts[-1].lower() in _VARIANT_TAILS)

    kept = [f for f in all_fams if f and not is_variant(f)]
    return [f for f in kept if f in cn_set] + [f for f in kept if f not in cn_set]


class ExportDataDialog(QDialog):
    """导出数据：范围 / 是否只导 A-B 区间（固定宽表）。"""

    def __init__(self, has_ab: bool, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("导出数据")
        self.setMinimumWidth(320)
        form = QFormLayout(self)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)
        self.scope = QComboBox()
        for text, key in (("当前子图", "sub"), ("当前绘图区", "area"),
                          ("全部绘图区", "all")):
            self.scope.addItem(text, key)
        self.scope.setCurrentIndex(1)
        form.addRow("范围", self.scope)
        self.range = QComboBox()
        self.range.addItem("全部数据", False)
        self.range.addItem("只导 A-B 区间", True)
        self.range.setEnabled(has_ab)
        if not has_ab:
            self.range.setToolTip("当前绘图区没有开启 A-B 区间")
        form.addRow("区间", self.range)
        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def options(self) -> tuple[str, bool]:
        return (self.scope.currentData(), bool(self.range.currentData()))


class IndepAxisDialog(QDialog):
    """选择哪些可见曲线走独立 Y 轴。"""

    def __init__(self, entries: list[tuple[str, str]], checked,
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("独立 Y 轴曲线")
        self.setMinimumWidth(300)
        self._entries = list(entries)
        lay = QVBoxLayout(self)
        tip = QLabel("勾选的曲线各用一条左侧独立轴，其余用主左轴；\n"
                     "读数仍显示原始值。")
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        self.listw = QListWidget()
        self.listw.setSpacing(0)
        self.listw.setUniformItemSizes(True)
        checked = set(checked or ())
        for key, label in self._entries:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
            it.setSizeHint(QSize(0, 24))
            self.listw.addItem(it)
        lay.addWidget(self.listw, 1)
        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def keys(self) -> set[str]:
        out = set()
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            if it.checkState() == Qt.Checked:
                out.add(str(it.data(Qt.UserRole)))
        return out


class DerivedDialog(QDialog):
    """统一的新建数据对话框：表达式 / 滤波与重采样两页，共用数据组与验证栏。

    两者本质都是"从已有列生成新数据"，只是算法不同；合成一个窗口后，
    文件菜单和组右键都只留一个「自定义数据…」入口，不必记两个对话框。
    """

    METHODS = (("低通滤波", "lowpass"), ("高通滤波", "highpass"),
               ("带通滤波", "bandpass"), ("滑动平均", "smooth"),
               ("重采样", "resample"))

    def __init__(self, groups: list[Group], index: int = 0, parent=None,
                 tab: str = "expr") -> None:
        super().__init__(parent)
        self.groups = groups
        self.setWindowTitle("自定义数据")
        self.setMinimumWidth(480)
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # 数据组两页共用：切组时表达式的可用列、处理的源曲线一起刷新
        top = QFormLayout()
        top.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.group_combo = QComboBox()
        for g in groups:
            self.group_combo.addItem(g.tag, g.uid)
        self.group_combo.setCurrentIndex(max(0, min(index, len(groups) - 1)))
        top.addRow("数据组", self.group_combo)
        root.addLayout(top)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # -- 表达式页 --
        expr_page = QWidget()
        ef = QFormLayout(expr_page)
        ef.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        ef.setSpacing(8)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("新列名，如 Alt_ft")
        ef.addRow("列名", self.name_edit)
        self.expr_edit = QLineEdit()
        self.expr_edit.setPlaceholderText("如 Alt*3.28084 或 deriv(Alt)")
        self.expr_edit.textChanged.connect(lambda _t: self.info.setText(""))
        ef.addRow("表达式", self.expr_edit)
        tip = QLabel("可用：列名直接写；col(\"列名\") 取带空格/中文的列；"
                     "sin/cos/sqrt/abs/exp/log/where/clip；"
                     "deriv(y)/integ(y)/smooth(y,n) 默认用该组横轴。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        ef.addRow("", tip)
        self.tabs.addTab(expr_page, "表达式")

        # -- 滤波与重采样页（低通/高通/带通/滑动平均/重采样）--
        proc_page = QWidget()
        pf = QFormLayout(proc_page)
        pf.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pf.setSpacing(8)
        self.col = QComboBox()
        pf.addRow("源曲线", self.col)
        self.method = QComboBox()
        for name, key in self.METHODS:
            self.method.addItem(name, key)
        pf.addRow("处理", self.method)
        self.p1 = QDoubleSpinBox()
        self.p1.setRange(0.0, 1e9)
        self.p1.setDecimals(4)
        self.p1.setValue(5.0)
        self.p2 = QDoubleSpinBox()
        self.p2.setRange(0.0, 1e9)
        self.p2.setDecimals(4)
        self.p2.setValue(20.0)
        pf.addRow("参数 1", self.p1)
        pf.addRow("参数 2（带通用）", self.p2)
        self.proc_name = QLineEdit()
        pf.addRow("新列名", self.proc_name)
        self.tabs.addTab(proc_page, "滤波与重采样")

        # 验证/确认栏两页共用，错误信息也落在同一处
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        root.addWidget(self.info)
        row = QHBoxLayout()
        self.btn_test = QPushButton("验证")
        self.btn_test.clicked.connect(self._validate)
        row.addWidget(self.btn_test)
        row.addStretch(1)
        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        root.addLayout(row)

        self.group_combo.currentIndexChanged.connect(self._sync_columns)
        self.method.currentIndexChanged.connect(self._sync_proc)
        self.col.currentIndexChanged.connect(self._sync_proc)
        self.tabs.setCurrentIndex(1 if tab == "process" else 0)
        self._sync_columns()

    def group(self) -> Group | None:
        uid = self.group_combo.currentData()
        return next((g for g in self.groups if g.uid == uid), None)

    def mode(self) -> str:
        """当前页：expr=表达式，process=滤波与重采样。"""
        return "process" if self.tabs.currentIndex() == 1 else "expr"

    def _sync_columns(self) -> None:
        """切数据组：表达式提示可用列，处理页重建源曲线下拉。"""
        g = self.group()
        if g is None:
            return
        names = [h for h, a in zip(g.header, g.num) if a is not None]
        self.info.setText("可用列：" + "、".join(names[:12])
                          + ("…" if len(names) > 12 else ""))
        self.info.setToolTip("、".join(names))
        self.col.clear()
        for i, h in enumerate(g.header):
            if g.num[i] is not None and h:
                self.col.addItem(h, i)
        self._sync_proc()

    def _sync_proc(self) -> None:
        key = self.method.currentData()
        if key in ("lowpass", "highpass"):
            self.info.setText("参数 1 = 截止频率 Hz")
            self.p2.setEnabled(False)
        elif key == "bandpass":
            self.info.setText("参数 1 = 低截止 Hz，参数 2 = 高截止 Hz")
            self.p2.setEnabled(True)
        elif key == "smooth":
            self.info.setText("参数 1 = 窗口点数（自动取奇数）")
            self.p2.setEnabled(False)
        else:
            self.info.setText("参数 1 = 重采样步长（与横轴同单位）")
            self.p2.setEnabled(False)
        idx = self.col.currentData()
        base = self.group().header[idx] if (self.group() is not None
                                            and idx is not None) else "曲线"
        self.proc_name.setText(f"{base} {self.method.currentText()}")

    def process_values(self):
        """返回 (源列下标, 新列名, 方法, 参数1, 参数2)。"""
        return (int(self.col.currentData() or 0), self.proc_name.text().strip(),
                str(self.method.currentData()), float(self.p1.value()),
                float(self.p2.value()))

    def _validate(self) -> bool:
        g = self.group()
        if g is None:
            self.info.setText("✗ 没有数据组")
            return False
        if self.mode() == "process":
            key = self.method.currentData()
            p1 = self.p1.value()
            if key in ("lowpass", "highpass", "resample") and p1 <= 0:
                self.info.setText("✗ 参数 1 必须大于 0")
                return False
            if key == "bandpass" and not (0 < p1 < self.p2.value()):
                self.info.setText("✗ 低截止须在 0 与高截止之间")
                return False
            idx = self.col.currentData()
            if idx is None or g.num[idx] is None:
                self.info.setText("✗ 请选择源曲线")
                return False
            self.info.setText(f"✓ 处理 {g.header[idx]}（{self.method.currentText()}）")
            return True
        try:
            arr = _eval_derived(g, self.expr_edit.text())
        except ValueError as exc:
            self.info.setText(f"✗ {exc}")
            return False
        finite = arr[np.isfinite(arr)]
        lo = f"{finite.min():.6g}" if finite.size else "—"
        hi = f"{finite.max():.6g}" if finite.size else "—"
        self.info.setText(f"✓ {arr.size} 点，范围 {lo} ~ {hi}")
        return True

    def accept(self) -> None:
        if self._validate():
            super().accept()


class StyleDialog(QDialog):
    """绘图属性：字体、网格、边框、轴标签、对数 Y、线宽。"""

    def __init__(self, style: PlotStyle, parent: QWidget | None = None,
                 scopes: tuple[str, ...] = ("sub", "area", "all"),
                 points: int = 0, scope_points: dict[str, int] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("绘图样式")
        self.setMinimumWidth(360)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)

        # 名字别用 font/size/width：QWidget 自带同名方法，被实例属性遮住后
        # Qt 内部或调试代码里一调 self.width() 就会 TypeError。
        # 列出系统全部字体，但**粗细/斜体变体家族不要**（"Segoe UI Semibold"
        # 这类）——字形交给下面的粗体/斜体开关；变体挤在列表里只会把主字体
        # 淹没。支持中文的字体排在前面（中文界面里最常选），其余跟在后面。
        self.font_combo = QComboBox()
        self.font_combo.addItem("（跟随应用默认）", "")
        for fam in _font_families_for_dialog():
            self.font_combo.addItem(fam, fam)
        if style.font_family:
            fi = self.font_combo.findData(style.font_family)
            if fi >= 0:
                self.font_combo.setCurrentIndex(fi)
            else:                      # 系统里已不存在的字体：补一项保证可见
                self.font_combo.insertItem(1, style.font_family, style.font_family)
                self.font_combo.setCurrentIndex(1)
        self.font_combo.setMaximumWidth(220)
        form.addRow("字体", self.font_combo)

        # 字形独立于字体家族：变体家族不进上面的列表，粗斜体在这里勾
        shape = QWidget()
        sl = QHBoxLayout(shape)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(12)
        self.bold_chk = QCheckBox("粗体")
        self.bold_chk.setChecked(style.font_bold)
        self.italic_chk = QCheckBox("斜体")
        self.italic_chk.setChecked(style.font_italic)
        sl.addWidget(self.bold_chk)
        sl.addWidget(self.italic_chk)
        sl.addStretch(1)
        form.addRow("字形", shape)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(50, 300)
        self.size_spin.setValue(style.font_size)
        self.size_spin.setSuffix(" %")
        self.size_spin.setToolTip(
            "相对字号：100 = 按子图大小自动\n"
            "单格时自动偏大、多格时自动偏小，保持各布局下观感一致"
        )
        self.size_spin.setMaximumWidth(110)
        form.addRow("字号", self.size_spin)

        self.grid = QComboBox()
        for text, key in GRID_CHOICES:
            self.grid.addItem(text, key)
        gi = self.grid.findData(style.grid)
        self.grid.setCurrentIndex(gi if gi >= 0 else 1)
        self.grid.setMaximumWidth(180)
        form.addRow("网格线", self.grid)

        self.ticks = QComboBox()
        for text, key in TICK_CHOICES:
            self.ticks.addItem(text, key)
        ti = self.ticks.findData(style.ticks)
        self.ticks.setCurrentIndex(ti if ti >= 0 else 1)
        self.ticks.setMaximumWidth(180)
        form.addRow("刻度线", self.ticks)

        self.alpha = QSpinBox()
        self.alpha.setRange(5, 100)
        self.alpha.setValue(int(round(style.grid_alpha * 100)))
        self.alpha.setSuffix(" %")
        self.alpha.setMaximumWidth(110)
        form.addRow("网格浓度", self.alpha)

        def chk(text: str, on: bool, tip: str = "") -> QCheckBox:
            c = QCheckBox(text)
            c.setChecked(on)
            c.setToolTip(tip)
            return c

        self.box = chk("显示绘图边框", style.box)
        self.axis_labels = chk("显示轴标题", style.axis_labels)
        self.log_y = chk("对数 Y 轴", style.log_y)
        self.legend_tag = chk(
            "图例前带数据名", style.legend_tag,
            "多组数据画在同一格时，图例显示为「文件名/列名」，免得同名曲线分不清\n"
            "关掉就只写列名（名字太长时可关）")
        for label, w in (("边框", self.box), ("轴标题", self.axis_labels),
                         ("坐标轴", self.log_y), ("图例", self.legend_tag)):
            form.addRow(label, w)

        self.lw_spin = QDoubleSpinBox()
        self.lw_spin.setRange(20, 300)
        self.lw_spin.setSingleStep(10)
        self.lw_spin.setDecimals(0)
        self.lw_spin.setValue(style.line_width)
        self.lw_spin.setSuffix(" %")
        self.lw_spin.setToolTip("相对线宽：100 = 按子图大小自动")
        self.lw_spin.setMaximumWidth(110)
        form.addRow("曲线线宽", self.lw_spin)

        # 数据点标记：这里只有"画不画 / 多大"，形状逐条在
        # 「更改曲线 → Y 轴」里定——和颜色一样，形状是曲线自己的身份。
        self.marks_chk = chk(
            "显示数据点标记", style.marks,
            "在每条曲线的采样点上打标记。\n"
            "形状逐条不同，在「更改曲线」的「标记」列里改。\n"
            f"当前视野超过 {MARK_POINT_MAX:,} 个点时先不画，放大后自动恢复。")
        form.addRow("数据点", self.marks_chk)

        self.mark_size_spin = QSpinBox()
        self.mark_size_spin.setRange(30, 300)
        self.mark_size_spin.setSingleStep(10)
        self.mark_size_spin.setValue(int(round(style.mark_size)))
        self.mark_size_spin.setSuffix(" %")
        self.mark_size_spin.setToolTip("相对大小：100 = 随子图大小自动，和线宽同一口径")
        self.mark_size_spin.setMaximumWidth(110)
        form.addRow("标记大小", self.mark_size_spin)

        # 点数提醒：报的是**当前可视范围**的点数，不是全部数据。超上限时
        # 不再"建议"，而是明说确定后会取消显示——别让人以为开了却看不到点。
        self.mark_hint = QLabel("", self)
        self.mark_hint.setWordWrap(True)
        self.mark_hint.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        form.addRow("", self.mark_hint)
        self.marks_chk.toggled.connect(self._sync_mark_hint)
        self._points = int(points)
        self._scope_points = dict(scope_points or {})
        self._sync_mark_hint()

        self.scope = QComboBox()
        names = {"sub": "当前子图", "area": "整个绘图区", "all": "所有绘图区"}
        for s in scopes:
            self.scope.addItem(names.get(s, s), s)
        # 默认所有绘图区：调样式多半是想全局统一，逐区调是少数场景
        di = self.scope.findData("all")
        if di >= 0:
            self.scope.setCurrentIndex(di)
        self.scope.setMaximumWidth(180)
        self.scope.currentIndexChanged.connect(self._sync_mark_hint)
        form.addRow("应用范围", self.scope)
        self._sync_mark_hint()       # 范围定了才知道该报哪一档的点数

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addSpacing(4)
        lay.addWidget(box)

    def _cur_points(self) -> int:
        """当前"应用范围"下、可视范围内的采样点数。"""
        scope = getattr(self, "scope", None)
        key = scope.currentData() if scope is not None else None
        return int(getattr(self, "_scope_points", {}).get(key, self._points))

    def _sync_mark_hint(self) -> None:
        """点数提醒：超上限时说明这一屏先不画，放大后会自己回来。"""
        pts = self._cur_points()
        over = pts > MARK_POINT_MAX
        if over:
            self.mark_hint.setText(
                f"当前视野约 {pts:,} 个点，超过上限 {MARK_POINT_MAX:,}："
                f"这一屏不画标记，缩放到点数少于该值时自动恢复")
            self.mark_hint.setStyleSheet("color:#d9822b; font-size:11px;")
        else:
            self.mark_hint.setText("形状逐条在「更改曲线」的「标记」列里改")
            self.mark_hint.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")

    def result_style(self) -> PlotStyle:
        fam = self.font_combo.currentData() or ""
        return PlotStyle(
            font_family=fam,
            font_size=int(self.size_spin.value()),
            font_bold=self.bold_chk.isChecked(),
            font_italic=self.italic_chk.isChecked(),
            grid=self.grid.currentData(),
            ticks=self.ticks.currentData(),
            grid_alpha=self.alpha.value() / 100.0,
            box=self.box.isChecked(),
            axis_labels=self.axis_labels.isChecked(),
            log_y=self.log_y.isChecked(),
            line_width=float(self.lw_spin.value()),
            legend_tag=self.legend_tag.isChecked(),
            marks=self.marks_chk.isChecked(),
            mark_size=float(self.mark_size_spin.value()),
        )

    def scope_value(self) -> str:
        return self.scope.currentData()


# ------------------------------------------------------------------ 外壳层


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(_app_icon())
        self._fit_screen()

        self._groups: list[Group] = []
        self._uid = 0
        self._hl_key: str | None = None
        self._syncing = False           # 拦程序化改动触发的 itemChanged
        self._tree_dirty = False        # 勾选是自己点的：树已经是对的，别再重建
        self._workdir = os.path.dirname(os.path.abspath(__file__))
        self._last_export_dir = self._workdir
        self._color_of: dict[str, str] = {}   # 列名 -> 颜色，跨文件保持稳定
        self._area_seq = 0
        self._ws_folded = False         # 工作区树是否被"全部折叠"了
        self._project_path: str | None = None   # 最近一次存/载的工程文件
        self._dirty = False                    # 有未保存改动
        self._loading = False                  # 正在载入工程（不标脏）
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(8000)
        self._autosave_timer.timeout.connect(self._autosave)
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        self._undo_loading = False
        self._undo_limit = 30
        self._tree_rebuilding = False
        self._tree_rebuild_until = 0.0

        self._build_path_bar()
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        # 绘图区的名字不再单独占一整行 tab 栏——藏掉它，切换/新增/
        # 关闭/改名并入每个绘图区头部工具条左侧的下拉框。QTabWidget 只
        # 剩"管页面栈"这一个职责。
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self._on_tab_changed)
        # 绘图区头部工具条（areaHeader）是一排不换行的按钮，英文标签更长
        # （Adjust grid/Bookmark/Time point…），把 tabs 的 minimumSizeHint 撑到
        # 1170px；QSplitter 拿它当拆分下限，1400 宽的窗口里左侧文件区就被挤到
        # 226px、再也拖不宽（中文 878px 则没这问题）。水平策略设成 Ignored，
        # QSplitter 便不再用 minimumSizeHint 当下限——侧栏宽度完全交给用户拖。
        # 配合 setChildrenCollapsible(False)，绘图区不会被真的压没。
        _tabs_pol = self.tabs.sizePolicy()
        _tabs_pol.setHorizontalPolicy(QSizePolicy.Ignored)
        self.tabs.setSizePolicy(_tabs_pol)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.side_panel = self._build_side_panel()
        split.addWidget(self.side_panel)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([350, 1000])
        self._split = split

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._path_bar)
        # 绘图区与底栏放进竖向 splitter：底栏高度可以拖着调
        self._vsplit = QSplitter(Qt.Vertical)
        self._vsplit.setChildrenCollapsible(False)
        self._vsplit.setHandleWidth(6)
        self._vsplit.addWidget(split)
        # 底部 AB 统计面板：默认收起，开启 AB 分析时自动展开（视图菜单可关）
        self._bottom_hidden_by_user = False
        self.bottom_panel = self._build_bottom_panel()
        self.bottom_panel.setVisible(False)
        self._vsplit.addWidget(self.bottom_panel)
        self._vsplit.setStretchFactor(0, 1)
        self._vsplit.setStretchFactor(1, 0)
        self._vsplit.setSizes([720, 220])
        lay.addWidget(self._vsplit, 1)
        self.setCentralWidget(central)

        self._build_menubar()

        bar = QStatusBar()
        self._readout = QLabel("—")
        self._hint = QLabel("")
        self._hint.setObjectName("hintLabel")    # 颜色由 QSS 给，切主题自动跟随
        bar.addWidget(self._readout, 1)
        bar.addPermanentWidget(self._hint)
        self.setStatusBar(bar)

        self.add_area("绘图区 1")
        self.set_workdir(self._workdir)
        # 点绘图区以外的地方（左侧面板、工具条、标签栏、绘图区头部）要把
        # 子图的高亮收掉。事件走的是各控件自己，只能挂到 QApplication 上；
        # 别处窗口的事件靠 window() is self 挡掉。
        QApplication.instance().installEventFilter(self)
        # 样式表挂在窗口上（不是 QApplication 上）：换主题时只要重挂这一张，
        # 不必让 Qt 把所有顶层窗口重算一遍，见 apply_theme 的注释。
        self.setStyleSheet(QSS)
        if RECOVERY_PROMPT:
            QTimer.singleShot(400, self._maybe_recover)

    def eventFilter(self, obj, ev) -> bool:      # noqa: N802
        """点绘图区以外的地方就把子图高亮收掉。"""
        if ev.type() == QEvent.MouseButtonPress and isinstance(obj, QWidget) \
                and obj.window() is self:
            a = self.area()
            if a is not None:
                gp = obj.mapToGlobal(ev.position().toPoint())
                if not a.rect().contains(a.mapFromGlobal(gp)):
                    for ar in self.areas():
                        ar.clear_active_highlight()
        return super().eventFilter(obj, ev)

    @staticmethod
    def _group_state(g: Group) -> dict:
        """组状态快照：只存引用/列表副本，不复制数据数组。"""
        return {"ref": g, "path": g.path, "short": g.short,
                "header": list(g.header), "num": list(g.num),
                "series": list(g.series), "exprs": list(g.exprs),
                "processed": list(g.processed), "times": dict(g.times),
                "candidates": list(g.candidates), "x_any": list(g.x_any),
                "x_idx": g.x_idx, "x_kind": g.x_kind, "x_label": g.x_label,
                "x_col": g.x_col}

    def _ui_snapshot(self) -> dict:
        """只存界面/布局/筛选等状态，不重读数据；用于撤销。"""
        series = []
        for g in self._groups:
            for s in g.series:
                rec = {"group": os.path.abspath(g.path),
                       "name": s.name, "color": s.color,
                       "lstyle": s.lstyle, "mark": s.mark}
                if s.legend:
                    rec["legend"] = s.legend
                if s.xsel is not None:
                    rec["xsel"] = s.xsel      # 只在逐条设过横轴时才写
                series.append(rec)
        return {"current": self.tabs.currentIndex(),
                "areas": [self._area_dict(a) for a in self.areas()],
                "groups": [self._group_state(g) for g in self._groups],
                "series": series}

    def _record_undo(self) -> None:
        if self._undo_loading or self._loading or getattr(self, "_tree_rebuilding", False):
            return
        snap = self._ui_snapshot()
        try:
            same = bool(self._undo_stack and self._undo_stack[-1] == snap)
        except (ValueError, TypeError):
            same = False
        if same:
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > self._undo_limit:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore_ui(self, snap: dict) -> bool:
        self._undo_loading = True
        self._loading = True
        try:
            recs = list(snap.get("groups") or [])
            if recs:
                groups: list[Group] = []
                for rec in recs:
                    g = rec["ref"]
                    g.path = rec.get("path", g.path)
                    g.short = rec.get("short", g.short)
                    g.header = list(rec.get("header") or [])
                    g.num = list(rec.get("num") or [])
                    g.series = list(rec.get("series") or [])
                    g.exprs = list(rec.get("exprs") or [])
                    g.processed = list(rec.get("processed") or [])
                    g.times = dict(rec.get("times") or {})
                    g.candidates = list(rec.get("candidates") or [])
                    g.x_any = list(rec.get("x_any") or [])
                    g.x_idx, g.x_kind = rec.get("x_idx"), rec.get("x_kind", "index")
                    g.x_label = rec.get("x_label", "序号")
                    g.x_col = rec.get("x_col", X_AUTO)
                    g._xcache.clear()
                    groups.append(g)
                self._groups = groups
            narea = len(snap.get("areas") or [])
            while len(self.areas()) < narea:
                self.add_area()
            while len(self.areas()) > narea:
                self._close_area(len(self.areas()) - 1)
            for a in self.areas():
                a.set_groups(self._groups)
            for idx, ad in enumerate(snap.get("areas") or []):
                self._apply_area_dict(self.areas()[idx], idx, ad)
            for rec in snap.get("series") or []:
                ap = os.path.abspath(str(rec.get("group", "")))
                for g in self._groups:
                    if os.path.abspath(g.path) != ap:
                        continue
                    for s in g.series:
                        if s.name == rec.get("name"):
                            if rec.get("color"):
                                s.color = str(rec["color"])
                            if rec.get("lstyle") in _LS2QT:
                                s.lstyle = str(rec["lstyle"])
                            if rec.get("mark") in _MARK_KEYS:
                                s.mark = str(rec["mark"])
                            if "legend" in rec:
                                s.legend = str(rec["legend"] or "")
                            if "xsel" in rec:
                                s.xsel = rec["xsel"]
            cur = int(snap.get("current", 0))
            self.tabs.setCurrentIndex(max(0, min(cur, self.tabs.count() - 1)))
            for a in self.areas():
                for sp in a.subplots:
                    sp.refresh()
            self._rebuild_tree()
            self._mark_dirty()
            return True
        finally:
            self._loading = False
            self._undo_loading = False

    def undo(self) -> None:
        if not self._undo_stack:
            self._flash("没有可撤销的操作", 3000)
            return
        snap = self._undo_stack.pop()
        cur = self._ui_snapshot()
        if self._restore_ui(snap):
            self._redo_stack.append(cur)
            self._flash("已撤销", 2000)

    def redo(self) -> None:
        if not self._redo_stack:
            self._flash("没有可重做的操作", 3000)
            return
        snap = self._redo_stack.pop()
        cur = self._ui_snapshot()
        if self._restore_ui(snap):
            self._undo_stack.append(cur)
            self._flash("已重做", 2000)

    def _mark_dirty(self) -> None:
        if self._loading or not self._groups:
            return
        self._dirty = True
        if AUTOSAVE_ENABLED and not self._autosave_timer.isActive():
            self._autosave_timer.start()

    def _autosave(self) -> None:
        """有改动时把工程快照写到 recovery.json（崩溃后能恢复）。"""
        if not AUTOSAVE_ENABLED or not self._dirty or not self._groups:
            return
        try:
            path = _recovery_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._project_dict(), f, ensure_ascii=False)
            os.replace(tmp, path)
        except (OSError, ValueError, TypeError):
            pass

    def _maybe_recover(self) -> None:
        path = _recovery_path()
        if not RECOVERY_PROMPT or not os.path.isfile(path):
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            _remove_recovery()
            return
        files = [p for p in (data.get("files") or []) if p and os.path.exists(p)]
        if not files:
            _remove_recovery()
            return
        r = QMessageBox.question(
            self, "恢复上次会话",
            "检测到上次没有正常退出，要恢复当时的绘图设置吗？\n"
            f"（{len(files)} 个数据文件，{len(data.get('areas') or [])} 个绘图区）",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r != QMessageBox.Yes:
            _remove_recovery()
            return
        if self.load_project(path):
            self._project_path = None       # 恢复的不算用户工程，保存时另选路径
            self._mark_dirty()
        _remove_recovery()

    def closeEvent(self, ev) -> None:      # noqa: N802
        if ASK_BEFORE_CLOSE and self._dirty and self._groups:
            r = QMessageBox.question(
                self, f"关闭 {APP_NAME}",
                "当前绘图设置还没保存，要先保存吗？",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save)
            if r == QMessageBox.Cancel:
                ev.ignore()
                return
            if r == QMessageBox.Save and not self.save_project():
                ev.ignore()
                return
        _remove_recovery()
        super().closeEvent(ev)

    def _fit_screen(self) -> None:
        """初始尺寸收敛到屏幕可用区域。"""
        av = QApplication.primaryScreen().availableGeometry()
        w = min(1440, max(560, av.width() - 40))
        h = min(940, max(440, av.height() - 40))
        self.setMinimumSize(min(680, w), min(460, h))
        self.resize(w, h)

    # -- 顶部工作目录栏（横贯全宽）-------------------------------------
    def _build_path_bar(self) -> None:
        bar = QWidget()
        bar.setObjectName("pathBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(4)

        cap = QLabel("工作目录")
        cap.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap)

        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("输入目录后回车")
        self.path_edit.returnPressed.connect(self._on_path_enter)
        lay.addWidget(self.path_edit, 1)

        # 两个图标按钮：只放图形，不放字符（"…" 缩到按钮里就剩一个黑点）
        self.btn_up = QPushButton()
        self.btn_up.setIcon(_glyph_icon("up", 15, FG))
        self.btn_up.setIconSize(QSize(15, 15))
        self.btn_up.setFixedSize(30, 26)
        self.btn_up.setToolTip("上一级目录")
        self.btn_up.clicked.connect(self._go_up)
        lay.addWidget(self.btn_up)

        self.btn_browse = QPushButton()
        self.btn_browse.setIcon(_glyph_icon("folder", 15, FG))
        self.btn_browse.setIconSize(QSize(15, 15))
        self.btn_browse.setFixedSize(30, 26)
        self.btn_browse.setToolTip("浏览目录…")
        self.btn_browse.clicked.connect(self._browse_dir)
        lay.addWidget(self.btn_browse)

        self._path_bar = bar

    # -- 左侧面板：文件 + 工作区 ---------------------------------------
    @staticmethod
    def _section_header(title: str, tip: str = "") -> QToolButton:
        """可折叠小节的标题：箭头 + 标题，点一下收起/展开整节。"""
        b = QToolButton()
        b.setText(title)
        b.setCheckable(True)
        b.setChecked(True)
        b.setAutoRaise(True)
        b.setCursor(Qt.PointingHandCursor)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b.setArrowType(Qt.DownArrow)
        b.setStyleSheet(
            f"QToolButton {{ border: none; background: transparent;"
            f" color: {FG_MUTED}; font-size: 12px; padding: 0; }}"
        )
        if tip:
            b.setToolTip(tip)
        return b

    def _toggle_file_section(self, on: bool) -> None:
        self.btn_files.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.file_tree.setVisible(on)
        # 折叠时把整节高度封顶到标题行：QSplitter 的 sizes() 会保留旧值，
        # 光藏树的话这一节仍占着一大块空白
        self._fsec.setMaximumHeight(
            16777215 if on else self.btn_files.sizeHint().height() + 6)
        self._balance_vsplit()

    def _toggle_ws_section(self, on: bool) -> None:
        self.btn_ws.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.filter.setVisible(on)
        self.tree.setVisible(on)
        self._wsec.setMaximumHeight(
            16777215 if on else self.btn_ws.sizeHint().height() + 6)
        self._balance_vsplit()

    def _balance_vsplit(self) -> None:
        """哪一节收起了，就把竖向空间全让给展开的那节。"""
        f_on, w_on = self.btn_files.isChecked(), self.btn_ws.isChecked()
        vs = self._side_vsplit
        h = max(1, vs.height())
        lay = self._side_lay
        if not (f_on and w_on):
            self._fsec.setMinimumHeight(0)
            self._wsec.setMinimumHeight(0)
        if f_on and w_on:
            lay.setStretch(lay.indexOf(vs), 1)
            lay.setAlignment(vs, Qt.Alignment())
            vs.setSizes([int(h * 200 / 640), int(h * 440 / 640)])
        elif f_on:
            lay.setStretch(lay.indexOf(vs), 1)
            lay.setAlignment(vs, Qt.Alignment())
            vs.setSizes([h, 0])
        elif w_on:
            lay.setStretch(lay.indexOf(vs), 1)
            lay.setAlignment(vs, Qt.Alignment())
            vs.setSizes([0, h])
        else:
            # 两节都收起：只留两个标题行，固定高度并顶到左栏最上面
            fh = self.btn_files.sizeHint().height() + 6
            wh = self.btn_ws.sizeHint().height() + 6
            # 两节都收起：把 splitter 的纵向拉伸关掉，让它按 sizeHint 贴顶；
            # 直接设 maxHeight 会被 QLayout 反复改回，靠 stretch 更稳
            lay.setStretch(lay.indexOf(vs), 0)
            lay.setAlignment(vs, Qt.AlignTop)
            vs.setSizes([fh, wh])

    def _build_side_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("sidePanel")
        panel.setMaximumWidth(760)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(10, 8, 8, 10)
        lay.setSpacing(4)

        # 文件
        fsec = QWidget()
        flay = QVBoxLayout(fsec)
        flay.setContentsMargins(0, 0, 0, 0)
        flay.setSpacing(4)
        # 标题本身可点：收起后文件区只剩这一行，空间全让给工作区
        self.btn_files = self._section_header(
            "文件",
            "点击折叠/展开文件区\n"
            "文件夹：双击进入；数据文件：双击载入（多选后按 Enter 一起载入）\n"
            "灰色文件不能载入，只是列出来便于对照\n"
            "右键可在资源管理器中打开"
        )
        self.btn_files.toggled.connect(self._toggle_file_section)
        flay.addWidget(self.btn_files)

        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderLabels([i18n.t(x) for x in ("文件", "大小", "修改时间")])
        self.file_tree.setRootIsDecorated(False)
        self.file_tree.setUniformRowHeights(True)
        self.file_tree.setAlternatingRowColors(True)
        self.file_tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        self.file_tree.setIndentation(0)
        self.file_tree.setIconSize(QSize(14, 14))
        # 三列都允许鼠标拖动调整宽度（上一版设成 Stretch/Fixed，三种模式都拖不动）。
        # 用 ResizeToContents 会把"修改时间"表头本身算进列宽、把文件名挤到一百出头，
        # 所以大小/时间给固定初值，文件名列在显示后按视口宽度补一次（见 _fit_file_columns）。
        _fhead = self.file_tree.header()
        _fhead.setStretchLastSection(False)
        for _c in range(3):
            _fhead.setSectionResizeMode(_c, QHeaderView.Interactive)
        self.file_tree.setColumnWidth(1, 62)
        self.file_tree.setColumnWidth(2, 88)
        QTimer.singleShot(0, self._fit_file_columns)
        self.file_tree.itemDoubleClicked.connect(self._open_file_item)
        self.file_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.file_tree.customContextMenuRequested.connect(self._on_file_menu)
        self.file_tree.setToolTip(
            "文件夹：双击进入\n"
            "数据文件（csv/txt/tsv/dat/xlsx）：双击载入，选中多个后按 Enter 一起载入\n"
            "灰色文件不能载入，只是列出来便于对照\n"
            "右键可在资源管理器中打开"
        )
        # 「载入所选」按钮已去掉：双击是主路径，多选交给 Enter，
        # 面板上留一行按钮占地方还容易误点。
        act_enter = QAction(self.file_tree)
        act_enter.setShortcut(QKeySequence(Qt.Key_Return))
        act_enter.setShortcutContext(Qt.WidgetShortcut)
        act_enter.triggered.connect(self._load_selected_files)
        self.file_tree.addAction(act_enter)
        flay.addWidget(self.file_tree, 1)

        # 工作区（已载入的曲线，按文件分组）
        wsec = QWidget()
        wlay = QVBoxLayout(wsec)
        wlay.setContentsMargins(0, 4, 0, 0)
        wlay.setSpacing(4)

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self.btn_ws = self._section_header("工作区", "点击折叠/展开工作区")
        self.btn_ws.toggled.connect(self._toggle_ws_section)
        hl.addWidget(self.btn_ws)
        hl.addStretch(1)

        self.btn_fold = QToolButton()
        self.btn_fold.setText("全部折叠")
        self.btn_fold.setToolTip("一键折叠/展开所有文件分组")
        self.btn_fold.setAutoRaise(True)
        self.btn_fold.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        self.btn_fold.clicked.connect(self._toggle_fold_all)
        hl.addWidget(self.btn_fold, 0, Qt.AlignTop)
        wlay.addWidget(head)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("过滤列名…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        wlay.addWidget(self.filter)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(0)
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(14, 14))
        self.tree.setAlternatingRowColors(True)
        self.tree.itemChanged.connect(self._on_tree_changed)
        self.tree.itemExpanded.connect(self._on_group_fold_changed)
        self.tree.itemCollapsed.connect(self._on_group_fold_changed)
        self.tree.itemDoubleClicked.connect(self._on_tree_double_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_tree_menu)
        self.tree.setToolTip(
            "勾选 → 画到当前子图；双击列名高亮；右键组名可移除文件"
        )
        wlay.addWidget(self.tree, 1)

        vsplit = QSplitter(Qt.Vertical)
        vsplit.setChildrenCollapsible(False)
        vsplit.addWidget(fsec)
        vsplit.addWidget(wsec)
        vsplit.setSizes([200, 440])
        self._fsec, self._wsec = fsec, wsec
        self._side_vsplit = vsplit
        self._side_lay = lay
        lay.addWidget(vsplit, 1)
        return panel

    def _fit_file_columns(self) -> None:
        """首次显示时让文件名列吃掉剩余宽度；用户之后拖过的宽度不再动。"""
        if getattr(self, "_file_cols_fitted", False):
            return
        view = self.file_tree.viewport().width()
        used = self.file_tree.columnWidth(1) + self.file_tree.columnWidth(2)
        if view > used:
            self.file_tree.setColumnWidth(0, view - used - 2)
            self._file_cols_fitted = True

    # -- 顶部菜单栏（文件 / 绘图样式 / 导出图片 / 视图）------------------
    def _build_menubar(self) -> None:
        """真正的菜单栏放在窗口最顶部（不再用工具栏占一行）。"""
        mb = self.menuBar()
        mb.setNativeMenuBar(False)      # 自绘，样式和各平台一致

        m_file = mb.addMenu("文件")
        act_import = QAction("导入数据…", self)
        act_import.setShortcut(QKeySequence("Ctrl+O"))
        act_import.triggered.connect(self.open_csv)
        m_file.addAction(act_import)
        self.addAction(act_import)

        act_psave = QAction("保存绘图设置…", self)
        act_psave.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_psave.setToolTip("把当前的文件列表、子图布局、数据范围、AB 区间、"
                             "颜色线型等存成一个工程文件")
        act_psave.triggered.connect(lambda: self.save_project())
        m_file.addAction(act_psave)
        self.addAction(act_psave)

        act_pload = QAction("载入绘图设置…", self)
        act_pload.setShortcut(QKeySequence("Ctrl+Shift+O"))
        act_pload.setToolTip("打开工程文件：自动载入数据并还原绘图")
        act_pload.triggered.connect(lambda: self.load_project())
        m_file.addAction(act_pload)
        self.addAction(act_pload)

        m_file.addSeparator()
        act_der = QAction("自定义数据…", self)
        act_der.setShortcut(QKeySequence("Ctrl+Shift+D"))
        act_der.setToolTip("生成新数据：表达式计算，或滤波/平滑/重采样")
        act_der.triggered.connect(lambda: self.open_derived_dialog())
        m_file.addAction(act_der)
        self.addAction(act_der)

        act_data = QAction("导出数据…", self)
        act_data.setShortcut(QKeySequence("Ctrl+Shift+E"))
        act_data.setToolTip("导出勾选的曲线数据为 CSV（可选 A-B 区间）")
        act_data.triggered.connect(lambda: self.export_data())
        m_file.addAction(act_data)
        self.addAction(act_data)

        m_file.addSeparator()
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.close)
        m_file.addAction(act_quit)
        self.addAction(act_quit)

        # 这两项只有一件事要做：直接放在菜单栏上点一下就执行，不再套一层菜单
        act_style = QAction("绘图样式", self)
        act_style.setShortcut(QKeySequence("Ctrl+E"))
        act_style.setToolTip("字体、字号、网格线、刻度线、边框、轴标题、对数 Y、线宽")
        act_style.triggered.connect(lambda: self.open_style_dialog())
        mb.addAction(act_style)
        self.addAction(act_style)

        m_export = mb.addMenu("导出图片")
        act_export = QAction("导出当前绘图区…", self)
        act_export.setShortcut(QKeySequence("Ctrl+S"))
        act_export.setToolTip("导出当前绘图区为图片")
        act_export.triggered.connect(self.export_image)
        m_export.addAction(act_export)
        self.addAction(act_export)
        act_batch = QAction("批量导出图片…", self)
        act_batch.setToolTip("每个绘图区的每个子图各导出一张图片")
        act_batch.triggered.connect(lambda: self.batch_export_images())
        m_export.addAction(act_batch)
        self.addAction(act_batch)

        m_view = mb.addMenu("视图")
        # 撤销/重做不进菜单，只靠快捷键：QAction 仍挂在窗口上，Ctrl+Z /
        # Ctrl+Shift+Z 才能生效；菜单里不放，视图菜单就只剩两项显隐开关。
        act_undo = QAction("撤销", self)
        act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        act_undo.triggered.connect(self.undo)
        self.addAction(act_undo)
        act_redo = QAction("重做", self)
        act_redo.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        act_redo.triggered.connect(self.redo)
        self.addAction(act_redo)
        self.act_side = QAction("左栏（文件 / 工作区）", self)
        self.act_side.setCheckable(True)
        self.act_side.setChecked(True)
        self.act_side.setShortcut(QKeySequence("F9"))
        self.act_side.setToolTip("显示/隐藏左侧面板，快捷键 F9")
        self.act_side.toggled.connect(self._toggle_side_panel)
        m_view.addAction(self.act_side)
        self.addAction(self.act_side)       # 让 F9 在窗口范围内生效

        self.act_bottom = QAction("底栏（AB 区间统计）", self)
        self.act_bottom.setCheckable(True)
        self.act_bottom.setChecked(False)
        self.act_bottom.setShortcut(QKeySequence("F10"))
        self.act_bottom.setToolTip("显示/隐藏底部统计面板，快捷键 F10")
        self.act_bottom.toggled.connect(self._toggle_bottom_panel)
        m_view.addAction(self.act_bottom)
        self.addAction(self.act_bottom)

        # 界面主题：互斥勾选，选完立即生效并写进偏好文件（下次启动沿用）
        m_view.addSeparator()
        m_theme = m_view.addMenu("界面主题")
        self._theme_acts: dict[str, QAction] = {}
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        for key in cvtheme.theme_names():
            act = QAction(cvtheme.theme_label(key), self)
            act.setCheckable(True)
            act.setChecked(key == THEME_NAME)
            act.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            self._theme_group.addAction(act)
            m_theme.addAction(act)
            self._theme_acts[key] = act

        # 语言：互斥勾选，即时生效（无需重启），写进偏好下次沿用
        m_lang = m_view.addMenu(i18n.t("语言"))
        self._lang_acts: dict[str, QAction] = {}
        self._lang_group = QActionGroup(self)
        self._lang_group.setExclusive(True)
        for key, label in (("zh", "中文"), ("en", "English")):
            act = QAction(i18n.t(label), self)
            act.setCheckable(True)
            act.setChecked(key == i18n.LANG)
            act.triggered.connect(lambda _c=False, k=key: self.set_language(k))
            self._lang_group.addAction(act)
            m_lang.addAction(act)
            self._lang_acts[key] = act

        m_help = mb.addMenu("帮助")
        act_about = QAction(f"关于 {APP_NAME}", self)
        act_about.triggered.connect(self._show_about)
        m_help.addAction(act_about)

    def _show_about(self) -> None:
        """关于框：版本号取自 APP_VERSION，与 exe 属性、安装包同源。"""
        box = QMessageBox(self)
        box.setWindowTitle(f"关于 {APP_NAME}")
        box.setIconPixmap(_app_icon().pixmap(64, 64))
        box.setTextFormat(Qt.RichText)
        box.setText(
            f"<b style='font-size:15px'>{APP_NAME}</b> "
            f"<span style='color:#888'>v{APP_VERSION}</span><br><br>"
            "<span style='color:#888'>PySide6 + pyqtgraph 实现；"
            "CSV / 文本 / Excel 导入，多子图对比、AB 游标统计、频谱、"
            "3D 正交投影、时间点与书签标记。</span>")
        box.setStandardButtons(QMessageBox.Ok)
        box.button(QMessageBox.Ok).setText("关闭")
        box.exec()

    def set_theme(self, name: str) -> None:
        """切换界面主题：立即生效、写进偏好文件，下次启动沿用。"""
        key = apply_theme(name, QApplication.instance(), self)
        save_settings(theme=key)
        act = self._theme_acts.get(key)
        if act is not None:
            act.setChecked(True)
        self._hint.setText(i18n.t(f"界面主题：{cvtheme.theme_label(key)}"))

    def _protect_data_texts(self) -> None:
        """把当前所有数据列名/组名/图例名登记为"永不翻译"。

        这些是用户数据，不是界面文案；即便恰好与词典 key 同名（如列名"日期"、
        "范围"），也必须在切换语言时保持原样，否则筛选/选轴会按翻后的名字找列。
        """
        texts: list[str] = []
        for g in self._groups:
            texts.extend(g.header)
            texts.append(g.tag)
            texts.append(g.short)
            texts.extend(s.name for s in g.series)
            texts.extend(s.legend for s in g.series if s.legend)
        for a in self.areas():
            for sp in a.subplots:
                if sp.title_text:
                    texts.append(sp.title_text)
                if sp.x_title:
                    texts.append(sp.x_title)
                if sp.y_title:
                    texts.append(sp.y_title)
        # 先清空再重建：移除文件/改列名后，旧列名不能继续被永久豁免翻译，
        # 否则集合只增不减（M4），且恰好与新界面文案同名的旧列名会漏翻。
        i18n.clear_protected()
        i18n.protect(texts)

    def set_language(self, lang: str) -> None:
        """切换界面语言：即时生效（重译当前窗口），写进偏好下次沿用。

        只动经过 i18n 的文本——数据列名、文件名、图例、自定义标题不受影响。
        对话框与右键菜单由全局 Show 过滤器在弹出时各自重译。
        """
        i18n.set_lang(lang)
        self._protect_data_texts()      # 数据列名即便与词典 key 相同也不翻
        # 重译主窗口整棵控件树（菜单、按钮、标签、表头、combo、tooltip…）
        i18n.retranslate_tree(self)
        # 语言菜单当前语言条目文字同步（English 两种语言下都一样，中文会变）
        for key, label in (("zh", "中文"), ("en", "English")):
            act = self._lang_acts.get(key)
            if act is not None:
                act.setText(i18n.t(label))
                act.setChecked(key == i18n.LANG)
        # 标题栏与状态栏提示
        self.setWindowTitle(i18n.t(APP_TITLE))
        self._hint.setText(i18n.t("界面语言：中文" if i18n.LANG == "zh"
                                  else "Interface language: English"))

    def refresh_theme(self) -> None:
        """把当前主题刷到窗口里所有常驻控件（画布、图标、文件树）。"""
        for area in self.areas():
            area.refresh_theme()
        _restyle_glyph_buttons(self, FG)
        self.btn_up.setIcon(_glyph_icon("up", 15, FG))
        self.btn_browse.setIcon(_glyph_icon("folder", 15, FG))
        try:
            self._refresh_files()      # 文件树的文件夹/文件图标用当前灰阶重画
        except Exception:
            pass
        self.update()

    def _toggle_side_panel(self, on: bool) -> None:
        self.side_panel.setVisible(on)

    def _toggle_bottom_panel(self, on: bool) -> None:
        self.bottom_panel.setVisible(on)
        if getattr(self, "_bottom_sync", False):
            # 程序自己收起（关游标）不算"用户关的"，下次开 A-B 仍会自动弹
            return
        self._bottom_hidden_by_user = not on

    # -- 底部 AB 统计面板 ----------------------------------------------
    def _build_bottom_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("bottomPanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(10, 6, 10, 10)
        lay.setSpacing(4)

        head = QHBoxLayout()
        cap = QLabel("AB 区间统计")
        cap.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        head.addWidget(cap)
        self.ab_info = QLabel("")
        self.ab_info.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        head.addWidget(self.ab_info, 1)

        # 均方根误差需要真值，而且**每条曲线各设各的**：点开一张表逐条选
        self.truth_info = QLabel("")
        self.truth_info.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        head.addWidget(self.truth_info)
        self.btn_truth = QPushButton("真值…")
        self.btn_truth.setObjectName("flatBtn")
        self.btn_truth.setFixedHeight(24)
        self.btn_truth.setToolTip(
            "为每条曲线分别设定 RMSE（均方根误差）的参考真值：\n"
            "不设 / 手动输入常量 / 选数据里的某一列"
        )
        self.btn_truth.clicked.connect(self._open_truth_dialog)
        head.addWidget(self.btn_truth)

        self.btn_export_stats = QPushButton("导出统计")
        self.btn_export_stats.setObjectName("flatBtn")
        self.btn_export_stats.setFixedHeight(24)
        self.btn_export_stats.setToolTip("把当前 AB 统计表导出为 CSV（可用 Excel 打开）")
        self.btn_export_stats.clicked.connect(lambda: self.export_ab_stats())
        head.addWidget(self.btn_export_stats)
        lay.addLayout(head)

        self.ab_table = QTableWidget(0, len(AB_COLUMNS))
        self.ab_table.setHorizontalHeaderLabels([i18n.t(c) for c, _ in AB_COLUMNS])
        self.ab_table.verticalHeader().setVisible(False)
        self.ab_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.ab_table.setAlternatingRowColors(True)
        self.ab_table.setMinimumHeight(110)
        self.ab_table.setMaximumHeight(260)
        self.ab_table.horizontalHeader().setStretchLastSection(False)
        lay.addWidget(self.ab_table, 1)
        panel.setMaximumHeight(300)
        return panel

    def _on_ab_stats(self, rows) -> None:
        """接收某个绘图区的 AB 统计：只显示当前绘图区的那一份。"""
        if self.sender() is not None and self.sender() is not self.area():
            return
        a = self.area()
        if rows is None:
            self._hide_bottom_panel()
            return
        rows = list(rows or [])
        self._fill_ab_table(rows)
        if rows and a is not None and a.ab_on:
            kind = rows[0]["xkind"]
            bj = bool(rows[0].get("bj"))
            donly = bool(rows[0].get("date_only"))
            self.ab_info.setText(i18n.t(
                f"A = {_fmt_ab_x(a.ab_a, kind, bj, donly)}    B = {_fmt_ab_x(a.ab_b, kind, bj, donly)}"
                f"    间隔 {_fmt_ab_span(abs(a.ab_b - a.ab_a), kind)}"
                f"    {len(rows)} 条曲线"
            ))
            if not self.act_bottom.isChecked() and not self._bottom_hidden_by_user:
                self.act_bottom.setChecked(True)
            self._sync_truth_ui(a)
        elif not rows:
            self.ab_info.setText("开启绘图区头部的「AB 分析」后，这里给出区间统计")

    def _hide_bottom_panel(self) -> None:
        """无游标时收起底栏（不记成"用户手动关的"，下次开 A-B 还会自动弹）。"""
        self._fill_ab_table([])
        self.ab_info.setText("")
        if self.act_bottom.isChecked():
            self._bottom_sync = True
            try:
                self.act_bottom.setChecked(False)
            finally:
                self._bottom_sync = False

    def _sync_truth_ui(self, area) -> None:
        """底栏「真值…」按钮的提示：当前有几条曲线设了真值。"""
        if not hasattr(self, "truth_info"):
            return
        if area is None:
            self.truth_info.setText("")
            return
        n = len([k for k, v in area.truth_modes.items() if v and v[0] != "none"])
        total = len(area.ab_curve_list())
        self.truth_info.setText(i18n.t(f"{n}/{total} 条设了真值") if total else "")

    def _open_truth_dialog(self) -> None:
        """每条曲线各自的真值。"""
        a = self.area()
        if a is None:
            return
        curves = a.ab_curve_list()
        if not curves:
            self._flash("先画曲线、打开 AB 分析，再设真值", 5000)
            return
        dlg = TruthDialog(curves, a.filter_columns(), a.truth_modes, self)
        if dlg.exec() != QDialog.Accepted:
            return
        a.truth_modes = dlg.modes()
        a._ab_update()
        self._sync_truth_ui(a)

    @staticmethod
    def _ab_row_values(d: dict) -> list:
        """AB 统计字典 → Excel 行（时间列保持可读字符串，数值列保留数字）。"""
        bj = bool(d.get("bj"))
        donly = bool(d.get("date_only"))
        kind = d["xkind"]
        return [_ab_field(d, key, for_excel=True, kind=kind, bj=bj, donly=donly)
                for _title, key in AB_COLUMNS]

    def export_report(self, path: str | None = None) -> str | None:
        """一键统计报告：汇总 + 每区 AB 统计 + 区间书签，写入 .xlsx。"""
        if path is None:
            base = os.path.join(self._last_export_dir, "curveview_report.xlsx")
            path, _ = QFileDialog.getSaveFileName(
                self, "导出统计报告", base, "Excel 工作簿 (*.xlsx)")
            if not path:
                return None
            self._last_export_dir = os.path.dirname(path)
        sheets: list[tuple[str, list[list]]] = []
        files = [os.path.basename(g.path) for g in self._groups]
        summary = [["CurveView 统计报告"], [],
                   ["生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
                   ["数据文件", "；".join(files) or "—"],
                   ["组数", len(self._groups)],
                   ["绘图区数", len(self.areas())]]
        summary += [[], ["绘图区", "子图数", "可见曲线", "A/B 区间", "书签数"]]
        for a in self.areas():
            vis = sum(len(sp.canvas.visible_keys()) for sp in a.subplots)
            ab = (f"{_fmt_value(a.ab_a, 3)} … {_fmt_value(a.ab_b, 3)}"
                  if a.ab_on and a.ab_mode == "two" else "—")
            summary.append([a.area_name, len(a.subplots), vis, ab,
                            len(a.ab_bookmarks)])
        sheets.append(("汇总", summary))
        for ai, a in enumerate(self.areas(), start=1):
            old = (a.ab_on, a.ab_mode, a.ab_a, a.ab_b)
            rows: list[list] = []
            if a.ab_on and a.ab_mode == "two":
                rows = [[c for c, _ in AB_COLUMNS]] + [
                    self._ab_row_values(d) for d in a._ab_rows()]
            if rows:
                name = f"AB_{ai}_{a.area_name}"[:31]
                sheets.append((name, rows))
            bm_rows = [["书签", *[c for c, _ in AB_COLUMNS]]]
            for bm in a.ab_bookmarks:
                try:
                    a.ab_a, a.ab_b = float(bm["a"]), float(bm["b"])
                    for d in a._ab_rows():
                        bm_rows.append([bm["name"], *self._ab_row_values(d)])
                except Exception:      # noqa: BLE001
                    pass
            if len(bm_rows) > 1:
                sheets.append((f"书签_{ai}_{a.area_name}"[:31], bm_rows))
            a.ab_on, a.ab_mode, a.ab_a, a.ab_b = old
        try:
            cvxlsx.write_xlsx(path, sheets)
        except (OSError, ValueError) as exc:
            self._flash(f"导出报告失败：{exc}", 8000)
            return None
        self._flash(f"统计报告已导出：{os.path.basename(path)}", 6000)
        return path

    def export_ab_stats(self, path: str | None = None) -> str | None:
        """把 AB 统计表导出成 CSV（原始数值，不做万分隔，Excel 可直接算）。"""
        rows = list(getattr(self, "_ab_rows_cache", []) or [])
        if not rows:
            self._flash("当前没有可导出的 AB 统计（先打开 AB 分析）", 6000)
            return None
        if path is None:
            base = os.path.join(self._last_export_dir, "ab_stats.csv")
            path, _ = QFileDialog.getSaveFileName(
                self, "导出统计结果", base, "CSV (*.csv)")
            if not path:
                return None
            self._last_export_dir = os.path.dirname(path)
        def num(v):
            if v is None:
                return ""
            v = float(v)
            if v != 0 and (abs(v) >= 1e6 or abs(v) < 1e-3):
                return f"{v:.2e}"
            return f"{v:.2f}".rstrip("0").rstrip(".") or "0"
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csvmod.writer(f)
                w.writerow([c for c, _ in AB_COLUMNS])
                for d in rows:
                    bj = bool(d.get("bj"))
                    donly = bool(d.get("date_only"))
                    w.writerow([
                        d["sub"], d["name"],
                        _fmt_ab_x(d["t0"], d["xkind"], bj, donly),
                        _fmt_ab_x(d["t1"], d["xkind"], bj, donly),
                        _fmt_ab_span(d["span"], d["xkind"]),
                        int(d["n"]) if d.get("n") is not None else "",
                        num(d["y0"]), num(d["y1"]), num(d.get("delta")),
                        num(d["vmax"]), num(d["vmin"]),
                        (_fmt_ab_x(d["vmax_x"], d["xkind"], bj, donly)
                         if d.get("vmax_x") is not None else ""),
                        (_fmt_ab_x(d["vmin_x"], d["xkind"], bj, donly)
                         if d.get("vmin_x") is not None else ""),
                        num(d["mean"]), num(d.get("median")), num(d["std"]),
                        num(d.get("p2p")), num(d.get("slope")),
                        num(d.get("rmse")), num(d.get("fdom")),
                        num(d["integ"]),
                    ])
        except OSError as e:
            self._flash(f"导出失败：{e}", 8000)
            return None
        self._flash(f"统计已导出：{os.path.basename(path)}", 6000)
        return path

    def _fill_ab_table(self, rows: list[dict]) -> None:
        self._ab_rows_cache = list(rows)
        t = self.ab_table
        t.setRowCount(len(rows))
        for r, d in enumerate(rows):
            kind = d["xkind"]
            bj = bool(d.get("bj"))
            donly = bool(d.get("date_only"))
            texts = {
                key: str(_ab_field(d, key, for_excel=False,
                                   kind=kind, bj=bj, donly=donly))
                for _title, key in AB_COLUMNS
            }
            for c, (_title, key) in enumerate(AB_COLUMNS):
                item = QTableWidgetItem(texts[key])
                if key not in ("sub", "name"):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(r, c, item)
        if rows:
            self._fit_ab_columns()

    def _fit_ab_columns(self) -> None:
        """列宽铺满表宽：内容比表窄时，把余量补到「曲线」列，右侧不留空白。

        内容本身更宽（21 列挤不下）时保持内容宽度，让横向滚动条出现——
        强行压缩会把数字截成省略号，比留个滚动条更难读。
        """
        t = self.ab_table
        t.resizeColumnsToContents()
        avail = t.viewport().width()
        if avail <= 0:
            return
        n = t.columnCount()
        widths = [t.columnWidth(c) for c in range(n)]
        total = sum(widths)
        if total <= 0:
            return
        delta = avail - total
        if delta > 0:
            # 余量按各列宽度等比摊开：只撑「曲线」一列会在表中间留一条大缝
            acc = 0
            for c in range(n - 1):
                add = int(delta * widths[c] / total)
                t.setColumnWidth(c, widths[c] + add)
                acc += add
            t.setColumnWidth(n - 1, widths[-1] + (delta - acc))
        # 内容比表宽（窄窗口 + 21 列）时保持内容宽度，让它出横向滚动条：
        # 硬压列宽会把曲线名/数字挤成两行，比滚动条更难读


    # -- 绘图区管理 ----------------------------------------------------
    def add_area(self, name: str | None = None, rows: int = 1, cols: int = 1) -> PlotArea:
        self._record_undo()
        self._area_seq += 1
        area = PlotArea(name or i18n.t(f"绘图区 {self._area_seq}"), rows, cols)
        area.changed.connect(self._on_area_changed)
        area.ab_stats.connect(self._on_ab_stats)
        area.set_groups(self._groups)
        self.tabs.addTab(area, area.area_name)
        # 绘图区的切换/新增/关闭/改名走头部工具条（tab 栏已并入那一行）
        area.area_combo.activated.connect(
            lambda i: self.tabs.setCurrentIndex(i))
        area.btn_prev_area.clicked.connect(lambda: self._cycle_area(-1))
        area.btn_next_area.clicked.connect(lambda: self._cycle_area(1))
        area.btn_add_area.clicked.connect(lambda: self.add_area())
        self._mark_dirty()
        area.btn_copy.clicked.connect(lambda: self.copy_area_image())
        area.btn_close_area.clicked.connect(
            lambda _=False, a=area: self._close_area(self.tabs.indexOf(a)))
        area.area_combo.customContextMenuRequested.connect(
            lambda pos, a=area: self._area_menu(a, pos))
        self.tabs.setCurrentWidget(area)
        area.set_active(area.subplots[0] if area.subplots else None)
        self._sync_area_selectors()
        return area

    def areas(self) -> list[PlotArea]:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def area(self) -> PlotArea | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, PlotArea) else None

    def subplot(self) -> SubPlot | None:
        a = self.area()
        return a.active if a else None

    def _sync_area_selectors(self) -> None:
        """让每个绘图区头部下拉保持三件事：条目、当前项、能否关闭。"""
        areas = self.areas()
        names = [a.area_name for a in areas]
        cur = self.tabs.currentIndex()
        for a in areas:
            cb = a.area_combo
            if [cb.itemText(i) for i in range(cb.count())] != names:
                cb.clear()
                cb.addItems(names)
            if cb.currentIndex() != cur:
                cb.setCurrentIndex(cur)
            a.btn_close_area.setEnabled(len(areas) > 1)

    def _area_menu(self, area: PlotArea, pos) -> None:
        m = self._build_area_menu(area)
        m.exec(area.area_combo.mapToGlobal(pos))

    def _cycle_area(self, delta: int) -> None:
        """‹/› 单击循环切绘图区：下拉要点两次（展开+选），箭头一下就切。"""
        n = self.tabs.count()
        if n > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + delta) % n)

    def _build_area_menu(self, area: PlotArea) -> QMenu:
        """下拉框上的右键菜单：改名挪到这儿（原来靠双击 tab）。"""
        m = QMenu(self)
        m.addAction("重命名本绘图区…",
                    lambda: self._rename_area(self.tabs.indexOf(area)))
        m.addAction("新建绘图区", lambda: self.add_area())
        act = m.addAction("关闭本绘图区",
                          lambda: self._close_area(self.tabs.indexOf(area)))
        act.setEnabled(self.tabs.count() > 1)
        return m

    def copy_subplot_to_new_area(self, sp) -> "PlotArea":
        """把某个子图（含勾选、横轴、样式、数据范围、筛选、游标、3D）复制成新绘图区。"""
        # 源绘图区要按子图去找：调用时当前页未必是它（比如刚看过频谱页）
        src = getattr(sp, "owner_area", None) or self.area()
        area = self.add_area(f"{sp.display_name()} 放大", 1, 1)
        area.set_layout(1, 1, confirm=False)
        new_sp = area.subplots[0]
        new_sp.set_style(replace(sp.pstyle))
        if src is not None:
            area.apply_filter_rules([replace(r) for r in src.filter_rules])
        if sp.x_sel:
            new_sp.set_x(sp.x_sel)
        new_sp.visible = set(sp.canvas.visible_keys())
        new_sp.hidden_keys = set(sp.hidden_keys)
        new_sp.view_mode = sp.view_mode
        new_sp.stack = sp.stack
        new_sp.indep_keys = set(sp.indep_keys)
        new_sp.refresh()
        new_sp.canvas.set_annotations(sp.canvas.annotation_state())
        # 纵向范围照搬，放大后一眼就是同一段数据
        (_x0, _x1), (y0, y1) = sp.canvas.getPlotItem().vb.viewRange()
        try:
            new_sp.canvas.getPlotItem().vb.setYRange(y0, y1, padding=0)
        except (TypeError, ValueError):
            pass
        if sp._in_3d and sp._3d_cols:
            new_sp._show_3d(*sp._3d_cols)
        if src is not None and src.ab_on:
            area.set_ab_mode(src.ab_mode)
            area.set_ab(src.ab_a, src.ab_b)
        area.set_active(new_sp)
        self.tabs.setCurrentWidget(area)
        self._flash(f"已复制到新绘图区：{area.area_name}", 5000)
        return area

    def _close_area(self, idx: int) -> None:
        self._record_undo()
        if self.tabs.count() <= 1:
            self._flash("至少保留一个绘图区", 4000)
            return
        w = self.tabs.widget(idx)
        self.tabs.removeTab(idx)
        w.setParent(None)
        w.deleteLater()
        self._sync_area_selectors()
        self._on_area_changed()

    def _on_tab_changed(self, _i: int) -> None:
        self._sync_area_selectors()
        self._on_area_changed()
        # 底栏跟着当前绘图区换：这个区开着 AB 就重算一份；没开就清空提示
        a = self.area()
        self._sync_truth_ui(a)
        if a is not None and a.ab_on:
            a._emit_ab_stats()
        else:
            self._fill_ab_table([])
            self.ab_info.setText("开启绘图区头部的「AB 分析」后，这里给出区间统计")

    def _rename_area(self, idx: int) -> None:
        """改名入口：头部下拉的右键菜单。名字会进导出文件名。"""
        w = self.tabs.widget(idx)
        if not isinstance(w, PlotArea):
            return
        text, ok = QInputDialog.getText(self, "重命名绘图区", "名称：", text=w.area_name)
        if ok and text.strip():
            w.area_name = text.strip()
            self.tabs.setTabText(idx, w.area_name)
            self._sync_area_selectors()

    def _on_area_changed(self) -> None:
        """活动子图/内容变了：工作区勾选状态与列表面板要跟着换。"""
        self._mark_dirty()
        # 高亮是"在某一格里提亮某条"，换了格子就不该延续（旧 key 可能根本不在新格里）
        if self.subplot() is not getattr(self, "_hl_owner", None):
            self._hl_owner = self.subplot()
            self._hl_key = None
        if self._tree_dirty:
            # 勾选是自己点出来的：树上的状态本来就是最新的，重建一遍等于
            # 白扔滚动位置、还会把正被回调引用的 QTreeWidgetItem 删掉。
            return
        self._rebuild_tree()

    # -- 样式对话框 ----------------------------------------------------
    def open_style_dialog(self, prefer: SubPlot | None = None) -> None:
        a = self.area()
        if a is None:
            return
        sp = prefer or a.active or (a.subplots[0] if a.subplots else None)
        if sp is None:
            return
        pts = sp.canvas.visible_point_count()
        # 三档范围各数一遍"当前可视范围"里的点数：对话框里换范围时提示要
        # 跟着变，确定时也按选中的那一档判断要不要取消标记。
        scope_targets = {
            "sub": [sp],
            "area": list(a.subplots),
            "all": [x for ar in self.areas() for x in ar.subplots],
        }
        scope_pts = {k: sum(t.canvas.visible_point_count() for t in v)
                     for k, v in scope_targets.items()}
        dlg = StyleDialog(sp.pstyle, self, points=pts, scope_points=scope_pts)
        if dlg.exec() != QDialog.Accepted:
            return
        style = dlg.result_style()
        scope = dlg.scope_value()
        total = scope_pts.get(scope, pts)
        dense = bool(style.marks) and total > MARK_POINT_MAX
        # 超上限不再把开关悄悄关掉：画不画交给画布按视野实时判断，
        # 缩到点数够少的地方标记会自己回来。
        if scope == "sub":
            sp.set_style(style)
        elif scope == "area":
            a.apply_style(style)
        else:
            for ar in self.areas():
                ar.apply_style(style)
        if dense:
            self._flash(
                f"当前视野约 {total:,} 个点，超过标记上限 {MARK_POINT_MAX:,}，"
                f"这一屏先不画标记（放大后自动恢复）",
                9000,
            )
            return
        self._flash(
            f"样式已更新（{ {'sub':'当前子图','area':'整个绘图区','all':'所有绘图区'}[scope] }）",
            5000,
        )

    def _autoscale_active(self) -> None:
        sp = self.subplot()
        if sp:
            sp.autoscale()

    # -- 工作目录 ------------------------------------------------------
    def set_workdir(self, path: str) -> bool:
        path = (path or "").strip().strip('"')
        if not path:
            return False
        if not os.path.isdir(path):
            self._flash(f"目录不存在：{path}", 8000)
            self.path_edit.setText(self._workdir)
            return False
        self._workdir = os.path.normpath(path)
        self.path_edit.setText(self._workdir)
        self.path_edit.setCursorPosition(0)   # 长路径默认显示开头更符合直觉
        self._refresh_files()
        self._update_up_btn()
        return True

    def _update_up_btn(self) -> None:
        """已经在盘符根目录时，↑ 没有去处，置灰比点了没反应好。"""
        btn = getattr(self, "btn_up", None)
        if btn is None:
            return
        parent = os.path.dirname(self._workdir.rstrip("\\/"))
        btn.setEnabled(bool(parent) and os.path.normcase(parent) != os.path.normcase(self._workdir))

    def _refresh_files(self) -> None:
        """列出工作目录：文件夹在上，文件在下。"""
        self.file_tree.clear()
        try:
            with os.scandir(self._workdir) as it:
                entries = list(it)
        except OSError as exc:
            self._flash(f"读目录失败：{exc}", 8000)
            return

        dirs: list[str] = []
        files: list[tuple[str, int, float]] = []
        for e in entries:
            try:
                if e.is_dir():
                    dirs.append(e.name)
                elif e.is_file():
                    st = e.stat()       # 一次 stat 拿全：大小和修改时间都要用
                    files.append((e.name, st.st_size, st.st_mtime))
            except OSError:
                continue            # 单个条目读不到（权限/被占用）不该拖垮整张列表
        dirs.sort(key=str.lower)
        files.sort(key=lambda r: r[0].lower())

        loaded = {os.path.normcase(os.path.abspath(g.path)) for g in self._groups}
        n_data = 0

        for name in dirs:
            p = os.path.join(self._workdir, name)
            it = QTreeWidgetItem([name, "", ""])
            it.setIcon(0, _glyph_icon("folder", 15))
            it.setData(0, Qt.UserRole, p)
            it.setData(0, Qt.UserRole + 1, "dir")
            it.setToolTip(0, f"{name}\n{p}\n双击进入该目录")
            self.file_tree.addTopLevelItem(it)

        for name, size, mtime in files:
            p = os.path.join(self._workdir, name)
            ok = os.path.splitext(name)[1].lower() in DATA_EXTS
            is_loaded = os.path.normcase(os.path.abspath(p)) in loaded
            if ok:
                n_data += 1
            # 文件名照原样显示：以前会剥掉同目录的公共前缀并在前面加"…"，
            # 结果列表里全是半截名字，找文件时反而对不上。
            it = QTreeWidgetItem([name, _human_size(size), _short_mtime(mtime)])
            it.setTextAlignment(2, int(Qt.AlignRight | Qt.AlignVCenter))
            it.setIcon(0, _glyph_icon("data" if ok else "other", 15,
                                      FG_MUTED if ok else FG_FAINT))
            it.setData(0, Qt.UserRole, p)
            it.setData(0, Qt.UserRole + 1, "data" if ok else "other")
            tip = f"{name}\n{p}\n修改时间：{_full_mtime(mtime)}"
            if not ok:
                tip += "\n不是数据文件，双击不载入"
            elif is_loaded:
                tip += "\n已载入"
            it.setToolTip(0, tip)
            it.setToolTip(2, _full_mtime(mtime))
            if not ok:
                for c in (0, 1, 2):
                    it.setForeground(c, QBrush(QColor(FG_FAINT)))
            else:
                # 普通数据文件用主题前景色（默认黑在换主题时会露馅）；
                # 大小与时间做次要信息，压暗一档
                it.setForeground(0, QBrush(QColor(FG)))
                it.setForeground(1, QBrush(QColor(FG_MUTED)))
                it.setForeground(2, QBrush(QColor(FG_MUTED)))
                if is_loaded:
                    # 已在工作区：整行加粗 + 强调色，比原来那个 "● " 前缀干净
                    f = it.font(0)
                    f.setBold(True)
                    it.setFont(0, f)
                    it.setForeground(0, QBrush(QColor(ACCENT)))
            self.file_tree.addTopLevelItem(it)

        if not dirs and not files:
            self._flash(f"{self._workdir} 是空目录", 4000)
        elif not n_data and not dirs:
            self._flash(f"{self._workdir} 下没有可载入的数据文件（"
                        + "/".join(x.lstrip(".") for x in DATA_EXTS) + "）", 6000)

    def _on_path_enter(self) -> None:
        self.set_workdir(self.path_edit.text())

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择工作目录", self._workdir)
        if d:
            self.set_workdir(d)

    def _go_up(self) -> None:
        parent = os.path.dirname(self._workdir.rstrip("\\/"))
        if parent and parent != self._workdir:
            self.set_workdir(parent)

    def _load_selected_files(self) -> None:
        paths = []
        skipped = 0
        for it in self.file_tree.selectedItems():
            if it.data(0, Qt.UserRole + 1) != "data":
                skipped += 1
                continue
            p = it.data(0, Qt.UserRole)
            if p:
                paths.append(p)
        if not paths:
            self._flash("选中项里没有可载入的数据文件", 5000)
            return
        if skipped:
            self._flash(f"已跳过 {skipped} 个文件夹/非数据文件", 3000)
        self.load_paths(paths)

    def _open_file_item(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        path = item.data(0, Qt.UserRole)
        if not path:
            return
        kind = item.data(0, Qt.UserRole + 1)
        if kind == "dir":
            self.set_workdir(path)
        elif kind == "data":
            self.load_paths([path])
        else:
            self._flash(f"{os.path.basename(path)}：不是数据文件，"
                        f"只支持 " + "/".join(x.lstrip(".") for x in DATA_EXTS), 6000)

    # -- 文件区右键 ----------------------------------------------------
    def _on_file_menu(self, pos) -> None:
        self._build_file_menu(pos).exec(self.file_tree.viewport().mapToGlobal(pos))

    def _build_file_menu(self, pos) -> QMenu:
        """右键菜单：最常干的事是"去资源管理器里看看这个目录"。"""
        m = QMenu(self.file_tree)
        it = self.file_tree.itemAt(pos)
        if it is not None and it.data(0, Qt.UserRole + 1) == "dir":
            p = it.data(0, Qt.UserRole)
            m.addAction("打开此文件夹", lambda: self._reveal_path(p))
            m.addSeparator()
        m.addAction("在资源管理器中打开工作目录",
                    lambda: self._reveal_path(self._workdir))
        return m

    def _reveal_path(self, path: str) -> None:
        try:
            os.startfile(path)          # Windows
        except OSError as exc:
            self._flash(f"打开失败：{exc}", 8000)

    def _select_file_in_tree(self, path: str) -> None:
        target = os.path.normcase(os.path.abspath(path))
        for i in range(self.file_tree.topLevelItemCount()):
            it = self.file_tree.topLevelItem(i)
            p = it.data(0, Qt.UserRole)
            if p and os.path.normcase(os.path.abspath(p)) == target:
                self.file_tree.setCurrentItem(it)
                return

    # -- 载入 / 移除 ----------------------------------------------------
    def _choose_columns(self, path: str, header: list[str],
                        remembered: list[str] | None = None
                        ) -> tuple[bool, set[str] | None]:
        """列数超过阈值时让用户选列；返回 (是否继续, keep)。

        remembered: 工程里记下的列选择——有则直接用、不弹框（M2）。
        载入工程（self._loading）时也一律不弹框：宁可全载入，也不能在
        无人值守的载入流程里卡一个模态对话框。
        """
        if len(header) <= COLUMN_PICK_THRESHOLD:
            return True, None
        if remembered:
            # 只保留仍存在于文件里的列（列被删/改名时优雅降级）
            valid = set(remembered) & set(header)
            if valid:
                return True, valid
        if getattr(self, "_loading", False):
            return True, None
        # 选列时把等待光标收掉，否则对话框里鼠标一直转圈
        had_wait = QApplication.overrideCursor() is not None
        if had_wait:
            QApplication.restoreOverrideCursor()
        try:
            dlg = ColumnSelectDialog(header, path, self)
            if dlg.exec() != QDialog.Accepted:
                return False, None
            sel = set(dlg.selected_columns())
        finally:
            if had_wait:
                QApplication.setOverrideCursor(Qt.WaitCursor)
        if not sel:
            self._flash(f"{os.path.basename(path)}：没有选择任何列，已跳过", 6000)
            return False, None
        return True, sel

    def load_paths(self, paths: list[str],
                   keeps: dict[str, list[str]] | None = None) -> None:
        """载入若干文件，追加到工作区（同名同路径的会替换，不产生重复）。

        keeps: 路径(normcase abs) → 该文件的列选择。工程载入时传入，跳过宽表
        列选择弹框并还原当时的选择（优化项 M2）；普通打开数据文件不传。
        """
        self._record_undo()
        ok, failed = 0, []
        keeps = keeps or {}
        old_exprs = {os.path.abspath(g.path): list(g.exprs)
                     for g in self._groups if g.exprs}
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in paths:
                try:
                    hdr = peek_columns(p)
                    pkey = os.path.normcase(os.path.abspath(p))
                    remembered = keeps.get(pkey)
                    go_on, keep = self._choose_columns(p, hdr, remembered=remembered)
                    if not go_on:
                        failed.append(f"{os.path.basename(p)}：已取消列选择")
                        continue
                    g = load_group(p, self._next_uid(), keep)
                    if keep is not None:
                        g.kept_columns = [c for c in hdr if c in keep]
                    for dname, dexpr in old_exprs.get(os.path.abspath(p), []):
                        try:
                            self._append_derived(g, dname, dexpr)
                        except ValueError:
                            pass
                except (ValueError, OSError) as exc:
                    failed.append(str(exc))
                    continue
                key = os.path.normcase(os.path.abspath(p))
                self._groups = [
                    old for old in self._groups
                    if os.path.normcase(os.path.abspath(old.path)) != key
                ]
                self._groups.append(g)
                ok += 1
        finally:
            QApplication.restoreOverrideCursor()

        if ok:
            self._retag_groups()
            self._assign_colors()
            # 新载入的一组默认全不选：只把新曲线从各子图里清掉，不动别的
            for a in self.areas():
                a.set_groups(self._groups)
                for sp in a.subplots:
                    sp.visible = {k for k in sp.visible if self._alive(k)}
                    sp.hidden_keys &= {s.key for g in self._groups for s in g.series}
            self._rebuild_tree()
            self._refresh_files()
            self._protect_data_texts()               # 列名/组名登记为"永不翻译"
            self._sync_truth_ui(self.area())         # 新列可以当选真值
            QTimer.singleShot(0, self._autoscale_active)
            n = sum(len(s) for g in self._groups for s in g.series)
            self._mark_dirty()
            self._flash(
                f"已载入 {ok} 个文件，工作区共 {len(self._groups)} 组 / "
                f"{_fmt_count(n)} 点，默认全不选",
                9000,
            )
        if failed:
            self._flash("载入失败：" + "；".join(failed[:2]), 12000)
        if not self._groups:
            self.setWindowTitle(APP_TITLE)

    def _alive(self, key: str) -> bool:
        return any(s.key == key for g in self._groups for s in g.series)

    def _next_uid(self) -> str:
        self._uid += 1
        return f"g{self._uid}"

    def _assign_colors(self) -> None:
        """给列名分配颜色，顺手补上默认标记形状（两条一起区分"这是哪条"）。"""
        used = set(self._color_of.values())
        for g in self._groups:
            # 同一份数据里形状不重样；用户改过的颜色/形状一律不动，只补空的
            used_marks = {s.mark for s in g.series if s.mark}
            for s in g.series:
                k = s.name.lower()
                if k not in self._color_of:
                    pick = next((c for c in PALETTE if c not in used), None)
                    if pick is None:
                        pick = PALETTE[len(self._color_of) % len(PALETTE)]
                    self._color_of[k] = pick
                    used.add(pick)
                s.color = self._color_of[k]
                if not s.mark:
                    s.mark = next((m for m in _MARK_CYCLE if m not in used_marks),
                                  _MARK_CYCLE[0])
                    used_marks.add(s.mark)

    def _retag_groups(self) -> None:
        """给每组算显示名：用文件名原样；重名的才补父目录区分。

        以前会先剥掉所有文件名的公共前缀（"2026-05-12_flight" 之类），
        省了宽度却把名字弄成了半截；现在照原名显示，只有真重名
        （a/d/x.csv 与 b/d/x.csv）才加"（父目录）"和后缀编号。
        """
        base = [g.short for g in self._groups]
        dup = {b for b in base if base.count(b) > 1}
        used: set[str] = set()
        for g, b in zip(self._groups, base):
            tag = b
            if b in dup:
                parent = os.path.basename(os.path.dirname(g.path)) or "?"
                tag = f"{b}（{parent}）"
            while tag in used:            # 父目录也重名（a/d/x.csv 与 b/d/x.csv）
                i = 2
                while f"{tag} {i}" in used:
                    i += 1
                tag = f"{tag} {i}"
            used.add(tag)
            g.tag = tag

    def remove_group(self, uid: str) -> None:
        self._record_undo()
        self._groups = [g for g in self._groups if g.uid != uid]
        alive = {s.key for g in self._groups for s in g.series}
        self._hl_key = None
        self._retag_groups()
        for a in self.areas():
            a.set_groups(self._groups)
            for sp in a.subplots:
                sp.visible &= alive
                sp.hidden_keys &= alive
                sp.indep_keys &= alive          # 失效曲线的独立轴标记一并清掉
                sp.refresh()
            # 真值模式按 area 存，键是曲线 key；失效 key 不清理会让底栏
            # 「N 条设了真值」分子 > 分母（与 apply_curve_config 的对照清理一致）
            for key in [k for k in a.truth_modes if k not in alive]:
                a.truth_modes.pop(key, None)
        self._rebuild_tree()
        self._refresh_files()
        if not self._groups:
            for a in self.areas():
                for sp in a.subplots:
                    sp.visible.clear()
                    sp.hidden_keys.clear()
                    sp.canvas.clear_data()
                    sp.canvas.set_x_axis("index", "序号")

    def clear_all(self) -> None:
        """清空整个工作区（数据、色板、所有子图）。"""
        self._groups.clear()
        self._color_of.clear()          # 清空后重新开始分配，避免色号越用越偏
        self._hl_key = None
        for a in self.areas():
            a.set_groups([])
            a.truth_modes.clear()               # 清空工作区时真值/独立轴状态一并归零
            for sp in a.subplots:
                sp.visible.clear()
                sp.hidden_keys.clear()
                sp.indep_keys.clear()
                sp.canvas.clear_data()
                sp.canvas.set_x_axis("index", "序号")
        self.tree.clear()
        self.btn_fold.setEnabled(False)
        self._readout.setText("—")
        self.setWindowTitle(APP_TITLE)
        self._refresh_files()
        self._mark_dirty()
        self._flash("工作区已清空", 4000)

    # -- 工作区树 ------------------------------------------------------
    def _rebuild_tree(self) -> None:
        """树上的勾选状态始终等于「当前活动子图」的可见集合。"""
        self._tree_rebuilding = True
        self._tree_rebuild_until = time.monotonic() + 0.15
        sp = self.subplot()
        vis = sp.visible if sp is not None else set()
        self._syncing = True
        try:
            self.tree.clear()
            for g in self._groups:
                arrow = "▸" if self._ws_folded else "▾"
                top = QTreeWidgetItem([i18n.t(f"{arrow} {g.tag}  ({len(g.series)} 列)")])
                top.setFlags(top.flags() & ~Qt.ItemIsUserCheckable)
                top.setData(0, Qt.UserRole, ("group", g.uid))
                top.setToolTip(0, f"{g.path}\n双击展开/收起该组")
                f = top.font(0)
                f.setBold(True)
                top.setFont(0, f)
                top.setToolTip(0, f"{g.path}\nX 轴：{group_x_label(g)}\n"
                                   "右键可改 X 轴数据列；双击展开/收起")
                self.tree.addTopLevelItem(top)
                # 不单列"X 轴数据列"提示行：直接把被选作 X 轴的那一列图标
                # 画成"色块 + X"，标记不显眼但一眼能认出来。
                if g.x_col == X_INDEX:
                    x_idx = None
                elif getattr(g, "x_col", X_AUTO) in ("", X_AUTO):
                    x_idx = g.x_idx
                else:
                    x_idx = next((i for i, n in g.x_any if n == g.x_col), None)
                for s in g.series:
                    ch = QTreeWidgetItem([s.name])
                    ch.setFlags(ch.flags() | Qt.ItemIsUserCheckable)
                    ch.setData(0, Qt.UserRole, ("series", s.key))
                    ch.setCheckState(0, Qt.Checked if s.key in vis else Qt.Unchecked)
                    ch.setToolTip(
                        0,
                        f"{len(s)} 点，范围 {s.lo:.6g} ~ {s.hi:.6g}",
                    )
                    pm = QPixmap(14, 14)
                    pm.fill(QColor(s.color))
                    if s.idx == x_idx:
                        # 不画 X（像"这列有问题"），画一个迷你坐标轴：横线+竖线+两个箭头
                        painter = QPainter(pm)
                        painter.setRenderHint(QPainter.Antialiasing)
                        light = QColor(s.color).lightness() > 150
                        pen = QPen(QColor("#111111" if light else "#ffffff"), 1.6)
                        pen.setCapStyle(Qt.RoundCap)
                        painter.setPen(pen)
                        painter.drawLine(3, 11, 3, 3)
                        painter.drawLine(3, 11, 11, 11)
                        painter.drawLine(3, 3, 1, 6)
                        painter.drawLine(3, 3, 5, 6)
                        painter.drawLine(11, 11, 8, 9)
                        painter.drawLine(11, 11, 8, 13)
                        painter.end()
                        ch.setToolTip(0, ch.toolTip(0) + "\n当前用作 X 轴（右键组名可改）")
                    ch.setIcon(0, QIcon(pm))
                    top.addChild(ch)
                top.setExpanded(not self._ws_folded)
        finally:
            self._syncing = False
        self.btn_fold.setEnabled(bool(self._groups))
        self._apply_filter(self.filter.text())
        self._tree_rebuilding = False

    # -- 每份数据的统一横轴 --------------------------------------------
    def _group_by_uid(self, uid: str):
        return next((g for g in self._groups if g.uid == uid), None)

    def _ask_group_x(self, uid: str) -> None:
        """改某份数据的统一横轴（列表与「设置横轴」同形：可搜索 + 滚动）。"""
        g = self._group_by_uid(uid)
        if g is None:
            return
        items = group_x_choices(g)
        dlg = AxisDialog(items, getattr(g, "x_col", X_AUTO), self)
        dlg.setWindowTitle(f"X 轴数据列 — {g.tag}")
        if dlg.exec() == QDialog.Accepted:
            self._set_group_x(uid, dlg.selected)

    def _set_group_x(self, uid: str, sel: str) -> None:
        """设定某份数据的统一横轴，并让**没自定义横轴**的子图跟着换。"""
        g = self._group_by_uid(uid)
        if g is None or not set_group_x(g, sel):
            return
        if sel == X_AUTO:
            self._flash(f"{g.tag}：横轴恢复为自动时间列", 5000)
        else:
            self._flash(f"{g.tag}：横轴 = {group_x_label(g)}"
                        + ("（北京时间，按 hh:mm:ss 显示）" if _is_bj_time_col(sel) else ""),
                        5000)
        for a in self.areas():
            if g not in a._groups:
                continue
            # 只重切"跟随自动"的格子；自定义横轴的格子原样不动
            for sp in a.subplots:
                if sp.x_sel == X_AUTO:
                    sp.refresh()
            a.rescale_ab()          # 换了横轴单位，A/B 要按新轴重设
        self._rebuild_tree()

    def _on_group_fold_changed(self, item: QTreeWidgetItem) -> None:
        """展开/折叠后更新组名前的三角形（用文字，不占缩进）。"""
        data = item.data(0, Qt.UserRole)
        if not data or data[0] != "group":
            return
        g = self._group_by_uid(data[1])
        if g is None:
            return
        arrow = "▾" if item.isExpanded() else "▸"
        item.setText(0, i18n.t(f"{arrow} {g.tag}  ({len(g.series)} 列)"))

    def _toggle_fold_all(self) -> None:
        """一键折叠 / 展开工作区里所有文件分组。"""
        self._ws_folded = not self._ws_folded
        # 动态设的文本要过 i18n.t()：否则 Show 过滤器之后才触发的折叠切换
        # 会把按钮文字写回中文，英文态残留（同树 item tooltip 的成因）。
        self.btn_fold.setText(i18n.t("全部展开" if self._ws_folded else "全部折叠"))
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(not self._ws_folded)

    def _apply_filter(self, text: str) -> None:
        key = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            shown = 0
            for j in range(top.childCount()):
                ch = top.child(j)
                hide = bool(key) and key not in ch.text(0).lower()
                ch.setHidden(hide)
                shown += 0 if hide else 1
            top.setHidden(shown == 0)

    def _on_tree_changed(self, item: QTreeWidgetItem, _col: int) -> None:
        if self._syncing:
            return
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        sp = self.subplot()
        if sp is None:
            return
        kind, ident = data
        if kind != "series":
            return
        win = self.window()
        # 树重建后的程序性 itemChanged 不记撤销；用户操作不受时间窗影响。
        if time.monotonic() >= getattr(win, "_tree_rebuild_until", 0.0):
            if hasattr(win, "_record_undo"):
                win._record_undo()
        self._syncing = True
        try:
            if item.checkState(0) == Qt.Checked:
                sp.visible.add(ident)
                # 加进来的曲线如果形状和本格已有的撞了，先让它空出一个位置
                sp._ensure_mark(ident)
            else:
                sp.visible.discard(ident)
        finally:
            self._syncing = False
        # 勾选状态已经在树上改好了，refresh 引发的 changed 不必再把整棵树重建
        self._tree_dirty = True
        try:
            sp.refresh_later()
        finally:
            self._tree_dirty = False
        # 刚点过树（在绘图区以外）→ 高亮已被收起。这一下改的正是这格的
        # 内容，把它亮回来算是动作反馈，也知道曲线画去了哪里。
        a = self.area()
        if a is not None:
            a._ab_update()       # 加/减曲线后底栏统计必须跟着变
            if sp is a.active and not a._glow:
                a.set_active(sp)

    def _on_tree_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.UserRole)
        if not data or data[0] != "series":
            return
        key = data[1]
        self._hl_key = None if key == self._hl_key else key
        sp = self.subplot()
        self._hl_owner = sp
        if sp is not None:
            sp.canvas.set_highlight(self._hl_key)
        self._flash(f"高亮：{item.text(0)}（再双击取消）" if self._hl_key else "", 2500)

    def _build_tree_menu(self, pos) -> QMenu | None:
        """工作区右键菜单（构建与弹出分开：测试可以只建菜单、不弹模态框）。"""
        item = self.tree.itemAt(pos)
        data = item.data(0, Qt.UserRole) if item is not None else None
        if item is not None and data and data[0] == "series":
            return None
        menu = QMenu(self)
        if item is None:
            menu.addAction("清空整个工作区…", self._ask_clear_all)
            return menu
        if data and data[0] == "group":
            g = self._group_by_uid(data[1])
            menu.addAction("重新载入该文件", lambda: self.reload_group(g))
            menu.addAction("自定义数据…", lambda: self.open_derived_dialog(g))
            menu.addAction("设置 X 轴数据列…", lambda: self._ask_group_x(data[1]))
            menu.addAction("从工作区移除该文件", lambda: self.remove_group(data[1]))
            act = menu.addAction("恢复为自动时间列",
                                 lambda: self._set_group_x(data[1], X_AUTO))
            act.setEnabled(g is not None and getattr(g, "x_col", X_AUTO) != X_AUTO)
            return menu
        return menu

    def _ask_clear_all(self) -> None:
        if QMessageBox.question(
            self, "清空工作区", "移除全部已载入的数据？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes:
            self._record_undo()
            self.clear_all()

    def _on_tree_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        data = item.data(0, Qt.UserRole) if item is not None else None
        if data and data[0] == "series":
            # 右键曲线直接弹样式窗（原来还要多点一次菜单项）
            self._edit_curve_style(data[1])
            return
        menu = self._build_tree_menu(pos)
        if menu is None:
            return
        act = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if act is not None and act.text() == "清空整个工作区…":
            self._ask_clear_all()

    def _edit_curve_style(self, key: str) -> None:
        """改一条曲线的颜色/线型/数据点形状。Series 是全局共享的，改完全部绘图区一起刷新。"""
        s = next((s for g in self._groups for s in g.series if s.key == key), None)
        if s is None:
            return
        dlg = CurveStyleDialog(s.name, s.color, s.lstyle, self, mark=s.mark)
        if dlg.exec() != QDialog.Accepted:
            return
        s.color, s.lstyle = dlg.result_style()
        s.mark = dlg.result_mark()
        # 签名里带颜色/线型，refresh 会自动重喂这几条；别的曲线不受影响
        for a in self.areas():
            for sp in a.subplots:
                if key in sp.visible:
                    sp.refresh()
        self._rebuild_tree()      # 树上那一格的颜色图标跟着换

    # -- 打开 / 导出 ----------------------------------------------------
    # -- 工程：保存 / 载入绘图设置 --------------------------------------
    def _series_ref_of_key(self, key: str):
        for g in self._groups:
            for s in g.series:
                if s.key == key:
                    return [os.path.abspath(g.path), s.name]
        return None

    def _key_for_ref(self, ref):
        try:
            path, name = ref[0], ref[1]
        except (TypeError, IndexError):
            return None
        ap = os.path.abspath(str(path))
        for g in self._groups:
            if os.path.abspath(g.path) == ap:
                s = next((s for s in g.series if s.name == name), None)
                if s is not None:
                    return s.key
        return None

    def _style_kw(self, d) -> dict:
        """工程文件里的样式字典 → PlotStyle 关键字（忽略未知字段，向前兼容）。"""
        names = {f.name for f in fields(PlotStyle)}
        kw = {k: v for k, v in (d or {}).items() if k in names}
        if getattr(self, "_proj_version", 2) < 2 and "line_width" in kw:
            try:
                kw["line_width"] = float(kw["line_width"]) / 3.0
            except (TypeError, ValueError):
                kw.pop("line_width", None)
        return kw

    def _subplot_dict(self, sp) -> dict:
        (x0, x1), (y0, y1) = sp.canvas.getPlotItem().vb.viewRange()
        return {
            "x": sp.x_sel,
            # 三个标题都要存：标题是"这张图叫什么"，丢了等于白命名
            "title": sp.title_text,
            "x_title": getattr(sp, "x_title", ""),
            "y_title": getattr(sp, "y_title", ""),
            "visible": [r for k in sp.visible
                        if (r := self._series_ref_of_key(k))],
            # 隐藏但仍属于本子图的曲线：不画，但下次开对话框还在表里
            "hidden": [r for k in sp.hidden_keys
                       if (r := self._series_ref_of_key(k))],
            "xrange": [float(x0), float(x1)],
            "yrange": [float(y0), float(y1)],
            "style": asdict(sp.pstyle),
            "indep": [ref for k in sp.indep_keys
                      if (ref := self._series_ref_of_key(k))],
            "annotations": sp.canvas.annotation_state(),
            "view": sp.view_mode,
            "stack": bool(sp.stack),
            "3d": list(sp._3d_cols) if (sp._in_3d and sp._3d_cols) else None,
        }

    def _area_dict(self, a: "PlotArea") -> dict:
        truth = []
        for k, mode in a.truth_modes.items():
            ref = self._series_ref_of_key(k)
            if ref:
                truth.append([ref, [mode[0], mode[1]]])
        return {
            "name": a.area_name, "rows": a.rows, "cols": a.cols,
            "row_counts": a.row_counts, "col_counts": a.col_counts,
            "style": asdict(a.default_style),
            # v56：整区一套跨源规则 + 依据数据源 + 计算时的横轴
            "filter": [{"col": r.col, "op": r.op, "v1": r.v1, "v2": r.v2}
                       for r in a.filter_rules],
            "filter_source": a._filter_source_path,
            "filter_x": a._filter_x_sel,
            "ab": {"on": bool(a.ab_on), "mode": a.ab_mode,
                   "a": float(a.ab_a), "b": float(a.ab_b)},
            "bookmarks": [dict(b) for b in a.ab_bookmarks],
            "events": [dict(e) for e in a.event_marks],
            "truth": truth,
            "derived": getattr(a, "derived", None),
            "subplots": [self._subplot_dict(sp) for sp in a.subplots],
            # 收起的子图也要存：恢复布局时原样放回
            "parked": [self._subplot_dict(sp) for sp in a._parked],
            "active": (a.subplots.index(a.active)
                       if a.active in a.subplots else 0),
        }

    @staticmethod
    def _replace_paths(obj, mapping: dict[str, str]):
        """递归把工程 JSON 里的旧绝对路径替换成新路径。"""
        if isinstance(obj, str):
            ap = os.path.normcase(os.path.abspath(obj)) if obj else obj
            return mapping.get(ap, obj)
        if isinstance(obj, list):
            return [MainWindow._replace_paths(v, mapping) for v in obj]
        if isinstance(obj, dict):
            return {k: MainWindow._replace_paths(v, mapping) for k, v in obj.items()}
        return obj

    def _project_dict(self) -> dict:
        # 逐条曲线的颜色/线型/点形状：键（uid/idx）每次载入都会变，只能按"文件+列名"记
        series = [{"group": os.path.abspath(g.path), "name": s.name,
                   "color": s.color, "lstyle": s.lstyle, "mark": s.mark,
                   "legend": s.legend, "xsel": s.xsel}
                  for g in self._groups for s in g.series]
        return {
            "app": "curveview", "version": 3,
            "files": [os.path.abspath(g.path) for g in self._groups],
            # M2：宽表（>200 列）用户选过的列要随工程存下来，否则重新载入时
            # 既弹选择框又丢列选择。g.header 已是裁剪后的列名，原样记录。
            # 用 list of dict 而非 dict，让 _replace_paths 能随文件搬迁改 path。
            "column_keeps": [
                {"path": os.path.abspath(g.path), "cols": list(g.header)}
                for g in self._groups if getattr(g, "kept_columns", None)
            ],
            "series": series,
            "derived_exprs": [
                {"group": os.path.abspath(g.path), "name": name, "expr": expr}
                for g in self._groups for name, expr in g.exprs],
            "processed": [
                {"group": os.path.abspath(g.path), **rec}
                for g in self._groups for rec in g.processed],
            "current": self.tabs.currentIndex(),
            "window": self._window_state(),
            "areas": [self._area_dict(a) for a in self.areas()],
        }

    def _window_state(self) -> dict:
        g = self.geometry()
        return {
            "x": g.x(), "y": g.y(), "w": g.width(), "h": g.height(),
            "max": self.isMaximized(),
            "side": self.side_panel.isVisible(),
            "bottom": self.bottom_panel.isVisible(),
            "hsplit": self._split.sizes(),
            "vsplit": self._vsplit.sizes(),
            "side_split": self._side_vsplit.sizes(),
            "workdir": self._workdir,
        }

    def _apply_window_state(self, st: dict | None) -> None:
        if not st:
            return
        try:
            w, h = int(st.get("w", 0)), int(st.get("h", 0))
        except (TypeError, ValueError):
            w = h = 0
        if w >= 480 and h >= 320:
            av = QApplication.primaryScreen().availableGeometry()
            x = int(st.get("x", av.left() + 40))
            y = int(st.get("y", av.top() + 40))
            x = max(av.left(), min(x, av.right() - 240))
            y = max(av.top(), min(y, av.bottom() - 160))
            self.resize(w, h)
            self.move(x, y)
        for key, split in (("hsplit", self._split), ("vsplit", self._vsplit),
                           ("side_split", self._side_vsplit)):
            sizes = st.get(key)
            if sizes and len(sizes) == 2:
                split.setSizes([max(0, int(v)) for v in sizes])
        if "side" in st:
            self.act_side.setChecked(bool(st["side"]))
        if "bottom" in st:
            self.act_bottom.setChecked(bool(st["bottom"]))
        if st.get("workdir") and os.path.isdir(st["workdir"]):
            self.set_workdir(st["workdir"])
        if st.get("max"):
            self.showMaximized()

    def _apply_series_styles(self, data: dict) -> None:
        for rec in (data.get("series") or []):
            ap = os.path.abspath(str(rec.get("group", "")))
            for g in self._groups:
                if os.path.abspath(g.path) != ap:
                    continue
                s = next((s for s in g.series if s.name == rec.get("name")), None)
                if s is not None:
                    if rec.get("color"):
                        s.color = str(rec["color"])
                    if rec.get("lstyle") in _LS2QT:
                        s.lstyle = str(rec["lstyle"])
                    if rec.get("mark") in _MARK_KEYS:
                        s.mark = str(rec["mark"])
                    if "legend" in rec:
                        s.legend = str(rec["legend"] or "")
                    if "xsel" in rec:
                        s.xsel = rec["xsel"]

    def collect_export_series(self, scope: str = "area",
                              ab_only: bool = False) -> list[dict]:
        """收集要导出的曲线：去重、带上各自的时间/数值数组和 X 轴类型。"""
        areas = self.areas() if scope == "all" else (
            [self.area()] if self.area() is not None else [])
        out: list[dict] = []
        seen: set[str] = set()
        for area in areas:
            ab = None
            if ab_only and area.ab_on and area.ab_mode == "two":
                ab = (min(area.ab_a, area.ab_b), max(area.ab_a, area.ab_b))
            sps = area.subplots if scope in ("area", "all") else (
                [area.active] if area.active in area.subplots else [])
            for sp in sps:
                for key in sp.canvas.visible_keys():
                    if key in seen:
                        continue
                    pair = sp.canvas._data.get(key)
                    if pair is None or pair[0].size == 0:
                        continue
                    g = next((g for g in self._groups
                              if any(s.key == key for s in g.series)), None)
                    if g is None:
                        continue
                    ser = next((s for s in g.series if s.key == key), None)
                    if ser is None:
                        continue
                    _arr, kind, xlabel = g.x_arr(resolve_x(g, sp._eff_xsel(ser)))
                    seen.add(key)
                    out.append({
                        "label": f"{g.short}/{ser.name}",
                        "group": g.short, "name": ser.name,
                        "x": pair[0], "y": pair[1], "kind": kind,
                        "xlabel": xlabel, "ab": ab,
                    })
        return out

    @staticmethod
    def _fmt_export_x(v: float, kind: str) -> str:
        if kind == "time":
            dt = datetime.fromtimestamp(float(v), tz=timezone.utc)
            return dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return f"{float(v):.10g}"

    def write_data_csv(self, path: str, series: list[dict]) -> None:
        """写 CSV：按第一条曲线的时间对齐，其余曲线线性插值。"""
        def clip(s: dict) -> tuple[np.ndarray, np.ndarray]:
            x = np.asarray(s["x"], dtype=float)
            y = np.asarray(s["y"], dtype=float)
            ab = s.get("ab")
            if ab:
                m = (x >= ab[0]) & (x <= ab[1])
                x, y = x[m], y[m]
            if x.size >= 2 and not bool(np.all(np.diff(x) >= 0)):
                order = np.argsort(x)
                x, y = x[order], y[order]
            return x, y

        data = [(s, *clip(s)) for s in series]
        data = [(s, x, y) for s, x, y in data if x.size]
        if not data:
            raise ValueError("没有可导出的数据点")
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csvmod.writer(f)
            base_s, base_x, _base_y = data[0]
            w.writerow([base_s["xlabel"] or "时间"]
                       + [s["label"] for s, _x, _y in data])
            interp: list[np.ndarray] = []
            for s, x, y in data:
                if x.size >= 2 and x.size == y.size:
                    vals = np.interp(base_x, x, y, left=np.nan, right=np.nan)
                else:
                    vals = np.full(base_x.shape, np.nan)
                interp.append(vals)
            for i, xv in enumerate(base_x):
                w.writerow([self._fmt_export_x(xv, base_s["kind"])]
                           + [("" if not np.isfinite(v) else f"{float(v):.10g}")
                              for v in (col[i] for col in interp)])

    def export_data(self, path: str | None = None, scope: str | None = None,
                    ab_only: bool = False) -> str | None:
        """导出选中曲线数据：默认弹选项框，再选保存路径。"""
        if scope is None:
            a = self.area()
            has_ab = bool(a is not None and a.ab_on and a.ab_mode == "two")
            dlg = ExportDataDialog(has_ab, self)
            if dlg.exec() != QDialog.Accepted:
                return None
            scope, ab_only = dlg.options()
        if path is None:
            base = os.path.join(self._last_export_dir, "曲线数据.csv")
            path, _ = QFileDialog.getSaveFileName(
                self, "导出数据", base, "CSV (*.csv);;所有文件 (*)")
            if not path:
                return None
        if not path.lower().endswith(".csv"):
            path += ".csv"
        series = self.collect_export_series(scope, ab_only)
        if not series:
            self._flash("没有可导出的曲线（先勾选曲线）", 6000)
            return None
        try:
            self.write_data_csv(path, series)
        except (OSError, ValueError) as e:
            self._flash(f"导出失败：{e}", 8000)
            return None
        self._last_export_dir = os.path.dirname(path)
        self._flash(f"数据已导出：{os.path.basename(path)}"
                    f"（{len(series)} 条曲线）", 7000)
        return path

    @staticmethod
    def _safe_name(text: str, fallback: str) -> str:
        name = re.sub(r'[\\/:*?"<>|\s]+', "_", (text or "").strip())
        name = name.strip("_")
        return name[:60] or fallback

    def batch_export_images(self, folder: str | None = None, fmt: str = "png",
                            scale: float = 2.0) -> list[str] | None:
        """按 绘图区/子图 批量出图，文件名自动带区名与子图名。"""
        if folder is None:
            fmt, ok = QInputDialog.getItem(
                self, "批量导出图片", "图片格式：",
                ["PNG", "PDF", "SVG", "JPEG"], 0, False)
            if not ok:
                return None
            fmt = fmt.lower()
            folder = QFileDialog.getExistingDirectory(
                self, "选择导出文件夹", self._last_export_dir)
            if not folder:
                return None
        fmt = (fmt or "png").lower()
        if fmt == "jpeg":
            fmt = "jpg"
        made: list[str] = []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for a in self.areas():
                a.set_export_mode(True)
                try:
                    for i, sp in enumerate(a.subplots):
                        base = "_".join(x for x in (
                            self._safe_name(a.area_name, "area"),
                            f"{i + 1:02d}",
                            self._safe_name(sp.display_name(), f"sub{i + 1}"),
                        ) if x)
                        path = os.path.join(folder, f"{base}.{fmt}")
                        if fmt in ("svg", "pdf"):
                            self._render_vector(sp, path, fmt)
                        else:
                            img = self._render_widget(sp, scale=scale)
                            if img is not None:
                                self._save_image(img, path, fmt)
                        if os.path.exists(path):
                            made.append(path)
                finally:
                    a.set_export_mode(False)
        finally:
            QApplication.restoreOverrideCursor()
        if not made:
            self._flash("没有导出任何图片", 6000)
            return None
        self._last_export_dir = folder
        self._flash(f"批量导出完成：{len(made)} 张图 → {folder}", 9000)
        return made

    def reload_group(self, g: Group | None) -> None:
        """重新读同一文件：保留颜色/线型、可见曲线、派生/处理定义。"""
        if g is None or not os.path.exists(g.path):
            self._flash("数据文件不存在，无法重新载入", 6000)
            return
        keep = {n for n in g.header if n}
        old_style = {s.name: (s.color, s.lstyle, s.mark, s.xsel, s.legend)
                     for s in g.series}
        exprs = list(g.exprs)
        processed = list(g.processed)
        try:
            ng = load_group(g.path, g.uid, keep)
        except (ValueError, OSError) as exc:
            self._flash(f"重新载入失败：{exc}", 8000)
            return
        for s in ng.series:
            if s.name in old_style:
                s.color, s.lstyle, s.mark, s.xsel, s.legend = old_style[s.name]
        for name, expr in exprs:
            try:
                self._append_derived(ng, name, expr)
            except ValueError:
                pass
        ng.processed = processed
        idx = self._groups.index(g)
        self._groups[idx] = ng
        self._retag_groups()
        for a in self.areas():
            a.set_groups(self._groups)
        self._rebuild_tree()
        self._refresh_files()
        self._mark_dirty()
        self._flash(f"已重新载入：{os.path.basename(g.path)}", 6000)

    def relocate_data(self, folder: str | None = None) -> int:
        """把工作区里缺失的数据文件按文件名重定位到新目录。"""
        if not self._groups:
            return 0
        if folder is None:
            folder = QFileDialog.getExistingDirectory(
                self, "数据目录", os.path.dirname(self._groups[0].path))
        if not folder or not os.path.isdir(folder):
            return 0
        found = 0
        for g in self._groups:
            if os.path.exists(g.path):
                continue
            cand = os.path.join(folder, os.path.basename(g.path))
            if os.path.exists(cand):
                g.path = os.path.abspath(cand)
                found += 1
        if found:
            for a in self.areas():
                a.set_groups(self._groups)
            self._rebuild_tree()
            self._refresh_files()
            self._mark_dirty()
            self._flash(f"已重定位 {found} 个数据文件", 6000)
        else:
            self._flash("在所选目录里没有找到同名文件", 6000)
        return found

    def _append_derived(self, g: Group, name: str, expr: str) -> str:
        """算表达式并追加成新列（不刷新 UI，供载入工程/重载文件用）。"""
        arr = _eval_derived(g, expr)
        base = (name or "").strip() or f"派生{len(g.header) + 1}"
        base = re.sub(r"\s+", " ", base)
        uniq, k = base, 2
        while uniq in g.header:
            uniq = f"{base}_{k}"
            k += 1
        g.header.append(uniq)
        g.num.append(arr)
        g.exprs.append((uniq, expr))
        # 自定义列也是数值列，同样能当横轴：加进 x_any 才会出现在
        # 「统一横轴 / X 轴」候选项里，resolve_x 也认得它（不更新会退回默认轴）。
        # 注意日期列在 x_any 里带"（日期）"后缀，自定义列不解析日期，直接用列名。
        g.x_any.append((len(g.num) - 1, uniq))
        g._xcache.clear()          # 横轴按列缓存，列数变了清掉重建
        build_series(g)
        return uniq

    def add_derived_column(self, g: Group | None, name: str, expr: str,
                           activate: bool = True) -> str:
        """从 UI 新建自定义数据：重算工作区/树，并默认画到当前子图。"""
        self._record_undo()
        if g is None:
            raise ValueError("没有可用的数据组")
        col = self._append_derived(g, name, expr)
        for a in self.areas():
            a.set_groups(self._groups)
        self._assign_colors()
        self._rebuild_tree()
        key = f"{g.uid}/{len(g.num) - 1}"
        sp = self.subplot()
        if activate and sp is not None:
            sp.visible.add(key)
            sp.refresh()
        self._mark_dirty()
        self._flash(f"已添加自定义数据：{col}", 6000)
        return key

    def _append_processed_group(self, src: Group, col: int, name: str,
                                method: str, p1: float, p2: float,
                                record: bool = True) -> Group | None:
        """对一列做滤波/平滑/重采样，结果作为新的数据组（有自己的 X）。"""
        if not (0 <= col < len(src.num)) or src.num[col] is None:
            return None
        x, kind, xlabel = src.x_arr(src.x_idx)
        y = src.num[col]
        m = np.isfinite(y) & (np.isfinite(x) if kind != "index" else True)
        if m.sum() < 2:
            return None
        x2, y2 = cvprocess.apply(y[m], x[m], method, p1, p2)
        if y2.size < 2:
            return None
        base = (name or "").strip() or f"{src.header[col]} {method}"
        uniq, k = base, 2
        while any(s.name == uniq for s in src.series):
            uniq = f"{base}_{k}"
            k += 1
        uid = self._next_uid()
        g = Group(uid=uid, path=src.path, short=f"{src.short} [{uniq}]",
                  rows=int(y2.size), header=[xlabel, uniq],
                  num=[x2, y2], times={}, candidates=[(0, xlabel)],
                  x_any=[(0, xlabel)], x_idx=0, x_kind=kind,
                  x_label=xlabel, streamed=True)
        color = self._color_of.get(uniq.lower(), PALETTE[len(self._groups) % len(PALETTE)])
        # num = [x, y]：Series.idx 必须指到 y（1），指到 0 会画成 x-x 的直线，
        # 看起来就像"永远在处理 SysTime"。
        g.series = [Series(key=f"{uid}/1", uid=uid, idx=1, name=uniq, y=y2,
                           color=color, lstyle="solid",
                           lo=float(np.nanmin(y2)), hi=float(np.nanmax(y2)))]
        g._xcache[0] = (x2, kind, xlabel)
        if record:
            src.processed.append({"col": int(col), "name": uniq, "method": method,
                                  "p1": float(p1), "p2": float(p2)})
        self._groups.append(g)
        self._retag_groups()
        self._assign_colors()
        for a in self.areas():
            a.set_groups(self._groups)
        self._rebuild_tree()
        self._mark_dirty()
        return g

    def process_group_column(self, src: Group | None, col: int, name: str,
                             method: str, p1: float, p2: float = 0.0,
                             activate: bool = True) -> Group | None:
        self._record_undo()
        if src is None:
            return None
        g = self._append_processed_group(src, col, name, method, p1, p2)
        if g is None:
            return None
        sp = self.subplot()
        if activate and sp is not None:
            sp.visible.add(g.series[0].key)
            sp.refresh()
        self._flash(f"已生成处理曲线：{g.series[0].name}", 6000)
        return g

    def _apply_processed(self, data: dict) -> None:
        for rec in data.get("processed") or []:
            ap = os.path.abspath(str(rec.get("group", "")))
            src = next((g for g in self._groups
                        if os.path.abspath(g.path) == ap), None)
            if src is None:
                continue
            try:
                self._append_processed_group(
                    src, int(rec.get("col", 0)), str(rec.get("name", "")),
                    str(rec.get("method", "lowpass")),
                    float(rec.get("p1", 0)), float(rec.get("p2", 0)),
                    record=False)
            except (ValueError, TypeError):
                continue
        for a in self.areas():
            a.set_groups(self._groups)

    def open_derived_dialog(self, group: Group | None = None) -> None:
        if not self._groups:
            self._flash("先载入数据再建自定义数据", 5000)
            return
        if group is None:
            a = self.area()
            group = a.data_source_of(a.active) if a is not None else None
        if group is None:
            group = self._groups[0]
        dlg = DerivedDialog(self._groups, self._groups.index(group), self)
        if dlg.exec() != QDialog.Accepted:
            return
        g = dlg.group()
        if dlg.mode() == "process":
            col, name, method, p1, p2 = dlg.process_values()
            self.process_group_column(g, col, name, method, p1, p2)
            return
        try:
            self.add_derived_column(g, dlg.name_edit.text(),
                                    dlg.expr_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "自定义数据", str(exc))

    def _apply_derived_exprs(self, data: dict) -> None:
        recs = data.get("derived_exprs") or []
        if not recs:
            return
        for rec in recs:
            ap = os.path.abspath(str(rec.get("group", "")))
            g = next((g for g in self._groups
                      if os.path.abspath(g.path) == ap), None)
            if g is None:
                continue
            try:
                self._append_derived(g, str(rec.get("name", "")),
                                     str(rec.get("expr", "")))
            except ValueError:
                continue
        for a in self.areas():
            a.set_groups(self._groups)

    def save_project(self, path: str | None = None) -> str | None:
        """把文件列表 + 布局 + 数据范围 + AB 区间 + 颜色线型存成工程文件。"""
        if not self._groups:
            self._flash("还没有数据可存", 5000)
            return None
        if path is None:
            base = os.path.join(self._last_export_dir, "curveview.cvproj.json")
            path, _ = QFileDialog.getSaveFileName(
                self, "保存绘图设置", base, "曲线工程 (*.json);;所有文件 (*)")
            if not path:
                return None
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._project_dict(), f, ensure_ascii=False, indent=2)
        except OSError as e:
            self._flash(f"保存失败：{e}", 8000)
            return None
        self._project_path = path
        self._last_export_dir = os.path.dirname(path)
        self._dirty = False
        _remove_recovery()
        self._flash(f"绘图设置已保存：{os.path.basename(path)}", 6000)
        return path

    def _reset_for_project(self) -> None:
        """载入工程前清场：只留一个空绘图区、清掉旧数据。"""
        while self.tabs.count() > 1:
            self.tabs.removeTab(self.tabs.count() - 1)
        self._groups = []
        self._uid = 0
        self._color_of.clear()
        self._hl_key = None
        first = self.areas()[0]
        first.set_layout(1, 1, confirm=False)
        first.set_groups([])

    def _apply_subplot_state(self, sp, sd: dict) -> None:
        st = sd.get("style")
        if st:
            sp.set_style(PlotStyle(**self._style_kw(st)))
        x_sel = sd.get("x")
        if x_sel is not None:
            sp.set_x(x_sel)
        sp.set_titles(sd.get("title", ""), sd.get("x_title", ""),
                      sd.get("y_title", ""))
        sp.canvas.set_annotations(sd.get("annotations") or [])
        sp.view_mode = sd.get("view") if sd.get("view") in ("raw", "norm") else "raw"
        sp.stack = bool(sd.get("stack"))
        sp.indep_keys = {k for k in (self._key_for_ref(r)
                                     for r in sd.get("indep", sd.get("right", []))) if k}
        keys = {self._key_for_ref(r) for r in sd.get("visible", [])}
        sp.visible = {k for k in keys if k}
        hidden = {self._key_for_ref(r) for r in sd.get("hidden", [])}
        sp.hidden_keys = {k for k in hidden if k} - sp.visible
        sp.refresh()
        d3 = sd.get("3d")
        if d3 and len(d3) == 3:
            sp._show_3d(str(d3[0]), str(d3[1]), str(d3[2]))
        xr = sd.get("xrange")
        yr = sd.get("yrange")
        try:
            if xr and len(xr) == 2:
                sp.canvas.getPlotItem().vb.setXRange(float(xr[0]), float(xr[1]),
                                                     padding=0)
            if yr and len(yr) == 2:
                sp.canvas.getPlotItem().vb.setYRange(float(yr[0]), float(yr[1]),
                                                     padding=0)
        except (TypeError, ValueError):
            pass

    def _apply_area_dict(self, a, idx: int, ad: dict) -> None:
        if ad.get("name"):
            a.area_name = ad["name"]
            self.tabs.setTabText(idx, a.area_name)
        rows = int(ad.get("rows", 1))
        cols = int(ad.get("cols", 1))
        rc, cc = ad.get("row_counts"), ad.get("col_counts")
        if rc:
            a.set_row_counts([int(v) for v in rc])
        elif cc:
            a.set_col_counts([int(v) for v in cc])
        else:
            a.set_layout(rows, cols, confirm=False)
        st = ad.get("style")
        if st:
            a.apply_style(PlotStyle(**self._style_kw(st)))
        # 筛选延后到子图状态恢复之后再算：x_sel 可能来自工程
        for sp, sd in zip(a.subplots, ad.get("subplots") or []):
            self._apply_subplot_state(sp, sd)
        for sd in (ad.get("parked") or []):
            sp = a._new_subplot()
            self._apply_subplot_state(sp, sd)
            sp.hide()
            a._parked.append(sp)
        if a.subplots:
            try:
                ai = int(ad.get("active", 0))
            except (TypeError, ValueError):
                ai = 0
            a.set_active(a.subplots[max(0, min(ai, len(a.subplots) - 1))])
        # v56：整区跨源筛选。旧工程 filter_by_src 取第一份非空规则 + 对应源。
        recs = ad.get("filter") or []
        src_path = str(ad.get("filter_source") or "")
        by_src = ad.get("filter_by_src") or {}
        if not recs and by_src:
            for path, rs in by_src.items():
                if rs:
                    recs, src_path = rs, path
                    break
        rules = [FilterRule(r.get("col", ""), r.get("op", "between"),
                            float(r.get("v1", 0.0)), float(r.get("v2", 0.0)))
                 for r in recs if r.get("col")]
        if not src_path and a._groups:
            src_path = os.path.abspath(a._groups[0].path)
        a.filter_rules = _dedupe_rules(rules)
        a._filter_source_path = src_path
        a._filter_x_sel = str(ad.get("filter_x") or
                              (a.subplots[0].x_sel if a.subplots else X_AUTO))
        a._filter_ver += 1
        a._push_filter(a._compute_filter_masks())
        a._sync_filter_btn()

        a.ab_bookmarks = [dict(b) for b in (ad.get("bookmarks") or [])
                          if b.get("name")]
        # 空名字的时间点也要留：名字现在只是"可选标签"，位置才是时间点本体
        a.event_marks = []
        for _e in (ad.get("events") or []):
            try:
                _x = float(_e.get("x", 0.0))
            except (TypeError, ValueError):
                continue
            if np.isfinite(_x):
                _d = dict(_e)
                _d["x"] = _x
                a.event_marks.append(_d)
        a._sync_events_all()
        ab = ad.get("ab") or {}
        if ab.get("on"):
            a.set_ab_mode(str(ab.get("mode") or "two"))
            a.set_ab(float(ab.get("a", a.ab_a)), float(ab.get("b", a.ab_b)))
        else:
            a.set_ab_mode("off")
        tm = {}
        for ref, mode in (ad.get("truth") or []):
            k = self._key_for_ref(ref)
            if k and mode:
                tm[k] = (mode[0], mode[1])
        a.truth_modes = tm
        a._ab_update()

    def _rebuild_derived_area(self, target_idx: int, ad: dict) -> None:
        """频谱这类派生区：按记录的来源参数重新生成一次。"""
        d = ad.get("derived") or {}
        if d.get("kind") != "spectrum":
            return
        areas = self.areas()
        src_idx = int(d.get("source", 0))
        if not (0 <= src_idx < len(areas)):
            return
        src = areas[src_idx]
        if not src.subplots:
            return
        sub_i = max(0, min(int(d.get("sub", 0)), len(src.subplots) - 1))
        src.set_active(src.subplots[sub_i])
        if d.get("x"):
            src.subplots[sub_i].set_x(d["x"])
        ab = d.get("ab")
        if ab and len(ab) == 2:
            src.set_ab_mode("two")
            src.set_ab(float(ab[0]), float(ab[1]))
        before = len(self.areas())
        src.make_spectrum(SpectrumOptions.from_dict(d.get("spectrum")))
        if len(self.areas()) <= before:
            return
        newa = self.areas()[-1]
        if ad.get("name"):
            newa.area_name = ad["name"]
        # 派生区不套"可见曲线"（它的曲线是生成的），只还原样式
        for sp, sd in zip(newa.subplots, ad.get("subplots") or []):
            st = sd.get("style")
            if st:
                sp.set_style(PlotStyle(**self._style_kw(st)))
            yr = sd.get("yrange")
            if yr and len(yr) == 2:
                try:
                    sp.canvas.getPlotItem().vb.setYRange(
                        float(yr[0]), float(yr[1]), padding=0)
                except (TypeError, ValueError):
                    pass
        i = self.tabs.indexOf(newa)
        if i >= 0:
            self.tabs.removeTab(i)
            self.tabs.insertTab(min(target_idx, self.tabs.count()), newa,
                                newa.area_name)

    def _apply_project(self, data: dict) -> None:
        specs = data.get("areas") or []
        normal = [ad for ad in specs if not ad.get("derived")]
        derived = [(i, ad) for i, ad in enumerate(specs) if ad.get("derived")]
        while len(self.areas()) < len(normal):
            self.add_area()
        for idx, ad in enumerate(normal):
            self._apply_area_dict(self.areas()[idx], idx, ad)
        for target_idx, ad in derived:
            self._rebuild_derived_area(target_idx, ad)
        cur = int(data.get("current", 0) or 0)
        self.tabs.setCurrentIndex(max(0, min(cur, self.tabs.count() - 1)))
        self._sync_area_selectors()
        self._apply_window_state(data.get("window"))
        # 工程里 AB 双线是开的：底栏必须回来（窗口状态可能是当时关着的）
        if any(a.ab_on and a.ab_mode == "two" for a in self.areas()):
            self._bottom_hidden_by_user = False
            self.act_bottom.setChecked(True)

    def load_project(self, path: str | None = None,
                     relocate_dir: str | None = None) -> bool:
        """载入工程：重新读数据文件，再把布局/范围/AB/颜色线型还原。"""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "载入绘图设置", self._last_export_dir,
                "曲线工程 (*.json);;所有文件 (*)")
            if not path:
                return False
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            self._flash(f"载入失败：{e}", 8000)
            return False
        raw_files = [p for p in (data.get("files") or []) if p]
        missing = [p for p in raw_files
                   if not os.path.exists(p)]
        if missing:
            if relocate_dir is None:
                relocate_dir = QFileDialog.getExistingDirectory(
                    self, "数据文件已移动，请选择新的数据目录",
                    os.path.dirname(path))
            if relocate_dir and os.path.isdir(relocate_dir):
                found = {}
                for p in missing:
                    cand = os.path.join(relocate_dir, os.path.basename(p))
                    if os.path.exists(cand):
                        found[os.path.normcase(os.path.abspath(p))] =                             os.path.abspath(cand)
                if found:
                    data = self._replace_paths(data, found)
                    raw_files = [found.get(os.path.normcase(os.path.abspath(p)), p)
                                 for p in raw_files]
                    self._flash(f"已重新定位 {len(found)} 个数据文件", 6000)
        files = [p for p in raw_files if p and os.path.exists(p)]
        if not files:
            self._flash("工程文件里记的数据文件都不在了", 9000)
            return False
        self._last_export_dir = os.path.dirname(path)
        self._project_path = path
        # 旧工程（version 1）的线宽是"300=默认"，载入时按 /3 换算成新口径
        try:
            self._proj_version = int(data.get("version", 1))
        except (TypeError, ValueError):
            self._proj_version = 1
        self._loading = True
        try:
            self._reset_for_project()
            # M2：宽表的列选择随工程保存，载入时还原，免弹框且不丢列。
            # column_keeps 的 path 已随 data 一起被 _replace_paths 更新。
            keeps = {
                os.path.normcase(os.path.abspath(rec["path"])): list(rec.get("cols") or [])
                for rec in (data.get("column_keeps") or [])
                if isinstance(rec, dict) and rec.get("path")
            }
            self.load_paths(files, keeps=keeps)
            self._apply_derived_exprs(data)
            self._apply_processed(data)
            self._apply_series_styles(data)
            self._apply_project(data)
        finally:
            self._loading = False
        self._dirty = False
        _remove_recovery()
        self._flash(f"已载入绘图设置：{os.path.basename(path)}", 7000)
        return True

    def open_csv(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "打开数据文件（可多选）", self._workdir,
            "数据文件 (*.csv *.txt *.tsv *.dat *.tab *.xlsx *.xlsm);;所有文件 (*)"
        )
        if not paths:
            return
        self.load_paths(paths)
        d = os.path.dirname(paths[-1])
        if os.path.normpath(d) != self._workdir:
            self.set_workdir(d)
        self._select_file_in_tree(paths[-1])
        self.setWindowTitle(f"{APP_NAME} — {len(self._groups)} 组数据")

    def _render_widget(self, target: QWidget, scale: float = 2.0,
                       margin: int = 14) -> QImage | None:
        """把任意控件按 scale 倍矢量重绘成图片。"""
        # 先让布局落地：祖先自上而下激活，target 自己的几何也才是最终值；
        # 再激活 target 的子树，把子图里的画布一起撑到应有尺寸。
        chain: list[QWidget] = []
        node: QWidget | None = target
        while node is not None:
            chain.append(node)
            node = node.parentWidget()
        for anc in reversed(chain):
            lay = anc.layout()
            if lay is not None:
                lay.activate()
        _activate_tree(target)

        w, h = max(1, target.width()), max(1, target.height())
        if w < MIN_EXPORT_W or h < MIN_EXPORT_H:
            self._flash(
                f"绘图区只有 {w}×{h}，导出会缺内容：请把窗口或分隔条拉大后再导",
                9000,
            )
            return None
        img = QImage(
            int(round((w + margin * 2) * scale)),
            int(round((h + margin * 2) * scale)),
            QImage.Format_ARGB32,
        )
        img.fill(QColor(PLOT_BG))
        p = QPainter(img)
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            p.scale(scale, scale)
            # 子图是普通 QWidget（内含 QGraphicsView）：painter + QPoint 重载
            # 才能吃到 p.scale 的放大倍率；传 QRectF 会直接 TypeError。
            target.render(p, QPoint(margin, margin))
        finally:
            p.end()
        if not _edge_is_clean(img):
            # 外圈被画到了，说明内容比画布大——出图会缺边，宁可不留白边也先提醒
            self._flash("导出图边缘有内容溢出，若有缺边请调大窗口后重导", 9000)
        return img

    def _render_plot(self, widget: QWidget | None = None, scale: float = 2.0,
                     margin: int = 14) -> QImage | None:
        """导出整个绘图区（body 里的全部子图）。"""
        a = self.area()
        target = widget or (a.body if a else self)
        if a is not None:
            a.set_export_mode(True)
        try:
            return self._render_widget(target, scale, margin)
        finally:
            if a is not None:
                a.set_export_mode(False)

    def _ask_save_path(self, stem: str) -> tuple[str, str] | None:
        """问路径 + 定格式；用户取消返回 None。"""
        raster = {bytes(f).decode().lower() for f in QImageWriter.supportedImageFormats()}
        filters = [
            (t, f) for t, f in EXPORT_FILTERS
            if f in raster or (f == "svg" and HAVE_SVG) or f == "pdf"
        ]
        if not filters:
            self._flash("当前环境没有可用的图片写入器", 8000)
            return None
        default = os.path.join(self._last_export_dir, f"{stem}.{filters[0][1]}")
        path, chosen = QFileDialog.getSaveFileName(
            self, "导出图片", default, ";;".join(t for t, _ in filters)
        )
        if not path:
            return None
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext in _EXT2FMT:
            return path, _EXT2FMT[ext]
        # 没写扩展名（或写了不支持的）：按对话框选中的格式补上
        fmt = _filter_ext(chosen) or filters[0][1]
        return f"{path}.{fmt}", fmt

    def _save_image(self, img: QImage, path: str, fmt: str) -> bool:
        try:
            if not img.save(path, fmt.upper()):
                raise OSError("写入失败")
        except OSError as exc:
            self._flash(f"导出失败：{exc}", 9000)
            return False
        self._last_export_dir = os.path.dirname(os.path.abspath(path))
        self._flash(
            f"已导出 {os.path.basename(path)}（{fmt.upper()} "
            f"{img.width()}×{img.height()}）", 6000
        )
        return True

    def _render_vector(self, target: QWidget, path: str, fmt: str,
                       margin: int = 14) -> bool:
        """矢量导出（SVG/PDF）：widget 经 QPainter 画进矢量设备。"""
        w, h = target.width(), target.height()
        if fmt == "svg" and not HAVE_SVG:
            self._flash("当前环境没有 QtSvg，无法导出 SVG", 8000)
            return False
        if fmt == "svg":
            dev = QSvgGenerator()
            dev.setFileName(path)
            dev.setSize(QSize(w + margin * 2, h + margin * 2))
            dev.setViewBox(QRect(0, 0, w + margin * 2, h + margin * 2))
            dev.setTitle("curveview")
        else:
            dev = QPdfWriter(path)
            dev.setResolution(96)          # 1 设备像素 = 1 逻辑像素
            dev.setPageMargins(QMarginsF(0, 0, 0, 0))
            # 页面尺寸单位是磅（1/72 英寸）：96dpi 下 像素 × 0.75 = 磅
            dev.setPageSize(QPageSize(
                QSizeF((w + margin * 2) * 0.75, (h + margin * 2) * 0.75),
                QPageSize.Point))
        p = QPainter(dev)
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            target.render(p, QPoint(margin, margin))
        finally:
            p.end()
        try:
            ok = os.path.getsize(path) > 0
        except OSError:
            ok = False
        if not ok:
            self._flash(f"导出失败：{path}", 9000)
            return False
        self._last_export_dir = os.path.dirname(os.path.abspath(path))
        self._flash(
            f"已导出 {os.path.basename(path)}（{fmt.upper()} 矢量，{w}×{h}）", 6000
        )
        return True

    def export_image(self) -> None:
        """导出当前绘图区，栅格/矢量格式可选。"""
        # 先验尺寸再问路径：画布被压没时不用让人白选一次文件名
        a = self.area()
        target = a.body if a is not None else self
        if target.width() < MIN_EXPORT_W or target.height() < MIN_EXPORT_H:
            self._flash(
                f"绘图区只有 {target.width()}×{target.height()}，导出会缺内容："
                f"请把窗口或分隔条拉大后再导", 9000,
            )
            return
        base = (a.area_name if a else "curve").replace(" ", "_")
        if self._groups:
            base = f"{base}_{self._groups[0].tag}"
        got = self._ask_save_path(base)
        if got is None:
            return
        path, fmt = got
        if fmt in ("svg", "pdf"):
            if a is not None:
                a.set_export_mode(True)
            try:
                self._render_vector(target, path, fmt)
            finally:
                if a is not None:
                    a.set_export_mode(False)
            return
        img = self._render_plot()
        if img is None:
            return
        self._save_image(img, path, fmt)

    def export_subplot(self, sp: SubPlot) -> None:
        """只导出这一格（子图右键菜单里的「导出子图…」）。"""
        # 光标、参考线、活动外框都是交互态，不该进图
        sp.canvas._hide_cursor()
        sp.canvas.show_guide(None)
        sp.clear_mark()
        was_active = bool(sp.property("active"))
        sp.set_active(False)
        try:
            base = "_".join(
                x for x in ((self.area().area_name if self.area() else ""),
                            sp.display_name()) if x
            )
            got = self._ask_save_path(base.replace(" ", "_") or "subplot")
            if got is None:
                return
            path, fmt = got
            if fmt in ("svg", "pdf"):
                self._render_vector(sp, path, fmt)
                return
            # 渲染子图这个 QFrame 而不是里面的 canvas：
            # PlotWidget 是 QGraphicsView，它的 render 只收 QRectF 目标矩形，
            # 走 QWidget 的 (QPainter, QPoint) 重载才能吃到 2 倍放大。
            img = self._render_widget(sp)
            if img is None:
                return
            self._save_image(img, path, fmt)
        finally:
            sp.set_active(was_active)

    # -- 剪贴板 --------------------------------------------------------
    def copy_area_image(self) -> None:
        """整个绘图区一键进剪贴板：2 倍位图＋SVG（有 QtSvg 时）。"""
        a = self.area()
        if a is None:
            return
        img = self._render_plot()
        if img is None:
            return
        # SVG 那份也要在导出态下画：光标、活动蓝框不该进图
        a.set_export_mode(True)
        try:
            self._put_clipboard(img, a.body)
        finally:
            a.set_export_mode(False)

    def copy_subplot_image(self, sp: SubPlot) -> None:
        """单格子图进剪贴板（子图右键菜单）。"""
        sp.canvas._hide_cursor()
        sp.canvas.show_guide(None)
        sp.clear_mark()
        was_active = bool(sp.property("active"))
        sp.set_active(False)
        try:
            img = self._render_widget(sp)
            if img is None:
                return
            self._put_clipboard(img, sp)
        finally:
            sp.set_active(was_active)

    def _put_clipboard(self, img: QImage, vector_src: QWidget) -> None:
        """一份内容两种格式进剪贴板：位图（声明 2 倍 DPI）＋SVG 矢量。"""
        dpm = round(2 * 96 / 0.0254)
        img.setDotsPerMeterX(dpm)
        img.setDotsPerMeterY(dpm)
        md = QMimeData()
        md.setImageData(img)
        png = QByteArray()
        buf = QBuffer(png)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        buf.close()
        if not png.isEmpty():
            md.setData("PNG", png)
        vec_note = ""
        if HAVE_SVG:
            svg = QByteArray()
            sbuf = QBuffer(svg)
            sbuf.open(QIODevice.WriteOnly)
            dev = QSvgGenerator()
            dev.setOutputDevice(sbuf)
            w, h = vector_src.width(), vector_src.height()
            m = 14
            dev.setSize(QSize(w + m * 2, h + m * 2))
            dev.setViewBox(QRect(0, 0, w + m * 2, h + m * 2))
            p = QPainter(dev)
            try:
                p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
                vector_src.render(p, QPoint(m, m))
            finally:
                p.end()
            sbuf.close()
            if not svg.isEmpty():
                # 格式名两种都挂上：Office 认 image/svg+xml，
                # 个别老版本只认裸名 "SVG"
                md.setData("image/svg+xml", svg)
                md.setData("SVG", svg)
                vec_note = "＋SVG 矢量"
        QApplication.clipboard().setMimeData(md)
        self._flash(f"已复制到剪贴板（2 倍位图{vec_note}），可粘贴到 Word", 5000)

    # -- 状态栏 --------------------------------------------------------
    def _flash(self, text: str, ms: int = 6000) -> None:
        """状态栏右侧临时提示。不能用 showMessage——那会盖掉左侧读数。"""
        self._hint.setText(i18n.t(text))
        def _clear_hint():
            # 窗口可能已经销毁（自测/关窗后定时器才到点），别让回调炸掉
            try:
                self._hint.setText("")
            except RuntimeError:
                pass
        QTimer.singleShot(ms, _clear_hint)

    def _on_cursor(self, canvas: PlotCanvas, xd: float, values: dict[str, float]) -> None:
        """状态栏读数：横轴是北京时间列时，时刻也按北京时间写。"""
        if not values:
            self._readout.setText("—")
            return
        kind = canvas._xkind
        label = canvas._xlabel
        if kind == "time":
            if _is_bj_time_col(label):
                # 北京时间列可能只有时分秒（BJTimeInt），日期是补出来的坐标，
                # 写出来只会误导，所以状态栏只给时刻
                stamp = _fmt_clock(xd)
            elif getattr(canvas, "_x_date_only", False):
                stamp = datetime.fromtimestamp(xd, tz=timezone.utc).strftime("%Y-%m-%d")
            else:
                dt = datetime.fromtimestamp(xd, tz=timezone.utc)
                stamp = dt.strftime("%Y-%m-%d") if (
                    dt.hour, dt.minute, dt.second, dt.microsecond) == (0, 0, 0, 0) \
                    else dt.strftime("%Y-%m-%d %H:%M:%S")
        elif kind == "value":
            stamp = f"{label}={xd:,.4g}"
        else:
            stamp = f"#{int(round(xd))}"
        parts = [f"{k} {_fmt_value(v)}" for k, v in values.items()]
        tail = "    " + "    ".join(parts)
        if len(parts) > 6:
            tail = "    " + "    ".join(parts[:6]) + f"    …共 {len(parts)} 条"
        # 多子图时标一下读数来自哪一格，免得看串
        owner = getattr(canvas, "owner_sub", None)
        who = f"{owner.display_name()}  " if owner is not None else ""
        self._readout.setText(f"{who}{stamp}{tail}")

    # -- 命令行辅助 ----------------------------------------------------
    def select_columns(self, names: set[str]) -> int:
        """按列名勾选到当前子图（跨文件生效），返回勾上的条数。"""
        sp = self.subplot()
        if sp is None:
            return 0
        hit = 0
        for g in self._groups:
            for s in g.series:
                if s.name.lower() in names:
                    sp.visible.add(s.key)
                    hit += 1
        if hit:
            sp.refresh()
            a = self.area()
            if a is not None:
                a._ab_update()   # AB 打开时，底栏统计随勾选变化
            self._rebuild_tree()
        return hit


# ------------------------------------------------------------------ 入口


def main(argv: list[str] | None = None) -> int:
    try:
        from cvlog import install as _install_log
        _install_log()
    except Exception:
        pass
    i18n.init_from_settings()          # 早于 argparse：--help 也跟随语言
    ap = argparse.ArgumentParser(
        description=i18n.t(f"{APP_NAME} {APP_VERSION} — 通用曲线查看器"))
    ap.add_argument("--csv", action="append", metavar=i18n.t("文件"),
                    help=i18n.t("载入数据文件（csv/txt/tsv/dat/xlsx），可重复给出多个"))
    ap.add_argument("--x", dest="x_col", help=i18n.t("指定 X 轴列名；none 表示用序号"))
    ap.add_argument("--columns", help=i18n.t("只画这些列，逗号分隔（列名）"))
    ap.add_argument("--select", help=i18n.t("载入后自动勾选这些列（逗号分隔）"))
    ap.add_argument("--rows", type=int, default=1, help=i18n.t("子图行数（默认 1）"))
    ap.add_argument("--cols", type=int, default=1, help=i18n.t("子图列数（默认 1）"))
    ap.add_argument("--keep-constant", action="store_true", help=i18n.t("保留全零/常量列"))
    ap.add_argument("--list-columns", action="store_true", help=i18n.t("列出 CSV 的列名后退出"))
    ap.add_argument("--workdir", help=i18n.t("启动时的工作目录"))
    args = ap.parse_args(argv)

    if args.list_columns:
        if not args.csv:
            ap.error("--list-columns 需要同时给 --csv")
        for i, name in enumerate(available_columns(args.csv[0])):
            print(f"{i:3d}  {name}")
        return 0

    pg.setConfigOptions(antialias=True, useOpenGL=False)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    # 先定主题再建窗口：图元直接用目标配色（语言已在 argparse 前设好）
    apply_theme(str(load_settings().get("theme") or cvtheme.DEFAULT_THEME), app)
    app.setWindowIcon(_app_icon())

    win = MainWindow()
    i18n.install_show_filter(app)   # 对话框/菜单弹出时自动翻译
    if i18n.LANG != "zh":           # 英文偏好：主窗口骨架也即时翻一遍
        i18n.retranslate_tree(win)
    if args.workdir:
        win.set_workdir(args.workdir)

    if args.rows > 1 or args.cols > 1:
        a = win.area()
        if a is not None:
            a.set_layout(args.rows, args.cols, confirm=False)

    if args.csv:
        try:
            groups = [load_group(p, win._next_uid()) for p in args.csv]
        except (ValueError, OSError) as exc:
            # 命令行场景不该甩一屏 traceback
            print(f"错误：{exc}", file=sys.stderr)
            return 2
        win._groups = groups
        win._retag_groups()
        win._assign_colors()

        # 命令行给的列名写错时必须报错。静默回退会让人以为 X 轴/筛选已生效，
        # 却看着一张按别的列画的图做判断 —— 这类错最难发现。
        if args.x_col:
            want = args.x_col.strip()
            if want.lower() in ("none", "index", "序号"):
                for g in win._groups:
                    g.x_idx = None
            else:
                all_names = [n for g in win._groups for _, n in g.x_any]
                hits = [g for g in win._groups if any(n == want for _, n in g.x_any)]
                if not hits:
                    print(f"错误：没有名为 {want!r} 的列，无法作为 X 轴", file=sys.stderr)
                    near = difflib.get_close_matches(want, all_names, n=6, cutoff=0.5)
                    if near:
                        print(f"  相近的列：{', '.join(near)}", file=sys.stderr)
                    print("  用 --list-columns 查看全部列名；用 --x none 改用序号",
                          file=sys.stderr)
                    return 2
                for g in win._groups:
                    if any(n == want for _, n in g.x_any):
                        g.x_idx = next(i for i, n in g.x_any if n == want)
                for a in win.areas():
                    for sp in a.subplots:
                        sp.x_sel = want

        if args.columns:
            keep = {c.strip().lower() for c in args.columns.split(",") if c.strip()}
            if keep:
                have = {s.name.lower() for g in win._groups for s in g.series}
                missing = sorted(keep - have)
                for g in win._groups:
                    g.series = [s for s in g.series if s.name.lower() in keep]
                if missing:
                    print(f"警告：这些列不存在，已忽略：{', '.join(missing)}", file=sys.stderr)
                if not any(g.series for g in win._groups):
                    print("错误：--columns 没有匹配到任何列", file=sys.stderr)
                    return 2

        for a in win.areas():
            a.set_groups(win._groups)
        win._rebuild_tree()
        win.set_workdir(os.path.dirname(os.path.abspath(args.csv[0])))
        win._select_file_in_tree(args.csv[0])
        win.setWindowTitle(os.path.basename(args.csv[0]))
        if args.select:
            names = {c.strip().lower() for c in args.select.split(",") if c.strip()}
            if names and win.select_columns(names) == 0:
                print(f"警告：--select 没有匹配到任何列：{', '.join(sorted(names))}",
                      file=sys.stderr)

    # 数据载入会重建文件树/底栏表/工具条等控件；这些新建文本必须在载入之后再
    # 重译一遍，否则英文偏好下截图里会残留中文表头/按钮。源码关键处已用 t()，
    # 这里兜底覆盖动态拼接的遗留文本。
    if i18n.LANG != "zh":
        win._protect_data_texts()
        i18n.retranslate_tree(win)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
