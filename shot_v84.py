# -*- coding: utf-8 -*-
"""v84：测量菜单简化为「峰谷值」开关。

- shot_v84_menu.png：右键菜单 + 测量子菜单（只有「峰谷值」一项）；
- shot_v84_on.png：点一次后每条曲线标出峰谷值；
- shot_v84_off.png：再点一次标记清除。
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

root = tempfile.mkdtemp(prefix="cv84shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Pitch\n")
    for i in range(400):
        f.write(f"{195.4 + i * 0.05:.3f},"
                f"{1000 + i * 0.8 + 120 * cv.math.sin(i / 23):.2f},"
                f"{3 + 5 * cv.math.sin(i / 17):.2f}\n")

win = cv.MainWindow()
win.resize(1480, 940)
try:
    win.load_paths([p])
    app.processEvents()
    g = win._groups[0]
    sp = win.area().active
    sp.visible = {s.key for s in g.series if s.name in ("Alt", "Pitch")}
    sp.refresh()
    app.processEvents()
    sp.canvas.getPlotItem().vb.setRange(xRange=(200, 214), yRange=(1000, 1280))
    app.processEvents()

    # 右键主菜单：「峰谷值」直接在外层，没有「测量」子菜单
    menu = sp._build_menu()
    menu.move(760, 260)
    menu.show()
    app.processEvents()
    QTest.qWait(150)
    menu.grab().save("shot_v84_menu.png")
    menu.hide()

    # 一次 → 标记出现
    sp.canvas.toggle_extremes()
    app.processEvents()
    QTest.qWait(150)
    win.grab().save("shot_v84_on.png")

    # 再一次 → 标记清除
    sp.canvas.toggle_extremes()
    app.processEvents()
    QTest.qWait(150)
    win.grab().save("shot_v84_off.png")
    print("shot_v84 done: menu / on / off")
finally:
    shutil.rmtree(root, ignore_errors=True)
