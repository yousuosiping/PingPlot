"""接入后的真实场景核对：混合曲线、高亮、归一化、拖动帧率、PDF。"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEventLoop, QRectF, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

pg.setConfigOptions(antialias=True, useOpenGL=False)

import cvcanvas as cvc

app = QApplication([])
OUT = os.environ.get("TEMP", ".") + "/fastscene"
os.makedirs(OUT, exist_ok=True)


def wait(ms=520):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def shot(c, name, w=1400, h=800):
    img = QImage(w, h, QImage.Format_ARGB32)
    p = QPainter(img)
    c.render(p)
    p.end()
    img.save(f"{OUT}/{name}.png")
    return img


def ms(c, w=1400, h=800, reps=3):
    img = QImage(w, h, QImage.Format_ARGB32)
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        p = QPainter(img)
        c.render(p)
        p.end()
        ts.append((time.perf_counter() - t0) * 1000)
    ts.sort()
    return ts[len(ts) // 2]


n = 89239
x = np.arange(n, dtype=float)
rs = np.random.RandomState(0)
jump = (np.sin(np.linspace(0, 3000, n)) > 0).astype(float) * 360.0 + rs.normal(0, 6, n)
smooth = np.cumsum(rs.normal(0, 0.3, n)) + 100.0
sine = np.sin(x / 400.0) * 40 + 200

c = cvc.PlotCanvas()
c.resize(1400, 800)
c.show()
c.set_curve("j", x, jump, "#a05020", "heading")
c.set_curve("s", x, sine, "#2070c0", "sine")
wait()
print("混合：", {k: (k in c._fast_keys) for k in ("j", "s")}, flush=True)
shot(c, "mixed")
print("混合帧耗时", round(ms(c), 1), "ms", flush=True)

# 高亮跳变曲线：pen 变粗 2 倍、另一条变淡，自绘要跟着走
c.set_highlight("j")
app.processEvents()
shot(c, "highlight_j")
it = c._curves["j"]
print("高亮后 pen=", it.opts["pen"].widthF(), "自绘仍在=", getattr(it.curve, "_fast_paint", False),
      flush=True)
c.set_highlight(None)
app.processEvents()

# 切归一化：数据换成显示值，判据要跟着重算
c._set_display("j", (jump - jump.min()) / (jump.max() - jump.min()))
app.processEvents()
wait()
print("归一化后 fast=", "j" in c._fast_keys, "ratio=", round(c._fast_ratio("j"), 2),
      "y=", [round(v, 1) for v in c._plot.vb.viewRange()[1]], flush=True)
shot(c, "normalized")

# 拖动中的帧耗时（busy 期间自绘应保持，不切 subsample）
c._mark_busy()
print("busy 中 fast=", "j" in c._fast_keys,
      "auto=", c._curves["j"].opts.get("autoDownsample"),
      "m=", c._curves["j"].opts.get("downsampleMethod"),
      "帧=", round(ms(c), 1), "ms", flush=True)
c._end_busy()
app.processEvents()

# 导出 PDF 路径（同一 paint，换个设备）
from PySide6.QtGui import QPdfWriter  # noqa: E402
from PySide6.QtCore import QMarginsF  # noqa: E402
from PySide6.QtGui import QPageSize  # noqa: E402

pdf = f"{OUT}/scene.pdf"
w = QPdfWriter(pdf)
w.setResolution(96)
w.setPageMargins(QMarginsF(0, 0, 0, 0))
w.setPageSize(QPageSize(QPageSize.A4))
t0 = time.perf_counter()
p = QPainter(w)
c.render(p, QRectF(0, 0, 1400, 800))
p.end()
print("PDF 导出", round((time.perf_counter() - t0) * 1000), "ms",
      round(os.path.getsize(pdf) / 1024), "KB", flush=True)
c.close()
c.deleteLater()
app.processEvents()
print("out:", OUT, flush=True)
