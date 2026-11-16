# -*- coding: utf-8 -*-
"""v22 截图：预设样式窗 / 文件菜单 / 3D（网格+刻度+轴旁轴名+右键）/ 底栏拖拽与导出。"""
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
win.resize(1500, 920)
win.show()
app.processEvents()

root = tempfile.mkdtemp(prefix="cv22shot_")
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

    # 1) 曲线样式（预设色板 + 预设线型）
    dlg = cv.CurveStyleDialog("AirSpeed", "#d93b3b", "solid")
    dlg.show()
    app.processEvents()
    dlg.grab().save("shot_v22_style_dialog.png")
    dlg.close()

    # 2) 文件菜单
    btn = next(b for b in win.findChildren(cv.QToolButton)
               if b.text() == "文件" and b.menu() is not None)
    menu = btn.menu()
    menu.popup(btn.mapToGlobal(btn.rect().bottomLeft()))
    app.processEvents()
    menu.grab().save("shot_v22_file_menu.png")
    menu.close()

    # 3) 底栏 + AB（显示导出统计按钮、可拖拽分栏）
    a.set_ab_enabled(True)
    app.processEvents()
    a.set_ab(800.0, 1600.0)
    app.processEvents()
    win.grab().save("shot_v22_bottom.png")
    print("轴块:", [t.textItem.toPlainText() for t in a.subplots[0].canvas._ab_axis_texts])

    # 4) 3D：网格 / 刻度 / 轴旁轴名 / 右键菜单
    sp3 = a.subplots[1]
    a.set_active(sp3)
    ok = sp3._show_3d("SysTime", "Mach")
    app.processEvents()
    v3 = sp3.view3d
    v3._yaw, v3._pitch = -40, 24
    v3._redraw()
    app.processEvents()
    print("3D:", ok, "轴名:", v3._axis_names, "网格:", len(v3._grid_segments()),
          "刻度:", len(v3._tick_labels()))
    win.grab().save("shot_v22_3d.png")
    m3 = sp3._build_menu()
    m3.popup(v3.mapToGlobal(v3.rect().center()))
    app.processEvents()
    m3.grab().save("shot_v22_3d_menu.png")
    m3.close()
finally:
    shutil.rmtree(root, ignore_errors=True)
