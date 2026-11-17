# -*- coding: utf-8 -*-
"""v83：书签下拉只显示名字、管理窗可重命名。

- shot_v83_bm.png：书签按钮菜单，只列书签名（无起止/时长）；
- shot_v83_mgr.png：管理书签窗，多了「重命名」按钮、名称列可编辑；
- shot_v83_renamed.png：改名后下拉同步显示新名字。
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

root = tempfile.mkdtemp(prefix="cv83shot_")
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

    # 书签按钮菜单：只有名字
    a._fill_bm_menu(a._bm_menu)
    a._bm_menu.show()
    QTest.qWait(150)
    a._bm_menu.grab().save("shot_v83_bm.png")
    a._bm_menu.hide()

    # 管理书签窗：重命名按钮 + 可编辑名称列
    mgr = cv.BookmarkDialog(a, win)
    mgr.resize(480, 260)
    mgr.show()
    app.processEvents()
    QTest.qWait(150)
    mgr.grab().save("shot_v83_mgr.png")

    # 改第一行名字（模拟编辑落定），关掉窗，再看下拉
    mgr.table.item(0, 0).setText("起飞段（修正）")
    mgr.close()
    a._fill_bm_menu(a._bm_menu)
    a._bm_menu.show()
    QTest.qWait(150)
    a._bm_menu.grab().save("shot_v83_renamed.png")
    a._bm_menu.hide()
    print("shot_v83 done: bm / mgr / renamed")
finally:
    shutil.rmtree(root, ignore_errors=True)
