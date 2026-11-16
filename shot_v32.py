# -*- coding: utf-8 -*-
"""v32：缩放刻度稳定 / 联动纵轴自适应 / 面板无缝 / 头部按钮等距透明。

出图：
- shot_v32_window.png  1×2，左格滚轮放大后两格横轴一致、纵轴各自重算；
                       面板之间没有灰色分隔线
- shot_v32_header.png  头部按钮等距、透明底（和 A / A-B 一致）
- shot_v32_ticks.png   连续缩放后刻度仍在（局部放大）
"""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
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

root = tempfile.mkdtemp(prefix="cv32shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Pitch\n")
    for i in range(600):
        f.write(f"{195.4 + i * 0.1:.3f},"
                f"{1000 + i * 12 + 180 * ((i // 40) % 3):.1f},"
                f"{2.0 + 6.0 * cv.math.sin(i / 18.0):.3f}\n")

win = cv.MainWindow()
win.resize(1480, 900)
win.show()
QTest.qWait(250)
try:
    win.load_paths([p])
    app.processEvents()
    win.set_workdir(root)
    a = win.area()
    a.set_layout(1, 2, confirm=False)
    QTest.qWait(200)
    g = win._groups[0]
    sp0, sp1 = a.subplots
    sp0.visible = {s.key for s in g.series if s.name == "Alt"}
    sp1.visible = {s.key for s in g.series if s.name == "Pitch"}
    for sp in (sp0, sp1):
        sp.refresh()
    a.set_active(sp0)
    app.processEvents()
    QTest.qWait(300)

    # 左格连续滚轮放大：兄弟子图横轴同步、纵轴各自重算
    can = sp0.canvas
    cpos = QPoint(int(can.width() * 0.5), int(can.height() * 0.5))
    for _ in range(5):
        ev = QWheelEvent(QPointF(cpos), QPointF(can.viewport().mapToGlobal(cpos)),
                         QPoint(0, 0), QPoint(0, 240), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, False)
        QApplication.sendEvent(can.viewport(), ev)
        app.processEvents()
        QTest.qWait(120)
    QTest.qWait(250)
    win.grab().save("shot_v32_window.png")
    print("左格 x:", [round(v, 2) for v in can._plot.vb.viewRange()[0]])
    print("右格 x:", [round(v, 2) for v in sp1.canvas._plot.vb.viewRange()[0]])
    print("右格 y:", [round(v, 2) for v in sp1.canvas._plot.vb.viewRange()[1]])

    a.header.grab().save("shot_v32_header.png")
    can.grab().save("shot_v32_ticks.png")
finally:
    shutil.rmtree(root, ignore_errors=True)
