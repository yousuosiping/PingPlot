# -*- coding: utf-8 -*-
"""v31：刻度线三档修正 / 网格线宽自适应 / 图例可拖 / 菜单直点 / 3D 转二维。

出图：
- shot_v31_window.png  左格主次网格+主次刻度，右格无网格无刻度；图例被拖到中间
- shot_v31_header.png  头部：A / A-B 开关（再点关闭）
- shot_v31_menu.png    顶部菜单栏（绘图样式/导出图片 直接点）
"""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"

from PySide6.QtCore import QPoint, QPointF, QEvent, Qt
from PySide6.QtGui import QMouseEvent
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

root = tempfile.mkdtemp(prefix="cv31shot_")
p = os.path.join(root, "flight.csv")
with open(p, "w", encoding="utf-8") as f:
    f.write("SysTime,Alt,Mach\n")
    for i in range(600):
        f.write(f"{195.4 + i * 0.1:.3f},{1000 + i * 12 + 180 * ((i // 40) % 3):.1f},"
                f"{0.3 + 0.4 * i / 600:.4f}\n")

win = cv.MainWindow()
win.resize(1500, 900)
win.show()
QTest.qWait(250)
try:
    win.load_paths([p])
    app.processEvents()
    win.set_workdir(root)
    a = win.area()
    a.set_layout(1, 2, confirm=False)
    QTest.qWait(200)
    g = win._groups[0]
    sp0, sp1 = a.subplots
    for sp in (sp0, sp1):
        sp.visible = {s.key for s in g.series if s.name in ("Alt", "Mach")}
        sp.refresh()
    a.set_active(sp0)
    # 左右对比：主次网格/主次刻度 vs 全关
    sp0.set_style(cv.PlotStyle(grid="both", ticks="both", grid_alpha=0.35))
    sp1.set_style(cv.PlotStyle(grid="none", ticks="none"))
    app.processEvents()
    QTest.qWait(300)

    # 模拟拖动图例（走 canvas 的 viewport 事件过滤）
    leg = sp0.canvas._legend
    vp = sp0.canvas.mapFromScene(leg.mapToScene(leg.boundingRect().center()))

    def mev(t, pos, buttons=Qt.LeftButton):
        return QMouseEvent(t, QPointF(pos), QPointF(pos), Qt.LeftButton, buttons,
                           Qt.NoModifier)

    before = (leg.pos().x(), leg.pos().y())
    sp0.canvas.eventFilter(sp0.canvas.viewport(), mev(QEvent.MouseButtonPress, vp))
    sp0.canvas.eventFilter(sp0.canvas.viewport(),
                           mev(QEvent.MouseMove, vp + QPoint(170, 190)))
    sp0.canvas.eventFilter(sp0.canvas.viewport(),
                           mev(QEvent.MouseButtonRelease, vp + QPoint(170, 190),
                               buttons=Qt.NoButton))
    QTest.qWait(150)
    win.grab().save("shot_v31_window.png")
    print("图例:", before, "->", (leg.pos().x(), leg.pos().y()))

    a.header.grab().save("shot_v31_header.png")

    # 菜单栏特写（2 倍大小）
    mb = win.menuBar()
    img = mb.grab()
    img.save("shot_v31_menu.png")
    print("菜单:", [act.text() for act in mb.actions()])
finally:
    shutil.rmtree(root, ignore_errors=True)
