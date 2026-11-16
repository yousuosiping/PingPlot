"""v13 出图：纵轴对齐、学术化配色、点击外部收高亮、现代化界面。"""
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtWidgets import QApplication

import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(cv.QSS)      # 主入口里做的这一步，脚本里也要补上
cv.pg.setConfigOptions(antialias=True)
win = cv.MainWindow()
win.resize(1450, 880)
win.show()
app.processEvents()
win.load_paths([os.path.abspath("demo_flight.csv")])
app.processEvents()
a = win.area()
a.set_layout(2, 2, confirm=False)
app.processEvents()
# 四格纵轴量级差异很大：9530 / 336 / ±9 / 4 —— 正好考验左边距取齐
for i, c in enumerate(["alt", "airspeed", "pitch", "nz"]):
    a.set_active(a.subplots[i])
    app.processEvents()
    win.select_columns({c})
    app.processEvents()
a.set_active(a.subplots[0])
app.processEvents()
a._align_timer.stop()
a.align_left_axes()
app.processEvents()
win.grab().save("shot_v13_window.png")
print("窗口截图 ok")
print("纵轴固定宽度:", [sp.canvas.left_axis().fixedWidth for sp in a.subplots])
print("ViewBox 左边:", [round(sp.canvas._plot.vb.geometry().left(), 1) for sp in a.subplots])

# 点绘图区以外 → 高亮收起（截图里应该看不到蓝框）
from PySide6.QtCore import QEvent, QPointF
from PySide6.QtGui import QMouseEvent


def press(w):
    lp = QPointF(w.width() / 2, w.height() / 2)
    QApplication.sendEvent(w, QMouseEvent(
        QEvent.MouseButtonPress, lp, w.mapToGlobal(lp.toPoint()),
        cv.Qt.LeftButton, cv.Qt.LeftButton, cv.Qt.NoModifier))
    app.processEvents()


press(win.tree.viewport())
win.grab().save("shot_v13_noglow.png")
print("点击工作区后 glow =", a._glow, "高亮格:", [s.property("active") for s in a.subplots])

# 导出图：左边距一致、文字近黑
img = win._render_plot()
img.save("shot_v13_export.png")
print("导出", img.width(), img.height())
