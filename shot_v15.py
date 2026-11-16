# -*- coding: utf-8 -*-
"""v15 出图：绘图区名并入头部工具条（tab 栏取消）、文件名省略号标记。"""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication

import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

HERE = os.path.dirname(os.path.abspath(__file__))
app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(cv.QSS)
cv.pg.setConfigOptions(antialias=True)
win = cv.MainWindow()
win.resize(1450, 880)
win.show()
app.processEvents()

root = tempfile.mkdtemp(prefix="cv15shot_")
try:
    os.makedirs(os.path.join(root, "sortie2"))
    for tag in ("8_CUL32@1", "9_CUL32@1"):
        shutil.copy(os.path.join(HERE, "demo_flight.csv"),
                    os.path.join(root, f"T20260805054937_{tag}_StatusFrameEx.csv"))
    open(os.path.join(root, "README.md"), "w", encoding="utf-8").write("# 说明\n")

    win.load_paths([os.path.join(root, "T20260805054937_8_CUL32@1_StatusFrameEx.csv")])
    app.processEvents()
    a = win.area()
    a.set_layout(2, 2, confirm=False)
    app.processEvents()
    for i, c in enumerate(["alt", "airspeed", "pitch", "nz"]):
        a.set_active(a.subplots[i])
        app.processEvents()
        win.select_columns({c})
        app.processEvents()
    a.set_active(a.subplots[0])
    a._align_timer.stop()
    a.align_left_axes()
    app.processEvents()

    # 两个绘图区：下拉里能看到两项
    win.add_area("对比区")
    app.processEvents()
    win.tabs.setCurrentIndex(0)
    app.processEvents()

    win.set_workdir(root)
    app.processEvents()
    win.grab().save("shot_v15_window.png")
    print("窗口截图 ok；tab栏隐藏 =", win.tabs.tabBar().isHidden(),
          "；下拉条目 =", a.area_combo.count(),
          "；关闭键可用 =", a.btn_close_area.isEnabled())

    # 头部工具条特写（绘图区名 + ＋/× + 布局/联动/清空/自动缩放 同一行）
    from PySide6.QtCore import QRect

    def crop(w, name):
        g = w.geometry()
        top = w.mapTo(win, g.topLeft())
        win.grab().copy(QRect(top.x(), top.y(), g.width(), g.height())).save(name)

    crop(a.header, "shot_v15_header.png")
    print("头部特写 ok")
finally:
    shutil.rmtree(root, ignore_errors=True)
