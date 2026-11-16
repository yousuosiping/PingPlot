"""曲线图对照实验：matplotlib（嵌入 Qt + blitting） vs pyqtgraph。

用法：
    python plot_demo.py                # 默认 matplotlib
    python plot_demo.py --backend pg   # pyqtgraph
    python plot_demo.py --csv a.csv --column close

设计要点：
  * matplotlib 的瓶颈是整图重绘，不是点数。所以这里把它拆成两级：
      - 十字光标跟随鼠标（高频）→ blitting，只贴一块背景图
      - 缩放/平移（改坐标轴范围，低频）→ 全量重绘
    刻度标签一变，背景就失效，必须重画。这是 blitting 的固有限制，
    不是实现偷懒。
  * pyqtgraph 走另一条路：数据数组直接交给 Qt 的 QPainter，内置降采样。
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

# ---------------------------------------------------------------- 数据


def synthetic_series(n: int = 5000, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    """合成一条 ETF 净值风格的日线序列。"""
    rng = np.random.default_rng(seed)
    # 随机游走按 sqrt(n) 归一化：点数从 5 千涨到 100 万，纵轴量级不变
    walk = np.cumsum(rng.normal(0.0, 1.0, n)) / np.sqrt(n)
    nav = 100.0 * np.exp(0.30 * walk)
    x = np.arange(n, dtype=np.float64)
    return x, nav


def load_csv(path: str, column: str | None) -> tuple[np.ndarray, np.ndarray]:
    """读 CSV，取两列数值。没有 pandas 依赖，够用就好。"""
    raw = np.genfromtxt(path, delimiter=",", names=True, dtype=None, encoding="utf-8")
    names = list(raw.dtype.names or ())
    if len(names) < 2:
        raise SystemExit(f"{path}: 至少需要两列数值")
    ycol = column or names[-1]
    if ycol not in names:
        raise SystemExit(f"找不到列 {ycol!r}，可选：{names}")
    y = np.asarray(raw[ycol], dtype=np.float64)
    x = np.arange(y.size, dtype=np.float64)
    return x, y


# ---------------------------------------------------------------- matplotlib


def run_matplotlib(x: np.ndarray, y: np.ndarray) -> None:
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMainWindow

    class Canvas(FigureCanvasQTAgg):
        def __init__(self) -> None:
            self.fig = Figure(figsize=(9, 5), dpi=100, layout="constrained")
            super().__init__(self.fig)
            self.ax = self.fig.add_subplot(111)
            (self.line,) = self.ax.plot(x, y, lw=0.9, color="#4c9be8")
            self.ax.set_title(f"matplotlib — {y.size:,} points")
            self.ax.grid(True, lw=0.3, alpha=0.4)
            self.ax.set_xlim(x[0], x[-1])
            lo, hi = float(y.min()), float(y.max())
            pad = (hi - lo) * 0.05 or 1.0
            self.ax.set_ylim(lo - pad, hi + pad)

            self._bg = None
            self._cursor = None
            self._drag = None

            self.mpl_connect("draw_event", self._on_draw)
            self.mpl_connect("scroll_event", self._on_scroll)
            self.mpl_connect("button_press_event", self._on_press)
            self.mpl_connect("button_release_event", self._on_release)
            self.mpl_connect("motion_notify_event", self._on_motion)
            self.setFocusPolicy(Qt.StrongFocus)

        # -- 背景缓存 --------------------------------------------------
        def _on_draw(self, _evt) -> None:
            # 每次全量重绘后刷新背景快照，供 blit 复用
            self._bg = self.copy_from_bbox(self.fig.bbox)

        def redraw(self) -> None:
            """改过坐标范围后调用：全量重绘 + 重建背景。"""
            self.draw_idle()

        # -- 十字光标（高频路径，走 blit）------------------------------
        def _draw_cursor(self, xd: float, yd: float) -> None:
            if self._bg is None:
                self.redraw()
                return
            self.restore_region(self._bg)
            if self._cursor is None:
                self._vline = self.ax.axvline(xd, lw=0.5, color="#c9c9c9", animated=True)
                self._hline = self.ax.axhline(yd, lw=0.5, color="#c9c9c9", animated=True)
                self._cursor = True
            else:
                self._vline.set_xdata([xd, xd])
                self._hline.set_ydata([yd, yd])
            self.ax.draw_artist(self._vline)
            self.ax.draw_artist(self._hline)
            self.blit(self.fig.bbox)

        # -- 事件 ------------------------------------------------------
        def _on_scroll(self, evt) -> None:
            if evt.inaxes is not self.ax:
                return
            k = 0.8 if evt.button == "up" else 1.25
            x0, x1 = self.ax.get_xlim()
            cx = evt.xdata if evt.xdata is not None else (x0 + x1) / 2
            self.ax.set_xlim(cx - (cx - x0) * k, cx + (x1 - cx) * k)
            self._bg = None
            self.redraw()

        def _on_press(self, evt) -> None:
            if evt.inaxes is self.ax and evt.button == 1:
                self._drag = (evt.x, evt.xdata)

        def _on_release(self, evt) -> None:
            self._drag = None

        def _on_motion(self, evt) -> None:
            if evt.inaxes is not self.ax or evt.xdata is None:
                return
            if self._drag is not None:
                px0, xd0 = self._drag
                if evt.x is not None and xd0 is not None:
                    dx = (px0 - evt.x) * (self.ax.get_xlim()[1] - self.ax.get_xlim()[0]) / max(self.width(), 1)
                    x0, x1 = self.ax.get_xlim()
                    self.ax.set_xlim(x0 + dx, x1 + dx)
                    self._bg = None
                    self.redraw()
                    self._drag = (evt.x, evt.xdata)
                return
            self._draw_cursor(evt.xdata, evt.ydata if evt.ydata is not None else float(np.mean(y)))

    app = QApplication.instance() or QApplication(sys.argv)
    win = QMainWindow()
    win.setWindowTitle("PlotJuggler 对照实验 — matplotlib")
    win.setCentralWidget(Canvas())
    win.resize(980, 620)
    win.show()
    sys.exit(app.exec())


# ---------------------------------------------------------------- pyqtgraph


def run_pyqtgraph(x: np.ndarray, y: np.ndarray) -> None:
    import pyqtgraph as pg
    from PySide6.QtWidgets import QApplication, QMainWindow

    pg.setConfigOptions(antialias=True, useOpenGL=False, background="#1b1b1b", foreground="#d0d0d0")

    app = QApplication.instance() or QApplication(sys.argv)
    win = QMainWindow()
    win.setWindowTitle("PlotJuggler 对照实验 — pyqtgraph")
    pw = pg.PlotWidget(title=f"pyqtgraph — {y.size:,} points")
    pw.showGrid(x=True, y=True, alpha=0.25)
    curve = pw.plot(x, y, pen=pg.mkPen("#4c9be8", width=1))
    # 两个内置开关，是 pyqtgraph 相对 matplotlib 的核心优势
    curve.setDownsampling(auto=True, method="peak")
    curve.setClipToView(True)

    vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#c9c9c9", width=1))
    hline = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#c9c9c9", width=1))
    pw.addItem(vline, ignoreBounds=True)
    pw.addItem(hline, ignoreBounds=True)

    def on_move(evt):
        pt = pw.getPlotItem().vb.mapSceneToView(evt[0])
        vline.setPos(pt.x())
        hline.setPos(pt.y())

    pw.scene().sigMouseMoved.connect(on_move)
    win.setCentralWidget(pw)
    win.resize(980, 620)
    win.show()
    sys.exit(app.exec())


# ---------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["mpl", "pg"], default="mpl")
    ap.add_argument("--csv", help="CSV 路径；不给则用合成数据")
    ap.add_argument("--column", help="取哪一列作为 Y；默认取最后一列")
    ap.add_argument("--points", type=int, default=5000, help="合成数据的点数")
    args = ap.parse_args()

    if args.csv:
        x, y = load_csv(args.csv, args.column)
    else:
        x, y = synthetic_series(args.points)

    print(f"backend={args.backend}  points={y.size:,}  y=[{y.min():.4f}, {y.max():.4f}]")
    if args.backend == "mpl":
        run_matplotlib(x, y)
    else:
        run_pyqtgraph(x, y)


if __name__ == "__main__":
    main()
