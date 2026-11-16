# -*- coding: utf-8 -*-
"""v35：纯日期列的横轴与 A/B 显示。

出图：shot_v35_date_ab.png —— YYYY/MM/DD 列 → 日期轴；单线 A 落在两个日期之间时，
轴下时间块显示 "2022-06-19"（而不是 06:55:07.15），状态栏同样只写日期。
"""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"

from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(cv.QSS)
app.setWindowIcon(cv._app_icon())
cv.pg.setConfigOptions(antialias=True)

root = tempfile.mkdtemp(prefix="cv35shot_")
p = os.path.join(root, "market.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("日期,收盘\n")
    base = cv.datetime(2021, 11, 1)
    for i in range(420):
        d = base + cv.timedelta(days=i)
        v = 1.0 + 0.14 * cv.math.sin(i / 6.0) + 0.05 * cv.math.sin(i / 2.3)
        f.write(f"{d.strftime('%Y/%m/%d')},{v:.3f}\n")

win = cv.MainWindow()
win.resize(1100, 720)
win.show()
QTest.qWait(250)
try:
    win.load_paths([p])
    QTest.qWait(300)
    g = win._groups[0]
    a = win.area()
    sp = a.subplots[0]
    sp.visible = {s.key for s in g.series if s.name == "收盘"}
    sp.refresh()
    sp.autoscale()
    app.processEvents()
    QTest.qWait(250)

    can = sp.canvas
    a.set_ab_mode("one")
    app.processEvents()
    QTest.qWait(100)
    xs = can._data[sorted(can._data)[0]][0]
    x_mid = float(xs[230]) + 6 * 3600 + 55 * 60 + 7.15   # 故意落在两个日期之间
    can.set_ab_pos(x_mid, x_mid, "one")
    app.processEvents()
    QTest.qWait(150)
    can._on_mouse_moved(can._plot.vb.mapViewToScene(QPointF(x_mid, 1.0)))
    app.processEvents()
    print("A 块:", [t.textItem.toPlainText() for t in can._ab_axis_texts
                   if getattr(t, "textItem", None)])
    print("状态栏:", win._readout.text())
    sp.grab().save("shot_v35_date_ab.png")

    # 双线 A-B：间隔跨 8 天，中间块应写 "8 天" 而不是 192:00:00.000
    a.set_ab_mode("two")
    app.processEvents()
    QTest.qWait(100)
    xa = float(xs[200]) + 2 * 3600
    xb = xa + 8 * 86400
    can.set_ab_pos(xa, xb, "two")
    app.processEvents()
    can._plot.vb.setXRange(xa - 3 * 86400, xb + 3 * 86400, padding=0)
    app.processEvents()
    QTest.qWait(200)
    blocks = [t.textItem.toPlainText() for t in can._ab_axis_texts
              if getattr(t, "textItem", None)]
    print("A/B/间隔块:", blocks)
    sp.grab().save("shot_v35_span.png")
finally:
    shutil.rmtree(root, ignore_errors=True)
