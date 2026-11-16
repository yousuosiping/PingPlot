"""离屏对比：matplotlib 与 pyqtgraph 画同一条曲线，量全量绘制耗时。

不需要显示器，用 Qt 的 offscreen 平台插件跑。既是可用性验证，也是性能对照。
"""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication

W, H = 900, 500
SIZES = [1_000, 5_000, 100_000, 1_000_000]

app = QApplication([])


def series(n):
    """净值序列。随机游走按 sqrt(n) 归一化，量级不随点数爆炸。"""
    rng = np.random.default_rng(7)
    w = np.cumsum(rng.normal(0.0, 1.0, n)) / np.sqrt(n)
    y = 100.0 * np.exp(0.30 * w)
    return np.arange(n, dtype=np.float64), y


# ------------------------------------------------------------ matplotlib
def bench_mpl():
    import matplotlib

    matplotlib.use("QtAgg")
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(W / 100, H / 100), dpi=100, layout="constrained")
    cv = FigureCanvasQTAgg(fig)
    cv.resize(W, H)
    cv.show()
    ax = fig.add_subplot(111)
    (line,) = ax.plot([], [])
    ax.grid(True, lw=0.3, alpha=0.4)

    out = {}
    for n in SIZES:
        x, y = series(n)
        line.set_data(x, y)
        ax.set_xlim(0, n - 1)
        ax.set_ylim(float(y.min()), float(y.max()))
        cv.draw()
        ts = []
        for _ in range(3):
            t0 = time.perf_counter()
            cv.draw()
            ts.append((time.perf_counter() - t0) * 1000)
        out[n] = min(ts)
        if n == SIZES[-1]:
            fig.savefig("out_mpl.png", dpi=100)
    return out


# ------------------------------------------------------------ pyqtgraph
def bench_pg():
    import pyqtgraph as pg

    pg.setConfigOptions(antialias=True, background="w", foreground="k")
    w = pg.PlotWidget(title="pyqtgraph")
    w.resize(W, H)
    w.showGrid(x=True, y=True, alpha=0.25)
    curve = w.plot([])
    curve.setDownsampling(auto=True, method="peak")
    curve.setClipToView(True)
    w.show()

    out = {}
    for n in SIZES:
        x, y = series(n)
        curve.setData(x, y)
        app.processEvents()
        w.grab()
        ts = []
        for _ in range(3):
            t0 = time.perf_counter()
            w.grab()
            ts.append((time.perf_counter() - t0) * 1000)
        out[n] = min(ts)
        if n == SIZES[-1]:
            w.grab().save("out_pg.png")
    return out


m = bench_mpl()
p = bench_pg()

print(f"{'点数':>10} | {'matplotlib':>12} | {'pyqtgraph':>11} | {'倍数':>8}")
print("-" * 50)
for n in SIZES:
    ratio = m[n] / p[n] if p[n] else 0
    print(f"{n:>10,} | {m[n]:>9.1f} ms | {p[n]:>8.1f} ms | {ratio:>7.1f}x")
print("\n已输出 out_mpl.png / out_pg.png 作为渲染凭证")
