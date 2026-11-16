# -*- coding: utf-8 -*-
"""v24：3D 版式对比 / 悬停读数 / 单线 A 的 3D 点 / 时间一致性。"""
import os, sys, shutil, tempfile
os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint
import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
app.setStyle("Fusion"); app.setStyleSheet(cv.QSS)
cv.pg.setConfigOptions(antialias=True)
win = cv.MainWindow(); win.resize(1500, 920); win.show(); app.processEvents()
root = tempfile.mkdtemp(prefix="cv24shot_")
try:
    shutil.copy("demo_flight.csv", os.path.join(root, "flight.csv"))
    win.load_paths([os.path.join(root, "flight.csv")]); app.processEvents()
    win.set_workdir(root); app.processEvents()
    a = win.area(); a.set_layout(2, 2, confirm=False); app.processEvents()
    for i, cols in enumerate(({"alt", "airspeed"}, {"pitch", "roll"},
                              {"mach", "nz"}, {"intmp", "extmp"})):
        a.set_active(a.subplots[i]); app.processEvents()
        win.select_columns(cols); app.processEvents()
    a.set_active(a.subplots[0]); app.processEvents()

    # 1) 3D 版式（X=SysTime, Y=Alt, Z=Mach）
    sp = a.subplots[1]; a.set_active(sp)
    sp._show_3d("SysTime", "Alt", "Mach"); app.processEvents()
    win.grab().save("shot_v24_3d.png")
    print("tick labels:", len(sp.view3d._tick_labels()))

    # 2) 单线 A：2D + 3D 都只标 A
    a.set_ab_mode("one"); app.processEvents()
    a.set_ab(900.0, 1600.0); app.processEvents()
    a._sync_ab_all(); app.processEvents()
    print("单线 3D 点:", len(sp.view3d._ab_pts[0]), len(sp.view3d._ab_pts[1]))
    win.grab().save("shot_v24_ab_one_3d.png")

    # 3) 悬停读数（把鼠标放到左上子图曲线附近）
    a.set_ab_mode("off"); app.processEvents()
    can = a.subplots[0].canvas
    can.resize(700, 380); app.processEvents()
    from PySide6.QtCore import QPointF
    pt = can._plot.vb.mapViewToScene(QPointF(1200.0, 6000.0))
    can._on_mouse_moved(pt)
    app.processEvents()
    print("悬停标签:", len([l for l in can._hover_labels.values() if l.isVisible()]))
    win.grab().save("shot_v24_hover.png")
    can._hide_cursor(); app.processEvents()
    print("移出后可见:", len([l for l in can._hover_labels.values() if l.isVisible()]))
finally:
    shutil.rmtree(root, ignore_errors=True)
