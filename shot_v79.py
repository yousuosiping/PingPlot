# -*- coding: utf-8 -*-
"""v79：更改曲线去掉 Z 页；Y 页颜色改为色块面板。

- shot_v79_menu.png：子图右键菜单，首项是"更改曲线…（X / Y）"；
- shot_v79_x.png / shot_v79_y.png：对话框两页；
- shot_v79_colors.png：点 Y 页颜色格弹出的色块面板。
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

root = tempfile.mkdtemp(prefix="cv79shot_")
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

    # 右键菜单：菜单是弹出窗，直接 grab 它
    menu = sp._build_menu()
    menu.show()
    QTest.qWait(120)
    menu.grab().save("shot_v79_menu.png")
    menu.hide()

    # 对话框两页
    dlg = cv.CurveConfigDialog(sp, win)
    dlg.show()
    QTest.qWait(150)
    for i, tag in enumerate(("x", "y")):
        dlg.tabs.setCurrentIndex(i)
        app.processEvents()
        QTest.qWait(120)
        dlg.grab().save(f"shot_v79_{tag}.png")

    # 色板：直接取菜单控件展示（调用 _y_color 会 exec 阻塞）
    entry = dlg.y_entries[0]
    cm = dlg._color_menu(entry, entry["btn"])
    cm.show()
    QTest.qWait(150)
    cm.grab().save("shot_v79_colors.png")
    cm.hide()

    dlg.hide()
    dlg.deleteLater()
    app.processEvents()
    print("shot_v79 done: menu + x/y + colors")
finally:
    shutil.rmtree(root, ignore_errors=True)
