"""v12 出图：活动格 2px 外框、无 A 按钮、图例透明、网格双向、清空本区、+ 扁平。

另外加载两份数据看「图例带文件名」开关的前后差别。
"""
import os
import shutil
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
win.select_columns({"alt"})
app.processEvents()
a = win.area()
a.set_layout(2, 2, confirm=False)
app.processEvents()
for i, c in enumerate(["alt", "airspeed", "pitch", "nz"]):
    a.set_active(a.subplots[i])
    app.processEvents()
    win.select_columns({c})
    app.processEvents()
a.set_active(a.subplots[2])          # 活动格放在左下：外框是否看得清
app.processEvents()
win.grab().save("shot_v12_window.png")
print("窗口截图 ok；活动格 =", a.active.display_name())

# 图例文件名开关：再载入一份同结构数据，两文件画进同一格
shutil.copy("demo_flight.csv", "_t_copy.csv")
win.load_paths([os.path.abspath("_t_copy.csv")])
app.processEvents()
sp = a.active
both = [s.key for g in win._groups for s in g.series if s.name == "Alt"]
sp.visible = set(both)
sp.refresh()
app.processEvents()
win.grab().save("shot_v12_legend_tag.png")
print("图例条目（带文件名）：", [it[1].text for it in sp.canvas._legend.items])

style = cv.replace(sp.pstyle, legend_tag=False)
a.apply_style(style)
app.processEvents()
win.grab().save("shot_v12_legend_notag.png")
print("图例条目（不带文件名）：", [it[1].text for it in sp.canvas._legend.items])

# 清空本区
a.clear_all_curves()
app.processEvents()
print("清空后各格可见条数：", [len(s.visible) for s in a.subplots])
win.grab().save("shot_v12_cleared.png")

os.remove("_t_copy.csv")
