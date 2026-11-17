# -*- coding: utf-8 -*-
"""v82：书签切换即定位、菜单显示时长、Ctrl+1~9 快跳。

- shot_v82_bm.png：书签按钮菜单，每项带区间时长；
- shot_v82_view.png：视图 > 切到书签 子菜单；
- shot_v82_zoom.png：切到"爬升段"后视野缩到该区间。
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

root = tempfile.mkdtemp(prefix="cv82shot_")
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

    a = win.area()
    a.set_ab_mode("two")
    a.set_ab(203.0, 207.0)
    a.save_ab_bookmark("起飞段")
    a.set_ab(210.0, 215.0)
    a.save_ab_bookmark("爬升段")
    app.processEvents()

    # 书签按钮菜单（aboutToShow 会填时长；保险起见先手动填一次）
    a._fill_bm_menu(a._bm_menu)
    a._bm_menu.show()
    QTest.qWait(150)
    a._bm_menu.grab().save("shot_v82_bm.png")
    a._bm_menu.hide()

    # 视图 > 切到书签
    m_view = next(ac.menu() for ac in win.menuBar().actions() if ac.text() == "视图")
    bm_view = next(ac.menu() for ac in m_view.actions() if ac.text() == "切到书签")
    win._fill_bm_goto_menu(bm_view)   # 子菜单的 aboutToShow 在裸 show() 下不一定触发
    bm_view.move(620, 300)
    bm_view.show()
    app.processEvents()
    QTest.qWait(200)
    bm_view.grab().save("shot_v82_view.png")
    bm_view.hide()

    # 切到"爬升段"：视野应缩到 210..215
    a.goto_ab_bookmark(1)
    app.processEvents()
    QTest.qWait(200)
    win.grab().save("shot_v82_zoom.png")
    print("shot_v82 done: bm / view / zoom")
finally:
    shutil.rmtree(root, ignore_errors=True)
