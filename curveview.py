"""PingPlot — 基于 pyqtgraph 的通用曲线查看器（源码文件名沿用 curveview.py）。

单文件应用：读 CSV/文本/Excel → 左栏勾列 → 多子图对比；支持 A/B 游标区间统计、
频谱、3D 折线（自绘正交投影，不依赖 OpenGL）、筛选/参考值、工程保存与图片导出。

时间列有三种：日期列、epoch 秒/毫秒、以及"时分秒+毫秒"打包整数（如
55246050 = 05:52:46.050），统一换算成北京时间显示。

    python curveview.py                        # 空窗口
    python curveview.py --csv a.csv            # 自动识别时间列
    python curveview.py --csv a.csv --rows 2 --cols 1
"""

from __future__ import annotations

import argparse
import itertools
import cvprocess
import cvconfig
import cvlog
import cvprof
import cvi18n as i18n
# cvexpr：自定义表达式求值（阶段 D 拆分第三刀）。
from cvexpr import _EXPR_NODES, _eval_derived, expr_refs  # noqa: F401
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
import json
import difflib
import os
import re
import sys
from dataclasses import asdict, fields, replace
# timedelta 本模块内已不直接用，自测按 cv.timedelta 引用（历史写法），保留原名导出。
from datetime import datetime, timedelta, timezone  # noqa: F401

import numpy as np
import cvqt  # noqa: F401  (Win7 兼容：须在 pyqtgraph 之前)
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
    QImage,          # noqa: F401  自测用 cv.QImage 读导出图片
    QKeySequence,
    QPalette,
    QPixmap,         # noqa: F401  自测用 cv.QPixmap 造图标
)
from PySide6.QtWidgets import (  # noqa: F401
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
    QSizeGrip,
    QSpinBox,
    QSplitter,
    QStackedWidget,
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

import cvabout
import cvsplash
import cvtheme
# 无头导出层：main() 里 --ab 要提前落到绘图区（存工程时得带上 A-B），
# 所以这里就把它导进来，不再在分支里延迟 import。
import cvheadless
import cvmodel
import cvcanvas as cvc
from cvmodel import PlotStyle  # noqa: F401  自测按 cv.PlotStyle 建样式
# cvmodel 第四刀：数据层（Series/Group、横轴解析、时间换算、A/B 列、标记常量）
# 已下沉，原名 import 回来，cv.Series / cv.X_AUTO / cv.x_values 等引用保持有效。
from cvmodel import (  # noqa: F401
    AB_COLUMNS, BJ_TZ, Curve3DRow, Group, MARK_POINT_MAX, MARK_UNSET, MARKER_STYLES,
    Series, X_AUTO, X_INDEX, _MARK_CYCLE, _MARK_KEYS, _ab_field, _assemble_group,
    _bj_time_array, _color_for, _fmt_ab_span, _fmt_ab_x, _fmt_axis_time,
    _fmt_clock, _is_bj_time_col, _load_group_stream, _mark_parts,
    _next_free_mark, _packed_sod, _pick_default_x, _tod_to_epoch, _x_sel_meta,
    assign_3d_colors,
    build_series, group_time_arr, group_x_choices, group_x_label, resolve_x,
    set_group_x, x_date_only, x_values,
)
# 改名时把表达式里对旧列名的引用一起换掉（管理页里改派生列名要用）
from cvmodel import _rename_in_expr  # noqa: F401
# cvui / cvdialogs 第五刀：小型 UI 构件与全部对话框已下沉，原名 import 回来，
# cv._ok_cancel / cv.LINE_STYLES / cv.CurveConfigDialog 等引用保持有效。
from cvui import (  # noqa: F401
    GRID_CHOICES, LINE_STYLES, TICK_CHOICES, _LS2QT, _ok_cancel, _preset_colors,
)
from cvdialogs import (  # noqa: F401
    CC_COLOR, CC_COLUMNS, CC_DEL, CC_GROUP, CC_INDEP, CC_LEGEND, CC_LINE,
    CC_MARK, CC_SHOW, CC_X, CC_Y, P3_COLUMNS, P3_COLOR, P3_DEL, P3_GROUP,
    P3_LEGEND, P3_LINE, P3_MARK, P3_SHOW, P3_X, P3_Y, P3_Z,
    SPECTRUM_DETRENDS, SPECTRUM_OUTPUTS, SPECTRUM_WINDOWS, AddCurveDialog,
    AddEventDialog, ApplySettingsDialog, AxisDialog, BookmarkDialog,
    ColumnSelectDialog, Curve3DTableWidget, CurveConfigDialog, CurveStyleDialog,
    DerivedDialog, EventDialog, ExportDataDialog, FilterDialog, FilterRule,
    FilterRuleDialog, IndepAxisDialog, Plot3DDialog, SpectrumDialog,
    SpectrumOptions, StyleDialog, TitleDialog, TruthDialog, _ColumnList,
    _VARIANT_TAILS, _dedupe_rules, _font_families_for_dialog, _line_icon,
    _mark_icon,
)
# 第六刀：通用 Qt/主题小件下沉 cvui、绘图层（PlotCanvas 及卫星类）下沉 cvcanvas。
from cvui import (  # noqa: F401
    APP_ICON_SIZES, BOX_OUT, INDEP_INSET, _GLYPH_CACHE, _activate_tree,
    _alpha_brush, _app_icon, _app_icon_pixmap, _draw_glyph, _edge_is_clean,
    _file_icon, _glyph_icon, _label_brush, _luma, _readable_ink, _sel_brush,
)
from cvcanvas import (  # noqa: F401
    FrameItem, PlotCanvas, RubberViewBox, _ClockAxisItem, _DateAxisItem,
    _MarkLegendSample, _NoZeroTicksMixin, _OneStepSpinBox, _ValueAxisItem,
)
# 自测按 cv.QGraphicsItem 取枚举标志位（图例可拖动校验），运行时不直接用
from PySide6.QtWidgets import QGraphicsItem  # noqa: F401
# 第七刀：绘图区层（SubPlot/PlotArea/3D 视图）下沉 cvplot，布局常量与图标重绘
# 下沉 cvui；曲线视图/绘图区类原名 import 回来，cv.SubPlot 等引用保持有效。
from cvui import (  # noqa: F401
    DEFAULT_COLS, DEFAULT_ROWS, HAVE_SVG, LINK_MODE_X, MAX_COLS, MAX_ROWS,
    QSvgGenerator, _restyle_glyph_buttons,
)
from cvplot import (  # noqa: F401
    Curve3DView, PlotArea, SharedMarkStore, SubPlot, _DragGrip,
    _spectrum_compute, _spectrum_window, _SUBPLOT_MIME,
)
# 第八刀：导出层（统计报告/AB表/数据CSV/图片/剪贴板）下沉 cvexport，以 export
# mixin 的形式挂回 MainWindow——方法体里仍是 self，调用点一个都不用改。
from cvexport import (  # noqa: F401
    EXPORT_FILTERS, MIN_EXPORT_H, MIN_EXPORT_W, ExportMixin, _EXT2FMT,
    _filter_ext,
)
# 第九刀：工作区树（组增删/配色/树条目/右键菜单）下沉 cvtree，同样是 export
# mixin 的兄弟——self 语义不变，win.remove_group() 等调用点不用改。
from cvtree import TreeControllerMixin
# 组名行吸顶：滚走之后把那一行钉在视口顶边（不是另加一排按钮）
from cvsticky import StickyGroupHeader
# 第十刀：工程存取（.cvproj 序列化/反序列化 + 派生列重建）下沉 cvproject。
from cvproject import ProjectStoreMixin, project_files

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
# 版本/名称的唯一来源已下沉到 cvapp.py（MainWindow 拆成多个 mixin 后，cvtree
# 也要用标题，反向 import 会成环）。这里原名转发，cv.APP_VERSION 等写法不变；
# 打包脚本经 tools/read_version.py 读取，同样指回 cvapp.py。
from cvapp import APP_NAME, APP_TITLE, APP_VERSION  # noqa: E402,F401

# 少于等于这个唯一值的列，视为常量/状态位，默认跳过。
# build_series 用 min/max 等价实现（见该处注释）；改大此值需同步改判断逻辑。
CONST_UNIQUE_MAX = 1

# 菜单栏右端窗口三键的格子尺寸（见 MainWindow._build_window_buttons）：
# 高度取满菜单栏内容区（33px = 32 + 1px 下边框），顶边才能压在窗口 y=0，
# 光标贴到最上沿就等于悬停在键上；宽度 40px 接近系统标题栏按钮。
_WIN_BTN_W = 40
_WIN_BTN_H = 32

# 子图 X 轴选择器的哨兵值 X_AUTO / X_INDEX 随数据层搬到了 cvmodel（已 import 回来）。

# 导出格式/最小导出尺寸/过滤器解析已随导出层搬到 cvexport（已 import 回来）。

# 关窗提示 / 自动保存 / 崩溃恢复：自测与截图脚本可关掉，避免弹框和残留文件
ASK_BEFORE_CLOSE = True
AUTOSAVE_ENABLED = True
RECOVERY_PROMPT = True


def _remove_recovery() -> None:
    cvconfig.remove_recovery()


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


def _initial_workdir() -> str:
    """启动时的工作目录：上次退出时用的那个。

    偏好里的目录已经不在了（U 盘拔掉、文件夹改名）就退回程序目录——不弹
    报错，也不留一个点了没反应的空路径。命令行 --workdir 仍会盖过这里。
    """
    try:
        wd = load_settings().get("workdir")
    except (OSError, ValueError):
        wd = None
    if isinstance(wd, str) and wd.strip() and os.path.isdir(wd):
        return os.path.normpath(wd)
    return os.path.dirname(os.path.abspath(__file__))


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
        cmap = getattr(grp, "color_of", None)
        if isinstance(cmap, dict):
            for key, val in list(cmap.items()):
                cmap[key] = conv(val)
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
                # 3D 的每条曲线是 (label, color, P, mark, lstyle)：只有第 1 位是
                # 颜色，其余原样保留。早先按 (n, c, pts) 三元组解包，一旦有 3D 页
                # 就抛 ValueError，把后面的 refresh_theme() 整个跳过——表现就是
                # "切主题后绘图区背景改不过来"。
                view._curves = [(cur[0], conv(cur[1])) + tuple(cur[2:])
                                for cur in view._curves]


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
        # tooltip 是独立顶层窗口，挂在主窗口上的表管不到它；对话框、
        # QTextBrowser、表格交替行也有 QSS 覆盖不到的部分，统一走调色板兜底
        # （setPalette 只要几毫秒，比再来一张应用级样式表便宜两个数量级）。
        _apply_theme_palette(app)
    pg.setConfigOption("background", PLOT_BG)
    pg.setConfigOption("foreground", PLOT_FG)
    if win is not None:
        try:
            _remap_palette_colors(win, old_palette, PALETTE)
        except Exception as exc:            # noqa: BLE001
            # 曲线配色换算失败只影响颜色，不该连累主题本身：背景、坐标轴、
            # 图例照样要刷新，否则用户会看到"面板变了、绘图区没变"的半截效果。
            cvlog.warn_failed("remap curve colors", exc)
        win.refresh_theme()
    return THEME_NAME


def _apply_theme_palette(app: QApplication) -> None:
    """把主题色写进应用调色板，兜住 QSS 管不到的地方。

    样式表只挂在主窗口上（挂 app 上重算成本太高），对话框、QTextBrowser、
    表格交替行这些仍按 Fusion 的浅色调色板绘制：暗色主题下对话框会先闪
    一帧白底、关于页标题还是黑的、A-B 统计的交替行变成浅底浅字。palette
    比 QSS 低一级，正好用来补这层底。
    """
    pal = app.palette()
    for role, color in (
            (QPalette.Window, UI_BG),
            (QPalette.WindowText, FG),
            (QPalette.Base, PANEL_BG),
            (QPalette.AlternateBase, ALT_ROW),
            (QPalette.Text, FG),
            (QPalette.Button, PANEL_BG),
            (QPalette.ButtonText, FG),
            (QPalette.BrightText, SEL_FG),
            (QPalette.ToolTipBase, PANEL_BG),
            (QPalette.ToolTipText, FG),
            (QPalette.Highlight, SEL_BG),
            (QPalette.HighlightedText, FG),
            (QPalette.PlaceholderText, FG_MUTED)):
        pal.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(FG_FAINT))
    app.setPalette(pal)


# 联动固定为"横轴同步"（常量随布局常量搬到 cvui，已 import 回来）

# 文件列表里"能载入"的扩展名。其余文件照样列出来，只是灰着、双击不载入——
# 目录里一半是说明文档和 log，藏起来反而让人以为文件没了。
DATA_EXTS = (".csv", ".txt", ".tsv", ".dat", ".tab", ".xlsx", ".xlsm", ".mat")
# 绘图设置工程文件（save_project 存出来的 *.json）。文件区双击直接载入，
# 和数据文件分开标记：工程会清场重铺，误点一次代价不小，得让人一眼认出。
PROJECT_EXTS = (".json",)

def _xlsx_build_group(z, path: str, uid: str, sheet_name: str, target: str,
                      n_sheets: int, shared, styles,
                      keep: set[str] | None) -> Group | None:
    """解析工作簿里的一张工作表 → Group（没有可用数值列返回 None）。"""
    it = _iter_xlsx_rows(z, target, shared, styles)
    sample: list[list[str]] = []
    try:
        for row in it:
            sample.append(row)
            if len(sample) >= 120:
                break
    except (KeyError, OSError, ValueError):
        return None
    if not sample:
        return None
    try:
        header, body = _finalize_table(sample)
    except ValueError:
        return None
    all_header = list(header)
    keep_idx = [i for i, n in enumerate(all_header)
                if keep is None or n in keep]
    if not keep_idx and keep is not None:
        # 多工作表表头各不相同：该表列都不在用户勾选的并集里时仍导入整表，
        # 不能让"导入所有 sheet"悄悄漏掉某一页。
        keep_idx = list(range(len(all_header)))
    if not keep_idx:
        return None
    header = [all_header[i] for i in keep_idx]
    num_flags, time_flags = cvmodel.column_flags(body, keep_idx)
    if not any(num_flags):
        return None
    buckets, nrows = cvmodel.fill_buckets(
        itertools.chain(body, it), keep_idx, num_flags, time_flags,
        len(all_header))
    if nrows < 2:
        return None
    short = os.path.splitext(os.path.basename(path))[0]
    if n_sheets > 1:
        short += f" [{sheet_name}]"
    g = _assemble_group(uid, path, short, header, num_flags,
                        time_flags, buckets, nrows)
    if g is not None:
        g.sheet = sheet_name
    return g


def _load_groups_xlsx(path: str, uid: str, keep: set[str] | None = None,
                      progress=None, next_uid=None) -> list[Group]:
    """xlsx 流式载入：每张有数值数据的工作表各成一个数据组。

    同一工作簿的组名是 ``文件名 [工作表名]``（只有一张表时维持原名），
    逐表流式解析、只按选中列落数组，不把大 XML 变成整表字符串；空表、
    纯文本表自动跳过。``next_uid`` 为其余工作表分配 uid（不给时在首个
    uid 后加后缀，同样保证不重复）。
    """
    import zipfile

    sheets, shared, styles = _xlsx_meta(path)
    if progress is not None:
        progress(0.0)
    out: list[Group] = []
    with zipfile.ZipFile(path) as z:
        for si, (sheet_name, target) in enumerate(sheets):
            gid = uid if not out else (next_uid() if next_uid
                                       else f"{uid}_{si}")
            g = _xlsx_build_group(z, path, gid, sheet_name, target,
                                  len(sheets), shared, styles, keep)
            if g is not None:
                out.append(g)
            if progress is not None:
                progress((si + 1) / max(1, len(sheets)))
    if not out:
        raise ValueError(os.path.basename(path) + i18n.tr("err.no_numeric_col"))
    if progress is not None:
        progress(1.0)
    return out


def _load_group_xlsx(path: str, uid: str, keep: set[str] | None = None,
                     progress=None, sheet: str | None = None) -> Group:
    """xlsx 载入单个工作表（默认第一张有效表；``sheet`` 指定时优先找该表）。"""
    import zipfile

    sheets, shared, styles = _xlsx_meta(path)
    if progress is not None:
        progress(0.0)
    if sheet:
        order = [(n, t) for n, t in sheets if n == sheet]
        order += [(n, t) for n, t in sheets if n != sheet]
    else:
        order = list(sheets)
    with zipfile.ZipFile(path) as z:
        for sheet_name, target in order:
            g = _xlsx_build_group(z, path, uid, sheet_name, target,
                                  len(sheets), shared, styles, keep)
            if g is not None:
                if progress is not None:
                    progress(1.0)
                return g
    raise ValueError(os.path.basename(path) + i18n.tr("err.no_numeric_col"))


def _mat_build_group(path: str, uid: str, tbl, keep: set[str] | None) -> Group | None:
    """一个 MAT 变量（或结构体字段组）→ Group；变量名存进 g.sheet。"""
    header = list(tbl.header)
    cols = [np.asarray(c, dtype=float) for c in tbl.columns]
    n = int(tbl.rows)
    if keep is not None and header:
        idx = [i for i, nm in enumerate(header) if nm in keep]
        if idx:
            header = [header[i] for i in idx]
            cols = [cols[i] for i in idx]
        # 该变量的列名都不在勾选集合里时整变量导入，避免漏掉数据
    if n < 2 or not cols or len(header) != len(cols):
        return None
    stem = os.path.splitext(os.path.basename(path))[0]
    short = f"{stem} [{tbl.name}]"
    g = _assemble_group(uid, path, short, header,
                        [True] * len(header), [False] * len(header),
                        cols, n)
    if g is not None:
        g.sheet = tbl.name
    return g


def _load_groups_mat(path: str, uid: str, keep: set[str] | None = None,
                     progress=None, next_uid=None) -> list[Group]:
    """MAT 文件载入：每个可绘制的数值变量（或结构体字段组）各成一个数据组。

    纯标准库解析见 ``cvmat``（v4/v5/v6/v7；v7.3 HDF5 给出另存提示）。
    组名形如 ``文件名 [变量名]``，变量名同时记在 ``Group.sheet`` 里，
    改名记忆 / 工程保存 / 重载都按它区分同一文件的不同变量。
    """
    import cvmat

    if progress is not None:
        progress(0.0)
    tables = cvmat.mat_tables(path)
    out: list[Group] = []
    for ti, tbl in enumerate(tables):
        gid = uid if not out else (next_uid() if next_uid
                                   else f"{uid}_{ti}")
        g = _mat_build_group(path, gid, tbl, keep)
        if g is not None:
            out.append(g)
        if progress is not None:
            progress((ti + 1) / max(1, len(tables)))
    if not out:
        raise ValueError(i18n.tr("err.data.mat_no_numeric",
                                 name=os.path.basename(path)))
    if progress is not None:
        progress(1.0)
    return out


def _load_group_mat(path: str, uid: str, keep: set[str] | None = None,
                    progress=None, sheet: str | None = None) -> Group:
    """MAT 载入单个变量（``sheet`` 即变量名；不给时取第一个可绘制变量）。"""
    import cvmat

    if progress is not None:
        progress(0.0)
    tables = cvmat.mat_tables(path)
    if sheet:
        order = ([t for t in tables if t.name == sheet]
                 + [t for t in tables if t.name != sheet])
    else:
        order = list(tables)
    for tbl in order:
        g = _mat_build_group(path, uid, tbl, keep)
        if g is not None:
            if progress is not None:
                progress(1.0)
            return g
    raise ValueError(i18n.tr("err.data.mat_no_numeric",
                             name=os.path.basename(path)))


def load_groups(path: str, uid: str, keep: set[str] | None = None,
                progress=None, next_uid=None) -> list[Group]:
    """读一个数据文件成若干组：xlsx 每张工作表一组、mat 每个变量一组，其余格式就是一组。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _load_groups_xlsx(path, uid, keep, progress, next_uid)
    if ext == ".mat":
        return _load_groups_mat(path, uid, keep, progress, next_uid)
    return [load_group(path, uid, keep, progress)]


def load_group(path: str, uid: str, keep: set[str] | None = None,
               progress=None, sheet: str | None = None) -> Group:
    """读一个数据文件成一个组；大文本走流式，其余走整表解析。

    xlsx 不带 ``sheet`` 时取第一张有效工作表（要一次导入全部工作表用
    ``load_groups``）；mat 的 ``sheet`` 是变量名，不带时取第一个可绘制变量。
    progress: 可选进度回调 progress(0.0~1.0)。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _load_group_xlsx(path, uid, keep, progress, sheet=sheet)
    if ext == ".mat":
        return _load_group_mat(path, uid, keep, progress, sheet=sheet)
    gfast = _load_group_stream(path, uid, keep, progress)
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
                    g.candidates.append((i, header[i] + i18n.tr("lbl.date_suffix")))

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
        raise ValueError(i18n.tr("err.no_plottable_col", base=base))
    g._xcache[g.x_idx] = x_values(g, g.x_idx)
    g.x_kind, g.x_label = g._xcache[g.x_idx][1], g._xcache[g.x_idx][2]
    g.x_col = X_AUTO
    if progress is not None:
        progress(1.0)
    return g


# ------------------------------------------------------------------ 绘图样式


# ------------------------------------------------------------------ 绘图层


# ------------------------------------------------------------------ 外壳层


class _Toast(QLabel):
    """浮在窗口右下角的临时提示条（替代原来的状态栏）。

    这些提示原来常驻底部一条横栏，可它绝大多数时间是空的，提示本身又只活
    几秒；改成浮层后只有真有话时才冒出来，不占窗口高度、不挤布局。文本仍
    走 text()（切主题/切语言重译、自测读的都是它），只是显隐自己管。
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toastLabel")
        # 只是提示，不该接住鼠标：点在它上面要照旧落到绘图区
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()

    def setText(self, text: str) -> None:        # noqa: N802
        super().setText(text)
        if not text:
            self.hide()
            return
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()

    def reposition(self) -> None:
        """贴右下角；右侧留出缩放抓手的位置，别压住它。"""
        parent = self.parentWidget()
        if parent is None:
            return
        self.move(max(8, parent.width() - self.width() - 26),
                  max(8, parent.height() - self.height() - 12))


class MainWindow(ExportMixin, TreeControllerMixin, ProjectStoreMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(_app_icon())
        # 去掉系统标题栏那一行（Windows 上约 32px 高，只写着"PingPlot"）：
        # 窗口改无边框，品牌缩成左侧「文件」标题左边的一枚小图标；拖动靠
        # 菜单栏/路径栏的空白处，缩放靠右下角 QSizeGrip，最小化/最大化/
        # 关闭放在菜单栏右端——都不额外占行。
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self._drag_off: QPoint | None = None
        self._fit_screen()

        self._groups: list[Group] = []
        self._uid = 0
        self._syncing = False           # 拦程序化改动触发的 itemChanged
        self._tree_dirty = False        # 勾选是自己点的：树已经是对的，别再重建
        self._workdir = _initial_workdir()    # 上次退出时用的文件夹
        self._last_export_dir = self._workdir
        self._color_of: dict[str, str] = {}   # 列名 -> 颜色（兼容汇总账）
        self._color_cursor = 0                # 下一组自动配色的起始色位
        self._area_seq = 0
        # 筛选规则 / 时间点标记 / A-B 书签全区共享：在任何一区建好，切到别的
        # 绘图区就能直接选（用户要的是"一次配置，处处可用"）。
        self._shared_marks = SharedMarkStore()
        # 绘图样式的全局默认：整区/全局改样式时更新，新增绘图区用它初始化，
        # 否则新建的区/子图会退回出厂样式（第14条）
        self._global_style = PlotStyle()
        self._ws_folded = False         # 工作区树是否被"全部折叠"了
        # 逐个分组记"被用户收起了"。树每次重建都会清空重来，以前只看上面
        # 那一个全局开关，于是点一下别的子图、勾一条曲线，手动收好的分组
        # 又全展开了（用户报的"折叠状态被其他操作重置"）。这里存"收起的
        # uid"而不是"展开的"：新载入的分组默认就是展开的。
        self._ws_shut: set[str] = set()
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
        self._last_ab_rows = None       # 底部动态提示缓存（切语言重放用）
        self.bottom_panel = self._build_bottom_panel()
        self.bottom_panel.setVisible(False)
        self._vsplit.addWidget(self.bottom_panel)
        self._vsplit.setStretchFactor(0, 1)
        self._vsplit.setStretchFactor(1, 0)
        self._vsplit.setSizes([720, 220])
        lay.addWidget(self._vsplit, 1)
        self.setCentralWidget(central)

        self._build_menubar()

        # 底部状态栏整条取消：它常年是一条空栏，白占二十多像素高度。
        # 原先挂在它上面的三样各有去处——
        #   · 悬停读数：绘图区内的读数框已经在显示同样的时刻和各曲线值，还
        #     跟着游标走，这里只留数据通路（不上界面，_on_cursor 仍写这里）；
        #   · 临时提示：改成右下角浮出的窄条（_Toast），有内容才冒出来；
        #   · 缩放抓手：浮在窗口右下角（无边框窗口没有系统边框可拖）。
        self._readout = QLabel(self)
        self._readout.hide()
        self._hint = _Toast(self)
        self._grip = QSizeGrip(self)
        self._grip.setFixedSize(14, 14)
        self._grip.setCursor(Qt.SizeFDiagCursor)

        self.add_area()
        self.set_workdir(self._workdir)
        # 点绘图区以外的地方（左侧面板、工具条、标签栏、绘图区头部）要把
        # 子图的高亮收掉。事件走的是各控件自己，只能挂到 QApplication 上；
        # 别处窗口的事件靠 window() is self 挡掉。
        QApplication.instance().installEventFilter(self)
        # 数字输入框（QSpinBox/QDoubleSpinBox）统一整值粘贴/复制；过滤器
        # 挂在 QApplication 上且幂等，对话框/无主窗口场景也由 cvui 补挂。
        import cvinput
        cvinput.install()
        # 样式表挂在窗口上（不是 QApplication 上）：换主题时只要重挂这一张，
        # 不必让 Qt 把所有顶层窗口重算一遍，见 apply_theme 的注释。
        self.setStyleSheet(QSS)
        if RECOVERY_PROMPT:
            QTimer.singleShot(400, self._maybe_recover)

    def resizeEvent(self, ev) -> None:      # noqa: N802
        super().resizeEvent(ev)
        self._place_overlays()

    def _place_overlays(self) -> None:
        """浮层摆位：缩放抓手贴右下角，提示条在它左边一点。

        __init__ 里窗口先 resize 过一次（_fit_screen），那时这两个控件还没
        建，所以取值一律走 getattr。
        """
        grip = getattr(self, "_grip", None)
        if grip is not None:
            grip.move(self.width() - grip.width() - 2,
                      self.height() - grip.height() - 2)
            grip.raise_()
        hint = getattr(self, "_hint", None)
        if hint is not None:
            hint.reposition()

    def nativeEvent(self, event_type, message):      # noqa: N802
        """Windows：菜单条上沿强制算客户区。

        无边框窗口在屏幕/窗口最上沿仍有一圈非客户区（缩放边）。鼠标落在
        那几像素里时，Windows 直接回 HTTOP/HTBORDER，WM_LBUTTONDOWN 根本
        不会进 Qt——eventFilter 再怎么写也收不到。这里对菜单条高度内的
        WM_NCHITTEST 一律回 HTCLIENT，把上边沿的按下交给 Qt，再由
        eventFilter 按 x 派给三键。窗口本来就没有原生边框缩放（右下角用
        QSizeGrip），让出上边沿的缩放语义没有副作用。
        """
        if sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG":
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0084:            # WM_NCHITTEST
                x = ctypes.c_short(msg.lParam & 0xFFFF).value
                y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                pt = wintypes.POINT(x, y)
                ctypes.windll.user32.ScreenToClient(int(self.winId()),
                                                   ctypes.byref(pt))
                dpr = float(self.devicePixelRatioF()) or 1.0
                mb_h = self.menuBar().height() * dpr
                if 0 <= pt.y <= mb_h and 0 <= pt.x <= self.width() * dpr:
                    return True, 1               # HTCLIENT
        return super().nativeEvent(event_type, message)

    def eventFilter(self, obj, ev) -> bool:      # noqa: N802
        """点绘图区以外的地方就把子图高亮收掉；顺带做无边框窗口的拖动。"""
        # 菜单栏宽度变了（窗口缩放 / 最大化还原）就把三键重新摆回右上角：
        # 它们不是 cornerWidget，位置得自己跟（见 _build_window_buttons）。
        if ev.type() == QEvent.Resize and obj is self.menuBar():
            self._place_window_buttons()
        # 右上角热区（必须先于拖动判定）：菜单条上沿那一整条都归窗口三键，
        # 鼠标贴着窗口上边沿时不必精确对准 glyph——按 x 就近落到最小化 /
        # 最大化 / 关闭；关闭键右侧到窗口边缘仍是"无限大的关闭按钮"。
        # 1.4.29 起三键已占满菜单栏高度、顶到 y=0 且键间无缝，正上方与缝里
        # 本来就是键本体（悬停自然变色、点击自然生效），这条只兜住 DPI/边框
        # 换算出来的负 y（-1/-2）以及窗口最右侧那一小段——那里没有键覆盖，
        # 但仍算"关闭"。
        # 必须限定 obj 属于本窗口：过滤器挂在 QApplication 上，别的窗口的
        # 点击若恰好落在这块屏幕坐标里，不能按到本窗口的键。
        if ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) \
                and ev.button() == Qt.LeftButton \
                and isinstance(obj, QWidget) and obj.window() is self \
                and getattr(self, "btn_close", None) is not None:
            p = self.mapFromGlobal(ev.globalPosition().toPoint())
            # y 允许略微为负：窗口贴屏幕顶边时，个别 DPI/边框组合会把
            # 最上沿换算成 -1/-2，卡在 0 上反而漏掉"贴边"的那一下。
            if -8 <= p.y() <= self.menuBar().height():
                btn = self._top_strip_button(p)
                # 双击只保留角落关闭的老习惯；min/max 的双击就是两次按下。
                if btn is not None and not (
                        ev.type() == QEvent.MouseButtonDblClick
                        and btn is not self.btn_close):
                    if btn is self.btn_close:
                        self.close()
                    else:
                        btn.click()
                    return True
        if ev.type() in (QEvent.MouseButtonPress, QEvent.MouseMove,
                         QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) \
                and obj in (self.menuBar(), getattr(self, "_path_bar", None)):
            self._drag_window(obj, ev)
        if ev.type() == QEvent.MouseButtonPress and isinstance(obj, QWidget) \
                and obj.window() is self:
            a = self.area()
            if a is not None:
                gp = obj.mapToGlobal(ev.position().toPoint())
                if not a.rect().contains(a.mapFromGlobal(gp)):
                    for ar in self.areas():
                        ar.clear_active_highlight()
        return super().eventFilter(obj, ev)

    def _top_strip_button(self, p: QPoint) -> QToolButton | None:
        """菜单栏上沿那一条：按 x 最近的原则把点击派给三键之一。

        三个键本体只有 40px 宽，用户把鼠标甩到窗口上边沿时常常落在键与键
        之间的 2px 空隙或键上方。以按钮中心划分归属，整条从最小化键左沿
        到窗口右沿都有落点；左边留给菜单项，不吞普通拖动。
        """
        btns = (self.btn_min, self.btn_max, self.btn_close)
        left = btns[0].mapTo(self, QPoint(0, 0)).x()
        if p.x() < left:
            return None
        centers = [(b.mapTo(self, QPoint(b.width() // 2, b.height() // 2)).x(), b)
                   for b in btns]
        return min(centers, key=lambda it: abs(p.x() - it[0]))[1]

    def _drag_window(self, obj, ev) -> None:
        """无边框窗口的拖动：按住菜单栏/路径栏的空白处移动整个窗口。

        菜单项上按下不算空白——那一下是要打开菜单，跟着拖窗会两个动作
        一起发生。双击空白处切换最大化，和系统标题栏的习惯一致。
        """
        et = ev.type()
        if et == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            if obj is self.menuBar() and \
                    self.menuBar().actionAt(ev.position().toPoint()) is not None:
                return
            self._drag_off = (ev.globalPosition().toPoint()
                              - self.frameGeometry().topLeft())
        elif et == QEvent.MouseMove:
            if self._drag_off is not None \
                    and ev.buttons() & Qt.LeftButton \
                    and not self.isMaximized():
                self.move(ev.globalPosition().toPoint() - self._drag_off)
        elif et == QEvent.MouseButtonRelease:
            self._drag_off = None
        elif et == QEvent.MouseButtonDblClick and obj is self.menuBar():
            self._toggle_max()

    def _toggle_max(self) -> None:
        """最大化 / 还原（无边框窗口没有系统按钮，自己接一个）。"""
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    @staticmethod
    def _group_state(g: Group) -> dict:
        """组状态快照：只存引用/列表副本，不复制数据数组。"""
        return {"ref": g, "path": g.path, "short": g.short,
                "header": list(g.header), "num": list(g.num),
                "series": list(g.series), "exprs": list(g.exprs),
                "processed": list(g.processed), "times": dict(g.times),
                "candidates": list(g.candidates), "x_any": list(g.x_any),
                "x_idx": g.x_idx, "x_kind": g.x_kind, "x_label": g.x_label,
                "x_col": g.x_col,
                # 改名相关的三样也要进撤销快照：不然改完名撤销，header 回去了
                # 而改名记录还留着，下次重载文件会把旧名字又套一遍
                "tag_custom": g.tag_custom, "renames": dict(g.renames),
                "orig_header": list(g.orig_header)}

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
        # 菜单项的置灰状态跟着栈走：只在弹出菜单时同步的话，用户在菜单
        # 打开着的情况下按 Ctrl+Z，条目状态会停在旧值。
        self._sync_undo_actions()

    def _restore_ui(self, snap: dict) -> bool:
        self._undo_loading = True
        self._loading = True
        prev_groups = list(self._groups)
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
                    g.x_label = rec.get("x_label", i18n.tr("x.index_label"))
                    g.x_col = rec.get("x_col", X_AUTO)
                    g.tag_custom = rec.get("tag_custom", g.tag_custom)
                    g.renames = dict(rec.get("renames") or {})
                    g.orig_header = list(rec.get("orig_header") or g.orig_header)
                    g._xcache.clear()
                    groups.append(g)
                self._groups = groups
                # 组名是算出来的（文件名 + 手改名），恢复快照后要重算一遍：
                # 否则撤销一次组改名，tag 还挂着新名字。
                self._retag_groups()
                # 配色按"列名小写"记账，列名随撤销回滚后把这本账对齐回
                # 当前名字，免得下次分配颜色时以为这些列还没配色
                # 配色按组记在 g.color_of 里；撤销后按恢复出来的曲线色对齐，
                # 免得下次补色/刷新时把旧颜色又翻出来
                for g in groups:
                    cmap = getattr(g, "color_of", None)
                    if isinstance(cmap, dict):
                        cmap.clear()
                    else:
                        cmap = {}
                        g.color_of = cmap
                    for s in g.series:
                        self._color_of[s.name.lower()] = s.color
                        if s.color:
                            cmap[s.name.lower()] = s.color
            narea = len(snap.get("areas") or [])
            while len(self.areas()) < narea:
                self.add_area()
            while len(self.areas()) > narea:
                self._close_area(len(self.areas()) - 1)
            # 数据源没变就别重挂：set_groups 每区都要重算一遍筛选掩码、
            # 再把每格重切一次曲线（27 格时约 90ms）。撤销的绝大多数动作
            # （改样式/改筛选/换布局）都不动数据源，这一遍纯属白干。
            if [id(g) for g in prev_groups] != [id(g) for g in self._groups]:
                for a in self.areas():
                    a.set_groups(self._groups)
            # 逐条曲线的颜色/线型/显示名先落下来，再重放各区的子图状态：
            # 反过来的话，refresh() 里已经按旧颜色切好曲线了，后面又没人重画
            # （以前靠最后统一 refresh 兜底，那一遍正是卡顿的来源）。
            for rec in snap.get("series") or []:
                ap = os.path.abspath(str(rec.get("group", "")))
                for g in self._groups:
                    if os.path.abspath(g.path) != ap:
                        continue
                    for s in g.series:
                        if s.name == rec.get("name"):
                            cvmodel.apply_series_record(s, rec)
            for idx, ad in enumerate(snap.get("areas") or []):
                # 共享项（筛选/标记/书签）只认第一份，避免逐区覆盖
                self._apply_area_dict(self.areas()[idx], idx, ad,
                                      write_shared=(idx == 0))
            cur = int(snap.get("current", 0))
            self.tabs.setCurrentIndex(max(0, min(cur, self.tabs.count() - 1)))
            # 不再统一 refresh 一遍：_apply_area_dict 里每格已经按快照刷过了，
            # 再刷一遍等于把整个工程重切两次曲线（撤销卡顿的主因）。
            self._rebuild_tree()
            self._mark_dirty()
            return True
        finally:
            self._loading = False
            self._undo_loading = False

    def _sync_undo_actions(self) -> None:
        """菜单弹出时刷新撤销/重做的可用态：栈空就置灰，别点了没反应。"""
        for name, stack in (("act_undo", self._undo_stack),
                            ("act_redo", self._redo_stack)):
            act = getattr(self, name, None)
            if act is not None:
                act.setEnabled(bool(stack))

    def undo(self) -> None:
        if not self._undo_stack:
            self._flash(i18n.tr("main.status.nothing_undo"), 3000)
            return
        snap = self._undo_stack.pop()
        cur = self._ui_snapshot()
        if self._restore_ui(snap):
            self._redo_stack.append(cur)
            self._sync_undo_actions()
            self._flash(i18n.tr("main.status.undone"), 2000)

    def redo(self) -> None:
        if not self._redo_stack:
            self._flash(i18n.tr("main.status.nothing_redo"), 3000)
            return
        snap = self._redo_stack.pop()
        cur = self._ui_snapshot()
        if self._restore_ui(snap):
            self._undo_stack.append(cur)
            self._sync_undo_actions()
            self._flash(i18n.tr("main.status.redone"), 2000)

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
            self, i18n.tr("main.recover.title"),
            i18n.tr("main.recover.text", files=len(files),
                    areas=len(data.get("areas") or [])),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r != QMessageBox.Yes:
            _remove_recovery()
            return
        if self.load_project(path):
            self._project_path = None       # 恢复的不算用户工程，保存时另选路径
            self._mark_dirty()
        _remove_recovery()

    def _unsaved_close_box(self) -> QMessageBox:
        """未保存退出提醒。

        以前用 ``QMessageBox.question()`` 便捷方法，三个按钮是 Qt 标准按钮，
        文字取自 Qt 自带翻译；没装中文翻译包时就显示英文 Save/Discard/Cancel。
        这里手工建框，逐个把按钮绑到词表 key 上（和 ``_ok_cancel`` 一个路子），
        切语言时跟着变。
        """
        box = QMessageBox(
            QMessageBox.Question,
            i18n.tr("main.close.title", name=APP_NAME),
            i18n.tr("main.close.unsaved"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            self)
        i18n.set_text(box.button(QMessageBox.Save), "btn.save")
        i18n.set_text(box.button(QMessageBox.Discard), "btn.discard")
        i18n.set_text(box.button(QMessageBox.Cancel), "btn.cancel")
        box.setDefaultButton(QMessageBox.Save)
        return box

    def closeEvent(self, ev) -> None:      # noqa: N802
        if ASK_BEFORE_CLOSE and self._dirty and self._groups:
            r = self._unsaved_close_box().exec()
            if r == QMessageBox.Cancel:
                ev.ignore()
                return
            if r == QMessageBox.Save and not self.save_project():
                ev.ignore()
                return
        self._save_app_settings()      # 关窗即存：下次打开沿用上次的设置
        _remove_recovery()
        super().closeEvent(ev)

    def _fit_screen(self) -> None:
        """初始尺寸收敛到屏幕可用区域。"""
        av = QApplication.primaryScreen().availableGeometry()
        w = min(1440, max(560, av.width() - 40))
        h = min(940, max(620, av.height() - 40))
        # 小屏（如 800x600 远程桌面）上可用高度可能小于 620：窗口再想高也不能
        # 超出屏幕，先把目标尺寸夹回可用区域，再把最小尺寸跟着降下来。
        w = max(320, min(w, av.width()))
        h = max(240, min(h, av.height()))
        # 右侧竖向工具条约 540px 高（二十来个控件），窗口再矮就会把按钮
        # 压到重叠；下限跟着抬到 620。
        self.setMinimumSize(min(680, w), min(620, h))
        self.resize(w, h)

    # -- 界面偏好：关闭即存、启动即还原 --------------------------------
    def _save_app_settings(self) -> None:
        """退出时把"软件设置"落盘：窗口/面板/分栏/全局绘图样式/工作目录。

        只存与**具体数据无关**的东西。数据、标记、筛选、A-B 属于工程文件，
        混进偏好会在下次打开别的数据时带出一个莫名其妙的现场。

        工作目录要存：用户把常用数据放在别的盘，每次启动都回到程序目录
        等于每次都要重新翻一遍（原实现只存了窗口和样式，注释写了工作目录
        但没真的存）。
        """
        kw: dict = {"window": self._window_state(),
                    "style": asdict(self._global_style)}
        wd = getattr(self, "_workdir", "")
        # 目录已不存在就存空串：下次启动老老实实回程序目录，而不是去试一个
        # 已经删掉的路径再闪一条"目录不可用"。
        kw["workdir"] = wd if (wd and os.path.isdir(wd)) else ""
        try:
            save_settings(**kw)
        except (OSError, TypeError, ValueError):
            pass        # 偏好文件写不进去不能拦住关窗

    def _restore_app_settings(self, geometry: bool = True) -> dict:
        """启动时套用上次的设置，返回读到的偏好（调用方还要用可以拿走）。

        ``geometry=False``（无头跑）只还原绘图样式，不碰窗口几何——
        命令行出图不该被上次的最大化状态牵着走。
        """
        st = load_settings()
        saved = st.get("style")
        if isinstance(saved, dict):
            known = {f.name for f in fields(PlotStyle)}
            try:
                self._global_style = PlotStyle(
                    **{k: v for k, v in saved.items() if k in known})
            except TypeError:
                pass
            for a in self.areas():
                a.default_style = replace(self._global_style)
                a.apply_style(self._global_style)
        if geometry:
            win = st.get("window")
            if isinstance(win, dict):
                self._apply_window_state(win)
            # 工作目录通常已由 __init__ 按偏好取好（见 _initial_workdir），
            # 这里只补"与当前不同"的情况（二次还原、或偏好被外部改过）。
            wd = st.get("workdir")
            if (isinstance(wd, str) and wd
                    and os.path.normcase(wd) != os.path.normcase(self._workdir)
                    and os.path.isdir(wd)):
                self.set_workdir(wd)
        return st

    # -- 顶部工作目录栏（横贯全宽）-------------------------------------
    def _build_path_bar(self) -> None:
        bar = QWidget()
        bar.setObjectName("pathBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(4)

        cap = QLabel()
        i18n.set_text(cap, "main.path.title")
        cap.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap)

        self.path_edit = QLineEdit()
        i18n.set_text(self.path_edit, "main.path.enter", slot="placeholder")
        self.path_edit.returnPressed.connect(self._on_path_enter)
        lay.addWidget(self.path_edit, 1)

        # 两个图标按钮：只放图形，不放字符（"…" 缩到按钮里就剩一个黑点）
        self.btn_up = QPushButton()
        self.btn_up.setIcon(_glyph_icon("up", 15, FG))
        self.btn_up.setIconSize(QSize(15, 15))
        self.btn_up.setFixedSize(30, 26)
        i18n.set_text(self.btn_up, "main.path.parent", slot="tooltip")
        self.btn_up.clicked.connect(self._go_up)
        lay.addWidget(self.btn_up)

        self.btn_browse = QPushButton()
        self.btn_browse.setIcon(_glyph_icon("folder", 15, FG))
        self.btn_browse.setIconSize(QSize(15, 15))
        self.btn_browse.setFixedSize(30, 26)
        i18n.set_text(self.btn_browse, "main.path.browse", slot="tooltip")
        self.btn_browse.clicked.connect(self._browse_dir)
        lay.addWidget(self.btn_browse)

        self._path_bar = bar
        self._path_lay = lay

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
        # 整节折叠后只剩一行标题，"全部折叠"既没有可折叠的内容，也会被
        # 封顶后的高度裁掉半截——跟着树一起隐藏，展开时再恢复。
        self.btn_fold.setVisible(on)
        # 组名行栈贴在 tree 上方、有"至少一行"的 minimumSizeHint：只藏 tree
        # 它仍占一行高，折叠后就在标题下露出被压扁的组名（截图里那截文字）。
        # 跟着 tree 一起藏，_wsec 才能真正收缩到只剩标题行。
        self.sticky.setVisible(on)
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
        self.btn_files = self._section_header("", "")
        i18n.set_text(self.btn_files, "tree.files.title")
        i18n.set_text(self.btn_files, "tree.files.tip", slot="tooltip")
        self.btn_files.toggled.connect(self._toggle_file_section)
        flay.addWidget(self.btn_files)

        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderLabels([i18n.tr("tree.files.title"), i18n.tr("tree.size"), i18n.tr("tree.modified")])
        for _i, _k in enumerate(("tree.files.title", "tree.size", "tree.modified")):
            i18n.set_text(self.file_tree, _k, slot=f"header:{_i}")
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
        i18n.set_text(self.file_tree, "tree.files.tree_tip", slot="tooltip")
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
        self.btn_ws = self._section_header("", "")
        i18n.set_text(self.btn_ws, "tree.workspace.title")
        i18n.set_text(self.btn_ws, "tree.workspace.tip", slot="tooltip")
        self.btn_ws.toggled.connect(self._toggle_ws_section)
        hl.addWidget(self.btn_ws)
        hl.addStretch(1)

        self.btn_fold = QToolButton()
        i18n.set_text(self.btn_fold, "tree.collapse_all")
        i18n.set_text(self.btn_fold, "tree.collapse_all.tip", slot="tooltip")
        self.btn_fold.setAutoRaise(True)
        self.btn_fold.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        self.btn_fold.clicked.connect(self._toggle_fold_all)
        hl.addWidget(self.btn_fold, 0, Qt.AlignTop)
        wlay.addWidget(head)

        self.filter = QLineEdit()
        i18n.set_text(self.filter, "tree.filter.ph", slot="placeholder")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        wlay.addWidget(self.filter)

        self.tree = QTreeWidget()
        # 表头藏掉：顶上那几条"滚出去的组名"改由 cvsticky 自己画（表头只能写
        # 一行，而滚到深处要把前面几组也一起摆出来，好一键点回去）。
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(0)
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(14, 14))
        self.tree.setAlternatingRowColors(True)
        self.tree.itemChanged.connect(self._on_tree_changed)
        self.tree.itemExpanded.connect(self._on_group_fold_changed)
        self.tree.itemCollapsed.connect(self._on_group_fold_changed)
        self.tree.itemClicked.connect(self._on_tree_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_tree_menu)
        i18n.set_text(self.tree, "tree.tree.tip", slot="tooltip")

        # 组名行栈：滚出视口的组名按顺序摞在列表上方（自己画的行，占位而不是
        # 盖在列表上），点哪一行就展开并跳回哪一组。不另加常驻按钮。
        # 行栈和列表之间不留缝——它俩是「粘住的表头 + 列表」，不是两块界面。
        self.sticky = StickyGroupHeader(self.tree, on_click=self._jump_to_group)
        tree_box = QWidget()
        box_lay = QVBoxLayout(tree_box)
        box_lay.setContentsMargins(0, 0, 0, 0)
        box_lay.setSpacing(0)
        box_lay.addWidget(self.sticky, 0)
        box_lay.addWidget(self.tree, 1)
        wlay.addWidget(tree_box, 1)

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
        """真正的菜单栏放在窗口最顶部（不再用工具栏占一行）。

        文本走稳定 key（i18n.set_text）：绑定记在控件上，切语言时按 key 重渲染，
        不再依赖旧词典的中文原文匹配。
        """
        mb = self.menuBar()
        mb.setNativeMenuBar(False)      # 自绘，样式和各平台一致
        # PySide2（Win7 版）下 addMenu("") 返回的 QMenu 包装对象带 Python 所有权，
        # 不保留引用会在函数返回后被回收、连带删掉 C++ 菜单；PySide6 无此问题。
        # 统一把顶层菜单和子菜单挂在 self 上保活。
        self._menus: list[QMenu] = []

        def _act(key: str, tip: str | None = None, **kw) -> QAction:
            """建一个菜单动作并把文本/提示绑到 key 上（kw 供占位符使用）。"""
            a = QAction(self)
            i18n.set_text(a, key, **kw)
            if tip:
                i18n.set_text(a, tip, slot="tooltip")
            return a

        def _menu(key: str) -> QMenu:
            # 用 QMenu(mb) + addMenu(menu)：PySide2/Qt5 下 addMenu("") 返回的
            # 菜单在窗口显示重算样式时会被销毁，显式挂父对象可避开。
            m = QMenu(mb)
            self._menus.append(m)
            mb.addMenu(m)
            i18n.set_text(m, key, slot="title")
            return m

        m_file = _menu("menu.file")
        act_import = _act("menu.file.import")
        act_import.setShortcut(QKeySequence("Ctrl+O"))
        act_import.triggered.connect(self.open_csv)
        m_file.addAction(act_import)
        self.addAction(act_import)

        act_psave = _act("menu.file.save_proj", "tip.file.save_proj")
        act_psave.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_psave.triggered.connect(lambda: self.save_project())
        m_file.addAction(act_psave)
        self.addAction(act_psave)

        act_pload = _act("menu.file.load_proj", "tip.file.load_proj")
        act_pload.setShortcut(QKeySequence("Ctrl+Shift+O"))
        act_pload.triggered.connect(lambda: self.load_project())
        m_file.addAction(act_pload)
        self.addAction(act_pload)

        m_file.addSeparator()
        act_der = _act("menu.file.derived", "tip.file.derived")
        act_der.setShortcut(QKeySequence("Ctrl+Shift+D"))
        act_der.triggered.connect(lambda: self.open_derived_dialog())
        m_file.addAction(act_der)
        self.addAction(act_der)

        act_data = _act("menu.file.export_data", "tip.file.export_data")
        act_data.setShortcut(QKeySequence("Ctrl+Shift+E"))
        act_data.triggered.connect(lambda: self.export_data())
        m_file.addAction(act_data)
        self.addAction(act_data)

        m_file.addSeparator()
        act_quit = _act("menu.file.quit")
        act_quit.triggered.connect(self.close)
        m_file.addAction(act_quit)
        self.addAction(act_quit)

        # 这两项只有一件事要做：直接放在菜单栏上点一下就执行，不再套一层菜单
        act_style = _act("menu.style", "tip.style")
        act_style.setShortcut(QKeySequence("Ctrl+E"))
        act_style.triggered.connect(lambda: self.open_style_dialog())
        mb.addAction(act_style)
        self.addAction(act_style)

        m_export = _menu("menu.export_img")
        act_export = _act("menu.export_img.current", "tip.export_img.current")
        act_export.setShortcut(QKeySequence("Ctrl+S"))
        act_export.triggered.connect(self.export_image)
        m_export.addAction(act_export)
        self.addAction(act_export)
        act_batch = _act("menu.export_img.batch", "tip.export_img.batch")
        act_batch.triggered.connect(lambda: self.batch_export_images())
        m_export.addAction(act_batch)
        self.addAction(act_batch)

        m_view = _menu("menu.view")
        # 撤销/重做：既挂在窗口上当快捷键，也进菜单——纯快捷键在菜单里
        # 看不到，用户不知道这版有没有（原注释"不进菜单"已按反馈改掉）。
        # 可撤销/可重做的状态在菜单弹出时现取，别让菜单项一直亮着。
        act_undo = _act("menu.view.undo")
        act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        act_undo.triggered.connect(self.undo)
        m_view.addAction(act_undo)
        self.addAction(act_undo)
        self.act_undo = act_undo
        act_redo = _act("menu.view.redo")
        act_redo.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        act_redo.triggered.connect(self.redo)
        m_view.addAction(act_redo)
        self.addAction(act_redo)
        self.act_redo = act_redo
        m_view.aboutToShow.connect(self._sync_undo_actions)
        act_undo.setEnabled(bool(getattr(self, "_undo_stack", None)))
        act_redo.setEnabled(bool(getattr(self, "_redo_stack", None)))
        m_view.addSeparator()
        self.act_side = _act("menu.view.side", "tip.view.side")
        self.act_side.setCheckable(True)
        self.act_side.setChecked(True)
        self.act_side.setShortcut(QKeySequence("F9"))
        self.act_side.toggled.connect(self._toggle_side_panel)
        m_view.addAction(self.act_side)
        self.addAction(self.act_side)       # 让 F9 在窗口范围内生效

        self.act_bottom = _act("menu.view.bottom", "tip.view.bottom")
        self.act_bottom.setCheckable(True)
        self.act_bottom.setChecked(False)
        self.act_bottom.setShortcut(QKeySequence("F10"))
        self.act_bottom.toggled.connect(self._toggle_bottom_panel)
        m_view.addAction(self.act_bottom)
        self.addAction(self.act_bottom)

        # 游标显示效果已移到绘图区顶部工具条（「游标」按钮）——它调的是
        # 单个绘图区的显示，够不着主窗口这一层。

        # 界面主题：互斥勾选，选完立即生效并写进偏好文件（下次启动沿用）
        m_view.addSeparator()
        m_theme = QMenu("", self)
        self._menus.append(m_theme)
        i18n.set_text(m_theme, "menu.view.theme", slot="title")
        m_view.addMenu(m_theme)
        self._theme_acts: dict[str, QAction] = {}
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        for key in cvtheme.theme_names():
            act = QAction("", self)
            # 主题名走词表：英文界面下不出现"深色/午夜蓝"这种中文标签。
            # 新主题若还没加词条，退回 cvtheme 里的 label，不至于显示 key。
            _lk = f"theme.{key}"
            if i18n.tr(_lk) == _lk:
                act.setText(cvtheme.theme_label(key))
            else:
                i18n.set_text(act, _lk)
            act.setCheckable(True)
            act.setChecked(key == THEME_NAME)
            act.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            self._theme_group.addAction(act)
            m_theme.addAction(act)
            self._theme_acts[key] = act

        # 语言：互斥勾选，即时生效（无需重启），写进偏好下次沿用
        m_lang = QMenu("", self)
        self._menus.append(m_lang)
        i18n.set_text(m_lang, "menu.view.lang", slot="title")
        m_view.addMenu(m_lang)
        self._lang_acts: dict[str, QAction] = {}
        self._lang_group = QActionGroup(self)
        self._lang_group.setExclusive(True)
        for key, label_key in (("zh", "lang.zh"), ("en", "lang.en")):
            act = QAction(i18n.tr(label_key), self)
            act.setCheckable(True)
            act.setChecked(key == i18n.LANG)
            act.triggered.connect(lambda _c=False, k=key: self.set_language(k))
            self._lang_group.addAction(act)
            m_lang.addAction(act)
            self._lang_acts[key] = act

        # 启动提示画面开关：默认开启；关闭后下次启动直接进主界面。
        # 这是唯一的关闭入口（卡片上不再放开关），菜单弹出时按偏好重新同步勾选。
        m_view.addSeparator()
        self.act_splash = _act("menu.view.splash", "tip.view.splash")
        self.act_splash.setCheckable(True)
        self.act_splash.setChecked(cvsplash.splash_enabled())
        self.act_splash.toggled.connect(self._set_show_splash)
        m_view.addAction(self.act_splash)
        m_view.aboutToShow.connect(self._sync_splash_act)

        act_about = QAction(self)
        i18n.set_text(act_about, "menu.about")
        act_about.triggered.connect(self._show_about)
        self.menuBar().addAction(act_about)
        self._build_window_buttons()

    def _build_window_buttons(self) -> None:
        """品牌图标贴菜单栏左端，最小化/最大化/关闭贴菜单栏右端。

        无边框窗口自己管这一行。两端都用菜单栏的 cornerWidget，不额外占一行。
        但三键（1.4.30 起）不是 cornerWidget，而是自己定位在 y=0 的子控件：
        菜单栏为了让菜单文字与图标、三键对齐，加了 4px 的上 padding，cornerWidget
        会跟着这 4px 一起往下掉，三键顶边就离开窗口上沿——贴边点击还在（有热区），
        可贴边悬停不亮。定位成子控件后顶边恒在 y=0，padding 只作用在菜单项上。
        """
        mb = self.menuBar()

        # —— 左端：品牌图标（原窗口标题那行缩成这样一枚 16px 图标）——
        # 必须给 parent：无父的 QWidget 在 Python 侧拥有所有权，函数一返回
        # 就被回收，cornerWidget 会变成悬空指针（读回来是 None）。
        brand_box = QWidget(mb)
        bl = QHBoxLayout(brand_box)
        # 下边距 4px 抵消菜单栏的上 padding：16px 图标才能在 32px 的内容区里
        # 落到中线 16（不抵消就会低 2px，跟菜单文字、三键错开）。
        bl.setContentsMargins(6, 0, 4, 0)
        bl.setSpacing(0)
        self._brand = QLabel()
        self._brand.setPixmap(_app_icon().pixmap(QSize(16, 16)))
        self._brand.setFixedSize(16, 16)
        self._brand.setToolTip(APP_NAME)
        bl.addWidget(self._brand)
        mb.setCornerWidget(brand_box, Qt.TopLeftCorner)

        # —— 右端：窗口三键 ——
        box = QWidget(mb)
        box.setObjectName("winBox")
        self._win_box = box
        lay = QHBoxLayout(box)
        # 右/下不留白：让关闭键贴住窗口右上角。左边留 6px 和三键隔开。
        # 键间不留缝（1.4.29）：从最小化键左沿到窗口右沿是连续三个键，贴边、
        # 停在键缝里都是真悬停，hover 由 QSS 自然给。
        lay.setContentsMargins(6, 0, 0, 0)
        lay.setSpacing(0)

        def btn(glyph: str, key: str, slot, close: bool = False,
                name: str = "winBtn") -> QToolButton:
            b = QToolButton()
            b.setText(glyph)
            # 40x32：占满菜单栏内容高度（32 + 1px 下边框 = 33），顶边落在
            # 窗口 y=0，光标贴到最上沿就等于悬停在键上。符号字号在样式表里。
            b.setFixedSize(_WIN_BTN_W, _WIN_BTN_H)
            b.setAutoRaise(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName(name)
            i18n.set_text(b, key, slot="tooltip")
            b.clicked.connect(slot)
            lay.addWidget(b)
            return b

        self.btn_min = btn("−", "win.min", self.showMinimized)
        # 最大化键单独一个 objectName：□ 的墨迹天生比 − / × 低 1px，
        # 样式表里给它多抬 1px，三个符号的中线才落在同一条线上。
        self.btn_max = btn("□", "win.max", self._toggle_max, name="winBtnMax")
        self.btn_close = btn("×", "win.close", self.close, True, "winBtnClose")

        # 只靠 cornerWidget 占住右侧这一段的宽度，让菜单项不会排到三键底下；
        # 三键本体是菜单栏的子控件，几何由 _place_window_buttons() 管。
        holder = QWidget(mb)
        holder.setFixedWidth(_WIN_BTN_W * 3 + 6)
        holder.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        mb.setCornerWidget(holder, Qt.TopRightCorner)

        # 菜单栏定高：QSS 的上 padding 会被算进 sizeHint（33 → 41），三键现在
        # 已经不参与 sizeHint 了，靠这行把多出来的 8px（上下各 4px）压掉，
        # 厚度与 1.4.29 一致（32 + 1px 下边框 = 33），三键正好 32px 高、顶在 y=0。
        # 取 max 是为了系统字体调大时菜单项还能撑高，不至于被裁。
        mb.setFixedHeight(max(_WIN_BTN_H + 1, mb.sizeHint().height() - 8))
        mb.installEventFilter(self)
        self._place_window_buttons()

    def _place_window_buttons(self) -> None:
        """把三键摆到菜单栏右上角、顶边压 y=0（菜单栏 resize 后要重摆一次）。"""
        mb = self.menuBar()
        box = getattr(self, "_win_box", None)
        if box is None or box.parentWidget() is not mb:
            return
        w = _WIN_BTN_W * 3 + 6
        box.setGeometry(mb.width() - w, 0, w, _WIN_BTN_H)
        box.raise_()

    def _show_about(self) -> None:
        """打开功能介绍窗口（内嵌 HTML，版本取自 APP_VERSION）。"""
        cvabout.show_about(self)

    def _sync_splash_act(self) -> None:
        """菜单弹出时同步"启动时显示提示画面"的勾选状态。"""
        act = getattr(self, "act_splash", None)
        if act is not None:
            act.setChecked(cvsplash.splash_enabled())

    @staticmethod
    def _set_show_splash(on: bool) -> None:
        """写回启动提示画面开关（下次启动生效）。"""
        cvsplash.set_splash_enabled(bool(on))

    def set_theme(self, name: str) -> None:
        """切换界面主题：立即生效、写进偏好文件，下次启动沿用。"""
        key = apply_theme(name, QApplication.instance(), self)
        sticky = getattr(self, "sticky", None)
        if sticky is not None:
            sticky.refresh_theme()   # 行栈是自己画的，换主题后按新 token 重绘
        save_settings(theme=key)
        act = self._theme_acts.get(key)
        if act is not None:
            act.setChecked(True)
        # 不再浮一条"已切换到 XX 主题"：菜单里的勾选、以及整窗颜色当场变了，
        # 本身就是反馈；右下角那块位置只留给真正会出错、需要解释的操作。

    def set_language(self, lang: str) -> None:
        """切换界面语言：即时生效（重译当前窗口），写进偏好下次沿用。

        只按控件自己记的 key 重渲染；数据文本从不进 tr，天然不会被翻。
        对话框/菜单是每次弹出重建的，创建时已按当前语言 tr。
        """
        i18n.set_lang(lang)
        i18n.retranslate_keys(self)
        # 工作区树与文件树的 item 不是 QObject，tooltip 存不进 _tr_bind，
        # 只能整棵重建——它们各自按 UserRole 重算 tooltip，展开态由
        # _ws_folded 保存、文件树无折叠态，重建不会丢用户状态。
        try:
            self._rebuild_tree()
        except Exception as exc:            # noqa: BLE001
            # 切语言不该因为一棵树没重建就断开：剩下的控件照样重渲染，
            # 但树会停在旧文案上——这条必须留下痕迹，否则只能靠肉眼发现。
            cvlog.warn_failed("rebuild tree after language switch", exc)
        try:
            self._refresh_files()
        except Exception as exc:            # noqa: BLE001
            cvlog.warn_failed("refresh file list after language switch", exc)
        # 第三类：内容随状态拼出来的提示（筛选条件列表、坐标轴标题…），
        # 既没有固定 key 也不在控件属性里，只能按当前语言重算一遍。
        for _area in self.areas():
            _area.retranslate_dynamic()
        # 语言菜单当前语言条目文字同步（English 两种语言下都一样，中文会变）
        for key, label_key in (("zh", "lang.zh"), ("en", "lang.en")):
            act = self._lang_acts.get(key)
            if act is not None:
                act.setText(i18n.tr(label_key))
                act.setChecked(key == i18n.LANG)
        # 标题栏跟着换；不浮"界面语言已切换"这类提示——菜单里的勾选和
        # 满窗文案的变化已经说明一切，右下角只留给需要解释的操作结果。
        self.setWindowTitle(APP_TITLE)
        # 底部 A-B 面板的顶部提示是动态 setText（没绑 key），retranslate_keys
        # 刷不到；用缓存的统计行重算一遍，参考值计数也一起重译。
        self._retranslate_ab_panel()

    def _set_ab_info(self, a, rows) -> None:
        """底栏那行 A-B 提示：区间值 + 跨度 + 参与曲线数。

        "今天 / 只有日期"这类显示规则在 _fmt_ab_x 里，这里只负责拼文本。
        提示是动态 setText（没绑词表 key），切语言时要靠 _last_ab_rows 重放，
        所以这段逻辑被两处调用，收成一个方法。
        """
        try:
            kind = rows[0]["xkind"]
            bj = bool(rows[0].get("bj"))
            donly = bool(rows[0].get("date_only"))
            # 顶栏这行也是"区间统计"的一部分：A/B 与跨度跟统计小数位走，
            # 否则表格里已经改了、抬眼一看顶栏还是 2 位，很像没生效。
            digits = getattr(self._global_style, "stat_digits", 2)
            self.ab_info.setText(i18n.tr(
                "ab.info",
                a=_fmt_ab_x(a.ab_a, kind, bj, donly, digits),
                b=_fmt_ab_x(a.ab_b, kind, bj, donly, digits),
                span=_fmt_ab_span(abs(a.ab_b - a.ab_a), kind, digits),
                n=len(rows)))
        except (KeyError, IndexError, TypeError):
            pass

    def _retranslate_ab_panel(self) -> None:
        """切语言后重算底部 A-B 面板的动态提示（ab_info / truth_info）。"""
        if not hasattr(self, "ab_info"):
            return
        rows = getattr(self, "_last_ab_rows", None)
        a = self.area()
        if not rows or a is None or not a.ab_on:
            self.ab_info.setText(i18n.tr("ab.hint") if rows else "")
            self._sync_truth_ui(a)
            return
        self._set_ab_info(a, rows)
        self._sync_truth_ui(a)

    def set_cursor_effect(self, key: str, value) -> None:
        """调整游标显示效果：竖线/读数/时间块/作用范围，立即生效并持久化。"""
        cvc.set_cursor_config(**{key: value})
        for area in self.areas():
            all_sp = list(area.subplots) + list(getattr(area, "_parked", []))
            for sp in all_sp:
                canvas = getattr(sp, "canvas", None)
                if canvas is not None and hasattr(canvas, "apply_cursor_config"):
                    canvas.apply_cursor_config()
                # 三维页的移动点也归游标开关管：全关时把它一起收掉，
                # 否则切回三维还留着上一个位置的点
                if hasattr(sp, "sync_3d_marks"):
                    sp.sync_3d_marks()
            # 每个绘图区顶部各有一份「游标」菜单，勾选状态要全部跟上
            acts = getattr(area, "_cursor_acts", {})
            if key in acts:
                acts[key].setChecked(bool(value))
            if key == "scope":
                # 切到"当前子图"后 _on_hover 不再刷兄弟格：把上一轮的投影
                # （参考线 + 轴下时间块）就地收掉，否则它们会一直挂在别的格上。
                for sp in all_sp:
                    canvas = getattr(sp, "canvas", None)
                    guide = getattr(canvas, "_guide", None)
                    if guide is not None and guide.isVisible():
                        canvas.show_guide(None)
                for k, act in getattr(area, "_cursor_scope_acts", {}).items():
                    act.setChecked(k == str(value))
        save_settings(cursor=dict(cvc.cursor_cfg()))

    def refresh_theme(self) -> None:
        """把当前主题刷到窗口里所有常驻控件（画布、图标、文件树）。"""
        for area in self.areas():
            area.refresh_theme()
        _restyle_glyph_buttons(self, FG)
        self.btn_up.setIcon(_glyph_icon("up", 15, FG))
        self.btn_browse.setIcon(_glyph_icon("folder", 15, FG))
        try:
            self._refresh_files()      # 文件树的文件夹/文件图标用当前灰阶重画
        except Exception as exc:       # noqa: BLE001
            cvlog.warn_failed("refresh file icons after theme switch", exc)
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
        cap = QLabel()
        i18n.set_text(cap, "ab.title")
        cap.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        head.addWidget(cap)
        self.ab_info = QLabel("")
        self.ab_info.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        head.addWidget(self.ab_info, 1)

        # 均方根误差需要参考值，而且**每条曲线各设各的**：点开一张表逐条选
        self.truth_info = QLabel("")
        self.truth_info.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        head.addWidget(self.truth_info)
        self.btn_truth = QPushButton()
        i18n.set_text(self.btn_truth, "btn.truth")
        self.btn_truth.setObjectName("flatBtn")
        # 高度/宽度全部交给 sizeHint：QSS 的 padding 与当前字号都算在里面，
        # 系统缩放或调大字号时按钮自己会跟着长，不会把文字裁掉。
        # Fixed 策略让布局始终按 sizeHint 分配：头部空间再紧也不会压缩文字。
        self.btn_truth.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        i18n.set_text(self.btn_truth, "tip.truth.button", slot="tooltip")
        self.btn_truth.clicked.connect(self._open_truth_dialog)
        head.addWidget(self.btn_truth)

        self.btn_export_stats = QPushButton()
        i18n.set_text(self.btn_export_stats, "btn.export_stats")
        self.btn_export_stats.setObjectName("flatBtn")
        # 高度/宽度全部交给 sizeHint：QSS 的 padding 与当前字号都算在里面，
        # 系统缩放或调大字号时按钮自己会跟着长，不会把文字裁掉。
        self.btn_export_stats.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        i18n.set_text(self.btn_export_stats, "tip.export_stats", slot="tooltip")
        self.btn_export_stats.clicked.connect(lambda: self.export_ab_stats())
        head.addWidget(self.btn_export_stats)
        lay.addLayout(head)

        self.ab_table = QTableWidget(0, len(AB_COLUMNS))
        self.ab_table.setHorizontalHeaderLabels([i18n.tr(c) for c, _ in AB_COLUMNS])
        for _i, (_k, _) in enumerate(AB_COLUMNS):
            i18n.set_text(self.ab_table, _k, slot=f"header:{_i}")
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
            self._last_ab_rows = None
            self._hide_bottom_panel()
            return
        rows = list(rows or [])
        # 缓存最后一次的统计行：顶部提示是动态 setText（没绑词表 key），
        # 切语言时 retranslate_keys 刷不到它，靠这份缓存重放一遍。
        self._last_ab_rows = rows
        self._fill_ab_table(rows)
        if rows and a is not None and a.ab_on:
            self._set_ab_info(a, rows)
            if not self.act_bottom.isChecked() and not self._bottom_hidden_by_user:
                self.act_bottom.setChecked(True)
            self._sync_truth_ui(a)
        elif not rows:
            self.ab_info.setText(i18n.tr("ab.hint"))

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
        """底栏「设置参考值」按钮的提示：当前有几条曲线设了参考值。"""
        if not hasattr(self, "truth_info"):
            return
        if area is None:
            self.truth_info.setText("")
            return
        n = len([k for k, v in area.truth_modes.items() if v and v[0] != "none"])
        total = len(area.ab_curve_list())
        self.truth_info.setText(i18n.tr("ab.truth_count", n=n, total=total) if total else "")

    def _open_truth_dialog(self) -> None:
        """每条曲线各自的参考值。"""
        a = self.area()
        if a is None:
            return
        curves = a.ab_curve_list()
        if not curves:
            self._flash(i18n.tr("ab.plot_first"), 5000)
            return
        dlg = TruthDialog(curves, a.filter_columns(), a.truth_modes, self)
        if dlg.exec() != QDialog.Accepted:
            return
        a.truth_modes = dlg.modes()
        a._ab_update()
        self._sync_truth_ui(a)

        # 内容比表宽（窄窗口 + 21 列）时保持内容宽度，让它出横向滚动条：
        # 硬压列宽会把曲线名/数字挤成两行，比滚动条更难读


    # -- 绘图区管理 ----------------------------------------------------
    def add_area(self, name: str | None = None, rows: int = DEFAULT_ROWS,
                 cols: int = DEFAULT_COLS) -> PlotArea:
        """新建绘图区；不指定行列时用默认布局 2×2。"""
        self._record_undo()
        self._area_seq += 1
        area = PlotArea(name or i18n.tr("name.area", n=self._area_seq),
                        rows, cols)
        # 先把共享库接上再放数据：后续 push_filter / sync_events 都读写共享项
        area.use_shared_store(self._shared_marks)
        area.changed.connect(self._on_area_changed)
        area.subplot_clicked.connect(self._on_subplot_clicked)
        area.ab_stats.connect(self._on_ab_stats)
        # 新绘图区沿用全局样式（整区/全局改过字体等设置后要继承）
        area.default_style = replace(self._global_style)
        area.apply_style(self._global_style)
        area.set_groups(self._groups)
        self.tabs.addTab(area, area.area_name)
        # 绘图区的切换/新增/关闭/改名走头部工具条（tab 栏已并入那一行）
        area.area_combo.activated.connect(
            lambda i: self.tabs.setCurrentIndex(i))
        area.btn_prev_area.clicked.connect(lambda: self._cycle_area(-1))
        area.btn_next_area.clicked.connect(lambda: self._cycle_area(1))
        area.btn_add_area.clicked.connect(lambda: self.add_area())
        # "+" 右键：新建 / 复制当前绘图区（复制整页也从这里进，不用先找下拉）
        area.btn_add_area.setContextMenuPolicy(Qt.CustomContextMenu)
        area.btn_add_area.customContextMenuRequested.connect(
            lambda pos, a=area: self._add_area_button_menu(a, pos))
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
            # 竖排名字的长度就是控件高度，改名后要让它重算一遍
            cb.updateGeometry()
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
        m.addAction(i18n.tr("area.rename"),
                    lambda: self._rename_area(self.tabs.indexOf(area)))
        m.addAction(i18n.tr("area.add"), lambda: self.add_area())
        m.addAction(i18n.tr("area.copy"),
                    lambda: self.copy_area_to_new_area(area))
        act = m.addAction(i18n.tr("area.close_short"),
                          lambda: self._close_area(self.tabs.indexOf(area)))
        act.setEnabled(self.tabs.count() > 1)
        return m

    def _add_area_button_menu(self, area: "PlotArea", pos) -> None:
        """绘图区头部 "+" 的右键菜单：新建，或把当前这页复制一份。"""
        m = QMenu(self)
        m.addAction(i18n.tr("area.add"), lambda: self.add_area())
        m.addAction(i18n.tr("area.copy"),
                    lambda: self.copy_area_to_new_area(area))
        m.exec(area.btn_add_area.mapToGlobal(pos))

    def copy_area_to_new_area(self, src=None) -> "PlotArea | None":
        """把整个绘图区（布局 + 每格内容 + 样式 + 筛选 + A-B）复制成新绘图区。

        走工程里那套 area 快照往返（``_area_dict`` → ``_apply_area_dict``），
        所以子图布局、行列拆分、收起的子图、逐条曲线勾选、横轴、3D 配置、
        A-B、书签、标记、筛选、可视范围全都一处不漏。复制出来的是独立的一份，
        改它不会动到原来那页。
        """
        src = src if src is not None else self.area()
        if src is None:
            return None
        if getattr(src, "derived", None):
            # 频谱这类派生区的数据是按来源参数现算的，复制快照只会得到空图
            self._flash(i18n.tr("area.copy_no_derived"), 5000)
            return None
        snapshot = self._area_dict(src)
        suffix = i18n.tr("area.copy_suffix")
        new = self.add_area(src.area_name + suffix, src.rows, src.cols)
        snapshot["name"] = src.area_name + suffix
        idx = self.tabs.indexOf(new)
        # 共享项已经在库里，副本只复制本区自己的状态
        self._apply_area_dict(new, idx, snapshot, write_shared=False)
        self.tabs.setTabText(idx, snapshot["name"])
        self.tabs.setCurrentWidget(new)
        self._sync_area_selectors()
        self._mark_dirty()
        self._flash(i18n.tr("area.copied", name=new.area_name), 5000)
        return new

    def copy_subplot_to_new_area(self, sp) -> "PlotArea":
        """把某个子图（含勾选、横轴、样式、数据范围、筛选、游标、3D）复制成新绘图区。"""
        # 源绘图区要按子图去找：调用时当前页未必是它（比如刚看过频谱页）
        src = getattr(sp, "owner_area", None) or self.area()
        area = self.add_area(sp.display_name() + i18n.tr("area.zoom_suffix"), 1, 1)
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
        new_sp.canvas.set_tips(sp.canvas.tip_state())
        # 横纵范围都照搬：放大后一眼就是同一段数据。以前只搬纵轴，
        # `refresh()` 会把横轴自动拟合成全量，用户放大好的窗口一复制就丢。
        (_x0, _x1), (y0, y1) = sp.canvas.getPlotItem().vb.viewRange()
        try:
            vb_new = new_sp.canvas.getPlotItem().vb
            vb_new.setXRange(float(_x0), float(_x1), padding=0)
            vb_new.setYRange(y0, y1, padding=0)
        except (TypeError, ValueError):
            pass
        if sp._in_3d and sp._3d_rows:
            # 逐行配置原样复制：三列一样但组/图例名/颜色不同也不一样
            new_sp._apply_3d_config(
                [replace(r) for r in sp._3d_rows], switch=False)
        elif sp._in_3d and sp._3d_cols:
            new_sp._show_3d(*sp._3d_cols)
        if sp._in_3d and getattr(new_sp, "view3d", None) is not None:
            # _apply_3d_config(switch=False) 只备数据、不切页：源子图停在三维
            # 页时，复制出来的那格必须一起切过去，否则得到一张空的二维图
            # ——用户报的"复制子图到新绘图区好像失效了"就是这个。
            if new_sp._3d_curves:
                # 视角/缩放也照搬：复制过来一眼是同一个角度，不用再转一遍
                for attr in ("_yaw", "_pitch", "_zoom", "_panx", "_pany"):
                    if hasattr(sp.view3d, attr):
                        setattr(new_sp.view3d, attr, getattr(sp.view3d, attr))
                new_sp.view3d._redraw()
            new_sp._stack.setCurrentWidget(new_sp.view3d)
            new_sp._in_3d = True
            new_sp._sync_3d_marks()
        if src is not None and src.ab_on:
            area.set_ab_mode(src.ab_mode)
            area.set_ab(src.ab_a, src.ab_b)
        area.set_active(new_sp)
        self.tabs.setCurrentWidget(area)
        self._flash(i18n.tr("area.copied", name=area.area_name), 5000)
        return area

    def apply_settings_to_group(self, dst_group) -> None:
        """工作区右键入口：把当前绘图区的设置按列序号套到目标数据源。"""
        src = self.area()
        if src is None or dst_group is None:
            return
        if getattr(src, "derived", None) or src.is_spectrum_area():
            self._flash(i18n.tr("dlg.apply.no_cols"), 5000)
            return
        src_group = src.data_source_of(src.active)
        if src_group is None:
            self._flash(i18n.tr("dlg.apply.no_cols"), 5000)
            return

        # 按列序号生成对应表：源第 i 列 → 目标第 i 列
        dst_by_idx = {s.idx: s for s in dst_group.series}
        pairs: list[tuple[int, str, str | None]] = []
        for s in src_group.series:
            d = dst_by_idx.get(s.idx)
            pairs.append((s.idx, s.name, d.name if d is not None else None))
        if not any(d is not None for _i, _s, d in pairs):
            self._flash(i18n.tr("dlg.apply.no_cols"), 6000)
            return

        areas = [(i, a.area_name) for i, a in enumerate(self.areas())]
        dlg = ApplySettingsDialog(
            src.area_name, src_group.tag or src_group.short,
            dst_group.tag or dst_group.short, areas, pairs, self)
        if dlg.exec() != QDialog.Accepted:
            return
        chosen = [(i, s, d) for i, s, d in dlg.selected_pairs()]
        if not chosen:
            return
        scopes = dlg.selected_scopes()

        target_idx = dlg.selected_target_index()
        if target_idx < 0:
            target = self.add_area(
                (dst_group.tag or dst_group.short) + i18n.tr("area.applied_suffix"),
                1, 1)
            target_idx = self.tabs.indexOf(target)
        else:
            target = self.areas()[target_idx]
        self.apply_area_settings_to_group(
            src, src_group, dst_group, target, target_idx, chosen, scopes)
        self.tabs.setCurrentWidget(target)
        self._flash(i18n.tr("dlg.apply.done",
                            src=src_group.tag or src_group.short,
                            dst=dst_group.tag or dst_group.short), 6000)

    def _close_area(self, idx: int) -> None:
        self._record_undo()
        if self.tabs.count() <= 1:
            self._flash(i18n.tr("area.keep_one"), 4000)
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
            self.ab_info.setText(i18n.tr("ab.hint"))

    def _rename_area(self, idx: int) -> None:
        """改名入口：头部下拉的右键菜单。名字会进导出文件名。"""
        w = self.tabs.widget(idx)
        if not isinstance(w, PlotArea):
            return
        text, ok = QInputDialog.getText(
            self, i18n.tr("area.rename_title"), i18n.tr("area.name_prompt"),
            text=w.area_name)
        if ok and text.strip():
            w.area_name = text.strip()
            self.tabs.setTabText(idx, w.area_name)
            self._sync_area_selectors()

    def _on_area_changed(self) -> None:
        """活动子图/内容变了：工作区勾选状态与列表面板要跟着换。"""
        self._mark_dirty()
        if self._tree_dirty:
            # 勾选是自己点出来的：树上的状态本来就是最新的，重建一遍等于
            # 白扔滚动位置、还会把正被回调引用的 QTreeWidgetItem 删掉。
            return
        if getattr(self, "_skip_tree_rebuild", 0):
            # 布局重排（改栏数）不改变工作区树的可见/勾选内容，重建纯属浪费，
            # 是调栏数卡顿的一大来源。_apply_layout 发 changed 时临时置位。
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
        # 三档范围各数一遍：对话框里不再提示点数，但确定后超限仍要说明
        # 这一屏为什么看不到标记（画布自己会在点够少时恢复）。
        scope_targets = {
            "sub": [sp],
            "area": list(a.subplots),
            "all": [x for ar in self.areas() for x in ar.subplots],
        }
        scope_pts = {k: sum(t.canvas.visible_point_count() for t in v)
                     for k, v in scope_targets.items()}
        dlg = StyleDialog(sp.pstyle, self)
        if dlg.exec() != QDialog.Accepted:
            return
        style = dlg.result_style()
        scope = dlg.scope_value()
        total = scope_pts.get(scope, pts)
        dense = bool(style.marks) and total > MARK_POINT_MAX
        if scope == "sub":
            sp.set_style(style)
        elif scope == "area":
            a.apply_style(style)
        else:
            self._global_style = replace(style)
            for ar in self.areas():
                ar.apply_style(style)
        # 底栏统计表是全局一份，位数取最近一次样式设定：只改当前子图时也要
        # 跟着变，不能让表格继续按旧位数显示。
        if scope != "all":
            self._global_style = replace(self._global_style,
                                         stat_digits=style.stat_digits)
        # 改了小数位立刻重画区间统计，不等下一次 A-B 重算。
        if a.ab_mode == "two":
            a._emit_ab_stats()
        else:
            self._fill_ab_table(getattr(self, "_last_ab_rows", None) or [])
        if dense:
            self._flash(i18n.tr("hint.marks_budget", n=f"{total:,}",
                                max=f"{MARK_POINT_MAX:,}"), 9000)
            return
        self._flash(i18n.tr("style.updated", scope=i18n.tr(f"scope.{scope}")), 5000)

    def _autoscale_active(self) -> None:
        try:
            sp = self.subplot()
            if sp:
                sp.autoscale()
        except RuntimeError:
            # 延迟触发时窗口/子图可能已销毁
            pass

    # -- 工作目录 ------------------------------------------------------
    def set_workdir(self, path: str) -> bool:
        path = (path or "").strip().strip('"')
        if not path:
            return False
        if not os.path.isdir(path):
            self._flash(i18n.tr("status.dir_missing", path=path), 8000)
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
            self._flash(i18n.tr("status.dir_read_fail", exc=exc), 8000)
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

        # 上层文件夹入口：双击返回父目录。只在确实有父级时显示（盘符根不显示）。
        _parent = os.path.dirname(self._workdir.rstrip("\\/"))
        if _parent and _parent != self._workdir.rstrip("\\/"):
            up = QTreeWidgetItem([i18n.tr("tree.parent_dir"), "", ""])
            up.setIcon(0, _glyph_icon("up", 15))
            up.setData(0, Qt.UserRole, _parent)
            up.setData(0, Qt.UserRole + 1, "up")
            up.setToolTip(0, i18n.tr("tree.parent_dir_tip", path=_parent))
            up.setForeground(0, QBrush(QColor(FG_MUTED)))
            self.file_tree.addTopLevelItem(up)

        for name in dirs:
            p = os.path.join(self._workdir, name)
            it = QTreeWidgetItem([name, "", ""])
            it.setIcon(0, _file_icon(p, "folder", 15))
            it.setData(0, Qt.UserRole, p)
            it.setData(0, Qt.UserRole + 1, "dir")
            it.setToolTip(0, f"{name} · {p}" + i18n.tr("tree.enter_dir"))
            self.file_tree.addTopLevelItem(it)

        for name, size, mtime in files:
            p = os.path.join(self._workdir, name)
            ext = os.path.splitext(name)[1].lower()
            is_data = ext in DATA_EXTS
            is_proj = ext in PROJECT_EXTS
            is_loaded = os.path.normcase(os.path.abspath(p)) in loaded
            if is_data:
                n_data += 1
            # 文件名照原样显示：以前会剥掉同目录的公共前缀并在前面加"…"，
            # 结果列表里全是半截名字，找文件时反而对不上。
            it = QTreeWidgetItem([name, _human_size(size), _short_mtime(mtime)])
            # 不要 int(...)：PySide6 的 setTextAlignment(column, int) 已废弃，
            # 每次调用都往 stderr 打 DeprecationWarning（GUI 版看不见，但日志脏）
            it.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
            kind = "data" if is_data else ("project" if is_proj else "other")
            # 工程文件用强调色 + 花括号图标：双击会清场重铺，得一眼认出
            fg = ACCENT if is_proj else (FG if is_data else FG_FAINT)
            # 按文件类型显示系统关联图标（表格/文本/压缩包…）；系统给不出时
            # 回退到自绘 glyph（data/project/other），保持各类型仍有区分
            it.setIcon(0, _file_icon(p, kind, 15, fg))
            it.setData(0, Qt.UserRole, p)
            it.setData(0, Qt.UserRole + 1, kind)
            # 一行：名称 · 路径 · 状态。修改时间不进这里——第 3 列已显示，
            # 完整时间仍在第 3 列的 tooltip（下面一行），不重复塞在同一条里。
            tip = f"{name} · {p}"
            if is_proj:
                tip += i18n.tr("tree.project_tip")
            elif not is_data:
                tip += i18n.tr("tree.not_data")
            elif is_loaded:
                tip += i18n.tr("tree.loaded")
            it.setToolTip(0, tip)
            it.setToolTip(2, _full_mtime(mtime))
            if not is_data and not is_proj:
                for c in (0, 1, 2):
                    it.setForeground(c, QBrush(QColor(FG_FAINT)))
            else:
                # 普通数据文件用主题前景色（默认黑在换主题时会露馅）；
                # 大小与时间做次要信息，压暗一档
                it.setForeground(0, QBrush(QColor(fg)))
                it.setForeground(1, QBrush(QColor(FG_MUTED)))
                it.setForeground(2, QBrush(QColor(FG_MUTED)))
                if (is_data and is_loaded) or is_proj:
                    # 已在工作区的数据 / 工程文件：整行加粗 + 强调色，
                    # 比原来那个 "● " 前缀干净
                    f = it.font(0)
                    f.setBold(True)
                    it.setFont(0, f)
                    it.setForeground(0, QBrush(QColor(ACCENT)))
            self.file_tree.addTopLevelItem(it)

        if not dirs and not files:
            self._flash(i18n.tr("tree.empty_dir", path=self._workdir), 4000)
        elif not n_data and not dirs:
            self._flash(i18n.tr("tree.no_data_files", path=self._workdir,
                                exts="/".join(x.lstrip(".") for x in DATA_EXTS)), 6000)

    def _on_path_enter(self) -> None:
        self.set_workdir(self.path_edit.text())

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, i18n.tr("dlg.pick_workdir"), self._workdir)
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
            self._flash(i18n.tr("status.no_selected_data"), 5000)
            return
        if skipped:
            self._flash(i18n.tr("status.skipped_n", n=skipped), 3000)
        self.load_paths_with_progress(paths)

    def _open_file_item(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        path = item.data(0, Qt.UserRole)
        if not path:
            return
        kind = item.data(0, Qt.UserRole + 1)
        if kind == "up":
            self._go_up()
        elif kind == "dir":
            self.set_workdir(path)
        elif kind == "data":
            self.load_paths_with_progress([path])
        elif kind == "project":
            self.load_project(path)
        else:
            self._flash(i18n.tr("err.not_data_support", name=os.path.basename(path),
                                exts="/".join(x.lstrip(".") for x in DATA_EXTS)), 6000)

    # -- 文件区右键 ----------------------------------------------------
    def _on_file_menu(self, pos) -> None:
        self._build_file_menu(pos).exec(self.file_tree.viewport().mapToGlobal(pos))

    def _build_file_menu(self, pos) -> QMenu:
        """右键菜单：最常干的事是"去资源管理器里看看这个目录"。"""
        m = QMenu(self.file_tree)
        it = self.file_tree.itemAt(pos)
        if it is not None and it.data(0, Qt.UserRole + 1) == "dir":
            p = it.data(0, Qt.UserRole)
            m.addAction(i18n.tr("menu.open_folder"), lambda: self._reveal_path(p))
            m.addSeparator()
        m.addAction(i18n.tr("menu.open_workdir"),
                    lambda: self._reveal_path(self._workdir))
        return m

    def _reveal_path(self, path: str) -> None:
        try:
            os.startfile(path)          # Windows
        except OSError as exc:
            self._flash(i18n.tr("err.open_failed", exc=exc), 8000)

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
            self._flash(i18n.tr("status.cols_none", name=os.path.basename(path)), 6000)
            return False, None
        return True, sel

    def _prepare_load_tasks(self, paths: list[str],
                            keeps: dict[str, list[str]]
                            ) -> tuple[list[tuple[str, str, set[str] | None, list[str]]],
                                       list[str], dict[str, list[tuple[str, str]]]]:
        """载入前置：探表头/选列，返回 (待解析任务, 失败信息, 旧派生列)。

        选列对话框必须在主线程串行处理，所以单独拆出来；任务里的 uid 也
        在这里先分配好，后台线程只做纯解析。
        """
        tasks: list[tuple[str, str, set[str] | None, list[str]]] = []
        failed: list[str] = []
        # 旧派生列按 (文件绝对路径, 工作表) 记：同一 xlsx 的各工作表各算各的
        old_exprs = {(os.path.abspath(g.path), g.sheet): list(g.exprs)
                     for g in self._groups if g.exprs}
        seen: set[str] = set()
        for p in paths:
            pkey = os.path.normcase(os.path.abspath(p))
            if pkey in seen:        # 工程 files 里多工作表会重复同一路径
                continue
            seen.add(pkey)
            try:
                hdr = peek_columns(p)
                remembered = keeps.get(pkey)
                go_on, keep = self._choose_columns(p, hdr, remembered=remembered)
                if not go_on:
                    failed.append(i18n.tr("status.cols_cancel", name=os.path.basename(p)))
                    continue
                tasks.append((p, self._next_uid(), keep, hdr))
            except (ValueError, OSError) as exc:
                failed.append(str(exc))
        return tasks, failed, old_exprs

    def _apply_loaded_groups(self, p: str, groups: list[Group],
                             keep: set[str] | None, hdr: list[str],
                             old_exprs: dict) -> int:
        """把刚读完的一组/多组（xlsx 多工作表）套上列选择、记忆改名、旧派生列，
        并替换进工作区；返回实际加入的组数。"""
        key = os.path.normcase(os.path.abspath(p))
        ap = os.path.abspath(p)
        self._groups = [
            old for old in self._groups
            if os.path.normcase(os.path.abspath(old.path)) != key
        ]
        added = 0
        for g in groups:
            if keep is not None:
                base_hdr = g.orig_header or g.header
                g.kept_columns = [c for c in base_hdr if c in keep]
            # 上次给这个文件（这张表）改过的组名/列名：载入即还原。
            # 放在派生列之前，表达式才认得改名后的列。
            self._apply_saved_renames(g)
            for dname, dexpr in old_exprs.get((ap, g.sheet), []):
                try:
                    self._append_derived(g, dname, dexpr)
                except ValueError:
                    pass
            self._groups.append(g)
            added += 1
        return added

    def _apply_loaded_group(self, p: str, g: Group, keep: set[str] | None,
                            hdr: list[str], old_exprs: dict) -> None:
        """单个组的旧入口（保留给外部/旧调用）：等价于 _apply_loaded_groups。"""
        self._apply_loaded_groups(p, [g], keep, hdr, old_exprs)

    def load_paths(self, paths: list[str],
                   keeps: dict[str, list[str]] | None = None) -> None:
        """载入若干文件，追加到工作区（同名同路径的会替换，不产生重复）。

        keeps: 路径(normcase abs) → 该文件的列选择。工程载入时传入，跳过宽表
        列选择弹框并还原当时的选择（优化项 M2）；普通打开数据文件不传。
        同步执行，供工程载入/自测/命令行用；界面打开文件走
        load_paths_with_progress（后台线程 + 进度条）。
        """
        self._record_undo()
        keeps = keeps or {}
        tasks, failed, old_exprs = self._prepare_load_tasks(paths, keeps)
        ok = 0
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p, uid, keep, hdr in tasks:
                try:
                    groups = load_groups(p, uid, keep)
                    ok += self._apply_loaded_groups(p, groups, keep, hdr,
                                                    old_exprs)
                except (ValueError, OSError) as exc:
                    failed.append(str(exc))
                    continue
        finally:
            QApplication.restoreOverrideCursor()
        self._finish_load_paths(ok, failed)

    def load_paths_with_progress(self, paths: list[str],
                                 keeps: dict[str, list[str]] | None = None) -> None:
        """界面打开数据文件：后台线程解析并显示模态进度条，主窗口不卡顿。"""
        if getattr(self, "_load_worker", None) is not None:
            return
        from cvload import LoadProgressDialog, LoadWorker

        self._record_undo()
        keeps = keeps or {}
        tasks, failed, old_exprs = self._prepare_load_tasks(paths, keeps)
        if not tasks:
            self._finish_load_paths(0, failed)
            return

        worker = LoadWorker(tasks, load_groups, self)
        dlg = LoadProgressDialog(self)
        dlg.canceled.connect(worker.cancel)
        dlg_total = len(tasks)
        # 显式排队连接：PySide2 下信号连到普通 Python 函数时按直连处理，
        # _on_done / set_progress 会跑在工作线程里操作 QDialog（Qt 不允许，
        # 可能崩）。Qt.QueuedConnection 保证它们排回主线程执行。
        worker.progress.connect(
            lambda pm, idx, name: dlg.set_progress(pm, idx, name, dlg_total),
            Qt.QueuedConnection)
        state: dict = {"results": None}

        def _on_done(results) -> None:
            state["results"] = results
            dlg.accept()

        worker.done.connect(_on_done, Qt.QueuedConnection)
        self._load_worker = worker
        try:
            worker.start()
            dlg.exec()
        finally:
            worker.wait(8000)
            self._load_worker = None
            dlg.deleteLater()
            worker.deleteLater()

        results = state["results"] if state["results"] is not None else worker.results
        ok = 0
        for rec in results or []:
            p, uid, keep, hdr, gs, err = rec
            if not gs:
                if err:
                    failed.append(err)
                continue
            try:
                ok += self._apply_loaded_groups(p, gs, keep, hdr, old_exprs)
            except (ValueError, OSError) as exc:
                failed.append(str(exc))
                continue
        self._finish_load_paths(ok, failed)
        if worker.cancelled:
            self._flash(i18n.tr("status.load_cancelled", ok=ok), 5000)

    # -- 重命名的记忆（按文件绝对路径 + 工作表存进偏好）----------------
    @staticmethod
    def _rename_key(path: str, sheet: str = "") -> str:
        k = os.path.normcase(os.path.abspath(path))
        return f"{k}::{sheet}" if sheet else k

    def _apply_saved_renames(self, g: Group) -> None:
        """把偏好里给这个文件（这张工作表）记的组名/列名套上。"""
        mem = load_settings().get("renames")
        if not isinstance(mem, dict):
            return
        rec = mem.get(self._rename_key(g.path, g.sheet))
        if rec is None and g.sheet:
            # 兼容升级前按纯路径记的单表 xlsx 改名
            rec = mem.get(self._rename_key(g.path))
        if not isinstance(rec, dict):
            return
        cols = rec.get("columns")
        if isinstance(cols, dict) and cols:
            want = [str(cols.get(h, h)) for h in g.header]
            cvmodel.apply_headers(g, want)
        name = str(rec.get("group") or "").strip()
        if name:
            g.tag_custom = name

    def _remember_renames(self) -> None:
        """把当前各组的改名写进偏好：关掉再开、重开同一文件都还叫这个名字。

        只增改本会话里载入过的文件，别的手动改名的文件记录原样留着。
        """
        mem = load_settings().get("renames")
        mem = dict(mem) if isinstance(mem, dict) else {}
        for g in self._groups:
            key = self._rename_key(g.path, g.sheet)
            if g.renames or g.tag_custom:
                mem[key] = {"group": g.tag_custom, "columns": dict(g.renames)}
            else:
                mem.pop(key, None)
            if g.sheet:
                # 升级前按纯路径存的那条旧记录不再保留，避免清掉改名后
                # 又被旧键的回退读取复活
                mem.pop(self._rename_key(g.path), None)
        save_settings(renames=mem)

    def _rename_records(self) -> list[dict]:
        """工程文件里的改名记录（相对路径由 _replace_paths 统一处理）。"""
        return [{"path": os.path.abspath(g.path), "sheet": g.sheet,
                 "group": g.tag_custom, "columns": dict(g.renames)}
                for g in self._groups if g.renames or g.tag_custom]

    def _finish_load_paths(self, ok: int, failed: list[str]) -> None:
        """load_paths 收尾（数据装好之后统一刷新界面）。"""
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
            self._sync_truth_ui(self.area())         # 新列可以当选参考值
            QTimer.singleShot(0, self._autoscale_active)
            n = sum(len(s) for g in self._groups for s in g.series)
            self._mark_dirty()
            self._flash(i18n.tr("status.loaded_n", ok=ok, groups=len(self._groups),
                                points=_fmt_count(n)), 9000)
        if failed:
            self._flash(i18n.tr("status.load_failed", msg="；".join(failed[:2])), 12000)
        if not self._groups:
            self.setWindowTitle(APP_TITLE)

    # -- 工作区树 ------------------------------------------------------
    # -- 每份数据的统一横轴 --------------------------------------------
    # -- 打开 / 导出 ----------------------------------------------------
    # -- 工程：保存 / 载入绘图 ------------------------------------------
    def reload_group(self, g: Group | None) -> None:
        """重新读同一文件：保留颜色/线型、可见曲线、派生/处理定义。"""
        if g is None or not os.path.exists(g.path):
            self._flash(i18n.tr("err.data_missing_reload"), 6000)
            return
        # 列选择必须按文件里的原列名去对：界面上的列名可能被用户改过，
        # 拿改过的名字去 keep，重载会一列都匹配不上（整个文件被裁成空）。
        keep = {n for n in (g.orig_header or g.header) if n}
        old_style = {s.name: (s.color, s.lstyle, s.mark, s.xsel, s.legend)
                     for s in g.series}
        exprs = list(g.exprs)
        processed = list(g.processed)
        renames = dict(g.renames)
        tag_custom = g.tag_custom
        try:
            ng = load_group(g.path, g.uid, keep, sheet=g.sheet or None)
        except (ValueError, OSError) as exc:
            self._flash(i18n.tr("err.reload_failed", exc=exc), 8000)
            return
        # 重读回来的是原列名：先把改名重新套上，颜色/表达式才对得上号
        if renames:
            want = [renames.get(h, h) for h in ng.header]
            cvmodel.apply_headers(ng, want)
            self._sweep_rename_refs(ng, {o: n for o, n in
                                         zip(ng.orig_header, ng.header) if o != n})
        ng.tag_custom = tag_custom
        old_offset = getattr(g, "color_offset", 0)
        ng.color_offset = old_offset
        ng.color_of = {}
        for s in ng.series:
            if s.name in old_style:
                s.color, s.lstyle, s.mark, s.xsel, s.legend = old_style[s.name]
                ng.color_of[s.name.lower()] = s.color
        for name, expr in exprs:
            try:
                self._append_derived(ng, name, expr)
            except ValueError:
                pass
        ng.processed = processed
        idx = self._groups.index(g)
        self._groups[idx] = ng
        self._retag_groups()
        # 文件里新增的列还没账本：补一次色（已有列的颜色由上面 old_style 保住）
        self._assign_colors()
        for a in self.areas():
            a.set_groups(self._groups)
        self._rebuild_tree()
        self._refresh_files()
        self._mark_dirty()
        self._flash(i18n.tr("status.reloaded", name=os.path.basename(g.path)), 6000)

    def relocate_data(self, folder: str | None = None) -> int:
        """把工作区里缺失的数据文件按文件名重定位到新目录。"""
        if not self._groups:
            return 0
        if folder is None:
            folder = QFileDialog.getExistingDirectory(
                self, i18n.tr("dlg.data_dir"), os.path.dirname(self._groups[0].path))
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
            self._flash(i18n.tr("status.relocated_n", n=found), 6000)
        else:
            self._flash(i18n.tr("status.relocate_none"), 6000)
        return found

    def _append_derived(self, g: Group, name: str, expr: str) -> str:
        """算表达式并追加成新列（不刷新 UI，供载入工程/重载文件用）。"""
        arr = _eval_derived(g, expr)
        base = (name or "").strip() or i18n.tr("name.derived", n=len(g.header) + 1)
        base = re.sub(r"\s+", " ", base)
        uniq, k = base, 2
        while uniq in g.header:
            uniq = f"{base}_{k}"
            k += 1
        g.header.append(uniq)
        # 原列名表要和 header 保持同下标：派生列没进原文件，它自己就是原名
        if len(g.orig_header) == len(g.header) - 1:
            g.orig_header.append(uniq)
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
            raise ValueError(i18n.tr("err.no_data_group"))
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
        self._flash(i18n.tr("status.derived_added", name=col), 6000)
        return key

    # -- 自定义数据的管理（查看 / 修改 / 删除）-------------------------
    #
    # 两种"已定义数据"结构完全不同，删改不能走同一条路：
    #   · 表达式列：源数据组里多出来的一列（header/num/exprs 里各占一格），
    #     下标一变，所有 ``uid/下标`` 的引用都会错位；
    #   · 处理结果：一个独立的数据组（有自己的 uid 与横轴），源组 processed
    #     里只留一行参数记录。
    # 管理页把它们并排展示，但下面的方法各走各的。

    def _refresh_after_derived(self) -> None:
        """派生数据增删改之后的统一刷新（重绘 + 重排树 + 标脏）。"""
        for a in self.areas():
            a.set_groups(self._groups)
            for sp in a.subplots:
                sp.refresh()
        self._assign_colors()
        self._rebuild_tree()
        self._mark_dirty()

    def _derived_col_idx(self, g: Group, name: str) -> int | None:
        return next((i for i, h in enumerate(g.header) if h == name), None)

    def _processed_group(self, src: Group, name: str) -> Group | None:
        """按"同一源文件 + 结果列名"找处理结果组。

        processed 记录里没有 uid（写工程时只存源文件与参数），只能靠这两样
        反查；同一份文件做了两次同名处理时名字已被 ``_2`` 去重，不会撞。
        """
        ap = os.path.abspath(src.path)
        for g in self._groups:
            if g is src or os.path.abspath(g.path) != ap:
                continue
            if g.header and g.header[-1] == name:
                return g
        return None

    def derived_items(self, g: Group) -> list[dict]:
        """该组已定义的自定义数据，供管理页展示。"""
        out: list[dict] = []
        for name, expr in g.exprs:
            i = self._derived_col_idx(g, name)
            if i is not None:
                out.append({"kind": "expr", "name": name, "expr": expr, "idx": i})
        for rec in g.processed:
            name = str(rec.get("name", ""))
            if not name:
                continue
            out.append({"kind": "proc", "name": name,
                        "method": str(rec.get("method", "")),
                        "p1": float(rec.get("p1", 0) or 0),
                        "p2": float(rec.get("p2", 0) or 0),
                        "col": int(rec.get("col", 0) or 0),
                        "alive": self._processed_group(g, name) is not None})
        return out

    def update_derived_column(self, g: Group, old_name: str, expr: str,
                              new_name: str = "") -> str:
        """按新表达式原位重算一个派生列；**列下标不变**，引用因此不会错位。

        表达式不许引用这一列自己：原位替换时 ``g.num[i]`` 还是旧值，求值
        照样算得出来，结果是拿旧值迭代，看着像"改了却没生效"。
        """
        i = self._derived_col_idx(g, old_name)
        if i is None:
            raise ValueError(i18n.tr("err.derived.missing", name=old_name))
        new = re.sub(r"\s+", " ", str(new_name or "").strip()) or old_name
        if new in expr_refs(expr):
            raise ValueError(i18n.tr("err.derived.self_ref", name=new))
        # 先求值再记撤销点：表达式写错时不该在撤销栈里留一步空快照
        arr = _eval_derived(g, expr)
        self._record_undo()
        if new != old_name:
            if any(h == new for j, h in enumerate(g.header) if j != i):
                base, k = new, 2
                while any(h == f"{base}_{k}" for h in g.header):
                    k += 1
                new = f"{base}_{k}"
            g.header[i] = new
            if i < len(g.orig_header):
                g.orig_header[i] = new
            for lst in (g.x_any, g.candidates):
                for j, (idx, nm) in enumerate(lst):
                    if nm == old_name:
                        lst[j] = (idx, new)
            if g.x_label == old_name:
                g.x_label = new
            # 窗口层按列名存的东西（子图横轴、3D 行、筛选、事件条件、配色）
            self._sweep_rename_refs(g, {old_name: new})
            # 其它派生列的表达式若引用了它，名字也得跟着换，否则下次重算失败
            g.exprs = [(n, _rename_in_expr(e, {old_name: new}))
                       for n, e in g.exprs]
        g.num[i] = arr
        g.exprs = [(new if n == old_name else n, expr if n == old_name else e)
                   for n, e in g.exprs]
        g._xcache.clear()
        build_series(g)
        self._refresh_after_derived()
        self._flash(i18n.tr("status.derived_updated", name=new), 6000)
        return new

    def _shift_col_keys(self, uid: str, cut: int) -> None:
        """删掉 uid 的第 cut 列后，把各子图里 ``uid/下标`` 的记账挪一位。

        子图的可见/隐藏/独立轴/参考值全按 ``uid/下标`` 存，删中间一列会让
        后面每列的下标前移；不搬就会出现"删掉一列，另外两条曲线串到别的
        数据上"。指向被删列的记录直接丢弃。
        """
        def remap(k: str) -> str | None:
            pre, sep, tail = k.rpartition("/")
            if not sep or pre != uid:
                return k
            try:
                j = int(tail)
            except ValueError:
                return k
            if j == cut:
                return None
            return f"{uid}/{j - 1}" if j > cut else k

        for a in self.areas():
            for sp in a.subplots:
                for attr in ("visible", "hidden_keys", "indep_keys"):
                    old = getattr(sp, attr, None)
                    if not isinstance(old, set):
                        continue
                    new_set = set()
                    for k in old:
                        r = remap(k)
                        if r is not None:
                            new_set.add(r)
                    setattr(sp, attr, new_set)
            tm = getattr(a, "truth_modes", None)
            if isinstance(tm, dict):
                kept = {}
                for k, v in tm.items():
                    r = remap(k)
                    if r is not None:
                        kept[r] = v
                a.truth_modes = kept

    def remove_derived_column(self, g: Group, name: str) -> None:
        """删掉一个派生列（连同所有按 ``uid/下标`` 存的引用一起挪位）。"""
        i = self._derived_col_idx(g, name)
        if i is None:
            raise ValueError(i18n.tr("err.derived.missing", name=name))
        # 别的派生列还在表达式里引用它：先删会让那些列下次重算失败
        deps = [n for n, e in g.exprs if n != name and name in expr_refs(e)]
        if deps:
            raise ValueError(i18n.tr("err.derived.in_use", name=name,
                                     by="、".join(deps[:3])))
        self._record_undo()
        del g.header[i]
        del g.num[i]
        if i < len(g.orig_header):
            del g.orig_header[i]
        g.exprs = [(n, e) for n, e in g.exprs if n != name]
        g.x_any = [(j - 1 if j > i else j, n) for j, n in g.x_any if j != i]
        g.candidates = [(j - 1 if j > i else j, n)
                        for j, n in g.candidates if j != i]
        if g.x_idx is not None:
            g.x_idx = (None if g.x_idx == i
                       else (g.x_idx - 1 if g.x_idx > i else g.x_idx))
        g._xcache.clear()
        build_series(g)
        self._shift_col_keys(g.uid, i)
        self._refresh_after_derived()
        self._flash(i18n.tr("status.derived_removed", name=name), 6000)

    def update_processed_group(self, src: Group, old_name: str, method: str,
                               p1: float, p2: float, new_name: str = "") -> str:
        """按新参数重算处理结果组：改内容、**不动 uid**。

        结果组是独立数据组，子图按 ``uid/1`` 记可见性与颜色；重建一个新组
        会换 uid，用户的可见性、配色、参考值就全丢了。所以这里原位换数据。
        """
        rec = next((r for r in src.processed
                    if str(r.get("name")) == old_name), None)
        g2 = self._processed_group(src, old_name)
        if rec is None or g2 is None:
            raise ValueError(i18n.tr("err.derived.missing", name=old_name))
        col = int(rec.get("col", 0))
        if not (0 <= col < len(src.num)) or src.num[col] is None:
            raise ValueError(i18n.tr("err.derived.no_src"))
        x, kind, xlabel = src.x_arr(src.x_idx)
        y = src.num[col]
        m = np.isfinite(y) & (np.isfinite(x) if kind != "index" else True)
        if m.sum() < 2:
            raise ValueError(i18n.tr("err.derived.no_src"))
        x2, y2 = cvprocess.apply(y[m], x[m], method, float(p1), float(p2))
        if y2.size < 2:
            raise ValueError(i18n.tr("err.derived.no_src"))
        new = re.sub(r"\s+", " ", str(new_name or "").strip()) or old_name
        if new != old_name and any(
                g is not g2 and g.header and g.header[-1] == new
                for g in self._groups):
            base, k = new, 2
            while any(g.header and g.header[-1] == f"{base}_{k}"
                      for g in self._groups):
                k += 1
            new = f"{base}_{k}"
        self._record_undo()
        g2.header = [xlabel, new]
        g2.num = [x2, y2]
        g2.rows = int(y2.size)
        g2.x_kind, g2.x_label = kind, xlabel
        g2._xcache = {0: (x2, kind, xlabel)}
        g2.short = f"{src.short} [{new}]"
        s = g2.series[0]
        s.y, s.name = y2, new
        s.lo, s.hi = float(np.nanmin(y2)), float(np.nanmax(y2))
        rec.update({"name": new, "method": method,
                    "p1": float(p1), "p2": float(p2)})
        self._retag_groups()
        self._refresh_after_derived()
        self._flash(i18n.tr("status.derived_updated", name=new), 6000)
        return new

    def remove_processed_group(self, src: Group, name: str) -> None:
        """删掉处理结果组，并清掉源组里的参数记录（否则重开工程又长回来）。"""
        g2 = self._processed_group(src, name)
        if g2 is None:
            raise ValueError(i18n.tr("err.derived.missing", name=name))
        self._record_undo()
        src.processed = [r for r in src.processed
                         if str(r.get("name")) != name]
        self.remove_group(g2.uid)
        self._mark_dirty()
        self._flash(i18n.tr("status.derived_removed", name=name), 6000)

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
        # 颜色交给 _assign_colors 按组轮转分配（这里只给个占位，不会漏成空串）
        color = PALETTE[0]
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
        self._flash(i18n.tr("status.processed_added", name=g.series[0].name), 6000)
        return g

    def _apply_processed(self, data: dict) -> None:
        for rec in data.get("processed") or []:
            ap = os.path.abspath(str(rec.get("group", "")))
            sh = rec.get("sheet")
            src = next((g for g in self._groups
                        if os.path.abspath(g.path) == ap
                        and (sh is None or str(sh) == g.sheet)), None)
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

    def open_derived_dialog(self, group: Group | None = None,
                            tab: str = "expr") -> None:
        if not self._groups:
            self._flash(i18n.tr("status.load_first_derived"), 5000)
            return
        if group is None:
            a = self.area()
            group = a.data_source_of(a.active) if a is not None else None
        if group is None:
            group = self._groups[0]
        dlg = DerivedDialog(self._groups, self._groups.index(group), self,
                            tab=tab, items_fn=self.derived_items)
        if dlg.exec() != QDialog.Accepted:
            return
        plan = dlg.plan()
        g = dlg.group()
        if g is None:
            return
        p = plan["payload"]
        try:
            # 先删：用户常常是"删掉写坏的那条、用同名重建"，顺序反过来会撞名
            for kind, nm in plan["deletes"]:
                if kind == "expr":
                    self.remove_derived_column(g, nm)
                else:
                    self.remove_processed_group(g, nm)
            edit = plan["edit"]
            if edit:
                # 以编辑目标为准（管理页里点了"编辑"再改哪一页都算改这一项）
                if edit[0] == "expr":
                    self.update_derived_column(g, edit[1], p.get("expr", ""),
                                               p.get("name", ""))
                else:
                    self.update_processed_group(
                        g, edit[1], p.get("method", "lowpass"),
                        float(p.get("p1", 0) or 0), float(p.get("p2", 0) or 0),
                        p.get("name", ""))
            elif plan["mode"] == "process":
                self.process_group_column(g, p["col"], p["name"], p["method"],
                                          p["p1"], p["p2"])
            elif plan["mode"] == "enu":
                # 坐标转换：一次生成若干条普通表达式列（北东天 3 条，其余各 1
                # 条），工程存取天然兼容；mode 名沿用 enu 以兼容既有工程。
                for nm, expr in p["columns"]:
                    self.add_derived_column(g, nm, expr)
            elif p.get("expr"):
                self.add_derived_column(g, p["name"], p["expr"])
        except ValueError as exc:
            QMessageBox.warning(self, i18n.tr("dlg.derived.window"), str(exc))

    def _apply_derived_exprs(self, data: dict) -> None:
        recs = data.get("derived_exprs") or []
        if not recs:
            return
        for rec in recs:
            ap = os.path.abspath(str(rec.get("group", "")))
            sh = rec.get("sheet")
            g = next((g for g in self._groups
                      if os.path.abspath(g.path) == ap
                      and (sh is None or str(sh) == g.sheet)), None)
            if g is None:
                continue
            try:
                self._append_derived(g, str(rec.get("name", "")),
                                     str(rec.get("expr", "")))
            except ValueError:
                continue
        for a in self.areas():
            a.set_groups(self._groups)

    def open_csv(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, i18n.tr("dlg.open_data"), self._workdir,
            i18n.tr("file.filter.data")
        )
        if not paths:
            return
        self.load_paths_with_progress(paths)
        d = os.path.dirname(paths[-1])
        if os.path.normpath(d) != self._workdir:
            self.set_workdir(d)
        self._select_file_in_tree(paths[-1])
        self.setWindowTitle(i18n.tr("status.title_groups", name=APP_NAME, n=len(self._groups)))

    # -- 剪贴板 --------------------------------------------------------
    # -- 状态栏 --------------------------------------------------------
    def _flash(self, text: str, ms: int = 6000) -> None:
        """状态栏右侧临时提示。不能用 showMessage——那会盖掉左侧读数。"""
        self._hint.setText(text)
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
            tail = "    " + "    ".join(parts[:6]) + i18n.tr("status.readout_more", n=len(parts))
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


def _say(text: str) -> None:
    """往 stdout 写一行；pythonw / 绿色版没有 stdout 时静默跳过。

    ``print`` 在 ``sys.stdout is None`` 时会抛 AttributeError——GUI 模式下
    （--save-project）走的就是这条路径，不能因为"想打一行字"把进程打挂。
    """
    if sys.stdout is not None:
        print(text)


def _warn(text: str) -> None:
    """往 stderr 写一行，同样容忍没有 stderr 的环境。"""
    if sys.stderr is not None:
        print(text, file=sys.stderr)


def _apply_grid(win, rows: int | None, cols: int | None) -> None:
    """命令行显式给了行/列数就铺成网格；两个都没给就保留默认布局（2×2）。"""
    if rows is None and cols is None:
        return
    a = win.area()
    if a is None:
        return
    r = DEFAULT_ROWS if rows is None else rows
    c = DEFAULT_COLS if cols is None else cols
    a.set_layout(r, c, confirm=False)


def _open_project(win, args, headless: bool) -> bool:
    """按命令行载入工程；失败时把原因写到 stderr（而不是只闪一下浮层）。

    ``relocate_dir`` 的三种取值决定了数据搬走后怎么办：
      * ``None``——弹"选新目录"的模态框（GUI 模式下用户就在跟前，这是正解）；
      * 空串  ——不弹框也不自动找（无头模式跑在没人值守的地方，模态框会卡死）；
      * 目录  ——用户用 ``--relocate`` 指定了数据现在在哪。
    """
    path = args.project
    if not os.path.isfile(path):
        _warn(i18n.tr("cli.error", msg=i18n.tr("cli.proj_no_file", path=path)))
        return False
    reloc = args.relocate or ("" if headless else None)
    if win.load_project(path, relocate_dir=reloc):
        return True
    # 载入失败：把"哪几个数据文件不见了"摊开说。工程文件本身坏了（JSON 解不开）
    # 时 project_files() 也读不出来，那就只能说"载入失败"。
    gone = [p for p in project_files(path) if not os.path.exists(p)]
    if gone:
        _warn(i18n.tr("cli.error",
                      msg=i18n.tr("cli.proj_data_missing", n=len(gone))))
        for p in gone[:10]:
            _warn(f"  {p}")
        if len(gone) > 10:
            _warn("  …")
        _warn(i18n.tr("cli.proj_relocate_hint"))
    else:
        _warn(i18n.tr("cli.error",
                      msg=i18n.tr("cli.proj_load_failed", path=path)))
    return False


class _NullStream:
    """吃掉写入的空流。

    PyInstaller 的窗口版（``console=False``）里 ``sys.stdout`` / ``sys.stderr``
    都是 ``None``：``print(...)`` 会抛 ``AttributeError: 'NoneType' object has
    no attribute 'write'``。命令行参数在绿色版里照样能用（--list-columns、
    --export-png…），不能因为"想打一行提示"把进程打挂，所以启动时补一个黑洞。
    """

    def write(self, s: str) -> int:      # noqa: D102
        return len(s)

    def flush(self) -> None:             # noqa: D102
        pass

    def isatty(self) -> bool:            # noqa: D102
        return False

    @property
    def encoding(self) -> str:           # noqa: D102
        return "utf-8"


def _utf8_when_piped() -> None:
    """输出被重定向到管道/文件时，把 stdout/stderr 切到 UTF-8。

    绿色版（PyInstaller 窗口版）的 stdout 由 bootloader 现造，编码取自 Windows
    控制台代码页——简中机器是 cp936。脚本/AI 按 UTF-8 读 ``--json`` 的摘要就会
    拿到乱码，`json.loads` 直接抛错。终端里（isatty）保持原编码不动，免得把 cmd
    用户的屏幕弄花。
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    # 必须在任何 print 之前：--list-columns 与出图摘要都走 stdout。
    if sys.stdout is None:
        sys.stdout = _NullStream()
    if sys.stderr is None:
        sys.stderr = _NullStream()
    _utf8_when_piped()

    try:
        cvlog.install()
    except Exception as exc:            # noqa: BLE001
        # 日志装不上（目录只读、磁盘满）不该拦住启动。这里不能借 cvlog 记录
        # ——它正是刚刚失败的那一环；交给 stderr，绿色版/pythonw 没有 stderr
        # 时只能静默降级。
        if sys.stderr is not None:
            print(f"[curveview] log init failed: {exc}", file=sys.stderr)
    i18n.init_from_settings()          # 早于 argparse：--help 也跟随语言
    ap = argparse.ArgumentParser(
        description=i18n.tr("cli.description", name=APP_NAME, version=APP_VERSION))
    ap.add_argument("--csv", action="append", metavar=i18n.tr("arg.csv.metavar"),
                    help=i18n.tr("arg.csv.help"))
    ap.add_argument("--x", dest="x_col", help=i18n.tr("arg.x.help"))
    ap.add_argument("--columns", help=i18n.tr("arg.columns.help"))
    ap.add_argument("--select", help=i18n.tr("arg.select.help"))
    ap.add_argument("--rows", type=int, default=None, help=i18n.tr("arg.rows.help"))
    ap.add_argument("--cols", type=int, default=None, help=i18n.tr("arg.cols.help"))
    ap.add_argument("--keep-constant", action="store_true", help=i18n.tr("arg.keep.help"))
    ap.add_argument("--list-columns", action="store_true", help=i18n.tr("arg.list.help"))
    ap.add_argument("--workdir", help=i18n.tr("arg.workdir.help"))
    # —— 工程文件（.cvproj.json）：把布局/样式/AB/事件整套搬进搬出 ——
    ap.add_argument("--project", metavar=i18n.tr("arg.project.metavar"),
                    help=i18n.tr("arg.project.help"))
    ap.add_argument("--save-project", dest="save_project",
                    metavar=i18n.tr("arg.saveproj.metavar"),
                    help=i18n.tr("arg.saveproj.help"))
    ap.add_argument("--relocate", metavar=i18n.tr("arg.relocate.metavar"),
                    help=i18n.tr("arg.relocate.help"))
    # —— 无头导出（不开窗口，跑完即退；给脚本与 AI 用）——
    ap.add_argument("--export-png", dest="export_png",
                    metavar=i18n.tr("arg.export.metavar"),
                    help=i18n.tr("arg.export.help"))
    ap.add_argument("--stats-out", dest="stats_out",
                    metavar=i18n.tr("arg.stats.metavar"),
                    help=i18n.tr("arg.stats.help"))
    ap.add_argument("--size", help=i18n.tr("arg.size.help"))
    ap.add_argument("--ab", metavar=i18n.tr("arg.ab.metavar"),
                    help=i18n.tr("arg.ab.help"))
    ap.add_argument("--json", action="store_true", help=i18n.tr("arg.json.help"))
    ap.add_argument("--theme", choices=("light", "dark"),
                    help=i18n.tr("arg.theme.help"))
    ap.add_argument("--profile", action="store_true",
                    help="record interaction timings to a profile log (debug)")
    args = ap.parse_args(argv)

    # 交互耗时埋点：默认关，--profile 或 CVPROFILE=1 开。必须在建窗口前
    # 启动看门狗，卡死时才抓得到当前环节的调用栈。
    if getattr(args, "profile", False):
        profile_path = cvprof.enable()
    elif cvprof.is_enabled():
        profile_path = cvprof.log_path() or cvprof.enable()
    else:
        profile_path = ""
    if profile_path:
        cvprof.start()
        print(f"[profile] log: {profile_path}", file=sys.stderr)

    if args.list_columns:
        if not args.csv:
            ap.error(i18n.tr("cli.list_needs_csv"))
        for i, name in enumerate(available_columns(args.csv[0])):
            print(f"{i:3d}  {name}")
        return 0

    # 工程里已经记着数据文件清单，再给 --csv 就说不清"用哪份"了。宁可报错，
    # 也不要悄悄以其中一个为准——那种歧义最后表现为"图跟我预期的不一样"。
    if args.project and args.csv:
        ap.error(i18n.tr("cli.project_xor_csv"))
    # --columns / --x 是"怎么读数据"的选项，工程里已经存着列选择与横轴。
    # 合用会让两者互相打脸（被过滤掉的列还挂在工程的可见列表里），直接报错。
    if args.project and (args.columns or args.x_col):
        ap.error(i18n.tr("cli.project_no_cols"))

    # 只要给了"产出文件"的参数就不开窗：--export-png / --stats-out /
    # --save-project 都是"跑一趟拿结果"。只给 --project 才是"以这个现场开窗"。
    headless = bool(args.export_png or args.stats_out or args.save_project)

    # 无头导出在无显示的 Linux（服务器/CI）上跑：offscreen 插件必须先于
    # QApplication 设好。Windows 不设——离屏窗口 + 系统字体渲染更靠谱。
    if headless and sys.platform.startswith("linux") \
            and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    pg.setConfigOptions(antialias=True, useOpenGL=False)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    cvqt.apply_ui_defaults(app)     # Win7（Qt5）：界面默认字体对齐 Qt6 的微软雅黑 UI
    # 游标显示效果偏好（竖线/读数/时间块/范围）
    _saved_cursor = load_settings().get("cursor")
    if isinstance(_saved_cursor, dict):
        cvc.set_cursor_config(**_saved_cursor)
    # 先定主题再建窗口：图元直接用目标配色（语言已在 argparse 前设好）
    apply_theme(args.theme or str(load_settings().get("theme")
                                  or cvtheme.DEFAULT_THEME), app)
    app.setWindowIcon(_app_icon())

    # 启动提示画面（图片 + 打字机式使用指南）：只给 GUI 启动；无头导出和
    # offscreen 平台不弹，避免批处理被一段过场动画卡住。主窗口建好、show()
    # 后再把它关掉（见文件末尾的 finish），构建期间先亮着图片。
    splash = None if headless else cvsplash.show_splash(app)

    win = MainWindow()
    if headless:
        # 工程里存着"上次最大化"时，载入会调 showMaximized()；先把离屏声明好，
        # 免得无头跑的时候先闪一个窗出来再消失。
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
    # 上次关窗时存下的设置（窗口/分栏/面板/绘图样式/工作目录）。
    # 无头出图不还原窗口几何；后面的 --workdir / --project 仍会盖过这里。
    win._restore_app_settings(geometry=not headless)
    if i18n.LANG != "zh":           # 英文偏好：主窗口骨架也即时重渲染
        i18n.retranslate_keys(win)
    if args.workdir:
        win.set_workdir(args.workdir)

    _apply_grid(win, args.rows, args.cols)

    if args.csv:
        try:
            groups = []
            for p in args.csv:
                groups.extend(load_groups(p, win._next_uid()))
        except (ValueError, OSError) as exc:
            # 命令行场景不该甩一屏 traceback
            print(i18n.tr("cli.error", msg=exc), file=sys.stderr)
            return 2
        win._groups = groups
        win._retag_groups()
        win._assign_colors()

        # 命令行给的列名写错时必须报错。静默回退会让人以为 X 轴/筛选已生效，
        # 却看着一张按别的列画的图做判断 —— 这类错最难发现。
        if args.x_col:
            want = args.x_col.strip()
            if want.lower() in ("none", "index", i18n.tr("cli.index_word")):
                for g in win._groups:
                    g.x_idx = None
            else:
                all_names = [n for g in win._groups for _, n in g.x_any]
                hits = [g for g in win._groups if any(n == want for _, n in g.x_any)]
                if not hits:
                    print(i18n.tr("cli.no_column_x", want=want), file=sys.stderr)
                    near = difflib.get_close_matches(want, all_names, n=6, cutoff=0.5)
                    if near:
                        print(i18n.tr("cli.near_cols", names=", ".join(near)), file=sys.stderr)
                    print(i18n.tr("cli.list_hint"), file=sys.stderr)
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
                    print(i18n.tr("cli.warn_missing", names=", ".join(missing)), file=sys.stderr)
                if not any(g.series for g in win._groups):
                    print(i18n.tr("cli.err_columns_none"), file=sys.stderr)
                    return 2

        for a in win.areas():
            a.set_groups(win._groups)
        win._rebuild_tree()
        win.set_workdir(os.path.dirname(os.path.abspath(args.csv[0])))
        win._select_file_in_tree(args.csv[0])
        win.setWindowTitle(os.path.basename(args.csv[0]))

    # 工程文件：布局/样式/AB/区间/书签/事件/派生列整套还原，等价于界面里
    # "打开工程"。放在 --csv 之后、无头分流之前，所以 --project 同样能配
    # --export-png / --stats-out；GUI 模式则直接以这个工程的现场开窗。
    if args.project:
        if not _open_project(win, args, headless):
            return 2
        # 命令行显式给了行列数就盖过工程——用户刚在命令行说的事优先。
        _apply_grid(win, args.rows, args.cols)

    # --select 对两种数据来源都生效：工程带回了当时的勾选，这里可以再改。
    if args.select:
        names = {c.strip().lower() for c in args.select.split(",") if c.strip()}
        if names and win.select_columns(names) == 0:
            print(i18n.tr("cli.warn_select_none",
                          names=", ".join(sorted(names))), file=sys.stderr)

    # 数据载入会重建文件树/底栏表/工具条等控件；这些控件创建时已按当前语言
    # tr，稳妥起见再按 key 重渲染一次（有界、幂等）。
    if i18n.LANG != "zh":
        i18n.retranslate_keys(win)

    # 存工程：先存再决定出图还是开窗，"读入→改→存回"一条命令行就能闭环。
    if args.save_project:
        if not win._groups:
            _warn(i18n.tr("cli.error", msg=i18n.tr("cli.proj_nothing_to_save")))
            return 2
        # A-B 也要进工程。平时由 cvheadless 在出图时套上，但存盘发生在它之前，
        # 不在这里先套一次，存下来的工程就是"没有 A-B"的。
        if args.ab:
            try:
                cvheadless.apply_cli_ab(win, args.ab)
            except ValueError as exc:
                _warn(i18n.tr("cli.error", msg=exc))
                return 2
        saved = win.save_project(args.save_project)
        if not saved:
            _warn(i18n.tr("cli.error",
                          msg=i18n.tr("cli.proj_save_failed",
                                      path=args.save_project)))
            return 2
        args.saved_project = saved      # 让无头摘要的 --json 里也能读到
        _say(i18n.tr("cli.saved_proj", path=saved))

    # 无头导出：出图/出统计后立刻退出，不进事件循环。放在数据与选列都装好
    # 之后，所以 --x/--columns/--select/--rows 这些参数同样对无头模式生效。
    if headless:
        if not args.csv and not args.project:
            ap.error(i18n.tr("cli.headless_needs_data"))
        return cvheadless.run(win, args)

    win.show()
    if splash is not None:
        splash.finish(win)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
