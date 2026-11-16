# -*- coding: utf-8 -*-
"""v18 截图：曲线样式 / 筛选 / AB 分析（竖线+读数+底栏统计）/ 频谱 / 视图菜单。"""
import os
import sys
import shutil
import tempfile

import numpy as np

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

root = tempfile.mkdtemp(prefix="cv18shot_")
try:
    shutil.copy("demo_flight.csv", os.path.join(root, "flight.csv"))
    win.load_paths([os.path.join(root, "flight.csv")])
    app.processEvents()
    win.set_workdir(root)
    app.processEvents()

    a = win.area()
    sp = a.subplots[0]
    win.select_columns({"alt", "airspeed", "pitch", "roll"})
    app.processEvents()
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

    # 1) 自定义曲线颜色 + 线型（AirSpeed 改虚线、深青色）
    g = win._groups[0]
    s_asp = next(s for s in g.series if s.name == "AirSpeed")
    s_asp.color, s_asp.lstyle = "#0f9b9b", "dash"
    s_roll = next(s for s in g.series if s.name == "Roll")
    s_roll.lstyle = "dot"
    for sub in a.subplots:
        sub.refresh()
    win._rebuild_tree()
    app.processEvents()

    # 2) 数据筛选：Mach 在 [0.30, 0.45]（全区生效，只留首尾低速段）
    a.apply_filter_rules([cv.FilterRule("Mach", "between", 0.30, 0.45)])
    app.processEvents()
    win.grab().save("shot_v18_filtered.png")

    # 3) AB 分析：先清筛选（低速段在 800~1600 s 之间没有点），再开分析
    a.apply_filter_rules([])
    app.processEvents()
    a.set_ab_enabled(True)
    app.processEvents()
    a.set_ab(800.0, 1600.0)
    app.processEvents()
    print("AB:", a.subplots[0].canvas.ab_values(),
          "表格行数:", win.ab_table.rowCount())
    win.grab().save("shot_v18_ab.png")

    # 4) 频谱：另造一份 200 Hz 振动数据（3 Hz + 7 Hz），谱峰一目了然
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
    print("频谱区:", spec.area_name, "曲线:",
          spec.subplots[0].canvas.visible_keys())
    win.grab().save("shot_v18_spectrum.png")

    # 5) 对话框截图：筛选 / 曲线样式
    fd = cv.FilterDialog(a.filter_columns(), a.filter_rules)
    fd.resize(620, 380)
    fd.show()
    app.processEvents()
    fd.grab().save("shot_v18_filter_dialog.png")
    fd.close()

    cs = cv.CurveStyleDialog("AirSpeed", "#0f9b9b", "dash")
    cs.show()
    app.processEvents()
    cs.grab().save("shot_v18_curve_style.png")
    cs.close()

    # 6) 视图菜单（弹出来截一张）
    btn = next(b for b in win.findChildren(cv.QToolButton)
               if b.text() == "视图" and b.menu() is not None)
    menu = btn.menu()
    menu.popup(btn.mapToGlobal(btn.rect().bottomLeft()))
    app.processEvents()
    menu.grab().save("shot_v18_view_menu.png")
    menu.close()
finally:
    shutil.rmtree(root, ignore_errors=True)
