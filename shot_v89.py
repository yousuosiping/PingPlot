# -*- coding: utf-8 -*-
"""v89：事件竖线改进——可拖动、大间隔虚线、标签下移、线宽随子图尺寸。

- shot_v89_events.png：三条事件竖线（虚线更疏、标签贴顶端内侧）
- shot_v89_menu.png   ：事件下拉（首项「添加事件」）
"""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"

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

root = tempfile.mkdtemp(prefix="cv89shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Pitch\n")
    for i in range(240):
        f.write(f"{195.4 + i * 0.05:.3f},"
                f"{1000 + i * 0.8 + 120 * cv.math.sin(i / 23):.2f},"
                f"{3 + 5 * cv.math.sin(i / 17):.2f}\n")

win = cv.MainWindow()
win.resize(1200, 800)
try:
    win.load_paths([p])
    app.processEvents()
    a = win.area()
    sp = a.subplots[0]
    g = win._groups[0]
    sp.visible = {s.key for s in g.series if s.name == "Alt"}
    sp.set_x("SysTime")
    sp.refresh()
    app.processEvents()
    t0, step, n = 195.4, 0.05, 240
    a.add_event("起飞", t0 + 20 * step)
    a.add_event("拉杆", t0 + 110 * step)
    a.add_event("着陆", t0 + 215 * step)
    app.processEvents()
    QTest.qWait(150)
    win.grab().save("shot_v89_events.png")

    # 事件下拉菜单（独立顶层窗口，必须抓 menu 本身）
    a._fill_event_menu(a._ev_menu)
    a._ev_menu.show()
    app.processEvents()
    QTest.qWait(120)
    a._ev_menu.grab().save("shot_v89_menu.png")
    a._ev_menu.hide()
    print("shot_v89 done: events, menu")
finally:
    shutil.rmtree(root, ignore_errors=True)
