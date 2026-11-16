"""curveview — 基于 pyqtgraph 的曲线查看器。

v1 只做一件事：把曲线画好、看清楚。
    - 多序列同图叠加，左栏独立显隐
    - CSV 载入（自动识别日期列 / 多数值列）
    - 十字光标 + 逐序列读数
    - 滚轮缩放、拖拽平移、自动缩放
    - 对数 Y 轴
    - 百万点级靠 pyqtgraph 内置降采样扛住

用法：
    python curveview.py                 # 载入示例数据
    python curveview.py --csv a.csv     # 载入 CSV
    python curveview.py --points 200000 # 大样本压测

依赖：PySide6、pyqtgraph、numpy
"""

from __future__ import annotations

import argparse
import csv as csvmod
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSplitter,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

# 暗色背景下能分辨的调色板
PALETTE = [
    "#e05c5c", "#4c9be8", "#5dc98b", "#e8b44c",
    "#b47ce0", "#4cd0d0", "#e07cb0", "#9aa5b1",
]

DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S")


# ------------------------------------------------------------------ 数据层


@dataclass
class Series:
    """一条曲线。x 若是时间，单位为 epoch 秒。"""

    name: str
    x: np.ndarray
    y: np.ndarray
    color: str = PALETTE[0]
    visible: bool = True
    is_time: bool = False

    def __len__(self) -> int:
        return int(self.y.size)


@dataclass
class DataStore:
    series: list[Series] = field(default_factory=list)

    def clear(self) -> None:
        self.series.clear()

    @property
    def is_time(self) -> bool:
        return bool(self.series) and all(s.is_time for s in self.series)

    def add(self, s: Series) -> None:
        s.color = PALETTE[len(self.series) % len(PALETTE)]
        self.series.append(s)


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


def _as_float(text: str) -> float | None:
    t = text.strip().replace(",", "")
    if not t:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def load_csv(path: str) -> DataStore:
    """读 CSV：首列若是日期就当时轴，其余数值列各成一条曲线。"""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csvmod.reader(fh)]
    rows = [r for r in rows if r and any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ValueError(f"{path}: 至少需要表头和一行数据")

    header, body = rows[0], rows[1:]
    ncol = max(len(r) for r in body)
    header = header + [f"col{i}" for i in range(len(header), ncol)]
    cols = [[r[i] if i < len(r) else "" for r in body] for i in range(ncol)]

    # 找时间列：第一列能解析成日期的比例够高就算
    time_idx, times = None, None
    probe = [c for c in cols[0][:50] if c.strip()]
    parsed = [_parse_time(c) for c in probe]
    if parsed and sum(p is not None for p in parsed) >= max(1, int(len(parsed) * 0.9)):
        time_idx = 0
        times = np.array([_parse_time(c) or np.nan for c in cols[0]], dtype=np.float64)

    store = DataStore()
    for i, col in enumerate(cols):
        if i == time_idx:
            continue
        vals = np.array([_as_float(c) if _as_float(c) is not None else np.nan for c in col])
        if np.all(np.isnan(vals)):
            continue  # 纯文本列，跳过
        if times is not None:
            mask = ~(np.isnan(vals) | np.isnan(times))
            s = Series(header[i], times[mask], vals[mask], is_time=True)
        else:
            idx = np.arange(vals.size, dtype=np.float64)
            mask = ~np.isnan(vals)
            s = Series(header[i], idx[mask], vals[mask], is_time=False)
        store.add(s)

    if not store.series:
        raise ValueError(f"{path}: 没找到可画的数值列")
    return store


def _business_days(n: int, start: datetime) -> np.ndarray:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.replace(tzinfo=timezone.utc).timestamp())
        d += timedelta(days=1)
    return np.array(out, dtype=np.float64)


def sample_data(n_points: int = 5000, seed: int = 11) -> DataStore:
    """合成三条 ETF 净值曲线，带工作日时轴。"""
    rng = np.random.default_rng(seed)
    t = _business_days(n_points, datetime(2006, 1, 4))
    store = DataStore()
    for name, drift, vol in (("沪深300", 0.00035, 0.013), ("中证500", 0.00028, 0.017), ("国债ETF", 0.00012, 0.002)):
        steps = rng.normal(drift, vol, n_points)
        steps = steps - steps.mean() + drift  # 去掉样本漂移，曲线更耐看
        nav = 100.0 * np.exp(np.cumsum(steps))
        store.add(Series(name, t, nav, is_time=True))
    return store


# ------------------------------------------------------------------ 绘图层


class CurveCanvas(pg.PlotWidget):
    """曲线画布：负责画、缩放、十字光标。数据与 UI 由外部驱动。"""

    cursorMoved = Signal(float, dict)  # x, {序列名: y}

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent=parent)
        self.setBackground("#16181c")
        self._plot = self.getPlotItem()
        self._plot.showGrid(x=True, y=True, alpha=0.18)
        self._plot.setMenuEnabled(False)
        self._plot.setLabel("left", "数值")
        self._plot.setLabel("bottom", "序号")

        self._is_time = False
        self._curves: dict[str, pg.PlotDataItem] = {}
        self._data: DataStore | None = None

        self._vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#5c616b", width=1))
        self._dots = pg.ScatterPlotItem(size=8, pen=pg.mkPen("#16181c", width=1))
        for item in (self._vline, self._dots):
            item.setZValue(20)
            item.setVisible(False)
            self.addItem(item, ignoreBounds=True)

        self.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self.setFocusPolicy(Qt.StrongFocus)

    # -- 数据装配 ------------------------------------------------------
    def set_data(self, store: DataStore) -> None:
        self.clear_data()
        self._data = store
        self._ensure_axis(store.is_time)
        for s in store.series:
            self._curves[s.name] = self._add_curve(s)
        self.auto_range()

    def _add_curve(self, s: Series) -> pg.PlotDataItem:
        # 顺序要紧：先建空 item 入图，再 setData。
        # 带着数据 addItem 时，itemChange 会在父链连到 ViewBox 之前就触发
        # viewRangeChanged → _getDisplayDataset，此时 getViewBox() 退化成
        # 返回 PlotWidget，而它没有 autoRangeEnabled，直接 AttributeError。
        item = pg.PlotDataItem(pen=pg.mkPen(s.color, width=1.2))
        self.addItem(item)
        item.setDownsampling(auto=True, method="peak")
        item.setClipToView(True)
        item.setData(s.x, s.y)
        return item

    def clear_data(self) -> None:
        """清掉所有曲线。

        别叫 clear：pyqtgraph 的 PlotItem 有 clear()，Shiboken 生成包装类时
        会往子类字典里写同名成员，两者撞上后 self.clear() 实际调用的是
        PlotItem.clear()，把十字光标那套 item 一起删了——排查了很久。
        """
        for item in self._curves.values():
            self.removeItem(item)
        self._curves.clear()
        self._data = None
        self._hide_cursor()

    def set_visible(self, name: str, visible: bool) -> None:
        item = self._curves.get(name)
        if item is not None:
            item.setVisible(visible)

    def auto_range(self) -> None:
        self.enableAutoRange()

    def set_log_y(self, on: bool) -> None:
        self._plot.setLogMode(x=False, y=on)

    # -- 坐标轴切换 ----------------------------------------------------
    def _ensure_axis(self, is_time: bool) -> None:
        if self._is_time == is_time:
            return
        axis = pg.DateAxisItem(orientation="bottom") if is_time else pg.AxisItem("bottom")
        self._plot.setAxisItems({"bottom": axis})
        self._plot.setLabel("bottom", "日期" if is_time else "序号")
        self._is_time = is_time

    # -- 十字光标 ------------------------------------------------------
    def _hide_cursor(self) -> None:
        for item in (self._vline, self._dots):
            item.setVisible(False)

    def _on_mouse_moved(self, pos) -> None:
        if not self._data or not self._curves:
            return
        vb = self._plot.vb
        if not self._plot.sceneBoundingRect().contains(pos):
            self._hide_cursor()
            return

        pt = vb.mapSceneToView(pos)
        xd = float(pt.x())

        values: dict[str, float] = {}
        xs, ys, brushes = [], [], []
        for s in self._data.series:
            item = self._curves.get(s.name)
            if item is None or not item.isVisible() or s.x.size == 0:
                continue
            i = int(np.searchsorted(s.x, xd))
            i = min(max(i, 0), s.x.size - 1)
            if i > 0 and abs(s.x[i - 1] - xd) < abs(s.x[i] - xd):
                i -= 1
            yd = float(s.y[i])
            values[s.name] = yd
            xs.append(s.x[i])
            ys.append(yd)
            brushes.append(pg.mkBrush(s.color))

        self._vline.setPos(xd)
        self._vline.setVisible(True)
        self._dots.setData(x=xs, y=ys, brush=brushes)
        self._dots.setVisible(bool(xs))
        self.cursorMoved.emit(xd, values)


# ------------------------------------------------------------------ 外壳层


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("curveview")
        self.resize(1180, 680)
        self._store = DataStore()

        self.canvas = CurveCanvas()
        self.canvas.cursorMoved.connect(self._on_cursor)

        self.list = QListWidget()
        self.list.setFixedWidth(220)
        self.list.itemChanged.connect(self._on_item_changed)

        left = QWidget()
        lay = QVBoxLayout(left)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        title = QLabel("曲线")
        title.setStyleSheet("color:#8b929c; font-size:12px;")
        lay.addWidget(title)
        lay.addWidget(self.list, 1)
        lay.setContentsMargins(10, 10, 6, 10)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(left)
        split.addWidget(self.canvas)
        split.setStretchFactor(1, 1)
        split.setSizes([220, 960])
        self.setCentralWidget(split)

        self._build_toolbar()

        bar = QStatusBar()
        self._readout = QLabel("—")
        self._readout.setStyleSheet("color:#c9d1d9;")
        self._hint = QLabel("")
        self._hint.setStyleSheet("color:#6c7480;")
        bar.addWidget(self._readout, 1)
        bar.addPermanentWidget(self._hint)
        self.setStatusBar(bar)

    # -- 工具栏 --------------------------------------------------------
    def _build_toolbar(self) -> None:
        tb = QToolBar("主工具栏")
        tb.setMovable(False)
        self.addToolBar(tb)

        def add(text: str, shortcut: str | None, slot) -> None:
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(slot)
            tb.addAction(act)

        add("打开 CSV", "Ctrl+O", self.open_csv)
        add("示例数据", "Ctrl+D", lambda: self.set_data(sample_data()))
        tb.addSeparator()
        add("自动缩放", "A", self.canvas.auto_range)
        self._log_act = QAction("对数 Y", self)
        self._log_act.setCheckable(True)
        self._log_act.setShortcut(QKeySequence("L"))
        self._log_act.toggled.connect(self.canvas.set_log_y)
        tb.addAction(self._log_act)
        tb.addSeparator()
        add("截图", "Ctrl+S", self.save_png)
        add("清空", None, self.clear_all)

    # -- 数据流 --------------------------------------------------------
    def _flash(self, text: str, ms: int = 5000) -> None:
        """状态栏右侧临时提示。不能用 showMessage——那会盖掉左侧读数。"""
        self._hint.setText(text)
        QTimer.singleShot(ms, lambda: self._hint.setText(""))

    def set_data(self, store: DataStore) -> None:
        self._store = store
        self.canvas.set_data(store)
        self._refresh_list()
        n = sum(len(s) for s in store.series)
        self._flash(f"{len(store.series)} 条曲线，共 {n:,} 点")

    def open_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "打开 CSV", "", "CSV 文件 (*.csv *.txt);;所有文件 (*)")
        if not path:
            return
        try:
            self.set_data(load_csv(path))
        except Exception as exc:  # 用户给的 CSV 什么形状都可能有
            self._flash(f"载入失败：{exc}", 8000)

    def clear_all(self) -> None:
        self._store.clear()
        self.canvas.clear_data()
        self.list.clear()
        self._readout.setText("—")

    def save_png(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存截图", "curve.png", "PNG (*.png)")
        if path:
            self.canvas.grab().save(path)

    # -- 左栏 ----------------------------------------------------------
    def _refresh_list(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for s in self._store.series:
            item = QListWidgetItem(s.name)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            pm = QPixmap(10, 10)
            pm.fill(QColor(s.color))
            item.setIcon(QIcon(pm))
            self.list.addItem(item)
        self.list.blockSignals(False)

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        self.canvas.set_visible(item.text(), item.checkState() == Qt.Checked)

    # -- 读数 ----------------------------------------------------------
    def _on_cursor(self, xd: float, values: dict[str, float]) -> None:
        if not values:
            self._readout.setText("—")
            return
        if self._store.is_time:
            stamp = datetime.fromtimestamp(xd, tz=timezone.utc).strftime("%Y-%m-%d")
        else:
            stamp = f"#{int(round(xd))}"
        parts = [f"{k} {v:,.2f}" for k, v in values.items()]
        self._readout.setText(f"{stamp}    " + "    ".join(parts))


# ------------------------------------------------------------------ 入口


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="curveview — pyqtgraph 曲线查看器")
    ap.add_argument("--csv", help="载入 CSV 文件")
    ap.add_argument("--points", type=int, default=5000, help="示例数据点数")
    args = ap.parse_args(argv)

    pg.setConfigOptions(antialias=True, useOpenGL=False)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")

    win = MainWindow()
    if args.csv:
        win.set_data(load_csv(args.csv))
    else:
        win.set_data(sample_data(args.points))
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
