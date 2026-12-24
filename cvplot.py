"""PingPlot 的绘图区层：子图（SubPlot）、多格布区（PlotArea）与 3D 视图。

阶段 D 拆分第七刀。这一层决定"一格怎么画、九格怎么排"，向上只暴露
"给一组数据，摆到格子里"的接口，向下依赖 cvcanvas（单个画布）、
cvdialogs（改曲线/改标题/选轴等窗口）和 cvmodel（数据模型），不依赖主窗口。
curveview.py 以原名 import 回来，cv.SubPlot / cv.PlotArea 等引用保持有效。

主题色在本模块留一份全局名，切主题时由 cvtheme 的刷新回调同步。
"""
from __future__ import annotations

import os
import re
import time
import cvprof
from dataclasses import fields, replace

import numpy as np
import cvqt  # noqa: F401  (Win7 兼容：须在 pyqtgraph 之前)
import pyqtgraph as pg
from PySide6.QtCore import (QEvent, QMimeData, QPoint, QPointF, QRectF,
                              QSize, QTimer, Qt, Signal)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDrag, QFont,
                              QFontMetrics, QPainter, QPen, QPolygonF)
from PySide6.QtWidgets import (QAbstractButton, QComboBox,
                               QDialog, QFrame,
                               QGridLayout, QHBoxLayout, QInputDialog,
                               QLineEdit, QMenu, QMessageBox, QPushButton,
                               QSizePolicy, QSpinBox, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

import cvi18n as i18n
import cv3dmath
import cvlog
import cvstats
import cvtheme
from cvcanvas import (PlotCanvas, _OneStepSpinBox, _draw_symbol, _ui_font,
                      cursor_cfg, cursor_effects_on, set_cursor_config)
from cvdialogs import (AddEventDialog, BookmarkDialog, CurveConfigDialog,
                       EventDialog, FilterDialog, FilterRule,
                       SpectrumDialog, SpectrumOptions, TitleDialog,
                       _dedupe_rules)
from cvformat import _fmt_label, _nearest_index, _timeish
from cvmodel import (Curve3DRow, Group, MARK_POINT_MAX, PlotStyle, Series,
                     X_AUTO, X_INDEX, _color_for, _is_bj_time_col, _mark_parts,
                     _next_free_mark, assign_3d_colors, group_time_arr,
                     resolve_x, x_date_only)
from cvui import (DEFAULT_COLS, DEFAULT_ROWS, HAVE_SVG, LINK_MODE_X,
                  MAX_COLS, MAX_ROWS, _LS2QT, _glyph_icon, _label_brush,
                  _restyle_glyph_buttons)

# ---------------------------------------------------------------- 主题色（会刷新）
_TOK = cvtheme.current_tokens()
AB_A = _TOK["AB_A"]
AB_B = _TOK["AB_B"]
DIM_LINE = _TOK["DIM_LINE"]
EVENT_COLOR = _TOK["EVENT_COLOR"]
FG = _TOK["FG"]
GRID = _TOK["GRID"]
MARKER_OUTLINE = _TOK["MARKER_OUTLINE"]
PLOT_BG = _TOK["PLOT_BG"]
PLOT_FG = _TOK["PLOT_FG"]
PALETTE: list[str] = _TOK["PALETTE"]
_TOKEN_KEYS = ("AB_A", "AB_B", "DIM_LINE", "EVENT_COLOR", "FG", "GRID",
               "MARKER_OUTLINE", "PLOT_BG", "PLOT_FG")


cvtheme.watch_tokens(globals(), _TOKEN_KEYS, palette=True)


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
        return np.empty(0), np.empty(0), i18n.tr("spec.yamp")
    if not bool(np.all(np.diff(x) >= 0)):
        o = np.argsort(x)
        x, y = x[o], y[o]
    dx = float(np.median(np.diff(x)))
    if not np.isfinite(dx) or dx <= 0:
        return np.empty(0), np.empty(0), i18n.tr("spec.yamp")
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
        return np.empty(0), np.empty(0), i18n.tr("spec.yamp")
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
    label = {"amp": i18n.tr("spec.yamp"), "power": i18n.tr("spec.ypower"),
             "psd": i18n.tr("spec.ypsd"), "db": i18n.tr("spec.ydb")}[opt.output]
    return freqs, out, label


# ------------------------------------------------------------------ 3D 视图


# 抽点步长小于它就不抽：几千个点本来就画得动，抽了只会在相邻点之间换序、
# 白改像素（画面上看不出收益，截图对比却会差几个像素）。
_MIN_DRAW_STRIDE = 4

# 右侧竖工具条里一个按钮的宽度：图标 14/16px 加上悬停底色的呼吸位。
# 曾经是 80px（跟横排时的文字按钮一样宽），竖排后每个按钮两边各空 30 多像素，
# 整条栏看着"虚胖"，绘图区横向也白让出一条；收到 38 之后图标与 ▾ 挨在一起，
# 看上去才是一条工具条而不是一列空框。
TOOL_W = 38


def _thin_line(x: np.ndarray, y: np.ndarray, ds: int) -> tuple[np.ndarray, np.ndarray]:
    """按步长分桶抽点：每桶留 y 的极小与极大两点，保留尖峰与走向。

    为什么不用 pyqtgraph 的 clipToView / autoDownsample：那两个都写死"x 递增"
    （autoDownsample 用首尾差估点距，clipToView 用二分找可视区间）。三维投影
    后的 x 随视角来回折返，首尾差可能接近 0，估出来的倍数会把整条线抽没。
    这里按**行序**分桶，与 x 是否单调无关；桶内取极值两点，所以曲线不会因为
    抽点而变平——2D 那边用 peak 也是同一个道理。

    只用于画线；投影、游标找最近点、点数预算仍然按全量算。
    """
    n = (x.size // ds) * ds
    if ds <= 1 or n < ds * 2:
        return x, y
    yb = y[:n].reshape(-1, ds)
    base = np.arange(yb.shape[0], dtype=np.intp) * ds
    i_lo = np.argmin(yb, axis=1) + base
    i_hi = np.argmax(yb, axis=1) + base
    first = np.minimum(i_lo, i_hi)
    second = np.maximum(i_lo, i_hi)
    idx = np.empty(first.size * 2, dtype=np.intp)
    idx[0::2] = first
    idx[1::2] = second
    ox, oy = x[idx], y[idx]
    if n < x.size:      # 尾巴不能丢：最后一个点往往就是终点
        ox = np.append(ox, x[-1])
        oy = np.append(oy, y[-1])
    return ox, oy


class Curve3DView(pg.PlotWidget):
    """子图的 3D 曲线视图：正交投影自己算，不依赖 OpenGL。"""

    # 立方体 12 条棱（顶点按 x,y,z ∈ {0,1} 编号）
    _EDGES = cv3dmath.EDGES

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
        # 图例可以拖：这里是相对默认位置的偏移（view 坐标）与拖动中的状态
        self._legend_off: list[float] = [0.0, 0.0]
        self._legend_drag: tuple[float, float] | None = None
        self._legend_rect: tuple[float, float, float, float] | None = None
        # (名, 颜色, N×3 归一化, 标记形状, 线型)：标记空串 = 只画线
        self._curves: list[tuple[str, str, np.ndarray, str, str]] = []
        # 数据点的点标记和 2D 一样受「绘图样式 → 显示数据点标记」总开关管，
        # 这里按所属子图当前样式取初值；set_style() 会同步改它并重绘。
        _pstyle0 = getattr(parent, "pstyle", None)
        self._mark_enabled = bool(getattr(_pstyle0, "marks", False))
        # 三维曲线线宽也跟「绘图样式 → 线宽」走（以前是写死的尺寸公式，
        # 用户在样式对话框里调线宽对 3D 无效）。取所属子图当前百分比作初值。
        self._lw_percent = float(getattr(_pstyle0, "line_width", 100.0))
        # 与 2D 同一个点数预算：当前三维视野里的点超过上限就先不画点，
        # 放大到点够少时自动恢复。图例样例不受这条限制。
        self._mark_budget_ok = True
        self._real_ranges: list[tuple[float, float]] = []
        # X 轴是不是时间列：是的话刻度显示日期而不是 epoch 秒（2D 早已按日期画）
        self._x_is_time = False
        # A/B 对应的三维点：[(x, y, z, 颜色)]，两条线各一组
        self._ab_pts: tuple[list, list] = ([], [])
        # 鼠标移动点（同区别的格子移动时带过来）：[(x, y, z, 颜色)]
        self._hover_pts: list = []
        # 时间点对应的三维点：[(名字, 颜色, [(x, y, z, 颜色)])]
        self._event_pts: list[tuple[str, str, list]] = []
        # 每条曲线的"时间列"（按时间点/游标找行用）与最近一次投影结果
        self._times: list[np.ndarray | None] = []
        self._proj_cache: list[tuple[np.ndarray, np.ndarray]] = []
        self._hover_ms = 0.0
        self._ranges: list[str] = []
        self._axis_names: tuple[str, str, str] = ("X", "Y", "Z")
        # 图元池：坐标框、网格、刻度、文字、曲线、图例各留一份，重绘时只改
        # 数据与位置。以前每帧 removeItem 再重建，一次要造 340 个 TextItem +
        # 440 次 addItem（约 15ms），旋转时每帧都付这笔钱——而且跟点数无关，
        # 所以哪怕只有一千点，三维页也顶不到 60fps。
        self._pool: dict[str, list] = {}
        self._use: dict[str, int] = {}
        # 每帧新建、画完就扔的（三维标记点与它的读数框）：数量少，不值得池化
        self._tmp: list = []
        self._drag: tuple[float, float] | None = None
        self._resize_pending = False

        self.viewport().installEventFilter(self)
        # 不按键也要收 MouseMove：三维页自己的游标靠它找"最近的点"
        self.viewport().setMouseTracking(True)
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

    def set_line_width(self, percent: float) -> None:
        """设置相对线宽（%）：与 2D 的 PlotStyle.line_width 同一口径。"""
        percent = float(percent)
        if abs(percent - getattr(self, "_lw_percent", 100.0)) < 1e-6:
            return
        self._lw_percent = percent
        if self._curves:
            self._redraw()

    def set_mark_enabled(self, on: bool) -> None:
        """「显示数据点标记」总开关：关掉后曲线和图例都不画点。"""
        on = bool(on)
        if on == self._mark_enabled:
            return
        self._mark_enabled = on
        if self._curves:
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
                 curves: list[tuple], x_is_time: bool = False) -> None:
        """curves: [(显示名, x, y, z, 颜色[, 时间列])]，共用一套归一化尺度。"""
        self._curves = []
        self._ranges = []
        self._times = []
        self._x_is_time = bool(x_is_time)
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
            mark = str(rec[7]) if len(rec) > 7 else ""
            lstyle = str(rec[8]) if len(rec) > 8 else ""
            self._curves.append((label, color, P, mark, lstyle))
            # 时间列：3D 页自己的游标、A/B 与时间点都靠它找"同一行"
            tarr = rec[5] if len(rec) > 5 else None
            self._times.append(None if tarr is None else np.asarray(tarr, dtype=float))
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
        self._event_pts = []
        self._hover_pts = []
        self._times = []
        self._proj_cache = []
        self._real_ranges = []
        # 连图元一起放掉：池子里的曲线图元还攥着旧数组，百万点就是几十 MB，
        # 清空子图之后没有任何理由留着。下一轮重绘会把框和刻度名重建回来。
        self._clear_items()
        self._redraw()

    def set_ab_points(self, pts_a: list, pts_b: list) -> None:
        """A/B 两个时刻在三维里的对应点：[(x, y, z, 颜色)]。"""
        self._ab_pts = (list(pts_a or []), list(pts_b or []))
        if self._curves:
            self._redraw()

    def set_event_points(self, events: list) -> None:
        """时间点在三维里的对应点：[(名字, 颜色, [(x, y, z, 颜色)])]。"""
        self._event_pts = [(str(n), str(c), list(pts or []))
                           for n, c, pts in (events or [])]
        if self._curves:
            self._redraw()

    def set_marks(self, pts_a: list | None = None, pts_b: list | None = None,
                  events: list | None = None, hover: list | None = None) -> None:
        """一次换掉三组标记再重画。

        分开调 set_ab_points / set_event_points / set_hover_point 每次都会整幅
        重画一张三维图，鼠标一动就是三遍；这里合成一遍。
        """
        if pts_a is not None or pts_b is not None:
            self._ab_pts = (list(pts_a or []), list(pts_b or []))
        if events is not None:
            self._event_pts = [(str(n), str(c), list(p or []))
                               for n, c, p in events]
        if hover is not None:
            self._hover_pts = list(hover)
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
        return cv3dmath.project(P, self._yaw, self._pitch, self._zoom,
                                self._panx, self._pany)

    def visible_point_count(self) -> int:
        """当前三维视野里、各条折线投影后落在框内的采样点数。

        和 2D 那条同名方法一个口径：看的是"眼下这一屏有多少点"，不是
        数据的总行数。三维没有横轴窗口，视野就是旋转/缩放后的那块框，
        所以按投影坐标与当前 viewRange 求交；缩放和平移都会改变结果。
        """
        (vx0, vx1), (vy0, vy1) = self._plot.vb.viewRange()
        if vx1 < vx0:
            vx0, vx1 = vx1, vx0
        if vy1 < vy0:
            vy0, vy1 = vy1, vy0
        if not all(np.isfinite(v) for v in (vx0, vx1, vy0, vy1)):
            return 0
        total = 0
        for _label, _color, P, _mark, _lstyle in self._curves:
            if len(P) == 0:
                continue
            sx, sy, _depth = self._project(P)
            total += int(np.count_nonzero(
                np.isfinite(sx) & np.isfinite(sy)
                & (sx >= vx0) & (sx <= vx1)
                & (sy >= vy0) & (sy <= vy1)))
        return total

    def _clear_items(self) -> None:
        """整份丢掉（清空本子图时用）；常规重绘走 _reset_pass 复用池子。"""
        for items in self._pool.values():
            for it in items:
                self._plot.removeItem(it)
        self._pool.clear()
        self._use.clear()
        for it in self._tmp:
            self._plot.removeItem(it)
        self._tmp.clear()

    def _reset_pass(self) -> None:
        """开始一轮重绘：池索引归零，清掉上一轮遗留的临时图元。"""
        for k in self._pool:
            self._use[k] = 0
        for it in self._tmp:
            self._plot.removeItem(it)
        self._tmp.clear()

    def _take(self, key: str, make):
        """取池里这一轮的第 n 个图元；不够就现造一个。

        顺序由调用顺序决定（框 → 网格 → 刻度 → 刻度字 → 轴名 → 曲线 → 图例），
        所以只要绘制流程不变，同一位置每轮拿到的就是同一个对象。
        """
        i = self._use.get(key, 0)
        items = self._pool.setdefault(key, [])
        self._use[key] = i + 1
        if i < len(items):
            it = items[i]
            if not it.isVisible():
                it.setVisible(True)
            return it
        it = make()
        items.append(it)
        return it

    def _finish_pass(self) -> None:
        """这一轮没用上的池内图元藏起来（曲线变少、图例行变少时）。"""
        for k, items in self._pool.items():
            for it in items[self._use.get(k, 0):]:
                if it.isVisible():
                    it.setVisible(False)

    def _redraw(self) -> None:
        """MATLAB 观感的三维框：黑框 + 三面浅灰网格 + 盒外水平刻度 + 轴名。"""
        self._reset_pass()
        # 网格（最底层）：地面 + 两块背墙，位置跟着"好看"的刻度值走
        self._seg_item(self._grid_segments(), pg.mkPen(self.C_GRID, width=1.1))
        # 坐标框：12 条棱全部画黑（MATLAB 的 box on），不再分"轴边/淡边"
        self._seg_item(self._box_segments(), pg.mkPen(self.C_BOX, width=1.5))
        # 刻度短线：黑色小挑檐，长度按屏幕算，缩放时不会忽长忽短
        marks = [(px, py, px + dx * 0.035, py + dy * 0.035)
                 for _axis, _txt, px, py, dx, dy in self._edge_ticks()]
        self._screen_seg_item(marks, pg.mkPen(self.C_BOX, width=1.0))
        # 曲线：按平均深度从远到近画（近的压在上面）。投影只算一次：下面的
        # 点数预算、画线抽点、三维页游标找最近点都用这一份，别再算第二遍。
        projected, n_vis = self._project_all()
        self._proj_cache = [(sx, sy) for _c, sx, sy, _d, _f in projected]
        budget_ok = n_vis <= MARK_POINT_MAX
        if budget_ok != self._mark_budget_ok:
            self._mark_budget_ok = budget_ok
            if not budget_ok:
                win = self.window()
                if hasattr(win, "_flash"):
                    win._flash(i18n.tr("hint.marks_budget", n=f"{n_vis:,}",
                                      max=f"{MARK_POINT_MAX:,}"), 6000)
        # 画线抽点：一屏横向就几百像素，几万个点画上去看不出差别，成本却全
        # 落在描线上（10 万点 47ms、100 万点 376ms）。投影仍是全量——游标
        # 找最近点和点数预算都要完整数据，只把喂给画笔的数组抽稀。
        ds = self._draw_stride()
        ordered = sorted(projected, key=lambda cp: float(np.mean(cp[3])))
        for rank, ((_label, color, P, mark, lstyle), sx, sy2, _d, finite) in enumerate(
                ordered):
            kw: dict = {}
            if mark and self._mark_enabled and self._mark_budget_ok:
                # 和 2D 同样的两层门：样式总开关 + 当前视野的点数预算。
                # 超限只藏曲线上的点，图例样例仍画形状（见 _draw_legend）。
                symbol, filled = _mark_parts(mark)
                kw.update(symbol=symbol, symbolSize=max(5.0, self.eff_line_width() * 2.6),
                          symbolBrush=pg.mkBrush(color if filled else None),
                          symbolPen=pg.mkPen(color, width=1.1))
            else:
                # 池里的图元上一轮可能带着标记，得显式清掉（symbol=None 即无）
                kw.update(symbol=None)
            pen = pg.mkPen(color, width=self.eff_line_width(),
                           style=_LS2QT.get(lstyle, Qt.SolidLine))
            if ds > 1 and finite:
                sx, sy2 = _thin_line(sx, sy2, ds)
            self._curve_item(sx, sy2, pen, kw, rank)
        self._draw_marks()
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
        self._draw_legend()
        self._finish_pass()

    def _project_all(self) -> tuple[list, int]:
        """把所有曲线投影一遍：返回 ([(曲线, sx, sy, 深度, 是否全有限)], 视野点数)。

        这份结果同时喂三处——画线（含抽点）、点数预算、三维页游标找最近点。
        以前 _redraw 与 _draw_marks 各投影一次，十万点白花 2.4ms。
        """
        (vx0, vx1), (vy0, vy1) = self._plot.vb.viewRange()
        if vx1 < vx0:
            vx0, vx1 = vx1, vx0
        if vy1 < vy0:
            vy0, vy1 = vy1, vy0
        projected = []
        n_vis = 0
        for c in self._curves:
            sx, sy, depth = self._project(c[2])
            ok = np.isfinite(sx) & np.isfinite(sy)
            n_vis += int(np.count_nonzero(
                ok & (sx >= vx0) & (sx <= vx1) & (sy >= vy0) & (sy <= vy1)))
            projected.append((c, sx, sy, depth, bool(ok.all())))
        return projected, n_vis

    def _curve_item(self, sx, sy, pen, kw: dict, rank: int) -> None:
        """曲线图元也走池，按"从远到近"的名次重设 zValue 保遮挡关系。

        池子里的对象是固定的，后加的会一直压在上面；深度每帧都在变（旋转），
        所以不能靠"添加顺序"决定前后，只能每帧按名次给 z 值。
        """
        def make():
            return self._plot.plot(sx, sy, pen=pen, **kw)

        item = self._take("curve", make)
        item.setData(x=sx, y=sy, pen=pen, **kw)
        # rank 由远到近；越近 z 越大，才会压在上面（QGraphicsItem 里 z 大的后画）
        item.setZValue(1.0 + rank * 0.01)

    def _draw_stride(self) -> int:
        """画线抽点步长：横向一个像素最多配两个点（局部极小 + 极大各一）。

        用像素宽度而不是 viewRange 宽度算：三维盒子的横向像素就是画布宽度，
        缩放/平移都不改变"一屏能分辨多少点"。
        """
        wid = max(120, int(self._plot.vb.width()))
        n = max((len(c[2]) for c in self._curves), default=0)
        ds = int(np.ceil(n / (2.0 * wid)))
        return ds if ds >= _MIN_DRAW_STRIDE else 1

    def _draw_marks(self) -> None:
        """三维曲线上的 A/B、时间点、鼠标游标对应点，以及 (x, y, z) 读数。

        点的颜色：A 红、B 蓝（与二维 A-B 游标同色），时间点用各自的颜色，
        游标点用曲线自己的颜色——和二维读数框的规矩一致。
        读数框画的顺序就是抢占顺序：游标最常用，先占地；A/B 次之；时间点
        最后。三维里点一多，文字必然互相压，后来的碰到已有的框就让位——
        宁可少标一个，也不糊成一团。
        """
        # 投影结果由 _redraw 算好放在 _proj_cache（三维页自己的游标也读它），
        # 这里不再重算——以前每帧投影两遍，十万点白花 2.4ms。
        boxes: list = []
        groups: list[tuple] = []
        if self._hover_pts:
            groups.append((self._hover_pts, "", 9, "", True))
        if self._ab_pts[0]:
            groups.append((self._ab_pts[0], AB_A, 10, "A", False))
        if self._ab_pts[1]:
            groups.append((self._ab_pts[1], AB_B, 10, "B", False))
        for name, color, pts in self._event_pts:
            if pts:
                groups.append((pts, color, 10, name, False))
        for pts, base, size, tag, per_point in groups:
            P = self._norm_triples([p[:3] for p in pts])
            sx, sy2, _d = self._project(P)
            # 先建空点集再 setData：构造时就带 brush 列表会按"点数为 0"校验，
            # 直接抛 Number of brushes does not match
            item = pg.ScatterPlotItem(size=size, symbol="o",
                                      pen=pg.mkPen(MARKER_OUTLINE, width=1.4))
            if per_point:
                item.setData(x=sx, y=sy2,
                             brush=[pg.mkBrush(p[3]) for p in pts])
            else:
                item.setData(x=sx, y=sy2, brush=pg.mkBrush(base))
            # 曲线现在带 z 值（1~2，按远近排），标记点必须更高才压得住它们；
            # 以前靠"后添加的在上面"，改池化后添加顺序不再决定层级。
            item.setZValue(20)
            self._plot.addItem(item, ignoreBounds=True)
            self._tmp.append(item)
            for p, px, py in zip(pts, sx, sy2):
                ink = str(p[3]) if per_point else base
                self._mark_label(p, float(px), float(py), ink, tag, boxes)

    def _mark_label(self, p, sx: float, sy: float, color: str, tag: str,
                    boxes: list) -> None:
        """给一个三维点标 (x, y, z)；会和已有读数框重叠就跳过。"""
        pt = max(6, self._font_pt(0.85))
        digits = getattr(getattr(self.owner_sub, "pstyle", None),
                         "readout_digits", 2)
        body = "(" + ", ".join(_fmt_label(float(v), digits) for v in p[:3]) + ")"
        head = tag.strip()[:8]          # 事件名太长会把读数挤到盒子外面
        text = f"{head} {body}" if head else body
        pos = (sx + 0.045, sy)
        box = self._text_box(text, pos, (0.0, 0.5), pt)
        if box is not None and any(self._boxes_overlap(box, b) for b in boxes):
            return
        if box is not None:
            boxes.append(box)
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        t = pg.TextItem(
            html=f"<span style='color:{color}; font-size:{pt}pt'>{safe}</span>",
            anchor=(0, 0.5), fill=_label_brush(232),
            border=pg.mkPen(color, width=1.0))
        t.setFont(self._text_font(pt))      # 读数框的字也跟着绘图样式走
        t.setPos(*pos)
        t.setZValue(30)
        self._plot.addItem(t, ignoreBounds=True)
        self._tmp.append(t)

    # -- 三维页自己的游标 ----------------------------------------------
    def _hover_at(self, pos) -> None:
        """鼠标在三维页里移动：找屏幕上最近的数据点，按它的时刻标出整行。

        三维没有"横轴竖线"，游标只能落在最近的采样点上；命中后交给子图按
        时刻取各曲线的同一行（与二维那边 mark_at_time 一致）。离开所有点
        超过约 20px 就收掉。
        """
        owner = getattr(self, "owner_sub", None)
        if owner is None or not self._curves or not self._proj_cache:
            return
        if self._drag is not None or self._pan_drag is not None:
            return
        if self._legend_drag is not None:
            return
        now = time.monotonic()
        if now - self._hover_ms < 0.03:       # 与二维悬停同档的节流
            return
        self._hover_ms = now
        p = self._plot.vb.mapSceneToView(self.mapToScene(pos))
        best = None
        for ci, (sx, sy2) in enumerate(self._proj_cache):
            if sx.size == 0:
                continue
            d2 = (sx - float(p.x())) ** 2 + (sy2 - float(p.y())) ** 2
            j = int(np.argmin(d2))
            if best is None or d2[j] < best[0]:
                best = (float(d2[j]), ci, j)
        if best is None:
            owner.clear_mark()
            return
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        tol = 0.04 * max(abs(x1 - x0), abs(y1 - y0))
        if best[0] > tol * tol:
            owner.clear_mark()
            return
        tarr = self._times[best[1]] if best[1] < len(self._times) else None
        if tarr is not None and best[2] < tarr.size:
            owner.mark_at_time(float(tarr[best[2]]))
        else:
            self.set_hover_point(self._marks_at_index(best[2]))

    def _marks_at_index(self, j: int) -> list:
        """没有时间列时的兜底：按行号取各曲线的原始 (x, y, z)。"""
        out = []
        for _label, color, P, _mark, _lstyle in self._curves:
            if len(P) == 0:
                continue
            i = min(max(int(j), 0), len(P) - 1)
            xyz = []
            for k in range(3):
                lo, hi = self._real_ranges[k]
                xyz.append(lo + (float(P[i, k]) + 1.0) / 2.0 * (hi - lo))
            out.append((xyz[0], xyz[1], xyz[2], color))
        return out

    @staticmethod
    def _fit_legend_text(fm: QFontMetrics, text: str, max_px: float) -> str:
        """把图例名裁进 max_px 像素：放得下原样返回，放不下截断并补「…」。"""
        if max_px <= 0:
            return ""
        if fm.horizontalAdvance(text) <= max_px:
            return text
        ell = "…"
        ew = fm.horizontalAdvance(ell)
        if ew > max_px:
            return ""
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fm.horizontalAdvance(text[:mid]) + ew <= max_px:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo] + ell) if lo > 0 else ell

    def _draw_legend(self) -> None:
        """3D 页图例：每条曲线一小段本色线 + 图例名，右上角起排（可拖走）。

        `_legend_off` 是用户拖动后的偏移，画完把整块包围盒记在 `_legend_rect`
        里，供"按住图例拖走"做命中测试（否则按住就变成旋转三维框了）。

        1.4.33：图例名按真实字宽量、整块右对齐到右留白——框右侧放不下时把
        样例线整体左移，只有整幅都放不下才截断补「…」。此前右端固定在 1.46、
        按 14 个字硬截，窄子图（如 2×2 默认布局）里文字后半截直接被三维框
        裁掉；曾限制在半幅内，普通宽度的长曲线名仍被截成「…St…」，与旁边
        2D 图例的完整显示对不上——现按整幅可用宽度给字，样式与 2D 一致。
        行距也按像素折算，窄格子里各行不再叠在一起。
        """
        if not self._curves:
            self._legend_rect = None
            return
        # 字号对齐 2D 图例（_refresh_legend 用 max(7, eff_font_pt())）。此前
        # 这里按 0.95 缩放，3D 图例字比 2D 小半号，两者并排看样式对不上。
        pt = max(7, self._font_pt(1.0))
        fm = QFontMetrics(self._text_font(pt))
        vx0, vx1 = (float(v) for v in self._plot.vb.viewRange()[0])
        vy0, vy1 = (float(v) for v in self._plot.vb.viewRange()[1])
        span_x = max(1e-9, vx1 - vx0)
        span_y = max(1e-9, vy1 - vy0)
        vw = max(1, int(self.viewport().width()))
        vh = max(1, int(self.viewport().height()))
        try:
            wsz = self._plot.vb.viewPixelSize()
            px_x = abs(float(wsz[0])) or span_x / vw
            px_y = abs(float(wsz[1])) or span_y / vh
        except (TypeError, ValueError, ZeroDivisionError):
            px_x = span_x / max(120, vw)
            px_y = span_y / max(120, vh)
        # 样例线长度按**像素**定：三维页固定显示 ±2.1，view 单位到像素的换算
        # 随子图尺寸变，写死 view 单位在窄格子里会缩成十几像素。
        # 1.4.31：对齐 2D 图例的样例（固定 20px 线、线右端接文字、标记在正中）。
        seg_px, gap_px, edge_px = 20.0, 6.0, 8.0
        seg = seg_px * px_x
        gap = gap_px * px_x
        edge = edge_px * px_x
        vw_px = span_x / px_x
        # 文字能用的宽度：整块塞进两侧留白之后剩下的都给文字。
        # 1.4.33 曾额外限制在半幅（vw_px*0.5），长文件名/曲线名在普通宽度下
        # 就被截成「…St…」，而旁边的 2D 图例完整显示——两条图例样式对不上。
        # 2D 的 LegendItem 不按半幅截字，这里也不该截：整块右对齐后左端自然
        # 往里挪，只有真放不下时才补省略号。
        full_px = vw_px - 2.0 * edge_px - seg_px - gap_px
        max_text_px = max(24.0, full_px)
        shown = self._curves[:11]           # 再多就顶出盒子，留个"…"
        labels = [self._fit_legend_text(fm, str(label), max_text_px)
                  for label, *_ in shown]
        more = len(self._curves) > len(shown)
        wmax_px = max((fm.horizontalAdvance(t) for t in labels), default=0.0)
        if more:
            wmax_px = max(wmax_px, float(fm.horizontalAdvance("…")))
        # 整块右对齐到右留白（名字短时右端仍停在原位置 1.46，观感不变）
        default_x1 = vx0 + (1.46 + 2.1)
        x1_base = min(default_x1, vx1 - edge - gap - wmax_px * px_x)
        x1_base = max(vx0 + edge + seg, x1_base)
        x0_base = x1_base - seg
        xm_base = (x0_base + x1_base) * 0.5
        y0_base = vy1 - (2.1 - 1.82)
        step = max(0.23, (fm.height() + 4.0) * px_y)
        n_rows = len(shown) + (1 if more else 0)
        bottom_base = y0_base - max(0, n_rows - 1) * step
        pad_x, pad_y = 4.0 * px_x, 4.0 * px_y
        base_l = x0_base - pad_x
        base_r = max(x1_base + gap + wmax_px * px_x, x1_base)
        base_b = bottom_base - pad_y
        base_t = y0_base + pad_y
        # 偏移夹在框内：拖图例不该把它拖出三维框、彻底找不回来
        ox, oy = float(self._legend_off[0]), float(self._legend_off[1])
        lo_x, hi_x = vx0 - base_l, vx1 - base_r
        lo_y, hi_y = vy0 - base_b, vy1 - base_t
        if lo_x <= hi_x:        # 整块比框还宽（极窄视图）时不夹，保持原位
            ox = min(max(ox, lo_x), hi_x)
        if lo_y <= hi_y:
            oy = min(max(oy, lo_y), hi_y)
        self._legend_off[0], self._legend_off[1] = ox, oy
        x1, x0, xm, y0 = x1_base + ox, x0_base + ox, xm_base + ox, y0_base + oy
        for i, ((label, color, _pts, mark, _lstyle), text) in enumerate(
                zip(shown, labels)):
            y = y0 - i * step
            pen = pg.mkPen(color, width=3.0)
            line = self._take(
                "legend",
                lambda x0=x0, x1=x1, y=y, pen=pen: self._plot.plot(
                    [x0, x1], [y, y], pen=pen, ignoreBounds=True))
            line.setData(x=[x0, x1], y=[y, y], pen=pen)
            # 图例压在曲线之上（以前靠添加顺序，池化后得显式给层级）
            line.setZValue(18)
            # 图例样例也带上标记形状：总开关关了就都不画。每条都占一个池位，
            # 这样"有标记/没标记"的行不会错位（无标记就喂空数组）。
            if mark and self._mark_enabled:
                symbol, filled = _mark_parts(mark)
                sym_kw = dict(
                    pen=None, symbol=symbol, symbolSize=7.0,
                    symbolBrush=pg.mkBrush(color if filled else None),
                    symbolPen=pg.mkPen(color, width=1.1))
                sym = self._take(
                    "legend_mark",
                    lambda xm=xm, y=y, kw=sym_kw: self._plot.plot(
                        [xm], [y], ignoreBounds=True, **kw))
                sym.setData(x=[xm], y=[y], **sym_kw)
            else:
                sym = self._take("legend_mark", lambda: self._plot.plot(
                    [], [], pen=None, ignoreBounds=True))
                # 不画就藏起来：留一个"可见但空数据"的图元，图元还在、形状还
                # 记着上一轮的，看上去像"关不掉标记"。
                sym.setData(x=[], y=[], symbol=None)
                sym.setVisible(False)
            sym.setZValue(18)
            self._text_item(text, (x1 + gap, y), (0, 0.5), 0, pt)
        if more:
            self._text_item("…", (x1 + gap, y0 - len(shown) * step),
                            (0, 0.5), 0, pt)
        self._legend_rect = (base_l + ox, base_b + oy,
                             base_r + ox, base_t + oy)

    def _legend_hit(self, scene_pos) -> bool:
        """鼠标是不是落在图例那块上（view 坐标里比，跟拖图例同一套单位）。"""
        r = self._legend_rect
        if r is None:
            return False
        p = self._plot.vb.mapSceneToView(scene_pos)
        return r[0] <= p.x() <= r[2] and r[1] <= p.y() <= r[3]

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
        """立方体 8 个角（定义在 cv3dmath，这里只做委托）。"""
        return cv3dmath.corner_points()

    def _box_segments(self) -> list:
        """坐标框的 12 条棱（MATLAB 的 box on 是整框都画，不再分深/浅边）。"""
        return cv3dmath.box_segments()

    def _front_corner(self) -> int:
        """离视点最近的底角（depth 最大）：X/Y 两条轴的刻度都从这里出发。"""
        return cv3dmath.front_corner(self._yaw, self._pitch, self._zoom,
                                     self._panx, self._pany)

    @staticmethod
    def _nice_ticks(lo: float, hi: float, target: int = 6) -> list[float]:
        """按 1 / 2 / 2.5 / 5 序列取"好看"的刻度值（实现见 cv3dmath）。"""
        return cv3dmath.nice_ticks(lo, hi, target)

    @staticmethod
    def _tick_text(value: float, step: float) -> str:
        """刻度数字：整数不带小数点（9530 而不是 9530.00），小数按步长定位数。"""
        return cv3dmath.tick_text(value, step)

    def _norm_t(self, axis: int, value: float) -> float:
        """真实值 → [-1, 1] 归一化坐标（和曲线的投影共用一把尺）。"""
        lo, hi = self._real_ranges[axis]
        return cv3dmath.norm_t(value, lo, hi)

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
        if axis == 0 and self._x_is_time:
            # 时间列的 X 轴按日历边界取刻度，不能再走数值的 nice_ticks——
            # 后者会把 1711152000 这种 epoch 秒标成 1.7e9 的整数。
            vals, _step = cv3dmath.date_ticks(lo, hi, self._tick_target())
            return vals
        return self._nice_ticks(lo, hi, self._tick_target())

    def _axis_step(self, axis: int) -> float:
        """该轴刻度步长：日期轴返回日历单位秒，供刻度文本选格式。"""
        if axis == 0 and self._x_is_time:
            lo, hi = self._real_ranges[axis]
            return cv3dmath.date_ticks(lo, hi, self._tick_target())[1]
        lo, hi = self._real_ranges[axis]
        ticks = self._nice_ticks(lo, hi, self._tick_target())
        return (ticks[1] - ticks[0]) if len(ticks) > 1 else (hi - lo)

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
            step = self._axis_step(axis)
            p0, p1 = edges[axis]
            _d, perp = self._edge_frame(p0, p1)
            sx, sy2, _dd = self._project(np.array([p0, p1], dtype=float))
            for v in ticks:
                u = (self._norm_t(axis, v) + 1.0) / 2.0
                px = float(sx[0] + (sx[1] - sx[0]) * u)
                py = float(sy2[0] + (sy2[1] - sy2[0]) * u)
                if axis == 0 and self._x_is_time:
                    text = cv3dmath.date_tick_text(
                        v, step, bj=_is_bj_time_col(self._axis_names[0]))
                else:
                    text = self._tick_text(v, step)
                out.append((axis, text, px, py,
                            float(perp[0]), float(perp[1])))
        return out

    @staticmethod
    def _anchor_for(dx: float, dy: float) -> tuple[float, float]:
        """文字往哪边偏，就用哪边的锚点（右偏左对齐、左偏右对齐、下偏顶对齐）。"""
        return cv3dmath.anchor_for(dx, dy)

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

    def _text_font(self, pt: int) -> QFont:
        """三维页的字用和 2D 刻度同一套 QFont（族 + 粗细 + 斜体）。

        TextItem 的 html 只负责颜色和字号；族/粗/斜必须走 QFont——以前 3D 页
        压根没设字体，改「绘图样式」里的字体、加粗、斜体全都不生效。
        """
        st = getattr(getattr(getattr(self, "owner_sub", None), "canvas", None),
                     "_style", None)
        return _ui_font(getattr(st, "font_family", ""), pt,
                        bool(getattr(st, "font_bold", False)),
                        bool(getattr(st, "font_italic", False)))

    def refresh_fonts(self) -> None:
        """绘图样式里的字体/字号/粗细/斜体改了，整幅重画一次。

        3D 页的刻度、轴名、图例是自绘 TextItem，不跟 QSS 走；不主动重画的话，
        要等到下次缩放/换数据才顺带更新，看起来就是"字体没变"。
        """
        if self._curves:
            self._redraw()

    def _text_box(self, text: str, pos, anchor, pt: int,
                  angle: float = 0.0) -> tuple[float, float, float, float] | None:
        """文字在绘图坐标里占的框 (左, 下, 右, 上)，按字体度量估算。"""
        vw = self.viewport().width()
        if vw < 150:
            return None
        fm = QFontMetrics(self._text_font(pt))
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
        return cv3dmath.boxes_overlap(a, b, pad)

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
        self._seg_pool(xs, ys, pen)

    def _screen_seg_item(self, segments: list, pen) -> None:
        """屏幕坐标的线段（刻度短线：长度不随盒子的缩放变）。"""
        xs: list[float] = []
        ys: list[float] = []
        for x0, y0, x1, y1 in segments:
            xs += [x0, x1, np.nan]
            ys += [y0, y1, np.nan]
        if not xs:
            return
        self._seg_pool(xs, ys, pen)

    def _seg_pool(self, xs: list, ys: list, pen) -> None:
        """线段图元池：网格/框/刻度短线每帧都在，重建一次两百多个图元。"""
        def make():
            return self._plot.plot(xs, ys, pen=pen, connect="finite")

        self._take("seg", make).setData(x=xs, y=ys, pen=pen, connect="finite")

    def _text_item(self, text: str, pos, anchor, angle: float, pt: int):
        """图上的字。TextItem 走 html= 分支时 color= 会被忽略，颜色要进 span。

        走池：刻度字与轴名每帧都有一模一样的一批，setHtml 会比新建便宜得多，
        内容没变时连 setHtml 都跳过（旋转时文字基本不变，只有位置在动）。
        字体（族/粗/斜）走 QFont：span 里的 font-size 会盖掉字号，但族与粗细
        只认文档字体，所以每次都要 setFont 一次——样式一改立刻跟着变。
        """
        safe = (text.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))
        html = f"<span style='color:{self.C_TEXT}; font-size:{pt}pt'>{safe}</span>"
        font = self._text_font(pt)
        fsig = (tuple(font.families()), font.bold(), font.italic(), pt)

        def make():
            t = pg.TextItem(html=html, anchor=anchor, angle=angle)
            t.setFont(font)
            self._plot.addItem(t, ignoreBounds=True)
            t._cv_html = html
            t._cv_fsig = fsig
            return t

        t = self._take("text", make)
        if (getattr(t, "_cv_html", None), getattr(t, "_cv_fsig", None)) != (html, fsig):
            t.setFont(font)
            t.setHtml(html)
            t._cv_html = html
            t._cv_fsig = fsig
        t.setAnchor(anchor)
        t.setAngle(angle)
        t.setPos(*pos)
        return t

    def eff_line_width(self) -> float:
        """三维曲线线宽：尺寸基准 × 样式里的相对百分比（和 2D 同一口径）。"""
        d = max(120, min(self.width(), self.height()))
        base = 3.0 * (d / 500.0) ** 0.34
        # 去掉原来写死的 max(2.0,…) 下限：线宽必须真的能随样式调细。
        return max(0.3, min(8.0, base * getattr(self, "_lw_percent", 100.0) / 100.0))

    # -- 交互 ----------------------------------------------------------
    def resizeEvent(self, ev) -> None:      # noqa: N802
        """尺寸变了要重算刻度数量（_tick_target 按格子大小给 4~6 个）。"""
        super().resizeEvent(ev)
        # pyqtgraph 在 __init__ 里就会先调一次 resizeEvent(None)，那时属性还没建；
        # 此处不能用 getattr：PlotWidget.__getattr__ 会去读尚未创建的 plotItem，
        # PySide2 下直接无限递归（Qt6 下只是碰巧被短路）。
        if self.__dict__.get("_curves") and not self.__dict__.get("_resize_pending", False):
            self._resize_pending = True
            QTimer.singleShot(0, self._redraw_after_resize)

    def _redraw_after_resize(self) -> None:
        self._resize_pending = False
        try:
            self._redraw()
        except RuntimeError:
            # 排队期间视图已被销毁（关窗/删子图/自测收尾）：Qt 对象没了就什么都不做
            self._resize_pending = False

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
                # 按在图例上：拖图例，不要转三维框
                if self._legend_hit(self.mapToScene(ev.position().toPoint())):
                    self._legend_drag = self.mapToScene(ev.position().toPoint())
                    self.setCursor(Qt.OpenHandCursor)
                    return True
                self._drag = (ev.position().x(), ev.position().y())
                self.setCursor(Qt.ClosedHandCursor)
            elif t == QEvent.MouseMove and self._legend_drag is not None:
                # 位移一律用"场景 → view"换算：三维视图的 y 轴是反的，
                # 直接拿像素差加会上下颠倒
                now = self.mapToScene(ev.position().toPoint())
                vb = self._plot.vb
                d = vb.mapSceneToView(now) - vb.mapSceneToView(self._legend_drag)
                self._legend_drag = now
                self._legend_off[0] += d.x()
                self._legend_off[1] += d.y()
                self._redraw()
                return True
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
            elif t == QEvent.MouseMove:
                # 没按着键：三维页自己的游标（找最近点 + 标出整行读数）
                self._hover_at(ev.position().toPoint())
            elif t in (QEvent.MouseButtonRelease, QEvent.Leave):
                self._drag = None
                self._pan_drag = None
                self._legend_drag = None
                owner = getattr(self, "owner_sub", None)
                if t == QEvent.Leave and owner is not None:
                    owner.clear_mark()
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
        i18n.set_text(self, "tip.drop_swap", slot="tooltip")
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


class _FloatLegend(QWidget):
    """把图例拖出子图之后的那块"浮层"：直接画在绘图区上，压过所有子图。

    子图就是一块 QGraphicsView，只画自己那一格——图例拖出边界后，场景里画得
    再靠前也会被视口裁掉（用户报的"拖到子图外还是会消失，应该显示在子图图层
    上方"）。所以越过边界就把真图例藏起来，由这一层在**绘图区**坐标系里重画：
    没有边框、没有底色，位置由用户拖着走，双击收回子图。
    """

    def __init__(self, area: "PlotArea") -> None:
        super().__init__(area.body)
        self.setObjectName("floatLegend")
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background:transparent;")
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip(i18n.tr("legend.float_tip"))
        self._area = area
        self._rows: list[tuple[QPen, object, str]] = []
        self._font_pt = 9
        self._font_family = ""
        self._bold = False
        self._italic = False
        self._drag: QPoint | None = None
        self.hide()

    # -- 内容 ---------------------------------------------------------
    def set_rows(self, rows, font_pt: float, family: str,
                 bold: bool, italic: bool) -> None:
        self._rows = list(rows)
        self._font_pt = float(font_pt)
        self._font_family = family or ""
        self._bold = bool(bold)
        self._italic = bool(italic)
        self._resize_to_content()
        self.update()

    def _font(self) -> QFont:
        f = _ui_font(self._font_family, self._font_pt, self._bold, self._italic)
        return f

    def _row_h(self) -> int:
        return max(14, QFontMetrics(self._font()).height() + 2)

    def _resize_to_content(self) -> None:
        if not self._rows:
            self.resize(1, 1)
            return
        fm = QFontMetrics(self._font())
        widest = max(fm.horizontalAdvance(r[2]) for r in self._rows)
        h = len(self._rows) * self._row_h() + 4
        self.resize(int(widest) + 20 + 12, h)

    def paintEvent(self, ev) -> None:         # noqa: N802 (Qt 命名)
        if not self._rows:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setFont(self._font())
        row_h = self._row_h()
        for i, (pen, mark, text) in enumerate(self._rows):
            cy = 2 + i * row_h + row_h // 2
            p.setPen(pen)
            p.drawLine(2, cy, 18, cy)
            if mark:
                try:
                    symbol, size, mpen, mbrush = mark
                    p.save()
                    p.translate(10, cy)
                    _draw_symbol(p, symbol, size, mpen, mbrush)
                    p.restore()
                except (TypeError, ValueError):
                    pass
            p.setPen(QPen(QColor(PLOT_FG)))
            p.drawText(22, cy + QFontMetrics(self._font()).ascent() // 2 - 1, text)
        p.end()

    # -- 交互 ---------------------------------------------------------
    def mousePressEvent(self, ev) -> None:     # noqa: N802
        if ev.button() == Qt.LeftButton:
            self._drag = ev.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.ClosedHandCursor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:      # noqa: N802
        if self._drag is not None:
            self.move(ev.globalPosition().toPoint() - self._drag)
            self._clamp()
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:   # noqa: N802
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:   # noqa: N802
        """双击收回子图（回到绘图区左上角，之后又跟着子图走）。"""
        if self._area is not None:
            self._area.dock_float_legend()
        ev.accept()

    def _clamp(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = min(max(0, self.x()), max(0, parent.width() - self.width()))
        y = min(max(0, self.y()), max(0, parent.height() - self.height()))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)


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
        self._auto_name = i18n.tr("name.subplot", n=1)   # 状态栏/提示用，不画到图上
        # 上次布局里的位置，把某一行（列）收窄再放宽时靠它把收进 parked 的
        # 子图放回原处，而不是新建空白格。三对数值各有分工：
        #   _x_rank  同一行里从左数第几个 / 同一列里从上数第几个——用来认领
        #            （绝对行号列号在"每行（每列）格数"布局里是 lcm 单元，
        #            跨布局不可比）；
        #   _x_frac  归一化位置（0~1）——跨布局比较"谁在上、谁在左"用来排序。
        self._col_rank: int | None = None
        self._row_rank: int | None = None
        self._row_frac: float | None = None
        self._col_frac: float | None = None
        self._groups: list[Group] = []
        self.visible: set[str] = set()
        # 数据筛选（全区统一）：_fmask 按组 uid 存行掩码，_filter_ver 变了
        # 才重新切片——勾选勾掉时不必每条曲线都重算
        self._fmask: dict[str, np.ndarray] = {}
        self._filter_ver: int = 0
        # 时刻窗口（_twin）筛出的行掩码缓存：同一窗口/同一掩码对象只算一次，
        # 否则每次 refresh 都新造一个布尔数组，曲线签名和时刻数组缓存全失配
        self._twin_cache: dict = {}
        # 每条曲线的"时间列"数组缓存：key -> ((签名...), 数组)
        self._tarr_cache: dict[str, tuple[tuple, np.ndarray]] = {}
        # 注意别叫 style：QWidget.style() 是同名方法，赋值会被实例属性遮住，
        # 后面 st = self.style() 就变成"调用一个 PlotStyle"，直接 TypeError。
        self.pstyle = PlotStyle()
        self.x_sel: str = X_AUTO
        # 纵轴显示方式：raw 原始 / norm 0-1；stack 叠加偏移
        self.view_mode: str = "raw"
        self.stack: bool = False
        # 取消同步缩放（子图右键「显示方式」里的开关）：勾上后这一格退出联动
        # ——别的子图缩放时不跟着缩放；别人缩放后按时刻筛行时也不改它的数据
        # 范围（3D 页、非默认 X 轴的 2D 图靠这个筛行对齐，勾上就保持完整数据）。
        self.no_sync_zoom: bool = False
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
        # 3D 页逐行配置：一行 = 一个数据组 + 组内三列（见 cvmodel.Curve3DRow）。
        # _3d_cols 只留作旧工程兼容和"轴名"的回退，不再是唯一数据源。
        self._3d_rows: list[Curve3DRow] = []
        self._3d_curves: list = []
        self._ab3d: float | None = None
        self._ab3d_b: float | None = None
        # 3D 页上"鼠标时刻"（别的格子里移动时带过来）
        self._hover3d: float | None = None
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
        # 字号随尺寸重排完 → 轴宽需求变了，转发给绘图区重新取齐
        self.canvas.fonts_refit.connect(self.axes_dirty.emit)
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
            QMessageBox.information(self, i18n.tr("hint.indep.title"), text)

    def refresh_later(self) -> None:
        """把刷新合并到下一轮事件循环，避免快速勾选时每一下都重绘。"""
        self._refresh_pending = True
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    @cvprof.timed('_do_delayed_refresh')
    def _do_delayed_refresh(self) -> None:
        if self._refresh_pending:
            self._refresh_pending = False
            self.refresh()

    def _add_text_annotation(self) -> None:
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        text, ok = QInputDialog.getText(
            self, i18n.tr("dlg.annotation.title"),
            i18n.tr("dlg.annotation.prompt"))
        if ok and text.strip():
            self.canvas.add_annotation("text", text.strip())
            self.changed.emit()

    def _start_arrow(self) -> None:
        """进入箭头绘制模式：提示用户，然后等画布左键按下拖动。"""
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        self.canvas.begin_arrow_draw()
        self._notify(i18n.tr("hint.arrow.draw"))

    def _build_menu(self) -> QMenu:
        """子图的全部操作。做成菜单而不是常驻控件：弹出窗口不会进截图/导出图。

        主菜单与「显示方式」子菜单都不画分隔线：每条只剩一两项，横线反把
        菜单切得零碎。3D 不再单列入口——配置和"画 2D 还是 3D"都在「更改曲线」
        里定，处在三维页时这里只补一个「视图」子菜单和「转为二维曲线」。
        """
        # 菜单每次右键现建（见 _show_menu），所以直接 tr() 渲染即可，
        # 不必 set_text 绑定：下次弹出自然用新语言。
        m = QMenu(self)
        # 2D / 3D 的配置与"这一格画哪种"都在「更改曲线」里定，不再单列 3D 入口
        m.addAction(i18n.tr("sub.edit_curves"), lambda: self._edit_curves())
        if self._in_3d:
            # PySide2/Qt5：addMenu(title) 返回的包装对象没人持有会被回收，
            # 连 C++ 菜单一起删掉；显式建 QMenu(m) 再挂上去。
            view = QMenu(m)
            view.setTitle(i18n.tr("sub.view3d"))
            m.addMenu(view)
            view.addAction(i18n.tr("sub.iso"),
                           lambda: self.view3d.set_view("iso"))
            view.addAction(i18n.tr("sub.xy"),
                           lambda: self.view3d.set_view("xy"))
            view.addAction(i18n.tr("sub.xz"),
                           lambda: self.view3d.set_view("xz"))
            view.addAction(i18n.tr("sub.yz"),
                           lambda: self.view3d.set_view("yz"))
            view.addAction(i18n.tr("sub.reset_view"), self.view3d.reset_view)
            m.addAction(i18n.tr("sub.to_2d"), self._back_to_2d_keep_xy)
        disp = QMenu(m)
        disp.setTitle(i18n.tr("sub.display"))
        m.addMenu(disp)
        for key, mode in (("sub.raw", "raw"), ("sub.norm", "norm")):
            act = disp.addAction(i18n.tr(key))
            act.setCheckable(True)
            act.setChecked(self.view_mode == mode)
            act.triggered.connect(lambda _c=False, m=mode: self.set_view_mode(m))
        act_st = disp.addAction(i18n.tr("sub.stack"))
        act_st.setCheckable(True)
        act_st.setChecked(self.stack)
        act_st.triggered.connect(lambda c=False: self.set_stack(c))
        # 纵轴自动跟随：默认开（横向缩放后纵轴对到可见数据）。取消勾选后
        # 纵轴就完全听用户自己的缩放，不再被"手一停就重设"打断。
        if not self._in_3d:
            act_y = disp.addAction(i18n.tr("sub.noautoy"))
            act_y.setCheckable(True)
            act_y.setChecked(not self.canvas.auto_yfit)
            i18n.set_text(act_y, "tip.sub.noautoy", slot="tooltip")
            act_y.triggered.connect(
                lambda c=False: self.set_auto_yfit(not c))
        # 取消同步缩放：勾上后这一格脱离联动，别的子图缩放不动它、也不改它
        # 的数据范围（3D 页或非默认 X 轴的 2D 图常用：固定在完整数据上对照）。
        act_ns = disp.addAction(i18n.tr("sub.nosync"))
        act_ns.setCheckable(True)
        act_ns.setChecked(bool(self.no_sync_zoom))
        i18n.set_text(act_ns, "tip.sub.nosync", slot="tooltip")
        act_ns.triggered.connect(lambda c=False: self.set_no_sync_zoom(c))
        # 测量简化为「峰谷值」单一开关，直接放主菜单、不再套子菜单：
        # 点一次标出峰谷值、再点一次清除。两点差值/定位最大最小等底层
        # 方法保留作编程入口，但不再挂菜单。
        m.addAction(i18n.tr("sub.extremes"), self.canvas.toggle_extremes)
        m.addAction(i18n.tr("sub.annotation"), self._add_text_annotation)
        if not self._in_3d:
            m.addAction(i18n.tr("sub.arrow"), self._start_arrow)
        m.addAction(i18n.tr("sub.titles"), self._ask_titles)
        # 数据提示一键清空：本格清一条也跟着这里是同一个入口，用户不用
        # 逐个 Delete（提示多了按 Delete 点到手软）。
        n_tips = len(getattr(self.canvas, "_tips", []) or [])
        act_tips = m.addAction(i18n.tr("sub.clear_tips"), self.clear_data_tips)
        act_tips.setEnabled(bool(n_tips))
        area = getattr(self, "owner_area", None)
        n_area = sum(len(getattr(q.canvas, "_tips", []) or [])
                     for q in getattr(area, "subplots", ()))
        # 别的格子也有提示时才多给一条"本区全部清掉"：只有本格有的话，
        # 上面那一条就已经是"全部"了，再来一条是废话。
        if area is not None and n_area > n_tips:
            m.addAction(i18n.tr("sub.clear_tips_all", n=n_area),
                        area.clear_all_tips)
        m.addAction(i18n.tr("sub.clear"), self.clear_curves)
        m.addAction(i18n.tr("sub.copy"), self._copy_self)
        # 复制逻辑的入口（截图脚本直接调方法，所以没露馅）。
        # 3D 页的右键也转发到这里，格子看大图不用先切回 2D。
        m.addAction(i18n.tr("sub.copy_new"), self._copy_to_new_area)
        m.addAction(i18n.tr("sub.export"), self._export_self)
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
            return i18n.tr("x.auto_short")
        if self.x_sel == X_INDEX:
            return i18n.tr("x.index")
        return self.x_sel or i18n.tr("x.auto_short")

    def x_candidates(self) -> list[tuple[str, str]]:
        """横轴候选：(显示名, 选择值)。"""
        out: list[tuple[str, str]] = [(i18n.tr("x.auto_short"), X_AUTO),
                                      (i18n.tr("x.index"), X_INDEX)]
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

    def _group_by_path(self, path: str) -> Group | None:
        """工程里的组引用是绝对路径；重开工程后 Group 对象已重建。"""
        try:
            ap = os.path.abspath(str(path))
        except (TypeError, ValueError):
            return None
        return next((g for g in self._groups
                     if os.path.abspath(g.path) == ap), None)

    def _seed_3d_rows(self) -> list[Curve3DRow]:
        """首次打开 3D：按现有三列给每个数据组播一行。

        同一行里 X/Y/Z 尽量取不同列；组里没有原来的列就退到该组自己的列，
        免得换了一批数据后三轴全空。
        """
        groups = [g for g in self._groups if g.header]
        if not groups:
            return []
        cols = [c for c in self._3d_columns() if c]
        if not cols:
            return []
        old = list(self._3d_cols or ())
        rows: list[Curve3DRow] = []
        for g in groups:
            picked: list[str] = []
            for i in range(3):
                want = old[i] if i < len(old) else ""
                choices = [want] + cols + [n for n in g.header if n]
                hit = next((c for c in choices
                            if c and c not in picked
                            and self._col_index(g, c) is not None), "")
                picked.append(hit)
            rows.append(Curve3DRow(group=os.path.abspath(g.path),
                                   x=picked[0], y=picked[1], z=picked[2]))
        return rows

    def _build_3d_curves_from_rows(self, rows: list[Curve3DRow]) -> list:
        """逐行取数：一行一条折线，显示开关/图例名/颜色都按行来。"""
        # 默认色按组分：同组同色、不同组不同色（和对话框色块同一份算法）
        auto_color = assign_3d_colors(rows)
        out = []
        for r in rows:
            if not r.show:
                continue
            g = self._group_by_path(r.group)
            if g is None:
                continue
            xi, yi, zi = (self._col_index(g, r.x),
                          self._col_index(g, r.y),
                          self._col_index(g, r.z))
            if xi is None or yi is None or zi is None:
                continue
            xv, yv, zv = (self._col_values(g, xi),
                          self._col_values(g, yi),
                          self._col_values(g, zi))
            if xv is None or yv is None or zv is None:
                continue
            # 时刻窗口也要生效：别的子图缩到某段时间时，三维点云只留那段
            mask = self._rows_mask(g, self._fmask.get(g.uid))
            m = np.isfinite(xv) & np.isfinite(yv) & np.isfinite(zv)
            if mask is not None and mask.size == m.size:
                m &= mask
            if int(m.sum()) < 2:
                continue
            tarr = group_time_arr(g)[0][m]
            key = os.path.abspath(g.path)
            col = r.color or auto_color.get(key, _color_for(g.tag or g.short))
            label = r.legend or (g.tag or g.short)
            out.append((label, xv[m], yv[m], zv[m], col, tarr,
                        (r.x, r.y, r.z), str(r.mark or ""),
                        str(r.lstyle or "")))
        return out

    @staticmethod
    def _3d_axis_names(rows: list[Curve3DRow]) -> tuple[str, str, str]:
        """轴名：所有行的三列一致就用真名，否则只能写通用 X/Y/Z。"""
        if not rows:
            return ("X", "Y", "Z")
        first = (rows[0].x, rows[0].y, rows[0].z)
        if all((r.x, r.y, r.z) == first for r in rows):
            return first
        return ("X", "Y", "Z")

    def _3d_x_is_time(self, rows: list[Curve3DRow]) -> bool:
        """3D 的 X 列是不是时间列：是的话刻度画日期，不是就画普通数值。"""
        for r in rows:
            g = self._group_by_path(r.group)
            if g is None:
                continue
            xi = self._col_index(g, r.x)
            if xi is None:
                continue
            return g.x_arr(xi)[1] == "time"
        return False

    def _apply_3d_config(self, rows: list[Curve3DRow],
                         switch: bool = True) -> bool:
        """一次性落地逐行配置；rows 空或列号全失效才算失败。

        switch=False 只备好数据、不切页（也不置 `_in_3d`）：从「更改曲线」
        的 3D 设置面确定时走这条路——配置存下来了，但用户仍停在 2D，
        右键菜单/悬停联动不该以为自己在三维页里。
        """
        rows = [r for r in rows if r.group]
        curves = self._build_3d_curves_from_rows(rows)
        if not curves and not rows:
            return False
        if self.view3d is None:
            self.view3d = Curve3DView(self)
            self.view3d.set_line_width(float(self.pstyle.line_width))
            self._stack.addWidget(self.view3d)
        names = self._3d_axis_names(rows)
        self._3d_rows = rows
        self._3d_cols = names
        self._3d_curves = curves
        # 全部取消勾选：留一张空 3D 页，别把"全关"当成选数据失败
        if curves:
            self.view3d.set_data(names[0], names[1], names[2], curves,
                                 x_is_time=self._3d_x_is_time(rows))
        else:
            self.view3d.clear_data()
        if not switch:
            return True
        self._stack.setCurrentWidget(self.view3d)
        self._in_3d = True
        area = getattr(self, "owner_area", None)
        if area is not None and area.ab_on:
            self._ab3d, self._ab3d_b = area.ab_a, area.ab_b
        # A/B、时间点、鼠标时刻一次下发：三维页一出现就该带着这些标记
        self._sync_3d_marks()
        return True

    @staticmethod
    def _rows_from_dialog(recs: list[dict]) -> list[Curve3DRow]:
        """表格读回的 dict 带 deleted 等控件字段，构造数据类前必须滤掉。"""
        names = {f.name for f in fields(Curve3DRow)}
        return [Curve3DRow(**{k: v for k, v in rec.items() if k in names})
                for rec in recs
                if not rec.get("deleted") and rec.get("group")]

    def _ask_3d(self) -> None:
        """程序化入口：打开「更改曲线」并切到 3D 设置面（模式预选 3D）。

        菜单里已不再单列"3D 曲线"入口——3D 的配置与开关都收进「更改曲线」；
        这个方法留给脚本/旧调用，走的是同一个对话框，行为完全一致。
        """
        if not self._3d_columns():
            return
        self._edit_curves(tab=1)

    def _show_3d(self, x_name: str, y_name: str, z_name: str) -> bool:
        """旧工程的三列格式兼容入口：给每组播一行再走逐行流程。"""
        prev = self._3d_cols
        self._3d_cols = (x_name, y_name, z_name)
        try:
            rows = self._seed_3d_rows()
        finally:
            self._3d_cols = prev
        return self._apply_3d_config(rows)

    def set_ab3d(self, a: float | None, b: float | None) -> None:
        """游标在 3D 里标成点：A 红、B 蓝。"""
        self._ab3d, self._ab3d_b = a, b
        if not self._in_3d or self.view3d is None:
            return
        self._sync_3d_marks()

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
        self._hover3d = float(tval) if np.isfinite(tval) else None
        self._sync_3d_marks()

    def clear_mark(self) -> None:
        if self.view3d is not None and self._in_3d:
            self._hover3d = None
            self.view3d.clear_marks()

    def sync_3d_marks(self) -> None:
        """A/B、时间点变了：把三维页的三组标记一起重算下发。"""
        if self.view3d is not None and self._in_3d:
            self._sync_3d_marks()

    def _sync_3d_marks(self) -> None:
        """按当前 A/B、时间点、鼠标时刻，重算三维页要标的所有点。

        二维那套标记各有各的入口（拖 A/B、加时间点、鼠标移动），三维页只有
        一个出口：谁变了都从这里整份重算，免得某条路径漏更新、页面上留下
        上一个位置的旧点。
        """
        if self.view3d is None:
            return
        a, b = self._ab3d, self._ab3d_b
        pa = (self._3d_marks_at(float(a))
              if a is not None and np.isfinite(a) else [])
        pb = (self._3d_marks_at(float(b))
              if b is not None and np.isfinite(b) else [])
        area = getattr(self, "owner_area", None)
        events = []
        for e in (getattr(area, "event_marks", None) or []):
            # 以时刻为准：x 可能是某一格的横轴取值（在经纬度格上拖过就是经度），
            # 直接拿它当时刻会在三维里挑到毫不相干的一行
            try:
                tv = float(e.get("t") if e.get("t") is not None else e.get("x"))
            except (TypeError, ValueError):
                continue
            if not np.isfinite(tv):
                continue
            pts = self._3d_marks_at(tv)
            if pts:
                events.append((str(e.get("name", "")),
                               str(e.get("color") or EVENT_COLOR), pts))
        t = getattr(self, "_hover3d", None)
        # 游标三项效果全关时，二维那边连圆点都收了；三维页要是还留着这个
        # 移动点，就成了"什么都没开、唯独三维上有个光点跟着鼠标"。
        if t is not None and cursor_effects_on():
            hover = self._3d_marks_at(float(t))
        else:
            hover = []
        self.view3d.set_marks(pa, pb, events, hover)

    def _copy_to_new_area(self) -> None:
        """把本格复制到一个新的 1×1 绘图区，方便放大看。"""
        win = self.window()
        if hasattr(win, "copy_subplot_to_new_area"):
            win.copy_subplot_to_new_area(self)

    def _back_to_2d(self) -> None:
        self._in_3d = False
        self._stack.setCurrentWidget(self.canvas)

    def _back_to_2d_keep_xy(self) -> None:
        """3D 转回二维时，把第一行的 X / Y 列当成二维图的横轴与曲线。"""
        if self._3d_rows:
            x_name, y_name = self._3d_rows[0].x, self._3d_rows[0].y
        elif self._3d_cols:
            x_name, y_name, _z = self._3d_cols
        else:
            x_name = y_name = ""
        if x_name and y_name:
            keys = {s.key for g in self._groups for s in g.series if s.name == y_name}
            if keys:
                self.visible = keys
            self.x_sel = x_name
            self.refresh()
            self.canvas.auto_range()
        self._back_to_2d()

    def _edit_curves(self, tab: int = 0) -> None:
        """打开"更改曲线"：同一个窗口两张设置面，只由模式单选切换。

        这一格画 2D 还是 3D 由对话框底部那两个单选决定（点「应用」才生效）：

        - 选 3D：按 3D 表下发并切到三维页；一条都没配就提示，不动画面。
        - 选 2D：照旧应用 2D 表；本来在三维页的，这时切回二维画布。
        3D 表没被动过且选的是 2D 时不下发——随手打开一次对话框不该凭空
        生成一份 3D 配置。
        """
        dlg = CurveConfigDialog(self, self, tab=tab,
                                rows_3d=self._pick_3d_rows() if tab else None)
        if dlg.exec() != QDialog.Accepted:
            return
        self.apply_curve_config(dlg.result_rows(), dlg.selected_x())
        want_3d = dlg.want_3d()
        picked = self._rows_from_dialog(dlg.d3.result_rows())
        if want_3d and not picked:
            self._notify(i18n.tr("hint.cc.no3d"))
            return
        if picked and (want_3d or dlg.rows_3d_changed()):
            # 选 3D 就一定切过去；选 2D 但动过 3D 表，则只存配置、不切页
            self._apply_3d_config(picked, switch=want_3d)
        # 选了 2D 却正停在三维页（可能刚顺手改了 3D 表）：切回二维画布
        if not want_3d and self._in_3d:
            self._back_to_2d()

    def _pick_3d_rows(self) -> list[Curve3DRow]:
        """开 3D 对话框时的种子：已有逐行配置优先，否则按当前列自动播一份。"""
        return self._3d_rows or self._seed_3d_rows()

    def apply_curve_config(self, y_rows: list[dict],
                           x_sel: str | None = None) -> None:
        """一次性落地"更改曲线"的意图；撤销只记一步。

        两条关键约定：
        - 取消显示 = 从 visible 移到 hidden_keys（还在这张表里，不是删除）；
        - 删除 = visible / hidden_keys / indep / 参考值引用全清掉。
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
            grp, hit = next(((g, s) for g in self._groups for s in g.series
                             if s.key == key), (None, None))
            if grp is not None and hit is not None:
                color = str(row.get("color", hit.color))
                lstyle = str(row.get("lstyle", hit.lstyle))
                mark = str(row.get("mark", hit.mark))
                legend = str(row.get("legend", hit.legend)).strip()
                xsel = row.get("xsel", hit.xsel)
                if (color != hit.color or lstyle != hit.lstyle
                        or mark != hit.mark or xsel != hit.xsel
                        or legend != hit.legend):
                    old_color = hit.color
                    hit.color, hit.lstyle = color, lstyle
                    hit.mark = mark
                    hit.xsel = xsel
                    hit.legend = legend
                    touched_styles.add(key)
                    if color != old_color:
                        # 用户手改的颜色记进组内配色账本，别被后续补色/刷新冲掉
                        cmap = getattr(grp, "color_of", None)
                        if isinstance(cmap, dict):
                            cmap[hit.name.lower()] = color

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
        self._auto_name = i18n.tr("name.subplot", n=index)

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
            return "index", i18n.tr("x.index_label")
        if len(set(labels)) == 1 and len(set(kinds)) == 1:
            return kinds[0], labels[0]
        # 同一格里混了"秒"和"日期"这类不同轴时，量级能差出 6 个数量级，
        # 图会被压平。轴标题上直接写出来，省得人去猜为什么是平的。
        words = {"index": i18n.tr("x.index_label"),
                 "time": i18n.tr("x.kind_time"),
                 "value": i18n.tr("x.kind_value")}
        mixed = "/".join(dict.fromkeys(words.get(k, k) for k in kinds))
        return "value", i18n.tr("x.mixed", kinds=mixed)

    @cvprof.timed('SubPlot.refresh')
    # -- 刷新 ----------------------------------------------------------
    def refresh(self) -> None:
        """按当前可见集合与横轴重建画布内容。"""
        if not self._groups:
            self.canvas.clear_data()
            self.canvas.set_x_axis("index", i18n.tr("x.index_label"))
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
        # 让游标知道这是频谱：单调频率轴要画竖线、按统一 x 取点。
        self.canvas._is_spectrum = any(
            getattr(g, "kind", "") == "spectrum" for g in self._groups)
        axis_changed = (self.canvas._xkind, self.canvas._xlabel) != old_axis
        alive: set[str] = set()
        # 这份数据的统一横轴动过：所有"跟随自动"的曲线必须重切（签名里带上它）
        xgen = {id(g): getattr(g, "x_col", X_AUTO) for g in self._groups}
        multi = len(self._groups) > 1
        feeds: list[tuple] = []
        for g in self._groups:
            tag = (g.tag or g.short) if multi else ""
            mtok = id(self._fmask.get(g.uid))     # 掩码数组对象没换 = 筛选没变
            for s in g.series:
                alive.add(s.key)
                xi = resolve_x(g, self._eff_xsel(s))
                if s.key not in self.visible:
                    self.canvas.hide_curve(s.key)
                    continue
                # 签名里用"掩码数组对象 + 数据数组对象"而不是全局版本号：
                # 只移除别的组/加一条曲线时掩码和数组对象都不变，已有曲线
                # 直接复用，不必把几十万行的每一条重切一遍（勾一条 4 秒的主因之一）
                sig = (xi, s.color, s.lstyle, s.mark, s.name, s.legend, tag,
                       mtok, id(s.y), xgen[id(g)], self.view_mode, self.stack,
                       # 时刻窗口也算"这一笔要重切"的理由：窗口一变，
                       # 行掩码就变，只看筛选版本号会把旧曲线原样留着
                       # （看起来像"别的子图缩放了，这格没跟着筛"）。
                       getattr(self, "_twin", None))
                if self.canvas.has_curve(s.key, sig):
                    self.canvas.show_curve(s.key)
                    continue
                mask = self._rows_mask(g, self._fmask.get(g.uid))
                x, y = g.xy(s.idx, xi, mask)
                feeds.append((s, x, y, g.gap_positions(s.idx, xi, mask), tag, sig))
        for i, (s, x, y, gaps, tag, sig) in enumerate(feeds):
            disp = self._display_y(y, i)
            # 图例名：自定义了的用它，否则用列名（图例与独立轴标题都读 _meta）
            self.canvas.set_curve(s.key, x, y, s.color, s.legend or s.name, tag, sig,
                                  s.lstyle, gaps, disp, mark=s.mark)
        self.canvas.drop_curves(set(self.canvas._curves) - alive)
        # 每条曲线"这一行是什么时刻"：自定义横轴/兄弟子图要靠它打移动点。
        # 只给可见曲线算（alive 含全部曲线，按它算会把没画出来的几十列也整列
        # 过滤拷贝一遍）；数组按约束缓存，约束没变直接复用。
        self.canvas.mark_time_series(
            self._time_arrays_for(set(self.canvas.visible_keys())))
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
            # 新增第一根曲线/换横轴时的自动量程只作用于本格。这里走的是
            # 程序性 setXRange，若照常广播，兄弟子图里手工缩放好的窗口会被
            # 一把拉回全量。用户主动缩放仍由 _on_canvas_range 正常联动。
            area = getattr(self, "owner_area", None)
            old_guard = getattr(area, "_link_guard", False) if area is not None else False
            if area is not None:
                area._link_guard = True
            try:
                # 从空格子里长出来的图：先看一眼同区别的格子已经缩到哪一段，
                # 照他们的横轴窗口对齐（用户报的"新增子图曲线时横轴范围要和
                # 已有子图一致"）。照搬会让图空白时才退回全量自动量程。
                took = self._sibling_x_range(area) if was_empty else None
                if took is not None:
                    self.canvas.getPlotItem().vb.setXRange(took[0], took[1],
                                                           padding=0)
                    self.canvas._arm_yfit()
                else:
                    self.canvas._auto_x()
            finally:
                if area is not None:
                    area._link_guard = old_guard
        if self.canvas._ab_on:
            # 换轴/换筛选后横轴单位变了，竖线标签（时间/序号）要重新格式化
            self.canvas._refresh_ab_marks()
        if self._in_3d and self.view3d is not None:
            # 3D 页也跟着勾选/筛选更新：数据换一批就重画（不动逐行配置）
            cur = self._build_3d_curves_from_rows(self._3d_rows)
            if cur:
                self._3d_curves = cur
                names = self._3d_axis_names(self._3d_rows)
                self.view3d.set_data(*names, cur,
                                     x_is_time=self._3d_x_is_time(self._3d_rows))
                self.set_ab3d(self._ab3d, self._ab3d_b)
        self._sync_events_here()
        self.axes_dirty.emit()      # 刻度位数变了，同列子图要重新取齐

    def _sibling_x_range(self, area) -> tuple[float, float] | None:
        """同区里"已经缩放到某一段"的兄弟格子的横轴窗口；没有就返回 None。

        只在"这一格原本是空图、刚加进第一根曲线"时用。判据三条：横轴同一个
        量（类型+标签一致）、那格真有可见曲线、以及新数据确实落得进那个窗口
        ——最后一条是为了防止照搬一个完全不覆盖新数据的窗口，那样加完曲线
        图上还是一片空白。
        """
        lo = hi = None
        for k, r in getattr(self.canvas, "_xrange", {}).items():
            it = self.canvas._curves.get(k)
            if it is None or not it.isVisible():
                continue
            try:
                a, b = float(r[0]), float(r[1])
            except (TypeError, ValueError, IndexError):
                continue
            if not (np.isfinite(a) and np.isfinite(b)):
                continue
            lo = a if lo is None else min(lo, a)
            hi = b if hi is None else max(hi, b)
        if lo is None or hi is None or not hi > lo:
            return None
        mine = (self.canvas._xkind, self.canvas._xlabel)
        for sp in getattr(area, "subplots", ()):
            if sp is self or not hasattr(sp.canvas, "visible_keys"):
                continue
            if not sp.canvas.visible_keys():
                continue
            if (sp.canvas._xkind, sp.canvas._xlabel) != mine:
                continue
            try:
                (x0, x1), _y = sp.canvas.getPlotItem().vb.viewRange()
                x0, x1 = float(x0), float(x1)
            except (TypeError, ValueError):
                continue
            if not (np.isfinite(x0) and np.isfinite(x1)) or x1 <= x0:
                continue
            if x1 <= lo or x0 >= hi:
                continue          # 窗口和这一格的数据没有交集，别照搬
            return x0, x1
        return None

    def clear_data_tips(self) -> None:
        """一键清掉**本格**全部数据提示（子图右键菜单）。可撤销。"""
        tips = getattr(self.canvas, "_tips", None)
        if not tips:
            return
        win = self.window()
        if hasattr(win, "_record_undo"):
            win._record_undo()
        n = len(tips)
        self.canvas.clear_tips(notify=True)
        if hasattr(win, "_flash"):
            win._flash(i18n.tr("hint.tips.cleared", n=n), 3000)

    def set_time_window(self, win) -> None:
        """设本格的"时刻窗口"（None = 不筛）：只留这段时间里的行。

        横轴是经度/空速这类别的量的格子、以及三维页，没法靠横轴联动跟别的
        子图对齐；用户缩放别的子图时，它们应该看到"同一段时间的数据"，
        所以按时刻筛行（见 PlotArea._push_time_window）。
        """
        old = getattr(self, "_twin", None)
        if win is None:
            if old is None:
                return
            self._twin = None
        else:
            t0, t1 = float(win[0]), float(win[1])
            if not (np.isfinite(t0) and np.isfinite(t1)) or t1 <= t0:
                return
            if (old is not None
                    and abs(old[0] - t0) <= 1e-9 * max(1.0, abs(t0))
                    and abs(old[1] - t1) <= 1e-9 * max(1.0, abs(t1))):
                return
            self._twin = (t0, t1)
        self.refresh()

    def _rows_mask(self, g, mask: np.ndarray | None) -> np.ndarray | None:
        """行掩码 = 筛选规则掩码 ∩ 时刻窗口掩码（没有窗口就原样返回）。

        结果按 (窗口, 时间数组对象, 筛选掩码对象) 缓存：拖动缩放时每帧都会
        进来，不缓存的话每帧都重新造一个 43 万长的布尔数组，下游按对象判
        "数据变没变"的签名也就全失配了。
        """
        win = getattr(self, "_twin", None)
        if not win or mask is not None and mask.size == 0:
            return mask
        tarr = group_time_arr(g)[0]
        if tarr is None or tarr.size == 0:
            return mask
        cache = self._twin_cache
        got = cache.get(g.uid)
        if (got is not None and got[0] == win and got[1] is tarr
                and got[2] is mask):
            return got[3]
        try:
            flt = (tarr >= win[0]) & (tarr <= win[1])
        except (TypeError, ValueError):
            return mask
        if mask is None or mask.size != flt.size:
            res = flt
        else:
            res = mask & flt
        cache[g.uid] = (win, tarr, mask, res)
        return res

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

    def set_auto_yfit(self, on: bool) -> None:
        """纵轴是否跟着横向缩放自动对到可见数据（菜单里的那个开关）。

        关掉后只影响"自动重设"这一件事：用户自己滚轮/框选纵轴照旧有效，
        也不会被手一停的自动对齐冲掉。
        """
        on = bool(on)
        if bool(getattr(self.canvas, "auto_yfit", True)) == on:
            return
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        self.canvas.auto_yfit = on
        if not on:
            self.canvas._yfit_timer.stop()
        else:
            self.canvas._arm_yfit()      # 重新打开：立刻对一次，不用再缩一下
        self.changed.emit()

    def set_no_sync_zoom(self, on: bool) -> None:
        """取消/恢复联动缩放（子图右键「显示方式」里的开关）。

        勾上后这一格退出联动：别的子图缩放时它不跟着缩放；别人缩放后按
        时刻筛行时，它的数据范围也不跟着变——3D 页和非默认 X 轴的 2D 图
        平时靠"时刻窗口"筛行对齐，勾上后就固定在完整数据上（或用户自己
        缩到的那一段），不再被别的格子改掉。勾上时顺手清掉自己身上的时刻
        窗口，回到完整数据：取消同步后还卡在上一段窗口里会让人以为没生效。
        """
        on = bool(on)
        if bool(self.no_sync_zoom) == on:
            return
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        self.no_sync_zoom = on
        if on and getattr(self, "_twin", None) is not None:
            self.set_time_window(None)
        self.changed.emit()

    def _time_arrays_for(self, keys: set[str]) -> dict[str, np.ndarray]:
        """可见曲线的"时间列"数组（和画布里的 _data 逐行对齐）。

        每条曲线按 (横轴列、横轴/时间/数据数组对象、筛选掩码对象、时刻窗口)
        缓存：约束没变就不再整列过滤拷贝（43 万行一次约 20ms，每次刷新都重算
        等于白扫）。缓存键里的对象标识都来自稳定的数组：掩码由 set_filter 复用、
        时刻窗口掩码存在 _twin_cache、数据数组换新（重算派生列/重载）会变。
        """
        out: dict[str, np.ndarray] = {}
        cache = self._tarr_cache
        twin = getattr(self, "_twin", None)
        for g in self._groups:
            tarr = None
            xcol = getattr(g, "x_col", X_AUTO)
            mask = None
            mask_done = False
            for s in g.series:
                if s.key not in keys:
                    continue
                if tarr is None:
                    tarr = group_time_arr(g)[0]
                if not mask_done:
                    mask = self._rows_mask(g, self._fmask.get(g.uid))
                    mask_done = True
                xi = resolve_x(g, self._eff_xsel(s))
                xa, xkind, _ = g.x_arr(xi)
                sig = (xi, xcol, id(xa), id(s.y), id(tarr), id(mask),
                       xkind, twin)
                got = cache.get(s.key)
                if got is not None and got[0] == sig:
                    out[s.key] = got[1]
                    continue
                # 与 g.xy() 完全同一套过滤：y 非有限 / x 非有限 / 被筛选的行
                m = np.isfinite(s.y)
                if xkind != "index":
                    m &= np.isfinite(xa)
                if mask is not None and mask.size == s.y.size:
                    m &= mask
                arr = tarr[m]
                cache[s.key] = (sig, arr)
                out[s.key] = arr
        if len(cache) > len(out):
            # 不再可见的曲线别让缓存长期攥着几十万个 float
            for k in [k for k in cache if k not in out]:
                cache.pop(k, None)
        return out

    def clear_curves(self) -> None:
        self.visible.clear()
        self.hidden_keys.clear()
        # 清空曲线连人工标题一起清掉：留着旧标题会让人以为数据还在
        self.set_titles("", "", "")
        # 3D 页是按列画的，不跟着勾选走；"清空本子图"至少要把它一起清掉，
        # 否则右键点了清空，画面上那根 3D 线还杵着，看着像没生效
        self._3d_curves = []
        self._3d_cols = None
        self._3d_rows = []
        if self.view3d is not None:
            self.view3d.clear_data()
        self.refresh()          # 里面会重算量程
        self._back_to_2d()      # 清空后回到普通 2D 样式（不再停在空的 3D 页）
        self.changed.emit()

    def autoscale(self) -> None:
        self.canvas.auto_range()

    # -- 样式 ----------------------------------------------------------
    def set_style(self, style: PlotStyle) -> None:
        # 样式一模一样就直接返回：撤销/载入播放快照时，每个子图会被
        # "区域样式 + 子图样式"连着下发两次，apply_style 里有几百次
        # setHtml/轴标签重排，白跑一遍就是肉眼可见的卡顿。
        if style == self.pstyle:
            return
        log_before = bool(self.canvas._style.log_y)
        y_before = self.canvas.y_view()
        font_before = (self.pstyle.font_family, self.pstyle.font_size,
                       self.pstyle.font_bold, self.pstyle.font_italic)
        self.pstyle = replace(style)
        self.canvas.apply_style(self.pstyle)
        if self.view3d is not None:
            self.view3d.set_mark_enabled(bool(style.marks))
            self.view3d.set_line_width(float(style.line_width))
            # 3D 页的字是自绘 TextItem，不跟 QSS 走：字号/字体/粗细/斜体变了
            # 必须主动重画，否则要等下次缩放才"顺带"更新（看起来像没生效）。
            if font_before != (self.pstyle.font_family, self.pstyle.font_size,
                               self.pstyle.font_bold, self.pstyle.font_italic):
                self.view3d.refresh_fonts()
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


class _SpinText(QLineEdit):
    """微调框里的数字输入区。

    它只占控件上半（底部内边距是给箭头留的），数字照旧由它自己画、可以双击
    键入；下半个箭头条不属于它，所以鼠标移上去时不会再变成文字光标。
    """


class _TinySpin(_OneStepSpinBox):
    """窄框微调（工具条里的行数/列数）：数字在上，左右箭头在下面一行。

    QSS 给 QSpinBox 画了圆角边框，可 Fusion 的微调按钮仍按方形 bevel 画，
    会越过框边、把右圆角削成直角——所以系统按钮在样式表里压成 0 宽，箭头
    自己画。竖排工具条只有 38px 宽，上下两个三角挤在数字右侧会把数字压成
    一条缝；改成底部一行"◀ ▶"之后，数字有整幅宽度，箭头也更好点。只有
    一位数，点左半减一格、右半加一格，鼠标在箭头条上是普通箭头。
    """

    _ARROW_H = 12       # 底部留给箭头的高度

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setLineEdit(_SpinText(self))
        # 数字区被点中时事件先落到内部输入框，得把它接回来
        self.lineEdit().installEventFilter(self)
        # 底部箭头条不属于输入框，鼠标移上去要保持普通箭头（输入框自己仍是 I 形）
        self.setCursor(Qt.ArrowCursor)

    def _hit_step(self, pos: QPoint) -> int:
        """底部箭头条：左半 −1、右半 +1；其余位置返回 0（交给输入框定位光标）。"""
        if pos.y() < self.height() - self._ARROW_H:
            return 0
        return -1 if pos.x() < self.width() / 2 else 1

    def mousePressEvent(self, ev) -> None:      # noqa: N802
        if ev.button() == Qt.LeftButton:
            step = self._hit_step(ev.position().toPoint())
            if step:
                self.stepBy(step)
                return
        super().mousePressEvent(ev)

    def eventFilter(self, obj, ev) -> bool:     # noqa: N802
        if obj is self.lineEdit() and ev.type() == QEvent.MouseButtonPress:
            if ev.button() == Qt.LeftButton:
                step = self._hit_step(
                    self.mapFromGlobal(ev.globalPosition().toPoint()))
                if step:
                    self.stepBy(step)
                    return True
        return super().eventFilter(obj, ev)

    def paintEvent(self, ev) -> None:           # noqa: N802
        super().paintEvent(ev)
        tok = cvtheme.current_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(tok["FG_MUTED"]))
        w, h = float(self.width()), float(self.height())
        cy = h - self._ARROW_H / 2.0 - 1.0
        lx, rx = w * 0.28, w * 0.72
        p.drawPolygon(QPolygonF([          # ◀ 尖朝左
            QPointF(lx - 3.4, cy), QPointF(lx + 1.8, cy - 3.0),
            QPointF(lx + 1.8, cy + 3.0)]))
        p.drawPolygon(QPolygonF([          # ▶ 尖朝右
            QPointF(rx + 3.4, cy), QPointF(rx - 1.8, cy - 3.0),
            QPointF(rx - 1.8, cy + 3.0)]))


class _VertChip(QAbstractButton):
    """竖排文字的小开关（A-B）。

    工具条整体竖排，横着写 "A-B" 会在一列小图标里显得横插一杠，还比图标宽；
    转 90° 之后宽度只等于一个字高，跟绘图区名字条一个调子。QSS 画不了旋转
    文字，所以底和字都自己画（点亮时用主题强调色），文本仍放在 text() 里。
    """

    _W = 26          # 一条竖签的宽度（与绘图区名字条同宽）
    _H = 30          # "A-B" 三个字符转过来要的长度

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(self._W, self._H)
        self._hover = False

    def sizeHint(self) -> QSize:                  # noqa: N802
        return QSize(self._W, self._H)

    def enterEvent(self, ev) -> None:             # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, ev) -> None:             # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, ev) -> None:             # noqa: N802
        tok = cvtheme.current_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.isChecked():
            bg, fg = QColor(tok["SEL_BG"]), QColor(tok["SEL_FG"])
        elif self._hover:
            bg, fg = QColor(tok["HOVER_BG"]), QColor(tok["FG"])
        else:
            bg, fg = QColor(Qt.transparent), QColor(tok["FG"])
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 5, 5)
        p.setPen(fg)
        font = QFont(self.font())
        font.setPixelSize(12)
        p.setFont(font)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        p.rotate(-90)                      # 自下而上，跟绘图区名字条一致
        p.drawText(QRectF(-self.height() / 2.0, -self.width() / 2.0,
                          float(self.height()), float(self.width())),
                   int(Qt.AlignCenter), self.text())


class _VertCombo(QComboBox):
    """绘图区名字竖排（旋转 90°）的窄下拉。

    名字横排时一条就吃掉 80px 宽，而它在整列里只是个"现在在哪个区"的标识。
    转成竖排后同样的文字只占一条窄边，宽度让给别的按钮。

    绘制不走 QSS：样式表没法旋转文字，所以框、竖排文字、底部小三角都自己画，
    颜色每次从当前主题取（切主题重绘时自然跟上）。
    """

    _W = 26          # 控件宽（一条竖签的宽度）
    _PAD = 4         # 内边距
    _ARROW = 10      # 底部留给 ▾ 的高度
    _MIN_H = 44      # 名字很短时也别缩成一个小方块

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedWidth(self._W)
        self.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        # 弹出列表按内容宽度来：控件本身只有 26px，别把列表也挤成一条
        self.view().setMinimumWidth(180)
        # 名字变了高度就得跟着变（竖排长度＝文本横向宽度）
        self.currentIndexChanged.connect(lambda _i: self.updateGeometry())
        self.model().dataChanged.connect(lambda *_a: self.updateGeometry())

    def sizeHint(self) -> QSize:              # noqa: N802
        need = self.fontMetrics().horizontalAdvance(self.currentText())
        # +2 是给绘制时的取整留的余量：少这 2px，文字会被判成"放不下"
        # 而省略成"绘图…"，明明只差一点点。
        return QSize(self._W, max(self._MIN_H,
                                  need + self._ARROW + 2 * self._PAD + 2))

    def minimumSizeHint(self) -> QSize:       # noqa: N802
        return self.sizeHint()

    def paintEvent(self, ev) -> None:         # noqa: N802
        tok = cvtheme.current_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(tok["BORDER"]), 1.0))
        p.setBrush(QColor(tok["PANEL_BG"]))
        p.drawRoundedRect(r, 6.0, 6.0)

        # 底部 ▾：竖条太窄，箭头横过来放会比下拉框本身还宽
        cx = r.center().x()
        by = r.bottom() - self._PAD - 1.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(tok["FG_MUTED"]))
        p.drawPolygon(QPolygonF([QPointF(cx - 3.5, by - 3.5),
                                 QPointF(cx + 3.5, by - 3.5),
                                 QPointF(cx, by + 0.5)]))

        text = self.currentText()
        # 可用长度按控件高度算，和 sizeHint 用同一套口径；用 r（缩进 0.5）
        # 算会少 1px，正好卡在边界上把好好的名字省略成"绘图…"。
        avail = float(self.height() - self._ARROW - 2 * self._PAD)
        tr = QRectF(1.0, self._PAD, self.width() - 2.0, max(8.0, avail))
        if not text or avail <= 8:
            return
        fm = self.fontMetrics()
        if fm.horizontalAdvance(text) > avail - 1:
            text = fm.elidedText(text, Qt.ElideRight, max(8, int(avail) - 2))
        p.setPen(QColor(tok["FG"]))
        p.setBrush(Qt.NoBrush)
        p.save()
        p.translate(tr.center())
        p.rotate(-90)                         # 自下而上读，和竖排标题一致
        p.drawText(QRectF(-tr.height() / 2, -tr.width() / 2,
                          tr.height(), tr.width()),
                   Qt.AlignCenter, text)
        p.restore()


class _StayOpenMenu(QMenu):
    """点勾选项不下拉收起：游标那几个开关经常要连着调两三项。

    Qt 的菜单默认"点一下就关"，用户报的正是这个：想同时打开竖线和时间块，
    得点开菜单→勾一项→再点开→再勾一项。这里拦下鼠标释放事件，自己把
    勾选项触发掉（QAction.activate 会照常翻转勾选、发 triggered），
    菜单保持打开；点普通项（非勾选）还是照常收起并执行。
    """

    def mouseReleaseEvent(self, ev) -> None:     # noqa: N802
        act = self.activeAction()
        if act is not None and act.isEnabled() and act.isCheckable():
            pos = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
            if self.actionGeometry(act).contains(pos):
                act.trigger()
                ev.accept()
                return
        super().mouseReleaseEvent(ev)


class SharedMarkStore:
    """跨绘图区共享的三样东西：筛选规则、时间点标记、A-B 书签。

    这三样都不绑死数据源（规则只记列名+阈值，作用在哪个文件由各绘图区自己
    的 ``_filter_source_path`` 决定），所以全区一份最省事：在任何一区新建、
    改名、删除，切到别的绘图区立刻就能在对话框和下拉里选到。A-B 的两条线
    和书签是同一件事，书签跟着共享，位置本身仍按区独立。
    """

    __slots__ = ("filter_rules", "events", "bookmarks")

    def __init__(self) -> None:
        self.filter_rules: list = []
        self.events: list = []
        self.bookmarks: list = []


# 子图曲线剪贴板（Ctrl+C / Ctrl+X → 点子图 → Ctrl+V）：只存曲线 key。
# 颜色/线型/标记等外观挂在 Series 上是全局的，粘贴到别的子图自然沿用同一条
# 曲线的外观；跨绘图区共享同一份，方便在不同 tab 之间搬曲线。
_CURVE_CLIP: list[str] = []


class PlotArea(QWidget):
    """一个绘图区（一个 tab）：格状子图布局 + 自己的工具条。"""

    changed = Signal()
    subplot_clicked = Signal(object)   # 点中某一格：带出该格，让工作区树定位到它的数据源
    ab_stats = Signal(object)          # AB 区间统计行（列表），发给主窗口底栏

    # -- 跨绘图区共享：筛选规则 / 时间点标记 / A-B 书签 ---------------------
    # 三项都只是"列表"，读写都不用改；换成指向共享库的属性后，任何一区新建
    # 的东西全区立即可见。每个 PlotArea 默认各有一份（单测/无窗口时照常工作），
    # 主窗口建区时用 use_shared_store() 把它们接到同一份上。
    def use_shared_store(self, store: "SharedMarkStore") -> None:
        if store is not None:
            self._shared = store

    @property
    def filter_rules(self) -> list["FilterRule"]:
        return self._shared.filter_rules

    @filter_rules.setter
    def filter_rules(self, rules) -> None:
        self._shared.filter_rules = list(rules or [])

    @property
    def event_marks(self) -> list[dict]:
        return self._shared.events

    @event_marks.setter
    def event_marks(self, marks) -> None:
        self._shared.events = list(marks or [])

    @property
    def ab_bookmarks(self) -> list[dict]:
        return self._shared.bookmarks

    @ab_bookmarks.setter
    def ab_bookmarks(self, marks) -> None:
        self._shared.bookmarks = list(marks or [])

    def __init__(self, name: str = "", rows: int = DEFAULT_ROWS,
                 cols: int = DEFAULT_COLS,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # 默认名在这里渲染一次，之后就是数据：切语言不改已起的名字
        # （默认参数不能写 tr()——那会在 import 时按当时的语言冻住）。
        self.area_name = name or i18n.tr("name.area", n=1)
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
        # 图例浮层：拖出子图后由绘图区自己画一层（见 _FloatLegend）
        self._float_legend: _FloatLegend | None = None
        self._float_owner = None
        self.default_style = PlotStyle()

        # 数据筛选：**按数据源各存一套规则**（列名跟着各自的文件走）。
        # v56：整区一套跨数据源规则，作用在"筛选依据数据源"上，再转成横轴区间
        # 规则本身、时间点标记、A-B 书签走跨绘图区共享库（见 SharedMarkStore）
        self._shared = SharedMarkStore()
        self._filter_source_path: str = ""
        self._filter_x_sel: str = X_AUTO
        self._filter_ver = 0
        self._masks: dict[str, np.ndarray] = {}   # 最近一次算出的行掩码（按组）

        # AB 区间分析：全区共享一对位置，每格各画一对标记
        self.ab_mode = "off"       # off | two（单线 A 已取消）
        # 标记：全区共享一批时刻点，每格画一条竖线（任意业务节点都可用）
        self.ab_on = False
        self.ab_a, self.ab_b = 0.0, 1.0
        # 均方根误差的参考值：**每条曲线各一套**（key -> ("const", 数值) /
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

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        body = QWidget()
        body.setObjectName("areaBody")
        self.grid = QGridLayout(body)
        self.grid.setContentsMargins(6, 6, 6, 6)
        self.grid.setSpacing(5)
        self.body = body
        outer.addWidget(body, 1)

        # 工具条竖在右侧：横向那一排要吃掉整个绘图区的顶部高度，竖过来
        # 只占右边一条，图和表的纵向空间能多出一行按钮的高度。
        self.header = self._build_header()
        outer.addWidget(self.header)

        self.set_layout(self.rows, self.cols)

    # -- 头部工具条 ----------------------------------------------------
    def _build_header(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("areaHeader")
        # 竖向工具条＝原来那行横向工具条整体转置：一行一个控件，从上到下
        # 依次是"绘图区切换 → 布局 → 分析 → 常用动作"，一路顺排到底，
        # 不再把复制/清空/缩放甩到最下面（中间一段空白反而更难扫）。
        #
        # 收窄的关键是"不带文字"：「调整格数」「游标」「书签」「标记」横排
        # 时只是几个字，竖排后每个都要撑满一列宽度，全换成图标＋悬停说明
        # （弹出的菜单本身照旧，功能一点没少）。绘图区名字则改成竖排窄条。
        h = QVBoxLayout(bar)
        h.setContentsMargins(3, 6, 3, 6)
        h.setSpacing(4)
        bar.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)

        def nav(glyph: str, key: str, w: int, fs: int) -> QToolButton:
            b = QToolButton()
            b.setText(glyph)                 # ‹ › + × 是符号，语言无关
            i18n.set_text(b, key, slot="tooltip")
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(w, 22)
            b.setObjectName("arrowBtn")
            font = QFont(b.font())
            font.setPixelSize(fs)
            b.setFont(font)
            return b

        def icon_menu_btn(kind: str, tip_key: str, menu: QMenu) -> QToolButton:
            """带下拉菜单的图标按钮：竖排时文字太占宽度，改图标。"""
            b = QToolButton()
            b.setIcon(_glyph_icon(kind, 14, FG))
            b.setIconSize(QSize(14, 14))
            b.setProperty("glyphKind", kind)     # 切主题时按新前景色重画
            b.setFixedSize(TOOL_W, 22)
            b.setAutoRaise(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("chipMuted")
            b.setPopupMode(QToolButton.InstantPopup)
            i18n.set_text(b, tip_key, slot="tooltip")
            b.setMenu(menu)
            return b

        # —— 绘图区选择：tab 栏已隐藏，切换/新增/关闭/改名都走这组控件 ——
        # 名字竖排：横排一条就占 80px，竖过来只占一条窄边。点击照旧弹列表，
        # 右键菜单（重命名/新建/关闭）也还挂在它上面。
        self.area_combo = _VertCombo()
        i18n.set_text(self.area_combo, "area.combo_tip", slot="tooltip")
        self.area_combo.setContextMenuPolicy(Qt.CustomContextMenu)

        # 四个导航键各占一行：并排成一格的话，80px 要挤两个箭头，
        # 点起来容易点错；竖排后每个都是整列宽，好按也整齐。
        # 字号给足：‹ › 是"单角引号"字形，本身只有数字的一半高，14px 时缩成
        # 两个小点；20px 之后笔画长度才和 16px 的图标相当，一列里不再显小。
        self.btn_prev_area = nav("‹", "area.prev", TOOL_W, 20)
        self.btn_next_area = nav("›", "area.next", TOOL_W, 20)
        self.btn_add_area = nav("+", "area.add", TOOL_W, 19)
        self.btn_close_area = nav("×", "area.close", TOOL_W, 19)

        def layout_spin(value: int, limit: int, key: str) -> QSpinBox:
            sp = _TinySpin()
            sp.setRange(1, limit)
            sp.setValue(value)
            # 行列数只有 1 位数（1-8）：跟别的按钮一样占满整列 80px 时，数字孤零零
            # 吊在左边、右边空出一大片，看着像还没填。收到"一位数字 + 两个三角"
            # 刚够的宽度居中放，整列顿时轻一截，点按高度仍是 24px。
            sp.setFixedSize(TOOL_W, 32)
            sp.setObjectName("layoutSpin")   # QSS 里单独收紧内边距
            sp.setAlignment(Qt.AlignCenter)
            i18n.set_text(sp, key, slot="tooltip")
            sp.setKeyboardTracking(False)
            sp.setAccelerated(False)
            sp.valueChanged.connect(self._on_layout_spin)
            return sp

        # 行、列各占一行：并排要 100px，竖工具条总共才 80px 宽
        self.spin_rows = layout_spin(self.rows, MAX_ROWS, "area.rows_tip")
        self.spin_cols = layout_spin(self.cols, MAX_COLS, "area.cols_tip")

        # 自定义格数：三种做法都在菜单里，按钮只留一枚田字格图标
        menu = QMenu(bar)
        for _key, _slot in (("area.grid.rows",
                             lambda: self._ask_layout_counts(True)),
                            ("area.grid.cols",
                             lambda: self._ask_layout_counts(False)),
                            ("area.grid.equal",
                             lambda: self.set_layout(self.rows, self.cols))):
            i18n.set_text(menu.addAction("", _slot), _key)
        self.btn_layout = icon_menu_btn("grid", "area.grid_tip", menu)

        # —— 数据分析：筛选 / 频谱 / 游标（小图标按钮，悬停看说明）——
        self.btn_filter = self._icon_btn("filter", "area.filter_tip")
        self.btn_filter.clicked.connect(self._open_filter_dialog)

        self.btn_spec = self._icon_btn("spectrum", "area.spec_tip")
        self.btn_spec.clicked.connect(self._ask_spectrum)

        # 游标显示效果：竖线/读数/时间块开关 + 作用范围（当前/所有子图）。
        # 放在绘图区工具条就近操作——它调的是这一个区的显示，不该藏在主窗口
        # 的视图菜单里。勾选状态来自全局配置，多个绘图区各有一份菜单但共用
        # 同一份设置（主窗口 set_cursor_effect 负责同步所有区的勾选）。
        _cmenu = _StayOpenMenu(bar)
        self._cursor_acts: dict[str, QAction] = {}
        _cfg0 = cursor_cfg()
        for _k, _lk in (("vline", "cursor.vline"),
                        ("readout", "cursor.readout"),
                        ("timeblock", "cursor.timeblock")):
            _act = _cmenu.addAction("")
            i18n.set_text(_act, _lk)
            _act.setCheckable(True)
            _act.setChecked(bool(_cfg0.get(_k, True)))
            _act.triggered.connect(
                lambda _c=False, k=_k, a=_act:
                self._set_cursor_effect(k, a.isChecked()))
            self._cursor_acts[_k] = _act
        _cmenu.addSeparator()
        _cgrp = QActionGroup(self)
        _cgrp.setExclusive(True)
        self._cursor_scope_acts: dict[str, QAction] = {}
        _cur_scope0 = str(_cfg0.get("scope", "all"))
        for _k, _lk in (("all", "cursor.scope.all"), ("sub", "cursor.scope.sub")):
            _act = _cmenu.addAction("")
            i18n.set_text(_act, _lk)
            _act.setCheckable(True)
            _act.setChecked(_k == _cur_scope0)
            _act.triggered.connect(
                lambda _c=False, k=_k: self._set_cursor_effect("scope", k))
            _cgrp.addAction(_act)
            self._cursor_scope_acts[_k] = _act
        # 一键关闭：三项显示效果一起关（不想看游标时不用挨个取消勾选）
        _cmenu.addSeparator()
        _act_off = _cmenu.addAction("")
        i18n.set_text(_act_off, "cursor.off_all")
        _act_off.triggered.connect(lambda _c=False: self._hide_cursor_all())
        self._cursor_off_act = _act_off
        self.btn_cursor = icon_menu_btn("cursor", "area.cursor_tip", _cmenu)

        # 游标只有 A-B 一档（单线 A 已取消）：点一下开启，再点一下关闭。
        # 文字转 90° 竖排后只占一个字高，跟列里其它竖排元素同一个调子。
        self._ab_btns: dict[str, QAbstractButton] = {}
        for key, glyph in (("two", "A-B"),):
            b = _VertChip(glyph)
            i18n.set_text(b, "area.ab_tip", slot="tooltip")
            b.clicked.connect(lambda _c=False, k=key: self._toggle_ab_mode(k))
            self._ab_btns[key] = b

        bm_menu = QMenu(bar)
        i18n.set_text(bm_menu.addAction("", self._save_ab_bookmark),
                      "area.bm.save")
        i18n.set_text(bm_menu.addAction("", self._manage_ab_bookmarks),
                      "area.bm.manage")
        bm_menu.addSeparator()
        bm_menu.aboutToShow.connect(lambda: self._fill_bm_menu(bm_menu))
        self._bm_menu = bm_menu
        self.btn_bm = icon_menu_btn("bookmark", "area.bm_tip", bm_menu)

        # 时间点：添加（当前 A 处）/管理/点名字定位，跨所有子图画竖线
        ev_menu = QMenu(bar)
        i18n.set_text(ev_menu.addAction("", self._add_event_here), "area.ev.add")
        i18n.set_text(ev_menu.addAction("", self._manage_events),
                      "area.ev.manage")
        i18n.set_text(ev_menu.addAction("", self.clear_all_events),
                      "area.ev.clear")
        ev_menu.addSeparator()
        ev_menu.aboutToShow.connect(lambda: self._fill_event_menu(ev_menu))
        self._ev_menu = ev_menu
        self.btn_ev = icon_menu_btn("pin", "area.ev_tip", ev_menu)

        # 常用动作紧跟其后，一路排到底：原来用 addStretch 把它们压在栏底，
        # 中间空出一段，扫视时要跨过空白才找到，反而更慢。
        self.btn_copy = self._icon_btn(
            "copy", "area.copy_tip_svg" if HAVE_SVG else "area.copy_tip")

        self.btn_clear = self._icon_btn("trash", "area.clear_tip")
        self.btn_clear.clicked.connect(self.clear_all_curves)

        self.btn_scale = self._icon_btn("fit", "area.scale_tip")
        self.btn_scale.clicked.connect(self._autoscale_all)

        # —— 竖排顺序 ——
        # 1) 绘图区名字，紧跟它的四个导航键（切到上一区/下一区、新建、关闭）：
        #    这五个是一件事，中间不插别的东西；
        # 2) 带下拉三角的（点开还有一层菜单）：格数、游标、书签、标记；
        # 3) 点一下立即生效的：行列数、A-B、筛选、频谱、复制/清空/缩放。
        # 2、3 分开排是 1.4.10 的要求——两类混着串下来时，眼睛得逐个分辨
        # "这个点了会不会再弹东西"，分组后一眼就能扫到要的那一档。
        def _sep() -> None:
            """两段之间的发丝线：一列 17 个控件串到底，没有界标就分不清
            "到这里换一类了"。只占 1px 高，宽度收在图标内侧。"""
            ln = QFrame()
            ln.setObjectName("toolSep")
            ln.setFixedSize(TOOL_W - 16, 1)
            h.addWidget(ln, 0, Qt.AlignHCenter)

        for _w in (self.area_combo,
                   self.btn_prev_area, self.btn_next_area,
                   self.btn_add_area, self.btn_close_area):
            h.addWidget(_w, 0, Qt.AlignHCenter)
        _sep()
        for _w in (self.btn_layout, self.btn_cursor, self.btn_bm, self.btn_ev):
            h.addWidget(_w, 0, Qt.AlignHCenter)
        _sep()
        for _w in (self.spin_rows, self.spin_cols, *self._ab_btns.values(),
                   self.btn_filter, self.btn_spec,
                   self.btn_copy, self.btn_clear, self.btn_scale):
            h.addWidget(_w, 0, Qt.AlignHCenter)

        # 富余高度全收在末尾：QVBoxLayout 在没有任何可拉伸项时，会把多余
        # 空间平摊到各项之间（22px 的按钮被拉开成 40px 一格）。一个 stretch
        # 把空白一次性揣到底部，按钮之间的间距才是设定的 4px。
        h.addStretch(1)

        return bar

    def _set_cursor_effect(self, key: str, value) -> None:
        """菜单点选：交给主窗口统一生效（写偏好 + 同步所有绘图区的菜单勾选）。"""
        win = self.window()
        if hasattr(win, "set_cursor_effect"):
            win.set_cursor_effect(key, value)
            return
        # 单独使用 PlotArea（无主窗口）时的兜底：只改全局配置并就地应用
        set_cursor_config(**{key: value})
        for sp in list(self.subplots) + list(getattr(self, "_parked", [])):
            canvas = getattr(sp, "canvas", None)
            if canvas is not None and hasattr(canvas, "apply_cursor_config"):
                canvas.apply_cursor_config()

    def _hide_cursor_all(self) -> None:
        """游标菜单的"全部关闭"：竖线/读数/时间块一次性关掉。

        走 set_cursor_effect 的统一通道，所以偏好文件、其它绘图区的菜单勾选
        状态都会一起跟上；顺带把已经画在画面上的十字线和读数收掉。
        """
        for key in ("vline", "readout", "timeblock"):
            self._set_cursor_effect(key, False)
        for sp in list(self.subplots) + list(getattr(self, "_parked", [])):
            canvas = getattr(sp, "canvas", None)
            if canvas is not None:
                canvas._hide_cursor()
                if hasattr(canvas, "show_guide"):
                    canvas.show_guide(None)

    @staticmethod
    def _icon_btn(kind: str, key: str) -> QPushButton:
        """头部/工具条的纯图标按钮：悬停给说明，不占文字宽。"""
        b = QPushButton()
        b.setObjectName("flatBtn")
        b.setProperty("glyphKind", kind)    # 切主题时按新前景色重画图标
        b.setIcon(_glyph_icon(kind, 16, FG))
        b.setIconSize(QSize(16, 16))
        b.setFixedSize(TOOL_W, 22)
        b.setCursor(Qt.PointingHandCursor)
        i18n.set_text(b, key, slot="tooltip")
        return b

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
            # 子图编号一律按"横向"（先行后列）排：第 i 格 = 第 i 行从左到右。
            # 按列序生成时编号是竖着走的，同一张 2×3 图从"等分网格"切到
            # "每列格数"后，第 2 格会从右上跑到左下——整片图表像被重排过。
            cells.sort(key=lambda t: (t[0], t[1]))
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
        # 连接顺序要紧：set_active 先切活动格并重建树，这个再让树滚动定位到新格
        sp.activated.connect(self.subplot_clicked.emit)
        sp.owner_area = self
        sp.changed.connect(self._on_sub_changed)
        sp.x_changed.connect(self._on_x_changed)
        sp.axes_dirty.connect(self._queue_align)
        sp.canvas.hovered.connect(self._on_hover)
        sp.canvas.range_changed.connect(self._on_canvas_range)
        sp.canvas.ab_dragged.connect(self._on_ab_dragged)
        sp.canvas.event_dragged.connect(self._on_event_dragged)
        sp.canvas.event_selected.connect(self._on_event_selected)
        sp.canvas.legend_out.connect(self._on_legend_out)
        sp.canvas.legend_changed.connect(self._on_legend_changed)
        sp.update_groups(self._groups)
        if self.event_marks and hasattr(sp.canvas, "set_events"):
            sp.canvas.set_events(self.event_marks)
        return sp

    # -- 图例浮层 ------------------------------------------------------
    def _on_legend_out(self, canvas) -> None:
        """某个子图的图例被拖出了边界：改由绘图区画（压在别的子图之上）。"""
        sp = next((q for q in self.subplots if q.canvas is canvas), None)
        if sp is None or sp._in_3d:
            return
        leg = canvas.legend_box()
        if leg.isNull():
            return
        if self._float_legend is None:
            self._float_legend = _FloatLegend(self)
        top_left = self.body.mapFromGlobal(canvas.mapToGlobal(leg.topLeft()))
        self._float_owner = canvas
        canvas.set_legend_floating(True)
        self._sync_float_legend()
        self._float_legend.move(top_left)
        self._float_legend._clamp()
        self._float_legend.show()
        self._float_legend.raise_()          # 后加进 body 的子图会盖在它上面

    def _on_legend_changed(self, canvas) -> None:
        """浮起的那份图例内容变了（勾选/改名/换主题）：浮层跟着重画。"""
        if canvas is self._float_owner:
            self._sync_float_legend()

    def _sync_float_legend(self) -> None:
        """浮层内容与样式跟着来源子图走（勾选、改名、换主题都会到这儿）。"""
        canvas = self._float_owner
        if self._float_legend is None or canvas is None:
            return
        st = canvas._style
        self._float_legend.set_rows(canvas.legend_rows(),
                                    max(7, canvas.eff_font_pt()),
                                    st.font_family, st.font_bold, st.font_italic)

    def dock_float_legend(self) -> None:
        """把浮层收回子图：图例回到绘图区左上角，重新跟着那格走。"""
        canvas = self._float_owner
        self._float_owner = None
        if self._float_legend is not None:
            self._float_legend.hide()
        if canvas is not None:
            canvas.set_legend_floating(False)

    def _drop_float_legend_if_orphan(self) -> None:
        """来源那格被删/被收进 _parked 时，浮层跟着收掉，别留一块孤儿。"""
        canvas = self._float_owner
        if canvas is None:
            return
        if all(sp.canvas is not canvas for sp in self.subplots):
            self.dock_float_legend()

    def _plan_keep_positions(self, rows: int, cols: int):
        """等分网格改行列时，尽量让原有子图留在原来的行/列上。

        直接按 i//cols 排的话，2×3 → 2×4 会把第二行的子图整体提到第一行
        （第 4 格从"第二行最左"变成"第一行最右"），看着就是整片跳位。
        这里先按旧坐标保位，落不进新网格的再按旧顺序补空格；返回长度
        rows*cols 的槽位表，None 表示这一格要新开。

        旧布局是"每行/每列格数"时也照样换算：行数（列数）本来就是准确的
        行（列）号，另一边用它在本行（列）里的序号，因此从不规则布局切回
        等分网格时也不会整片跳位。
        """
        old = list(self.cells or [])
        if (not old or len(old) != len(self.subplots)
                or ((rows, cols) == (self.rows, self.cols)
                    and not (self.row_counts or self.col_counts))):
            return None
        plan = [None] * (rows * cols)
        loose: list[SubPlot] = []
        for sp, r, c in self._home_rc(rows, cols):
            if r < rows and c < cols and plan[r * cols + c] is None:
                plan[r * cols + c] = sp
            else:
                loose.append(sp)
        it = iter(loose)
        for k in range(len(plan)):
            if plan[k] is None:
                plan[k] = next(it, None)
        return plan

    def set_layout(self, rows: int, cols: int, confirm: bool = True,
                   keep_positions: bool = True) -> None:
        """等分网格。confirm 保留兼容：现在的多余子图只是收起，不删除。

        keep_positions：加行/加列时让原格子留在原位（新格补在行尾/末尾行）。
        撤销、载入工程时关掉——那些是"照快照重放"，子图状态按索引对应，
        位置必须回到快照里的顺序。
        """
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        rows = max(1, min(MAX_ROWS, int(rows)))
        cols = max(1, min(MAX_COLS, int(cols)))
        # 先把旧坐标换算成新槽位，再清掉自定义布局（换算要靠 cells 判断是否等分）
        self._slot_plan = (self._plan_keep_positions(rows, cols)
                           if keep_positions else None)
        self._slot_reuse = True          # 加行列时空位优先复用收起的旧子图
        self.row_counts = None
        self.col_counts = None
        self.rows, self.cols = rows, cols
        self._apply_layout()

    def _home_rc(self, rows: int | None = None,
                 cols: int | None = None) -> list[tuple[SubPlot, int, int]]:
        """把当前布局里每个子图换算成它在 (行, 列) 上的位置。

        - 等分网格：行、列号本身就是准确的；
        - 每行格数：行号准确，列号用"行内第几个"（超出目标列数的往后挤，
          由调用方当空位处理）——行布局本来就是把行内格子等宽铺满，压成
          序号才不会在缩列时把中间那几格直接丢掉；
        - 每列格数：列号准确，行号同理。

        rows/cols 传 None 表示这个方向不缩放（源布局在该方向本来就是准的）。
        """
        old = list(self.cells or [])
        out: list[tuple[SubPlot, int, int]] = []
        if self.row_counts:
            seen: dict[int, int] = {}
            for sp, (r, _c, _rs, _cs) in zip(self.subplots, old):
                k = seen.get(r, 0)
                seen[r] = k + 1
                c = k if cols is None else min(k, cols - 1)
                out.append((sp, r, c))
        elif self.col_counts:
            seen = {}
            for sp, (_r, c, _rs, _cs) in zip(self.subplots, old):
                k = seen.get(c, 0)
                seen[c] = k + 1
                r = k if rows is None else min(k, rows - 1)
                out.append((sp, r, c))
        else:
            out = list(zip(self.subplots, (cell[0] for cell in old),
                           (cell[1] for cell in old)))
        return out

    def _plan_keep_axis(self, vals: list[int], axis: str):
        """按"行内/列内保留"重排子图，返回槽位表（None = 这一格要新建）。

        3×3 改成每行 [2,3,3] → 第 1 行留原来的 1、2（3 号收起），第 2 行仍是
        4、5、6，第 3 行 7、8、9；改成每列 [1,3,3] 则是第 1 列只留 1 号，另两列
        不动。跟"按全局顺序重新发牌"是两回事：后者会整片上移/左移。

        两个方向除"按行还是按列分组"之外完全对称，所以共用这一份。
        """
        old = list(self.cells or [])
        if not old or len(old) != len(self.subplots):
            return None
        if axis == "row":
            # rows 给目标行数：源是"每列格数"时把列内序号换算成行号
            pairs = self._home_rc(rows=len(vals))
            home_rank, order_by = "_row_rank", "_col_frac"
        else:
            pairs = self._home_rc(cols=len(vals))
            home_rank, order_by = "_col_rank", "_row_frac"
        groups: dict[int, list[SubPlot]] = {}
        for sp, r, c in pairs:
            groups.setdefault(r if axis == "row" else c, []).append(sp)
        L = 1
        for n in vals:
            L = self._lcm(L, n)
        slots: dict[tuple[int, int], object] = {}
        for g, n in enumerate(vals):
            span = L // n
            members = list(groups.get(g, []))
            if len(members) < n:
                # 这一行（列）上次被折叠过：把原来属于它的图从 parked 里认领回来，
                # 按另一个方向的位置插到正确次序上——直接追加会一律排到末尾，
                # 上下（左右）顺序就跟收起前不一样了。
                extra = [sp for sp in self._parked
                         if getattr(sp, home_rank, None) == g and sp not in members]
                if extra:
                    members = sorted(members + extra,
                                     key=lambda sp: getattr(sp, order_by, 99.0))
            for k in range(n):
                slot = (g, k * span) if axis == "row" else (k * span, g)
                slots[slot] = members[k] if k < len(members) else None
        return [slots[p] for p in sorted(slots)]

    def _set_counts(self, counts: list[int], axis: str) -> None:
        """每行（列）格数的公共实现：行内等宽、列内等高，内层按位置保留。"""
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        hi, cap = (MAX_COLS, MAX_ROWS) if axis == "row" else (MAX_ROWS, MAX_COLS)
        vals = [max(1, min(hi, int(c))) for c in counts if int(c) > 0][:cap]
        if not vals:
            return
        self._slot_plan = self._plan_keep_axis(vals, axis)   # 要在改格数之前算
        self._slot_reuse = False      # 缺的格只新建，不去别的行（列）借图
        if axis == "row":
            self.row_counts, self.col_counts = vals, None
            self.rows, self.cols = len(vals), max(vals)
        else:
            self.row_counts, self.col_counts = None, vals
            self.rows, self.cols = max(vals), len(vals)
        self._apply_layout()

    def set_row_counts(self, counts: list[int]) -> None:
        """自定义每行的格数，如 [2, 3, 1]；行内等宽，行内从左到右保留原子图。

        某一行设成 2 格，就只留这一行原来最左边的两个，行内其余收起，
        别的行一律不动（与"每列格数"对称）。
        """
        self._set_counts(counts, "row")

    def set_col_counts(self, counts: list[int]) -> None:
        """自定义每列的格数，如 [1, 3]；列内等高，列内从上到下保留原子图。"""
        self._set_counts(counts, "col")

    def _park(self, sp: SubPlot) -> None:
        """把子图从网格上摘下来收进后台：不销毁，记下视窗，下次放宽时原样放回。"""
        self.grid.removeWidget(sp)
        sp._parked_view = self._view_of(sp)
        sp.hide()

    def _apply_layout(self) -> None:
        # 新布局的轴宽需求可能整体不同，清掉对齐震荡检测的历史。
        self._align_need_hist = []
        cells, grows, gcols = self._layout_cells()
        n = len(cells)
        restored: list[SubPlot] = []
        plan = getattr(self, "_slot_plan", None)
        self._slot_plan = None
        # 空位能不能拿 parked 里的旧对象来填：等分网格加行列要复用（收起不删），
        # 每列格数不能（否则改一列会去别的列"借"图，看着像整片换位）。
        reuse = getattr(self, "_slot_reuse", True)
        self._slot_reuse = None

        if plan is not None and len(plan) == n:
            # 槽位重排：plan[k] 是第 k 格（行主序）该放的子图，None 表示这一格
            # 没有图（加列/加行），按 reuse 决定复用收起的还是新建。
            keep = {id(sp) for sp in plan if sp is not None}
            from_park = {id(sp) for sp in self._parked}
            spare: list[SubPlot] = [sp for sp in self.subplots if id(sp) not in keep]
            spare += [sp for sp in self._parked if id(sp) not in keep]
            self._parked = []
            order: list[SubPlot] = []
            for sp in plan:
                if sp is None:
                    if reuse and spare:
                        sp = spare.pop(0)
                        if id(sp) in from_park:   # 只有从收起里取回的才需要恢复视窗
                            restored.append(sp)
                    else:
                        sp = self._new_subplot()
                elif id(sp) in from_park:      # 从收起里放回本列：恢复原视窗
                    restored.append(sp)
                order.append(sp)
            for sp in spare:            # 放不下的收起，不销毁
                self._park(sp)
            self._parked = spare
            self.subplots = order
            for sp in order:
                sp.show()
        # 少了：收起而不是删掉，恢复布局时原样放回
        elif len(self.subplots) > n:
            extras = self.subplots[n:]
            for sp in extras:
                self._park(sp)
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
        # 记住每格落在第几行/第几列：折叠某一行（列）后想再放宽时，靠它把
        # 原来的图放回来
        seen_row: dict[int, int] = {}
        seen_col: dict[int, int] = {}
        for sp, (_r, _c, _rs, _cs) in zip(self.subplots, cells):
            sp._row_frac = (_r + _rs / 2) / max(1, grows)
            sp._col_frac = (_c + _cs / 2) / max(1, gcols)
            sp._col_rank = seen_row.get(_r, 0)
            seen_row[_r] = sp._col_rank + 1
            sp._row_rank = seen_col.get(_c, 0)
            seen_col[_c] = sp._row_rank + 1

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
        # 行列数变了但 body 总尺寸可能没变（2×2→3×3），resizeEvent 不会来，
        # 这里显式下发一次全区统一线宽，保证时间点竖线在各格一样粗。
        self._uniform_vline_lw_and_apply()
        # 重排后新格子会盖在浮层上面（后加的子 widget 天然在上），抬回来；
        # 来源那格被收起/删掉的话，浮层就没有主人了
        self._drop_float_legend_if_orphan()
        if self._float_legend is not None and self._float_legend.isVisible():
            self._float_legend.raise_()
        # 布局重排不改变"哪些曲线可见/勾选"，工作区树没必要整棵重建。
        # 调栏数时那次重建是肉眼可见卡顿的一大来源，这里临时挡一下。
        _win = self.window()
        _old_skip = getattr(_win, "_skip_tree_rebuild", 0)
        setattr(_win, "_skip_tree_rebuild", _old_skip + 1)
        try:
            self.changed.emit()
        finally:
            setattr(_win, "_skip_tree_rebuild", _old_skip)

    def swap_subplots(self, a: "SubPlot", b: "SubPlot") -> bool:
        """交换两格的位置（数据、横轴、样式、3D 状态全跟着走）。

        只把这两个 widget 在网格里对调，不整片重排：走 `_apply_layout()`
        等于把所有子图摘下来再放回去，每格都要 resize → 重算刻度 → 重绘，
        拖拽落下时那一下就是肉眼可见的卡。格子坐标没变，所以 cells、
        行列表头、A/B、筛选都不用重算。
        """
        if a is b or a not in self.subplots or b not in self.subplots:
            return False
        i, j = self.subplots.index(a), self.subplots.index(b)
        cells = self.cells or []
        if len(cells) <= max(i, j):
            self.subplots[i], self.subplots[j] = self.subplots[j], self.subplots[i]
            self._apply_layout()
            self.set_active(a)
            return True
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        self.subplots[i], self.subplots[j] = self.subplots[j], self.subplots[i]
        ra, ca, rsa, csa = cells[i]        # a 的新格子 = b 原来的格子
        rb, cb, rsb, csb = cells[j]
        self.grid.removeWidget(a)
        self.grid.removeWidget(b)
        self.grid.addWidget(a, rb, cb, rsb, csb)
        self.grid.addWidget(b, ra, ca, rsa, csa)
        a.set_auto_name(j + 1)
        b.set_auto_name(i + 1)
        # 换位置不影响"哪个文件里勾了哪些曲线"，树不必重建
        _old_skip = getattr(_w, "_skip_tree_rebuild", 0)
        try:
            setattr(_w, "_skip_tree_rebuild", _old_skip + 1)
            self.set_active(a)
        finally:
            setattr(_w, "_skip_tree_rebuild", _old_skip)
        self.sync_link_now()
        self._queue_align()
        return True

    def _ask_layout_counts(self, by_row: bool) -> None:
        cur = self.row_counts if by_row else self.col_counts
        if cur:
            default = ",".join(str(v) for v in cur)
        else:
            default = ",".join(["1"] * (self.rows if by_row else self.cols))
        what_key = ("dlg.layout.prompt_row" if by_row
                    else "dlg.layout.prompt_col")
        text, ok = QInputDialog.getText(
            self, i18n.tr("dlg.layout.title"),
            i18n.tr(what_key), text=default)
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
        """整片绘图区的子图共用一条左边距，纵轴落在同一条竖线上。

        历史上 2×2 以上时 need 会在两个值间来回（改宽度→刻度位数变→need 又变），
        反复 setWidth 触发 resize、再排一次，是调布局卡顿的放大器。这里检测
        来回跳动并锁定到较大值，打破震荡。
        """
        if not self.subplots or self._align_busy:
            return
        self._align_busy = True
        try:
            need = max([sp.canvas.left_axis_need() for sp in self.subplots] + [0])
            if need <= 0:
                return
            need = max(26, min(200, need))
            hist = getattr(self, "_align_need_hist", [])
            hist = (hist + [need])[-3:]
            self._align_need_hist = hist
            if (len(hist) == 3 and hist[0] == hist[2] and hist[1] != hist[2]):
                need = max(hist)              # 检测到 A→B→A 震荡，锁到较大值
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

    def _uniform_vline_lw(self) -> float:
        """全区统一的标记线宽：按绘图区 body 尺寸算一次，所有格子共用。

        以前每个画布各按自身短边算，3×3 下各格尺寸不同 → 时间点竖线粗细不一。
        公式与 PlotCanvas._rel_lw 保持一致，只是输入换成区级尺寸。
        """
        d = max(120.0, float(min(self.body.width(), self.body.height())))
        return max(1.0, min(2.6, 1.5 * (d / 500.0) ** 0.34))

    def _uniform_vline_lw_and_apply(self) -> None:
        """算一次全区统一线宽并下发到每个画布（含收起的格子）。"""
        lw = self._uniform_vline_lw()
        all_sp = list(self.subplots) + list(getattr(self, "_parked", []))
        for sp in all_sp:
            canvas = getattr(sp, "canvas", None)
            if canvas is None:
                continue
            canvas._shared_vline_lw = lw
            if hasattr(canvas, "_refresh_vline_pens"):
                canvas._refresh_vline_pens()
        # 3D 页没有这些竖线图元，无需处理。

    def _refresh_vlines_after_resize(self) -> None:
        self._vline_lw_pending = False
        try:
            self._uniform_vline_lw_and_apply()
        except RuntimeError:
            # 同上：延迟回调到达时绘图区可能已经析构
            pass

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
        # 勾了「取消同步缩放」的格子退出了联动：它缩放不带着别人动，别人缩放
        # 也不动它（_link_targets / _push_time_window 里同样跳过它）。
        src_sp = next((sp for sp in self.subplots if sp.canvas is canvas), None)
        if src_sp is not None and getattr(src_sp, "no_sync_zoom", False):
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
            if getattr(sp, "no_sync_zoom", False):
                continue        # 取消了同步缩放：别人缩放不动它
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
            targets = self._link_targets(self._link_src)
            for sp in targets:
                vb = sp.canvas.getPlotItem().vb
                vb.setXRange(lo, hi, padding=0)
                # 被联动的格子也在"动"，一样走快速路径，否则它们仍按抗锯齿
                # 一帧一帧地画，联动反而比单格更卡。
                if self._link_user:
                    sp.canvas._mark_busy()
                    # 横轴一起缩放了，纵轴也得按新窗口重新取范围：
                    # 否则兄弟子图里峰值的尖顶会跑出画面（只剩一段平线）
                    sp.canvas._arm_yfit()
            self._push_time_window(self._link_src, targets)
        finally:
            self._link_guard = False

    def _time_window_from(self, canvas) -> tuple[float, float] | None:
        """某格当前视野对应的**时刻**窗口；换算不出来返回 None。

        横轴本身就是时间，视野就是时刻；横轴是经度/空速这类自定义列时，
        按行反查两端对应的时刻（TIME-5 那套 time_at_x）。
        """
        try:
            (x0, x1), _y = canvas.getPlotItem().vb.viewRange()
            x0, x1 = float(x0), float(x1)
        except (AttributeError, TypeError, ValueError):
            return None
        if not (np.isfinite(x0) and np.isfinite(x1)) or x1 <= x0:
            return None
        if getattr(canvas, "_ab_is_time_axis", lambda: False)():
            return x0, x1
        time_at_x = getattr(canvas, "time_at_x", None)
        if time_at_x is None:
            return None
        try:
            t0, t1 = time_at_x(x0), time_at_x(x1)
        except (TypeError, ValueError):
            return None
        if t0 is None or t1 is None:
            return None
        t0, t1 = float(t0), float(t1)
        if not (np.isfinite(t0) and np.isfinite(t1)) or t0 == t1:
            return None
        return (t0, t1) if t0 < t1 else (t1, t0)

    def _push_time_window(self, src, targets) -> None:
        """把源视野的时刻窗口发给"没法靠横轴对齐"的格子和三维页。

        横轴同一个量的子图靠 setXRange 就对齐了（看到的是同一段数据）；
        横轴是别的量（经度/空速…）的二维图和三维页没法这么对齐——它们的
        横轴不是时间。这里按时刻把行筛掉，效果是"同一段时间，换个坐标看"。
        """
        win = self._time_window_from(src)
        linked = {id(sp.canvas) for sp in targets}
        for sp in list(self.subplots) + list(getattr(self, "_parked", [])):
            if getattr(sp, "no_sync_zoom", False):
                # 取消了同步缩放：数据范围由它自己定，不跟着别人的窗口筛行
                continue
            if sp.canvas is src:
                # 源自己就是"那个视野"，再按时刻筛一遍等于自己减自己：
                # 时间轴格子会被筛成一段（甚至筛空、曲线被藏起来）。
                sp.set_time_window(None)
            elif getattr(sp, "_in_3d", False) or id(sp.canvas) not in linked:
                sp.set_time_window(win)
            else:
                sp.set_time_window(None)

    def sync_link_now(self) -> None:
        """按当前活动子图对齐其余子图（新开格子、切区时调用）。"""
        src = self.active
        # 活动格勾了「取消同步缩放」就不拿它当源，改从还参与联动的格子里挑
        if src is not None and getattr(src, "no_sync_zoom", False):
            src = None
        if src is None or not src.canvas.visible_keys():
            src = next((sp for sp in self.subplots
                        if sp.canvas.visible_keys()
                        and not getattr(sp, "no_sync_zoom", False)), None)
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
        """切主题：本区每个子图逐个重刷，工具条图标也按新前景色重画。

        收起（parked）的格子也要刷——否则恢复布局时露出旧主题的底色。
        """
        for sp in self.subplots:
            sp.refresh_theme()
        for sp in getattr(self, "_parked", []):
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
        """当前子图数据源的列名（筛选/参考值对话框的候选）。"""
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

    @staticmethod
    def _alignable_x(xs: np.ndarray, kind: str) -> bool:
        """这条横轴能否用于**跨数据源**对齐。

        只看源数据自身的性质：时间轴直接可信；数值轴要求单调且粒度足够细
        （至少 8 个不同取值，且不少于行数的 20%）。SysTime 这种相对秒能满足，
        标志位/状态字只有 0/16/32/64 四个取值——拿它的数值区间去套别的文件
        只会把无关行拉进来（实测 32 段与 64 段在标志列上同值，9085 行被误纳入）。
        行号没有跨源含义，直接否。
        """
        if kind == "time":
            return True
        if kind != "value":
            return False
        fin = np.asarray(xs, dtype=float)
        fin = fin[np.isfinite(fin)]
        if fin.size < 3:
            return False
        d = np.diff(fin)
        if not (bool(np.all(d >= 0)) or bool(np.all(d <= 0))):
            return False
        uniq = int(np.count_nonzero(d != 0)) + 1
        return uniq >= max(8, int(0.2 * fin.size))

    def _compute_filter_masks(self) -> dict[str, np.ndarray]:
        """计算行掩码；内容没变的组复用上一轮的数组对象。

        子图的曲线签名按"掩码数组对象是否换了"判断筛选有没有动：移除/新增
        一组时，其余组的掩码通常内容原样不变，复用旧数组就不必把每个子图里
        几十万行的曲线全部重切（原来移除一组数据要卡 1~2 秒的主因之一）。
        """
        prev = getattr(self, "_masks", None) or {}
        raw = self._compute_filter_masks_raw()
        out: dict[str, np.ndarray] = {}
        for uid, m in raw.items():
            old = prev.get(uid)
            if (old is not None and old is not m and old.shape == m.shape
                    and old.dtype == m.dtype and np.array_equal(old, m)):
                out[uid] = old
            else:
                out[uid] = m
        self._masks = out
        return out

    def _compute_filter_masks_raw(self) -> dict[str, np.ndarray]:
        """整区筛选：依据源按规则算精确行掩码，其它源按横轴区间对齐。

        依据源自己**不**走区间——横轴若是标志位/常量列，区间会退化（32 段内该
        列恒为 0 → [0,0]），把 64 段里同值的行整段拉进来。其它源没有行级对应
        关系，只有横轴足够细且单调（见 _alignable_x）时才按区间对齐，否则跳过
        （全 True，不参与筛选）。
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
            if not bool(getattr(r, "on", True)):
                continue                  # 停用的条件留在表里，但不参与计算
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
        # 3) 依据源自己用**精确行掩码**，不绕区间。
        # 区间法只对"按时间对齐别的文件"有意义；套回源数据会出事：横轴若不是
        # 单调时间，而是标志位/状态字这类粗粒度列，32 段内该列恒为 0 时区间就
        # 退化成 [0,0]，于是 64 段里同样为 0 的行被整段拉进来（实测 12122 行的
        # 数据里，FlightPhase==32 只有 197 行，却因区间退化带入了 9085 行 ==64）。
        # 其它数据源没有行级对应关系，只能按横轴对齐——而且只有这条轴足够细、
        # 可当"时间/位置"用时才对齐，否则宁可不筛。
        axis_ok = self._alignable_x(xs, kind)
        for g in self._groups:
            if g.uid == src.uid:
                masks[g.uid] = hit.copy()
                continue
            if not axis_ok:
                continue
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

    def _push_filter(self, masks: dict[str, np.ndarray] | None = None,
                     refresh: bool = True) -> None:
        """把行掩码下发到每格。``refresh=False`` 用于"紧接着反正要重放快照"
        的场合（撤销/载入）：那次 refresh 会按新掩码切一遍，这里再刷就是白刷。"""
        masks = masks if masks is not None else self._compute_filter_masks()
        for sp in self.subplots:
            sp.set_filter(masks, self._filter_ver)
            if refresh:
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
            self._notify(i18n.tr("hint.filter.none"))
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
        live = [r for r in rules if bool(getattr(r, "on", True))]
        if src is not None and live:
            kept = int(masks.get(src.uid, np.array([], dtype=bool)).sum())
            self._notify(i18n.tr("hint.filter.applied", src=src.tag,
                                 n=len(live), kept=kept, rows=src.rows))
        elif src is not None:
            self._notify(i18n.tr("hint.filter.cleared"))
        self.changed.emit()

    def on_active_source_changed(self) -> None:
        """换活动子图/数据源：筛选是整区一套，不跟着换，只刷新按钮和 AB。"""
        self._sync_filter_btn()
        self._ab_update()

    def _sync_filter_btn(self) -> None:
        src = next((g for g in self._groups
                    if os.path.abspath(g.path) == self._filter_source_path), None)
        live = [r for r in self.filter_rules if bool(getattr(r, "on", True))]
        n = len(live)
        tip = i18n.tr("hint.filter.tip")
        if n:
            tip = (i18n.tr("hint.filter.set", n=n) + "\n" + tip
                   + "\n" + i18n.tr("hint.filter.source",
                                    src=src.tag if src is not None else "—")
                   + "\n" + i18n.tr("hint.filter.x",
                                    x=self._filter_x_sel
                                    or i18n.tr("hint.filter.auto_time"))
                   + "\n" + i18n.tr("hint.filter.conds") + "\n"
                   + "\n".join("· " + r.describe() for r in live))
        self.btn_filter.setToolTip(tip)

    def retranslate_dynamic(self) -> None:
        """重算"按当前状态拼出来"的提示文本（内容随状态变，不是固定 key）。

        静态文案走 set_text 绑定；这类拼装文本由 MainWindow 在切语言时调一次，
        否则会停留在切换前的语言（筛选条件列表是典型）。
        """
        self._sync_filter_btn()

    # -- AB 区间分析 ----------------------------------------------------
    def set_ab_mode(self, mode: str) -> None:
        """切换游标：off 无 / two 双线 A-B。

        单线 A 已取消；旧工程里存的 "one" 按 A-B 打开（A/B 位置原样保留）。
        """
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        mode = "two" if mode in ("one", "two") else "off"
        # 频谱区不允许开 A-B（横轴是频率）；关掉仍允许。
        if mode != "off" and self.is_spectrum_area():
            return
        if mode == self.ab_mode:
            return
        was = self.ab_mode
        self.ab_mode = mode
        self.ab_on = mode != "off"
        self._sync_ab_button()
        self._sync_analysis_buttons()   # 频谱按钮随 A-B 开关置灰/放行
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
            self._notify(i18n.tr("hint.ab.on"))
        else:
            for sp in self.subplots:
                sp.canvas.hide_ab()
                sp.set_ab3d(None, None)
            self.ab_stats.emit(None)
            self._notify(i18n.tr("hint.ab.off"))

    def set_ab_enabled(self, on: bool) -> None:
        """兼容旧调用：开=双线模式，关=无游标。"""
        self.set_ab_mode("two" if on else "off")

    # -- 时间点标记 -----------------------------------------------------
    def _sync_events_all(self) -> None:
        """把全区时间点竖线下发到每一格（2D 画布）。

        用于增/删/改名/改色/工程加载等需要重建 item 的场合。
        拖动定位走 _sync_event_pos（只 setPos，不重建），否则 grab 会断。
        """
        self._fill_event_times()
        for sp in self.subplots:
            if hasattr(sp.canvas, "set_events"):
                sp.canvas._event_sync = True
                try:
                    sp.canvas.set_events(self.event_marks)
                    # 保留选中态：重建后选中索引仍有效
                    sp.canvas._selected_event = getattr(sp.canvas, "_selected_event", None)
                finally:
                    sp.canvas._event_sync = False
            # 3D 页没有竖线，但有对应点：增删/改名/换色都要跟着重画
            if hasattr(sp, "sync_3d_marks"):
                sp.sync_3d_marks()

    def _sync_event_pos(self, index: int, x: float,
                        t: float | None = None) -> None:
        """拖动中只把某条时间点竖线的位置广播到各格，不重建 item。"""
        for sp in self.subplots:
            canvas = sp.canvas
            if hasattr(canvas, "_move_event_line"):
                canvas._move_event_line(index, x, t)
            if hasattr(sp, "move_event_3d"):
                # 3D 子图没有竖线，但时间点对应的三维点要跟着走
                try:
                    sp.move_event_3d(index, x)
                except Exception as exc:     # noqa: BLE001
                    # 拖动中每帧都会走到这里；warn_failed 按异常去重，
                    # 一次故障只记一条，不会把日志刷满。
                    cvlog.warn_failed("sync 3D mark while dragging event", exc)
            elif hasattr(sp, "sync_3d_marks"):
                sp.sync_3d_marks()

    def _on_event_dragged(self, canvas, index: int, x: float) -> None:
        """某一格的时间点竖线被拖动：更新数据并广播位置给所有格。"""
        if not (0 <= index < len(self.event_marks)) or not np.isfinite(x):
            return
        x = float(self._snap_event_x(x))
        self.event_marks[index]["x"] = x
        # 手动拖过就不再"按条件定位"，否则管理表还显示旧条件、下次重算又跳回去
        self.event_marks[index].pop("cond", None)
        # 拖到新的横轴位置后，时刻也要跟着重算：自定义横轴下它就是读数
        # 对齐整行的唯一依据，不更新的话拖完读数还停在拖之前那一行。
        t = canvas.time_at_x(x) if hasattr(canvas, "time_at_x") else None
        if t is None:
            t = self._event_time_at(x)
        if t is not None and np.isfinite(t):
            self.event_marks[index]["t"] = float(t)
        self._sync_event_pos(index, x, t)
        self.changed.emit()

    def _on_event_selected(self, canvas, index: int) -> None:
        """点中某格的时间点竖线：把选中索引同步到所有格（供方向键微调）。"""
        for sp in self.subplots:
            if hasattr(sp.canvas, "_selected_event"):
                sp.canvas._selected_event = index

    def _event_snap_candidates(self) -> np.ndarray:
        """时间点吸附候选：时间/序号轴用时间列，自定义横轴用横轴取值。

        `_ab_snap_candidates` 给 A/B 用的是"时间"（A/B 本身就是时刻），而
        时间点的 x 是当前横轴的取值；自定义横轴下两者单位不同，拿时间去
        吸附会把竖线甩到画外。
        """
        sp = self.active if self.active in self.subplots else next(
            (q for q in self.subplots if q.canvas.visible_keys()), None)
        if sp is None or not sp.canvas.visible_keys():
            return np.empty(0)
        if sp.canvas._ab_is_time_axis():
            return self._ab_snap_candidates()
        vals = []
        for k in sorted(sp.canvas.visible_keys()):
            pair = sp.canvas._data.get(k)
            if pair is None or pair[0].size == 0:
                continue
            a = np.asarray(pair[0], dtype=float)
            a = a[np.isfinite(a)]
            if a.size:
                vals.append(a)
        if not vals:
            return np.empty(0)
        return np.unique(np.concatenate(vals))

    def _snap_event_x(self, x: float) -> float:
        """拖动/微调时吸附到最近的数据点，没有候选就保留原值。"""
        xs = self._event_snap_candidates()
        if xs.size == 0:
            return float(x)
        return float(xs[_nearest_index(xs, x, sorted_ok=True)])

    def move_event_key(self, direction: int, index: int) -> bool:
        """左右方向键：把时间点移到相邻真实数据点。返回是否移动成功。"""
        if self.is_spectrum_area():
            return False
        if not (0 <= index < len(self.event_marks)):
            return False
        xs = self._event_snap_candidates()
        if xs.size == 0:
            return False
        cur = float(self.event_marks[index].get("x", 0.0))
        i = _nearest_index(xs, cur, sorted_ok=True)
        ni = max(0, min(xs.size - 1, i + (1 if direction > 0 else -1)))
        if ni == i:
            return False
        self.event_marks[index]["x"] = float(xs[ni])
        self.event_marks[index].pop("cond", None)
        t = self._event_time_at(float(xs[ni]))
        if t is not None:
            self.event_marks[index]["t"] = t
        self._sync_events_all()
        self.changed.emit()
        return True

    def add_event(self, name: str, x: float, color: str = "",
                  readings: bool = True, simple: bool = False,
                  t: float | None = None, cond: dict | None = None) -> None:
        """加一个时间点。名字可以留空（竖线旁就不写名字）。

        `readings` 控制是否在竖线旁列各曲线读数；`simple` 控制是否不画竖线、
        顶部名字块与轴下时刻块，只在交点旁留一个读数框。

        `t` 是这条竖线对应的时刻（时间列值）。自定义横轴下同一个 x 会对应
        好几行，只有时刻能把读数对回用户选中的那一行；没有（手输 x、旧工程）
        就按 x 取最近点。

        `cond` 是定位用的逻辑条件（列/运算符/阈值），存下来给标记管理表显示；
        手动定位的标记没有这个字段。
        """
        if self.is_spectrum_area():     # 频谱横轴是频率，没有时间点
            return
        name = (name or "").strip()
        try:
            x = float(x)
        except (TypeError, ValueError):
            return
        if not np.isfinite(x):
            return
        try:
            t = float(t) if t is not None else None
        except (TypeError, ValueError):
            t = None
        if t is None or not np.isfinite(t):
            t = self._event_time_at(x)
        # 同名（且非空）原地更新（保留位置）：重新打点不该让时间点在下拉里跳到末尾
        if name:
            for e in self.event_marks:
                if e.get("name") == name:
                    e["x"] = x
                    if t is not None:
                        e["t"] = t
                    if color:
                        e["color"] = str(color)
                    e["readings"] = bool(readings)
                    e["simple"] = bool(simple)
                    if cond is None:
                        e.pop("cond", None)
                    else:
                        e["cond"] = dict(cond)
                    self._sync_events_all()
                    self.changed.emit()
                    return
        mark = {"name": name, "x": x,
                "color": str(color) or EVENT_COLOR,
                "readings": bool(readings),
                "simple": bool(simple),
                "on": True}
        if t is not None:
            mark["t"] = t
        if cond is not None:
            mark["cond"] = dict(cond)
        self.event_marks.append(mark)
        self._sync_events_all()
        self.changed.emit()

    def _event_time_at(self, x: float) -> float | None:
        """横轴位置 → 时刻：看活动格（或第一格有曲线的）的横轴。

        只有 x 真的落在那一格的横轴范围里才换算。活动格是经纬度/空速这类
        自定义列、而 x 是个时刻（比如 1502 秒）时，硬按"最近的行"去查会得到
        一个毫不相干的时刻——时间点的 x 与 t 就是这么对不上的。
        """
        sp = self.active if self.active in self.subplots else None
        if sp is None or not getattr(sp.canvas, "visible_keys", None) or \
                not sp.canvas.visible_keys():
            sp = next((q for q in self.subplots if q.canvas.visible_keys()), None)
        if sp is None:
            return None
        canvas = sp.canvas
        if canvas._ab_is_time_axis():
            return float(x)
        rng = self._custom_x_range(canvas)
        if rng is not None:
            lo, hi = rng
            tol = max(1e-12, (hi - lo) * 0.02)
            if not (lo - tol <= x <= hi + tol):
                # 不在这一格的横轴范围里：它本来就是时刻，别硬换算
                return float(x)
        t = canvas.time_at_x(x)
        return t if (t is not None and np.isfinite(t)) else float(x)

    def _custom_x_range(self, canvas) -> tuple[float, float] | None:
        """某格当前画出来的横轴范围（只算可见曲线），拿不到返回 None。"""
        rs = [r for k, r in getattr(canvas, "_xrange", {}).items()
              if (it := canvas._curves.get(k)) is not None and it.isVisible()]
        if not rs:
            return None
        lo, hi = min(r[0] for r in rs), max(r[1] for r in rs)
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return None
        return float(lo), float(hi)

    def _time_from_x(self, x: float) -> float | None:
        """x → 时刻：x 落在哪一格的"自定义横轴"范围里，就用那格反查。

        老工程的时间点只存了 x，而各格横轴可能不同（SysTime / 经度 / 空速）。
        落在某个自定义横轴格的数据范围里，说明它是在那一格上量的位置，按行
        反查时刻；落在范围外就当它本来就是时刻（时间轴格上建的）。
        """
        for sp in self.subplots:
            c = sp.canvas
            if not hasattr(c, "visible_keys") or not c.visible_keys():
                continue
            if c._ab_is_time_axis():
                continue
            rng = self._custom_x_range(c)
            if rng is None:
                continue
            lo, hi = rng
            tol = max(1e-12, (hi - lo) * 0.02)
            if lo - tol <= x <= hi + tol:
                t = c.time_at_x(x)
                if t is not None and np.isfinite(t):
                    return float(t)
        return None

    def _fill_event_times(self) -> None:
        """老工程的时间点只有 x：补上时刻（每格按时刻落位就靠它）。

        补法见 _time_from_x：落在自定义横轴格的范围里就按行反查，否则认为
        x 本身就是时刻。补不出来的保持原样，读数退回按 x 取点。
        """
        missing = [m for m in self.event_marks if "t" not in m]
        if not missing:
            return
        for m in missing:
            try:
                x = float(m.get("x", 0.0))
            except (TypeError, ValueError):
                continue
            if not np.isfinite(x):
                continue
            t = self._time_from_x(x)
            if t is None:
                t = x        # 时间轴/序号轴上建的：x 就是时刻
            if np.isfinite(t):
                m["t"] = float(t)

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
        """切换某条时间点的开关（on 启用 / readings 读数 / simple 简化）。"""
        if (0 <= index < len(self.event_marks)
                and key in ("readings", "simple", "on")):
            self.event_marks[index][key] = bool(on)
            self._sync_events_all()
            self.changed.emit()

    def set_event_x(self, index: int, x: float) -> bool:
        """改某条时间点的定位（时刻）。返回是否真的改了。

        时间轴上的 x 就是时刻；其它横轴用当前格反查时刻，让这条标记在全区
        仍然对齐同一行数据（各格横轴不同，只改 x 会让别的格落到别处）。
        """
        try:
            xv = float(x)
        except (TypeError, ValueError):
            return False
        if not np.isfinite(xv) or not (0 <= index < len(self.event_marks)):
            return False
        ev = self.event_marks[index]
        if float(ev.get("x", 0.0)) == xv:
            return False
        ev["x"] = xv
        ev.pop("cond", None)          # 手改时刻后不再按旧条件定位
        got = self._event_time_at(xv)
        if got is not None:
            ev["t"] = float(got)
        else:
            ev.pop("t", None)
        self._sync_events_all()
        self.changed.emit()
        return True

    def set_event_cond(self, index: int, cond: dict, x: float,
                       t: float | None = None) -> bool:
        """把某条标记改成"按条件定位"，并记下条件供管理表显示。

        x / t 由条件对话框已经算好（同一套 first_x_where），这里不再重算，
        避免对话框的预览与最终落点因为活动格变化而对不上。
        """
        try:
            xv = float(x)
        except (TypeError, ValueError):
            return False
        if not np.isfinite(xv) or not (0 <= index < len(self.event_marks)):
            return False
        ev = self.event_marks[index]
        ev["cond"] = dict(cond)
        ev["x"] = xv
        try:
            tv = float(t) if t is not None else None
        except (TypeError, ValueError):
            tv = None
        if tv is not None and np.isfinite(tv):
            ev["t"] = tv
        else:
            ev.pop("t", None)
        self._sync_events_all()
        self.changed.emit()
        return True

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

        顺带把命中行的"时刻"记在 `_last_where_t`：自定义横轴下同一个 x 可能
        对应好几行（爬升/盘旋/下降都有这个空速），光有 x 认不出是哪一行，
        建时间点时要靠时刻才能把读数对回这一行。
        """
        self._last_where_t = None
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
        tarr = group_time_arr(g)[0]
        for r in rows:
            if int(r) < xs.size:
                x = float(xs[int(r)])
                if np.isfinite(x):
                    if int(r) < tarr.size and np.isfinite(tarr[int(r)]):
                        self._last_where_t = float(tarr[int(r)])
                    return x
        return None

    def goto_event(self, index: int) -> None:
        """把各格视野移到该时刻（保持当前横轴跨度）。"""
        if not (0 <= index < len(self.event_marks)):
            return
        mark = self.event_marks[index]
        x = float(mark.get("x", 0.0))
        if not np.isfinite(x):
            return
        try:
            t = float(mark.get("t"))
        except (TypeError, ValueError):
            t = None
        for sp in self.subplots:
            canvas = sp.canvas
            xe = canvas._x_for_event(x, t) if hasattr(canvas, "_x_for_event") else x
            vb = canvas.getPlotItem().vb
            (x0, x1), _yr = vb.viewRange()
            span = abs(x1 - x0) if np.isfinite(x0) and np.isfinite(x1) else 0.0
            if span < 1e-12:
                span = max(abs(xe), 1.0) * 0.2
            pad = span * 0.06
            vb.setXRange(xe - span / 2 - pad, xe + span / 2 + pad, padding=0)
            canvas._arm_yfit()

    def _add_event_here(self) -> None:
        """在当前 A 游标处打点；没开游标就用活动格的视野中心。"""
        sp = self.active
        if self.ab_on and np.isfinite(self.ab_a):
            x = float(self.ab_a)
            # A/B 存的是时刻；活动格横轴是自定义列时要换成这一格的位置，
            # 否则对话框里会填进一个"时刻"当成经度/空速
            if sp is not None and hasattr(sp.canvas, "_x_for_event"):
                x = sp.canvas._x_for_event(x, float(self.ab_a))
        elif sp is not None:
            (x0, x1), _yr = sp.canvas.getPlotItem().vb.viewRange()
            x = (float(x0) + float(x1)) / 2.0
        else:
            x = 0.0
        dlg = AddEventDialog(self, x, self.window())
        if dlg.exec() == QDialog.Accepted:
            self.add_event(dlg.event_name(), dlg.x_value,
                           readings=dlg.readings_on(), simple=dlg.simple_on(),
                           t=getattr(dlg, "t_value", None),
                           cond=dlg.condition())

    def _fill_event_menu(self, menu: QMenu) -> None:
        """时间点下拉：保留前 4 项（添加/管理/清空/分隔），其后填各时间点。"""
        while len(menu.actions()) > 4:
            menu.removeAction(menu.actions()[-1])
        for i, ev in enumerate(self.event_marks):
            # 空名字的时间点在下拉里用序号顶替，否则会出现一条看不见的空白项
            label = str(ev.get("name") or "").strip() or i18n.tr("name.event", n=i + 1)
            menu.addAction(label,
                           lambda _=False, k=i: self.goto_event(k))

    def clear_all_events(self, confirm: bool = True) -> None:
        """清空本区所有时间点（清空前问一句；撤销栈里能回退）。"""
        n = len(self.event_marks)
        if not n:
            self._notify(i18n.tr("hint.ev.none"))
            return
        if confirm:
            ans = QMessageBox.question(
                self.window(), i18n.tr("dlg.ev.clear_title"),
                i18n.tr("dlg.ev.clear_msg", n=n),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
        _w = self.window()
        if hasattr(_w, "_record_undo"):
            _w._record_undo()
        self.event_marks = []
        self._sync_events_all()
        self.changed.emit()
        self._notify(i18n.tr("hint.ev.cleared", n=n))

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
        self._notify(i18n.tr("hint.bm.saved", name=name))

    def apply_ab_bookmark(self, index: int) -> None:
        if not (0 <= index < len(self.ab_bookmarks)):
            return
        bm = self.ab_bookmarks[index]
        self.set_ab_mode("two")
        self.set_ab(float(bm["a"]), float(bm["b"]))
        self._notify(i18n.tr("hint.bm.applied", name=bm["name"]))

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
            self._notify(i18n.tr("hint.bm.no_ab"))
            return
        name, ok = QInputDialog.getText(
            self, i18n.tr("dlg.bm.title"), i18n.tr("dlg.bm.prompt"),
            text=i18n.tr("dlg.bm.default", n=len(self.ab_bookmarks) + 1))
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
        """按某格当前显示范围定 A/B（20% / 80%）；没视野就退到数据范围。

        A/B 存的是"时刻"：活动格横轴若是经度/空速这类自定义列，不能直接把
        视野两端当事刻，否则 A/B 会变成 110.3 这种秒数，整区都对不上。
        """
        sp = sp or self.active or (self.subplots[0] if self.subplots else None)
        lo = hi = None
        if sp is not None:
            canvas = sp.canvas
            if hasattr(canvas, "_ab_is_time_axis") and not canvas._ab_is_time_axis():
                # 自定义横轴：用这一格可见曲线的时刻范围
                ts = [a for k, a in getattr(canvas, "_tseries", {}).items()
                      if k in canvas.visible_keys()]
                ts = [a[np.isfinite(a)] for a in ts]
                ts = [a for a in ts if a.size]
                if ts:
                    lo, hi = min(float(a.min()) for a in ts), max(float(a.max()) for a in ts)
        if sp is not None and lo is None:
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

    def _ab_point_marks(self, sp) -> list[tuple]:
        """A/B 时刻对应的数据点在每一格里的坐标（只在非时间横轴用）。

        第四项是 "A" / "B" 标签：二维读数写成 "A (x, y)"，和三维页同一种写法，
        免得两个红蓝点旁边只挂数字、分不清谁是谁。
        """
        out: list[tuple] = []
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
            for val, color, tag in ((self.ab_a, AB_A, "A"),
                                    (self.ab_b, AB_B, "B")):
                if not np.isfinite(val):
                    continue
                j = int(np.searchsorted(tvalid, val))
                j = min(max(j, 0), tvalid.size - 1)
                if j > 0 and abs(tvalid[j - 1] - val) < abs(tvalid[j] - val):
                    j -= 1
                row = int(idx[j])
                out.append((float(xarr[row]), float(s.y[row]), color, tag))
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
        if not self.ab_on or self.is_spectrum_area():
            return
        xs = self._ab_snap_candidates()
        if xs.size == 0:
            return
        cur = self.ab_a if which == "a" else self.ab_b
        i = _nearest_index(xs, cur, sorted_ok=True)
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
        """当前区"有画出来"的曲线：(key, 显示名)，供参考值对话框用。"""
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
        """均方根误差：需要**这条曲线自己的**参考值（常量，或同文件某一列）。"""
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
        if not self.ab_on:
            self._notify(i18n.tr("spec.need_ab"))
            return
        sp = self.active or next(
            (s for s in self.subplots if s.canvas.visible_keys()), None)
        if sp is None or not sp.canvas.visible_keys():
            self._notify(i18n.tr("spec.no_curves"))
            return
        dlg = SpectrumDialog(SpectrumOptions(), self)
        if dlg.exec() == QDialog.Accepted:
            self.make_spectrum(dlg.options())

    def make_spectrum(self, options: SpectrumOptions | None = None) -> None:
        """对当前子图的可见曲线做频谱，另开一个「频谱」绘图区。"""
        if self.is_spectrum_area():
            self._notify(i18n.tr("spec.already"))
            return
        sp = self.active or next(
            (s for s in self.subplots if s.canvas.visible_keys()), None)
        if sp is None or not sp.canvas.visible_keys():
            self._notify(i18n.tr("spec.no_curves"))
            return
        # 频谱必须先开 A-B 区间（用户约定）：没有区间就不许做，不再拿视野兜底。
        # 游标位置初始是 0/1，没开时用它会把数据裁空；直接拒绝更明确。
        if not self.ab_on or not (np.isfinite(self.ab_a) and np.isfinite(self.ab_b)):
            self._notify(i18n.tr("spec.need_ab"))
            return
        opt = options or SpectrumOptions()
        lo, hi = min(self.ab_a, self.ab_b), max(self.ab_a, self.ab_b)
        kind, xlabel = sp.x_axis_meta()
        if kind == "time" or _timeish(xlabel):
            # SysTime/t 这类以秒为单位的数值轴，频率就是 Hz
            freq_label = i18n.tr("spec.freq_hz")
        elif kind == "value" and xlabel:
            freq_label = i18n.tr("spec.freq_inv", xlabel=xlabel)
        else:
            freq_label = i18n.tr("spec.freq_sample")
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
            self._notify(i18n.tr("spec.too_few"))
            return

        # 图例只写列名；只有不同文件里同名时才补上文件名，谱图里没有"幅值/
        # 文件"这类前缀的分辨需求
        dup = {n for n, *_ in curves if [c[0] for c in curves].count(n) > 1}
        y_label = {"amp": i18n.tr("spec.yamp"),
                   "power": i18n.tr("spec.ypower"),
                   "psd": i18n.tr("spec.ypsd"),
                   "db": i18n.tr("spec.ydb")}[opt.output]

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

        area = win.add_area(i18n.tr("spec.area_name", name=sp.display_name()),
                            1, 1)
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
        span_note = i18n.tr("spec.span_ab")
        seg_note = (i18n.tr("spec.seg_note", n=opt.segments)
                    if opt.segments > 1 else "")
        self._notify(i18n.tr("spec.done", n=len(groups),
                             span=span_note, seg=seg_note))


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
        """频谱区禁用 A-B 区间与时间点（横轴是频率，这些工具没有意义）。

        「频谱」按钮也置灰：频谱区(谱线不能再做谱)或未开 A-B 区间(不许做谱)。
        """
        spec = self.is_spectrum_area()
        no_ab = not self.ab_on
        self.btn_spec.setEnabled(not spec and not no_ab)
        # 频谱区：A-B 三个模式按钮、书签、时间点入口全部置灰。
        for btn in getattr(self, "_ab_btns", {}).values():
            btn.setEnabled(not spec)
        for attr, tip_key in (("btn_bm", "area.bm_tip"), ("btn_ev", "area.ev_tip")):
            b = getattr(self, attr, None)
            if b is not None:
                b.setEnabled(not spec)
                # 频谱态给一句"不支持"说明；否则恢复默认 tooltip key。
                i18n.set_text(b, "spec.no_ab_ev" if spec else tip_key,
                              slot="tooltip")
        # 用 set_text 而不是裸 setToolTip：按钮 tooltip 有多个状态，
        # 都要能跟着语言切换（绑定会覆盖 _build_header 里的默认 key）。
        key = ("spec.already_short" if spec
               else "spec.need_ab_short" if no_ab
               else "area.spec_tip")
        i18n.set_text(self.btn_spec, key, slot="tooltip")

    def _on_sub_changed(self) -> None:
        self.changed.emit()
        self._ab_update()       # AB 开着时统计要跟着曲线/筛选变化重算

    def clear_all_tips(self) -> None:
        """一键清掉本区所有子图的数据提示（右键菜单里那条带格数的入口）。"""
        n = sum(len(getattr(q.canvas, "_tips", []) or []) for q in self.subplots)
        if not n:
            return
        win = self.window()
        if hasattr(win, "_record_undo"):
            win._record_undo()
        for q in self.subplots:
            q.canvas.clear_tips(notify=False)
        self.changed.emit()
        if hasattr(win, "_flash"):
            win._flash(i18n.tr("hint.tips.cleared", n=n), 3000)

    def clear_all_curves(self) -> None:
        """一键清掉本区所有子图的曲线（连同人工标题）。"""
        hit = sum(len(sp.visible) for sp in self.subplots)
        titled = any(sp.title_text or sp.x_title or sp.y_title
                     for sp in self.subplots)
        if not hit and not titled:
            self._notify(i18n.tr("hint.clear.empty"))
            return
        for sp in self.subplots:
            sp.visible.clear()
            sp.hidden_keys.clear()
            sp.set_titles("", "", "")   # 标题跟着曲线一起清
            sp.refresh()
            if sp._in_3d:
                sp._back_to_2d()      # 清空后不再停在空的 3D 页
        self.changed.emit()
        if hit:
            self._notify(i18n.tr("hint.clear.done", n=hit))

    # -- 曲线复制 / 剪切 / 粘贴（Ctrl+C / Ctrl+X / Ctrl+V）----------------
    def copy_curves(self, sp: SubPlot | None, cut: bool = False) -> int:
        """复制（cut=False）或剪切（cut=True）某一格的可见曲线到内部剪贴板。"""
        if sp is None:
            return 0
        keys = [s.key for g in self._groups for s in g.series
                if s.key in sp.visible]
        if not keys:
            self._notify(i18n.tr("hint.curves.empty"))
            return 0
        if cut:
            win = self.window()
            if hasattr(win, "_record_undo"):
                win._record_undo()
        _CURVE_CLIP[:] = keys
        if cut:
            drop = set(keys)
            sp.visible -= drop
            sp.hidden_keys -= drop
            sp.indep_keys -= drop      # 失效曲线的独立轴标记一并清掉
            sp.refresh()
            sp.changed.emit()
        self._notify(i18n.tr("hint.curves.cut" if cut else "hint.curves.copy",
                             n=len(keys)))
        return len(keys)

    def paste_curves(self, sp: SubPlot | None) -> int:
        """把剪贴板里的曲线粘贴到某一格（只保留当前工作区里还存在的曲线）。"""
        if sp is None:
            return 0
        alive = {s.key for g in self._groups for s in g.series}
        src = [k for k in _CURVE_CLIP if k in alive]
        if not src:
            self._notify(i18n.tr("hint.curves.none"))
            return 0
        add = [k for k in src if k not in sp.visible]
        if not add:
            self._notify(i18n.tr("hint.curves.same"))
            return 0
        win = self.window()
        if hasattr(win, "_record_undo"):
            win._record_undo()
        for k in add:
            sp.visible.add(k)
            sp.hidden_keys.discard(k)  # 曾在本格隐藏过的，粘贴回来要重新显示
            sp._ensure_mark(k)
        sp.refresh()
        if sp._in_3d:
            sp._back_to_2d()           # 目标格停在 3D 页时切回 2D，粘贴结果才看得见
        sp.changed.emit()
        self._notify(i18n.tr("hint.curves.paste", n=len(add)))
        return len(add)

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
        # 范围=当前子图时不做兄弟联动（游标只在鼠标所在格生效）
        if cursor_cfg().get("scope", "all") == "sub":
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
            # 自定义横轴的格子没有"竖线"可言：一律标点 + 读数（和三维页一样）。
            # 原来只给同一横轴的格子画参考线、别的格子干脆不动，所以鼠标在
            # 时间轴上划时，经纬度/空速那几格一声不吭。
            point_mode = (not sp._in_3d and hasattr(sp.canvas, "_pair_readout")
                          and sp.canvas._pair_readout())
            if point_mode:
                sp.canvas.show_guide(None)
                if tval is not None and np.isfinite(tval):
                    sp.canvas.mark_at_time(float(tval))
                else:
                    sp.canvas.clear_mark()
            elif same_axis:
                # 同横轴的格子：不光一条参考线，圆点和读数也一起给。
                # 早先这里只有 show_guide + clear_mark，于是"所有子图"的
                # 读数只在鼠标那一格出现，别的格只剩一根线。
                if values and np.isfinite(x):
                    sp.canvas.sync_cursor_x(x, use_guide=True)
                else:
                    sp.canvas.show_guide(None)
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
            j = _nearest_index(xs, x, sorted_ok=None)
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
