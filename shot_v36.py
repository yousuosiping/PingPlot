# -*- coding: utf-8 -*-
"""v36：子图布局的四件事。

- shot_v36_layout.png：自定义每行列数 [2, 1]（上排 2 格、下排 1 格通栏），
  每格右上角有拖拽把手（⠿），可拖到另一格交换位置；
- shot_v36_3d.png：3D 盒子不再锁成立方体，随宽格拉伸成长方体。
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
app.setWindowIcon(cv._app_icon())
cv.pg.setConfigOptions(antialias=True)

root = tempfile.mkdtemp(prefix="cv36shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Roll,Pitch\n")
    for i in range(400):
        f.write(f"{195.4 + i * 0.05:.3f},"
                f"{1000 + i * 0.8 + 120 * cv.math.sin(i / 23):.2f},"
                f"{8 * cv.math.sin(i / 11):.2f},"
                f"{3 + 5 * cv.math.sin(i / 17):.2f}\n")

win = cv.MainWindow()
win.resize(1480, 940)
win.show()
QTest.qWait(250)
try:
    win.load_paths([p])
    app.processEvents()
    win.set_workdir(root)
    a = win.area()
    a.set_row_counts([2, 1])
    QTest.qWait(250)
    g = win._groups[0]
    for sp, name in zip(a.subplots, ("Alt", "Roll", "Pitch")):
        sp.visible = {s.key for s in g.series if s.name == name}
        sp.refresh()
        sp.autoscale()
    a.set_active(a.subplots[0])
    app.processEvents()
    QTest.qWait(300)
    win.grab().save("shot_v36_layout.png")

    # 3D：一个通栏宽格，盒子应拉伸成长方体
    a.set_layout(1, 1, confirm=False)
    app.processEvents()
    sp = a.subplots[0]
    sp.visible = {s.key for s in g.series if s.name == "Alt"}
    sp.refresh()
    sp._show_3d("SysTime", "Alt", "Roll")
    app.processEvents()
    QTest.qWait(400)
    sp.grab().save("shot_v36_3d.png")
    print("3D aspectLocked:", sp.view3d._plot.vb.state.get("aspectLocked"))

    # v41：文件区 + 工作区都折叠时，两行标题应贴左栏顶部
    win.btn_files.setChecked(False)
    win.btn_ws.setChecked(False)
    app.processEvents()
    QTest.qWait(300)
    win.side_panel.grab().save("shot_v41_folded.png")
finally:
    shutil.rmtree(root, ignore_errors=True)
