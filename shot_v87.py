# -*- coding: utf-8 -*-
"""v87：自定义数据对话框第二页改名「曲线处理」→「滤波与重采样」。

- shot_v87_tab.png：两页标签文字（表达式 / 滤波与重采样）。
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

root = tempfile.mkdtemp(prefix="cv87shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Pitch\n")
    for i in range(200):
        f.write(f"{195.4 + i * 0.05:.3f},"
                f"{1000 + i * 0.8 + 120 * cv.math.sin(i / 23):.2f},"
                f"{3 + 5 * cv.math.sin(i / 17):.2f}\n")

win = cv.MainWindow()
win.resize(1200, 800)
try:
    win.load_paths([p])
    app.processEvents()
    dlg = cv.DerivedDialog(win._groups, 0, win)
    dlg.tabs.setCurrentIndex(1)
    dlg.method.setCurrentIndex(3)   # 滑动平均
    dlg._sync_proc()
    dlg.show()
    app.processEvents()
    QTest.qWait(120)
    dlg.grab().save("shot_v87_tab.png")
    dlg.close()
    print("shot_v87 done: tab")
finally:
    shutil.rmtree(root, ignore_errors=True)
