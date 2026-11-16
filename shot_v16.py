# -*- coding: utf-8 -*-
"""v16 出图：相对字号（1x1 vs 2x2）、‹›箭头切换、矢量导出样张。"""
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

root = tempfile.mkdtemp(prefix="cv16shot_")
vec = tempfile.mkdtemp(prefix="cv16vec_")
try:
    f1 = os.path.join(root, "T20260805054937_8_CUL32@1_StatusFrameEx.csv")
    shutil.copy(os.path.join(HERE, "demo_flight.csv"), f1)
    win.load_paths([f1])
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
    win.set_workdir(root)
    app.processEvents()
    win.grab().save("shot_v16_2x2.png")
    print("2x2 截图 ok  基准字号:", a.subplots[0].canvas._base_font_pt())

    # 矢量导出样张
    win._render_vector(a.body, os.path.join(vec, "v16.svg"), "svg")
    win._render_vector(a.body, os.path.join(vec, "v16.pdf"), "pdf")
    print("矢量样张:",
          [(f, os.path.getsize(os.path.join(vec, f))) for f in os.listdir(vec)])

    # 1x1：字号自动放大（相对值的意义）
    a.set_layout(1, 1, confirm=False)
    app.processEvents()
    win.select_columns({"alt"})
    app.processEvents()
    win.grab().save("shot_v16_1x1.png")
    print("1x1 截图 ok  基准字号:", a.subplots[0].canvas._base_font_pt())

    # ‹› 箭头 + 两个绘图区
    win.add_area("对比区")
    app.processEvents()
    a.btn_next_area.click()
    app.processEvents()
    print("箭头切换后当前区:", win.area().area_name)
finally:
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(vec, ignore_errors=True)
