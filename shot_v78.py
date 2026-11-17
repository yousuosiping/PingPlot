# -*- coding: utf-8 -*-
"""v78：重做"更改曲线"——子图右键一个入口，弹窗分 X/Y/Z 三页。

- shot_v78_menu.png：子图右键菜单，首项是"更改曲线…（X / Y / Z）"；
- shot_v78_x.png / shot_v78_y.png / shot_v78_z.png：对话框三页。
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

root = tempfile.mkdtemp(prefix="cv78shot_")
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
    a = win.area()
    sp = a.active
    sp.visible = {s.key for s in g.series if s.name in ("Alt", "Roll")}
    sp.refresh()
    sp.autoscale()
    app.processEvents()

    # 右键菜单：菜单是弹出窗，直接 grab 它
    menu = sp._build_menu()
    menu.show()
    QTest.qWait(120)
    menu.grab().save("shot_v78_menu.png")
    menu.hide()

    # 对话框三页
    dlg = cv.CurveConfigDialog(sp, win)
    dlg.show()
    QTest.qWait(150)
    for i, tag in enumerate(("x", "y", "z")):
        dlg.tabs.setCurrentIndex(i)
        app.processEvents()
        QTest.qWait(120)
        dlg.grab().save(f"shot_v78_{tag}.png")
    dlg.hide()
    dlg.deleteLater()
    app.processEvents()
    print("shot_v78 done: menu + x/y/z")
finally:
    shutil.rmtree(root, ignore_errors=True)
