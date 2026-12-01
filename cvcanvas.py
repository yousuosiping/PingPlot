"""PingPlot 的绘图层：单条曲线的画布（PlotCanvas）及其坐标轴/视图框小件。

阶段 D 拆分第六刀：PlotCanvas 是最大的单个类（2500 行），但它只依赖
"数据 + 样式 + 主题色"，不依赖主窗口，所以可以整块搬出来。卫星类
（FrameItem/RubberViewBox/各 AxisItem/图例样例）一并搬走。

主题色在本模块留一份全局名，切主题时由 cvtheme 的刷新回调同步——
这样内部几十处 PLOT_BG / MARKER_OUTLINE 之类的引用一行都不用改。
"""
from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache
from datetime import datetime, timedelta, timezone
import time
import cvprof

import numpy as np
import cvi18n as i18n
import pyqtgraph as pg
from pyqtgraph.graphicsItems.LegendItem import ItemSample as _LegendSample
from pyqtgraph.graphicsItems.ScatterPlotItem import drawSymbol as _draw_symbol
from pyqtgraph.icons import invisibleEye as _invisible_eye
from PySide6.QtCore import (QEvent, QLineF, QPoint, QPointF, QRectF, QTimer, Qt,
                            Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPainterPath,
                           QPainterPathStroker, QPen)
from PySide6.QtWidgets import (QFrame, QGraphicsItem, QGraphicsView,
                               QInputDialog, QSpinBox, QWidget)

import cvtheme
from cvformat import (_fmt_label, _fmt_value, _html_escape, _nearest_index,
                      _timeish)
from cvmodel import (Annotation, MARK_POINT_MAX, PlotStyle, _MARK_CYCLE,
                     _fmt_ab_span, _fmt_ab_x, _fmt_axis_time, _fmt_clock,
                     _is_bj_time_col, _mark_parts)
from cvui import (BOX_OUT, INDEP_INSET, _LS2QT, _alpha_brush, _label_brush,
                  _readable_ink, _sel_brush)

_PAINT_PROBES_INSTALLED = False


def _install_paint_probes() -> None:
    """profile 时给真正画曲线的类方法包计时（只装一次）。

    之前的埋点只包了 ViewBox.paint —— 那个方法在 pyqtgraph 里只画边框；
    PlotDataItem.paint 也是空的（曲线实际由子项 PlotCurveItem 画）。
    所以 1.4s 的 paintEvent 里两者都显示 0.0ms，真凶一直没被看见。
    """
    global _PAINT_PROBES_INSTALLED
    if not cvprof.is_enabled() or _PAINT_PROBES_INSTALLED:
        return
    _PAINT_PROBES_INSTALLED = True
    from pyqtgraph.graphicsItems.AxisItem import AxisItem as _AxisItem
    from pyqtgraph.graphicsItems.LegendItem import LegendItem as _LegendItem
    from pyqtgraph.graphicsItems.PlotCurveItem import PlotCurveItem as _PlotCurveItem
    from pyqtgraph.graphicsItems.ScatterPlotItem import ScatterPlotItem as _ScatterPlotItem

    for cls, label in ((_PlotCurveItem, "PlotCurveItem.paint"),
                       (_ScatterPlotItem, "ScatterPlotItem.paint"),
                       (_AxisItem, "AxisItem.paint"),
                       (_LegendItem, "LegendItem.paint")):
        orig = cls.paint

        def _timed_paint(self, p, opt, widget, _orig=orig, _label=label):
            detail = ""
            if _label == "PlotCurveItem.paint":
                xs = getattr(self, "xData", None)
                detail = "n=%d aa=%s seg=%s" % (
                    len(xs) if xs is not None else -1,
                    self.opts.get("antialias"),
                    self.opts.get("segmentedLineMode"))
            with cvprof.span(_label, detail):
                return _orig(self, p, opt, widget)

        cls.paint = _timed_paint

    # 再拆一层：取数据（含裁剪/降采样）与构造 QPainterPath 各占多少
    for name, label in (("getData", "PlotCurveItem.getData"),
                        ("generatePath", "PlotCurveItem.generatePath")):
        orig = getattr(_PlotCurveItem, name)

        def _timed_inner(self, *a, _orig=orig, _label=label, **k):
            with cvprof.span(_label):
                return _orig(self, *a, **k)

        setattr(_PlotCurveItem, name, _timed_inner)


# 默认字体：英文 Arial、中文宋体。用户没在样式里指定字体时走这一对；
# 指定了字体时仍把宋体放作中文回退（Qt 遇缺字会按 families 顺序找）。
_DEFAULT_FONT = "Arial"
_CJK_FALLBACK = "SimSun"

# pyqtgraph 默认每像素画 5 个采样（peak 模式再 ×2 → 每像素 10 点）。
# 航向角这类在 0/360 间反复跳变的曲线，降采样后仍有近万点、每段都在满幅
# 来回横跳，QPainter 逐段画线的开销随点数线性放大，滚动/缩放就发卡。
# 压到每像素 2 个采样（peak 后 4 点）：0/360 的极值仍被 peak 保住，锯齿
# 形状不变，但绘制点数砍掉一半以上。见 set_curve 建 item 处。
_DOWNSAMPLE_FACTOR = 2.0

# 对"高频二值跳变"曲线（航向角 0↔360、开关量这类）用更激进的因子。
# peak 降采样每个 bucket 取 min/max：跳变数据每个 bucket 内几乎必然同时
# 有 0 和 360，所以因子再小也丢不了极值，色块外观完全不变，但绘制点数
# 能再砍一个数量级（实测 factor 2.0→0.25：2348→280 点、17→7.6ms）。
# 平滑曲线不能用这个值（会漏尖峰），故按"大跳变占比"自适应，见
# _jumpy_factor()。缩放中走 subsample 快速路径，不受此影响。
_JUMPY_DOWNSAMPLE_FACTOR = 0.25
_JUMPY_BIG_STEP_RATIO = 0.02   # |Δy| > 10% 量程 的样本占比阈值
_JUMPY_MIN_POINTS = 2000       # 点数少于此值不 bother 检测

# 平滑曲线改用 mean 降采样的门槛：mean 每列取均值，列内真有来回折返（方波、
# 0↔360 翻转）会被抹成中线，所以只有"列内不来回折返"时才敢用。
#
# 判据是"列内大幅折返的次数"，不是"大跳点的占比"——后者太严：一条 2.7 万点
# 的平滑曲线里散着十几个毛刺（占比 0.07%）就被否决，整段走 peak，而 peak
# 每列固定输出 (max, min)，平滑斜线也被画成锯齿。见 _is_noise_only。
_DS_SMOOTH_STEP = 0.02      # 列内折返的绝对门槛：不足量程 2% 的微抖动不算
_DS_FOLD_RATIO = 0.5        # 折返幅度门槛：要跨过列内极差的一半才算
_DS_FOLD_PER_COL = 0.5      # 平均每列折返次数超过它，才算"密集折返"

# 到底要不要降采样，按"当前可见窗口里的点数"判断（不是全量点数）。
#
# 注意：判据必须在本应用的真实画布上量——本应用曲线线宽约 2.1px，粗笔描边
# 的代价随段数走，同样的点在裸 pyqtgraph（线宽 1）上快一个数量级，结论会
# 反过来。以下为 `PlotCanvas` 1400×800、抗锯齿关、单曲线、5 次取中位：
#
#   类型/点数      画全量      peak       mean
#   平滑 1 万      9.2ms       9.1ms      9.1ms
#   平滑 2 万      17.1ms      7.9ms      7.9ms
#   平滑 8.9 万    47.6ms      12.8ms     9.1ms
#   阶跃 8.9 万    59.7ms      32.1ms     20.5ms
#   跳变 8.9 万    119.7ms     77.5ms     65.3ms
#
# 交叉点在 1~2 万：到这个规模才有必要压点；以下画全量只要几毫秒，而降采样
# 本身有损（peak 出竖棒、mean 抹台阶），不如老老实实画。跳变曲线例外——
# 它全量画只是更慢、视觉上同样是色块，所以永远采降采样（见 _ds_method）。
#
# 一并记下两个反直觉的实测：抗锯齿对这类满幅跳变曲线是灾难级（关 119.7ms
# vs 开 8.0s/帧），所以 _no_aa 那套判据不能省；而"线宽"比"点数"更能决定
# 单帧开销——同样的 8.9 万点，线宽 1 只要 21ms、线宽 2.1 要 120ms。
_DS_MIN_POINTS = 10_000

# 窗口重判抗锯齿的判据：窗口内曲线的"锯齿总长度"（按像素算）。
# 抗锯齿光栅化的开销正比于路径长度，不是点数——实测同一份航向角数据：
#   起点 0    +1500 点（平稳段）→ 6ms
#   起点 10000 +1500 点（密集跳变）→ 1030ms
# 点数完全一样。所以用 sum|Δy|/量程 × 绘图区高度 估路径像素长度，
# 低于此值就开抗锯齿（放大到只剩几次跳变时线不会再发硬）。
_AA_PATH_PX_LIMIT = 6000.0
# 判"满幅跨越"的单步门槛：一步跨过量程的 20% 才算跳变段。细密小抖动
# （噪声、高频毛刺）每步只占量程零点几个百分点，不计入——它们总行程再长，
# AA 也很便宜。见 _aa_jump_px。
_AA_JUMP_STEP = 0.20

# -- 满幅列按列自绘 -------------------------------------------------------
# 满幅跳变曲线（航向角 0↔360、每点随机翻转）画成折线时，是"上→下→上→下"
# 的连续路径，每段近乎 180° 折返：Qt 的 stroker 要算 join、处理自交，段数一
# 多就爆炸。实测 1300 根满幅竖线（AA 关）：drawPath 2.7 秒、drawLines 85ms、
# fillRect 4.5ms —— 换 join style、调 miter limit 都无效，只能换图元。
#
# 所以对这类曲线改走"按像素列取 min/max 再分别画"：满幅列 fillRect 一个竖条，
# 其余列一条 min→max 的短线段。整条曲线仍然由 PlotCurveItem 画（只换 paint
# 实现），图例、选中高亮、clipToView、导出全部照旧。
#
# 什么时候换：满幅列占比够高才值得。实测 8.9 万点、1400×800：
#   每点随机翻转  满幅列 100%  → 自绘 13ms（原 52ms）
#   前半密集翻转  满幅列  69%  → 自绘 17ms（原 78ms）
#   每 300 点翻一次 满幅列 7%  → 自绘收益小，且竖条更碎，不换
#   平滑噪声      满幅列   0%  → 自绘反而多一层梳齿，绝不能换
_FAST_FULL_RATIO = 0.30
# 点数太少时每列不到一个点，按列聚合没意义（折线本来就够快）
_FAST_MIN_POINTS = 2000
# 绘图区比这还窄就不判：一列要摊上百个点时，任何曲线都会被数成满幅
_FAST_MIN_COLS = 200
# 超过这个点数还想判一次"满幅列占比"，得先看抗锯齿判据放不放行：
# 百万点做一次按列聚合要 40ms 上下，不能缩放一停就对每条曲线白扫一遍。
_FAST_PROBE_MAX = 400_000


def _col_minmax(x: np.ndarray, y: np.ndarray, x0: float, x1: float,
                w: int) -> tuple[np.ndarray, np.ndarray, np.ndarray,
                                 np.ndarray, np.ndarray]:
    """按像素列聚合：返回 (列号, 列内最小, 列内最大, 每列起点, 每列点数)。

    调用方保证 x/y 已过滤非有限值，且 w >= 1。
    """
    px = ((x - x0) / (x1 - x0) * w).astype(np.int32)
    np.clip(px, 0, w - 1, out=px)
    order = np.argsort(px, kind="stable")
    cols = px[order]
    ys = y[order]
    starts = np.r_[0, np.flatnonzero(np.diff(cols)) + 1]
    counts = np.diff(np.r_[starts, ys.size])
    return (cols[starts],
            np.minimum.reduceat(ys, starts),
            np.maximum.reduceat(ys, starts),
            starts, counts)


def _col_mid_frac(y: np.ndarray, starts: np.ndarray, counts: np.ndarray,
                  lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """每列的点落在"列内中段"（两端各留 15%）的比例。

    跳变曲线（0↔360、二值方波）一列里只有两端两簇点，中段整段没有采样，
    这个值接近 0；正弦、斜坡这类连续曲线一列里是均匀铺开的一小段，值在
    0.7 上下。两者都可能"列内极差接近满量程"，光看极差分不开，中段有没有
    点是关键——否则 2 万点的正弦在小画布上会被判成满幅，画成一排竖条。
    """
    span = hi - lo
    band = np.repeat(np.where(span > 0, span, 1.0), counts)
    lo_rep = np.repeat(lo, counts)
    hi_rep = np.repeat(hi, counts)
    mid = (y > lo_rep + 0.15 * band) & (y < hi_rep - 0.15 * band)
    return np.add.reduceat(mid.astype(np.float64), starts) / np.maximum(counts, 1)


def _fast_curve_paint(self, p, opt, widget) -> None:
    """PlotCurveItem.paint 的替代实现：按像素列画，绕开折返路径。

    painter 这会儿带着"数据→设备"的变换，先取出来算像素坐标，再
    ``resetTransform`` 按像素画——不重置的话坐标会被变换第二遍，整条曲线
    缩到屏幕外（原型阶段踩过）。
    """
    # 填充、阶梯的曲线不接管：这些语义在按列聚合里没法保真，交回原实现，
    # 最多是慢一点，不会画错。
    if (self.opts.get("fillLevel") is not None
            or self.opts.get("stepMode")):
        return self._fast_orig(p, opt, widget)
    x, y = self.getData()
    if x is None or y is None or len(x) < 2 or len(y) < 2:
        return
    # 带 NaN 断点的曲线也交回原实现：按列聚合会把断点两侧接成一笔假线。
    # 不能靠 opts['skipFiniteCheck'] 判——降采样后 pyqtgraph 会把 connect
    # 从 'all' 退成 'finite'、skipFiniteCheck 置 False（它自己也没把握），
    # 照着它退回原实现，等于把跳变曲线又交回 0.5 秒的 drawPath。
    if self.opts.get("connect") != "all":
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            return self._fast_orig(p, opt, widget)
    vb = self.getViewBox()
    if vb is None:
        return
    try:
        (x0, x1), (y0, y1) = vb.viewRange()
        x0, x1, y0, y1 = float(x0), float(x1), float(y0), float(y1)
    except (AttributeError, IndexError, TypeError, ValueError):
        return
    if not (np.isfinite(x0) and np.isfinite(x1) and x1 > x0 and y1 > y0):
        return

    pen = self.opts.get("pen")
    if pen is None or pen.style() == Qt.NoPen:
        return

    tr = p.transform()
    m11, m12, m21, m22 = tr.m11(), tr.m12(), tr.m21(), tr.m22()
    dx, dy = tr.dx(), tr.dy()
    w = int(round(abs(m11) * (x1 - x0)))
    if w < 2:
        return

    keep = (x >= x0) & (x <= x1)
    if not keep.all():
        x, y = x[keep], y[keep]
        if x.size < 2:
            return

    cols, lo, hi, _starts, _counts = _col_minmax(np.asarray(x, dtype=float),
                                                np.asarray(y, dtype=float),
                                                x0, x1, w)
    if cols.size == 0:
        return
    xd = x0 + (cols + 0.5) * (x1 - x0) / w
    sx = m11 * xd + m21 * lo + dx
    sy1 = m12 * xd + m22 * lo + dy
    sy2 = m12 * xd + m22 * hi + dy
    sy_hi = np.minimum(sy1, sy2)
    sy_lo = np.maximum(sy1, sy2)
    full = (hi - lo) > 0.5 * (y1 - y0)

    # 笔宽是"逻辑像素"（QPen 的 widthF），而下面就换成设备坐标画了：2 倍超
    # 采样导出、高 DPI 屏上设备像素比不是 1，照抄 pen.widthF() 会把竖条画成
    # 一半宽、线也变细。用绘图区的场景宽度反推这个比例。
    try:
        vbw = float(vb.width())
    except (AttributeError, TypeError, ValueError):
        vbw = 0.0
    scale = abs(m11) * (x1 - x0) / vbw if vbw > 0 else 1.0
    scale = scale if np.isfinite(scale) and scale > 0 else 1.0
    width = max(1.0, float(pen.widthF()) * scale)
    stroke = QPen(pen)
    stroke.setWidthF(width)
    color = pen.color()
    p.save()
    p.resetTransform()
    p.setRenderHint(QPainter.Antialiasing, False)
    # 与外层已有的裁剪取交集：导出到子区域、打印边距都可能已经设过 clip，
    # 直接 Replace 会画到目标区域之外。
    p.setClipRect(tr.mapRect(QRectF(x0, y0, x1 - x0, y1 - y0)),
                  Qt.IntersectClip)
    half = width * 0.5
    fidx = np.flatnonzero(full)
    if fidx.size:
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for i in fidx:
            p.fillRect(QRectF(float(sx[i] - half), float(sy_hi[i]),
                              width, float(sy_lo[i] - sy_hi[i])), color)
        p.setBrush(Qt.NoBrush)
    nidx = np.flatnonzero(~full)
    if nidx.size:
        p.setPen(stroke)
        p.drawLines([QLineF(float(sx[i]), float(sy_hi[i]),
                            float(sx[i]), float(sy_lo[i])) for i in nidx])
    p.restore()


def _patch_fast_paint(curve, on: bool) -> None:
    """给单条曲线换上/换下按列绘制；原方法留着，随时能还回去。"""
    if on:
        if getattr(curve, "_fast_paint", False):
            return
        curve._fast_orig = curve.paint
        curve.paint = _fast_curve_paint.__get__(curve, type(curve))
        curve._fast_paint = True
    elif getattr(curve, "_fast_paint", False):
        curve.paint = curve._fast_orig
        curve._fast_paint = False



def _clamp_label_x(x: float, w: float, left: float, right: float,
                   pad: float = 3.0) -> float:
    """左对齐文字块的 x 夹取：整块要落在 [left+pad, right-pad] 内。

    标记竖线贴到右侧时，名字块 ``p.x + 9`` 会伸出子图、压到隔壁格上。
    ``w`` 是 TextItem 的宽度；无字体环境（offscreen 无头）里量出来的宽度
    不可信（可能比整格还宽），这时只夹起点、不按宽度回推，否则会把本来
    在中间的块硬拉到角上。
    """
    lo, hi = left + pad, right - pad
    if right - left < 80.0:      # 还没布局（画布被压扁）：夹了反而全挤到角上
        return x
    if x < left - 1.0 or x > right + 1.0:
        return x                 # 竖线本身不在视野内（视图未对齐），别硬拽进来
    if w <= 0 or w > 0.5 * max(1.0, right - left):
        return min(max(x, lo), hi)
    return min(max(x, lo), hi - w)


def _clamp_chip_x(x: float, w: float, left: float, right: float,
                  pad: float = 3.0) -> float:
    """居中文字块（anchor=(0.5,0)）的 x 夹取，保证整块不出界。"""
    lo, hi = left + pad, right - pad
    if right - left < 80.0:
        return x
    if x < left - 1.0 or x > right + 1.0:
        return x
    if w <= 0 or w > 0.5 * max(1.0, right - left):
        return min(max(x, lo), hi)
    return min(max(x, lo + w / 2.0), hi - w / 2.0)


def _clamp_anchored_x(x: float, w: float, left: float, right: float,
                      anchor: float = 0.0, pad: float = 3.0) -> float:
    """任意 anchor 的文字块夹取：整块（而不只是起点）落在绘图区内。

    anchor=0 左对齐、1 右对齐、0.5 居中。A/B 读数默认 A 左 B 右，贴边时
    可能翻到另一侧，所以不能只按左对齐处理。
    """
    lo, hi = left + pad, right - pad
    if right - left < 80.0:
        return x
    if x < left - 1.0 or x > right + 1.0:
        return x
    a = min(max(float(anchor), 0.0), 1.0)
    if w <= 0 or w > 0.5 * max(1.0, right - left):
        return min(max(x, lo), hi)
    # 文字左边界 = x - a*w；要 lo <= x - a*w 且 x + (1-a)*w <= hi
    return min(max(x, lo + a * w), hi - (1.0 - a) * w)


def _side_for_readout(x: float, w: float, left: float, right: float,
                      want: float, pad: float = 3.0) -> float:
    """读数框默认挂一侧；那一侧放不下且另一侧放得下时就翻过去。

    A/B 读数平时 A 左 B 右（用户习惯），但贴到子图边缘时整块会伸出绘图区。
    只在空间真的不够时才翻，避免中间位置反复跳边。
    """
    # 宽度不可信（无字体环境下量出来往往是一串 em 方块）时别翻边，
    # 否则本来居中的读数也会左右乱跳；0.25 个画布宽远超正常读数框。
    if w <= 0 or w > 0.25 * max(1.0, right - left):
        return want
    if want >= 0.5:
        if x - w < left + pad and right - x > w + pad:
            return 0.0
    elif x + w > right - pad and x - left > w + pad:
        return 1.0
    return want


def _is_jumpy(y: np.ndarray, min_points: int = 0,
              d: np.ndarray | None = None,
              span: float | None = None) -> bool:
    """曲线是否"高频大幅跳变"，纯函数便于单测。

    用"大跳变占比"而非"符号翻转率"作判据：连续平滑摆动（横滚角）翻转率
    也高，但没有大幅跳变，不能被误判。min_points 给全量判定用（点数太少
    不 bother）；窗口重判传 0，因为放大后窗口点数天然就少。

    d / span 可由调用方预先算好（必须基于同一份已滤掉非有限值的数组）：
    窗口重判要连着 ``_is_noise_only`` 一起判，共用一次 diff 省掉一半开销。
    """
    try:
        a = np.asarray(y, dtype=float)
        if a.size < min_points:
            return False
        if d is None:
            a = a[np.isfinite(a)]
        if a.size < max(min_points, 2):
            return False
        if span is None:
            span = float(np.nanmax(a) - np.nanmin(a))
        if not np.isfinite(span) or span <= 0:
            return False
        if d is None:
            d = np.abs(np.diff(a))
        if d.size == 0:
            return False
        big = float(np.count_nonzero(d > 0.1 * span)) / d.size
        return bool(big > _JUMPY_BIG_STEP_RATIO)
    except (ValueError, TypeError, FloatingPointError):
        return False


def _is_noise_only(y: np.ndarray, ncols: int = 0,
                   d: np.ndarray | None = None,
                   span: float | None = None) -> bool:
    """曲线（当前窗口内）能否安全地用 ``mean`` 降采样。

    ``mean`` 每像素列取均值，唯一的伤害是"列内数据来回折返"——方波、0↔360
    翻转会把高低两簇平均成一条中线。所以判据只看列内折返：

        big = |Δy| > max(0.5 × 列内极差, 2% × 窗口量程)
        平均每列折返次数 = Σbig / 像素列数

    超过 ``_DS_FOLD_PER_COL`` 才算"密集折返"，必须 peak。实测取向：平滑线、
    陡坡、随机游走、偶发毛刺、稀疏台阶都是 0 附近，走 mean 又平滑又不丢形；
    方波、0↔360 逐点翻转是每列数次到数十次，必须 peak。

    早先按"大跳点的占比 < 0.05%"判，太过：2.7 万点里十几个毛刺就否决
    整段，而 peak 每列固定输出 (max, min)，连完美斜线都画成锯齿
    （``1,0,2,1,3,2``）——用户放大到平滑段看到的就是这个。

    代价：个别孤立坏点（单点掉到 0）会被 mean 抹掉——一列几十点，平均值
    只降一个点的高度。拿这个换全线平滑是划算的；把坏点也当尖峰去 peak，
    就是为了一根竖线让整条曲线永远带锯齿。

    ncols 为当前像素列数；传 0 时按每列 256 点粗估（setData 时还没有窗口）。
    d / span 可由调用方预先算好（须基于同一份已滤掉非有限值的数组），
    窗口重判与 ``_is_jumpy`` 共用一次 diff。
    """
    try:
        a = np.asarray(y, dtype=float)
        if d is None:
            # 调用方传了 d，就说明它已经滤过非有限值（窗口重判为了共用
            # diff 会先滤一遍），这里再来一次白扫 50 万个点。
            a = a[np.isfinite(a)]
        if a.size < 4:
            return True
        if span is None:
            span = float(np.nanmax(a) - np.nanmin(a))
        if not np.isfinite(span) or span <= 0:
            return True
        if d is None:
            d = np.abs(np.diff(a))
        nstep = d.size
        if nstep == 0:
            return True
        nc = int(ncols) if ncols > 0 else max(1, a.size // 256)
        nc = max(1, min(nc, nstep))
        edges = np.linspace(0, nstep, nc + 1).astype(int)
        starts = edges[:-1]
        lo = np.minimum.reduceat(a, starts)
        hi = np.maximum.reduceat(a, starts)
        thr = np.maximum(_DS_FOLD_RATIO * (hi - lo), _DS_SMOOTH_STEP * span)
        big = d > np.repeat(thr, np.diff(edges))
        cnt = np.add.reduceat(big.astype(np.int64), starts)
        # 平均每列折返多少次。用均值不用中位数：个别列里翻上千次（一列里塞
        # 满方波）也要算数，中位数会被大量安静列压成 0。
        return float(np.mean(cnt)) <= _DS_FOLD_PER_COL
    except (ValueError, TypeError, FloatingPointError):
        return False


def _aa_path_px(y: np.ndarray, height: float) -> float:
    """窗口内曲线在屏幕上的"锯齿总长度"（像素），用于判抗锯齿划不划算。

    等于 path 纵向总跨度的像素值：sum|Δy| / 量程 × 绘图区高度。不点数、
    不看占比，因为抗锯齿开销跟路径长度走。数据越稀、跨幅越小，值越小。
    """
    try:
        a = np.asarray(y, dtype=float)
        a = a[np.isfinite(a)]
        if a.size < 2:
            return 0.0
        span = float(np.nanmax(a) - np.nanmin(a))
        if not np.isfinite(span) or span <= 0:
            return 0.0
        return float(np.sum(np.abs(np.diff(a)))) / span * max(200.0, float(height))
    except (ValueError, TypeError, FloatingPointError):
        return 0.0


def _aa_jump_px(y: np.ndarray, height: float) -> float:
    """满幅跨越段的总像素长度：抗锯齿真正贵在这些长段，不是细密小抖动。

    跟 ``_aa_path_px`` 的区别是只累加单步超过量程 ``_AA_JUMP_STEP`` 的段。
    细密小抖动（累积噪声，每步不到 2% 量程）总行程可能也很长，但每段只有
    亚像素位移，AA 光栅化很便宜；而 0↔360 这种满幅竖线一旦成百上千根铺满
    绘图区，AA 混合面积就是整块画布，实测能到 30 秒/帧。用"长段总长"做判据
    才能把两者分开——按"跳变点占比"分类会漏掉"大部分平稳、偶尔翻转"的数据
    （8.9 万点里约 1% 的点跨越，占比不够高，但照样 35 秒）。
    """
    try:
        a = np.asarray(y, dtype=float)
        a = a[np.isfinite(a)]
        if a.size < 2:
            return 0.0
        span = float(np.nanmax(a) - np.nanmin(a))
        if not np.isfinite(span) or span <= 0:
            return 0.0
        d = np.abs(np.diff(a))
        big = d[d > _AA_JUMP_STEP * span]
        return float(big.sum()) / span * max(200.0, float(height))
    except (ValueError, TypeError, FloatingPointError):
        return 0.0


def _jumpy_factor(y: np.ndarray) -> float:
    """按曲线是否"高频大幅跳变"选降采样因子。

    返回的因子只影响 peak 每像素取几个点；peak 本身保极值，所以跳变
    曲线的锯齿外观不变。
    """
    return (_JUMPY_DOWNSAMPLE_FACTOR if _is_jumpy(y, _JUMPY_MIN_POINTS)
            else _DOWNSAMPLE_FACTOR)

# ---- 游标显示效果（全局，绘图区顶部「游标」菜单可调；存进 settings.json）----
# vline     : 是否画竖直游标线
# readout   : 是否在交点旁显示读数框
# timeblock : 是否在横轴刻度行显示游标自己的时间块（与 A-B/时间点同款）
# scope     : "all" 所有子图联动 / "sub" 只在当前子图
CURSOR_CONFIG: dict[str, object] = {
    "vline": True, "readout": True, "timeblock": True, "scope": "all",
}


@lru_cache(maxsize=256)
def _dot_brush(color: str) -> object:
    """游标/读数圆点的笔刷，按颜色缓存。

    鼠标每移动一次都要给每个可见曲线配一个 brush。每次新建的话，
    pyqtgraph 的符号位图缓存（键里含 brush 对象）全部落到新建的 brush 上，
    于是每个点都现画一次 QImage——实测一次 setData 从 0.04ms 涨到 0.18ms，
    3×3 九个格子加起来就是能感觉到的拖影。
    """
    return pg.mkBrush(color)


def cursor_effects_on() -> bool:
    """三个可见效果是否至少开着一样。

    全关时圆点也没有意义（它标的是读数/竖线所指的那几个点），一并收起。
    """
    return any(bool(CURSOR_CONFIG.get(k, True))
               for k in ("vline", "readout", "timeblock"))


def set_cursor_config(**kw) -> None:
    """更新游标显示配置（只覆盖给的键）。"""
    for k, v in kw.items():
        if k in CURSOR_CONFIG:
            CURSOR_CONFIG[k] = v


def cursor_cfg() -> dict[str, object]:
    return CURSOR_CONFIG


def _ui_font(family: str = "", pt: int = 9,
             bold: bool = False, italic: bool = False) -> QFont:
    """构造带中文回退的 QFont，供刻度/标注等 Qt 文本用。"""
    f = QFont()
    f.setFamilies([family or _DEFAULT_FONT, _CJK_FALLBACK])
    f.setPointSize(max(6, pt))
    f.setBold(bold)
    f.setItalic(italic)
    return f


def _css_family(family: str = "") -> str:
    """富文本（轴标题/图例）的 font-family CSS 值，带宋体回退。"""
    return f'"{family or _DEFAULT_FONT}", "{_CJK_FALLBACK}"'


def base_font_pt(d: float) -> float:
    """字号基准（pt）随子图短边 d 线性增长——纯函数，便于脱离 GUI 验证。

    旧公式 ``1.15*d**0.34`` 且 15pt 封顶：小图全卡 7pt、2000px 以上封顶，
    大子图复制到 Word 后字偏小。改成斜率 0.005（每 200px 约 +1pt），
    下限 7pt、上限 24pt 只防超大屏极端值，正常尺寸区间严格线性。
    """
    return max(7.0, min(24.0, 6.4 + 0.005 * d))


def overlay_pt(d: float) -> float:
    """叠加层文字（文字标注/峰谷值）的字号基准：随子图短边 d **等比**走。

    刻度用 ``base_font_pt``：斜率 0.005，短边要 200px 才涨 1pt，240→1200px
    总共 7→12pt；叠加层再套一个 8pt 下限，于是 3×3 小图和单图看起来一样大，
    用户反复反馈"标注字不跟着子图变"。标注是注释不是坐标轴，按图幅等比更符合
    直觉：短边 520px 时约 10pt（和原来的手感一致），250px 约 4.8→6pt，
    1200px 约 23pt，同一批图缩放到不同大小后，字与图的相对比例保持不变。
    """
    return max(6.0, min(44.0, d / 52.0))


# ---------------------------------------------------------------- 主题色（会刷新）
_TOK = cvtheme.current_tokens()
AB_A = _TOK["AB_A"]
AB_B = _TOK["AB_B"]
ACCENT = _TOK["ACCENT"]
ANN_BORDER = _TOK["ANN_BORDER"]
AXIS_CHIP_BG = _TOK["AXIS_CHIP_BG"]
AXIS_CHIP_FG = _TOK["AXIS_CHIP_FG"]
BORDER = _TOK["BORDER"]
CURSOR = _TOK["CURSOR"]
DIM_LINE = _TOK["DIM_LINE"]
EVENT_COLOR = _TOK["EVENT_COLOR"]
GRID = _TOK["GRID"]
LEGEND_ALPHA = _TOK["LEGEND_ALPHA"]
LEGEND_BG = _TOK["LEGEND_BG"]
MARKER_OUTLINE = _TOK["MARKER_OUTLINE"]
PLOT_BG = _TOK["PLOT_BG"]
PLOT_FG = _TOK["PLOT_FG"]
PALETTE: list[str] = _TOK["PALETTE"]
_TOKEN_KEYS = ("AB_A", "AB_B", "ACCENT", "ANN_BORDER", "AXIS_CHIP_BG",
               "AXIS_CHIP_FG", "BORDER", "CURSOR", "DIM_LINE", "EVENT_COLOR",
               "GRID", "LEGEND_ALPHA", "LEGEND_BG", "MARKER_OUTLINE", "PLOT_BG",
               "PLOT_FG")


cvtheme.watch_tokens(globals(), _TOKEN_KEYS, palette=True)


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


def _handle_cursor_shape(sx: float, sy: float) -> Qt.CursorShape:
    """按"屏幕上的走向"选双向箭头光标（拖端点时指示可拉伸的方向）。

    (sx, sy) 是视口像素差，y 向下为正。必须用像素差而不是数据差：
    数据坐标里 x 跨 1000、y 跨 2 时，屏幕上一支 45° 的箭头会被算成接近水平。
    """
    if math.hypot(sx, sy) < 2.0:     # 几乎缩成一个点：四向都能拖
        return Qt.SizeAllCursor
    deg = math.degrees(math.atan2(sy, sx)) % 180.0
    if deg < 22.5 or deg >= 157.5:
        return Qt.SizeHorCursor
    if deg < 67.5:
        return Qt.SizeFDiagCursor    # "\"
    if deg < 112.5:
        return Qt.SizeVerCursor
    return Qt.SizeBDiagCursor        # "/"


class _ArrowItem(pg.GraphicsObject):
    """画布上的一支箭头：起点 (0,0) → 终点 (dx,dy)，坐标是数据坐标。

    作为单个可移动图元挂进 ViewBox，起点用 setPos 定在数据位置，终点偏移
    存在本地坐标里——这样整体移动只要改 setPos，和文字标注拖动完全一致。
    箭头头/线宽按屏幕像素恒定（用 painter 的世界变换反算数据比例），缩放时
    不会跟着数据坐标一起被拉长或缩没。终点命中用加粗的 shape，细线也好点。
    """

    HANDLE_PX = 4.4          # 端点手柄的半边长（屏幕像素，缩放不变）

    def __init__(self, x: float, y: float, color: str,
                 width: float = 2.0, head_px: float = 11.0) -> None:
        super().__init__()
        self.x, self.y = float(x), float(y)       # 终点相对起点的偏移(数据坐标)
        self.color = color
        self.width = float(width)
        self.head_px = float(head_px)
        self.selected = False
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setZValue(1000)

    def set_end(self, dx: float, dy: float) -> None:
        self.prepareGeometryChange()
        self.x, self.y = float(dx), float(dy)
        self.update()

    def set_selected(self, on: bool) -> None:
        if self.selected != bool(on):
            self.selected = bool(on)
            self.update()

    def set_metrics(self, width: float, head_px: float) -> None:
        """子图尺寸变了：线宽/头长跟着重设（和文字标注同比例）。"""
        if (abs(self.width - width) < 1e-3
                and abs(self.head_px - head_px) < 1e-3):
            return
        self.prepareGeometryChange()
        self.width, self.head_px = float(width), float(head_px)
        self.update()

    def boundingRect(self) -> QRectF:      # noqa: N802
        # 两端都留余量给箭头头和线宽；数据坐标下的 head 换算paint里做，这里
        # 给个保守的固定像素余量（按常见缩放，宁可包围盒大一点也不漏刷新）。
        x0, x1 = min(0.0, self.x), max(0.0, self.x)
        y0, y1 = min(0.0, self.y), max(0.0, self.y)
        pad = max(6.0, self.head_px)
        return QRectF(x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad)

    def endpoint_scene(self, which: str) -> QPointF:
        """端点（'tail' 起点 / 'head' 尖）的场景坐标，给拖动手柄做命中。"""
        local = QPointF(0.0, 0.0) if which == "tail" else QPointF(self.x, self.y)
        return self.mapToScene(local)

    def set_head_scene(self, scene_pt: QPointF) -> None:
        """拖尖端：起点不动，只改方向与长度。"""
        local = self.mapFromScene(scene_pt)
        self.set_end(local.x(), local.y())

    def set_tail_scene(self, scene_pt: QPointF) -> None:
        """拖尾端：尖不动，整支反向伸缩（等于平移起点后重算终点）。"""
        tip = self.mapToScene(QPointF(self.x, self.y))
        parent = self.parentItem()
        self.setPos(parent.mapFromScene(scene_pt) if parent is not None else scene_pt)
        local = self.mapFromScene(tip)
        self.set_end(local.x(), local.y())

    def shape(self):                       # noqa: N802
        """命中轮廓：沿线加粗的笔迹，避免只有几像素的细线点不中。"""
        path = QPainterPath()
        path.moveTo(0.0, 0.0)
        path.lineTo(self.x, self.y)
        stroker = QPainterPathStroker()
        stroker.setWidth(max(10.0, self.head_px))
        return stroker.createStroke(path)

    def _data_per_px(self, p: QPainter) -> tuple[float, float]:
        """painter 世界变换下，1 屏幕像素≈多少数据单位（x/y 分别算）。"""
        tr = p.worldTransform()
        # 世界变换把本地(数据)坐标映射到设备(像素)；m11 是 x 方向像素/数据
        sx = abs(tr.m11())
        sy = abs(tr.m22())
        return (1.0 / sx if sx > 1e-12 else 1.0,
                1.0 / sy if sy > 1e-12 else 1.0)

    def paint(self, p: QPainter, *args) -> None:  # noqa: N802
        p.setRenderHint(QPainter.Antialiasing, True)
        dpx, dpy = self._data_per_px(p)
        col = QColor(ACCENT) if self.selected else QColor(self.color)
        lw = (self.width + (1.2 if self.selected else 0.0))
        pen = pg.mkPen(col, width=max(1, int(round(lw))))
        pen.setCapStyle(Qt.FlatCap)
        if (self.x ** 2 + self.y ** 2) <= 1e-24:
            p.setPen(pen)
            p.drawLine(QPointF(0.0, 0.0), QPointF(0.0, 0.0))
            return
        # 箭头头：整支在屏幕像素空间里算好，再换回数据坐标。
        # 早先沿数据坐标单位向量退缩、再用 x/y 各自的 dpx/dpy 张开：
        # x 跨 1000 而 y 跨 2 时，竖直箭头的头会被拉成一根细针（截图问题）。
        # 这里先把方向转成屏幕向量，头部长度/张角就都是像素各向同性的。
        tip_sx, tip_sy = self.x / dpx, self.y / dpy
        slen = math.hypot(tip_sx, tip_sy)
        ux, uy = tip_sx / slen, tip_sy / slen
        # 极短的箭头不给它一个比自身还长的头，否则底边会翻到起点外面
        head = min(self.head_px, slen * 0.92)
        bx = tip_sx - head * ux
        by = tip_sy - head * uy
        hw = head * 0.42
        # 杆：画到三角底边为止，尖头由实心三角封口（不会从尖上戳出来）
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(0.0, 0.0), QPointF(bx * dpx, by * dpy))
        # 实心三角：底边两端在屏幕空间按垂向量张开，再换回数据坐标。
        # 必须用 QPainterPath 填充——同一组点在 painter 有非平凡世界变换时
        # 交给 drawPolygon(QPolygonF) 会画出巨大的错位色块（实测），
        # fillPath 才稳定。
        tip_pt = QPointF(self.x, self.y)
        b1 = QPointF((bx - hw * uy) * dpx, (by + hw * ux) * dpy)
        b2 = QPointF((bx + hw * uy) * dpx, (by - hw * ux) * dpy)
        tri = QPainterPath()
        tri.moveTo(tip_pt)
        tri.lineTo(b1)
        tri.lineTo(b2)
        tri.closeSubpath()
        # 同色细描边，把实心面的锯齿边压平。
        # 必须用 mkPen（cosmetic 笔，宽度=像素）；直接 QPen(col, 0.9) 的宽度
        # 会被当成数据单位，在 ViewBox 缩放下放大成几十像素粗。
        p.setPen(pg.mkPen(col, width=1.0))
        p.fillPath(tri, pg.mkBrush(col))
        if self.selected:
            self._paint_handles(p, col, dpx, dpy)

    def _paint_handles(self, p: QPainter, col: QColor,
                       dpx: float, dpy: float) -> None:
        """两端各画一个小方块手柄（屏幕像素恒定大小）。

        选中才画：未选中时箭头保持干净，只靠悬停光标提示"可以拖"。
        白底 + 同色描边是示意图里锚点的常规画法，深浅两个主题都看得清。
        """
        hp = self.HANDLE_PX
        p.save()
        p.setBrush(QColor(255, 255, 255, 235))
        # cosmetic 笔：1.2 是像素宽度。非 cosmetic 的 QPen 在这里会被按
        # 数据单位放大（实测 2200 倍宽的一坨蓝块），手柄就成色块了。
        p.setPen(pg.mkPen(col, width=1.2))
        for cx, cy in ((0.0, 0.0), (self.x, self.y)):
            p.drawRect(QRectF(cx - hp * dpx, cy - hp * dpy,
                              2.0 * hp * dpx, 2.0 * hp * dpy))
        p.restore()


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
    """日期轴：关掉刻度线时不留零长度小方块；月末日号不与月份标签贴字。"""

    def tickStrings(self, values, scale, spacing):      # noqa: N802 (pyqtgraph 接口)
        texts = super().tickStrings(values, scale, spacing)
        # pyqtgraph 的 MONTH_DAY_ZOOM_LEVEL 用两级刻度：月初画 "%b"（Aug），
        # 每天画 "%d"。月末那天（如 31）紧挨着下月初的 "Aug"，小图上就粘成
        # "3Aug"。把紧邻月初的日号留空——月份标签本身已经标出了这一天。
        spec = next((s for s in getattr(self.zoomLevel, "tickSpecs", ())
                     if s.spacing == spacing), None)
        if spec is None or getattr(spec, "format", "") != "%d":
            return texts
        out = []
        for v, text in zip(values, texts):
            try:
                d = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
                    seconds=float(v))
                nxt = d + timedelta(days=1)
            except (ValueError, OverflowError, OSError):
                out.append(text)
                continue
            # 次日跨月 ⇒ 这是月末，日号让位给下月初的月份标签
            out.append("" if (nxt.month != d.month) else text)
        return out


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
    fonts_refit = Signal()                              # 字号按新尺寸重排完（轴宽需重算）

    def __init__(self, parent: QWidget | None = None) -> None:
        # 用自定义 ViewBox：左键框选缩放、右键拖动平移（见 RubberViewBox）
        super().__init__(parent=parent, viewBox=RubberViewBox())
        self.setFocusPolicy(Qt.StrongFocus)
        self.setBackground(PLOT_BG)
        self._plot = self.getPlotItem()
        # 埋点：开着 profile 时给真正的绘制入口包计时；关着时零开销。
        # ViewBox.paint 只画边框，曲线在 PlotDataItem.paint，见
        # _install_paint_probes()。实例级这层只统计本画布的边框绘制。
        if cvprof.is_enabled():
            _install_paint_probes()
            _vb = self._plot.vb
            _orig_paint = _vb.paint

            def _timed_vb_paint(p, *a, _orig=_orig_paint, **k):
                with cvprof.span("ViewBox.paint"):
                    return _orig(p, *a, **k)

            _vb.paint = _timed_vb_paint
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
        # 高频跳变曲线（航向角 0↔360）走 QPainter 的抗锯齿路径实测
        # 500~700ms/帧，关掉后 3~7ms/帧。_jumpy_keys 是加载时按全量数据
        # 标记的候选列；_no_aa 是"当前窗口下是否关锯齿"，缩放停下后对候选
        # 列按窗口重判（可能一条曲线前半跳变、后半平滑，逐区段开/关）。
        self._jumpy_keys: set[str] = set()
        # 只有噪声型平滑的曲线才用 mean 降采样；其余（含跳变、方波）用 peak。
        self._mean_ds: set[str] = set()
        # key -> 当前可见窗口内的点数：降采样的开关按它判（见 _DS_MIN_POINTS）。
        # 加载/换数据时先填全量点数，缩放停下后由 _rejudge_window_ds 刷新。
        self._ds_win_pts: dict[str, int] = {}
        # 视图是否已经定过范围（首次自动量程之后才为 True）。没定的画布
        # viewRange 还是 (0,1) 的默认值，按它数点数会数出一个假的小数目。
        self._range_ready = False
        self._no_aa: dict[str, bool] = {}
        # 当前走"按列自绘"的曲线（见 _fast_curve_paint）。只对满幅列占比
        # 够高的曲线启用，判据在 _rejudge_fast 里按窗口重算。
        self._fast_keys: set[str] = set()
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
        # 箭头绘制模式：右键菜单触发后，下一次画布左键按下=起点、拖动=预览、
        # 松手=落定。预览图元临时挂 viewBox，落定后转成正式 _ann_items 条目。
        self._arrow_pending = False
        self._arrow_draw_entry: dict | None = None
        self._arrow_start: tuple[float, float] | None = None
        # 拖箭头端点：(条目, "head"/"tail")；按下时优先于整支平移
        self._arrow_handle_drag: tuple[dict, str] | None = None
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
        # 频谱子图：横轴是单调的频率（不像航迹的空速/高度那样来回折返）。
        # 频谱也要画竖直游标、按统一 x 取点，读数框贴在同一条竖线上。
        self._is_spectrum = False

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

        # 游标自己的时间块：贴在横轴刻度行，和 A-B / 时间点的时刻块同款
        # （同样的锚点、字号、底色、z 值）。早先放在竖线顶端，位置既不合群，
        # 又因为 ViewBox 会裁子项而整块被裁掉、根本看不见。
        self._time_chip = pg.TextItem(
            "", anchor=(0.5, 0.0), fill=_alpha_brush(AXIS_CHIP_BG, 245))
        self._time_chip.setZValue(60)
        self._time_chip.setVisible(False)
        self.scene().addItem(self._time_chip)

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

        # 游标更新只走 viewport 的 eventFilter（见 eventFilter 的 MouseMove 分支），
        # 不再连 scene().sigMouseMoved——两个入口对同一次移动各算一遍读数、
        # 各刷一遍跨子图联动，曲线密集时就是肉眼可见的卡顿。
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
        # auto_yfit 关掉后就不跟进（菜单「显示方式 → 取消自动缩放纵轴范围」）。
        self.auto_yfit = True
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
        # 尺寸变化后按比例重排字号：字号随子图短边走，拖拽/最大化时
        # 要重新 apply_style 才会更新刻度/标题/标注字号（节流 120ms）
        self._font_refit_timer = QTimer(self)
        self._font_refit_timer.setSingleShot(True)
        self._font_refit_timer.setInterval(120)
        self._font_refit_timer.timeout.connect(self._refit_fonts)
        # 标记点数预算：视野一变就排队数点，手停再算一趟（同 yfit 节奏）
        self._mark_budget_ok = True
        self._mark_timer = QTimer(self)
        self._mark_timer.setSingleShot(True)
        self._mark_timer.setInterval(140)
        self._mark_timer.timeout.connect(self._sync_mark_budget)
        # 降采样开关按"窗口内点数"判（见 _DS_MIN_POINTS）：程序化改视野
        # （自动量程、A/B 区间、重置视图）不走缩放忙碌态，得自己攒一次重判；
        # 拖动中不断重启，等手停 200ms 才落地，不占帧。
        self._ds_timer = QTimer(self)
        self._ds_timer.setSingleShot(True)
        self._ds_timer.setInterval(200)
        self._ds_timer.timeout.connect(self._apply_window_ds)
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
    @cvprof.timed('_on_x_range')
    def _on_x_range(self, _vb, rng) -> None:
        # 有了真实范围，之后 set_curve 才能按窗口数点数判降采样
        self._range_ready = True
        if not self._busy:
            self._ds_timer.start()
        self.range_changed.emit(self, "x", float(rng[0]), float(rng[1]))
        self._sync_ticks("x")
        self._refresh_grids()
        self._arm_extreme_remark()
        self._arm_mark_budget()      # 视野里点数变了，标记该不该画要重新判断
        # 时间点那一列（名字/读数/时刻块）跟着竖线的像素位置走，X 缩放后重排
        self._refresh_event_label_y()

    @cvprof.timed('_on_y_range')
    def _on_y_range(self, _vb, rng) -> None:
        # 纵轴量程会改变"满幅列"的判定（同一列跨 50% 量程才算满幅），所以
        # 只缩纵轴也要让自绘重判跑一次，跟横轴共用同一个防抖。
        if not self._busy:
            self._ds_timer.start()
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

    @cvprof.timed('_mark_busy')
    def _mark_busy(self) -> None:
        """进入"正在缩放"状态：关抗锯齿（渲染快 3~4 倍），停掉参考线广播。"""
        self._busy_timer.start()
        if self._busy:
            return
        self._busy = True
        self._set_curves_antialias(False)
        self._set_curves_downsample(False)

    @cvprof.timed('wheelEvent')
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
                    # 单独处理按下/松开，移动根本没进来）。注意这里传的是
                    # 场景坐标：_on_mouse_moved 要拿它跟绘图区矩形比、再换算成
                    # 数据坐标，viewport 坐标遇到滚动/边距会整体偏掉。
                    self._on_mouse_moved(self.mapToScene(ev.position().toPoint()))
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

    @cvprof.timed('_end_busy')
    def _end_busy(self) -> None:
        if not self._busy:
            return
        self._busy = False
        self._rejudge_window_aa()
        self._rejudge_window_ds()
        self._set_curves_antialias(True)
        self._set_curves_downsample(True)
        if getattr(self, "_grid_dirty", False):
            self._grid_dirty = False
            self._update_grids()

    @cvprof.timed('_rejudge_window_aa')
    def _rejudge_window_aa(self) -> None:
        """缩放停下后，按当前窗口重判每条曲线的抗锯齿。

        判据是"窗口内满幅跨越段的总像素长度"（见 _aa_jump_px），不是点数、
        也不是"跳变点占比"。用占比分类会漏掉"大部分平稳、偶尔翻转"的数据：
        8.9 万点里只有 1% 的点跨越，占比不够高，判不成跳变曲线，抗锯齿就
        一直开着，实测 35 秒/帧（peak 降采样也救不了，因为它只减点数不减
        满幅竖线）。所以这里不再只看 _jumpy_keys，所有曲线都过一遍。

        航向角这类曲线可能前半满幅跳变、后半平滑：窗口内只剩几次跨越时
        判据不触发，抗锯齿放开，恢复平滑观感；密集跳变段继续关掉。
        """
        if not self._curves:
            return
        try:
            xr = self._plot.vb.viewRange()[0]
            x0, x1 = float(xr[0]), float(xr[1])
        except (AttributeError, IndexError, TypeError, ValueError):
            return
        try:
            h = float(self._plot.vb.height())
        except (AttributeError, TypeError, ValueError):
            h = 400.0
        for key in self._curves:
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
                i0 = int(np.searchsorted(xs, x0, side="left"))
                i1 = int(np.searchsorted(xs, x1, side="right"))
                wy = ys[i0:i1]
            else:
                win = (xs >= x0) & (xs <= x1)
                wy = ys[win]
            self._no_aa[key] = _aa_jump_px(wy, h) > _AA_PATH_PX_LIMIT

    def _view_x_span(self) -> tuple[float, float] | None:
        """当前视图的 x 区间；拿不到（还没建好/退化）就返回 None。"""
        try:
            xr = self._plot.vb.viewRange()[0]
            x0, x1 = float(xr[0]), float(xr[1])
        except (AttributeError, IndexError, TypeError, ValueError):
            return None
        if not (np.isfinite(x0) and np.isfinite(x1)) or x1 <= x0:
            return None
        return x0, x1

    def _count_in_span(self, key: str, xs: np.ndarray,
                       x0: float, x1: float) -> int:
        """某条曲线落在 [x0, x1] 里的点数；折返横轴用掩码数，不能二分。"""
        if self._xsorted.get(key, False):
            i0 = int(np.searchsorted(xs, x0, side="left"))
            i1 = int(np.searchsorted(xs, x1, side="right"))
            return max(0, i1 - i0)
        return int(np.count_nonzero((xs >= x0) & (xs <= x1)))

    @cvprof.timed('_rejudge_window_ds')
    def _rejudge_window_ds(self) -> None:
        """缩放停下后，按当前窗口内的点数与形态重判每条曲线的降采样。

        和抗锯齿重判同一时机（_end_busy），不挂在 range 变化上：那是每帧都
        走的路径，几百万点按掩码数一遍并不便宜。窗口点数少于 _DS_MIN_POINTS
        时 _ds_method 会返回 None，_set_curves_downsample 随即把降采样关掉。

        形态（mean / peak / 跳变）也必须在这里重判，不能只信 setData 那次
        的全量结论——见 _rejudge_window_kind。

        视图还没定过范围（刚建画布、首次自动量程之前）就直接返回：那时
        viewRange 还是 (0,1)，按它数只会数出一个假的"几个点"，把大数据
        误判成小数据。
        """
        if not self._range_ready:
            return
        span = self._view_x_span()
        if span is None:
            return
        x0, x1 = span
        for key in self._curves:
            pair = self._data.get(key)
            if pair is None:
                self._ds_win_pts.pop(key, None)
                continue
            xs = pair[0]
            if xs.size == 0:
                self._ds_win_pts[key] = 0
                continue
            self._ds_win_pts[key] = self._count_in_span(key, xs, x0, x1)
            self._rejudge_window_kind(key, xs, x0, x1)
        self._rejudge_fast()

    def _rejudge_window_kind(self, key: str, xs: np.ndarray,
                             x0: float, x1: float) -> None:
        """按当前窗口里的数据形态重判 peak / mean 与"跳变曲线"标记。

        setData 那次判的是全量：一条 8.9 万点的平滑曲线，只要有几十个毛刺
        （占比过 ``_DS_SMOOTH_RATIO``）或一处台阶，整条就被钉成 peak。而
        peak 每列固定输出 (max, min)——哪怕输入是完美斜线，出来也是
        ``1,0,2,1,3,2`` 的等距锯齿，幅度等于一列的数据跨度（陡坡上就是
        好几个像素）。用户放大到本来平滑的一段，看见的自然是一排锯齿，
        还以为是"降采样没关掉"。

        所以判据跟着窗口走：窗口里干净就走 mean（每列取均值，斜线照样是
        斜线）；窗口里真有密集跳变/台阶才 peak。缩放中不判——那会儿走
        subsample，手停后 _set_curves_downsample 会按新结论落地。
        """
        ys = self._disp.get(key)
        if ys is None:
            pair = self._data.get(key)
            ys = None if pair is None else pair[1]
        if ys is None:
            return
        ys = np.asarray(ys, dtype=float)
        n = min(xs.size, ys.size)
        if n == 0:
            return
        ys = ys[:n]
        if self._xsorted.get(key, False):
            i0 = int(np.searchsorted(xs, x0, side="left"))
            i1 = int(np.searchsorted(xs, x1, side="right"))
            wy = ys[i0:i1]
        else:
            wy = ys[(xs[:n] >= x0) & (xs[:n] <= x1)]
        if wy.size < 2:
            return
        wy = wy[np.isfinite(wy)]
        if wy.size < 2:
            return
        # 两次判据共用一次 diff：50 万点八条曲线分开算要 130ms，手停会顿一下。
        span = float(wy.max() - wy.min())
        d = np.abs(np.diff(wy))
        fac = (_JUMPY_DOWNSAMPLE_FACTOR
               if _is_jumpy(wy, _JUMPY_MIN_POINTS, d, span)
               else _DOWNSAMPLE_FACTOR)
        if fac < 1.0:
            self._jumpy_keys.add(key)
            self._mean_ds.discard(key)
        else:
            self._jumpy_keys.discard(key)
        item = self._curves.get(key)
        if item is not None and item.opts.get("autoDownsampleFactor") != fac:
            # 因子跟着形态走：密集跳变用激进因子压点数，平滑曲线维持默认。
            item.opts["autoDownsampleFactor"] = fac
        if fac < 1.0 or wy.size < _DS_MIN_POINTS:
            # 跳变曲线一律 peak；点数不到阈值则压根不降采样，两种方法都不
            # 落地，形态结论留着（_ds_kind 在别处读到时才不至于自相矛盾）。
            return
        if _is_noise_only(wy, self._ncols(), d, span):
            self._mean_ds.add(key)
        else:
            self._mean_ds.discard(key)

    def _ncols(self) -> int:
        """当前绘图区的像素列数；拿不到（还没建好）返回 0，由判据自行粗估。"""
        try:
            return int(self._plot.vb.width())
        except (AttributeError, TypeError, ValueError):
            return 0

    def _fast_ratio(self, key: str) -> float:
        """当前窗口里"真正的满幅列"占全部像素列的比例（判要不要按列自绘）。

        满幅列要同时满足两条：

        1. 列内极差超过纵轴量程一半——这一列在屏幕上是从顶到底的一根竖条；
        2. 列内中段几乎没有点（见 ``_col_mid_frac``）——点只在两端成簇。

        只看第一条会把正弦/斜坡也放进来：点数远多于像素列时，连续曲线一列
        也跨掉大半个量程，但它是均匀铺开的，画成竖条就成了一排梳齿。跳变
        曲线一列里只有 0↔360 两簇，中段空着，那才是 drawPath 折返爆炸的
        形态。
        """
        pair = self._data.get(key)
        arr = self._disp.get(key)
        if pair is None or arr is None:
            return 0.0
        brk = self._breaks.get(key)
        if brk is not None and len(brk):
            # 有断点的曲线按列聚合会把断点两侧接成一笔假线，paint 里也会
            # 退回原实现；那就别切自绘，省得白关降采样还更慢。
            return 0.0
        xs = np.asarray(pair[0], dtype=float)
        ys = np.asarray(arr, dtype=float)
        n = min(xs.size, ys.size)
        if n < _FAST_MIN_POINTS:
            return 0.0
        span = self._view_x_span()
        if span is None:
            return 0.0
        x0, x1 = span
        try:
            y0, y1 = (float(v) for v in self._plot.vb.viewRange()[1])
        except (AttributeError, IndexError, TypeError, ValueError):
            return 0.0
        if not (np.isfinite(y0) and np.isfinite(y1)) or y1 <= y0:
            return 0.0
        xs, ys = xs[:n], ys[:n]
        if self._xsorted.get(key, False):
            i0 = int(np.searchsorted(xs, x0, side="left"))
            i1 = int(np.searchsorted(xs, x1, side="right"))
            xs, ys = xs[i0:i1], ys[i0:i1]
        else:
            win = (xs >= x0) & (xs <= x1)
            xs, ys = xs[win], ys[win]
        if xs.size < _FAST_MIN_POINTS:
            return 0.0
        ok = np.isfinite(xs) & np.isfinite(ys)
        if not ok.all():
            xs, ys = xs[ok], ys[ok]
            if xs.size < _FAST_MIN_POINTS:
                return 0.0
        try:
            w = int(self._plot.vb.width())
        except (AttributeError, TypeError, ValueError):
            w = 0
        # 画布很窄时一列要摊上百个点，任何曲线都会被数成"满幅"；真实窗口的
        # 绘图区不会只有这么点宽，小于这个值干脆不判。
        if w < _FAST_MIN_COLS:
            return 0.0
        cols, lo, hi, starts, counts = _col_minmax(xs, ys, x0, x1, w)
        if cols.size == 0:
            return 0.0
        full = (hi - lo) > 0.5 * (y1 - y0)
        if not full.any():
            return 0.0
        mid = _col_mid_frac(ys, starts, counts, lo, hi)
        return float(np.mean(full & (mid < 0.30)))

    def _apply_fast(self, key: str, on: bool) -> None:
        """把一条曲线切到/切离"按列自绘"。

        切过去时顺手关掉 pyqtgraph 的降采样：自绘每帧自己按列取 min/max，
        再叠一层 peak 只是白算，而且 mean 会把列内极值抹掉——那正是自绘
        要保的东西。缩放中的 subsample 同理由 _set_curves_downsample 跳过。
        """
        if on == (key in self._fast_keys):
            return
        item = self._curves.get(key)
        curve = getattr(item, "curve", None) if item is not None else None
        if curve is None:
            return
        if on:
            self._fast_keys.add(key)
            _patch_fast_paint(curve, True)
            item.setDownsampling(auto=False)
        else:
            self._fast_keys.discard(key)
            _patch_fast_paint(curve, False)
            self._apply_ds_method(key)
        curve.update()

    @cvprof.timed('_rejudge_fast')
    def _rejudge_fast(self) -> None:
        """按当前窗口重判每条曲线要不要切到按列自绘。

        跟降采样/抗锯齿重判同一时机（缩放停下、程序化改视野后的防抖），不挂
        在 range 变化上：这里每条曲线都要按列聚合一次，几十万点就是几十毫秒，
        每帧跑不起。放大到局部后满幅列占比自然掉下来，会自动切回折线。
        """
        if not self._curves:
            return
        for key, item in self._curves.items():
            if not item.isVisible():
                self._apply_fast(key, False)
                continue
            if (self._ds_points(key) > _FAST_PROBE_MAX
                    and not self._no_aa.get(key, False)):
                # 百万点的平滑数据：没有满幅竖线，探一次要 40ms 不值得
                self._apply_fast(key, False)
                continue
            self._apply_fast(key, self._fast_ratio(key) >= _FAST_FULL_RATIO)

    def _apply_window_ds(self) -> None:
        """_ds_timer 到期：按窗口点数重判并落地降采样开关。

        拖动/缩放期间不动（那会儿要的是 subsample 快速路径），手停后由
        _end_busy 走同一套逻辑。
        """
        if self._busy:
            return
        self._rejudge_window_aa()
        self._rejudge_window_ds()
        self._set_curves_antialias(True)
        self._set_curves_downsample(True)

    def is_busy(self) -> bool:
        return self._busy

    @cvprof.timed('_set_curves_antialias')
    def _set_curves_antialias(self, on: bool) -> None:
        """on=True 恢复成全局默认（通常开着），False 走快速路径。"""
        want = bool(pg.getConfigOption("antialias")) if on else False
        for key, item in self._curves.items():
            # _no_aa 由 _rejudge_window_aa 按当前窗口维护：跳变段保持关
            # （满幅锯齿抗锯齿光栅化 500~700ms/帧），平滑段放开恢复观感。
            aa = False if self._no_aa.get(key, False) else want
            item.opts["antialias"] = aa
            curve = getattr(item, "curve", None)
            if curve is not None:
                curve.opts["antialias"] = aa
                curve.update()
            sc = getattr(item, "scatter", None)
            if sc is not None:
                sc.opts["antialias"] = aa
                sc.update()

    def _enforce_aa(self, key: str) -> None:
        """setData 会重置 pyqtgraph 的 opts；喂完数据后按 _no_aa 补回关锯齿。

        加载/切数据时 _no_aa 还是全量判定值；缩放后的窗口重判走
        _set_curves_antialias，不经这里。
        """
        if not self._no_aa.get(key, False):
            return
        item = self._curves.get(key)
        if item is None:
            return
        item.opts["antialias"] = False
        curve = getattr(item, "curve", None)
        if curve is not None:
            curve.opts["antialias"] = False
        sc = getattr(item, "scatter", None)
        if sc is not None:
            sc.opts["antialias"] = False

    def _ds_kind(self, key: str) -> str:
        """真要降采样时用哪种方法（不管开不开）。

        peak 每像素列只留最高/最低点并连成一笔：曲线点数远多于像素列时，
        逐点的小抖动会变成一列列竖直短棒，缩小时看着像细密毛边（放大到每列
        只剩一个点才消失）。噪声型平滑曲线改用 mean——每列取均值，走势和线宽
        不变、竖棒没有。跳变曲线（航向角 0↔360）、方波/阶跃仍用 peak：mean
        会把列内的高低台阶平均成一条中线，台阶直接消失。
        """
        return "mean" if key in self._mean_ds else "peak"

    def _ds_points(self, key: str) -> int:
        """当前可见窗口内的点数（决定要不要降采样）。

        缓存由 _rejudge_window_ds 在缩放停下时刷新；刚喂完数据、还没重判过
        的曲线按全量点数算——视图范围这会儿可能还是旧的，按它判容易把百万
        点曲线误判成"只有几个点"而关掉降采样。
        """
        n = self._ds_win_pts.get(key)
        if n is not None:
            return n
        arr = self._disp.get(key)
        return 0 if arr is None else int(arr.size)

    def _ds_method(self, key: str) -> str | None:
        """静态视图该用哪种降采样；None = 不降采样、画全量。

        点数少时不降采样（几毫秒就画完，还省掉竖棒/台阶这些有损处理）。
        跳变曲线例外：它全量画只是更慢，压点后视觉上还是同一块实心色块。
        走按列自绘的曲线也不降采样：它每帧自己按列取 min/max，pyqtgraph 再
        压一遍只是白算，而 mean 还会把列内极值抹掉（自绘正是靠极值画竖条）。
        """
        if key in self._fast_keys:
            return None
        if key not in self._jumpy_keys and self._ds_points(key) < _DS_MIN_POINTS:
            return None
        return self._ds_kind(key)

    def _ds_auto(self, key: str) -> bool:
        """该曲线静止时要不要开自动降采样：窗口点数够 + 横轴单调。"""
        return self._ds_method(key) is not None and bool(self._xsorted.get(key, False))

    def _apply_ds_method(self, key: str) -> None:
        """把该曲线的降采样策略落到 item 上；setData 重置 opts 后补一刀。"""
        item = self._curves.get(key)
        if item is None:
            return
        item.setDownsampling(auto=self._ds_auto(key), method=self._ds_kind(key))

    @cvprof.timed('_set_curves_downsample')
    def _set_curves_downsample(self, full: bool) -> None:
        """缩放中用 subsample（快），停下恢复各自的策略（见 _ds_method）。

        大数据/频谱线有几十万点，peak 下采样每帧要逐段比较取极值；拖动时
        先换 subsample（只按可见范围抽点），帧耗时明显下降。缩放中是临时
        状态，尖峰短暂不显示可接受；手停立即恢复，静止图不变。窗口点数没
        到阈值的曲线停下后干脆关掉降采样（画全量）。

        x 不单调的曲线（经纬度、空速这类折返）本来就不开自动降采样：
        autoDownsample 按"首尾差 / 点数"估步长，折返时步长接近 0，算出的
        倍数会大到把整条线抽空——那种曲线必须跳过，见 _apply_clip_policy。
        """
        for key, item in self._curves.items():
            if not self._xsorted.get(key, False):
                continue
            if key in self._fast_keys:
                # 自绘每帧按列聚合一次（8.9 万点约 4ms），比 subsample 还快，
                # 还保得住每列的极值；切成 subsample 反而抽掉极端点。
                continue
            want = self._ds_method(key) if full else "subsample"
            on = want is not None
            if (bool(item.opts.get("autoDownsample")) == on
                    and (not on or item.opts.get("downsampleMethod") == want)):
                continue
            item.setDownsampling(auto=on, method=want or self._ds_kind(key))

    def _apply_clip_policy(self, key: str) -> None:
        """按 x 是否单调决定 clipToView / 自动降采样。

        pyqtgraph 这两个优化都写死了"x 递增"：clipToView 用二分找可视区间
        （源码注释原话 "clip-to-view always presumes that x-values are in
        increasing order"），autoDownsample 用首尾差估点距。经纬度、空速、
        姿态角这类曲线 x 会来回折返，于是：

        - 放大到局部时二分切出一段空/极短的区间 → 整条线凭空消失，缩回去
          又出现（用户报的就是这个）；
        - 步长估成接近 0 → 降采样倍数极大 → 抽完只剩几个点。

        单调的曲线照旧走这两条快路；不单调的关掉，老老实实画全量。
        """
        item = self._curves.get(key)
        if item is None:
            return
        ordered = bool(self._xsorted.get(key, False))
        if bool(item.opts.get("clipToView")) != ordered:
            item.setClipToView(ordered)
        want = self._ds_method(key) if ordered else None
        on = want is not None
        if (bool(item.opts.get("autoDownsample")) != on
                or (on and item.opts.get("downsampleMethod") != want)):
            item.setDownsampling(auto=on, method=want or self._ds_kind(key))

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

    @cvprof.timed('paintEvent')
    def paintEvent(self, ev) -> None:        # noqa: N802
        super().paintEvent(ev)
        cvprof.checkpoint('after super.paintEvent')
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
        tick_font = _ui_font(self._style.font_family, self.eff_font_pt(),
                             self._style.font_bold, self._style.font_italic)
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
        """相对字号的基准（pt）：严格随子图短边线性增长。"""
        return base_font_pt(max(120, min(self.width(), self.height())))

    def _overlay_pt(self) -> float:
        """叠加层字号基准（pt）：按短边等比，比刻度变化明显。

        再兜一个下限——不小于刻度字号：3×3 小图里标注不该比坐标轴数字还小。
        """
        d = max(120, min(self.width(), self.height()))
        return max(self._base_font_pt(), overlay_pt(d))

    def _arrow_metrics(self) -> tuple[float, float]:
        """箭头线宽/头长（屏幕像素）：与叠加层字号同比例，避免一个大一个小。

        改成实心三角后头长要占位：原来 1.05×字号时头只有 10px 出头，实心
        三角小得看不出形状，像"细线带个小尖"。现在按 1.5×字号给头、0.24×
        字号给杆，520px 短边约 15px 头 / 2.4px 杆，和正文标注是同一视觉量级。
        """
        ov = self._overlay_pt()
        return (max(1.4, min(7.0, ov * 0.24)),
                max(7.0, min(42.0, ov * 1.55)))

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
        tick_font = _ui_font(style.font_family, self.eff_font_pt(),
                             style.font_bold, style.font_italic)

        # 轴线宽固定 1px（细线）：原先随子图尺寸在 1.0~2.6 间变，首帧缓存
        # 未刷新时会画出粗轴、缩放后才恢复（第2/12条）。轴是边框，恒定细线
        # 既消除跳变，也让 3×3 与单图的观感一致。曲线/标记线宽仍随尺寸走。
        axis_lw = 1.0
        # 刻度文字与轴的间距随字号缩放（写死 3px 时，大字号下数字会挤到轴/标题）。
        tick_offset = max(3, round(self.eff_font_pt() * 0.35))
        for side in ("left", "bottom"):
            ax = self._plot.getAxis(side)
            # 日期轴的月/日/时是多级文字（maxTextLevel 掐成 0 会一个都不显示）；
            # 数值轴和北京时间轴只有一级，保持 0 免得次刻度也标数字。
            date_axis = (isinstance(ax, pg.DateAxisItem)
                         and not isinstance(ax, _ClockAxisItem))
            ax.setStyle(tickFont=tick_font, tickTextOffset=tick_offset,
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
            "font-family": _css_family(style.font_family),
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
        self._restyle_overlay_fonts()  # 竖线时刻/读数、标注、峰谷值字号跟样式

    def _restyle_overlay_fonts(self) -> None:
        """按当前有效字号重刷叠加层文字（改字号/换样式后必须调）。

        这些文字是 TextItem 的 HTML，改了 style 不会自动重渲染，得重新
        setHtml。颜色留给 refresh_theme 管，这里只更新字号/字体那部分。
        """
        # 时间点竖线的时刻块
        size = max(7, self.eff_font_pt() - 1)
        fam_css = _css_family(self._style.font_family)
        for entry in getattr(self, "_event_items", []):
            ax = entry.get("axis")
            if ax is not None and "x" in entry:
                ax.setHtml(
                    f"<span style='font-family:{fam_css}; font-size:{size}pt; "
                    f"color:{AXIS_CHIP_FG}'>{self._ab_fmt_x(entry['x'])}</span>")
        # 文字标注
        for entry in getattr(self, "_ann_items", []):
            lab = entry.get("label")
            if lab is not None:
                lab.setHtml(self._ann_html(entry["ann"]))
            elif hasattr(entry.get("group"), "set_metrics"):
                # 箭头：线宽/头长跟文字标注同比例缩放，别一个大一个小
                entry["group"].set_metrics(*self._arrow_metrics())
        # 峰谷值文字块：开着就按新字号重建
        if getattr(self, "_extremes_on", False):
            self.mark_extremes()

    def _refit_fonts(self) -> None:
        """尺寸稳定后按新短边重排字号：刻度/标题/标注/极值一起更新。"""
        if not self.isVisible():
            return
        self.apply_style(self._style)
        self.fonts_refit.emit()   # 字号变了，轴宽要按新字号重算

    def resizeEvent(self, ev) -> None:  # noqa: N802
        super().resizeEvent(ev)
        # 字号随短边变：排队重排（节流，避免拖拽时每帧 apply_style）
        if getattr(self, "_font_refit_timer", None) is not None:
            self._font_refit_timer.start()

    def refresh_theme(self) -> None:
        """切主题后就地重刷：底色、坐标轴、图例、标记、标注与读数框。

        曲线颜色刻意不动——那是数据的身份，不属于界面主题；只有底色、文字、
        辅助线与方框跟着换。否则每换一次主题，用户认曲线的颜色就全乱了。
        """
        self.setBackground(PLOT_BG)
        self.apply_style(self._style)        # 轴笔/字色、网格、框线、标题、曲线笔
        self._legend.setLabelTextColor(QColor(PLOT_FG))
        # pyqtgraph 的 setLabelTextColor 只是把 color 记进 label.opts，不会重设
        # HTML——图例文字的实际颜色是 setText 那一刻写死的。不补这一句，切到
        # 暗色后图例仍是深色字，看着"没跟着主题走"。
        for _sample, _lab in self._legend.items:
            _lab.setText(_lab.text)
        self._legend.setBrush(_alpha_brush(LEGEND_BG, LEGEND_ALPHA))
        self._legend.setPen(pg.mkPen(BORDER, width=1))
        self._dots.setPen(pg.mkPen(MARKER_OUTLINE, width=1.5))
        self._refresh_vline_pens()
        # 清空悬停读数的 HTML 缓存：配色变了，下次悬停要按新色重建。
        for lab in self._hover_labels.values():
            if hasattr(lab, "_last_html"):
                delattr(lab, "_last_html")
        # 游标时间块：底色跟着主题走，缓存也要清（否则字色停在旧主题）
        if getattr(self, "_time_chip", None) is not None:
            self._time_chip.fill = _alpha_brush(AXIS_CHIP_BG, 245)
            if hasattr(self._time_chip, "_last_html"):
                delattr(self._time_chip, "_last_html")
            # 正在显示就当场按新配色重画：光清缓存要等下一次鼠标移动，
            # 切主题那一刻它会停在旧字色上。
            if self._time_chip.isVisible():
                self._sync_time_chip(float(getattr(self._time_chip, "_last_x", 0.0)))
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
                ax.update()
        # 文字标注：选中态保留强调色边框；箭头只更新选中外观和颜色
        for entry in self._ann_items:
            sel = entry is self._selected_ann
            if entry.get("kind") == "arrow":
                item = entry["group"]
                item.color = entry["ann"].color
                item.set_selected(sel)
                continue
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
        """标记竖线统一线宽（px）。

        同一绘图区的所有格子必须用一个宽度，否则 3×3 下各格短边不同，
        时间点竖线就会粗细不一。区级 PlotArea 在布局/缩放后算好一个值
        塞进 ``_shared_vline_lw``；没有（单格子/尚未下发）时才退回按本格算。
        """
        shared = getattr(self, "_shared_vline_lw", None)
        if shared is not None:
            return max(1.2, float(shared))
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
            # hoverPen 也要跟着刷：以前只在 set_events 建线时按当时的尺寸设过
            # 一次，布局变化后常态线宽变了、hover 加粗却还是旧值，观感粗细不一。
            entry["line"].setHoverPen(
                pg.mkPen(col, width=lw * 1.8, dash=[9, 6]))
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

    def _nice_major(self, span: float, length_px: float) -> float:
        """按视野跨度与像素长度挑"好看"的主刻度间距（1/2/2.5/5 ×10^k）。

        每刻度最小间距随字号走：标签字号越大数字越宽，间距太小会重叠（第17条）。
        下限 48px 兼顾小尺寸子图别太疏；大字号按约 5.5 倍字宽放大防重叠。
        """
        if not np.isfinite(span) or span <= 0 or length_px <= 0:
            return 0.0
        # 下限 80→48px：解决小尺寸子图刻度过疏（300px 轴/默认字号原本只画 2 个
        # 刻度）。系数同步 8→5.5：字号下限 6pt 时 eff*8=48，若保留 ×8 则下限
        # 改动完全无效；5.5 让下限在常见字号真起作用，大字号仍随字号加大防重叠。
        min_gap = max(48.0, self.eff_font_pt() * 5.5)
        target = max(2.0, length_px / min_gap)   # 每 min_gap 像素一个主刻度
        raw = span / target
        mag = 10.0 ** math.floor(math.log10(raw))
        step = mag
        for m in (1.0, 2.0, 2.5, 5.0, 10.0):
            step = m * mag
            if span / step <= target:
                break
        return step

    @cvprof.timed('_sync_ticks')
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
            sig = (mode, round(major, 9), int(length // 2), tick_len)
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
            # pyqtgraph 在某些跨度/小步长下返回的 spacing(None) 不可用；
            # 退到用主刻度值表推步长，再拿不到就放弃次刻度（别让 float(None) 崩）
            sp = levels[0][0]
            if sp is None and len(major) >= 2:
                sp = major[1] - major[0]
            if sp is None or not np.isfinite(float(sp)) or float(sp) <= 0:
                minor = []
            else:
                step = float(sp) / 5.0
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
        # 方框与坐标轴同粗：轴线固定 1px，方框也固定 1px（第3条）
        pen = pg.mkPen(GRID, width=1.0)
        self._box.set_frame_pen(pen if self._style.box else pg.mkPen(None))

    def _visible_items(self) -> list[tuple[str, pg.PlotDataItem]]:
        return [(k, it) for k, it in self._curves.items() if it.isVisible()]

    def _refresh_labels(self) -> None:
        """轴标题：纵轴默认留空，横轴用所选的列名；人工填过的优先。"""
        kw = getattr(self, "_label_kw", {})
        show = self._style.axis_labels
        if self._stacked:
            left = i18n.tr("plot.stacked_norm") if show else ""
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
            left = i18n.tr("plot.stacked_norm")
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
        # family 用 CSS 回退链（"Arial", "SimSun"）：实测 pyqtgraph 的
        # LabelItem.setText 会把逗号分隔的字体列表渲染成 font-family:'Arial','SimSun'，
        # 中文列名由宋体兜底。此前按旧注释只给单个字体（默认宋体/显式无回退），
        # 与刻度/轴标题/标注的 Arial+宋体链不一致——图例字体看着"不对"即此。
        fam = _css_family(st.font_family)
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
                win._flash(i18n.tr("hint.marks_budget", n=f"{n:,}",
                                  max=f"{MARK_POINT_MAX:,}"), 6000)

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

    @cvprof.timed('set_curve')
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
            # 每像素少画点：密集锯齿曲线（航向角 0↔360）降采样后点数直接
            # 决定 drawLines 的耗时，默认 5 会让近万点的满幅折线拖垮滚动。
            item.opts["autoDownsampleFactor"] = _DOWNSAMPLE_FACTOR
            # 先按"不降采样"建：到底开不开由 _apply_ds_method 在 setData 之后
            # 按窗口点数决定（见 _DS_MIN_POINTS），这里只是给个确定初值。
            item.setDownsampling(auto=False, method="peak")
            item.setClipToView(True)
            self._curves[key] = item
            if self._busy:
                # 正在缩放时新建的曲线也要走快速路径，否则一帧就回到 200ms
                self._set_curves_antialias(False)
                self._set_curves_downsample(False)
        yd_src = np.asarray(y if disp is None else disp, dtype=float)
        # 按数据形态选降采样因子：高频二值跳变曲线（航向角 0↔360）用激进
        # 因子压点数，平滑曲线维持默认。具体取 peak 还是 mean 由 _ds_method
        # 决定（峰值/台阶必须 peak，纯噪声型平滑用 mean 去竖棒毛边）。
        fac = _jumpy_factor(yd_src)
        item.opts["autoDownsampleFactor"] = fac
        # 全量判定只用来登记"候选列"和初始状态；缩放停下后 _rejudge_window_aa
        # 会按当前窗口重判 _no_aa（同一列可能前半跳变、后半平滑）。
        if fac < 1.0:
            self._jumpy_keys.add(key)
        else:
            self._jumpy_keys.discard(key)
        # 降采样方法：只有"列内不来回折返"的曲线才用 mean 去竖棒毛边；跳变/
        # 密集台阶仍用 peak，否则每列求均值会把 0↔360 或方波抹成一条中线。
        if fac >= 1.0 and _is_noise_only(yd_src, self._ncols()):
            self._mean_ds.add(key)
        else:
            self._mean_ds.discard(key)
        # 方法随判据走：平滑曲线 mean（去竖棒毛边），跳变曲线 peak（保尖峰）。
        # 必须在 setData 之后补——setData 会重排 opts，提前设会被冲掉。
        # 初始抗锯齿结论：按"满幅跨越段总长"判，不按跳变点占比（见
        # _aa_jump_px）。占比判据会漏掉"大部分平稳、偶尔翻转"的曲线——
        # 8.9 万点里 1% 的点跨越，占比不够高，AA 却要 35 秒/帧。
        try:
            _h0 = float(self._plot.vb.height())
        except (AttributeError, TypeError, ValueError):
            _h0 = 400.0
        self._no_aa[key] = _aa_jump_px(yd_src, _h0) > _AA_PATH_PX_LIMIT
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
        # setData 会重置 pyqtgraph 的 opts：关锯齿要补回来
        self._enforce_aa(key)
        if self._busy:
            # setData 会拿 PlotDataItem 自己的 opts 覆盖 curve.opts，
            # 缩放中刷新曲线就得补一刀，否则抗锯齿又开回来了。
            item.opts["antialias"] = False
            curve = getattr(item, "curve", None)
            if curve is not None:
                curve.opts["antialias"] = False
        # 记原始数组：clipToView 打开时 item.getData() 只给可视窗口内的片段，
        # 拿它算读数会在窗口边缘取错点。
        # _xsorted 先定：下面要按窗口数点数，折返横轴不能二分。
        self._xsorted[key] = bool(x.size < 3 or np.all(np.diff(x) >= 0))
        self._data[key] = (x, y)
        self._disp[key] = yd_src
        # 登记"窗口内点数"：视图已经有正经范围时按当前窗口算（改颜色/切归一化
        # 会重喂一遍数据，不能把放大到局部的大数据又判回全量而降采样）；
        # 首次加载时视图还是 (0,1) 的默认范围，先按全量，等下次缩放停下
        # 由 _rejudge_window_ds 更正。
        _win = int(yd_src.size)
        if self._range_ready and np.size(x) == yd_src.size:
            _span = self._view_x_span()
            if _span is not None:
                # 已经是 ndarray 就不再复制一遍：改样式时这条路径会走几十趟
                _xs = x if isinstance(x, np.ndarray) else np.asarray(x, dtype=float)
                _n = self._count_in_span(key, _xs, *_span)
                if _n:
                    _win = _n
        self._ds_win_pts[key] = _win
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
        # 策略要在 setData 之后、_xsorted 定好之后再落（setData 会重排 opts）
        self._apply_ds_method(key)
        # 折返的横轴不能走 pyqtgraph 的"按 x 二分裁剪/自动降采样"（它会切空）
        self._apply_clip_policy(key)
        self._drawn[key] = sig
        # 数据/可见性变了，自绘判据要跟着重看；不在这里当场算——改颜色、切
        # 归一化会连着喂几十遍，每次按列聚合一遍白花时间。交给同一个防抖。
        if self._range_ready:
            self._ds_timer.start()

    def disp_y(self, key: str, x: float, raw: float,
               row: int | None = None) -> float:
        """取某条曲线在 x 附近的显示 y（归一化/堆叠后）；查不到就回原始值。

        row 给了就直接用那一行：自定义横轴下 x 会折返，按 x 再查一次最近点
        可能落到另一行上，圆点和读数就错开了。
        """
        pair = self._data.get(key)
        arr = self._disp.get(key)
        if pair is None or arr is None or pair[0].size == 0 or arr.size != pair[0].size:
            return raw
        if row is not None and 0 <= int(row) < arr.size:
            v = float(arr[int(row)])
            return v if np.isfinite(v) else raw
        xs = pair[0]
        i = _nearest_index(xs, x, sorted_ok=self._xsorted.get(key))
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
        self._enforce_aa(key)
        self._apply_ds_method(key)
        self._disp[key] = np.asarray(disp, dtype=float)
        self._apply_symbol(key)
        finite = disp[np.isfinite(disp)]
        if finite.size:
            self._yrange[key] = (float(finite.min()), float(finite.max()))
        # 归一化/独立轴映射会整条换掉显示值，满幅列占比跟着变（同一份 0↔360
        # 数据，映射到 0..1 后列内极差是 1 而不是 360）。视图本身没动，不主动
        # 排一次重判就会停在旧结论上。
        self._ds_timer.start()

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
            self._jumpy_keys.discard(k)
            self._mean_ds.discard(k)
            self._fast_keys.discard(k)
            self._ds_win_pts.pop(k, None)
            self._no_aa.pop(k, None)
            self._breaks.pop(k, None)
            self._yrange.pop(k, None)
            self._xrange.pop(k, None)
            self._drawn.pop(k, None)
            self._xsorted.pop(k, None)
        self._highlight = None if self._highlight in targets else self._highlight
        # 悬停读数框是按曲线 key 复用的：曲线删了要一起删，否则这些 TextItem
        # 成了"挂在字典里、不在场景里"的孤儿，同名 key 再出现时不会重建，
        # 表现为"鼠标划过去没有读数"。
        for k in targets:
            lab = self._hover_labels.pop(k, None)
            if lab is not None:
                try:
                    self.removeItem(lab)
                except RuntimeError:
                    pass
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
        """缩放手一停，按新窗口重算纵轴（用户关掉自动跟随后不再重算）。"""
        if not getattr(self, "auto_yfit", True):
            return
        if self._visible_items():
            self._yfit_timer.start()

    @cvprof.timed('fit_y_to_view')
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
        """视口坐标命中的标注/箭头（按显示顺序倒序，后加的更靠前）。"""
        p = self.mapToScene(pos)
        for entry in reversed(self._ann_items):
            item = entry["group"]
            if entry.get("kind") == "arrow":
                # 箭头沿线是细笔迹，用 shape() 的加粗 stroke 命中；shape 是
                # item 本地坐标，需先把场景点转进去
                local = item.mapFromScene(p)
                if item.shape().contains(local):
                    return entry
            elif item.sceneBoundingRect().contains(p):
                return entry
        return None

    def _apply_ann_selection(self, entry, on: bool) -> None:
        """给一条标注/箭头设置选中外观（文字改边框底色，箭头改自身颜色）。"""
        if entry is None:
            return
        if entry.get("kind") == "arrow":
            entry["group"].set_selected(on)
        else:
            lab = entry["label"]
            lab.border = pg.mkPen(ACCENT if on else ANN_BORDER,
                                  width=2.0 if on else 1.0)
            lab.fill = _sel_brush(245) if on else _label_brush(245)
            lab.update()

    def _select_annotation(self, entry) -> None:
        if self._selected_ann is entry:
            return
        self._apply_ann_selection(self._selected_ann, False)
        self._selected_ann = entry
        self._apply_ann_selection(entry, True)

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
            w, i18n.tr("dlg.annotation.edit"), i18n.tr("dlg.annotation.prompt"),
            text=entry["ann"].text)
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
            # 峰谷值跟着叠加层等比字号走（比标注略小一点），刻度那套 base_font_pt
            # 变化太弱、再加 8pt 下限，小图大图几乎一样大，看不出随图幅缩放。
            size = round(max(5.5, self._overlay_pt() * self._style.font_size
                             / 100.0 * 0.85), 1)
            t = pg.TextItem(
                html=(f"<span style='font-family:{_css_family(self._style.font_family)}; "
                      f"font-size:{size}pt'>{text}</span>"),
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
        label = (ann.text or i18n.tr("btn.annotation")).replace("\n", "<br>")
        # 标注用叠加层等比字号：短边 250px≈6pt、520px≈10pt、1200px≈23pt。
        # 刻度那套 base_font_pt（0.005 斜率 + 8pt 下限）在常见尺寸里只差 1~2pt，
        # 用户看到的就是"字不跟着子图变"。
        size = round(max(6.0, self._overlay_pt() * self._style.font_size / 100.0), 1)
        # 文字色若在当前画布底上读不清（暗色主题里的近黑标注），自动换成前景色
        return (f"<span style='color:{_readable_ink(ann.color)}; "
                f"font-family:{_css_family(self._style.font_family)}; "
                f"font-size:{size}pt'>{label}</span>")

    def _make_ann_group(self, ann: Annotation):
        """纯文字标注：画布底色 + 细边框，可拖动。

        锚点取**正中**：字号随子图尺寸变化时，文字块以锚点为中心向四周长，
        视觉位置不漂。早先锚在左中 (0, 0.5)，字号一变大文字只往右长，标注
        和旁边箭头的相对位置就看着变了。
        """
        text = pg.TextItem("", color=_readable_ink(ann.color), anchor=(0.5, 0.5),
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
        self.cancel_arrow_draw()
        self._arrow_handle_drag = None
        for entry in self._ann_items:
            try:
                self._plot.vb.removeItem(entry["group"])
            except RuntimeError:
                pass
        self._ann_items = []
        self._selected_ann = None

    # -- 箭头绘制模式 -------------------------------------------------
    def begin_arrow_draw(self) -> None:
        """进入绘制模式：下一次在画布按下左键定起点，拖动，松手落定。"""
        self._arrow_pending = True
        self._arrow_start = None
        self._arrow_draw_entry = None
        self._arrow_handle_drag = None
        # 绘制期间先收起悬停十字线：它跟着鼠标跑，会盖在箭头预览上
        self._hide_cursor()
        self.setCursor(Qt.CrossCursor)
        self.setFocus()

    def cancel_arrow_draw(self) -> None:
        """取消绘制：清掉临时预览图元，恢复光标。"""
        entry = self._arrow_draw_entry
        if entry is not None:
            try:
                self._plot.vb.removeItem(entry["group"])
            except RuntimeError:
                pass
            if entry in self._ann_items:
                self._ann_items.remove(entry)
            if self._selected_ann is entry:
                self._selected_ann = None
        self._arrow_draw_entry = None
        self._arrow_start = None
        self._arrow_pending = False
        self.unsetCursor()

    def _view_pos(self, screen_pos) -> tuple[float, float]:
        """视口坐标 → 数据坐标。"""
        scene = self.mapToScene(screen_pos)
        pt = self._plot.vb.mapSceneToView(scene)
        return float(pt.x()), float(pt.y())

    def _arrow_handle_at(self, pos):
        """视口坐标是否落在箭头的端点手柄上 → (条目, "head"/"tail")。

        容差按屏幕像素给（9px），和缩放无关；两个端点都按"离哪个近"算，
        所以整支平移与端点拉伸不会抢同一个点击。
        """
        tol = 9
        for entry in reversed(self._ann_items):
            if entry.get("kind") != "arrow":
                continue
            item = entry["group"]
            try:
                head = self.mapFromScene(item.endpoint_scene("head"))
                tail = self.mapFromScene(item.endpoint_scene("tail"))
            except RuntimeError:       # 图元已被移除（重建/切页）
                continue
            if (pos - head).manhattanLength() <= tol:
                return entry, "head"
            if (pos - tail).manhattanLength() <= tol:
                return entry, "tail"
        return None

    def _arrow_handle_move(self, ev) -> bool:
        """拖端点：head 改方向长度，tail 让尖不动、反向伸缩。"""
        handle = self._arrow_handle_drag
        if handle is None:
            return False
        entry, which = handle
        x, y = self._view_pos(ev.position().toPoint())
        scene_pt = self._plot.vb.mapViewToScene(QPointF(x, y))
        item = entry["group"]
        if which == "head":
            item.set_head_scene(scene_pt)
        else:
            item.set_tail_scene(scene_pt)
        ev.accept()
        return True

    def _arrow_handle_release(self, ev) -> bool:
        handle = self._arrow_handle_drag
        if handle is None:
            return False
        entry, _which = handle
        self._arrow_handle_drag = None
        item = entry["group"]
        # 端点拖完把状态同步回 Annotation：起点从位置反算，偏移取图元现值
        pt = self._plot.vb.mapSceneToView(item.scenePos())
        entry["ann"].x, entry["ann"].y = float(pt.x()), float(pt.y())
        entry["ann"].dx, entry["ann"].dy = float(item.x), float(item.y)
        owner = getattr(self, "owner_sub", None)
        if owner is not None:
            owner.changed.emit()
        # 拖完端点恢复悬停十字线
        self._on_mouse_moved(self.mapToScene(ev.position().toPoint()))
        # 方向可能变了：按新走向重设光标（还停在端点上就继续显示双向箭头）
        self._sync_handle_cursor(ev.position().toPoint())
        ev.accept()
        return True

    def _handle_cursor(self, entry) -> Qt.CursorShape:
        """箭头的端点光标：走向按视口像素差算（见 _handle_cursor_shape）。"""
        item = entry["group"]
        try:
            t = self.mapFromScene(item.endpoint_scene("tail"))
            h = self.mapFromScene(item.endpoint_scene("head"))
        except RuntimeError:               # 图元已被移除
            return Qt.SizeAllCursor
        sx, sy = h.x() - t.x(), h.y() - t.y()
        return _handle_cursor_shape(sx, sy)

    def _arrow_body_at(self, pos, tol: float = 5.0):
        """视口坐标是否落在某支箭头的杆上（端点之外）→ 条目。

        不用 _ann_at：它靠 item.shape()，而 shape 的笔宽是数据单位，在
        x 跨上千、y 跨个位数的子图上会厚得离谱（离箭头老远也算命中）。
        这里按视口像素算点到线段距离，和端点判定同一把尺子。
        """
        for entry in reversed(self._ann_items):
            if entry.get("kind") != "arrow":
                continue
            item = entry["group"]
            try:
                t = self.mapFromScene(item.endpoint_scene("tail"))
                h = self.mapFromScene(item.endpoint_scene("head"))
            except RuntimeError:
                continue
            vx, vy = h.x() - t.x(), h.y() - t.y()
            wx, wy = pos.x() - t.x(), pos.y() - t.y()
            l2 = vx * vx + vy * vy
            u = 0.0 if l2 < 1e-9 else max(0.0, min(1.0, (wx * vx + wy * vy) / l2))
            if math.hypot(wx - u * vx, wy - u * vy) <= max(tol, item.width):
                return entry
        return None

    def _sync_handle_cursor(self, pos) -> bool:
        """无按键移动时按端点位置换光标；返回是否悬在某个手柄上。

        绘制模式（十字光标）和正在拖端点/拖标注时一概不动，免得把用户
        正在用的光标换掉。
        """
        if self._arrow_pending or self._arrow_draw_entry is not None:
            return False
        if self._arrow_handle_drag is not None or self._ann_drag is not None:
            return False
        handle = self._arrow_handle_at(pos)
        if handle is not None:
            self.setCursor(self._handle_cursor(handle[0]))
            return True
        entry = self._arrow_body_at(pos)
        if entry is not None:
            self.setCursor(Qt.SizeAllCursor)   # 悬在箭杆上：整支可拖
            return True
        # A/B 与时间点竖线由 _update_ab_cursor 给了左右双箭头（它跑在
        # viewport 事件过滤器里，早于这里）。这里再去 unset 会当场把它清掉，
        # 表现就是"靠近竖线不再变双箭头"——所以悬在线上一律别动光标。
        if self._hover_ab is not None or self._hover_event is not None:
            return False
        self.unsetCursor()
        return False

    def leaveEvent(self, ev) -> None:         # noqa: N802
        """鼠标移出画布：别把手上的双向箭头带出去。"""
        if self._arrow_handle_drag is None and not self._arrow_pending:
            self.unsetCursor()
        super().leaveEvent(ev)

    def _arrow_press(self, ev) -> bool:
        """绘制模式下按下左键=定起点并建预览；返回是否已消费事件。"""
        if not self._arrow_pending or ev.button() != Qt.LeftButton:
            return False
        x, y = self._view_pos(ev.position().toPoint())
        self._arrow_start = (x, y)
        entry = self.add_arrow(x, y, 0.0, 0.0, color=ACCENT, select=True)
        self._arrow_draw_entry = entry
        self._arrow_pending = False
        ev.accept()
        return True

    def _arrow_move(self, ev) -> bool:
        """绘制模式下拖动=更新预览终点。"""
        if self._arrow_draw_entry is None or self._arrow_start is None:
            return False
        x, y = self._view_pos(ev.position().toPoint())
        x0, y0 = self._arrow_start
        self._arrow_draw_entry["group"].set_end(x - x0, y - y0)
        ev.accept()
        return True

    def _arrow_release(self, ev) -> bool:
        """松手：终点太近则丢弃，否则把预览正式落定。"""
        entry = self._arrow_draw_entry
        if entry is None:
            return False
        x0, y0 = self._arrow_start
        x, y = self._view_pos(ev.position().toPoint())
        dx, dy = x - x0, y - y0
        # 屏幕上太短的（<6px）视为误点，丢弃
        p0 = self.mapFromScene(self._plot.vb.mapViewToScene(QPointF(x0, y0)))
        if (ev.position().toPoint() - p0).manhattanLength() < 6:
            self.cancel_arrow_draw()
        else:
            entry["group"].set_end(dx, dy)
            entry["ann"].dx, entry["ann"].dy = dx, dy
            self._arrow_draw_entry = None
            self._arrow_start = None
            self.unsetCursor()
            owner = getattr(self, "owner_sub", None)
            if owner is not None:
                owner.changed.emit()
            # 收工立刻把悬停十字线接回来（不用等下一次鼠标移动）
            self._on_mouse_moved(self.mapToScene(ev.position().toPoint()))
            # 鼠标就停在尖端上：直接给双向箭头，提示这时就能拖端点
            self._sync_handle_cursor(ev.position().toPoint())
        ev.accept()
        return True

    def set_annotations(self, states: list[dict] | None) -> None:
        self.clear_annotations()
        for d in states or []:
            kind = str(d.get("kind", "text"))
            if kind == "arrow":
                self.add_arrow(float(d.get("x", 0.0)), float(d.get("y", 0.0)),
                               float(d.get("dx", 0.0)), float(d.get("dy", 0.0)),
                               str(d.get("color", ACCENT)), select=False)
            elif kind == "text":
                self.add_annotation("text", str(d.get("text", "")),
                                    float(d.get("x", 0.0)), float(d.get("y", 0.0)),
                                    str(d.get("color", PLOT_FG)))

    def add_arrow(self, x: float, y: float, dx: float, dy: float,
                  color: str | None = None, select: bool = True) -> dict:
        """落定一支箭头：起点 (x,y)，终点偏移 (dx,dy)。返回标注条目。"""
        col = color or ACCENT
        ann = Annotation("arrow", "", float(x), float(y), col,
                         0.0, float(dx), float(dy))
        aw, ah = self._arrow_metrics()
        item = _ArrowItem(float(dx), float(dy), col, width=aw, head_px=ah)
        item.setPos(float(x), float(y))
        self._plot.vb.addItem(item, ignoreBounds=True)
        entry = {"kind": "arrow", "ann": ann, "group": item}
        self._ann_items.append(entry)
        if select:
            self._select_annotation(entry)
            self.setFocus()
        return entry

    def annotation_state(self) -> list[dict]:
        out: list[dict] = []
        for entry in self._ann_items:
            ann, group = entry["ann"], entry["group"]
            try:
                pt = self._plot.vb.mapSceneToView(group.scenePos())
                x, y = float(pt.x()), float(pt.y())
            except RuntimeError:
                x, y = ann.x, ann.y
            if entry.get("kind") == "arrow":
                out.append({"kind": "arrow", "x": x, "y": y,
                            "dx": ann.dx, "dy": ann.dy, "color": ann.color})
            else:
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
          曲线交点留圆点，读数框是有名字时三行（名称 / X: … / Y: …）、没名字时
          两行（X: … / Y: …）。简化形态也能关读数，关掉后就只剩交点圆点。

        每条时间点的开关缺省都按"显示"处理，旧工程不需要迁移；`name` 为空时
        一律不写名字（简化形态也不拿曲线名补位）。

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
            # 「启用」开关：没勾选的标记照样建 item（保持索引与标记表一一对应，
            # 拖动/删除才不会错位），但整套竖线、圆点、读数、字块都不显示。
            enabled = bool(d.get("on", True))
            name = str(d.get("name", ""))
            color = str(d.get("color") or EVENT_COLOR)
            simple = bool(d.get("simple", False))
            # 时刻（时间列里的值）：自定义横轴下按它对齐整行，读数才和这条
            # 时间点是同一行数据；老工程没有这个键就退回按 x 取最近点。
            try:
                t = float(d.get("t"))
            except (TypeError, ValueError):
                t = None
            if t is not None and not np.isfinite(t):
                t = None
            # 每一格按自己的横轴落位：时刻能对齐行就用时刻反查本格的 x，
            # 否则（老工程没有 t）仍用存着的 x
            x = self._x_for_event(x, t)
            # 读数开关独立生效：简化形态也能关（关掉后只剩交点圆点）
            show_readings = bool(d.get("readings", True))
            # 自定义横轴（经纬度/空速这类列）上，"时刻"不对应一个竖条：同一时刻
            # 落在这一格就是某一个采样点。这种格不画竖线、不画轴下时刻块与顶部
            # 名字块，只在该行上打点，读数写"名字 (x, y)"——和三维页一个观感。
            point_mode = self._pair_readout() and not simple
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
            if point_mode:
                # 点模式下这条线只当"位置记录"用：不显示、也不能拖（拖一个看不见
                # 的线只会误触），位置由时刻决定
                line.setVisible(False)
                line.setMovable(False)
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
            txt.setVisible(bool(name) and not simple and not point_mode)
            self.scene().addItem(txt)

            # 曲线读数：与 A-B 的 A 同一套取点逻辑，每条可见曲线一个小方框
            readings: list[pg.TextItem] = []
            if show_readings:
                readings = [self._event_reading_item(key, simple, color)
                            for key, _px, _py, _r in self.ab_points_at(x, t)]
            # 时刻块只挂在轴刻度行；简化形态与点模式不画（点模式的横轴不是
            # 时刻，轴下再挂一个时刻块只会和刻度打架，x 已经在读数框里）
            ax = None if (simple or point_mode) else self._event_axis_text(self._ab_fmt_x(x))
            entry = {"line": line, "dots": dots, "label": txt, "axis": ax,
                     "readings": readings, "name": name, "x": x, "color": color,
                     "simple": simple, "show_readings": show_readings, "t": t,
                     "point": point_mode, "on": enabled}
            if not enabled:
                line.setVisible(False)
                line.setMovable(False)
                txt.setVisible(False)
                if ax is not None:
                    ax.setVisible(False)
                for _r in readings:
                    _r.setVisible(False)
            self._event_items.append(entry)
            self._refresh_event_readings(entry)
            self._place_event_column(entry)
            self._place_event_axis(entry)
        self._place_event_columns()

    def _event_reading_item(self, key: str, simple: bool = False,
                            color: str = "") -> pg.TextItem:
        """时间点处的读数小框：字与边框都用**这条曲线自己的颜色**。

        竖线和名字块仍是时间点的颜色（那是"这是同一个时刻"的标识），
        读数框则要跟曲线对上——两条线同时过这个时刻时，同色的两个框分不
        清谁是谁，读数就没法看了。
        """
        ink = self._color.get(key, PALETTE[0]) or color
        size = max(7, self.eff_font_pt() - 1)
        t = pg.TextItem(
            html=f"<span style='font-size:{size}pt; color:{ink}'></span>",
            anchor=(0, 0.5) if simple else (1, 0.5),
            fill=_label_brush(235),
            border=pg.mkPen(ink, width=1.0))
        t.setZValue(27)
        self.addItem(t, ignoreBounds=True)
        return t

    def _refresh_event_readings(self, entry: dict) -> None:
        """重算时间点处的交点圆点与读数框（文本与位置都随视野/数据走）。

        常规形态照抄 A-B 的 A：读数框贴在曲线交点旁，靠边时自动翻到另一侧；
        简化形态是有名字时三行（名称 / X: … / Y: …）、没名字时两行
        （X: … / Y: …），框里自带时刻，所以不再单独画轴下的时刻块。
        """
        x = float(entry.get("x", 0.0))
        if not entry.get("on", True):
            dots = entry.get("dots")
            if dots is not None:
                dots.setVisible(False)
            for _it in entry.get("readings") or []:
                _it.setVisible(False)
            return
        pairs = self.ab_points_at(x, entry.get("t"))
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        span = max(1e-12, x1 - x0)
        vspan = max(1e-12, y1 - y0)
        simple = bool(entry.get("simple", False))
        dots = entry.get("dots")
        if dots is not None:
            xs, ys, brushes = [], [], []
            # 点模式跟三维页一样，整组点用时间点自己的颜色（读数框也是这个色），
            # 不然紫框旁边挂几个曲线色的点，看着像两拨东西
            ink = str(entry.get("color") or EVENT_COLOR)
            for key, px, py, row in pairs:
                xs.append(px)
                ys.append(self.disp_y(key, px, py, row))
                brushes.append(pg.mkBrush(
                    ink if entry.get("point") else self._color.get(key, PALETTE[0])))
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
        pair = self._pair_readout()
        ink = str(entry.get("color") or EVENT_COLOR)
        for item, (key, px, py, row) in zip(items, pairs):
            dy = self.disp_y(key, px, py, row)
            fy = (dy - y0) / vspan
            fx = (px - x0) / span
            # 读数框跟曲线同色：框线也要跟着换，否则字是紫的、框是绿的，
            # 还是两拨颜色。时间点的身份靠竖线与顶部名字块维持。
            c_ink = self._color.get(key, PALETTE[0]) or ink
            if getattr(item, "_cv_ink", None) != c_ink:
                # TextItem 没有 setBorder()，边框就是 border 属性本身
                item.border = pg.mkPen(c_ink, width=1.0)
                item.update()
                item._cv_ink = c_ink
            if simple:
                # 没起名字就别拿曲线名顶上：简化形态本来就是"只要一个数"，
                # 再挂一列曲线名会挤成四行，和用户看到的那一片读数框对不上。
                lines = ([name] if name else []) + [
                    f"X: {_fmt_label(px) if pair else x_txt}",
                    f"Y: {_fmt_label(py)}"]
            else:
                xy = self._fmt_xy(px, py) if pair else _fmt_label(py)
                # 点模式（自定义横轴）没有竖线与名字块，名字并入读数框，
                # 和三维页的 "时间点 (x, y, z)" 一个写法
                lines = [f"{name} {xy}" if (name and entry.get("point")) else xy]
            # 文本没变就不重设 HTML：平移/缩放时每帧重建 QTextDocument 太费
            if (item.toPlainText() != "\n".join(lines)
                    or getattr(item, "_cv_text_ink", None) != c_ink):
                item.setHtml("<br>".join(
                    f"<span style='font-size:{size}pt; color:{c_ink}'>"
                    f"{_html_escape(t)}</span>" for t in lines))
                item._cv_text_ink = c_ink
            if simple:
                # 贴点右侧；靠近右边界时朝左（反方向），上下同理
                side = 1.0 if fx > 0.85 else 0.0
                ay = 0.0 if fy > 0.88 else (1.0 if fy < 0.12 else 0.5)
                item.setAnchor((side, ay))
                item.setPos(px + (-span * 0.008 if side else span * 0.008),
                            dy + (-vspan * 0.02 if fy > 0.88 else 0.0))
            else:
                ay = 0.0 if fy > 0.9 else (1.0 if fy < 0.16 else 0.5)
                # 读数框默认挂在点的左侧；点已经贴到左边界时翻到右侧，
                # 否则框会伸到 y 轴刻度上去（与名字块"贴边朝反方向"一致）
                flip = fx < 0.18
                item.setAnchor((0.0 if flip else 1.0, ay))
                item.setPos(px + (span * 0.006 if flip else -span * 0.006),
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
        show = (bool(entry.get("name")) and not entry.get("simple")
                and not entry.get("point") and entry.get("on", True))
        label.setVisible(show)
        if not show:
            return
        rect = self._plot.vb.sceneBoundingRect()
        p = self._plot.vb.mapViewToScene(QPointF(float(entry.get("x", 0.0)), 0.0))
        # 默认贴竖线右侧；右边放不下就翻到左侧，再夹一次保证整块不出界
        try:
            w = float(label.boundingRect().width())
        except (AttributeError, TypeError, ValueError):
            w = 0.0
        trust = 0.0 < w <= 0.5 * max(1.0, rect.width())
        x = p.x() + 9
        # 贴到右边界（右侧余量不够放下整块 + 一点空隙）就翻到竖线左边：
        # 名字始终朝"边界反方向"长，不会挤在角上盖住刻度线。
        if trust and (rect.right() - 3 - x) < w * 1.15:
            x = p.x() - 9 - w
        x = _clamp_label_x(x, w, rect.left(), rect.right())
        label.setPos(x, rect.top() + 3)

    def apply_cursor_config(self) -> None:
        """把全局游标显示效果应用到本画布。

        「时间块」只控制游标自己的时间块（竖线顶端那块）；A-B 与时间点的
        轴下时刻块属于各自的功能，保持显示——早先把三者绑在同一个开关上，
        关游标时间块会把 A/B 和时间点的时刻块一起关掉，方向正好反了。
        """
        if not bool(CURSOR_CONFIG.get("timeblock", True)):
            self._time_chip.setVisible(False)
        # A-B / 时间点的轴下块不受游标开关影响
        for t in getattr(self, "_ab_axis_texts", []):
            t.setVisible(True)
        for entry in self._event_items:
            ax = entry.get("axis")
            if ax is not None:
                ax.setVisible(bool(entry.get("on", True)))
        if not bool(CURSOR_CONFIG.get("readout", True)):
            for lab in self._hover_labels.values():
                lab.setVisible(False)
        if not bool(CURSOR_CONFIG.get("vline", True)):
            # 兄弟子图的联动参考线也是"游标竖线"，一并隐藏；否则只关了
            # 鼠标所在那格，同区其它格的竖线还竖在那里。
            self._vline.setVisible(False)
            self._guide.setVisible(False)
        if not cursor_effects_on():
            # 效果全关：连圆点一起收，别留一个光点跟着鼠标。
            self._time_chip.setVisible(False)
            self._dots.setVisible(False)
            self._markdot.setVisible(False)

    def sync_cursor_x(self, x: float, use_guide: bool = False) -> None:
        """按横轴值 x 把游标整套（线/圆点/读数/时间块）落到本格。

        兄弟子图联动用：mouse hover 只发生在鼠标那一格，别的格拿不到鼠标
        位置，早先只给了它们一条竖线（还是虚的），读数和圆点都没跟过来。
        现在按同一个 x 在各自曲线上找最近点，读数和圆点也就一起有了。

        use_guide=True 时用虚线参考线代替实线游标（同一横轴的分格沿用原来
        "联动投影"的观感）。

        轴下的时间块也跟着 x 走：早先这里按格藏掉，理由是不想在每格顶上重
        复同一个数字，但读数、圆点都在，唯独缺时间块反而像"没在所有子图生
        效"。同横轴的分格 x 本来就一样，一块数字正是这条参考线的读数。
        """
        if not self._curves or not np.isfinite(x):
            self._hide_cursor()
            return
        # 兄弟子图每个鼠标事件都会被调一次：横轴没变、可见曲线集合也没变时
        # 结果和上次完全一样，直接跳过（整片 3×3 时这一步省掉 8 次重算）。
        _sig = (float(x), tuple(sorted(k for k, it in self._curves.items()
                                       if it.isVisible())))
        if getattr(self, "_syncx_sig", None) == _sig:
            return
        self._syncx_sig = _sig
        show_vline = bool(CURSOR_CONFIG.get("vline", True))
        near: dict[str, tuple[float, float, float]] = {}
        xs, ys, brushes = [], [], []
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            xd_arr, yd_arr = pair
            i = _nearest_index(xd_arr, float(x),
                               sorted_ok=self._xsorted.get(key))
            px, yd = float(xd_arr[i]), float(yd_arr[i])
            py = self.disp_y(key, px, yd, i)
            near[key] = (px, yd, py)
            xs.append(px)
            ys.append(py)
            brushes.append(_dot_brush(self._color.get(key, PALETTE[0])))
        if use_guide:
            self._vline.setVisible(False)
            self._guide.setPos(float(x))
            self._guide.setVisible(show_vline)
        else:
            self._guide.setVisible(False)
            self._vline.setPos(float(x))
            self._vline.setVisible(show_vline)
        # 时间块与竖线/参考线同进退：块里写的就是这条线所指的横轴值
        self._sync_time_chip(float(x))
        self._dots.setData(x=xs, y=ys, brush=brushes)
        self._dots.setVisible(bool(xs) and cursor_effects_on())
        self._sync_hover_labels(float(x), near)

    def _place_event_axis(self, entry: dict) -> None:
        """时刻块贴横轴刻度行（与 A-B 的 A 时刻块同一位置）。"""
        ax = entry.get("axis")
        if ax is None:
            return
        (_x0, _x1), (y0, _y1) = self._plot.vb.viewRange()
        p = self._plot.vb.mapViewToScene(
            QPointF(float(entry.get("x", 0.0)), float(y0)))
        rect = self._plot.vb.sceneBoundingRect()
        try:
            w = float(ax.boundingRect().width())
        except (AttributeError, TypeError, ValueError):
            w = 0.0
        ax.setPos(_clamp_chip_x(p.x(), w, rect.left(), rect.right()),
                  p.y() + 2)
        # 时间点功能自己的时刻块，不受游标开关影响；但「启用」没勾就不显示
        ax.setVisible(bool(entry.get("on", True)))

    def _place_event_columns(self) -> None:
        for entry in self._event_items:
            self._place_event_column(entry)
            self._place_event_axis(entry)

    def _move_event_line(self, index: int, x: float, t: float | None = None) -> None:
        """就地移动某条时间点竖线（不重建 item）。

        拖动时必须走这里：若重建竖线，正在被鼠标 grab 的那条会被
        removeItem，grab 立刻断掉，后续 mouseMove 全部落空——表现为
        "拖一下就卡住"。A/B 竖线也是这个套路（只 setPos，不重建）。

        t 是这条时间点对齐的时刻：给了就按它换算本格的 x（各格横轴不同，
        同一时刻落在各格的 x 完全不同）；没给才按 x 反查时刻。
        """
        if not (0 <= index < len(self._event_items)) or not np.isfinite(x):
            return
        entry = self._event_items[index]
        if t is not None and np.isfinite(float(t)):
            x = self._x_for_event(float(x), float(t))
        self._event_sync = True
        try:
            entry["line"].setPos(float(x))
            entry["x"] = float(x)
            # 时刻跟着走：自定义横轴下只有它能把读数对齐到同一行数据
            if t is not None and np.isfinite(float(t)):
                entry["t"] = float(t)
            else:
                got = self.time_at_x(float(x))
                if got is not None:
                    entry["t"] = got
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
        t = self.time_at_x(x)
        if t is not None:
            entry["t"] = t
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
        if self._arrow_handle_drag is not None and self._arrow_handle_drag[0] is entry:
            self._arrow_handle_drag = None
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
        if ev.key() == Qt.Key_Escape and (self._arrow_pending
                                          or self._arrow_draw_entry is not None):
            self.cancel_arrow_draw()
            ev.accept()
            return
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

    def _event_point_at(self, pos) -> int | None:
        """点中自定义横轴上时间点的那个圆点：返回事件序号。

        点模式没有竖线可抓，圆点就是唯一能点的东西；点一下记为"当前时间点"，
        左右方向键仍可微调（和点竖线是同一套选中机制）。
        """
        if not self._event_items:
            return None
        p = self.mapToScene(pos)
        best: tuple[float, int] | None = None
        for i, entry in enumerate(self._event_items):
            if not entry.get("point"):
                continue
            dots = entry.get("dots")
            if dots is None or not dots.isVisible():
                continue
            xs, ys = dots.getData()[0], dots.getData()[1]
            for x, y in zip(xs, ys):
                sp = self._plot.vb.mapViewToScene(QPointF(float(x), float(y)))
                d = math.hypot(sp.x() - p.x(), sp.y() - p.y())
                if d <= 9.0 and (best is None or d < best[0]):
                    best = (d, i)
        return None if best is None else best[1]

    def mousePressEvent(self, ev) -> None:    # noqa: N802
        self.setFocus()
        if self._arrow_press(ev):
            return
        pos = ev.position().toPoint()
        if ev.button() == Qt.LeftButton:
            # 端点优先：先看有没有点中某支箭头的尖/尾
            handle = self._arrow_handle_at(pos)
            if handle is not None:
                self._select_annotation(handle[0])
                self._arrow_handle_drag = handle
                self.setCursor(self._handle_cursor(handle[0]))
                self._hide_cursor()
                ev.accept()
                return
            # 点模式的时间点：以圆点当把手（竖线不画了，但还得能选中）
            idx = self._event_point_at(pos)
            if idx is not None:
                self._on_event_line_clicked(idx)
                ev.accept()
                return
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

    @cvprof.timed('mouseMoveEvent')
    def mouseMoveEvent(self, ev) -> None:     # noqa: N802
        if self._arrow_move(ev):
            return
        if self._arrow_handle_move(ev):
            return
        if self._ann_drag is not None and self._ann_drag_off is not None:
            group = self._ann_drag["group"]
            target = self.mapToScene(ev.position().toPoint()) - self._ann_drag_off
            # setPos 用的是父坐标；ViewBox 的 childGroup 不是场景坐标，
            # 直接塞场景坐标会让 y 方向翻转/贴底。
            parent = group.parentItem()
            group.setPos(parent.mapFromScene(target) if parent is not None else target)
            ev.accept()
            return
        # 只在"没有按键"的悬停时换光标：拖视野/拖标注/框选时各有各的手型，
        # 这里去 unset 会把 ViewBox 的抓手光标清掉。
        if ev.buttons() == Qt.NoButton:
            self._sync_handle_cursor(ev.position().toPoint())
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        if self._arrow_release(ev):
            return
        if self._arrow_handle_release(ev):
            return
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
        """在"时间 tval"对应的一行上打点（自定义横轴 / 兄弟子图的移动点）。

        除了圆点还要给读数：鼠标在别的子图里动时，自定义横轴的这一格没有
        竖线可指，只有一两个点却不说数值，等于没联动。读数写成 (x, y)，
        与三维页的游标点一致。
        """
        xs, ys, brushes = [], [], []
        near: dict[str, tuple[float, float, float]] = {}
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
            px, py = float(pair[0][row]), float(pair[1][row])
            dy = self.disp_y(key, px, py, row)
            near[key] = (px, py, dy)
            xs.append(px)
            ys.append(dy)
            brushes.append(_dot_brush(self._color.get(key, PALETTE[0])))
        self._vline.setVisible(False)
        self._time_chip.setVisible(False)
        _effects = cursor_effects_on()
        self._markdot.setData(x=xs if _effects else [], y=ys if _effects else [],
                              brush=brushes,
                              pen=pg.mkPen(PLOT_BG, width=1.2))
        self._markdot.setVisible(bool(xs) and _effects)
        if near:
            self._sync_hover_labels(0.0, near)
        else:
            for lab in getattr(self, "_hover_labels", {}).values():
                lab.setVisible(False)

    def clear_mark(self) -> None:
        if getattr(self, "_markdot", None) is not None:
            self._markdot.setVisible(False)
        for lab in getattr(self, "_hover_labels", {}).values():
            lab.setVisible(False)
        # 收起后下次进来必须重新算，不能沿用上次的 x 判重
        self._syncx_sig = None

    def mark_time_series(self, ts: dict[str, np.ndarray]) -> None:
        """每条曲线对应的"时间列"数组（和 _data 里的行一一对应），打点用。"""
        self._tseries = dict(ts)

    # -- 光标 ----------------------------------------------------------
    def _hide_cursor(self) -> None:
        for item in (self._vline, self._dots, self._time_chip):
            item.setVisible(False)
        self.clear_mark()
        for lab in getattr(self, "_hover_labels", {}).values():
            lab.setVisible(False)

    def show_guide(self, x: float | None) -> None:
        """兄弟子图的参考线；None 表示隐藏。

        时间块是这条参考线的读数，一并收起——否则鼠标移出绘图区后，兄弟格
        的时间块会一直挂在轴下（本格是 _hide_cursor 收的，兄弟格只走这里）。
        """
        # 游标竖线整体关闭时，兄弟格的参考线也不该出现——它本质是同一条
        # 游标线在别的格里的投影。
        if (x is None or not np.isfinite(x)
                or not bool(CURSOR_CONFIG.get("vline", True))):
            self._guide.setVisible(False)
            self._time_chip.setVisible(False)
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
        for key, _px, py, _row in self.ab_points_at(x):
            name, tag = self._meta.get(key, (key, ""))
            out.append((f"{tag}/{name}" if tag else name, py))
        return out

    def ab_points_at(self, x: float, t: float | None = None
                     ) -> list[tuple[str, float, float, int]]:
        """竖线附近每条曲线的最近点：(key, 该点的 x, 该点的 y, 行号)。

        t 是这条竖线对应的"时刻"（时间列里的值）。自定义横轴下 x 会折返，
        只按 x 找最近点会取到另一段航程的行；有 t 就按时刻对齐整行，和
        A/B 在非时间横轴上的取点完全一致。时间轴/序号轴仍按 x 取。
        """
        out: list[tuple[str, float, float, int]] = []
        # 有时刻就按时刻对齐整行：时间轴下"按时刻"和"按 x"等价，自定义横轴
        # 下只有按时刻才能挑中用户当初那一行（同一个 x 折返出好几段）
        use_t = (t is not None and np.isfinite(float(t)))
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            xs, ys = pair
            i = None
            if use_t:
                ts = self._tseries.get(key)
                if ts is not None and ts.size == xs.size:
                    i = _nearest_index(ts, float(t), sorted_ok=True)
            if i is None:
                i = _nearest_index(xs, x, sorted_ok=self._xsorted.get(key))
            out.append((key, float(xs[i]), float(ys[i]), int(i)))
        return out

    def time_at_x(self, x: float) -> float | None:
        """把横轴上的位置换算回"时刻"（时间列里的值）。

        时间轴本身就是时刻；自定义横轴用第一条能对齐的曲线反查——同一份
        数据的行在时间上单调，按 x 找最近行就是那一行的时刻。换算不出来
        （没有时间列、行数对不上）就返回 None，调用方退回按 x 取点。
        """
        if x is None or not np.isfinite(float(x)):
            return None
        if self._ab_is_time_axis():
            return float(x)
        for key in self.visible_keys():
            pair = self._data.get(key)
            ts = self._tseries.get(key)
            if pair is None or ts is None:
                continue
            xs = pair[0]
            if xs.size == 0 or ts.size != xs.size:
                continue
            i = _nearest_index(xs, float(x), sorted_ok=self._xsorted.get(key))
            t = float(ts[i])
            if np.isfinite(t):
                return t
        return None

    def x_at_time(self, t: float) -> float | None:
        """时刻 → 本格横轴上的位置（按行对齐）。

        时间点的位置以"时刻"为准：同一份数据在不同子图里横轴可能选的是空速、
        经度这类列，同一个时刻落在各格的 x 完全不同。有 t 就按时间列找行，再把
        这一行的横轴值画出来；找不到（没有时间列、行数对不上）返回 None，调用
        方退回存着的 x。
        """
        if t is None or not np.isfinite(float(t)):
            return None
        for key in self.visible_keys():
            pair = self._data.get(key)
            ts = self._tseries.get(key)
            if pair is None or ts is None or pair[0].size == 0:
                continue
            if ts.size != pair[0].size:
                continue
            i = _nearest_index(ts, float(t), sorted_ok=True)
            x = float(pair[0][i])
            if np.isfinite(x):
                return x
        return None

    def _x_for_event(self, x: float, t: float | None) -> float:
        """时间点竖线在本格的横坐标：有时刻就按时刻落位，没有就用存着的 x。

        时间轴上"位置"就是时刻本身，所以直接用 t——这个 t 可能来自另一格的
        横轴（在经纬度格上拖动时），拿存着的 x 会把竖线甩到画外；自定义
        横轴/序号轴则要按时刻找行，再把这一行的横轴值画出来。
        """
        if t is None or not np.isfinite(float(t)):
            return float(x)
        if self._ab_is_time_axis():
            return float(t)
        got = self.x_at_time(float(t))
        if got is None:
            return float(x)
        return float(got)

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
        rect = self._plot.vb.sceneBoundingRect()
        for t, xv in self._ab_axis_pos:
            p = self._plot.vb.mapViewToScene(QPointF(float(xv), float(y0)))
            try:
                w = float(t.boundingRect().width())
            except (AttributeError, TypeError, ValueError):
                w = 0.0
            t.setPos(_clamp_chip_x(p.x(), w, rect.left(), rect.right()),
                     p.y() + 2)
            t.setVisible(True)   # A-B 自己的时刻块，不受游标开关影响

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

    def set_ab_points(self, points: list[tuple]) -> None:
        """非时间横轴用的"对应数据点"：(x, y, 颜色) 或 (x, y, 颜色, "A"/"B")。

        第四个元素是可选的 A/B 标签：给了就在读数框前面写成 "A (x, y)"，
        和三维页的标法一致；不给就只写 (x, y)。
        """
        self._ab_points = list(points or [])
        if self._ab_on:
            self._refresh_ab_marks()

    def _ab_is_time_axis(self) -> bool:
        """横轴是不是"时间"：日期列算，SysTime/时间 这类秒数数值列也算。"""
        return self._xkind == "time" or (self._xkind == "value"
                                         and _timeish(self._xlabel))

    def _pair_readout(self) -> bool:
        """横轴是自定义数值列时，读数写成 (x, y)；时间轴与序号轴只写 y。

        自定义横轴（马赫数、高度这类）下，"这个数对应哪一行"必须靠 x 才认
        得出来；时间轴的 x 已经写在刻度行上，序号轴的 x 只是行号，都没有
        重复写一遍的价值。频谱横轴是频率，也算数值轴，显示 (x, y) 有意义。
        """
        return self._xkind == "value" and not self._ab_is_time_axis()

    def _xy_nearest_mode(self) -> bool:
        """游标取点是否要 x、y 一起比（仅折返的自定义横轴需要）。

        频谱的横轴虽然也是数值，但它是单调的频率——按 x 取点就能让所有曲线
        落在同一条竖线上，读数位置才统一。只有会来回折返的航迹轴（同一空速
        对应爬升/下降多段）才需要拿 y 距离消歧。
        """
        return self._pair_readout() and not getattr(self, "_is_spectrum", False)

    def _fmt_xy(self, x: float, y: float) -> str:
        """读数框里的 (x, y)：x/y 各自走与底栏一致的口径。"""
        return f"({_fmt_label(x)}, {_fmt_label(y)})"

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
            rect = self._plot.vb.sceneBoundingRect()
            # A 的读数默认在线左侧、B 的默认在线右侧；贴到子图边缘时按实际
            # 文字宽度翻到另一侧并夹住整块，不再伸出绘图区压到隔壁格。
            for x, want_side in ((a, 1.0), (b, 0.0)):
                for key, px, py, row in self.ab_points_at(x):
                    color = self._color.get(key, PALETTE[0])
                    dy = self.disp_y(key, px, py, row)
                    dots.append((px, dy, color))
                    fy = (dy - y0) / vspan
                    ax_y = 0.0 if fy > 0.9 else (1.0 if fy < 0.16 else 0.5)
                    r = self._ab_text_item(
                        _fmt_label(py), color, anchor=(want_side, ax_y),
                        fill=_label_brush(235),
                        border=pg.mkPen(color, width=1.0), z=27)
                    try:
                        w = float(r.boundingRect().width())
                    except (AttributeError, TypeError, ValueError):
                        w = 0.0
                    pxs = self._plot.vb.mapViewToScene(QPointF(px, dy)).x()
                    side = _side_for_readout(
                        pxs, w, rect.left(), rect.right(), want_side)
                    if side != want_side:
                        r.setAnchor((side, ax_y))
                    off = -span * 0.006 if side else span * 0.006
                    r.setPos(_clamp_anchored_x(
                        px + off, w, rect.left(), rect.right(), side),
                        dy + (vspan * 0.05 if fy < 0.16 else 0.0))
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
            # 点旁边补读数：自定义横轴只看点认不出是哪个值，写成 (x, y)；
            # 带 A/B 标签的点照三维页的写法加上前缀（A (x, y)），和游标对得上号
            for pt in pts:
                px, py, color = float(pt[0]), float(pt[1]), str(pt[2])
                tag = str(pt[3]) if len(pt) > 3 and pt[3] else ""
                fy = (py - y0) / vspan
                fx = (px - x0) / span
                want_ax = 1.0 if fx > 0.9 else 0.0
                ay = 0.0 if fy > 0.9 else (1.0 if fy < 0.1 else 0.5)
                text = f"{tag} {self._fmt_xy(px, py)}" if tag else self._fmt_xy(px, py)
                r = self._ab_text_item(
                    text, color, anchor=(want_ax, ay),
                    fill=_label_brush(235),
                    border=pg.mkPen(color, width=1.0), z=27)
                try:
                    w = float(r.boundingRect().width())
                except (AttributeError, TypeError, ValueError):
                    w = 0.0
                rect = self._plot.vb.sceneBoundingRect()
                pxs = self._plot.vb.mapViewToScene(QPointF(px, py)).x()
                ax = _side_for_readout(
                    pxs, w, rect.left(), rect.right(), want_ax)
                if ax != want_ax:
                    r.setAnchor((ax, ay))
                r.setPos(_clamp_anchored_x(
                    px + (-span * 0.008 if ax else span * 0.008),
                    w, rect.left(), rect.right(), ax),
                    py + (vspan * 0.03 if fy < 0.1 else 0.0))

    def _on_ab_view_change(self, *_a) -> None:
        """纵轴范围变了：轴下的时间标签要跟着贴到新的轴线上。"""
        if self._event_items:
            self._refresh_event_label_y()
        if getattr(self, "_time_chip", None) is not None \
                and self._time_chip.isVisible():
            # 缩放/平移后刻度行跟着动，游标时间块要重新贴过去
            self._sync_time_chip(float(getattr(self._time_chip, "_last_x", 0.0)))
        if not getattr(self, "_ab_on", False):
            return
        self._ab_view_timer.start()

    @cvprof.timed('_on_mouse_moved')
    def _on_mouse_moved(self, pos) -> None:
        """十字光标与读数。鼠标事件本身走 viewport 的事件过滤器。"""
        now = time.monotonic()
        # 只对曲线很多的情况节流（保留原有口径）：少曲线但密集/重叠时的
        # 卡顿主要来自双重 event 触发和无条件 setHtml（都已单独修掉），
        # 这里不再加更激进的节流——它会让连续快速移动的读数跟不上鼠标。
        if len(self._curves) > 30 and now - self._hover_last < 0.012:
            return
        self._hover_last = now
        # 画箭头（含拖端点）时收起悬停十字线：竖线追着鼠标，正好压在预览线上
        if (self._arrow_pending or self._arrow_draw_entry is not None
                or self._arrow_handle_drag is not None):
            self._hide_cursor()
            return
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
        # 自定义横轴（马赫数、高度这类）下，同一条曲线的 x 会来回折返：只按 x
        # 找"最近点"会挑到另一段航程上的点，读数框就飘到曲线别处去了。这种
        # 情况按"离鼠标最近的点"取（x、y 一起比），读数才和看到的那一段对得上。
        xy_nearest = self._xy_nearest_mode()
        is_spectrum = getattr(self, "_is_spectrum", False)
        (vx0, vx1), (vy0, vy1) = self._plot.vb.viewRange()
        xspan = max(1e-12, vx1 - vx0)
        yspan = max(1e-12, vy1 - vy0)

        values: dict[str, float] = {}
        xs, ys, brushes = [], [], []
        # #9：一次鼠标移动里每条曲线的最近点/显示 y 只算一次。原先这里和
        # _sync_hover_labels 各查一遍最近点、disp_y 内部还查一遍（共三遍），
        # 曲线多时是热路径。near 把结果带给标签同步，消除重复查找。
        near: dict[str, tuple[float, float, float]] = {}   # key -> (px, raw_py, py)
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None:
                continue
            xd_arr, yd_arr = pair
            if xd_arr.size == 0:
                continue
            if xy_nearest:
                i = self._nearest_xy_index(key, xd_arr, float(pt.y()),
                                           xd, xspan, yspan)
            else:
                i = _nearest_index(xd_arr, xd, sorted_ok=self._xsorted.get(key))
            px, yd = float(xd_arr[i]), float(yd_arr[i])   # yd 是原始工程值
            # 显示 y 直接按这一行取：disp_y 会再按 x 找一次最近点，自定义横轴
            # 折返时会落到另一行，圆点就离开鼠标了
            py = self.disp_y(key, px, yd, i)
            near[key] = (px, yd, py)
            name, tag = self._meta.get(key, (key, ""))
            values[f"{tag}/{name}" if tag else name] = yd
            xs.append(px)
            ys.append(py)
            brushes.append(_dot_brush(self._color.get(key, PALETTE[0])))

        self._vline.setPos(xd)
        # 折返的自定义横轴只标点、不画竖线（横轴不是单调量，竖线没有含义）；
        # 频谱是单调频率轴，必须画竖线，多个读数框都贴在这条线上。
        show_vline = bool(CURSOR_CONFIG.get("vline", True))
        _vl_on = (not xy_nearest or is_spectrum) and show_vline
        self._vline.setVisible(_vl_on)
        # 三个效果全关时圆点也不留：它标的是读数/竖线指到的那些点，
        # 没有任何一种效果时只剩一个光秃秃的圆点跟着鼠标，没有意义。
        _effects = cursor_effects_on()
        self._sync_time_chip(xd, _effects)
        self._dots.setData(x=xs, y=ys, brush=brushes)
        self._dots.setVisible(bool(xs) and _effects)
        self._sync_hover_labels(xd, near)
        self.hovered.emit(self, xd, values)

    def _nearest_xy_index(self, key: str, xs: np.ndarray, yd: float,
                          xd: float, xspan: float, yspan: float) -> int:
        """离鼠标最近的点：x、y 各自按当前量程归一后比距离。

        自定义横轴下同一条曲线的 x 会来回折返（同一个空速对应爬升、盘旋、
        下降好几段），只按 x 找最近点会挑到另一段航程上的采样，读数框就
        飘到曲线别处去。归一化相当于按屏幕像素比距离，和肉眼判断一致。
        """
        arr = self._disp.get(key)
        if arr is None or arr.size != xs.size:
            arr = None
        dx = (xs - xd) / xspan
        d = dx * dx
        if arr is not None:
            dy = (arr - yd) / yspan
            d = d + dy * dy
        d = np.where(np.isfinite(d), d, np.inf)
        if not np.isfinite(d).any():
            return _nearest_index(xs, xd, sorted_ok=self._xsorted.get(key))
        return int(np.argmin(d))

    def _sync_hover_labels(self, xd: float,
                           near: dict[str, tuple[float, float, float]]) -> None:
        """鼠标处的读数：和 A 游标同样的白底彩框，跟着曲线走、移开就隐藏。

        near 由 _on_mouse_moved 传入（key -> px, raw_py, py），避免重复求最近点。
        """
        if not bool(CURSOR_CONFIG.get("readout", True)):
            # 关掉读数：still 清掉旧的（seen 为空 → 下面统一隐藏）
            for lab in self._hover_labels.values():
                lab.setVisible(False)
            return
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        span = max(1e-12, x1 - x0)
        vspan = max(1e-12, y1 - y0)
        pair = self._pair_readout()
        seen: set[str] = set()
        for key, (px, raw_py, py) in near.items():
            color = self._color.get(key, PALETTE[0])
            lab = self._hover_labels.get(key)
            if lab is not None and lab.scene() is None:
                # 被别处移出场景过（清空/重建）：重挂一次，别让读数永远黑着
                self.addItem(lab, ignoreBounds=True)
            if lab is None:
                lab = pg.TextItem("", anchor=(0, 0.5),
                                  fill=_label_brush(235),
                                  border=pg.mkPen(color, width=1.0))
                lab.setZValue(29)
                self.addItem(lab, ignoreBounds=True)
                self._hover_labels[key] = lab
            size = max(7, self.eff_font_pt() - 1)
            ink = self._fmt_xy(px, raw_py) if pair else _fmt_label(raw_py)
            html = (f"<span style='font-size:{size}pt; color:{color}'>"
                    f"{ink}</span>")
            # 文本/配色没变就不重设 HTML：setHtml 会重建整个 QTextDocument，
            # 鼠标在密集曲线上移动时这是最贵的一步。refresh_theme 会清空缓存
            # （见下），所以切主题后读数颜色照样更新。
            if getattr(lab, "_last_html", None) != html:
                lab.setHtml(html)
                lab._last_html = html
            fy = (py - y0) / vspan
            fx = (px - x0) / span
            ax_x = 1.0 if fx > 0.9 else 0.0
            ax_y = 0.0 if fy > 0.9 else (1.0 if fy < 0.1 else 0.5)
            # 锚点只在贴边时才变；setAnchor 会触发一次几何重算，别每次都调
            anchor = (ax_x, ax_y)
            if getattr(lab, "_last_anchor", None) != anchor:
                lab.setAnchor(anchor)
                lab._last_anchor = anchor
            lab.setPos(px + (-span * 0.006 if ax_x else span * 0.006),
                       py + (vspan * 0.045 if fy < 0.1 else 0.0))
            lab.setVisible(True)
            seen.add(key)
        for key, lab in self._hover_labels.items():
            if key not in seen:
                lab.setVisible(False)

    def _sync_time_chip(self, xd: float, active: bool = True) -> None:
        """游标时间块：贴在横轴刻度行，显示当前横轴值。

        和 A-B / 时间点的时刻块用同一套画法（scene 级图元、anchor=(0.5,0)、
        z=60、同样的字色底色、贴轴线下方 2px），三者在同一行里看着是一路的。

        「时间块」开关管的就是这一块——不是 A-B / 时间点轴下那些时刻块，
        那些属于各自的功能。它与竖线是两个独立开关：关掉竖线但留着时间块
        时，块照样显示（只是没有线可依）。
        """
        if not active or not bool(CURSOR_CONFIG.get("timeblock", True)):
            self._time_chip.setVisible(False)
            return
        (_x0, _x1), (y0, _y1) = self._plot.vb.viewRange()
        p = self._plot.vb.mapViewToScene(QPointF(float(xd), float(y0)))
        size = max(7, self.eff_font_pt() - 1)
        html = (f"<span style='font-size:{size}pt; color:{AXIS_CHIP_FG}'>"
                f"{self._ab_fmt_x(xd)}</span>")
        # 和读数框一样缓存：数值没变就不重建 QTextDocument
        if getattr(self._time_chip, "_last_html", None) != html:
            self._time_chip.setHtml(html)
            self._time_chip._last_html = html
        self._time_chip._last_x = float(xd)
        self._time_chip.setPos(p.x(), p.y() + 2)
        self._time_chip.setVisible(True)
