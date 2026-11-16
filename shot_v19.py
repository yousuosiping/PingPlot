# -*- coding: utf-8 -*-
"""v19 截图：AB 读数贴点 / 时间贴轴 / 非时间轴用点 / 真值下拉 / 频谱幅值 / 筛选勾选框。"""
import os
import sys
import shutil
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication

import numpy as np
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

root = tempfile.mkdtemp(prefix="cv19shot_")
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

    # 1) AB 分析：读数贴点、时间贴轴、底栏 14 列 + 真值下拉
    a.set_ab_enabled(True)
    app.processEvents()
    a.set_ab(800.0, 1600.0)
    app.processEvents()
    win.grab().save("shot_v19_ab.png")
    print("表格列数:", win.ab_table.columnCount(),
          "表头:", [win.ab_table.horizontalHeaderItem(i).text()
                    for i in range(win.ab_table.columnCount())])
    print("表格行数:", win.ab_table.rowCount())

    # 2) 真值：选 Alt 列，看 RMSE 一列出现数值
    idx = next(i for i in range(win.truth_combo.count())
               if win.truth_combo.itemData(i) == ("col", "Alt"))
    win.truth_combo.setCurrentIndex(idx)
    win._on_truth_changed(idx)
    app.processEvents()
    win.grab().save("shot_v19_ab_truth.png")
    print("RMSE 单元格:", win.ab_table.item(0, 12).text() if win.ab_table.item(0, 12) else "?")

    # 3) 非时间横轴：第 4 格换成 Roll，A/B 变成轴上的点
    a.subplots[3].set_x("Roll")
    app.processEvents()
    can3 = a.subplots[3].canvas
    print("Roll 格：竖线可见", can3._ab_a.isVisible(), "点可见", can3._ab_marks.isVisible())
    win.grab().save("shot_v19_ab_nontime.png")
    a.subplots[3].set_x(cv.X_AUTO)
    a.set_ab_enabled(False)
    app.processEvents()

    # 4) 频谱：幅值纵轴 + 频率 (Hz)
    vib = os.path.join(root, "vibration.csv")
    with open(vib, "w", encoding="utf-8") as f:
        f.write("t,VibA,VibB\n")
        for i in range(4001):
            t = i / 200.0
            f.write(f"{t:.4f},{np.sin(2*np.pi*3*t) + 0.5*np.sin(2*np.pi*7*t):.5f},"
                    f"{1.8*np.sin(2*np.pi*3*t - 0.6):.5f}\n")
    win.load_paths([vib])
    app.processEvents()
    a_v = win.add_area("振动")
    a_v.set_groups(win._groups)
    spv = a_v.subplots[0]
    spv.visible = {s.key for g in win._groups if g.short == "vibration"
                   for s in g.series if s.name in ("VibA", "VibB")}
    spv.refresh()
    spv.autoscale()
    app.processEvents()
    a_v.make_spectrum()
    app.processEvents()
    spec = win.areas()[-1]
    print("频谱:", spec.area_name, "频谱按钮可用:", spec.btn_spec.isEnabled())
    win.grab().save("shot_v19_spectrum.png")

    # 5) 筛选对话框：勾选框 + 3 位小数（先切回飞行数据那个绘图区）
    win.tabs.setCurrentIndex(0)
    app.processEvents()
    fd = cv.FilterDialog(win.area().filter_columns(),
                         [cv.FilterRule("Mach", "between", 0.3, 0.45),
                          cv.FilterRule("Alt", "gt", 3000.0)])
    fd.resize(620, 380)
    fd.show()
    app.processEvents()
    fd.grab().save("shot_v19_filter_dialog.png")
    fd.close()
finally:
    shutil.rmtree(root, ignore_errors=True)
