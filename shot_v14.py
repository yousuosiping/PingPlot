# -*- coding: utf-8 -*-
"""v14 出图：路径栏图标按钮、tab 顶部无白线、文件区三类条目。"""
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
app.setStyleSheet(cv.QSS)      # 主入口里做的这一步，脚本里也要补上
cv.pg.setConfigOptions(antialias=True)
win = cv.MainWindow()
win.resize(1450, 880)
win.show()
app.processEvents()

# 造一个像样的工作目录：两个文件夹 + 若干数据文件 + 说明/log/png
root = tempfile.mkdtemp(prefix="cv14shot_")
try:
    os.makedirs(os.path.join(root, "T20260805054937_logs"))
    os.makedirs(os.path.join(root, "sortie2"))
    shutil.copy(os.path.join(HERE, "demo_flight.csv"),
                os.path.join(root, "T20260805054937_8_CUL32@1_flight.csv"))
    shutil.copy(os.path.join(HERE, "demo_flight.csv"),
                os.path.join(root, "T20260805054937_9_CUL32@1_flight.csv"))
    open(os.path.join(root, "README.md"), "w", encoding="utf-8").write("# 说明\n")
    open(os.path.join(root, "run.log"), "w", encoding="utf-8").write("log\n")
    open(os.path.join(root, "qrcode.png"), "wb").write(b"\x89PNG\r\n\x1a\n")

    # 先载入一个（列表里应显示加粗 + 强调色），再切目录
    win.load_paths([os.path.join(root, "T20260805054937_8_CUL32@1_flight.csv")])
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
    win.grab().save("shot_v14_window.png")
    print("窗口截图 ok  workdir =", win._workdir)

    # 左侧面板裁剪：路径栏（含两个图标按钮）+ 文件树
    from PySide6.QtCore import QRect

    def crop(w, name):
        g = w.geometry()
        top = w.mapTo(win, g.topLeft())
        win.grab().copy(QRect(top.x(), top.y(), g.width(), g.height())).save(name)

    # 路径栏：往上找容器（path_edit 所在的整行）
    bar = win.path_edit.parentWidget()
    crop(bar, "shot_v14_pathbar.png")
    crop(win.file_tree, "shot_v14_tree.png")
    print("裁剪 ok：pathbar / tree")
finally:
    shutil.rmtree(root, ignore_errors=True)
