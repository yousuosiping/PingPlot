# -*- coding: utf-8 -*-
"""v20 截图：MATLAB 式 AB 读数 / 3 倍线宽 / 图例不带数据名 / 逐曲线真值 / 主频列。"""
import os
import sys
import shutil
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication

import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(cv.QSS)
cv.pg.setConfigOptions(antialias=True)

win = cv.MainWindow()
win.resize(1500, 900)
win.show()
app.processEvents()

root = tempfile.mkdtemp(prefix="cv20shot_")
try:
    shutil.copy("demo_flight.csv", os.path.join(root, "flight.csv"))
    win.load_paths([os.path.join(root, "flight.csv")])
    app.processEvents()
    win.set_workdir(root)
    app.processEvents()

    a = win.area()
    a.set_layout(2, 2, confirm=False)
    app.processEvents()
    for i, cols in enumerate(({"alt", "airspeed"}, {"pitch", "roll"},
                              {"mach", "nz"}, {"intmp", "extmp"})):
        a.set_active(a.subplots[i])
        app.processEvents()
        win.select_columns(cols)
        app.processEvents()
    a.set_active(a.subplots[0])
    app.processEvents()

    # 1) AB：实线 + 交点圆点 + 带框读数 + 轴下深色时间块
    a.set_ab_enabled(True)
    app.processEvents()
    a.set_ab(800.0, 1600.0)
    app.processEvents()
    can = a.subplots[0].canvas
    print("竖线样式:", can._ab_a.pen.style(), "交点数:", len(can._ab_dots.data),
          "文字数:", len(can._ab_texts))
    print("线宽:", round(can.eff_line_width(), 2), "基准:", round(can._base_lw(), 2))
    print("图例:", [it[1].text for it in can._legend.items])
    win.grab().save("shot_v20_ab.png")

    # 2) 逐曲线真值对话框
    cols = a.filter_columns()
    modes = {}
    for key, label in a.ab_curve_list()[:2]:
        modes[key] = ("col", "Alt") if "Alt" in label else ("const", 0.0)
    dlg = cv.TruthDialog(a.ab_curve_list(), cols, modes)
    dlg.resize(660, 460)
    dlg.show()
    app.processEvents()
    dlg.grab().save("shot_v20_truth_dialog.png")
    dlg.close()

    # 3) 带真值的统计表（RMSE + 主频）
    a.truth_modes = modes
    a._ab_update()
    win._sync_truth_ui(a)
    app.processEvents()
    win.grab().save("shot_v20_ab_truth.png")
    heads = [win.ab_table.horizontalHeaderItem(i).text()
             for i in range(win.ab_table.columnCount())]
    print("表头:", heads)
    print("首行:", [win.ab_table.item(0, i).text() if win.ab_table.item(0, i) else "?"
                    for i in range(win.ab_table.columnCount())])
finally:
    shutil.rmtree(root, ignore_errors=True)
