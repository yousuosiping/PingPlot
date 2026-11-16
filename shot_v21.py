# -*- coding: utf-8 -*-
"""v21 截图：AB 轴刻度行时间块+间隔 / A 左 B 右读数 / 3D 曲线页。"""
import os
import sys
import shutil
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication

import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(cv.QSS)
cv.pg.setConfigOptions(antialias=True)

win = cv.MainWindow()
win.resize(1500, 900)
win.show()
app.processEvents()

root = tempfile.mkdtemp(prefix="cv21shot_")
try:
    shutil.copy("demo_flight.csv", os.path.join(root, "flight.csv"))
    win.load_paths([os.path.join(root, "flight.csv")])
    app.processEvents()
    win.set_workdir(root)
    app.processEvents()

    a = win.area()
    a.set_layout(2, 2, confirm=False)
    app.processEvents()
    for i, cols in enumerate(({"alt", "airspeed"}, {"pitch", "roll"},
                              {"mach", "nz"}, {"intmp", "extmp"})):
        a.set_active(a.subplots[i])
        app.processEvents()
        win.select_columns(cols)
        app.processEvents()
    a.set_active(a.subplots[0])
    app.processEvents()

    a.set_ab_enabled(True)
    app.processEvents()
    a.set_ab(800.0, 1600.0)
    app.processEvents()
    can = a.subplots[0].canvas
    print("轴块:", [t.textItem.toPlainText() for t in can._ab_axis_texts])
    print("读数锚点:", [t.anchor for t in can._ab_texts])
    win.grab().save("shot_v21_ab.png")

    # 3D 页：用第 2 格（Pitch/Roll），X=SysTime、Z=Mach
    sp3d = a.subplots[1]
    a.set_active(sp3d)
    ok = sp3d._show_3d("SysTime", "Mach")
    app.processEvents()
    print("3D:", ok, "items:", len(sp3d.view3d._items), "curves:", len(sp3d.view3d._curves))
    sp3d.view3d._yaw, sp3d.view3d._pitch = -42, 26
    sp3d.view3d._redraw()
    app.processEvents()
    win.grab().save("shot_v21_3d.png")
finally:
    shutil.rmtree(root, ignore_errors=True)
