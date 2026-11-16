# -*- coding: utf-8 -*-
"""v27：组级 X 轴 / 北京时间 / 悬停移动点 / 按数据源筛选 / 可搜索选列。

出图：
- shot_v27_window.png   工作区每组多了「X 轴数据列」；北京时间横轴按 hh:mm:ss 显示
- shot_v27_hover.png    鼠标在主图移动，自定义横轴子图与 3D 子图同时标出移动点
- shot_v27_filter.png   筛选对话框：列是「按钮 + 可搜索滚动列表」，不再用长下拉
- shot_v27_picker.png   选列窗口（关键字过滤 + 固定高度列表）
- shot_v27_single.png   单线 A 模式：底栏整块收起
"""
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "windows"

from PySide6.QtCore import QPointF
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

root = tempfile.mkdtemp(prefix="cv27shot_")
t0 = cv.datetime(2026, 8, 5, 5, 49, 37, tzinfo=cv.BJ_TZ).timestamp()
bj = os.path.join(root, "StatusFrameEx.csv")
oth = os.path.join(root, "Eng_EJ150_Frame.csv")
with open(bj, "w", encoding="utf-8") as f:
    f.write("SysTime,BJTimeInt,Alt,Mach\n")
    for i in range(600):
        f.write(f"{195.4 + i * 0.1:.3f},{int((t0 + i * 0.1) * 1000)},"
                f"{1000 + i * 12:.1f},{0.3 + 0.4 * i / 600 + 0.02 * (i % 7):.4f}\n")
with open(oth, "w", encoding="utf-8") as f:
    f.write("SysTime,Altitude,Pitch\n")
    for i in range(600):
        f.write(f"{195.4 + i * 0.1:.3f},{1000 + i * 12:.1f},"
                f"{-5 + 20 * i / 600:.3f}\n")

win = cv.MainWindow()
win.resize(1760, 980)
win.show()
QTest.qWait(200)
try:
    win.load_paths([bj, oth])
    app.processEvents()
    win.set_workdir(root)
    app.processEvents()
    a = win.area()
    a.set_layout(1, 3, confirm=False)
    QTest.qWait(200)

    g_bj, g_oth = win._groups
    # 第一格：北京时间为横轴
    win._set_group_x(g_bj.uid, "BJTimeInt")
    sp0, sp1, sp2 = a.subplots
    sp0.visible = {s.key for s in g_bj.series if s.name == "Alt"}
    sp0.refresh()
    # 第二格：自定义横轴 Mach；第三格：3D
    sp1.visible = {s.key for s in g_bj.series if s.name == "Alt"}
    sp1.set_x("Mach")
    sp1.refresh()
    sp2.visible = {s.key for s in g_bj.series if s.name == "Alt"}
    sp2.refresh()
    a.set_active(sp2)
    sp2._show_3d("SysTime", "Alt", "Mach")
    QTest.qWait(300)
    a.set_active(sp0)
    app.processEvents()
    QTest.qWait(300)
    win.grab().save("shot_v27_window.png")
    print("北京时刻轴类型:", sp0.canvas._xkind, "轴名:", sp0.canvas._xlabel,
          "刻度:", [str(t) for t in sp0.canvas.getPlotItem().getAxis("bottom")
                    .tickStrings([t0, t0 + 10], 1.0, 10.0)])

    # 鼠标移到第一格：另外两格标出移动点
    can = sp0.canvas
    key = sorted(can._data)[0]
    xh = float(can._data[key][0][20])
    yh = float(can._data[key][1][20])
    can._on_mouse_moved(can._plot.vb.mapViewToScene(QPointF(xh, yh)))
    QTest.qWait(250)
    win.grab().save("shot_v27_hover.png")
    print("移动点：自定义横轴", sp1.canvas._markdot.isVisible(),
          "3D 点数", len(sp2.view3d._hover_pts))

    # 筛选对话框
    fd = cv.FilterDialog(["Alt", "Mach", "BJTimeInt"],
                         [cv.FilterRule("Mach", "gt", 0.5)], win)
    fd.show()
    QTest.qWait(150)
    fd.grab().save("shot_v27_filter.png")
    fd.close()

    # 选列窗口（带关键字）
    pick = cv.FilterRuleDialog(["Alt", "Mach", "Pitch", "BJTimeInt"], "Mach", win)
    pick.edit.setText("ma")
    pick.show()
    QTest.qWait(150)
    pick.grab().save("shot_v27_picker.png")
    print("选列候选:", [pick.listw.item(i).text() for i in range(pick.listw.count())])
    pick.close()

    # 单线 A：底栏收起
    a.set_ab_mode("one")
    app.processEvents()
    QTest.qWait(200)
    win.grab().save("shot_v27_single.png")
    print("单线底栏隐藏:", win.bottom_panel.isHidden(),
          "act:", win.act_bottom.isChecked())
finally:
    shutil.rmtree(root, ignore_errors=True)
