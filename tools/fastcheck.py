"""端到端核对：接进 cvcanvas 之后的自绘曲线性能、视觉、导出。"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEventLoop, QRect, QRectF, QSize, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QApplication

pg.setConfigOptions(antialias=True, useOpenGL=False)

import cvcanvas as cvc  # noqa: E402

app = QApplication([])


def wait(ms=420):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def data(kind, n=89239):
    x = np.arange(n, dtype=float)
    rs = np.random.RandomState(0)
    if kind == "dense":
        y = rs.randint(0, 2, n).astype(float) * 360.0 + rs.normal(0, 6, n)
    elif kind == "sparse":
        y = (np.sin(np.linspace(0, 3000, n)) > 0).astype(float) * 360.0 \
            + rs.normal(0, 6, n)
    else:
        y = np.cumsum(rs.normal(0, 0.3, n)) + 100.0
    return x, y


def render(c, w, h, reps=5):
    img = QImage(w, h, QImage.Format_ARGB32)
    p = QPainter(img)
    c.render(p)
    p.end()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        p = QPainter(img)
        c.render(p)
        p.end()
        ts.append((time.perf_counter() - t0) * 1000)
    ts.sort()
    return ts[len(ts) // 2], img


def run(kind, w, h, out):
    x, y = data(kind)
    c = cvc.PlotCanvas()
    c.resize(w, h)
    c.show()
    c.set_curve("k", x, y, "#a05020", "k")
    wait(800)
    it = c._curves["k"]
    auto_on = "k" in c._fast_keys
    ratio = c._fast_ratio("k")
    ms_new, img_new = render(c, w, h)
    img_new.save(f"{out}/{kind}_{w}_new.png")

    # 还原成改造前的行为：移出集合、恢复原 paint、按原策略降采样
    c._fast_keys.discard("k")
    cvc._patch_fast_paint(it.curve, False)
    it.setDownsampling(auto=c._ds_auto("k"), method=c._ds_kind("k"))
    app.processEvents()
    ms_old, img_old = render(c, w, h)
    img_old.save(f"{out}/{kind}_{w}_old.png")

    a = np.frombuffer(img_old.constBits(), dtype=np.uint8).reshape(h, w, 4)
    b = np.frombuffer(img_new.constBits(), dtype=np.uint8).reshape(h, w, 4)
    diff = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    print(f"{kind:<7}{w}x{h}  自绘={auto_on} 满幅列 {ratio:.2f}  {ms_new:6.1f}ms vs 改造前 "
          f"{ms_old:6.1f}ms  倍数 {ms_old / max(ms_new, 1e-6):4.1f}x  "
          f"差异像素 {100.0 * (diff > 8).mean():.2f}%", flush=True)

    # 导出 SVG 也要过一遍（自绘走的是同一 paint，但输出是 rect/line）
    c._fast_keys.add("k")
    cvc._patch_fast_paint(it.curve, True)
    it.setDownsampling(auto=False)
    app.processEvents()
    svg_path = f"{out}/{kind}_{w}.svg"
    dev = QSvgGenerator()
    dev.setFileName(svg_path)
    dev.setSize(QSize(w, h))
    dev.setViewBox(QRect(0, 0, w, h))
    dev.setResolution(96)
    t0 = time.perf_counter()
    p = QPainter(dev)
    p.setRenderHint(QPainter.Antialiasing, True)
    c.render(p, QRectF(0, 0, w, h))
    p.end()
    dt = (time.perf_counter() - t0) * 1000
    with open(svg_path, "rb") as f:
        raw = f.read()
    print(f"         SVG 导出 {dt:6.0f}ms  {len(raw) / 1024:.0f}KB  rect={raw.count(b'<rect')} "
          f"line={raw.count(b'<line')} path={raw.count(b'<path')}", flush=True)
    c.close()
    c.deleteLater()
    app.processEvents()


if __name__ == "__main__":
    out = os.environ.get("TEMP", ".") + "/fastcheck"
    os.makedirs(out, exist_ok=True)
    for kind, w, h in (("dense", 1400, 800), ("sparse", 1400, 800),
                       ("sparse", 2800, 1500), ("smooth", 1400, 800)):
        run(kind, w, h, out)
    print("out:", out, flush=True)
