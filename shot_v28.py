# -*- coding: utf-8 -*-
"""v28：北京时间轴上的 AB 游标修复 + 绘图区头部收窄（图标按钮 / 三档游标 / 窄数字框）。

出图：
- shot_v28_header.png  头部工具条：筛选/频谱/复制/清空/缩放都成了图标，游标三档并排
- shot_v28_bj_ab.png   北京时间横轴上的 A-B 竖线与区间统计（修复后）
- shot_v28_single.png  北京时间横轴上的单线 A（同样正常）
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

root = tempfile.mkdtemp(prefix="cv28shot_")
# 真实遥测里 BJTimeInt 是"时分秒+毫秒"的打包十进制：54937000 = 5:49:37.000。
# 它不是线性毫秒数（进位是十进制的），要用 datetime 算每一行的值。
_base = cv.datetime(2026, 8, 5, 5, 49, 37)


def packed_tod(i):
    dt = _base + cv.timedelta(milliseconds=i * 100)
    return int(dt.strftime("%H%M%S") + f"{dt.microsecond // 1000:03d}")
bj = os.path.join(root, "StatusFrameEx.csv")
with open(bj, "w", encoding="utf-8") as f:
    f.write("SysTime,BJTimeInt,Alt,Mach\n")
    for i in range(600):
        f.write(f"{195.4 + i * 0.1:.3f},{packed_tod(i)},"
                f"{1000 + i * 12 + 180 * ((i // 40) % 3):.1f},"
                f"{0.3 + 0.4 * i / 600:.4f}\n")

win = cv.MainWindow()
win.resize(1500, 920)
win.show()
QTest.qWait(200)
try:
    win.load_paths([bj])
    app.processEvents()
    win.set_workdir(root)
    a = win.area()
    sp = a.subplots[0]
    sp.visible = {s.key for g in win._groups for s in g.series if s.name == "Alt"}
    sp.refresh()
    a.set_active(sp)
    app.processEvents()
    QTest.qWait(300)

    # 先开 AB，再切到北京时间轴：这时 A/B 必须跟着新轴重设（原来会停在秒级）
    a.set_ab_mode("two")
    app.processEvents()
    win._set_group_x(win._groups[0].uid, "BJTimeInt")
    app.processEvents()
    QTest.qWait(300)
    win.grab().save("shot_v28_bj_ab.png")
    print("AB:", round(a.ab_a), round(a.ab_b),
          "axis:", sp.canvas._xkind, sp.canvas._xlabel,
          "line:", sp.canvas._ab_a.isVisible())

    # 头部工具条特写（2 倍像素，方便看图标）
    hdr = a.header
    img = hdr.grab()
    img.save("shot_v28_header.png")
    print("header 宽:", hdr.width(), "按钮:",
          [b.text() for b in hdr.findChildren(cv.QPushButton)])

    a.set_ab_mode("one")
    app.processEvents()
    QTest.qWait(200)
    win.grab().save("shot_v28_single.png")
finally:
    shutil.rmtree(root, ignore_errors=True)
