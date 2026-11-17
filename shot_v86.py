# -*- coding: utf-8 -*-
"""v86：孤儿方法清理 + 菜单精简 + 曲线处理并入自定义数据统一对话框。

- shot_v86_expr.png：自定义数据对话框的「表达式」页（默认）；
- shot_v86_process.png：同一对话框的「曲线处理」页；
- shot_v86_menu.png：精简后的文件菜单（无重新定位/统计报告/曲线处理）
  与视图菜单（无撤销/重做）。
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

root = tempfile.mkdtemp(prefix="cv86shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Pitch\n")
    for i in range(300):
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

    # 统一对话框：默认表达式页
    dlg = cv.DerivedDialog(win._groups, 0, win)
    dlg.expr_edit.setText("Alt*3.28084")
    dlg.name_edit.setText("Alt_ft")
    dlg._validate()
    dlg.show()
    app.processEvents()
    QTest.qWait(120)
    dlg.grab().save("shot_v86_expr.png")

    # 切到曲线处理页，同一窗口一套 UI
    dlg.tabs.setCurrentIndex(1)
    dlg.method.setCurrentIndex(0)   # 低通
    dlg._sync_proc()
    dlg._validate()
    app.processEvents()
    QTest.qWait(120)
    dlg.grab().save("shot_v86_process.png")
    dlg.close()

    # 菜单：弹出后用菜单自身 grab（顶层弹窗不在 win.grab() 里）
    mb = win.menuBar()
    file_m = next(a.menu() for a in mb.actions() if a.text() == "文件")
    file_m.show()
    app.processEvents()
    QTest.qWait(100)
    file_m.grab().save("shot_v86_menu_file.png")
    file_m.hide()

    view_m = next(a.menu() for a in mb.actions() if a.text() == "视图")
    view_m.show()
    app.processEvents()
    QTest.qWait(100)
    view_m.grab().save("shot_v86_menu_view.png")
    view_m.hide()

    print("shot_v86 done: expr / process / menu_file / menu_view")
finally:
    shutil.rmtree(root, ignore_errors=True)
