# -*- coding: utf-8 -*-
"""v17 出图：文件区折叠（左栏空间让给工作区）、F9 左栏整体收起、一键复制。"""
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

root = tempfile.mkdtemp(prefix="cv17shot_")
try:
    for i in (1, 2):
        shutil.copy(os.path.join(HERE, "demo_flight.csv"),
                    os.path.join(root, f"T20260805054937_{i}_CUL32@1_flight.csv"))
    win.load_paths([os.path.join(root, "T20260805054937_1_CUL32@1_flight.csv")])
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

    # 1) 常态：两节都展开
    win.grab().save("shot_v17_both.png")

    # 2) 文件区折叠：只剩标题一行，空间全给工作区
    win.btn_files.setChecked(False)
    app.processEvents()
    win.grab().save("shot_v17_files_folded.png")

    # 3) 工作区折叠：反过来，空间全给文件区
    win.btn_files.setChecked(True)
    win.btn_ws.setChecked(False)
    app.processEvents()
    win.grab().save("shot_v17_ws_folded.png")
    win.btn_ws.setChecked(True)
    app.processEvents()

    # 4) F9：整块左栏收起，看图全屏
    win.act_side.setChecked(False)
    app.processEvents()
    win.grab().save("shot_v17_nopanel.png")
    win.act_side.setChecked(True)
    app.processEvents()

    # 5) 一键复制：验证剪贴板双格式
    win.copy_area_image()
    app.processEvents()
    md = app.clipboard().mimeData()
    print("剪贴板格式:", md.formats())
    img = app.clipboard().image()
    print(f"位图 {img.width()}x{img.height()} dpi={img.dotsPerMeterX() / 39.3701:.0f}")
    if md.hasFormat("image/svg+xml"):
        print("SVG 大小:", len(md.data("image/svg+xml")), "B")
finally:
    shutil.rmtree(root, ignore_errors=True)
