# -*- coding: utf-8 -*-
"""v30：菜单栏置顶 / 图例可拖半透明白底 / 主次网格与刻度 / 线宽 100% / A-A-B 开关。

出图：
- shot_v30_window.png   窗口：菜单栏在最顶、图例半透明白底、主次网格
- shot_v30_header.png   绘图区头部：A / A-B 两个开关 + 图标按钮
- shot_v30_style.png    绘图样式：网格/刻度各三档、线宽 100%
- shot_v30_3d.png       3D 轴选择的"按钮 + 搜索列表"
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

root = tempfile.mkdtemp(prefix="cv30shot_")
base = cv.datetime(2026, 8, 5, 5, 49, 37)
bj = os.path.join(root, "StatusFrameEx.csv")


def packed_tod(i):
    dt = base + cv.timedelta(milliseconds=i * 100)
    return int(dt.strftime("%H%M%S") + f"{dt.microsecond // 1000:03d}")


with open(bj, "w", encoding="utf-8") as f:
    f.write("SysTime,BJTimeInt,Alt,Mach\n")
    for i in range(600):
        f.write(f"{195.4 + i * 0.1:.3f},{packed_tod(i)},"
                f"{1000 + i * 12 + 180 * ((i // 40) % 3):.1f},"
                f"{0.3 + 0.4 * i / 600:.4f}\n")

win = cv.MainWindow()
win.resize(1620, 940)
win.show()
QTest.qWait(250)
try:
    win.load_paths([bj])
    app.processEvents()
    win.set_workdir(root)
    a = win.area()
    a.set_layout(1, 2, confirm=False)
    QTest.qWait(200)
    g = win._groups[0]
    win._set_group_x(g.uid, "BJTimeInt")
    sp0, sp1 = a.subplots
    for sp in (sp0, sp1):
        sp.visible = {s.key for s in g.series if s.name == "Alt"}
        sp.refresh()
    a.set_active(sp0)
    a.set_ab_mode("two")
    app.processEvents()
    QTest.qWait(300)

    # 主次网格 + 主次刻度（样式对话框默认没有，图例挪到图中间）
    a.apply_style(cv.PlotStyle(grid="both", ticks="both", grid_alpha=0.35))
    app.processEvents()
    QTest.qWait(200)
    leg = sp0.canvas._legend
    leg.setPos(140, 120)
    app.processEvents()
    QTest.qWait(200)
    win.grab().save("shot_v30_window.png")
    print("图例可拖动:", bool(leg.flags() & cv.QGraphicsItem.ItemIsMovable),
          "底栏:", not win.bottom_panel.isHidden(), "A-B:", a.ab_mode)

    a.header.grab().save("shot_v30_header.png")

    sd = cv.StyleDialog(cv.PlotStyle(grid="both", ticks="both"))
    sd.show()
    QTest.qWait(150)
    sd.grab().save("shot_v30_style.png")
    sd.close()

    d3 = cv.Plot3DDialog(["SysTime", "Alt", "Mach"], ("SysTime", "Alt", "Mach"), win)
    d3.show()
    QTest.qWait(150)
    d3.grab().save("shot_v30_3d.png")
    d3.close()
finally:
    shutil.rmtree(root, ignore_errors=True)
