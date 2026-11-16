import os, sys
os.environ["QT_QPA_PLATFORM"] = "windows"
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import curveview as cv
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False
cv.pg.setConfigOptions(antialias=True)

app = QApplication(sys.argv)
win = cv.MainWindow(); win.resize(1450, 880); win.show(); app.processEvents()
win.load_paths([os.path.abspath("demo_flight.csv")]); app.processEvents()
win.select_columns({"alt"}); app.processEvents()
a = win.area(); a.set_layout(2, 2, confirm=False); app.processEvents()
for i, c in enumerate(["alt", "airspeed", "pitch", "nz"]):
    a.set_active(a.subplots[i]); app.processEvents()
    win.select_columns({c}); app.processEvents()
a.set_active(a.subplots[0]); app.processEvents()
win.grab().save("shot_v10_window.png")
print("窗口截图 ok")

# 导出整区，确认四格都有上边框
a.set_export_mode(True)
img = win._render_plot()
a.set_export_mode(False)
img.save("导出验证_2x2.png")
print("导出", img.width(), img.height())

# 左下角放大，看框线与轴线
big = img
c = big.copy(int(28 * 2), big.height() - 130 * 2, 300 * 2, 130 * 2)
from PySide6.QtCore import Qt as Q
c.scaled(c.width() * 2, c.height() * 2, Q.IgnoreAspectRatio, Q.FastTransformation).save("方框贴合_放大.png")
print("crop ok")
