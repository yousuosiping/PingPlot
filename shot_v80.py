# -*- coding: utf-8 -*-
"""v80：右键菜单去掉设置横轴/独立 Y 轴；Y 页删除列加宽。

- shot_v80_menu.png：子图右键菜单，只留「更改曲线…（X / Y）」与 3D 等入口；
- shot_v80_y.png：Y 页表格，删除列与按钮完整可见。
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

root = tempfile.mkdtemp(prefix="cv80shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Roll,Pitch\n")
    for i in range(400):
        f.write(f"{195.4 + i * 0.05:.3f},"
                f"{1000 + i * 0.8 + 120 * cv.math.sin(i / 23):.2f},"
                f"{8 * cv.math.sin(i / 11):.2f},"
                f"{3 + 5 * cv.math.sin(i / 17):.2f}\n")

win = cv.MainWindow()
win.resize(1480, 940)
try:
    win.load_paths([p])
    app.processEvents()
    g = win._groups[0]
    sp = win.area().active
    sp.visible = {s.key for s in g.series if s.name in ("Alt", "Roll")}
    sp.refresh()
    sp.autoscale()
    app.processEvents()

    menu = sp._build_menu()
    menu.show()
    QTest.qWait(120)
    menu.grab().save("shot_v80_menu.png")
    menu.hide()

    dlg = cv.CurveConfigDialog(sp, win)
    dlg.show()
    dlg.tabs.setCurrentIndex(1)
    QTest.qWait(150)
    dlg.grab().save("shot_v80_y.png")
    dlg.hide()
    dlg.deleteLater()
    app.processEvents()
    print("shot_v80 done: menu + y")
finally:
    shutil.rmtree(root, ignore_errors=True)
