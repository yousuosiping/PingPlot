# -*- coding: utf-8 -*-
"""导出层：统计报告 / A-B 统计表 / 数据 CSV / 图片与剪贴板。

阶段 D 拆分第八刀（MainWindow → mixin）。这一层只回答"把当前工作区变成文件"，
不碰数据载入与界面重建；方法体从 curveview.py 原样搬来，仍以 ``self`` 访问
主窗口状态（``_groups`` / ``_last_export_dir`` / ``areas()`` 等）。

为什么用 mixin 而不是"传 win 的自由函数"：主窗口内部对导出方法的调用有几十处
（菜单、右键菜单、批量导出、子图导出），改成 ``win.xxx()`` 要动一堆调用点，
收益为零、风险不低。mixin 里 ``self`` 语义不变，``win.export_image()``、
``cv.MainWindow._ab_row_values``（自测按类调用）全部照旧。

主题色只有一处（导出图片的底色 PLOT_BG），本模块留一份全局名，切主题时由
cvtheme 的刷新回调同步——和其它下沉模块同一套做法。
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import (QBuffer, QByteArray, QEvent, QIODevice, QMarginsF,
                            QMimeData, QPoint, QRect, QSize, QSizeF, Qt)
from PySide6.QtGui import (QColor, QImage, QImageWriter, QPainter, QPageLayout,
                           QPageSize, QPdfWriter)
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog,
                               QGraphicsView, QInputDialog, QTableWidgetItem,
                               QWidget)

import csv as csvmod

import cvi18n as i18n
import cvlog
import cvsvgfix
import cvtheme
import cvxlsx
from cvapp import APP_NAME
from cvdialogs import ExportDataDialog
from cvformat import _fmt_stat, _fmt_value
from cvmodel import (AB_COLUMNS, _ab_field, _fmt_ab_span, _fmt_ab_x,
                     resolve_x)
from cvui import HAVE_SVG, QSvgGenerator, _activate_tree, _edge_is_clean

if TYPE_CHECKING:      # 只在类型注解里出现，运行时不导入，避免循环依赖
    from cvplot import SubPlot

# ---------------------------------------------------------------- 主题色（会刷新）
_TOK = cvtheme.current_tokens()
PLOT_BG = _TOK["PLOT_BG"]
_TOKEN_KEYS = ("PLOT_BG",)


cvtheme.watch_tokens(globals(), _TOKEN_KEYS)


def _boost_frame_lines(target: QWidget, on: bool) -> None:
    """出图期间把每个子图的轴线/方框加粗一档（出图完复位）。

    为什么需要：贴进 Word 的图会被缩到版心宽度（约 0.6~0.7 倍），1px 的
    框线缩完再叠上 Word 自己的抗锯齿，看着就是一条发灰的细线（用户原话
    "复制到 Word 之后边框太细，颜色看起来淡"）。这里只在渲染这一瞬间把
    线宽乘上倍数，屏幕上和工程里都不受影响。
    """
    boost = EXPORT_LINE_BOOST if on else 1.0
    widgets = [target]
    widgets.extend(target.findChildren(QWidget))
    for w in widgets:
        setter = getattr(w, "set_export_line_boost", None)
        if setter is not None:
            setter(boost)


def _vectorize_scatters(target: QWidget) -> list:
    """导出期间让 ScatterPlotItem 走矢量路径，不用预渲染的位图图集。

    pyqtgraph 默认把符号画进一张 SymbolAtlas 位图，再按格子贴出来；QSvgGenerator
    只能写成 ``<image>``，Word 不按格子裁切，于是峰谷处一个点会显出好几个
    红蓝三角（图集里所有符号都露出来了）。开导出模式后 pyqtgraph 直接
    ``drawPath``，每个三角都是独立矢量路径，几家渲染器看到的是同一件事。
    """
    saved: list = []
    for view in target.findChildren(QGraphicsView):
        scene = view.scene()
        if scene is None:
            continue
        for item in scene.items():
            if (type(item).__name__ == "ScatterPlotItem"
                    and hasattr(item, "setExportMode")
                    and getattr(item, "_exportOpts", False) is False):
                item.setExportMode(True, {})
                saved.append(item)
    return saved


def render_svg(target: QWidget, margin: int = 14) -> QByteArray:
    """把 widget 画成 SVG 字节，并做几处"让 Office 也能看对"的折算。

    导出的 .svg 和剪贴板里的矢量都走这里，保证两条路看到的是同一份东西：

    1. ``cvsvgfix.sanitize_svg``：Qt 用 ``vector-effect="non-scaling-stroke"``
       表达"线宽不随变换缩放"，Office 的 SVG 渲染器不认，三维视图 97 倍的
       矩阵会把 1px 线放大成色带。
    2. ``cvsvgfix.flatten_skewed``：二维视图的矩阵是 ``0.55 × 279`` 这种极端
       不等比，形状只能有一个标量线宽，Word 取几何平均（12 倍）画网格线，
       一片灰条。把这类组的坐标乘进矩阵、线宽换成最终像素值，三个渲染器
       就一致了。
    3. ``cvsvgfix.text_to_path``：文字转矢量轮廓。``<text font-family="Arial,
       SimSun">`` 这种族列表 + 单起点坐标，Office 只认第一个族名、找不到就换
       默认字体，字距也跟着重新排版，导出的汉字和屏幕上不是一套。轮廓由本机
       同一套 QFont 生成，任何渲染器都只能照画。
    4. ``cvsvgfix.expand_dashes``：标记虚线的 ``stroke-dasharray`` 在 Word 里
       被换算成很稀的预设虚线；打平后坐标已是像素，直接切成一段段短路径，
       三家渲染器看到的都是同样的实线/空白长度。
    5. ``_vectorize_scatters``：峰谷三角等符号默认是预渲染位图图集，Word 不会
       按格子裁切，一个点会显出好几个红蓝三角；导出时切到 drawPath。
    """
    if not HAVE_SVG:
        return QByteArray()
    w, h = target.width(), target.height()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    dev = QSvgGenerator()
    dev.setOutputDevice(buf)
    # 96dpi 才和 viewBox 的像素对得上；默认 90 会让 mm 尺寸凭空大约 25%，
    # 插进 Word 后整张图被放大、还跟页面对不上。
    dev.setResolution(96)
    dev.setSize(QSize(w + margin * 2, h + margin * 2))
    dev.setViewBox(QRect(0, 0, w + margin * 2, h + margin * 2))
    dev.setTitle("curveview")
    _scatters = _vectorize_scatters(target)
    p = QPainter(dev)
    try:
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        _boost_frame_lines(target, True)
        target.render(p, QPoint(margin, margin))
    finally:
        _boost_frame_lines(target, False)
        p.end()
        for item in _scatters:
            item.setExportMode(False)
    buf.close()
    raw = bytes(buf.data())
    if not raw:
        return QByteArray()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return QByteArray(raw)
    text, _n = cvsvgfix.text_to_path(text)
    text, _k = cvsvgfix.sanitize_svg(text)
    text, _m = cvsvgfix.flatten_skewed(text)
    text, _p = cvsvgfix.expand_dashes(text)
    return QByteArray(text.encode("utf-8"))

# ---------------------------------------------------------------- 导出参数
# 导出图片可选的格式（栅格部分的实际可用性在运行时按 QImageWriter 探测）
EXPORT_FILTERS = (
    ("exp.filter.png", "png"), ("exp.filter.svg", "svg"),
    ("exp.filter.pdf", "pdf"), ("exp.filter.jpg", "jpg"),
    ("exp.filter.bmp", "bmp"), ("exp.filter.tif", "tif"),
    ("exp.filter.webp", "webp"),
)
_EXT2FMT = {
    "png": "png", "jpg": "jpg", "jpeg": "jpg", "bmp": "bmp",
    "tif": "tif", "tiff": "tif", "webp": "webp",
    "svg": "svg", "pdf": "pdf",
}

# 导出图片时，绘图区小于这个尺寸就没有导出价值（说明窗口/分隔条把画布压没了）
MIN_EXPORT_W = 120
MIN_EXPORT_H = 90

# 出图时轴线/方框的加粗倍数。图会被 Word 缩到版心宽度（约 0.6~0.7 倍），
# 1.6 倍缩完仍是 1px 实线；再大就显得比屏幕上"糊"了。
EXPORT_LINE_BOOST = 1.6



def _resync_zoom(target: QWidget) -> int:
    """视图的场景变换若还停在旧尺寸，导出会被整幅放大成一块色带。

    判据：ViewBox 自己的 scene 尺寸明显小于所在视图的视口，说明它没按新尺寸
    重排过。此时把当前显示范围重下发一次，ViewBox 就按新尺寸重算变换，看到的
    数据范围不变。返回修过的个数（自测用）。
    """
    fixed = 0
    widgets = [target]
    widgets.extend(target.findChildren(QWidget))
    for w in widgets:
        get_plot = getattr(w, "getPlotItem", None)
        if get_plot is None or hasattr(w, "_project"):
            continue                      # 3D 视图自绘，不走 ViewBox 变换
        try:
            vb = get_plot().vb
            vp = w.viewport()
            if vp.width() <= 4 or vp.height() <= 4:
                continue
            box = vb.sceneBoundingRect()
            # 尺寸对得上就別碰：只有明显偏小才当作"还没重排"
            if box.width() > vp.width() * 0.6 and box.height() > vp.height() * 0.6:
                continue
            (x0, x1), (y0, y1) = vb.viewRange()
            vb.setRange(xRange=(x0, x1), yRange=(y0, y1), padding=0)
            fixed += 1
        except Exception as exc:        # noqa: BLE001
            # 单个 widget 摸不到 ViewBox 就跳过：继续对齐其余的，别整体放弃。
            # 真出图偏了，日志里得能看出是哪一步没做成。
            cvlog.warn_failed("resync view transform before export", exc)
            continue
    return fixed



def _flush_resize_events(target: QWidget) -> None:
    """把布局改出来的 resize 事件立刻送达（只投递这一种，不跑事件循环）。

    QGraphicsView 的 scene 变换是在 resizeEvent 里重算的。刚激活完布局就渲染，
    视图还按旧尺寸缩放，画面会被放大几十倍——曲线变成一大块色带、坐标轴跑到
    画面外，而文字因为按像素画仍保持原大小。导出前把这些 resize 事件消化掉，
    视图的变换才和尺寸对得上。
    """
    QApplication.sendPostedEvents(target, QEvent.Resize)
    for child in target.findChildren(QWidget):
        QApplication.sendPostedEvents(child, QEvent.Resize)


def _filter_ext(text: str) -> str | None:
    """从文件对话框返回的过滤器串里取出扩展名，如 'BMP 图片 (*.bmp)' → 'bmp'。"""
    for token in text.replace(")", " ").replace("(", " ").split():
        if token.startswith("*.") and len(token) > 2:
            ext = token[2:].lower()
            return _EXT2FMT.get(ext)
    return None


class ExportMixin:
    """导出相关方法（由 MainWindow 继承，self 就是主窗口）。"""


    @staticmethod
    def _ab_row_values(d: dict, digits: int = 2) -> list:
        """AB 统计字典 → Excel 行（时间列保持可读字符串，数值列保留数字）。"""
        bj = bool(d.get("bj"))
        donly = bool(d.get("date_only"))
        kind = d["xkind"]
        return [_ab_field(d, key, for_excel=True, kind=kind, bj=bj,
                          donly=donly, digits=digits)
                for _title, key in AB_COLUMNS]

    def export_report(self, path: str | None = None) -> str | None:
        """一键统计报告：汇总 + 每区 AB 统计 + 区间书签，写入 .xlsx。"""
        if path is None:
            base = os.path.join(self._last_export_dir, "curveview_report.xlsx")
            path, _ = QFileDialog.getSaveFileName(
                self, i18n.tr("exp.report.dialog"), base, i18n.tr("exp.report.filter"))
            if not path:
                return None
            self._last_export_dir = os.path.dirname(path)
        sheets: list[tuple[str, list[list]]] = []
        files = [os.path.basename(g.path) for g in self._groups]
        summary = [[i18n.tr("exp.report.title", app=APP_NAME)], [],
                   [i18n.tr("exp.report.generated"),
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
                   [i18n.tr("exp.report.files"),
                    i18n.tr("exp.report.files_sep").join(files) or "—"],
                   [i18n.tr("exp.report.groups"), len(self._groups)],
                   [i18n.tr("exp.report.areas"), len(self.areas())]]
        summary += [[], [i18n.tr("exp.report.area"),
                         i18n.tr("exp.report.subplots"),
                         i18n.tr("exp.report.visible"),
                         i18n.tr("exp.report.ab"),
                         i18n.tr("exp.report.bookmarks")]]
        for a in self.areas():
            vis = sum(len(sp.canvas.visible_keys()) for sp in a.subplots)
            ab = (f"{_fmt_value(a.ab_a, 3)} … {_fmt_value(a.ab_b, 3)}"
                  if a.ab_on and a.ab_mode == "two" else "—")
            summary.append([a.area_name, len(a.subplots), vis, ab,
                            len(a.ab_bookmarks)])
        sheets.append((i18n.tr("exp.report.sheet"), summary))
        for ai, a in enumerate(self.areas(), start=1):
            old = (a.ab_on, a.ab_mode, a.ab_a, a.ab_b)
            rows: list[list] = []
            if a.ab_on and a.ab_mode == "two":
                rows = [[i18n.tr(c) for c, _ in AB_COLUMNS]] + [
                    self._ab_row_values(d) for d in a._ab_rows()]
            if rows:
                name = f"AB_{ai}_{a.area_name}"[:31]
                sheets.append((name, rows))
            bm_rows = [[i18n.tr("exp.bookmark"),
                        *[i18n.tr(c) for c, _ in AB_COLUMNS]]]
            for bm in a.ab_bookmarks:
                try:
                    a.ab_a, a.ab_b = float(bm["a"]), float(bm["b"])
                    for d in a._ab_rows():
                        bm_rows.append([bm["name"], *self._ab_row_values(d)])
                except Exception as exc:      # noqa: BLE001
                    # 一条书签算不出来不该毁掉整份报告：跳过它、继续下一条，
                    # 但要在日志里点名是哪条，否则用户只会发现"少了几行"。
                    cvlog.warn_failed(
                        f"export A-B bookmark {bm.get('name')!r}", exc)
            if len(bm_rows) > 1:
                bm_name = i18n.tr("exp.report.sheet_bm", n=ai,
                                  area=a.area_name)[:31]
                sheets.append((bm_name, bm_rows))
            a.ab_on, a.ab_mode, a.ab_a, a.ab_b = old
        try:
            cvxlsx.write_xlsx(path, sheets)
        except (OSError, ValueError) as exc:
            self._flash(i18n.tr("exp.report.failed", exc=exc), 8000)
            return None
        self._flash(i18n.tr("exp.report.saved", name=os.path.basename(path)), 6000)
        return path

    def export_ab_stats(self, path: str | None = None) -> str | None:
        """把 AB 统计表导出成 CSV（原始数值，不做万分隔，Excel 可直接算）。"""
        rows = list(getattr(self, "_ab_rows_cache", []) or [])
        if not rows:
            self._flash(i18n.tr("exp.ab.none"), 6000)
            return None
        if path is None:
            base = os.path.join(self._last_export_dir, "ab_stats.csv")
            path, _ = QFileDialog.getSaveFileName(
                self, i18n.tr("exp.ab.dialog"), base, "CSV (*.csv)")
            if not path:
                return None
            self._last_export_dir = os.path.dirname(path)
        # 小数位跟随绘图样式；空值留空（Excel 里当缺失，不当 0）。
        _digits = getattr(getattr(self, "_global_style", None),
                          "stat_digits", 2)

        def num(v):
            if v is None:
                return ""
            return _fmt_stat(v, _digits)
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csvmod.writer(f)
                w.writerow([i18n.tr(c) for c, _ in AB_COLUMNS])
                for d in rows:
                    bj = bool(d.get("bj"))
                    donly = bool(d.get("date_only"))
                    w.writerow([
                        d["sub"], d["name"],
                        _fmt_ab_x(d["t0"], d["xkind"], bj, donly, _digits),
                        _fmt_ab_x(d["t1"], d["xkind"], bj, donly, _digits),
                        _fmt_ab_span(d["span"], d["xkind"], _digits),
                        int(d["n"]) if d.get("n") is not None else "",
                        num(d["y0"]), num(d["y1"]), num(d.get("delta")),
                        num(d["vmax"]), num(d["vmin"]),
                        (_fmt_ab_x(d["vmax_x"], d["xkind"], bj, donly, _digits)
                         if d.get("vmax_x") is not None else ""),
                        (_fmt_ab_x(d["vmin_x"], d["xkind"], bj, donly, _digits)
                         if d.get("vmin_x") is not None else ""),
                        num(d["mean"]), num(d.get("median")), num(d["std"]),
                        num(d.get("p2p")), num(d.get("slope")),
                        num(d.get("rmse")), num(d.get("fdom")),
                        num(d["integ"]),
                    ])
        except OSError as e:
            self._flash(i18n.tr("exp.ab.failed", exc=e), 8000)
            return None
        self._flash(i18n.tr("exp.ab.saved", name=os.path.basename(path)), 6000)
        return path

    def _fill_ab_table(self, rows: list[dict]) -> None:
        self._ab_rows_cache = list(rows)
        t = self.ab_table
        t.setRowCount(len(rows))
        for r, d in enumerate(rows):
            kind = d["xkind"]
            bj = bool(d.get("bj"))
            donly = bool(d.get("date_only"))
            digits = getattr(getattr(self, "_global_style", None),
                             "stat_digits", 2)
            texts = {
                key: str(_ab_field(d, key, for_excel=False,
                                   kind=kind, bj=bj, donly=donly,
                                   digits=digits))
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
            raise ValueError(i18n.tr("exp.err.no_points"))
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csvmod.writer(f)
            base_s, base_x, _base_y = data[0]
            # 没设轴标题时兜底"时间"：这是界面语义的列名，随界面语言走；
            # 用户自己起的轴标题属于数据，原样导出。
            w.writerow([base_s["xlabel"] or i18n.tr("x.time")]
                       + [s["label"] for s, _x, _y in data])
            interp: list[np.ndarray] = []
            for _s, x, y in data:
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
            base = os.path.join(self._last_export_dir, i18n.tr("exp.data.default_name"))
            path, _ = QFileDialog.getSaveFileName(
                self, i18n.tr("exp.data.dialog"), base, i18n.tr("exp.data.filter"))
            if not path:
                return None
        if not path.lower().endswith(".csv"):
            path += ".csv"
        series = self.collect_export_series(scope, ab_only)
        if not series:
            self._flash(i18n.tr("exp.no_curves"), 6000)
            return None
        try:
            self.write_data_csv(path, series)
        except (OSError, ValueError) as e:
            self._flash(i18n.tr("exp.data.failed", exc=e), 8000)
            return None
        self._last_export_dir = os.path.dirname(path)
        self._flash(i18n.tr("exp.data.saved", name=os.path.basename(path),
                            n=len(series)), 7000)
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
                self, i18n.tr("exp.batch.dialog"), i18n.tr("exp.batch.format"),
                ["PNG", "PDF", "SVG", "JPEG"], 0, False)
            if not ok:
                return None
            fmt = fmt.lower()
            folder = QFileDialog.getExistingDirectory(
                self, i18n.tr("exp.batch.folder"), self._last_export_dir)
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
            self._flash(i18n.tr("exp.batch.none"), 6000)
            return None
        self._last_export_dir = folder
        self._flash(i18n.tr("exp.batch.done", n=len(made), folder=folder), 9000)
        return made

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
        _flush_resize_events(target)
        _resync_zoom(target)

        w, h = max(1, target.width()), max(1, target.height())
        if w < MIN_EXPORT_W or h < MIN_EXPORT_H:
            self._flash(i18n.tr("exp.too_small", w=w, h=h), 9000)
            return None
        img = QImage(
            int(round((w + margin * 2) * scale)),
            int(round((h + margin * 2) * scale)),
            QImage.Format_ARGB32,
        )
        # 放大交给图片自身的 devicePixelRatio，**不要** p.scale()：
        # 手动 scale 会和控件所在屏幕的 DPR 叠乘（125%/150% 这类非整数缩放尤甚），
        # 子控件被放大两次，导出的图里子图位置与大小全乱。设了 DPR 之后
        # 绘制坐标仍是逻辑像素，Qt 自己按 DPR 落到物理像素，父子一致。
        img.setDevicePixelRatio(scale)
        img.fill(QColor(PLOT_BG))
        p = QPainter(img)
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            _boost_frame_lines(target, True)
            target.render(p, QPoint(margin, margin))
        finally:
            _boost_frame_lines(target, False)
            p.end()
        if not _edge_is_clean(img):
            # 外圈被画到了，说明内容比画布大——出图会缺边，宁可不留白边也先提醒
            self._flash(i18n.tr("exp.edge"), 9000)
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
            (i18n.tr(key), fmt) for key, fmt in EXPORT_FILTERS
            if fmt in raster or (fmt == "svg" and HAVE_SVG) or fmt == "pdf"
        ]
        if not filters:
            self._flash(i18n.tr("exp.no_writer"), 8000)
            return None
        default = os.path.join(self._last_export_dir, f"{stem}.{filters[0][1]}")
        path, chosen = QFileDialog.getSaveFileName(
            self, i18n.tr("exp.img.dialog"), default, ";;".join(t for t, _ in filters)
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
                raise OSError(i18n.tr("exp.write_failed"))
        except OSError as exc:
            self._flash(i18n.tr("exp.failed", exc=exc), 9000)
            return False
        self._last_export_dir = os.path.dirname(os.path.abspath(path))
        self._flash(i18n.tr("exp.saved_img", name=os.path.basename(path),
                            fmt=fmt.upper(), w=img.width(), h=img.height()), 6000)
        return True

    def _render_vector(self, target: QWidget, path: str, fmt: str,
                       margin: int = 14) -> bool:
        """矢量导出（SVG/PDF）：widget 经 QPainter 画进矢量设备。"""
        w, h = target.width(), target.height()
        if fmt == "svg":
            if not HAVE_SVG:
                self._flash(i18n.tr("exp.no_svg"), 8000)
                return False
            data = render_svg(target, margin)
            try:
                with open(path, "wb") as f:
                    f.write(bytes(data))
            except OSError as exc:
                self._flash(i18n.tr("exp.failed", exc=exc), 9000)
                return False
        else:
            dev = QPdfWriter(path)
            dev.setResolution(96)          # 1 设备像素 = 1 逻辑像素
            dev.setPageMargins(QMarginsF(0, 0, 0, 0))
            # 页面尺寸单位是磅（1/72 英寸）：96dpi 下 像素 × 0.75 = 磅。
            # Qt6 的 QPdfWriter 用 setPageSize；Qt5（PySide2/Win7 兼容层）没有该重载，
            # 两版都支持 setPageLayout，统一走这里。
            page_size = QPageSize(
                QSizeF((w + margin * 2) * 0.75, (h + margin * 2) * 0.75),
                QPageSize.Point)
            dev.setPageLayout(QPageLayout(
                page_size, QPageLayout.Portrait,
                QMarginsF(0, 0, 0, 0)))
            p = QPainter(dev)
            try:
                p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
                _boost_frame_lines(target, True)
                target.render(p, QPoint(margin, margin))
            finally:
                _boost_frame_lines(target, False)
                p.end()
        try:
            ok = os.path.getsize(path) > 0
        except OSError:
            ok = False
        if not ok:
            self._flash(i18n.tr("exp.failed", exc=path), 9000)
            return False
        self._last_export_dir = os.path.dirname(os.path.abspath(path))
        self._flash(i18n.tr("exp.vector_saved", name=os.path.basename(path),
                            fmt=fmt.upper(), w=w, h=h), 6000)
        return True

    def export_image(self) -> None:
        """导出当前绘图区，栅格/矢量格式可选。"""
        # 先验尺寸再问路径：画布被压没时不用让人白选一次文件名
        a = self.area()
        target = a.body if a is not None else self
        if target.width() < MIN_EXPORT_W or target.height() < MIN_EXPORT_H:
            self._flash(i18n.tr("exp.too_small", w=target.width(),
                                h=target.height()), 9000)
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

    def copy_area_image(self) -> None:
        """整个绘图区一键进剪贴板：2 倍位图＋SVG 矢量（有 QtSvg 时）。"""
        a = self.area()
        if a is None:
            return
        img = self._render_plot()
        if img is None:
            return
        # 矢量那份也要在导出态下画：光标、活动蓝框不该进图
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
        """一份内容两种格式进剪贴板：2 倍位图 ＋ SVG 矢量。

        Office 会优先取矢量，所以那份 SVG 必须先过 ``render_svg`` 的折算：
        Qt 写的 ``vector-effect="non-scaling-stroke"`` 它不认，三维视图那张
        ~97 倍的变换矩阵会把 1px 的线连同填充放大成整屏色带（复制进 Word 看到
        的"一块红一块绿"）。折算成绝对 ``stroke-width`` 后两边渲染一致，
        粘贴过去仍是可取消组合、可改线宽的矢量图。
        """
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
        svg = render_svg(vector_src)
        if not svg.isEmpty():
            # 格式名两种都挂上：Office 认 image/svg+xml，
            # 个别老版本只认裸名 "SVG"
            md.setData("image/svg+xml", svg)
            md.setData("SVG", svg)
            vec_note = i18n.tr("exp.vector_note")
        QApplication.clipboard().setMimeData(md)
        self._flash(i18n.tr("exp.clipboard", note=vec_note), 5000)
