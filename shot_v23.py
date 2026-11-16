# -*- coding: utf-8 -*-
"""v23 截图：单线游标模式 / 3D XYZ + AB 两点 / 频谱纵轴 / 3D 三列对话框。"""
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

root = tempfile.mkdtemp(prefix="cv23shot_")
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

    # 1) 单线 A 模式
    a.set_ab_mode("one")
    app.processEvents()
    a.set_ab(900.0, 1600.0)
    app.processEvents()
    win.grab().save("shot_v23_ab_one.png")
    print("单线轴块:", [t.textItem.toPlainText() for t in a.subplots[0].canvas._ab_axis_texts])
    print("单线表首行:", [win.ab_table.item(0, i).text() for i in range(win.ab_table.columnCount())])

    # 2) 3D：三列 + A/B 两点
    a.set_ab_mode("two")
    app.processEvents()
    sp3 = a.subplots[1]
    a.set_active(sp3)
    ok = sp3._show_3d("SysTime", "Alt", "Mach")
    a._sync_ab_all()
    app.processEvents()
    v3 = sp3.view3d
    v3._yaw, v3._pitch = -42, 22
    v3._redraw()
    app.processEvents()
    print("3D:", ok, v3._axis_names, "AB点:", len(v3._ab_pts[0]), len(v3._ab_pts[1]))
    win.grab().save("shot_v23_3d.png")

    # 3) 3D 对话框 + 3D 右键菜单
    dlg = cv.Plot3DDialog(a.subplots[1]._3d_columns(),
                          ("SysTime", "Alt", "Mach"))
    dlg.show()
    app.processEvents()
    dlg.grab().save("shot_v23_3d_dialog.png")
    dlg.close()
    m3 = sp3._build_menu()
    m3.popup(v3.mapToGlobal(v3.rect().center()))
    app.processEvents()
    m3.grab().save("shot_v23_3d_menu.png")
    m3.close()

    # 4) 频谱：纵轴标题与刻度不重叠
    a.set_active(a.subplots[0])
    app.processEvents()
    a.make_spectrum()
    app.processEvents()
    spec = win.areas()[-1]
    spec.set_active(spec.subplots[0])
    app.processEvents()
    win.grab().save("shot_v23_spectrum.png")
    axis = spec.subplots[0].canvas.left_axis()
    print("频谱轴宽:", axis.width(), "need:", spec.subplots[0].canvas.left_axis_need())
finally:
    shutil.rmtree(root, ignore_errors=True)
