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
import time
import itertools
import cvxlsx
import cvprocess
import cvconfig
import cvi18n as i18n
# cvexpr：自定义表达式求值（阶段 D 拆分第三刀）。
from cvexpr import _EXPR_NODES, _eval_derived  # noqa: F401
# cvdata：数据解析底层（阶段 D 拆分第二刀）。原名 import 回本模块，
# 使 cv._parse_time / cv.peek_columns / cv.DATE_FORMATS 等引用保持有效。
from cvdata import (  # noqa: F401
    DATE_FORMATS, STREAM_MIN_BYTES, COLUMN_PICK_THRESHOLD,
    _NULL_TOKENS, _DATE_FMT_IDS, _parse_time, _clean_cell,
    _as_float, _numeric_column, _row_is_data, _unique_header, _finalize_table,
    _excel_date_text, _is_date_code, _col_index, _xlsx_row_cells, _xlsx_meta,
    _iter_xlsx_rows, _xlsx_peek_header, _time_column, _looks_monotonic,
    _read_table, available_columns, peek_columns,
)
# cvformat：纯显示格式化（阶段 D 拆分第一刀）。原名 import 回本模块命名空间，
# 使 cv._fmt_value / cv._fmt_stat / cv._group4 等既有引用（含自测）继续有效。
# 部分符号本模块内不再直接调用（仅自测/外部按原名引用），故统一 noqa F401。
from cvformat import (  # noqa: F401
    _NARROW_SP, _human_size, _short_mtime, _full_mtime, _group4, _fmt_value,
    _fmt_stat, _nearest_index, _fmt_small_at_least, _fmt_label, _html_escape,
    _fmt_count, _timeish,
)
import csv as csvmod
import json
import difflib
import os
import re
import sys
from dataclasses import asdict, fields, replace
# timedelta 本模块内已不直接用，自测按 cv.timedelta 引用（历史写法），保留原名导出。
from datetime import datetime, timedelta, timezone  # noqa: F401

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import (  # noqa: F401
    QPointF,

    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QMarginsF,
    QMimeData,
    QPoint,
    QRect,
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
    QIcon,
    QImage,
    QImageWriter,
    QKeySequence,
    QPainter,
    QPageSize,
    QPalette,
    QPdfWriter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (  # noqa: F401
    QGraphicsItem,

    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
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
)
# 这两个控件本文件已不直接用，但自测按 cv.QCheckBox / cv.QWidgetAction 建控件
# （历史写法），保留原名导出。
from PySide6.QtWidgets import QCheckBox, QWidgetAction  # noqa: F401

import cvtheme
from cvmodel import PlotStyle
# cvmodel 第四刀：数据层（Series/Group、横轴解析、时间换算、A/B 列、标记常量）
# 已下沉，原名 import 回来，cv.Series / cv.X_AUTO / cv.x_values 等引用保持有效。
from cvmodel import (  # noqa: F401
    AB_COLUMNS, BJ_TZ, Group, MARK_POINT_MAX, MARK_UNSET, MARKER_STYLES,
    Series, X_AUTO, X_INDEX, _MARK_CYCLE, _MARK_KEYS, _ab_field, _assemble_group,
    _bj_time_array, _color_for, _fmt_ab_span, _fmt_ab_x, _fmt_axis_time,
    _fmt_clock, _is_bj_time_col, _load_group_stream, _mark_parts,
    _next_free_mark, _packed_sod, _pick_default_x, _tod_to_epoch, _x_sel_meta,
    build_series, group_time_arr, group_x_choices, group_x_label, resolve_x,
    set_group_x, x_date_only, x_values,
)
# cvui / cvdialogs 第五刀：小型 UI 构件与全部对话框已下沉，原名 import 回来，
# cv._ok_cancel / cv.LINE_STYLES / cv.CurveConfigDialog 等引用保持有效。
from cvui import (  # noqa: F401
    GRID_CHOICES, LINE_STYLES, TICK_CHOICES, _LS2QT, _ok_cancel, _preset_colors,
)
from cvdialogs import (  # noqa: F401
    CC_COLOR, CC_COLUMNS, CC_DEL, CC_GROUP, CC_INDEP, CC_LEGEND, CC_LINE,
    CC_MARK, CC_SHOW, CC_X, CC_Y, SPECTRUM_DETRENDS, SPECTRUM_OUTPUTS,
    SPECTRUM_WINDOWS, AddCurveDialog, AddEventDialog, AxisDialog, BookmarkDialog,
    ColumnPickerButton, ColumnSelectDialog, CurveConfigDialog, CurveStyleDialog,
    DerivedDialog, EventDialog, ExportDataDialog, FilterDialog, FilterRule,
    FilterRuleDialog, IndepAxisDialog, Plot3DDialog, SpectrumDialog, SpectrumOptions,
    StyleDialog, TitleDialog, TruthDialog, _ColumnList, _dedupe_rules,
    _font_families_for_dialog, _line_icon, _mark_icon,
)
# 第六刀：通用 Qt/主题小件下沉 cvui、绘图层（PlotCanvas 及卫星类）下沉 cvcanvas。
from cvui import (  # noqa: F401
    APP_ICON_SIZES, BOX_OUT, INDEP_INSET, _GLYPH_CACHE, _activate_tree,
    _alpha_brush, _app_icon, _app_icon_pixmap, _draw_glyph, _edge_is_clean,
    _glyph_icon, _label_brush, _luma, _readable_ink, _sel_brush,
)
from cvcanvas import (  # noqa: F401
    FrameItem, PlotCanvas, RubberViewBox, _ClockAxisItem, _DateAxisItem,
    _MarkLegendSample, _NoZeroTicksMixin, _OneStepSpinBox, _ValueAxisItem,
)
# 第七刀：绘图区层（SubPlot/PlotArea/3D 视图）下沉 cvplot，布局常量与图标重绘
# 下沉 cvui；曲线视图/绘图区类原名 import 回来，cv.SubPlot 等引用保持有效。
from cvui import (  # noqa: F401
    HAVE_SVG, LINK_MODE_X, MAX_COLS, MAX_ROWS, QSvgGenerator,
    _restyle_glyph_buttons,
)
from cvplot import (  # noqa: F401
    Curve3DView, PlotArea, SubPlot, _DragGrip, _spectrum_compute,
    _spectrum_window, _SUBPLOT_MIME,
)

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

# 少于等于这个唯一值的列，视为常量/状态位，默认跳过。
# build_series 用 min/max 等价实现（见该处注释）；改大此值需同步改判断逻辑。
CONST_UNIQUE_MAX = 1

# 子图 X 轴选择器的哨兵值 X_AUTO / X_INDEX 随数据层搬到了 cvmodel（已 import 回来）。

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
    # 同步给 cvtheme：搬到别的模块的代码（cvmodel._color_for 等）读不到本模块
    # globals().update() 的快照，靠这个"当前主题"名保持跟随。
    cvtheme.set_current(THEME_NAME)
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


# 导出图片时，绘图区小于这个尺寸就没有导出价值（说明窗口/分隔条把画布压没了）
MIN_EXPORT_W = 120
MIN_EXPORT_H = 90

# 联动固定为"横轴同步"（常量随布局常量搬到 cvui，已 import 回来）

# 文件列表里"能载入"的扩展名。其余文件照样列出来，只是灰着、双击不载入——
# 目录里一半是说明文档和 log，藏起来反而让人以为文件没了。
DATA_EXTS = (".csv", ".txt", ".tsv", ".dat", ".tab", ".xlsx", ".xlsm")

def _filter_ext(text: str) -> str | None:
    """从文件对话框返回的过滤器串里取出扩展名，如 'BMP 图片 (*.bmp)' → 'bmp'。"""
    for token in text.replace(")", " ").replace("(", " ").split():
        if token.startswith("*.") and len(token) > 2:
            ext = token[2:].lower()
            return _EXT2FMT.get(ext)
    return None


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


# ------------------------------------------------------------------ 绘图样式


# ------------------------------------------------------------------ 绘图层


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
