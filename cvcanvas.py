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
import cvqt  # noqa: F401  (Win7 兼容：须在 pyqtgraph 之前)
import pyqtgraph as pg
from pyqtgraph.graphicsItems.LegendItem import ItemSample as _LegendSample
from pyqtgraph.graphicsItems.ScatterPlotItem import drawSymbol as _draw_symbol
from pyqtgraph.icons import invisibleEye as _invisible_eye
from PySide6.QtCore import (QEvent, QLineF, QPoint, QPointF, QRect, QRectF,
                            QTimer, Qt, Signal)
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


def _ensure_labelitem_family() -> None:
    """给旧版 pyqtgraph 的 LabelItem 补上图例字体族（Win7/PySide2 用 0.13.x）。

    pyqtgraph 0.14 才在 LabelItem.setText 里支持 ``family``，0.13.3（Python 3.8
    能装的最后一个版本）只认 size/bold/italic，``setAttr("family", …)`` 被
    静默忽略，图例里的中文字体回退链（Arial+宋体）就落不到实际渲染上。
    这里只在旧版本上补一份等价实现，新版保持原样。
    """
    try:
        from pyqtgraph.graphicsItems.LabelItem import LabelItem
        from pyqtgraph import getConfigOption
    except Exception:
        return
    code = getattr(LabelItem.setText, "__code__", None)
    if code is not None and "family" in code.co_consts:
        return

    def _set_text(self, text, **args):
        self.text = text
        opts = self.opts
        for k in args:
            opts[k] = args[k]
        optlist = []
        color = opts.get("color")
        if color is None:
            color = getConfigOption("foreground")
        color = pg.mkColor(color)
        optlist.append("color: " + color.name(QColor.NameFormat.HexArgb))
        if "family" in opts:
            optlist.append("font-family: " + opts["family"])
        if "size" in opts:
            optlist.append("font-size: " + opts["size"])
        if "bold" in opts and opts["bold"] in (True, False):
            optlist.append("font-weight: " + ("bold" if opts["bold"] else "normal"))
        if "italic" in opts and opts["italic"] in (True, False):
            optlist.append("font-style: " + ("italic" if opts["italic"] else "normal"))
        full = "<span style='%s'>%s</span>" % ("; ".join(optlist), text)
        self.item.setHtml(full)
        self.updateMin()
        self.resizeEvent(None)
        self.updateGeometry()

    LabelItem.setText = _set_text


_ensure_labelitem_family()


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

# -- 渲染：一套按列绘制 ----------------------------------------------------
# 所有曲线都走 _fast_curve_paint（挂在 PlotCurveItem.paint 上），不再切换
# pyqtgraph 的 peak / mean / subsample 三态：那三种都在"减点"，而减点必然
# 有损——peak 每列固定输出 (max, min)，连完美斜线都画成 1,0,2,1,3,2 的等距
# 锯齿（幅度 = 一列的数据跨度，陡坡上就是好几像素）。
#
# 按列聚合本身并不贵：横轴单调时用 searchsorted 切列，8.9 万点 0.17ms、
# 100 万点 0.5ms（argsort 要 27.8ms，所以单调判定很值钱）。
#
# 每列输出：
#   1. 趋势段：列左边界"首点" → 右边界"末点"，方向随首末大小（上升列由低
#      到高、下降列由高到低），相邻列因此不会来回折返；
#   2. 极值竖线：列内若还有超出首末范围的余量（尖峰、坏点、列内折返），
#      补一根 [min, max] 竖线把它保住；
#   3. 满幅列（列内极差 > 量程一半，且列内中段几乎无点）改 fillRect：0↔360
#      这类跳变，竖条拼起来就是实心色块。
#
# 线段一律 drawLines，不用 drawPolyline：同样几何、2600 段跨 10px，实测
# drawPolyline 263ms、drawLines 6.9ms——stoker 在密集折返上会爆。
_FULL_COL_RATIO = 0.5      # 列内极差超过纵轴量程这个比例，才算"满幅列"
_FULL_MID_FRAC = 0.30      # 满幅列还要求列内中段点数占比低于它（排正弦/斜坡）
# 列内除首末点之外还有这么多像素的余量，才补一根极值竖线：平滑斜线的余量
# 接近 0（补了只是把线加粗），尖峰/噪声的余量很大（必须保住）。
#
# "像素"的单位跟着 painter 的用户坐标系走，**不恒定**（实测过，别凭直觉推）：
#   · 屏幕绘制：QPainter 的 world transform 不含 devicePixelRatio，DPR 在
#     deviceTransform 里由 Qt 统一放大，所以 1 单位 = 1 逻辑像素；
#   · 2 倍导出：QGraphicsView.render() 把倍率乘进了 world transform
#     （同一视图 m11 0.2563 → 0.5125、w/vbw = 2.0），1 单位 = 1 设备像素。
# 于是同一个 1.5 在 2x 导出图里只相当于 0.75 逻辑像素——判定偏严，只会把
# 更多列当"有余量"去画整列竖线（那与趋势段+补缝是同一片墨），不会漏墨。
#
# **不要**为了"单位统一"改成 `_EXTRA_EXTENT_PX * scale`：那会把 2x 导出的门槛
# 放宽一倍，导出图与现在不同，而需要修的"漏补缝"本身并不存在。
_EXTRA_EXTENT_PX = 1.5
# 抗锯齿按"本次实际要画多少像素"决定，不按点数。实测 drawLines 1300 段：
# 总长 2.6 万像素时 AA 开 2.0ms、关 0.5ms；5.2 万像素时开 21.9ms、关 0.7ms
# ——跨过某个密度之后 AA 的光栅化成本陡增，而那时线段已经密到看不出边缘
# 柔化。超过这个长度就关掉。
#
# 单位与 `_EXTRA_EXTENT_PX` 同一套（跟随 painter 坐标系）：2x 导出时算进来的
# 是设备像素，等于把门槛收紧一半，AA 关得更早、边缘略硬，几何不受影响。
_AA_SEG_PX_LIMIT = 30_000.0


def _want_aa(enabled: object, path_px: float) -> bool:
    """这一笔要不要开抗锯齿：用户/全局关掉就不开；路径太长也关。

    单独拎出来是为了能单测：实测 drawLines 1300 段、总长 2.6 万像素时
    AA 开 2.0ms、关 0.5ms；5.2 万像素时开 21.9ms、关 0.7ms——过了某个密度
    AA 的成本陡增，而那时线段已经密到看不出边缘柔化。
    """
    return bool(enabled) and path_px <= _AA_SEG_PX_LIMIT


def _cols_useful(n_pts: int, w: int) -> bool:
    """窗口里的点够不够"按列画"：每个像素列至少摊到两个点。

    放大到某个程度之后，窗口里只剩几百个点、却仍铺满上千个设备像素列，按
    列聚合就退化成一列一个点：趋势段两端是同一个点（长度 0），只剩一段 1
    像素的水平短线；相邻点之间还隔着十几个空列，补缝逻辑按"列号相邻"判也
    接不上——屏幕上就是一条由小点组成的虚点线（放大后"曲线变成一个个点"）。

    阈值取两倍列数而不是一倍：一列只摊到一个点时，按列重建出来的折线跟
    直接画点几乎没区别，却多了一层列边界取整；而到这个量级原折线的成本
    本来就只有十几毫秒（实测 1200 宽、267 点 7.0ms、2667 点 10.1ms），
    比按列聚合还快一点（12.3ms）。交回有序折线最保真，也最快。
    """
    return n_pts >= 2 * max(2, int(w))


def _col_minmax(x: np.ndarray, y: np.ndarray, x0: float, x1: float,
                w: int, sorted_x: bool = False) -> tuple[
                    np.ndarray, np.ndarray, np.ndarray,
                    np.ndarray, np.ndarray, np.ndarray, np.ndarray,
                    np.ndarray]:
    """按像素列聚合：(列号, 列内最小, 列内最大, 首点, 末点, 每列起点,
    每列点数, 列序下的 y)。

    "首点/末点"以 x 为准（列内最左 / 最右），绘制靠它判趋势：上升列从低到
    高、下降列从高到低，相邻列才不会来回折返。

    横轴单调时用 searchsorted 直接切列（8.9 万点 0.17ms、100 万点 0.5ms），
    否则退回按列排序（50 万点 14ms）。单调标记由调用方给，见 _fast_xsorted。
    调用方保证 x/y 已过滤非有限值，且 w >= 1。

    末位返回的 yord 是"按列排好序"的 y，``_col_mid_frac`` 必须用它——非
    单调横轴下 starts 指的是重排后的数组，拿原始 y 会错位。
    """
    if sorted_x:
        # 只用内部边界切列，首列从 0 起、末列到 size 为止：拿两侧边界一起
        # searchsorted 会漏掉"恰好等于视野右边界"的那个点（视图 autoRange
        # 或 setXRange(0, n-1) 时就会这样），后面按列统计的形状就对不上。
        edges = np.linspace(x0, x1, w + 1)[1:-1]
        starts = np.r_[0, np.searchsorted(x, edges, side="left")]
        counts = np.diff(np.r_[starts, x.size])
        keep = counts > 0
        cols = np.flatnonzero(keep)
        starts = starts[keep]
        counts = counts[keep]
        return (cols,
                np.minimum.reduceat(y, starts),
                np.maximum.reduceat(y, starts),
                y[starts],
                y[starts + counts - 1],
                starts, counts, y)
    px = ((x - x0) / (x1 - x0) * w).astype(np.int32)
    np.clip(px, 0, w - 1, out=px)
    # 先按列、列内再按 x 排：横轴折返时数组顺序不等于左右顺序，直接用原
    # 顺序取首末点会把"趋势"判反（上升列画成下降列，相邻列就折返了）。
    order = np.lexsort((x, px))
    cols_all = px[order]
    ys = y[order]
    starts = np.r_[0, np.flatnonzero(np.diff(cols_all)) + 1]
    counts = np.diff(np.r_[starts, ys.size])
    return (cols_all[starts],
            np.minimum.reduceat(ys, starts),
            np.maximum.reduceat(ys, starts),
            ys[starts],
            ys[starts + counts - 1],
            starts, counts, ys)


def _col_mid_frac(y: np.ndarray, starts: np.ndarray, counts: np.ndarray,
                  lo: np.ndarray, hi: np.ndarray,
                  idx: np.ndarray | None = None) -> np.ndarray:
    """每列的点落在"列内中段"（两端各留 15%）的比例。

    跳变曲线（0↔360、二值方波）一列里只有两端两簇点，中段整段没有采样，
    这个值接近 0；正弦、斜坡这类连续曲线一列里是均匀铺开的一小段，值在
    0.7 上下。两者都可能"列内极差接近满量程"，光看极差分不开，中段有没有
    点是关键——否则 2 万点的正弦在小画布上会被判成满幅，画成一排竖条。

    ``idx`` 给"候选列"（极差已经够满幅门槛的列）。校验候选列通常只有几十
    个（正弦/噪声曲线），这时逐列切片比把 8.9 万点的数组 repeat 三遍便宜
    一个数量级（实测 2.8ms → 0.1ms）。候选列多（跳变曲线几乎每列都是）时
    仍走整段向量化，避免上千次 Python 循环。
    """
    if idx is not None and 0 < idx.size <= 256:
        out = np.empty(idx.size, dtype=np.float64)
        for k in range(idx.size):
            i = int(idx[k])
            s, c = int(starts[i]), int(counts[i])
            span = float(hi[i] - lo[i])
            if c <= 0 or span <= 0:
                out[k] = 0.0
                continue
            seg = y[s:s + c]
            base, top = float(lo[i]), float(hi[i])
            band = 0.15 * span
            out[k] = float(np.count_nonzero((seg > base + band)
                                            & (seg < top - band))) / c
        return out
    if idx is not None:
        starts, counts = starts[idx], counts[idx]
        lo, hi = lo[idx], hi[idx]
        if counts.size == 0:
            return np.empty(0, dtype=np.float64)
        # 候选列通常是不连续的一小撮（只有个别列跨了大半量程）。下面按
        # starts/counts 分段统计，所以必须让"y 里只剩候选列的点"：
        #   · 只把 y 从首列切到末列不行——中间的候选外列会一起进来，点数
        #     对上 counts 之和（实机就是 y 84259 vs 上下界 48024，广播塌掉，
        #     paint 抛 ValueError，整个窗口画不出来）；
        #   · 用差分数组标出候选列覆盖的点，再一次压缩，压缩后的段首重新
        #     按 counts 累加即可，全程没有 Python 逐列循环。
        d = np.zeros(y.size + 1, dtype=np.int32)
        np.add.at(d, starts, 1)
        np.add.at(d, starts + counts, -1)
        y = y[np.cumsum(d[:-1]) > 0]
        starts = np.r_[0, np.cumsum(counts)[:-1]]
    span = hi - lo
    band = np.repeat(np.where(span > 0, span, 1.0), counts)
    lo_rep = np.repeat(lo, counts)
    hi_rep = np.repeat(hi, counts)
    mid = (y > lo_rep + 0.15 * band) & (y < hi_rep - 0.15 * band)
    return np.add.reduceat(mid.astype(np.float64), starts) / np.maximum(counts, 1)


def _gap_columns(sxl: np.ndarray, sxr: np.ndarray,
                 first: np.ndarray, last: np.ndarray,
                 min_px: float = 0.5) -> np.ndarray:
    """补缝要连的列对：返回下标 k，表示连"第 k 列末"→"第 k+1 列首"。

    判据两条，满足任一就补：

      · **横向有缝**：第 k+1 列的左沿离开第 k 列右沿超过半像素，说明中间夹着
        若干"没有采样点"的像素列，折线在那些列上是线性插值；
      · **纵向有跳**：第 k+1 列的首点离开第 k 列的末点超过半像素。列宽只有
        一像素、曲线又陡时，两列在**同一个 x 上**错开十几像素，屏幕上是断口。
        原来只看横向缝隙，这种"同列接缝"一律判成"不用补"，于是陡坡和跳变处
        断成一串短划——2026-12-11 用户截图报的"跳变曲线还是会中断"正是它。

    这里对**所有有数据的列**一视同仁，包括满幅列（以前只连"纯趋势列"，跳变
    两侧平台之间就留空白）。按数据列顺序连不会再把零星列连成横跨半屏的长
    斜线：相邻数据列之间本来就是折线的一笔。
    """
    if sxl.size < 2:
        return np.empty(0, dtype=np.int64)
    gap = sxl[1:] - sxr[:-1]
    vgap = np.abs(first[1:] - last[:-1])
    return np.flatnonzero((gap > min_px) | (vgap > min_px))


def _draw_window_polyline(p, xs, ys, tr, m11, m22, dx, dy,
                          x0, x1, y0, y1, pen, width, aa_flag) -> None:
    """把"视野内的有序折线"直接按设备坐标画出来。

    只在窗口点数少于两倍列数时用：那个量级按列聚合会退化成一列一个点，
    必须画折线才保真。但**不能交回 pyqtgraph 原实现**——它的 path 含全部
    数据（8.9 万点），antialias 打开时 Qt 要对整条 path 做抗锯齿光栅化，成本
    与"视野里有多少点"几乎无关：实测视野内只有 80 个点时单帧 35ms、1200 点
    时 71ms，而关掉 AA 只要 3.8 / 5.9ms。这里只拼可见点，AA 按实际路径长度
    决定，同一视图降到 4ms 上下。
    """
    fx = m11 * xs + dx
    fy = m22 * ys + dy
    if fx.size < 2 or not (np.isfinite(fx).all() and np.isfinite(fy).all()):
        return
    xa = fx.tolist()
    ya = fy.tolist()
    segs = [QLineF(a, b, c, d)
            for a, b, c, d in zip(xa[:-1], ya[:-1], xa[1:], ya[1:])]
    if not segs:
        return
    path_px = float(np.abs(np.diff(fx)).sum() + np.abs(np.diff(fy)).sum())
    p.save()
    p.resetTransform()
    p.setClipRect(tr.mapRect(QRectF(x0, y0, x1 - x0, y1 - y0)),
                  Qt.IntersectClip)
    stroke = QPen(pen)
    stroke.setWidthF(width)
    p.setPen(stroke)
    p.setRenderHint(QPainter.Antialiasing, _want_aa(aa_flag, path_px))
    p.drawLines(segs)
    p.restore()


def _ordered_decimate(fx, fy, budget: int) -> np.ndarray:
    """按原始行序把折线抽稀到约 budget 个点，保住每段的首末与 x/y 极值。

    折返横轴（经度、空速、姿态角作 X）只能按原始行序画参数折线，几十万点
    的 QPainterPath 单帧要描边 0.5~1 秒（Qt 的成本随 path 点数线性涨，关
    抗锯齿也躲不掉）。这里把连续行切成若干段，每段只留首点、末点和 x、y
    各自的最小/最大点（至多 6 个，保持原始行序），尖峰和整体包络不丢，
    点数降到 4×屏幕列宽的量级（通常几千点，单帧回到几毫秒）。

    返回挑中的下标（相对传入数组，升序）。
    """
    m = int(fx.size)
    if m <= budget or budget < 6:
        return np.arange(m)
    nseg = max(1, budget // 6)
    k = (m + nseg - 1) // nseg
    nseg = (m + k - 1) // k
    pad = nseg * k - m
    fx2 = np.concatenate([fx, np.full(pad, fx[-1])]) if pad else fx
    fy2 = np.concatenate([fy, np.full(pad, fy[-1])]) if pad else fy
    fxr = fx2.reshape(nseg, k)
    fyr = fy2.reshape(nseg, k)
    rows = np.arange(nseg)
    keep = np.zeros((nseg, k), dtype=bool)
    keep[:, 0] = True
    keep[rows, fxr.argmin(1)] = True
    keep[rows, fxr.argmax(1)] = True
    keep[rows, fyr.argmin(1)] = True
    keep[rows, fyr.argmax(1)] = True
    # 每段在原始数组里的最后一个真实点（补位列不算）
    last_col = np.minimum((rows + 1) * k, m) - rows * k - 1
    keep[rows, last_col] = True
    sel = np.flatnonzero(keep.ravel())
    return sel[sel < m]


def _draw_ordered_polyline(p, x, y, keep, tr, m11, m22, dx, dy,
                           x0, x1, y0, y1, pen, width, aa_flag,
                           w: int = 0) -> None:
    """横轴折返（自定义 X 列）的曲线：按**原始行序**画参数折线。

    按列聚合隐含一个前提："同一列里的点是同一段连续的 x"。经度、空速、
    姿态角这类列作横轴时这个前提不成立——去程和回程各有一段落在同一
    列上，按列取首末点 + 极值竖线会把整个回环压成一列一条竖条的实心
    色带，走势全丢（1.4.30 用户报的"非默认 X 轴的二维图曲线错乱"）。

    这里只画视野内的点（``keep``），两端各多带一个紧邻点，跨出边界的
    那一段也能画到边界；点与点连不连由它们在原数组里是否相邻决定——
    被筛掉/非有限的点自然断线，不会连出假直线。视野内点数超过
    ``4×设备列宽``（w）时先按段抽稀（见 ``_ordered_decimate``）：几十万点
    的 path 每帧描边要几百毫秒，抽稀后回到几毫秒且包络/尖峰不减。
    抗锯齿仍按本次实际路径长度决定（与 ``_draw_window_polyline`` 同一套判据）。
    """
    n = int(x.size)
    if n < 2:
        return
    k = keep.copy()
    k[1:] |= keep[:-1]
    k[:-1] |= keep[1:]
    idx = np.flatnonzero(k)
    if idx.size < 2:
        return
    xs, ys = x[idx], y[idx]
    fx = m11 * xs + dx
    fy = m22 * ys + dy
    if not (np.isfinite(fx).all() and np.isfinite(fy).all()):
        return
    rsel = None
    budget = max(2048, 4 * int(w)) if w > 0 else 0
    if budget and idx.size > budget:
        # 连续行是一笔；抽稀后仍以"段"决定首尾是否相连
        run = np.cumsum(np.r_[True, np.diff(idx) > 1])
        sel = _ordered_decimate(fx, fy, budget)
        if sel.size < 2:
            return
        fx = fx[sel]
        fy = fy[sel]
        idx = idx[sel]
        rsel = run[sel]
    if idx.size == n:
        path = pg.functions.arrayToQPath(fx, fy, connect="all")
        path_px = float(np.abs(np.diff(fx)).sum() + np.abs(np.diff(fy)).sum())
    else:
        conn = np.zeros(idx.size, dtype=np.int32)
        if rsel is not None:
            conn[:-1] = (rsel[:-1] == rsel[1:])
        else:
            conn[:-1] = (np.diff(idx) == 1)
        path = pg.functions.arrayToQPath(fx, fy, connect=conn,
                                         finiteCheck=False)
        linked = conn[:-1] > 0
        path_px = float(np.abs(np.diff(fx))[linked].sum()
                        + np.abs(np.diff(fy))[linked].sum())
    p.save()
    p.resetTransform()
    p.setClipRect(tr.mapRect(QRectF(x0, y0, x1 - x0, y1 - y0)),
                  Qt.IntersectClip)
    stroke = QPen(pen)
    stroke.setWidthF(width)
    p.setPen(stroke)
    p.setRenderHint(QPainter.Antialiasing, _want_aa(aa_flag, path_px))
    p.drawPath(path)
    p.restore()


def _fast_curve_paint(self, p, opt, widget) -> None:
    """PlotCurveItem.paint 的替代实现：按像素列画，绕开折返路径。

    每列出三样东西（见文件头"一套按列绘制"）：

      1. 趋势段：列左边界"首点" → 右边界"末点"，方向随首末大小，相邻列
         因此不折返；
      2. 边界补段：相邻两列首末差超过半像素就补一根竖向短线（每个像素列
         只有一个点时，趋势段是水平的一小截，不补就会看着像虚线）；
      3. 极值竖线：列内还有超出首末范围的余量时补 [min, max]，保住尖峰；
      4. 满幅列直接 fillRect，跳变曲线拼成实心色块。

    painter 这会儿带着"数据→设备"的变换，先取出仿射系数算像素坐标，再
    ``resetTransform`` 按像素画——不重置的话坐标会被变换第二遍，整条曲线
    缩到屏幕外（原型阶段踩过）。

    对数轴不用特殊处理：pyqtgraph 在进 paint 之前就把数据映射成 log10，
    viewRange 同样是 log10 坐标，这里的仿射换算原样成立。
    """
    # 填充、阶梯的曲线不接管：这些语义在按列聚合里没法保真，交回原实现
    # （没有降采样了，原实现画出来就是对的，只是密集跳变时慢一点）。
    if (self.opts.get("fillLevel") is not None
            or self.opts.get("stepMode")):
        return self._fast_orig(p, opt, widget)
    pen = self.opts.get("pen")
    if pen is None or pen.style() == Qt.NoPen:
        return
    if pen.style() != Qt.SolidLine:
        # 虚线按列拆段会把 dash 相位逐段归零，看着变实线；交回原实现
        return self._fast_orig(p, opt, widget)
    x, y = self.getData()
    if x is None or y is None or len(x) < 2 or len(y) < 2:
        return
    if not isinstance(x, np.ndarray):
        x = np.asarray(x, dtype=float)
    if not isinstance(y, np.ndarray):
        y = np.asarray(y, dtype=float)
    # 带 NaN 断点的曲线也交回原实现：按列聚合会把断点两侧接成一笔假线。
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

    tr = p.transform()
    m11, m12, m21, m22 = tr.m11(), tr.m12(), tr.m21(), tr.m22()
    dx, dy = tr.dx(), tr.dy()
    if abs(m12) > 1e-9 or abs(m21) > 1e-9:
        # 有旋转/斜切时"一列"在设备坐标里是斜的，矩形和竖线都不成立
        return self._fast_orig(p, opt, widget)
    w = int(round(abs(m11) * (x1 - x0)))
    if w < 2:
        # 绘图区窄到只有一列，按列聚合没有意义，交回原实现
        return self._fast_orig(p, opt, widget)

    # 笔宽是"逻辑像素"（QPen 的 widthF），而下面的几何按 painter 当前坐标系
    # 算：屏幕上就是逻辑像素（比例为 1），2 倍导出时 QGraphicsView.render() 把
    # 倍率乘进了 world transform（比例为 2），几何变成设备像素。两种情况下都
    # 得先把笔宽换到同一套单位，否则 2x 导出会把竖条画成一半宽、线也变细。
    # 比例用绘图区反推：vbw 是控件的逻辑宽度，w 是当前坐标系下的宽度。
    try:
        vbw = float(vb.width())
    except (AttributeError, TypeError, ValueError):
        vbw = 0.0
    scale = abs(m11) * (x1 - x0) / vbw if vbw > 0 else 1.0
    scale = scale if np.isfinite(scale) and scale > 0 else 1.0
    width = max(1.0, float(pen.widthF()) * scale)
    color = pen.color()

    # 只看视野内：clipToView 打开时 getData 已经切过，没打开的（横轴折返）
    # 在这儿补一刀。单调横轴才能二分；折返横轴不按列聚合，直接按原始行序
    # 画参数折线（见 _draw_ordered_polyline），移动平均/极值带那套不适用。
    xs, ys = x, y
    xw: np.ndarray | None = None
    yw: np.ndarray | None = None
    sorted_x = bool(getattr(self, "_fast_xsorted", False))
    if sorted_x:
        i0 = int(np.searchsorted(xs, x0, side="left"))
        i1 = int(np.searchsorted(xs, x1, side="right"))
        if i1 - i0 < 1:
            return
        # 折线分支还要用视野外紧邻的那一个点（见 _draw_window_polyline）：
        # 段是从视野外"跨进来"的，只取视野内的点会在左右边缘各缺一小截。
        # 按列聚合那边不能带这两个点，否则首末列的极值会被视野外的数据改掉。
        a = max(0, i0 - 1)
        b = min(xs.size, i1 + 1)
        xw, yw = xs[a:b], ys[a:b]
        xs, ys = xs[i0:i1], ys[i0:i1]
    else:
        # 折返横轴（自定义 X 列）：行序就是曲线走势，必须按原始行序画折线。
        # 这里只算"哪些点在视野内"，紧邻点与断线判定交给 _draw_ordered_polyline。
        keep = (np.isfinite(xs) & np.isfinite(ys)
                & (xs >= x0) & (xs <= x1))
        if not keep.any():
            return
        _draw_ordered_polyline(p, xs, ys, keep, tr, m11, m22, dx, dy,
                               x0, x1, y0, y1, pen, width,
                               self.opts.get("antialias", True), w)
        return

    # 放大到窗口点数少于两倍设备列数：按列聚合会变成"一列一个点"，见
    # ``_cols_useful``。这个量级直接画视野内的有序折线，保真也快。
    if not _cols_useful(int(xs.size), w):
        _draw_window_polyline(p,
                              xs if xw is None else xw,
                              ys if yw is None else yw,
                              tr, m11, m22, dx, dy, x0, x1, y0, y1,
                              pen, width, self.opts.get("antialias", True))
        return

    cols, lo, hi, first, last, starts, counts, yord = _col_minmax(
        xs, ys, x0, x1, w, sorted_x)
    if cols.size == 0:
        return

    col_w = (x1 - x0) / w
    sxl = m11 * (x0 + cols * col_w) + dx
    sxr = sxl + m11 * col_w
    sy_first = m22 * first + dy
    sy_last = m22 * last + dy
    sy_lo = m22 * lo + dy
    sy_hi = m22 * hi + dy
    top = np.minimum(sy_lo, sy_hi)
    bottom = np.maximum(sy_lo, sy_hi)

    # "列内余量"：列的实际跨度超出"首点→末点"那一段的像素数。趋势段撑不满
    # [min, max] 的列，不管后面判成"满幅"还是"有余量"，画出来都是同一条
    # "宽 = 笔宽、高 = [min, max]"的竖条（两条分支都是填充），判定不影响像素。
    extra_all = (bottom - top) - np.abs(sy_last - sy_first)

    full = (hi - lo) > _FULL_COL_RATIO * (y1 - y0)
    if full.any():
        # 只看极差会把正弦/斜坡也算成满幅（点数远多于列时，一列也跨大半
        # 量程），再加"列内中段几乎没有点"才分得开。但只校验"余量撑不满竖条"
        # 的列——其余列判不判都一样，而这一步的判据按**视图高度**算：带占屏
        # 越大，"极差过半量程"的门槛越低，几乎每列都成候选，8.9 万点每帧的
        # repeat/cumsum 要 2ms 以上，正是"曲线占满屏幕时卡顿"的来源。
        cand = np.flatnonzero(full & (extra_all <= _EXTRA_EXTENT_PX))
        full[:] = False
        if cand.size:
            full[cand] = (_col_mid_frac(yord, starts, counts, lo, hi, cand)
                          < _FULL_MID_FRAC)

    p.save()
    p.resetTransform()
    # 与外层已有的裁剪取交集：导出到子区域、打印边距都可能已经设过 clip，
    # 直接 Replace 会画到目标区域之外。
    p.setClipRect(tr.mapRect(QRectF(x0, y0, x1 - x0, y1 - y0)),
                  Qt.IntersectClip)

    fidx = np.flatnonzero(full)
    if fidx.size:
        # 宽度取笔宽而不是列宽：列宽只有 1 设备像素，相邻满幅列之间会漏出
        # 白缝（跳变曲线看着像一排梳齿）。按笔宽铺，前后列重叠一点，正好
        # 复现原折线在过渡处的墨量。
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        half_w = width * 0.5
        for i in fidx:
            cx = (float(sxl[i]) + float(sxr[i])) * 0.5
            p.fillRect(QRectF(cx - half_w, float(top[i]), width,
                              max(1.0, float(bottom[i] - top[i]))), color)
        p.setBrush(Qt.NoBrush)

    nidx = np.flatnonzero(~full)
    if nidx.size:
        na = sxl[nidx]
        nb = sxr[nidx]
        nf = sy_first[nidx]
        nl = sy_last[nidx]
        ntop = top[nidx]
        nbot = bottom[nidx]
        trend_px = np.abs(nl - nf)
        extent_px = nbot - ntop
        extra = extent_px - trend_px
        eidx = np.flatnonzero(extra > _EXTRA_EXTENT_PX)
        pidx = np.flatnonzero(extra <= _EXTRA_EXTENT_PX)
        # 趋势段只给"列内没有余量"的列。有余量的列画的是整条 [min, max]
        # 竖线，首末之间那一截本来就被它盖住，再画一遍纯属重复——噪声曲线
        # 1200 列因此多出 1200 段（drawLines 1200 段 2.7ms、2400 段 4.4ms）。
        #
        # 单点列（列内只有一个采样点）首末同点，趋势段长度 0，drawLines 遇到
        # 零长线段直接跳过——那一列就整根空着。一屏 800 列、2000 个点时约三分
        # 之一的列只有一个点，叠起来正是"曲线断成一串短划"（2026-12-11 用户
        # 截图报的"跳变曲线还是会中断"，平滑正弦也一样）。这类列补一根**横跨
        # 整列**的短线：列宽就 1 设备像素，接上左右两列，墨量与相邻列一样。
        # 高差不到半像素的多点列本来画出来也是水平短线，一并用同一个表达式。
        flat = trend_px <= 0.5
        nl_at = np.where(flat, nf, nl)
        segs = [QLineF(float(na[k]), float(nf[k]),
                       float(nb[k]), float(nl_at[k]))
                for k in pidx]
        # 先把要用的列取成一维数组再进推导。写成 ntop[eidx][k] 会让花式
        # 索引在**每次迭代**里重做一遍——1900 列就是 1900×1900 次元素搬运，
        # 4.5ms 全耗在这（放大到"能看见单个跳变"的区间时最明显）。
        _mid = ((na[eidx] + nb[eidx]) * 0.5) if eidx.size else na[:0]
        _top = ntop[eidx]
        _bot = nbot[eidx]
        # 补缝只补"相邻的两个纯趋势列"之间：有余量的列已经用整列竖线把缝盖
        # 住了，两个端点都在它自己的 [min, max] 里，补了也是白画（噪声曲线
        # 又省掉 1200 段）。
        #
        # 相邻以"有数据的列"为准（nidx 相邻），不是以 pidx 相邻：噪声数据里
        # 绝大多数列都有余量（画整列竖线），纯趋势列只是零星几个，pidx 里相邻
        # 的两项可能隔着几百个像素列。按 pidx 连会把它们直接连成一根横跨半屏
        # 的长斜线——就是"曲线里出现不明原因的直线"。跨空列（采样点没落进那
        # 几列）仍然连，那一段正是折线本身的插值。
        gap_px = 0.0
        # 补缝按**所有数据列**连，不再只管"纯趋势列"：跳变曲线的满幅列之间
        # 隔着没有采样点的像素列，排除满幅列就会留下一段空白。
        sel = _gap_columns(sxl, sxr, sy_first, sy_last)
        if sel.size:
            segs += [QLineF(float(sxr[k]), float(sy_last[k]),
                            float(sxl[k + 1]), float(sy_first[k + 1]))
                     for k in sel]
            gap_px = float(np.sum(np.abs(sy_first[sel + 1] - sy_last[sel])))
        # 抗锯齿按实际路径长度决定：密集长段打开就是几十毫秒，短段很便宜。
        # 只算这一帧真画了的部分（趋势段已只画 pidx 列）。
        path_px = (float(np.sum(nb[pidx] - na[pidx]))
                   + float(np.sum(trend_px[pidx]))
                   + float(np.sum(extra[eidx])) + gap_px)
        aa = _want_aa(self.opts.get("antialias", True), path_px)
        stroke = QPen(pen)
        stroke.setWidthF(width)
        p.setPen(stroke)
        p.setRenderHint(QPainter.Antialiasing, aa)
        # 整列的 [min, max] 竖线：本来就是"宽 = 笔宽、高 = 极值间距"的实心条，
        # 用矩形填充代替描边。同一片墨迹 fillRect 比 drawLines 快 2~2.5 倍
        # （1130 列 × 70% 屏高：3.14ms vs 1.36ms）——描边每段都要过一次
        # stroker，填充只是一次 span 铺色。噪声/跳变曲线里这类列几乎占满，
        # 曲线占屏面积越大差得越多，正是"放大后卡顿与面积相关"的来源。
        # 只在本来就没开抗锯齿时换（否则会把 AA 的柔边换成硬边）；
        # 半透明笔色也不换（重叠处会二次加深，描边路径没这个问题）。
        if eidx.size and not aa and color.alpha() >= 255:
            # save/restore 一起带着笔和刷子：只把刷子还回去、把笔留在 NoPen，
            # 后面那批趋势段会整批画不出来（正弦在带占屏大时只剩几条竖条）。
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            # 几何用笔宽原样填充，不做"向外取整"补偿。描边关掉抗锯齿后会把
            # 竖线铺到 2 个设备像素、上下各多咬 1 行，填充只占 1 列、按像素
            # 中心取行，所以密集噪声带的墨量会少 0.3%~5%（带越矮相对越明显，
            # 差的就是每条上下各 1 行的边）。试过补 0.5px/1.5px：密集带对上了，
            # 稀疏的阶梯数据反而粗 11%——那 1 行来自"相邻两列的描边互相搭上"，
            # 不是固定偏移。宁可略细，也不要更粗（粗了会显块状）。
            half = width * 0.5
            for x, ytop, ybot in zip(_mid.tolist(), _top.tolist(), _bot.tolist()):
                p.fillRect(QRectF(x - half, ytop, width, max(1.0, ybot - ytop)),
                           color)
            p.restore()
        elif eidx.size:
            segs += [QLineF(float(_mid[k]), float(_top[k]),
                            float(_mid[k]), float(_bot[k]))
                     for k in range(eidx.size)]
        p.drawLines(segs)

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
    primary = family or _DEFAULT_FONT
    f.setFamilies([primary, _CJK_FALLBACK])
    # Qt5（PySide2/Win7 兼容版）里 setFamilies 只填 families()，family() 仍停在
    # 默认的 Helvetica；补一次 setFamily 让 Qt5/Qt6 的 family() 都返回主字体，
    # 且实测不会冲掉刚设好的回退链。
    if f.family() != primary:
        f.setFamily(primary)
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


try:
    _PG_VER2 = tuple(int(x) for x in pg.__version__.split(".")[:2])
except Exception:  # noqa: BLE001
    _PG_VER2 = (0, 99)
# pyqtgraph 0.14 起 AxisItem 把轴线向外偏 1px（left/top -1、right/bottom +1），
# 正好压在 FrameItem 外扩 1px 的框线上；0.13.x（Win7 版用的版本）还画在
# ViewBox 边界上，于是坐标轴与边框之间留出一条 1px 缝。旧版由下面的
# generateDrawSpecs 包装补齐同样的偏移，新版原生已有、不再动。
_PG_NEEDS_AXIS_OFFSET = _PG_VER2 < (0, 14)


class _NoZeroTicksMixin:
    """tickLength=0 时 pyqtgraph 仍会 drawLine 一组零长度线段。"""

    def generateDrawSpecs(self, p):      # noqa: N802 (pyqtgraph 接口)
        result = super().generateDrawSpecs(p)
        if result is None or not _PG_NEEDS_AXIS_OFFSET:
            return result
        axisSpec, tickSpecs, textSpecs = result
        pen, p1, p2 = axisSpec
        # 与 pyqtgraph 0.14 的 offsets 同口径：垂直方向外移 1px 贴住框线，
        # 轴向两端各多伸 1px，四角才能和 FrameItem 的直角接上。
        if self.orientation == "left":
            p1 = QPointF(p1.x() - 1.0, p1.y() - 1.0)
            p2 = QPointF(p2.x() - 1.0, p2.y() + 1.0)
        elif self.orientation == "right":
            p1 = QPointF(p1.x() + 1.0, p1.y() - 1.0)
            p2 = QPointF(p2.x() + 1.0, p2.y() + 1.0)
        elif self.orientation == "top":
            p1 = QPointF(p1.x() - 1.0, p1.y() - 1.0)
            p2 = QPointF(p2.x() + 1.0, p2.y() - 1.0)
        elif self.orientation == "bottom":
            p1 = QPointF(p1.x() - 1.0, p1.y() + 1.0)
            p2 = QPointF(p2.x() + 1.0, p2.y() + 1.0)
        return (pen, p1, p2), tickSpecs, textSpecs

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
    legend_out = Signal(object)      # 图例被拖出子图：交给绘图区做成浮层（压在别格之上）
    legend_changed = Signal(object)  # 浮起状态下图例内容/样式变了，浮层要跟着重画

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
        # 走"按列绘制"的曲线（见 _fast_curve_paint）：除了带断点、填充、
        # 阶梯、虚线的，全都挂上。抗锯齿与否在 paint 里按本次路径长度决定，
        # 不再维护全局窗口结论——那是"换一种画法就翻脸"的根源。
        self._fast_keys: set[str] = set()
        self._legend_sig: tuple = ()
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
        # 数据提示（MATLAB 式 datatip）：Shift+左键加点，拖动吸附到最近采样点，
        # 选中后方向键沿数据走、Delete 删除。条目记住 key + 行号，
        # 画的是"曲线颜色的小方块 + 简化标记同款读数框"。
        self._tips: list[dict] = []
        self._selected_tip: dict | None = None
        self._tip_drag: dict | None = None
        self._tip_grab = ""          # "dot" 沿线滑 / "label" 绕点换角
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
        # 全透明 + 无边框 + 可拖动：图例挡曲线时直接拖走，压在曲线上也不糊
        # 一块底色（以前是半透明白底配方框，看着像贴了张便签）。
        self._legend = self._plot.addLegend(
            offset=(10, 6), labelTextColor=QColor(PLOT_FG), labelTextSize="9pt",
            brush=pg.mkBrush(None), pen=pg.mkPen(None),
            sampleType=_MarkLegendSample,
        )
        self._legend.setZValue(18)
        self._legend.setFlag(QGraphicsItem.ItemIsMovable, True)
        self._legend.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        # 改挂到 PlotItem 上：addLegend 默认把图例塞进 ViewBox，而 ViewBox 开了
        # ItemClipsChildrenToShape——图例被拖出绘图区就被整块裁掉（用户报的
        # "拖到子图外面就看不见了"）。PlotItem 不裁剪子项，拖到哪都还在，
        # 而且 z=18 也压得住坐标轴和曲线。
        self._legend.setParentItem(self._plot)
        self._legend_moved = False     # 用户拖过就按他摆的位置放，不再自动归位
        # 拖到子图外面之后，真图例交出去、改由绘图区的浮层画（QGraphicsView
        # 只画自己那一格，拖出边界就整块不见了——用户报的"拖到子图外还是消失"）
        self._legend_floating = False
        self._sync_legend_pos()
        self._plot.vb.sigResized.connect(self._sync_legend_pos)
        self._plot.geometryChanged.connect(self._sync_legend_pos)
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
        self.range_changed.emit(self, "x", float(rng[0]), float(rng[1]))
        self._sync_ticks("x")
        self._refresh_grids()
        self._arm_extreme_remark()
        self._arm_mark_budget()      # 视野里点数变了，标记该不该画要重新判断
        # 时间点那一列（名字/读数/时刻块）跟着竖线的像素位置走，X 缩放后重排
        self._refresh_event_label_y()

    @cvprof.timed('_on_y_range')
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

    @cvprof.timed('_mark_busy')
    def _mark_busy(self) -> None:
        """进入"正在缩放"状态：网格与参考线延后到 _end_busy 再刷新。

        抗锯齿不再随忙碌态开关：按列绘制把满幅列画成色块（本来就不用 AA），
        剩下的线段很短，开着也不贵，来回切反而让线条在拖动时忽粗忽细。
        """
        self._busy_timer.start()
        if self._busy:
            return
        self._busy = True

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
                        # 拖过之后就不再自动归位（_legend_moved），否则窗口
                        # 一改大小图例又跳回左上角。
                        self._legend.autoAnchor(self._legend.pos() + d)
                        self._legend_moved = True
                        self._check_legend_out()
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
        if getattr(self, "_grid_dirty", False):
            self._grid_dirty = False
            self._update_grids()

    def is_busy(self) -> bool:
        """正在拖动/缩放（供联动逻辑判断"这次范围变化是用户操作吗"）。"""
        return self._busy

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

    def _fast_ratio(self, key: str) -> float:
        """当前窗口里"真正的满幅列"占全部像素列的比例（诊断用）。

        渲染已经不看这个数了——每条曲线都按列画，满幅列在 paint 里逐列判。
        留着是为了排查"这条曲线为什么看着像色块"：

        1. 列内极差超过纵轴量程一半；
        2. 列内中段几乎没有点（见 ``_col_mid_frac``）——点只在两端成簇。

        只看第一条会把正弦/斜坡也放进来：点数远多于像素列时，连续曲线一列
        也跨掉大半个量程，但它是均匀铺开的。
        """
        pair = self._data.get(key)
        arr = self._disp.get(key)
        if pair is None or arr is None:
            return 0.0
        brk = self._breaks.get(key)
        if brk is not None and len(brk):
            return 0.0
        xs = np.asarray(pair[0], dtype=float)
        ys = np.asarray(arr, dtype=float)
        n = min(xs.size, ys.size)
        if n < 2:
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
        ok = np.isfinite(xs) & np.isfinite(ys)
        if not ok.all():
            xs, ys = xs[ok], ys[ok]
        if xs.size < 2:
            return 0.0
        try:
            w = int(self._plot.vb.width())
        except (AttributeError, TypeError, ValueError):
            w = 0
        if w < 8:
            return 0.0
        cols, lo, hi, _first, _last, starts, counts, yord = _col_minmax(
            xs, ys, x0, x1, w, bool(self._xsorted.get(key, False)))
        if cols.size == 0:
            return 0.0
        full = (hi - lo) > _FULL_COL_RATIO * (y1 - y0)
        if not full.any():
            return 0.0
        mid = _col_mid_frac(yord, starts, counts, lo, hi)
        return float(np.mean(full & (mid < _FULL_MID_FRAC)))

    def _apply_fast(self, key: str, on: bool) -> None:
        """把一条曲线切到/切离按列绘制，顺手同步横轴单调标记。

        单调标记给 paint 用：单调才能 searchsorted 切列（100 万点 0.5ms），
        否则得 argsort（28ms）。
        """
        item = self._curves.get(key)
        curve = getattr(item, "curve", None) if item is not None else None
        if curve is None:
            return
        curve._fast_xsorted = bool(self._xsorted.get(key, False))
        if on == getattr(curve, "_fast_paint", False):
            return
        _patch_fast_paint(curve, on)
        if on:
            self._fast_keys.add(key)
            # 按列绘制自己做聚合，再叠一层 pyqtgraph 降采样只是白算：
            # peak 会把每列压成 (max, min)，正是要消灭的锯齿来源。
            item.setDownsampling(auto=False)
        else:
            self._fast_keys.discard(key)
            self._apply_ds_method(key)
        curve.update()

    def _apply_fast_all(self) -> None:
        """给所有曲线挂上按列绘制（带断点的留在原实现）。

        不再按"满幅列占比够了才切"：平滑曲线也必须走同一条路径，否则它只能
        退到 peak/mean，而 peak 每列固定输出 (max, min)——平滑斜线也被画成
        等距锯齿。满幅列与趋势段的分流在 paint 里逐列做，不需要全局结论。
        """
        for key in self._curves:
            brk = self._breaks.get(key)
            self._apply_fast(key, not (brk is not None and len(brk)))

    def _apply_ds_method(self, key: str) -> None:
        """永久关掉 pyqtgraph 的降采样。

        按列绘制每帧自己做一次聚合（8.9 万点 0.17ms），再叠 peak/mean 只会
        把每列压成一个数——那正是"平滑段看着有锯齿"的来源。
        """
        item = self._curves.get(key)
        if item is not None:
            item.setDownsampling(auto=False, method="peak")

    def _apply_clip_policy(self, key: str) -> None:
        """按 x 是否单调决定 clipToView，并永久关掉自动降采样。

        clipToView 写死了"x 递增"：它用二分找可视区间（源码注释原话
        "clip-to-view always presumes that x-values are in increasing
        order"）。经纬度、空速、姿态角这类曲线 x 会来回折返，二分切出的
        区间是空的，整条线凭空消失、缩回去又出现（用户报过这个）。

        自动降采样则一律关掉：按列绘制自己做聚合，见 _apply_ds_method。
        """
        item = self._curves.get(key)
        if item is None:
            return
        ordered = bool(self._xsorted.get(key, False))
        if bool(item.opts.get("clipToView")) != ordered:
            item.setClipToView(ordered)
        self._apply_ds_method(key)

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

    def _rd(self) -> int:
        """图上读数的位数（绘图样式里设）。"""
        return getattr(self._style, "readout_digits", 2)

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
        # （出图时这一条会乘上导出加粗倍数，见 set_export_line_boost。）
        tick_offset = max(3, round(self.eff_font_pt() * 0.35))
        for side in ("left", "bottom"):
            ax = self._plot.getAxis(side)
            # 日期轴的月/日/时是多级文字（maxTextLevel 掐成 0 会一个都不显示）；
            # 数值轴和北京时间轴只有一级，保持 0 免得次刻度也标数字。
            date_axis = (isinstance(ax, pg.DateAxisItem)
                         and not isinstance(ax, _ClockAxisItem))
            ax.setStyle(tickFont=tick_font, tickTextOffset=tick_offset,
                        maxTextLevel=2 if date_axis else 0)
            ax.setTextPen(pg.mkPen(PLOT_FG))
            ax.enableAutoSIPrefix(False)
        self._apply_axis_pens()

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
        # 数据提示的读数框也吃字号：清掉文本缓存，让 _refresh_tip 重写 HTML
        if getattr(self, "_tips", None):
            for entry in list(self._tips):
                lab = entry.get("label")
                if lab is not None:
                    lab._cv_text_ink = None
            self._refresh_tips()

    def _refit_fonts(self) -> None:
        """尺寸稳定后按新短边重排字号：刻度/标题/标注/极值一起更新。"""
        if not self.isVisible():
            return
        self.apply_style(self._style)
        self.fonts_refit.emit()   # 字号变了，轴宽要按新字号重算

    def resizeEvent(self, ev) -> None:  # noqa: N802
        super().resizeEvent(ev)
        # 字号随短边变：排队重排（节流，避免拖拽时每帧 apply_style）。
        # 用 __dict__ 直接查：pyqtgraph 0.13 的 PlotWidget.__getattr__ 在
        # 构造期（plotItem 尚未建好）被 getattr(self, ...) 触发会无限递归。
        timer = self.__dict__.get("_font_refit_timer")
        if timer is not None:
            timer.start()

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
        self._legend.setBrush(pg.mkBrush(None))
        self._legend.setPen(pg.mkPen(None))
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

    def _apply_axis_pens(self) -> None:
        """两条坐标轴的线宽：屏幕上恒定 1px，出图时乘上导出加粗倍数。"""
        lw = 1.0 * getattr(self, "_line_boost", 1.0)
        for side in ("left", "bottom"):
            self._plot.getAxis(side).setPen(pg.mkPen(GRID, width=lw))

    def set_export_line_boost(self, boost: float = 1.0) -> None:
        """出图/复制时临时把轴线与方框加粗一档（1.0 = 屏幕上的观感）。

        图贴进 Word 时会被缩到版心宽度（约 0.6~0.7 倍），1px 的框线缩完再叠上
        Word 自己的抗锯齿，看着就是一条发灰的细线——用户报的"复制到 Word 后
        边框太细、颜色淡"。出图这一刻按倍数加粗，缩完正好还是 1px 的实线。
        屏幕上的显示不受影响：调用方渲染完必须复位成 1.0。
        """
        boost = max(1.0, float(boost))
        if abs(boost - getattr(self, "_line_boost", 1.0)) < 1e-6:
            return
        self._line_boost = boost
        self._apply_axis_pens()
        self._apply_box_pen()

    def _apply_box_pen(self) -> None:
        """坐标框线：这条线就是子图的边界，灰色即可。"""
        # ViewBox 自带的 border 以边界为中线，贴不准轴线，关掉
        self._plot.vb.border = None
        self._plot.vb.borderRect.setPen(pg.mkPen(None))
        # 方框与坐标轴同粗：轴线固定 1px，方框也固定 1px（第3条）
        pen = pg.mkPen(GRID, width=1.0 * getattr(self, "_line_boost", 1.0))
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

    def _sync_legend_pos(self, *_a) -> None:
        """把图例钉在绘图区左上角（用户拖过之后就按他摆的位置，不再归位）。

        图例现在挂在 PlotItem 上（为了拖出绘图区不被裁），而 PlotItem 的原点
        是整块控件的左上角：纵轴要留多宽、标题占多高，每次重排都会把 ViewBox
        往右下推一点。所以每次重排都要按 ViewBox 的当前位置重算一次锚点，
        否则图例会一点点往左上"漂"。
        """
        leg = getattr(self, "_legend", None)
        if leg is None or getattr(self, "_legend_moved", False):
            return
        try:
            origin = self._plot.vb.mapToParent(QPointF(0.0, 0.0))
        except RuntimeError:
            return
        leg.anchor((0.0, 0.0), (0.0, 0.0),
                   offset=(origin.x() + 10.0, origin.y() + 6.0))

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
        # 浮起时真图例是藏着的（画在绘图区浮层上），"该不该显示"要按浮起状态
        # 算，否则每次刷新都判成"状态不一致"，白白重建一遍。
        want = bool(items) and not getattr(self, "_legend_floating", False)
        if sig == self._legend_sig and self._legend.isVisible() == want:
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
        self._legend.setVisible(want)
        # 文字变长变短都要立刻重排：只靠 update() 时，图例盒子的尺寸有时
        # 要等下一次视野变化才跟着改，看着就像"设置没生效"。
        layout = getattr(self._legend, "layout", None)
        if layout is not None:
            layout.activate()
        self._legend.update()
        if getattr(self, "_legend_floating", False):
            # 浮层上的那份是另画的，内容、字号、颜色都得跟着重来一遍
            self.legend_changed.emit(self)

    # -- 图例浮层（拖出子图后由绘图区接管）---------------------------------
    def legend_rows(self) -> list[tuple[QPen, object, str]]:
        """浮层要画的内容：[(笔, 标记信息, 文字)]——与真图例同源同序。"""
        rows = []
        tag_on = bool(self._style.legend_tag)
        for k, item in self._visible_items():
            name, tag = self._meta.get(k, (k, ""))
            text = f"{tag}/{name}" if (tag_on and tag) else name
            pen = QPen(pg.mkPen(item.opts.get("pen")))
            rows.append((pen, getattr(item, "_legend_mark", None), text))
        return rows

    def legend_box(self) -> QRect:
        """图例在画布视口里的矩形（不可见时给空矩形）。"""
        leg = getattr(self, "_legend", None)
        if leg is None or not leg.isVisible():
            return QRect()
        r = leg.sceneBoundingRect()
        tl = self.mapFromScene(r.topLeft())
        br = self.mapFromScene(r.bottomRight())
        return QRect(tl, br).normalized()

    def _check_legend_out(self) -> None:
        """图例被拖到子图之外：交出去做浮层（本格只画自己，拖出就整块消失）。"""
        if getattr(self, "_legend_floating", False):
            return
        box = self.legend_box()
        if box.isNull():
            return
        vp = self.viewport().rect()
        # 留 1px 容差：贴边拖的时候不该反复"浮起—收回"
        if (box.left() >= vp.left() - 1 and box.top() >= vp.top() - 1
                and box.right() <= vp.right() + 1
                and box.bottom() <= vp.bottom() + 1):
            return
        self.legend_out.emit(self)

    def set_legend_floating(self, on: bool) -> None:
        """浮起/收回：浮起时藏掉真图例；收回时按默认锚点重新摆回左上角。"""
        on = bool(on)
        if on == getattr(self, "_legend_floating", False):
            return
        self._legend_floating = on
        if on:
            self._legend.setVisible(False)
            return
        self._legend_moved = False
        self._legend_sig = ()
        self._sync_legend_pos()
        self._refresh_legend()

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
        return pg.mkPen(color, width=w, style=ls)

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
            # 降采样一律关掉：按列绘制每帧自己聚合，见 _apply_ds_method。
            item.setDownsampling(auto=False, method="peak")
            item.setClipToView(True)
            self._curves[key] = item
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
        # setData 会重置 opts：抗锯齿按全局配置补回来（paint 里还会按本次
        # 路径长度再决定要不要关，见 _fast_curve_paint）。
        item.opts["antialias"] = bool(pg.getConfigOption("antialias"))
        # 记原始数组：clipToView 打开时 item.getData() 只给可视窗口内的片段，
        # 拿它算读数会在窗口边缘取错点。
        self._xsorted[key] = bool(x.size < 3 or np.all(np.diff(x) >= 0))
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
        # 策略要在 setData 之后、_xsorted 定好之后再落（setData 会重排 opts）
        self._apply_clip_policy(key)
        # 挂上按列绘制。带断点的曲线留在原实现（按列聚合会把断点两侧连成
        # 一笔假线），其余一律同一条路径——平滑曲线也一样，否则它只能退回
        # peak，而 peak 每列固定 (max, min)，平滑斜线也会画成锯齿。
        self._apply_fast_all()
        self._drawn[key] = sig
        # 数据重喂/换筛选后行数可能变了：提示按存下的 x 重新定位
        if getattr(self, "_tips", None):
            self._refresh_tips()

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
        item.opts["antialias"] = bool(pg.getConfigOption("antialias"))
        self._apply_ds_method(key)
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
            self._refresh_tips()         # 提示跟着这条曲线的显隐亮/灭

    def hide_curve(self, key: str) -> None:
        """只切可见性，量程缓存留着——再勾回来时不必重新切片。"""
        item = self._curves.get(key)
        if item is not None:
            item.setVisible(False)
            tip = self._selected_tip
            if tip is not None and tip.get("key") == key:
                self._select_tip(None)   # 看不见的提示不该继续占着方向键
            self._refresh_tips()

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
            self._fast_keys.discard(k)
            self._breaks.pop(k, None)
            self._yrange.pop(k, None)
            self._xrange.pop(k, None)
            self._drawn.pop(k, None)
            self._xsorted.pop(k, None)
        # 曲线没了，挂在它上面的数据提示也留不住：先按 key 清掉，避免
        # 留下"点还在、曲线不在"的孤儿条目。
        for entry in list(getattr(self, "_tips", [])):
            if entry.get("key") in targets:
                self.remove_data_tip(entry, notify=False)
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
        if entry is not None and getattr(self, "_selected_tip", None) is not None:
            # 提示与标注不是同一类东西，但方向键只能有一个归属：点了标注
            # 就把提示的选中态收掉，Delete 才不会删错对象。
            self._select_tip(None)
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
                         bool(getattr(self, "_x_date_only", False)),
                         self._rd())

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
            text = f"{tag} ({self._fmt_x_value(xv)}, {_fmt_value(yv, self._rd())})"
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
        if self._tip_at(pos) is not None:
            # 悬在提示上：整块可拖，给"抓取"手型
            self.setCursor(Qt.OpenHandCursor)
            return True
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

    # -- 数据提示（datatip）---------------------------------------------
    # 交互口径：
    #   添加  Shift + 左键点曲线附近；吸附到最近的采样点
    #   移动  按住提示拖动（拖动中实时吸附）；选中后 ←/→ 沿本曲线逐点走，
    #         ↑/↓ 换到相邻曲线同一位置
    #   删除  选中后 Delete / Backspace；Esc 取消选中
    # 读数框与"简化"时间点标记同一套：有名字三行（名称 / X: … / Y: …），
    # 没名字两行；贴点右侧、靠边自动翻面，颜色跟着曲线。

    def _tip_ink(self, key: str) -> str:
        return str(self._color.get(key, PALETTE[0]))

    def _tip_lines(self, key: str, row: int) -> list[str]:
        """读数文本：X 的口径与简化标记一致（数值轴用小数位，时间轴用刻度式）。"""
        pair = self._data.get(key)
        if pair is None:
            return []
        xs, ys = pair
        i = int(row)
        if not (0 <= i < min(xs.size, ys.size)):
            return []
        px, py = float(xs[i]), float(ys[i])
        x_txt = (_fmt_label(px, self._rd()) if self._pair_readout()
                 else self._ab_fmt_x(px))
        # 只留 X/Y 两行：框是全透明的，多一行列名会压在曲线上还读不清，
        # 颜色本身已经能区分是哪条曲线。
        return [f"X: {x_txt}", f"Y: {_fmt_label(py, self._rd())}"]

    def _tip_row_near(self, key: str, x: float, fallback: int = 0) -> int:
        """按 x 找最近行；用于工程载入/行数变化后的兜底。"""
        pair = self._data.get(key)
        if pair is None or pair[0].size == 0:
            return -1
        xs = pair[0]
        n = min(xs.size, pair[1].size)
        if n == 0:
            return -1
        try:
            xv = float(x)
        except (TypeError, ValueError):
            xv = float("nan")
        if not np.isfinite(xv):
            return min(max(int(fallback), 0), n - 1)
        return int(_nearest_index(xs[:n], xv, sorted_ok=self._xsorted.get(key)))

    def _tip_exact_row(self, key: str, x, row) -> int:
        """提示钉住的那个点还在不在当前数据里：在就返回行号，不在返回 -1。

        x 必须是**同一个采样值**（相对误差 1e-12，远小于任何采样间隔）。
        行号失效、按 x 也只能找到"相邻的另一个点"时，说明原来那个点已经被
        筛选掉了——这时整条提示应当消失，而不是贴到区间边界上。
        """
        pair = self._data.get(key)
        if pair is None:
            return -1
        xs = pair[0]
        n = min(xs.size, pair[1].size)
        if n == 0:
            return -1
        try:
            r = int(row)
        except (TypeError, ValueError):
            r = -1
        try:
            xv = float(x)
        except (TypeError, ValueError):
            xv = float("nan")
        if not np.isfinite(xv):
            return r if 0 <= r < n else -1

        def _same(v: float) -> bool:
            return abs(v - xv) <= 1e-12 * max(1.0, abs(xv))

        if 0 <= r < n and _same(float(xs[r])):
            return r
        i = int(_nearest_index(xs[:n], xv, sorted_ok=self._xsorted.get(key)))
        return i if _same(float(xs[i])) else -1

    def _nearest_sample(self, pos, tol: float = 14.0):
        """光标附近的最近采样点：(key, 行号, 屏幕距离)；超出 tol 返回 None。

        每条曲线先按 x 二分到最近行，再在邻域里按**屏幕距离**挑——只看 x
        会在陡坡/折返段取到上下错开的点，拖出来的读数跟鼠标下的点不是同一个。
        """
        scene = self.mapToScene(pos)
        try:
            xv = float(self._plot.vb.mapSceneToView(scene).x())
        except RuntimeError:
            return None
        best: tuple[str, int, float] | None = None
        for key, item in self._curves.items():
            if not item.isVisible():
                continue
            pair = self._data.get(key)
            if pair is None or pair[0].size == 0:
                continue
            xs, ys = pair
            n = min(xs.size, ys.size)
            if n == 0:
                continue
            i = int(_nearest_index(xs[:n], xv, sorted_ok=self._xsorted.get(key)))
            # 折返的航迹轴按 x 找不到正确的段，邻域放宽一些再靠屏幕距离裁决
            k = 3 if self._xsorted.get(key) else 40
            for j in range(max(0, i - k), min(n, i + k + 1)):
                x, y = float(xs[j]), float(ys[j])
                if not (np.isfinite(x) and np.isfinite(y)):
                    continue
                sp = self._plot.vb.mapViewToScene(
                    QPointF(x, self.disp_y(key, x, y, j)))
                d = math.hypot(sp.x() - scene.x(), sp.y() - scene.y())
                if best is None or d < best[2]:
                    best = (key, j, d)
        if best is None:
            return None
        if tol is not None and best[2] > float(tol):
            return None
        return best

    def _refresh_tip(self, entry: dict) -> None:
        """按当前视野重贴读数框与方点（缩放/平移/换数据后都要走一趟）。"""
        lab, dot = entry.get("label"), entry.get("dot")
        key = entry.get("key")
        pair = self._data.get(key) if key else None
        item = self._curves.get(key) if key else None
        if pair is None or item is None or lab is None or dot is None:
            if lab is not None:
                lab.setVisible(False)
            if dot is not None:
                dot.setVisible(False)
            return
        xs, ys = pair
        n = min(xs.size, ys.size)
        # 筛选范围一变，行号会前移；"按最近的 x 找回一行"会把提示挪到区间
        # 边界上，看起来像钉在了一个错误的位置。这里只认 x 对得上的那一行，
        # 找不到就把整条提示收起来（筛选恢复后它会自己回来）。
        row = self._tip_exact_row(key, entry.get("x"), entry.get("row", -1))
        if row < 0:
            # 标记为"当前数据里没有这个点"：工程存盘时跳过它，别把一个
            # 已经被筛掉的时刻写成一行看似有效的提示。
            entry["stale"] = True
            lab.setVisible(False)
            dot.setVisible(False)
            return
        entry.pop("stale", None)
        entry["row"] = row
        visible = bool(item.isVisible()) and row < n
        if not visible:
            lab.setVisible(False)
            dot.setVisible(False)
            return
        x, y = float(xs[row]), float(ys[row])
        entry["x"], entry["y"] = x, y
        if not (np.isfinite(x) and np.isfinite(y)):
            lab.setVisible(False)
            dot.setVisible(False)
            return
        dy = self.disp_y(key, x, y, row)
        ink = self._tip_ink(key)
        size = max(7, self.eff_font_pt() - 1)
        lines = self._tip_lines(key, row)
        plain = "\n".join(lines)
        if (lab.toPlainText() != plain
                or getattr(lab, "_cv_text_ink", None) != ink):
            lab.setHtml("<br>".join(
                f"<span style='font-size:{size}pt; color:{ink}'>"
                f"{_html_escape(t)}</span>" for t in lines))
            lab._cv_text_ink = ink
        # 先落文字再定角：框的宽高要按当前文字量算，否则换数据后翻面会晚一帧。
        corner = self._tip_corner(entry, x, dy, lab)
        vps = self._plot.vb.viewPixelSize()
        gapx, gapy = 6.0 * float(vps[0]), 6.0 * float(vps[1])
        lab.setAnchor((0.0 if corner[0] == "r" else 1.0,
                       1.0 if corner[1] == "u" else 0.0))
        lab.setPos(x + (gapx if corner[0] == "r" else -gapx),
                   dy + (gapy if corner[1] == "u" else -gapy))
        lab.update()
        lab.setVisible(True)
        selected = entry is self._selected_tip
        dot.setData(
            x=[x], y=[dy], brush=pg.mkBrush(ink),
            pen=pg.mkPen(ACCENT if selected else MARKER_OUTLINE,
                         width=2.0 if selected else 1.2))
        dot.setVisible(True)

    def _tip_corner(self, entry: dict, x: float, dy: float, lab) -> str:
        """读数框贴点的那只角：'lu' / 'ld' / 'ru' / 'rd'。

        l/r 表示框在点的左侧还是右侧，u/d 表示在点的上方还是下方；框的
        这个**角**落在点上（留 6px 缝隙给方点），不是边框中线与点对齐。
        拖动时 entry["corner"] 由鼠标方向决定；没定过就默认右上，碰到视野
        边界再翻面，保证整块框留在图里。
        """
        (x0, x1), (y0, y1) = self._plot.vb.viewRange()
        span = max(1e-12, x1 - x0)
        vspan = max(1e-12, y1 - y0)
        corner = entry.get("corner")
        if corner not in ("lu", "ld", "ru", "rd"):
            fx = (x - x0) / span
            fy = (dy - y0) / vspan
            h = "l" if fx > 0.85 else "r"
            v = "d" if fy > 0.86 else "u"
            corner = h + v
        h, v = corner[0], corner[1]
        vps = self._plot.vb.viewPixelSize()
        px_w, px_h = float(vps[0]), float(vps[1])
        br = lab.boundingRect()
        w, hgt = float(br.width()) * px_w, float(br.height()) * px_h
        gx, gy = 6.0 * px_w, 6.0 * px_h
        padx, pady = span * 0.01, vspan * 0.01
        if h == "r" and x + gx + w > x1 - padx:
            h = "l"
        elif h == "l" and x - gx - w < x0 + padx:
            h = "r"
        if v == "u" and dy + gy + hgt > y1 - pady:
            v = "d"
        elif v == "d" and dy - gy - hgt < y0 + pady:
            v = "u"
        return h + v

    def _aim_tip(self, entry: dict, pos) -> bool:
        """拖文字时按鼠标在点的哪一侧，换框贴的角（左上/左下/右上/右下）。

        两轴各留 8px 死区：只朝一个方向拖时另一轴不动，斜着拖就两轴一起
        换。拖多远都算——文字只负责"摆框"，点由方点拖，不会被带跑。
        """
        key = entry.get("key")
        pair = self._data.get(key) if key else None
        row = int(entry.get("row", -1))
        if pair is None or not (0 <= row < min(pair[0].size, pair[1].size)):
            return False
        x, y = float(pair[0][row]), float(pair[1][row])
        if not (np.isfinite(x) and np.isfinite(y)):
            return False
        sp = self._plot.vb.mapViewToScene(
            QPointF(x, self.disp_y(key, x, y, row)))
        cur = self.mapToScene(pos)
        dx, dyy = cur.x() - sp.x(), cur.y() - sp.y()   # 屏幕 y 向下
        if math.hypot(dx, dyy) < 3.0:
            return False
        old = entry.get("corner") or ""
        # 两轴各留 8px 死区：只朝一个方向拖时另一个轴保持原样，斜着拖则
        # 两个轴一起换——斜着拖到左下就该落到左下，不能因为横向位移大
        # 而把纵向留在上面。
        h = ("r" if dx > 0 else "l") if abs(dx) > 8.0 else (old[:1] or "r")
        v = ("d" if dyy > 0 else "u") if abs(dyy) > 8.0 else (old[1:] or "u")
        if h + v == old:
            return False
        entry["corner"] = h + v
        return True

    def _refresh_tips(self) -> None:
        for entry in list(getattr(self, "_tips", [])):
            self._refresh_tip(entry)

    def _select_tip(self, entry: dict | None) -> None:
        if entry is self._selected_tip:
            return
        old = self._selected_tip
        self._selected_tip = entry
        if old is not None:
            self._refresh_tip(old)
        if entry is not None:
            self._refresh_tip(entry)

    def _tip_hit(self, pos):
        """视口坐标命中的提示：返回 (条目, "dot"/"label")，没命中返回 None。

        方点优先（点小、通常是拖动它的意图），其次读数框——框和点重叠时
        也算抓点，沿线滑动更常用。
        """
        scene = self.mapToScene(pos)
        for entry in reversed(getattr(self, "_tips", [])):
            dot, lab = entry.get("dot"), entry.get("label")
            if dot is None or not dot.isVisible():
                continue
            data = dot.getData()
            xs, ys = data[0], data[1]
            if len(xs):
                sp = self._plot.vb.mapViewToScene(
                    QPointF(float(xs[0]), float(ys[0])))
                if math.hypot(sp.x() - scene.x(), sp.y() - scene.y()) <= 10.0:
                    return entry, "dot"
            if lab is not None and lab.isVisible() \
                    and lab.sceneBoundingRect().contains(scene):
                return entry, "label"
        return None

    def _tip_at(self, pos):
        hit = self._tip_hit(pos)
        return None if hit is None else hit[0]

    def _flash_tip_hint(self, key: str, timeout: int) -> None:
        win = self.window()
        if hasattr(win, "_flash"):
            win._flash(i18n.tr(key), timeout)

    def _record_tip_change(self) -> None:
        owner = getattr(self, "owner_sub", None)
        if owner is not None:
            owner.changed.emit()

    def add_data_tip(self, pos=None, key: str = "", row: int = -1,
                     select: bool = True, notify: bool = True) -> dict | None:
        """加一个数据提示。给了 key/row 就直接落点，否则按 pos 吸附最近采样点。"""
        if key:
            if key not in self._curves or key not in self._data:
                return None
            row = int(row)
            if not (0 <= row < min(self._data[key][0].size,
                                   self._data[key][1].size)):
                row = self._tip_row_near(key, 0.0, row)
            if row < 0:
                return None
        else:
            hit = self._nearest_sample(pos) if pos is not None else None
            if hit is None:
                if notify:
                    self._flash_tip_hint("hint.tip.miss", 3200)
                return None
            key, row, _dist = hit
        entry: dict = {"key": key, "row": int(row), "label": None, "dot": None}
        dot = pg.ScatterPlotItem(size=11, symbol="s")
        dot.setZValue(32)
        self.addItem(dot, ignoreBounds=True)
        # 全透明：无边框、无底色（mkPen/mkBrush 收到 None 就是 NoPen/NoBrush），
        # 只留曲线色的字。锚点由 _refresh_tip 按四角现算，这里给个右上做初值。
        lab = pg.TextItem("", anchor=(0.0, 1.0), fill=None, border=None)
        lab.setZValue(33)
        self.addItem(lab, ignoreBounds=True)
        entry["dot"], entry["label"] = dot, lab
        self._tips.append(entry)
        self._refresh_tip(entry)
        if select:
            self._select_tip(entry)
            self.setFocus()
        if notify:
            self._record_tip_change()
            if not getattr(self, "_tip_hint_done", False):
                self._tip_hint_done = True
                self._flash_tip_hint("hint.tip.added", 5000)
        return entry

    def remove_data_tip(self, entry: dict | None, notify: bool = True) -> None:
        if entry is None or entry not in getattr(self, "_tips", []):
            return
        for k in ("dot", "label"):
            it = entry.get(k)
            if it is not None:
                try:
                    self.removeItem(it)
                except RuntimeError:
                    pass
        self._tips.remove(entry)
        if self._selected_tip is entry:
            self._selected_tip = None
        if self._tip_drag is entry:
            self._tip_drag = None
        if notify:
            self._record_tip_change()

    def delete_selected_tip(self) -> None:
        self.remove_data_tip(self._selected_tip)

    def clear_tips(self, notify: bool = False) -> None:
        for entry in list(getattr(self, "_tips", [])):
            self.remove_data_tip(entry, notify=False)
        self._tips = []
        self._selected_tip = None
        self._tip_drag = None
        if notify:
            self._record_tip_change()

    def _step_tip(self, step: int) -> bool:
        """←/→：沿本曲线逐点走；跳过 NaN/断点，走到头就停住。"""
        entry = self._selected_tip
        if entry is None:
            return False
        key = entry.get("key")
        pair = self._data.get(key)
        if pair is None:
            return False
        xs, ys = pair
        n = min(xs.size, ys.size)
        i = int(entry.get("row", -1))
        j = i + (1 if step > 0 else -1)
        while 0 <= j < n:
            if np.isfinite(xs[j]) and np.isfinite(ys[j]):
                break
            j += 1 if step > 0 else -1
        if not (0 <= j < n):
            return False
        entry["row"] = j
        entry["x"] = float(xs[j])
        self._refresh_tip(entry)
        self._record_tip_change()
        return True

    def _switch_tip_curve(self, up: bool) -> bool:
        """↑/↓：在同一横向位置换到相邻曲线（按屏幕上的上下关系找最近一条）。"""
        entry = self._selected_tip
        if entry is None:
            return False
        key = entry.get("key")
        pair = self._data.get(key)
        if pair is None:
            return False
        xs, ys = pair
        row = int(entry.get("row", 0))
        if not (0 <= row < min(xs.size, ys.size)):
            return False
        cur_y = self._plot.vb.mapViewToScene(
            QPointF(float(xs[row]),
                    self.disp_y(key, float(xs[row]), float(ys[row]), row))).y()
        best: tuple[str, int, float] | None = None
        for other, item in self._curves.items():
            if other == key or not item.isVisible():
                continue
            opair = self._data.get(other)
            if opair is None or opair[0].size == 0:
                continue
            oxs, oys = opair
            n = min(oxs.size, oys.size)
            if n == 0:
                continue
            i = int(_nearest_index(oxs[:n], float(xs[row]),
                                   sorted_ok=self._xsorted.get(other)))
            ox, oy = float(oxs[i]), float(oys[i])
            if not (np.isfinite(ox) and np.isfinite(oy)):
                continue
            sy = self._plot.vb.mapViewToScene(
                QPointF(ox, self.disp_y(other, ox, oy, i))).y()
            dy = sy - cur_y          # 屏幕 y 越小越靠上
            if (up and dy < -1.0) or ((not up) and dy > 1.0):
                if best is None or abs(dy) < abs(best[2]):
                    best = (other, i, dy)
        if best is None:
            return False
        entry["key"], entry["row"] = best[0], best[1]
        entry["x"] = float(self._data[best[0]][0][best[1]])
        # 换曲线要换字色/框色，清掉缓存让 _refresh_tip 重建 HTML
        lab = entry.get("label")
        if lab is not None:
            lab._cv_text_ink = None
        self._refresh_tip(entry)
        self._record_tip_change()
        return True

    def tip_state(self) -> list[dict]:
        """工程保存用：key + 行号，另存 x/y 以便行号失效时按位置找回。"""
        out: list[dict] = []
        for entry in getattr(self, "_tips", []):
            if entry.get("stale"):
                continue
            key = entry.get("key")
            pair = self._data.get(key) if key else None
            if pair is None:
                continue
            row = int(entry.get("row", -1))
            if not (0 <= row < min(pair[0].size, pair[1].size)):
                continue
            state = {"key": key, "row": row,
                     "x": float(pair[0][row]), "y": float(pair[1][row])}
            corner = entry.get("corner")
            if corner in ("lu", "ld", "ru", "rd"):
                state["corner"] = corner
            out.append(state)
        return out

    def set_tips(self, states: list[dict] | None) -> None:
        self.clear_tips(notify=False)
        for d in states or []:
            key = str(d.get("key", ""))
            if key not in self._data:
                continue
            try:
                row = int(d.get("row", -1))
            except (TypeError, ValueError):
                row = -1
            n = min(self._data[key][0].size, self._data[key][1].size)
            if not (0 <= row < n):
                row = self._tip_row_near(key, d.get("x", 0.0), 0)
            if row < 0:
                continue
            entry = self.add_data_tip(key=key, row=row, select=False,
                                      notify=False)
            corner = d.get("corner")
            if entry is not None and corner in ("lu", "ld", "ru", "rd"):
                entry["corner"] = corner
                self._refresh_tip(entry)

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
                    f"X: {_fmt_label(px, self._rd()) if pair else x_txt}",
                    f"Y: {_fmt_label(py, self._rd())}"]
            else:
                xy = self._fmt_xy(px, py) if pair else _fmt_label(py, self._rd())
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
        self._select_tip(None)       # 方向键改归时间点，别被提示截走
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
        # Ctrl+C / Ctrl+X / Ctrl+V：复制/剪切本子图可见曲线，点子图后粘贴过去。
        mods = ev.modifiers()
        if (mods & Qt.ControlModifier) and not (mods & Qt.AltModifier):
            kcode = ev.key()
            if kcode in (Qt.Key_C, Qt.Key_X, Qt.Key_V):
                sub = getattr(self, "owner_sub", None)
                area = getattr(sub, "owner_area", None)
                if sub is not None and area is not None:
                    if kcode == Qt.Key_C:
                        area.copy_curves(sub, cut=False)
                    elif kcode == Qt.Key_X:
                        area.copy_curves(sub, cut=True)
                    else:
                        area.paste_curves(sub)
                    ev.accept()
                    return
        # 选中数据提示时，方向键/Delete 优先归它：这是用户刚点过的东西，
        # 不该再跑去微调 A/B（否则"按方向键没反应"）。
        if self._selected_tip is not None:
            key = ev.key()
            if key in (Qt.Key_Delete, Qt.Key_Backspace):
                self.delete_selected_tip()
                ev.accept()
                return
            if key == Qt.Key_Escape:
                self._select_tip(None)
                ev.accept()
                return
            if key == Qt.Key_Left:
                self._step_tip(-1)
                ev.accept()
                return
            if key == Qt.Key_Right:
                self._step_tip(1)
                ev.accept()
                return
            if key == Qt.Key_Up:
                self._switch_tip_curve(True)
                ev.accept()
                return
            if key == Qt.Key_Down:
                self._switch_tip_curve(False)
                ev.accept()
                return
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
            # 数据提示优先：点在方点/读数框上就选中并开始拖动，免得
            # 被下面的"框选/平移"吃掉。
            tip = self._tip_hit(pos)
            if tip is not None:
                self._select_tip(tip[0])
                self._tip_drag = tip[0]
                self._tip_grab = tip[1]
                self._hide_cursor()
                ev.accept()
                return
            # Shift+左键 = 加数据提示（MATLAB 的口径）。没点中曲线就照常
            # 往下走，让 Shift 的其它习惯（例如拖选）不受影响。
            if ev.modifiers() & Qt.ShiftModifier:
                if self.add_data_tip(pos) is not None:
                    self._hide_cursor()
                    ev.accept()
                    return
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
        self._select_tip(None)
        self._select_annotation(None)
        super().mousePressEvent(ev)

    @cvprof.timed('mouseMoveEvent')
    def mouseMoveEvent(self, ev) -> None:     # noqa: N802
        # 拖数据提示：实时吸附到光标附近的采样点（MATLAB 的 datatip 也是这样
        # 沿曲线滑），不在附近就保持原位，别让提示跟着鼠标飘到空白处。
        if self._tip_drag is not None and (ev.buttons() & Qt.LeftButton):
            entry = self._tip_drag
            if self._tip_grab == "label":
                # 拖文字 = 给框换角：点钉住不动，鼠标在点的哪个象限，
                # 框就贴哪只角（左上/左下/右上/右下）。想沿线滑动请拖方点。
                if self._aim_tip(entry, ev.position().toPoint()):
                    self._refresh_tip(entry)
                ev.accept()
                return
            hit = self._nearest_sample(ev.position().toPoint(), tol=40.0)
            moved = False
            if hit is not None:
                old_key = entry.get("key")
                entry["key"], entry["row"] = hit[0], hit[1]
                entry["x"] = float(self._data[hit[0]][0][hit[1]])
                if entry["key"] != old_key:
                    lab = entry.get("label")
                    if lab is not None:
                        lab._cv_text_ink = None
                moved = True
            # 鼠标在点的哪一侧，框就贴哪只角：拖到左边/下边能换到左下，
            # 不必等它自己翻面。点没吸附到新采样点时也照样允许换角。
            if self._aim_tip(entry, ev.position().toPoint()):
                moved = True
            if moved:
                self._refresh_tip(entry)
            ev.accept()
            return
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
        if self._tip_drag is not None:
            # 拖动落定：把最终位置写回 x（行号变化时兜底用），并记一次改动
            self._tip_drag = None
            self._tip_grab = ""
            self._record_tip_change()
            ev.accept()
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
        self._select_tip(None)       # 拖 A/B 时方向键归竖线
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
        return f"({_fmt_label(x, self._rd())}, {_fmt_label(y, self._rd())})"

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
                        _fmt_label(py, self._rd()), color, anchor=(want_side, ax_y),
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
                    # 夹取必须在 scene 坐标里做（w 是像素、rect 也是 scene），
                    # 结果再换回 view 坐标交给 setPos（TextItem 挂在 ViewBox，
                    # setPos 收 view 坐标）。此前把 view 的 px+off 直接送进用
                    # scene 边界的 clamp：单格且量程恰好落在 scene 数值区间里
                    # 时歪打正着，多格/非默认量程下读数框会飞出子图。
                    px_x = abs(float(self._plot.vb.viewPixelSize()[0])) or 1e-9
                    xs = pxs + off / px_x
                    x_clamped = _clamp_anchored_x(
                        xs, w, rect.left(), rect.right(), side)
                    xv = self._plot.vb.mapSceneToView(
                        QPointF(x_clamped, dy)).x()
                    r.setPos(xv, dy + (vspan * 0.05 if fy < 0.16 else 0.0))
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
                        else _fmt_value(b - a, self._rd()))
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
                # 同时间轴分支：clamp 用 scene、setPos 用 view，别混坐标系
                off = -span * 0.008 if ax else span * 0.008
                px_x = abs(float(self._plot.vb.viewPixelSize()[0])) or 1e-9
                xs = pxs + off / px_x
                x_clamped = _clamp_anchored_x(
                    xs, w, rect.left(), rect.right(), ax)
                xv = self._plot.vb.mapSceneToView(QPointF(x_clamped, py)).x()
                r.setPos(xv, py + (vspan * 0.03 if fy < 0.1 else 0.0))

    def _on_ab_view_change(self, *_a) -> None:
        """纵轴范围变了：轴下的时间标签要跟着贴到新的轴线上。"""
        # 数据提示是贴点画的：缩放/平移后照样要重算贴边与翻面
        if getattr(self, "_tips", None):
            self._refresh_tips()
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
            ink = self._fmt_xy(px, raw_py) if pair else _fmt_label(raw_py, self._rd())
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
