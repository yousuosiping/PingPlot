"""v11 出图：2×2 布局（图例统一、无纵轴变量名）+ 缩放后 Y 自适应 + 空图无提示。"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication
import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

app = QApplication(sys.argv)
cv.pg.setConfigOptions(antialias=True)
win = cv.MainWindow(); win.resize(1450, 880); win.show(); app.processEvents()
win.load_paths([os.path.abspath("demo_flight.csv")]); app.processEvents()
win.select_columns({"alt"}); app.processEvents()
a = win.area(); a.set_layout(2, 2, confirm=False); app.processEvents()
for i, c in enumerate(["alt", "airspeed", "pitch", "nz"]):
    a.set_active(a.subplots[i]); app.processEvents()
    win.select_columns({c}); app.processEvents()
a.set_active(a.subplots[0]); app.processEvents()
win.grab().save("shot_v11_window.png")
print("窗口截图 ok")

# 左键框选子图 1（alt）：看 Y 是否跟着收
sp = a.subplots[0]
c = sp.canvas
vp = c.viewport()
W, H = vp.width(), vp.height()

def mouse(t, pos, btn, buttons):
    p = QPointF(pos)
    ev = QMouseEvent(t, p, QPointF(vp.mapToGlobal(pos)), btn, buttons, Qt.NoModifier)
    QApplication.sendEvent(vp, ev)
    app.processEvents()

before = c.getPlotItem().vb.viewRange()
mouse(QEvent.MouseButtonPress, QPoint(int(W * 0.45), int(H * 0.3)), Qt.LeftButton, Qt.LeftButton)
mouse(QEvent.MouseMove, QPoint(int(W * 0.6), int(H * 0.5)), Qt.NoButton, Qt.LeftButton)
mouse(QEvent.MouseMove, QPoint(int(W * 0.75), int(H * 0.7)), Qt.NoButton, Qt.LeftButton)
# 松手前截图：能看到橡皮筋选框
win.grab().save("shot_v11_rubber.png")
mouse(QEvent.MouseButtonRelease, QPoint(int(W * 0.75), int(H * 0.7)), Qt.LeftButton, Qt.NoButton)
time.sleep(0.2); app.processEvents()
after = c.getPlotItem().vb.viewRange()
print("框选前", [[round(v, 1) for v in r] for r in before])
print("框选后", [[round(v, 1) for v in r] for r in after])
win.grab().save("shot_v11_zoomed.png")

# 没有数据时的空图：不该再有"双击载入 CSV"
win2 = cv.MainWindow(); win2.resize(1000, 620); win2.show(); app.processEvents()
win2.grab().save("shot_v11_empty.png")
print("空图截图 ok")
