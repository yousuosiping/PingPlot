# -*- coding: utf-8 -*-
"""v26：3D 子图改成 MATLAB 观感；子图右键新增"复制到新绘图区（放大观察）"。

出图：
- shot_v26_3d.png         1×1 的 3D（黑框 / 三面浅灰网格 / 水平刻度 / 轴名在盒外）
- shot_v26_3d_2x2.png     2×2 里的 3D（格子变小，刻度自动变稀）
- shot_v26_3d_rotated.png 旋转后的观感（刻度与轴名跟着换边、不叠字）
- shot_v26_menu.png       子图右键菜单（含"复制到新绘图区"）
- shot_v26_copy_area.png  点击后生成的 1×1 放大区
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
cv.pg.setConfigOptions(antialias=True)

root = tempfile.mkdtemp(prefix="cv26shot_")
win = cv.MainWindow()
win.resize(1500, 920)
win.show()
QTest.qWait(200)
try:
    shutil.copy("demo_flight.csv", os.path.join(root, "flight.csv"))
    win.load_paths([os.path.join(root, "flight.csv")])
    app.processEvents()
    win.set_workdir(root)
    app.processEvents()

    a = win.area()
    a.set_active(a.subplots[0])
    app.processEvents()
    win.select_columns({"alt", "airspeed"})
    app.processEvents()

    # 1×1 的 3D
    a.subplots[0]._show_3d("SysTime", "Alt", "Mach")
    QTest.qWait(400)
    win.grab().save("shot_v26_3d.png")
    v = a.subplots[0].view3d
    print("1x1 刻度:", [t[0] for t in v._tick_labels()],
          "轴名:", [t[0] for t in v._axis_labels()])

    # 2×2 里的 3D：格子小了，刻度自动变稀
    a.set_layout(2, 2, confirm=False)
    QTest.qWait(300)
    a.set_active(a.subplots[1])
    win.select_columns({"alt", "airspeed"})
    app.processEvents()
    a.subplots[1]._show_3d("SysTime", "Alt", "Mach")
    QTest.qWait(400)
    win.grab().save("shot_v26_3d_2x2.png")
    v2 = a.subplots[1].view3d
    print("2x2 刻度:", [t[0] for t in v2._tick_labels()])

    # 旋转后的观感
    v2._yaw = 140.0
    v2._pitch = 22.0
    v2._redraw()
    QTest.qWait(150)
    a.subplots[1].grab().save("shot_v26_3d_rotated.png")

    # 子图右键菜单（弹出窗口单独 grab，不会截进主窗口）
    menu = a.subplots[1]._build_menu()
    menu.popup(win.mapToGlobal(win.rect().center()))
    app.processEvents()
    QTest.qWait(100)
    menu.grab().save("shot_v26_menu.png")
    print("菜单项:", [ac.text() for ac in menu.actions()])
    act = next(ac for ac in menu.actions() if "复制到新绘图区" in ac.text())
    act.trigger()
    menu.close()
    QTest.qWait(300)
    win.grab().save("shot_v26_copy_area.png")
    print("新绘图区:", win.areas()[-1].area_name,
          win.areas()[-1].rows, win.areas()[-1].cols,
          "3D:", win.areas()[-1].subplots[0]._in_3d)
finally:
    shutil.rmtree(root, ignore_errors=True)
