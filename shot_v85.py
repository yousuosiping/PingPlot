# -*- coding: utf-8 -*-
"""v85：极值标签避开箭头、缩放自动重标、更改曲线默认 Y 页。

- shot_v85_extremes.png：峰谷标记，文本框与三角标记错开；
- shot_v85_zoom.png：缩放视野后峰谷值重标到新范围；
- shot_v85_dialog.png：更改曲线对话框默认落在 Y 轴页。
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

root = tempfile.mkdtemp(prefix="cv85shot_")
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
    sp.autoscale()          # 全数据可见，峰谷点才都在视野内
    app.processEvents()

    # 峰谷标记：文本框应与三角标记错开
    sp.canvas.toggle_extremes()
    app.processEvents()
    QTest.qWait(150)
    win.grab().save("shot_v85_extremes.png")

    # 缩放到更窄的区间 → 防抖到期后自动重标到新视野
    sp.canvas.getPlotItem().vb.setRange(xRange=(205, 209))
    app.processEvents()
    sp.canvas._re_mark_extremes()
    app.processEvents()
    QTest.qWait(150)
    win.grab().save("shot_v85_zoom.png")
    sp.canvas.toggle_extremes()   # 收尾

    # 更改曲线对话框：默认 Y 页
    dlg = cv.CurveConfigDialog(sp, win)
    dlg.show()
    app.processEvents()
    QTest.qWait(150)
    dlg.grab().save("shot_v85_dialog.png")
    dlg.close()
    print("shot_v85 done: extremes / zoom / dialog")
finally:
    shutil.rmtree(root, ignore_errors=True)
