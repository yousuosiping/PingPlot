# -*- coding: utf-8 -*-
"""v25：2 位小数读数 / 拖动游标隐藏悬停 / 3D 新网格 / 复制子图到新绘图区。"""
import os, sys, shutil, tempfile
os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication
import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
app.setStyle("Fusion"); app.setStyleSheet(cv.QSS)
cv.pg.setConfigOptions(antialias=True)
win = cv.MainWindow(); win.resize(1500, 920); win.show(); app.processEvents()
root = tempfile.mkdtemp(prefix="cv25shot_")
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

    # 悬停读数（2 位小数）
    can = a.subplots[0].canvas
    from PySide6.QtCore import QPointF
    can._on_mouse_moved(can._plot.vb.mapViewToScene(QPointF(1200.0, 6000.0)))
    app.processEvents()
    win.grab().save("shot_v25_hover.png")
    print("悬停读数:", [l.textItem.toPlainText() for l in can._hover_labels.values()
                        if l.isVisible()])
    can._hide_cursor()

    # 3D
    sp3 = a.subplots[1]; a.set_active(sp3)
    sp3._show_3d("SysTime", "Alt", "Mach"); app.processEvents()
    win.grab().save("shot_v25_3d.png")

    # 复制到新绘图区
    area2 = win.copy_subplot_to_new_area(sp3)
    app.processEvents()
    win.grab().save("shot_v25_copy_area.png")
    print("新绘图区:", area2.area_name, area2.rows, area2.cols,
          "3D:", area2.subplots[0]._in_3d)
finally:
    shutil.rmtree(root, ignore_errors=True)
