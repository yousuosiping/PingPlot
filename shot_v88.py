# -*- coding: utf-8 -*-
"""v88：瞬时事件标记（全区共享的时刻竖线）。

- shot_v88_events.png：整窗 + 三条事件竖线（起飞/拉杆/着陆）
- shot_v88_menu.png   ：绘图区工具条「事件」下拉菜单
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

root = tempfile.mkdtemp(prefix="cv88shot_")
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
    # 事件 x 用数据里的 SysTime（epoch 秒）：挑三个有代表性的时刻
    t0, step, n = 195.4, 0.05, 240
    a.add_event("起飞", t0 + 20 * step)
    a.add_event("拉杆", t0 + 110 * step)
    a.add_event("着陆", t0 + 215 * step)
    app.processEvents()
    QTest.qWait(150)
    win.grab().save("shot_v88_events.png")

    # 事件下拉菜单（独立顶层窗口，必须抓 menu 本身）
    a._fill_event_menu(a._ev_menu)
    a._ev_menu.show()
    app.processEvents()
    QTest.qWait(120)
    a._ev_menu.grab().save("shot_v88_menu.png")
    a._ev_menu.hide()
    print("shot_v88 done: events, menu")
finally:
    shutil.rmtree(root, ignore_errors=True)
