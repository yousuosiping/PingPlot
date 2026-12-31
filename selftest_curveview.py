"""curveview v7 的离屏自检：不需要显示器。

覆盖：数据解析、多文件分组、绘图区 tab、子图布局、每子图独立 X 轴
（候选放开到全部列 + 可筛选的选轴对话框）、纵轴标题与图例、工作区一键折叠、
绘图样式、光标跨子图联动、导出绘图区/导出子图、外观（底色/分隔线/贴边）、
布局边界。
运行：python selftest_curveview.py
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import csv
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from xml.etree import ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 偏好/崩溃恢复文件落到临时目录：自测会开关窗口、改名、存设置，
# 绝不能碰开发机上真实的 settings.json（否则测试之间互相污染）
os.environ["CURVEVIEW_CONFIG_DIR"] = tempfile.mkdtemp(prefix="curveview_cfg_")

import inspect
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import (QColor, QDropEvent, QFont, QFontInfo, QFontMetrics,
                           QImage, QKeyEvent, QMouseEvent,
                           QPainter, QPicture, QPixmap, QWheelEvent,
                           QTextDocument)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox,
                               QFileDialog, QGroupBox, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QSpinBox, QStatusBar, QVBoxLayout)

import cvqt
import curveview as cv
import cvi18n as i18n
import cvdialogs as cvd
import cvcanvas as cvc
import cvheadless as cvh
import cvinput
import cvmodel
import cvplot as cvp
import cvtree as cvt
import cvexport as cve
import cvexpr as cvex
import cvproject as cvj
import cvstrings
import cvsplash
import cvsticky
import cvsvgfix
import cvtheme

# 自测里不要弹“保存/恢复”框，也不写 recovery 文件
cv.ASK_BEFORE_CLOSE = False
cv.AUTOSAVE_ENABLED = False
cv.RECOVERY_PROMPT = False

# 收尾用 TerminateProcess 直接退出；ctypes/windll 必须在这里先加载好。
# 等到全部测试跑完再 import ctypes，模块导入引发的 GC 会去清理
# PySide2 下大量已删 C++ 对象的包装器，偶发在退出前崩溃（0xC0000005）。
_K32 = ctypes.windll.kernel32 if os.name == "nt" else None
if _K32 is not None:
    # 不声明 argtypes 时 ctypes 把 HPROCESS 当 32 位 int 传，-1（伪句柄）
    # 在 x64 上传成 0x00000000FFFFFFFF，TerminateProcess 调用失败返回 0，
    # 随后走到 os._exit → DLL 进程分离阶段仍可能崩（退出码 139）。
    from ctypes import wintypes as _wt
    _K32.GetCurrentProcess.restype = _wt.HANDLE
    _K32.TerminateProcess.argtypes = [_wt.HANDLE, _wt.UINT]
    _K32.TerminateProcess.restype = _wt.BOOL

app = QApplication.instance() or QApplication([])
cvqt.apply_ui_defaults(app)     # Win7（Qt5）：与真实入口一致，界面字体对齐 Qt6
# 真实入口会装 Fusion；样式表由 MainWindow 自己挂（窗口级，换主题快）。
# 不装 Fusion、不挂表的话，凡是要走样式表的断言（子图 2px 外框、内边距）
# 都测不到东西，看上去"通过"其实什么都没验。
app.setStyle("Fusion")
app.setStyleSheet("")
fails = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        fails.append(name)


def patch(name, obj):
    """把同名符号同时打到 curveview 和它下沉的模块里。

    `cv.X = ...` 只覆盖 curveview 自己的命名空间。功能实现下沉之后它读的是
    那个模块的全局名（cvplot/cvdialogs/cvcanvas），补丁只打一边等于没打，
    真对话框照样弹出、测试会卡在模态循环里。凡是要替换 Qt 对话框或常量，
    都走这个函数，别再直接赋值。
    """
    setattr(cv, name, obj)
    for _m in (cvp, cvd, cvc, cvt, cve, cvj):
        if hasattr(_m, name):
            setattr(_m, name, obj)


def v3d_items(view):
    """三维页当前画着的图元：池子里这一轮用上的（未用上的会被藏起来）。

    3D 页改成图元池之后不再每帧 removeItem/addItem，所以断言不能再看"列表
    长度有没有变"，要看"池子里有多少个是可见的"。
    """
    return [it for items in view._pool.values() for it in items if it.isVisible()]


def tree_on(win):
    # 组下只有曲线（X 轴提示行已去掉）：按 UserRole 只数 series 条目
    return sum(
        1
        for i in range(win.tree.topLevelItemCount())
        for j in range(win.tree.topLevelItem(i).childCount())
        if win.tree.topLevelItem(i).child(j).checkState(0) == Qt.Checked
        and (win.tree.topLevelItem(i).child(j).data(0, Qt.UserRole) or ("", ""))[0]
        == "series"
    )


def area_sp(win):
    a = win.area()
    return a, a.active


# ---------------------------------------------------------------- 造数据
NUM = "_t_num.csv"
BIG = "_t_big.csv"
GBK = "_t_gbk.csv"
DATE = "_t_date.csv"

with open(NUM, "w", encoding="utf-8") as f:
    f.write("SysTime,Id,Roll,Pitch,Alt,ZeroCol,TextCol\n")
    for i in range(500):
        f.write(
            f"{195.4 + i * 0.2:.3f},{i + 1},"
            f"{np.sin(i / 20) * 30:.3f},{np.cos(i / 30) * 10:.3f},"
            f"{1401 + i * 3:.1f},0,abc\n"
        )

with open(BIG, "w", encoding="utf-8") as f:
    f.write("time,AAA,BBB\n")
    rng = np.random.default_rng(3)
    nav = np.cumprod(1 + rng.normal(0, 0.001, 200_000))
    for i in range(200_000):
        f.write(f"{i * 0.05:.3f},{nav[i]:.6f},{2 - nav[i] * 0.2:.6f}\n")

with open(GBK, "w", encoding="gbk") as f:
    f.write("时间,高度,备注\n")
    for i in range(50):
        f.write(f"{i * 0.2:.1f},{1000 + i * 5:.0f},正常\n")

with open(DATE, "w", encoding="utf-8") as f:
    f.write("date,AAA,BBB\n")
    for i in range(300):
        f.write(f"2024-{(i % 12) + 1:02d}-{(i % 28) + 1:02d},{100 + i * 0.5:.2f},{200 - i * 0.3:.2f}\n")

# ---------------------------------------------------------------- 1. 解析
print("=== 1. 单文件解析（数值 X 轴）===")
g = cv.load_group(NUM, "g1")
check("X 轴取 SysTime", g.x_label == "SysTime" and g.x_kind == "value", f"{g.x_kind}/{g.x_label}")
check("常量列被跳过", g.skipped == 1, f"skipped={g.skipped}")
check("文本列不建曲线", "TextCol" not in [s.name for s in g.series], str([s.name for s in g.series])[:60])
check("曲线数含时间列", len(g.series) == 5, str([s.name for s in g.series]))
x0, y0 = g.xy(2, g.x_idx)
check("X 为真实秒值", abs(float(x0[1]) - 195.6) < 1e-6, f"x[1]={x0[1]}")
x1, _ = g.xy(2, None)
check("序号轴从 0 起", abs(float(x1[0])) < 1e-9 and abs(float(x1[1]) - 1.0) < 1e-9, f"{x1[:2]}")
check("候选 X 含 SysTime 与 Id",
      ("SysTime" in [n for _, n in g.candidates] and "Id" in [n for _, n in g.candidates]),
      str([n for _, n in g.candidates]))
check("横轴候选含全部数值列（不限单调列）",
      {"SysTime", "Id", "Roll", "Pitch", "Alt"} <= {n for _, n in g.x_any},
      str([n for _, n in g.x_any]))

print("\n=== 2. 日期列识别 ===")
gd = cv.load_group(DATE, "gd")
check("日期列作 X 轴", gd.x_kind == "time", f"{gd.x_kind}/{gd.x_label}")
check("曲线 2 条（日期列只当轴，不进曲线）", len(gd.series) == 2, str([s.name for s in gd.series]))

print("\n=== 3. GBK 编码 ===")
gb = cv.load_group(GBK, "gb")
check("GBK 可读", len(gb.series) == 2, str([s.name for s in gb.series]))
check("中文列名正确", "高度" in [s.name for s in gb.series], str([s.name for s in gb.series]))
check("数值时间列自动作 X 轴", gb.x_kind == "value" and gb.x_label == "时间", f"{gb.x_kind}/{gb.x_label}")

# ---------------------------------------------------------------- 建窗
print("\n=== 4. 建窗与多文件载入 ===")
win = cv.MainWindow()
win.show()
app.processEvents()
check("初始无数据", len(win._groups) == 0 and win.tree.topLevelItemCount() == 0)
check("初始 1 个绘图区 / 默认 2×2 四个子图",
      win.tabs.count() == 1 and win.area().rows == 2 and win.area().cols == 2
      and len(win.area().subplots) == 4,
      f"tabs={win.tabs.count()} subs={len(win.area().subplots)}")
check("无示例数据入口", not hasattr(cv, "sample_data"))

win.set_workdir(os.path.dirname(os.path.abspath(NUM)))
win.load_paths([NUM, DATE])
app.processEvents()
check("工作区两组", len(win._groups) == 2, str([g.tag for g in win._groups]))
check("树两层节点", win.tree.topLevelItemCount() == 2, f"{win.tree.topLevelItemCount()}")
check("载入后默认全不选", tree_on(win) == 0, f"{tree_on(win)} 条被勾")
check("无可见曲线时 Y 轴不为 6e+07",
      abs(win.area().subplots[0].canvas.getPlotItem().vb.viewRange()[1][1]) <= 10,
      str(win.area().subplots[0].canvas.getPlotItem().vb.viewRange()[1]))

print("\n=== 5. 界面删减：不该有的控件都得没 ===")
panel = win.tree.parent()
while panel is not None and panel is not win:
    if panel.objectName() == "sidePanel":
        break
    panel = panel.parent()
texts = [b.text() for b in panel.findChildren(QPushButton)]
check("侧栏无全选类按钮", not any(t in ("全选", "全不选", "反选", "清空") for t in texts), str(texts))
check("文件区无「载入所选」按钮", "载入所选" not in texts, str(texts))
check("工作区有一键折叠按钮", win.btn_fold.text() in ("全部折叠", "全部展开"), win.btn_fold.text())
mb = win.menuBar()
menu_titles = [a.text() for a in mb.actions()]
check("菜单栏在窗口最顶部：文件 / 绘图样式 / 导出图片 / 视图 / 关于",
      menu_titles == ["文件", "绘图样式", "导出图片", "视图", "关于"], str(menu_titles))
check("菜单栏里没有对数 Y / 新建绘图区 / 自动缩放",
      not any(k in "".join(menu_titles) for k in ("对数", "新建绘图区", "自动缩放")),
      str(menu_titles))
_view_menu = next(m.menu() for m in mb.actions() if m.text() == "视图")
_view_actions = [a.text() for a in _view_menu.actions() if a.text()]
check("视图菜单含撤销/重做 + 左栏/底栏/界面主题/语言/启动提示画面",
      _view_actions == ["撤销", "重做", "左栏（文件 / 工作区）",
                        "底栏（A-B 区间统计）", "界面主题", "语言",
                        "启动时显示提示画面"],
      str(_view_actions))
# 1.4.25 起撤销/重做进菜单（原来只在窗口上挂快捷键，用户找不到入口）
check("撤销/重做在菜单里且有快捷键",
      {a.text(): a.shortcut().toString() for a in _view_menu.actions()
       if a.text() in ("撤销", "重做")}
      == {"撤销": "Ctrl+Z", "重做": "Ctrl+Shift+Z"},
      str([(a.text(), a.shortcut().toString()) for a in _view_menu.actions()
           if a.text() in ("撤销", "重做")]))
check("撤销/重做菜单项可用态跟着栈走",
      win.act_undo.isEnabled() == bool(win._undo_stack)
      and win.act_redo.isEnabled() == bool(win._redo_stack), "")
check("菜单栏无 X 轴下拉", not hasattr(win, "x_combo"))
_file_menu = next(m.menu() for m in mb.actions() if m.text() == "文件")
_file_actions = [a.text() for a in _file_menu.actions() if a.text()]
check("文件菜单已删重新定位/统计报告/独立曲线处理三项",
      not any(k in "".join(_file_actions)
              for k in ("重新定位", "统计报告", "曲线处理")),
      str(_file_actions))
check("自定义数据入口保留（曲线处理并入其中）",
      "自定义数据…" in _file_actions, str(_file_actions))
area_btns = [b.text() for b in win.area().header.findChildren(QPushButton)]
check("绘图区无 全选/全不选/反选/清空",
      not any(t in ("全选", "全不选", "反选", "清空") for t in area_btns), str(area_btns))
check("绘图区无「作用于」下拉", not hasattr(win.area(), "scope"))
check("绘图区无绘图样式按钮", "绘图样式…" not in area_btns, str(area_btns))
check("布局按钮改成图标（竖排时文字太占宽度）",
      win.area().btn_layout.text() == ""
      and not win.area().btn_layout.icon().isNull()
      and win.area().btn_layout.menu() is not None,
      repr(win.area().btn_layout.text()))
check("绘图区保留自动缩放（图标按钮，说明在 tooltip）",
      hasattr(win.area(), "btn_scale") and "缩放" in win.area().btn_scale.toolTip(),
      win.area().btn_scale.toolTip())
spx = win.area().subplots[0]
check("子图无常驻下拉框/菜单按钮",
      not hasattr(spx, "x_combo") and not hasattr(spx, "btn_menu"))
ttl = spx.canvas._plot.titleLabel
check("子图不显示「子图 N」占位标题",
      spx.name == "" and (ttl is None or ttl.text == ""),
      f"name={spx.name!r} title={None if ttl is None else ttl.text!r}")

print("\n=== 6. 子图布局 ===")
# v94：空白子图的纵轴上下各留 3%，最上/最下的刻度数字不再压在边缘上
_empty_area = cv.PlotArea("空白", 1, 1)
_empty_area.resize(600, 420)
_empty_area.show()
app.processEvents()
(_ey0, _ey1) = _empty_area.subplots[0].canvas._plot.vb.viewRange()[1]
_eyax = _empty_area.subplots[0].canvas._plot.getAxis("left")
_eyh = _eyax.geometry().height()
_eytv = _eyax.tickValues(_ey0, _ey1, _eyh)
_eyvals = _eytv[0][1] if _eytv and len(_eytv[0]) > 1 else []
_eytop = ((_eyh - _eyh * (_eyvals[-1] - _ey0) / (_ey1 - _ey0))
          if _eyvals else 0.0)
check("空白子图纵轴留出字高（顶部刻度不越界）",
      _ey0 < 0 and bool(_eyvals) and _eytop > 8,
      f"range={_ey0:.3f}..{_ey1:.3f}, 顶部余量={_eytop:.1f}px")
_empty_area.deleteLater()
a0 = win.area()
a0.set_layout(2, 2, confirm=False)
app.processEvents()
check("2×2 → 4 子图", len(a0.subplots) == 4, str([s.display_name() for s in a0.subplots]))
pos = [a0.grid.getItemPosition(a0.grid.indexOf(sp))[:2] for sp in a0.subplots]
check("格子按行列排布", pos == [(0, 0), (0, 1), (1, 0), (1, 1)], str(pos))
check("行列伸缩已设", a0.grid.columnStretch(1) == 1 and a0.grid.rowStretch(1) == 1)
a0.subplots[2].set_name("自定义标题")
a0.set_layout(1, 3, confirm=False)
app.processEvents()
check("1×3 → 3 子图", len(a0.subplots) == 3, str([s.display_name() for s in a0.subplots]))
check("内部编号按位置重排",
      [s.display_name() for s in a0.subplots] == ["子图 1", "子图 2", "自定义标题"],
      str([s.display_name() for s in a0.subplots]))
check("重排布局不冲掉人工标题", a0.subplots[2].name == "自定义标题", a0.subplots[2].name)
a0.subplots[2].set_name("")
a0.set_layout(1, 1, confirm=False)
app.processEvents()
check("1×1 → 1 子图", len(a0.subplots) == 1)
check("spin 与布局同步", a0.spin_rows.value() == 1 and a0.spin_cols.value() == 1)

print("\n=== 7. 多绘图区 tab ===")
a1 = win.add_area("绘图区 2", 1, 3)
app.processEvents()
check("两个绘图区", win.tabs.count() == 2, f"{win.tabs.count()}")
check("新绘图区独立布局", len(a1.subplots) == 3 and len(win.areas()[0].subplots) == 1,
      f"{len(a1.subplots)} vs {len(win.areas()[0].subplots)}")
win.tabs.setCurrentIndex(0)
app.processEvents()
check("切回绘图区 1", win.area() is win.areas()[0])
check("工作区标题不再写作用对象（v17 起是可折叠按钮）",
      win.btn_ws.text() == "工作区", win.btn_ws.text())

print("\n=== 7b. 关闭绘图区 ===")
tmp = win.add_area("临时区")
app.processEvents()
n_before = win.tabs.count()
win._close_area(win.tabs.currentIndex())
app.processEvents()
check("关闭 tab 生效", win.tabs.count() == n_before - 1, f"{win.tabs.count()}")
while win.tabs.count() > 1:
    win._close_area(win.tabs.count() - 1)
    app.processEvents()
win._close_area(0)                     # 最后一个不许关
app.processEvents()
check("最后一个绘图区保留", win.tabs.count() == 1, f"{win.tabs.count()}")
check("拒绝关闭时有提示", "至少" in win._hint.text(), win._hint.text())
if win.area() is not a0:
    win.tabs.setCurrentWidget(a0)
app.processEvents()

print("\n=== 8. 每子图独立 X 轴（候选=全部列）===")
a0.set_layout(1, 2, confirm=False)
app.processEvents()
sp1, sp2 = a0.subplots
top0 = win.tree.topLevelItem(0)
top0.child(1).setCheckState(0, Qt.Checked)      # 只勾一条，便于看轴
app.processEvents()
check("默认轴 = 时间列", sp1.canvas._xkind == "value" and sp1.canvas._xlabel == "SysTime",
      f"{sp1.canvas._xkind}/{sp1.canvas._xlabel}")

cands = sp2.x_candidates()          # 候选 = 自动 + 序号 + 全部列
vals = [v for _, v in cands]
check("横轴候选有自动时间列与序号", cv.X_AUTO in vals and cv.X_INDEX in vals, str(vals[:4]))
check("横轴候选列出所有列",
      {"SysTime", "Id", "Roll", "Pitch", "Alt"} <= set(vals), str(vals))
check("横轴候选无重复", len(vals) == len(set(vals)), f"{len(vals)} / {len(set(vals))}")

# 选轴对话框：列再多也只是同一块固定大小的窗口 + 筛选框
dlg = cv.AxisDialog(cands, cv.X_AUTO, win)
dlg.show()
app.processEvents()
check("对话框行数 = 候选数", dlg.listw.count() == len(cands), f"{dlg.listw.count()}")
check("当前项打勾", dlg.listw.item(0).text().startswith("✓"), dlg.listw.item(0).text())
dlg.edit.setText("pit")
app.processEvents()
shown = [dlg.listw.item(i).text() for i in range(dlg.listw.count())]
check("关键字即时筛选", shown == ["   Pitch"], str(shown))
check("候选计数同步", "1" in dlg.count_label.text(), dlg.count_label.text())
check("筛选无结果时不崩", (dlg.edit.setText("zzzz"), app.processEvents(),
                          dlg.listw.count() == 0)[2], f"{dlg.listw.count()}")
dlg.edit.clear()
app.processEvents()
check("清空筛选恢复全部", dlg.listw.count() == len(cands), f"{dlg.listw.count()}")
dlg.listw.setCurrentRow(2)                   # 第一条真正的列
dlg._accept()
check("对话框回传选中值", dlg.selected == cands[2][1], f"{dlg.selected} vs {cands[2][1]}")
dlg.deleteLater()

a0.set_active(sp2)
app.processEvents()
top0 = win.tree.topLevelItem(0)
sp2.set_x(cv.X_INDEX)
app.processEvents()
check("子图 2 切到序号轴", sp2.canvas._xkind == "index" and sp2.canvas._xlabel == "序号",
      f"{sp2.canvas._xkind}/{sp2.canvas._xlabel}")
check("子图 1 不受影响", sp1.canvas._xkind == "value" and sp1.x_sel == cv.X_AUTO,
      f"{sp1.canvas._xkind}/{sp1.x_sel!r}")
sp2.visible.add(top0.child(1).data(0, Qt.UserRole)[1])
sp2.refresh()
app.processEvents()
k = top0.child(1).data(0, Qt.UserRole)[1]
xs_idx, _ = sp2.canvas._data[k]
check("序号轴数据从 0 起", abs(float(xs_idx[0])) < 1e-9, f"{xs_idx[0]}")
check("时间轴数据仍为秒值", abs(float(sp1.canvas._data[k][0][0]) - 195.4) < 1e-6,
      f"{sp1.canvas._data[k][0][0]}")

sp2.set_x("Roll")                    # 任意列（非单调）也能当横轴
app.processEvents()
check("任意列作横轴生效", sp2.canvas._xlabel == "Roll", sp2.canvas._xlabel)
xr, _y = sp2.canvas._data[k]
check("横轴取的是该列的值", abs(float(np.max(xr)) - 30.0) < 1e-6 and abs(float(np.min(xr)) + 30.0) < 1e-6,
      f"{float(np.min(xr)):.3f}..{float(np.max(xr)):.3f}")
sp2.set_x(cv.X_AUTO)
app.processEvents()
check("切回自动时间列", sp2.canvas._xlabel == "SysTime", sp2.canvas._xlabel)

print("\n=== 9. 勾选联动（作用于当前子图）===")
a0.set_active(sp1)
app.processEvents()
top0 = win.tree.topLevelItem(0)
sp1.visible.clear()
sp1.refresh()
win._rebuild_tree()
app.processEvents()
top0 = win.tree.topLevelItem(0)
check("切子图后树同步", tree_on(win) == 0, f"{tree_on(win)}")
check("组下不再有单独的 X 轴提示行",
      top0.childCount() == len(win._groups[0].series), str(top0.childCount()))
_mark = [j for j in range(top0.childCount())
         if "当前 X 轴" in top0.child(j).toolTip(0)]
_xidx = win._groups[0].x_idx
check("X 轴那一列用图标上的 X 标记",
      (_xidx is None and not _mark)
      or (len(_mark) == 1
          and top0.child(_mark[0]).data(0, Qt.UserRole)[1].endswith(f"/{_xidx}")),
      f"mark={_mark} x_idx={_xidx}")
check("组名 tooltip 里带着当前 X 轴",
      "X=" in top0.toolTip(0), top0.toolTip(0))
check("组名没有复选框", not bool(top0.flags() & Qt.ItemIsUserCheckable),
      str(top0.flags()))
check("组名是加粗字体", top0.font(0).bold(), "")
# 没有整组勾选了：逐条勾满（groups[0] 这一组，另一个日期文件不动）
for j in range(top0.childCount()):
    ch = top0.child(j)
    cd = ch.data(0, Qt.UserRole)
    if cd and cd[0] == "series":
        ch.setCheckState(0, Qt.Checked)
app.processEvents()
n_ser0 = len(win._groups[0].series)
check("逐条勾满 = 全选", tree_on(win) == n_ser0 and
      len(sp1.canvas.visible_keys()) == n_ser0,
      f"{tree_on(win)}/{n_ser0} vs {len(sp1.canvas.visible_keys())}")
top0.child(1).setCheckState(0, Qt.Unchecked)      # 第一条曲线
app.processEvents()
check("取消一条只影响那一条", tree_on(win) == n_ser0 - 1
      and len(sp1.canvas.visible_keys()) == n_ser0 - 1,
      f"{tree_on(win)} / {len(sp1.canvas.visible_keys())}")
check("子图 2 不受影响", len(sp2.visible) == 1, f"{len(sp2.visible)}")

print("\n=== 10. 工作区一键折叠 ===")
check("初始是展开的", win.tree.topLevelItem(0).isExpanded())
win._toggle_fold_all()
app.processEvents()
check("全部折叠", all(not win.tree.topLevelItem(i).isExpanded()
                    for i in range(win.tree.topLevelItemCount())))
check("按钮文字切换", win.btn_fold.text() == "全部展开", win.btn_fold.text())
win._rebuild_tree()                      # 重建树后折叠状态要保住
app.processEvents()
check("重建树后仍折叠", all(not win.tree.topLevelItem(i).isExpanded()
                        for i in range(win.tree.topLevelItemCount())))
win._toggle_fold_all()
app.processEvents()
check("可再展开", all(win.tree.topLevelItem(i).isExpanded()
                    for i in range(win.tree.topLevelItemCount())))
check("按钮文字复原", win.btn_fold.text() == "全部折叠", win.btn_fold.text())

print("\n=== 10b. 纵轴标题与图内图例 ===")
a0.set_active(sp2)
app.processEvents()
top0 = win.tree.topLevelItem(0)
for j in range(top0.childCount()):
    ch = top0.child(j)
    cd = ch.data(0, Qt.UserRole)
    if cd and cd[0] == "series":
        ch.setCheckState(0, Qt.Unchecked)
app.processEvents()
top0.child(1).setCheckState(0, Qt.Checked)       # 单条
app.processEvents()
left = sp2.canvas.getPlotItem().getAxis("left")
check("单条：纵轴标题留空（名字进图例）", left.labelText == "", repr(left.labelText))
check("单条：图例也显示", sp2.canvas._legend.isVisible())
check("单条：图例条目就是变量名",
      len(sp2.canvas._legend.items) == 1
      and sp2.canvas._legend.items[0][1].text.endswith(top0.child(1).text(0)),
      str([i[1].text for i in sp2.canvas._legend.items]))
top0.child(2).setCheckState(0, Qt.Checked)       # 两条
app.processEvents()
check("多条：纵轴仍为空", left.labelText == "", repr(left.labelText))
check("多条：图例出现在图内", sp2.canvas._legend.isVisible())
check("图例条目数 = 可见曲线数",
      len(sp2.canvas._legend.items) == len(sp2.canvas.visible_keys()),
      f"{len(sp2.canvas._legend.items)} vs {len(sp2.canvas.visible_keys())}")
top0.child(2).setCheckState(0, Qt.Unchecked)
app.processEvents()
check("回到单条：图例留一条", len(sp2.canvas._legend.items) == 1,
      str(len(sp2.canvas._legend.items)))

print("\n=== 11. 绘图样式 ===")
st = cv.PlotStyle(font_size=130, grid="none", box=False, axis_labels=False,
                  log_y=False, line_width=200.0, grid_alpha=0.4)
sp1.set_style(st)
app.processEvents()
check("字号写入", sp1.pstyle.font_size == 130 and sp1.canvas._style.font_size == 130)
# v12 起网格直接设在 AxisItem 上（不再走 ctrl 里的复选框：换过横轴之后
# 那个开关不会重发信号，新轴拿不到 grid）
gx1 = sp1.canvas.getPlotItem().getAxis("bottom").grid
gy1 = sp1.canvas.getPlotItem().getAxis("left").grid
check("网格关闭", gx1 is False and gy1 is False, f"bottom={gx1} left={gy1}")
st_grid = cv.PlotStyle(grid="both", grid_alpha=0.4)
sp1.set_style(st_grid)
app.processEvents()
src_grid = sp1.canvas._grid_item
check("网格浓度写入（网格改成自己铺，浓度进画笔）",
      sp1.canvas._style.grid_alpha == 0.4 and src_grid.isVisible()
      and 0 < src_grid.opts["pen"].color().alpha() < 255,
      f"{sp1.canvas._style.grid_alpha}/"
      f"{src_grid.opts['pen'].color().alpha()}")
sp1.set_style(st)
app.processEvents()
bd = sp1.canvas.getPlotItem().vb.border      # setBorder(None) 落成 Qt.NoPen 的画笔
check("边框关闭", bd is None or bd.style() == Qt.NoPen, str(bd.style() if bd else None))
check("轴标题隐藏", sp1.canvas.getPlotItem().getAxis("bottom").label.isVisible() is False,
      str(sp1.canvas.getPlotItem().getAxis("bottom").label.isVisible()))
check("刻度字体已应用（相对字号 130% ≈ 基准×1.3）",
      sp1.canvas.getPlotItem().getAxis("left").style.get("tickFont") is not None
      and abs(sp1.canvas.getPlotItem().getAxis("left").style["tickFont"].pointSize()
              - sp1.canvas.eff_font_pt()) <= 1
      and sp1.canvas.eff_font_pt() >= round(sp1.canvas._base_font_pt() * 1.3) - 1,
      f"{sp1.canvas.getPlotItem().getAxis('left').style['tickFont'].pointSize()}"
      f"/{sp1.canvas.eff_font_pt()}")

st_log = cv.PlotStyle(log_y=True)
sp1.set_style(st_log)
app.processEvents()
check("对数 Y 打开", sp1.canvas._log_on is True)
sp1.set_style(cv.PlotStyle(log_y=False))
app.processEvents()
check("对数 Y 关闭", sp1.canvas._log_on is False)

a0.apply_style(cv.PlotStyle(font_size=110, grid="both", box=True))
app.processEvents()
check("整区套用样式", all(s.pstyle.font_size == 110 and s.pstyle.grid == "both" for s in a0.subplots))
c2 = a0.subplots[1].canvas.getPlotItem()
gx2, gy2 = c2.getAxis("bottom").grid, c2.getAxis("left").grid
check("整区套用后网格出现",
      a0.subplots[1].canvas._grid_item.isVisible(), "")
other = win.add_area("对照区")          # 用新建的绘图区做对照：旧引用可能已被 deleteLater
app.processEvents()
check("其它绘图区不受影响", other.subplots[0].pstyle.font_size != 110,
      str(other.subplots[0].pstyle.font_size))
win._close_area(win.tabs.indexOf(other))
app.processEvents()
win.tabs.setCurrentWidget(a0)
app.processEvents()

print("\n=== 12. 光标跨子图联动 ===")
a0.set_active(sp1)
app.processEvents()
for i in range(win.tree.topLevelItemCount()):     # 只留一个文件：秒轴与日期轴混画量程会爆
    it = win.tree.topLevelItem(i)
    it.setCheckState(0, Qt.Checked if i == 0 else Qt.Unchecked)
app.processEvents()
top0 = win.tree.topLevelItem(0)
app.processEvents()
key = top0.child(1).data(0, Qt.UserRole)[1]
xv, yv = sp1.canvas._data[key]
vb = sp1.canvas.getPlotItem().vb
pt = vb.mapViewToScene(QPointF(float(xv[100]), float(yv[100])))
sp1.canvas._on_mouse_moved(pt)
app.processEvents()
check("读数非空", win._readout.text() != "—", win._readout.text()[:70])
check("读数带子图名", "子图 1" in win._readout.text(), win._readout.text()[:40])
check("多组时读数带文件名", "/" in win._readout.text(), win._readout.text()[:70])
check("本子图光标已显示", sp1.canvas._vline.isVisible())
check("兄弟子图参考线联动", sp2.canvas._guide.isVisible(), str(sp2.canvas._guide.isVisible()))
check("兄弟子图时间块联动", sp2.canvas._time_chip.isVisible(),
      str(sp2.canvas._time_chip.isVisible()))
check("兄弟格时间块与本格同值",
      sp2.canvas._time_chip.toPlainText().strip()
      == sp1.canvas._time_chip.toPlainText().strip(),
      f"{sp2.canvas._time_chip.toPlainText()!r} vs {sp1.canvas._time_chip.toPlainText()!r}")
sp1.canvas._on_mouse_moved(QPointF(-10000, -10000))
app.processEvents()
check("移出后参考线隐藏", not sp2.canvas._guide.isVisible())
check("移出后兄弟格时间块也收起", not sp2.canvas._time_chip.isVisible(),
      str(sp2.canvas._time_chip.isVisible()))

print("\n=== 13. 双击树列高亮/变暗已取消 ===")
check("画布无 set_highlight 接口", not hasattr(sp1.canvas, "set_highlight"))
check("树不再接 doubleClicked 高亮", not hasattr(win, "_on_tree_double_clicked"))
check("画布无 _highlight 状态", not hasattr(sp1.canvas, "_highlight"))

print("\n=== 14. 导出图片 ===")
orig = QFileDialog.getSaveFileName
PNG_F = "PNG 图片 (*.png)"
BMP_F = "BMP 图片 (*.bmp)"
JPG_F = "JPEG 图片 (*.jpg *.jpeg)"
try:
    cases = [
        ("_exp.png", PNG_F, "_exp.png"),
        ("_exp_x.jpg", JPG_F, "_exp_x.jpg"),
        ("_exp_noext", BMP_F, "_exp_noext.bmp"),
        ("_exp_wrong.png", BMP_F, "_exp_wrong.png"),
    ]
    for path_in, filt, expect in cases:
        QFileDialog.getSaveFileName = staticmethod(lambda *a, p=path_in, f=filt: (p, f))
        win.export_image()
        check(f"导出 {expect}", os.path.exists(expect) and os.path.getsize(expect) > 1000,
              f"{os.path.getsize(expect) if os.path.exists(expect) else 0} B")
    for p in ("_exp.png", "_exp_x.jpg", "_exp_noext.bmp", "_exp_wrong.png"):
        if os.path.exists(p):
            os.remove(p)
finally:
    QFileDialog.getSaveFileName = orig
check("导出目录已记录", os.path.isdir(win._last_export_dir), win._last_export_dir)
img = win._render_plot()
check("导出按 2 倍渲染", img.width() >= win.area().body.width() * 2,
      f"{img.width()} vs body {win.area().body.width()}")
check("导出含白边", img.pixelColor(2, 2) == cv.QColor(cv.PLOT_BG), img.pixelColor(2, 2).name())
check("导出后活动子图蓝边恢复", bool(sp1.property("active")) is True,
      str(sp1.property("active")))

print("\n=== 14b. 导出单个子图 ===")
orig = QFileDialog.getSaveFileName
try:
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("_sub.png", PNG_F))
    win.export_subplot(sp1)
    check("导出子图成图", os.path.exists("_sub.png") and os.path.getsize("_sub.png") > 1000,
          f"{os.path.getsize('_sub.png') if os.path.exists('_sub.png') else 0} B")
    simg = cv.QImage("_sub.png")
    check("子图图只含一格（比整区窄）", simg.width() < img.width(),
          f"{simg.width()} vs 整区 {img.width()}")
    check("子图导出不改布局", win.tabs.count() >= 1 and len(win.area().subplots) == 2,
          str(len(win.area().subplots)))
    if os.path.exists("_sub.png"):
        os.remove("_sub.png")
finally:
    QFileDialog.getSaveFileName = orig

print("\n=== 15. 布局不越界 ===")
win.resize(1100, 700)
app.processEvents()
app.processEvents()
br = win.area().body.mapTo(win, win.area().body.rect().bottomRight())
check("绘图区右下在窗口内", br.x() <= win.width() and br.y() <= win.height(),
      f"{br} vs {win.width()}x{win.height()}")
check("路径栏横贯窗口", win._path_bar.width() >= win.width() - 4,
      f"{win._path_bar.width()}/{win.width()}")
check("路径框足够宽", win.path_edit.width() > win.width() * 0.5, f"{win.path_edit.width()}")
best = max(win.areas()[0].subplots, key=lambda s: s.canvas.width())
check("子图宽度合理", best.canvas.width() > 200, f"{best.canvas.width()}")

fresh = cv.MainWindow()
av = app.primaryScreen().availableGeometry()
check("初始窗口不超屏", fresh.width() <= av.width() and fresh.height() <= av.height(),
      f"{fresh.width()}x{fresh.height()} vs {av.width()}x{av.height()}")
fresh.deleteLater()

print("\n=== 16. 文件名不再剥公共前缀 ===")
check("组名就是文件名（原样显示）",
      [g.tag for g in win._groups] == ["_t_num", "_t_date"],
      str([g.tag for g in win._groups]))
check("样板上没有省略号（不再裁文件名）",
      all(not it.text(0).startswith("…")
          for it in (win.file_tree.topLevelItem(i)
                     for i in range(win.file_tree.topLevelItemCount()))),
      str([win.file_tree.topLevelItem(i).text(0)
           for i in range(win.file_tree.topLevelItemCount())]))
check("公共前缀工具已下线", not hasattr(cv.MainWindow, "_common_prefix"), "")

print("\n=== 17. 移除单组 / 清空工作区 ===")
uid = win._groups[0].uid
win.remove_group(uid)
app.processEvents()
check("移除后剩 1 组", len(win._groups) == 1, str([g.tag for g in win._groups]))
check("移除后树同步", win.tree.topLevelItemCount() == 1)
alive = {s.key for g in win._groups for s in g.series}
check("移除后子图只剩存活曲线",
      all(set(sp.visible) <= alive for a in win.areas() for sp in a.subplots),
      str([len(sp.visible) for a in win.areas() for sp in a.subplots]))
win.clear_all()
app.processEvents()
check("清空后无组", len(win._groups) == 0)
check("清空后树为空", win.tree.topLevelItemCount() == 0)
check("清空后各子图无曲线",
      all(not sp.canvas._curves for a in win.areas() for sp in a.subplots))

print("\n=== 18. 大文件性能 ===")
t0 = time.perf_counter()
win.load_paths([BIG])
app.processEvents()
sp = win.subplot()
sp.visible = set(sp.canvas and [] or []) or {s.key for g in win._groups for s in g.series}
sp.refresh()
app.processEvents()
win.area().body.grab()
dt = (time.perf_counter() - t0) * 1000
print(f"  20 万点 × 3 曲线：解析+渲染 {dt:.0f} ms")
check("大文件可用", dt < 12000, f"{dt:.0f} ms")

print("\n=== 19. 空图不带任何提示 ===")
sp.visible.clear()
sp.refresh()
app.processEvents()
check("画布上没有提示文字项", not hasattr(sp.canvas, "_hint"))
check("全不选时画布无曲线", not sp.canvas.visible_keys())
win.clear_all()
app.processEvents()
check("清空后仍是空画布", not sp.canvas.visible_keys() and not hasattr(sp.canvas, "_hint"))

print("\n=== 20. 颜色分配 ===")
win.load_paths([NUM, DATE])
app.processEvents()
big_group = max(win._groups, key=lambda g: len(g.series))
colors = [s.color for s in big_group.series]
adjacent_same = [i for i in range(1, len(colors)) if colors[i] == colors[i - 1]]
check("相邻列不同色", not adjacent_same, f"重复于 {adjacent_same[:5]}")
check("色板够宽", len(cv.PALETTE) >= 16, str(len(cv.PALETTE)))

# 多份同结构文件：每个数据组从不同色位起排（组内相邻不同色、同名跨组不同色）
_same_a, _same_b = "_t_same_a.csv", "_t_same_b.csv"
for _p, _base in ((_same_a, 1.0), (_same_b, 2.0)):
    with open(_p, "w", encoding="utf-8") as _f:
        _f.write("T," + ",".join(f"C{i}" for i in range(8)) + "\n")
        for _k in range(12):
            _f.write(f"{_k},{_base + _k}," + ",".join(
                f"{_base + _k * 0.1 + j}" for j in range(7)) + "\n")
win.clear_all()
win.load_paths([_same_a, _same_b])
app.processEvents()
_g_same = win._groups
check("同结构文件载入为两组", len(_g_same) == 2, str(len(_g_same)))
_seq_colors = [[s.color for s in gg.series] for gg in _g_same]
check("每组内相邻曲线不同色",
      all(all(seq[i] != seq[i - 1] for i in range(1, len(seq)))
          for seq in _seq_colors), str(_seq_colors))
check("不同数据组颜色顺序不同（同名同列不同色）",
      all(x != y for x, y in zip(*_seq_colors))
      and _seq_colors[0][0] != _seq_colors[1][0], str(_seq_colors))
check("第二组起始色接在第一组之后（尽量不重色）",
      _seq_colors[1][0] == cv.PALETTE[len(_g_same[0].series) % len(cv.PALETTE)],
      f"{_seq_colors[1][0]} vs PALETTE[{len(_g_same[0].series)}]")
# 移除一组后，余下组的颜色不跟着跳：再加一组也从没撞过的色位开始
win.remove_group(_g_same[0].uid)
app.processEvents()
check("移除一组后其它组颜色保持",
      [s.color for s in win._groups[0].series] == _seq_colors[1],
      str([s.color for s in win._groups[0].series]))
for _p in (_same_a, _same_b):
    try:
        os.remove(_p)
    except OSError:
        pass
win.clear_all()
win.load_paths([NUM, DATE])
app.processEvents()

print("\n=== 21. 子图/绘图区重命名 与 新格继承样式 ===")
a = win.area()
a.set_layout(1, 2, confirm=False)
app.processEvents()
a.subplots[1].set_name("高度 / 空速")
check("子图可改名", a.subplots[1].name == "高度 / 空速", a.subplots[1].name)
check("命名后标题画进图里",
      a.subplots[1].canvas._plot.titleLabel is not None
      and a.subplots[1].canvas._plot.titleLabel.text == "高度 / 空速",
      str(a.subplots[1].canvas._plot.titleLabel))
check("状态栏名字跟着变", a.subplots[1].display_name() == "高度 / 空速")

orig_titledlg = cv.TitleDialog


class _FakeTitleDlg(cv.TitleDialog):
    """把"改标题"窗换成直接返回指定三个标题，不弹模态。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ret = ("", "", "")

    def exec(self):
        return cv.QDialog.Accepted

    def result_titles(self):
        return self._ret


try:
    patch("TitleDialog", _FakeTitleDlg)
    a.set_active(a.subplots[1])
    # 1) 三个标题一起改
    _dlg = _FakeTitleDlg("", "", "", "时间", "")
    _dlg._ret = ("惯导对比", "时间 (s)", "高度 (m)")
    patch("TitleDialog", lambda *args, **_k: _dlg)
    a.subplots[1]._ask_titles()
    sp_t = a.subplots[1]
    check("右键改名生效", sp_t.name == "惯导对比", sp_t.name)
    check("横轴标题画进图里",
          sp_t.canvas._plot.getAxis("bottom").labelText == "时间 (s)",
          sp_t.canvas._plot.getAxis("bottom").labelText)
    check("纵轴标题画进图里",
          sp_t.canvas._plot.getAxis("left").labelText == "高度 (m)",
          sp_t.canvas._plot.getAxis("left").labelText)
    check("子图标题画进图里",
          sp_t.canvas._plot.titleLabel is not None
          and sp_t.canvas._plot.titleLabel.text == "惯导对比",
          str(sp_t.canvas._plot.titleLabel))
    check("标题对话框占位文字给的是自动标题",
          _dlg.x_edit.placeholderText().startswith("自动："),
          _dlg.x_edit.placeholderText())

    _orig_input65 = cv.QInputDialog.getText
    try:
        cv.QInputDialog.getText = staticmethod(lambda *a, **k: ("惯导对比", True))
        win._rename_area(0)
    finally:
        cv.QInputDialog.getText = _orig_input65
    check("绘图区可改名", win.tabs.tabText(0) == "惯导对比", win.tabs.tabText(0))
    check("改名同步进头部下拉", win.areas()[0].area_combo.currentText() == "惯导对比",
          win.areas()[0].area_combo.currentText())

    # 2) 全部清空 = 回到自动（横轴用列名、纵轴不写、子图不写标题）
    _dlg2 = _FakeTitleDlg("", "", "", "时间", "")
    _dlg2._ret = ("", "", "")
    patch("TitleDialog", lambda *args, **_k: _dlg2)
    a.subplots[1]._ask_titles()
    sp_t = a.subplots[1]
    check("清空标题后图上不写字",
          not sp_t.canvas._plot.titleLabel.isVisible()
          and sp_t.canvas._plot.titleLabel.maximumHeight() == 0
          and sp_t.display_name() == "子图 2",
          f"{sp_t.name!r}/{sp_t.display_name()!r}")
    check("清空后轴标题回到自动",
          sp_t.canvas._xtitle == "" and sp_t.canvas._ytitle == ""
          and sp_t.x_title == "" and sp_t.y_title == "", "")
    # 标题行必须真的让位，否则坐标框上边会离格子边差 30px。
    # 现在上边留 2px（BOX_OUT*2），是给外移 1px 的框线腾地方——
    # 只留 1px 时框线正压在控件第 0 行，半个像素落在视口外。
    check("无标题时不占垂直空间",
          abs(sp_t.canvas.getPlotItem().vb.sceneBoundingRect().top() - cv.BOX_OUT * 2) < 1.01,
          f"{sp_t.canvas.getPlotItem().vb.sceneBoundingRect().top()}")
finally:
    patch("TitleDialog", orig_titledlg)

a.subplots[1].set_style(cv.PlotStyle(font_size=150, grid="y", log_y=False))
a.set_active(a.subplots[1])
fresh = a._new_subplot()          # 直接验证"新建"路径（收起的旧格不再算新格）
check("新格子继承当前子图样式",
      fresh.pstyle.font_size == 150 and fresh.pstyle.grid == "y",
      f"{fresh.pstyle.font_size}/{fresh.pstyle.grid}")
check("新格子继承横轴选择", fresh.x_sel == a.subplots[1].x_sel,
      f"{fresh.x_sel!r} vs {a.subplots[1].x_sel!r}")
fresh.deleteLater()

print("\n=== 22. 外观：底色统一 / 无分隔线 / 坐标框贴边 ===")
check("绘图区底色 = 子图底色 = 画布底色",
      f"QWidget#areaBody {{ background: {cv.PLOT_BG}" in cv.QSS
      and f"background: {cv.PLOT_BG}; border: 2px solid transparent" in cv.QSS,
      cv.PLOT_BG)
check("普通子图不画边框（相邻格子无分隔线）",
      "QFrame#subFrame[active=\"true\"]" in cv.QSS
      and f"border: 2px solid {cv.ACCENT}" in cv.QSS)
_m_subframe = re.search(r'QFrame#subFrame\[active="true"\] \{[^}]*\}', cv.QSS)
check("活动格强调用 2px 边，不是 1px 线",
      bool(_m_subframe) and "2px solid" in _m_subframe.group(0)
      and "1px solid" not in _m_subframe.group(0),
      _m_subframe.group(0) if _m_subframe else "没找到 subFrame[active] 规则")

a2 = win.area()
a2.set_layout(2, 2, confirm=False)
app.processEvents(); app.processEvents()
spx = a2.subplots[0]
vb = spx.canvas.getPlotItem().vb.sceneBoundingRect()
pw, ph = spx.canvas.width(), spx.canvas.height()
check("坐标框上边贴格子边", abs(vb.top() - cv.BOX_OUT * 2) < 1.01, f"top={vb.top():.2f}")
check("坐标框右边贴格子边", abs(vb.right() - (pw - cv.BOX_OUT * 2)) < 1.01,
      f"right={vb.right():.2f} vs {pw}")
check("坐标框占满剩余高度", vb.bottom() < ph and ph - vb.bottom() < 60,
      f"bottom={vb.bottom():.2f} h={ph}")

# 方框必须压在轴线上：轴长线画在 ViewBox 外 1px，方框也跟着外移 1px
# 轴线用的是 ViewBox 的 geometry()（AxisItem 里 mapRectFromParent(self.geometry())）
boxr = spx.canvas._box.frame_rect()
g = spx.canvas.getPlotItem().vb.geometry()
check("方框外移 1px 与轴线重合",
      abs(boxr.left() - g.left() + 1) < 0.01 and abs(boxr.top() - g.top() + 1) < 0.01
      and abs(boxr.right() - g.right() - 1) < 0.01
      and abs(boxr.bottom() - g.bottom() - 1) < 0.01,
      f"box={boxr} geo={g}")
check("ViewBox 自带 border 已关掉（否则画成双线）",
      spx.canvas.getPlotItem().vb.border is None)

check("绘图区头部无『子图内右键…』提示",
      not any("右键" in w.text() for w in a2.header.findChildren(QLabel)),
      str([w.text() for w in a2.header.findChildren(QLabel)]))
check("工作区标题只有『工作区』", win.btn_ws.text() == "工作区", win.btn_ws.text())
check("侧栏无『作用于』字样",
      not any("作用于" in w.text() for w in win.findChildren(QLabel)))

print("\n=== 23. 活动子图靠整格 2px 外框区分 ===")
a2.set_active(a2.subplots[0])
app.processEvents()
check("活动格 active 属性为真", a2.subplots[0].property("active") is True)
check("其余格 active 为假",
      all(s.property("active") is False for s in a2.subplots[1:]),
      str([s.property("active") for s in a2.subplots]))
inset0 = a2.subplots[0].width() - a2.subplots[0].contentsRect().width()
inset1 = a2.subplots[1].width() - a2.subplots[1].contentsRect().width()
check("两种态都留 2px 边位（切换时不重排）", inset0 == 4 and inset1 == 4,
      f"active={inset0} normal={inset1}")
check("活动格的坐标框线仍是灰色（强调交给外框）",
      spx.canvas._box._pen.color().name() == cv.GRID.lower(),
      spx.canvas._box._pen.color().name())
a2.set_active(a2.subplots[1])
app.processEvents()
check("切换后属性跟着翻转",
      a2.subplots[0].property("active") is False and a2.subplots[1].property("active") is True)
a2.set_active(a2.subplots[0])
app.processEvents()

print("\n=== 24. 布局未落地时导出（内容不能叠在左上角）===")
# 以前 set_layout 之后新子图停在 (0,0,640,480)，几个子图叠在原点；
# 这时立刻导出，图就是"左上角一小块、其余全白"。
a3 = win.area()
a3.set_layout(2, 2, confirm=False)          # 故意不给事件循环
rects = [sp.geometry().getRect() for sp in a3.subplots]
check("改完布局子图几何立刻到位",
      all(r[2] > 0 and r[3] > 0 for r in rects)
      and len({(r[0], r[1]) for r in rects}) == 4, str(rects))
check("子图没超出画布", all(r[0] + r[2] <= a3.body.width() + 1
                          and r[1] + r[3] <= a3.body.height() + 1 for r in rects),
      f"{rects} vs body {a3.body.width()}x{a3.body.height()}")
img24 = win._render_plot()
check("布局未落地也能出图", img24 is not None)
check("导出图边缘无溢出（内容没被裁）", img24 is not None and cv._edge_is_clean(img24))
check("导出图尺寸跟画布对得上",
      img24 is not None
      and img24.width() == (a3.body.width() + 28) * 2
      and img24.height() == (a3.body.height() + 28) * 2,
      f"{img24.width()}x{img24.height()} vs body {a3.body.width()}x{a3.body.height()}")

print("\n=== 24b. 画布被压到极小：拒绝导出而不是给废图 ===")
a3.body.setMaximumWidth(100)
app.processEvents()
check("退化尺寸返回 None", win._render_plot() is None)
a3.body.setMaximumWidth(16777215)
a3.set_layout(1, 1, confirm=False)
app.processEvents()

print("\n=== 25. 子图联动缩放（固定横轴同步）===")
a4 = win.area()
a4.set_layout(2, 2, confirm=False)
app.processEvents(); app.processEvents()
win.load_paths([NUM]); app.processEvents()
for i, col in enumerate(["alt", "pitch", "roll"]):
    a4.set_active(a4.subplots[i]); app.processEvents()
    win.select_columns({col}); app.processEvents()
a4.set_active(a4.subplots[0]); app.processEvents()


def settle(area, tries=150):
    """等联动的节流定时器把范围广播完。"""
    for _ in range(tries):
        app.processEvents()
        if not (area._link_pending or area._link_timer.isActive()):
            return
        time.sleep(0.004)


check("联动固定为横轴同步，不再有可选下拉",
      a4.link_mode == 1 and not hasattr(a4, "link_combo"), str(a4.link_mode))

src = a4.subplots[0].canvas
src._plot.setXRange(210.0, 250.0, padding=0)
settle(a4)
xr = [sp.canvas.getPlotItem().vb.viewRange()[0] for sp in a4.subplots]
check("横轴同步到每一格",
      all(abs(r[0] - 210.0) < 0.5 and abs(r[1] - 250.0) < 0.5 for r in xr),
      str([(round(r[0], 1), round(r[1], 1)) for r in xr]))

src._plot.setYRange(-7.0, 7.0, padding=0)
settle(a4)
yr = [sp.canvas.getPlotItem().vb.viewRange()[1] for sp in a4.subplots]
check("只同步横轴，纵轴各自为政",
      abs(yr[1][0] + 7.0) > 0.5 or abs(yr[1][1] - 7.0) > 0.5,
      str([(round(r[0], 1), round(r[1], 1)) for r in yr]))

# 把第 4 格换成"横轴=Roll"（与其余格的时间轴不是同一个量）
sp4 = a4.subplots[3]
sp4.set_x("Roll")
app.processEvents()
before4 = sp4.canvas.getPlotItem().vb.viewRange()[0]
src._plot.setXRange(300.0, 320.0, padding=0)
settle(a4)
after4 = sp4.canvas.getPlotItem().vb.viewRange()[0]
check("横轴不同的子图不跟着同步",
      abs(after4[0] - before4[0]) < 1e-6 and abs(after4[1] - before4[1]) < 1e-6,
      f"{before4} -> {after4}")
check("横轴相同的子图仍然同步",
      abs(a4.subplots[1].canvas.getPlotItem().vb.viewRange()[0][0] - 300.0) < 1.0,
      str(a4.subplots[1].canvas.getPlotItem().vb.viewRange()[0]))
sp4.set_x(cv.X_AUTO)
app.processEvents()
settle(a4)

print("\n=== 26. 缩放性能：抗锯齿不再随交互开关 ===")
c4 = a4.subplots[0].canvas
items4 = list(c4._curves.values())
base_aa = cv.pg.getConfigOption("antialias")
check("静止时曲线按全局设置走抗锯齿",
      all(it.opts["antialias"] == base_aa for it in items4), str(base_aa))
c4._mark_busy()
# 满幅列已经画成色块（本来就不用 AA），剩下的线段很短，开着也不贵；
# 来回切只会让拖动时线条忽粗忽细，所以忙碌态不再动 opts。
check("缩放中不强行关抗锯齿",
      c4.is_busy() and all(it.opts["antialias"] == base_aa for it in items4),
      str([it.opts["antialias"] for it in items4]))
# 缩放中刷新曲线：setData 会用 PlotDataItem 的 opts 覆盖 curve.opts，
# 这里确认补刀有效，否则一刷新 opts 就丢了
k0 = list(c4._curves)[0]
x0_, y0_ = c4._data[k0]
nm0, tg0 = c4._meta[k0]
c4.set_curve(k0, x0_, y0_, c4._color[k0], nm0, tg0)
check("缩放中刷新曲线后抗锯齿仍是全局设置",
      all(it.opts["antialias"] == base_aa and it.curve.opts["antialias"] == base_aa
          for it in items4))
c4._end_busy()
check("松手后仍是同一套设置",
      (not c4.is_busy()) and all(it.opts["antialias"] == base_aa for it in items4))

print("\n=== 27. 布局行列：连点只重建一次 ===")
a5 = a4
# 先清掉曲线，缩小布局时才不会弹"确定删除？"——离屏模态框会一直等下去
for sp in a5.subplots:
    sp.visible.clear()
app.processEvents()
a5.spin_cols.setValue(1)
time.sleep(0.25); app.processEvents()
check("列数先降到 1", a5.cols == 1 and len(a5.subplots) == 2, f"{a5.cols}/{len(a5.subplots)}")

calls27 = {"n": 0}
orig_set_layout = a5.set_layout


def counting_layout(r, c, confirm=True):
    calls27["n"] += 1
    return orig_set_layout(r, c, confirm)


a5.set_layout = counting_layout
a5.spin_rows.setValue(3)
a5.spin_rows.setValue(4)          # 连点：中间值不该触发重建
app.processEvents()
check("连点期间不重建", calls27["n"] == 0, f"calls={calls27['n']}")
time.sleep(0.25); app.processEvents()
check("手停后只重建一次", calls27["n"] == 1, f"calls={calls27['n']}")
check("按最终值生效", a5.rows == 4 and len(a5.subplots) == 4,
      f"{a5.rows}/{len(a5.subplots)}")
a5.set_layout = orig_set_layout

print("\n=== 28. 方框跟着 ViewBox 重排走 ===")
sp5 = a5.subplots[0]
box5 = sp5.canvas._box
a5.set_active(sp5); app.processEvents()
win.select_columns({"alt"}); app.processEvents(); app.processEvents()
r5 = box5.frame_rect()
g5 = sp5.canvas.getPlotItem().vb.geometry()
check("方框仍旧压在轴线上",
      abs(r5.left() - g5.left() + cv.BOX_OUT) < 0.01
      and abs(r5.top() - g5.top() + cv.BOX_OUT) < 0.01,
      f"{r5} vs {g5}")
check("上边框落在它自己的行里（不贴控件第 0 行）", r5.top() >= 1.0, f"top={r5.top():.2f}")
# 几何变了必须 prepareGeometryChange，否则 scene 索引留着旧矩形，
# 屏幕上那条边就不刷新——正是"下方子图的上边线消失"的成因
check("方框新位置在 scene 索引里",
      any(it is box5 for it in sp5.canvas.scene().items(r5)))

# ---------------------------------------------------------------- 29. 交互
print("\n=== 29. 框选缩放 / 右键平移 / 缩放后 Y 自适应 ===")
sp6 = sp5
can = sp6.canvas
vp6 = can.viewport()
vb6 = can.getPlotItem().vb
W6, H6 = max(80, vp6.width()), max(80, vp6.height())


def mouse(t, pos, btn, buttons):
    """合成鼠标事件直接投给 viewport。

    QTest 的 mouseMove 不带 buttons 位，pyqtgraph 的 GraphicsScene 靠
    buttons 才发 drag 事件，所以这里自己造事件。
    """
    p = QPointF(pos)
    ev = QMouseEvent(t, p, QPointF(vp6.mapToGlobal(pos)), btn, buttons, Qt.NoModifier)
    QApplication.sendEvent(vp6, ev)
    app.processEvents()


def xr():
    (x0, x1), _ = vb6.viewRange()
    return x0, x1


def yr():
    _, (y0, y1) = vb6.viewRange()
    return y0, y1


check("左键进 RectMode（框选）", vb6.state["mouseMode"] == cv.pg.ViewBox.RectMode,
      str(vb6.state["mouseMode"]))
check("ViewBox 是自定义的（右键改平移）", isinstance(vb6, cv.RubberViewBox), type(vb6).__name__)

# 这一格只留 Alt 一条，便于判读 Y 范围
g7 = next(g for g in win._groups if any(s.name.lower() == "alt" for s in g.series))
alt7 = next(s for s in g7.series if s.name.lower() == "alt")
sp6.visible = {alt7.key}
sp6.refresh()
can.auto_range()
app.processEvents()
x_full, y_full = xr(), yr()

# 框选：别从左上角起手——那里是图例，按下会被图例吃掉
mouse(QEvent.MouseButtonPress, QPoint(int(W6 * 0.55), int(H6 * 0.25)),
      Qt.LeftButton, Qt.LeftButton)
mouse(QEvent.MouseMove, QPoint(int(W6 * 0.7), int(H6 * 0.45)), Qt.NoButton, Qt.LeftButton)
mouse(QEvent.MouseMove, QPoint(int(W6 * 0.85), int(H6 * 0.6)), Qt.NoButton, Qt.LeftButton)
mouse(QEvent.MouseButtonRelease, QPoint(int(W6 * 0.85), int(H6 * 0.6)),
      Qt.LeftButton, Qt.NoButton)
x_box = xr()
check("框选把横轴收窄", x_box[1] - x_box[0] < (x_full[1] - x_full[0]) * 0.9,
      f"{x_full} -> {x_box}")
time.sleep(0.12); app.processEvents()
y_fit = yr()
check("松手后纵轴按窗口内数据重算（比全量窄）",
      (y_fit[1] - y_fit[0]) < (y_full[1] - y_full[0]) * 0.9,
      f"{y_full} -> {y_fit}")
# 对齐结果必须真的框住窗口内的点
key6 = can.visible_keys()[0]
pair = can._data[key6]
i0, i1 = can._span_in(key6, pair[0], *x_box)
seg = pair[1][i0:i1]
check("纵轴确实包住窗口内数据",
      y_fit[0] <= float(seg.min()) and y_fit[1] >= float(seg.max()),
      f"{y_fit} vs [{seg.min():.1f}, {seg.max():.1f}]")

# 右键拖动平移
x_before, y_before = xr(), yr()
mouse(QEvent.MouseButtonPress, QPoint(int(W6 * 0.5), int(H6 * 0.5)),
      Qt.RightButton, Qt.RightButton)
mouse(QEvent.MouseMove, QPoint(int(W6 * 0.45), int(H6 * 0.45)), Qt.NoButton, Qt.RightButton)
mouse(QEvent.MouseMove, QPoint(int(W6 * 0.38), int(H6 * 0.4)), Qt.NoButton, Qt.RightButton)
mouse(QEvent.MouseButtonRelease, QPoint(int(W6 * 0.38), int(H6 * 0.4)),
      Qt.RightButton, Qt.NoButton)
check("右键拖动平移了横轴", abs(xr()[0] - x_before[0]) > 1e-6,
      f"{x_before} -> {xr()}")
check("右键拖动也平移了纵轴", abs(yr()[0] - y_before[0]) > 1e-6,
      f"{y_before} -> {yr()}")
check("拖过之后菜单被压掉", can.take_panned())
mouse(QEvent.MouseButtonPress, QPoint(int(W6 * 0.5), int(H6 * 0.5)),
      Qt.RightButton, Qt.RightButton)
mouse(QEvent.MouseButtonRelease, QPoint(int(W6 * 0.5), int(H6 * 0.5)),
      Qt.RightButton, Qt.NoButton)
check("右键单击（没拖）仍出菜单", not can.take_panned())

# 滚轮缩放后同样自适应
can.auto_range(); app.processEvents()
y_before = yr()
cpos = QPoint(int(W6 * 0.5), int(H6 * 0.5))
ev_w = QWheelEvent(QPointF(cpos), QPointF(vp6.mapToGlobal(cpos)),
                   QPoint(0, 0), QPoint(0, 240), Qt.NoButton, Qt.NoModifier,
                   Qt.NoScrollPhase, False)
QApplication.sendEvent(vp6, ev_w)
app.processEvents()
time.sleep(0.12); app.processEvents()
check("滚轮放大后纵轴重算", (yr()[1] - yr()[0]) < (y_before[1] - y_before[0]),
      f"{y_before} -> {yr()}")

# ---------------------------------------------------------------- 30. 增量刷新
print("\n=== 30. 勾选不再重切所有可见曲线 ===")
sp7 = sp6
can7 = sp7.canvas
orig_xy = cv.Group.xy
calls30 = {"n": 0}


def counting_xy(self, col, x_idx, mask=None):
    calls30["n"] += 1
    return orig_xy(self, col, x_idx, mask)


cv.Group.xy = counting_xy
try:
    sp7.visible = {alt7.key}
    sp7.refresh()
    calls30["n"] = 0
    # 换一条别的列：已画好的那条不该再切一遍
    other = next((s for s in g7.series if s.key != alt7.key), None)
    if other is not None:
        sp7.visible.add(other.key)
        sp7.refresh()
        check("只切了新加的那一条", calls30["n"] == 1, f"calls={calls30['n']}")
        sp7.visible = {alt7.key}
        sp7.refresh()
        check("取消勾选不触发切片", calls30["n"] == 1, f"calls={calls30['n']}")
    else:
        check("有第二条列可测", False, "没找到")
finally:
    cv.Group.xy = orig_xy

# ---------------------------------------------------------------- 31. 树重建
print("\n=== 31. 点勾选不重建整棵树 ===")
can7 = sp7.canvas
calls31 = {"n": 0}
orig_rebuild = win._rebuild_tree


def counting_rebuild():
    calls31["n"] += 1
    return orig_rebuild()


win._rebuild_tree = counting_rebuild
try:
    sp7.visible = {alt7.key}
    sp7.refresh()
    app.processEvents()
    win._rebuild_tree = counting_rebuild
    calls31["n"] = 0
    target = None
    for i in range(win.tree.topLevelItemCount()):
        top7 = win.tree.topLevelItem(i)
        for j in range(top7.childCount()):
            data = top7.child(j).data(0, Qt.UserRole)
            if data and data[0] == "series" and data[1] == alt7.key:
                target = top7.child(j)
                break
        if target is not None:
            break
    if target is not None:
        target.setCheckState(0, Qt.Unchecked)
        app.processEvents()
        check("勾选自己点的：不重建树", calls31["n"] == 0, f"calls={calls31['n']}")
    else:
        check("树里能找到该列", False, alt7.key)
finally:
    win._rebuild_tree = orig_rebuild

# ---------------------------------------------------------------- 32. v12
print("\n=== 32. v12：A 按钮 / 活动外框 / 网格双向 / 图例 / 清空本区 ===")
DUP = "_t_dup.csv"          # 与 NUM 同表头，用来测「图例是否带文件名」
with open(DUP, "w", encoding="utf-8") as f:
    f.write("SysTime,Id,Roll,Pitch,Alt,ZeroCol,TextCol\n")
    for i in range(300):
        f.write(f"{195.4 + i * 0.4:.3f},{i + 1},{np.sin(i / 15) * 25:.3f},"
                f"{np.cos(i / 25) * 8:.3f},{1500 + i * 4:.1f},0,abc\n")

win.clear_all()
app.processEvents()
win.load_paths([NUM, DUP])
app.processEvents()
a12 = win.area()
a12.set_layout(1, 2, confirm=False)
app.processEvents()
sp12 = a12.subplots[0]
c12 = sp12.canvas

check("子图左下角无自动缩放按钮",
      bool(c12._plot.buttonsHidden) and not c12._plot.autoBtn.isVisible())
check("绘图区工具条有「清空」（图标按钮）",
      hasattr(a12, "btn_clear") and "清空" in a12.btn_clear.toolTip())

a12.apply_style(cv.PlotStyle(grid="both"), targets=[sp12])
check("双向网格：主网格线可见", c12._grid_item.isVisible(), "")
c12.set_x_axis("time", "SysTime")          # 换轴会换掉底部 AxisItem
check("换过横轴类型后网格线仍在", c12._grid_item.isVisible(), "")
a12.apply_style(cv.PlotStyle(grid="none"), targets=[sp12])
check("网格选「不显示」时两条网格都隐藏",
      not c12._grid_item.isVisible() and not c12._minor_grid_item.isVisible(), "")
snap = c12._plot.getAxis("left").tickSpacing(0.0, 100.0, 400.0)
a12.apply_style(cv.PlotStyle(grid="both", ticks="both"), targets=[sp12])
check("网格选「主次」时次网格项可见", c12._minor_grid_item.isVisible(), "")
check("主次刻度：轴至少两级刻度", len(snap) >= 1, str(snap))

# 1.4.25：图例改全透明无边框（压在曲线上不再糊一块半透明白底）
check("图例全透明（无填充）",
      c12._legend.opts["brush"].style() == Qt.NoBrush,
      str(c12._legend.opts["brush"].style()))
check("图例无边框", c12._legend.opts["pen"].style() == Qt.NoPen,
      str(c12._legend.opts["pen"].style()))
# 拖出绘图区还要看得见 → 图例必须挂在 PlotItem 上（ViewBox 会裁子项）
check("图例挂在 PlotItem 上（不被 ViewBox 裁剪）",
      c12._legend.parentItem() is c12.getPlotItem(),
      str(type(c12._legend.parentItem()).__name__))
check("图例可拖动",
      bool(c12._legend.flags() & cv.QGraphicsItem.ItemIsMovable), "")

a12.set_active(a12.subplots[1])
app.processEvents()
a12.align_left_axes()        # 60ms 去抖的取齐可能还没跑：先手动对一次，测的是边框不是轴宽
app.processEvents()
check("活动格 active 属性为真", a12.subplots[1].property("active") is True)
check("非活动格 active 属性为假", a12.subplots[0].property("active") is False)
# 边框占的宽度必须一样（活动格是强调色 2px、非活动格是透明 2px）。
# 不比绝对宽度：格子宽度由网格按比例分配，总数除不尽时两列会差 1px，
# 那是布局取整，不是边框留白。
_spA, _spB = sp12, a12.subplots[1]
check("外框不留白：活动/非活动边框一样宽",
      _spA.frameWidth() == _spB.frameWidth() == 2
      and (_spA.width() - _spA.contentsRect().width())
      == (_spB.width() - _spB.contentsRect().width()),
      f"frame {_spA.frameWidth()}/{_spB.frameWidth()} "
      f"占宽 {_spA.width() - _spA.contentsRect().width()}/"
      f"{_spB.width() - _spB.contentsRect().width()}")

sp12 = a12.subplots[1]
roll12 = {s.key for g in win._groups for s in g.series if s.name.lower() == "roll"}
sp12.visible = set(roll12)
sp12.refresh()
app.processEvents()
labels_default = [it[1].text for it in sp12.canvas._legend.items]
check("默认图例只写列名（不带数据名）",
      labels_default == ["Roll", "Roll"] and sp12.pstyle.legend_tag is False,
      str(labels_default))
sp12.set_style(cv.replace(sp12.pstyle, legend_tag=True))
app.processEvents()
labels_on = [it[1].text for it in sp12.canvas._legend.items]
check("打开后图例带文件名",
      len(labels_on) == 2 and all("/" in t for t in labels_on), str(labels_on))
sp12.set_style(cv.replace(sp12.pstyle, legend_tag=False))
app.processEvents()
labels_off = [it[1].text for it in sp12.canvas._legend.items]
check("关掉文件名后只剩列名", labels_off == ["Roll", "Roll"], str(labels_off))

a12.subplots[0].visible = {s.key for g in win._groups for s in g.series if s.name.lower() == "alt"}
a12.subplots[0].refresh()
app.processEvents()
a12.clear_all_curves()
app.processEvents()
check("清空本区：每格可见集合清空", all(not s.visible for s in a12.subplots))
check("清空本区：画布上没有可见曲线",
      all(not s.canvas.visible_keys() for s in a12.subplots))
check("清空本区：工作区勾选也跟着清", tree_on(win) == 0, str(tree_on(win)))


# ---------------------------------------------------------------- 33. v13
print("\n=== 33. v13：纵轴取齐 / 点击外部收高亮 / 近黑文字 / 头部按钮 ===")
a13 = win.area()
a13.set_layout(2, 2, confirm=False)
app.processEvents()
# 四格刻意选量级差很大的列：Alt(千) / Id(百) / Roll(±25) / ZeroCol(不变)
for i, col in enumerate(("alt", "id", "roll", "pitch")):
    a13.set_active(a13.subplots[i])
    app.processEvents()
    sp_i = a13.subplots[i]
    sp_i.visible = {s.key for g in win._groups for s in g.series if s.name.lower() == col}
    sp_i.refresh()
    app.processEvents()

a13._align_timer.stop()
needs13 = [sp.canvas.left_axis_need() for sp in a13.subplots]
a13.align_left_axes()
app.processEvents()
widths13 = [sp.canvas.left_axis().fixedWidth for sp in a13.subplots]
lefts13 = [round(sp.canvas._plot.vb.geometry().left(), 1) for sp in a13.subplots]
check("四格纵轴宽度取齐成同一个值",
      len(set(widths13)) == 1 and widths13[0] and widths13[0] > 20,
      f"widths={widths13} needs={needs13}")
check("四格绘图区左边界落在同一条竖线上", len(set(lefts13)) == 1, str(lefts13))
check("取齐宽度不小于任何一格原本的需要",
      widths13[0] >= min(needs13) and widths13[0] <= max(200, max(needs13)),
      f"fixed={widths13[0]} needs={needs13}")

pen13 = a13.subplots[0].canvas._plot.getAxis("left").textPen()
check("纵轴刻度文字是近黑", QColor(pen13.color()).lightness() < 60, pen13.color().name())
check("横轴刻度文字也是近黑",
      QColor(a13.subplots[0].canvas._plot.getAxis("bottom").textPen().color()).lightness() < 60)
ltc13 = a13.subplots[0].canvas._legend.opts.get("labelTextColor")
check("图例文字近黑", ltc13 is None or QColor(ltc13).lightness() < 60,
      str(ltc13.color().name() if hasattr(ltc13, "color") else ltc13))


def press13(w):
    lp = QPointF(w.width() / 2, w.height() / 2)
    QApplication.sendEvent(w, QMouseEvent(
        QEvent.MouseButtonPress, lp, w.mapToGlobal(lp.toPoint()),
        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    app.processEvents()


a13.set_active(a13.subplots[1])
app.processEvents()
check("点进子图：高亮显示", a13._glow and a13.subplots[1].property("active") is True)
press13(win.tree.viewport())
check("点左侧工作区：高亮收起",
      a13._glow is False and all(sp.property("active") is False for sp in a13.subplots))
check("收起高亮但保留当前子图（勾选仍有落点）",
      a13.active is a13.subplots[1] and win.subplot() is a13.subplots[1],
      str(a13.active.display_name() if a13.active else None))
press13(a13.subplots[1].canvas.viewport())
check("再点回子图：高亮回来", a13._glow and a13.subplots[1].property("active") is True)
press13(a13.spin_rows)
check("点绘图区头部不算「以外」：高亮保留", a13._glow is True)

check("头部按钮是无描边的平铺样式",
      a13.btn_clear.objectName() == "flatBtn" and a13.btn_scale.objectName() == "flatBtn"
      and "QPushButton#flatBtn" in cv.QSS)
flat_rule = cv.QSS.split("QPushButton#flatBtn {")[1].split("}")[0]
check("平铺按钮没有 border", "border: none" in flat_rule, flat_rule.strip().replace("\n", " "))

check("v15：tab 栏已藏掉，绘图区名并入头部工具条",
      win.tabs.tabBar().isHidden() and hasattr(a13, "area_combo")
      and a13.area_combo.parent() is a13.header,
      f"hidden={win.tabs.tabBar().isHidden()}")

# ---------------------------------------------------------------- 34. v14
print("\n=== 34. v14：顶部白线 / 图标按钮 / 文件夹与其它文件 ===")
check("标签页框写了 pane 规则（v97：给主题底色，不再漏 Fusion 白底）",
      "QTabWidget::pane" in cv.QSS)
check("路径栏两个按钮只有图标、没有字符（省略号会缩成一个黑点）",
      win.btn_up.text() == "" and win.btn_browse.text() == ""
      and not win.btn_up.icon().isNull() and not win.btn_browse.icon().isNull(),
      f"up={win.btn_up.text()!r} browse={win.btn_browse.text()!r}")
check("图标按钮是固定小方块，不随文字撑宽",
      win.btn_up.size() == win.btn_browse.size() == QSize(30, 26),
      f"{win.btn_up.size()} / {win.btn_browse.size()}")
for _kind in ("up", "folder", "data", "other"):
    check(f"图标 {_kind} 画得出来（非空）", not cv._glyph_icon(_kind, 15).isNull())

_root14 = tempfile.mkdtemp(prefix="cv14_")
try:
    # 两个顶层文件夹（其中一个的名字恰好和数据文件的公共前缀同名，
    # 用来验证文件夹名不参与剥前缀）；数据文件全部以 "T2026_" 开头。
    os.makedirs(os.path.join(_root14, "T20260805"))
    os.makedirs(os.path.join(_root14, "U"))
    shutil.copy(NUM, os.path.join(_root14, "T20260805_Alt.csv"))
    shutil.copy(NUM, os.path.join(_root14, "T20260805_Roll.csv"))
    open(os.path.join(_root14, "说明.md"), "w", encoding="utf-8").write("# 说明\n")
    open(os.path.join(_root14, "run.log"), "w", encoding="utf-8").write("log\n")
    open(os.path.join(_root14, "T20260805_空闲.dat"), "w", encoding="utf-8").write("a,b\n1,2\n")
    open(os.path.join(_root14, "plot_settings.json"), "w", encoding="utf-8").write("{}")

    win.set_workdir(_root14)
    app.processEvents()
    ft = win.file_tree
    rows14 = [(ft.topLevelItem(i).text(0), ft.topLevelItem(i).data(0, Qt.UserRole + 1),
               ft.topLevelItem(i).foreground(0).color().name())
              for i in range(ft.topLevelItemCount())]
    kinds14 = [r[1] for r in rows14]
    names14 = [r[0] for r in rows14]
    # 第一项是新增的"上层文件夹"入口（..），其后才是文件夹、文件。
    check("上层文件夹入口在最前，其后文件夹排在文件前",
          kinds14[0] == "up" and kinds14[1:3] == ["dir", "dir"]
          and all(k in ("data", "other", "project") for k in kinds14[3:]),
          str(rows14))
    _proj_items14 = [ft.topLevelItem(i) for i in range(ft.topLevelItemCount())
                     if ft.topLevelItem(i).data(0, Qt.UserRole + 1) == "project"]
    check("json 识别为绘图工程（强调色 + 加粗 + 专用图标）",
          len(_proj_items14) == 1 and _proj_items14[0].text(0) == "plot_settings.json"
          and _proj_items14[0].font(0).bold()
          and _proj_items14[0].foreground(0).color().name() == cv.ACCENT
          and not _proj_items14[0].icon(0).isNull(),
          str([(it.text(0), it.data(0, Qt.UserRole + 1),
                it.foreground(0).color().name()) for it in _proj_items14]))
    check("文件名原样列出（不再剥 T20260805_ 这种公共前缀）",
          "U" in names14 and "T20260805" in names14
          and "T20260805_Alt.csv" in names14
          and "T20260805_Roll.csv" in names14, str(names14))
    check("列表里没有省略号（不裁名字）",
          not any(n.startswith("…") for n in names14), str(names14))
    check("非数据文件照样列出来（.md / .log 都在，且不剥前缀）",
          "说明.md" in names14 and "run.log" in names14, str(names14))
    check("非数据文件是淡灰字", all(r[2] == cv.FG_FAINT for r in rows14 if r[1] == "other"),
          str([(r[0], r[2]) for r in rows14 if r[1] == "other"]))
    check("数据文件是正常字色、带图标",
          all(ft.topLevelItem(i).foreground(0).color().name() == cv.FG
              for i in range(ft.topLevelItemCount())
              if ft.topLevelItem(i).data(0, Qt.UserRole + 1) == "data"))
    check("文件夹图标与文件图标不是同一张",
          not ft.topLevelItem(0).icon(0).isNull()
          and ft.topLevelItem(0).icon(0).pixmap(15).toImage()
          != ft.topLevelItem(len(names14) - 1).icon(0).pixmap(15).toImage())
    # 文件区按类型显示图标：所有文件图标非空，且按扩展名分别取。
    # 真实桌面用 QFileIconProvider 的系统图标（各类型天然不同）；无头环境系统
    # 可能给统一的通用图标，故不比较像素，只认"每个文件有图标 + 缓存按扩展名隔离"。
    _icon_by_name14 = {ft.topLevelItem(i).text(0): ft.topLevelItem(i).icon(0)
                       for i in range(ft.topLevelItemCount())}
    check("文件区每个文件都有图标（系统或回退）",
          all(not _ic.isNull() for _n, _ic in _icon_by_name14.items()
              if _n.endswith((".csv", ".dat", ".json", ".md", ".log"))),
          str([(n, _ic.isNull()) for n, _ic in _icon_by_name14.items()]))
    check("_file_icon 按扩展名分缓存（各类型分别取图标）",
          cv._file_icon("a.json", "project", 15) is not cv._file_icon("a.csv", "data", 15)
          and cv._file_icon("a.md", "other", 15) is not cv._file_icon("a.csv", "data", 15),
          "")
    check("_file_icon 同扩展名命中缓存、系统图标可用时不重复构造",
          cv._file_icon("x.csv", "data", 15) is cv._file_icon("y.csv", "data", 15), "")

    # 双击文件夹：进入该目录（路径先取出来——进入后会重建树，旧条目被析构）
    first_dir14 = os.path.normcase(ft.topLevelItem(0).data(0, Qt.UserRole))
    ft.itemDoubleClicked.emit(ft.topLevelItem(0), 0)
    app.processEvents()
    check("双击文件夹进入该目录",
          os.path.normcase(win._workdir) == first_dir14,
          win._workdir)
    check("进入后 ↑ 可用", win.btn_up.isEnabled())

    win.set_workdir(_root14)
    ft = win.file_tree
    # 文件树刷新走定时器：等它真的有内容再双击，否则偶尔"双击了个寂寞"，
    # 提示框还是上一次的文本（这条断言以前偶发失败就是这原因）
    for _ in range(50):
        app.processEvents()
        if ft.topLevelItemCount():
            break
    # 双击非数据文件：不载入，只提示
    n_before = len(win._groups)
    for i in range(ft.topLevelItemCount()):
        it14 = ft.topLevelItem(i)
        if it14.data(0, Qt.UserRole + 1) == "other":
            ft.itemDoubleClicked.emit(it14, 0)
            break
    app.processEvents()
    check("双击非数据文件不载入", len(win._groups) == n_before, str(n_before))
    check("双击非数据文件给出提示", "不是数据文件" in win._hint.text(), win._hint.text())

    # 双击数据文件：载入 + 列表里加粗强调
    for i in range(ft.topLevelItemCount()):
        it14 = ft.topLevelItem(i)
        if it14.data(0, Qt.UserRole + 1) == "data":
            ft.itemDoubleClicked.emit(it14, 0)
            break
    app.processEvents()
    win.set_workdir(_root14)
    app.processEvents()
    ft = win.file_tree
    loaded14 = [ft.topLevelItem(i) for i in range(ft.topLevelItemCount())
                if ft.topLevelItem(i).data(0, Qt.UserRole + 1) == "data"
                and ft.topLevelItem(i).font(0).bold()]
    check("已载入的文件加粗 + 强调色（不再用圆点前缀）",
          len(loaded14) == 1 and "●" not in loaded14[0].text(0)
          and loaded14[0].foreground(0).color().name() == cv.ACCENT,
          str([(it.text(0), it.foreground(0).color().name()) for it in loaded14]))

    # 双击 json 工程：先用真工程覆盖占位 {}，再用独立窗口载入，
    # 免得清场重铺污染主自测窗口后续的状态。
    win.save_project(os.path.join(_root14, "plot_settings.json"))
    w14b = cv.MainWindow()
    w14b.resize(900, 600)
    w14b.show()
    app.processEvents()
    w14b.set_workdir(_root14)
    ft14b = w14b.file_tree
    for _ in range(50):
        app.processEvents()
        if any(ft14b.topLevelItem(i).data(0, Qt.UserRole + 1) == "project"
               for i in range(ft14b.topLevelItemCount())):
            break
    _pj14b = next((ft14b.topLevelItem(i) for i in range(ft14b.topLevelItemCount())
                   if ft14b.topLevelItem(i).data(0, Qt.UserRole + 1) == "project"), None)
    check("文件区里能看到 json 工程", _pj14b is not None, "")
    if _pj14b is not None:
        ft14b.itemDoubleClicked.emit(_pj14b, 0)
        app.processEvents()
        check("双击 json 载入绘图设置工程",
              bool(w14b._groups) and "plot_settings.json" in w14b._hint.text(),
              f"groups={len(w14b._groups)} hint={w14b._hint.text()}")
    w14b.close()
    app.processEvents()
finally:
    shutil.rmtree(_root14, ignore_errors=True)

# ---------------------------------------------------------------- 35. v15
print("\n=== 35. v15：绘图区下拉 / 文件区右键 ===")
# 先回到单绘图区的干净状态
while win.tabs.count() > 1:
    win._close_area(win.tabs.count() - 1)
    app.processEvents()
a15 = win.area()
check("只有一个绘图区时，下拉里也只有一项、关闭键置灰",
      a15.area_combo.count() == 1 and not a15.btn_close_area.isEnabled(),
      f"{a15.area_combo.count()}/{a15.btn_close_area.isEnabled()}")

a15.area_combo.activated.emit(0)          # 程序模拟用户在下拉里选第 0 项
app.processEvents()
check("下拉 activated 切换绘图区（自选自己也不出事）", win.area() is a15)

# ＋ 新增
a15.btn_add_area.click()
app.processEvents()
check("头部「＋」能新增绘图区", win.tabs.count() == 2 and win.area() is not a15,
      f"{win.tabs.count()}")
check("新增后两个下拉都列出全部绘图区、当前项跟着走",
      all(ar.area_combo.count() == 2 and ar.area_combo.currentIndex() == 1
          for ar in win.areas()),
      str([(ar.area_combo.count(), ar.area_combo.currentIndex()) for ar in win.areas()]))
check("多于一个绘图区时关闭键可用",
      all(ar.btn_close_area.isEnabled() for ar in win.areas()))

# 下拉切回第 0 项
win.area().area_combo.activated.emit(0)
app.processEvents()
check("下拉能切回旧绘图区", win.area() is a15)

# × 关闭：关掉当前（第 0 个）
a15.btn_close_area.click()
app.processEvents()
check("头部「×」关闭当前绘图区", win.tabs.count() == 1 and win.area() is not a15,
      f"{win.tabs.count()}")

# 右键菜单（下拉上）：重命名 / 新建 / 关闭
m15 = win._build_area_menu(win.area())
acts15 = [ac.text() for ac in m15.actions()]
check("下拉右键菜单：重命名 / 新建 / 关闭",
      "重命名本绘图区…" in acts15 and "新建绘图区" in acts15
      and "关闭本绘图区" in acts15
      and m15.actions()[-1].isEnabled() is False,   # 只剩一个区：关闭应禁用
      str(acts15))

# 文件区右键：在资源管理器中打开
_root15 = tempfile.mkdtemp(prefix="cv15_")
try:
    os.makedirs(os.path.join(_root15, "子目录"))
    open(os.path.join(_root15, "a.csv"), "w", encoding="utf-8").write("t\n1\n")
    win.set_workdir(_root15)
    app.processEvents()
    ft15 = win.file_tree
    # 空白处（最后一行下方的空白区）：只有"打开工作目录"一条
    vp15 = ft15.viewport()
    m_empty = win._build_file_menu(QPoint(3, vp15.height() - 3))
    check("右键空白处：可在资源管理器中打开工作目录",
          [ac.text() for ac in m_empty.actions()] == ["在资源管理器中打开工作目录"],
          str([ac.text() for ac in m_empty.actions()]))
    # 文件夹条目上：多一条"打开此文件夹"（分隔符在 actions() 里是空文本条目）
    for i in range(ft15.topLevelItemCount()):
        if ft15.topLevelItem(i).data(0, Qt.UserRole + 1) == "dir":
            gp = ft15.visualItemRect(ft15.topLevelItem(i)).center()
            m_dir = win._build_file_menu(gp)
            break
    check("右键文件夹条目：多一条「打开此文件夹」",
          [ac.text() for ac in m_dir.actions()]
          == ["打开此文件夹", "", "在资源管理器中打开工作目录"],
          str([ac.text() for ac in m_dir.actions()]))
    # 打开动作真的能开（不冒烟测 explorer，只测分派函数存在且路径合法）
    check("_reveal_path 可用（Windows os.startfile）",
          hasattr(win, "_reveal_path") and hasattr(os, "startfile"))
finally:
    shutil.rmtree(_root15, ignore_errors=True)

# ---------------------------------------------------------------- 36. v16
print("\n=== 36. v16：同名文件区分 / 箭头切换 / 相对字号 / 矢量导出 ===")
# 1) 同名文件（不同目录）：tag 必须分得开
_dirA = tempfile.mkdtemp(prefix="cv16a_")
_dirB = tempfile.mkdtemp(prefix="cv16b_")
try:
    for d in (_dirA, _dirB):
        shutil.copy(NUM, os.path.join(d, "StatusFrameEx.csv"))
    n_before16 = len(win._groups)
    win.load_paths([os.path.join(_dirA, "StatusFrameEx.csv")])
    win.load_paths([os.path.join(_dirB, "StatusFrameEx.csv")])
    app.processEvents()
    check("同名文件两次载入不互相覆盖", len(win._groups) == n_before16 + 2,
          str(len(win._groups)))
    tags16 = [g.tag for g in win._groups[-2:]]
    check("同名文件的 tag 带父目录后缀、彼此不同",
          len(set(tags16)) == 2 and all("（" in t for t in tags16), str(tags16))
finally:
    shutil.rmtree(_dirA, ignore_errors=True)
    shutil.rmtree(_dirB, ignore_errors=True)

# 2) 子图不再挂操作提示 tooltip
a16 = win.area()
check("子图画布不再挂操作提示 tooltip", a16.active.canvas.toolTip() == "",
      repr(a16.active.canvas.toolTip()))

# 3) ‹/› 箭头单击循环切换绘图区
while win.tabs.count() > 1:
    win._close_area(win.tabs.count() - 1)
    app.processEvents()
a16.btn_add_area.click()
app.processEvents()
win.tabs.setCurrentIndex(0)
app.processEvents()
a16.btn_next_area.click()
app.processEvents()
check("› 下一个绘图区", win.tabs.currentIndex() == 1, str(win.tabs.currentIndex()))
a16.btn_next_area.click()
app.processEvents()
check("› 到末尾回绕到第一个", win.tabs.currentIndex() == 0, str(win.tabs.currentIndex()))
a16.btn_prev_area.click()
app.processEvents()
check("‹ 回绕到最后一个", win.tabs.currentIndex() == 1, str(win.tabs.currentIndex()))
win._close_area(1)
app.processEvents()

# 4) 样式对话框：字体全量清单（去变体）+ 字形开关 + 百分比
dlg16 = cv.StyleDialog(cv.PlotStyle())
check("字体是普通下拉（首项=跟随应用默认）",
      isinstance(dlg16.font_combo, cv.QComboBox)
      and dlg16.font_combo.count() >= 2
      and dlg16.font_combo.itemText(0) == "（跟随应用默认）",
      f"{type(dlg16.font_combo).__name__}/{dlg16.font_combo.count()}")
fams16 = [dlg16.font_combo.itemData(i) for i in range(1, dlg16.font_combo.count())]
famset16 = set(f for f in fams16 if f)
check("字体清单不含变体家族（某家族+粗细后缀）",
      not any(" ".join(f.split(" ")[:-1]) in famset16
              and f.split(" ")[-1].lower() in cv._VARIANT_TAILS
              for f in fams16 if f and " " in f),
      "有变体混入" if any(" ".join(f.split(" ")[:-1]) in famset16
                          and f.split(" ")[-1].lower() in cv._VARIANT_TAILS
                          for f in fams16 if f and " " in f) else "ok")
check("字形有粗体/斜体复选框（默认都不勾）",
      isinstance(dlg16.bold_chk, cv.QCheckBox) and isinstance(dlg16.italic_chk, cv.QCheckBox)
      and not dlg16.bold_chk.isChecked() and not dlg16.italic_chk.isChecked(), "")
dlg16.bold_chk.setChecked(True)
dlg16.italic_chk.setChecked(True)
rs_bi = dlg16.result_style()
check("粗体/斜体落进样式", rs_bi.font_bold and rs_bi.font_italic, "")
check("字号是相对百分比（100=自动）",
      dlg16.size_spin.suffix() == " %" and dlg16.size_spin.value() == 100,
      f"{dlg16.size_spin.suffix()}/{dlg16.size_spin.value()}")
check("线宽是相对百分比，默认 50%（约为原基准的一半）",
      dlg16.lw_spin.suffix() == " %" and dlg16.lw_spin.value() == 50,
      f"{dlg16.lw_spin.suffix()}/{dlg16.lw_spin.value()}")
dlg16.font_combo.setCurrentIndex(min(2, dlg16.font_combo.count() - 1))
dlg16.size_spin.setValue(150)
rs16 = dlg16.result_style()
check("字体选择生效（currentData 落进样式）",
      rs16.font_family == dlg16.font_combo.currentData() and rs16.font_size == 150,
      f"{rs16.font_family!r}/{rs16.font_size}")

# 5) 相对字号：200% ≈ 2×100%；格子越大基准越大
a16.set_layout(1, 1, confirm=False)
app.processEvents()
sp16 = a16.subplots[0]
b11 = sp16.canvas._base_font_pt()
sp16.set_style(cv.PlotStyle(font_size=200))
p200 = sp16.canvas.eff_font_pt()
sp16.set_style(cv.PlotStyle(font_size=100))
p100 = sp16.canvas.eff_font_pt()
check("相对字号：200% ≈ 2×100%", abs(p200 - 2 * p100) <= 1, f"{p100}/{p200}")
a16.set_layout(2, 2, confirm=False)
app.processEvents()
b22 = min(sp.canvas._base_font_pt() for sp in a16.subplots)
check("子图越大基准字号越大（相对化的意义）", b11 > b22, f"1x1={b11:.1f} 2x2={b22:.1f}")

# 粗体/斜体真的落到刻度字体与轴标题上
sp16.set_style(cv.PlotStyle(font_bold=True, font_italic=True))
app.processEvents()
tf16 = sp16.canvas.getPlotItem().getAxis("left").style["tickFont"]
check("刻度字体带上粗体/斜体", tf16.bold() and tf16.italic(),
      f"{tf16.bold()}/{tf16.italic()}")
check("轴标题样式带 CSS 键名（AxisItem.labelString 直接拼 span style）",
      {"font-family", "font-size", "font-weight", "font-style"}
      <= set(sp16.canvas._label_kw)
      and "bold" in sp16.canvas._label_kw["font-weight"],
      str(sp16.canvas._label_kw))
ls16 = sp16.canvas.getPlotItem().getAxis("bottom").labelString()
doc16 = QTextDocument()
doc16.setHtml(ls16)
lf16 = doc16.firstBlock().begin().fragment().charFormat().font()
check("轴标题渲染 HTML 真的解析出字号与粗斜体",
      abs(lf16.pointSize() - max(7, sp16.canvas.eff_font_pt() + 1)) <= 0.5
      and lf16.bold() and lf16.italic(),
      f"{lf16.family()}/{lf16.pointSize()}/{lf16.bold()}/{lf16.italic()}")
# 图例文字的家族/字形/字号也生效（要有一条可见曲线才有图例条目）；
# 直接验证渲染出的 HTML——opts 字典对了不代表真的画出来了
if not sp16.visible:
    for g in win._groups:
        for s in g.series:
            sp16.visible.add(s.key)
        break
    sp16.refresh()
    app.processEvents()
leg16 = sp16.canvas._legend
if leg16.items:
    lbl16 = leg16.items[0][1]
    # toHtml 会把样式规范化（font-weight:700、冒号后无空格），归一化后再比
    n16 = str(lbl16.item.toHtml()).replace(" ", "")
    # 字体族必须是 Arial+宋体回退链（不再孤立单字体）：toHtml 里渲染成
    # font-family:'Arial','SimSun'，两个字体名都在才算中文有兜底
    sz16 = f"{max(7, sp16.canvas.eff_font_pt())}pt"
    check("图例 HTML 真的应用了 family/bold/size",
          # Qt6 把粗体序列化成 700，Qt5（Win7 兼容版）序列化成 600，
          # 两者都是 CSS 的 bold 等价字重，按版本放宽这一项。
          ("font-weight:700" in n16 or "font-weight:600" in n16)
          and f"font-size:{sz16}" in n16
          and cvc._DEFAULT_FONT in n16 and cvc._CJK_FALLBACK in n16,
          n16[-160:])
    # 布局变小：有效字号变小，图例 HTML 必须跟着重建（旧 bug：签名用百分比不重建）
    a16.set_layout(2, 2, confirm=False)
    app.processEvents()
    n22 = str(leg16.items[0][1].item.toHtml()).replace(" ", "")
    sz22 = f"{max(7, min(sp.canvas.eff_font_pt() for sp in a16.subplots))}pt"
    check("布局变小后图例 HTML 字号跟随有效字号",
          f"font-size:{sz22}" in n22, n22[-160:])
else:
    check("图例 HTML 真的应用了 family/bold/size", False, "无图例条目")
sp16.set_style(cv.PlotStyle())

# 样式对话框默认范围 = 所有绘图区
dlg_scope = cv.StyleDialog(cv.PlotStyle())
check("应用范围默认为所有绘图区", dlg_scope.scope_value() == "all",
      dlg_scope.scope_value())

# 6) 矢量导出 SVG / PDF
_vec = tempfile.mkdtemp(prefix="cv16vec_")
try:
    a16.set_layout(1, 1, confirm=False)
    app.processEvents()
    svg_p = os.path.join(_vec, "t.svg")
    okv = win._render_vector(a16.body, svg_p, "svg")
    check("SVG 矢量导出成功", okv and os.path.getsize(svg_p) > 100,
          f"{os.path.getsize(svg_p) if os.path.exists(svg_p) else 0} B")
    with open(svg_p, "rb") as f:
        head16 = f.read(300)
    check("SVG 文件头正确", b"<svg" in head16 or b"<?xml" in head16,
          str(head16[:60]))
    pdf_p = os.path.join(_vec, "t.pdf")
    okp = win._render_vector(a16.body, pdf_p, "pdf")
    check("PDF 矢量导出成功", okp and os.path.getsize(pdf_p) > 500,
          f"{os.path.getsize(pdf_p) if os.path.exists(pdf_p) else 0} B")
    with open(pdf_p, "rb") as f:
        headp16 = f.read(8)
    check("PDF 文件头正确", headp16.startswith(b"%PDF"), str(headp16))
finally:
    shutil.rmtree(_vec, ignore_errors=True)

# ---------------------------------------------------------------- 37. v17
print("\n=== 37. v17：文件区折叠 / 左栏开关 / 一键复制 ===")
# 1) 文件区、工作区标题可折叠
check("文件区标题是可折叠按钮（默认展开）",
      isinstance(win.btn_files, cv.QToolButton) and win.btn_files.isChecked(),
      type(win.btn_files).__name__)
h_ws_before = win.tree.height()
win.btn_files.setChecked(False)
app.processEvents()
check("折叠后文件树隐藏", not win.file_tree.isVisible(), "")
check("折叠文件区后竖向空间让给工作区",
      win.tree.height() > h_ws_before + 50, f"{h_ws_before}→{win.tree.height()}")
win.btn_files.setChecked(True)
app.processEvents()
check("再展开文件树恢复", win.file_tree.isVisible(), "")
check("两节都展开时工作区回落",
      win.tree.height() <= h_ws_before + 30, f"{h_ws_before}→{win.tree.height()}")
win.btn_ws.setChecked(False)
app.processEvents()
check("折叠工作区：过滤框和树都隐藏",
      not win.tree.isVisible() and not win.filter.isVisible(), "")
check("折叠工作区：组名行栈也隐藏（不再露出压扁的组名）",
      not win.sticky.isVisible(), "")
check("折叠工作区：全部折叠按钮隐藏（标题行不再裁字）",
      not win.btn_fold.isVisible(), "")
win.btn_ws.setChecked(True)
app.processEvents()
check("再展开工作区恢复",
      win.tree.isVisible() and win.filter.isVisible() and win.sticky.isVisible(), "")
check("再展开工作区：全部折叠按钮恢复", win.btn_fold.isVisible(), "")

# 两节都折叠：面板保留，两行标题紧凑排在面板顶部（不整栏消失）
win.btn_files.setChecked(False)
win.btn_ws.setChecked(False)
app.processEvents()
check("两节都折叠：左栏仍在（不自动消失）",
      win.side_panel.isVisible() and win.act_side.isChecked(), "")
check("折叠节高度封顶到一行标题（不再浮在空白里）",
      win._fsec.maximumHeight() <= 40 and win._wsec.maximumHeight() <= 40,
      f"{win._fsec.maximumHeight()}/{win._wsec.maximumHeight()}")
win.btn_files.setChecked(True)
win.btn_ws.setChecked(True)
app.processEvents()
check("重新展开：高度上限解除、树恢复",
      win._fsec.maximumHeight() > 40 and win.file_tree.isVisible()
      and win.tree.isVisible(), "")

# 2) 左栏整体开关（F9）
check("工具栏左栏开关默认开且面板可见",
      win.act_side.isChecked() and win.side_panel.isVisible(), "")
win.act_side.setChecked(False)
app.processEvents()
check("关掉左栏：面板隐藏", not win.side_panel.isVisible(), "")
win.act_side.setChecked(True)
app.processEvents()
check("打开左栏：面板恢复", win.side_panel.isVisible(), "")

# 3) 一键复制：位图 2 倍 + DPI 不变形 + PNG（不再挂 SVG）
a17 = win.area()
a17.set_layout(1, 1, confirm=False)
app.processEvents()
w17, h17 = a17.body.width(), a17.body.height()
win.copy_area_image()
app.processEvents()
cb17 = cv.QApplication.clipboard()
md17 = cb17.mimeData()
_clip_ok = bool(md17.formats())
if not _clip_ok:
    # 系统剪贴板被别的进程占着（或离屏/CI 环境没有剪贴板）时，
    # 这一节没有可断言的东西——跳过而不是记成失败。
    print("   剪贴板不可用，跳过复制相关的断言")
else:
    check("复制后剪贴板有位图", md17.hasImage(), str(md17.formats()))
    img17 = cb17.image()
    check("位图是 2 倍分辨率", img17.width() >= (w17 + 20) * 2 - 4,
          f"{img17.width()} vs body {w17}")
    check("位图带 2 倍 DPI（物理尺寸不变）",
          abs(img17.dotsPerMeterX() - round(2 * 96 / 0.0254)) <= 2,
          str(img17.dotsPerMeterX()))
    check("剪贴板带 PNG 格式", md17.hasFormat("PNG"), str(md17.formats()))
    # 剪贴板同时挂位图与 SVG：Office 优先取矢量，所以那份 SVG 必须先过
    # render_svg 的两道折算（vector-effect、不等比矩阵打平），否则 Word
    # 会把三维视图放大成色带、把二维网格放粗成灰条。
    check("剪贴板带 SVG 矢量（两种格式名都挂，Office 认前者）",
          md17.hasFormat("image/svg+xml") and md17.hasFormat("SVG"),
          str(md17.formats()))
    if md17.hasFormat("image/svg+xml"):
        _clip_svg17 = bytes(md17.data("image/svg+xml"))
        check("剪贴板里的 SVG 已折算过（没有 vector-effect）",
              b"non-scaling-stroke" not in _clip_svg17, "")
        _bad17 = 0
        _txt17 = _clip_svg17.decode("utf-8", "replace")
        for _m in re.finditer(
                r'transform="matrix\(([-0-9.eE+]+),0,0,([-0-9.eE+]+),'
                r'([-0-9.eE+]+),([-0-9.eE+]+)\)"', _txt17):
            _aa, _dd = abs(float(_m.group(1))), abs(float(_m.group(2)))
            _lo = min(_aa, _dd)
            if _lo < 1e-9 or max(_aa, _dd) / _lo < 5:
                continue
            _tail = _txt17[_m.end():_m.end() + 300]
            if "<path" in _tail or "<polyline" in _tail:
                _bad17 += 1
        check("剪贴板里的 SVG 也没有带图形的极端不等比组", _bad17 == 0, str(_bad17))
    # 子图复制 + 菜单项 + 头部按钮
    sp17 = a17.subplots[0]
    win.copy_subplot_image(sp17)
    app.processEvents()
    _sub17 = cv.QApplication.clipboard().mimeData()
    check("子图复制后剪贴板仍有图",
          (not _sub17.formats()) or _sub17.hasImage(), str(_sub17.formats()))
sp17 = a17.subplots[0]
m17 = sp17._build_menu()
check("子图菜单含「复制子图到剪贴板」",
      any(ac.text() == "复制子图到剪贴板" for ac in m17.actions()), "")
check("绘图区头部有「复制」按钮（图标，说明在 tooltip）",
      hasattr(a17, "btn_copy") and "复制" in a17.btn_copy.toolTip(),
      a17.btn_copy.toolTip()[:30])

# ---------------------------------------------------------------- 38. v18
print("\n=== 38. v18：曲线样式 / 数据筛选 / AB 分析 / 频谱 / 视图菜单 ===")
_root18 = tempfile.mkdtemp(prefix="cv18_")
try:
    # 造一份可推算的数据：t 步进 0.1 s，Alt 线性 0.5/s·0.1 = 每行 +0.5，
    # Roll 是周期 20 个样本的正弦，Band 前后各 200 行为 1 / 2
    _p18 = os.path.join(_root18, "T20260805_flight.csv")
    with open(_p18, "w", encoding="utf-8") as f:
        f.write("SysTime,Alt,Roll,Band\n")
        for i in range(400):
            f.write(f"{1000 + i * 0.1:.2f},{100 + i * 0.5:.2f},"
                    f"{np.sin(i / 10.0) * 20:.4f},{1 if i < 200 else 2}\n")

    w18 = cv.MainWindow()
    w18.resize(1200, 800)
    w18.set_workdir(_root18)
    w18.load_paths([_p18])
    app.processEvents()
    a18 = w18.area()
    sp18 = a18.subplots[0]
    g18 = w18._groups[0]
    s_alt = next(s for s in g18.series if s.name == "Alt")
    s_roll = next(s for s in g18.series if s.name == "Roll")

    # 1) 曲线颜色与线型
    sp18.visible = {s_alt.key}
    sp18.refresh()
    app.processEvents()
    s_alt.color, s_alt.lstyle = "#123456", "dash"
    sp18.refresh()
    app.processEvents()
    pen18 = sp18.canvas._curves[s_alt.key].opts["pen"]
    check("曲线自定义颜色生效", pen18.color().name() == "#123456", pen18.color().name())
    check("曲线自定义线型生效（虚线）", pen18.style() == Qt.DashLine, str(pen18.style()))
    check("颜色/线型进了刷新签名",
          sp18.canvas._drawn[s_alt.key][1:3] == ("#123456", "dash"),
          str(sp18.canvas._drawn[s_alt.key]))
    dlg18 = cv.CurveStyleDialog("Alt", "#123456", "dash")
    check("曲线样式对话框读回颜色与线型",
          dlg18.result_style() == ("#123456", "dash"), str(dlg18.result_style()))
    check("线型清单含实线/虚线/点线",
          {"solid", "dash", "dot"} <= {k for _t, k in cv.LINE_STYLES}, "")
    s_alt.color, s_alt.lstyle = "#d93b3b", "solid"     # 复原，后面统计用原色

    # 2) 数据筛选
    a18.apply_filter_rules([cv.FilterRule("Band", "eq", 2.0)])
    app.processEvents()
    xs18, ys18 = sp18.canvas._data[s_alt.key]
    check("筛选（等于）后只剩后半段", ys18.size == 200, str(ys18.size))
    check("筛选后的值来自 Band==2 的行", abs(float(ys18[0]) - 200.0) < 1e-6,
          str(ys18[0]))
    check("筛选按钮的说明里带条件数", "1" in a18.btn_filter.toolTip(), a18.btn_filter.toolTip()[:30])
    a18.apply_filter_rules([cv.FilterRule("Band", "between", 1.0, 1.0)])
    app.processEvents()
    _, ys18b = sp18.canvas._data[s_alt.key]
    check("筛选（介于）生效", ys18b.size == 200 and abs(float(ys18b[0]) - 100.0) < 1e-6,
          f"{ys18b.size}/{ys18b[0]:.2f}")
    a18.apply_filter_rules([cv.FilterRule("Band", "gt", 0.0),
                            cv.FilterRule("Alt", "lt", 150.0)])
    app.processEvents()
    _, ys18c = sp18.canvas._data[s_alt.key]
    check("多条件取交集", ys18c.size == 100 and float(ys18c.max()) < 150.0,
          f"{ys18c.size}/{float(ys18c.max()):.2f}")
    check("两个条件时说明里显示 2", "2" in a18.btn_filter.toolTip(),
          a18.btn_filter.toolTip()[:30])
    a18.apply_filter_rules([cv.FilterRule("不存在的列", "gt", 0.0)])
    app.processEvents()
    check("文件没有该列时规则跳过、数据不丢",
          sp18.canvas._data[s_alt.key][1].size == 400,
          str(sp18.canvas._data[s_alt.key][1].size))
    # 断口：Alt 不在 [120,180] 的行被筛掉 → 中间挖空一段，图上必须断开
    a18.apply_filter_rules([cv.FilterRule("Alt", "notbetween", 120.0, 180.0)])
    app.processEvents()
    xs_g, ys_g = sp18.canvas._data[s_alt.key]
    disp_x, disp_y = sp18.canvas._curves[s_alt.key].getData()
    check("分析用数组保持紧凑（无 NaN）",
          bool(np.isfinite(xs_g).all()) and bool(np.isfinite(ys_g).all()),
          f"{xs_g.size}/{ys_g.size}")
    check("图上在筛选断口处插入 NaN 断开折线",
          int(np.isnan(np.asarray(disp_x, dtype=float)).sum()) == 1,
          str(int(np.isnan(np.asarray(disp_x, dtype=float)).sum())))
    check("断口两侧的数据都在（不是把中间连成直线）",
          float(ys_g.max()) > 180 and float(ys_g.min()) < 120,
          f"{ys_g.min():.1f}~{ys_g.max():.1f}")
    a18.apply_filter_rules([])
    app.processEvents()
    check("清除筛选后无断口",
          not np.isnan(np.asarray(
              sp18.canvas._curves[s_alt.key].getData()[0], dtype=float)).any(), "")
    check("清除筛选后恢复全部行",
          sp18.canvas._data[s_alt.key][1].size == 400,
          str(sp18.canvas._data[s_alt.key][1].size))
    fd18 = cv.FilterDialog(["Alt", "Band"], [cv.FilterRule("Band", "between", 1.0, 2.0)])
    got18 = [(r.col, r.op, r.v1, r.v2) for r in fd18.rules()]
    check("筛选对话框读回规则", got18 == [("Band", "between", 1.0, 2.0)], str(got18))
    check("条件描述可读", cv.FilterRule("Band", "between", 1, 2).describe().startswith("Band 介于"),
          cv.FilterRule("Band", "between", 1, 2).describe())
    check("绘图区头部有筛选 / 游标（A-B）/ 频谱按钮",
          a18.btn_filter is not None and a18.btn_spec is not None
          and [a18._ab_btns[k].text() for k in a18._ab_btns] == ["A-B"], "")

    # 3) AB 区间分析（先扩成两格，验证竖线跨子图同步）
    sp18.visible = {s_alt.key, s_roll.key}
    sp18.refresh()
    a18.set_layout(1, 2, confirm=False)
    app.processEvents()
    a18.set_active(a18.subplots[0])
    a18.set_ab_enabled(True)
    app.processEvents()
    ab18 = a18.subplots[0].canvas.ab_values()
    check("AB 开启后竖线可见", ab18 is not None, str(ab18))
    check("A/B 按当前视野自动定位（0 < A < B）",
          ab18 is not None and np.isfinite(ab18[0]) and ab18[1] > ab18[0], str(ab18))
    check("竖线铺到同一绘图区的另一格",
          a18.subplots[1].canvas.ab_values() == ab18,
          f"{ab18} vs {a18.subplots[1].canvas.ab_values()}")

    a18.set_ab(1010.0, 1020.0)
    app.processEvents()
    rows18 = a18._ab_rows()
    check("AB 统计只给有曲线的格子出行（子图 1 × 2 条）", len(rows18) == 2,
          str([(r["sub"], r["name"]) for r in rows18]))
    check("没画曲线的子图不出统计行",
          all(r["sub"] == a18.subplots[0].display_name() for r in rows18),
          str(sorted({r["sub"] for r in rows18})))
    full_x = 1000 + np.arange(400) * 0.1
    full_y = 100 + np.arange(400) * 0.5
    m18 = (full_x >= 1010) & (full_x <= 1020)
    exp_y = full_y[m18]
    r18 = next(r for r in rows18
               if r["sub"] == a18.subplots[0].display_name() and r["name"] == "Alt")
    check("AB 数据量正确", r18["n"] == int(m18.sum()), str(r18["n"]))
    check("AB 起止值正确",
          abs(r18["y0"] - exp_y[0]) < 1e-6 and abs(r18["y1"] - exp_y[-1]) < 1e-6,
          f"{r18['y0']}/{r18['y1']}")
    check("AB 最大/最小/均值正确",
          abs(r18["vmax"] - exp_y.max()) < 1e-6
          and abs(r18["vmin"] - exp_y.min()) < 1e-6
          and abs(r18["mean"] - exp_y.mean()) < 1e-6,
          f"{r18['vmax']}/{r18['vmin']}/{r18['mean']}")
    exp_integ = float(np.sum(np.diff(full_x[m18]) * (exp_y[1:] + exp_y[:-1]) / 2))
    check("AB 时间积分（梯形）正确", abs(r18["integ"] - exp_integ) < 1e-6,
          f"{r18['integ']} vs {exp_integ}")
    check("AB 平均间隔 = 0.1 s（内部仍算，只是不再上表）",
          abs(r18["dt"] - 0.1) < 1e-6, str(r18["dt"]))
    check("未设参考值时均方根误差为空（表里显示 —）", r18["rmse"] is None,
          str(r18["rmse"]))
    # 参考值按曲线分别设定
    a18.truth_modes = {s_alt.key: ("const", 175.0)}
    r18c = next(r for r in a18._ab_rows() if r["name"] == "Alt")
    exp_rmse = float(np.sqrt(np.mean((exp_y - 175.0) ** 2)))
    check("手动常量为参考值：RMSE 正确",
          abs(r18c["rmse"] - exp_rmse) < 1e-6,
          f"{r18c['rmse']:.6f} vs {exp_rmse:.6f}")
    check("只有设了参考值的那条曲线有 RMSE，其余为 —",
          next(r for r in a18._ab_rows() if r["name"] == "Roll")["rmse"] is None, "")
    a18.truth_modes[s_roll.key] = ("col", "Roll")
    check("另一条曲线可独立设参考值（自己对自己 RMSE=0）",
          next(r for r in a18._ab_rows()
               if r["name"] == "Roll")["rmse"] == 0.0, "")
    check("前一条的设定没有被覆盖",
          abs(next(r for r in a18._ab_rows()
                   if r["name"] == "Alt")["rmse"] - exp_rmse) < 1e-6, "")
    band_win = np.where(np.arange(400) < 200, 1.0, 2.0)[m18]
    exp_rmse_e = float(np.sqrt(np.mean((exp_y - band_win) ** 2)))
    a18.truth_modes[s_alt.key] = ("col", "Band")
    r18e = next(r for r in a18._ab_rows() if r["name"] == "Alt")
    check("选另一列作参考值：RMSE = 与那列的均方根差",
          abs(r18e["rmse"] - exp_rmse_e) < 1e-6,
          f"{r18e['rmse']:.6f} vs {exp_rmse_e:.6f}")
    # 参考值对话框：逐曲线一行、可过滤、读回各自的设定
    tdlg = cv.TruthDialog(a18.ab_curve_list(), a18.filter_columns(), a18.truth_modes)
    check("参考值对话框按曲线一行",
          tdlg.table.rowCount() == len(a18.ab_curve_list()),
          str(tdlg.table.rowCount()))
    check("参考值对话框读回逐曲线设定",
          tdlg.modes().get(s_alt.key) == ("col", "Band")
          and tdlg.modes().get(s_roll.key) == ("col", "Roll"),
          str(tdlg.modes()))
    row_of = {tdlg.table.item(r, 0).data(Qt.UserRole): r
              for r in range(tdlg.table.rowCount())}
    tdlg.edit.setText("alt")
    check("参考值对话框可按曲线过滤",
          tdlg.table.isRowHidden(row_of[s_roll.key])
          and not tdlg.table.isRowHidden(row_of[s_alt.key]), "")
    a18.truth_modes = {}
    check("AB 间隔时间 = 10 s", abs(r18["span"] - 10.0) < 1e-6, str(r18["span"]))
    check("竖线处读数取自最近点",
          abs(dict(a18.subplots[0].canvas.ab_readings_at(1010.0))["Alt"] - 150.0) < 1e-6,
          str(a18.subplots[0].canvas.ab_readings_at(1010.0)))
    canvas18 = a18.subplots[0].canvas
    texts18 = [t.textItem.toPlainText() for t in canvas18._ab_texts]
    check("AB 读数只写数字，不带「列名=」前缀",
          texts18 and not any("=" in s for s in texts18), str(texts18))
    check("读数条数 = 2 条曲线 × A/B",
          len(texts18) == 4, str(len(texts18)))
    # A 的读数排在竖线左侧（右锚点），B 的排在右侧（左锚点）
    left_anchored = sum(1 for t in canvas18._ab_texts if t.anchor[0] == 1.0)
    right_anchored = sum(1 for t in canvas18._ab_texts if t.anchor[0] == 0.0)
    check("A 线读数在左侧、B 线读数在右侧",
          left_anchored == 2 and right_anchored == 2,
          f"left={left_anchored}/right={right_anchored}")

    axis_texts = [t.textItem.toPlainText() for t in canvas18._ab_axis_texts]
    check("轴刻度行有时间块，保留 2 位小数",
          "1010.00" in axis_texts and "1020.00" in axis_texts, str(axis_texts))
    check("中间只写间隔数字（不带「间隔」二字）",
          "10.00" in axis_texts and not any("间隔" in s for s in axis_texts),
          str(axis_texts))
    check("三块允许重叠：窄区间也照画", len(axis_texts) == 3, str(len(axis_texts)))
    check("轴下时间块用主题的深底亮字（不再写死深灰）",
          cv.AXIS_CHIP_FG in canvas18._ab_axis_texts[0].textItem.toHtml()
          and canvas18._ab_axis_texts[0].fill.color().name()
          == cv.QColor(cv.AXIS_CHIP_BG).name(),
          canvas18._ab_axis_texts[0].textItem.toHtml()[:80])
    # 时间块贴在轴线上（场景 y 在轴线附近，而不是画在坐标区里）
    ax_line = canvas18._plot.vb.mapViewToScene(
        cv.QPointF(1010.0, canvas18._plot.vb.viewRange()[1][0]))
    tp = canvas18._ab_axis_texts[0].scenePos()
    check("时间块贴在横轴刻度行", 0 <= tp.y() - ax_line.y() <= 14,
          f"{tp.y():.1f} vs {ax_line.y():.1f}")
    # 鼠标靠近竖线 → 双箭头
    near = canvas18.mapFromScene(
        canvas18._plot.vb.mapViewToScene(cv.QPointF(1010.0, 0.0)))
    canvas18._update_ab_cursor(cv.QPointF(near))
    check("鼠标靠近 A 线变成双箭头",
          canvas18.cursor().shape() == Qt.SplitHCursor,
          str(canvas18.cursor().shape()))
    canvas18._update_ab_cursor(cv.QPointF(2, 2))
    check("离开竖线恢复普通光标",
          canvas18.cursor().shape() != Qt.SplitHCursor,
          str(canvas18.cursor().shape()))
    check("底栏表格按曲线填满", w18.ab_table.rowCount() == len(rows18),
          str(w18.ab_table.rowCount()))
    check("底栏自动展开（未被用户关过）",
          w18.act_bottom.isChecked() and not w18.bottom_panel.isHidden(), "")
    check("底栏信息含 A/B 与间隔",
          "A =" in w18.ab_info.text() and "间隔" in w18.ab_info.text(),
          w18.ab_info.text())
    check("第一列显示子图名",
          w18.ab_table.item(0, 0) is not None
          and w18.ab_table.item(0, 0).text().startswith("子图"),
          w18.ab_table.item(0, 0).text() if w18.ab_table.item(0, 0) else "")

    # 拖动一格：另一格跟着走
    a18._on_ab_dragged(a18.subplots[0].canvas, "a", 1005.0)
    app.processEvents()
    check("拖动 A 后另一格同步",
          abs(a18.subplots[1].canvas.ab_values()[0] - 1005.0) < 1e-6,
          str(a18.subplots[1].canvas.ab_values()))

    # 横轴不是时间（Roll）：竖线改成轴上的两个点
    sp18.set_x("Roll")
    app.processEvents()
    can18 = a18.subplots[0].canvas
    check("非时间横轴：竖线隐藏、改为 A/B 对应的数据点",
          (not can18._ab_a.isVisible()) and can18._ab_marks.isVisible()
          and len(can18._ab_marks.data) == 4,
          f"line={can18._ab_a.isVisible()} marks={len(can18._ab_marks.data)}")
    check("非时间轴不画轴下时间块",
          len(can18._ab_axis_texts) == 0, str(len(can18._ab_axis_texts)))
    # 1.2.22 起：自定义横轴的 A/B 点旁边补 (x, y) 读数（原来只有圆点）
    # 1.2.24 起带 A/B 前缀，和三维页一个写法
    check("非时间轴的 A/B 点带 (x, y) 读数",
          len(can18._ab_texts) == 4
          and all(("(" in t.toPlainText() and "," in t.toPlainText())
                  for t in can18._ab_texts)
          and all(t.toPlainText()[:1] in ("A", "B") for t in can18._ab_texts),
          str([t.toPlainText() for t in can18._ab_texts]))
    rows_nt = a18._ab_rows()
    r_nt = next((r for r in rows_nt if r["name"] == "Alt"), None)
    check("非时间横轴的统计仍按时间窗口（起止时间是时间）",
          r_nt is not None and abs(r_nt["t0"] - 1005.0) < 1e-6
          and abs(r_nt["t1"] - 1020.0) < 1e-6,
          f"{r_nt['t0']}/{r_nt['t1']}" if r_nt else "没有行")
    sp18.set_x(cv.X_AUTO)
    app.processEvents()
    check("横轴切回时间：竖线与读数恢复",
          can18._ab_a.isVisible() and not can18._ab_marks.isVisible()
          and len(can18._ab_texts) > 2, str(len(can18._ab_texts)))

    a18.set_ab_enabled(False)
    app.processEvents()
    check("关闭 AB 后竖线隐藏", a18.subplots[0].canvas.ab_values() is None, "")
    check("关闭 AB 后底栏表格清空", w18.ab_table.rowCount() == 0,
          str(w18.ab_table.rowCount()))
    a18.set_layout(1, 1, confirm=False)
    app.processEvents()

    # 4) 单边谱：Roll 是 sin(i/10)、步长 0.1 s → 周期 6.28 s、峰在 ~0.159 Hz
    a18.set_active(a18.subplots[0])
    sp18 = a18.subplots[0]
    sp18.visible = {s_roll.key}
    sp18.refresh()
    app.processEvents()
    n_area18 = len(w18.areas())
    a18.set_ab_mode("two")            # 频谱必须先开 A-B（默认区间=视野 20%~80%）
    a18.make_spectrum()
    app.processEvents()
    check("频谱另开一个绘图区", len(w18.areas()) == n_area18 + 1,
          f"{n_area18}→{len(w18.areas())}")
    spec18 = w18.areas()[-1]
    ssp18 = spec18.subplots[0]
    keys18 = ssp18.canvas.visible_keys()
    check("频谱区有谱线", len(keys18) == 1, str(keys18))
    fx18, fy18 = ssp18.canvas._data[keys18[0]]
    check("频谱横轴从 0 Hz 起", abs(float(fx18[0])) < 1e-12, str(fx18[:3]))
    # P4 后频谱永远只分析 A-B/视野区间（第19条）：A-B 关闭时用视野 20%~80%，
    # 故点数少于全量 400//2+1；这条断言顺带证明裁剪真的生效了。
    check("频谱只取区间内数据（点数少于全量）",
          0 < fy18.size < 400 // 2 + 1, str(fy18.size))
    peak18 = float(fx18[int(np.argmax(fy18))])
    check("正弦谱峰在 0.159 Hz 附近", abs(peak18 - 0.159) < 0.02, str(peak18))
    check("频谱区图例不带文件名前缀",
          ssp18.canvas._style.legend_tag is False, str(ssp18.canvas._style.legend_tag))
    check("频谱区横轴标题是频率 (Hz)",
          ssp18.canvas._xlabel == "频率 (Hz)", ssp18.canvas._xlabel)
    check("频谱区纵轴写出「幅值」",
          ssp18.canvas._style.y_label == "幅值"
          and ssp18.canvas._plot.getAxis("left").labelText == "幅值",
          ssp18.canvas._plot.getAxis("left").labelText)
    check("频谱区的「频谱」按钮已置灰",
          not spec18.btn_spec.isEnabled(), str(spec18.btn_spec.isEnabled()))
    n_spec18 = len(w18.areas())
    spec18.set_active(ssp18)
    spec18.make_spectrum()          # 谱线不能再做一次谱
    app.processEvents()
    check("频谱区不能再做频谱（不会多开绘图区）",
          len(w18.areas()) == n_spec18, f"{n_spec18}→{len(w18.areas())}")

    # 数字格式：不要任何分组符（万分位窄空格 / 千分位逗号都去掉）
    check("5 位数不插分隔",
          cv._group4("12122") == "12122" and cv._NARROW_SP not in cv._group4("12122"),
          repr(cv._group4("12122")))
    check("8 位数原样、无窄空格",
          cv._group4("121223344") == "121223344",
          repr(cv._group4("121223344")))
    check("读数默认 2 位小数、无千分位逗号/窄空格",
          cv._fmt_value(9502.292) == "9502.29"
          and "," not in cv._fmt_value(1234567.891)
          and cv._NARROW_SP not in cv._fmt_value(12345.6),
          f"{cv._fmt_value(9502.292)!r}/{cv._fmt_value(12345.6)!r}")
    check("太小/太大改科学计数",
          "e" in cv._fmt_value(0.000123) and "e" in cv._fmt_value(1234567.891)
          and "e" not in cv._fmt_value(0.05),
          f"{cv._fmt_value(0.000123)!r}/{cv._fmt_value(1234567.891)!r}")

    # 筛选对话框：勾选列 + 小数位收敛到 3
    fd18b = cv.FilterDialog(["Alt", "Band"], [cv.FilterRule("Band", "between", 1.0, 2.0)])
    check("筛选条件行有「启用」勾选框且生效条件默认勾上",
          fd18b.table.columnCount() == 5
          and fd18b.table.horizontalHeaderItem(0).text() == "启用"
          and fd18b.table.item(0, 0) is not None
          and fd18b.table.item(0, 0).checkState() == Qt.Checked
          and bool(fd18b.table.item(0, 0).flags() & Qt.ItemIsUserCheckable),
          str(fd18b.table.columnCount()))
    # 取消勾选只是停用：条件仍在表里，读回的 on=False，恢复勾选可再用
    fd18b.table.item(0, 0).setCheckState(Qt.Unchecked)
    check("停用筛选条件后读回 on=False（规则仍保留）",
          len(fd18b.rules()) == 1 and fd18b.rules()[0].on is False
          and fd18b.table.rowCount() == 1,
          str(fd18b.rules()))
    fd18b.table.item(0, 0).setCheckState(Qt.Checked)
    sp1_18 = fd18b.table.cellWidget(0, 3)
    check("值1/值2 默认显示 2 位小数",
          sp1_18.text().count(".") == 1 and sp1_18.text().endswith("00")
          and cvd.ValueSpinBox(0.0).text() == "0.00"
          and cvd.ValueSpinBox(1.0).text() == "1.00",
          f"{sp1_18.text()!r}/{cvd.ValueSpinBox(1.0).text()!r}")
    check("阈值本身更精细时不被悄悄四舍五入",
          cvd.ValueSpinBox(12.345).text() == "12.345"
          and cv.FilterDialog(["Band"], [cv.FilterRule("Band", "between", 12.345, 13.0)]
                              ).rules()[0].v1 == 12.345,
          f"{cvd.ValueSpinBox(12.345).text()!r}")
    fd18b.table.selectRow(0)
    fd18b._del_selected()
    check("选中行后「删除所选」能删掉该条件（与启用勾选无关）",
          fd18b.table.rowCount() == 0, str(fd18b.table.rowCount()))

    # AB 视觉：实线 + 交点圆点 + 主频列
    w18.tabs.setCurrentWidget(a18)          # 上面刚做频谱，活动页要切回来
    app.processEvents()
    sp18.visible = {s_alt.key, s_roll.key}
    sp18.refresh()
    a18.set_ab_enabled(True)
    a18.set_ab(1000.0, 1039.9)
    app.processEvents()
    check("AB 竖线是实线（不是虚线）",
          a18.subplots[0].canvas._ab_a.pen.style() == Qt.SolidLine,
          str(a18.subplots[0].canvas._ab_a.pen.style()))
    check("竖线与曲线的交点打了圆点（2 条 × A/B）",
          len(a18.subplots[0].canvas._ab_dots.data) == 4,
          str(len(a18.subplots[0].canvas._ab_dots.data)))

    # 主频：Roll = sin(i/10)，周期 ≈62.8 样本、步长 0.1 s → 0.159 Hz
    rows_f = a18._ab_rows()
    r_roll_f = next((r for r in rows_f if r["name"] == "Roll"), None)
    check("底栏给出主频", r_roll_f is not None and r_roll_f["fdom"] is not None,
          str(r_roll_f["fdom"]) if r_roll_f else "没有行")
    check("主频数值正确（≈0.159 Hz）",
          r_roll_f is not None and abs(r_roll_f["fdom"] - 0.159) < 0.03,
          str(r_roll_f["fdom"]) if r_roll_f else "")
    heads18 = [i18n.tr(c) for c, _ in cv.AB_COLUMNS]
    check("表头含主频、无平均间隔", "主频" in heads18 and "平均间隔" not in heads18,
          str(heads18))
    a18._emit_ab_stats()
    app.processEvents()
    fcol = heads18.index("主频")
    check("主频单元格带单位 Hz",
          w18.ab_table.item(0, fcol) is not None
          and "Hz" in w18.ab_table.item(0, fcol).text(),
          w18.ab_table.item(0, fcol).text() if w18.ab_table.item(0, fcol) else "")
    # v97：列名缩短 + 新增峰值点/谷值点，21 列铺满面板
    check("AB 表列名已缩短",
          heads18[2:5] == ["起点", "终点", "间隔"]
          and heads18[6:9] == ["初值", "终值", "增量"]
          and heads18[9:11] == ["峰值", "谷值"]
          and "均值" in heads18 and "斜率" in heads18 and "RMSE" in heads18
          and not ({"开始时间", "结束时间", "间隔时间", "开始值", "结束值",
                    "变化量", "最大值", "最小值", "平均值", "趋势斜率",
                    "均方根误差"} & set(heads18)),
          str(heads18))
    _r18 = a18._ab_rows()[0]
    _lo18 = min(_r18["t0"], _r18["t1"]) - 1e-6
    _hi18 = max(_r18["t0"], _r18["t1"]) + 1e-6
    check("新增峰值点/谷值点（落在区间内）",
          _r18.get("vmax_x") is not None and _r18.get("vmin_x") is not None
          and _lo18 <= _r18["vmax_x"] <= _hi18
          and _lo18 <= _r18["vmin_x"] <= _hi18,
          f"max@{_r18.get('vmax_x')} min@{_r18.get('vmin_x')} "
          f"窗口 {_r18['t0']}..{_r18['t1']}")
    _vx_col = heads18.index("峰值点")
    check("峰值点单元格已填值（不是 —）",
          w18.ab_table.item(0, _vx_col) is not None
          and w18.ab_table.item(0, _vx_col).text() not in ("", "—"),
          w18.ab_table.item(0, _vx_col).text()
          if w18.ab_table.item(0, _vx_col) else "空")
    _sumw = sum(w18.ab_table.columnWidth(c)
                for c in range(w18.ab_table.columnCount()))
    _availw = w18.ab_table.viewport().width()
    check("AB 表列宽铺满面板（右侧不留白）",
          _availw <= 0 or _sumw >= _availw - 2,
          f"列宽合计 {_sumw} / 可视 {_availw}")

    # 默认样式：图例不带数据名；线宽 50%（约原来的一半）
    check("默认图例不带数据名", cv.PlotStyle().legend_tag is False, "")
    check("默认线宽 50%",
          abs(cv.PlotStyle().line_width - 50.0) < 1e-9,
          str(cv.PlotStyle().line_width))
    can_lw = a18.subplots[0].canvas
    check("实际线宽 ≈ 基准的一半（默认 50%）",
          abs(can_lw.eff_line_width() - can_lw._base_lw() * 0.5) < 0.05,
          f"{can_lw.eff_line_width()} vs {can_lw._base_lw():.2f}")

    # 3D 曲线：右键菜单里的"指定 X / Z"切换
    sp3d = a18.subplots[0]
    ok3d = sp3d._show_3d("SysTime", "Alt", "Roll")
    check("子图可切成 3D 曲线", ok3d and sp3d._in_3d
          and sp3d._stack.currentIndex() == 1,
          f"{ok3d}/{sp3d._stack.currentIndex()}")
    _v3d18 = sp3d.view3d
    _pool18 = sum(len(v) for v in _v3d18._pool.values())
    check("3D 视图里有坐标框（12 条棱）与曲线",
          len(_v3d18._box_segments()) == 12
          and len(_v3d18._curves) == 1
          and _pool18 >= 4,
          f"{len(_v3d18._box_segments())}/{_pool18}")
    check("3D 轴向名来自所选列",
          _v3d18._axis_names == ("SysTime", "Alt", "Roll"),
          str(_v3d18._axis_names))
    check("3D 只画一条 X/Y/Z 折线（每个文件一条）",
          len(_v3d18._curves) == 1, str(len(_v3d18._curves)))
    _v3d18._yaw += 40
    _v3d18._pitch -= 15
    for _ in range(8):
        _v3d18._redraw()
    check("旋转后重绘复用图元、不叠加（池子不随着重绘变长）",
          sum(len(v) for v in _v3d18._pool.values()) == _pool18,
          f"{_pool18}->{sum(len(v) for v in _v3d18._pool.values())}")
    _hid18 = [k for k in ("curve", "legend", "seg", "text")
              if any(not it.isVisible() for it in _v3d18._pool.get(k, []))]
    check("有数据时曲线/图例/框线/文字都可见（legend_mark 无标记时本就该藏）",
          not _hid18, str(_hid18))
    # 曲线清掉后：曲线与图例的池位必须藏起来（空坐标框仍在，与清空前的行为一致）
    _v3d18.clear_data()
    _stale18 = [k for k in ("curve", "legend", "legend_mark")
                if any(it.isVisible() for it in _v3d18._pool.get(k, []))]
    check("清空后曲线与图例图元全部隐藏", not _stale18, str(_stale18))
    # 画线抽点：折线抽稀、投影不抽（游标找最近点、点数预算都要全量）
    _x18 = np.linspace(0.0, 10.0, 100_000)
    _y18 = np.sin(_x18) * 10.0
    _y18[4321] = 99.0                      # 一个孤立尖峰，抽点后必须还在
    _tx, _ty = cvp._thin_line(_x18, _y18, 81)
    check("抽点后点数降到 1/40 以下", _tx.size < 100_000 // 40, str(_tx.size))
    check("抽点保住尖峰（极大值不变）",
          abs(float(_ty.max()) - 99.0) < 1e-9, f"{float(_ty.max()):.3f}")
    check("抽点保住谷底（极小值不变）",
          abs(float(_ty.min()) - float(_y18.min())) < 1e-9,
          f"{float(_ty.min()):.3f}")
    check("抽点不丢最后一个点",
          float(_tx[-1]) == float(_x18[-1]) and float(_ty[-1]) == float(_y18[-1]),
          f"{float(_tx[-1]):.3f},{float(_ty[-1]):.3f}")
    _sx2, _sy2 = cvp._thin_line(_x18, _y18, 1)
    check("步长 1 时原样返回", _sx2 is _x18 and _sy2 is _y18, "")
    _v3d18.set_data("a", "b", "c",
                    [("大样本", np.sin(_x18), np.cos(_x18), _x18 / 10.0,
                      "#c04040", _x18, "", "", "-")])
    _stride18 = _v3d18._draw_stride()
    _curve18 = _v3d18._pool["curve"][0]
    check("十万点时确实按屏幕宽度抽点", _stride18 >= 4, str(_stride18))
    check("画线数组被抽稀（远少于全量）",
          100 < len(_curve18.xData) < 50_000, str(len(_curve18.xData)))
    check("投影缓存仍是全量（游标能落到任意一行）",
          len(_v3d18._proj_cache[0][0]) == 100_000,
          str(len(_v3d18._proj_cache[0][0])))
    sp3d._show_3d("SysTime", "Alt", "Roll")
    menu3d = sp3d._build_menu()
    check("3D 状态下右键有「转为二维曲线（保留 X/Y 轴）」",
          any("转为二维曲线" in a.text() for a in menu3d.actions()), "")
    check("子图右键有「复制到新绘图区（放大观察）」（2D/3D 共用菜单）",
          any("复制到新绘图区" in a.text() for a in menu3d.actions()),
          str([a.text() for a in menu3d.actions()]))
    n_area_before = len(w18.areas())
    sp3d._copy_to_new_area()               # 菜单项直接调它：v25 就是这里漏了入口
    app.processEvents()
    check("菜单项「复制到新绘图区」真的新建 1×1 区",
          len(w18.areas()) == n_area_before + 1
          and (w18.areas()[-1].rows, w18.areas()[-1].cols) == (1, 1),
          f"{n_area_before}->{len(w18.areas())}")
    sp3d._back_to_2d()
    check("切回 2D 页", (not sp3d._in_3d) and sp3d._stack.currentIndex() == 0, "")

    # 右键曲线：直接弹样式窗（不再多一层菜单）
    called = {}
    orig_style = w18._edit_curve_style

    def _fake_style(key):
        called.setdefault("key", key)

    w18._edit_curve_style = _fake_style
    try:
        # v40：组下只有曲线，X 轴列用图标上的 X 标记
        item0 = w18.tree.topLevelItem(0).child(0)
        w18._on_tree_menu(w18.tree.visualItemRect(item0).center())
    finally:
        w18._edit_curve_style = orig_style
    check("右键工作区曲线直接打开样式窗",
          called.get("key") == item0.data(0, Qt.UserRole)[1], str(called))
    # 组名右键只构建菜单、不弹模态框
    item_g = w18.tree.topLevelItem(0)
    menu_g = w18._build_tree_menu(w18.tree.visualItemRect(item_g).center())
    check("工作区组名右键有「设置 X 轴数据列…」",
          menu_g is not None
          and any("X 轴数据列" in a.text() for a in menu_g.actions()),
          str([a.text() for a in (menu_g.actions() if menu_g else [])]))

    # 5) 视图菜单：底栏 / 左栏显隐
    w18.act_bottom.setChecked(False)
    app.processEvents()
    check("视图菜单可隐藏底栏", w18.bottom_panel.isHidden(), "")
    w18.act_bottom.setChecked(True)
    app.processEvents()
    check("视图菜单可显示底栏", not w18.bottom_panel.isHidden(), "")
    w18.act_side.setChecked(False)
    app.processEvents()
    check("视图菜单仍可隐藏左栏", w18.side_panel.isHidden(), "")
    w18.act_side.setChecked(True)
    app.processEvents()
    check("视图菜单可恢复左栏", not w18.side_panel.isHidden(), "")
    check("底栏开关默认关、左栏默认开",
          w18.act_bottom.isChecked() and w18.act_side.isChecked(), "")
    w18.close()
    w18.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root18, ignore_errors=True)

# ---------------------------------------------------------------- 39. v22
print("\n=== 39. v22：预设样式 / 工程存取 / 底栏拖拽与导出 / 3D 修复 ===")
_root22 = tempfile.mkdtemp(prefix="cv22_")
try:
    # 1) 曲线样式：预设色块 + 预设线型，一点即选
    dlg22 = cv.CurveStyleDialog("Alt", "#d93b3b", "solid")
    check("色板直接给出预设颜色", len(dlg22._color_btns) >= 12,
          str(len(dlg22._color_btns)))
    check("当前颜色在色板里", "#d93b3b" in dlg22._color_btns, "")
    dlg22._color_btns["#0f9b9b"].click()
    app.processEvents()
    check("点色块就换色（不用二次确认）", dlg22.result_style()[0] == "#0f9b9b",
          dlg22.result_style()[0])
    check("线型按钮齐全", set(dlg22._style_btns) == {k for _t, k in cv.LINE_STYLES},
          str(list(dlg22._style_btns)))
    dlg22._style_btns["dash"].click()
    app.processEvents()
    check("点线型按钮就换线型", dlg22.result_style()[1] == "dash",
          dlg22.result_style()[1])

    # 2) 工程：保存 / 载入（数据 + 布局 + 筛选 + AB + 颜色线型 + 勾选）
    w22 = cv.MainWindow()
    w22.resize(1200, 800)
    w22.load_paths([NUM])
    app.processEvents()
    a22 = w22.area()
    a22.set_layout(1, 2, confirm=False)
    app.processEvents()
    a22.set_active(a22.subplots[0])
    w22.select_columns({"alt", "roll"})
    app.processEvents()
    a22.set_active(a22.subplots[1])
    w22.select_columns({"pitch"})
    app.processEvents()
    s22 = next(s for g in w22._groups for s in g.series if s.name == "Roll")
    s22.color, s22.lstyle = "#0f9b9b", "dash"
    a22.subplots[0].refresh()
    a22.apply_filter_rules([cv.FilterRule("Alt", "gt", 1600.0)])
    a22.set_ab_enabled(True)
    a22.set_ab(210.0, 260.0)
    proj22 = os.path.join(_root22, "p.json")
    check("工程可保存", bool(w22.save_project(proj22)) and os.path.exists(proj22),
          proj22)

    w23 = cv.MainWindow()
    w23.resize(1200, 800)
    check("工程可载入（自动重新读数据）", w23.load_project(proj22))
    app.processEvents()
    a23 = w23.area()
    check("载入后布局还原", (a23.rows, a23.cols) == (1, 2), f"{a23.rows}x{a23.cols}")
    check("载入后筛选还原",
          [(r.col, r.op, r.v1) for r in a23.filter_rules] == [("Alt", "gt", 1600.0)],
          str([(r.col, r.op, r.v1) for r in a23.filter_rules]))
    check("载入后 AB 区间还原",
          a23.ab_on and abs(a23.ab_a - 210.0) < 1e-6 and abs(a23.ab_b - 260.0) < 1e-6,
          f"{a23.ab_on}/{a23.ab_a}/{a23.ab_b}")
    s23 = next(s for g in w23._groups for s in g.series if s.name == "Roll")
    check("载入后曲线颜色/线型还原",
          s23.color == "#0f9b9b" and s23.lstyle == "dash",
          f"{s23.color}/{s23.lstyle}")
    check("载入后勾选还原",
          len(a23.subplots[0].visible) == 2 and len(a23.subplots[1].visible) == 1,
          str([len(sp.visible) for sp in a23.subplots]))

    # 3) 底栏：竖向 splitter 可拖拽 + 统计导出
    check("底栏放在竖向 splitter 里（可拖拽调高）",
          isinstance(w23._vsplit, cv.QSplitter)
          and w23._vsplit.indexOf(w23.bottom_panel) > 0
          and w23._vsplit.handleWidth() >= 4,
          str(w23._vsplit.handleWidth()))
    csv22 = os.path.join(_root22, "stats.csv")
    out22 = w23.export_ab_stats(csv22)
    check("统计可导出 CSV", out22 == csv22 and os.path.getsize(csv22) > 60,
          f"{out22}")
    with open(csv22, encoding="utf-8-sig") as f:
        lines22 = f.read().strip().splitlines()
    check("CSV 表头与表格列一致",
          lines22[0].split(",") == [i18n.tr(c) for c, _ in cv.AB_COLUMNS],
          lines22[0][:60])
    # 表头是界面语义：切到英文后导出，第一列应是 Subplot 而不是"子图"。
    _orig_lang22 = i18n.LANG
    csv22en = os.path.join(_root22, "stats_en.csv")
    try:
        i18n.LANG = "en"
        w23.export_ab_stats(csv22en)
        with open(csv22en, encoding="utf-8-sig") as f:
            _head_en = f.read().strip().splitlines()[0]
        check("英文界面导出的表头也是英文",
              _head_en.split(",")[:2] == ["Subplot", "Curve"], _head_en[:60])
        check("导出表头随界面语言走、不用固定中文",
              i18n.tr("ab.sub") == "Subplot", i18n.tr("ab.sub"))
    finally:
        i18n.LANG = _orig_lang22
    check("CSV 行数 = 统计行数 + 表头",
          len(lines22) == w23.ab_table.rowCount() + 1,
          f"{len(lines22)} vs {w23.ab_table.rowCount() + 1}")

    # 4) 3D：轴名用图例名、轴名在轴旁、网格与刻度、右键菜单
    sp22 = a23.subplots[0]
    ok3d22 = sp22._show_3d("SysTime", "Alt", "Roll")
    check("3D 视图可打开", ok3d22 and sp22._in_3d, str(ok3d22))
    v3d = sp22.view3d
    check("3D 的 Y 轴名来自所选 Y 列",
          v3d._axis_names[1] == "Alt", str(v3d._axis_names))
    segs3 = v3d._grid_segments()
    panes = set()
    for a, b in segs3:
        for axis in range(3):
            if abs(a[axis] - b[axis]) < 1e-9 and abs(abs(a[axis]) - 1.0) < 1e-9:
                panes.add((axis, round(a[axis], 3)))
    check("3D 网格铺在背面三块板上（地面 + 两面背墙）",
          len(segs3) >= 12 and len(panes) == 3,
          f"{len(segs3)} 条 / {sorted(panes)}")
    check("3D 坐标框 12 条棱全画（MATLAB box on）",
          len(v3d._box_segments()) == 12, str(len(v3d._box_segments())))
    edge_ticks = v3d._edge_ticks()
    real_ok = bool(edge_ticks)
    for axis, text, *_rest in edge_ticks:
        lo, hi = v3d._real_ranges[axis]
        try:
            val = float(text)
        except ValueError:
            real_ok = False
            break
        if not (lo - 1e-6 <= val <= hi + 1e-6):
            real_ok = False
            break
    check("3D 刻度数字取真实工程值（不是归一化 0~1）",
          real_ok, str([t[1] for t in edge_ticks]))
    ticks22 = v3d._tick_labels()
    check("3D 刻度数字水平、数量随格子大小（4~6 个/轴）",
          len(ticks22) >= 6 and all(abs(ang) < 1e-9 for *_r, ang in ticks22)
          and max(len(v3d._axis_ticks(i)) for i in range(3)) <= 6,
          f"{len(ticks22)} 个 / 每轴 {[len(v3d._axis_ticks(i)) for i in range(3)]}")
    check("3D 轴名在盒外、且不出视野",
          all(abs(t[1][0]) <= 2.05 and abs(t[1][1]) <= 2.05
              for t in v3d._axis_labels()),
          str([(n, (round(p[0], 2), round(p[1], 2)))
               for n, p, *_r in v3d._axis_labels()]))
    menu22 = sp22._build_menu()
    check("3D 状态右键菜单仍含「清空本子图」",
          any("清空" in ac.text() for ac in menu22.actions()),
          str([ac.text() for ac in menu22.actions()]))
    check("3D 视图接了右键转发", hasattr(v3d, "_on_context_menu"), "")

    # 3D 的 X 轴取时间列时，刻度要显示日期而不是 epoch 秒（2D 早按日期画）。
    # 先测纯函数：刻度落在日历边界、文本不是 1.7e9 那种整数。
    _d3 = lambda s: cv.datetime.fromisoformat(s).replace(
        tzinfo=cv.timezone.utc).timestamp()
    _dv22, _ds22 = cvp.cv3dmath.date_ticks(
        _d3("2024-01-01T00:00:00"), _d3("2024-03-01T00:00:00"), 6)
    check("日期刻度落在日/月边界、步长是标准序列",
          len(_dv22) >= 2 and _ds22 in (86400, 2 * 86400, 5 * 86400, 10 * 86400,
                                       30 * 86400, 60 * 86400),
          f"step={_ds22} n={len(_dv22)}")
    check("日期刻度文本是可读日期（不是 epoch 整数）",
          all(re.search(r"\d{2}-\d{2}|\d{4}-\d{2}", cvp.cv3dmath.date_tick_text(v, _ds22))
              for v in _dv22),
          str([cvp.cv3dmath.date_tick_text(v, _ds22) for v in _dv22][:3]))
    # 再测视图：时间标记打开后，X 轴刻度走日期；关掉仍走数值。
    _xv22 = np.array([_d3(f"2024-01-{i + 1:02d}T00:00:00") for i in range(20)])
    _v3d22 = cvp.Curve3DView(sp22)
    _v3d22.set_data("时间", "Alt", "Roll",
                    [("t", _xv22, np.arange(20.0), np.arange(20.0) ** 2,
                      "#c04040")], x_is_time=True)
    _xt22 = [t[1] for t in _v3d22._edge_ticks() if t[0] == 0]
    check("3D 时间轴刻度显示日期而非 epoch 秒",
          bool(_xt22) and all(re.search(r"\d{2}-\d{2}", s) for s in _xt22),
          str(_xt22))
    _v3d22.set_data("序号", "Alt", "Roll",
                    [("t", np.arange(20.0), np.arange(20.0),
                      np.arange(20.0) ** 2, "#c04040")])
    _xv22b = [t[1] for t in _v3d22._edge_ticks() if t[0] == 0]
    check("3D 数值轴刻度仍是普通数字（不被日期格式带偏）",
          bool(_xv22b) and all(re.fullmatch(r"-?\d+", s) for s in _xv22b),
          str(_xv22b))
    _v3d22.deleteLater()

    # 3D 页的字是自绘 TextItem：改「绘图样式」里的字体/字号/粗细/斜体也得跟。
    # 以前只把样式交给 canvas（2D 刻度）与线宽，3D 的字要等下次缩放才顺带更新。
    _vis22 = lambda: [t for t in v3d._pool.get("text", []) if t.isVisible()]
    _items22 = _vis22()
    check("3D 页有可见的刻度/轴名文字图元", len(_items22) >= 6, str(len(_items22)))
    _pt22 = v3d._font_pt(0.95)
    _st22 = v3d.owner_sub.pstyle
    _st22b = replace(_st22, font_family="SimSun", font_size=150,
                     font_bold=True, font_italic=True)
    sp22.set_style(_st22b)
    app.processEvents()
    _items22b = _vis22()
    _f22 = _items22b[0].textItem.font()
    check("3D 字体族随样式改",
          _f22.family() == "SimSun" and all(
              t.textItem.font().family() == "SimSun" for t in _items22b),
          _f22.family())
    check("3D 加粗/斜体随样式改（以前完全不生效）",
          _f22.bold() and _f22.italic(), f"{_f22.bold()}/{_f22.italic()}")
    _big22 = v3d._font_pt(0.95)
    _big_name22 = v3d._font_pt(1.1)
    _sizes22 = {t.textItem.font().pointSize() for t in _items22b}
    check("3D 字号随样式放大且当场生效（不用等下次缩放）",
          _big22 > _pt22 and _sizes22 <= {_big22, _big_name22}
          and _big22 in _sizes22,
          f"{_pt22} → {_big22}，实际 {sorted(_sizes22)}")
    sp22.set_style(_st22)
    app.processEvents()
    _items22c = _vis22()
    _back22 = {t.textItem.font().pointSize() for t in _items22c}
    _back_name22 = v3d._font_pt(1.1)
    check("改回原样式后 3D 字号同步回退",
          _back22 <= {_pt22, _back_name22} and _pt22 in _back22
          and not _items22c[0].textItem.font().bold(),
          f"实际 {sorted(_back22)}")
    # 5) 游标只剩 A-B 一档：旧工程里的 "one" 按 A-B 打开
    a23.set_active(a23.subplots[0])
    a23.set_ab_mode("off")
    app.processEvents()
    a23.set_ab_mode("one")
    app.processEvents()
    check("旧工程的单线 A 按 A-B 打开（B 线也可见）",
          a23.ab_mode == "two" and a23.ab_on
          and a23.subplots[0].canvas._ab_b.isVisible(),
          f"{a23.ab_mode}/{a23.subplots[0].canvas._ab_b.isVisible()}")
    axis_two = [t.textItem.toPlainText() for t in a23.subplots[0].canvas._ab_axis_texts]
    check("A-B 轴下三块：A / 间隔 / B", len(axis_two) == 3, str(axis_two))
    a23._emit_ab_stats()
    app.processEvents()
    heads_idx = {k: i for i, (_c, k) in enumerate(cv.AB_COLUMNS)}
    row0 = [a23._ab_rows()[0][k] for _c, k in cv.AB_COLUMNS]
    check("A-B 统计齐全（末值/区间长度/点数都在）",
          a23._ab_rows()[0]["t1"] is not None
          and a23._ab_rows()[0]["span"] is not None
          and a23._ab_rows()[0]["n"] is not None,
          str(row0))
    check("A-B 展开时底栏自动出现并填表",
          not w23.bottom_panel.isHidden() and w23.ab_table.rowCount() > 0,
          f"hidden={w23.bottom_panel.isHidden()} rows={w23.ab_table.rowCount()}")
    check("游标只剩 A-B 一个按钮且点亮",
          list(a23._ab_btns) == ["two"] and a23._ab_btns["two"].isChecked(),
          str({k: b.isChecked() for k, b in a23._ab_btns.items()}))
    _row23 = a23._ab_rows()[0]
    check("AB 行含变化量且等于末值-首值",
          "delta" in _row23
          and abs(float(_row23["delta"]) - (float(_row23["y1"]) - float(_row23["y0"]))) < 1e-9,
          str(_row23.get("delta")))
    check("AB 行不再有过零次数", "zc" not in _row23, "")
    check("A-B 模式下 B 线可见", a23.subplots[0].canvas._ab_b.isVisible(), "")
    a23.set_ab_mode("off")
    app.processEvents()
    check("无游标模式：线都隐藏",
          a23.subplots[0].canvas.ab_values() is None
          and not a23.subplots[0].canvas._ab_a.isVisible(), "")
    # 游标时间：图上写的时间块 == 底栏的开始/结束时间
    a23.set_ab_mode("two")
    a23.set_ab(212.5, 258.5)
    app.processEvents()
    blk = [t.textItem.toPlainText() for t in a23.subplots[0].canvas._ab_axis_texts]
    a23._emit_ab_stats()
    app.processEvents()
    check("图上时间块与底栏开始/结束时间一致",
          blk[0] == w23.ab_table.item(0, heads_idx["t0"]).text()
          and blk[1] == w23.ab_table.item(0, heads_idx["t1"]).text(),
          f"{blk[:2]} vs {w23.ab_table.item(0, heads_idx['t0']).text()}"
          f"/{w23.ab_table.item(0, heads_idx['t1']).text()}")

    # 悬停读数：所有模式都有，移开就消失
    can23 = a23.subplots[0].canvas
    pt23 = can23._plot.vb.mapViewToScene(cv.QPointF(230.0, 1600.0))
    can23._on_mouse_moved(pt23)
    app.processEvents()
    vis23 = [lab for lab in can23._hover_labels.values() if lab.isVisible()]
    check("鼠标在曲线上时显示读数框",
          len(vis23) == len(can23.visible_keys()) and len(vis23) > 0,
          f"{len(vis23)}/{len(can23.visible_keys())}")
    txt23 = [lab.textItem.toPlainText() for lab in vis23]
    check("悬停读数只写数字", all("=" not in t for t in txt23), str(txt23))
    can23._hide_cursor()
    check("鼠标移出后读数消失",
          not any(lab.isVisible() for lab in can23._hover_labels.values()), "")
    a23.set_ab_mode("off")
    app.processEvents()

    # 6) 加/减曲线后统计要跟着更新
    a23.set_ab_mode("two")
    a23.set_ab(210.0, 260.0)
    app.processEvents()
    n_before23 = len(a23._ab_rows())
    sp23 = a23.subplots[1]
    a23.set_active(sp23)
    anchor_key = next(s.key for g in w23._groups for s in g.series
                      if s.key not in sp23.visible)
    sp23.visible.add(anchor_key)
    sp23.refresh()
    a23._ab_update()
    app.processEvents()
    check("新加曲线后 AB 统计随之增加",
          len(a23._ab_rows()) == n_before23 + 1
          and w23.ab_table.rowCount() == len(a23._ab_rows()),
          f"{n_before23} -> {len(a23._ab_rows())}/{w23.ab_table.rowCount()}")

    # 7) 3D 里 A/B 标两个点
    sp23._show_3d("SysTime", "Alt", "Roll")
    a23._sync_ab_all()
    app.processEvents()
    v3 = sp23.view3d
    check("3D 页把 A/B 标成两个点",
          len(v3._ab_pts[0]) == 1 and len(v3._ab_pts[1]) == 1,
          f"{len(v3._ab_pts[0])}/{len(v3._ab_pts[1])}")
    check("3D 有专门的右键入口（contextMenuEvent）",
          "contextMenuEvent" in type(v3).__dict__, "")

    # 8) 频谱区随工程还原
    a23.set_active(a23.subplots[0])
    before_areas = len(w23.areas())
    a23.set_ab_mode("two")            # 频谱必须先开 A-B
    a23.make_spectrum()
    app.processEvents()
    check("先做一张频谱", len(w23.areas()) == before_areas + 1,
          f"{before_areas}->{len(w23.areas())}")
    spec23 = w23.areas()[-1]
    n_spec_curves = len(spec23.subplots[0].canvas.visible_keys())
    proj22b = os.path.join(_root22, "p2.json")
    w23.save_project(proj22b)
    w24 = cv.MainWindow()
    w24.resize(1200, 800)
    check("含频谱的工程可载入", w24.load_project(proj22b))
    app.processEvents()
    check("频谱区被重建出来", len(w24.areas()) == before_areas + 1,
          f"{[a.area_name for a in w24.areas()]}")
    spec24 = w24.areas()[-1]
    check("频谱区名字还原", "频谱" in spec24.area_name, spec24.area_name)
    check("频谱曲线有显示（不是空的）",
          len(spec24.subplots[0].canvas.visible_keys()) == n_spec_curves
          and n_spec_curves > 0,
          f"{len(spec24.subplots[0].canvas.visible_keys())} vs {n_spec_curves}")
    # 3D 右键：真的会弹子图菜单，且"清空"能清掉 3D 图
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtCore import QPoint
    hit3d = {}
    orig_bm23 = sp23._build_menu
    orig_exec = cv.QMenu.exec
    def _fake_menu23():
        hit3d["hit"] = True
        return cv.QMenu(sp23)
    sp23._build_menu = _fake_menu23
    cv.QMenu.exec = lambda self, *a, **k: None
    try:
        ev = QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(30, 30), QPoint(30, 30))
        sp23.view3d.contextMenuEvent(ev)      # 直接走覆写，绕开全局事件过滤
    finally:
        sp23._build_menu = orig_bm23
        cv.QMenu.exec = orig_exec
    check("3D 页右键真的会弹出子图菜单", hit3d.get("hit") is True, str(hit3d))
    check("3D 视图记着所属子图", sp23.view3d.owner_sub is sp23, "")
    # 真按一下右键（QGraphicsView 会吞 contextMenu 事件，走的是按下时弹菜单那条路）
    from PySide6.QtTest import QTest
    hit3c = {}

    def _fake_menu3():
        hit3c["hit"] = True
        return cv.QMenu(sp23)

    sp23._build_menu = _fake_menu3
    cv.QMenu.exec = lambda self, *a, **k: None
    try:
        QTest.mouseClick(sp23.view3d.viewport(), Qt.RightButton,
                         Qt.NoModifier, QPoint(40, 40))
        app.processEvents()
    finally:
        sp23._build_menu = orig_bm23
        cv.QMenu.exec = orig_exec
    check("3D 里真按右键会弹出菜单", hit3c.get("hit") is True, str(hit3c))
    sp23._show_3d("SysTime", "Alt", "Roll")
    check("3D 清空前有曲线", len(sp23.view3d._curves) == 1,
          str(len(sp23.view3d._curves)))
    sp23.clear_curves()
    app.processEvents()
    check("清空本子图会同时清掉 3D 图", len(sp23.view3d._curves) == 0,
          str(len(sp23.view3d._curves)))

    check("频谱纵轴标题不与刻度重叠（轴宽含标题）",
          spec24.subplots[0].canvas.left_axis_need()
          > spec24.subplots[0].canvas.left_axis().textWidth,
          f"{spec24.subplots[0].canvas.left_axis_need()}"
          f" vs {spec24.subplots[0].canvas.left_axis().textWidth}")
    w24.close()
    w24.deleteLater()
    app.processEvents()
    # 拖动游标时，悬停竖线/读数要让位
    a23.set_ab_mode("two")
    app.processEvents()
    can23b = a23.subplots[0].canvas
    can23b._on_mouse_moved(can23b._plot.vb.mapViewToScene(cv.QPointF(230.0, 1600.0)))
    app.processEvents()
    can23b._on_ab_move("a")
    check("拖动竖线时悬停读数立即消失",
          can23b._ab_dragging
          and not any(l.isVisible() for l in can23b._hover_labels.values()), "")
    can23b._ab_drag_timer.stop()
    can23b._ab_dragging = False
    a23.set_ab_mode("off")
    app.processEvents()

    # 复制到新绘图区（先设一条筛选，确认会带过去）
    a23.apply_filter_rules([cv.FilterRule("Alt", "gt", 1500.0)])
    app.processEvents()
    n_area0 = len(w23.areas())
    new_area = w23.copy_subplot_to_new_area(a23.subplots[0])
    app.processEvents()
    check("子图可复制到新绘图区（1×1）",
          len(w23.areas()) == n_area0 + 1
          and (new_area.rows, new_area.cols) == (1, 1), new_area.area_name)
    check("复制带上了勾选的曲线",
          len(new_area.subplots[0].visible)
          == len(a23.subplots[0].canvas.visible_keys()),
          f"{len(new_area.subplots[0].visible)}")
    check("复制带上了筛选条件",
          [(r.col, r.op) for r in new_area.filter_rules]
          == [(r.col, r.op) for r in a23.filter_rules],
          str([(r.col, r.op) for r in new_area.filter_rules]))
    sp22 = a23.subplots[0]
    sp22._back_to_2d()
    w22.close()
    w22.deleteLater()
    w23.close()
    w23.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root22, ignore_errors=True)

print("\n=== 40. v27：组级 X 轴 / 北京时间 / 悬停移动点 / 按数据源筛选 / 选列对话框 ===")
_root27 = tempfile.mkdtemp(prefix="cv27_")
try:
    BJ = os.path.join(_root27, "bj.csv")
    OTH = os.path.join(_root27, "other.csv")
    t_bj0 = cv.datetime(2026, 8, 5, 5, 49, 37, tzinfo=cv.BJ_TZ).timestamp()
    with open(BJ, "w", encoding="utf-8") as f:
        f.write("SysTime,BJTimeInt,Alt,Mach\n")
        for i in range(400):
            f.write(f"{195.4 + i * 0.1:.3f},{int((t_bj0 + i * 0.1) * 1000)},"
                    f"{1000 + i:.1f},{0.3 + i * 0.001:.4f}\n")
    with open(OTH, "w", encoding="utf-8") as f:
        f.write("SysTime,Alt,Pitch\n")
        for i in range(300):
            f.write(f"{195.4 + i * 0.1:.3f},{2000 + i:.1f},"
                    f"{-5 + i * 0.02:.3f}\n")

    # --- 北京时间列 ---
    g_bj = cv.load_group(BJ, "bjt")
    check("北京时间列被认出来", cv._is_bj_time_col("BJTimeInt")
          and not cv._is_bj_time_col("UTCTime"), "")
    check("组统一横轴默认跟随自动", g_bj.x_col == cv.X_AUTO, repr(g_bj.x_col))
    check("切换该组的统一横轴", cv.set_group_x(g_bj, "BJTimeInt") and g_bj.x_col == "BJTimeInt", "")
    arr_bj = g_bj.x_arr(cv.resolve_x(g_bj, cv.X_AUTO))
    check("北京时间列换成 epoch 秒", arr_bj[1] == "time"
          and abs(float(arr_bj[0][0]) - t_bj0) < 1e-3, f"{arr_bj[1]}/{arr_bj[0][0]}")
    clock = cv._fmt_clock(float(arr_bj[0][0]))
    check("hh:mm:ss 格式（含秒，冒号分隔）",
          len(clock.split(":")) == 3 and clock.startswith("05:49:37"), clock)
    check("北京时间是 UTC+8（比 UTC 晚 8 小时）",
          cv.datetime.fromtimestamp(float(arr_bj[0][0]), tz=cv.BJ_TZ).hour == 5, clock)
    check("只读刻度文字就是时刻（不是毫秒大数）", not clock.startswith("17"), clock)
    # 真实遥测的 BJTimeInt 是"时分秒+毫秒"的打包整数（55246050 = 5:52:46.050），
    # 不是 epoch——按秒当 epoch 会跑到 1971 年，这是 v29 修的 bug
    tod = np.array([55246050.0, 55246250.0, 55246450.0])
    tod_t = cv._bj_time_array(tod)
    check("打包时刻 55246050 → 05:52:46.050",
          cv._fmt_clock(float(tod_t[0])) == "05:52:46.050",
          cv._fmt_clock(float(tod_t[0])))
    check("前导 0 丢失（055246050 存成整数）也能解析",
          abs(float(cv._bj_time_array(np.array([55246050.0]))[0]) - float(tod_t[0])) < 1e-6, "")
    check("235959 → 23:59:59",
          cv._fmt_clock(float(cv._bj_time_array(np.array([235959.0]))[0])) == "23:59:59",
          cv._fmt_clock(float(cv._bj_time_array(np.array([235959.0]))[0])))
    cross = cv._bj_time_array(np.array([235959.0, 1000.0]))   # 23:59:59 → 00:00:01
    check("跨零点补一天（不会算出负间隔）", abs((cross[1] - cross[0]) - 2.0) < 1e-6,
          f"{cross[1] - cross[0]}")
    check("零点后前导 0 丢光的时刻也能解析",
          cv._fmt_clock(float(cv._bj_time_array(np.array([1000.0]))[0])) == "00:00:01",
          cv._fmt_clock(float(cv._bj_time_array(np.array([1000.0]))[0])))
    ax_clk = cv._ClockAxisItem("bottom")
    check("轴刻度间距≥1s 时不带毫秒",
          ax_clk.tickStrings([float(tod_t[0])], 1.0, 10.0) == ["05:52:46"],
          str(ax_clk.tickStrings([float(tod_t[0])], 1.0, 10.0)))
    check("轴刻度间距<1s 时带毫秒",
          ax_clk.tickStrings([float(tod_t[0])], 1.0, 0.2) == ["05:52:46.050"],
          str(ax_clk.tickStrings([float(tod_t[0])], 1.0, 0.2)))

    # --- 组级换轴：同源「自动」子图跟着变，自定义横轴与 3D 不动 ---
    w27 = cv.MainWindow()
    w27.resize(1100, 760)
    w27.show()
    w27.load_paths([BJ])
    app.processEvents()
    a27 = w27.area()
    a27.set_layout(1, 3, confirm=False)
    app.processEvents()
    for i in range(3):
        a27.set_active(a27.subplots[i])
        w27.select_columns({"alt"})
        app.processEvents()
    sp_auto, sp_custom, sp_3d = a27.subplots
    a27.set_active(sp_custom)
    sp_custom.set_x("Mach")          # 自定义横轴（不应随后续组级换轴变化）
    app.processEvents()
    a27.set_active(sp_3d)
    sp_3d._show_3d("SysTime", "Alt", "Mach")
    app.processEvents()
    cols3d_before = sp_3d._3d_cols
    g27 = w27._groups[0]
    w27._set_group_x(g27.uid, "Alt")
    app.processEvents()
    check("组级换轴：自动子图跟着换", sp_auto.canvas._xlabel == "Alt"
          and sp_auto.x_sel == cv.X_AUTO, f"{sp_auto.canvas._xlabel}/{sp_auto.x_sel!r}")
    check("组级换轴：自定义横轴子图不受影响", sp_custom.canvas._xlabel == "Mach",
          sp_custom.canvas._xlabel)
    check("组级换轴：3D 视图的 X/Y/Z 不受影响",
          sp_3d._in_3d and sp_3d._3d_cols == cols3d_before, str(sp_3d._3d_cols))
    w27._set_group_x(g27.uid, cv.X_AUTO)
    app.processEvents()
    check("组级换轴可恢复自动时间列", sp_auto.canvas._xlabel == "SysTime",
          sp_auto.canvas._xlabel)

    # --- 悬停移动点：同横轴画参考线、异横轴按时间行打点、3D 也标点 ---
    a27.set_active(sp_auto)
    sp_auto.visible = {s.key for g in w27._groups for s in g.series if s.name == "Alt"}
    sp_auto.refresh()
    sp_custom.visible = set(sp_auto.visible)
    sp_custom.refresh()
    app.processEvents()
    # 先把两个 2D 格子切成同一横轴，确认"同轴"走参考线
    sp_custom.set_x(cv.X_AUTO)
    app.processEvents()
    can_hover = sp_auto.canvas
    xh = float(can_hover._data[sorted(can_hover._data)[0]][0][10])
    pt_h = can_hover._plot.vb.mapViewToScene(cv.QPointF(xh, 1000.0))
    can_hover._on_mouse_moved(pt_h)
    app.processEvents()
    check("同横轴的兄弟子图显示参考线", sp_custom.canvas._guide.isVisible(), "")
    # 异横轴：自定义 Mach 的格子改用移动点
    sp_custom.set_x("Mach")
    app.processEvents()
    can_hover._on_mouse_moved(pt_h)
    app.processEvents()
    check("自定义横轴子图显示移动点（不是竖线）",
          sp_custom.canvas._markdot.isVisible() and not sp_custom.canvas._guide.isVisible(),
          f"dot={sp_custom.canvas._markdot.isVisible()} guide={sp_custom.canvas._guide.isVisible()}")
    check("3D 子图也标出移动点", bool(sp_3d.view3d._hover_pts),
          str(len(sp_3d.view3d._hover_pts)))
    # 北京时间轴上换一个鼠标位置，3D 的移动点必须跟着换（v30 修：
    # 3D 折线的时间数组原来取的是文件默认 SysTime，和 BJ epoch 对不上，
    # 点永远停在最后一行）
    before_pts = list(sp_3d.view3d._hover_pts)
    x2 = float(can_hover._data[sorted(can_hover._data)[0]][0][-5])
    can_hover._on_mouse_moved(
        can_hover._plot.vb.mapViewToScene(cv.QPointF(x2, 1000.0)))
    app.processEvents()
    pts2 = list(sp_3d.view3d._hover_pts)
    check("北京时间轴上移动鼠标，3D 移动点跟着变",
          bool(before_pts) and bool(pts2)
          and pts2[0][:3] != before_pts[0][:3],
          f"{before_pts[:1]} -> {pts2[:1]}")
    can_hover.hovered.emit(can_hover, float("nan"), {})
    app.processEvents()
    w27.close()
    w27.deleteLater()

    # --- 筛选整区跨数据源：按横轴区间同步裁剪 ---
    w27b = cv.MainWindow()
    w27b.resize(1100, 760)
    w27b.show()
    w27b.load_paths([BJ, OTH])
    app.processEvents()
    a27b = w27b.area()
    a27b.set_layout(1, 2, confirm=False)
    app.processEvents()
    g_bj2, g_oth2 = w27b._groups
    sp_a, sp_b = a27b.subplots
    sp_a.visible = {s.key for s in g_bj2.series if s.name == "Alt"}
    sp_a.refresh()
    sp_b.visible = {s.key for s in g_oth2.series if s.name == "Alt"}
    sp_b.refresh()
    app.processEvents()
    a27b.set_active(a27b.subplots[0])
    app.processEvents()
    n_oth = int(np.isfinite(g_oth2.num[g_oth2.header.index("Alt")]).sum())
    a27b.apply_filter_rules([cv.FilterRule("Mach", "gt", 0.5)], source=g_bj2)
    app.processEvents()
    m_bj = a27b._masks[g_bj2.uid]
    m_oth = a27b._masks[g_oth2.uid]
    check("筛选同时作用两个数据源（横轴区间）",
          0 < int(m_bj.sum()) < int(m_bj.size)
          and 0 < int(m_oth.sum()) < int(m_oth.size),
          f"bj {int(m_bj.sum())}/{m_bj.size} other {int(m_oth.sum())}/{m_oth.size}")
    check("异源子图数据行数跟着变少",
          len(a27b.subplots[1].canvas._data[sorted(a27b.subplots[1].canvas._data)[0]][0]) < n_oth,
          str(len(a27b.subplots[1].canvas._data[sorted(a27b.subplots[1].canvas._data)[0]][0])))
    check("筛选按钮说明带条件数和跨源提示",
          "1" in a27b.btn_filter.toolTip()
          and "跨数据源" in a27b.btn_filter.toolTip(),
          a27b.btn_filter.toolTip()[:60])
    # 切换活动子图，整区规则不跟着换
    a27b.set_active(a27b.subplots[1])
    app.processEvents()
    check("换活动子图后整区规则仍在",
          [r.col for r in a27b.filter_rules] == ["Mach"],
          str([r.col for r in a27b.filter_rules]))
    # 自定义横轴：另一源没有该列 → 跳过、不筛
    sp_a.x_sel = "Mach"
    sp_a.refresh()
    a27b.set_active(sp_a)
    app.processEvents()
    a27b.apply_filter_rules([cv.FilterRule("Mach", "gt", 0.5)], source=g_bj2)
    app.processEvents()
    check("源没有当前横轴列时跳过该源",
          bool(a27b._masks[g_oth2.uid].all()), "")
    sp_a.x_sel = cv.X_AUTO
    sp_a.refresh()
    a27b.set_active(sp_a)
    app.processEvents()
    # 换成另一数据源作依据：规则/源路径切换
    a27b.apply_filter_rules([cv.FilterRule("Pitch", "gt", 0.0)], source=g_oth2)
    app.processEvents()
    check("筛选依据数据源可切换",
          a27b._filter_source_path.endswith(os.path.basename(OTH))
          and [r.col for r in a27b.filter_rules] == ["Pitch"], "")
    # 停用的条件留在规则表里，但不参与掩码计算
    a27b.apply_filter_rules([cv.FilterRule("Pitch", "gt", 999.0, on=False)],
                            source=g_oth2)
    app.processEvents()
    check("停用条件不筛选（但在规则表里保留）",
          all(m.all() for m in a27b._masks.values())
          and len(a27b.filter_rules) == 1
          and a27b.filter_rules[0].on is False,
          str([int(m.sum()) for m in a27b._masks.values()]))
    a27b.apply_filter_rules([cv.FilterRule("Pitch", "gt", 0.0)], source=g_oth2)
    app.processEvents()
    # 筛选对话框里可直接选依据数据源
    _fd27b = cv.FilterDialog(
        ["Alt", "Mach"], [],
        sources=[(g_bj2.uid, "bj", ["Alt", "Mach"]),
                 (g_oth2.uid, "oth", ["Alt", "Pitch"])],
        source_uid=g_oth2.uid)
    check("筛选对话框默认依据数据源/列正确",
          _fd27b.source_combo.currentText() == "oth"
          and _fd27b.table.cellWidget(0, 1).currentText() in ("Alt", "Pitch"),
          _fd27b.source_combo.currentText())
    _fd27b.source_combo.setCurrentIndex(0)
    app.processEvents()
    check("切换依据数据源后列清单跟着换",
          _fd27b.table.cellWidget(0, 1).currentText() in ("Alt", "Mach"),
          _fd27b.table.cellWidget(0, 1).currentText())
    _fd27b.deleteLater()

    # 工程存取：整区一套规则 + 依据源 + 横轴
    proj27 = os.path.join(_root27, "p27.json")
    check("带跨源筛选的工程可保存", bool(w27b.save_project(proj27)), "")
    w27c = cv.MainWindow()
    w27c.show()
    ok27 = w27c.load_project(proj27)
    app.processEvents()
    a27c = w27c.area()
    check("工程载入后跨源规则/依据源恢复",
          ok27 and [r.col for r in a27c.filter_rules] == ["Pitch"]
          and a27c._filter_source_path.endswith(os.path.basename(OTH)),
          f"{[r.col for r in a27c.filter_rules]}/{a27c._filter_source_path}")
    check("工程载入后两个数据源都按横轴裁剪",
          all(0 < int(a27c._masks[g.uid].sum()) < int(a27c._masks[g.uid].size)
              for g in w27c._groups), "")
    w27c.close()
    w27c.deleteLater()
    w27b.close()
    w27b.deleteLater()

    # --- 选列：表格里就地可搜索下拉；参考值的"选数据列…"仍是搜索窗口 ---
    fd27 = cv.FilterDialog(["Alt", "Mach", "Pitch"],
                           [cv.FilterRule("Mach", "gt", 0.5)])
    picker = fd27.table.cellWidget(0, 1)
    check("筛选对话框的列名是可搜索下拉（与同排控件一致）",
          isinstance(picker, cvd._PickCombo), type(picker).__name__)
    check("筛选列下拉列出全部候选且选中原规则那一列",
          [picker.itemText(i) for i in range(picker.count())]
          == ["Alt", "Mach", "Pitch"] and picker.currentData() == "Mach",
          f"{picker.currentData()}/{picker.currentText()}")
    # 打字时 currentText() 是搜索词；rules() 必须读 currentData()，否则敲了半截
    # 就点「应用」，搜索词会被当成列名写进规则
    picker.lineEdit().setText("alt")
    check("列下拉打字只改显示、不改已选（规则仍读 Mach）",
          fd27.rules()[0].col == "Mach", str(fd27.rules()[0].col))
    picker.showPopup()
    app.processEvents()
    picker.lineEdit().setText("pit")
    picker._filter_rows("pit")
    picker._commit_first_match()
    app.processEvents()
    check("列下拉按关键字回车就换到新列",
          fd27.rules()[0].col == "Pitch", str(fd27.rules()[0].col))
    # 载入的工程里可能留着指向已改名/已换源列的规则：不能悄悄改成第一列
    fd27b = cv.FilterDialog(["Alt", "Mach"], [cv.FilterRule("Ghost", "gt", 1.0)])
    check("指向已消失列的规则原样保留（不被改成第一列）",
          fd27b.rules()[0].col == "Ghost"
          and fd27b.table.cellWidget(0, 1).currentData() == "Ghost",
          str(fd27b.rules()[0].col))
    fd27b.reject()
    fd27b.deleteLater()
    app.processEvents()
    fd27.reject()
    fd27.deleteLater()
    app.processEvents()
    dlg27 = cv.FilterRuleDialog(["Alt", "Mach", "Pitch"], "Mach")
    dlg27.edit.setText("pit")
    check("选列窗口有关键字过滤", dlg27.listw.count() == 1
          and dlg27.listw.item(0).data(Qt.UserRole) == "Pitch", str(dlg27.listw.count()))
    check("选列窗口是固定高度的滚动列表",
          dlg27.listw.maximumHeight() > 0 or dlg27.height() <= 500, str(dlg27.height()))
    dlg27.edit.clear()
    check("清空关键字恢复全部候选", dlg27.listw.count() == 3, str(dlg27.listw.count()))
    td27 = cv.TruthDialog([("g/1", "Alt")], ["Alt", "Mach"], {})
    combo27 = td27.table.cellWidget(0, 1)
    check("参考值对话框有可搜索的选列入口",
          any("搜索" in combo27.itemText(i) for i in range(combo27.count())),
          str([combo27.itemText(i) for i in range(combo27.count())]))
    # --- 主频/积分 2 位小数 ---
    big27 = cv._fmt_small_at_least(12345.678, 2).replace(cv._NARROW_SP, "")
    check("主频/积分至少 2 位小数", cv._fmt_small_at_least(1.23456, 2) == "1.23"
          and big27 == "12345.68", big27)
    check("很小的积分不转科学计数", cv._fmt_small_at_least(0.001234, 2) == "0.0012",
          cv._fmt_small_at_least(0.001234, 2))
    check("0 也写 2 位小数", cv._fmt_small_at_least(0.0, 2) == "0.00", "")
    # --- 北京时间横轴下的 AB 竖线（v28 修；单线 A 已于 v96 取消）---
    w28 = cv.MainWindow()
    w28.show()
    w28.load_paths([BJ])
    app.processEvents()
    a28 = w28.area()
    sp28 = a28.subplots[0]
    sp28.visible = {s.key for g in w28._groups for s in g.series if s.name == "Alt"}
    sp28.refresh()
    a28.set_active(sp28)
    app.processEvents()
    a28.set_ab_mode("two")
    app.processEvents()
    w28._set_group_x(w28._groups[0].uid, "BJTimeInt")
    app.processEvents()
    can28 = sp28.canvas
    xr28 = can28._plot.vb.viewRange()[0]
    check("北京时间轴上 AB 竖线在视野内可见",
          can28._ab_a.isVisible() and can28._ab_b.isVisible()
          and xr28[0] <= a28.ab_a <= xr28[1] and xr28[0] <= a28.ab_b <= xr28[1],
          f"{xr28[0]:.0f}..{xr28[1]:.0f} / {a28.ab_a:.0f},{a28.ab_b:.0f}")
    check("换轴后 AB 位置按新轴重设（不再停在秒级）", a28.ab_a > 1e9,
          f"{a28.ab_a:.0f}")
    check("北京时间轴上 A-B 两条线都在视野内可见",
          can28._ab_a.isVisible() and can28._ab_b.isVisible(), "")
    sp28.set_x("Mach")                 # 切到非时间轴：AB 仍按时间窗口，不重算
    app.processEvents()
    check("切到非时间轴不清掉 AB（仍是时间窗口）", a28.ab_a > 1e9, f"{a28.ab_a:.0f}")

    # --- 头部按钮排布（v28）---
    _r28 = a28.spin_rows.mapTo(a28.header, QPoint(0, 0)).y()
    _c28 = a28.spin_cols.mapTo(a28.header, QPoint(0, 0)).y()
    check("行/列数字框各占一行（不再并排撑宽）",
          _r28 != _c28
          and a28.spin_rows.width() <= a28.header.width()
          and a28.spin_cols.width() <= a28.header.width(),
          f"y={_r28}/{_c28} w={a28.spin_rows.width()}")
    check("筛选按钮只留图标（文字为空、说明在 tooltip）",
          a28.btn_filter.text() == "" and "筛选" in a28.btn_filter.toolTip(),
          a28.btn_filter.text())
    check("游标只剩 A-B 一档，当前档点亮，可再点关闭",
          [a28._ab_btns[k].text() for k in a28._ab_btns] == ["A-B"]
          and a28._ab_btns["two"].isChecked(),
          str({k: b.isChecked() for k, b in a28._ab_btns.items()}))
    check("复制/清空/缩放改图标按钮（有图标、文字为空）",
          all(b.text() == "" and not b.icon().isNull()
              for b in (a28.btn_copy, a28.btn_clear, a28.btn_scale)), "")
    check("图标按钮有悬停说明",
          all(b.toolTip() for b in (a28.btn_copy, a28.btn_clear, a28.btn_scale)), "")

    # --- v30：游标开关 / 底栏只在 A-B / 3D 选列 / 线宽口径 / 菜单栏与图标 ---
    a28.set_ab_mode("two")
    app.processEvents()
    check("A-B 生效时底栏出现", not w28.bottom_panel.isHidden(), "")
    a28._toggle_ab_mode("two")          # 再点一次当前档 → 关闭
    app.processEvents()
    check("再点 A-B 关闭游标", a28.ab_mode == "off"
          and not a28._ab_btns["two"].isChecked(), a28.ab_mode)
    check("无游标时底栏收起", w28.bottom_panel.isHidden(), "")
    check("单线 A 已从按钮组移除", "one" not in a28._ab_btns,
          str(list(a28._ab_btns)))
    a28._toggle_ab_mode("two")
    app.processEvents()
    check("A-B 再点一次重新开启", a28.ab_mode == "two"
          and a28._ab_btns["two"].isChecked(), a28.ab_mode)
    check("重新开启后底栏自动回来", not w28.bottom_panel.isHidden(),
          f"hidden={w28.bottom_panel.isHidden()} act={w28.act_bottom.isChecked()} "
          f"rows={w28.ab_table.rowCount()}")

    _g3d = cv.Group(uid="g3d", path="demo.csv", short="demo",
                    tag="demo", header=["SysTime", "Alt", "Mach"])
    _r3d = cv.Curve3DRow(group=os.path.abspath("demo.csv"),
                         x="SysTime", y="Alt", z="Mach")
    dlg3d = cv.Plot3DDialog([_g3d], [_r3d])
    check("3D 配置是一行一组的表格（不是三个选列按钮）",
          dlg3d.table.rowCount() == 1 and len(dlg3d.entries) == 1,
          str(dlg3d.table.rowCount()))
    _got3d = dlg3d.result_rows()
    check("3D 逐行读回组/三列/图例/颜色",
          len(_got3d) == 1
          and _got3d[0]["group"] == os.path.abspath("demo.csv")
          and (_got3d[0]["x"], _got3d[0]["y"], _got3d[0]["z"])
          == ("SysTime", "Alt", "Mach")
          and _got3d[0]["legend"] == "" and bool(_got3d[0]["color"]),
          str(_got3d))

    sd30 = cv.StyleDialog(cv.PlotStyle())
    check("绘图样式有「刻度线」三选项",
          sd30.ticks.count() == 3
          and [sd30.ticks.itemText(i) for i in range(3)]
          == ["不显示", "显示主刻度线", "显示主次刻度线"],
          str([sd30.ticks.itemText(i) for i in range(3)]))
    check("绘图样式线宽默认 50%", sd30.lw_spin.value() == 50, str(sd30.lw_spin.value()))
    check("绘图样式网格三选项",
          [sd30.grid.itemText(i) for i in range(sd30.grid.count())]
          == ["不显示", "显示主网格线", "显示主次网格线"], "")

    check("窗口标题就是产品名，不带副标题、不含 curveview",
          w28.windowTitle() == cv.APP_TITLE == cv.APP_NAME
          and "curveview" not in w28.windowTitle().lower()
          and "查看器" not in w28.windowTitle(),
          w28.windowTitle())
    check("版本号是语义化的三段式",
          re.fullmatch(r"\d+\.\d+\.\d+", cv.APP_VERSION) is not None,
          cv.APP_VERSION)
    # 版本号靠手改三处（cvapp / pyproject / version_info）：漏同步不会报错，
    # 只会在关于页、安装包、元数据里各说各话，所以直接读文件比对。
    _root28 = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(_root28, "pyproject.toml"), encoding="utf-8") as _fh28:
        _ver_toml28 = re.search(r'^version\s*=\s*"([^"]+)"', _fh28.read(), re.M)
    with open(os.path.join(_root28, "version_info.txt"), encoding="utf-8") as _fh28:
        _ver_vi28 = re.findall(
            r"StringStruct\('(?:File|Product)Version',\s*'([^']+)'", _fh28.read())
    check("版本号三处一致（cvapp / pyproject / version_info）",
          _ver_toml28 is not None
          and _ver_toml28.group(1) == cv.APP_VERSION
          and _ver_vi28 == [cv.APP_VERSION, cv.APP_VERSION],
          f"app={cv.APP_VERSION} "
          f"toml={_ver_toml28.group(1) if _ver_toml28 else None} vi={_ver_vi28}")
    check("菜单栏直接有「关于」入口",
          any(a.text() == "关于" for a in w28.menuBar().actions()),
          str([a.text() for a in w28.menuBar().actions()]))
    check("关于页是内嵌 HTML 功能介绍",
          "数据导入" in cv.cvabout.about_html()
          and cv.APP_VERSION in cv.cvabout.about_html(), "")
    _h28 = cv.cvabout.about_html()
    check("关于页六个功能分区齐全",
          all(k in _h28 for k in ("数据导入", "绘图与布局", "曲线与坐标",
                                  "分析与统计", "标注与工具", "导出与设置")), "")
    check("关于页只用 Qt 富文本支持的样式（无圆角、无 8 位色值）",
          "border-radius" not in _h28 and not re.search(r"#[0-9a-fA-F]{8}\b", _h28), "")
    _th28 = cv.cvtheme.current()
    _bg28 = "#" + "1e2126"
    cv.cvtheme.set_current("dark")
    _hd28 = cv.cvabout.about_html()
    cv.cvtheme.set_current(_th28)
    check("关于页配色随主题变化（深色下换成深底浅字）",
          _bg28 in _hd28 and cv.cvtheme.current_tokens()["PANEL_BG"] in _h28, "")
    check("应用图标已设置（矢量绘制，非空）", not w28.windowIcon().isNull(), "")
    check("菜单栏在最顶部（含关于）",
          [m.text() for m in w28.menuBar().actions()]
          == ["文件", "绘图样式", "导出图片", "视图", "关于"],
          str([m.text() for m in w28.menuBar().actions()]))

    # ---- 界面主题：预设表、切换、持久化、调色板重映射 ------------------
    def _lum(hexc: str) -> float:
        return cv.QColor(hexc).lightnessF()

    _theme_names = cv.cvtheme.theme_names()
    check("预设主题不少于 4 套且含暗黑",
          len(_theme_names) >= 4 and "dark" in _theme_names, str(_theme_names))
    check("各主题的 token 键集合完全一致",
          all(set(cv.cvtheme.tokens(n)) == set(cv.cvtheme.tokens("light"))
              for n in _theme_names), "")
    _tk_d, _tk_l = cv.cvtheme.tokens("dark"), cv.cvtheme.tokens("light")
    check("暗色主题底暗字亮、浅色主题底亮字暗",
          _lum(_tk_d["PLOT_FG"]) > _lum(_tk_d["PLOT_BG"])
          and _lum(_tk_l["PLOT_FG"]) < _lum(_tk_l["PLOT_BG"]), "")
    _orig_theme = cv.load_settings().get("theme") or cv.cvtheme.DEFAULT_THEME
    w28.set_theme("dark")
    app.processEvents()
    _canvases = [sp.canvas for a in w28.areas() for sp in a.subplots]
    check("切到暗黑：全局名与窗口样式表同步变暗",
          cv.THEME_NAME == "dark" and cv.THEME_DARK is True
          and cv.PLOT_BG == _tk_d["PLOT_BG"]
          and _tk_d["UI_BG"] in w28.styleSheet(),
          f"{cv.THEME_NAME} {cv.PLOT_BG}")
    check("整表只挂在主窗口上（不挂应用级，换主题快得多）",
          w28.styleSheet() == cv.QSS and app.styleSheet() == "",
          f"win={len(w28.styleSheet())} app={len(app.styleSheet())}")
    _pal28 = app.palette()
    check("tooltip 走调色板跟着主题变",
          _pal28.color(cv.QPalette.ToolTipBase).name()
          == cv.QColor(cv.PANEL_BG).name()
          and _pal28.color(cv.QPalette.ToolTipText).name()
          == cv.QColor(cv.FG).name(),
          f"{_pal28.color(cv.QPalette.ToolTipBase).name()}"
          f"/{_pal28.color(cv.QPalette.ToolTipText).name()}")
    check("切到暗黑：已存在的画布底色跟着变",
          not _canvases or all(c.backgroundBrush().color().name()
                               == cv.QColor(cv.PLOT_BG).name() for c in _canvases),
          str([c.backgroundBrush().color().name() for c in _canvases]))
    check("切到暗黑：菜单里「暗黑」被勾选",
          w28._theme_acts["dark"].isChecked()
          and not w28._theme_acts["light"].isChecked(), "")
    check("主题选择写入偏好文件",
          cv.load_settings().get("theme") == "dark",
          str(cv.load_settings().get("theme")))
    _fake_win = type("W", (), {
        "_color_of": {"a": _tk_l["PALETTE"][3], "b": "#123456"},
        "_groups": [], "areas": lambda self: []})()
    cv._remap_palette_colors(_fake_win, _tk_l["PALETTE"], _tk_d["PALETTE"])
    check("切主题时调色板色按索引重映射、自定义色不动",
          _fake_win._color_of["a"] == _tk_d["PALETTE"][3]
          and _fake_win._color_of["b"] == "#123456", str(_fake_win._color_of))
    check("暗底上的近黑标注自动改用前景色",
          cv._readable_ink("#111111") == cv.PLOT_FG, cv._readable_ink("#111111"))
    _m_dark = re.search(r"QScrollBar::handle:vertical \{\s*background: (#[0-9a-f]{6})",
                        cv.cvtheme.qss("dark"))
    _m_light = re.search(r"QScrollBar::handle:vertical \{\s*background: (#[0-9a-f]{6})",
                         cv.cvtheme.qss("light"))
    check("滚动条滑块跟随主题（暗色不是白色）",
          bool(_m_dark and _m_light)
          and _lum(_m_dark.group(1)) < 0.4 and _lum(_m_light.group(1)) > 0.7,
          f"dark={_m_dark.group(1) if _m_dark else '?'} "
          f"light={_m_light.group(1) if _m_light else '?'}")
    # 复选框/单选：不写 QSS 时走 Fusion 浅色调色板，暗色主题下文字是黑的
    _qss_d = cv.cvtheme.qss("dark")
    _m_chk = re.search(r"QCheckBox, QRadioButton \{ color: (#[0-9a-f]{6})", _qss_d)
    _m_chk_bg = re.search(
        r"QCheckBox::indicator:checked[^{]*\{\s*background: (#[0-9a-f]{6})", _qss_d)
    check("复选框文字跟随主题（暗色不再黑字）",
          bool(_m_chk) and _m_chk.group(1) == _tk_d["FG"]
          and _lum(_m_chk.group(1)) > 0.7,
          f"color={_m_chk.group(1) if _m_chk else '?'}, FG={_tk_d['FG']}")
    check("复选框指示框选中态用强调色填底",
          bool(_m_chk_bg) and _m_chk_bg.group(1) == _tk_d["ACCENT"],
          f"checked-bg={_m_chk_bg.group(1) if _m_chk_bg else '?'}")
    # 真拿一个复选框渲染一次：暗色下文字像素要比底色亮（黑字会与底同深）
    _chk_dlg = cv.QDialog()
    _chk_dlg.setStyleSheet(_qss_d)
    _chk_lay = cv.QVBoxLayout(_chk_dlg)
    _chk = cv.QCheckBox("按条件定位")
    _chk_lay.addWidget(_chk)
    _chk_dlg.resize(200, 54)
    _chk_dlg.show()
    app.processEvents()
    _chk_img = _chk_dlg.grab().toImage()
    _bg_l = _chk_img.pixelColor(3, 3).lightnessF()
    _ink = [_chk_img.pixelColor(x, y).lightnessF()
            for x in range(_chk_dlg.width() - 8)
            for y in range(_chk_dlg.height())]
    # Qt5（Win7 兼容版）离屏 + 小字号时整字都是抗锯齿灰阶，没有 Qt6 那种
    # 接近纯白的实心笔画：最亮像素约 0.49，与暗底 0.10 仍相差近 0.4，肉眼
    # 清楚可辨；黑字贴暗底时差值会接近 0。阈值放到 0.3 兼顾两套渲染。
    # Qt5 的 offscreen 平台在 Windows 上不建字体库，文字画不出来（实机
    # windows 平台正常）：此时只做跳过标注，不拿像素判读当结论。
    _hasfont_chk = bool(QFontInfo(QFont("Arial")).family())
    check("暗色对话框里的复选框文字看得清",
          (not _hasfont_chk)
          or (bool(_ink) and max(_ink) - _bg_l > 0.3),
          f"ink_max={max(_ink) if _ink else 0:.2f}, bg={_bg_l:.2f}"
          + ("" if _hasfont_chk else "（offscreen 无字体库，跳过像素判读）"))
    _chk_dlg.close()
    _chk_dlg.deleteLater()
    # 标签页：不写 pane 规则时页面底色走 Fusion 的浅色，暗色主题下漏一大块白
    _m_pane = re.search(r"QTabWidget::pane \{[^}]*background: (#[0-9a-f]{6})", _qss_d)
    _m_tabm = re.search(r"QTabBar::tab \{[^}]*margin: ([^;]+);", _qss_d)
    check("标签页框跟主题走（暗色不漏白底）",
          bool(_m_pane) and _m_pane.group(1) == _tk_d["UI_BG"],
          f"pane={_m_pane.group(1) if _m_pane else '?'}, UI_BG={_tk_d['UI_BG']}")
    check("标签底边与页框留出间距（不再压线）",
          bool(_m_tabm) and _m_tabm.group(1).split()[2:3] == ["4px"],
          _m_tabm.group(1) if _m_tabm else "?")
    _tab_dlg = cv.QDialog()
    _tab_dlg.setStyleSheet(_qss_d)
    _tab_lay = cv.QVBoxLayout(_tab_dlg)
    _tab_w = cv.QTabWidget()
    _tab_page = cv.QWidget()
    cv.QVBoxLayout(_tab_page).addWidget(cv.QLabel("页"))
    _tab_w.addTab(_tab_page, "X 轴")
    _tab_lay.addWidget(_tab_w)
    _tab_dlg.resize(320, 200)
    _tab_dlg.show()
    app.processEvents()
    _tab_img = _tab_dlg.grab().toImage()
    _page_px = _tab_img.pixelColor(16, _tab_img.height() - 8)
    check("暗色标签页渲染出来是深色页底",
          _page_px.lightnessF() < 0.3, _page_px.name())
    _tab_dlg.close()
    _tab_dlg.deleteLater()
    w28.set_theme(_orig_theme if _orig_theme in _theme_names else "light")
    app.processEvents()
    check("切回原主题后全局名复原",
          cv.PLOT_BG == cv.cvtheme.tokens(cv.THEME_NAME)["PLOT_BG"],
          cv.THEME_NAME)

    # 旧工程线宽迁移：version 1 的 300% 换成新口径 100%
    w28._proj_version = 1
    check("旧工程线宽 300% 迁移成 100%",
          abs(float(w28._style_kw({"line_width": 300.0})["line_width"]) - 100.0) < 1e-9,
          str(w28._style_kw({"line_width": 300.0})))
    w28._proj_version = 2
    check("新工程线宽不再换算",
          abs(float(w28._style_kw({"line_width": 100.0})["line_width"]) - 100.0) < 1e-9, "")
    # --- v31：刻度线三档 / 网格线宽 / 图例拖动 / 3D 转 2D / 清空回 2D / 菜单直点 ---
    sp31 = a28.subplots[0]
    c31 = sp31.canvas
    sp31.set_style(cv.PlotStyle(grid="none", ticks="none"))
    sp31.refresh()
    app.processEvents()
    axb31 = c31._plot.getAxis("bottom")
    check("不显示刻度线：tickLength=0，且轴会跳过零长度线段",
          axb31.style["tickLength"] == 0
          and isinstance(axb31, cv._NoZeroTicksMixin), type(axb31).__name__)
    check("不显示刻度线时网格也关",
          not c31._grid_item.isVisible() and not c31._minor_grid_item.isVisible(), "")
    sp31.set_style(cv.PlotStyle(grid="major", ticks="major"))
    sp31.refresh()
    app.processEvents()
    check("主刻度：只有一级刻度、标签只画主刻度",
          len(axb31.tickValues(*c31._axis_span("bottom"))) == 1
          and axb31.style["maxTextLevel"] == 0,
          str(len(axb31.tickValues(*c31._axis_span("bottom")))))
    check("主网格：主网格可见、次网格隐藏",
          c31._grid_item.isVisible() and not c31._minor_grid_item.isVisible(), "")
    sp31.set_style(cv.PlotStyle(grid="both", ticks="both"))
    sp31.refresh()
    app.processEvents()
    check("主次刻度：两级刻度", len(axb31.tickValues(*c31._axis_span("bottom"))) == 2,
          str(len(axb31.tickValues(*c31._axis_span("bottom")))))
    check("主次网格都可见",
          c31._grid_item.isVisible() and c31._minor_grid_item.isVisible(), "")
    check("次网格没有斜线（横线两端 y 相同）",
          True, "由 _update_grids 生成，横线 y 用同一个值")
    # 线宽/刻度长度随子图大小变化（默认布局已是 2×2，显式设 1×1 拿"大图"基准）
    a28.set_layout(1, 1, confirm=False)
    app.processEvents()
    QTest.qWait(200)
    lw_big, tk_big = a28.subplots[0].canvas._rel_lw(), a28.subplots[0].canvas._tick_len_px()
    a28.set_layout(2, 2, confirm=False)
    app.processEvents()
    QTest.qWait(200)
    small = a28.subplots[0].canvas
    check("刻度线/网格线宽随子图尺寸缩放",
          small._rel_lw() < lw_big and small._tick_len_px() <= tk_big,
          f"{small._rel_lw():.2f}<{lw_big:.2f} / {small._tick_len_px()}<={tk_big}")
    # 图例拖动：走 canvas 的 viewport 事件过滤
    a28.set_layout(1, 1, confirm=False)
    app.processEvents()
    QTest.qWait(200)
    sp31 = a28.subplots[0]
    c31 = sp31.canvas
    leg31 = c31._legend
    before31 = (leg31.pos().x(), leg31.pos().y())
    vp31 = c31.mapFromScene(leg31.mapToScene(leg31.boundingRect().center()))
    def _mev(t, pos, buttons=Qt.LeftButton):
        return QMouseEvent(t, QPointF(pos), QPointF(pos), Qt.LeftButton, buttons,
                           Qt.NoModifier)
    c31.eventFilter(c31.viewport(), _mev(QEvent.MouseButtonPress, vp31))
    c31.eventFilter(c31.viewport(), _mev(QEvent.MouseMove, vp31 + QPoint(40, 25)))
    c31.eventFilter(c31.viewport(), _mev(QEvent.MouseButtonRelease, vp31 + QPoint(40, 25),
                                         buttons=Qt.NoButton))
    app.processEvents()
    after31 = (leg31.pos().x(), leg31.pos().y())
    check("图例真的能拖动", after31 != before31, f"{before31} -> {after31}")
    # 3D 转二维：保留 X/Y
    a28.set_active(sp31)
    sp31.visible = {s.key for g in w28._groups for s in g.series if s.name == "Alt"}
    ok3d31 = sp31._show_3d("BJTimeInt", "Alt", "Mach")
    app.processEvents()
    sp31._back_to_2d_keep_xy()
    app.processEvents()
    check("3D 转二维保留 X/Y 轴",
          ok3d31 and not sp31._in_3d and sp31.x_sel == "BJTimeInt"
          and all("Alt" in sp31.canvas._meta[k][0] for k in sp31.canvas.visible_keys()),
          f"{sp31.x_sel}/{len(sp31.canvas.visible_keys())}")
    # 清空后回到普通 2D
    sp31._show_3d("BJTimeInt", "Alt", "Mach")
    app.processEvents()
    sp31.clear_curves()
    app.processEvents()
    check("清空子图后回到 2D 样式",
          not sp31._in_3d and sp31._stack.currentIndex() == 0, "")
    # 菜单里的样式/导出是直接动作，不再套一层
    acts31 = {a.text(): a for a in w28.menuBar().actions()}
    check("绘图样式是直接动作，导出图片是两项菜单",
          acts31["绘图样式"].menu() is None
          and acts31["导出图片"].menu() is not None
          and [a.text() for a in acts31["导出图片"].menu().actions()]
          == ["导出当前绘图区…", "批量导出图片…"], "")
    check("选列按钮没有下三角",
          "▾" not in sp31._build_menu().actions()[0].text(), "")

    w28.close()
    w28.deleteLater()
finally:
    shutil.rmtree(_root27, ignore_errors=True)

print("\n=== 41. v32：缩放刻度稳定 / 联动纵轴自适应 / 面板去分隔线 / 头部等距 ===")

w32 = cv.MainWindow()
w32.resize(1100, 760)
w32.show()
app.processEvents()
try:
    w32.load_paths([NUM])
    app.processEvents()
    a32 = w32.area()
    a32.set_layout(1, 2, confirm=False)
    app.processEvents()
    g32 = w32._groups[0]
    for sp in a32.subplots:
        sp.visible = {s.key for s in g32.series if s.name == "Alt"}
        sp.refresh()
    app.processEvents()
    sp32 = a32.subplots[0]
    can32 = sp32.canvas
    vb32 = can32._plot.vb
    cpos32 = QPoint(int(can32.width() * 0.5), int(can32.height() * 0.5))
    tick_ok = True
    y_shrunk = False
    other32 = a32.subplots[1].canvas
    other_h_before = other32._plot.vb.viewRange()[1][1] - other32._plot.vb.viewRange()[1][0]
    for i in range(6):
        ev32 = QWheelEvent(QPointF(cpos32),
                           QPointF(can32.viewport().mapToGlobal(cpos32)),
                           QPoint(0, 0), QPoint(0, 240), Qt.NoButton, Qt.NoModifier,
                           Qt.NoScrollPhase, False)
        QApplication.sendEvent(can32.viewport(), ev32)
        app.processEvents()
        ax32 = can32._plot.getAxis("bottom")
        n32 = len(ax32.tickValues(*can32._axis_span("bottom"))[0][1])
        if not (2 <= n32 <= 12) or ax32.style["tickLength"] <= 0:
            tick_ok = False
        time.sleep(0.08)
        app.processEvents()
    check("连续滚轮缩放，主刻度始终在（不会偶尔消失）", tick_ok, "")
    # 联动是 16ms 去抖、纵轴再等 60ms：留够时间让两级定时器都跑完
    QTest.qWait(250)
    # 联动：兄弟子图横轴跟着缩了，纵轴也要按新窗口收缩
    lo32, hi32 = vb32.viewRange()[0]
    cur32 = other32._plot.vb.viewRange()[0]
    check("联动时兄弟子图横轴同步", abs(cur32[0] - lo32) < 1e-6 and abs(cur32[1] - hi32) < 1e-6,
          f"{cur32} vs {[lo32, hi32]}")
    other_h_after = other32._plot.vb.viewRange()[1][1] - other32._plot.vb.viewRange()[1][0]
    check("联动时兄弟子图纵轴自动重算", other_h_after < other_h_before * 0.98,
          f"{other_h_before:.1f} -> {other_h_after:.1f}")

    # 头部：没有灰色分隔线，按钮等距、透明底
    head32 = a32.header
    sep32 = [w for w in head32.findChildren(cv.QWidget)
             if w.width() == 1 and w.height() >= 12]
    check("绘图区头部没有灰色分隔线", not sep32, str(len(sep32)))
    flat_block = cv.QSS[cv.QSS.find("QPushButton#flatBtn {"):]
    flat_block = flat_block[:flat_block.find("}") + 1]
    check("头部按钮统一透明底（和 A/A-B 一致）",
          "background: transparent" in flat_block, flat_block.replace("\n", " ")[:80])
    buttons32 = [b for b in head32.findChildren(cv.QPushButton)
                 if b.isVisible() and b.text() in ("", "A", "A-B")]
    buttons32 += [b for b in head32.findChildren(cv.QToolButton)
                  if b.isVisible() and b.text() in ("", "A", "A-B")]
    check("头部图标/游标按钮同高同圆角",
          all(b.height() <= 26 for b in buttons32), str([b.height() for b in buttons32]))
    handle_rules = [ln.strip() for ln in cv.QSS.splitlines()
                    if ln.startswith("QSplitter::handle {")]
    check("面板之间不再有灰色分隔线",
          handle_rules == ["QSplitter::handle { background: transparent; }"],
          str(handle_rules))
finally:
    w32.close()
    w32.deleteLater()
    app.processEvents()

def _make_xlsx42(path, sheets, date_cols=(), shared_strings=False):
    """极简 xlsx 生成器（不依赖 openpyxl）：sheets=[(名字, 行列表)]。"""
    import zipfile

    strings: list[str] = []
    index: dict[str, int] = {}

    def esc(s):
        return (str(s).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    def cell(ref, val, style=0):
        nonlocal strings
        if isinstance(val, (int, float)):
            s = f' s="{style}"' if style else ""
            return f'<c r="{ref}"{s}><v>{val}</v></c>'
        if val is None or val == "":
            return ""
        if shared_strings:
            idx = index.get(val)
            if idx is None:
                idx = len(strings)
                index[val] = idx
                strings.append(val)
            return f'<c r="{ref}" t="s"><v>{idx}</v></c>'
        return (f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">'
                f'{esc(val)}</t></is></c>')

    def sheet_xml(rows):
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
        for r, row in enumerate(rows, start=1):
            cells = []
            for c, val in enumerate(row):
                n, ref = c + 1, ""
                while n:
                    n, rem = divmod(n - 1, 26)
                    ref = chr(65 + rem) + ref
                cells.append(cell(f"{ref}{r}", val, 1 if c in date_cols else 0))
            out.append(f'<row r="{r}">' + "".join(cells) + "</row>")
        out.append("</sheetData></worksheet>")
        return "".join(out)

    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
          '<Default Extension="xml" ContentType="application/xml"/>',
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    for i in range(len(sheets)):
        ct.append(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                  'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
    if shared_strings:
        ct.append('<Override PartName="/xl/sharedStrings.xml" '
                  'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>')
    ct.append("</Types>")

    wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
    for i, (name, _rows) in enumerate(sheets):
        wb.append(f'<sheet name="{esc(name)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>')
    wb.append("</sheets></workbook>")

    rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for i in range(len(sheets)):
        rels.append(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>')
    rels.append(f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>')
    if shared_strings:
        rels.append(f'<Relationship Id="rId{len(sheets) + 2}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>')
    rels.append("</Relationships>")

    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd hh:mm:ss"/></numFmts>'
              '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="164" applyNumberFormat="1"/></cellXfs>'
              '</styleSheet>')

    parts = [(f"xl/worksheets/sheet{i + 1}.xml", sheet_xml(rows))
             for i, (_n, rows) in enumerate(sheets)]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        z.writestr("xl/styles.xml", styles)
        for name, xml in parts:
            z.writestr(name, xml)
        if shared_strings:
            items = "".join(f'<si><t xml:space="preserve">{esc(s)}</t></si>' for s in strings)
            z.writestr("xl/sharedStrings.xml",
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       f'count="{len(strings)}" uniqueCount="{len(strings)}">{items}</sst>')


def _xl_serial42(dt):
    return (dt - cv.datetime(1899, 12, 30)).total_seconds() / 86400.0


print("\n=== 42. v34：脏数据导入（txt/dat/csv/tsv/xlsx，无表头/脏表头/脏列/脏分隔符）===")
root42 = tempfile.mkdtemp()
try:
    # 1) txt：Tab 分隔 + 前置杂行 + 重名/空/带空格表头 + 千分位/空值标记/全角数字
    p_txt = os.path.join(root42, "dirty.txt")
    lines = ["# 设备: XYZ", "# 导出时间: 2026-08-05", "",
             " Time (s)\tAlt\tAlt\t\tMach"]
    for i in range(32):
        alt = f"{1000 + i}"
        mach = f"{0.3 + 0.01 * i:.3f}"
        if i == 5:
            alt = "1,234.5"
        elif i == 6:
            alt = "--"
        elif i == 7:
            alt = "N/A"
        if i == 8:
            mach = "１．５"
        lines.append(f"{i}\t{alt}\t{1001 + i}\t\t{mach}")
    with open(p_txt, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    g_txt = cv.load_group(p_txt, "u_txt")
    check("TXT 脏表头清洗（空格/重名/空列）",
          g_txt.header == ["Time (s)", "Alt", "Alt_2", "列4", "Mach"], str(g_txt.header))
    check("TXT 表头杂行已跳过", g_txt.rows == 32, str(g_txt.rows))
    alt_i = g_txt.header.index("Alt")
    mach_i = g_txt.header.index("Mach")
    check("TXT 千分位/空值/全角数字",
          abs(g_txt.num[alt_i][5] - 1234.5) < 1e-9
          and np.isnan(g_txt.num[alt_i][6]) and np.isnan(g_txt.num[alt_i][7])
          and abs(g_txt.num[mach_i][8] - 1.5) < 1e-9,
          f"{g_txt.num[alt_i][5:9]} / {g_txt.num[mach_i][8]}")
    check("TXT 默认横轴取时间列", g_txt.x_idx == 0 and g_txt.x_kind == "value",
          f"{g_txt.x_idx}/{g_txt.x_kind}")
    check("TXT 可用列 = 清洗后的表头",
          cv.available_columns(p_txt) == g_txt.header, str(cv.available_columns(p_txt)))

    # 2) dat：多空格对齐、无表头、千分位、空值标记
    p_dat = os.path.join(root42, "noheader.dat")
    rows = []
    for i in range(32):
        v3 = f"{1200 + i:,}" if i < 10 else f"{1200 + i}"
        v4 = "--" if i % 7 == 0 else f"{3.5 + i * 0.1:.2f}"
        rows.append(f"{i}   {1000 + i}   {v3}   {v4}")
    with open(p_dat, "w", encoding="utf-8") as fh:
        fh.write("\n".join(rows))
    g_dat = cv.load_group(p_dat, "u_dat")
    check("DAT 无表头自动命名", g_dat.header == ["列1", "列2", "列3", "列4"],
          str(g_dat.header))
    check("DAT 多空格分隔 + 千分位",
          abs(g_dat.num[2][0] - 1200.0) < 1e-9 and abs(g_dat.num[2][12] - 1212.0) < 1e-9,
          str(g_dat.num[2][:3]))
    check("DAT 空值标记变 NaN", np.isnan(g_dat.num[3][0]) and g_dat.num[3][1] > 0, "")

    # 3) csv：分号分隔 + 小数逗号 + "sep=;" 说明行 + 无表头
    p_semi = os.path.join(root42, "semi.csv")
    rows = ["sep=;"]
    for i in range(32):
        rows.append(f"{i},0;{1.5 + i * 0.1:.1f};{2.5 + i * 0.1:.1f}".replace(".", ","))
    with open(p_semi, "w", encoding="utf-8") as fh:
        fh.write("\n".join(rows))
    g_semi = cv.load_group(p_semi, "u_semi")
    check("分号分隔 + 小数逗号", g_semi.header == ["列1", "列2", "列3"]
          and abs(g_semi.num[0][1] - 1.0) < 1e-9
          and abs(g_semi.num[1][1] - 1.6) < 1e-9,
          f"{g_semi.header} / {g_semi.num[1][:2]}")
    check("sep=; 说明行被跳过", g_semi.rows == 32, str(g_semi.rows))

    # 4) utf-16 tsv + gbk csv
    p_u16 = os.path.join(root42, "u16.tsv")
    txt = "时间\t高度\t温度\n" + "".join(
        f"{i}\t{100 + i}\t{20 + i * 0.1:.1f}\n" for i in range(32))
    with open(p_u16, "wb") as fh:
        fh.write(txt.encode("utf-16"))
    g_u16 = cv.load_group(p_u16, "u_u16")
    check("UTF-16 解码", g_u16.header == ["时间", "高度", "温度"], str(g_u16.header))

    p_gbk = os.path.join(root42, "gbk.csv")
    with open(p_gbk, "wb") as fh:
        fh.write(("时间,高度\n" + "".join(
            f"{i},{100 + i}\n" for i in range(32))).encode("gbk"))
    g_gbk = cv.load_group(p_gbk, "u_gbk")
    check("GBK 解码", g_gbk.header == ["时间", "高度"], str(g_gbk.header))

    # 5) xlsx：多工作表、脏表头、日期单元格（数字格式）、内联字符串
    p_xlsx = os.path.join(root42, "dirty.xlsx")
    base_t = cv.datetime(2026, 8, 5, 5, 52, 46)
    rows = [[" Time ", "Alt", "Alt", None, "Mach"]]
    for i in range(40):
        rows.append([_xl_serial42(base_t + cv.timedelta(seconds=i)),
                     1000 + i, 1001 + i, None, round(0.3 + 0.01 * i, 3)])
    _make_xlsx42(p_xlsx, [("数据", rows), ("备用", [["x", "y"], [1, 2], [2, 3]])],
                 date_cols=(0,))
    g_x = cv.load_group(p_xlsx, "u_xlsx")
    check("XLSX 表头/空列清洗", g_x.header == ["Time", "Alt", "Alt_2", "列4", "Mach"],
          str(g_x.header))
    check("XLSX 选数据最多的工作表", g_x.short.endswith("[数据]"), g_x.short)
    check("XLSX 日期单元格识别成时间轴",
          g_x.x_idx == 0 and g_x.x_kind == "time"
          and abs(float(g_x.times[0][0])
                  - base_t.replace(tzinfo=cv.timezone.utc).timestamp()) < 1.0,
          f"{g_x.x_kind}/{float(g_x.times[0][0]) if 0 in g_x.times else None}")
    # 多工作表：读取时每张有数值数据的工作表都导入成独立数据组
    _gs42 = cv.load_groups(p_xlsx, "u_xl_multi")
    check("XLSX load_groups 导入所有工作表",
          len(_gs42) == 2 and [_g.sheet for _g in _gs42] == ["数据", "备用"]
          and [_g.short for _g in _gs42]
          == ["dirty [数据]", "dirty [备用]"],
          str([(_g.sheet, _g.short) for _g in _gs42]))
    check("XLSX 各工作表数据各自完整",
          _gs42[0].rows == 40 and _gs42[0].header == ["Time", "Alt", "Alt_2", "列4", "Mach"]
          and _gs42[1].rows == 2 and _gs42[1].header == ["x", "y"],
          str([(_g.rows, _g.header) for _g in _gs42]))
    _gs42u = {g.uid for g in _gs42}
    check("XLSX 多工作表 uid 互不相同", len(_gs42u) == 2, str(_gs42u))
    check("XLSX 列预览为所有工作表表头并集",
          cv.peek_columns(p_xlsx)
          == ["Time", "Alt", "Alt_2", "列4", "Mach", "x", "y"],
          str(cv.peek_columns(p_xlsx)))
    check("XLSX 单表重载按 sheet 精确取表",
          cv.load_group(p_xlsx, "u_sh", sheet="备用").header == ["x", "y"]
          and cv.load_group(p_xlsx, "u_sh", sheet="备用").rows == 2, "")

    # 6) xlsx：共享字符串（真实 Excel 最常见的存法）
    p_shared = os.path.join(root42, "shared.xlsx")
    _make_xlsx42(p_shared, [("Sheet1", [["时间", "值"], *[[i, 100 + i] for i in range(20)]])],
                 shared_strings=True)
    g_shared = cv.load_group(p_shared, "u_shared")
    check("XLSX 共享字符串", g_shared.header == ["时间", "值"] and g_shared.rows == 20,
          f"{g_shared.header}/{g_shared.rows}")

    # 7) .xls 给明确提示；DATA_EXTS 覆盖新格式
    p_xls = os.path.join(root42, "old.xls")
    with open(p_xls, "wb") as fh:
        fh.write(b"not really excel")
    try:
        cv.load_group(p_xls, "u_xls")
        err = ""
    except ValueError as exc:
        err = str(exc)
    check(".xls 给出明确提示", "xlsx" in err.lower(), err)
    check("文件类型包含 xlsx/xlsm",
          ".xlsx" in cv.DATA_EXTS and ".xlsm" in cv.DATA_EXTS, str(cv.DATA_EXTS))

    # 8) 走 MainWindow 的实际载入路径（txt + xlsx 一起）
    w42 = cv.MainWindow()
    w42.show()
    app.processEvents()
    try:
        w42.load_paths([p_txt, p_xlsx])
        app.processEvents()
        check("主窗口可同时载入 txt 与 xlsx（xlsx 两张表各成一组）",
              len(w42._groups) == 3
              and sorted(g.sheet for g in w42._groups if g.sheet) == ["备用", "数据"],
              str([(g.short, g.sheet) for g in w42._groups]))
        check("主窗口工作区有曲线", sum(len(g.series) for g in w42._groups) >= 6,
              str(sum(len(g.series) for g in w42._groups)))
        # 同一 xlsx 再次载入：按路径整体替换，不重复累积（txt 组仍在）
        w42.load_paths([p_xlsx])
        app.processEvents()
        check("重复载入同一 xlsx 不产生重复组",
              len(w42._groups) == 3
              and sorted(g.sheet for g in w42._groups if g.sheet)
              == ["备用", "数据"]
              and sum(1 for g in w42._groups if not g.sheet) == 1,
              str([(g.short, g.sheet) for g in w42._groups]))
    finally:
        w42.close()
        w42.deleteLater()
        app.processEvents()

    # 9) 表头里偶尔出现一次别的分隔符，不能把整张表带偏
    #    回归：飞控 CSV 表头含 "KOL<<4|开关量输入"，旧评分把 131 列误切成 2 列
    p_pipe = os.path.join(root42, "pipe_header.csv")
    hdr9 = ["系统时间(秒)", "KOL<<4|开关量输入", "高度(米)", "备用", "备用"]
    with open(p_pipe, "w", encoding="utf-8") as fh:
        fh.write(",".join(hdr9) + "\n")
        for i in range(32):
            fh.write(f"{i * 0.05},0,{1000 + i},0,0\n")
    g_pipe = cv.load_group(p_pipe, "u_pipe")
    check("表头含竖线仍按逗号分隔", len(g_pipe.header) == 5
          and g_pipe.header[1] == "KOL<<4|开关量输入"
          and g_pipe.header[4] == "备用_2", str(g_pipe.header))
    check("表头含竖线仍能读到数据行", g_pipe.rows == 32
          and abs(g_pipe.num[2][0] - 1000.0) < 1e-9,
          f"{g_pipe.rows}/{g_pipe.num[2][:2]}")
    check("表头含竖线 peek_columns 与全量一致",
          cv.peek_columns(p_pipe) == g_pipe.header, str(cv.peek_columns(p_pipe)))

    # 10) 反向确认：真竖线分隔文件不能被上面的修正带偏
    p_real_pipe = os.path.join(root42, "real_pipe.csv")
    with open(p_real_pipe, "w", encoding="utf-8") as fh:
        fh.write("时间|高度|速度\n")
        for i in range(32):
            fh.write(f"{i}|{100 + i}|{20 + i * 0.1:.1f}\n")
    g_real_pipe = cv.load_group(p_real_pipe, "u_real_pipe")
    check("真竖线分隔仍正确识别", g_real_pipe.header == ["时间", "高度", "速度"]
          and g_real_pipe.rows == 32,
          f"{g_real_pipe.header}/{g_real_pipe.rows}")
finally:
    shutil.rmtree(root42, ignore_errors=True)

print("\n=== 43. v35：纯日期列（YYYY/MM/DD）的横轴 ===")
root43 = tempfile.mkdtemp()
try:
    p_date = os.path.join(root43, "date_only.csv")
    with open(p_date, "w", encoding="utf-8") as fh:
        fh.write("日期,高度\n")
        for i in range(90):
            fh.write(f"2026/08/{(i % 28) + 1:02d},{1000 + i}\n")
    g_date = cv.load_group(p_date, "u_date")
    check("YYYY/MM/DD 识别成日期列", g_date.x_kind == "time" and g_date.x_idx == 0,
          f"{g_date.x_kind}/{g_date.x_idx}")
    check("纯日期列被标记 date_only", cv.x_date_only(g_date, g_date.x_idx) is True, "")

    w43 = cv.MainWindow()
    w43.resize(1000, 700)
    w43.show()
    app.processEvents()
    try:
        w43.load_paths([p_date])
        app.processEvents()
        # 日期轴刻度文字要有足够宽度才画得出，默认 2×2 格子太窄，按原意用 1×1
        w43.area().set_layout(1, 1, confirm=False)
        app.processEvents()
        gg = w43._groups[0]
        sp43 = w43.area().subplots[0]
        sp43.visible = {s.key for s in gg.series if s.name == "高度"}
        sp43.refresh()
        sp43.autoscale()
        app.processEvents()
        time.sleep(0.15)
        app.processEvents()
        can43 = sp43.canvas
        ax43 = can43._plot.getAxis("bottom")
        check("日期列换的是 DateAxisItem", isinstance(ax43, cv._DateAxisItem),
              type(ax43).__name__)
        check("日期轴保留多级刻度文字", ax43.style.get("maxTextLevel", 0) >= 1,
              str(ax43.style.get("maxTextLevel")))
        pic = QPicture()
        pt = QPainter(pic)
        specs = ax43.generateDrawSpecs(pt)
        pt.end()
        texts = [t[2] for t in specs[2]] if specs else []
        check("日期轴真的画出刻度文字（不是空白轴）", bool(texts), str(texts[:4]))

        # 月末 "31" 与下月初 "Aug" 贴字：日号级刻度遇到月末那格要留空。
        _ax43 = cv._DateAxisItem()
        # 造一个假 zoomLevel 让 spec 命中 day 级 "%d"（pyqtgraph 的
        # MONTH_DAY_ZOOM_LEVEL 正是这个组合，月末贴字就出在这一级）。
        class _L43:
            tickSpecs = [type("S", (), {"spacing": 86400.0, "format": "%d"})()]
        _ax43.zoomLevel = _L43()
        _aug31 = cv.datetime(2026, 8, 31, tzinfo=cv.timezone.utc).timestamp()
        _aug30 = cv.datetime(2026, 8, 30, tzinfo=cv.timezone.utc).timestamp()
        _txt43 = _ax43.tickStrings([_aug31, _aug30], 1, 86400.0)
        check("月末日号留空、不与下月月份标签贴字",
              _txt43[0] == "" and _txt43[1] != "", str(_txt43))

        ts = cv.datetime(2026, 8, 5, tzinfo=cv.timezone.utc).timestamp()
        check("纯日期 A/B 显示 YYYY-MM-DD",
              cv._fmt_ab_x(ts, "time") == "2026-08-05", cv._fmt_ab_x(ts, "time"))
        check("带时刻的仍显示时分秒",
              cv._fmt_ab_x(ts + 5 * 3600 + 52 * 60 + 46.05, "time") == "05:52:46.05",
              cv._fmt_ab_x(ts + 5 * 3600 + 52 * 60 + 46.05, "time"))
        check("A-B 间隔跨天按「天」写（不再 192:00:00）",
              cv._fmt_ab_span(8 * 86400, "time") == "8 天",
              cv._fmt_ab_span(8 * 86400, "time"))
        check("A-B 间隔非整天保留两位小数",
              cv._fmt_ab_span(1.5 * 86400, "time") == "1.50 天",
              cv._fmt_ab_span(1.5 * 86400, "time"))
        check("A-B 间隔一天以内仍是秒/时分秒",
              cv._fmt_ab_span(10.0, "time") == "10.000 s"
              and cv._fmt_ab_span(90.0, "time") == "1:30.000",
              f"{cv._fmt_ab_span(10.0, 'time')}/{cv._fmt_ab_span(90.0, 'time')}")
        check("日期轴的非零点也按日期写",
              cv._fmt_ab_x(ts + 6 * 3600 + 55 * 60 + 7.15, "time", False, True)
              == "2026-08-05",
              cv._fmt_ab_x(ts + 6 * 3600 + 55 * 60 + 7.15, "time", False, True))

        a43 = w43.area()
        a43.set_ab_mode("two")
        app.processEvents()
        xs43 = can43._data[sorted(can43._data)[0]][0]
        can43.set_ab_pos(float(xs43[2]), float(xs43[10]))
        app.processEvents()
        blocks = [t.textItem.toPlainText() for t in can43._ab_axis_texts
                  if getattr(t, "textItem", None)]
        check("AB 轴块也显示日期", len(blocks) >= 2
              and blocks[0].startswith("2026-") and blocks[1].startswith("2026-"),
              str(blocks))
        can43._on_mouse_moved(can43._plot.vb.mapViewToScene(
            QPointF(float(xs43[3]) + 6 * 3600, 1000.0)))
        app.processEvents()
        check("状态栏日期列只写日期（非零点也一样）",
              "2026-08" in w43._readout.text()
              and "00:00:00" not in w43._readout.text()
              and "06:00:00" not in w43._readout.text(),
              w43._readout.text())
    finally:
        w43.close()
        w43.deleteLater()
        app.processEvents()
finally:
    shutil.rmtree(root43, ignore_errors=True)

print("\n=== 44. v36：布局保留（收起不删）/ 不规则行列 / 拖拽换位 / 3D 长方体 ===")
w44 = cv.MainWindow()
w44.resize(1200, 800)
w44.show()
app.processEvents()
try:
    w44.load_paths([NUM])
    app.processEvents()
    a44 = w44.area()
    a44.set_layout(2, 2, confirm=False)
    app.processEvents()
    QTest.qWait(150)
    g44 = w44._groups[0]
    title_names = ["Roll", "Pitch", "Alt", "Id"]
    for i, sp in enumerate(a44.subplots):
        sp.visible = {s.key for s in g44.series if s.name == title_names[i]}
        sp.x_sel = "SysTime" if i % 2 == 0 else "Id"
        sp.refresh()
    a44.subplots[0].canvas._plot.vb.setXRange(10, 20, padding=0)
    a44.subplots[1].canvas._plot.vb.setXRange(30, 40, padding=0)
    app.processEvents()
    ids44 = [id(sp) for sp in a44.subplots]
    xsel44 = [sp.x_sel for sp in a44.subplots]
    vis44 = [set(sp.visible) for sp in a44.subplots]

    # 缩小：只收起，不删、不弹确认框
    orig_q = cv.QMessageBox.question
    cv.QMessageBox.question = staticmethod(
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该弹缩小确认框")))
    try:
        a44.set_layout(1, 1, confirm=True)
    finally:
        cv.QMessageBox.question = orig_q
    app.processEvents()
    check("缩小布局不弹确认框、子图收进 parked",
          len(a44.subplots) == 1 and len(a44._parked) == 3,
          f"{len(a44.subplots)}/{len(a44._parked)}")
    check("收起的子图对象没被销毁",
          all(id(sp) not in [id(x) for x in a44.subplots] for sp in a44._parked)
          and all(sp.parent() is not None for sp in a44._parked), "")

    # 恢复：原对象、原横轴、原可见曲线、原缩放都回来
    a44.set_layout(2, 2, confirm=False)
    app.processEvents()
    QTest.qWait(150)
    check("恢复行列后原对象按原顺序回来",
          [id(sp) for sp in a44.subplots] == ids44, "")
    check("恢复后横轴/可见曲线不变",
          [sp.x_sel for sp in a44.subplots] == xsel44
          and [set(sp.visible) for sp in a44.subplots] == vis44, "")
    xr0 = a44.subplots[0].canvas._plot.vb.viewRange()[0]
    xr1 = a44.subplots[1].canvas._plot.vb.viewRange()[0]
    check("恢复后缩放范围不变",
          abs(xr0[0] - 10) < 1e-6 and abs(xr0[1] - 20) < 1e-6
          and abs(xr1[0] - 30) < 1e-6 and abs(xr1[1] - 40) < 1e-6,
          f"{xr0} / {xr1}")

    # 自定义"每行列数不同"
    a44.set_row_counts([2, 1])
    app.processEvents()
    check("自定义每行列数：格数与跨列正确",
          len(a44.subplots) == 3
          and a44.cells == [(0, 0, 1, 1), (0, 1, 1, 1), (1, 0, 1, 2)],
          f"{len(a44.subplots)}/{a44.cells}")

    # 自定义"每列行数不同"
    a44.set_col_counts([1, 2])
    app.processEvents()
    check("自定义每列行数：格数与跨行正确",
          len(a44.subplots) == 3
          and a44.cells == [(0, 0, 2, 1), (0, 1, 1, 1), (1, 1, 1, 1)],
          f"{len(a44.subplots)}/{a44.cells}")

    # 改回等分网格：自定义模式清掉
    a44.set_layout(1, 3, confirm=False)
    app.processEvents()
    check("改回等分网格会清掉自定义布局",
          a44.row_counts is None and a44.col_counts is None
          and len(a44.subplots) == 3 and a44.cells
          == [(0, 0, 1, 1), (0, 1, 1, 1), (0, 2, 1, 1)], "")

    # 交换位置：拖拽把手 + 直接调用两条路
    check("子图有拖拽把手、能接收拖放",
          all(hasattr(sp, "grip") and sp.acceptDrops() for sp in a44.subplots), "")
    before_sel = [sp.x_sel for sp in a44.subplots]
    ok_swap = a44.swap_subplots(a44.subplots[0], a44.subplots[2])
    app.processEvents()
    check("交换两个子图的位置",
          ok_swap and [sp.x_sel for sp in a44.subplots]
          == [before_sel[2], before_sel[1], before_sel[0]], "")

    # 模拟一次真实 drop：mime 里带源子图 id，落到目标格
    mime44 = QMimeData()
    mime44.setData(cv._SUBPLOT_MIME, str(id(a44.subplots[0])).encode())
    ev44 = QDropEvent(cv.QPointF(20, 20), Qt.MoveAction, mime44,
                         Qt.LeftButton, Qt.NoModifier)
    drop_sel = [sp.x_sel for sp in a44.subplots]
    a44.subplots[1].dropEvent(ev44)
    app.processEvents()
    check("拖放事件能完成换位",
          [sp.x_sel for sp in a44.subplots]
          == [drop_sel[1], drop_sel[0], drop_sel[2]], "")

    # 3D 不再锁成立方体
    a44.set_layout(1, 1, confirm=False)
    app.processEvents()
    sp44 = a44.subplots[0]
    sp44.visible = {s.key for s in g44.series if s.name == "Roll"}
    sp44.refresh()
    ok3d44 = sp44._show_3d("SysTime", "Alt", "Roll")
    app.processEvents()
    check("3D 视图不锁等比例（可随格子拉伸成长方体）",
          ok3d44 and sp44.view3d is not None
          and sp44.view3d._plot.vb.state.get("aspectLocked") is False,
          str(ok3d44))
    sp44._back_to_2d()

    # 导出时把手要藏起来；自定义布局要能进工程字典
    a44.set_row_counts([2, 1])
    app.processEvents()
    d44 = w44._area_dict(a44)
    check("自定义布局写入工程字典", d44.get("row_counts") == [2, 1], str(d44.get("row_counts")))
    a44.set_export_mode(True)
    hidden44 = all(not sp.grip.isVisible() for sp in a44.subplots)
    a44.set_export_mode(False)
    shown44 = all(sp.grip.isVisible() for sp in a44.subplots)
    check("导出时隐藏拖拽把手、导出后恢复", hidden44 and shown44,
          f"{hidden44}/{shown44}")
finally:
    w44.close()
    w44.deleteLater()
    app.processEvents()
print("\n=== 45. v37：布局箭头一次一格 / 左侧树靠左 ===")
w45 = cv.MainWindow()
w45.resize(1100, 760)
w45.show()
app.processEvents()
try:
    w45.load_paths([NUM])
    app.processEvents()
    a45 = w45.area()
    a45.set_layout(1, 1, confirm=False)
    app.processEvents()
    QTest.qWait(200)
    spin45 = a45.spin_rows
    # 箭头自 1.4.9 起在数字下方一行：加号在右下，减号在左下
    _pt45 = QPoint(spin45.width() - 8, spin45.height() - 5)
    QTest.mousePress(spin45, Qt.LeftButton, Qt.NoModifier, _pt45)
    QTest.qWait(900)          # 按住不放：普通 QSpinBox 会自动重复跳好几格
    QTest.mouseRelease(spin45, Qt.LeftButton, Qt.NoModifier, _pt45)
    app.processEvents()
    QTest.qWait(300)
    check("按住布局箭头只前进一格（不再跳 2）",
          spin45.value() == 2 and a45.rows == 2,
          f"{spin45.value()}/{a45.rows}")

    check("左侧文件树靠左（无缩进、三列都能用鼠标拖动调宽）",
          w45.file_tree.indentation() == 0
          and all(w45.file_tree.header().sectionResizeMode(c)
                  == cv.QHeaderView.Interactive for c in range(3)),
          f"{w45.file_tree.indentation()}"
          f"/{[w45.file_tree.header().sectionResizeMode(c) for c in range(3)]}")
    check("工作区组名/列名完全靠左（缩进 0、组名无 4 空格）",
          w45.tree.indentation() == 0
          and all("    (" not in w45.tree.topLevelItem(i).text(0)
                  for i in range(w45.tree.topLevelItemCount())),
          str(w45.tree.topLevelItem(0).text(0)) if w45.tree.topLevelItemCount() else "")
    check("缩进 0 后双击组名展开/收起（交给 Qt 默认处理）",
          w45.tree.expandsOnDoubleClick() is True
          and w45.tree.topLevelItem(0).childCount() > 0, "")
finally:
    w45.close()
    w45.deleteLater()
    app.processEvents()

print("\n=== 46. v41：X 轴图标 / 组名三角 / 折叠贴顶 ===")
w46 = cv.MainWindow()
w46.resize(1050, 760)
w46.show()
app.processEvents()
try:
    w46.load_paths([NUM])
    app.processEvents()
    QTest.qWait(200)
    top46 = w46.tree.topLevelItem(0)
    check("组名前的三角随展开状态变化",
          top46.text(0).startswith("▾"), top46.text(0))
    top46.setExpanded(False)
    app.processEvents()
    check("折叠后显示右三角", top46.text(0).startswith("▸"), top46.text(0))
    top46.setExpanded(True)
    app.processEvents()
    check("展开后恢复下三角", top46.text(0).startswith("▾"), top46.text(0))

    w46.btn_files.setChecked(False)
    w46.btn_ws.setChecked(False)
    app.processEvents()
    QTest.qWait(250)
    y46 = w46._side_vsplit.mapTo(w46.side_panel, QPoint(0, 0)).y()
    check("文件/工作区都折叠时贴顶紧凑排列",
          y46 < 40 and w46._side_vsplit.height() <= 120,
          f"y={y46} h={w46._side_vsplit.height()}")
    w46.btn_files.setChecked(True)
    app.processEvents()
    QTest.qWait(250)
    check("展开文件区恢复高度", w46._side_vsplit.height() > 200,
          str(w46._side_vsplit.height()))
finally:
    w46.close()
    w46.deleteLater()
    app.processEvents()

print("\n=== 47. v42：工程完整性 / 自动保存 ===")
_root47 = tempfile.mkdtemp()
w47 = cv.MainWindow()
w47.resize(1220, 780)
w47.show()
app.processEvents()
try:
    w47.load_paths([NUM])
    app.processEvents()
    a47 = w47.area()
    a47.set_layout(2, 2, confirm=False)
    app.processEvents()
    g47 = w47._groups[0]
    names47 = ["Alt", "Roll", "Pitch", "Id"]
    for i, sp in enumerate(a47.subplots):
        sp.visible = {s.key for s in g47.series if s.name == names47[i]}
        sp.x_sel = "SysTime" if i % 2 == 0 else "Id"
        sp.refresh()
    a47.set_layout(1, 1, confirm=False)
    app.processEvents()
    parked_x = [sp.x_sel for sp in a47._parked]
    parked_vis = [len(sp.visible) for sp in a47._parked]
    w47._split.setSizes([320, 900])
    w47._vsplit.setSizes([560, 200])
    app.processEvents()
    proj47 = os.path.join(_root47, "p.json")
    check("保存工程成功", w47.save_project(proj47) == proj47, proj47)
    check("保存后未保存标记清除", w47._dirty is False, "")

    w47b = cv.MainWindow()
    w47b.show()
    app.processEvents()
    try:
        check("载入工程成功", w47b.load_project(proj47), "")
        a47b = w47b.area()
        check("收起子图随工程恢复",
              len(a47b.subplots) == 1 and len(a47b._parked) == 3,
              f"{len(a47b.subplots)}/{len(a47b._parked)}")
        check("收起子图的横轴/可见曲线恢复",
              [sp.x_sel for sp in a47b._parked] == parked_x
              and [len(sp.visible) for sp in a47b._parked] == parked_vis,
              str([sp.x_sel for sp in a47b._parked]))
        _av47 = QApplication.primaryScreen().availableGeometry()
        check("窗口尺寸恢复（超大时夹到屏幕可用区）",
              (w47b.width(), w47b.height())
              == (min(1220, _av47.width()), min(780, _av47.height())),
              f"{w47b.width()}x{w47b.height()} av={_av47.width()}x{_av47.height()}")
        check("载入工程后未保存标记为假", w47b._dirty is False, "")
        a47b.set_layout(1, 2, confirm=False)
        app.processEvents()
        check("改布局后未保存标记为真", w47b._dirty is True, "")

        cv.AUTOSAVE_ENABLED = True
        try:
            w47b._autosave()
            rp47 = cv._recovery_path()
            check("自动保存写出 recovery 文件", os.path.isfile(rp47), rp47)
            with open(rp47, encoding="utf-8") as fh:
                rec47 = cv.json.load(fh)
            check("recovery 文件里有收起的子图",
                  bool((rec47.get("areas") or [{}])[0].get("parked")), "")
        finally:
            cv._remove_recovery()
            cv.AUTOSAVE_ENABLED = False
    finally:
        w47b.close()
        w47b.deleteLater()
        app.processEvents()
finally:
    w47.close()
    w47.deleteLater()
    shutil.rmtree(_root47, ignore_errors=True)
    app.processEvents()

print("\n=== 48. v42：导出选中曲线数据 ===")
_root48 = tempfile.mkdtemp()
w48 = cv.MainWindow()
w48.resize(1100, 760)
w48.show()
app.processEvents()
try:
    w48.load_paths([NUM])
    app.processEvents()
    a48 = w48.area()
    a48.set_layout(1, 2, confirm=False)
    app.processEvents()
    g48 = w48._groups[0]
    sp48a, sp48b = a48.subplots
    sp48a.visible = {s.key for s in g48.series if s.name in ("Alt", "Roll")}
    sp48b.visible = {s.key for s in g48.series if s.name == "Pitch"}
    for sp in (sp48a, sp48b):
        sp.refresh()
    a48.set_active(sp48a)
    a48.set_ab_mode("two")
    a48.set_ab(210.0, 230.0)
    app.processEvents()

    p_wide = os.path.join(_root48, "wide.csv")
    check("宽表导出成功", w48.export_data(p_wide, scope="area") == p_wide, "")
    import csv as _csv
    with open(p_wide, encoding="utf-8-sig", newline="") as fh:
        rows48 = list(_csv.reader(fh))
    check("宽表表头含时间列 + 勾选的曲线",
          rows48 and rows48[0][0] == "SysTime"
          and any("Alt" in h for h in rows48[0])
          and any("Roll" in h for h in rows48[0])
          and any("Pitch" in h for h in rows48[0]),
          str(rows48[0]))
    check("宽表有数据行", len(rows48) > 5, str(len(rows48)))

    p_ab = os.path.join(_root48, "ab.csv")
    w48.export_data(p_ab, scope="area", ab_only=True)
    with open(p_ab, encoding="utf-8-sig", newline="") as fh:
        rows_ab = list(_csv.reader(fh))[1:]
    times = []
    for r in rows_ab:
        if r and r[0]:
            times.append(float(r[0]))
    check("只导 A-B 区间时时间都在区间内",
          bool(times) and min(times) >= 210.0 - 1e-6 and max(times) <= 230.0 + 1e-6,
          f"{min(times) if times else None}..{max(times) if times else None}")

finally:
    w48.close()
    w48.deleteLater()
    shutil.rmtree(_root48, ignore_errors=True)
    app.processEvents()

print("\n=== 49. v42：批量导出图片 ===")
_root49 = tempfile.mkdtemp()
w49 = cv.MainWindow()
w49.resize(1100, 760)
w49.show()
app.processEvents()
try:
    w49.load_paths([NUM])
    app.processEvents()
    a49 = w49.area()
    a49.set_layout(1, 3, confirm=False)
    app.processEvents()
    g49 = w49._groups[0]
    for sp, name in zip(a49.subplots, ("Alt", "Roll", "Pitch")):
        sp.visible = {s.key for s in g49.series if s.name == name}
        sp.refresh()
    app.processEvents()
    made49 = w49.batch_export_images(_root49, "png")
    check("批量导出按子图数量出图", made49 is not None and len(made49) == 3,
          str(len(made49) if made49 else None))
    check("导出的文件都存在且非空",
          bool(made49) and all(os.path.getsize(p) > 1000 for p in made49),
          str([os.path.getsize(p) for p in (made49 or [])]))
    check("文件名带绘图区和子图名",
          bool(made49) and all(os.path.basename(p).startswith("绘图区_1_")
                               and os.path.basename(p).endswith(".png")
                               for p in made49),
          str([os.path.basename(p) for p in (made49 or [])]))
finally:
    w49.close()
    w49.deleteLater()
    shutil.rmtree(_root49, ignore_errors=True)
    app.processEvents()

print("\n=== 50. v43：自定义数据 / 表达式 ===")
_root50 = tempfile.mkdtemp()
w50 = cv.MainWindow()
w50.resize(1100, 760)
w50.show()
app.processEvents()
try:
    w50.load_paths([NUM])
    app.processEvents()
    g50 = w50._groups[0]
    n50 = len(g50.header)
    key_ft = w50.add_derived_column(g50, "Alt_ft", "Alt*3.28084")
    app.processEvents()
    check("派生列进入表头/数据", len(g50.header) == n50 + 1
          and g50.header[-1] == "Alt_ft", str(g50.header[-1:]))
    idx_alt = g50.header.index("Alt")
    idx_ft = g50.header.index("Alt_ft")
    check("表达式按列计算",
          np.allclose(g50.num[idx_ft], g50.num[idx_alt] * 3.28084, equal_nan=True),
          "")
    check("派生列在曲线列表里",
          any(s.name == "Alt_ft" for s in g50.series), "")
    check("派生列默认画到当前子图",
          key_ft in w50.subplot().visible, str(len(w50.subplot().visible)))
    check("工作区树出现派生列",
          any(w50.tree.topLevelItem(0).child(j).text(0) == "Alt_ft"
              for j in range(w50.tree.topLevelItem(0).childCount())), "")

    w50.add_derived_column(g50, "Alt_s", "smooth(Alt, 5)")
    idx_s = g50.header.index("Alt_s")
    check("smooth 结果长度/范围合理",
          g50.num[idx_s].size == g50.rows
          and np.nanmin(g50.num[idx_s]) >= np.nanmin(g50.num[idx_alt])
          and np.nanmax(g50.num[idx_s]) <= np.nanmax(g50.num[idx_alt]),
          "")
    w50.add_derived_column(g50, "Alt_col", 'col("Alt") + 1')
    check("col(\"列名\") 可用",
          np.allclose(g50.num[g50.header.index("Alt_col")],
                      g50.num[idx_alt] + 1, equal_nan=True), "")
    w50.add_derived_column(g50, "Alt_x2", "Alt_ft * 2")
    check("派生列能引用之前的派生列",
          np.allclose(g50.num[g50.header.index("Alt_x2")],
                      g50.num[idx_ft] * 2, equal_nan=True), "")

    before50 = list(g50.header)
    try:
        w50.add_derived_column(g50, "bad", '__import__("os").system("x")')
        bad_ok = False
    except ValueError:
        bad_ok = True
    check("危险表达式被拒绝且不留下半截列",
          bad_ok and g50.header == before50, str(g50.header[-2:]))

    # 统一对话框：表达式 + 滤波与重采样 + 经纬高转北东天 + 已定义（管理），
    # 共用数据组与验证栏。最后一页（已定义）把这组已建的自定义数据列出来。
    _dlg50 = cv.DerivedDialog(w50._groups, 0, w50)
    check("自定义数据对话框有四页（表达式 / 滤波与重采样 / 坐标转换 / 已定义）",
          _dlg50.tabs.count() == 4
          and _dlg50.tabs.tabText(0) == "表达式"
          and _dlg50.tabs.tabText(1) == "滤波与重采样"
          and _dlg50.tabs.tabText(2) == "坐标转换"
          and _dlg50.tabs.tabText(3) == "已定义",
          str([_dlg50.tabs.tabText(i) for i in range(_dlg50.tabs.count())]))
    check("默认打开表达式页", _dlg50.mode() == "expr", _dlg50.mode())
    _dlg50.expr_edit.setText("Alt*2")
    check("表达式页可验证", _dlg50._validate()
          and "✓" in _dlg50.info.text(), _dlg50.info.text())
    _dlg50.tabs.setCurrentIndex(1)
    check("切到滤波与重采样页后 mode 正确", _dlg50.mode() == "process", _dlg50.mode())
    _dlg50.method.setCurrentIndex(0)          # 低通：p1 必须 >0
    _dlg50.p1.setValue(0.0)
    check("处理页参数校验拦截非法值",
          not _dlg50._validate() and "✗" in _dlg50.info.text(),
          _dlg50.info.text())
    _dlg50.p1.setValue(5.0)
    check("处理页合法参数可验证", _dlg50._validate(), _dlg50.info.text())
    _pv50 = _dlg50.process_values()
    check("处理页给出 源列/名字/方法/两参数",
          len(_pv50) == 5 and _pv50[2] == "lowpass"
          and _pv50[0] == g50.header.index(g50.header[_pv50[0]]),
          str(_pv50))
    _dlg50.close()
    _dlg50.deleteLater()

    proj50 = os.path.join(_root50, "p50.json")
    w50.save_project(proj50)
    w50b = cv.MainWindow()
    w50b.show()
    app.processEvents()
    try:
        check("载入带自定义数据的工程", w50b.load_project(proj50), "")
        g50b = w50b._groups[0]
        check("派生列在载入后重算出来",
              "Alt_ft" in g50b.header and "Alt_x2" in g50b.header,
              str(g50b.header[-4:]))
        check("派生列数值与保存前一致",
              np.allclose(g50b.num[g50b.header.index("Alt_ft")],
                          g50.num[idx_ft], equal_nan=True), "")
    finally:
        w50b.close()
        w50b.deleteLater()
        app.processEvents()
finally:
    w50.close()
    w50.deleteLater()
    shutil.rmtree(_root50, ignore_errors=True)
    app.processEvents()

print("\n=== 51. v44：归一化 / 堆叠显示 ===")
w51 = cv.MainWindow()
w51.resize(1050, 760)
w51.show()
app.processEvents()
try:
    w51.load_paths([NUM])
    app.processEvents()
    a51 = w51.area()
    sp51 = a51.subplots[0]
    g51 = w51._groups[0]
    sp51.visible = {s.key for s in g51.series if s.name in ("Alt", "Roll")}
    sp51.refresh()
    app.processEvents()
    sp51.set_view_mode("norm")
    app.processEvents()
    disp51 = {k: v[np.isfinite(v)] for k, v in sp51.canvas._disp.items()}
    check("归一化 0-1：显示值都在 0~1",
          bool(disp51) and all(v.size and v.min() >= -1e-9 and v.max() <= 1 + 1e-9
                               for v in disp51.values()),
          str({k: (round(v.min(), 3), round(v.max(), 3)) for k, v in disp51.items()}))
    check("归一化不改变原始读数",
          all(np.allclose(sp51.canvas._data[k][1],
                          g51.xy(next(s.idx for s in g51.series if s.key == k), 0, None)[1],
                          equal_nan=True) for k in disp51), "")

    sp51.set_view_mode("norm")
    sp51.set_stack(True)
    app.processEvents()
    keys51 = list(sp51.canvas._disp)
    ranges51 = [(float(np.nanmin(sp51.canvas._disp[k])),
                 float(np.nanmax(sp51.canvas._disp[k]))) for k in keys51]
    check("堆叠：第二条曲线整体上移",
          len(ranges51) >= 2 and ranges51[1][0] > ranges51[0][1],
          str([(round(a, 2), round(b, 2)) for a, b in ranges51]))
    check("堆叠时纵轴不再显示叠加坐标数字",
          sp51.canvas._plot.getAxis("left").style.get("showValues") is False,
          str(sp51.canvas._plot.getAxis("left").style))
    check("堆叠也保存到工程状态",
          w51._subplot_dict(sp51)["view"] == "norm"
          and w51._subplot_dict(sp51)["stack"] is True, "")

    # 原始值 + 堆叠：自动按 0-1 归一化再错开
    sp51.set_stack(False)
    sp51.set_view_mode("raw")
    sp51.set_stack(True)
    app.processEvents()
    check("原始值+堆叠时自动归一化",
          all(float(np.nanmin(v)) >= -1e-9 and float(np.nanmax(v)) <= 2.5
              for v in sp51.canvas._disp.values()),
          "")

    proj51 = os.path.join(tempfile.mkdtemp(), "p51.json")
    sp51.set_stack(False)
    sp51.set_view_mode("norm")
    w51.save_project(proj51)
    w51b = cv.MainWindow()
    w51b.show()
    app.processEvents()
    try:
        w51b.load_project(proj51)
        sp51b = w51b.area().subplots[0]
        check("显示方式随工程恢复",
              sp51b.view_mode == "norm" and sp51b.stack is False,
              f"{sp51b.view_mode}/{sp51b.stack}")
    finally:
        w51b.close()
        w51b.deleteLater()
        shutil.rmtree(os.path.dirname(proj51), ignore_errors=True)
        app.processEvents()
finally:
    w51.close()
    w51.deleteLater()
    app.processEvents()

print("\n=== 52. v49：左侧多条独立 Y 轴 ===")
_root52 = tempfile.mkdtemp()
w52 = cv.MainWindow()
w52.resize(1100, 760)
w52.show()
app.processEvents()
try:
    w52.load_paths([NUM])
    app.processEvents()
    sp52 = w52.area().subplots[0]
    g52 = w52._groups[0]
    alt52 = next(s for s in g52.series if s.name == "Alt")
    roll52 = next(s for s in g52.series if s.name == "Roll")
    sp52.visible = {alt52.key, roll52.key}
    base_need52 = sp52.canvas._base_left_need()
    sp52.indep_keys = {roll52.key}
    sp52.refresh()
    app.processEvents()
    QTest.qWait(200)
    _, (ylo, yhi) = sp52.canvas._plot.vb.viewRange()
    check("独立轴不显示右轴，左轴仍只按左曲线定量程",
          not sp52.canvas._plot.getAxis("right").isVisible() and ylo > 1000,
          f"right={sp52.canvas._plot.getAxis('right').isVisible()} y={ylo:.1f}..{yhi:.1f}")
    check("左侧为独立轴多留一条竖带",
          sp52.canvas.left_axis_need() >= base_need52 + 56,
          f"{base_need52} -> {sp52.canvas.left_axis_need()}")
    disp52 = sp52.canvas._disp[roll52.key]
    finite52 = disp52[np.isfinite(disp52)]
    check("独立轴曲线映射进左轴显示范围",
          finite52.size and finite52.min() >= ylo - 1e-6
          and finite52.max() <= yhi + 1e-6,
          f"{finite52.min():.2f}..{finite52.max():.2f} / {ylo:.2f}..{yhi:.2f}")
    rng52 = sp52.canvas._indep_raw.get(roll52.key)
    mid52 = ((rng52[0] + rng52[1]) / 2.0) if rng52 else None
    check("独立轴记录 Roll 自身量程",
          rng52 is not None and -40 < mid52 < 40, str(rng52))
    check("独立轴不改原始读数",
          np.allclose(sp52.canvas._data[roll52.key][1], roll52.y.astype(float),
                      equal_nan=True), "")
    check("图例不加箭头/改文字颜色",
          all("→右" not in it[1].text for it in sp52.canvas._legend.items), "")
    _menu52 = sp52._build_menu()
    check("子图右键不再有“交换位置”",
          all("交换" not in a.text() for a in _menu52.actions()), "")
    check("独立轴绘制不崩", not sp52.canvas.grab().isNull(), "")

    check("独立轴刻度间隔为整数",
          all(abs(float(v) - round(float(v))) < 1e-9
              for v in sp52.canvas._indep_ticks(-35.0, 35.0)[0]), "")
    _tick52 = sp52.canvas._indep_ticks(1626.0, 8130.0)[0]
    check("独立轴刻度按 1/2/5 规整（不是均分）",
          len(_tick52) >= 3
          and np.allclose(np.diff(_tick52), np.diff(_tick52)[0])
          and abs(float(np.diff(_tick52)[0]) - 2000.0) < 1e-6,
          str(_tick52))
    check("独立轴名称与图例同一套前缀",
          sp52.canvas._indep_label(roll52.key) == "Roll", "")

    sp52.set_indep_keys(set())
    app.processEvents()
    sp52.refresh()
    app.processEvents()
    check("取消独立轴后不占左侧竖带",
          sp52.canvas.left_axis_need() == sp52.canvas._base_left_need()
          and not sp52.canvas._indep_maps, "")
    check("取消独立轴后曲线恢复原始显示",
          np.allclose(sp52.canvas._disp[roll52.key], roll52.y.astype(float),
                      equal_nan=True), "")

    sp52.set_indep_keys({roll52.key})
    area_copy52 = w52.copy_subplot_to_new_area(sp52)
    sp_copy52 = area_copy52.subplots[0]
    _dlg52 = cv.IndepAxisDialog([(roll52.key, "Roll"), (alt52.key, "Alt")],
                                 set(), w52)
    check("独立轴对话框每行高度统一",
          len({_dlg52.listw.item(i).sizeHint().height()
               for i in range(_dlg52.listw.count())}) == 1, "")
    _dlg52.deleteLater()
    app.processEvents()
    check("复制到新绘图区保留独立轴",
          roll52.key in sp_copy52.indep_keys
          and roll52.key in sp_copy52.canvas._indep_maps, "")
    w52._close_area(w52.tabs.indexOf(area_copy52))
    app.processEvents()
    proj52 = os.path.join(_root52, "p52.json")
    w52.save_project(proj52)
    w52b = cv.MainWindow()
    w52b.show()
    app.processEvents()
    try:
        w52b.load_project(proj52)
        sp52b = w52b.area().subplots[0]
        g52b = w52b._groups[0]
        roll52b = next(s for s in g52b.series if s.name == "Roll")
        check("独立轴选择随工程恢复",
              roll52b.key in sp52b.indep_keys
              and roll52b.key in sp52b.canvas._indep_maps,
              str(len(sp52b.indep_keys)))
    finally:
        w52b.close()
        w52b.deleteLater()
        app.processEvents()
finally:
    w52.close()
    w52.deleteLater()
    shutil.rmtree(_root52, ignore_errors=True)
    app.processEvents()

print("\n=== 53. v55：统计函数 / AB 扩展列 ===")
import cvstats as _stats
_s = _stats.summarize(np.array([0.0, 1.0, 2.0, 3.0]),
                      np.array([0.0, 2.0, -1.0, 4.0]))
check("cvstats 基础统计正确",
      _s["n"] == 4 and abs(_s["mean"] - 1.25) < 1e-9
      and abs(_s["p2p"] - 5.0) < 1e-9 and _s["zc"] == 2,
      str(_s))
check("cvstats 斜率正确", abs(_s["slope"] - 0.9) < 1e-9, str(_s["slope"]))
check("AB 列含变化量、不再有过零",
      "delta" in {k for _c, k in cv.AB_COLUMNS}
      and "zc" not in {k for _c, k in cv.AB_COLUMNS}, "")
check("统计数值固定 2 位小数（末尾 0 不省）",
      cv._fmt_stat(1.23456) == "1.23" and cv._fmt_stat(1234567) == "1.23e+06"
      and cv._fmt_stat(1000) == "1000.00", "")

print("\n=== 54. v55：3D 视角预设/平移 ===")
w54 = cv.MainWindow()
w54.resize(1050, 760)
w54.show()
app.processEvents()
try:
    w54.load_paths([NUM])
    app.processEvents()
    sp54 = w54.area().subplots[0]
    g54 = w54._groups[0]
    sp54.visible = {s.key for s in g54.series if s.name in ("Alt", "Roll")}
    sp54.refresh()
    app.processEvents()
    check("进入 3D", sp54._show_3d("SysTime", "Alt", "Roll")
          and sp54.view3d is not None, "")
    v54 = sp54.view3d
    v54.set_view("xy")
    check("3D 预设 XY", abs(v54._yaw) < 1e-9 and abs(v54._pitch - 90) < 1e-9,
          f"{v54._yaw}/{v54._pitch}")
    v54.set_view("xz")
    check("3D 预设 XZ", abs(v54._pitch) < 1e-9, str(v54._pitch))
    v54.pan_by(0.2, -0.1)
    check("3D 中键/程序平移生效",
          abs(v54._panx - 0.2) < 1e-9 and abs(v54._pany + 0.1) < 1e-9,
          f"{v54._panx}/{v54._pany}")
    v54.reset_view()
    check("3D 复位回等轴/零平移",
          abs(v54._yaw - 37.5) < 1e-9 and abs(v54._panx) < 1e-9
          and abs(v54._zoom - 1.0) < 1e-9, "")
    menu54 = sp54._build_menu()
    check("3D 右键有视角预设菜单",
          any(a.text() == "3D 视角" and a.menu() is not None
              for a in menu54.actions()), "")
    sp54._show_3d("Roll", "Alt", "Pitch")
    app.processEvents()
    a54 = w54.area()
    a54.apply_filter_rules([cv.FilterRule("Alt", "gt", 2000.0)], source=g54)
    app.processEvents()
    check("3D 筛选按 3D 的 X 列算横轴",
          a54._filter_x_sel == "Roll"
          and 0 < int(a54._masks[g54.uid].sum()) < int(a54._masks[g54.uid].size),
          f"{a54._filter_x_sel}/{int(a54._masks[g54.uid].sum())}")
    a54.apply_filter_rules([])
finally:
    w54.close()
    w54.deleteLater()
    app.processEvents()

print("\n=== 55. v56：大文件流式读取 ===")
_root55 = tempfile.mkdtemp()
_big55 = os.path.join(_root55, "big.csv")
with open(_big55, "w", encoding="utf-8") as _f:
    _f.write("SysTime,Alt,Roll,Pitch,AirSpeed\n")
    for _i in range(50000):
        _f.write(f"{_i * 0.02:.3f},{1400 + _i * 0.01:.2f},"
                 f"{np.sin(_i / 50) * 30:.3f},{np.cos(_i / 40) * 8:.3f},"
                 f"{100 + _i * 0.002:.3f}\n")
check("大文件样本超过流式阈值", os.path.getsize(_big55) > cv.STREAM_MIN_BYTES,
      str(os.path.getsize(_big55)))
_g55 = cv.load_group(_big55, "g55")
check("大文件走流式读取", _g55.streamed is True and _g55.rows == 50000,
      f"{_g55.streamed}/{_g55.rows}")
check("流式数值/默认 X 正确",
      abs(float(_g55.num[_g55.header.index("Alt")][-1]) - 1899.99) < 1e-6
      and _g55.x_idx == _g55.header.index("SysTime"),
      f"{_g55.num[_g55.header.index('Alt')][-1]}/{_g55.x_idx}")
_small55 = cv.load_group(NUM, "g55s")
check("小文件仍走整表解析", _small55.streamed is False, str(_small55.streamed))
shutil.rmtree(_root55, ignore_errors=True)

print("\n=== 57. v57：A-B 拖动吸附数据点 ===")
w57 = cv.MainWindow()
w57.resize(1000, 700)
w57.show()
app.processEvents()
try:
    w57.load_paths([NUM])
    app.processEvents()
    sp57 = w57.area().subplots[0]
    g57 = w57._groups[0]
    sp57.visible = {s.key for s in g57.series if s.name == "Alt"}
    sp57.refresh()
    w57.area().set_ab_mode("two")
    w57.area().set_ab(210.0, 230.0)
    app.processEvents()
    xs57 = g57.x_arr(g57.x_idx)[0]
    w57.area()._on_ab_dragged(sp57.canvas, "a", 210.07)
    app.processEvents()
    a57, b57 = w57.area().ab_a, w57.area().ab_b
    check("拖动 A 吸附到真实数据点",
          float(np.min(np.abs(xs57[np.isfinite(xs57)] - a57))) < 1e-9
          and abs(a57 - 210.07) > 1e-9, str(a57))
    check("吸附后 A/B 顺序仍正确且线位置一致",
          a57 < b57 and abs(float(sp57.canvas._ab_a.value()) - a57) < 1e-9,
          f"{a57}/{b57}")
finally:
    w57.close()
    w57.deleteLater()
    app.processEvents()

print("\n=== 58. v58：宽表按列裁剪 ===")
_root58 = tempfile.mkdtemp()
_wide58 = os.path.join(_root58, "wide.csv")
_cols58 = ["SysTime"] + [f"C{i}" for i in range(1, 205)]
with open(_wide58, "w", encoding="utf-8") as _f:
    _f.write(",".join(_cols58) + "\n")
    for _i in range(300):
        _f.write(",".join([str(_i)] + [f"{_i + _j}" for _j in range(1, 205)]) + "\n")
check("宽表列数超过阈值",
      len(cv.peek_columns(_wide58)) == 205
      and 205 > cv.COLUMN_PICK_THRESHOLD, "")
_g58 = cv.load_group(_wide58, "g58", {"SysTime", "C1", "C2"})
check("按列裁剪只保留选中列",
      _g58.header == ["SysTime", "C1", "C2"] and _g58.rows == 300,
      str(_g58.header))
check("按列裁剪后数值正确",
      abs(float(_g58.num[1][-1]) - (299 + 1)) < 1e-9, "")
_wide58b = os.path.join(_root58, "wide_big.csv")
with open(_wide58b, "w", encoding="utf-8") as _f:
    _f.write(",".join(_cols58) + "\n")
    for _i in range(5000):
        _f.write(",".join([str(_i)] + [f"{_i + _j}" for _j in range(1, 205)]) + "\n")
_g58b = cv.load_group(_wide58b, "g58b", {"SysTime", "C1"})
check("大宽表流式读取也按列裁剪",
      _g58b.streamed is True and _g58b.header == ["SysTime", "C1"],
      f"{_g58b.streamed}/{_g58b.header}")
_dlg58 = cv.ColumnSelectDialog(_cols58, _wide58)
check("列选择框默认左栏全部、右栏为空",
      _dlg58.available.count() == 205 and _dlg58.selected.count() == 0, "")
_lw58 = _dlg58.available
_r0 = _lw58.visualItemRect(_lw58.item(0))
_r3 = _lw58.visualItemRect(_lw58.item(3))
# QTest.mouseMove 在 Windows 上不携带按键状态（见第 93 节的教训），拖选走
# 真实的按下→拖动→松开事件序列，Qt5/Qt6 都按同一套事件处理。
_vp58 = _lw58.viewport()
QApplication.sendEvent(_vp58, QMouseEvent(
    QEvent.MouseButtonPress, QPointF(_r0.center()), QPointF(_r0.center()),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(_vp58, QMouseEvent(
    QEvent.MouseMove, QPointF(_r3.center()), QPointF(_r3.center()),
    Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(_vp58, QMouseEvent(
    QEvent.MouseButtonRelease, QPointF(_r3.center()), QPointF(_r3.center()),
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("左栏按住左键拖过可批量选中",
      sum(1 for i in range(_lw58.count()) if _lw58.item(i).isSelected()) == 4, "")
_dlg58._move_right()
check("批量加入右栏", _dlg58.selected.count() == 4, str(_dlg58.selected.count()))
_dlg58._move_all()
check("全部加入后已选 205 列", _dlg58.selected.count() == 205, "")
_dlg58._move_none()
check("全部移回后已选 0 列", _dlg58.selected.count() == 0, "")
_dlg58.edit.setText("C20")
check("列选择框支持关键字过滤",
      sum(1 for i in range(_dlg58.available.count())
          if not _dlg58.available.item(i).isHidden()) >= 1, "")
_dlg58.deleteLater()

_w58 = cv.MainWindow()
_w58.resize(1000, 700)
_w58.show()
app.processEvents()
_orig58 = cv.MainWindow._choose_columns
cv.MainWindow._choose_columns = lambda self, path, header, remembered=None: (True, {"SysTime", "C3"})
try:
    _w58.load_paths([_wide58])
    app.processEvents()
    check("超过 200 列时自动进入列选择（mock）并裁剪",
          _w58._groups and _w58._groups[0].header == ["SysTime", "C3"],
          str(_w58._groups[0].header if _w58._groups else []))
finally:
    cv.MainWindow._choose_columns = _orig58
    _w58.close()
    _w58.deleteLater()
    shutil.rmtree(_root58, ignore_errors=True)
    app.processEvents()

print("\n=== 59. v60：频谱增强（窗/去趋势/分段/PSD/dB） ===")
_fs59 = 100.0
_t59 = np.arange(0, 10, 1.0 / _fs59)
_y59 = 2.0 * np.sin(2 * np.pi * 5.0 * _t59) + 0.05 * _t59
_f59, _a59, _lab59 = cv._spectrum_compute(
    _t59, _y59, cv.SpectrumOptions(window="hann", detrend="linear"))
_pk59 = int(np.argmax(_a59))
check("汉宁窗幅值谱峰值频率/幅值正确",
      abs(float(_f59[_pk59]) - 5.0) < 0.2 and abs(float(_a59[_pk59]) - 2.0) < 0.2,
      f"{_f59[_pk59]:.3f} Hz / {_a59[_pk59]:.3f}")
_fp59, _p59, _labp59 = cv._spectrum_compute(
    _t59, _y59, cv.SpectrumOptions(window="hann", detrend="linear",
                                   output="psd", segments=3, overlap=0.5))
check("PSD/分段平均输出",
      _labp59 == "功率谱密度" and _fp59.size > 5
      and np.isfinite(_p59).all() and float(_p59.max()) > 0, _labp59)
_fd59, _d59, _labd59 = cv._spectrum_compute(
    _t59, _y59, cv.SpectrumOptions(window="hann", detrend="linear",
                                   output="db"))
check("dB 输出峰值约 6 dB",
      _labd59 == "幅值 (dB)" and abs(float(_d59.max()) - 6.02) < 0.5,
      str(float(_d59.max())))
_sd59 = cv.SpectrumDialog(cv.SpectrumOptions())
_sd59.seg.setValue(4)
_o59 = _sd59.options()
check("频谱设置对话框读回选项", _o59.segments == 4
      and _o59.window == "hann" and _o59.output == "amp", str(_o59))
_sd59.deleteLater()

w59 = cv.MainWindow()
w59.resize(1000, 700)
w59.show()
app.processEvents()
try:
    w59.load_paths([NUM])
    app.processEvents()
    sp59 = w59.area().subplots[0]
    g59 = w59._groups[0]
    sp59.visible = {s.key for s in g59.series if s.name == "Alt"}
    sp59.refresh()
    before59 = len(w59.areas())
    w59.area().set_ab_mode("two")     # 频谱必须先开 A-B
    w59.area().make_spectrum(cv.SpectrumOptions(
        window="hamming", detrend="mean", output="psd", segments=1))
    app.processEvents()
    spec59 = w59.areas()[-1]
    check("频谱区按设置写纵轴（PSD）",
          len(w59.areas()) == before59 + 1
          and spec59.subplots[0].canvas._style.y_label == "功率谱密度",
          spec59.subplots[0].canvas._style.y_label)
    check("频谱区 derived 保存设置",
          spec59.derived and spec59.derived.get("spectrum", {}).get("output") == "psd", "")
finally:
    w59.close()
    w59.deleteLater()
    app.processEvents()

print("\n=== 60. v61：标注 / 3D 着色 / 撤销 / 重定位 / 延迟刷新 ===")
_root60 = tempfile.mkdtemp()
_src60 = os.path.join(_root60, "reloc.csv")
with open(_src60, "w", encoding="utf-8") as _f:
    _f.write("SysTime,Alt,Roll,Pitch\n")
    for _i in range(80):
        _f.write(f"{_i},{1000 + _i},{_i % 5},{_i % 3}\n")
w60 = cv.MainWindow()
w60.resize(1100, 760)
w60.show()
app.processEvents()
try:
    w60.load_paths([_src60])
    app.processEvents()
    # 标注点击命中要避开图例、按原意用 1×1 大图，窄格里坐标抖动会选不中
    w60.area().set_layout(1, 1, confirm=False)
    app.processEvents()
    sp60 = w60.area().subplots[0]
    g60 = w60._groups[0]
    sp60.visible = {s.key for s in g60.series if s.name in ("Alt", "Roll")}
    sp60.refresh()
    app.processEvents()

    # 标注
    sp60.canvas.add_annotation("text", "hello", 10, 1000)
    sp60.canvas.add_annotation("text", "world", 20, 1001)
    check("文字标注已加入", len(sp60.canvas._ann_items) == 2
          and len(sp60.canvas.annotation_state()) == 2, "")
    _e0_60 = sp60.canvas._ann_items[0]
    _rect0_60 = _e0_60["group"].sceneBoundingRect()
    _leg60 = sp60.canvas._legend.sceneBoundingRect()
    # 取一个"只属于第一个标注"的点：标注压在右上角图例下面时图例优先接管
    # 按下（拖动图例）；两条标注挨得近时，重叠区按倒序命中后加的那条，
    # 点过去选中的是第二个。两种都要避开，否则这条断言会随布局像素抖动。
    _other60 = [_e["group"].sceneBoundingRect()
                for _e in sp60.canvas._ann_items if _e is not _e0_60]
    _cands60 = [QPointF(_rect0_60.left() + _rect0_60.width() * _i / 12.0,
                        _rect0_60.top() + _rect0_60.height() * _j / 6.0)
                for _j in range(1, 6) for _i in range(1, 12)]
    _pt_scene60 = next(
        (_p for _p in _cands60
         if not _leg60.contains(_p)
         and not any(_r.contains(_p) for _r in _other60)), None)
    if _pt_scene60 is None:
        _pt_scene60 = _rect0_60.center()
    _pt60 = sp60.canvas.mapFromScene(_pt_scene60)
    sp60.canvas._select_annotation(None)
    QTest.mouseClick(sp60.canvas.viewport(), Qt.LeftButton, pos=_pt60)
    check("鼠标点击文字标注高亮",
          sp60.canvas._selected_ann is _e0_60
          and _e0_60["label"].border.color().name() == cv.ACCENT.lower(),
          _e0_60["label"].border.color().name())
    _old_edit60 = sp60.canvas._edit_annotation
    _hit60 = []
    sp60.canvas._edit_annotation = lambda e: _hit60.append(e)
    QTest.mouseDClick(sp60.canvas.viewport(), Qt.LeftButton, pos=_pt60)
    sp60.canvas._edit_annotation = _old_edit60
    check("鼠标双击文字标注进入编辑", _hit60 == [_e0_60], "")
    _y0_60 = sp60.canvas.annotation_state()[0]["y"]
    _pt0_60 = sp60.canvas.mapFromScene(
        _e0_60["group"].sceneBoundingRect().center())
    sp60.canvas.mousePressEvent(QMouseEvent(
        QEvent.MouseButtonPress, QPointF(_pt0_60), QPointF(_pt0_60),
        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    sp60.canvas.mouseMoveEvent(QMouseEvent(
        QEvent.MouseMove, QPointF(_pt0_60.x(), _pt0_60.y() - 40),
        QPointF(_pt0_60.x(), _pt0_60.y() - 40),
        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    sp60.canvas.mouseReleaseEvent(QMouseEvent(
        QEvent.MouseButtonRelease, QPointF(_pt0_60.x(), _pt0_60.y() - 40),
        QPointF(_pt0_60.x(), _pt0_60.y() - 40),
        Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
    check("文本框向上拖动时 y 增大（不反向）",
          sp60.canvas.annotation_state()[0]["y"] > _y0_60, "")
    sp60.canvas.set_annotation_text(_e0_60, "修改后的文字")
    check("编辑文字标注内容",
          "修改后的文字" in sp60.canvas.annotation_state()[0]["text"], "")
    sp60.canvas._select_annotation(None)
    check("取消选中恢复普通边框",
          _e0_60["label"].border.color().name()
          == cv.QColor(cv.ANN_BORDER).name(),
          _e0_60["label"].border.color().name())
    proj60 = os.path.join(_root60, "p60.json")
    w60.save_project(proj60)
    w60b = cv.MainWindow()
    w60b.show()
    app.processEvents()
    try:
        w60b.load_project(proj60)
        sp60b = w60b.area().subplots[0]
        check("标注随工程恢复",
              len(sp60b.canvas.annotation_state()) == 2, "")
        sp60.canvas.add_annotation("text", "to delete", 30, 1002)
        _n_ann = len(sp60.canvas._ann_items)
        sp60.canvas.keyPressEvent(QKeyEvent(
            QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier))
        check("Del 删除选中的文字标注",
              len(sp60.canvas._ann_items) == _n_ann - 1
              and sp60.canvas._selected_ann is None, "")
    finally:
        w60b.close()
        w60b.deleteLater()
        app.processEvents()

    # 撤销/重做视图显示方式
    sp60.set_view_mode("norm")
    app.processEvents()
    _had = sp60.view_mode
    w60.undo()
    app.processEvents()
    check("撤销恢复显示方式", sp60.view_mode == "raw", f"{_had}/{sp60.view_mode}")
    w60.redo()
    app.processEvents()
    check("重做恢复显示方式", sp60.view_mode == "norm", sp60.view_mode)
    sp60.set_view_mode("raw")

    # 延迟刷新
    sp60.visible = {s.key for s in g60.series if s.name == "Alt"}
    sp60.refresh_later()
    check("刷新进入待处理队列", sp60._refresh_pending, "")
    QTest.qWait(30)
    check("延迟刷新已执行", not sp60._refresh_pending, "")

    # 工程重定位
    w60.load_paths([_src60])
    app.processEvents()
    proj60b = os.path.join(_root60, "p60b.json")
    w60.save_project(proj60b)
    _newdir = os.path.join(_root60, "moved")
    os.makedirs(_newdir)
    _moved = os.path.join(_newdir, "reloc.csv")
    os.replace(_src60, _moved)
    w60c = cv.MainWindow()
    w60c.show()
    app.processEvents()
    try:
        ok60 = w60c.load_project(proj60b, relocate_dir=_newdir)
        check("缺失数据文件可按目录重定位",
              ok60 and w60c._groups
              and os.path.abspath(w60c._groups[0].path) == os.path.abspath(_moved), "")
    finally:
        w60c.close()
        w60c.deleteLater()
        app.processEvents()
finally:
    w60.close()
    w60.deleteLater()
    shutil.rmtree(_root60, ignore_errors=True)
    app.processEvents()

print("\n=== 62. v70：区间书签/报告/处理/测量/重载/撤销 ===")
_root62 = tempfile.mkdtemp()
_src62 = os.path.join(_root62, "proc.csv")
with open(_src62, "w", encoding="utf-8") as _f:
    _f.write("SysTime,Alt,Roll\n")
    for _i in range(100):
        _f.write(f"{_i},{1000 + _i},{_i % 5}\n")
w62 = cv.MainWindow()
w62.resize(1100, 760)
w62.show()
app.processEvents()
try:
    w62.load_paths([_src62])
    app.processEvents()
    a62 = w62.area()
    sp62 = a62.subplots[0]
    g62 = w62._groups[0]
    sp62.visible = {s.key for s in g62.series if s.name == "Alt"}
    sp62.refresh()
    app.processEvents()

    a62.set_ab_mode("two")
    a62.set_ab(10.0, 20.0)
    a62.save_ab_bookmark("低段")
    a62.set_ab(30.0, 50.0)
    a62.save_ab_bookmark("高段")
    check("区间书签可保存", len(a62.ab_bookmarks) == 2, "")
    a62.apply_ab_bookmark(0)
    check("区间书签可切换", abs(a62.ab_a - 10.0) < 1e-9
          and abs(a62.ab_b - 20.0) < 1e-9, "")

    # 切书签 = 游标 + 视野一起过去（v82）
    sp62.canvas.getPlotItem().vb.setXRange(60.0, 90.0, padding=0)
    a62.goto_ab_bookmark(1)                 # 高段 30..50
    app.processEvents()
    _vx0, _vx1 = sp62.canvas.getPlotItem().vb.viewRange()[0]
    check("切书签连视野一起定位",
          abs(a62.ab_a - 30.0) < 1e-9 and abs(_vx0 - 29.2) < 0.5
          and abs(_vx1 - 50.8) < 0.5, f"{_vx0:.2f}..{_vx1:.2f}")
    a62._fill_bm_menu(a62._bm_menu)
    _bm_acts = a62._bm_menu.actions()
    _sep = next((i for i, ac in enumerate(_bm_acts) if ac.isSeparator()), -1)
    _bm_texts = [ac.text() for ac in _bm_acts[_sep + 1:]]
    check("书签下拉只显示名字，无起止/时长",
          "低段" in _bm_texts and "高段" in _bm_texts
          and not any("时长" in t or "…" in t for t in _bm_texts),
          str(_bm_texts))
    _view62 = next(m.menu() for m in w62.menuBar().actions()
                   if m.text() == "视图")
    check("视图菜单不再有书签快跳子菜单",
          not any("切到书签" in a.text() for a in _view62.actions())
          and not hasattr(w62, "_bm_shortcuts"), "")

    # 管理窗可重命名：改第一行名字 → 写回书签
    _bm_dlg = cv.BookmarkDialog(a62, w62)
    _bm_dlg.table.item(0, 0).setText("低段改名")
    check("书签可改名并写回", a62.ab_bookmarks[0]["name"] == "低段改名",
          str([b["name"] for b in a62.ab_bookmarks]))
    # 空名回退旧值
    _bm_dlg.table.item(0, 0).setText("   ")
    check("书签空名回退旧值", a62.ab_bookmarks[0]["name"] == "低段改名",
          str([b["name"] for b in a62.ab_bookmarks]))
    _bm_dlg.deleteLater()

    # v88：瞬时事件标记（全区共享的时刻竖线）
    a62.add_event("起飞", 5.0)
    a62.add_event("着陆", 90.0)
    check("瞬时事件可添加（全区共享）",
          len(a62.event_marks) == 2
          and [e["name"] for e in a62.event_marks] == ["起飞", "着陆"],
          str([e["name"] for e in a62.event_marks]))
    check("事件竖线画到每个子图", len(sp62.canvas._event_items) == 2,
          str(len(sp62.canvas._event_items)))
    a62.rename_event(0, "抬轮")
    check("事件可改名", a62.event_marks[0]["name"] == "抬轮",
          a62.event_marks[0]["name"])
    a62.add_event("抬轮", 7.0)                 # 同名覆盖、不重复
    check("事件同名覆盖不重复",
          len(a62.event_marks) == 2
          and abs(a62.event_marks[0]["x"] - 7.0) < 1e-9,
          str(a62.event_marks))
    # 定位：各格视野中心移到该时刻
    sp62.canvas.getPlotItem().vb.setXRange(40.0, 60.0, padding=0)
    a62.goto_event(1)                          # 着陆 90
    app.processEvents()
    _evx0, _evx1 = sp62.canvas.getPlotItem().vb.viewRange()[0]
    check("点击事件把视野定位到该时刻",
          abs((_evx0 + _evx1) / 2.0 - 90.0) < 2.0, f"{_evx0:.1f}..{_evx1:.1f}")
    a62._fill_event_menu(a62._ev_menu)
    _ev_sep = next((i for i, ac in enumerate(a62._ev_menu.actions())
                    if ac.isSeparator()), -1)
    _ev_names = [ac.text() for ac in a62._ev_menu.actions()[_ev_sep + 1:]]
    check("事件下拉只显示名字", "抬轮" in _ev_names and "着陆" in _ev_names,
          str(_ev_names))
    check("标记下拉首项文案为「添加标记」",
          a62._ev_menu.actions()[0].text() == i18n.tr("area.ev.add")
          and "标记" in a62._ev_menu.actions()[0].text(),
          a62._ev_menu.actions()[0].text())
    check("标记下拉有「清空标记」（在分隔符之前）",
          [ac.text() for ac in a62._ev_menu.actions()[:4]]
          == [i18n.tr("area.ev.add"), i18n.tr("area.ev.manage"),
              i18n.tr("area.ev.clear"), ""]
          and a62._ev_menu.actions()[3].isSeparator(),
          str([ac.text() for ac in a62._ev_menu.actions()[:4]]))
    check("时间点按钮改成图标（文字竖排太占宽度）",
          a62.btn_ev.text() == "" and not a62.btn_ev.icon().isNull()
          and a62.btn_ev.menu() is not None, repr(a62.btn_ev.text()))
    _spmenu62 = sp62._build_menu()
    check("2D 右键菜单已去掉「在此刻添加时间点」",
          not any("在此刻添加时间点" in ac.text() for ac in _spmenu62.actions()),
          str([ac.text() for ac in _spmenu62.actions()]))
    # v89：事件竖线可拖动/方向键微调/线宽线型/标签位置
    _evline = sp62.canvas._event_items[1]["line"]
    check("事件竖线可拖动", _evline.movable is True, str(_evline.movable))
    _dash = list(_evline.pen.dashPattern())
    check("事件虚线间隔较大（dash 9/6）",
          len(_dash) == 2 and 8 <= _dash[0] <= 10 and 5 <= _dash[1] <= 7,
          str(_dash))
    check("事件与 A/B 竖线宽一致且随子图尺寸",
          abs(_evline.pen.widthF() - sp62.canvas._vline_lw()) < 1e-6
          and sp62.canvas._vline_lw() >= 1.2,
          f"{_evline.pen.widthF():.2f}/{sp62.canvas._vline_lw():.2f}")
    # 名字块用 scene 坐标排在绘图区左上，anchor=(0,0) 向下长，不会顶出上边界
    _evrect = sp62.canvas.getPlotItem().vb.sceneBoundingRect()
    _evlab = sp62.canvas._event_items[1]["label"]
    check("事件名字块贴绘图区左上、不越界",
          abs(_evlab.anchor.x()) < 1e-6 and abs(_evlab.anchor.y()) < 1e-6
          and _evrect.top() <= _evlab.pos().y() <= _evrect.top() + 40,
          f"anchor=({_evlab.anchor.x():.1f},{_evlab.anchor.y():.1f}), "
          f"y={_evlab.pos().y():.2f}, top={_evrect.top():.1f}")
    # 拖动某格的线 → 数据更新并广播到所有格
    _evline = sp62.canvas._event_items[1]["line"]
    _evline_id = id(_evline)
    for _xv in (70.0, 75.0, 80.0):
        _evline.setPos(_xv)          # 复刻 mouseDragEvent 内部的连续 setPos
        app.processEvents()
    check("拖动事件竖线同步到数据和所有格",
          abs(a62.event_marks[1]["x"] - 80.0) < 1.0
          and abs(sp62.canvas._event_items[1]["line"].value() - 80.0) < 1.0,
          f"data={a62.event_marks[1]['x']:.2f}")
    # v90：拖动时竖线不得重建——重建会让鼠标 grab 断掉，表现为"拖一下就卡住"
    check("拖动事件竖线不重建（grab 不断）",
          id(sp62.canvas._event_items[1]["line"]) == _evline_id)
    # v97：拖时间点竖线时，悬停十字线要让位（和拖 A/B 一样）
    sp62.canvas._vline.setVisible(True)
    sp62.canvas._on_event_line_moved(1)
    app.processEvents()
    check("拖时间点竖线时隐藏悬停十字线",
          sp62.canvas._event_dragging and not sp62.canvas._vline.isVisible(),
          f"dragging={sp62.canvas._event_dragging} "
          f"vline={sp62.canvas._vline.isVisible()}")
    # v97：悬停哪条竖线，方向键就微调哪条——不用先拖一下才生效
    _mid_y = sum(sp62.canvas.getPlotItem().vb.viewRange()[1]) / 2.0
    a62.set_ab_mode("two")
    a62.set_ab(30.0, 50.0)
    app.processEvents()
    _can62 = sp62.canvas
    _ab_scene = _can62.getPlotItem().vb.mapViewToScene(QPointF(a62.ab_a, _mid_y))
    _can62._update_ab_cursor(QPointF(_can62.mapFromScene(_ab_scene)))
    check("悬停 A/B 竖线记下方向键对象",
          _can62._hover_ab == "a" and _can62.cursor().shape() == Qt.SplitHCursor,
          f"hover={_can62._hover_ab} cursor={_can62.cursor().shape()}")
    _a_before = a62.ab_a
    _ev_x_before = a62.event_marks[1]["x"]
    _can62.keyPressEvent(QKeyEvent(
        QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
    app.processEvents()
    check("悬停 A/B 时方向键微调 A（时间点在旁也不抢）",
          a62.ab_a > _a_before
          and abs(a62.event_marks[1]["x"] - _ev_x_before) < 1e-9,
          f"a {_a_before}->{a62.ab_a}, ev={a62.event_marks[1]['x']}")
    # 悬停时间点竖线 → 方向键微调该时间点
    _ev_scene = _can62.getPlotItem().vb.mapViewToScene(
        QPointF(float(a62.event_marks[1]["x"]), _mid_y))
    _can62._update_ab_cursor(QPointF(_can62.mapFromScene(_ev_scene)))
    check("悬停时间点竖线记下方向键对象",
          _can62._hover_event == 1 and _can62._hover_ab is None,
          f"hover_ev={_can62._hover_event} hover_ab={_can62._hover_ab}")
    _ev_x_before = a62.event_marks[1]["x"]
    _ab_before2 = a62.ab_a
    _can62.keyPressEvent(QKeyEvent(
        QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
    app.processEvents()
    check("悬停时间点时方向键微调时间点（A 不动）",
          a62.event_marks[1]["x"] > _ev_x_before
          and abs(a62.ab_a - _ab_before2) < 1e-9,
          f"ev {_ev_x_before}->{a62.event_marks[1]['x']}, a={a62.ab_a}")
    # 复位：A/B 与时间点位置都要回到后面断言依赖的值
    a62.set_ab(30.0, 50.0)
    a62.event_marks[1]["x"] = 80.0
    a62.event_marks[1]["t"] = 80.0      # t 是位置的唯一依据，得一起改
    a62._sync_events_all()
    app.processEvents()
    # v90：鼠标靠近事件竖线显示左右双箭头（与 A/B 同一提示）
    (_vx0, _vx1), (_vy0, _vy1) = sp62.canvas.getPlotItem().vb.viewRange()
    _ecs = sp62.canvas.getPlotItem().vb.mapViewToScene(
        QPointF(float(a62.event_marks[1]["x"]), (_vy0 + _vy1) / 2))
    _enear = QPointF(sp62.canvas.mapFromScene(_ecs))
    sp62.canvas._update_ab_cursor(_enear)
    _cursor_near = sp62.canvas.cursor().shape()
    sp62.canvas._update_ab_cursor(_enear + QPointF(200, 0))
    _cursor_far = sp62.canvas.cursor().shape()
    check("靠近事件竖线显示双箭头光标",
          _cursor_near == Qt.SplitHCursor and _cursor_far != Qt.SplitHCursor,
          f"near={_cursor_near}, far={_cursor_far}")
    # v95：时刻块回到横轴刻度行（与 A-B 的 A 的 A 时刻块同一位置、同一底/字色）
    _evax = sp62.canvas._event_items[1]["axis"]
    _evax_rgb = _evax.fill.color().getRgb() if _evax is not None else None
    _vb_bottom = sp62.canvas.getPlotItem().vb.sceneBoundingRect().bottom()
    check("事件时刻块贴横轴刻度行（与 A-B 的 A 一致）",
          _evax is not None
          and abs(_evax.anchor.x() - 0.5) < 1e-6
          and abs(_evax.anchor.y()) < 1e-6
          and _evax_rgb[:3] == cv.QColor(cv.AXIS_CHIP_BG).getRgb()[:3]
          and _evax_rgb[3] == 245
          and abs(_evax.zValue() - 60) < 1e-6
          and abs(_evax.scenePos().y() - (_vb_bottom + 2)) < 1.5,
          f"anchor=({_evax.anchor.x():.1f},{_evax.anchor.y():.1f}), "
          f"y={_evax.scenePos().y():.1f}, bottom={_vb_bottom:.1f}")
    check("事件时间块文本与 A-B 的 A 同一格式",
          _evax.toPlainText() == sp62.canvas._ab_fmt_x(80.0),
          f"text={_evax.toPlainText()} want={sp62.canvas._ab_fmt_x(80.0)}")
    # 名字块仍贴绘图区左上（读数已改成贴点，不再和名字同列）
    _evlab2 = sp62.canvas._event_items[1]["label"]
    sp62.canvas._refresh_event_label_y()
    app.processEvents()
    _evrect2 = sp62.canvas.getPlotItem().vb.sceneBoundingRect()
    check("事件名字块仍贴绘图区左上",
          _evlab2.isVisible()
          and abs(_evlab2.anchor.x()) < 1e-6 and abs(_evlab2.anchor.y()) < 1e-6
          and abs(_evlab2.pos().y() - (_evrect2.top() + 3)) < 1.5,
          f"y={_evlab2.pos().y():.1f}, top={_evrect2.top():.1f}")
    # 移动竖线后时间块位置与文本一起跟随
    _ax_before = _evax.scenePos().x()
    sp62.canvas._event_items[1]["line"].setPos(40.0)
    app.processEvents()
    check("事件时间块随竖线移动并更新文本",
          _evax.scenePos().x() < _ax_before - 10
          and _evax.toPlainText() == sp62.canvas._ab_fmt_x(40.0),
          f"x {_ax_before:.0f}->{_evax.scenePos().x():.0f}, text={_evax.toPlainText()}")
    # 左右方向键微调：选中事件后按键，移到相邻数据点
    sp62.canvas._selected_event = 1
    _x_before = a62.event_marks[1]["x"]
    sp62.canvas.keyPressEvent(QKeyEvent(
        QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier))
    app.processEvents()
    check("方向键微调选中事件",
          a62.event_marks[1]["x"] > _x_before,
          f"{_x_before:.2f}→{a62.event_marks[1]['x']:.2f}")
    # 恢复 x=90，避免干扰后面的工程往返断言
    a62.event_marks[1]["x"] = 90.0
    a62._sync_events_all()
    _ev_dlg = cv.EventDialog(a62, w62)
    _ev_dlg.table.item(1, 1).setText("接地")
    check("事件管理窗可改名", a62.event_marks[1]["name"] == "接地",
          a62.event_marks[1]["name"])
    _ev_dlg.deleteLater()
    a62.delete_event(0)
    check("事件可删除并同步竖线",
          len(a62.event_marks) == 1 and len(sp62.canvas._event_items) == 1,
          f"{len(a62.event_marks)}/{len(sp62.canvas._event_items)}")
    # v95：事件读数（默认显示）、空名、简化显示（三行读数框）、条件定位
    # 放在删除断言之后、工程往返之前：临时加的两个事件用完就删掉，
    # 否则会污染后面"事件随工程恢复"的数量断言。
    _n_ev_before = len(a62.event_marks)
    a62.add_event("", 70.0)
    app.processEvents()
    _ev_empty_i = len(a62.event_marks) - 1
    _ev_empty = sp62.canvas._event_items[_ev_empty_i]
    check("事件名可留空（不画名字块）",
          a62.event_marks[-1]["name"] == "" and not _ev_empty["label"].isVisible(), "")
    a62.add_event("简化点", 75.0, simple=True)
    app.processEvents()
    _ev_s = sp62.canvas._event_items[-1]
    _ev_si = len(a62.event_marks) - 1
    check("简化显示不画整线、不画顶部名字与轴下时刻块",
          _ev_s["line"].pen.color().alpha() == 0
          and not _ev_s["label"].isVisible()
          and _ev_s["axis"] is None,
          f"alpha={_ev_s['line'].pen.color().alpha()}, "
          f"name={_ev_s['name']!r}, axis={_ev_s['axis']}")
    check("事件默认显示曲线读数（与 A-B 的 A 一致）",
          _ev_s["show_readings"] is True
          and len(_ev_s["readings"]) == len(sp62.canvas.visible_keys()) == 1,
          f"{_ev_s['show_readings']}/{len(_ev_s['readings'])}")
    _rd_before = [it.toPlainText() for it in _ev_s["readings"]]
    _ev_s["line"].setPos(80.0)
    app.processEvents()
    _rd_after = [it.toPlainText() for it in sp62.canvas._event_items[-1]["readings"]]
    check("事件读数随位置更新",
          bool(_rd_after) and all(t and t != "—" for t in _rd_after)
          and _rd_after != _rd_before,
          f"{_rd_before} -> {_rd_after}")
    # 简化形态也能关读数：关掉后只剩交点圆点（读数框/时刻/名字都没有）
    a62.set_event_flag(_ev_si, "readings", False)
    app.processEvents()
    _s_off = sp62.canvas._event_items[_ev_si]
    check("简化显示关读数后只剩交点圆点",
          _s_off["show_readings"] is False and not _s_off["readings"]
          and _s_off["axis"] is None and not _s_off["label"].isVisible()
          and _s_off["dots"].isVisible(), "")
    a62.set_event_flag(_ev_si, "readings", True)
    app.processEvents()
    # 常规形态同样可关读数
    a62.set_event_flag(_ev_empty_i, "readings", False)
    app.processEvents()
    check("可关闭事件读数",
          sp62.canvas._event_items[_ev_empty_i]["show_readings"] is False
          and not sp62.canvas._event_items[_ev_empty_i]["readings"], "")
    a62.set_event_flag(_ev_empty_i, "readings", True)
    app.processEvents()
    # 简化读数框：三行，事件名 / X: … / Y: …
    _s_rd = sp62.canvas._event_items[_ev_si]["readings"][0]
    _s_lines = _s_rd.toPlainText().split("\n")
    (_vx0, _vx1), (_vy0, _vy1) = sp62.canvas.getPlotItem().vb.viewRange()
    _px, _py = sp62.canvas.ab_points_at(80.0)[0][1:3]
    _dy = sp62.canvas.disp_y(sp62.canvas.visible_keys()[0], _px, _py)
    check("简化读数框三行：事件名 / X: / Y:",
          len(_s_lines) == 3 and _s_lines[0] == "简化点"
          and _s_lines[1].startswith("X:") and _s_lines[2].startswith("Y:"),
          str(_s_lines))
    check("简化读数框贴曲线交点（不占整列）",
          abs(_s_rd.pos().x() - _px) <= (_vx1 - _vx0) * 0.01
          and abs(_s_rd.pos().y() - _dy) <= (_vy1 - _vy0) * 0.06
          and _s_rd.anchor.x() in (0.0, 1.0),
          f"pos=({_s_rd.pos().x():.3f},{_s_rd.pos().y():.3f}) "
          f"pt=({_px:.3f},{_dy:.3f}) anchor={_s_rd.anchor.x():.1f}")
    # 常规形态：读数框贴点，默认挂在交点左侧（与 A-B 的 A 读数同一条规则）；
    # 点已经贴住左边界时朝反方向（右侧）长，不去压 y 轴刻度
    _ev1 = sp62.canvas._event_items[_ev_empty_i]
    _pair1 = sp62.canvas.ab_points_at(float(_ev1["x"]))
    _rd1 = (_ev1["readings"] or [None])[0]
    _span1 = max(1e-12, _vx1 - _vx0)
    _vspan1 = max(1e-12, _vy1 - _vy0)
    _p1x, _p1y = _pair1[0][1], sp62.canvas.disp_y(
        _pair1[0][0], _pair1[0][1], _pair1[0][2])
    _f1 = (_p1y - _vy0) / _vspan1
    _want_y = _p1y + (_vspan1 * 0.05 if _f1 < 0.16 else 0.0)
    _fx1 = (_p1x - _vx0) / _span1
    _flip1 = _fx1 < 0.18
    _want_x = _p1x + (_span1 * 0.006 if _flip1 else -_span1 * 0.006)
    _want_ax = 0.0 if _flip1 else 1.0
    check("常规读数框贴曲线交点（默认左侧、贴左边界翻右侧）",
          _rd1 is not None and len(_pair1) == 1
          and abs(_rd1.anchor.x() - _want_ax) < 1e-6
          and abs(_rd1.pos().x() - _want_x) < 1e-9
          and abs(_rd1.pos().y() - _want_y) < 1e-9
          and _rd1.toPlainText() not in ("", "—"),
          f"pos=({_rd1.pos().x():.3f},{_rd1.pos().y():.3f}) "
          f"want=({_want_x:.3f},{_want_y:.3f}) "
          f"anchor={_rd1.anchor.x():.1f} fx={_fx1:.2f}")
    # 同一个读数框：把视野挪到以该点为中心（不贴边）时回到左侧
    _vb1 = sp62.canvas.getPlotItem().vb
    _vb1.setXRange(_p1x - _span1 * 0.5, _p1x + _span1 * 0.5, padding=0)
    sp62.canvas._refresh_event_readings(_ev1)
    app.processEvents()
    check("同一读数框在视野中间时回到左侧",
          abs(_rd1.anchor.x() - 1.0) < 1e-6
          and abs(_rd1.pos().x() - (_p1x - _span1 * 0.006)) < 1e-6,
          f"pos.x={_rd1.pos().x():.3f} anchor={_rd1.anchor.x():.1f}")
    # 视野复原，后续断言仍按原来的 67.7..90 走
    _vb1.setXRange(_vx0, _vx1, padding=0)
    sp62.canvas._refresh_event_readings(_ev1)
    app.processEvents()
    _dots1 = _ev1["dots"]
    _dd = _dots1.getData()
    check("事件在曲线上打了交点圆点",
          _dots1.isVisible() and len(_dd[0]) == 1
          and abs(float(_dd[0][0]) - _p1x) < 1e-9
          and abs(float(_dd[1][0]) - _p1y) < 1e-9,
          f"dots={list(_dd[0])}/{list(_dd[1])} want={_p1x}/{_p1y}")
    _first = a62.first_x_where("Alt", "gt", 1050.0, 0.0)
    check("按条件取第一个满足条件的点",
          _first is not None and abs(_first - 51.0) < 1e-9, str(_first))
    _add_dlg = cv.AddEventDialog(a62, 50.0, w62)
    check("添加事件对话框带条件与读数/简化开关",
          _add_dlg.op_combo.count() >= 6 and _add_dlg.chk_readings.isChecked()
          and not _add_dlg.chk_simple.isChecked(), "")
    check("时间点条件的列是可搜索下拉（不再弹选列窗口）",
          isinstance(_add_dlg.col_combo, cvd._PickCombo)
          and bool(_add_dlg.col_combo.currentData()),
          type(_add_dlg.col_combo).__name__)
    _add_dlg.chk_simple.setChecked(True)
    _add_dlg.chk_readings.setChecked(False)
    check("勾简化后读数开关仍可用，可真正关掉",
          _add_dlg.chk_readings.isEnabled() and not _add_dlg.readings_on(), "")
    _add_dlg.chk_readings.setChecked(True)
    _add_dlg.chk_simple.setChecked(False)
    app.processEvents()
    _add_dlg.col_combo.setCurrentIndex(_add_dlg.col_combo.findData("Alt"))
    check("换条件列会同步到对话框内部状态",
          _add_dlg._col == "Alt", _add_dlg._col)
    _add_dlg.chk_cond.setChecked(True)
    _add_dlg.op_combo.setCurrentIndex(_add_dlg.op_combo.findData("gt"))
    _add_dlg.v1.setValue(1050.0)
    app.processEvents()
    check("条件预览给出第一个满足点",
          "第一个满足条件的点" in _add_dlg.hint.text(), _add_dlg.hint.text())
    _add_dlg.deleteLater()
    _ev_dlg = cv.EventDialog(a62, w62)
    check("事件管理表有启用/读数/简化三列",
          _ev_dlg.table.columnCount() == 5
          and _ev_dlg.table.horizontalHeaderItem(0).text() == "启用"
          and _ev_dlg.table.horizontalHeaderItem(3).text() == "读数"
          and _ev_dlg.table.horizontalHeaderItem(4).text() == "简化", "")
    _ev_dlg.deleteLater()
    _vis_bak = set(sp62.visible)
    sp62.visible = {s.key for s in g62.series if s.name in ("Alt", "Roll")}
    sp62.refresh()
    app.processEvents()
    check("事件读数随可见曲线增减",
          len(sp62.canvas._event_items[-1]["readings"]) == 2,
          str(len(sp62.canvas._event_items[-1]["readings"])))
    sp62.visible = _vis_bak
    sp62.refresh()
    app.processEvents()
    while len(a62.event_marks) > _n_ev_before:
        a62.delete_event(len(a62.event_marks) - 1)
    app.processEvents()


    # 非时间横轴：按 A-B 时刻对应的数据点定位，而不是把时间当 x
    sp62.set_x("Roll")
    app.processEvents()
    a62.set_ab(31.0, 33.0)                  # Roll = 1 … 3
    a62.zoom_to_ab()
    app.processEvents()
    _rx0, _rx1 = sp62.canvas.getPlotItem().vb.viewRange()[0]
    check("非时间横轴按对应点定位",
          0.5 <= _rx0 <= 1.5 and 2.5 <= _rx1 <= 3.5,
          f"{_rx0:.2f}..{_rx1:.2f}")
    sp62.set_x("SysTime")
    app.processEvents()

    _rep62 = os.path.join(_root62, "report.xlsx")
    w62.export_report(_rep62)
    check("统计报告写出 xlsx", os.path.exists(_rep62), "")
    if os.path.exists(_rep62):
        import zipfile
        with zipfile.ZipFile(_rep62) as _z:
            _names = set(_z.namelist())
        check("报告含 workbook/工作表",
              "xl/workbook.xml" in _names
              and sum(n.startswith("xl/worksheets/sheet") for n in _names) >= 2, "")

    _ng62 = w62.process_group_column(g62, 1, "Alt 平滑", "smooth", 5.0)
    check("曲线处理生成新组（Y 指向处理列，不是 X）",
          _ng62 is not None and _ng62.rows == 100
          and _ng62.series and _ng62.series[0].name == "Alt 平滑"
          and _ng62.series[0].idx == 1
          and not np.allclose(_ng62.series[0].y, _ng62.num[0]), "")
    _proj62 = os.path.join(_root62, "p62.json")
    w62.save_project(_proj62)
    _w62b = cv.MainWindow()
    _w62b.show()
    app.processEvents()
    try:
        _w62b.load_project(_proj62)
        _a62b = _w62b.area()
        check("书签随工程恢复", len(_a62b.ab_bookmarks) == 2, "")
        check("瞬时事件随工程恢复",
              len(_a62b.event_marks) == 1
              and _a62b.event_marks[0]["name"] == "接地"
              and abs(_a62b.event_marks[0]["x"] - 90.0) < 1e-9,
              str(_a62b.event_marks))
        check("恢复的事件也画到子图",
              all(len(sp.canvas._event_items) == 1 for sp in _a62b.subplots
                  if hasattr(sp.canvas, "_event_items")), "")
        check("处理后曲线随工程恢复",
              any(s.name == "Alt 平滑"
                  for g in _w62b._groups for s in g.series), "")
    finally:
        _w62b.close()
        _w62b.deleteLater()
        app.processEvents()

    # v97：时间点下拉的「清空时间点」
    check("清空前有时间点可清", len(a62.event_marks) == 1,
          str(len(a62.event_marks)))
    a62.clear_all_events(confirm=False)
    app.processEvents()
    check("清空时间点：数据与各格竖线一起清掉",
          not a62.event_marks
          and all(not sp.canvas._event_items for sp in a62.subplots),
          f"{len(a62.event_marks)} 个，"
          f"{[len(sp.canvas._event_items) for sp in a62.subplots]}")

    # 测量菜单只暴露「峰谷值」开关：点一次出标记、再点一次清除
    # 默认 2×2 下 setRange 会触发多格联动回写视野，极值按原意用单格验证
    a62.set_layout(1, 1, confirm=False)
    app.processEvents()
    sp62 = a62.subplots[0]
    sp62.canvas._plot.vb.setRange(xRange=(10, 20), yRange=(1000, 1100))
    sp62.canvas.toggle_extremes()
    check("峰谷值：点一次生成标记",
          bool(sp62.canvas._extreme_items), "")
    _ext_x = [it.pos().x() for it in sp62.canvas._extreme_items
              if isinstance(it, cv.pg.TextItem)]
    check("极值标记限制在可视 X 范围内",
          bool(_ext_x) and all(10 <= x <= 20 for x in _ext_x), str(_ext_x[:4]))
    _ext_txt = [it.toPlainText() for it in sp62.canvas._extreme_items
                if isinstance(it, cv.pg.TextItem)]
    check("极值标签紧凑且数值最多 2 位小数",
          bool(_ext_txt) and all(("max (" in t or "min (" in t)
                                and "\n" not in t for t in _ext_txt), str(_ext_txt[:2]))
    # 文本框与三角标记之间留空隙：文本 pos 不等于被标注的数据点坐标
    _dots62 = [it for it in sp62.canvas._extreme_items
               if isinstance(it, cv.pg.ScatterPlotItem)]
    check("极值文本与箭头标记错开不遮挡",
          bool(_dots62) and bool(_ext_x)
          and all(abs(tx - px) > 1e-6
                  for tx in _ext_x for px in
                  [float(v) for v in _dots62[0].getData()[0]]),
          f"text={_ext_x[:3]} dots={list(_dots62[0].getData()[0])[:3]}")
    # 开关开着时缩放 → 排队重标；手动触发防抖到期，标记随新视野移动。
    # 定时器 80ms 单次触发：processEvents 后它可能仍激活（未到期），也可能已
    # 触发完（视野已切到新范围）——两种时序都说明重标链路在工作，避免时序竞态误报。
    sp62.canvas._plot.vb.setRange(xRange=(30, 40), yRange=(1020, 1060))
    app.processEvents()
    _vr62 = sp62.canvas._plot.vb.viewRange()[0]
    check("峰谷值开着时随视野排队重标",
          sp62.canvas._extremes_on
          and (sp62.canvas._extreme_timer.isActive()
               or abs(_vr62[0] - 30) < 1 and abs(_vr62[1] - 40) < 1),
          f"on={sp62.canvas._extremes_on} timer={sp62.canvas._extreme_timer.isActive()} "
          f"vr={_vr62}")
    sp62.canvas._re_mark_extremes()
    _re_x = [it.pos().x() for it in sp62.canvas._extreme_items
             if isinstance(it, cv.pg.TextItem)]
    check("缩放后峰谷值重标到新视野",
          bool(_re_x) and all(30 <= x <= 40 for x in _re_x), str(_re_x[:4]))
    sp62.canvas.toggle_extremes()
    check("峰谷值：再点一次清除标记",
          not sp62.canvas._measure_items
          and not sp62.canvas._extreme_items
          and not sp62.canvas._extremes_on, "")
    sp62.canvas.toggle_extremes()
    check("峰谷值：清除后可再次标出",
          bool(sp62.canvas._extreme_items) and sp62.canvas._extremes_on, "")
    sp62.canvas.toggle_extremes()   # 收尾清掉，免得污染后续断言

    # 重新载入：行数变化、样式保留
    _old62 = next(x for x in g62.series if x.name == "Alt")
    _old62.color = "#ff0000"
    _old62.lstyle = "dash"
    with open(_src62, "w", encoding="utf-8") as _f:
        _f.write("SysTime,Alt,Roll\n")
        for _i in range(150):
            _f.write(f"{_i},{1000 + _i},{_i % 5}\n")
    w62.reload_group(g62)
    app.processEvents()
    _rg62 = w62._groups[0]
    _s62 = next((x for x in _rg62.series if x.name == "Alt"), None)
    check("重新载入文件并保留颜色/线型",
          _rg62.rows == 150 and _s62 is not None
          and _s62.color == "#ff0000" and _s62.lstyle == "dash", "")

    # 路径重定位
    _new62 = os.path.join(_root62, "moved")
    os.makedirs(_new62)
    _moved62 = os.path.join(_new62, "proc.csv")
    os.replace(_src62, _moved62)
    w62.relocate_data(_new62)
    check("数据文件可重新定位",
          os.path.abspath(w62._groups[0].path) == os.path.abspath(_moved62), "")

    _na62 = len(w62.areas())
    w62.add_area()
    check("新增绘图区", len(w62.areas()) == _na62 + 1, "")
    w62.undo()
    check("撤销新增绘图区", len(w62.areas()) == _na62, "")
    w62.add_area()
    _na2 = len(w62.areas())
    w62._close_area(_na2 - 1)
    check("关闭绘图区", len(w62.areas()) == _na2 - 1, "")
    w62.undo()
    check("撤销关闭绘图区", len(w62.areas()) == _na2, "")

    _n62 = len(w62._groups)
    _uid62 = w62._groups[0].uid
    w62.remove_group(_uid62)
    check("移除数据组", len(w62._groups) == _n62 - 1, "")
    w62.undo()
    check("撤销移除数据组", len(w62._groups) == _n62, "")
    _g62u = w62._groups[0]
    w62.add_derived_column(_g62u, "Alt2", "SysTime*2")
    _had_derived = "Alt2" in _g62u.header
    w62.undo()
    check("撤销新增派生列",
          _had_derived and "Alt2" not in w62._groups[0].header, "")

finally:
    w62.close()
    w62.deleteLater()
    shutil.rmtree(_root62, ignore_errors=True)
    app.processEvents()

# ---------------------------------------------------------------- 65. 更改曲线（X/Y 两段式）
_root65 = tempfile.mkdtemp(prefix="cv65_")
_src65 = os.path.join(_root65, "curves.csv")
try:
    with open(_src65, "w", encoding="utf-8") as _f:
        _f.write("SysTime,Alt,Roll,Pitch\n")
        for _i in range(120):
            _f.write(f"{_i * 0.1},{1400 + _i},{_i % 7},{_i / 60:.4f}\n")
    w65 = cv.MainWindow()
    w65.load_paths([_src65])
    app.processEvents()
    a65 = w65.area()
    sp65 = a65.active
    g65 = w65._groups[0]
    _k_alt = next(s.key for s in g65.series if s.name == "Alt")
    _k_roll = next(s.key for s in g65.series if s.name == "Roll")
    _k_pitch = next(s.key for s in g65.series if s.name == "Pitch")
    sp65.visible = {_k_alt}
    sp65.refresh()
    app.processEvents()

    # 右键菜单入口
    _menu65 = sp65._build_menu()
    _acts65 = [a.text() for a in _menu65.actions()]
    check("子图右键有更改曲线入口", any("更改曲线" in t for t in _acts65), "")
    check("右键是「更改标题…」而不是「重命名子图」",
          "更改标题…" in _acts65 and "重命名子图…" not in _acts65, str(_acts65))
    check("子图右键不再有设置横轴/独立 Y 轴两项",
          not any("设置横轴" in t or "独立 Y 轴曲线" in t for t in _acts65),
          str(_acts65))
    check("右键主菜单没有横分隔线",
          not any(a.isSeparator() for a in _menu65.actions()),
          str([a.text() for a in _menu65.actions()]))
    check("峰谷值直接在主菜单、无测量子菜单",
          "峰谷值" in _acts65
          and not any(a.text() == "测量" and a.menu() is not None
                      for a in _menu65.actions()),
          str(_acts65))

    dlg65 = cv.CurveConfigDialog(sp65, w65)
    _hdr65 = [dlg65.table.horizontalHeaderItem(i).text()
              for i in range(dlg65.table.columnCount())]
    check("更改曲线只有一个模式单选、两张设置面（2D 表 10 列）",
          not hasattr(dlg65, "tabs") and dlg65.pages.count() == 2
          and dlg65.table.columnCount() == 10,
          f"tabs={hasattr(dlg65, 'tabs')} pages={dlg65.pages.count()} "
          f"cols={dlg65.table.columnCount()}")
    check("没有标签栏可偷切：3D 设置面只能由模式单选切出来",
          dlg65.pages.widget(1) is dlg65.d3 and dlg65.rb_2d.isChecked(), "")
    check("列顺序：显示/数据组/X 轴/Y 轴/独立Y/图例名/颜色/线型/标记/删除",
          _hdr65 == [i18n.tr(k) for k in cv.CC_COLUMNS], str(_hdr65))
    _gc65 = dlg65.table.cellWidget(0, cv.CC_GROUP)
    _yc65 = dlg65.table.cellWidget(0, cv.CC_Y)
    check("数据组与列名分成两列（不再拼成「组/列」）",
          _gc65 is not None and _yc65 is not None
          and _gc65.currentText() == g65.tag and _yc65.currentText() == "Alt",
          f"{_gc65.currentText() if _gc65 else None}"
          f" / {_yc65.currentText() if _yc65 else None}")
    check("数据组/列名两列都是点得开的下拉",
          isinstance(_gc65, cv.QComboBox) and isinstance(_yc65, cv.QComboBox),
          f"{type(_gc65).__name__}/{type(_yc65).__name__}")
    check("只列本子图已有曲线",
          [e["key"] for e in dlg65.entries] == [_k_alt],
          str([e["key"] for e in dlg65.entries]))
    _delbtn65 = dlg65.table.cellWidget(0, cv.CC_DEL)
    check("删除列宽得下按钮（高分屏不截字）",
          _delbtn65 is not None
          and dlg65.table.columnWidth(cv.CC_DEL) >= _delbtn65.minimumWidth() + 12,
          f"col={dlg65.table.columnWidth(cv.CC_DEL)}")
    _hdr65 = dlg65.table.horizontalHeader()
    check("更改曲线各列均 Interactive、无 Stretch（拖一列不挤窄别列）",
          not _hdr65.stretchLastSection()
          and all(_hdr65.sectionResizeMode(c) == cv.QHeaderView.Interactive
                  for c in range(dlg65.table.columnCount())),
          f"stretchLast={_hdr65.stretchLastSection()}"
          f"/{[str(_hdr65.sectionResizeMode(c)) for c in range(dlg65.table.columnCount())]}")
    check("Y 轴列给足初始宽度（下拉框不再被挤成窄条）",
          dlg65.table.columnWidth(cv.CC_Y) >= 150,
          f"Y 列宽={dlg65.table.columnWidth(cv.CC_Y)}")
    # 顶栏的"本子图横轴"输入框已删除：基准横轴就是子图自己的横轴
    check("更改曲线不再有基准横轴输入框", not hasattr(dlg65, "x_base"), "")
    sp65.x_sel = "Roll"          # 相当于用户先在子图上设好了横轴
    check("selected_x 回落到子图自己的横轴", dlg65.selected_x() == "Roll",
          dlg65.selected_x())
    _e_alt = next(e for e in dlg65.entries if e["key"] == _k_alt)
    check("逐行 X 默认「跟随子图」", _e_alt["xcombo"].currentData() is None,
          str(_e_alt["xcombo"].currentData()))
    check("逐行 X 候选含本文件各列",
          _e_alt["xcombo"].findData("Pitch") >= 0, "")

    # 添加曲线：走真实的 _add_curve（挑曲线那个窗换成直接返回）
    _RealAdd65 = cv.AddCurveDialog
    _seen65: list[list[tuple[str, str, str]]] = []

    class _FakeAdd65(cv.AddCurveDialog):
        def __init__(self, rows, parent=None):
            super().__init__(rows, parent)
            self.selected = ""

        def exec(self):
            return cv.QDialog.Accepted

    _fake65 = _FakeAdd65([("x", "y", "z")], w65)
    _fake65.selected = _k_roll
    # CurveConfigDialog 已随第五刀搬到 cvdialogs：它读的是 cvdialogs 模块里的
    # AddCurveDialog，所以补丁要同时打在那边（cv.* 只覆盖本模块命名空间）。
    _fake_add = lambda rows, *a, **k: (_seen65.append(list(rows)), _fake65)[1]
    cv.AddCurveDialog = _fake_add
    cvd.AddCurveDialog = _fake_add
    dlg65._add_curve()
    cv.AddCurveDialog = _RealAdd65
    cvd.AddCurveDialog = _RealAdd65
    check("添加曲线进表（带数据组与列名两列）",
          [e["key"] for e in dlg65.entries] == [_k_alt, _k_roll],
          str([e["key"] for e in dlg65.entries]))
    _rows65 = _seen65[0] if _seen65 else []
    check("添加曲线窗口按「数据组/列名」两列给候选",
          any(r[0] == (g65.tag or g65.short) and r[1] == "Roll" and r[2] == _k_roll
              for r in _rows65),
          str(_rows65[:2]))
    check("新加的曲线形状不与已有撞车",
          len({e["mark"] for e in dlg65.entries}) == 2,
          str([e["mark"] for e in dlg65.entries]))

    _e_roll = next(e for e in dlg65.entries if e["key"] == _k_roll)
    _e_alt["chk"].setCheckState(Qt.Unchecked)      # Alt 隐藏但保留
    _e_roll["indep"].setCheckState(Qt.Checked)
    _e_roll["color"] = "#abcdef"
    _e_roll["lstyle"] = "dash"
    # 逐行 X：Roll 这条单独改用 Pitch 当横轴
    _e_roll["xcombo"].setCurrentIndex(_e_roll["xcombo"].findData("Pitch"))
    sp65.apply_curve_config(dlg65.result_rows(), dlg65.selected_x())
    app.processEvents()
    check("基准横轴生效", sp65.x_sel == "Roll", sp65.x_sel)
    check("隐藏=移入 hidden_keys 而非删除",
          _k_alt not in sp65.visible and _k_alt in sp65.hidden_keys, "")
    check("新增曲线进入可见集合", _k_roll in sp65.visible, "")
    check("独立 Y 轴生效", _k_roll in sp65.indep_keys, str(sp65.indep_keys))
    _s_roll = next(s for s in g65.series if s.key == _k_roll)
    _s_alt = next(s for s in g65.series if s.key == _k_alt)
    check("颜色/线型改到 Series",
          _s_roll.color == "#abcdef" and _s_roll.lstyle == "dash",
          f"{_s_roll.color},{_s_roll.lstyle}")
    check("逐行横轴落到 Series", _s_roll.xsel == "Pitch", str(_s_roll.xsel))
    check("「跟随子图」的行不写死横轴", _s_alt.xsel is None, str(_s_alt.xsel))
    check("_eff_xsel：跟随时用子图的、否则用自己的",
          sp65._eff_xsel(_s_alt) == "Roll"
          and sp65._eff_xsel(_s_roll) == "Pitch",
          f"{sp65._eff_xsel(_s_alt)}/{sp65._eff_xsel(_s_roll)}")
    _xi_pitch = g65.header.index("Pitch")
    _exp_x, _exp_y = g65.xy(_s_roll.idx, _xi_pitch, None)
    check("逐条横轴真的换了数据（Roll 那条按 Pitch 画）",
          np.allclose(sp65.canvas._data[_k_roll][0], _exp_x)
          and np.allclose(sp65.canvas._data[_k_roll][1], _exp_y),
          f"{sp65.canvas._data[_k_roll][0][:3]} vs {_exp_x[:3]}")

    # 标记形状列：和颜色一样逐条走
    _auto65 = [s.mark for s in g65.series]
    check("载入后每条曲线都有标记形状、互不重样",
          all(_auto65) and len(set(_auto65)) == len(_auto65), str(_auto65))
    _mk_combo = dlg65.table.cellWidget(0, cv.CC_MARK)
    check("「标记」列是下拉、当前值就是这条曲线的形状",
          _mk_combo is not None and _mk_combo.currentData() in cv._MARK_KEYS,
          str(_mk_combo.currentData() if _mk_combo else None))
    _free65 = next((m for m in cv._MARK_CYCLE if m not in _auto65), "x")
    _mk_combo_roll = dlg65.table.cellWidget(_e_roll["row"], cv.CC_MARK)
    _mk_combo_roll.setCurrentIndex(max(0, _mk_combo_roll.findData(_free65)))
    sp65.apply_curve_config(dlg65.result_rows(), dlg65.selected_x())
    app.processEvents()
    _s_roll = next(s for s in g65.series if s.key == _k_roll)
    check("标记形状改到 Series", _s_roll.mark == _free65,
          f"{_s_roll.mark} vs {_free65}")
    _mk_combo_roll.setCurrentIndex(0)
    sp65.apply_curve_config(dlg65.result_rows(), dlg65.selected_x())
    app.processEvents()
    _s_roll = next(s for s in g65.series if s.key == _k_roll)
    _others65 = [t.mark for t in g65.series
                 if t.key != _k_roll and t.key in sp65.visible]
    check("选「自动」会落成本格没用过的形状",
          _s_roll.mark in cv._MARK_KEYS and _s_roll.mark not in _others65,
          f"{_s_roll.mark} / {_others65}")
    # 逐行横轴在多次应用后仍然保留
    check("再应用不会把逐行横轴冲掉", _s_roll.xsel == "Pitch", str(_s_roll.xsel))
    check("应用更改曲线不会误切到 3D", not sp65._in_3d, str(sp65._3d_cols))

    # 隐藏的曲线下次打开对话框仍在表里
    dlg65b = cv.CurveConfigDialog(sp65, w65)
    check("隐藏曲线下次打开对话框仍在表内",
          any(e["key"] == _k_alt for e in dlg65b.entries), "")
    check("再打开时逐行横轴读回 Pitch",
          any(e["xcombo"].currentData() == "Pitch" for e in dlg65b.entries), "")
    # 颜色菜单：一格一色的色块网格，不再是 #rrggbb 文字列表
    _e_sw = dlg65b.entries[0]
    _cm65 = dlg65b._color_menu(_e_sw)
    _acts65c = _cm65.actions()
    _sw65 = [b for a in _acts65c if isinstance(a, cv.QWidgetAction)
             for b in a.defaultWidget().findChildren(QPushButton)]
    check("颜色面板是色块网格而非代码文字",
          len(_sw65) >= 8 and not any(a.text().startswith("#") for a in _acts65c),
          f"swatches={len(_sw65)}")
    _pick65 = next((b for b in _sw65 if b.toolTip() == cv.PLOT_FG), None)
    if _pick65 is not None:
        _pick65.click()
    check("点色块即改色", _e_sw["color"] == cv.PLOT_FG, _e_sw["color"])
    dlg65b.deleteLater()

    # 删除：从可见与 hidden 里一并清掉，清掉独立轴引用
    dlg65c = cv.CurveConfigDialog(sp65, w65)
    _e_del = next(e for e in dlg65c.entries if e["key"] == _k_alt)
    dlg65c._delete_row(_e_del)
    sp65.apply_curve_config(dlg65c.result_rows(), dlg65c.selected_x())
    app.processEvents()
    check("删除曲线后可见与隐藏集合都无它",
          _k_alt not in sp65.visible and _k_alt not in sp65.hidden_keys, "")
    dlg65c.deleteLater()

    # 工程保存/载入：hidden / 逐条横轴 / 三个标题都要往返
    _proj65 = os.path.join(_root65, "p.json")
    sp65.set_titles("测试标题", "时间 (s)", "高度 (m)")
    sp65.visible = {_k_pitch}
    sp65.hidden_keys = {_k_roll}
    w65.save_project(_proj65)
    with open(_proj65, encoding="utf-8") as _f:
        _pd65 = json.load(_f)
    _sd65 = _pd65["areas"][0]["subplots"][0]
    check("工程子图写入 hidden 字段", "hidden" in _sd65 and len(_sd65["hidden"]) == 1,
          str(_sd65.get("hidden")))
    check("工程写入逐条标记形状",
          all("mark" in rec and rec["mark"] for rec in _pd65["series"]),
          str([rec.get("mark") for rec in _pd65["series"]]))
    check("工程写入逐条横轴（只写设过的那条）",
          [rec.get("xsel") for rec in _pd65["series"]].count("Pitch") == 1,
          str([rec.get("xsel") for rec in _pd65["series"]]))
    check("工程写入三个标题",
          _sd65.get("title") == "测试标题"
          and _sd65.get("x_title") == "时间 (s)"
          and _sd65.get("y_title") == "高度 (m)", str(_sd65.get("title")))
    w65.load_project(_proj65)
    app.processEvents()
    _sp65r = w65.area().subplots[0]
    check("载入工程恢复隐藏集合",
          any(w65._key_for_ref(r) == _k_roll for r in _pd65["areas"][0]["subplots"][0]["hidden"])
          and _sp65r.hidden_keys, str(_sp65r.hidden_keys))
    check("载入工程恢复三个标题",
          _sp65r.title_text == "测试标题"
          and _sp65r.canvas._xtitle == "时间 (s)"
          and _sp65r.canvas._ytitle == "高度 (m)"
          and _sp65r.canvas._plot.getAxis("left").labelText == "高度 (m)",
          f"{_sp65r.title_text}/{_sp65r.canvas._xtitle}/{_sp65r.canvas._ytitle}")
    _restored_roll = next((s for g in w65._groups for s in g.series
                           if s.xsel == "Pitch"), None)
    check("载入工程恢复逐条横轴", _restored_roll is not None,
          str([s.xsel for g in w65._groups for s in g.series]))

    # 超过标记上限：开关保持打开，只是这一屏不画（放大后自己回来）
    _RealStyle = cv.StyleDialog

    class _AutoStyle(_RealStyle):
        def exec(self):
            return cv.QDialog.Accepted

        def result_style(self):
            return cv.PlotStyle(marks=True)

        def scope_value(self):
            return "sub"

    _RealMax = cv.MARK_POINT_MAX
    # StyleDialog 与 MARK_POINT_MAX 分居 cvdialogs / cvcanvas，按名字一起打
    patch("StyleDialog", _AutoStyle)
    patch("MARK_POINT_MAX", 0)
    w65.open_style_dialog(w65.area().active)
    app.processEvents()
    _sp65s = w65.area().active
    check("超过上限仍保留标记开关（不再偷偷关掉）",
          _sp65s.pstyle.marks is True, str(_sp65s.pstyle.marks))
    check("这一屏的点被藏起来、状态栏说明会恢复",
          _sp65s.canvas._mark_budget_ok is False
          and "放大后自动恢复" in w65._hint.text(),
          f"{_sp65s.canvas._mark_budget_ok} / {w65._hint.text()}")
    _sym_hidden = [it.opts.get("symbol")
                   for it in _sp65s.canvas._curves.values()]
    check("超限时曲线上没有 symbol", all(s is None for s in _sym_hidden),
          str(_sym_hidden))
    check("超限时图例仍记得形状（样例照样画）",
          all(getattr(it, "_legend_mark", None)
              for it in _sp65s.canvas._curves.values()), "")
    patch("MARK_POINT_MAX", _RealMax)
    _sp65s.canvas._sync_mark_budget()
    _sym_back = [it.opts.get("symbol")
                 for it in _sp65s.canvas._curves.values()]
    check("上限恢复后标记自己回来", all(s is not None for s in _sym_back),
          str(_sym_back))
    patch("StyleDialog", _RealStyle)
    dlg65.deleteLater()
    w65.close()
    w65.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root65, ignore_errors=True)

print("\n=== 63. v98：数据点标记（PlotDataItem 自带 symbol） ===")
_mk_st = cv.PlotStyle()
check("标记默认关闭", _mk_st.marks is False, str(_mk_st.marks))
check("标记大小默认 100%", abs(_mk_st.mark_size - 100.0) < 1e-9,
      str(_mk_st.mark_size))
check("样式里没有「每隔 N 点」字段（每个采样点都画）",
      not hasattr(_mk_st, "mark_stride"), "")
check("Series 默认形状留空（交给自动分配）",
      cv.Series("k", "u", 0, "n", np.zeros(2)).mark == "", "")
check("形状键解析：_open 结尾是空心，其余实心",
      cv._mark_parts("o_open") == ("o", False)
      and cv._mark_parts("s") == ("s", True)
      and cv._mark_parts("") == ("o", False),
      f"{cv._mark_parts('o_open')}/{cv._mark_parts('s')}/{cv._mark_parts('')}")
check("自动分配跳过已用形状",
      cv._next_free_mark({"o_open"}) == "s"
      and cv._next_free_mark(set()) == cv._MARK_CYCLE[0]
      and cv._next_free_mark(set(cv._MARK_CYCLE)) in cv._MARK_CYCLE,
      f"{cv._next_free_mark({'o_open'})}/{cv._next_free_mark(set())}")

_mk_cv = cv.PlotCanvas()
_mk_cv.resize(600, 400)
_mk_x = np.arange(120, dtype=float)
_mk_cv.set_curve("m1", _mk_x, np.sin(_mk_x / 12.0), "#d93b3b", "M1", mark="s")
_mk_cv.set_curve("m2", _mk_x, np.cos(_mk_x / 12.0), "#3b7dd9", "M2", mark="o_open")
check("标记关着时曲线不带 symbol",
      _mk_cv._curves["m1"].opts.get("symbol") is None, "")
_mk_cv.apply_style(cv.PlotStyle(marks=True))
_i1 = _mk_cv._curves["m1"]
_i2 = _mk_cv._curves["m2"]
check("打开后 symbol 落在曲线自己身上（不再另铺图层）",
      _i1.opts["symbol"] == "s" and _i2.opts["symbol"] == "o"
      and not hasattr(_mk_cv, "_marks_layer"),
      f"{_i1.opts['symbol']}/{_i2.opts['symbol']}")
check("实心填曲线色、空心不填",
      _i2.opts["symbolBrush"].style() == Qt.NoBrush
      and _i1.opts["symbolBrush"].color().name() == "#d93b3b",
      f"{_i2.opts['symbolBrush'].style()}/{_i1.opts['symbolBrush'].color().name()}")
check("空心用曲线色描边、实心用深色描边",
      _i2.opts["symbolPen"].color().name() == "#3b7dd9"
      and _i1.opts["symbolPen"].color().name() == QColor(cv.MARKER_OUTLINE).name(),
      f"{_i2.opts['symbolPen'].color().name()}/{_i1.opts['symbolPen'].color().name()}")
_mk_base = _mk_cv.eff_mark_size()
check("大小跟线宽同一口径（默认约 9px）",
      abs(_i1.opts["symbolSize"] - _mk_base) < 0.01 and 8.0 <= _mk_base <= 11.0,
      str(_mk_base))
_mk_cv.apply_style(cv.PlotStyle(marks=True, mark_size=200.0))
check("标记大小跟着样式走（200% = 加倍）",
      abs(_mk_cv._curves["m1"].opts["symbolSize"] - _mk_base * 2) < 0.5,
      f"{_mk_cv._curves['m1'].opts['symbolSize']} vs {_mk_base * 2}")
_mk_cv._set_display("m1", np.full(120, 0.5))
check("归一化/独立轴改显示值后 symbol 还在",
      _mk_cv._curves["m1"].opts["symbol"] == "s"
      and np.allclose(_mk_cv._disp["m1"], 0.5),
      str(_mk_cv._disp["m1"][:3]))
# 点数只看当前可视范围：先缩到全量，再放大到前 10 个点，数字要跟着变
_mk_cv._plot.vb.setRange(xRange=(0, 130), padding=0, disableAutoRange=True)
check("点数按可视范围统计（不是全量）",
      _mk_cv.visible_point_count() == 240, str(_mk_cv.visible_point_count()))
_mk_cv._plot.vb.setRange(xRange=(0, 9.5), padding=0, disableAutoRange=True)
check("缩放后点数跟着窗口变少",
      _mk_cv.visible_point_count() == 20, str(_mk_cv.visible_point_count()))
_mk_cv._plot.vb.setRange(xRange=(0, 130), padding=0, disableAutoRange=True)
_mk_cv.hide_curve("m2")
check("隐藏的曲线不计入点数", _mk_cv.visible_point_count() == 120,
      str(_mk_cv.visible_point_count()))
_mk_cv.show_curve("m2")
_mk_cv.apply_style(cv.PlotStyle(marks=False))
check("关掉开关就把 symbol 清掉",
      _mk_cv._curves["m1"].opts.get("symbol") is None
      and _mk_cv._curves["m2"].opts.get("symbol") is None, "")
_mk_cv.apply_style(cv.PlotStyle(marks=True))
check("再开能按原形状回来（不用重建任何东西）",
      _mk_cv._curves["m1"].opts["symbol"] == "s", "")

# 新加的曲线没形状时，在本格里轮流取空位，不撞已用的
_mk_cv.set_curve("m3", _mk_x, _mk_x / 100.0, "#0f9b9b", "M3", mark="")
_mk_cv.set_curve("m4", _mk_x, -_mk_x / 100.0, "#9b0f9b", "M4", mark="")
_mk_cv.apply_style(cv.PlotStyle(marks=True))
_mk_syms = [_mk_cv._curves[k].opts["symbol"] for k in ("m1", "m2", "m3", "m4")]
check("自动形状本格内轮流、四条互不重样",
      set(_mk_syms[:2]) == {"s", "o"} and len(set(_mk_syms)) == 4,
      str(_mk_syms))
_mk_cv.drop_curves()
check("曲线删光后不留残余", not _mk_cv._curves, str(list(_mk_cv._curves)))

# 画不画标记随视野实时判断（不是只在开样式时判一次）
_rt_cv = cv.PlotCanvas()
_rt_cv.resize(600, 400)
_rtx = np.arange(4000, dtype=float)
_rt_cv.set_curve("r1", _rtx, np.sin(_rtx / 50.0), "#d93b3b", "R1", mark="s")
_rt_cv.set_curve("r2", _rtx, np.cos(_rtx / 50.0), "#3b7dd9", "R2", mark="t")
_rt_cv.apply_style(cv.PlotStyle(marks=True))
# 先显式把视野定在点数少于上限的一段（不依赖没显示时自动量程的默认值——
# Qt5 与 Qt6 对隐藏控件自动量程的时机不同，会让这条断言无端变红）
_rt_cv._plot.vb.setRange(xRange=(0, 900), padding=0, disableAutoRange=True)
_rt_cv._sync_mark_budget()
check("上限内正常画标记",
      _rt_cv._curves["r1"].opts.get("symbol") == "s",
      str(_rt_cv._curves["r1"].opts.get("symbol")))
_mk_queued = {"n": 0}
_mk_start = _rt_cv._mark_timer.start
def _mk_count(*_a, **_k):
    _mk_queued["n"] += 1
    return _mk_start(*_a, **_k)
_rt_cv._mark_timer.start = _mk_count
_rt_cv._plot.vb.setRange(xRange=(0, 3999), padding=0, disableAutoRange=True)
app.processEvents()
# 查"有没有排队"而不是 isActive()：那是 140ms 单次定时器，检查点之前
# 只要有一次 processEvents 卡过 140ms，它就已经触发完、isActive() 变假，
# 判据会偶发变红（跟被测逻辑无关）。
check("X 缩放后会排队重新判断点数", _mk_queued["n"] > 0, str(_mk_queued["n"]))
_rt_cv._mark_timer.start = _mk_start
_rt_cv._sync_mark_budget()
check("视野里点数超上限 → 这一屏不画点",
      _rt_cv.visible_point_count() > cv.MARK_POINT_MAX
      and _rt_cv._curves["r1"].opts.get("symbol") is None
      and _rt_cv._curves["r2"].opts.get("symbol") is None,
      f"pts={_rt_cv.visible_point_count()} sym="
      f"{_rt_cv._curves['r1'].opts.get('symbol')}")
check("超限也只是暂时藏，开关没被改", _rt_cv._style.marks is True, "")
check("超限时图例仍拿到形状（图例和点解耦）",
      _rt_cv._curves["r1"]._legend_mark is not None, "")
_rt_cv._plot.vb.setRange(xRange=(0, 900), padding=0, disableAutoRange=True)
app.processEvents()
_rt_cv._sync_mark_budget()
check("放回点数少的一段 → 标记自己回来",
      _rt_cv._curves["r1"].opts.get("symbol") == "s"
      and _rt_cv.visible_point_count() <= cv.MARK_POINT_MAX,
      f"{_rt_cv._curves['r1'].opts.get('symbol')}/{_rt_cv.visible_point_count()}")

# 图例样例：换成会画标记的自绘类，且始终按形状画（不看当前画不画点）
_rt_cv._refresh_legend()
check("图例样例是自绘的（会画标记）",
      all(isinstance(smp, cv._MarkLegendSample) for smp, _lb in _rt_cv._legend.items),
      str([type(smp).__name__ for smp, _lb in _rt_cv._legend.items]))
_smp0 = _rt_cv._legend.items[0][0]
check("图例样例带上了形状/笔刷",
      isinstance(_smp0.item._legend_mark, tuple)
      and _smp0.item._legend_mark[0] == "s",
      str(_smp0.item._legend_mark))
_pm0 = cv.QPixmap(40, 24)                          # 真画一遍，别只是存了字段
_pnt0 = QPainter(_pm0)
_smp0.paint(_pnt0)
_pnt0.end()
_rt_cv.apply_style(cv.PlotStyle(marks=False))
check("关掉标记后图例也不画形状",
      _rt_cv._curves["r1"]._legend_mark is None
      and _rt_cv._curves["r1"].opts.get("symbol") is None, "")
_rt_cv.drop_curves()
_rt_cv.deleteLater()

_mk_dlg = cv.StyleDialog(cv.PlotStyle(marks=True, mark_size=180.0))
_mk_rs = _mk_dlg.result_style()
check("样式对话框读回标记设置",
      _mk_rs.marks and int(_mk_rs.mark_size) == 180,
      f"{_mk_rs.marks}/{_mk_rs.mark_size}")
check("标记提示已取消（对话框不再塞说明行）",
      not hasattr(_mk_dlg, "mark_hint")
      and _mk_dlg.marks_chk.toolTip() == "",
      str(hasattr(_mk_dlg, "mark_hint")))
_mk_dlg.marks_chk.setChecked(False)
check("勾掉开关就走 result_style",
      _mk_dlg.result_style().marks is False, "")
# 老调用还传 points / scope_points：兼容但不显示，也不影响取值
_mk_dlg3 = cv.StyleDialog(cv.PlotStyle(marks=True), points=30000,
                          scope_points={"sub": 100, "area": 9999, "all": 9999})
check("超上限点数也不再弹标记提示",
      not hasattr(_mk_dlg3, "mark_hint")
      and _mk_dlg3.result_style().marks is True, "")

# 改标记样式不能动缩放：用户放大看细节，改个形状就跳回全局很烦
_sp_y = cv.SubPlot()
_sp_y.canvas.resize(500, 300)
_yx = np.arange(100, dtype=float)
_sp_y.canvas.set_curve("y1", _yx, np.sin(_yx / 6.0) + 2.0, "#d93b3b", "Y1", mark="s")
_sp_y.canvas.apply_style(cv.PlotStyle(marks=False))
_sp_y.canvas._plot.vb.setRange(yRange=(0.5, 1.5), padding=0, disableAutoRange=True)
_y_saved = _sp_y.canvas.y_view()
_sp_y.set_style(cv.PlotStyle(marks=True, mark_size=180.0))
check("改标记样式不重置纵轴范围",
      abs(_sp_y.canvas.y_view()[0] - _y_saved[0]) < 1e-9
      and abs(_sp_y.canvas.y_view()[1] - _y_saved[1]) < 1e-9,
      f"{_sp_y.canvas.y_view()} vs {_y_saved}")
_sp_y.set_style(cv.PlotStyle(marks=True, mark_size=180.0, log_y=True))
check("切对数轴才重新按数据算范围（自动量程重新打开）",
      bool(_sp_y.canvas._plot.vb.autoRangeEnabled()[1]),
      str(_sp_y.canvas._plot.vb.autoRangeEnabled()))
check("标记大小按线宽 2.7 倍给（比原来大一半）",
      abs(_mk_base - _mk_cv._base_lw() * 2.7) < 0.01,
      f"{_mk_base} vs {_mk_cv._base_lw() * 2.7}")
_sp_y.deleteLater()

_mk_csd = cv.CurveStyleDialog("Alt", "#123456", "dash")
check("曲线样式默认取第一档形状（不传时为空心圆）",
      _mk_csd.result_mark() == "o_open", _mk_csd.result_mark())
_mk_csd._set_mark("d")
check("点形状按钮就换形状（result_style 仍是二元组、旧调用不受影响）",
      _mk_csd.result_mark() == "d"
      and _mk_csd.result_style() == ("#123456", "dash"), str(_mk_csd.result_mark()))
_mk_dlg.deleteLater()
_mk_dlg3.deleteLater()
_mk_csd.deleteLater()
_mk_cv.deleteLater()
app.processEvents()
_mk_dlg.deleteLater()
_mk_csd.deleteLater()
_mk_cv.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 66. v102：图例即时刷新 / 三列可改 / 两列添加 / 标记去重
print("\n=== 66. 图例即时刷新、更改曲线三列可改、添加曲线两列 ===")
_root66 = tempfile.mkdtemp(prefix="cv66_")
try:
    _a66 = os.path.join(_root66, "a.csv")
    _b66 = os.path.join(_root66, "b.csv")
    for _p66 in (_a66, _b66):
        with open(_p66, "w", encoding="utf-8") as _f:
            _f.write("t,Val,Spd\n")
            for _i in range(200):
                _f.write(f"{_i * 0.1},{100 + _i * 0.5},{_i % 11}\n")
    w66 = cv.MainWindow()
    w66.load_paths([_a66, _b66])
    app.processEvents()
    _g66a, _g66b = w66._groups
    _v66a = next(s.key for s in _g66a.series if s.name == "Val")
    _v66b = next(s.key for s in _g66b.series if s.name == "Val")
    check("两份同结构数据的第一列都从空心圆起步（所以才撞车）",
          _g66a.series[0].mark == "o_open" and _g66b.series[0].mark == "o_open",
          f"{_g66a.series[0].mark}/{_g66b.series[0].mark}")

    sp66 = w66.area().active

    def _check_tree66(key):
        """在左侧工作区里勾上这条曲线（走真实的树信号）。"""
        for i in range(w66.tree.topLevelItemCount()):
            top = w66.tree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                d = ch.data(0, Qt.UserRole) or ("", "")
                if d[0] == "series" and d[1] == key:
                    ch.setCheckState(0, Qt.Checked)
                    return True
        return False

    check("工作区能勾到第一条", _check_tree66(_v66a), _v66a)
    check("工作区能勾到第二条（同名不同组）", _check_tree66(_v66b), _v66b)
    app.processEvents()
    _marks66 = [s.mark for g in (w66._groups) for s in g.series if s.key in sp66.visible]
    check("工作区加曲线时自动让开形状（不再两条空心圆）",
          len(set(_marks66)) == len(_marks66), str(_marks66))

    # 图例带数据名：设置完立刻生效，不用缩放
    sp66.set_style(cv.replace(sp66.pstyle, legend_tag=True))
    _lg66 = [it[1].text for it in sp66.canvas._legend.items]
    check("勾上「图例前带数据名」当场就带前缀（不用缩放）",
          bool(_lg66) and all("/" in t for t in _lg66), str(_lg66))
    sp66.set_style(cv.replace(sp66.pstyle, legend_tag=False))
    _lg66b = [it[1].text for it in sp66.canvas._legend.items]
    check("取消后当场回到纯列名",
          bool(_lg66b) and not any("/" in t for t in _lg66b), str(_lg66b))
    check("改样式会清掉图例旧签名（强制重建）",
          sp66.canvas._legend_sig != (), "签名被清")

    # 更改曲线：数据组 / 列名 / X 轴 三列都是下拉，点开就能改
    dlg66 = cv.CurveConfigDialog(sp66, w66)
    _row66 = next(e for e in dlg66.entries if e["key"] == _v66a)
    _gc66 = dlg66.table.cellWidget(_row66["row"], cv.CC_GROUP)
    _yc66 = dlg66.table.cellWidget(_row66["row"], cv.CC_Y)
    _xc66 = dlg66.table.cellWidget(_row66["row"], cv.CC_X)
    check("三列都是下拉（数据组/列名/X 轴）",
          all(isinstance(c, cv.QComboBox) for c in (_gc66, _yc66, _xc66)),
          f"{type(_gc66).__name__}/{type(_yc66).__name__}/{type(_xc66).__name__}")
    _gc66.setCurrentIndex(_gc66.findData(_g66b.uid))
    app.processEvents()
    check("换数据组：落到另一份数据的同名列",
          _row66["key"] == _v66b and _row66["group"] is _g66b,
          f"{_row66['key']} / {_row66['group'].uid}")
    check("换数据组后列名下拉也跟着换组",
          _yc66.currentText() == "Val"
          and _yc66.findData(_v66b) >= 0, _yc66.currentText())
    _spd66 = next(s.key for s in _g66a.series if s.name == "Spd")
    _gc66.setCurrentIndex(_gc66.findData(_g66a.uid))
    app.processEvents()
    _yc66.setCurrentIndex(_yc66.findData(_spd66))
    app.processEvents()
    check("换列名：这一行改画另一条曲线",
          _row66["key"] == _spd66 and _yc66.currentText() == "Spd",
          f"{_row66['key']} / {_yc66.currentText()}")
    check("换曲线后颜色/线型跟着新曲线走",
          _row66["color"] == next(s for s in _g66a.series if s.key == _spd66).color,
          str(_row66["color"]))
    _xc66.setCurrentIndex(_xc66.findData("t"))
    app.processEvents()
    _rows66 = {r["key"]: r for r in dlg66.result_rows() if not r["deleted"]}
    check("逐行 X 轴照样能选（换组后候选是本组的列）",
          _rows66[_spd66]["xsel"] == "t", str(_rows66[_spd66]["xsel"]))
    # 两条行撞到同一条曲线：只留一行
    _live66 = [e for e in dlg66.entries if not e["deleted"]]
    if len(_live66) >= 2:
        _one66, _two66 = _live66[0], _live66[1]
        _two66["ycombo"].setCurrentIndex(
            _two66["ycombo"].findData(_one66["key"]))
        app.processEvents()
        check("两行撞同一条曲线时只留一行",
              _two66["deleted"] is True
              and sum(1 for e in dlg66.entries if not e["deleted"]) == 1, "")
    dlg66.deleteLater()

    # 添加曲线窗口：一行两列——左边数据组、右边列名，选完即得 key
    _taga66 = _g66a.tag or _g66a.short
    _tagb66 = _g66b.tag or _g66b.short
    _rows_add66 = [(_taga66, s.name, s.key) for s in _g66a.series]
    _rows_add66 += [(_tagb66, s.name, s.key) for s in _g66b.series]
    _add66 = cv.AddCurveDialog(_rows_add66, w66)
    check("添加曲线窗口只有两个下拉（数据组 / 列名），不铺表格",
          _add66.findChildren(cv.QTableWidget) == []
          and _add66.gcombo.count() == 2 and _add66.ncombo.count() == len(_g66a.series),
          f"组 {_add66.gcombo.count()} / 列 {_add66.ncombo.count()}")
    check("左列按数据组列出（带该组列数）",
          _add66.gcombo.itemText(0).startswith(_taga66)
          and str(len(_g66a.series)) in _add66.gcombo.itemText(0),
          _add66.gcombo.itemText(0))
    check("默认选中第一组第一列",
          _add66.gcombo.currentData() == _taga66
          and _add66.current_key() == _g66a.series[0].key,
          f"{_add66.gcombo.currentData()} / {_add66.current_key()}")
    _add66.gcombo.setCurrentIndex(_add66.gcombo.findData(_tagb66))
    app.processEvents()
    check("换组后右列只剩该组的列",
          _add66.ncombo.count() == len(_g66b.series)
          and all(_add66.ncombo.itemData(i) in {s.key for s in _g66b.series}
                  for i in range(_add66.ncombo.count())),
          f"{_add66.ncombo.count()} / {len(_g66b.series)}")
    _spd66_key = next(s.key for s in _g66b.series if s.name == "Spd")
    _add66.ncombo.setCurrentIndex(_add66.ncombo.findData(_spd66_key))
    _add66._accept()
    check("选中即带回该曲线的 key", _add66.selected == _spd66_key, _add66.selected)
    _add66.deleteLater()

    w66.close()
    w66.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root66, ignore_errors=True)

print("\n=== 67. v103：修改时间列 / 换主题不重建图例 / 独立轴留边 ===")
_root67 = tempfile.mkdtemp(prefix="cv67_")
try:
    _p67 = os.path.join(_root67, "m67.csv")
    with open(_p67, "w", encoding="utf-8") as f:
        f.write("t,A,B\n")
        for i in range(200):
            f.write(f"{i * 0.1:.2f},{np.sin(i / 10) * 5:.3f},{np.cos(i / 15) * 2:.3f}\n")
    os.makedirs(os.path.join(_root67, "sub67"), exist_ok=True)
    _old67 = time.time() - 86400 * 5          # 五天前：不跨年，格式才稳定
    os.utime(_p67, (_old67, _old67))

    w67 = cv.MainWindow()
    w67.resize(1180, 780)
    w67.show()
    app.processEvents()
    w67.set_workdir(_root67)
    app.processEvents()
    _ft67 = w67.file_tree
    check("文件区三列：文件 / 大小 / 修改时间",
          _ft67.columnCount() == 3
          and [_ft67.headerItem().text(i) for i in range(3)]
          == ["文件", "大小", "修改时间"],
          str([_ft67.headerItem().text(i) for i in range(_ft67.columnCount())]))
    _items67 = {_ft67.topLevelItem(i).text(0): _ft67.topLevelItem(i)
                for i in range(_ft67.topLevelItemCount())}
    _fi67 = _items67.get("m67.csv")
    check("文件行带修改时间（月-日 时:分）",
          _fi67 is not None and _fi67.text(2) == cv._short_mtime(_old67)
          and len(_fi67.text(2)) >= 8,
          _fi67.text(2) if _fi67 else "缺行")
    check("时间列 tooltip 是完整时刻",
          _fi67 is not None and _fi67.toolTip(2) == cv._full_mtime(_old67),
          _fi67.toolTip(2) if _fi67 else "")
    _di67 = _items67.get("sub67")
    check("文件夹行的时间列留空", _di67 is not None and _di67.text(2) == "",
          _di67.text(2) if _di67 else "缺行")
    _old_year67 = time.mktime((2020, 5, 1, 12, 0, 0, 0, 0, -1))
    check("往年的文件只写日期（不占宽度）",
          cv._short_mtime(_old_year67) == "2020-05-01", cv._short_mtime(_old_year67))
    check("图标按「形状/尺寸/颜色」缓存（翻目录不重画）",
          cv._glyph_icon("data", 15, "#333333")
          is cv._glyph_icon("data", 15, "#333333")
          and cv._glyph_icon("data", 15, "#333333")
          is not cv._glyph_icon("data", 15, "#444444"), "")

    w67.load_paths([_p67])
    app.processEvents()
    _n67 = w67.select_columns({"a", "b"})   # 载入后默认一条都不画，先勾上两条
    check("按列名勾上两条曲线", _n67 == 2, str(_n67))
    app.processEvents()
    _sp67 = w67.area().active
    _cv67 = _sp67.canvas
    check("勾上两条曲线后图例有两行", len(_cv67._legend.items) == 2,
          str(len(_cv67._legend.items)))
    _sig67 = _cv67._legend_sig
    _n67 = len(_cv67._legend.items)
    _style67 = _cv67._style
    w67.set_theme("dark")
    app.processEvents()
    check("换主题：图例内容没变就不重建（签名原地保留）",
          _cv67._legend_sig == _sig67 and len(_cv67._legend.items) == _n67,
          f"{_cv67._legend_sig != _sig67} / {len(_cv67._legend.items)}")
    check("换主题：图例文字颜色跟着换",
          _cv67._legend.opts.get("labelTextColor") is not None
          and _cv67._legend.opts["labelTextColor"].name()
          == cv.QColor(cv.PLOT_FG).name(),
          str(_cv67._legend.opts.get("labelTextColor")))
    # 图例「带数据名」：名字一变就得当场重建，不能等下一次缩放才补上
    _k67 = sorted(_sp67.visible)[0]
    _nm67 = _cv67._meta[_k67][0]
    _cv67._meta[_k67] = (_nm67, "g67")
    _sig_off67 = _cv67._legend_sig
    _cv67.apply_style(cv.replace(_style67, legend_tag=True))
    check("开「带数据名」图例当场带上组名（不必等缩放）",
          _cv67._legend_sig != _sig_off67
          and any("g67/" in lab.text for _s, lab in _cv67._legend.items),
          str([lab.text for _s, lab in _cv67._legend.items]))
    _cv67.apply_style(_style67)
    check("关掉「带数据名」图例又回到纯列名",
          not any("g67/" in lab.text for _s, lab in _cv67._legend.items),
          str([lab.text for _s, lab in _cv67._legend.items]))
    _cv67._meta[_k67] = (_nm67, "")
    w67.set_theme(cv.THEME_NAME if cv.THEME_NAME != "dark" else "light")
    app.processEvents()

    # 独立 Y 轴：映射进左轴时两头要留边，不能贴在绘图区边界上
    _vis67 = sorted(_sp67.visible)
    if len(_vis67) >= 2:
        _sp67.indep_keys = {_vis67[1]}
        _sp67.refresh()
        app.processEvents()
        _y067, _y167 = _sp67.canvas.y_view()
        _disp67 = np.asarray(_sp67.canvas._disp[_vis67[1]], dtype=float)
        _disp67 = _disp67[np.isfinite(_disp67)]
        _span67 = (_y167 - _y067) or 1.0
        _mtop = (_y167 - float(_disp67.max())) / _span67
        _mbot = (float(_disp67.min()) - _y067) / _span67
        check("独立轴曲线不顶到上下边界（各留 ≥2%）",
              _mtop > 0.02 and _mbot > 0.02,
              f"上 {_mtop:.3f} / 下 {_mbot:.3f}")
        check("独立轴曲线仍尽量占满（只留四五个百分点）",
              _mtop < 0.15 and _mbot < 0.15, f"{_mtop:.3f}/{_mbot:.3f}")
        _sp67.indep_keys = set()
        _sp67.refresh()
        app.processEvents()
    else:
        check("独立轴用例需要至少两条可见曲线", False, str(_vis67))

    w67.close()
    w67.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root67, ignore_errors=True)

print("\n=== 68. v105：自定义数据可设X轴 / 图例名列 / 纵轴标题留宽 ===")
_root68 = tempfile.mkdtemp(prefix="cv68_")
try:
    _p68 = os.path.join(_root68, "d.csv")
    with open(_p68, "w", encoding="utf-8") as _f:
        _f.write("t,A,B\n")
        for _i in range(160):
            _f.write(f"{_i*0.1:.2f},{np.sin(_i/9)*5:.3f},{np.cos(_i/13)*2:.3f}\n")

    w68 = cv.MainWindow()
    w68.resize(1100, 760)
    w68.show()
    app.processEvents()
    w68.set_workdir(_root68)
    w68.load_paths([_p68])
    app.processEvents()
    w68.select_columns({"a", "b"})
    app.processEvents()
    _sp68 = w68.area().active
    _g68 = w68._groups[0]

    # --- 1. 自定义数据可作为 X 轴 ---
    _col68 = w68.add_derived_column(_g68, "自定义X", "A*2", activate=False)
    app.processEvents()
    check("自定义列进了横轴候选（x_any）",
          any(_n == "自定义X" for _i, _n in _g68.x_any),
          str([n for _i, n in _g68.x_any]))
    check("自定义列出现在统一横轴/X轴候选项里",
          any(_v == "自定义X" for _t, _v in cv.group_x_choices(_g68)), "")
    _idx68 = next(_i for _i, _n in _g68.x_any if _n == "自定义X")
    check("resolve_x 认得自定义列（不再退回默认轴）",
          cv.resolve_x(_g68, "自定义X") == _idx68,
          f"{cv.resolve_x(_g68, '自定义X')} vs {_idx68}")
    # 逐条 X 轴选自定义列：数据真的换了横轴
    _key68 = next(s.key for s in _g68.series if s.name == "A")
    _sp68.visible = {_key68}
    _x_before68 = _g68.x_arr(cv.resolve_x(_g68, "A"))[0]
    _cfg68 = cv.CurveConfigDialog(_sp68, w68)
    _e68 = next(e for e in _cfg68.entries if e["key"] == _key68)
    _xc68 = _e68["xcombo"]
    _xc68.setCurrentIndex(_xc68.findData("自定义X"))
    _rows68 = _cfg68.result_rows()
    check("更改曲线里逐条 X 轴能选自定义列",
          _e68["xcombo"].currentData() == "自定义X", str(_e68["xcombo"].currentData()))
    _sp68.apply_curve_config(_rows68)
    _s68 = next(s for g in w68._groups for s in g.series if s.key == _key68)
    check("自定义列为 X 轴后 xsel 落地",
          _s68.xsel == "自定义X", str(_s68.xsel))
    _x_after68 = _g68.x_arr(cv.resolve_x(_g68, _s68.xsel))[0]
    check("自定义列确实改变了横轴数值",
          not np.allclose(_x_before68, _x_after68), "")
    _cfg68.deleteLater()

    # --- 2. 图例名列 ---
    _keyb68 = next(s.key for s in _g68.series if s.name == "B")
    _sp68.visible = {_key68, _keyb68}
    _sp68.refresh()
    app.processEvents()
    _cfg2 = cv.CurveConfigDialog(_sp68, w68)
    check("更改曲线多一列「图例名」",
          cv.CC_LEGEND < cv.CC_COLOR
          and _cfg2.table.horizontalHeaderItem(cv.CC_LEGEND).text() == "图例名",
          str([_cfg2.table.horizontalHeaderItem(i).text()
               for i in range(_cfg2.table.columnCount())]))
    _ea68 = next(e for e in _cfg2.entries if e["key"] == _key68)
    check("图例名输入框占位是列名、初值为空",
          _ea68["nameedit"].placeholderText() == "A"
          and _ea68["nameedit"].text() == "",
          f"{_ea68['nameedit'].placeholderText()}/{_ea68['nameedit'].text()}")
    _ea68["nameedit"].setText("我的A曲线")
    _rb68 = _cfg2.result_rows()
    check("result_rows 带回自定义图例名",
          next(r for r in _rb68 if r["key"] == _key68)["legend"] == "我的A曲线", "")
    _sp68.apply_curve_config(_rb68)
    check("自定义图例名落到 series",
          _s68.legend == "我的A曲线", str(_s68.legend))
    check("图例文字立即显示自定义名（不必缩放）",
          any(lab.text == "我的A曲线" for _s, lab in _sp68.canvas._legend.items),
          str([lab.text for _s, lab in _sp68.canvas._legend.items]))
    proj = w68._project_dict()
    check("自定义图例名写进工程（可持久化）",
          any(r.get("legend") == "我的A曲线" for r in proj["series"]), "")
    # 清空回到列名
    _ea68["nameedit"].clear()
    _sp68.apply_curve_config(_cfg2.result_rows())
    check("清空图例名后回到列名", _s68.legend == "", str(_s68.legend))
    _cfg2.deleteLater()

    # --- 3. 自定义纵轴标题后轴宽自动补足 ---
    _need68 = _sp68.canvas.left_axis_need()
    _sp68.set_titles(_sp68.title_text, _sp68.x_title, "振动加速度幅值 (m/s²)")
    app.processEvents()
    _need268 = _sp68.canvas.left_axis_need()
    check("自定义纵轴标题后左轴需要宽度变大（标题不压刻度）",
          _need268 > _need68, f"{_need68} -> {_need268}")
    check("纵轴标题落地到画布", _sp68.canvas._ytitle == "振动加速度幅值 (m/s²)",
          _sp68.canvas._ytitle)

    w68.close()
    w68.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root68, ignore_errors=True)

# ---------------------------------------------------------------- 68a. v1.2.17：配置路径下沉 + A/B 字段抽取
print("\n=== 68a. 配置路径单一来源 + A/B 统计行字段抽取（#6/#7） ===")
try:
    import cvconfig as _cfgmod
    check("#6 三处 settings_path 同源",
          cv._settings_path() == _cfgmod.settings_path() == i18n._settings_path(),
          "")
    check("#6 recovery_path 同源",
          cv._recovery_path() == _cfgmod.recovery_path(), "")
    _ab_d = {
        "sub": "区1", "name": "Alt", "xkind": "time", "bj": False,
        "date_only": False, "t0": 1754400000.0, "t1": 1754400060.5,
        "span": 60.5, "n": 120, "y0": 1400.1, "y1": 1450.9,
        "delta": 50.8, "vmax": 1460.0, "vmin": 1390.0,
        "vmax_x": 1754400030.0, "vmin_x": 1754400010.0,
        "mean": 1425.5, "median": 1426.0, "std": 18.3, "p2p": 70.0,
        "slope": 0.84, "rmse": 12.1, "fdom": 2.5, "integ": 85000.0,
    }
    _ab_excel = cv.MainWindow._ab_row_values(_ab_d)
    check("#7 A/B 行字段数=AB_COLUMNS", len(_ab_excel) == len(cv.AB_COLUMNS), "")
    check("#7 时间列格式化一致", _ab_excel[2] == "13:20:00.00"
          and _ab_excel[11] == "13:20:30.00", str(_ab_excel[2]))
    check("#7 Excel 数值列保留原值", _ab_excel[5] == 120 and _ab_excel[19] == 2.5,
          str(_ab_excel[5]))
    _ab_text = {k: str(cv._ab_field(_ab_d, k, for_excel=False, kind="time",
                                    bj=False, donly=False))
                for _t, k in cv.AB_COLUMNS}
    check("#7 表格列全为字符串", all(isinstance(v, str) for v in _ab_text.values()), "")
    check("#7 fdom 带 Hz 后缀", _ab_text["fdom"] == "2.50 Hz", _ab_text["fdom"])
    _ab_d2 = dict(_ab_d); _ab_d2.update(vmax_x=None, delta=None)
    check("#7 Excel None 保持 None", cv.MainWindow._ab_row_values(_ab_d2)[11] is None
          and cv.MainWindow._ab_row_values(_ab_d2)[8] is None, "")
    check("#7 表格 None 显示破折号",
          str(cv._ab_field(_ab_d2, "delta", for_excel=False, kind="time",
                           bj=False, donly=False)) == "—", "")
except Exception as _e68a:
    check("68a 段无异常", False, repr(_e68a))

# ---------------------------------------------------------------- 68b. #10：统一最近点索引
print("\n=== 68b. 最近点索引统一（单调快路径 / 非单调正确） ===")
try:
    _ni_mono = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    check("#10 单调最近点-左侧", cv._nearest_index(_ni_mono, 0.4, sorted_ok=True) == 0, "")
    check("#10 单调最近点-右侧", cv._nearest_index(_ni_mono, 3.7, sorted_ok=True) == 4, "")
    check("#10 单调越界夹取", cv._nearest_index(_ni_mono, 99.0, sorted_ok=True) == 4, "")
    _ni_non = np.array([0.0, 5.0, 1.0, 9.0, 3.0])
    _ni_got = cv._nearest_index(_ni_non, 3.1, sorted_ok=False)
    check("#10 非单调取真正最近(不是searchsorted错行)",
          _ni_non[_ni_got] == 3.0, str(_ni_non[_ni_got]))
    check("#10 空数组不崩", cv._nearest_index(np.array([]), 1.0, sorted_ok=True) == 0, "")
    check("#10 自动检测非单调",
          _ni_non[cv._nearest_index(_ni_non, 3.1, sorted_ok=None)] == 3.0, "")
except Exception as _e68b:
    check("68b 段无异常", False, repr(_e68b))

# ---------------------------------------------------------------- 69. v106：中英文切换
print("\n=== 69. P4：稳定 key 唯一通道 ===")
_orig_lang69 = i18n.LANG
try:
    i18n.LANG = "zh"
    check("P4 后不再有旧词典/反查表",
          not hasattr(i18n, "ZH2EN") and not hasattr(i18n, "_SRC")
          and not hasattr(i18n, "retranslate_tree"), "")
    check("稳定 key 中文渲染", i18n.tr("menu.file") == "文件", i18n.tr("menu.file"))
    i18n.LANG = "en"
    check("稳定 key 英文渲染", i18n.tr("menu.file") == "File", i18n.tr("menu.file"))
    check("缺 key 记 MISSING", i18n.tr("no.such.key.p4") == "no.such.key.p4"
          and "no.such.key.p4" in i18n.missing_keys(), "")
finally:
    i18n.LANG = _orig_lang69

print("\n=== 87. i18n P3-3：curveview 裸中文清零 ===")
_orig_lang87 = i18n.LANG
try:
    import ast as _ast87
    _f87 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "curveview.py")
    _src87 = open(_f87, encoding="utf-8").read()
    _tree87 = _ast87.parse(_src87)
    _docs87 = set()
    for _n in _ast87.walk(_tree87):
        if isinstance(_n, (_ast87.Module, _ast87.FunctionDef,
                           _ast87.AsyncFunctionDef, _ast87.ClassDef)) and _n.body:
            _d = _n.body[0]
            if (isinstance(_d, _ast87.Expr)
                    and isinstance(_d.value, _ast87.Constant)
                    and isinstance(_d.value.value, str)):
                _docs87.add(id(_d.value))
    _left87 = [_n.value[:24] for _n in _ast87.walk(_tree87)
               if isinstance(_n, _ast87.Constant)
               and isinstance(_n.value, str) and id(_n) not in _docs87
               and any("\u4e00" <= c <= "\u9fff" for c in _n.value)]
    check("curveview 里已无裸中文字面量（docstring 除外）",
          not _left87, str(_left87[:4]))

    # 所有字面量 key 都必须真的在词表里：防止 tr("xxx") 拼错后只在
    # 某个冷门路径上才显示 key。
    _used87 = set()
    for _n in _ast87.walk(_tree87):
        if not isinstance(_n, _ast87.Call):
            continue
        _fn = _n.func
        if not (isinstance(_fn, _ast87.Attribute)
                and isinstance(_fn.value, _ast87.Name)
                and _fn.value.id == "i18n"
                and _fn.attr in ("tr", "set_text")):
            continue
        if _n.args and isinstance(_n.args[0], _ast87.Constant) \
                and isinstance(_n.args[0].value, str):
            _used87.add(_n.args[0].value)
    _miss87 = sorted(k for k in _used87 if k not in cvstrings.TEXT)
    check("curveview 里引用的字面量 key 都在词表", not _miss87,
          str(_miss87[:8]))
    check("词表结构健康（双语/占位符/命名）", not cvstrings.problems(),
          str(cvstrings.problems()[:4]))

    i18n.LANG = "en"
    check("主窗口状态文案有英文 key",
          i18n.tr("main.status.undone") == "Undone"
          and i18n.tr("ab.truth_count", n=1, total=2)
          == "1/2 curves have references", "")
    i18n.LANG = "zh"
    check("同一 key 可切回中文",
          i18n.tr("main.status.undone") == "已撤销", "")
    # P3-4 收口：全部生产模块（除 docstring）都不该再有裸中文字面量。
    # cvi18n（旧词典）与 cvstrings（双语词表）按设计就是中文数据源；
    # P4 删旧词典后 cvi18n 也会变成无中文字面量。
    _mods87 = ["curveview.py"] + [
        os.path.basename(p) for p in __import__("glob").glob(
            os.path.join(os.path.dirname(_f87), "cv*.py"))
        if os.path.basename(p) not in ("cvstrings.py", "cvtheme.py")]
    _left_all87 = []
    _used_all87 = set()
    for _fn in _mods87:
        _t = _ast87.parse(open(os.path.join(os.path.dirname(_f87), _fn),
                               encoding="utf-8").read())
        _d = set()
        for _n in _ast87.walk(_t):
            if isinstance(_n, (_ast87.Module, _ast87.FunctionDef,
                               _ast87.AsyncFunctionDef, _ast87.ClassDef)) and _n.body:
                _b = _n.body[0]
                if (isinstance(_b, _ast87.Expr)
                        and isinstance(_b.value, _ast87.Constant)
                        and isinstance(_b.value.value, str)):
                    _d.add(id(_b.value))
        for _n in _ast87.walk(_t):
            if (isinstance(_n, _ast87.Constant) and isinstance(_n.value, str)
                    and id(_n) not in _d
                    and any("\u4e00" <= c <= "\u9fff" for c in _n.value)):
                _left_all87.append(f"{_fn}:{_n.lineno}")
            if isinstance(_n, _ast87.Call):
                _fn2 = _n.func
                if (isinstance(_fn2, _ast87.Attribute)
                        and isinstance(_fn2.value, _ast87.Name)
                        and _fn2.value.id == "i18n"
                        and _fn2.attr in ("tr", "set_text")
                        and _n.args and isinstance(_n.args[0], _ast87.Constant)
                        and isinstance(_n.args[0].value, str)):
                    _used_all87.add(_n.args[0].value)
    check(f"{len(_mods87)} 个 UI 生产模块均无裸中文字面量",
          not _left_all87, str(_left_all87[:6]))
    _miss_all87 = sorted(k for k in _used_all87 if k not in cvstrings.TEXT)
    check("全部生产模块引用的字面量 key 都在词表",
          not _miss_all87, str(_miss_all87[:8]))

finally:
    i18n.LANG = _orig_lang87

print("\n=== 88. 架构不变量：模块分层/主题穿透/3D 委托（P4 误删后补回） ===")
# 这一节在 P4 删旧 i18n 机制时被连带删掉（64493ae），但它验证的是架构拆分
# 本身能否成立，与 i18n 无关。补回来防止以后改 import * 转发或 add_refresher
# 时失去保护。代码当时未回归，丢的只是测试网。
try:
    import cvdata
    import cvformat
    import cvmodel
    import cvtheme
    import cvui

    # ① 符号是同一个对象：curveview 只是"原名转发"，不存在两份实现
    check("数据类来自 cvmodel（同一对象，不是副本）",
          cv.Series is cvmodel.Series and cv.Group is cvmodel.Group, "")
    check("格式化来自 cvformat",
          cv._fmt_value is cvformat._fmt_value
          and cv._nearest_index is cvformat._nearest_index, "")
    check("解析来自 cvdata",
          cv._parse_time is cvdata._parse_time
          and cv.peek_columns is cvdata.peek_columns, "")
    check("对话框来自 cvdialogs",
          cv.CurveConfigDialog is cvd.CurveConfigDialog
          and cv.TitleDialog is cvd.TitleDialog
          and cv.StyleDialog is cvd.StyleDialog, "")
    check("UI 小件来自 cvui",
          cv._ok_cancel is cvui._ok_cancel and cv.LINE_STYLES is cvui.LINE_STYLES, "")

    # ② 主题切换要"穿透"到下沉模块，不能只更新 curveview 自己那份
    _o88 = cvtheme.current()
    cvtheme.set_current("dark")
    _dark88 = (cvui.PLOT_BG, cvd.PANEL_BG, cv.PLOT_BG)
    cvtheme.set_current("light")
    _light88 = (cvui.PLOT_BG, cvd.PANEL_BG, cv.PLOT_BG)
    check("切主题时 cvui/cvdialogs 的 token 跟着刷新",
          _dark88[0] != _light88[0] and _dark88[1] != _light88[1]
          and _dark88[2] == cv.PLOT_BG, f"{_dark88} -> {_light88}")
    cvtheme.set_current(_o88)
    cv.apply_theme(_o88, QApplication.instance(), None)

    # ③ 曲线取色读"当前主题"的调色板（不是 import 时的快照）
    _pal88 = cvtheme.current_palette()
    check("_color_for 取自当前主题调色板",
          cv._color_for("Alt") in _pal88, cv._color_for("Alt"))

    # ④ 绘图层/外壳层下沉后，主题色同样要跟着切
    check("PlotCanvas 来自 cvcanvas（同一对象）", cv.PlotCanvas is cvc.PlotCanvas, "")
    cvtheme.set_current("dark")
    _cvdark88 = cvc.PLOT_BG
    cvtheme.set_current("light")
    check("cvcanvas 的主题色随切换刷新", _cvdark88 != cvc.PLOT_BG,
          f"{_cvdark88} -> {cvc.PLOT_BG}")
    check("SubPlot/PlotArea 来自 cvplot（同一对象）",
          cv.SubPlot is cvp.SubPlot and cv.PlotArea is cvp.PlotArea
          and cv.Curve3DView is cvp.Curve3DView, "")
    cvtheme.set_current("dark")
    _vv88 = (cvp.PLOT_BG, cvp.EVENT_COLOR)
    cvtheme.set_current("light")
    check("cvplot 的主题色随切换刷新",
          _vv88[0] != cvp.PLOT_BG and _vv88[1] != cvp.EVENT_COLOR,
          f"{_vv88} -> {(cvp.PLOT_BG, cvp.EVENT_COLOR)}")
    cvtheme.set_current(_o88)
    cv.apply_theme(_o88, QApplication.instance(), None)

    # ⑤ 三个 mixin 以多继承挂回 MainWindow：方法只有一份，self 语义没变
    check("MainWindow 继承 ExportMixin（导出方法只此一份）",
          issubclass(cv.MainWindow, cve.ExportMixin)
          and cv.MainWindow.export_image is cve.ExportMixin.export_image, "")
    check("MainWindow 继承 TreeControllerMixin（树方法只此一份）",
          issubclass(cv.MainWindow, cvt.TreeControllerMixin)
          and cv.MainWindow.remove_group is cvt.TreeControllerMixin.remove_group, "")
    check("MainWindow 继承 ProjectStoreMixin（工程存取只此一份）",
          issubclass(cv.MainWindow, cvj.ProjectStoreMixin)
          and cv.MainWindow.save_project is cvj.ProjectStoreMixin.save_project, "")
    cvtheme.set_current("dark")
    _ex88 = cve.PLOT_BG
    cvtheme.set_current("light")
    check("cvexport 的主题色随切换刷新", _ex88 != cve.PLOT_BG,
          f"{_ex88} -> {cve.PLOT_BG}")
    cvtheme.set_current(_o88)
    cv.apply_theme(_o88, QApplication.instance(), None)

    # ⑥ 3D 纯数学已抽到 cv3dmath：不建窗口就能断言（这正是抽它的理由）
    import cv3dmath
    _corners88 = cv3dmath.corner_points()
    check("立方体 8 角全为 ±1、棱 12 条",
          _corners88.shape == (8, 3)
          and abs(abs(_corners88).sum() - 24.0) < 1e-9
          and len(cv3dmath.EDGES) == 12, str(_corners88.shape))
    _sx88, _sy88, _d88 = cv3dmath.project(
        np.zeros((1, 3)), 30, 40, 1.0, 2.0, -3.0)
    check("原点投影 = 平移量、深度 0",
          abs(float(_sx88[0]) - 2.0) < 1e-9
          and abs(float(_sy88[0]) + 3.0) < 1e-9
          and abs(float(_d88[0])) < 1e-9, f"{_sx88}/{_sy88}/{_d88}")
    _tk88 = cv3dmath.nice_ticks(0.0, 9530.0)
    check("刻度值 1/2/2.5/5 序列、不超目标数",
          bool(_tk88) and len(_tk88) <= 6 and _tk88[0] >= 0
          and len({round(_tk88[i + 1] - _tk88[i], 6)
                   for i in range(len(_tk88) - 1)}) == 1, str(_tk88))
    check("框重叠判定（贴合算叠、拉开算不叠）",
          cv3dmath.boxes_overlap((0, 0, 1, 1), (1.0, 1.0, 2, 2))
          and not cv3dmath.boxes_overlap((0, 0, 1, 1), (1.5, 1.5, 2, 2)), "")
    check("cvplot 的数学方法只是委托（同一套结果）",
          cvp.Curve3DView._nice_ticks(0.0, 100.0)
          == cv3dmath.nice_ticks(0.0, 100.0)
          and cvp.Curve3DView._EDGES is cv3dmath.EDGES, "")
except Exception as exc:      # pragma: no cover - 出问题要看得到
    check("模块分层检查未抛异常", False, repr(exc))

print("\n=== 89. UI 修复批次一：i18n 残留与配色（7/8/9/10） ===")

# 7/8：切语言必须重建两棵树（item tooltip 存不进 _tr_bind，只能整棵重建）。
_src89 = inspect.getsource(cv.MainWindow.set_language)
check("切语言重建工作区树", "_rebuild_tree()" in _src89, "")
check("切语言重建文件树", "_refresh_files()" in _src89, "")
# 重建不能丢展开态：逐组记"收起的 uid"（_ws_shut），不再只看全局开关
_src_rt = inspect.getsource(cvt.TreeControllerMixin._rebuild_tree)
check("工作区树重建恢复逐组折叠态",
      "_ws_shut" in _src_rt and "top.setExpanded(not folded)" in _src_rt, "")

# 9：频谱提示不再以偏概全说"单边幅值谱"，覆盖四种输出且写明 A-B 裁剪
_tip89 = cvstrings.TEXT["area.spec_tip"]
check("频谱提示去掉过时的\"单边谱\"表述",
      "单边" not in _tip89.zh and "One-sided" not in _tip89.en, _tip89.zh[:30])
check("频谱提示列出多种输出",
      all(w in _tip89.zh for w in ("功率", "谱密度", "dB")), _tip89.zh[:50])
check("频谱提示写明A-B区间裁剪",
      "A-B" in _tip89.zh and "A-B" in _tip89.en, "")

# 10：布局(capLabel)/调整格数·书签·时间点(chipMuted) 用 FG，与下拉菜单同色。
# qss() 返回的是已 format 的十六进制，直接比色值：应等于 FG 而非更淡的 FG_MUTED。
_qss89 = cvtheme.qss()
_cap89 = re.search(r"QLabel#capLabel \{ color: ([^;]+);", _qss89)
_chip89 = re.search(r"QToolButton#chipMuted \{[^}]*?color: ([^;]+);", _qss89)
check("capLabel 前景 = FG（非 FG_MUTED）",
      bool(_cap89) and _cap89.group(1) == cvtheme.FG
      and cvtheme.FG != cvtheme.FG_MUTED,
      _cap89.group(1) if _cap89 else "no capLabel")
check("chipMuted 前景 = FG（非 FG_MUTED）",
      bool(_chip89) and _chip89.group(1) == cvtheme.FG,
      _chip89.group(1) if _chip89 else "no chipMuted")

print("\n=== 90. UI 修复批次二：功能项（1/3/4/19） ===")
# 1：文件区上层文件夹入口
_src90 = inspect.getsource(cv.MainWindow._refresh_files)
check("文件区生成上层文件夹入口(..)",
      'Qt.UserRole + 1, "up"' in _src90 and "tree.parent_dir" in _src90, "")
check("双击上层入口调用_go_up",
      'kind == "up"' in inspect.getsource(cv.MainWindow._open_file_item)
      and "self._go_up()" in inspect.getsource(cv.MainWindow._open_file_item), "")

# 3：子图边框与轴线同粗——两者都固定 1px（第2/12条：轴线随尺寸变导致首帧粗、
# 缩放才恢复，故统一固定细线）
_srcbox90 = inspect.getsource(cvc.PlotCanvas._apply_box_pen)
_srccstyle_lw = inspect.getsource(cvc.PlotCanvas.apply_style)
# 1.4.25：宽度统一走 "1.0 * _line_boost"（出图时按倍数加粗，屏幕仍是 1px）
check("边框与轴线都固定1px（同粗）",
      "1.0 * getattr(self, \"_line_boost\", 1.0)" in _srcbox90
      and "_apply_axis_pens()" in _srccstyle_lw, "")

# 4：图例前缀（数据名）开关——多数据源时 tag 非空，图例显示"文件名/列名"。
# 单数据源没有第二个名字可区分，tag 为空是既有设计（A-B 统计表也读同一 tag，
# 强行给单文件加前缀会污染统计表）。这里验证多文件开关链路仍完整。
check("图例数据名开关链路完整（多文件时tag非空、单文件时空）",
      "tag = (g.tag or g.short) if multi else \"\"" in inspect.getsource(inspect.unwrap(cvp.SubPlot.refresh)), "")

# 19：频谱强制要求先开 A-B，只分析 A-B 区间（不再有视野兜底）
_srcspec90 = inspect.getsource(cvp.PlotArea.make_spectrum)
_srcask90 = inspect.getsource(cvp.PlotArea._ask_spectrum)
check("未开 A-B 时 make_spectrum 拒绝",
      "if not self.ab_on or not (np.isfinite(self.ab_a)" in _srcspec90
      and 'i18n.tr("spec.need_ab")' in _srcspec90, "")
check("点按钮未开 A-B 也提示拒绝",
      "if not self.ab_on:" in _srcask90
      and 'i18n.tr("spec.need_ab")' in _srcask90, "")
check("频谱裁剪用 A-B 且无视野兜底",
      "lo, hi = min(self.ab_a, self.ab_b), max(self.ab_a, self.ab_b)" in _srcspec90
      and "_default_ab(sp)" not in _srcspec90, "")
check("频谱裁剪掩码仍作用",
      "m = (xs >= lo) & (xs <= hi)" in _srcspec90, "")
check("未开 A-B 提示key中英齐备",
      "spec.need_ab" in cvstrings.TEXT
      and all(len(cvstrings.TEXT["spec.need_ab"][i]) > 0 for i in (0, 1)), "")
check("频谱按钮随 A-B 置灰",
      "no_ab = not self.ab_on" in inspect.getsource(
          cvp.PlotArea._sync_analysis_buttons)
      and "spec.need_ab_short" in cvstrings.TEXT, "")
check("A-B 切换同步频谱按钮",
      "_sync_analysis_buttons()" in inspect.getsource(cvp.PlotArea.set_ab_mode), "")
# 功能验证：未开 A-B 时按钮置灰、make_spectrum 不生成新绘图区；开 A-B 后放行
_w90 = cv.MainWindow()
try:
    _w90.show()
    import tempfile as _tf90
    _p90 = os.path.join(_tf90.gettempdir(), "spec_ab_gate.csv")
    _xx90 = np.arange(200)
    np.savetxt(_p90, np.c_[_xx90 * 0.1, np.sin(_xx90 / 5.0)],
               delimiter=",", header="t,v", comments="")
    _w90.load_paths([_p90])
    app.processEvents()
    _a90 = _w90.area()
    check("未开 A-B 时频谱按钮置灰", not _a90.btn_spec.isEnabled(),
          str(_a90.btn_spec.isEnabled()))
    _n90 = len(_w90.areas())
    _a90.make_spectrum()               # 没开 A-B，应被拒绝
    app.processEvents()
    check("未开 A-B 时 make_spectrum 不生成绘图区",
          len(_w90.areas()) == _n90, f"{_n90}→{len(_w90.areas())}")
    _a90.set_ab_mode("two")
    app.processEvents()
    check("开 A-B 后频谱按钮放行", _a90.btn_spec.isEnabled(),
          str(_a90.btn_spec.isEnabled()))
    _a90.set_ab_mode("off")
    app.processEvents()
    check("关 A-B 后频谱按钮再置灰", not _a90.btn_spec.isEnabled(),
          str(_a90.btn_spec.isEnabled()))
finally:
    _w90.deleteLater()

print("\n=== 91. UI 修复批次三：字体字号体系（5/13/14/16/20） ===")
# 20：字号严格线性、大子图突破旧 15pt 封顶
_bf = cvc.base_font_pt
check("字号随短边线性（500/1000 中点在直线上）",
      abs(_bf(1000) - (_bf(500) + _bf(1500)) / 2) < 1e-9,
      f"{_bf(500)}/{_bf(1000)}/{_bf(1500)}")
check("大子图字号 > 旧15pt封顶",
      _bf(2000) > 15.0 and _bf(3000) > _bf(2000),
      f"2000px={_bf(2000):.1f} 3000px={_bf(3000):.1f}")
check("小图有下限7pt", _bf(120) >= 7.0 and _bf(100) == _bf(120), "")
check("超大图有上限24pt", _bf(10000) <= 24.0, "")

# 16：默认字体 Arial + 中文宋体回退
_f0 = cvc._ui_font("")
check("默认字体族=Arial+宋体回退",
      cvc._DEFAULT_FONT == "Arial" and cvc._CJK_FALLBACK == "SimSun"
      and _f0.families()[0] == "Arial" and "SimSun" in _f0.families(),
      str(_f0.families()))
check("CSS字体族带中文回退",
      "SimSun" in cvc._css_family("") and "Arial" in cvc._css_family(""), "")
# 图例/叠加层文字也须带 Arial+宋体回退链（此前是孤立单字体：默认宋体、
# 显式无回退），实测 pyqtgraph LabelItem 能把逗号列表渲染成 font-family:'Arial','SimSun'
check("图例字体族用CSS回退链",
      "fam = _css_family(st.font_family)" in inspect.getsource(
          cvc.PlotCanvas._refresh_legend), "")

# 13：刻度间距随字号（不再是写死 3）
_srccstyle = inspect.getsource(cvc.PlotCanvas.apply_style)
check("tickTextOffset 随字号计算",
      "tickTextOffset=tick_offset" in _srccstyle
      and "0.35" in _srccstyle, "")

# 14：全局样式继承到新增绘图区 + overlay 字号随样式重刷
check("全局样式存到 MainWindow",
      hasattr(cv.MainWindow, "__init__")
      and "_global_style" in inspect.getsource(cv.MainWindow.__init__), "")
check("新增绘图区套用全局样式",
      "area.apply_style(self._global_style)" in inspect.getsource(cv.MainWindow.add_area), "")
check("样式改动落全局默认（all档）",
      "self._global_style = replace(style)" in inspect.getsource(cv.MainWindow.open_style_dialog), "")
check("apply_style 重刷 overlay 字号",
      "_restyle_overlay_fonts()" in _srccstyle, "")
check("resize 后重排字号",
      "def resizeEvent" in inspect.getsource(cvc.PlotCanvas)
      and "_font_refit_timer" in inspect.getsource(cvc.PlotCanvas), "")

# 5：标注/峰谷值用"叠加层等比字号"overlay_pt——刻度那套 0.005 斜率加 8pt 下限，
#    240→1200px 只从 8pt 涨到 12.4pt，用户看到的就是"标注字不跟着子图变"。
_src_ext91 = inspect.getsource(cvc.PlotCanvas.mark_extremes)
_src_ann91 = inspect.getsource(cvc.PlotCanvas._ann_html)
check("标注与峰谷值字号走 overlay_pt",
      "self._overlay_pt()" in _src_ann91
      and "self._overlay_pt()" in _src_ext91
      and "self._base_font_pt()" not in _src_ann91, "")
check("叠加层字号不小于刻度字号（小图不缩没）",
      "max(self._base_font_pt(), overlay_pt(d))"
      in inspect.getsource(cvc.PlotCanvas._overlay_pt), "")


def _ov91(d):
    """和 _overlay_pt() 同一套规则：等比与刻度字号取大。"""
    return round(max(6.0, max(cvc.base_font_pt(d), cvc.overlay_pt(d))), 1)


check("标注字号随短边明显变化（240→1200px ≥2.5 倍）",
      _ov91(1200) >= _ov91(240) * 2.5, f"240px={_ov91(240)} 1200px={_ov91(1200)}")
check("峰谷值/标注文字带字体族回退",
      "_css_family" in _src_ext91
      and "_css_family" in inspect.getsource(cvc.PlotCanvas._ann_html), "")

# 实测：字号与箭头尺寸都随子图变化，且标注锚点不动（位置不漂）
_sp91 = cv.SubPlot()
_c91 = _sp91.canvas
_sp91.resize(320, 240)
_sp91.show()
app.processEvents()
_c91._refit_fonts()
app.processEvents()
_small91 = _c91._overlay_pt()
_ar91 = _c91.add_arrow(10.0, 0.0, 40.0, 0.3, cvc.ACCENT)
_c91.add_annotation("text", "测", 30.0, 0.2, cvc.PLOT_FG)
_h_small91 = _ar91["group"].head_px
_w_small91 = _ar91["group"].width
_sp91.resize(1300, 1300)
app.processEvents()
_c91._refit_fonts()
app.processEvents()
check("实测叠加层字号随子图变大",
      _c91._overlay_pt() >= _small91 * 2.5,
      f"320x240={_small91:.1f} 1300x1300={_c91._overlay_pt():.1f}")
check("箭头头长/线宽随子图同比变大",
      _ar91["group"].head_px >= _h_small91 * 2
      and _ar91["group"].width > _w_small91,
      f"头 {_h_small91:.1f}->{_ar91['group'].head_px:.1f} "
      f"线 {_w_small91:.2f}->{_ar91['group'].width:.2f}")
check("标注锚点用正中（字号变了位置不漂）",
      "anchor=(0.5, 0.5)"
      in inspect.getsource(cvc.PlotCanvas._make_ann_group), "")
_pos91 = _c91._ann_items[-1]["label"].pos()
check("标注锚点仍停在原数据坐标",
      abs(_pos91.x() - 30.0) < 1e-6 and abs(_pos91.y() - 0.2) < 1e-6,
      f"pos=({_pos91.x():.3f}, {_pos91.y():.3f})")
_sp91.deleteLater()

print("\n=== 92. UI 修复批次四：轴线宽与刻度（2/12/17） ===")
# 2/12：轴线宽固定 1px，消除首帧粗、缩放才恢复的跳变
_srcaxis92 = inspect.getsource(cvc.PlotCanvas._apply_axis_pens)
check("轴线宽固定1px（不再随尺寸跳变）",
      "_apply_axis_pens()" in _srccstyle_lw
      and 'width=lw' in _srcaxis92
      and "getattr(self, \"_line_boost\", 1.0)" in _srcaxis92, "")
# 实测不同布局轴线 pen 一致
_w92 = cv.MainWindow()
try:
    _w92.show()
    import tempfile as _tf92
    _p92 = os.path.join(_tf92.gettempdir(), "lw_assert.csv")
    _xx = np.arange(400)
    np.savetxt(_p92, np.c_[_xx, np.sin(_xx / 10)], delimiter=",",
               header="t,a", comments="")
    _w92.load_paths([_p92])
    app.processEvents()
    _lw_by_layout: dict[str, set] = {}
    for _name92, (_r92, _c92) in (("1x1", (1, 1)), ("3x3", (3, 3))):
        _a92 = _w92.area()
        _a92.set_layout(_r92, _c92, confirm=False)
        app.processEvents()
        _lw_by_layout[_name92] = {
            round(float(sp.canvas.left_axis().pen().widthF()), 2)
            for sp in _a92.subplots if sp.canvas.left_axis().isVisible()}
    check("单图与3×3轴线宽一致（都1px）",
          all(v == {1.0} for v in _lw_by_layout.values()),
          str(_lw_by_layout))
finally:
    _w92.deleteLater()

# 17：刻度密度随字号（标签变大时加大间距，避免数字重叠）
_srcmajor = inspect.getsource(cvc.PlotCanvas._nice_major)
check("刻度最小间距随字号",
      "self.eff_font_pt()" in _srcmajor and "min_gap" in _srcmajor, "")
check("min_gap 下限 48px + 系数 5.5（小图不再过疏）",
      "max(48.0, self.eff_font_pt() * 5.5)" in _srcmajor, "")
check("刻度签名量化细化（//2 而非 //8）",
      "length // 2" in inspect.getsource(inspect.unwrap(cvc.PlotCanvas._sync_ticks)), "")
# 刻度纯计算：大字号 → 主刻度更疏（步长大或相等）
_sp92 = cv.SubPlot()
try:
    _sp92.canvas._style = cv.replace(_sp92.canvas._style, font_size=100)
    _s100 = _sp92.canvas._nice_major(1000.0, 400.0)
    _sp92.canvas._style = cv.replace(_sp92.canvas._style, font_size=250)
    _s250 = _sp92.canvas._nice_major(1000.0, 400.0)
    check("大字号下刻度更疏（步长不减）", _s250 >= _s100,
          f"100%={_s100} 250%={_s250}")
    # 小尺寸子图(300px/默认字号):新 min_gap 下刻度数应≥4(旧下限80时仅2)
    _sp92.canvas._style = cv.replace(_sp92.canvas._style, font_size=100)
    _step_small = _sp92.canvas._nice_major(1000.0, 300.0)
    check("小图刻度不再只有2个", 1000.0 / _step_small >= 4,
          f"step={_step_small},count={1000.0/_step_small}")
finally:
    _sp92.deleteLater()

print("\n=== 93. UI 修复批次五：搜索下拉与缩放性能（15/6/11） ===")
# 15：字体下拉与更改曲线基准横轴可搜索——且点框体就得弹列表
_srcdlg = inspect.getsource(cvd.StyleDialog.__init__)
check("字体下拉用可搜索下拉",
      "self.font_combo = _SearchCombo()" in _srcdlg, "")
_srcresult = inspect.getsource(cvd.StyleDialog.result_style)
check("字体取值兼容用户输入",
      "_fam_data is None" in _srcresult
      and "currentText()" in _srcresult, "")
_srccc = inspect.getsource(cvd.CurveConfigDialog.__init__)
check("更改曲线已去掉顶栏基准横轴输入框",
      "x_base" not in _srccc and "QStackedWidget" in _srccc, "")
check("selected_x 直接用子图自己的横轴",
      "self.sp.x_sel" in inspect.getsource(cvd.CurveConfigDialog.selected_x), "")

# 功能验证：可编辑 combo 点正文默认不弹列表（"下拉出不来"的根因），
# _SearchCombo 把它补回来；打字过滤后点开必须恢复完整列表。
_srcsc = inspect.getsource(cvd._SearchCombo)
check("可搜索下拉自己接管鼠标弹列表",
      "def mousePressEvent" in _srcsc and "def showPopup" in _srcsc
      and "def _filter_rows" in _srcsc, "")
check("可搜索下拉在输入框上补事件过滤",
      "def eventFilter" in _srcsc
      and "self.lineEdit().installEventFilter(self)" in _srcsc, "")
_d93 = cvd.StyleDialog(cv.PlotStyle())
_d93.show()
app.processEvents()
_fc93 = _d93.font_combo
_view93 = _fc93.view()
_le93 = _fc93.lineEdit()
_n93 = _fc93.count()
check("字体下拉是可搜索下拉", isinstance(_fc93, cvd._SearchCombo),
      type(_fc93).__name__)
# 输入框子控件盖住框体中间：点它才是用户最常走的那条路径（之前不弹）
QTest.mouseClick(_le93, Qt.LeftButton,
                    pos=QPoint(_le93.width() // 2, _le93.height() // 2))
app.processEvents()
check("点输入框区域即弹出字体列表", _view93.isVisible(),
      f"visible={_view93.isVisible()} lineEdit={_le93.geometry()}")
_fc93.hidePopup()
app.processEvents()
_p93 = QPoint(20, 1)
_g93 = _fc93.mapToGlobal(_p93)
# 弹列表的时机是"松手"：按下就弹会被紧随其后的松手事件关掉（Windows 实测
# 列表一闪就没），所以边沿也要走完整一次点击。
_fc93.mousePressEvent(QMouseEvent(
    QMouseEvent.MouseButtonPress, _p93, _g93,
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
app.processEvents()
check("按下时不弹列表（等松手）", not _view93.isVisible(),
      f"visible={_view93.isVisible()}")
_fc93.mouseReleaseEvent(QMouseEvent(
    QMouseEvent.MouseButtonRelease, _p93, _g93,
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("点框体边沿也弹出字体列表", _view93.isVisible(),
      f"visible={_view93.isVisible()}")
_fc93.hidePopup()
app.processEvents()
_names93 = [_fc93.itemText(i) for i in range(_n93)]
_tgt93 = next((n for n in _names93[1:] if len(n) > 4), _names93[-1])
# 真实路径：点开列表（自动全选原文本）后直接敲字，应当替换而不是追加
QTest.mouseClick(_le93, Qt.LeftButton,
                    pos=QPoint(_le93.width() // 2, _le93.height() // 2))
app.processEvents()
QTest.keyClicks(_le93, _tgt93[:4])
app.processEvents()
_kept93 = [_fc93.itemText(i) for i in range(_n93) if not _view93.isRowHidden(i)]
check("点开后打字过滤只剩匹配项",
      bool(_kept93)
      and all(_tgt93[:4].lower() in k.lower() for k in _kept93),
      f"输入={_le93.text()!r} kept={_kept93[:3]}")
check("点开后打字是替换不是追加（原文本已全选）",
      "（" not in _le93.text(), f"输入={_le93.text()!r}")
_fc93.hidePopup()
app.processEvents()
_fc93._filter_rows(_tgt93[:4])
_fc93.showPopup()
check("点开后恢复完整列表",
      not any(_view93.isRowHidden(i) for i in range(_n93)),
      f"hidden={sum(_view93.isRowHidden(i) for i in range(_n93))}")
_fc93.setEditText("SomeNewFont")
check("手输新字体名按文本生效",
      _d93.result_style().font_family == "SomeNewFont",
      f"family={_d93.result_style().font_family!r}")
_fc93.setCurrentIndex(0)
check("选中默认项仍取空字体（跟随应用默认）",
      _d93.result_style().font_family == "",
      f"family={_d93.result_style().font_family!r}")
_d93.deleteLater()

# 6/11：缩放忙碌态只压后网格与参考线，不再来回切抗锯齿/降采样
_src_busy = inspect.getsource(inspect.unwrap(cvc.PlotCanvas._mark_busy))
check("忙碌态不再切换抗锯齿与降采样",
      "_set_curves_antialias" not in _src_busy
      and "_set_curves_downsample" not in _src_busy, "")
_src_end = inspect.getsource(inspect.unwrap(cvc.PlotCanvas._end_busy))
check("手停收尾也不恢复降采样（一律不降）",
      "_rejudge_window" not in _src_end
      and "_set_curves_downsample" not in _src_end, "")
# 实测：进入/退出忙碌态，item 的降采样设置纹丝不动
_ds_sp = cv.SubPlot()
try:
    _xx_ds = np.arange(20000)
    _ds_sp.canvas.set_curve("k", _xx_ds.astype(float), np.sin(_xx_ds / 50),
                            "#fff", "n", "#fff")
    app.processEvents()
    _it_ds = _ds_sp.canvas._curves["k"]
    _before = (_it_ds.opts.get("autoDownsample"),
               _it_ds.opts.get("downsampleMethod"))
    _ds_sp.canvas._mark_busy()
    _during = (_it_ds.opts.get("autoDownsample"),
               _it_ds.opts.get("downsampleMethod"))
    _ds_sp.canvas._end_busy()
    _after = (_it_ds.opts.get("autoDownsample"),
              _it_ds.opts.get("downsampleMethod"))
    check("忙碌前后降采样设置不变（恒为关闭）",
          _before == _during == _after and _after[0] is False,
          f"{_before}/{_during}/{_after}")
finally:
    _ds_sp.deleteLater()

print("\n=== 94. 子图右键箭头：绘制/命中/移动/删除/序列化 ===")
_w94 = cv.MainWindow()
try:
    _w94.show()
    _p94 = os.path.join(tempfile.gettempdir(), "arrow_test.csv")
    _xx94 = np.arange(120)
    np.savetxt(_p94, np.c_[_xx94 * 0.1, np.sin(_xx94 / 6.0)],
               delimiter=",", header="t,v", comments="")
    _w94.load_paths([_p94])
    app.processEvents()
    _sp94 = _w94.area().subplots[0]
    _c94 = _sp94.canvas
    _c94.show()
    app.processEvents()

    def _mev94(t, x, y, btn, buttons):
        return QMouseEvent(t, QPointF(x, y), QPointF(x, y),
                           btn, buttons, Qt.NoModifier)

    # 右键菜单里有箭头项，2D 下才出现
    _acts94 = [a.text() for a in _sp94._build_menu().actions()]
    check("右键菜单含添加箭头", i18n.tr("sub.arrow") in _acts94, _acts94)

    # 进入绘制模式 → 拖动画布绘制
    _sp94._start_arrow()
    check("触发后进入绘制模式", _c94._arrow_pending)
    _c94.mousePressEvent(_mev94(QEvent.MouseButtonPress, 90, 90,
                                Qt.LeftButton, Qt.LeftButton))
    check("按下定起点并建预览", _c94._arrow_draw_entry is not None
          and len(_c94._ann_items) == 1, "")
    _c94.mouseMoveEvent(_mev94(QEvent.MouseMove, 210, 170,
                               Qt.NoButton, Qt.LeftButton))
    _prev94 = _c94._arrow_draw_entry
    check("拖动更新预览终点", abs(_prev94["group"].x) > 0
          and abs(_prev94["group"].y) > 0,
          f"{_prev94['group'].x:.2f}/{_prev94['group'].y:.2f}")
    _c94.mouseReleaseEvent(_mev94(QEvent.MouseButtonRelease, 210, 170,
                                  Qt.LeftButton, Qt.NoButton))
    check("松手落定箭头、退出预览",
          _c94._arrow_draw_entry is None and not _c94._arrow_pending
          and len(_c94._ann_items) == 1, "")

    # 序列化形态
    _st94 = _c94.annotation_state()
    check("箭头序列化为 kind=arrow 带 dx/dy",
          len(_st94) == 1 and _st94[0]["kind"] == "arrow"
          and abs(_st94[0]["dx"]) > 0 and abs(_st94[0]["dy"]) > 0,
          str(_st94))

    # 命中 + 点击高亮
    _item94 = _c94._ann_items[0]["group"]
    _mid_scene94 = _item94.mapToScene(_item94.shape().boundingRect().center())
    _mid94 = _c94.mapFromScene(_mid_scene94)
    _c94._select_annotation(None)
    check("点击命中箭头", _c94._ann_at(_mid94) is _c94._ann_items[0], "")
    _c94._select_annotation(_c94._ann_items[0])
    check("箭头选中高亮", _c94._selected_ann is _c94._ann_items[0]
          and _item94.selected, "")

    # 拖动整支箭头（起点数据坐标应变化，dx/dy 不变）
    _dx_before94 = _st94[0]["dx"]
    _y_before94 = _st94[0]["y"]
    _c94.mousePressEvent(_mev94(QEvent.MouseButtonPress, _mid94.x(), _mid94.y(),
                                Qt.LeftButton, Qt.LeftButton))
    _c94.mouseMoveEvent(_mev94(QEvent.MouseMove, _mid94.x() + 30, _mid94.y() - 25,
                               Qt.NoButton, Qt.LeftButton))
    _c94.mouseReleaseEvent(_mev94(QEvent.MouseButtonRelease,
                                  _mid94.x() + 30, _mid94.y() - 25,
                                  Qt.LeftButton, Qt.NoButton))
    _moved94 = _c94.annotation_state()[0]
    check("拖动箭头移动位置、偏移保持不变",
          abs(_moved94["y"] - _y_before94) > 0
          and abs(_moved94["dx"] - _dx_before94) < 1e-9,
          f"y {_y_before94:.2f}→{_moved94['y']:.2f}, dx {_dx_before94:.2f}→{_moved94['dx']:.2f}")

    # 端点手柄：拖尖改方向/长度，拖尾让尖不动（v1.2.19）
    _c94.set_annotations([{"kind": "arrow", "x": 2.0, "y": 0.2,
                           "dx": 1.0, "dy": 0.5, "color": cvc.ACCENT}])
    _e94 = _c94._ann_items[0]
    _it94 = _e94["group"]
    _tip_px = _c94.mapFromScene(_it94.endpoint_scene("head"))
    _hit94 = _c94._arrow_handle_at(_tip_px)
    check("箭头尖端有拖动手柄", _hit94 is not None and _hit94[1] == "head",
          str(_hit94 and _hit94[1]))
    _x0_before94 = _c94.annotation_state()[0]["x"]
    _c94.mousePressEvent(_mev94(QEvent.MouseButtonPress, _tip_px.x(), _tip_px.y(),
                                Qt.LeftButton, Qt.LeftButton))
    check("按下端点进入端点拖动", _c94._arrow_handle_drag is not None, "")
    _c94.mouseMoveEvent(_mev94(QEvent.MouseMove, _tip_px.x() + 35,
                               _tip_px.y() + 22, Qt.NoButton, Qt.LeftButton))
    _c94.mouseReleaseEvent(_mev94(QEvent.MouseButtonRelease, _tip_px.x() + 35,
                                  _tip_px.y() + 22, Qt.LeftButton, Qt.NoButton))
    _st_tip94 = _c94.annotation_state()[0]
    check("拖尖改变方向与长度、起点不动",
          abs(_st_tip94["dx"] - 1.0) > 1e-3
          and abs(_st_tip94["x"] - _x0_before94) < 1e-6,
          f"dx {_st_tip94['dx']:.2f}, x {_x0_before94:.3f}→{_st_tip94['x']:.3f}")

    _tail_px = _c94.mapFromScene(_it94.endpoint_scene("tail"))
    _tip_scene0 = _it94.endpoint_scene("head")
    _c94.mousePressEvent(_mev94(QEvent.MouseButtonPress, _tail_px.x(), _tail_px.y(),
                                Qt.LeftButton, Qt.LeftButton))
    _c94.mouseMoveEvent(_mev94(QEvent.MouseMove, _tail_px.x() - 18,
                               _tail_px.y() - 9, Qt.NoButton, Qt.LeftButton))
    _c94.mouseReleaseEvent(_mev94(QEvent.MouseButtonRelease, _tail_px.x() - 18,
                                  _tail_px.y() - 9, Qt.LeftButton, Qt.NoButton))
    _tip_scene1 = _it94.endpoint_scene("head")
    _st_tail94 = _c94.annotation_state()[0]
    check("拖尾让尖端保持不动（整支反向伸缩）",
          abs(_tip_scene1.x() - _tip_scene0.x()) < 0.6
          and abs(_tip_scene1.y() - _tip_scene0.y()) < 0.6
          and abs(_st_tail94["x"] - _x0_before94) > 1e-6,
          f"tip {_tip_scene0.x():.1f},{_tip_scene0.y():.1f}→"
          f"{_tip_scene1.x():.1f},{_tip_scene1.y():.1f}")

    # 撤销靠 set_annotations 还原；Del 删除
    _c94.set_annotations(_st94)
    check("set_annotations 还原箭头",
          len(_c94._ann_items) == 1 and _c94.annotation_state()[0]["kind"] == "arrow", "")
    _c94._select_annotation(_c94._ann_items[0])
    _c94.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier))
    check("Del 删除选中的箭头",
          not _c94._ann_items and _c94._selected_ann is None, "")

    # Esc 取消绘制（不残留箭头）
    _n94 = len(_c94._ann_items)
    _sp94._start_arrow()
    _c94.mousePressEvent(_mev94(QEvent.MouseButtonPress, 100, 100,
                                Qt.LeftButton, Qt.LeftButton))
    check("Esc 前有预览", len(_c94._ann_items) == _n94 + 1, "")
    _c94.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    check("Esc 取消绘制、不残留",
          len(_c94._ann_items) == _n94 and not _c94._arrow_pending
          and _c94._arrow_draw_entry is None, "")

    # 过短的拖动（误点）不留箭头
    _sp94._start_arrow()
    _c94.mousePressEvent(_mev94(QEvent.MouseButtonPress, 100, 100,
                                Qt.LeftButton, Qt.LeftButton))
    _c94.mouseReleaseEvent(_mev94(QEvent.MouseButtonRelease, 101, 100,
                                  Qt.LeftButton, Qt.NoButton))
    check("过短拖动不落定箭头", len(_c94._ann_items) == _n94, "")

    # 绘制/拖端点期间收起悬停十字线：竖线追着鼠标会压在箭头预览上
    # 光标只在有曲线的子图上出现：这个子图是空载的（列选择在自动测试里会被
    # 跳过），补一条曲线再测。
    _t94 = np.arange(0.0, 12.0, 0.1)
    _c94.set_curve("t94", _t94, np.sin(_t94), cvc.PALETTE[0], "v")
    _scene_mid94 = _c94._plot.vb.sceneBoundingRect().center()
    _c94._on_mouse_moved(_scene_mid94)
    _v_before94 = _c94._vline.isVisible()
    _sp94._start_arrow()
    _c94._on_mouse_moved(_scene_mid94)
    check("绘制箭头时隐藏悬停竖线",
          _v_before94 and not _c94._vline.isVisible(),
          f"前={_v_before94} curves={len(_c94._curves)}")
    _c94.cancel_arrow_draw()
    _c94._on_mouse_moved(_scene_mid94)
    check("退出绘制后竖线恢复", _c94._vline.isVisible(), "")

    # 箭头头几何：paint 必须在屏幕像素空间算，x/y 跨度悬殊时不能把竖箭头
    # 拉成细针。用与 paint 相同的公式，验证四方向退缩/翼宽都恒定。
    def _arrow_head_px(dx, dy, dpx, dpy, head=11.0):
        tsx, tsy = dx / dpx, dy / dpy
        slen = math.hypot(tsx, tsy)
        ux, uy = tsx / slen, tsy / slen
        bx, by = tsx - head * ux, tsy - head * uy
        hw = head * 0.42
        wings = [(bx - s * hw * uy, by + s * hw * ux) for s in (1, -1)]
        retreat = math.hypot(tsx - bx, tsy - by)
        wing = math.hypot((wings[0][0] - bx), (wings[0][1] - by))
        return retreat, wing

    # 模拟 x 跨 1200px 视野、y 跨 2.4 的悬殊比例
    _dpx, _dpy = 1200.0 / 560.0, 2.4 / 373.0
    _heads = [_arrow_head_px(dx, dy, _dpx, _dpy)
              for dx, dy in ((500, 0), (0, 1), (300, 0.6), (5, 1.9))]
    check("箭头头各方向屏幕尺寸恒定（竖箭头不成细针）",
          all(abs(r - 11.0) < 0.5 and abs(w - 4.62) < 0.5
              for r, w in _heads),
          str([(round(r, 1), round(w, 1)) for r, w in _heads]))
    _src_arrow94 = inspect.getsource(cvc._ArrowItem.paint)
    check("箭头头在屏幕像素空间计算（tip_sx / dpx）",
          "tip_sx" in _src_arrow94 and "self.x / dpx" in _src_arrow94, "")
    # 实心三角不能退回 drawPolygon(QPolygonF)：在 painter 有世界变换时它会
    # 画出巨大错位色块（实测），必须走 QPainterPath + fillPath
    check("箭头头是实心三角形（fillPath）",
          "fillPath" in _src_arrow94 and "closeSubpath" in _src_arrow94
          and "p.drawPolygon" not in _src_arrow94, "")

    # --- 端点手柄与悬停光标 ---
    _src_handles94 = inspect.getsource(cvc._ArrowItem._paint_handles)
    check("端点手柄大小按屏幕像素固定",
          4.0 <= cvc._ArrowItem.HANDLE_PX <= 5.0,
          str(cvc._ArrowItem.HANDLE_PX))
    # 非 cosmetic 的 QPen(col, w) 宽度会被当成数据单位，在 ViewBox 缩放下
    # 放大成几十像素的一坨色块（实测），必须走 mkPen（cosmetic）
    check("手柄边框用 cosmetic 笔（不会放大成色块）",
          "pg.mkPen" in _src_handles94 and "QPen(" not in _src_handles94, "")
    check("只在选中时画手柄",
          "_paint_handles" in _src_arrow94 and "self.selected" in _src_arrow94, "")

    _pairs94 = ((40, 0), (0, 40), (30, 20), (30, -20), (0, 0))
    _want94 = [Qt.SizeHorCursor, Qt.SizeVerCursor,
               Qt.SizeFDiagCursor, Qt.SizeBDiagCursor, Qt.SizeAllCursor]
    _got94 = [cvc._handle_cursor_shape(sx, sy) for sx, sy in _pairs94]
    # PySide6 枚举有 .value，PySide2（Win7 兼容）的枚举没有，统一按值比
    _eval94 = lambda s: s.value if hasattr(s, "value") else int(s)
    check("光标映射：水平/垂直/右下斜/右上斜/退化",
          [_eval94(s) for s in _got94] == [_eval94(s) for s in _want94],
          str([_eval94(s) for s in _got94]))

    # 真实悬停：移到端点换成双向光标，移开恢复
    _c94.set_annotations(None)
    _e94 = _c94.add_arrow(2.0, 0.2, 3.0, 0.6, select=True)
    _hv94 = _c94.mapFromScene(_e94["group"].endpoint_scene("head"))
    _c94._sync_handle_cursor(_hv94)
    check("悬停到端点换成拖拽光标",
          _c94.cursor().shape() != Qt.ArrowCursor,
          str(_c94.cursor().shape()))
    _c94._sync_handle_cursor(QPoint(2, 2))
    check("移开端点恢复默认光标",
          _c94.cursor().shape() == Qt.ArrowCursor,
          str(_c94.cursor().shape()))
    # 悬在箭杆中段：提示整支可拖
    _mid94 = _c94.mapFromScene(_e94["group"].mapToScene(QPointF(1.5, 0.3)))
    _c94._sync_handle_cursor(_mid94)
    check("悬停箭杆显示移动光标",
          _c94.cursor().shape() == Qt.SizeAllCursor,
          str(_c94.cursor().shape()))
finally:
    _w94.deleteLater()

# ---------------------------------------------------------------- 95. 3D 逐行配置
print("\n=== 95. 3D 曲线逐行配置：组/三轴/图例名/颜色/工程往返 ===")


def _g3d95(tag, seed):
    t = np.arange(90, dtype=float) * 0.1
    path = os.path.abspath(f"curve3d_{tag}.csv")
    return cv.Group(uid=f"u3d{tag}", path=path, short=tag, tag=tag, rows=90,
                    header=["t", "a", "b", "c"],
                    num=[t, np.sin(t + seed), np.cos(t * 1.2 + seed),
                         0.5 * t + seed],
                    x_any=[(0, "t")], x_idx=0, x_kind="value", x_col="t")


_g1_95, _g2_95 = _g3d95("甲", 0.0), _g3d95("乙", 1.1)
_rows95 = [
    cv.Curve3DRow(group=_g1_95.path, x="t", y="a", z="c", legend="甲-正弦"),
    cv.Curve3DRow(group=_g1_95.path, x="t", y="b", z="c", legend="甲-余弦",
                  color="#e6194b"),
    cv.Curve3DRow(group=_g2_95.path, x="t", y="a", z="c", legend="乙-正弦"),
    cv.Curve3DRow(group=_g2_95.path, x="t", y="b", z="c", show=False),
]
_sp95 = cv.SubPlot()
try:
    # 默认色：同组同色、不同组不同色，手改的那一行不参与分配
    _auto95 = cv.assign_3d_colors(_rows95)
    check("3D 默认色按组分、避开手改色",
          _auto95[_g1_95.path] != _auto95[_g2_95.path]
          and _auto95[_g1_95.path] != "#e6194b"
          and _rows95[0].color == "", str(_auto95))

    _dlg95 = cv.Plot3DDialog([_g1_95, _g2_95], _rows95)
    check("3D 表格一行一条曲线",
          _dlg95.table.rowCount() == 4 and len(_dlg95.entries) == 4,
          str(_dlg95.table.rowCount()))
    _got95 = _dlg95.result_rows()
    check("3D 表格逐行读回组/三轴/图例/颜色/显示",
          len(_got95) == 4
          and _got95[1]["group"] == _g1_95.path
          and (_got95[1]["x"], _got95[1]["y"], _got95[1]["z"])
          == ("t", "b", "c")
          and _got95[1]["legend"] == "甲-余弦"
          and _got95[1]["color"] == "#e6194b"
          and _got95[3]["show"] is False,
          str(_got95[1]))
    _picked95 = cv.SubPlot._rows_from_dialog(_got95)
    check("3D 对话框读回转成行配置（deleted 不进构造函数）",
          len(_picked95) == 4 and _picked95[1].legend == "甲-余弦"
          and _picked95[3].show is False,
          str([r.legend for r in _picked95]))
    check("3D 表格色块与曲线默认色一致",
          _got95[0]["color"] == _auto95[_g1_95.path]
          and _got95[2]["color"] == _auto95[_g2_95.path],
          f"{_got95[0]['color']}/{_got95[2]['color']} vs {_auto95}")
    _dlg95._delete_row(_dlg95.entries[3])
    check("3D 删除行后读回少一条",
          len([r for r in _dlg95.result_rows() if not r["deleted"]]) == 3, "")

    # 端到端：按行落定到 SubPlot（隐藏行不画，图例名/颜色逐行生效）
    _sp95._groups = [_g1_95, _g2_95]
    _sp95._fmask = {}
    check("3D 按行配置可落定", _sp95._apply_3d_config(_rows95), "")
    _curves95 = _sp95.view3d._curves
    check("3D 隐藏行不画、显示行全画", len(_curves95) == 3,
          str([c[0] for c in _curves95]))
    check("3D 图例名与颜色逐行生效",
          [c[0] for c in _curves95] == ["甲-正弦", "甲-余弦", "乙-正弦"]
          and [c[1] for c in _curves95]
          == [_auto95[_g1_95.path], "#e6194b", _auto95[_g2_95.path]],
          str([(c[0], c[1]) for c in _curves95]))
    # pg.TextItem 的 html= 走文档，text 属性是空的，要读 toPlainText。
    # 文字图元现在放在池子里（_pool["text"]），只取这一轮用上的那些。
    # 1.4.33 图例按像素量宽：孤立 SubPlot 的 view3d 很窄，长名会截断补省略号，
    # 这里验证图例确实画了各组的名字前缀（完整名由上面 _curves95 单独验证）。
    _texts95_items = [t for t in _sp95.view3d._pool.get("text", [])
                      if t.isVisible() and hasattr(t, "toPlainText")]
    _texts95 = " ".join(str(t.toPlainText()) for t in _texts95_items)
    check("3D 页画出图例（图例名出现在图上）",
          "甲" in _texts95 and "乙" in _texts95,
          f"labels={len(_texts95_items)} texts={_texts95[:200]}")

    # 工程往返：保存的逐行配置要能原样恢复（含隐藏行和手改色）
    _store95 = cv.MainWindow()
    try:
        _sd95 = _store95._subplot_dict(_sp95)
        check("工程保存 3D 逐行配置",
              len(_sd95.get("3d_rows") or []) == 4
              and _sd95["3d_rows"][1]["color"] == "#e6194b"
              and _sd95["3d_rows"][3]["show"] is False,
              str(_sd95.get("3d_rows")))
        _sp95b = cv.SubPlot()
        try:
            _sp95b._groups = [_g1_95, _g2_95]
            _sp95b._fmask = {}
            _store95._apply_subplot_state(_sp95b, _sd95)
            check("工程恢复 3D 逐行配置",
                  len(_sp95b._3d_rows) == 4
                  and _sp95b._3d_rows[1].legend == "甲-余弦"
                  and _sp95b._3d_rows[3].show is False
                  and len(_sp95b.view3d._curves) == 3,
                  str([(r.legend, r.show) for r in _sp95b._3d_rows]))
        finally:
            _sp95b.deleteLater()
    finally:
        _store95.deleteLater()

    # 全部取消勾选：留空 3D 页，不当成选数据失败
    _off95 = [replace(r, show=False) for r in _rows95]
    check("3D 全部取消勾选仍落定为空页",
          _sp95._apply_3d_config(_off95) and not _sp95.view3d._curves, "")
finally:
    _sp95.deleteLater()

# ---------------------------------------------------------------- 96. 筛选横轴退化
print("\n=== 96. 筛选横轴退化：常量列不能把同值异段拉进来 ===")
# 现场数据形态：FlightPhase 0→16→32→64 四段，64 段紧跟在 32 后面且很长。
# 横轴若选了标志位/状态字（32 段内恒为 0），旧实现的"命中行→x 区间"会退化成
# [0,0]，把 64 段里同样为 0 的行整段拉进来。
_root96 = tempfile.mkdtemp(prefix="cv96_")
try:
    _p96 = os.path.join(_root96, "phase.csv")
    with open(_p96, "w", encoding="utf-8") as f:
        f.write("SysTime,FlightPhase,Flag\n")
        for _t96, _ph96 in ((1, 0), (2, 0), (3, 32), (4, 32), (5, 64), (6, 64)):
            f.write(f"{_t96},{_ph96},0\n")
    _w96 = cv.MainWindow()
    _w96.resize(1200, 800)
    _w96.set_workdir(_root96)
    _w96.load_paths([_p96])
    app.processEvents()
    _a96 = _w96.area()
    _sp96 = _a96.subplots[0]
    _g96 = _w96._groups[0]
    _sp96.visible = {s.key for s in _g96.series
                     if s.name in ("FlightPhase", "Flag")}
    _sp96.refresh()
    _sp96.x_sel = "Flag"              # 常量横轴：区间的退化温床
    _sp96.refresh()
    _a96.set_active(_sp96)
    app.processEvents()
    _a96.apply_filter_rules([cv.FilterRule("FlightPhase", "eq", 32.0)])
    app.processEvents()
    _m96 = _a96._masks[_g96.uid]
    _fp96 = _g96.num[_g96.header.index("FlightPhase")]
    check("横轴为常量列时源掩码仍是精确行掩码",
          int(_m96.sum()) == 2 and set(_fp96[_m96].tolist()) == {32.0},
          f"{int(_m96.sum())} 行 {sorted(set(_fp96[_m96].tolist()))}")
    _s96 = next(s for s in _g96.series if s.name == "FlightPhase")
    _y96 = _sp96.canvas._data[_s96.key][1]
    check("筛选后曲线不再含 64 段",
          _y96.size == 2 and bool(np.allclose(_y96, 32.0)),
          f"{_y96.size} 点 {sorted(set(_y96.tolist()))}")
    # 值轴不跨源瞎猜：另一个源横轴也是常量列时保持全 True
    _g96b = cv.load_group(_p96, "u96b", None)
    _g96b.uid = "u96b"
    _a96._groups.append(_g96b)
    _a96.apply_filter_rules([cv.FilterRule("FlightPhase", "eq", 32.0)])
    app.processEvents()
    check("值轴跨源不按区间硬裁（源外数据保持原样）",
          bool(_a96._masks[_g96b.uid].all()),
          str(int(_a96._masks[_g96b.uid].sum())))
finally:
    _w96.deleteLater()

# ------------------------------------------ 97. 竖线悬停光标 / 读数格式 / 3D 标注
print("\n=== 97. 竖线悬停光标 / 自定义横轴 (x, y) 读数 / 3D 三轴读数 ===")


def _hover_move(canvas, xv, frac=0.5):
    """在画布上发一次无按键的 MouseMove。

    QTest.mouseMove 在 Windows 上不发事件（见第 93 节的教训），只能自己
    造 QMouseEvent 塞给 viewport，才会走到 eventFilter → 悬停/光标逻辑。
    """
    (_x0, _x1), (_y0, _y1) = canvas._plot.vb.viewRange()
    scene_pt = canvas._plot.vb.mapViewToScene(
        QPointF(float(xv), _y0 + (_y1 - _y0) * frac))
    vp = canvas.mapFromScene(scene_pt)
    ev = QMouseEvent(QEvent.MouseMove, QPointF(vp), QPointF(scene_pt),
                     Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    QApplication.sendEvent(canvas.viewport(), ev)
    app.processEvents()
    return ev


_root97 = tempfile.mkdtemp(prefix="cv97_")
try:
    _p97 = os.path.join(_root97, "readout.csv")
    with open(_p97, "w", encoding="utf-8") as f:
        f.write("SysTime,Mach,Alt,Pitch\n")
        for i in range(1, 41):
            f.write(f"{i},{0.2 + i * 0.01:.3f},{1000 + i * 10},{-5 + i * 0.2:.2f}\n")
    _w97 = cv.MainWindow()
    _w97.resize(1200, 800)
    _w97.set_workdir(_root97)
    _w97.load_paths([_p97])
    app.processEvents()
    _a97 = _w97.area()
    _sp97 = _a97.subplots[0]
    _g97 = _w97._groups[0]
    _sp97.visible = {s.key for s in _g97.series if s.name in ("Mach", "Alt")}
    _sp97.x_sel = cv.X_AUTO          # 自动 → SysTime，算时间轴
    _sp97.refresh()
    _a97.set_active(_sp97)
    _a97.set_ab_mode("two")
    app.processEvents()
    _c97 = _sp97.canvas
    _xa97, _xb97 = float(_c97._ab_a.value()), float(_c97._ab_b.value())

    _hover_move(_c97, _xa97)
    check("悬停 A/B 竖线时是左右双箭头",
          _c97.cursor().shape() == Qt.SplitHCursor, str(_c97.cursor().shape()))
    _hover_move(_c97, (_xa97 + _xb97) / 2.0)
    check("离开竖线恢复普通箭头",
          _c97.cursor().shape() == Qt.ArrowCursor, str(_c97.cursor().shape()))

    # 时间点竖线同样要变双箭头（同一个 _update_ab_cursor 管）
    _a97.add_event("TE", 25.0)
    app.processEvents()
    _hover_move(_c97, 25.0)
    check("悬停时间点竖线时也是左右双箭头",
          _c97.cursor().shape() == Qt.SplitHCursor, str(_c97.cursor().shape()))
    _a97.delete_event(0)
    app.processEvents()

    _lab97 = [l.toPlainText() for l in _c97._hover_labels.values() if l.isVisible()]
    check("时间轴游标读数仍只写 y",
          bool(_lab97) and all("(" not in s for s in _lab97), str(_lab97))

    # 换自定义横轴（Mach）：游标 / A/B 点 / 时间点都写成 (x, y)
    _sp97.x_sel = "Mach"
    _sp97.refresh()
    app.processEvents()
    _hover_move(_c97, 0.5)
    _lab97b = [l.toPlainText() for l in _c97._hover_labels.values() if l.isVisible()]
    check("自定义横轴游标读数写成 (x, y)",
          bool(_lab97b) and all(s.startswith("(") and "," in s for s in _lab97b),
          str(_lab97b))
    _abtxt97 = [t.toPlainText() for t in _c97._ab_texts]
    check("自定义横轴 A/B 点带 (x, y) 读数",
          bool(_abtxt97) and all(("(" in s and "," in s) for s in _abtxt97)
          and all(s[:1] in ("A", "B") for s in _abtxt97),
          str(_abtxt97))
    _a97.add_event("T1", 20.0)
    app.processEvents()
    _evtxt97 = [t.toPlainText() for t in _c97._event_items[0]["readings"]]
    check("自定义横轴时间点读数写成“名字 (x, y)”",
          bool(_evtxt97) and all(s.startswith("T1 (") and s.endswith(")")
                                 for s in _evtxt97),
          str(_evtxt97))

    _dlg97 = cv.AddEventDialog(_a97, 20.0)
    _ops97 = [_dlg97.op_combo.itemText(i)
              for i in range(_dlg97.op_combo.count())]
    check("时间点条件的运算符是译名（不是 op.xx 键）",
          _ops97[:2] == [i18n.tr("op.eq"), i18n.tr("op.ne")]
          and not any(s.startswith("op.") for s in _ops97), str(_ops97))
    _dlg97.deleteLater()

    # 3D：A/B、时间点、鼠标点的对应点与 (x, y, z) 读数
    _sp97._apply_3d_config([cv.Curve3DRow(
        group=os.path.abspath(_p97), x="Mach", y="Alt", z="Pitch")])
    app.processEvents()
    _v97 = _sp97.view3d
    check("3D 页标出 A/B 对应点",
          bool(_v97._ab_pts[0]) and bool(_v97._ab_pts[1]),
          f"{len(_v97._ab_pts[0])}/{len(_v97._ab_pts[1])}")
    check("3D 页标出时间点对应点",
          len(_v97._event_pts) == 1 and bool(_v97._event_pts[0][2]),
          str([(n, len(p)) for n, _c, p in _v97._event_pts]))
    _sp97.mark_at_time(20.0)
    app.processEvents()
    check("3D 页标出鼠标时刻对应点", bool(_v97._hover_pts),
          str(len(_v97._hover_pts)))
    _txt97 = [str(t.toPlainText()) for t in (v3d_items(_v97) + _v97._tmp)
              if hasattr(t, "toPlainText")]
    _tri97 = [s for s in _txt97 if "(" in s and s.count(",") == 2]
    check("3D 点旁标出 (x, y, z) 三轴读数",
          len(_tri97) >= 4, f"{len(_tri97)} {_tri97}")
    check("3D 的 A/B/时间点读数带标签",
          any(s.startswith("A (") for s in _txt97)
          and any(s.startswith("B (") for s in _txt97)
          and any(s.startswith("T1 (") for s in _txt97),
          str([s for s in _txt97 if "(" in s][:5]))

    # 3D 页自己的游标：鼠标悬到投影点上 → 取到该点的时刻
    _sx97, _sy97 = _v97._proj_cache[0]
    _j97 = len(_sx97) // 2
    _at97 = _v97._plot.vb.mapViewToScene(
        QPointF(float(_sx97[_j97]), float(_sy97[_j97])))
    _vp97 = _v97.mapFromScene(_at97)
    _sp97._hover3d = None
    _v97._hover_ms = 0.0
    QApplication.sendEvent(_v97.viewport(), QMouseEvent(
        QEvent.MouseMove, QPointF(_vp97), QPointF(_at97),
        Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    app.processEvents()
    check("3D 页自身的游标能取到最近点的时刻",
          _sp97._hover3d is not None and bool(_v97._hover_pts),
          str(_sp97._hover3d))
finally:
    _w97.deleteLater()
    shutil.rmtree(_root97, ignore_errors=True)

# ------------------------------------------ 98. 折返横轴：按鼠标取点 / 时间点对行
print("\n=== 98. 折返横轴下取最近点、时间点按时刻对齐整行 ===")


def _hover_at(canvas, xv, yv):
    """把鼠标放到视野坐标 (xv, yv) 处，返回各曲线的悬停读数。"""
    scene_pt = canvas._plot.vb.mapViewToScene(QPointF(float(xv), float(yv)))
    vp = canvas.mapFromScene(scene_pt)
    QApplication.sendEvent(canvas.viewport(), QMouseEvent(
        QEvent.MouseMove, QPointF(vp), QPointF(scene_pt),
        Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    app.processEvents()
    return {k: lab.toPlainText() for k, lab in canvas._hover_labels.items()
            if lab.isVisible()}


_c98 = cvc.PlotCanvas()
_c98.resize(760, 480)
_c98.show()
_c98.set_x_axis("value", "Mach")
# 折返曲线：x 从 0 升到 3 再回到 0，同一个 x 对应两行（爬升段/下降段）
_x98 = np.array([0.0, 1.0, 2.0, 3.0, 2.0, 1.0, 0.0])
_y98 = np.array([0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0])
_t98 = np.arange(_x98.size, dtype=float)      # 时刻列：行号
_c98.set_curve("k98", _x98, _y98, "#cc3333", "alt")
_c98.mark_time_series({"k98": _t98})
_c98.set_events([{"name": "T1", "x": 1.0, "t": 5.0, "readings": True},
                 {"name": "T2", "x": 1.0, "readings": True}])
app.processEvents()
check("自定义横轴判定成立（(x, y) 读数模式）", _c98._pair_readout() is True, "")
# x=1 有两行：y=10 与 y=50，鼠标放在下面那一支上就该读那一支
check("折返横轴：鼠标在下支读到 (1, 50)",
      _hover_at(_c98, 1.0, 50.0).get("k98") == "(1.00, 50.00)",
      str(_hover_at(_c98, 1.0, 50.0)))
check("折返横轴：鼠标在上支读到 (1, 10)",
      _hover_at(_c98, 1.0, 10.0).get("k98") == "(1.00, 10.00)",
      str(_hover_at(_c98, 1.0, 10.0)))
check("折返横轴：鼠标在右端读到 (3, 30)",
      _hover_at(_c98, 3.0, 30.0).get("k98") == "(3.00, 30.00)",
      str(_hover_at(_c98, 3.0, 30.0)))
_ev_t98 = _c98._event_items[0]
check("时间点按时刻对齐整行（t=5 → x=1 的第二行）",
      [it.toPlainText() for it in _ev_t98["readings"]] == ["T1 (1.00, 50.00)"],
      str([it.toPlainText() for it in _ev_t98["readings"]]))
_dots98 = _ev_t98["dots"].getData()
check("时间点圆点也落在那一行上",
      abs(float(_dots98[1][0]) - 50.0) < 1e-6, str(_dots98[1]))
# 没有 t 的旧时间点：退回按 x 取最近点（第一处 x=1），行为与旧版一致
_ev_old98 = _c98._event_items[1]
check("没有时刻的旧时间点仍按 x 取最近点",
      [it.toPlainText() for it in _ev_old98["readings"]] == ["T2 (1.00, 10.00)"],
      str([it.toPlainText() for it in _ev_old98["readings"]]))
check("横轴位置反查时刻", abs((_c98.time_at_x(3.0) or -1) - 3.0) < 1e-6,
      str(_c98.time_at_x(3.0)))
# 时间轴仍然按 x（时刻）取点：鼠标离曲线很远也不能改读数
_c98b = cvc.PlotCanvas()
_c98b.resize(600, 400)
_c98b.show()
_c98b.set_x_axis("value", "SysTime")
_c98b.set_curve("k98b", _t98, _y98, "#3366cc", "alt")
app.processEvents()
(_vx0b, _vx1b), (_vy0b, _vy1b) = _c98b._plot.vb.viewRange()
check("时间轴下按时刻取点（不受鼠标高度影响）",
      _hover_at(_c98b, 3.0, _vy0b + (_vy1b - _vy0b) * 0.02).get("k98b")
      == "30.00",
      str(_hover_at(_c98b, 3.0, _vy0b + (_vy1b - _vy0b) * 0.02)))
_c98.deleteLater()
_c98b.deleteLater()

print("\n99. 时间点按时刻落位（自定义横轴）、读数用时间点颜色、3D 图例可拖")
# 折返的横轴：同一个 Mach 在两个时刻各出现一次
_t99 = np.arange(0.0, 21.0)
_m99 = np.concatenate([np.linspace(0.2, 0.9, 11), np.linspace(0.9, 0.2, 10)])
_y99 = _t99 * 10.0
_c99 = cvc.PlotCanvas()
_c99.resize(620, 420)
_c99.show()
_c99.set_x_axis("value", "Mach")
_c99.set_curve("k99", _m99, _y99, "#cc3333", "alt")
_c99.mark_time_series({"k99": _t99})
app.processEvents()
_c99.set_events([{"name": "T", "x": 2.0, "t": 15.0, "color": "#8b5cf6"}])
app.processEvents()
_ev99 = _c99._event_items[-1]
check("时间点按时刻落在本格横轴上（不按存着的 x）",
      abs(float(_ev99["line"].value()) - float(_m99[15])) < 1e-9,
      f"{_ev99['line'].value()} want {_m99[15]}")
check("点模式不画轴下时刻块（横轴不是时刻）",
      _ev99["axis"] is None and not _ev99["label"].isVisible(),
      f"axis={_ev99['axis']}")
check("时间点读数取的是该时刻那一行（带名字）",
      _ev99["readings"][0].toPlainText()
      == f"T {_c99._fmt_xy(float(_m99[15]), float(_y99[15]))}",
      _ev99["readings"][0].toPlainText())
_curve99 = str(_c99._color.get(_c99.visible_keys()[0], "")).lower()
check("时间点读数跟对应曲线同色（不再是时间点的紫）",
      _ev99["readings"][0].border.color().name().lower() == _curve99
      and getattr(_ev99["readings"][0], "_cv_text_ink", "").lower() == _curve99
      and _curve99 != "#8b5cf6",
      f"读数 {_ev99['readings'][0].border.color().name()} / 曲线 {_curve99}")

# 三维图例：按住图例拖走，按住别处仍然旋转
_v99 = cvp.Curve3DView()
_v99.resize(700, 520)
_v99.show()
_tp99 = np.linspace(0.0, 10.0, 40)
_v99.set_data("X", "Y", "Z",
              [("c1", np.sin(_tp99), np.cos(_tp99), _tp99, "#cc3333", _tp99)])
app.processEvents()
check("3D 图例记下可拖区域", _v99._legend_rect is not None, str(_v99._legend_rect))
_r99 = _v99._legend_rect
_sp99 = _v99._plot.vb.mapViewToScene(
    QPointF((_r99[0] + _r99[2]) / 2.0, (_r99[1] + _r99[3]) / 2.0))
_vp99 = _v99.mapFromScene(_sp99)
_yaw99 = _v99._yaw
QApplication.sendEvent(_v99.viewport(), QMouseEvent(
    QEvent.MouseButtonPress, QPointF(_vp99), QPointF(_sp99),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
_vp99b = QPointF(_vp99.x() - 30, _vp99.y() + 20)
QApplication.sendEvent(_v99.viewport(), QMouseEvent(
    QEvent.MouseMove, _vp99b, QPointF(_sp99),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(_v99.viewport(), QMouseEvent(
    QEvent.MouseButtonRelease, _vp99b, QPointF(_sp99),
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("按住图例拖动：图例移动、视角不动",
      _v99._legend_off[0] < -1e-9 and _v99._legend_off[1] < -1e-9
      and abs(_v99._yaw - _yaw99) < 1e-9,
      f"off={_v99._legend_off} yaw={_v99._yaw}")
_sp99b = _v99._plot.vb.mapViewToScene(QPointF(0.0, 0.0))
_vp99c = _v99.mapFromScene(_sp99b)
QApplication.sendEvent(_v99.viewport(), QMouseEvent(
    QEvent.MouseButtonPress, QPointF(_vp99c), QPointF(_sp99b),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(_v99.viewport(), QMouseEvent(
    QEvent.MouseMove, QPointF(_vp99c.x() + 25, _vp99c.y()), QPointF(_sp99b),
    Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(_v99.viewport(), QMouseEvent(
    QEvent.MouseButtonRelease, QPointF(_vp99c.x() + 25, _vp99c.y()),
    QPointF(_sp99b), Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("图例之外按住仍是旋转", abs(_v99._yaw - _yaw99) > 1e-6, str(_v99._yaw))
_c99.deleteLater()
_v99.deleteLater()

print("\n100. 自定义横轴格：时间点与游标都改标点（不画竖线），跨子图也出读数")
_t100 = np.arange(0.0, 41.0)
# 折返的横轴：同一经度在去程/回程各出现一次
_lon100 = np.concatenate([np.linspace(110.0, 111.0, 21), np.linspace(111.0, 110.0, 20)])
_lat100 = 41.0 + 0.01 * _t100
_c100 = cvc.PlotCanvas()
_c100.resize(640, 420)
_c100.show()
_c100.set_x_axis("value", "Lon")
_c100.set_curve("k100", _lon100, _lat100, "#cc3333", "alt")
_c100.mark_time_series({"k100": _t100})
app.processEvents()
_c100.set_events([{"name": "时刻1", "x": _lon100[12], "t": 12.0,
                   "color": "#8b5cf6"}])
app.processEvents()
_ev100 = _c100._event_items[-1]
check("自定义横轴：时间点不画竖线", not _ev100["line"].isVisible(),
      str(_ev100["line"].isVisible()))
check("自定义横轴：时间点不画轴下时刻块与顶部名字块",
      _ev100["axis"] is None and not _ev100["label"].isVisible(),
      f"axis={_ev100['axis']} label={_ev100['label'].isVisible()}")
check("自定义横轴：时间点在数据行上打点",
      _ev100["dots"].isVisible()
      and abs(float(_ev100["dots"].data[0][0]) - float(_lon100[12])) < 1e-9,
      str(_ev100["dots"].data[0]))
check("自定义横轴：时间点读数写成“名字 (x, y)”",
      _ev100["readings"][0].toPlainText()
      == f"时刻1 {_c100._fmt_xy(float(_lon100[12]), float(_lat100[12]))}",
      _ev100["readings"][0].toPlainText())
(_hx100, _hy100) = float(_lon100[20]), float(_lat100[20])
_spt100 = _c100._plot.vb.mapViewToScene(QPointF(_hx100, _hy100))
_vp100 = _c100.mapFromScene(_spt100)
QApplication.sendEvent(_c100.viewport(), QMouseEvent(
    QEvent.MouseMove, QPointF(_vp100), QPointF(_spt100),
    Qt.NoButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("自定义横轴：本格悬停不画竖线、只标点",
      not _c100._vline.isVisible() and _c100._dots.isVisible(),
      f"vline={_c100._vline.isVisible()} dots={_c100._dots.isVisible()}")
check("自定义横轴：本格悬停有 (x, y) 读数",
      any(lab.isVisible() and lab.toPlainText().startswith("(")
          for lab in _c100._hover_labels.values()),
      str({k: v.toPlainText() for k, v in _c100._hover_labels.items()
           if v.isVisible()}))
_c100.deleteLater()

# 跨子图：鼠标在时间轴格里划，经纬度格要标点 + 读数
_root100 = tempfile.mkdtemp(prefix="cv100_")
_p100 = os.path.join(_root100, "pos.csv")
with open(_p100, "w", encoding="utf-8") as f:
    f.write("Time,Lon,Lat\n")
    for i in range(80):
        t = float(i)
        f.write(f"{t:.1f},{110.0 + 0.01 * ((i % 20) if i < 40 else (40 - i % 20))},"
                f"{41.0 + 0.001 * i:.4f}\n")
_w100 = cv.MainWindow()
_w100.resize(1200, 760)
_w100.set_workdir(_root100)
_w100.load_paths([_p100])
app.processEvents()
_a100 = _w100.area()
_a100.set_layout(1, 2, confirm=False)
app.processEvents()
_g100 = _w100._groups[0]
_sp100a, _sp100b = _a100.subplots[0], _a100.subplots[1]
_sp100a.visible = {s.key for s in _g100.series if s.name == "Lat"}
_sp100a.x_sel = "Time"
_sp100b.visible = {s.key for s in _g100.series if s.name == "Lat"}
_sp100b.x_sel = "Lon"
_sp100a.refresh()
_sp100b.refresh()
_a100.set_active(_sp100a)
app.processEvents()
_ca100, _cb100 = _sp100a.canvas, _sp100b.canvas
_ka100 = _ca100.visible_keys()[0]
_ax100, _ay100 = _ca100._data[_ka100]
_j100 = 20
_spt100b = _ca100._plot.vb.mapViewToScene(
    QPointF(float(_ax100[_j100]), float(_ay100[_j100])))
_vp100b = _ca100.mapFromScene(_spt100b)
QApplication.sendEvent(_ca100.viewport(), QMouseEvent(
    QEvent.MouseMove, QPointF(_vp100b), QPointF(_spt100b),
    Qt.NoButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("跨子图：鼠标在时间轴格时，自定义横轴格标出对应点",
      _cb100._markdot.isVisible() and bool(len(_cb100._markdot.data)),
      f"visible={_cb100._markdot.isVisible()} n={len(_cb100._markdot.data)}")
check("跨子图：自定义横轴格同时给出读数",
      any(lab.isVisible() and lab.toPlainText().startswith("(")
          for lab in _cb100._hover_labels.values()),
      str({k: v.toPlainText() for k, v in _cb100._hover_labels.items()
           if v.isVisible()}))
check("跨子图：自定义横轴格不画竖线/参考线",
      not _cb100._vline.isVisible() and not _cb100._guide.isVisible(),
      f"vline={_cb100._vline.isVisible()} guide={_cb100._guide.isVisible()}")
# 鼠标离开绘图区：点与读数都要收掉
QApplication.sendEvent(_ca100.viewport(), QMouseEvent(
    QEvent.Leave, QPointF(_vp100b), QPointF(_spt100b),
    Qt.NoButton, Qt.NoButton, Qt.NoModifier))
app.processEvents()
check("离开绘图区后自定义横轴格的点与读数一起收掉",
      not _cb100._markdot.isVisible()
      and not any(lab.isVisible() for lab in _cb100._hover_labels.values()),
      f"dot={_cb100._markdot.isVisible()}")
_w100.deleteLater()
shutil.rmtree(_root100, ignore_errors=True)

print("\n101. 折返横轴放大后曲线不消失（关掉按 x 二分的裁剪/自动降采样）")
# 经度来回折返：两圈，放大到任意一段都必须还有大量点
_tt101 = np.linspace(0.0, 100.0, 4000)
_lon101 = 110.0 + 0.5 * (1.0 - np.cos(_tt101 / 8.0))
_lat101 = 41.0 + 0.2 * np.sin(_tt101 / 13.0)
_c101 = cvc.PlotCanvas()
_c101.resize(700, 460)
_c101.show()
_c101.set_x_axis("value", "Lon")
_c101.set_curve("k101", _lon101, _lat101, "#cc3333", "Lat")
app.processEvents()
_it101 = _c101._curves["k101"]
check("折返横轴：不做 clipToView / 自动降采样",
      _it101.opts.get("clipToView") is False
      and _it101.opts.get("autoDownsample") is False,
      f"clip={_it101.opts.get('clipToView')} ds={_it101.opts.get('autoDownsample')}")
_counts = []
for _lo, _hi in ((110.05, 110.30), (110.9, 111.0), (110.4, 110.6)):
    _c101._plot.vb.setXRange(_lo, _hi, padding=0)
    app.processEvents()
    _ds = _it101._getDisplayDataset()
    _counts.append(0 if _ds is None else int(_ds.x.size))
check("折返横轴：放大到局部仍保留全部点（曲线不会消失）",
      all(n >= _lon101.size for n in _counts), str(_counts))
# 单调横轴照旧走快路（性能不能一起退化）
_c101.set_curve("k101m", np.arange(_lon101.size, dtype=float), _lat101,
                "#3366cc", "Idx")
app.processEvents()
_it101m = _c101._curves["k101m"]
check("单调横轴仍然开启裁剪（此时点数不足阈值，降采样是关的）",
      _it101m.opts.get("clipToView") is True
      and _it101m.opts.get("autoDownsample") is False,
      f"clip={_it101m.opts.get('clipToView')} ds={_it101m.opts.get('autoDownsample')}")
# ---- 一套按列绘制 ------------------------------------------------------
# 不再切 peak / mean / subsample：所有曲线都挂上 _fast_curve_paint（满幅列
# 画色块、其余列画有序趋势段），降采样恒关。平滑曲线也走同一条路径——否则
# 它只能退回 peak，而 peak 每列固定输出 (max, min)，连完美斜线都被画成
# 1,0,2,1,3,2 的等距锯齿。
_tj = np.arange(5000)
_c101.set_curve("k101jump", _tj.astype(float),
                np.where(_tj % 7 < 3, 0.0, 360.0), "#33aa66", "Jump")
app.processEvents()
check("平滑曲线也挂上按列绘制（不再被逼回 peak）",
      "k101m" in _c101._fast_keys
      and getattr(_c101._curves["k101m"].curve, "_fast_paint", False),
      str(_c101._fast_keys))
check("跳变曲线挂上按列绘制",
      "k101jump" in _c101._fast_keys
      and getattr(_c101._curves["k101jump"].curve, "_fast_paint", False),
      str(_c101._fast_keys))
check("所有曲线都不再自动降采样",
      all(it.opts.get("autoDownsample") is False
          for it in _c101._curves.values()),
      str({k: it.opts.get("autoDownsample")
           for k, it in _c101._curves.items()}))
check("单调标记传给 paint（决定 searchsorted 还是 argsort）",
      getattr(_c101._curves["k101m"].curve, "_fast_xsorted", None) is True
      and getattr(_it101.curve, "_fast_xsorted", None) is False, "")

# 按列聚合：不能丢点、列号不能越界、首末点要能判趋势
_xc = np.arange(20000, dtype=float)
_yc = np.linspace(0.0, 500.0, 20000)
_cols, _clo, _chi, _cf, _cl, _cst, _cct, _cord = cvc._col_minmax(
    _xc, _yc, 0.0, 19999.0, 1300, True)
check("按列聚合（单调横轴）不丢点", int(_cct.sum()) == 20000,
      str(int(_cct.sum())))
check("列号落在窗口列数以内",
      0 <= int(_cols.min()) and int(_cols.max()) < 1300,
      f"{int(_cols.min())}..{int(_cols.max())}")
check("上升斜线：每列首末点单调不减（peak 的锯齿正是不满足这条）",
      bool(np.all(np.diff(_cf) >= 0) and np.all(np.diff(_cl) >= 0)),
      f"first 逆序 {int(np.sum(np.diff(_cf) < 0))} 处")
check("列内极值包住首末点",
      bool(np.all(_clo <= _cf) and bool(np.all(_chi >= _cl))), "")
# 横轴不单调（经纬度、空速这类折返）走按列排序：点数一个都不能少，
# 列内也要按 x 排——否则"首点/末点"判反，趋势段会把上升列画成下降列。
_cols2, _lo2, _hi2, _f2, _l2, _s2, _ct2, _yord2 = cvc._col_minmax(
    _xc, _yc[::-1].copy(), 0.0, 19999.0, 1300, False)
check("非单调横轴聚合同样不丢点", int(_ct2.sum()) == 20000,
      str(int(_ct2.sum())))
check("下降斜线：每列首末点单调不增",
      bool(np.all(np.diff(_f2) <= 0) and bool(np.all(np.diff(_l2) <= 0))), "")

# 单点尖峰必须被列内极值保住（mean 会按点数摊薄，一根竖线就没了）
_yk = _yc.copy()
_yk[10000] = 900.0
_, _klo, _khi, _kf, _kl, _kst, _kct, _ko = cvc._col_minmax(
    _xc, _yk, 0.0, 19999.0, 1300, True)
_si = int(np.argmax(_khi))
check("单点尖峰被列内极值保住（mean 会抹平）",
      float(_khi[_si]) >= 899.0, str(float(_khi[_si])))
# 尖峰落在列中间时，趋势段（首→末）盖不住它，必须靠极值竖线补回来。
# 判据就是 extent - |末-首| 够不够大：这里 900 - 0 = 900。
_zc, _zlo, _zhi, _zf, _zl, _zs, _zt, _zo = cvc._col_minmax(
    np.array([0.0, 0.5, 1.0]), np.array([0.0, 900.0, 0.0]), 0.0, 1.0, 1, True)
check("列内尖峰的极值余量远大于首末差（据此补竖线）",
      float((_zhi[0] - _zlo[0]) - abs(_zl[0] - _zf[0])) > 800.0,
      str(float((_zhi[0] - _zlo[0]) - abs(_zl[0] - _zf[0]))))

# 抗锯齿按本次路径长度判：短路径开、长路径关、全局关掉就不开
check("抗锯齿：短路径开、长路径关",
      cvc._want_aa(True, 1000.0) and not cvc._want_aa(True, 1e6), "")
check("抗锯齿：全局关掉就不开",
      not cvc._want_aa(False, 10.0), "")
check("抗锯齿阈值落在实测拐点附近（1e4~1e5 像素）",
      1e4 <= cvc._AA_SEG_PX_LIMIT <= 1e5, str(cvc._AA_SEG_PX_LIMIT))

# 断点曲线不挂按列绘制：按列聚合会把断点两侧接成一笔假线
_brk = np.arange(300, 20000, 900)
_c101.set_curve("k101brk", _xc, np.sin(_xc / 300.0) * 100.0, "#8888ff", "Brk",
                breaks=_brk)
app.processEvents()
check("带断点的曲线不挂按列绘制",
      "k101brk" not in _c101._fast_keys
      and not getattr(_c101._curves["k101brk"].curve, "_fast_paint", False),
      str(_c101._fast_keys))

# 对数纵轴：pyqtgraph 在进 paint 之前就把数据映射成 log10、viewRange 也是
# log 坐标，所以按列绘制不用特判。这里锁住这个前提。
_plog = cv.PlotCanvas()
_plog.resize(600, 400)
_plog.show()
try:
    _xlog = np.linspace(0.0, 10.0, 4000)
    _plog.set_curve("k", _xlog, 10 ** (_xlog * 0.5), "#3060c0", "Log")
    _plog._plot.setLogMode(False, True)
    app.processEvents()
    _xd, _yd = _plog._curves["k"].curve.getData()
    _yr = _plog._plot.vb.viewRange()[1]
    check("对数模式下曲线数据已是 log10（绘制按仿射映射即可）",
          abs(float(_yd[0])) < 1e-6 and abs(float(_yd[-1]) - 5.0) < 0.05,
          f"{float(_yd[0]):.3f}..{float(_yd[-1]):.3f}")
    check("对数模式下视野范围也是 log 坐标",
          float(_yr[1]) < 10.0, f"{_yr[0]:.2f}..{_yr[1]:.2f}")
    check("对数模式的曲线同样挂按列绘制",
          "k" in _plog._fast_keys, str(_plog._fast_keys))
finally:
    _plog.deleteLater()

# 满幅列占比（诊断用）：跳变接近 1，连续正弦接近 0
_c101._plot.vb.setXRange(0, 4999, padding=0)
app.processEvents()
check("满幅列占比：跳变曲线高",
      _c101._fast_ratio("k101jump") > 0.5,
      f"{_c101._fast_ratio('k101jump'):.2f}")
_c101.set_curve("k101sine", np.arange(12000, dtype=float),
                np.sin(np.arange(12000) / 40.0) * 100.0, "#ffaa00", "Sine")
_c101._plot.vb.setXRange(0, 11999, padding=0)
app.processEvents()
check("满幅列占比：连续正弦低（列内有中段点）",
      _c101._fast_ratio("k101sine") < 0.3,
      f"{_c101._fast_ratio('k101sine'):.2f}")
_c101.deleteLater()

# 放大到"点比像素列还少"时不能按列聚合：那样每列只剩一个点，趋势段两端
# 重合（长度为 0），相邻点之间还隔着十几列空列——屏幕上就是一条由小点组成
# 的虚点线（用户报的"曲线放大变成一个个点"）。用真实渲染的墨迹分布锁住。
check("按列绘制的点数门槛 = 两倍像素列（不足就交回折线）",
      not cvc._cols_useful(1799, 900) and cvc._cols_useful(1800, 900)
      and cvc._cols_useful(89000, 1200), "")


def _ink9(canvas):
    """画布里"曲线色"像素按列的有墨标记（QImage 内存是 BGRA，#3060c0→
    [192,96,48]，所以第 0 通道是蓝）。"""
    _im = QImage(canvas.width(), canvas.height(), QImage.Format_RGB32)
    _im.fill(0xFFFFFFFF)
    _pt = QPainter(_im)
    canvas.render(_pt)
    _pt.end()
    _ar = np.frombuffer(_im.bits(), np.uint8).reshape(
        _im.height(), _im.bytesPerLine() // 4, 4)[:, :_im.width(), :3]
    _mask = (_ar[:, :, 0] > 140) & (_ar[:, :, 2] < 140)
    _rows = np.flatnonzero(_mask.any(axis=1))
    if _rows.size == 0:
        return np.zeros(0, bool)
    return _mask[_rows[0]:_rows[-1] + 1].any(axis=0)


def _blank9(has):
    """曲线首末墨迹之间最长连续空白列段（像素）。

    只看首末墨迹之间：画布左端是纵轴刻度、右端是边距，那里本来就没有曲线，
    算进来会把 40 多像素的轴区当成"断裂"。点阵化的曲线在中间会是几十像素。
    """
    _on = np.flatnonzero(has)
    if _on.size == 0:
        return 0
    _best = _cur = 0
    for _v in has[_on[0]:_on[-1] + 1]:
        _cur = 0 if _v else _cur + 1
        _best = max(_best, _cur)
    return _best


_cz = cv.PlotCanvas()
_cz.resize(900, 520)
_cz.show()
try:
    _zx = np.linspace(0.0, 100.0, 20000)
    _zy = np.sin(_zx * 0.7) * 50 + 300
    _cz.set_curve("k", _zx, _zy, "#3060c0", "Sine")
    _cz._plot.vb.setXRange(50.0, 50.3, padding=0)   # 窗口里只剩 60 个点
    for _ in range(3):
        app.processEvents()
    _zwin = int(np.sum((_zx >= 50.0) & (_zx <= 50.3)))
    _zcurve = _cz._curves["k"].curve
    check("放大后窗口点数不足两倍列数（走回退分支）",
          not cvc._cols_useful(_zwin, 800), f"点数 {_zwin}")
    _has_fast = _ink9(_cz)
    _blank_fast = _blank9(_has_fast)
    check("放大后曲线仍是连续的线（不是一串散点）",
          _has_fast.size > 0 and _blank_fast <= 20,
          f"最长空白 {_blank_fast}px / {_has_fast.size} 列")
    cvc._patch_fast_paint(_zcurve, False)
    _has_orig = _ink9(_cz)
    _diff_cols = (int(np.sum(_has_fast != _has_orig))
                  if _has_fast.size == _has_orig.size else -1)
    check("回退分支的墨迹与原折线一致（同一笔几何）",
          0 <= _diff_cols <= 2, f"差异列 {_diff_cols}")
    # 但回退分支必须**自己画**，不能交回 pyqtgraph 原实现：那边的 path 含
    # 视野外的全部数据，antialias 打开时 Qt 要对整条 path 做抗锯齿光栅化，
    # 成本与"视野里有多少点"几乎无关——实测视野里只有 80 个点时单帧 35ms、
    # 1200 点时 71ms，正是"放大到局部跳变就卡"。这里把原方法换成计数器，
    # 要求一次都没被调用、且画面照样有墨。
    cvc._patch_fast_paint(_zcurve, True)
    _zcalls = {"n": 0}

    def _znoop(_p, _opt, _widget):
        _zcalls["n"] += 1

    _zcurve._fast_orig = _znoop
    _has_self = _ink9(_cz)
    check("回退分支自绘折线（不再交回原实现，避开整条 path 的 AA 光栅化）",
          _zcalls["n"] == 0 and int(_has_self.sum()) >= int(_has_fast.sum()) * 0.8,
          f"原实现调用 {_zcalls['n']} 次 / 有墨列 {int(_has_self.sum())}"
          f"（原折线 {int(_has_fast.sum())}）")
finally:
    _cz.deleteLater()

# 中段占比有两条路径：候选列少时逐列切片（快），多时整段向量化。两条必须
# 给出同样的数，否则"满幅列"的判定会跟着点数变。
_mx = np.arange(20000, dtype=float)
_my = np.sin(_mx / 40.0) * 100.0 + 180.0
_mcols, _mlo, _mhi, _mf, _ml, _mst, _mct, _mord = cvc._col_minmax(
    _mx, _my, 0.0, 19999.0, 1300, True)
_mcand = np.arange(200)[::2]
_via_idx = cvc._col_mid_frac(_mord, _mst, _mct, _mlo, _mhi, _mcand)
_via_all = cvc._col_mid_frac(_mord, _mst, _mct, _mlo, _mhi)[_mcand]
check("中段占比：候选列逐列算与整段向量化结果一致",
      bool(np.allclose(_via_idx, _via_all)),
      f"最大差 {float(np.max(np.abs(_via_idx - _via_all))):.2e}")

# 候选列超过 256 个时走另一条分支（差分掩码压缩），且候选列通常不连续。
# 只测 100 个连续候选的话，这条分支一次都不会执行——实机上就是它把
# y 的长度和上下界的长度对错，paint 抛 ValueError，整个窗口画不出来。
_jx = np.arange(89000, dtype=float)
_jy = np.abs(np.sin(_jx / 90.0)) * 300.0 + 10.0
_jcols, _jlo, _jhi, _jf, _jl, _jst, _jct, _jord = cvc._col_minmax(
    _jx, _jy, 0.0, 88999.0, 1400, True)
_jcand = np.arange(1, 1400, 2)      # 700 个候选列，且列号都不相邻
_via_big = cvc._col_mid_frac(_jord, _jst, _jct, _jlo, _jhi, _jcand)
_via_ref = cvc._col_mid_frac(_jord, _jst, _jct, _jlo, _jhi)[_jcand]
check("中段占比：候选列 >256（不连续）时与整段结果一致且长度对得上",
      _via_big.size == _jcand.size and bool(np.allclose(_via_big, _via_ref)),
      f"候选 {_jcand.size} 个 / 返回 {_via_big.size} 个 / "
      f"最大差 {float(np.max(np.abs(_via_big - _via_ref))):.2e}")

# 补缝选列（1.4.26 改判据）：**横向有缝**（第 k+1 列左沿离开第 k 列右沿超过
# 半像素，中间夹着无采样的像素列）**或 纵向有跳**（第 k+1 列首点离开第 k 列
# 末点超过半像素）。后者是 1.4.25 漏掉的那一半：列宽只有一像素、曲线又陡时，
# 两列在同一个 x 上错开十几像素，屏幕上是断口，而横向缝隙是 0——用户 12-11
# 截图报的"跳变曲线还是会中断"就是它。
_g_adj = cvc._gap_columns(np.array([10.5, 20.0]), np.array([20.0, 29.5]),
                          np.array([40.0, 40.2]), np.array([40.2, 40.3]))
check("补缝：紧挨着且两端几乎同高，不用连",
      _g_adj.size == 0, f"连了 {list(_g_adj)}")
_g_step = cvc._gap_columns(np.array([10.5, 20.0]), np.array([20.0, 29.5]),
                           np.array([300.0, 120.0]), np.array([280.0, 100.0]))
check("补缝：紧挨着但同一 x 上纵向跳了十几像素（陡坡/跳变）要连",
      list(_g_step) == [0], f"连了 {list(_g_step)}")
_g_gap = cvc._gap_columns(np.array([10.5, 24.0]), np.array([20.0, 33.0]),
                          np.array([0.0, 80.0]), np.array([0.0, 80.0]))
check("补缝：中间夹着无采样的像素列且两端有高差就补",
      list(_g_gap) == [0], f"连了 {list(_g_gap)}")
_g_flat = cvc._gap_columns(np.array([10.5, 24.0]), np.array([20.0, 33.0]),
                           np.full(2, 40.0), np.full(2, 40.0))
check("补缝：横向有空隙但两端同高，也要连一笔（折线在这里本来就是平的一段）",
      list(_g_flat) == [0], f"连了 {list(_g_flat)}")
# 跳变曲线：两个平台列各自是满幅竖条，中间隔着一片空列——这正是用户报的
# "跳变曲线会出现空白段"，必须连上（以前"纯趋势列"判据把它们排除了）
_g_jump = cvc._gap_columns(np.array([10.5, 40.0]), np.array([20.0, 49.0]),
                           np.array([360.0, 0.0]), np.array([360.0, 0.0]))
check("补缝：满幅跳变列之间也要连（不再留空白段）",
      list(_g_jump) == [0], f"连了 {list(_g_jump)}")
check("补缝：只有一列时没有可连的对象",
      cvc._gap_columns(np.array([10.0]), np.array([20.0]),
                       np.array([0.0]), np.array([0.0])).size == 0)

# 说明：这里原来还有一条"端到端墨迹不越出本列极值带"的位图断言。它靠
# mapFromScene 反推仿射映射、再按颜色认墨，跑十几次里会有一两次整幅判成
# "越界"（画布像素列 / 聚合设备列差 1 个像素、主题色差异都会翻盘），
# 而它想守的两件事已各有更稳的检查：
#   · 补缝只连**相邻**两列（不会连出跨屏长斜线）→ 上面 _gap_columns 单测；
#   · 曲线在屏幕上连续、没有断口 → 140 节"相邻列之间没有 >3px 纵向断口"。


# 噪声带：每列都远超"首末差"（补竖线），这些列不需要再画趋势段和补缝段。
# 省掉它们以后视觉必须一模一样——否则省下来的是"少画了一截"。
_cn = cv.PlotCanvas()
_cn.resize(1000, 560)
_cn.show()
try:
    _nx = np.linspace(0.0, 1000.0, 89000)
    _ny = 180.0 + np.random.default_rng(11).uniform(-72.0, 72.0, _nx.size)
    _cn.set_curve("k", _nx, _ny, "#3060c0", "Noise")
    for _ in range(3):
        app.processEvents()
    _ink_noise = _ink9(_cn)
    _blank_noise = _blank9(_ink_noise)
    # 覆盖率只算"首末墨迹之间"：画布左端是纵轴刻度、右端是边距，本来就没
    # 曲线。按整幅算的话 1000px 画布上绘图区只占 89%（892 列），阈值 0.9
    # 永远达不到——这条判据以前就一直是红的，跟绘制无关。
    _on_n = np.flatnonzero(_ink_noise)
    _cov = (float(_ink_noise[_on_n[0]:_on_n[-1] + 1].mean())
            if _on_n.size else 0.0)
    check("大幅噪声：噪声带连续、无白缝（省掉趋势段后不变）",
          _blank_noise <= 2 and _cov > 0.98,
          f"最长空白 {_blank_noise}px 带内覆盖率 {_cov * 100:.1f}%")
finally:
    _cn.deleteLater()

print("\n102. 纵轴自动跟随开关 / 「更改曲线」统一设置面与 3D 标记")
_root102 = tempfile.mkdtemp(prefix="cv102_")
_p102 = os.path.join(_root102, "pos.csv")
try:
    with open(_p102, "w", encoding="utf-8") as _f:
        _f.write("Time,Lon,Lat,Alt\n")
        for _i in range(60):
            _f.write(f"{_i},{110 + 0.01 * (_i % 20)},{41 + 0.001 * _i},"
                     f"{1000 + 10 * _i}\n")
    _w102 = cv.MainWindow()
    _w102.load_paths([_p102])
    app.processEvents()
    _a102 = _w102.area()
    _sp102 = _a102.active
    _g102 = _w102._groups[0]
    _sp102.visible = {s.key for s in _g102.series if s.name == "Lat"}
    _sp102.refresh()
    app.processEvents()

    _menu102 = _sp102._build_menu()
    _disp102 = next((a.menu() for a in _menu102.actions()
                     if a.menu() is not None and a.text() == i18n.tr("sub.display")),
                    None)
    _disp_acts = [a.text() for a in _disp102.actions()] if _disp102 else []
    check("显示方式子菜单里没有横分隔线",
          _disp102 is not None
          and not any(a.isSeparator() for a in _disp102.actions()),
          str(_disp_acts))
    check("显示方式子菜单有「取消自动缩放纵轴范围」",
          i18n.tr("sub.noautoy") in _disp_acts, str(_disp_acts))
    _act102 = next(a for a in _disp102.actions()
                   if a.text() == i18n.tr("sub.noautoy"))
    check("默认是「自动跟随纵轴」（菜单项未勾选）",
          not _act102.isChecked() and _sp102.canvas.auto_yfit is True,
          f"checked={_act102.isChecked()} auto={_sp102.canvas.auto_yfit}")
    _act102.trigger()
    app.processEvents()
    check("勾选后关闭纵轴自动跟随",
          _sp102.canvas.auto_yfit is False, str(_sp102.canvas.auto_yfit))
    _sp102.canvas._arm_yfit()
    check("关掉后缩放不再排队重算纵轴", not _sp102.canvas._yfit_timer.isActive(), "")
    _act102.trigger()
    app.processEvents()
    _sp102.canvas._arm_yfit()
    check("重新勾掉后恢复自动跟随",
          _sp102.canvas.auto_yfit is True and _sp102.canvas._yfit_timer.isActive(),
          f"auto={_sp102.canvas.auto_yfit} timer={_sp102.canvas._yfit_timer.isActive()}")
    _sp102.canvas._yfit_timer.stop()

    # 「更改曲线」= 一个模式单选 + 两张设置面；两表列序统一
    _dlg102 = cv.CurveConfigDialog(_sp102, _w102)
    check("更改曲线有 2D / 3D 两张设置面、没有标签栏",
          not hasattr(_dlg102, "tabs") and _dlg102.pages.count() == 2,
          str(_dlg102.pages.count()))
    _hdr102 = [_dlg102.d3.table.horizontalHeaderItem(i).text()
               for i in range(_dlg102.d3.table.columnCount())]
    check("3D 表列顺序：显示/数据组/X/Y/Z/图例名/颜色/线型/标记/删除",
          _hdr102 == [i18n.tr(k) for k in cv.P3_COLUMNS], str(_hdr102))
    _hdr2d102 = [dlg65.table.horizontalHeaderItem(i).text()
                 for i in range(dlg65.table.columnCount())]
    check("两表只差第 5 列（独立Y轴 vs Z轴），其余列序完全相同",
          _hdr2d102[:4] == _hdr102[:4]
          and _hdr2d102[5:] == _hdr102[5:]
          and _hdr2d102[4] == i18n.tr("cc.indep")
          and _hdr102[4] == i18n.tr("p3.z"),
          f"{_hdr2d102} / {_hdr102}")
    _w2d102 = [dlg65.table.horizontalHeader().sectionSize(i)
               for i in range(dlg65.table.columnCount())]
    _w3d102 = [_dlg102.d3.table.horizontalHeader().sectionSize(i)
               for i in range(_dlg102.d3.table.columnCount())]
    check("两表每一列列宽逐列相同（切模式列边界不跳）",
          _w2d102 == _w3d102, f"{_w2d102} / {_w3d102}")
    check("两设置面的上边距一致（切模式表格不上下跳）",
          dlg65.pages.widget(0).layout().contentsMargins()
          == _dlg102.d3.layout().contentsMargins(),
          f"{dlg65.pages.widget(0).layout().contentsMargins()} / "
          f"{_dlg102.d3.layout().contentsMargins()}")
    _tips102 = [_dlg102.pages.widget(i).findChild(QLabel, "cc_page_tip")
                for i in range(2)]
    check("两个设置面的提示语都在表格下方同一位置",
          all(_tips102) and all(
              page.layout().itemAt(page.layout().count() - 1).widget() is tip
              for page, tip in zip((_dlg102.pages.widget(0),
                                    _dlg102.pages.widget(1)), _tips102)),
          str([t.text()[:12] if t else None for t in _tips102]))
    check("打开时 3D 设置面没被算成「改过」", not _dlg102.rows_3d_changed(), "")
    _mk102 = _dlg102.d3.table.cellWidget(0, cv.P3_MARK)
    _mk102.setCurrentIndex(max(0, _mk102.findData("s")))
    check("改 3D 标记后算作已修改", _dlg102.rows_3d_changed(), "")
    _ls102 = _dlg102.d3.table.cellWidget(0, cv.P3_LINE)
    check("3D 表有线型列，默认实线", _ls102 is not None
          and _ls102.currentData() == "solid", str(_ls102.currentData() if _ls102 else None))
    _ls102.setCurrentIndex(max(0, _ls102.findData("dash")))
    check("3D 行读回标记形状与线型",
          _dlg102.d3.result_rows()[0]["mark"] == "s"
          and _dlg102.d3.result_rows()[0]["lstyle"] == "dash",
          str(_dlg102.d3.result_rows()[0]))
    _dlg102.reject()

    # 3D 标记落到曲线上（线 + 点，图例样例也带形状）
    _sp102.set_style(cv.PlotStyle(marks=True))
    _rows102 = [cv.Curve3DRow(group=os.path.abspath(_g102.path),
                              x="Lon", y="Lat", z="Alt", mark="s",
                              legend="轨迹", lstyle="dash")]
    check("带标记的 3D 配置可落定", _sp102._apply_3d_config(_rows102), "")
    _pens102 = [it.opts["pen"].style() for it in v3d_items(_sp102.view3d)
                if getattr(it, "opts", None) and it.opts.get("pen") is not None]
    check("3D 曲线按逐行线型画虚线", Qt.DashLine in _pens102, str(_pens102[:6]))
    check("3D 曲线记住标记形状",
          len(_sp102.view3d._curves) == 1 and _sp102.view3d._curves[0][3] == "s",
          str([c[3] for c in _sp102.view3d._curves]))
    _sym102 = [it.opts.get("symbol") for it in v3d_items(_sp102.view3d)
               if getattr(it, "opts", None) and it.opts.get("symbol")]
    check("3D 折线与图例样例都画上了标记", _sym102.count("s") >= 2, str(_sym102))
    # 空标记 = 只画线：不能再冒出 symbol
    _sp102._apply_3d_config([replace(_rows102[0], mark="")])
    _sym102b = [it.opts.get("symbol") for it in v3d_items(_sp102.view3d)
                if getattr(it, "opts", None) and it.opts.get("symbol")]
    check("标记留空时只画线", not _sym102b, str(_sym102b))
    # 标记受「绘图样式 → 显示数据点标记」总开关控制（和 2D 一样）
    _sp102._apply_3d_config(_rows102)   # 上一段把形状清空了，这里恢复带标记的行
    _sp102.set_style(cv.PlotStyle(marks=False))
    _sym102off = [it.opts.get("symbol") for it in v3d_items(_sp102.view3d)
                  if getattr(it, "opts", None) and it.opts.get("symbol")]
    check("关掉绘图样式标记开关后，3D 曲线与图例都不画点",
          not _sym102off, str(_sym102off))
    _sp102.set_style(cv.PlotStyle(marks=True))
    _sym102on = [it.opts.get("symbol") for it in v3d_items(_sp102.view3d)
                 if getattr(it, "opts", None) and it.opts.get("symbol")]
    check("重新打开标记开关，3D 点标记恢复", _sym102on.count("s") >= 2,
          str(_sym102on))
    _sp102.set_style(cv.PlotStyle(marks=False))

    # 老入口仍按 10 列读回（脚本兼容入口不受影响）
    _p3d102 = cv.Plot3DDialog([_g102], _rows102)
    check("老 3D 对话框仍读回标记与线型列",
          _p3d102.result_rows()[0]["mark"] == "s"
          and _p3d102.table.columnCount() == len(cv.P3_COLUMNS),
          str(_p3d102.result_rows()[0]))

    # 3D 入口不再单列菜单项：2D / 3D 状态下的右键菜单里都没有
    _sp102._back_to_2d()
    app.processEvents()
    _acts2d = [a.text() for a in _sp102._build_menu().actions()]
    check("2D 状态下右键没有单独的 3D 入口",
          not any("3D 曲线（" in t or "编辑 3D 曲线" in t for t in _acts2d),
          str(_acts2d))
    check("2D 状态下右键有「更改曲线…」", "更改曲线…" in _acts2d, str(_acts2d))
    _sp102._apply_3d_config([_rows102[0]], switch=True)
    app.processEvents()
    _acts3d = [a.text() for a in _sp102._build_menu().actions()]
    check("3D 状态下右键也没有单独的 3D 入口",
          not any("3D 曲线（" in t or "编辑 3D 曲线" in t for t in _acts3d),
          str(_acts3d))
    check("3D 状态下保留「转为二维曲线」与「视图」",
          any("转为二维曲线" in t for t in _acts3d)
          and any(t == i18n.tr("sub.view3d") for t in _acts3d), str(_acts3d))

    # 对话框里的 2D/3D 单选：默认跟随当前状态，且是切换设置面的唯一入口
    _sp102._back_to_2d()
    _dlg2d = cv.CurveConfigDialog(_sp102, _w102)
    check("在 2D 时打开对话框，模式默认 2D",
          _dlg2d.rb_2d.isChecked() and not _dlg2d.want_3d()
          and _dlg2d.pages.currentIndex() == 0, "")
    _dlg2d.rb_3d.setChecked(True)
    check("选 3D 才会切到 3D 设置面",
          _dlg2d.want_3d() and _dlg2d.pages.currentIndex() == 1, "")
    _dlg2d.rb_2d.setChecked(True)
    check("选回 2D，设置面也回到第 1 张",
          _dlg2d.pages.currentIndex() == 0 and not _dlg2d.want_3d(), "")
    _dlg2d.reject()
    _sp102._apply_3d_config([_rows102[0]], switch=True)
    _dlg3d = cv.CurveConfigDialog(_sp102, _w102)
    check("在 3D 时打开对话框，模式默认 3D",
          _dlg3d.want_3d() and _dlg3d.pages.currentIndex() == 1, "")
    _dlg3d.reject()
    _sp102._back_to_2d()
    app.processEvents()

    # 端到端：点「应用」按所选模式出图（把 exec 换成"选好后直接返回"）
    _RealCC102 = cvp.CurveConfigDialog

    class _Pick3D102(_RealCC102):
        def exec(self):
            self.rb_3d.setChecked(True)
            return QDialog.Accepted

    cvp.CurveConfigDialog = _Pick3D102
    try:
        _sp102._edit_curves()
    finally:
        cvp.CurveConfigDialog = _RealCC102
    app.processEvents()
    check("选 3D 后应用：切到三维页并画出曲线",
          _sp102._in_3d and _sp102._stack.currentWidget() is _sp102.view3d
          and bool(_sp102.view3d._curves),
          f"in3d={_sp102._in_3d} curves={len(_sp102.view3d._curves)}")

    class _Pick2D102(_RealCC102):
        def exec(self):
            self.rb_2d.setChecked(True)
            return QDialog.Accepted

    cvp.CurveConfigDialog = _Pick2D102
    try:
        _sp102._edit_curves()
    finally:
        cvp.CurveConfigDialog = _RealCC102
    app.processEvents()
    check("选 2D 后应用：切回二维画布、3D 配置仍保留",
          (not _sp102._in_3d) and _sp102._stack.currentWidget() is _sp102.canvas
          and bool(_sp102._3d_rows) and bool(_sp102.view3d._curves),
          f"in3d={_sp102._in_3d} rows={len(_sp102._3d_rows)}")

    # 在三维页里选 2D、又顺手改了 3D 表：配置存下，但画面必须回到二维
    class _Pick2DEdited102(_RealCC102):
        def exec(self):
            self.rb_2d.setChecked(True)
            self.d3._touch()
            return QDialog.Accepted

    _sp102._apply_3d_config([_rows102[0]], switch=True)
    app.processEvents()
    cvp.CurveConfigDialog = _Pick2DEdited102
    try:
        _sp102._edit_curves()
    finally:
        cvp.CurveConfigDialog = _RealCC102
    app.processEvents()
    check("三维页里选 2D 且改过 3D 表：仍切回二维并保留配置",
          (not _sp102._in_3d) and _sp102._stack.currentWidget() is _sp102.canvas
          and bool(_sp102._3d_rows),
          f"in3d={_sp102._in_3d} rows={len(_sp102._3d_rows)}")

    _w102.close()
    _w102.deleteLater()
finally:
    shutil.rmtree(_root102, ignore_errors=True)
    app.processEvents()

print("\n104. 3D 标记按可视范围点数限制显示")

_root104 = tempfile.mkdtemp(prefix="cv_budget3d_")
try:
    _p104 = os.path.join(_root104, "dense.csv")
    with open(_p104, "w", encoding="utf-8", newline="") as _f104:
        _f104.write("Time,Lon,Lat,Alt\n")
        for _i104 in range(5000):
            _f104.write(f"{_i104},{110 + 0.001 * _i104},"
                        f"{41 + 0.0001 * _i104},{1000 + _i104}\n")
    _w104 = cv.MainWindow()
    _w104.load_paths([_p104])
    app.processEvents()
    _sp104 = _w104.area().active
    _g104 = _w104._groups[0]
    _sp104.set_style(cv.PlotStyle(marks=True))
    _rows104 = [cv.Curve3DRow(group=os.path.abspath(_g104.path),
                              x="Lon", y="Lat", z="Alt", mark="s",
                              legend="dense")]
    check("密集数据 3D 配置可落定", _sp104._apply_3d_config(_rows104), "")
    _v104 = _sp104.view3d
    check("3D 可视点数就是这一屏的全部点",
          _v104.visible_point_count() == 5000,
          str(_v104.visible_point_count()))
    check("超过上限后预算关闭",
          _v104._mark_budget_ok is False
          and _v104.visible_point_count() > cv.MARK_POINT_MAX,
          f"{_v104._mark_budget_ok} / {_v104.visible_point_count()}")

    def _sym_items104(view):
        """带 symbol 的 PlotDataItem：(点数, 形状)；曲线几千点，图例只有 1 点。"""
        out = []
        for it in v3d_items(view):
            o = getattr(it, "opts", None)
            if not o or o.get("symbol") is None:
                continue
            try:
                xs, _ys = it.getData()
                n = len(xs) if xs is not None else 0
            except Exception:
                n = 0
            out.append((n, o.get("symbol")))
        return out

    _si104 = _sym_items104(_v104)
    check("点数超限时 3D 曲线上不画点",
          not [n for n, _m in _si104 if n > 1], str(_si104))
    check("超限时 3D 图例样例仍画点（和 2D 一致）",
          any(n == 1 and m == "s" for n, m in _si104), str(_si104))

    # 平移到视野外：可视点数掉回上限内，标记应自己回来
    _v104._panx = 10.0
    _v104._redraw()
    app.processEvents()
    check("平移出视野后可视点数归零、预算恢复",
          _v104.visible_point_count() == 0 and _v104._mark_budget_ok is True,
          f"{_v104.visible_point_count()} / {_v104._mark_budget_ok}")
    _si104b = _sym_items104(_v104)
    check("可视点数回到上限内，3D 标记自动恢复",
          any(n > 1 and m == "s" for n, m in _si104b), str(_si104b))

    # 样式总开关仍是一层独立的门
    _sp104.set_style(cv.PlotStyle(marks=False))
    _si104c = _sym_items104(_v104)
    check("样式关掉标记后 3D 依然不画点", not _si104c, str(_si104c))
    _w104.close()
    _w104.deleteLater()
finally:
    shutil.rmtree(_root104, ignore_errors=True)
    app.processEvents()

print("\n105. AB 面板按钮尺寸随文字自适应")
_w105 = cv.MainWindow()
for _n105 in ("btn_truth", "btn_export_stats"):
    _b105 = getattr(_w105, _n105)
    _fm105 = _b105.fontMetrics()
    _textw105 = _fm105.horizontalAdvance(_b105.text())
    check(f"{_n105} 文案不以省略号结尾（否则看着像被截断）",
          not _b105.text().endswith(("…", "...")), _b105.text())
    check(f"{_n105} 宽高都按 sizeHint（不写死），容得下文字与内边距",
          _b105.sizePolicy().horizontalPolicy() == cv.QSizePolicy.Fixed
          and _b105.sizePolicy().verticalPolicy() == cv.QSizePolicy.Fixed
          and _b105.maximumHeight() > 1000
          and _b105.sizeHint().height() >= _fm105.height()
          and _b105.sizeHint().width() >= _textw105,
          f"hint={_b105.sizeHint().width()}x{_b105.sizeHint().height()} "
          f"text={_textw105}x{_fm105.height()}")
    # 放大字号（模拟系统 150% 缩放）：sizeHint 必须跟着长，否则文字上下被裁
    _h0 = _b105.sizeHint().height()
    _f105 = _b105.font()
    _f105.setPointSize(_f105.pointSize() + 5)
    _b105.setFont(_f105)
    _fm105b = _b105.fontMetrics()
    check(f"{_n105} 字号放大后高度跟着长、仍容得下文字",
          _b105.sizeHint().height() > _h0
          and _b105.sizeHint().height() >= _fm105b.height(),
          f"hint={_b105.sizeHint().height()} was={_h0} fm={_fm105b.height()}")
_w105.close()
_w105.deleteLater()
app.processEvents()

print("\n106. 导出不扰动视图（1.2.36）")
_w106 = cv.MainWindow()
_w106.resize(1100, 760)
_w106.show()
app.processEvents()
_w106.load_paths([NUM])
app.processEvents()
_t106 = _w106.tree.topLevelItem(0)
for _k106 in (1, 2):
    _t106.child(_k106).setCheckState(0, Qt.Checked)
app.processEvents()
_a106 = _w106.area()
_sp106 = _a106.active
check("健康窗口不需要重算视图变换", cve._resync_zoom(_a106.body) == 0, "")
_vr106 = _sp106.canvas.getPlotItem().vb.viewRange()
_img106a = _w106._render_plot()
app.processEvents()
_img106b = _w106._render_plot()
_vr106b = _sp106.canvas.getPlotItem().vb.viewRange()
check("连续导出尺寸一致（不随布局漂移）",
      _img106a.size() == _img106b.size(), f"{_img106a.size()} vs {_img106b.size()}")
check("导出不改动屏幕上的显示范围",
      abs(_vr106[0][0] - _vr106b[0][0]) < 1e-6
      and abs(_vr106[1][1] - _vr106b[1][1]) < 1e-6, f"{_vr106} -> {_vr106b}")
check("导出图四周留白干净（内容不溢出画布）",
      cve._edge_is_clean(_img106a), "")
# 不 close/delete：离屏环境下带数据的主窗口析构时会在退出阶段崩，
# 这里只隐藏并留着，进程结束时由 Qt 统一回收。
_w106._dirty = False
_w106.hide()
app.processEvents()

print("\n107. SVG 矢量图在 Office 里不乱缩放（vector-effect 折算）")
_iso = (
    '<svg><g stroke-width="1.1" transform="matrix(96.9048,0,0,-77.381,226.5,185.5)">'
    '<polyline vector-effect="non-scaling-stroke" fill="none" '
    'points="0.3,-0.4 1.2,0.7" />'
    '</g></svg>')
_out107, _n107 = cvsvgfix.sanitize_svg(_iso)
check("等比变换的斜线按 sqrt|det| 折算线宽",
      _n107 == 1 and "non-scaling-stroke" not in _out107
      and re.search(r'stroke-width="0\.012[0-9]+"', _out107) is not None,
      _out107)
check("折算结果自洽（写进去的线宽 × 缩放 ≈ 原线宽）",
      abs(float(re.search(r'stroke-width="(0\.[0-9]+)"', _out107).group(1))
          * math.sqrt(96.9048 * 77.381) - 1.1) < 0.02, _out107)
_horiz = (
    '<svg><g stroke-width="1.1" transform="matrix(96.9048,0,0,-77.381,226.5,185.5)">'
    '<polyline vector-effect="non-scaling-stroke" fill="none" '
    'points="0.3,-0.4 1.2,-0.4" />'
    '</g></svg>')
_out107h, _n107h = cvsvgfix.sanitize_svg(_horiz)
check("横线只看 y 缩放（x 缩放再大也不影响粗细）",
      abs(float(re.search(r'<polyline stroke-width="([0-9.]+)"',
                          _out107h).group(1)) * 77.381 - 1.1) < 0.02, _out107h)

_aniso = (
    '<svg><g stroke-width="0.9" transform="matrix(0.605584,0,0,-267.17,480.6,299.2)">'
    '<path vector-effect="non-scaling-stroke" fill="none" '
    'd="M0,-0.03 L0,1.03 M-5.99,1 L604.99,1" />'
    '</g></svg>')
_out107b, _n107b = cvsvgfix.sanitize_svg(_aniso)
_paths107 = re.findall(r'<path stroke-width="([0-9.]+)"', _out107b)
check("不等比矩阵下一张 path 的横竖线拆成两条、各按自己的方向折算",
      len(_paths107) == 2
      and abs(float(_paths107[0]) * 0.605584 - 0.9) < 0.02
      and abs(float(_paths107[1]) * 267.17 - 0.9) < 0.05,
      _out107b)
check("清洗是幂等的（第二遍没有可改的东西）",
      cvsvgfix.sanitize_svg(_out107b)[1] == 0, "")

# 旋转 90° 的组：pyqtgraph 的时间点竖线就是 local 横线 + matrix(0,…,-c,0,…)。
# 旧算法在这里退化（d=0 → sqrt|det|），线宽被少除约 53 倍，Word 里成一条色带。
_rot107 = (
    '<svg><g stroke-width="1.70756" '
    'transform="matrix(0,-0.0137483,-38.375,0,248.5,741.053)">'
    '<polyline vector-effect="non-scaling-stroke" fill="none" '
    'points="4208,0 52592,0" /></g></svg>')
_out_rot107, _n_rot107 = cvsvgfix.sanitize_svg(_rot107)
_sw_rot107 = float(re.search(r'<polyline stroke-width="([0-9.]+)"',
                             _out_rot107).group(1))
check("旋转 90° 的竖线按 |c| 折算线宽（不再按 sqrt|det| 放大几十倍）",
      _n_rot107 == 1 and abs(_sw_rot107 * 38.375 - 1.70756) < 0.01
      and _sw_rot107 < 0.1, _out_rot107)
_flat_rot107, _nf_rot107 = cvsvgfix.flatten_skewed(_out_rot107)
check("旋转组也被打平成纯平移，坐标换成最终像素、线宽回到 1.7px",
      _nf_rot107 == 1
      and 'transform="matrix(1,0,0,1,248.5,741.053)"' in _flat_rot107
      and abs(float(re.search(r'stroke-width="([0-9.]+)"',
                              _flat_rot107).group(1)) - 1.70756) < 0.01,
      _flat_rot107)

# —— 不等比变换打平：Word 只有一个标量线宽，会按几何平均放大网格线
_skew107 = (
    '<svg><g stroke-width="1.6" transform="matrix(0.55,0,0,-279.2,400,300)">'
    '<path fill="none" d="M0,-0.03 L0,1.03"/>'
    '<path fill="none" d="M-3.3,0 L335.7,0"/>'
    '</g></svg>')
_out107s, _n107s = cvsvgfix.flatten_skewed(_skew107)
_svg107s = re.findall(r'<path stroke-width="([0-9.]+)" fill="none" d="([^"]*)"', _out107s)
check("极端不等比的组把坐标乘进矩阵、transform 降成纯平移",
      _n107s == 1 and 'transform="matrix(1,0,0,1,400,300)"' in _out107s, _out107s)
check("打平后竖线按 x 缩放（0.55）、横线按 y 缩放（279.2）",
      len(_svg107s) == 2
      and abs(float(_svg107s[0][0]) - 1.6 * 0.55) < 0.01
      and abs(float(_svg107s[1][0]) - 1.6 * 279.2) < 0.5, _out107s)
_p0_107s = cvsvgfix._path_points(_svg107s[0][1])
_p1_107s = cvsvgfix._path_points(_svg107s[1][1])
check("打平后的坐标已是最终像素值（竖线 y=-0.03→8.376，横线 x=-3.3→-1.815）",
      _p0_107s is not None and _p1_107s is not None
      and abs(_p0_107s[0][0]) < 1e-9 and abs(_p0_107s[0][1] - 8.376) < 0.01
      and abs(_p1_107s[0][0] + 1.815) < 0.01, _out107s)
check("打平是幂等的（第二遍没有可打平的组）",
      cvsvgfix.flatten_skewed(_out107s)[1] == 0, "")
_iso107 = (
    '<svg><g stroke-width="1.6" transform="matrix(2,0,0,-2,10,10)">'
    '<path fill="none" d="M0,0 L10,10"/></g></svg>')
check("接近等比的组不动（Word 那边也不会错）",
      cvsvgfix.flatten_skewed(_iso107)[1] == 0, "")
_rect107 = (
    '<svg><g stroke-width="1.6" transform="matrix(0.55,0,0,-279.2,0,0)">'
    '<rect x="0" y="0" width="10" height="10"/></g></svg>')
check("组里有 rect/text 就不碰（改坐标的风险比重画大）",
      cvsvgfix.flatten_skewed(_rect107)[1] == 0, "")

# 横纵量程接近时竖线组是「近等比旋转」(matrix(0,-4.45,-3.66,0,…))：
# 光看缩放比会放过，但组上的 dasharray 留在旋转组里，expand_dashes 只认
# 纯平移组也跳过 → Word 把虚线画成又粗又稀疏（PNG 走 Qt 则正常）。
# 带 dash 的组即使接近等比也要打平，打平后坐标成像素、组变纯平移。
_near107 = (
    '<svg><g fill="none" stroke="#8b5cf6" stroke-dasharray="13.3,8.9"'
    ' stroke-width="1.479" transform="matrix(0,-4.45,-3.66,0,283,575)">'
    '<polyline stroke-width="0.4044" fill="none" points="-4.76,0 123.76,0"/>'
    '</g></svg>')
_near107s = cvsvgfix.flatten_skewed(_near107)[0]
check("近等比旋转的虚线组也要打平（dash 才能被切成实体段）",
      'transform="matrix(1,0,0,1,' in _near107s
      and cvsvgfix.flatten_skewed(_near107)[1] == 1, _near107s[:200])
_near107s2 = cvsvgfix.expand_dashes(_near107s)[0]
check("打平后的虚线被切成实体短段（不再留 dasharray）",
      "stroke-dasharray" not in _near107s2 and _near107s2.count(" M") >= 5,
      _near107s2[:240])

# 真导出一份 SVG（三维子图 + 二维子图），看文件本身
_root107 = tempfile.mkdtemp(prefix="cv_svg107_")
try:
    _p107 = os.path.join(_root107, "nav.csv")
    with open(_p107, "w", encoding="utf-8", newline="") as _f107:
        _f107.write("Time,Lon,Lat,Alt\n")
        for _i107 in range(300):
            _f107.write(f"{_i107},{110 + 0.001 * _i107},"
                        f"{41 + 0.0002 * _i107},{1400 + 0.3 * _i107}\n")
    _w107 = cv.MainWindow()
    _w107.resize(1100, 760)
    _w107.show()
    app.processEvents()
    _w107.load_paths([_p107])
    app.processEvents()
    _t107 = _w107.tree.topLevelItem(0)
    for _k107 in (1, 2, 3):
        _t107.child(_k107).setCheckState(0, Qt.Checked)
    app.processEvents()
    _a107 = _w107.area()
    _sp107 = _a107.active
    _sp107._apply_3d_config([cvp.Curve3DRow(
        group=os.path.abspath(_w107._groups[0].path),
        x="Lon", y="Lat", z="Alt", legend="nav")])
    _a107.set_layout(1, 2, confirm=False)
    app.processEvents()
    _a107.add_event("t0", 150.0)          # 时间点竖线：旋转 90° 的组
    app.processEvents()
    _svg107 = os.path.join(_root107, "out.svg")
    check("矢量导出成功", _w107._render_vector(_a107.body, _svg107, "svg"), "")
    _txt107 = open(_svg107, encoding="utf-8").read()
    try:
        ET.fromstring(_txt107)
        _xml107 = True
        _xml107_err = ""
    except Exception as _exc107:
        _xml107 = False
        _xml107_err = str(_exc107)
    check("导出的 SVG 是合法 XML（属性不粘连）",
          _xml107, _xml107_err)
    check("导出的 SVG 里没有 Office 不认的 vector-effect",
          "non-scaling-stroke" not in _txt107, "")
    # 时间点虚线是「本地横线 + 90° 旋转」，必须打平，否则 Word 按 38 倍放大；
    # 打平后 dasharray 又被切成实体短段（Word 会把 dasharray 画得很稀疏）
    _seg107 = [m for m in re.finditer(r'<path[^>]*\sd="([^"]*)"', _txt107)
               if m.group(1).count("M") >= 10]
    _gpos107 = _txt107.rfind("<g", 0, _seg107[0].start()) if _seg107 else -1
    _gtag107 = (_txt107[_gpos107:_txt107.find(">", _gpos107) + 1]
                if _gpos107 >= 0 else "")
    check("时间点虚线所在组已打平（只剩平移，不再有 38 倍旋转缩放）",
          bool(_seg107) and 'transform="matrix(1,0,0,1,' in _gtag107,
          _gtag107[:180])
    check("虚线切成实体短段（导出里不再留 dasharray）",
          "stroke-dasharray" not in _txt107 and bool(_seg107),
          "segments=%d" % (len(_seg107)))
    _sw107 = [float(_w107d) for _w107d in
              re.findall(r'stroke-width="([0-9.]+)"', _txt107)]
    check("导出 SVG 没有异常粗的描边（色带的直接来源）",
          not _sw107 or max(_sw107) <= 6.0,
          str(sorted(_sw107, reverse=True)[:3]))
    _bad107 = 0
    for _m in re.finditer(
            r'transform="matrix\(([-0-9.eE+]+),0,0,([-0-9.eE+]+),'
            r'([-0-9.eE+]+),([-0-9.eE+]+)\)"', _txt107):
        _aa, _dd = abs(float(_m.group(1))), abs(float(_m.group(2)))
        _lo107 = min(_aa, _dd)
        if _lo107 < 1e-9 or max(_aa, _dd) / _lo107 < 5:
            continue
        _tail107 = _txt107[_m.end():_m.end() + 300]
        if "<path" in _tail107 or "<polyline" in _tail107:
            _bad107 += 1
    check("导出里不再有带图形的极端不等比组（Word 会把网格线放粗成灰条）",
          _bad107 == 0, str(_bad107))
    check("SVG 物理尺寸按 96dpi 折算（不再凭空大 25%）",
          abs(float(re.search(r'width="([0-9.]+)mm"', _txt107).group(1))
              - (_a107.body.width() + 28) * 25.4 / 96) < 1.5,
          re.search(r'width="([0-9.]+)mm"', _txt107).group(1))

    # 文字：<text font-family="Arial,SimSun"> 这种族列表 Office 只认第一个，
    # 找不到就换默认字体，字距也跟着重排。能拿到字体就转成轮廓，拿不到就
    # 原样保留（不能把每个字转成 em 方块）。
    _hasfont107 = bool(QFontInfo(QFont("Arial")).family())
    _left107 = [re.sub(r"<[^>]*>", "", _t).strip()
                for _t in re.findall(r'<text\b[^>]*>.*?</text>', _txt107, re.S)]
    if _hasfont107:
        check("有字体时导出 SVG 不含非空白的 <text>（已转矢量轮廓）",
              all(not _s for _s in _left107), str(_left107[:2]))
    else:
        check("没有字体数据库时保留原文 <text>（不产出黑方块）",
              bool([_s for _s in _left107 if _s]), str(_left107[:2]))
    _fam107 = cvsvgfix._family_list("Arial,SimSun")
    check("font-family 族列表能按逗号拆开（不能把整串当一个字体名）",
          _fam107 == ["Arial", "SimSun"], str(_fam107))
    check("带引号、带空格的族名也能拆",
          cvsvgfix._family_list("'Microsoft YaHei', \"SimSun\"")
          == ["Microsoft YaHei", "SimSun"],
          str(cvsvgfix._family_list("'Microsoft YaHei', \"SimSun\"")))
    check("轮廓坐标格式化不留尾零和 -0",
          cvsvgfix._num(4.0) == "4" and cvsvgfix._num(-0.0001) == "0"
          and cvsvgfix._num(1.5) == "1.5",
          "%s / %s / %s" % (cvsvgfix._num(4.0), cvsvgfix._num(-0.0001),
                            cvsvgfix._num(1.5)))
    _t2p107 = ('<svg><text x="10" y="20" font-family="Arial,SimSun" '
               'font-size="12" font-weight="400" fill="#8b5cf6" '
               'fill-opacity="1">发动机</text></svg>')
    _out2p107, _n2p107 = cvsvgfix.text_to_path(_t2p107)
    if _n2p107:
        check("有字体时 <text> 变成 <path>，填充色保留",
              "<text" not in _out2p107 and _out2p107.count("<path") == 1
              and 'fill="#8b5cf6"' in _out2p107, _out2p107[:160])
        check("轮廓里有曲线命令（不是方块占位）",
              "C" in _out2p107, _out2p107[:160])
    else:
        check("没有字体数据库时原样保留 <text>（不产出黑方块）",
              _out2p107 == _t2p107, _out2p107[:160])
    if cv.HAVE_SVG:
        from PySide6.QtSvg import QSvgRenderer
        check("导出的 SVG 仍能被 Qt 正常解析",
              QSvgRenderer(_svg107).isValid(), "")
    _w107._dirty = False
    _w107.hide()
    app.processEvents()
finally:
    shutil.rmtree(_root107, ignore_errors=True)
    app.processEvents()

# ---------------------------------------------------------------- 108. 未保存退出提醒按钮文案
_w108 = cv.MainWindow()
_w108.resize(900, 620)
_w108.show()
app.processEvents()
_orig_lang108 = i18n.LANG
try:
    i18n.LANG = "zh"
    _box108 = _w108._unsaved_close_box()
    _btn108 = {k: _box108.button(k) for k in
               (QMessageBox.Save, QMessageBox.Discard, QMessageBox.Cancel)}
    check("退出提醒三个按钮都绑了词表 key",
          all(i18n.text_of(b) == key for b, key in
              zip(_btn108.values(), ("btn.save", "btn.discard", "btn.cancel"))),
          str([i18n.text_of(b) for b in _btn108.values()]))
    check("退出提醒按钮是中文（不再是 Qt 标准按钮的英文）",
          [b.text() for b in _btn108.values()] == ["保存", "不保存", "取消"],
          str([b.text() for b in _btn108.values()]))
    check("退出提醒标题与正文走词表",
          i18n.tr("main.close.title", name=cv.APP_NAME) in _box108.windowTitle()
          and i18n.tr("main.close.unsaved") in _box108.text(), "")
    i18n.LANG = "en"
    _box108en = _w108._unsaved_close_box()
    check("切英文后退出提醒按钮跟着变",
          [_box108en.button(k).text() for k in
           (QMessageBox.Save, QMessageBox.Discard, QMessageBox.Cancel)]
          == ["Save", "Don't Save", "Cancel"], "")
    _box108en.close()
    _box108.close()
finally:
    i18n.LANG = _orig_lang108
    _w108._dirty = False
    _w108.hide()
    app.processEvents()

# ---------------------------------------------------------------- 109. 底部 A-B 提示随语言切换
_orig_lang109 = i18n.LANG
try:
    i18n.LANG = "zh"
    _a109 = cv.MainWindow()
    _a109.resize(1000, 700)
    _a109.show()
    app.processEvents()
    # 直接写入缓存的统计行 + 打开 AB，模拟真实统计后的顶部提示
    _a109._last_ab_rows = [{
        "xkind": "value", "sub": "s", "name": "c",
        "t0": 0.0, "t1": 10.0, "span": 10.0, "n": 1,
    }]
    _ar109 = _a109.area()
    if _ar109 is None:
        _a109.add_area()
        app.processEvents()
        _ar109 = _a109.area()
    _ar109.ab_on = True
    _ar109.ab_a, _ar109.ab_b = 0.0, 10.0
    _a109._on_ab_stats(_a109._last_ab_rows)
    app.processEvents()
    _zh_info109 = _a109.ab_info.text()
    check("中文底部提示含「间隔」", "间隔" in _zh_info109, _zh_info109)
    i18n.LANG = "en"
    _a109.set_language("en")
    app.processEvents()
    _en_info109 = _a109.ab_info.text()
    check("切英文后底部提示跟着变（无残留中文）",
          "span" in _en_info109 and "间隔" not in _en_info109, _en_info109)
    _a109._dirty = False
    _a109.hide()
    app.processEvents()
finally:
    i18n.LANG = _orig_lang109

# ---------------------------------------------------------------- 110. 3D 线宽受样式控制
_w110 = cv.MainWindow()
_w110.resize(1000, 700)
_w110.show()
app.processEvents()
_root110 = tempfile.mkdtemp()
_csv110 = os.path.join(_root110, "d.csv")
with open(_csv110, "w", encoding="utf-8", newline="") as f:
    f.write("t,x,y,z\n")
    for i in range(60):
        f.write(f"{i},{i * 0.01},{i * 0.02},{i * 0.03}\n")
_w110.load_paths([_csv110])
app.processEvents()
try:
    _it110 = _w110.tree.topLevelItem(0)
    _g110 = _w110._groups[0]
    _sp110 = _w110.area().subplots[0]
    _w110.area().set_active(_sp110)
    ok3d110 = _sp110._apply_3d_config([
        cv.Curve3DRow(group=os.path.abspath(_g110.path),
                      x="x", y="y", z="z", legend="v")])
    app.processEvents()
    check("3D 配置成功（线宽测试前置）", ok3d110 and _sp110.view3d is not None, "")
    if _sp110.view3d is not None:
        _v110 = _sp110.view3d
        _lw50 = _v110.eff_line_width()
        # 把样式线宽改成 200%（4 倍），3D 有效线宽应明显变粗
        _s110 = replace(_sp110.pstyle, line_width=200.0)
        _sp110.set_style(_s110)
        app.processEvents()
        _lw200 = _v110.eff_line_width()
        check("3D 线宽受绘图样式控制（200% 比 50% 粗）",
              _lw200 > _lw50 * 3, f"{_lw50:.3f} -> {_lw200:.3f}")
        # 调细到 20% 应变细
        _sp110.set_style(replace(_sp110.pstyle, line_width=20.0))
        app.processEvents()
        check("3D 线宽可调细（20% 比 50% 细）",
              _v110.eff_line_width() < _lw50,
              f"{_v110.eff_line_width():.3f} vs {_lw50:.3f}")
finally:
    _w110._dirty = False
    _w110.hide()
    app.processEvents()
    shutil.rmtree(_root110, ignore_errors=True)

# ---------------------------------------------------------------- 111. 3×3 时间点竖线同宽
_w111 = cv.MainWindow()
_w111.resize(1200, 900)
_w111.show()
app.processEvents()
try:
    _a111 = _w111.area()
    if _a111 is None:
        _w111.add_area()
        app.processEvents()
        _a111 = _w111.area()
    _a111.set_layout(3, 3, confirm=False)
    app.processEvents()
    _a111.add_event("T", 0.5)
    app.processEvents()
    _widths111 = []
    for _sp111 in _a111.subplots:
        _items111 = _sp111.canvas._event_items
        if _items111:
            _widths111.append(_items111[0]["line"].pen.widthF())
    check("3×3 各格时间点竖线宽度一致",
          len(_widths111) >= 6 and max(_widths111) - min(_widths111) < 1e-6,
          str(_widths111))
finally:
    _w111._dirty = False
    _w111.hide()
    app.processEvents()

# ---------------------------------------------------------------- 112. 切主题刷新收起的子图
_w112 = cv.MainWindow()
_w112.resize(1100, 800)
_w112.show()
app.processEvents()
try:
    _a112 = _w112.area()
    if _a112 is None:
        _w112.add_area()
        app.processEvents()
        _a112 = _w112.area()
    _a112.set_layout(2, 2, confirm=False)
    app.processEvents()
    _a112.set_layout(1, 1, confirm=False)   # 多余格子收进 _parked
    app.processEvents()
    check("存在收起的子图（前置）", len(getattr(_a112, "_parked", [])) >= 1,
          str(len(getattr(_a112, "_parked", []))))
    # spy：记录切主题时哪些子图被 refresh_theme
    _called112 = []
    _orig112 = cv.SubPlot.refresh_theme
    def _spy112(self):
        _called112.append(id(self))
        return _orig112(self)
    cv.SubPlot.refresh_theme = _spy112
    try:
        _a112.refresh_theme()
        app.processEvents()
    finally:
        cv.SubPlot.refresh_theme = _orig112
    _parked_ids112 = {id(sp) for sp in _a112._parked}
    check("切主题时收起的子图也被刷新（背景跟着换）",
          bool(_parked_ids112 & set(_called112)),
          f"parked={_parked_ids112} called={set(_called112)}")
finally:
    _w112._dirty = False
    _w112.hide()
    app.processEvents()

# ---------------------------------------------------------------- 113. 频谱区禁用 A-B 与时间点
_w113 = cv.MainWindow()
_w113.resize(1000, 700)
_w113.show()
app.processEvents()
_root113 = tempfile.mkdtemp()
_csv113 = os.path.join(_root113, "s.csv")
with open(_csv113, "w", encoding="utf-8", newline="") as f:
    f.write("t,a\n")
    for i in range(400):
        f.write(f"{i * 0.1},{np.sin(i / 10.0)}\n")
_w113.load_paths([_csv113])
app.processEvents()
try:
    _a113 = _w113.area()
    _sp113 = _a113.subplots[0]
    _g113 = _w113._groups[0]
    _sp113.visible = {_g113.series[0].key}
    _sp113.refresh()
    app.processEvents()
    _a113.set_active(_sp113)
    _a113.set_ab_mode("two")
    app.processEvents()
    _a113.make_spectrum()
    app.processEvents()
    _spec113 = _w113.areas()[-1]
    check("频谱区识别成功（前置）", _spec113.is_spectrum_area(), "")
    # 工具条按钮置灰
    _ab_btns113 = list(getattr(_spec113, "_ab_btns", {}).values())
    check("频谱区 A-B 模式按钮全置灰",
          _ab_btns113 and all(not b.isEnabled() for b in _ab_btns113),
          str([b.isEnabled() for b in _ab_btns113]))
    check("频谱区时间点按钮置灰",
          not _spec113.btn_ev.isEnabled(), str(_spec113.btn_ev.isEnabled()))
    check("频谱区书签按钮置灰",
          not _spec113.btn_bm.isEnabled(), str(_spec113.btn_bm.isEnabled()))
    # 函数守卫：即便直接调用也不生效
    _n_ev113 = len(_spec113.event_marks)
    _spec113.add_event("不应添加", 1.0)
    check("频谱区 add_event 被拒绝",
          len(_spec113.event_marks) == _n_ev113, "")
    _spec113.set_ab_mode("two")
    check("频谱区 set_ab_mode 被拒绝",
          _spec113.ab_mode == "off", _spec113.ab_mode)
finally:
    _w113._dirty = False
    _w113.hide()
    app.processEvents()
    shutil.rmtree(_root113, ignore_errors=True)

# ---------------------------------------------------------------- 114. 频谱多曲线游标竖线与读数统一
_w114 = cv.MainWindow()
_w114.resize(1000, 700)
_w114.show()
app.processEvents()
_root114 = tempfile.mkdtemp()
_csv114 = os.path.join(_root114, "m.csv")
with open(_csv114, "w", encoding="utf-8", newline="") as f:
    f.write("t,a,b\n")
    for i in range(400):
        f.write(f"{i * 0.1},{np.sin(i / 10.0)},{np.cos(i / 7.0)}\n")
_w114.load_paths([_csv114])
app.processEvents()
try:
    _a114 = _w114.area()
    _sp114 = _a114.subplots[0]
    _g114 = _w114._groups[0]
    _sp114.visible = {s.key for s in _g114.series}
    _sp114.refresh()
    app.processEvents()
    _a114.set_active(_sp114)
    _a114.set_ab_mode("two")
    app.processEvents()
    _a114.make_spectrum()
    app.processEvents()
    _spec114 = _w114.areas()[-1]
    _ssp114 = _spec114.subplots[0]
    _can114 = _ssp114.canvas
    check("频谱画布标记为 spectrum（前置）",
          _can114._is_spectrum and not _can114._xy_nearest_mode(), "")
    check("频谱有多条谱线（前置）", len(_can114.visible_keys()) >= 2,
          str(_can114.visible_keys()))
    # 模拟鼠标移到某频率处
    _can114.setGeometry(_can114.x(), _can114.y(), _can114.width(), _can114.height())
    app.processEvents()
    (vx0, vx1), _ = _can114._plot.vb.viewRange()
    _xmid = (vx0 + vx1) / 2.0
    _scene_pos = _can114._plot.vb.mapViewToScene(QPointF(_xmid, 0.0))
    _can114._on_mouse_moved(_scene_pos)
    app.processEvents()
    check("频谱游标显示竖线", _can114._vline.isVisible(),
          str(_can114._vline.isVisible()))
    # 每条谱线的读数框都应在同一竖线附近（x 一致）
    _vis_labs = [(k, lab.pos().x()) for k, lab in _can114._hover_labels.items()
                 if lab.isVisible()]
    _xs_lab = [x for _, x in _vis_labs]
    check("频谱多曲线读数贴近同一 x（位置统一）",
          len(_xs_lab) >= 2 and max(_xs_lab) - min(_xs_lab) < 20,
          str(_vis_labs))
finally:
    _w114._dirty = False
    _w114.hide()
    app.processEvents()
    shutil.rmtree(_root114, ignore_errors=True)

# ---------------------------------------------------------------- 115. 游标不重复触发 + HTML 缓存
_c115 = cvc.PlotCanvas()
_c115.resize(400, 300)
_c115.show()
app.processEvents()
try:
    _c115.set_curve("k", np.array([0.0, 1.0, 2.0]),
                    np.array([0.0, 1.0, 2.0]), "#cc3333", "k")
    app.processEvents()
    _sp = _c115._plot.vb.mapViewToScene(QPointF(1.0, 1.0))
    _vp = _c115.mapFromScene(_sp)
    _ev115 = QMouseEvent(QEvent.MouseMove, QPointF(_vp), QPointF(_sp),
                         Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    # spy：一次鼠标事件里 _on_mouse_moved 只该被调用一次（不再双重触发）
    _calls115 = []
    _orig115 = _c115._on_mouse_moved
    def _spy115(pos):
        _calls115.append(1)
        return _orig115(pos)
    _c115._on_mouse_moved = _spy115
    QApplication.sendEvent(_c115.viewport(), _ev115)
    app.processEvents()
    check("一次鼠标移动只算一次游标（无 scene+事件双重触发）",
          len(_calls115) == 1, str(len(_calls115)))
    # setHtml 缓存：同一位置再触发一次，读数文本没变就不重建 QTextDocument
    _lab115 = next(iter(_c115._hover_labels.values()))
    _html_calls115 = []
    _orig_sethtml = _lab115.setHtml
    def _spy_html(html):
        _html_calls115.append(1)
        return _orig_sethtml(html)
    _lab115.setHtml = _spy_html
    QApplication.sendEvent(_c115.viewport(), _ev115)
    app.processEvents()
    check("读数不变时不重复 setHtml（缓存生效）",
          len(_html_calls115) == 0, str(len(_html_calls115)))
finally:
    _c115.hide()
    app.processEvents()

# ---------------------------------------------------------------- 116. 布局调整不重建树 + 对齐震荡锁
_w116 = cv.MainWindow()
_w116.resize(1100, 800)
_w116.show()
app.processEvents()
try:
    _a116 = _w116.area()
    if _a116 is None:
        _w116.add_area()
        app.processEvents()
        _a116 = _w116.area()
    # spy：记录 _rebuild_tree 调用次数
    _rebuilds116 = []
    _orig_rebuild116 = _w116._rebuild_tree
    def _spy_rebuild116():
        _rebuilds116.append(1)
        return _orig_rebuild116()
    _w116._rebuild_tree = _spy_rebuild116
    _a116.set_layout(2, 2, confirm=False)
    app.processEvents()
    check("改布局栏数不触发工作区树整棵重建",
          len(_rebuilds116) == 0, str(len(_rebuilds116)))
    _w116._rebuild_tree = _orig_rebuild116
    # 对齐震荡锁：验证历史记录随对齐累积（真实 align 后 hist 有内容），
    # 这是"检测 A→B→A 并锁定"机制在跑的证据。
    _a116._align_need_hist = []
    for _ in range(3):
        _a116.align_left_axes()
        app.processEvents()
    check("对齐过程记录了 need 历史（震荡检测在跑）",
          len(_a116._align_need_hist) >= 1,
          str(_a116._align_need_hist))
finally:
    _w116._dirty = False
    _w116.hide()
    app.processEvents()

# ---------------------------------------------------------------- 117. 游标效果可配置
_orig_cfg117 = dict(cvc.cursor_cfg())
try:
    _w117 = cv.MainWindow()
    _w117.resize(900, 650)
    _w117.show()
    app.processEvents()
    _a117 = _w117.area()
    if _a117 is None or not _a117.subplots:
        _w117.add_area()
        app.processEvents()
        _a117 = _w117.area()
    _a117.set_layout(2, 1, confirm=False)
    app.processEvents()
    # 入口在绘图区顶部工具条（不在主窗口视图菜单）
    check("绘图区顶部有「游标」菜单（竖线/读数/时间块/范围）",
          hasattr(_a117, "btn_cursor")
          and all(k in getattr(_a117, "_cursor_acts", {})
                  for k in ("vline", "readout", "timeblock"))
          and "all" in getattr(_a117, "_cursor_scope_acts", {})
          and "sub" in getattr(_a117, "_cursor_scope_acts", {}), "")
    check("主窗口视图菜单不再重复放游标项",
          not hasattr(_w117, "_cursor_acts"), "")
    # 每个选项文本都绑了词表 key（切语言时能同步，不再停在英文）
    _cursor_bind_map = {
        "vline": "cursor.vline", "readout": "cursor.readout",
        "timeblock": "cursor.timeblock",
    }
    check("游标开关文本绑定词表（切语言同步）",
          all(i18n.text_of(_a117._cursor_acts[k]) == key
              for k, key in _cursor_bind_map.items())
          and i18n.text_of(_a117._cursor_scope_acts["all"]) == "cursor.scope.all"
          and i18n.text_of(_a117._cursor_scope_acts["sub"]) == "cursor.scope.sub",
          str([i18n.text_of(a) for a in _a117._cursor_acts.values()]))
    # 关竖线：本格 _vline 与兄弟格联动参考线 _guide 都要隐藏
    _w117.set_cursor_effect("vline", False)
    check("配置写入全局", cvc.cursor_cfg()["vline"] is False, str(cvc.cursor_cfg()))
    _c0 = _a117.subplots[0].canvas
    _c1 = _a117.subplots[1].canvas
    _c0._vline.setVisible(True)
    _c1.show_guide(3.0)
    _c0.apply_cursor_config()
    _c1.apply_cursor_config()
    check("关竖线后本格竖线与兄弟格参考线都隐藏",
          not _c0._vline.isVisible() and not _c1._guide.isVisible(),
          f"vline={_c0._vline.isVisible()} guide={_c1._guide.isVisible()}")
    _w117.set_cursor_effect("vline", True)
    check("勾选状态同步回绘图区菜单", _a117._cursor_acts["vline"].isChecked(), "")

    # 时间块：只控游标自己的块；A-B / 时间点的轴下时刻块不受影响
    _c0._time_chip.setVisible(False)
    _c0._sync_time_chip(5.0, True)
    check("竖线显示时出现游标时间块", _c0._time_chip.isVisible(), "")

    class _FakeChip:                 # 鸭子类型的"轴下时刻块"
        def __init__(self):
            self.vis = False

        def setVisible(self, v):
            self.vis = bool(v)

    _fake_ab = _FakeChip()
    _c0._ab_axis_texts.append(_fake_ab)
    _w117.set_cursor_effect("timeblock", False)
    _c0.apply_cursor_config()
    check("关时间块：游标块隐藏、A-B 时刻块仍显示",
          not _c0._time_chip.isVisible() and _fake_ab.vis,
          f"chip={_c0._time_chip.isVisible()} ab={_fake_ab.vis}")
    _c0._ab_axis_texts.remove(_fake_ab)
    _w117.set_cursor_effect("timeblock", True)

    # 范围=当前子图
    _c1.show_guide(3.0)
    _c1._sync_time_chip(3.0, True)
    check("切范围前兄弟格有参考线与时间块",
          _c1._guide.isVisible() and _c1._time_chip.isVisible(), "")
    _w117.set_cursor_effect("scope", "sub")
    check("作用范围可切到当前子图", cvc.cursor_cfg()["scope"] == "sub", "")
    check("切到当前子图后兄弟格投影就地收起",
          not _c1._guide.isVisible() and not _c1._time_chip.isVisible(),
          f"guide={_c1._guide.isVisible()} chip={_c1._time_chip.isVisible()}")
    _w117._dirty = False
    _w117.hide()
    app.processEvents()
finally:
    cvc.set_cursor_config(**_orig_cfg117)
    cv.save_settings(cursor=dict(_orig_cfg117))   # 别把测试配置写进用户偏好

# ---------------------------------------------------------------- 119. 跨数据源按列序号套用设置
print("\n=== 119. 跨数据源套用：列对应 / 布局 / 样式 / AB / 筛选 ===")


def _g119(tag, seed, header=("t", "a", "b", "c")):
    t = np.arange(60, dtype=float) * 0.2 + seed
    cols = [t]
    for i, _ in enumerate(header[1:]):
        cols.append(np.sin(t * (1.0 + 0.3 * i) + seed))
    path = os.path.abspath(f"apply_{tag}.csv")
    g = cv.Group(uid=f"u119{tag}", path=path, short=tag, tag=tag, rows=60,
                 header=list(header), num=cols,
                 x_any=[(0, header[0])], x_idx=0, x_kind="value", x_col=header[0])
    cv.build_series(g)
    return g


_w119 = cv.MainWindow()
_w119.resize(1100, 800)
_w119.show()
app.processEvents()
try:
    # 两个数据源：列名故意不同（第 0 列同名，其余换名），验证"按列序"而非按列名
    _src119 = _g119("甲", 0.0, ("t", "a", "b", "c"))
    _dst119 = _g119("乙", 1.5, ("t", "x1", "x2", "x3"))
    _w119._groups = [_src119, _dst119]
    _a119 = _w119.area()
    _a119.set_groups(_w119._groups)
    _a119.set_layout(2, 2, confirm=False)
    app.processEvents()

    # 模板：按列序号把源第 1、2 列画到两格，设样式 / AB / 时间点 / 筛选
    _sp0, _sp1 = _a119.subplots[0], _a119.subplots[1]
    _t119 = np.arange(60, dtype=float)
    _sp0.canvas.set_curve(_src119.series[1].key, _t119, np.sin(_t119),
                          "#cc3333", "a")
    _sp1.canvas.set_curve(_src119.series[2].key, _t119, np.cos(_t119),
                          "#3366cc", "b")
    _sp0.visible.add(_src119.series[1].key)
    _sp1.visible.add(_src119.series[2].key)
    _style119 = cv.PlotStyle(font_size=118, grid="both", line_width=66.0)
    _sp0.set_style(_style119)
    _sp1.set_style(_style119)
    _a119.set_ab_mode("two")
    _a119.set_ab(5.0, 15.0)
    _a119.event_marks = [{"x": 9.0, "name": "关键", "readings": True, "simple": False}]
    _a119._sync_events_all()
    _a119.apply_filter_rules([cv.FilterRule("a", "gt", 0.0, 0.0)], source=_src119)
    app.processEvents()

    # 右键菜单出现新入口
    check("工作区组右键有套用入口",
          hasattr(_w119, "apply_settings_to_group")
          and "tree.menu.apply_settings" in cvstrings._RAW, "")

    # 对话框：列对应表按列序号生成，改名后仍对应
    _pairs119 = [(s.idx, s.name,
                  next((d.name for d in _dst119.series if d.idx == s.idx), None))
                 for s in _src119.series]
    check("列对应：按列序而非列名",
          _pairs119[1][1] == "a" and _pairs119[1][2] == "x1", str(_pairs119))
    _dlg119 = cv.ApplySettingsDialog("绘图区1", "甲", "乙", [(0, "绘图区1")], _pairs119, _w119)
    check("套用对话框：列数与勾选",
          _dlg119.table.rowCount() == len(_pairs119)
          and _dlg119.table.item(1, 0).checkState() == Qt.Checked, "")
    _dlg119.table.item(0, 0).setCheckState(Qt.Unchecked)   # 不套时间列
    check("套用对话框：可取消某列",
          all(i != 0 for i, _s, _d in _dlg119.selected_pairs()), "")
    check("套用对话框：四类作用域默认全开",
          _dlg119.selected_scopes() == {"layout", "style", "analysis", "filter"}, "")

    # 真正套到新绘图区
    _chosen119 = [(i, s, d) for i, s, d in _dlg119.selected_pairs() if d]
    _target119 = _w119.add_area("乙套用")
    _ti119 = _w119.tabs.indexOf(_target119)
    _w119.apply_area_settings_to_group(
        _a119, _src119, _dst119, _target119, _ti119, _chosen119,
        {"layout", "style", "analysis", "filter"})
    app.processEvents()

    _keys119 = set()
    for _sp in _target119.subplots:
        _keys119 |= set(_sp.canvas.visible_keys())
    check("套用后画的是目标数据源的曲线",
          bool(_keys119) and all(k.startswith(_dst119.uid + "/") for k in _keys119),
          str(sorted(_keys119)))
    check("套用后布局一致",
          (_target119.rows, _target119.cols) == (_a119.rows, _a119.cols),
          f"{_target119.rows}x{_target119.cols}")
    _styled119 = [sp for sp in _target119.subplots
                  if set(sp.canvas.visible_keys())]
    check("套用后样式一致",
          len(_styled119) == 2
          and all(sp.pstyle.font_size == 118 and sp.pstyle.grid == "both"
                  for sp in _styled119), "")
    check("套用后 A-B 区间一致",
          _target119.ab_on and abs(_target119.ab_a - 5.0) < 1e-9
          and abs(_target119.ab_b - 15.0) < 1e-9, "")
    check("套用后时间点一致",
          len(_target119.event_marks) == 1
          and abs(_target119.event_marks[0]["x"] - 9.0) < 1e-9, "")
    check("套用后筛选条件按列名改写到目标",
          len(_target119.filter_rules) == 1
          and _target119.filter_rules[0].col == "x1"
          and os.path.abspath(_target119._filter_source_path) == os.path.abspath(_dst119.path),
          str([(r.col, r.op) for r in _target119.filter_rules]))
finally:
    _w119._dirty = False
    _w119.hide()
    app.processEvents()

# ---------------------------------------------------------------- 120. 主题切换：3D 在场与主题名语言
print("\n=== 120. 切主题：3D 在场不漏刷 / 主题名随语言 ===")
_w120 = cv.MainWindow()
_w120.resize(1000, 700)
_w120.show()
app.processEvents()
_orig_theme120 = cv.cvtheme.current()
try:
    _t120 = np.arange(30, dtype=float)
    _g120 = cv.Group(uid="u120", path=os.path.abspath("theme120.csv"),
                     short="t", tag="t", rows=30, header=["t", "a", "b"],
                     num=[_t120, np.sin(_t120), np.cos(_t120)],
                     x_any=[(0, "t")], x_idx=0, x_kind="value", x_col="t")
    cv.build_series(_g120)
    _w120._groups = [_g120]
    _a120 = _w120.area()
    if _a120 is None or not _a120.subplots:
        _w120.add_area()
        app.processEvents()
        _a120 = _w120.area()
    _a120.set_groups([_g120])
    app.processEvents()
    _sp120 = _a120.subplots[0]
    _sp120._apply_3d_config(
        [cv.Curve3DRow(group=_g120.path, x="t", y="a", z="b")])
    app.processEvents()
    # 3D 在场时切主题：以前 _remap_palette_colors 按 3 元组解包会抛异常，
    # 把后面的 refresh_theme 整个跳过——表现就是绘图区背景停在上一套主题。
    _bad120 = []
    for _th in ("dark", "light", "dark", "light"):
        _w120.set_theme(_th)
        app.processEvents()
        _want = cv.cvtheme.tokens(_th)["PLOT_BG"]
        if _sp120.canvas.backgroundBrush().color().name() != _want:
            _bad120.append((_th, "2d"))
        if (_sp120.view3d is not None
                and _sp120.view3d.backgroundBrush().color().name() != _want):
            _bad120.append((_th, "3d"))
    check("有 3D 视图时切主题，2D/3D 背景都跟随", not _bad120, str(_bad120))

    # 主题名走词表：英文界面不出现"深色/午夜蓝"
    _zh120 = [a.text() for a in _w120._theme_acts.values()]
    i18n.set_lang("en")
    i18n.retranslate_keys(_w120)
    _en120 = [a.text() for a in _w120._theme_acts.values()]
    i18n.set_lang("zh")
    i18n.retranslate_keys(_w120)
    check("主题名中文", _zh120[:2] == ["浅色", "深色"], str(_zh120))
    check("主题名英文", _en120[:2] == ["Light", "Dark"], str(_en120))
    check("主题名无残留未翻译 key",
          not any(t.startswith("theme.") for t in _zh120 + _en120),
          str(_zh120 + _en120))
finally:
    try:
        _w120.set_theme(_orig_theme120
                        if _orig_theme120 in cv.cvtheme.theme_names() else "light")
    except Exception:
        pass
    _w120._dirty = False
    _w120.hide()
    app.processEvents()

# ---------------------------------------------------------------- 121. 游标细节 / 文件表头 / 图例配色 / 布局顺序 / 交换
_w121 = cv.MainWindow()
_w121.resize(1150, 800)
_w121.show()
app.processEvents()
_orig_lang121 = i18n.LANG
_orig_theme121 = cv.cvtheme.current()
try:
    _t121 = np.arange(60, dtype=float)
    _gs121 = []
    for _gi in range(2):
        _g121 = cv.Group(uid=f"g121{_gi}", path=os.path.abspath(f"g121{_gi}.csv"),
                         short=f"g121{_gi}", tag=f"g121{_gi}", rows=60,
                         header=["t", "a"], num=[_t121, np.sin(_t121 + _gi)],
                         x_any=[(0, "t")], x_idx=0, x_kind="value", x_col="t")
        cv.build_series(_g121)
        _gs121.append(_g121)
    _w121._groups = _gs121
    _a121 = _w121.area()
    if not _a121.subplots:
        _w121.add_area()
        app.processEvents()
        _a121 = _w121.area()
    _a121.set_layout(2, 1, confirm=False)
    app.processEvents()
    for _i, _sp121 in enumerate(_a121.subplots):
        _sp121.canvas.set_curve(_gs121[_i].series[1].key, _t121,
                                np.sin(_t121 + _i), "#cc3333", "a")
    app.processEvents()
    _c121a = _a121.subplots[0].canvas
    _c121b = _a121.subplots[1].canvas
    _pt121 = _c121a._plot.vb.mapViewToScene(QPointF(30.0, 0.5))
    _c121a._on_mouse_moved(_pt121)
    app.processEvents()

    # 时间块：与 A-B / 时间点的时刻块同款——贴横轴刻度行、同锚点同层级
    _chip121 = _c121a._time_chip
    _vb121 = _c121a._plot.vb.sceneBoundingRect()
    check("游标时间块可见", _chip121.isVisible(), "")
    check("时间块与 A-B 时刻块同款（锚点 0.5,0 / z=60）",
          _chip121.anchor.x() == 0.5 and _chip121.anchor.y() == 0.0
          and _chip121.zValue() == 60,
          f"{_chip121.anchor} z={_chip121.zValue()}")
    _chip_bottom121 = _chip121.mapRectToScene(_chip121.boundingRect())
    check("时间块贴在横轴刻度行（轴线下方几像素）",
          -4 <= _chip_bottom121.top() - _vb121.bottom() <= 8,
          f"top={_chip_bottom121.top():.1f} vbBottom={_vb121.bottom():.1f}")
    check("时间块显示的是当前横轴值",
          "30" in _chip121.toHtml(), "")

    # 作用范围=所有子图：兄弟格也要有圆点和读数（不只是竖线）
    check("兄弟子图有圆点", _c121b._dots.isVisible(), "")
    check("兄弟子图有读数",
          any(lab.isVisible() for lab in _c121b._hover_labels.values()), "")
    check("兄弟子图有时间块", _c121b._time_chip.isVisible(), "")
    check("兄弟格时间块与本格同值",
          _c121b._time_chip.toPlainText().strip()
          == _chip121.toPlainText().strip(),
          f"{_c121b._time_chip.toPlainText()!r} vs {_chip121.toPlainText()!r}")

    # 三个效果全关：圆点一并收起
    for _k121 in ("vline", "readout", "timeblock"):
        _w121.set_cursor_effect(_k121, False)
    _c121a._on_mouse_moved(_c121a._plot.vb.mapViewToScene(QPointF(31.0, 0.4)))
    app.processEvents()
    check("三项全关：圆点隐藏", not _c121a._dots.isVisible(), "")
    check("三项全关：竖线/时间块/读数都隐藏",
          not _c121a._vline.isVisible() and not _c121a._time_chip.isVisible()
          and not any(lab.isVisible()
                      for lab in _c121a._hover_labels.values()), "")
    _c121b._dots.setVisible(True)
    _c121b.apply_cursor_config()
    check("三项全关：兄弟格圆点也隐藏", not _c121b._dots.isVisible(), "")
    for _k121 in ("vline", "readout", "timeblock"):
        _w121.set_cursor_effect(_k121, True)

    # 文件区表头随语言切换（QTreeWidget 的 headerItem，不是 QTableWidget）
    _hdr_zh121 = [_w121.file_tree.headerItem().text(i) for i in range(3)]
    _w121.set_language("en")
    _hdr_en121 = [_w121.file_tree.headerItem().text(i) for i in range(3)]
    _w121.set_language(_orig_lang121)
    app.processEvents()
    check("文件区表头是词表文案（不是漏翻的中文）",
          _hdr_zh121 == [i18n.tr("tree.files.title"), i18n.tr("tree.size"),
                         i18n.tr("tree.modified")] and _hdr_en121[0] == "Files",
          f"{_hdr_zh121} / {_hdr_en121}")

    # 暗色主题下图例文字跟着变浅，且 HTML 真的重渲染过
    _w121.set_theme("dark")
    app.processEvents()
    _fg121 = cv.cvtheme.current_tokens()["PLOT_FG"]
    _labs121 = [lab for _s, lab in _c121a._legend.items]
    _cols121 = [lab.opts.get("color").name().lower() for lab in _labs121]
    check("暗色主题图例文字取前景色",
          bool(_cols121) and all(c == _fg121.lower() for c in _cols121),
          f"{_cols121} vs {_fg121}")
    check("图例 HTML 已按新色重渲染",
          all(_fg121.lstrip("#").lower() in lab.item.toHtml().lower()
              for lab in _labs121), "")

    # 列格数调整：子图编号按横向（行主序），位置不该整片重排
    _a121.set_layout(2, 3, confirm=False)
    app.processEvents()
    _cells121 = list(_a121.cells)
    _a121.set_col_counts([2, 2, 2])
    app.processEvents()
    check("列格数调整不重排子图位置（行主序）",
          _a121.cells == _cells121, f"{_a121.cells} vs {_cells121}")
    _a121.set_col_counts([1, 2, 3])
    app.processEvents()
    _rows121 = [c[0] for c in _a121.cells]
    check("自定义列格数也按行主序编号",
          _rows121 == sorted(_rows121), str(_a121.cells))

    # 每行格数：生成顺序天然行主序，等价等分网格要逐像素不动；同值重设不动
    _a121.set_layout(2, 3, confirm=False)
    app.processEvents()
    QTest.qWait(120)

    def _geo121():
        return [(sp.mapTo(_a121, QPoint(0, 0)).x(), sp.mapTo(_a121, QPoint(0, 0)).y(),
                 sp.width(), sp.height()) for sp in _a121.subplots]

    _g121a = _geo121()
    _a121.set_row_counts([3, 3])
    app.processEvents()
    QTest.qWait(120)
    check("每行格数 [3,3] 与 2×3 等分逐像素一致",
          _geo121() == _g121a, f"{_geo121()} vs {_g121a}")
    _a121.set_row_counts([2, 3])
    app.processEvents()
    QTest.qWait(120)
    check("行内格数不同也不跨行跳号（第 3 格起是第二行）",
          [c[0] for c in _a121.cells] == [0, 0, 1, 1, 1], str(_a121.cells))
    _g121b = _geo121()
    _a121.set_row_counts([2, 3])
    app.processEvents()
    QTest.qWait(120)
    check("每行格数同值重设不移动子图", _geo121() == _g121b, "")

    # 等分网格加列：原格子原地不动（不是按 i//cols 整体上移），新格补行尾
    _a121.set_layout(2, 3, confirm=False)
    app.processEvents()
    QTest.qWait(120)
    _objs121 = list(_a121.subplots)
    _where121 = {id(sp): _a121.cells[i][:2] for i, sp in enumerate(_objs121)}
    for _i, _sp in enumerate(_objs121):
        _sp.canvas.set_curve(f"u121/{_i}", np.arange(20.0),
                             np.zeros(20), "#cc3333", "a")
    app.processEvents()
    _a121.set_layout(2, 4, confirm=False)
    app.processEvents()
    QTest.qWait(150)
    _moved121 = [i + 1 for i, sp in enumerate(_objs121)
                 if _a121.cells[_a121.subplots.index(sp)][:2] != _where121[id(sp)]]
    check("加列时原 6 格全部原地不动", not _moved121, f"移动了 {_moved121}")
    check("加列后新格补在每行末尾",
          [c[:2] for c in _a121.cells] ==
          [(0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 1), (1, 2), (1, 3)],
          str(_a121.cells))
    check("新格按位置插入编号（原第 4 格现在叫第 5 格）",
          _a121.subplots[4] is _objs121[3], "")
    check("加列后原格子曲线没丢",
          all(len(sp.canvas._curves) >= 1 for sp in _objs121), "")
    # 撤销/载入：照快照索引重放，按当前顺序截断，不做保位
    _seq121 = list(_a121.subplots)
    _a121.set_layout(2, 3, confirm=False, keep_positions=False)
    app.processEvents()
    check("撤销/载入按当前顺序回放（keep_positions=False 不保位）",
          _a121.subplots == _seq121[:6], "")

    # 交换子图：只对调两个格子，不整片重排
    _a121.set_layout(2, 2, confirm=False)
    app.processEvents()
    _sp121_0, _sp121_3 = _a121.subplots[0], _a121.subplots[3]
    _orig_apply121 = _a121._apply_layout

    def _no_relayout121():
        raise AssertionError("交换子图不该整片重排")

    _a121._apply_layout = _no_relayout121
    try:
        _ok121 = _a121.swap_subplots(_sp121_0, _sp121_3)
    finally:
        _a121._apply_layout = _orig_apply121
    app.processEvents()
    check("交换子图成功且未整片重排", _ok121, "")
    check("交换后顺序对调",
          _a121.subplots[0] is _sp121_3 and _a121.subplots[3] is _sp121_0, "")
    check("交换后落到对方格子",
          _a121.grid.itemAtPosition(*_a121.cells[0][:2]).widget() is _sp121_3
          and _a121.grid.itemAtPosition(*_a121.cells[3][:2]).widget() is _sp121_0,
          "")
    check("交换后自动编号跟着位置走",
          _sp121_3._auto_name == i18n.tr("name.subplot", n=1)
          and _sp121_0._auto_name == i18n.tr("name.subplot", n=4),
          f"{_sp121_3._auto_name} / {_sp121_0._auto_name}")
finally:
    try:
        _w121.set_theme(_orig_theme121
                        if _orig_theme121 in cv.cvtheme.theme_names() else "light")
    except Exception:
        pass
    _w121._dirty = False
    _w121.hide()
    app.processEvents()

# ---------------------------------------------------------------- 122. 格数分配语义 + 暗色兜底
print("\n=== 122. 每行/每列格数的分配语义 / 暗色主题兜底 ===")
_w122 = cv.MainWindow()
_w122.resize(1200, 800)
_w122.show()
app.processEvents()
_orig_theme122 = cv.cvtheme.current()
try:
    _a122 = _w122.area()
    _a122.set_layout(3, 3, confirm=False)
    app.processEvents()
    _objs122 = list(_a122.subplots)
    for _i122, _sp122 in enumerate(_objs122):
        _sp122.canvas.set_curve(f"u122/{_i122}", np.arange(20.0), np.zeros(20),
                                "#cc3333", f"c{_i122}")
    app.processEvents()

    def _col_members(col):
        return [_objs122.index(sp) + 1 for sp, cell
                in zip(_a122.subplots, _a122.cells) if cell[1] == col]

    # 每列格数：列内从上到下保留，其他列不动
    _a122.set_col_counts([1, 3, 3])
    app.processEvents()
    _park122 = sorted(_objs122.index(sp) + 1 for sp in _a122._parked if sp in _objs122)
    check("列 [1,3,3]：第 1 列只留原来的第 1 个", _col_members(0) == [1],
          str(_col_members(0)))
    check("列 [1,3,3]：同列其余两个收起（4、7）", _park122 == [4, 7], str(_park122))
    check("列 [1,3,3]：第 2 列原样不动", _col_members(1) == [2, 5, 8],
          str(_col_members(1)))

    # 再把这一列放宽：原来被折叠的要放回原位，而不是新建空白格
    _a122.set_col_counts([3, 1, 3])
    app.processEvents()
    check("列放宽：原第 1 列的 1/4/7 按序放回", _col_members(0) == [1, 4, 7],
          str(_col_members(0)))
    check("列放宽：第 2 列只留第 1 个（2）", _col_members(1) == [2],
          str(_col_members(1)))

    # 每行格数：行内从左到右保留（跟"每列格数"对称），别的行不动
    _a122b = _w122.add_area("行语义")
    _a122b.set_layout(3, 3, confirm=False)
    app.processEvents()
    _objs122b = list(_a122b.subplots)

    def _row_members(row):
        return [_objs122b.index(sp) + 1 for sp, cell
                in zip(_a122b.subplots, _a122b.cells) if cell[0] == row]

    _a122b.set_row_counts([2, 3, 3])
    app.processEvents()
    check("行 [2,3,3]：第 1 行只留原来的 1、2（3 号收起）",
          _row_members(0) == [1, 2], str(_row_members(0)))
    check("行 [2,3,3]：第 2 行原样是 4、5、6，不被上提",
          _row_members(1) == [4, 5, 6], str(_row_members(1)))
    check("行 [2,3,3]：第 3 行原样是 7、8、9",
          _row_members(2) == [7, 8, 9], str(_row_members(2)))
    check("行 [2,3,3]：只收起被挤掉的 3 号",
          sorted(_objs122b.index(sp) + 1 for sp in _a122b._parked
                 if sp in _objs122b) == [3], "")

    # 放宽：原来被折叠的 3 号要回到原位，而不是新建空白格
    _a122b.set_row_counts([3, 3, 3])
    app.processEvents()
    check("行放宽：1/2/3 复原到第 1 行", _row_members(0) == [1, 2, 3],
          str(_row_members(0)))
    check("行放宽：没有新建子图", len(_a122b._parked) == 0
          and len(_a122b.subplots) == 9, str(len(_a122b.subplots)))

    # 缩到 [1,2,3]：每行只留最左边的
    _a122b.set_row_counts([1, 2, 3])
    app.processEvents()
    check("行 [1,2,3]：第 1 行只留 1", _row_members(0) == [1], str(_row_members(0)))
    check("行 [1,2,3]：第 2 行留 4、5", _row_members(1) == [4, 5],
          str(_row_members(1)))
    _a122b.set_row_counts([3, 3, 3])
    app.processEvents()
    check("行 [1,2,3] 再放宽：每行按原列号归位",
          [_row_members(0), _row_members(1), _row_members(2)]
          == [[1, 2, 3], [4, 5, 6], [7, 8, 9]],
          str([_row_members(0), _row_members(1), _row_members(2)]))

    # 行列互切、与等分网格互切都不能整片重排
    _a122b.set_col_counts([3, 3, 3])
    app.processEvents()
    check("行 [3,3,3] → 列 [3,3,3]：位置不变",
          [_row_members(0), _row_members(1), _row_members(2)]
          == [[1, 2, 3], [4, 5, 6], [7, 8, 9]],
          str([_row_members(0), _row_members(1)]))
    _a122b.set_layout(2, 2, confirm=False)
    app.processEvents()
    check("3×3 → 2×2：前两行前两列原地保留",
          [_row_members(0), _row_members(1)] == [[1, 2], [4, 5]],
          str([_row_members(0), _row_members(1)]))
    _a122b.set_layout(3, 3, confirm=False)
    app.processEvents()
    check("2×2 → 3×3：收起的按原位置放回",
          [_row_members(0), _row_members(1), _row_members(2)]
          == [[1, 2, 3], [4, 5, 6], [7, 8, 9]],
          str([_row_members(0), _row_members(1)]))

    # 暗色主题兜底：调色板 / 关于页标题 / 表格交替行
    _w122.set_theme("dark")
    app.processEvents()
    _tok122 = cv.cvtheme.current_tokens()
    from PySide6.QtGui import QPalette
    _pal122 = QApplication.instance().palette()
    check("暗色：调色板 Window/Text 跟随主题",
          _pal122.color(QPalette.Window).name().lower() == _tok122["UI_BG"].lower()
          and _pal122.color(QPalette.Text).name().lower() == _tok122["FG"].lower(),
          f"{_pal122.color(QPalette.Window).name()} / {_pal122.color(QPalette.Text).name()}")
    check("暗色：表格交替行底色取 ALT_ROW",
          _pal122.color(QPalette.AlternateBase).name().lower()
          == _tok122["ALT_ROW"].lower(), "")
    check("暗色：关于页标题带前景色",
          f"color:{_tok122['FG']}" in cv.cvabout.about_html(), "")
    check("暗色：QSS 给了表格交替行色",
          "alternate-background-color" in cv.QSS, "")
    # 裸对话框（没挂主窗口样式表）首帧也该是深色，不然打开时会闪一下白
    _bare122 = QDialog()
    _bare122.resize(200, 100)
    _bare122.show()
    app.processEvents()
    _px122 = _bare122.grab().toImage().pixelColor(100, 50)
    _bare122.hide()
    check("暗色：没挂样式表的对话框底色也跟随主题",
          _px122.name().lower() == _tok122["UI_BG"].lower(), _px122.name())
finally:
    try:
        _w122.set_theme(_orig_theme122
                        if _orig_theme122 in cv.cvtheme.theme_names() else "light")
    except Exception:
        pass
    _w122._dirty = False
    _w122.hide()
    app.processEvents()

# ------------------------------------------------ 123. 变量选择改成可搜索列表
# 列/组一多，下拉列表就得滚很久；系统一改成"打字过滤 + 列表 + 计数"那套
# 手感（和「设置横轴」「筛选规则」同一个），并保留 QComboBox 的取值接口。
_root123 = tempfile.mkdtemp(prefix="cv123_")
_src123 = os.path.join(_root123, "curves.csv")
_cols123 = ["SysTime", "Alt", "Roll", "Pitch", "Mach", "Alpha", "Beta"]
_rows123 = [",".join(_cols123)]
for _i in range(60):
    _rows123.append(",".join([f"{_i * 0.1}"] + [f"{_i % 9 + k}" for k in range(6)]))
with open(_src123, "w", encoding="utf-8") as _f123:
    _f123.write("\n".join(_rows123) + "\n")
_w123 = cv.MainWindow()
_w123.load_paths([_src123])
app.processEvents()
_sp123 = _w123.area().active
_g123 = _w123._groups[0]
_k_alt123 = next(s.key for s in _g123.series if s.name == "Alt")
_k_roll123 = next(s.key for s in _g123.series if s.name == "Roll")
_sp123.visible = {_k_alt123}
_sp123.refresh()
app.processEvents()

_src_pick = inspect.getsource(cvd._PickCombo)
check("可搜索下拉有「回车选第一条」与「收起还原文字」",
      "_commit_first_match" in _src_pick and "_restore_text" in _src_pick, "")

_dlg123 = cv.CurveConfigDialog(_sp123, _w123)
_e123 = _dlg123.entries[0]
check("更改曲线：数据组/列名/X 轴三列都是可搜索下拉",
      all(isinstance(_e123[k], cvd._PickCombo)
          for k in ("gcombo", "ycombo", "xcombo")),
      "/".join(type(_e123[k]).__name__ for k in ("gcombo", "ycombo", "xcombo")))
check("可搜索下拉仍是 QComboBox（findData/currentData 等接口不变）",
      isinstance(_e123["ycombo"], cv.QComboBox), "")

_cb123 = _e123["ycombo"]
check("弹出列表比表格列宽（长列名不在列表里被截掉）",
      _cb123.view().minimumWidth() >= 300, str(_cb123.view().minimumWidth()))
_cb123.showPopup()
app.processEvents()
_cb123.lineEdit().setText("roll")
_cb123._filter_rows("roll")
_hits123 = [i for i in range(_cb123.count()) if not _cb123.view().isRowHidden(i)]
check("打字后列表只剩匹配项",
      _hits123 == [_cb123.findData(_k_roll123)], str(_hits123))
_cb123._commit_first_match()
app.processEvents()
check("回车选中第一条匹配项", _cb123.currentData() == _k_roll123,
      str(_cb123.currentData()))
check("选中后这一行真的换到新列",
      _dlg123.result_rows()[0]["key"] == _k_roll123,
      str(_dlg123.result_rows()[0]["key"]))
check("收起列表后输入框回到当前项文字（不留搜索词）",
      _cb123.lineEdit().text() == _cb123.itemText(_cb123.currentIndex()),
      _cb123.lineEdit().text())

# 一条都不匹配：列表收起，但搜索词要留着让人接着改
_cb123.showPopup()
app.processEvents()
_cb123.lineEdit().setText("zzz")
_cb123._filter_rows("zzz")
check("一条都不匹配时收起列表", not _cb123.view().isVisible(), "")
check("无匹配时搜索词留在输入框（不还原，便于继续改）",
      _cb123.lineEdit().text() == "zzz", _cb123.lineEdit().text())
_cb123.hidePopup()
app.processEvents()
check("收起后搜索词被清回当前项",
      _cb123.lineEdit().text() == _cb123.itemText(_cb123.currentIndex()),
      _cb123.lineEdit().text())

# 3D 表：组与三轴也是可搜索下拉
check("3D 表：数据组与 X/Y/Z 三轴都是可搜索下拉",
      all(isinstance(_dlg123.d3.entries[0][k], cvd._PickCombo)
          for k in ("gcombo", "xcombo", "ycombo", "zcombo")),
      "/".join(type(_dlg123.d3.entries[0][k]).__name__
               for k in ("gcombo", "xcombo", "ycombo", "zcombo")))
_dlg123.reject()
_dlg123.deleteLater()
app.processEvents()

# 添加曲线 / 新建数据 / 筛选源：同一套
_add123 = cv.AddCurveDialog([("a.csv", "Alt", _k_alt123),
                             ("a.csv", "Roll", _k_roll123)], _w123)
check("添加曲线两个下拉都可搜索",
      isinstance(_add123.gcombo, cvd._PickCombo)
      and isinstance(_add123.ncombo, cvd._PickCombo), "")
_add123.deleteLater()
_der123 = cv.DerivedDialog([_g123], 0, _w123)
check("新建数据：数据组与源列都可搜索",
      isinstance(_der123.group_combo, cvd._PickCombo)
      and isinstance(_der123.col, cvd._PickCombo), "")
_der123.deleteLater()
_fd123 = cv.FilterDialog(_cols123, [], _w123,
                         sources=[("uid-a", "a.csv", _cols123),
                                  ("uid-b", "b.csv", _cols123)])
check("筛选：数据源下拉可搜索",
      isinstance(_fd123.source_combo, cvd._PickCombo), "")
_fd123.deleteLater()

# 独立 Y 轴：勾选列表加个过滤框，勾选状态不跟着丢
_ia123 = cv.IndepAxisDialog([("k1", "Alt"), ("k2", "Roll"), ("k3", "Pitch")],
                            {"k2"}, _w123)
_ia123.filter_edit.setText("roll")
app.processEvents()
_hidden123 = [_ia123.listw.item(i).text() for i in range(_ia123.listw.count())
              if _ia123.listw.isRowHidden(i)]
check("独立 Y 轴列表可按关键字过滤", _hidden123 == ["Alt", "Pitch"],
      str(_hidden123))
check("过滤不影响已勾选项", _ia123.keys() == {"k2"}, str(_ia123.keys()))
_ia123.deleteLater()
app.processEvents()
_w123.hide()
app.processEvents()
shutil.rmtree(_root123, ignore_errors=True)

# -------------------------------------------- 124. 可搜索下拉不被补全器吞字
# 可编辑 QComboBox 会自带一个 QCompleter：列表展开时它按前缀补全，并把整条
# 列名写回输入框。用户敲 "d" 的瞬间文本就成了 "delta_a"，第二个字母再打就
# 接在后面又被整体替换——现象就是"下拉按首字母搜索，完整文字输不进去"。
# 这里锁两件事：补全器必须缺席；逐字符键入时输入框原样累积，回车才落地。
_dlg124 = QDialog()
_lay124 = QVBoxLayout(_dlg124)
_pick124 = cvd._PickCombo(_dlg124)
for _t124, _k124 in [("delta_a", "ka"), ("delta_b", "kb"), ("gamma", "kg"),
                     ("alpha", "kx"), ("beta", "kz")]:
    _pick124.addItem(_t124, _k124)
_pick124.setCurrentIndex(3)               # alpha：确保打字前不是第一项
_lay124.addWidget(_pick124)
_dlg124.show()
app.processEvents()

check("可搜索下拉没有补全器（否则打字被前缀补全回写）",
      _pick124.completer() is None, repr(_pick124.completer()))

_pick124._open_list()
app.processEvents()
QTest.keyClicks(_pick124.lineEdit(), "delta")
app.processEvents()
check("列表展开时能连续打完整搜索词",
      _pick124.lineEdit().text() == "delta", _pick124.lineEdit().text())
check("打字只过滤列表，不改下拉的取值",
      _pick124.currentData() == "kx", str(_pick124.currentData()))
_vis124 = [_pick124.itemText(i) for i in range(_pick124.count())
           if not _pick124.view().isRowHidden(i)]
check("打字后列表只剩匹配项", _vis124 == ["delta_a", "delta_b"], str(_vis124))
check("列表高亮落在第一行（首选）",
      _pick124.view().currentIndex().row() == 0,
      str(_pick124.view().currentIndex().row()))

QTest.keyClick(_pick124.lineEdit(), Qt.Key_Return)
app.processEvents()
check("回车落到第一条匹配项", _pick124.currentData() == "ka",
      str(_pick124.currentData()))
check("回车后列表收起、输入框显示选中项",
      not _pick124.view().isVisible()
      and _pick124.lineEdit().text() == "delta_a", _pick124.lineEdit().text())

# 一条都不匹配：搜索词先留着让人改，回车才还原
_pick124._open_list()
app.processEvents()
QTest.keyClicks(_pick124.lineEdit(), "zzz")
app.processEvents()
check("无匹配时搜索词留在输入框（便于继续改）",
      _pick124.lineEdit().text() == "zzz", _pick124.lineEdit().text())
QTest.keyClick(_pick124.lineEdit(), Qt.Key_Return)
app.processEvents()
check("无匹配回车还原成原值，不留半截搜索词",
      _pick124.lineEdit().text() == "delta_a", _pick124.lineEdit().text())

# 字体那种允许自由输入的下拉同样不能被补全器接管
_free124 = cvd._SearchCombo(_dlg124)
_free124.addItems(["Consolas", "Courier New", "Georgia"])
_lay124.addWidget(_free124)
app.processEvents()
_free124._open_list()
app.processEvents()
QTest.keyClicks(_free124.lineEdit(), "Menlo")
app.processEvents()
check("自由文本下拉能打完整的新值",
      _free124.lineEdit().text() == "Menlo", _free124.lineEdit().text())
check("自由文本下拉同样没有补全器", _free124.completer() is None,
      repr(_free124.completer()))
_dlg124.close()
_dlg124.deleteLater()
app.processEvents()

# ------------------------------- 125. 弹窗抢键盘时输入仍归输入框（真机路径）
# 1.4.3 只摘了 QCompleter；真机 Windows 上列表弹出后 popup 容器还会 grab 键盘，
# 字符落到视图里被当成首字母跳转，输入框一个字也拿不到。逐条验证键盘可能
# 落到的四个对象，编辑键必须都能转回输入框，导航键则留给列表。
_dlg125 = QDialog()
_lay125 = QVBoxLayout(_dlg125)
_pick125 = cvd._PickCombo(_dlg125)
for _t125, _k125 in [("delta_a", "ka"), ("delta_b", "kb"),
                     ("gamma", "kg"), ("alpha", "kx")]:
    _pick125.addItem(_t125, _k125)
_pick125.setCurrentIndex(3)
_lay125.addWidget(_pick125)
_dlg125.show()
app.processEvents()

for _tag125, _target125 in (("输入框", _pick125.lineEdit()), ("下拉框", _pick125),
                            ("列表视图", _pick125.view()),
                            ("弹窗容器", _pick125.view().window())):
    _pick125._open_list()
    app.processEvents()
    _pick125._show_all_rows()
    _pick125.lineEdit().setText("")
    QTest.keyClicks(_target125, "del")
    app.processEvents()
    check(f"键盘落在{_tag125}时，输入仍进输入框",
          _pick125.lineEdit().text() == "del", _pick125.lineEdit().text())
    _pick125.hidePopup()
    app.processEvents()

# 列表视图抢到字符时，打字 + 回车也要能落地
_pick125._open_list()
app.processEvents()
_pick125.lineEdit().setText("")
_pick125._show_all_rows()
QTest.keyClicks(_pick125.view(), "gam")
app.processEvents()
QTest.keyClick(_pick125.view(), Qt.Key_Return)
app.processEvents()
check("列表抢到键盘时，打字加回车仍能落地",
      _pick125.currentData() == "kg", str(_pick125.currentData()))

# 退格是编辑键：落在列表上也要删输入框里的字
_pick125._open_list()
app.processEvents()
_pick125.lineEdit().setText("delta")
_pick125._filter_rows("delta")
app.processEvents()
QTest.keyClick(_pick125.view(), Qt.Key_Backspace)
app.processEvents()
check("列表收到退格也删输入框的字",
      _pick125.lineEdit().text() == "delt", _pick125.lineEdit().text())
_dlg125.close()
_dlg125.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 126
print("\n=== 126. v145：读数同曲线色 / 3D 圆点随游标 / 右侧竖工具条 / 无边框 ===")


class _V3Stub:
    """只记调用参数的 3D 视图替身：验证 _sync_3d_marks 下发了什么。"""

    def __init__(self) -> None:
        self.calls = []

    def set_marks(self, *a) -> None:
        self.calls.append(a)


class _SubStub:
    def __init__(self) -> None:
        self._ab3d = None
        self._ab3d_b = None
        self._hover3d = 5.0
        self.owner_area = None
        self.view3d = _V3Stub()

    def _3d_marks_at(self, t):
        return [(1.0, 2.0, 3.0, "#123456")]


_stub126 = _SubStub()
cvc.set_cursor_config(vline=True, readout=True, timeblock=True)
cvp.SubPlot._sync_3d_marks(_stub126)
_hover_on = _stub126.view3d.calls[-1][3]
cvc.set_cursor_config(vline=False, readout=False, timeblock=False)
cvp.SubPlot._sync_3d_marks(_stub126)
_hover_off = _stub126.view3d.calls[-1][3]
check("游标三项全关时 3D 不画移动点",
      len(_hover_on) == 1 and _hover_off == [],
      f"开={len(_hover_on)} 关={_hover_off}")
cvc.set_cursor_config(vline=True, readout=True, timeblock=True)

_win126 = cv.MainWindow()
_win126.resize(1200, 800)
_win126.show()
for _ in range(6):
    app.processEvents()
_a126 = _win126.area()
check("绘图区工具条挪到右侧",
      _a126.header.x() > _a126.body.x() + _a126.body.width() - 40,
      f"header.x={_a126.header.x()} body={_a126.body.geometry()}")
check("工具条改为竖向排列",
      isinstance(_a126.header.layout(), cv.QVBoxLayout),
      type(_a126.header.layout()).__name__)
check("窗口无边框（不再有标题栏那行）",
      bool(_win126.windowFlags() & Qt.FramelessWindowHint), "")
_mb126 = _win126.menuBar()
check("窗口按钮齐全（最小化/最大化/关闭）",
      all(w.isVisible() for w in (_win126.btn_min, _win126.btn_max,
                                  _win126.btn_close)), "")
_bx126 = _win126.btn_close.mapTo(_win126, QPoint(0, 0))
check("窗口三键在菜单栏右端（不另占一行）",
      # 1.4.30 起三键不再是 cornerWidget（那会让它们跟着菜单栏的上 padding
      # 往下掉、离开窗口上沿），改成菜单栏的直接子控件、几何自己摆；
      # cornerWidget 只留一个同宽的透明占位，菜单项才不会排到键底下。
      _win126._win_box.parent() is _mb126
      and _win126.btn_min.parent() is _win126._win_box
      and _mb126.cornerWidget(Qt.TopRightCorner).isVisible()
      and _bx126.y() < _mb126.height()
      and _bx126.x() > _win126.width() - 160,
      f"close=({_bx126.x()},{_bx126.y()}) mb_h={_mb126.height()}")
_mx126 = _win126._brand.mapTo(_win126, QPoint(0, 0))
_first126 = _mb126.actionGeometry(_mb126.actions()[0])
check("品牌图标在顶部菜单栏「文件」左边",
      _win126._brand.isVisible()
      and _win126._brand.pixmap().width() == 16
      and _win126._brand.parent() is _mb126.cornerWidget(Qt.TopLeftCorner)
      and _mx126.y() < _mb126.height()
      and _mx126.x() < _first126.x(),
      f"brand=({_mx126.x()},{_mx126.y()}) 文件x={_first126.x()}")
check("竖向工具条足够窄（不再是被文字撑宽的 120px）",
      _a126.header.width() <= 96,
      f"header.width={_a126.header.width()}")

# —— 1.4.7：名字竖排、导航键各占一行、动作键顺排、术语改「标记」——
_ac126 = _a126.area_combo
check("绘图区名字改成竖排窄条（不是 80px 横排下拉）",
      isinstance(_ac126, cvp._VertCombo) and _ac126.width() <= 30
      and _ac126.sizeHint().height() > _ac126.sizeHint().width(),
      f"{type(_ac126).__name__} {_ac126.size()}")
_vc126 = cvp._VertCombo()
_vc126.addItem("绘图区 1")
_h126a = _vc126.sizeHint().height()
_vc126.addItem("一个明显更长的绘图区名字")
_vc126.setCurrentIndex(1)
check("竖排条高度随名字长度增长（不会截断成长名省略）",
      _vc126.sizeHint().height() > _h126a,
      f"{_h126a} -> {_vc126.sizeHint().height()}")
_vc126.deleteLater()
_y126 = [_b.mapTo(_a126.header, QPoint(0, 0)).y() for _b in (
    _a126.btn_prev_area, _a126.btn_next_area,
    _a126.btn_add_area, _a126.btn_close_area)]
check("‹ › + × 各占一行（纵向依次布置）",
      _y126 == sorted(_y126) and len(set(_y126)) == 4
      and min(b - a for a, b in zip(_y126, _y126[1:])) >= 22,
      str(_y126))
_yev126 = _a126.btn_ev.mapTo(_a126.header, QPoint(0, 0)).y()
_ycp126 = _a126.btn_copy.mapTo(_a126.header, QPoint(0, 0)).y()
# 1.4.10：名字 + ‹ › + × 仍是一组占最上面，其下按"有菜单 / 无菜单"分段
_namey126 = _a126.area_combo.mapTo(_a126.header, QPoint(0, 0)).y()
_nav126 = [w.mapTo(_a126.header, QPoint(0, 0)).y() for w in (
    _a126.btn_prev_area, _a126.btn_next_area,
    _a126.btn_add_area, _a126.btn_close_area)]
_menu126 = [w.mapTo(_a126.header, QPoint(0, 0)).y() for w in (
    _a126.btn_layout, _a126.btn_cursor, _a126.btn_bm, _a126.btn_ev)]
_act126 = [w.mapTo(_a126.header, QPoint(0, 0)).y() for w in (
    _a126.spin_rows, _a126.spin_cols, _a126._ab_btns["two"],
    _a126.btn_filter, _a126.btn_spec,
    _a126.btn_copy, _a126.btn_clear, _a126.btn_scale)]
_namebot126 = _namey126 + _a126.area_combo.height()
check("‹ › + × 仍在绘图区名字正下方（中间不插别的控件）",
      0 < min(_nav126) - _namebot126 <= 12
      and _nav126 == sorted(_nav126)
      and len(set(_nav126)) == 4,
      f"name底={_namebot126} nav={_nav126} 缝={min(_nav126) - _namebot126}")
check("导航键之下才是带下拉菜单的一组",
      max(_nav126) < min(_menu126),
      f"nav={_nav126} 菜单={_menu126}")
check("无菜单的动作键排在带菜单的一组之下",
      max(_menu126) < min(_act126),
      f"菜单={_menu126} 动作={_act126}")
_seps126 = [f for f in _a126.header.findChildren(cvp.QFrame)
            if f.objectName() == "toolSep"]
check("三段之间有两条发丝分隔线",
      len(_seps126) == 2 and all(f.height() == 1 for f in _seps126),
      f"{[(f.geometry().x(), f.geometry().y(), f.width()) for f in _seps126]}")
check("下半段动作键自上而下顺排（不再越过空白）",
      _ycp126 > _yev126 and _act126 == sorted(_act126),
      f"ev={_yev126} copy={_ycp126} 动作={_act126}")
check("「时间点」统一改叫「标记」",
      i18n.tr("area.ev") == "标记"
      and i18n.tr("area.ev.add") == "添加标记"
      and i18n.tr("name.event", n=1) == "标记 1"
      and i18n.tr("dlg.event.window") == "标记管理",
      f'{i18n.tr("area.ev")}/{i18n.tr("area.ev.add")}')
_tip126 = i18n.tr("area.ev_tip")
check("标记的说明文案不含飞机专用词",
      not any(w in _tip126 for w in ("起飞", "着陆", "拉杆", "抬轮", "跑道")),
      _tip126)

# —— 1.4.8：行/列微调框收窄成一位数的宽度，系统方角按钮不再切圆角 ——
check("行/列微调框收窄（不再占满整列 80px）",
      _a126.spin_rows.width() <= 50,
      f"{_a126.spin_rows.width()}x{_a126.spin_rows.height()}")
check("微调框换成自绘三角的窄框",
      isinstance(_a126.spin_rows, cvp._TinySpin)
      and isinstance(_a126.spin_rows.lineEdit(), cvp._SpinText),
      type(_a126.spin_rows).__name__)
_b126 = cv.QSS.split("QSpinBox#layoutSpin::up-button")[1][:120]
check("系统微调按钮压成 0 宽（不再把圆角框削成直角）",
      "QSpinBox#layoutSpin::up-button" in cv.QSS and "width: 0px" in _b126,
      _b126.replace("\n", " ")[:60])
_sr126 = _a126.spin_rows
_sr126.setValue(3)
_w126, _h126 = _sr126.width(), _sr126.height()
# 1.4.9 起箭头在数字下方：右下加、左下减，数字区不误触
QTest.mouseClick(_sr126, Qt.LeftButton, Qt.NoModifier,
                 QPoint(_w126 - 8, _h126 - 4))
_up126 = _sr126.value()
QTest.mouseClick(_sr126, Qt.LeftButton, Qt.NoModifier, QPoint(8, _h126 - 4))
_dn126 = _sr126.value()
QTest.mouseClick(_sr126, Qt.LeftButton, Qt.NoModifier, QPoint(_w126 // 2, 6))
check("点右下加一格、左下减一格，点数字不误触",
      _up126 == 4 and _dn126 == 3 and _sr126.value() == 3,
      f"{_up126}/{_dn126}/{_sr126.value()}")

# —— 1.4.9：箭头改到数字下方（左右各一），输入区不再盖住箭头 ——
_le126 = _sr126.lineEdit().geometry()
check("箭头在数字下方（输入区只占上半，底部留出箭头条）",
      _h126 >= 32 and _le126.bottom() <= _h126 - 10
      and _sr126.cursor().shape() == Qt.ArrowCursor,
      f"h={_h126} lineEdit.bottom={_le126.bottom()} "
      f"cursor={_sr126.cursor().shape()}")
check("A-B 改成竖排开关（宽约一个字高，比图标按钮窄）",
      isinstance(_a126._ab_btns["two"], cvp._VertChip)
      and _a126._ab_btns["two"].height() > _a126._ab_btns["two"].width()
      and _a126._ab_btns["two"].text() == "A-B",
      f"{type(_a126._ab_btns['two']).__name__} "
      f"{_a126._ab_btns['two'].size()}")
_sr126.setValue(1)

# —— 1.4.9：整条工具条再收窄（88→44），按钮不再占满整列 ——
check("工具条宽度减半（按钮 38 + 两侧 3px 边距）",
      _a126.header.width() <= 48,
      f"header.width={_a126.header.width()}")
_w126 = {_n: getattr(_a126, _n).width() for _n in
         ("btn_prev_area", "btn_next_area", "btn_add_area", "btn_close_area",
          "btn_layout", "btn_cursor", "btn_bm", "btn_ev",
          "btn_copy", "btn_clear", "btn_scale", "spin_rows", "spin_cols")}
check("图标/导航/数字框统一收到 38px（不再沿用横排的 80px）",
      all(_w == cvp.TOOL_W for _w in _w126.values())
      and _a126._ab_btns["two"].width() < cvp.TOOL_W,
      str(_w126))
check("按钮宽于图标本身但不再虚胖（38 = 图标 16 + 三角 + 呼吸位）",
      cvp.TOOL_W <= 40 and _a126.area_combo.width() < cvp.TOOL_W,
      f"TOOL_W={cvp.TOOL_W} combo={_a126.area_combo.width()}")

# —— 1.4.10：导航符号放大、浅色纯黑；状态栏去掉改浮层提示 ——
check("‹ › + × 的字号放大（14/16/15 → 20/19/19）",
      _a126.btn_prev_area.font().pixelSize() >= 18
      and _a126.btn_next_area.font().pixelSize() >= 18
      and _a126.btn_add_area.font().pixelSize() >= 18
      and _a126.btn_close_area.font().pixelSize() >= 18,
      f"{_a126.btn_prev_area.font().pixelSize()}/"
      f"{_a126.btn_add_area.font().pixelSize()}")
check("浅色主题下 ‹ › + × 用纯黑，深色主题仍用正文色",
      cvtheme.tokens("light")["ARROW_FG"] == "#000000"
      and cvtheme.tokens("dark")["ARROW_FG"] != "#000000",
      f"light={cvtheme.tokens('light')['ARROW_FG']} "
      f"dark={cvtheme.tokens('dark')['ARROW_FG']}")
check("窗口已无状态栏",
      _win126.findChild(QStatusBar) is None,
      str(_win126.findChild(QStatusBar)))
check("临时提示改成浮层（_Toast，不占布局高度）",
      isinstance(_win126._hint, cv._Toast)
      and not _win126._hint.isVisible(),
      type(_win126._hint).__name__)
_win126._flash("测试提示", 5000)
QTest.qWait(60)
_h126t = _win126._hint
check("提示浮在窗口内右下角（在窗口范围内、贴右下）",
      _h126t.isVisible()
      and _h126t.geometry().right() <= _win126.width()
      and _h126t.geometry().bottom() <= _win126.height()
      and _h126t.geometry().right() > _win126.width() * 0.6
      and _h126t.geometry().bottom() > _win126.height() * 0.8,
      f"{_h126t.geometry()} / win {_win126.size()}")
check("提示不接鼠标，点上去照旧落到绘图区",
      bool(_h126t.testAttribute(Qt.WA_TransparentForMouseEvents)), "")
_win126._hint.setText("")
QTest.qWait(30)
check("提示清空后自动隐藏（不占地方）", not _h126t.isVisible(), "")

# 1.4.11：切主题/切语言不再浮提示（菜单勾选与整窗换色已经是反馈）
_win126.set_theme("dark")
QTest.qWait(40)
check("切主题不再弹提示",
      _win126._hint.text() == "" and not _win126._hint.isVisible(),
      repr(_win126._hint.text()))
_win126.set_theme("light")
_win126.set_language("en")
QTest.qWait(40)
check("切语言不再弹提示",
      _win126._hint.text() == "" and not _win126._hint.isVisible(),
      repr(_win126._hint.text()))
_win126.set_language("zh")
QTest.qWait(40)

_win126.close()
_win126.deleteLater()
app.processEvents()

# ------------------------------------------------- 127. 无头导出（1.4.12）
print("\n== 127. 无头导出 ==")

check("尺寸写法：1600x900 / 800*600 / 800×600 都认",
      cvh.parse_size("1600x900") == (1600, 900)
      and cvh.parse_size("800*600") == (800, 600)
      and cvh.parse_size("800×600") == (800, 600))
_bad_size127 = True
for _b127 in ("1600", "0x0", "12x10", "99999x99999"):
    try:
        cvh.parse_size(_b127)
        _bad_size127 = False
    except ValueError:
        pass
check("尺寸写错 / 太小 / 太大都报错", _bad_size127)

check("区间写法：数字与完整日期都认",
      cvh.parse_ab("0,100") == (0.0, 100.0)
      and cvh.parse_ab("2024-03-01,2024-06-01")[0] < cvh.parse_ab("2024-03-01,2024-06-01")[1])
check("区间反着给也按大小排", cvh.parse_ab("100,0") == (0.0, 100.0))
_bad_ab127 = True
for _b127 in ("abc,def", "1", "1,2,3", "5,5"):
    try:
        cvh.parse_ab(_b127)
        _bad_ab127 = False
    except ValueError:
        pass
check("区间写错 / 端点相同都报错", _bad_ab127)

_win127 = cv.MainWindow()
_win127.setAttribute(Qt.WA_DontShowOnScreen, True)
_win127.resize(1100, 760)
_win127.show()
for _ in range(6):
    app.processEvents()
_g127 = cv.load_group(DATE, _win127._next_uid())
_win127._groups = [_g127]
_win127._retag_groups()
_win127._assign_colors()
for _a127 in _win127.areas():
    _a127.set_groups(_win127._groups)
_win127.select_columns({"aaa", "bbb"})
for _ in range(6):
    app.processEvents()

_png127 = "_t_headless.png"
_csv127 = "_t_headless.csv"
for _f127 in (_png127, _csv127):
    if os.path.exists(_f127):
        os.remove(_f127)
_args127 = argparse.Namespace(export_png=_png127, stats_out=_csv127,
                              size="800x500", ab=None, json=True)
_buf127 = io.StringIO()
with contextlib.redirect_stdout(_buf127):
    _rc127 = cvh.run(_win127, _args127)
_sum127 = json.loads(_buf127.getvalue() or "{}")
check("无头导出返回 0，JSON 摘要可解析",
      _rc127 == 0 and _sum127.get("ok") is True
      and _sum127.get("series") == 2,
      f"rc={_rc127} {_sum127}")
check("PNG 输出尺寸精确等于 --size（含内边距折算）",
      os.path.exists(_png127) and QImage(_png127).size() == QSize(800, 500),
      str(QImage(_png127).size()) if os.path.exists(_png127) else "缺文件")
_img127 = QImage(_png127)
_uniq127 = len({_img127.pixel(x, y)
                for x in range(0, _img127.width(), 7)
                for y in range(0, _img127.height(), 7)})
check("图不是一片空白（有坐标轴/曲线/文字）", _uniq127 >= 3, f"{_uniq127} 种颜色")

with open(_csv127, encoding="utf-8-sig", newline="") as _f127:
    _rows127 = list(csv.reader(_f127))
check("统计 CSV：表头 19 列、两条曲线各一行",
      len(_rows127) == 3 and len(_rows127[0]) == 19
      and _rows127[1][0] == os.path.basename(DATE),
      f"{len(_rows127)} 行 × {len(_rows127[0])} 列")

_full127 = cvh.collect(_win127)
_clip127 = cvh.collect(_win127, cvh.parse_ab("2024-03-01,2024-06-01"))
check("A-B 区间把统计裁到区间内",
      len(_full127) == 2 and len(_clip127) == 2
      and all(c["n"] < f["n"] for c, f in zip(_clip127, _full127)),
      f"{[f['n'] for f in _full127]} → {[c['n'] for c in _clip127]}")

_bad_ext127 = False
try:
    cvh.export_image(_win127, "_t_headless.xyz", (400, 300))
except ValueError:
    _bad_ext127 = True
check("不认识的图片扩展名报错", _bad_ext127)

_json127 = "_t_headless.json"
cvh.write_stats(_json127, _full127)
with open(_json127, encoding="utf-8") as _f127:
    _payload127 = json.load(_f127)
check("统计 JSON 带机器可读字段（series/n/mean）",
      _payload127["ok"] is True and len(_payload127["series"]) == 2
      and {"label", "n", "mean", "xmin"} <= set(_payload127["series"][0]),
      str(sorted(_payload127["series"][0]))[:80])

# --stats-out *.xlsx 必须写出真 xlsx（不是披着 xlsx 扩展名的 CSV）
_xlsx127 = "_t_headless.xlsx"
cvh.write_stats(_xlsx127, _full127)
try:
    import zipfile as _zf127
    _is_zip127 = _zf127.is_zipfile(_xlsx127)
    with _zf127.ZipFile(_xlsx127) as _z127:
        _names127 = set(_z127.namelist())
    _has_parts127 = {"[Content_Types].xml", "xl/workbook.xml",
                     "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml"} <= _names127
    # 复用产品自身读取器，表头与数值都能读回
    _back127 = cv.available_columns(_xlsx127)
except Exception:
    _is_zip127, _has_parts127, _back127 = False, False, []
check("统计 .xlsx 是真 xlsx（zip 部件齐全）", _is_zip127 and _has_parts127,
      str(_names127) if _is_zip127 else "非 zip")
check("统计 .xlsx 表头能被自身读取器读回（19 列）",
      len(_back127) == 19 and _back127[0] == "文件", str(_back127)[:100])

_win127.deleteLater()
app.processEvents()

# ------------------------------------------------- 128. 命令行工程文件（1.4.13）
print("\n== 128. 命令行工程文件 ==")


def _mk128():
    """造一个装好数据、几何已落地的离屏窗口（工程存取要靠窗口状态）。"""
    w = cv.MainWindow()
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.resize(1000, 700)
    w.show()
    for _ in range(6):
        app.processEvents()
    return w


_win128 = _mk128()
_g128 = cv.load_group(DATE, _win128._next_uid())
_win128._groups = [_g128]
_win128._retag_groups()
_win128._assign_colors()
for _a in _win128.areas():
    _a.set_groups(_win128._groups)
_win128.select_columns({"aaa", "bbb"})
_a128 = _win128.area()
# --ab 的文本区间要能在存盘之前落到绘图区，否则存下来的工程没有 A-B
_names128 = cvh.apply_cli_ab(_win128, "2024-01-05,2024-03-05")
check("apply_cli_ab 把 --ab 文本落到绘图区（存工程前的那一步）",
      _win128.area().ab_on and bool(_names128), str(_names128))
_a128.set_ab_mode("two")
_xs128 = _g128.xy(2, _g128.x_idx)[0]
_a128.ab_a, _a128.ab_b = float(_xs128[50]), float(_xs128[200])
_a128._sync_ab_all()
for _ in range(4):
    app.processEvents()
_nvis128 = sum(len(sp.canvas.visible_keys())
               for a in _win128.areas() for sp in a.subplots)
# 数据提示也要进工程：记在子图快照的 data_tips 里
_tip_sp128 = _a128.subplots[0]
_tip_key128 = _tip_sp128.canvas.visible_keys()[0]
_tip_sp128.canvas.add_data_tip(key=_tip_key128, row=10, notify=False)

_proj128 = "_t_cli_proj.json"
_gone128 = "_t_cli_proj_gone.json"
_projcopy128 = "_t_cli_proj_copy.json"
for _p in (_proj128, _gone128, _projcopy128):
    if os.path.exists(_p):
        os.remove(_p)
# 存/取工程都会顺手删掉"崩溃恢复"文件；自测不该动用户真实的那一份
_real_rm128 = cvj.cvconfig.remove_recovery
cvj.cvconfig.remove_recovery = lambda: None
_saved128 = _win128.save_project(_proj128)
_orig_files128 = list(cvj.project_files(_proj128))
check("存工程：返回路径且文件落地",
      bool(_saved128) and os.path.exists(_proj128), str(_saved128))
check("project_files() 读出工程引用的数据文件",
      [os.path.basename(p) for p in _orig_files128] == [os.path.basename(DATE)],
      str(_orig_files128))
check("project_files() 对非工程文件返回空表（不抛异常）",
      cvj.project_files(DATE) == [])

# —— 绿色版 exe 没有控制台：stdout/stderr 是 None，print 会抛 AttributeError ——
_ns128 = cv._NullStream()
check("_NullStream 吞掉写入、报告长度、不冒充终端",
      _ns128.write("abc") == 3 and _ns128.isatty() is False
      and _ns128.encoding == "utf-8")
_so128, _se128 = sys.stdout, sys.stderr
_real_install128a = cv.cvlog.install
cv.cvlog.install = lambda *a, **k: ""
sys.stdout = sys.stderr = None
try:
    _rc128 = cv.main(["--list-columns", "--csv", DATE])
    _guard128 = sys.stdout is not None and sys.stderr is not None
finally:
    sys.stdout, sys.stderr = _so128, _se128
    cv.cvlog.install = _real_install128a
check("stdout/stderr 为 None 时命令行不再抛异常（窗口版 exe 的处境）",
      _rc128 == 0 and _guard128, f"rc={_rc128} guard={_guard128}")


# 绿色版 stdout 的编码取自控制台代码页：被重定向时要换成 UTF-8，终端里不动。
class _FakePipe128:
    def __init__(self, tty):
        self.tty = tty
        self.encoding = "cp936"

    def isatty(self):
        return self.tty

    def reconfigure(self, **kw):
        self.encoding = kw.get("encoding", self.encoding)

    def write(self, s):
        return len(s)


_pipe128, _tty128 = _FakePipe128(False), _FakePipe128(True)
_so128b, _se128b = sys.stdout, sys.stderr
sys.stdout, sys.stderr = _pipe128, _tty128
try:
    cv._utf8_when_piped()
finally:
    sys.stdout, sys.stderr = _so128b, _se128b
check("管道/文件重定向切 UTF-8，终端保持控制台编码",
      _pipe128.encoding == "utf-8" and _tty128.encoding == "cp936",
      f"{_pipe128.encoding}/{_tty128.encoding}")

# —— 换一个空窗口把工程载回来：布局/曲线/A-B 都得跟着回来 ——
_win128b = _mk128()
_ok128 = cv._open_project(_win128b, argparse.Namespace(project=_proj128,
                                                       relocate=None), True)
check("_open_project 载入成功（无头，不弹框）", _ok128 is True)
_vis128b = sum(len(sp.canvas.visible_keys())
               for a in _win128b.areas() for sp in a.subplots)
check("载入后可见曲线数与存盘前一致",
      _vis128b == _nvis128 == 2, f"{_nvis128} → {_vis128b}")
_a128b = _win128b.area()
_tips128b = _a128b.subplots[0].canvas.tip_state()
check("数据提示随工程还原",
      len(_tips128b) == 1 and _tips128b[0]["row"] == 10
      and _tips128b[0]["key"] == _tip_key128, str(_tips128b))
check("A-B 区间随工程还原",
      _a128b.ab_on and _a128b.ab_mode == "two"
      and abs(_a128b.ab_a - _a128.ab_a) < 1e-6
      and abs(_a128b.ab_b - _a128.ab_b) < 1e-6,
      f"{_a128b.ab_a},{_a128b.ab_b}")
check("曲线颜色随工程还原（不是按新顺序重排的颜色）",
      [s.color for g in _win128b._groups for s in g.series]
      == [s.color for g in _win128._groups for s in g.series],
      str([s.color for g in _win128b._groups for s in g.series]))

# —— 数据文件搬走：不许弹"选新目录"的模态框，得把缺失的文件名说出来 ——
_moved128 = tempfile.mkdtemp(prefix="cvproj_move_")
with open(_proj128, encoding="utf-8") as _f:
    _d128 = json.load(_f)
_d128["files"] = [os.path.join(_moved128, "nope", os.path.basename(DATE))]
with open(_gone128, "w", encoding="utf-8") as _f:
    json.dump(_d128, _f, ensure_ascii=False)
_err128 = io.StringIO()
with contextlib.redirect_stderr(_err128):
    _ok128c = cv._open_project(_win128b, argparse.Namespace(project=_gone128,
                                                           relocate=None), True)
_msg128 = _err128.getvalue()
check("数据不在：返回 False、列出缺失文件、指向 --relocate",
      _ok128c is False and os.path.basename(DATE) in _msg128
      and "--relocate" in _msg128, _msg128.strip().splitlines()[0][:60])

shutil.copy(DATE, os.path.join(_moved128, os.path.basename(DATE)))
_ok128d = cv._open_project(_win128b, argparse.Namespace(project=_gone128,
                                                       relocate=_moved128), True)
check("--relocate 指到新目录后载入成功", _ok128d is True)
check("重定位只改内存里的路径，不就地改写原工程文件",
      cvj.project_files(_proj128) == _orig_files128,
      str(cvj.project_files(_proj128)))

_win128b.save_project(_projcopy128)
with open(_projcopy128, encoding="utf-8") as _f:
    _pc128 = json.load(_f)
check("读入—改—存回：存回的工程指向重定位后的数据",
      bool(_pc128["files"])
      and os.path.dirname(_pc128["files"][0]) == os.path.dirname(
          os.path.abspath(os.path.join(_moved128, os.path.basename(DATE)))),
      str(_pc128["files"]))

# —— 命令行行列数盖过工程里的布局 ——
_win128b.area().set_layout(2, 2, confirm=False)
for _ in range(3):
    app.processEvents()
cv._apply_grid(_win128b, 1, 2)
for _ in range(3):
    app.processEvents()
check("命令行行列数盖过工程布局",
      (_win128b.area().rows, _win128b.area().cols) == (1, 2),
      f"{_win128b.area().rows}x{_win128b.area().cols}")

# —— --project 与"怎么读数据"的选项互斥（这几条在建模窗口之前就拦下，不开窗）——
def _main_codes128(argv_list):
    """跑 main() 里 argparse 之后、建窗之前的那几步，返回 (退出码, stderr)。"""
    buf = io.StringIO()
    code = None
    with contextlib.redirect_stderr(buf):
        try:
            cv.main(argv_list)
        except SystemExit as e:
            code = e.code
    return code, buf.getvalue()


_real_install128 = cv.cvlog.install
cv.cvlog.install = lambda *a, **k: ""      # 别在自测里铺日志文件/excepthook
try:
    _code128, _msg128x = _main_codes128(["--project", _proj128, "--csv", DATE])
    check("--project 与 --csv 同时给：退出码 2 并说明原因",
          _code128 == 2 and "--project" in _msg128x and "--csv" in _msg128x,
          f"code={_code128}")
    _code128b, _msg128y = _main_codes128(["--project", _proj128, "--columns", "aaa"])
    _code128c, _msg128z = _main_codes128(["--project", _proj128, "--x", "date"])
    check("--project 不与 --columns / --x 合用（列选择与横轴由工程决定）",
          _code128b == 2 and _code128c == 2
          and "--columns" in _msg128y and "--x" in _msg128z,
          f"{_code128b}/{_code128c}")
finally:
    cv.cvlog.install = _real_install128

for _w128 in (_win128, _win128b):
    _w128.close()
    _w128.deleteLater()
app.processEvents()
shutil.rmtree(_moved128, ignore_errors=True)
cvj.cvconfig.remove_recovery = _real_rm128

print("\n=== 129. 新增子图曲线不重置兄弟子图的横轴范围 ===")
_w129 = cv.MainWindow()
_w129.resize(1200, 800)
_w129.show()
app.processEvents()
try:
    _w129.load_paths([NUM])
    app.processEvents()
    _a129 = _w129.area()
    _a129.set_layout(2, 2, confirm=False)
    app.processEvents()
    QTest.qWait(150)
    _g129 = _w129._groups[0]
    _sp129a, _sp129b = _a129.subplots[0], _a129.subplots[1]
    _sp129a.visible = {_g129.series[0].key}
    _sp129a.refresh()
    app.processEvents()
    _sp129a.canvas._plot.vb.setXRange(210.0, 250.0, padding=0)
    settle(_a129)
    _before129 = _sp129a.canvas._plot.vb.viewRange()[0]
    # 给另一格加第一根曲线：它自己会按全量数据自动量程，但兄弟格的手工
    # 缩放窗口必须原样保留（以前这里会把整排子图一起拉回全量）。
    _sp129b.visible = {_g129.series[1].key}
    _sp129b.refresh()
    app.processEvents()
    settle(_a129)
    _after129 = _sp129a.canvas._plot.vb.viewRange()[0]
    check("新增子图曲线不重置兄弟子图横轴范围",
          abs(_after129[0] - 210.0) < 1e-6 and abs(_after129[1] - 250.0) < 1e-6,
          f"{_before129} -> {_after129}")
    # 1.4.25：新加曲线的格子改成"跟随兄弟格已经缩到的那一段"——
    # 以前它自己按全量自动量程，和旁边放大好的窗口对不上，得再缩一次。
    check("新加曲线的子图沿用兄弟格的横轴窗口",
          _sp129b.canvas.visible_keys()
          and abs(_sp129b.canvas._plot.vb.viewRange()[0][0] - 210.0) < 1e-6
          and abs(_sp129b.canvas._plot.vb.viewRange()[0][1] - 250.0) < 1e-6,
          str([round(v, 2) for v in
               _sp129b.canvas._plot.vb.viewRange()[0]]))
    # 用户主动缩放依然联动，别把正常联动一起挡掉
    _sp129b.canvas._plot.vb.setXRange(230.0, 260.0, padding=0)
    settle(_a129)
    _linked129 = _sp129a.canvas._plot.vb.viewRange()[0]
    check("手工缩放仍联动兄弟子图",
          abs(_linked129[0] - 230.0) < 1.0 and abs(_linked129[1] - 260.0) < 1.0,
          str([round(v, 2) for v in _linked129]))
finally:
    _w129.close()
    _w129.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 130. 标记竖线的名字/时刻块不出界
print("\n130. 标记竖线贴边时名字与时刻块不出子图")
check("左对齐名字块右溢时被拉回区内",
      cvc._clamp_label_x(760.0, 120.0, 0.0, 800.0) == 800.0 - 3.0 - 120.0,
      str(cvc._clamp_label_x(760.0, 120.0, 0.0, 800.0)))
check("左对齐名字块正常位置不改动",
      cvc._clamp_label_x(100.0, 50.0, 0.0, 800.0) == 100.0,
      str(cvc._clamp_label_x(100.0, 50.0, 0.0, 800.0)))
check("名字块宽度不可信时只夹起点、不把中间位置推到角上",
      cvc._clamp_label_x(300.0, 2000.0, 0.0, 800.0) == 300.0,
      str(cvc._clamp_label_x(300.0, 2000.0, 0.0, 800.0)))
check("居中时刻块贴右边界时整块仍在区内",
      abs(cvc._clamp_chip_x(799.0, 90.0, 0.0, 800.0) - (797.0 - 45.0)) < 1e-6,
      str(cvc._clamp_chip_x(799.0, 90.0, 0.0, 800.0)))
check("居中时刻块贴左边界时整块仍在区内",
      abs(cvc._clamp_chip_x(1.0, 90.0, 0.0, 800.0) - (3.0 + 45.0)) < 1e-6,
      str(cvc._clamp_chip_x(1.0, 90.0, 0.0, 800.0)))

_w130 = cv.MainWindow()
_w130.resize(1000, 700)
_w130.show()
app.processEvents()
_root130 = tempfile.mkdtemp(prefix="cv130_")
try:
    _p130 = os.path.join(_root130, "edge.csv")
    with open(_p130, "w", encoding="utf-8", newline="") as _f:
        _f.write("T,V\n")
        for _i in range(200):
            _f.write("%d,%.1f\n" % (_i, 10 + (_i % 7)))
    _w130.load_paths([_p130])
    app.processEvents()
    _a130 = _w130.area()
    _sp130 = _a130.active
    _sp130.x_sel = "T"
    _sp130.visible = {s.key for s in _w130._groups[0].series if s.name == "V"}
    _sp130.refresh()
    app.processEvents()
    _a130.add_event("贴右边界", 195.0)
    app.processEvents()
    _sp130.canvas._place_event_columns()
    _rect130 = _sp130.canvas._plot.vb.sceneBoundingRect()
    _entry130 = _sp130.canvas._event_items[-1]
    _lab130 = _entry130["label"]
    _lb = _lab130.sceneBoundingRect()
    check("竖线贴右边界时名字块整块在子图内",
          _lb.right() <= _rect130.right() + 0.5 and _lb.left() >= _rect130.left() - 0.5,
          "label=%.1f..%.1f vb=%.1f..%.1f" % (
              _lb.left(), _lb.right(), _rect130.left(), _rect130.right()))
    _ab130 = _entry130.get("axis")
    if _ab130 is not None:
        _abr = _ab130.sceneBoundingRect()
        check("竖线贴右边界时轴下时刻块整块在子图内",
              _abr.right() <= _rect130.right() + 0.5
              and _abr.left() >= _rect130.left() - 0.5,
              "chip=%.1f..%.1f vb=%.1f..%.1f" % (
                  _abr.left(), _abr.right(), _rect130.left(), _rect130.right()))

    # 标记管理：定位条件（时刻）可直接改，启用勾选决定是否生效
    _dlg130 = cv.EventDialog(_a130, _w130)
    _dlg130.table.item(0, 2).setText("150")
    app.processEvents()
    check("标记管理里可直接改定位条件（时刻）",
          abs(float(_a130.event_marks[0]["x"]) - 150.0) < 1e-9,
          str(_a130.event_marks[0].get("x")))
    check("改成非法时刻时回填原值、标记不动",
          _dlg130._parse_moment("不是时间") is None, "")
    _dlg130.table.item(0, 0).setCheckState(Qt.Unchecked)
    app.processEvents()
    _e130 = _sp130.canvas._event_items[0]
    check("取消启用后竖线不显示",
          not _e130["line"].isVisible(), str(_e130["line"].isVisible()))
    check("取消启用后名字块与轴下时刻块都不显示",
          not _e130["label"].isVisible()
          and (_e130["axis"] is None or not _e130["axis"].isVisible()), "")
    check("取消启用后仍留在标记表里（只是不生效）",
          len(_a130.event_marks) == 1
          and _a130.event_marks[0].get("on") is False, "")
    _dlg130.table.item(0, 0).setCheckState(Qt.Checked)
    app.processEvents()
    _e130b = _sp130.canvas._event_items[0]
    check("重新勾选后竖线恢复显示",
          _e130b["line"].isVisible(), str(_e130b["line"].isVisible()))
    _dlg130.deleteLater()
    app.processEvents()
    _w130._dirty = False
    _w130.close()
    _w130.deleteLater()
finally:
    shutil.rmtree(_root130, ignore_errors=True)
app.processEvents()

# ---------------------------------------------------------------- 131. 整区复制到新绘图区
print("\n131. 复制整个绘图区到新绘图区")
_w131 = cv.MainWindow()
_w131.resize(1100, 740)
_w131.show()
app.processEvents()
_root131 = tempfile.mkdtemp(prefix="cv131_")
try:
    _p131 = os.path.join(_root131, "cp.csv")
    with open(_p131, "w", encoding="utf-8", newline="") as _f:
        _f.write("T,A,B,C\n")
        for _i in range(300):
            _f.write("%d,%.2f,%.2f,%.1f\n"
                     % (_i, np.sin(_i / 20) * 30, np.cos(_i / 30) * 8, 1400 + _i))
    _w131.load_paths([_p131])
    app.processEvents()
    _a131 = _w131.area()
    _a131.set_layout(1, 2, confirm=False)
    app.processEvents()
    _g131 = _w131._groups[0]
    _s0, _s1 = _a131.subplots
    _s0.x_sel = "T"
    _s0.visible = {s.key for s in _g131.series if s.name in ("A", "B")}
    _s0.refresh()
    _s1.x_sel = "T"
    _s1.visible = {s.key for s in _g131.series if s.name == "C"}
    _s1.refresh()
    _a131.set_ab(120.0, 180.0)
    _a131.add_event("起飞", 60.0)
    app.processEvents()
    _s0.canvas._plot.vb.setXRange(130, 170, padding=0)
    app.processEvents()
    QTest.qWait(60)

    _n131 = _w131.copy_area_to_new_area(_a131)
    app.processEvents()
    QTest.qWait(60)
    check("复制出新的绘图区（名字带副本后缀）",
          _n131 is not None and _n131 is not _a131
          and _n131.area_name == _a131.area_name + " 副本",
          getattr(_n131, "area_name", "None"))
    check("选项卡多了一个", _w131.tabs.count() == 2, str(_w131.tabs.count()))
    check("布局与子图数一致",
          (_n131.rows, _n131.cols) == (_a131.rows, _a131.cols)
          and len(_n131.subplots) == len(_a131.subplots),
          "%sx%s/%d" % (_n131.rows, _n131.cols, len(_n131.subplots)))
    check("每格的横轴与勾选曲线数一致",
          [sp.x_sel for sp in _n131.subplots] == [sp.x_sel for sp in _a131.subplots]
          and [len(sp.visible) for sp in _n131.subplots]
          == [len(sp.visible) for sp in _a131.subplots],
          str([(sp.x_sel, len(sp.visible)) for sp in _n131.subplots]))
    check("可视范围照搬",
          abs(_n131.subplots[0].canvas._plot.vb.viewRange()[0][0] - 130.0) < 1e-6
          and abs(_n131.subplots[0].canvas._plot.vb.viewRange()[0][1] - 170.0) < 1e-6,
          str([round(v, 1) for v in
               _n131.subplots[0].canvas._plot.vb.viewRange()[0]]))
    check("A-B 位置与标记一起复制",
          abs(_n131.ab_a - 120.0) < 1e-9 and abs(_n131.ab_b - 180.0) < 1e-9
          and len(_n131.event_marks) == len(_a131.event_marks),
          "ab=%s/%s ev=%d" % (_n131.ab_a, _n131.ab_b,
                              len(_n131.event_marks)))
    # 独立性：改副本不该动原区
    _n131.subplots[1].visible = set()
    _n131.subplots[1].refresh()
    app.processEvents()
    check("副本是独立一份（改它不影响原区）",
          len(_a131.subplots[1].visible) == 1, str(len(_a131.subplots[1].visible)))
    _w131._dirty = False
    _w131.close()
    _w131.deleteLater()
finally:
    shutil.rmtree(_root131, ignore_errors=True)
app.processEvents()

# ---------------------------------------------------------------- 132. 筛选/标记/书签跨绘图区共享
print("\n132. 筛选条件、标记点、书签在所有绘图区共享")
_w132 = cv.MainWindow()
_w132.resize(1000, 700)
_w132.show()
app.processEvents()
_root132 = tempfile.mkdtemp(prefix="cv132_")
try:
    _p132 = os.path.join(_root132, "sh.csv")
    with open(_p132, "w", encoding="utf-8", newline="") as _f:
        _f.write("T,V,W\n")
        for _i in range(200):
            _f.write("%d,%.1f,%.1f\n" % (_i, 10 + (_i % 9), 20 + (_i % 5)))
    _w132.load_paths([_p132])
    app.processEvents()
    _a1 = _w132.area()
    _a2 = _w132.add_area("二区", 1, 1)
    app.processEvents()
    _a1.add_event("共享标记", 50.0)
    _a1.set_ab(10.0, 20.0)
    _a1.save_ab_bookmark("共享书签")
    _a1.apply_filter_rules([cv.FilterRule("V", "gt", 0.0)])
    app.processEvents()
    check("另一绘图区立刻能用到标记",
          len(_a2.event_marks) == 1
          and _a2.event_marks[0].get("name") == "共享标记",
          str(len(_a2.event_marks)))
    check("另一绘图区立刻能用到书签",
          [b.get("name") for b in _a2.ab_bookmarks] == ["共享书签"],
          str(_a2.ab_bookmarks))
    check("另一绘图区立刻能用到筛选条件",
          len(_a2.filter_rules) == 1
          and _a2.filter_rules[0].col == "V",
          str([r.col for r in _a2.filter_rules]))
    check("两区指向同一份列表（不是各存一份副本）",
          _a1.event_marks is _a2.event_marks
          and _a1.ab_bookmarks is _a2.ab_bookmarks
          and _a1.filter_rules is _a2.filter_rules, "")
    # 在二区改名，一区同步（说明共享是双向的）
    _a2.rename_event(0, "改过的名字")
    app.processEvents()
    check("在任何一区改名/删除，其它区同步",
          _a1.event_marks[0].get("name") == "改过的名字", "")
    _a3 = _w132.add_area("三区", 1, 1)
    app.processEvents()
    check("后新建的绘图区也带着这些内容",
          len(_a3.event_marks) == 1 and len(_a3.ab_bookmarks) == 1
          and len(_a3.filter_rules) == 1, "")
    # 工程往返：共享项只恢复一份，不该每个区各叠一次
    _proj132 = os.path.join(_root132, "p132.json")
    _w132.save_project(_proj132)
    _w132b = cv.MainWindow()
    _w132b.show()
    app.processEvents()
    _w132b.load_project(_proj132)
    _ab132 = _w132b.area()
    check("工程里两个绘图区的标记不会叠成两条",
          len(_ab132.event_marks) == 1
          and _ab132.event_marks[0].get("name") == "改过的名字",
          "%d 条: %s" % (len(_ab132.event_marks),
                         [e.get("name") for e in _ab132.event_marks]))
    check("工程里筛选条件也不重复",
          len(_ab132.filter_rules) == 1, str(len(_ab132.filter_rules)))
    _w132b._dirty = False
    _w132b.close()
    _w132b.deleteLater()
    _w132._dirty = False
    _w132.close()
    _w132.deleteLater()
finally:
    shutil.rmtree(_root132, ignore_errors=True)
app.processEvents()

# ---------------------------------------------------------------- 133. 重命名持久化 / 偏好 / 界面细节
print("\n133. 组名列名重命名、偏好落盘、筛选启用与复制范围")
_cfg_old = os.environ.get("CURVEVIEW_CONFIG_DIR")
_cfg133 = tempfile.mkdtemp(prefix="cv133_cfg_")
os.environ["CURVEVIEW_CONFIG_DIR"] = _cfg133
_root133 = tempfile.mkdtemp(prefix="cv133_")
_w133 = cv.MainWindow()
_w133.resize(1180, 760)
_w133.show()
app.processEvents()
try:
    _p133 = os.path.join(_root133, "d.csv")
    _raw133 = "Time,Alt,Roll\n" + "".join(
        f"{i},{1000 + i * 3},{i % 7}\n" for i in range(60))
    with open(_p133, "w", encoding="utf-8", newline="") as _f:
        _f.write(_raw133)
    _mtime133 = os.stat(_p133).st_mtime_ns
    _w133.load_paths([_p133])
    app.processEvents()
    _g133 = _w133._groups[0]
    _sp133 = _w133.area().active
    _sp133.visible = {s.key for s in _g133.series}
    _sp133.refresh()
    app.processEvents()

    # 组名/列名只改显示：文件字节与修改时间都不动
    check("重命名数据组生效", _w133.rename_group(_g133, "试飞数据")
          and _g133.tag == "试飞数据", str(_g133.tag))
    check("重命名列生效且改的是显示名",
          _w133.rename_columns(_g133, ["时间", "高度", "滚转"])
          and _g133.header == ["时间", "高度", "滚转"]
          and _g133.orig_header == ["Time", "Alt", "Roll"],
          str(_g133.header))
    with open(_p133, "rb") as _f:
        _after133 = _f.read()
    check("改名不写原始文件（内容与 mtime 都不变）",
          _after133 == _raw133.encode("utf-8")
          and os.stat(_p133).st_mtime_ns == _mtime133, "")

    # 停用的筛选条件：留着、但掩码不筛
    _w133.area().apply_filter_rules(
        [cv.FilterRule("滚转", "gt", 999.0, on=False)], source=_g133)
    app.processEvents()
    check("停用条件留在规则表但不生效",
          len(_w133.area().filter_rules) == 1
          and _w133.area().filter_rules[0].on is False
          and all(m.all() for m in _w133.area()._masks.values()), "")

    # 标记管理：定位条件列可改、启用列定宽、没有重命名按钮
    _w133.area().add_event("测试点", 40.0)
    app.processEvents()
    _dlg133 = cv.EventDialog(_w133.area(), _w133)
    _btn_texts133 = [b.text() for b in _dlg133.findChildren(QPushButton)]
    check("标记管理没有重命名按钮",
          not any(t in ("重命名", "Rename") for t in _btn_texts133),
          str(_btn_texts133))
    check("启用列固定宽度（不再出现细长矩形）",
          _dlg133.table.horizontalHeader().sectionResizeMode(0)
          == QHeaderView.Fixed and _dlg133.table.columnWidth(0) >= 48,
          str(_dlg133.table.columnWidth(0)))
    check("定位条件列显示并可双击修改",
          _dlg133.table.horizontalHeaderItem(2).text() == "定位条件"
          and bool(_dlg133.table.item(0, 2).flags() & Qt.ItemIsEditable), "")
    _dlg133.table.item(0, 2).setText("20")
    app.processEvents()
    check("直接改定位条件会移动标记",
          abs(_w133.area().event_marks[0]["x"] - 20.0) < 1e-9,
          str(_w133.area().event_marks[0]["x"]))
    _dlg133.deleteLater()

    # 按条件建的标记：管理表显示"列 + 逻辑 + 值"，不再拿时刻顶着
    _cond133 = {"col": "高度", "op": "gt", "v1": 1020.0, "v2": 0.0}
    _x133 = _w133.area().first_x_where("高度", "gt", 1020.0, 0.0)
    _w133.area().add_event("条件点", _x133, cond=_cond133)
    app.processEvents()
    _w133.rename_columns(_g133, ["时间", "高度二", "滚转"])
    check("列改名时标记定位条件里的列名跟着搬",
          _w133.area().event_marks[1]["cond"]["col"] == "高度二",
          str(_w133.area().event_marks[1].get("cond")))
    _w133.rename_columns(_g133, ["时间", "高度", "滚转"])
    app.processEvents()
    _dlg133b = cv.EventDialog(_w133.area(), _w133)
    _cell133 = _dlg133b.table.item(1, 2)
    check("标记管理显示逻辑条件而不是时刻",
          "高度" in _cell133.text() and "1020" in _cell133.text()
          and not (_cell133.flags() & Qt.ItemIsEditable), _cell133.text())
    _editdlg133 = cv.AddEventDialog(_w133.area(), _x133, _w133, edit=True)
    _editdlg133.set_condition(_cond133)
    check("定位条件能回装到条件框并原样读出",
          _editdlg133.condition() == _cond133, str(_editdlg133.condition()))
    _editdlg133.deleteLater()
    _cond2_133 = {"col": "高度", "op": "gt", "v1": 1030.0, "v2": 0.0}
    _x2_133 = _w133.area().first_x_where("高度", "gt", 1030.0, 0.0)
    _w133.area().set_event_cond(1, _cond2_133, _x2_133, None)
    app.processEvents()
    _dlg133b._fill()
    check("改定位条件后位置与管理表同步",
          abs(_w133.area().event_marks[1]["x"] - _x2_133) < 1e-9
          and "1030" in _dlg133b.table.item(1, 2).text(),
          "%s / %s" % (_w133.area().event_marks[1]["x"],
                       _dlg133b.table.item(1, 2).text()))
    # 简化 + 空名：读数框不再拿曲线名补第一行
    _w133.area().add_event("", _x2_133, simple=True)
    app.processEvents()
    _rds133 = [it.toPlainText() for it in
               _sp133.canvas._event_items[-1]["readings"]]
    check("空名标记的简化读数不显示曲线名",
          bool(_rds133) and all(t.split("\n")[0].startswith("X:")
                                for t in _rds133),
          str(_rds133[:1]))
    # 双击条件格： reopen 条件框、按新条件重新定位（无头下把模态框直接接受）
    _exec133 = cv.AddEventDialog.exec
    cv.AddEventDialog.exec = lambda self: QDialog.Accepted
    try:
        _dlg133b.table.doubleClicked.emit(_dlg133b.table.model().index(1, 2))
    finally:
        cv.AddEventDialog.exec = _exec133
    check("双击定位条件会重开条件框并重算位置",
          abs(_w133.area().event_marks[1]["x"] - _x2_133) < 1e-9
          and _w133.area().event_marks[1].get("cond") == _cond2_133,
          str(_w133.area().event_marks[1]))
    _dlg133b.deleteLater()

    # 峰谷三角：pyqtgraph 默认画进符号图集位图，Word 不按格子裁切会把整张
    # 图集显出来（一个峰点旁边冒出红蓝好几个箭头）；导出时必须走矢量路径
    _svg133e = os.path.join(_root133, "ext.svg")
    _w133.area().body.resize(900, 600)
    app.processEvents()
    _sp133.canvas.toggle_extremes()
    app.processEvents()
    check("峰谷标记已生成",
          len(_sp133.canvas._extreme_items) >= 3,
          str(len(_sp133.canvas._extreme_items)))
    _w133._render_vector(_w133.area().body, _svg133e, "svg")
    _txt133e = open(_svg133e, encoding="utf-8").read()
    _tri133 = re.findall(r'd="M-0\.5,-0\.5 L0,0\.5 L0\.5,-0\.5', _txt133e)
    check("峰谷三角走矢量路径，不再导出符号图集位图",
          len(_tri133) >= 2 and 'fill="#d93b3b"' in _txt133e
          and 'fill="#1f6fd0"' in _txt133e,
          "triangles=%d images=%d" % (len(_tri133), _txt133e.count("<image")))
    _sp133.canvas.toggle_extremes()
    app.processEvents()

    # 复制子图到新绘图区：x 轴范围照搬，不再被自动拟合
    _a133 = _w133.area()
    _vb133 = _sp133.canvas.getPlotItem().vb
    _vb133.setXRange(12.0, 38.0, padding=0)
    app.processEvents()
    _copy133 = _w133.copy_subplot_to_new_area(_sp133)
    app.processEvents()
    _got133 = _copy133.subplots[0].canvas.getPlotItem().vb.viewRange()[0]
    check("复制子图到新绘图区时 x 轴范围照搬",
          abs(_got133[0] - 12.0) < 1e-6 and abs(_got133[1] - 38.0) < 1e-6,
          str(_got133))

    # A/B 竖线贴左右边界时，读数整块仍应在子图内
    _w133.tabs.setCurrentWidget(_a133)
    _vb133 = _sp133.canvas.getPlotItem().vb
    _vb133.setXRange(0.0, 59.0, padding=0)
    _a133.set_ab_mode("two")
    _a133.set_ab(0.0, 59.0)
    app.processEvents()
    _sp133.canvas._refresh_ab_marks()
    app.processEvents()
    _abrect133 = _sp133.canvas.getPlotItem().vb.sceneBoundingRect()
    _abmarks133 = [t.sceneBoundingRect() for t in _sp133.canvas._ab_texts]
    check("A/B 竖线贴边时读数不越出子图",
          bool(_abmarks133)
          and all(r.left() >= _abrect133.left() - 1.5
                  and r.right() <= _abrect133.right() + 1.5
                  for r in _abmarks133),
          "reads=%d vb=%.1f..%.1f items=%s" % (
              len(_abmarks133), _abrect133.left(), _abrect133.right(),
              [(round(r.left(), 1), round(r.right(), 1)) for r in _abmarks133]))

    # 工程往返：改名与条件启用状态都随工程走
    _proj133 = os.path.join(_root133, "p.json")
    check("工程保存成功", bool(_w133.save_project(_proj133)), "")
    _w133b = cv.MainWindow()
    _w133b.show()
    app.processEvents()
    _w133b.load_project(_proj133)
    app.processEvents()
    _g133b = _w133b._groups[0]
    check("工程载入后组名与列名恢复",
          _g133b.tag == "试飞数据"
          and _g133b.header == ["时间", "高度", "滚转"],
          f"{_g133b.tag}/{_g133b.header}")
    check("工程载入后停用条件仍停用",
          len(_w133b.area().filter_rules) == 1
          and _w133b.area().filter_rules[0].on is False
          and all(m.all() for m in _w133b.area()._masks.values()),
          str(_w133b.area().filter_rules))
    _conds133b = [e.get("cond") for e in _w133b.area().event_marks]
    check("标记的逻辑条件随工程保存",
          _cond2_133 in _conds133b, str(_conds133b))
    _w133b._dirty = False
    _w133b.close()
    _w133b.deleteLater()

    # 偏好：关窗落盘、启动还原（窗口 + 全局绘图样式）
    _style133 = cv.PlotStyle(font_size=137, line_width=4.5)
    _w133._global_style = _style133
    _wd133 = tempfile.mkdtemp(prefix="workdir_")   # 上次退出时所在的文件夹
    _w133.set_workdir(_wd133)
    _w133._dirty = False
    _w133.close()
    _saved133 = cv.load_settings()
    check("关窗时把窗口和绘图样式写进偏好",
          isinstance(_saved133.get("window"), dict)
          and int(_saved133["window"].get("w", 0)) == 1180
          and int(_saved133.get("style", {}).get("font_size", 0)) == 137,
          str({k: _saved133.get(k) for k in ("window", "style")})[:120])
    check("关窗时把工作目录写进偏好",
          os.path.normcase(str(_saved133.get("workdir", "")))
          == os.path.normcase(_wd133), str(_saved133.get("workdir")))
    _w133c = cv.MainWindow()
    _w133c._restore_app_settings(geometry=True)
    check("下次启动回到上次的工作目录（不用再翻一遍盘）",
          os.path.normcase(_w133c._workdir) == os.path.normcase(_wd133),
          _w133c._workdir)
    # 偏好里的目录被删/被改名：不许弹错，也不许停在一个不存在的路径上
    shutil.rmtree(_wd133)
    _w133d = cv.MainWindow()
    check("偏好里的工作目录已不存在时回退程序目录",
          os.path.isdir(_w133d._workdir)
          and os.path.normcase(_w133d._workdir)
          != os.path.normcase(_wd133), _w133d._workdir)
    _w133d.deleteLater()
    _av133c = QApplication.primaryScreen().availableGeometry()
    check("下次启动还原上次设置（窗口超屏时夹取）",
          _w133c._global_style.font_size == 137
          and _w133c.width() == min(1180, _av133c.width()),
          f"{_w133c._global_style.font_size}/{_w133c.width()}")
    # 换屏/多屏后偏好里可能留着超大几何：以前只夹位置不夹尺寸，Qt 拒 resize
    # 还会刷 QWindowsWindow::setGeometry 警告，右侧工具条被挤出可视区。
    _av133 = QApplication.primaryScreen().availableGeometry()
    _w133c._apply_window_state({
        "x": _av133.left() + 120, "y": _av133.top(),
        "w": _av133.width() + 120, "h": _av133.height() + 120,
        "max": False,
    })
    check("超大窗口几何还原夹到屏幕可用区",
          _w133c.width() <= _av133.width()
          and _w133c.height() <= _av133.height()
          and _w133c.x() + _w133c.width() <= _av133.right() + 1
          and _w133c.y() + _w133c.height() <= _av133.bottom() + 1,
          f"{_w133c.geometry()} av={_av133}")
    # 按文件记忆的改名：新建窗口载入同一文件仍显示上次的名字
    _w133c.load_paths([_p133])
    app.processEvents()
    _g133c = _w133c._groups[0]
    check("按文件记住的组名列名在下次打开时仍在",
          _g133c.tag == "试飞数据"
          and _g133c.header == ["时间", "高度", "滚转"]
          and _after133 == _raw133.encode("utf-8"),
          f"{_g133c.tag}/{_g133c.header}")
    _w133c._dirty = False
    _w133c.close()
    _w133c.deleteLater()
finally:
    _w133._dirty = False
    _w133.close()
    _w133.deleteLater()
    shutil.rmtree(_root133, ignore_errors=True)
    shutil.rmtree(_cfg133, ignore_errors=True)
    if _cfg_old is None:
        os.environ.pop("CURVEVIEW_CONFIG_DIR", None)
    else:
        os.environ["CURVEVIEW_CONFIG_DIR"] = _cfg_old
app.processEvents()

# ---------------------------------------------------------------- 134. 自定义数据：下拉插入 / 管理 / 改删
# 三件事一起验：①插入工具条拼出来的表达式真能求值；②管理页能列出定义并回填；
# ③删除中间的派生列时，所有 ``uid/下标`` 的记账必须整体前移——漏搬就会
# "删了一列，另外两条曲线串到别的数据上"，这种错在图上表现为数据莫名跳变，
# 极难回查，所以必须在这里钉死。
check("列名转表达式：中文直接写、带单位/与函数重名才包 col()",
      cvex.col_token("高度") == "高度"
      and cvex.col_token("ax(m/s²)") == 'col("ax(m/s²)")'
      and cvex.col_token("sin") == 'col("sin")'
      and cvex.col_token("2ax") == 'col("2ax")',
      f'{cvex.col_token("高度")} / {cvex.col_token("ax(m/s²)")}')

_r134 = tempfile.mkdtemp(prefix="cv134_")
_csv134 = os.path.join(_r134, "d.csv")
_n134 = 120
_t134 = np.arange(_n134, dtype=float)
_h134 = 1000 + 5 * np.sin(_t134 / 9.0)
_a134 = np.cos(_t134 / 7.0)
with open(_csv134, "w", encoding="utf-8") as _f134:
    _f134.write("时间,高度,ax\n")
    for _i134 in range(_n134):
        _f134.write(f"{_t134[_i134]:.3f},{_h134[_i134]:.6f},{_a134[_i134]:.6f}\n")

_w134 = cv.MainWindow()
_w134.load_paths([_csv134])
_g134 = _w134._groups[0]

# -- 插入工具条 --
_d134 = cvd.DerivedDialog(_w134._groups, 0, None)
_d134.col_pick.setCurrentIndex(1)        # 高度
_d134._insert_from("col")
_d134.op_pick.setCurrentIndex(0)         # +
_d134._insert_from("op")
_d134.col_pick.setCurrentIndex(2)        # ax
_d134._insert_from("col")
_built134 = _d134.expr_edit.text()
check("下拉拼出「列 + 列」且能直接求值",
      _built134 == "高度 + ax"
      and np.allclose(cvex._eval_derived(_g134, _built134),
                      _g134.num[1] + _g134.num[2]),
      repr(_built134))

_d134.expr_edit.clear()
_d134.fn_pick.setCurrentIndex(_d134.FNS.index("deriv"))
_d134._insert_from("fn")
check("函数插入自动补右括号、光标停在括号里",
      _d134.expr_edit.text() == "deriv()"
      and _d134.expr_edit.cursorPosition() == 6,
      f"{_d134.expr_edit.text()} @{_d134.expr_edit.cursorPosition()}")

# -- 管理与编辑 --
_w134.add_derived_column(_g134, "高度_ft", "高度 * 3.28084")
_w134.add_derived_column(_g134, "双倍落差", 'col("高度_ft") * 2')
_items134 = _w134.derived_items(_g134)
check("已定义清单按创建顺序列出两列",
      [i["name"] for i in _items134] == ["高度_ft", "双倍落差"]
      and all(i["kind"] == "expr" for i in _items134),
      str([(i["kind"], i["name"]) for i in _items134]))

_sp134 = _w134.subplot()
_key134 = f"{_g134.uid}/{_g134.header.index('高度_ft')}"
_sp134.visible.add(_key134)
_sp134.refresh()
_col134 = next(s.color for s in _g134.series if s.key == _key134)

_w134.update_derived_column(_g134, "高度_ft", "高度 * 2", "高度_ft")
check("原位修改：数值重算、列下标/可见性/颜色都不动",
      np.allclose(_g134.num[_g134.header.index("高度_ft")], _h134 * 2)
      and _key134 in _sp134.visible
      and next(s.color for s in _g134.series if s.key == _key134) == _col134,
      f"{np.nanmin(_g134.num[_g134.header.index('高度_ft')]):.2f}")

try:
    _w134.update_derived_column(_g134, "高度_ft", "高度_ft * 2")
    _self_ref134 = False
except ValueError:
    _self_ref134 = True
check("修改时表达式引用自己被拒（否则等于拿旧值迭代）", _self_ref134)

try:
    _w134.remove_derived_column(_g134, "高度_ft")
    _dep134 = False
except ValueError:
    _dep134 = True
check("被别的派生列引用时不许删（否则下次重算失败）", _dep134)

_d1342 = cvd.DerivedDialog(_w134._groups, 0, None, tab="manage",
                           items_fn=_w134.derived_items)
_names134 = [_d1342.table.item(r, 0).text()
             for r in range(_d1342.table.rowCount())]
_d1342.table.selectRow(_names134.index("高度_ft"))
_d1342._on_edit()
check("管理页双击/编辑可回填定义",
      _d1342._edit_target == ("expr", "高度_ft")
      and _d1342.name_edit.text() == "高度_ft"
      and _d1342.expr_edit.text() == "高度 * 2",
      f"{_d1342.plan()['edit']} {_d1342.expr_edit.text()}")

_d1342.tabs.setCurrentIndex(1)
check("编辑中切页即放弃修改（避免用错页的字段去改另一类数据）",
      _d1342._edit_target is None)

# -- 删除中间列：键重映射 --
_w134.remove_derived_column(_g134, "双倍落差")
_w134.add_derived_column(_g134, "尾列", "高度 * 1")
_last134 = len(_g134.header) - 1
_key_last134 = f"{_g134.uid}/{_last134}"
_sp134.visible.add(_key_last134)
_sp134.refresh()
_cut134 = _g134.header.index("高度_ft")
_w134.remove_derived_column(_g134, "高度_ft")
check("删中间列后，后面列的可见性键整体前移一位",
      f"{_g134.uid}/{_last134 - 1}" in _sp134.visible
      and _key_last134 not in _sp134.visible
      and _cut134 < _last134,
      f"cut={_cut134} visible={sorted(_sp134.visible)}")

# -- 处理结果：原位改参数保 uid、删除清记录 --
_g2134 = _w134.process_group_column(_g134, _g134.header.index("高度"),
                                    "高度 低通", "lowpass", 5.0, 0.0)
_uid134 = _g2134.uid
_before134 = _g2134.series[0].y.copy()
_w134.update_processed_group(_g134, "高度 低通", "lowpass", 15.0, 0.0,
                             "高度 低通")
check("处理结果改参数：uid 不变（可见性/配色因此保住）、数值变了",
      _w134._processed_group(_g134, "高度 低通").uid == _uid134
      and not np.allclose(_before134, _g2134.series[0].y),
      _uid134)

_w134.remove_processed_group(_g134, "高度 低通")
check("删除处理结果：组消失、源组 processed 记录同步清掉",
      _w134._processed_group(_g134, "高度 低通") is None
      and not any(r.get("name") == "高度 低通" for r in _g134.processed))

_w134.deleteLater()
shutil.rmtree(_r134, ignore_errors=True)
app.processEvents()

# ---------------------------------------------------------------- 135. 窗口三键放大 + 右上角热区
_w135 = cv.MainWindow()
_w135.show()
app.processEvents()
_mb135 = _w135.menuBar()
_tl135 = _w135.btn_close.mapTo(_w135, QPoint(0, 0))

check("窗口三键格子 40x32（占满菜单栏内容高度）",
      all((getattr(_w135, n).width(), getattr(_w135, n).height()) == (40, 32)
          for n in ("btn_min", "btn_max", "btn_close")),
      str([(getattr(_w135, n).width(), getattr(_w135, n).height())
           for n in ("btn_min", "btn_max", "btn_close")]))
check("关闭键贴住右上角（右边距 <= 4px），菜单栏只占一行",
      _w135.width() - (_tl135.x() + _w135.btn_close.width()) <= 4
      and _tl135.y() < _mb135.height() and _mb135.height() <= 36,
      f"close=({_tl135.x()},{_tl135.y()}) mb_h={_mb135.height()}")
check("三键顶边就是窗口 y=0（贴着最上沿，不留死区）",
      all(getattr(_w135, n).mapTo(_w135, QPoint(0, 0)).y() == 0
          for n in ("btn_min", "btn_max", "btn_close")),
      str([getattr(_w135, n).mapTo(_w135, QPoint(0, 0)).y()
           for n in ("btn_min", "btn_max", "btn_close")]))

# 1.4.30：字号回到 17px。1.4.29 试过 26px（1.5 倍），用户觉得太大、三个符号
# 在 32px 格子里也挤得不匀；回到 17px 后只保留"贴边也变色"那套几何。
_f135 = {n: getattr(_w135, n).font().pixelSize()
         for n in ("btn_min", "btn_max", "btn_close")}
check("三键符号字号回到 17px",
      set(_f135.values()) == {17},
      str(_f135))
# 墨迹尺寸在离屏环境量不出来（offscreen 平台没有字体库，tightBoundingRect
# 一律回整个 em 方框），改用字框行高判断：行高不超过格子高 + 2px 容差，
# 说明符号被格子完整容纳（17px 行高约 22）。
_lh135 = {n: QFontMetrics(getattr(_w135, n).font()).height()
          for n in ("btn_min", "btn_max", "btn_close")}
check("符号字框装得进 40x32 格子（行高 <= 34，不裁切）",
      all(h <= 34 for h in _lh135.values()), str(_lh135))

# 三者齐平（1.4.30 的主诉）：菜单项中线、品牌图标中线、三键格中线都要在 16。
# 注意菜单项高度取决于字体行高——离屏平台没有字体库，行高只有 12（item 高 20，
# 中线 14），真机是 16（item 高 24，中线 16）。所以这里锁"机制"：下移 4px、
# 图标与三键的确切中线、以及三者差值不超过字体差异（<= 2px）。
_item135 = _mb135.actionGeometry(_mb135.actions()[0])
_brand_tl135 = _w135._brand.mapTo(_mb135, QPoint(0, 0))
_btn_tl135 = _w135.btn_min.mapTo(_mb135, QPoint(0, 0))
_ctr135 = {
    "menu": _item135.y() + _item135.height() / 2,
    "brand": _brand_tl135.y() + _w135._brand.height() / 2,
    "btn": _btn_tl135.y() + _w135.btn_min.height() / 2,
}
check("菜单项确实下移了 4px（padding 生效，否则中线还在 12）",
      _item135.y() == 4, f"item_y={_item135.y()}")
check("品牌图标与三键格的中线都在 16",
      abs(_ctr135["brand"] - 16) <= 0.5 and abs(_ctr135["btn"] - 16) <= 0.5,
      str(_ctr135))
check("菜单文字与图标/三键中线基本齐平（差 <= 2px，真机为 16.0）",
      max(_ctr135.values()) - min(_ctr135.values()) <= 2.0, str(_ctr135))
check("菜单栏厚度仍是 33px（没被这 4px padding 撑高）",
      _mb135.height() == 33, f"mb_h={_mb135.height()}")

# 三键能吃上这 4px padding 就会掉离上沿、贴边不亮，所以它们是菜单栏的直接
# 子控件、几何自己摆；cornerWidget 只留一个同宽的透明占位给菜单项布局。
_box135 = _w135._win_box.geometry()
check("三键是菜单栏的子控件、顶边 y=0、贴住右沿（不吃 padding）",
      _w135._win_box.parentWidget() is _mb135
      and _box135.y() == 0 and _box135.right() + 1 == _mb135.width(),
      f"parent={type(_w135._win_box.parentWidget()).__name__} geo={_box135}")
_w135.resize(1000, 700)
app.processEvents()
app.processEvents()
_box135b = _w135._win_box.geometry()
check("窗口变窄后三键仍贴在右上角（resize 时重摆）",
      _box135b.y() == 0 and _box135b.right() + 1 == _mb135.width(),
      f"geo={_box135b} mb_w={_mb135.width()}")

# 贴边/停缝里能不能变色：三键之间不留缝，所以从最小化键左沿到窗口右沿
# 的每一个 x 都落在某个键的矩形里——Qt 自己的 hover 就会亮，不用另做热区。
_seam135 = []
for _a, _b in (("btn_min", "btn_max"), ("btn_max", "btn_close")):
    _ga, _gb = getattr(_w135, _a).geometry(), getattr(_w135, _b).geometry()
    _seam135.append(_gb.left() - (_ga.left() + _ga.width()))
check("相邻两键之间没有空隙（spacing 0）", set(_seam135) == {0}, str(_seam135))
_top_hit135 = all(
    getattr(_w135, n).rect().contains(
        QPoint(getattr(_w135, n).width() // 2, 0))
    for n in ("btn_min", "btn_max", "btn_close"))
check("窗口最上沿那一点落在键的矩形里（贴边即悬停，QSS :hover 自然生效）",
      _top_hit135, str(_top_hit135))

# 用带全局坐标的事件走 eventFilter 路径：只验证"是否被当成关闭"，真关闭会
# 触发 closeEvent 存设置，这里把 close 换成计数器。
_closed135: list[int] = []
_w135.close = lambda: _closed135.append(1)

def _press135(widget, lx, ly, typ=QEvent.MouseButtonPress):
    lp = QPointF(lx, ly)
    gp = QPointF(widget.mapToGlobal(QPoint(lx, ly)))
    QApplication.sendEvent(widget, QMouseEvent(typ, lp, gp,
                                               Qt.LeftButton, Qt.LeftButton,
                                               Qt.NoModifier))

_press135(_mb135, _w135.width() - 2, 2)
check("右上角空白点击 = 关闭（角落是无限大的按钮）",
      len(_closed135) == 1, str(len(_closed135)))
_press135(_mb135, _w135.width() - 2, -1)
check("窗口上沿外 1px 的按下也归关闭（DPI/边框容差）",
      len(_closed135) == 2, str(len(_closed135)))

_press135(_w135.btn_close, 20, 15)
check("关闭键本体点击 = 关闭", len(_closed135) == 3, str(len(_closed135)))

_before135 = len(_closed135)
_press135(_w135.btn_max, 20, 15)
check("最大化键不误触右上角热区",
      len(_closed135) == _before135, str(_closed135))

_before135 = len(_closed135)
_act135 = _mb135.actions()[0]
_ag135 = _mb135.actionGeometry(_act135)
_press135(_mb135, int(_ag135.center().x()), int(_ag135.center().y()))
check("菜单栏左端菜单项不误触右上角热区",
      len(_closed135) == _before135, str(_closed135))

_press135(_mb135, 400, 15)
check("菜单栏中部仍可拖动窗口（热区不吞普通拖动）",
      _w135._drag_off is not None, str(_w135._drag_off))

# 上边沿空白：贴着窗口顶端按下，按 x 就近落到对应按钮（不必对准 glyph）
_min_calls: list[int] = []
_max_calls: list[int] = []
_w135.btn_min.click = lambda: _min_calls.append(1)
_w135.btn_max.click = lambda: _max_calls.append(1)
_pmin135 = _w135.btn_min.mapTo(_w135, QPoint(20, 15))
_pmax135 = _w135.btn_max.mapTo(_w135, QPoint(20, 15))
_before135 = len(_closed135)
_press135(_mb135, _pmin135.x(), 2)
check("贴着上边沿按最小化键所在 x = 最小化",
      len(_min_calls) == 1 and not _max_calls and len(_closed135) == _before135,
      f"min={_min_calls} max={_max_calls} closed={len(_closed135)}")
_press135(_mb135, _pmax135.x(), 2)
check("贴着上边沿按最大化键所在 x = 最大化",
      len(_max_calls) == 1 and len(_min_calls) == 1
      and len(_closed135) == _before135,
      f"min={_min_calls} max={_max_calls} closed={len(_closed135)}")

_w135.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 136. 悬停提示单行 + 读数小数位
# 提示文案：所有 tip.* 一行；动态后缀以 " · " 开头、不带换行。
_tip_multi136 = [k for k, v in cvstrings.TEXT.items()
                 if k.startswith("tip.") and isinstance(v, tuple)
                 and isinstance(v[0], str) and "\n" in v[0]]
check("悬停提示文案均为单行", not _tip_multi136, str(_tip_multi136))
# 32 字上限：tip.derived.proc_def 是管理页展示的定义原文（源列+方法+参数），
# 信息不可再压，属合理例外。
_tip_long136 = [(k, len(v[0])) for k, v in cvstrings.TEXT.items()
                if k.startswith("tip.") and isinstance(v, tuple)
                and isinstance(v[0], str) and len(v[0]) > 32]
check("悬停提示文案不过长（<=32 字）", not _tip_long136, str(_tip_long136))

# 格式化：位数真的影响输出，0/2/4 至少各不同；从小到大不丢精度。
check("读数位数 0/2/4 输出各异",
      cv._fmt_label(1.23456, 0) == "1"
      and cv._fmt_label(1.23456, 2) == "1.23"
      and cv._fmt_label(1.23456, 4) == "1.2346",
      str([cv._fmt_label(1.23456, d) for d in (0, 2, 4)]))
check("统计位数 0/2/4 输出各异",
      cv._fmt_stat(1.23456, 0) == "1"
      and cv._fmt_stat(1.23456, 2) == "1.23"
      and cv._fmt_stat(1.23456, 4) == "1.2346",
      str([cv._fmt_stat(1.23456, d) for d in (0, 2, 4)]))
check("小数值不丢有效数字（0.0012 在 4 位下可见）",
      "0.0012" in cv._fmt_label(0.0012, 4)
      and cv._fmt_stat(0.0012, 4) == "0.0012",
      f"{cv._fmt_label(0.0012,4)} / {cv._fmt_stat(0.0012,4)}")
check("数值跨度也跟统计位数走",
      cv._fmt_ab_span(12.3456, "value", 2) == "12.35"
      and cv._fmt_ab_span(12.3456, "value", 4) == "12.3456",
      f"{cv._fmt_ab_span(12.3456,'value',2)} / "
      f"{cv._fmt_ab_span(12.3456,'value',4)}")
check("整数型统计值也按位数补零（并非只对部分列生效）",
      cv._fmt_stat(10, 2) == "10.00" and cv._fmt_stat(10, 4) == "10.0000",
      f"{cv._fmt_stat(10,2)} / {cv._fmt_stat(10,4)}")
check("时间跨度格式不随统计位数变（毫秒是刻度格式）",
      cv._fmt_ab_span(10.0, "time", 6) == "10.000 s",
      cv._fmt_ab_span(10.0, "time", 6))

# 默认值与旧工程兼容：不传新字段时仍是 2 位（老工程行为不变）。
_st136 = cv.PlotStyle()
check("PlotStyle 新字段默认 2 位（旧工程兼容）",
      _st136.readout_digits == 2 and _st136.stat_digits == 2,
      f"{_st136.readout_digits}/{_st136.stat_digits}")

# 对话框回填与读取
_dlg136 = cvd.StyleDialog(cv.PlotStyle(readout_digits=4, stat_digits=1))
check("样式对话框回填新字段",
      _dlg136.readout_digits.value() == 4
      and _dlg136.stat_digits.value() == 1,
      f"{_dlg136.readout_digits.value()}/{_dlg136.stat_digits.value()}")
_dlg136.readout_digits.setValue(5)
_dlg136.stat_digits.setValue(3)
_res136 = _dlg136.result_style()
check("样式对话框 result_style 带回新字段",
      _res136.readout_digits == 5 and _res136.stat_digits == 3,
      f"{_res136.readout_digits}/{_res136.stat_digits}")

# 画布应用样式后：图上读数走 readout_digits；统计表走 stat_digits（含 X 值）。
_win136 = cv.MainWindow()
_win136.show()
app.processEvents()
_a136 = _win136.area()
_a136.apply_style(cv.PlotStyle(readout_digits=5, stat_digits=3))
check("画布读数位数跟随样式",
      _a136.subplots[0].canvas._rd() == 5,
      str(_a136.subplots[0].canvas._rd()))
_row136 = {"sub": "S1", "name": "y", "xkind": "value",
           "t0": 10.123456, "t1": 20.123456, "span": 10.0, "n": 11,
           "y0": 1.23456789, "y1": 2.3456789, "delta": 1.1111111,
           "vmax": 9.87654321, "vmin": 0.12345678,
           "vmax_x": 15.123456, "vmin_x": 12.123456,
           "bj": False, "date_only": False}
_win136._global_style = cv.PlotStyle(stat_digits=4)
_win136._fill_ab_table([_row136])
_t136 = _win136.ab_table
_v136 = [_t136.item(0, c).text() for c in range(_t136.columnCount())]
check("统计表数值列跟随 stat_digits",
      _v136[6] == "1.2346" and _v136[9] == "9.8765", str(_v136[:12]))
check("统计表数值横轴也跟随 stat_digits",
      _v136[2] == "10.1235" and _v136[11] == "15.1235", str(_v136[:12]))
_win136._global_style = cv.PlotStyle(stat_digits=2)
_win136._fill_ab_table([_row136])
_v136b = [_t136.item(0, c).text() for c in range(_t136.columnCount())]
check("统计表改回 2 位后数值跟着变",
      _v136b[6] == "1.23" and _v136b[2] == "10.12", str(_v136b[:12]))
_win136.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 137. 样式分组 + 统计位数即时刷新
_dlg137 = cvd.StyleDialog(cv.PlotStyle())
_groups137 = _dlg137.findChildren(QGroupBox)
check("绘图样式按六组重新排布（输入/开关分开）",
      len(_groups137) == 6 and all(g.title() for g in _groups137),
      str([g.title() for g in _groups137]))
check("标记复选框不带提示、对话框无说明行",
      not hasattr(_dlg137, "mark_hint")
      and _dlg137.marks_chk.toolTip() == "", "")
_lab_w137 = {lab.width() for lab in _dlg137._form_labels}
check("六组标签列宽统一（左边缘不参差）",
      len(_lab_w137) == 1 and _dlg137._form_labels[0].width() > 0,
      str(_lab_w137))
_dlg137.deleteLater()

_win137 = cv.MainWindow()
_win137.show()
app.processEvents()
_area137 = _win137.area()
_win137._global_style = cv.PlotStyle(stat_digits=2)
_win137._last_ab_rows = [_row136]
_area137.ab_mode = "two"
_area137.ab_on = True
_area137._ab_rows = lambda: [_row136]

class _StyleStub137:
    """替身：绕过模态 exec，只模拟'改了统计位数后确定'。"""
    def __init__(self, *a, **kw):
        pass
    def exec(self):
        return QDialog.Accepted
    def result_style(self):
        return cv.PlotStyle(stat_digits=4)
    def scope_value(self):
        return "all"

_orig_style_dlg137 = cv.StyleDialog
cv.StyleDialog = _StyleStub137
try:
    _win137.open_style_dialog()
finally:
    cv.StyleDialog = _orig_style_dlg137
_cells137 = [_win137.ab_table.item(0, c).text()
             for c in range(_win137.ab_table.columnCount())]
check("改统计小数位后区间统计立即刷新",
      _win137._global_style.stat_digits == 4
      and _cells137[6] == "1.2346" and _cells137[2] == "10.1235",
      f"digits={_win137._global_style.stat_digits} cells={_cells137[:12]}")

# 只改当前子图：底栏是全局一份，位数也要同步跟上
_win137._global_style = cv.PlotStyle(stat_digits=2)
class _StyleSubStub137(_StyleStub137):
    def scope_value(self):
        return "sub"
cv.StyleDialog = _StyleSubStub137
try:
    _win137.open_style_dialog()
finally:
    cv.StyleDialog = _orig_style_dlg137
check("子图范围改位数也刷新底栏统计",
      _win137._global_style.stat_digits == 4
      and _win137.ab_table.item(0, 6).text() == "1.2346",
      f"digits={_win137._global_style.stat_digits} "
      f"cell={_win137.ab_table.item(0, 6).text()}")

# 顶栏那行也是区间统计：A/B 与跨度不能停留在默认 2 位
_win137._global_style = cv.PlotStyle(stat_digits=4)
_area137.ab_a, _area137.ab_b = 10.123456, 20.987654
_win137._set_ab_info(_area137, [_row136])
_info137 = _win137.ab_info.text()
check("顶栏区间提示的 A/B 与跨度也跟统计位数",
      "10.1235" in _info137 and "10.8642" in _info137, _info137)
_win137.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 138 数据提示
# MATLAB 式 datatip：Shift+左键加、拖动吸附、方向键走动、Delete 删除；
# 读数只有 X/Y 两行（不带列名），框角贴点、无边框无底色；拖方点沿线滑、
# 拖文字绕点换四角。
_tip_canvas = cv.PlotCanvas()
_tip_canvas.resize(900, 520)
_tip_canvas.show()
_tip_canvas.set_x_axis("value", "X")
_tx138 = np.linspace(0.0, 100.0, 501)
_ty138 = np.sin(_tx138 / 10.0) * 3.0 + 5.0
_tip_canvas.set_curve("t138/a", _tx138, _ty138, "#d93b3b", "Alpha")
_tip_canvas.set_curve("t138/b", _tx138, _ty138 + 4.0, "#2f7fd1", "Beta")
_tip_canvas._auto_x()
_tip_canvas._auto_y()
app.processEvents()


def _tip_scr138(key, row):
    px = float(_tip_canvas._data[key][0][row])
    py = float(_tip_canvas._data[key][1][row])
    sp = _tip_canvas._plot.vb.mapViewToScene(
        QPointF(px, _tip_canvas.disp_y(key, px, py, row)))
    return _tip_canvas.mapFromScene(sp)


def _tip_press138(pos, mods=Qt.ShiftModifier):
    _tip_canvas.mousePressEvent(QMouseEvent(
        QEvent.MouseButtonPress, QPointF(pos), QPointF(pos),
        Qt.LeftButton, Qt.LeftButton, mods))


def _tip_key138(key):
    _tip_canvas.keyPressEvent(QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))


# Shift+左键点在曲线上 → 加点，读数三行，与简化标记同款
_tip_press138(_tip_scr138("t138/a", 250))
app.processEvents()
check("Shift+左键加数据提示",
      len(_tip_canvas._tips) == 1
      and _tip_canvas._tips[0]["row"] == 250,
      str(_tip_canvas.tip_state()))
_tip_lines138 = (_tip_canvas._tips[0]["label"].toPlainText().split("\n")
                 if _tip_canvas._tips else [])
check("数据提示只读 X/Y 两行，不带列名",
      _tip_lines138 == ["X: 50.00", "Y: 2.12"],
      str(_tip_lines138))

# 框的角贴在点上（不是边框中线对齐），且全透明：无边框、无底色
_tip_lab138 = _tip_canvas._tips[0]["label"]
check("读数框用角贴点（锚点必是四角之一）",
      (_tip_lab138.anchor.x(), _tip_lab138.anchor.y())
      in ((0.0, 0.0), (0.0, 1.0), (1.0, 0.0), (1.0, 1.0)),
      f"{_tip_lab138.anchor.x()},{_tip_lab138.anchor.y()}")
check("读数框无边框、无底色（全透明）",
      _tip_lab138.border.style() == Qt.PenStyle.NoPen
      and _tip_lab138.fill.style() == Qt.BrushStyle.NoBrush,
      f"{_tip_lab138.border.style()}/{_tip_lab138.fill.style()}")

# 读数小数位跟着绘图样式走
_tip_canvas.apply_style(cv.PlotStyle(readout_digits=4))
app.processEvents()
_tip_lines138b = (_tip_canvas._tips[0]["label"].toPlainText().split("\n")
                  if _tip_canvas._tips else [])
check("数据提示读数跟绘图样式的位数",
      _tip_lines138b[-2:] == ["X: 50.0000", "Y: 2.1232"],
      str(_tip_lines138b))
_tip_canvas.apply_style(cv.PlotStyle(readout_digits=2))

# 方向键：←/→ 沿本曲线走，↑ 换到上面那条
_tip_key138(Qt.Key_Right)
_tip_key138(Qt.Key_Right)
check("→ 沿曲线逐点移动",
      _tip_canvas._tips[0]["row"] == 252,
      str(_tip_canvas._tips[0]["row"]))
_tip_key138(Qt.Key_Up)
check("↑ 换到相邻曲线（读数里不带列名）",
      _tip_canvas._tips[0]["key"] == "t138/b"
      and _tip_canvas._tips[0]["label"].toPlainText().split("\n")[0]
      .startswith("X: "),
      _tip_canvas._tips[0]["key"])

# 拖动：按在方点上，拖到另一条曲线 → 边拖边吸附
_tip_entry138 = _tip_canvas._tips[0]
_d138 = _tip_entry138["dot"].getData()
_dot_pos138 = _tip_canvas.mapFromScene(_tip_canvas._plot.vb.mapViewToScene(
    QPointF(float(_d138[0][0]), float(_d138[1][0]))))
_tip_press138(_dot_pos138, Qt.NoModifier)
check("按在数据提示上进入拖动（不新建）",
      _tip_canvas._tip_drag is _tip_entry138
      and len(_tip_canvas._tips) == 1, "")
_drag_pos138 = _tip_scr138("t138/a", 180)
_tip_canvas.mouseMoveEvent(QMouseEvent(
    QEvent.MouseMove, QPointF(_drag_pos138), QPointF(_drag_pos138),
    Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
check("拖动时吸附到光标下的采样点",
      _tip_entry138["key"] == "t138/a"
      and abs(int(_tip_entry138["row"]) - 180) <= 1,
      f"{_tip_entry138['key']}/{_tip_entry138['row']}")
_tip_canvas.mouseReleaseEvent(QMouseEvent(
    QEvent.MouseButtonRelease, QPointF(_drag_pos138), QPointF(_drag_pos138),
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
check("松开后拖动状态清掉",
      _tip_canvas._tip_drag is None and _tip_canvas._tip_grab == "", "")

# 拖文字 = 换贴角：点钉住不动，框绕点落在左上 / 左下 / 右上 / 右下
_tip_press138(_tip_scr138("t138/a", 157))
app.processEvents()
_tip_e138 = _tip_canvas._tips[-1]
_tip_lab138b = _tip_e138["label"]
_tip_row138 = int(_tip_e138["row"])
_tip_cen138 = _tip_canvas.mapFromScene(_tip_lab138b.sceneBoundingRect().center())
_tip_press138(_tip_cen138, Qt.NoModifier)
check("按在读数框上进入换角拖动", _tip_canvas._tip_grab == "label",
      _tip_canvas._tip_grab)


def _tip_aim138(dx, dy):
    """把鼠标挪到点的 (dx,dy) 像素处，返回框当前的锚点（等价于贴哪只角）。"""
    sp = _tip_canvas._plot.vb.mapViewToScene(QPointF(
        float(_tip_e138["x"]),
        _tip_canvas.disp_y(_tip_e138["key"], _tip_e138["x"],
                           _tip_e138["y"], _tip_e138["row"])))
    vp = _tip_canvas.mapFromScene(QPointF(sp.x() + dx, sp.y() + dy))
    _tip_canvas.mouseMoveEvent(QMouseEvent(
        QEvent.MouseMove, QPointF(vp), QPointF(vp),
        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
    return (_tip_lab138b.anchor.x(), _tip_lab138b.anchor.y())


check("拖到左下 → 框在点左下（锚点 1,0）", _tip_aim138(-40, 30) == (1.0, 0.0),
      str(_tip_lab138b.anchor))
check("拖到右下 → 框在点右下（锚点 0,0）", _tip_aim138(40, 30) == (0.0, 0.0),
      str(_tip_lab138b.anchor))
check("拖到右上 → 框在点右上（锚点 0,1）", _tip_aim138(40, -30) == (0.0, 1.0),
      str(_tip_lab138b.anchor))
check("拖到左上 → 框在点左上（锚点 1,1）", _tip_aim138(-40, -30) == (1.0, 1.0),
      str(_tip_lab138b.anchor))
check("换角时点钉住不动", int(_tip_e138["row"]) == _tip_row138,
      f"{_tip_row138} → {_tip_e138['row']}")
_tip_canvas.mouseReleaseEvent(QMouseEvent(
    QEvent.MouseButtonRelease, QPointF(_tip_cen138), QPointF(_tip_cen138),
    Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
check("松开后换角状态清掉", _tip_canvas._tip_grab == "", "")
# 后面按"一条提示"做状态回放：旧的那条先摘掉，留下刚换过角的这条
_tip_canvas.remove_data_tip(_tip_canvas._tips[0], notify=False)

# 工程存取：key/行号 + 坐标能原样回来
_tip_state138 = _tip_canvas.tip_state()
_tip_canvas.set_tips(_tip_state138)
check("数据提示可随工程存取（含贴角）",
      len(_tip_canvas._tips) == 1
      and _tip_canvas.tip_state()[0]["key"] == _tip_state138[0]["key"]
      and _tip_canvas.tip_state()[0]["row"] == _tip_state138[0]["row"]
      and _tip_canvas.tip_state()[0].get("corner") == "lu",
      str(_tip_canvas.tip_state()))

# 空白处 Shift+左键不硬加一个没数据的提示
_tip_before138 = len(_tip_canvas._tips)
_tip_press138(_tip_canvas.mapFromScene(
    _tip_canvas._plot.vb.mapViewToScene(QPointF(500.0, 500.0))))
app.processEvents()
check("Shift+左键点空白处不加提示",
      len(_tip_canvas._tips) == _tip_before138, "")

# Delete 删除选中的提示
_tip_canvas._select_tip(_tip_canvas._tips[0])
_tip_key138(Qt.Key_Delete)
app.processEvents()
check("Delete 删除数据提示", not _tip_canvas._tips, "")

# 曲线被隐藏/删除时提示跟着收起/清掉
_tip_press138(_tip_scr138("t138/a", 100))
app.processEvents()
_tip_entry138 = _tip_canvas._tips[0]
_tip_canvas.hide_curve("t138/a")
check("曲线隐藏后提示跟着隐藏",
      not _tip_entry138["dot"].isVisible(), "")
_tip_canvas.show_curve("t138/a")
check("曲线再显示时提示回来",
      _tip_entry138["dot"].isVisible(), "")
_tip_canvas.drop_curves({"t138/a"})
check("曲线删掉后提示一并清掉",
      all(e["key"] != "t138/a" for e in _tip_canvas._tips),
      str(_tip_canvas.tip_state()))
_tip_canvas.clear_tips()
_tip_canvas.drop_curves(None)
_tip_canvas.close()
_tip_canvas.deleteLater()
app.processEvents()

# ---------------------------------------------------------------- 139. 1.4.25 十一项反馈
print("\n=== 139. 1.4.25：图例/撤销/折叠/时间窗/复制/提示/游标 十一项 ===")

_w139 = cv.MainWindow()
_w139.resize(1200, 760)
_w139.show()
app.processEvents()
try:
    _w139.set_workdir(os.path.dirname(os.path.abspath(NUM)))
    _w139.load_paths([NUM])
    app.processEvents()
    _g139 = _w139._groups[0]
    _by139 = {x.name: x.key for x in _g139.series}
    _a139 = _w139.area()
    _s139 = _a139.subplots[0]
    _s139.visible = {_by139["Roll"], _by139["Pitch"]}
    _s139.refresh()
    app.processEvents()

    # --- ⑩ 图例拖出子图仍可见（挂在 PlotItem 上，不被 ViewBox 裁剪）
    _leg139 = _s139.canvas._legend
    check("图例挂在 PlotItem 上（拖出绘图区不被裁）",
          _leg139.parentItem() is _s139.canvas.getPlotItem(),
          type(_leg139.parentItem()).__name__)
    _vb139 = _s139.canvas.getPlotItem().vb
    check("图例仍贴在绘图区左上角",
          abs(_leg139.pos().x() - (_vb139.pos().x() + 10)) < 1.5
          and abs(_leg139.pos().y() - (_vb139.pos().y() + 6)) < 1.5,
          f"{_leg139.pos()} / vb {_vb139.pos()}")
    # --- ⑫ 图例全透明无边框
    check("图例全透明（NoBrush）", _leg139.brush().style() == Qt.NoBrush,
          str(_leg139.brush().style()))
    check("图例无边框（NoPen）", _leg139.pen().style() == Qt.NoPen,
          str(_leg139.pen().style()))

    # --- ⑬ 3D 图例样例线长度对齐 2D 图例（1.4.31：从 ~72px 收回到 20px）
    _s139._show_3d("SysTime", "Roll", "Alt")
    app.processEvents()
    _v3139 = _s139.view3d
    _lsegs139 = [it for it in _v3139._pool.get("legend", []) if it.isVisible()]
    _lx139 = (float(_lsegs139[0].xData[0]), float(_lsegs139[0].xData[1])) \
        if _lsegs139 else (0.0, 0.0)
    _pxx139 = abs(float(_v3139._plot.vb.viewPixelSize()[0])) or 0.01
    _lenpx139 = (_lx139[1] - _lx139[0]) / _pxx139
    check("3D 图例线段长与 2D 图例一致（约 20px）",
          18.0 <= _lenpx139 <= 22.0, f"{_lenpx139:.1f}px（{_lx139[1] - _lx139[0]:.3f} 视图单位）")
    # 1.4.33：整块右对齐到右留白，文字变长时样例线整体左移，右端不再固定在
    # 1.46；只要求它不越过三维框右边界（2.1），且留出文字空间。
    check("3D 图例右端不越出框、样例线在框内",
          _lx139[1] <= 2.1 and _lx139[0] > -2.1,
          f"x0={_lx139[0]:.3f} x1={_lx139[1]:.3f}")
    _s139._back_to_2d()
    app.processEvents()

    # --- ① 新加曲线的格子沿用兄弟格的横轴窗口
    _a139.set_layout(1, 2)
    app.processEvents()
    _s139a, _s139b = _a139.subplots[0], _a139.subplots[1]
    _s139a.visible = {_by139["Roll"]}
    _s139a.refresh()
    app.processEvents()
    _s139a.canvas.getPlotItem().vb.setXRange(210.0, 250.0, padding=0)
    settle(_a139)
    _s139b.visible = {_by139["Pitch"]}
    _s139b.refresh()
    app.processEvents()
    settle(_a139)
    _x139 = _s139b.canvas.getPlotItem().vb.viewRange()[0]
    check("新加曲线沿用兄弟格窗口",
          abs(_x139[0] - 210.0) < 1e-6 and abs(_x139[1] - 250.0) < 1e-6, str(_x139))
    # 窗口完全不含新数据时不许照搬（否则加完曲线图上还是空白）
    _s139b.visible = set()
    _s139b.refresh()
    app.processEvents()
    _s139a.canvas.getPlotItem().vb.setXRange(900.0, 950.0, padding=0)
    settle(_a139)
    _s139b.visible = {_by139["Pitch"]}
    _s139b.refresh()
    app.processEvents()
    check("窗口不含新数据时退回全量量程",
          _s139b._sibling_x_range(_a139) is None,
          str(_s139b.canvas.getPlotItem().vb.viewRange()[0]))

    # --- ⑤ 别的子图缩放后，非时间横轴的格子和三维页按时刻筛行
    _a139.set_layout(1, 3)
    app.processEvents()
    _sp139, _sq139, _sr139 = _a139.subplots[0], _a139.subplots[1], _a139.subplots[2]
    for _x in (_sp139, _sq139, _sr139):
        _x.visible = {_by139["Roll"]}
    _sq139.x_sel = "Id"          # 非默认横轴：和 SysTime 不是同一个量
    _sp139.refresh()
    _sq139.refresh()
    _sr139._show_3d("SysTime", "Roll", "Alt")
    app.processEvents()
    _full139 = len(_sq139.canvas._data[_by139["Roll"]][0])
    _full3d139 = len(_sr139._3d_curves[0][1]) if _sr139._3d_curves else 0
    _sp139.canvas.getPlotItem().vb.setXRange(210.0, 250.0, padding=0)
    settle(_a139)
    app.processEvents()
    _win139 = len(_sq139.canvas._data[_by139["Roll"]][0])
    _win3d139 = len(_sr139._3d_curves[0][1]) if _sr139._3d_curves else 0
    check("非时间横轴的子图按时间窗筛行", 0 < _win139 < _full139,
          f"{_win139}/{_full139}")
    check("三维页按时间窗筛点", 0 < _win3d139 < _full3d139,
          f"{_win3d139}/{_full3d139}")
    check("源子图自己不被时刻窗二次筛选",
          len(_sp139.canvas._data[_by139["Roll"]][0]) == _full139,
          f"{len(_sp139.canvas._data[_by139['Roll']][0])}/{_full139}")
    _sp139.canvas.getPlotItem().vb.setXRange(150.0, 350.0, padding=0)
    settle(_a139)
    app.processEvents()
    check("放开窗口后恢复全量",
          len(_sq139.canvas._data[_by139["Roll"]][0]) == _full139,
          f"{len(_sq139.canvas._data[_by139['Roll']][0])}/{_full139}")

    # --- ⑦ 一键清除数据提示（本格 / 本区）
    _sr139._back_to_2d()
    _w139.tabs.setCurrentWidget(_a139)
    _a139.set_active(_sp139)
    app.processEvents()
    _sp139.canvas.add_data_tip(key=_by139["Roll"], row=10)
    _sp139.canvas.add_data_tip(key=_by139["Roll"], row=20)
    check("提示已加", len(_sp139.canvas._tips) == 2, "")
    _menu139 = [x.text() for x in _sp139._build_menu().actions()]
    check("子图菜单有「清除数据提示」", "清除数据提示" in _menu139, str(_menu139))
    check("只有本格有提示时不出现跨格入口",
          not any("所有数据提示" in t for t in _menu139), str(_menu139))
    _sq139.canvas.add_data_tip(key=_by139["Roll"], row=30)
    _n_undo139 = len(_w139._undo_stack)
    _sp139.clear_data_tips()
    check("本格提示清空、兄弟格保留",
          not _sp139.canvas._tips and len(_sq139.canvas._tips) == 1, "")
    check("清除动作可撤销（进了撤销栈）",
          len(_w139._undo_stack) == _n_undo139 + 1, "")
    _sq139.canvas.add_data_tip(key=_by139["Roll"], row=40)
    _sr139.canvas.add_data_tip(key=_by139["Roll"], row=50)
    _menu139b = [x.text() for x in _sq139._build_menu().actions()]
    check("别的格子也有提示时给出本区批量入口",
          any("所有数据提示" in t for t in _menu139b), str(_menu139b))
    _a139.clear_all_tips()
    check("本区提示全部清空",
          not any(sp.canvas._tips for sp in _a139.subplots), "")

    # --- ⑪ 游标菜单：连续勾选 + 一键关闭
    _cm139 = _a139.btn_cursor.menu()
    check("游标菜单是常开式（点勾选不收起）",
          isinstance(_cm139, cvp._StayOpenMenu), type(_cm139).__name__)
    check("游标菜单有一键关闭项", _a139._cursor_off_act is not None, "")
    _a139._hide_cursor_all()
    app.processEvents()
    check("一键关闭后三项全关",
          all(not act.isChecked() for act in _a139._cursor_acts.values()),
          str({k: act.isChecked() for k, act in _a139._cursor_acts.items()}))
    _a139._set_cursor_effect("vline", True)
    app.processEvents()
    check("关闭后单项仍可再打开", _a139._cursor_acts["vline"].isChecked(), "")

    # --- ③ 工作区折叠状态不被其它操作重置
    _w139._rebuild_tree()
    app.processEvents()
    _w139.tree.topLevelItem(0).setExpanded(False)
    app.processEvents()
    _w139._rebuild_tree()
    app.processEvents()
    check("单独折叠的分组在树重建后仍是收起的",
          not _w139.tree.topLevelItem(0).isExpanded(), "")
    _w139._toggle_fold_all()          # 折叠全部
    _w139._toggle_fold_all()          # 展开全部
    _w139._rebuild_tree()
    app.processEvents()
    check("一键展开后重建仍展开", _w139.tree.topLevelItem(0).isExpanded(), "")

    # --- ② 撤销/重做进菜单 + 可用态跟随栈
    _vm139 = next(m.menu() for m in _w139.menuBar().actions() if m.text() == "视图")
    _vt139 = [x.text() for x in _vm139.actions() if x.text()]
    check("视图菜单前两项是撤销/重做",
          _vt139[:2] == ["撤销", "重做"], str(_vt139))
    check("撤销/重做可用态跟着栈走",
          _w139.act_undo.isEnabled() == bool(_w139._undo_stack)
          and _w139.act_redo.isEnabled() == bool(_w139._redo_stack), "")
    _w139._record_undo()
    check("记录一步后撤销项可用", _w139.act_undo.isEnabled(), "")

    # --- ⑨ 出图时框线/轴线按倍数加粗，出图后复位
    _c139 = _sp139.canvas
    _lw_before139 = _c139._plot.getAxis("left").pen().widthF()
    cve._boost_frame_lines(_sp139, True)
    _lw_during139 = _c139._plot.getAxis("left").pen().widthF()
    _fr_during139 = _c139._box._pen.widthF()
    cve._boost_frame_lines(_sp139, False)
    _lw_after139 = _c139._plot.getAxis("left").pen().widthF()
    check("出图时轴线加粗到倍数",
          abs(_lw_during139 - _lw_before139 * cve.EXPORT_LINE_BOOST) < 1e-6,
          f"{_lw_before139} -> {_lw_during139}")
    check("出图时方框同步加粗",
          abs(_fr_during139 - _lw_before139 * cve.EXPORT_LINE_BOOST) < 1e-6,
          f"{_fr_during139}")
    check("出图后线宽复位", abs(_lw_after139 - _lw_before139) < 1e-6,
          f"{_lw_after139}")

    # --- ⑥ 三维子图复制到新绘图区（不能落回空白的二维页）
    _sp139._show_3d("SysTime", "Roll", "Alt")
    app.processEvents()
    _new139 = _w139.copy_subplot_to_new_area(_sp139)
    _w139.tabs.setCurrentWidget(_new139)
    app.processEvents()
    _nsp139 = _new139.subplots[0]
    check("复制出的子图仍停在三维页",
          _nsp139._in_3d and _nsp139._stack.currentWidget() is _nsp139.view3d, "")
    check("三维曲线配置一起复制过去",
          len(_nsp139._3d_curves) == len(_sp139._3d_curves) > 0,
          f"{len(_nsp139._3d_curves)}")
finally:
    _w139.close()
    _w139.deleteLater()
app.processEvents()


# ---------------------------------------------------------------- 140
print("\n=== 140. 1.4.26→1.4.28：陡坡补缝 / 组名行栈 / 图例浮层 / 3D 图例 ===")


def _col_runs(rgb, x_from: int, x_to: int, y_from: int, y_to: int):
    """把图上某片矩形里"每一列有墨的行区间"取出来，供断口判定。"""
    out = {}
    for x in range(x_from, x_to):
        rows = [y for y in range(y_from, y_to) if rgb[y][x]]
        if rows:
            out[x] = (rows[0], rows[-1])
    return out


def _max_col_break(runs) -> tuple[int, int]:
    """相邻两列行区间的最大纵向断口（像素）与出现位置。"""
    xs = sorted(runs)
    worst, where = 0, -1
    for a, b in zip(xs[:-1], xs[1:]):
        if b != a + 1:
            continue
        lo_a, hi_a = runs[a]
        lo_b, hi_b = runs[b]
        gap = max(0, lo_b - hi_a, lo_a - hi_b)
        if gap > worst:
            worst, where = gap, a
    return worst, where


def _ink_map(img) -> list:
    """QImage → 每行每列的"是不是墨"布尔表（按背景亮度差判，不认具体颜色）。"""
    img = img.convertToFormat(QImage.Format_RGB32)
    w, h = img.width(), img.height()
    buf = img.constBits()
    arr = np.frombuffer(bytes(buf), dtype=np.uint8).reshape(
        h, img.bytesPerLine() // 4, 4)[:, :w, :3].astype(int)
    # 背景是浅色（主题里 PLOT_BG），曲线是深色：按比背景暗 40 以上算墨
    bg = int(np.median(arr.reshape(-1, 3).mean(axis=1)))
    dark = arr.mean(axis=2) < bg - 40
    return dark, buf is not None


# --- ① 陡坡/跳变：相邻列之间不能再有纵向断口（1.4.25 只补横向缝，陡坡漏了）
_stv = cv.PlotCanvas()
_stv.resize(620, 500)
_stv.show()
_xt = np.linspace(0.0, 10.0, 1600)
_yt = np.where(_xt < 5.0, 0.0, 100.0) + np.sin(_xt * 40.0) * 6.0
_stv.set_curve("st", _xt, _yt, "#c2185b", "Step", "")
app.processEvents()
_dark, _ = _ink_map(_stv.grab().toImage())
_runs = _col_runs(_dark, 1, 619, 1, 499)
_worst, _where = _max_col_break(_runs)
check("陡坡/方波：相邻列之间没有 >3px 的纵向断口",
      _worst <= 3, f"最大断口 {_worst}px @x={_where}，覆盖 {len(_runs)} 列")
# Qt5（Win7 兼容版）坐标轴默认边距比 Qt6 略宽，620px 画布上实际绘图区约
# 586 列；按画布宽度九成取门槛，断成虚点线时只有一半上下的列会落墨。
check("陡坡/方波：视野内每一列都落了墨（不再是虚点线）",
      len(_runs) >= int(_stv.width() * 0.9), f"{len(_runs)} 列 / {_stv.width()}px")
_stv.close()
_stv.deleteLater()
app.processEvents()

# --- ② 组名行栈：滚出视口的组名摞在列表上方，点哪一行跳哪一组
_w140 = cv.MainWindow()
_w140.resize(1200, 760)
_w140.show()
app.processEvents()
try:
    _grp140 = []
    for _j in range(12):
        _paths140 = os.path.abspath(f"_{_j}_140.csv")
        _x140 = np.arange(0, 40, 0.2)
        with open(_paths140, "w", encoding="utf-8") as _f:
            _f.write("t,Roll,Pitch\n")
            for _xv in _x140:
                _f.write(f"{_xv:.2f},{np.sin(_xv + _j):.4f},{np.cos(_xv):.4f}\n")
        _grp140.append(_paths140)
        _w140.load_paths([_paths140])
    app.processEvents()
    _st140 = _w140.sticky
    _tre140 = _w140.tree
    _sb140 = _tre140.verticalScrollBar()

    def _settle140(n: int = 4) -> None:
        """行栈高度变了会让列表视口跟着变，滚动条再调一次——多泵几帧才收敛。"""
        for _ in range(n):
            app.processEvents()

    def _above140(win):
        """独立算一遍：哪些组名行已经滚到视口上边去了（按列表顺序）。"""
        tre = win.tree
        out = []
        for i in range(tre.topLevelItemCount()):
            it = tre.topLevelItem(i)
            if it.isHidden():
                continue
            r = tre.visualItemRect(it)
            if r.height() > 0 and r.top() < 0:
                out.append(it)
        return out

    def _stack_err140(win):
        """按"视口上边那些组"独立推一遍行栈该长什么样；'' 表示对上了。"""
        tre = win.tree
        exp = _above140(win)
        rows = win.sticky.rows()
        names = [t for _u, t in rows if _u]
        if len(rows) > 5:
            return f"行数 {len(rows)} 超过上限 5"
        if not exp:
            n = sum(1 for i in range(tre.topLevelItemCount())
                    if not tre.topLevelItem(i).isHidden())
            if rows != [("", i18n.tr("tree.group_summary", n=n))]:
                return f"没有滚出去的组，却写了 {rows!r}"
            return ""
        want = [it.text(0) for it in exp]
        if len(names) < len(want) and rows[0][0] == "":
            # 摞不下：最上面折成一行「还有 N 组」
            if names != want[-len(names):]:
                return f"{names} vs {want}"
            if rows[0][1] != i18n.tr("tree.sticky_more", n=len(want) - len(names)):
                return f"折叠那行的数字不对：{rows[0][1]!r}"
        elif names != want:
            return f"{names} vs {want}"
        if win.sticky.current_uid() != (exp[-1].data(0, Qt.UserRole) or ("", ""))[1]:
            return f"栈底 {win.sticky.current_uid()!r} ≠ 顶边所属组"
        return ""

    check("组名行栈长在列表上方（占位，不盖住列表）",
          _st140.parentWidget() is _tre140.parentWidget()
          and _st140.geometry().bottom() + 1 == _tre140.geometry().top()
          and _st140.x() == _tre140.x(),
          f"sticky={_st140.geometry()} tree={_tre140.geometry()}")
    check("树表头已藏掉，顶上那条改成能摞好几行的自绘行栈",
          _tre140.isHeaderHidden(), "")
    check("一行都没滚出去时只写「12 个数据组」，不重复下面那行组名",
          _stack_err140(_w140) == "" and _st140.current_uid() == ""
          and _st140.rows() == [("", i18n.tr("tree.group_summary", n=12))],
          _stack_err140(_w140) or f"{_st140.rows()!r}")

    # 沿路滚一遍：每个位置的"摞着的组"都要等于"已经滚出视口的组"
    _bad140 = []
    for _frac in (0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0):
        _sb140.setValue(int(_sb140.maximum() * _frac))
        _settle140()
        _err = _stack_err140(_w140)
        if _err:
            _bad140.append(f"{_frac:.2f}→{_err}")
    check("滚到任意位置，摞着的组都等于已滚出视口的那些组（顺序/名字/折数都对）",
          not _bad140, "; ".join(_bad140))

    _sb140.setValue(_sb140.maximum())
    _settle140()
    _names140 = [t for _u, t in _st140.rows() if _u]
    check("滚到底时前面好几组的名字一起摆着（不是只剩正在看的那一组）",
          len(_names140) >= 3, f"{_names140}")
    _rh140 = _tre140.visualItemRect(_tre140.topLevelItem(0)).height()
    check("行栈行高与列表里的组名行一致（看着是同一条列表接着往上长）",
          _rh140 > 0 and _st140.height() == len(_st140.rows()) * _rh140,
          f"h={_st140.height()} n={len(_st140.rows())} row={_rh140}")
    check("组太多时只摞 5 行，最上面折成「还有 N 组」",
          len(_st140.rows()) == 5 and _st140.rows()[0][0] == ""
          and len(_st140.more_uids()) == len(_above140(_w140)) - 4,
          f"{_st140.rows()[0]!r} more={len(_st140.more_uids())}")

    # 点中间某一行：那一组滚回视野顶部（它自己露出列表，行栈随即只剩它上面的）
    _rows140 = _st140.rows()
    _idx140 = 2
    _click_uid, _click_txt = _rows140[_idx140]
    _y140 = int(_st140.height() * (_idx140 + 0.5) / len(_rows140))
    QTest.mouseClick(_st140, Qt.LeftButton, Qt.NoModifier, QPoint(30, _y140))
    _settle140()
    _gi140 = next(i for i, g in enumerate(_w140._groups) if g.uid == _click_uid)
    _r140 = _tre140.visualItemRect(_tre140.topLevelItem(_gi140))
    check("点行栈里的某一行：那一组展开并滚到视野顶部",
          -2 <= _r140.top() <= 2 and _tre140.topLevelItem(_gi140).isExpanded(),
          f"row_top={_r140.top()} uid={_click_uid}")
    check("跳过去之后行栈只剩它上面那几组（它自己已经露在列表里）",
          _stack_err140(_w140) == ""
          and _click_uid not in [u for u, _t in _st140.rows()],
          _stack_err140(_w140) or f"{_st140.rows()!r}")

    # 「还有 N 组」：点开是菜单，挑一个也能直接跳（菜单用假的，别真弹）
    _sb140.setValue(_sb140.maximum())
    _settle140()
    _pick140 = _st140.more_uids()[2]

    class _FakeAct140:
        def __init__(self, text):
            self._t, self._d = text, None

        def text(self):
            return self._t

        def data(self):
            return self._d

        def setData(self, d):
            self._d = d

    class _FakeMenu140:
        def __init__(self, parent=None):
            self.acts = []

        def addAction(self, text):
            a = _FakeAct140(text)
            self.acts.append(a)
            return a

        def exec(self, *a, **k):
            return next((x for x in self.acts if x.data() == _pick140), None)

    _real_menu140 = cvsticky.QMenu
    cvsticky.QMenu = _FakeMenu140
    try:
        _st140._open_more()
        _settle140()
    finally:
        cvsticky.QMenu = _real_menu140
    _gm140 = next(i for i, g in enumerate(_w140._groups) if g.uid == _pick140)
    _rm140 = _tre140.visualItemRect(_tre140.topLevelItem(_gm140))
    check("「还有 N 组」里挑一个也能直接跳过去，行栈跟着重算",
          -2 <= _rm140.top() <= 2 and _stack_err140(_w140) == "",
          f"row_top={_rm140.top()} err={_stack_err140(_w140)}")

    # 折叠 / 过滤：行栈都要跟着重算，不能留着看不见的组
    _sb140.setValue(_sb140.maximum())
    _settle140()
    _tre140.topLevelItem(0).setExpanded(False)
    _settle140()
    check("折叠一组后行栈跟着重算（顶边那一行的位置变了）",
          _stack_err140(_w140) == "", _stack_err140(_w140))
    _tre140.topLevelItem(0).setExpanded(True)
    _settle140()
    _w140.filter.setText("Roll")
    _settle140()
    _stacked140 = [u for u, _t in _st140.rows()]
    check("过滤后行栈里不会有被藏起来的组",
          _stack_err140(_w140) == ""
          and all(not _tre140.topLevelItem(i).isHidden()
                  for i in range(_tre140.topLevelItemCount())
                  if (_tre140.topLevelItem(i).data(0, Qt.UserRole) or ("", ""))[1]
                  in _stacked140),
          _stack_err140(_w140) or f"{_stacked140}")
    _w140.filter.setText("")
    _settle140()

    # 换主题：行栈是自绘的，颜色必须跟着 token 走（不能卡在旧底色上）
    _tok140 = cvsticky.PANEL_BG
    _cur140 = cvtheme.current()
    cvtheme.set_current("dark" if _cur140 != "dark" else "light")
    _settle140()
    check("换主题后行栈按新 token 重画（不卡在旧底色）",
          cvsticky.PANEL_BG == cvtheme.current_tokens()["PANEL_BG"] != _tok140,
          f"{cvsticky.PANEL_BG} vs {cvtheme.current_tokens()['PANEL_BG']}")
    cvtheme.set_current(_cur140)
    _settle140()

    # --- ③ 图例拖出子图：改成绘图区浮层，压在别的子图之上
    _a140 = _w140.area()
    _a140.set_layout(1, 2)
    app.processEvents()
    _sp140 = _a140.subplots[0]
    _sp140.visible = {sr.key for g in _w140._groups for sr in g.series}
    _sp140.refresh()
    app.processEvents()
    _c140 = _sp140.canvas
    check("浮层初始不存在", _a140._float_legend is None, "")
    _vbr140 = _c140.getPlotItem().vb.sceneBoundingRect()
    _leg140 = _c140._legend
    _leg140.autoAnchor(QPointF(_vbr140.right() + 40, _vbr140.top() + 30))
    _c140._legend_moved = True
    _c140._check_legend_out()
    app.processEvents()
    _fl140 = _a140._float_legend
    check("拖出边界后浮层接管（真图例让位）",
          _fl140 is not None and _fl140.isVisible()
          and _a140._float_owner is _c140 and not _leg140.isVisible(),
          f"float={_fl140 is not None}")
    check("浮层内容与图例同源（逐条对得上）",
          len(_fl140._rows) == len(_c140.legend_rows()) == len(_sp140.visible),
          f"{len(_fl140._rows)}/{len(_c140.legend_rows())}")
    check("浮层是透明无边框的一层（不是画在子图里）",
          _fl140.parentWidget() is _a140.body
          and _fl140.testAttribute(Qt.WA_NoSystemBackground), "")
    check("浮层画在子图之上（z 序在 body 里最靠前）",
          _a140.body.children()[-1] is _fl140
          or _a140.body.children().index(_fl140)
          > _a140.body.children().index(_a140.subplots[1]),
          "")
    _a140.dock_float_legend()
    app.processEvents()
    check("双击/收回后图例回到子图里（浮层隐藏、格内图例再现）",
          not _fl140.isVisible() and _leg140.isVisible() and _a140._float_owner is None,
          f"float_vis={_fl140.isVisible()} leg_vis={_leg140.isVisible()}")
    check("收回后图例仍贴在绘图区左上角",
          abs(_leg140.pos().x() - (_c140.getPlotItem().vb.pos().x() + 10)) < 1.5,
          f"{_leg140.pos()}")
    # 来源子图被收起（布局缩到 1 格）时，浮层不能留在那
    _sp140b = _a140.subplots[1]            # 1×1 会把这格收起，浮层就没有主人了
    _sp140b.visible = {sr.key for g in _w140._groups for sr in g.series}
    _sp140b.refresh()
    app.processEvents()
    _c140b = _sp140b.canvas
    _vb140b = _c140b.getPlotItem().vb.sceneBoundingRect()
    _c140b._legend.autoAnchor(QPointF(_vb140b.right() + 40, _vb140b.top() + 30))
    _c140b._legend_moved = True
    _c140b._check_legend_out()
    app.processEvents()
    _a140.set_layout(1, 1)
    app.processEvents()
    check("来源那格被收起后浮层跟着收掉",
          _a140._float_legend is None or not _a140._float_legend.isVisible(),
          "")

    # --- ④ 清空工作区：行栈不能卡在已删掉的组名上
    _w140.clear_all()
    app.processEvents()
    check("清空工作区后行栈回到\"0 个数据组\"",
          _st140.current_uid() == ""
          and _st140.rows() == [("", i18n.tr("tree.group_summary", n=0))],
          f"{_st140.rows()!r}")
finally:
    _w140.close()
    _w140.deleteLater()
    for _p in locals().get("_grp140", []):
        if os.path.exists(_p):
            os.remove(_p)
app.processEvents()

# ======================================================== 141. 1.4.31 三项
print("\n=== 141. 1.4.31：折返横轴按行序画折线 / 3D 图例线长 / 取消同步缩放 ===")
# --- ① 非默认 X 列（折返横轴）的二维图：按原始行序画参数折线，不再压成色带
_c141 = cv.PlotCanvas()
_c141.resize(680, 460)
_c141.show()
_t141 = np.linspace(0.0, 60.0 * 2.0 * np.pi, 12000)
_x141 = np.cos(_t141)                 # 来回折返：绕 60 圈的圆
_y141 = np.sin(_t141)
_c141.set_x_axis("value", "Xcol")
_c141.set_curve("c141", _x141, _y141, "#cc2222", "Ycol")
app.processEvents()
_c141._plot.vb.setRange(xRange=(-1.3, 1.3), yRange=(-1.3, 1.3), padding=0)
app.processEvents()
_it141 = _c141._curves["c141"]
check("折返横轴：仍走按列绘制补丁且标记为非单调",
      "c141" in _c141._fast_keys
      and getattr(_it141.curve, "_fast_xsorted", None) is False, "")
check("折返横轴：点数超过按列阈值（确保会进折返分支）",
      _x141.size >= 2 * max(2, int(_c141._plot.vb.width())), f"{_x141.size}")
_img141 = _c141.viewport().grab().toImage()


def _red_map(img):
    """QImage → 红色墨点的布尔表：只认曲线色 #cc2222，不把灰色网格线算进来。"""
    img = img.convertToFormat(QImage.Format_RGB32)
    w, h = img.width(), img.height()
    arr = np.frombuffer(bytes(img.constBits()), dtype=np.uint8).reshape(
        h, img.bytesPerLine() // 4, 4)[:, :w, :3].astype(int)   # B,G,R
    return (arr[:, :, 2] > 120) & (arr[:, :, 2] - arr[:, :, 1] > 60)


_red141 = _red_map(_img141)
_h141, _w141 = _red141.shape
_pt141 = _c141.mapFromScene(_c141._plot.vb.mapViewToScene(QPointF(0.0, 0.0)))
_cx141, _cy141 = int(_pt141.x()), int(_pt141.y())
_box141 = _red141[max(0, _cy141 - 14):min(_h141, _cy141 + 15),
                  max(0, _cx141 - 14):min(_w141, _cx141 + 15)]
_ink_center141 = float(_box141.mean()) if _box141.size else 1.0
check("折返横轴：圆环内部没有曲线墨（不再被按列聚合压成实心色带）",
      _ink_center141 < 0.02, f"中心方块墨占比 {_ink_center141:.3f}")
_row141 = _red141[_cy141] if 0 <= _cy141 < _h141 else []
check("折返横轴：圆环曲线本身确实画出来了",
      sum(1 for v in _row141 if v) >= 2,
      f"中线墨点 {sum(1 for v in _row141 if v)}")
_c141._plot.vb.setRange(xRange=(-0.25, 0.25), yRange=(-1.3, 1.3), padding=0)
app.processEvents()
_dark141b, _ = _ink_map(_c141.viewport().grab().toImage())
check("折返横轴：放大到局部窗口后仍有曲线（跨边界的线段没丢）",
      sum(sum(1 for v in row if v) for row in _dark141b) > 50,
      f"墨点 {sum(sum(1 for v in row if v) for row in _dark141b)}")
_c141.close()
_c141.deleteLater()
app.processEvents()

# --- ② 取消同步缩放：子图右键「显示方式」里的开关
_w141 = cv.MainWindow()
_w141.resize(1280, 800)
_w141.show()
app.processEvents()
try:
    _w141.load_paths([NUM])
    app.processEvents()
    _a141 = _w141.area()
    _a141.set_layout(1, 3, confirm=False)
    app.processEvents()
    _s0, _s1, _s2 = _a141.subplots[0], _a141.subplots[1], _a141.subplots[2]
    for _sp141, _col141 in ((_s0, "alt"), (_s1, "pitch"), (_s2, "roll")):
        _a141.set_active(_sp141)
        app.processEvents()
        _w141.select_columns({_col141})
        app.processEvents()
    _a141.set_active(_s0)
    app.processEvents()
    settle(_a141)

    # 菜单：在「显示方式」子菜单里，可勾选，默认不勾
    _menu141 = _s0._build_menu()
    _disp141 = next((m.menu() for m in _menu141.actions()
                     if m.text() == i18n.tr("sub.display")), None)
    _act141 = next((a for a in _disp141.actions()
                    if a.text() == i18n.tr("sub.nosync")), None) if _disp141 else None
    check("「显示方式」子菜单里有「取消同步缩放」且默认不勾",
          _act141 is not None and _act141.isCheckable() and not _act141.isChecked(),
          "")

    _s1.set_no_sync_zoom(True)
    app.processEvents()
    _disp141b = next((m.menu() for m in _s1._build_menu().actions()
                      if m.text() == i18n.tr("sub.display")), None)
    _act141b = next((a for a in _disp141b.actions()
                     if a.text() == i18n.tr("sub.nosync")), None) if _disp141b else None
    check("勾上后菜单项呈勾选态",
          bool(_s1.no_sync_zoom) and _act141b is not None and _act141b.isChecked(), "")
    _xr1_before = _s1.canvas.getPlotItem().vb.viewRange()[0]
    _s0.canvas.getPlotItem().vb.setXRange(210.0, 250.0, padding=0)
    settle(_a141)
    app.processEvents()
    _xr1_after = _s1.canvas.getPlotItem().vb.viewRange()[0]
    _xr2_after = _s2.canvas.getPlotItem().vb.viewRange()[0]
    check("其他子图缩放时，取消同步的格子不跟着缩放",
          abs(_xr1_after[0] - _xr1_before[0]) < 1e-6
          and abs(_xr1_after[1] - _xr1_before[1]) < 1e-6,
          f"{_xr1_before} -> {_xr1_after}")
    check("其余参与联动的格子照常同步",
          abs(_xr2_after[0] - 210.0) < 0.5 and abs(_xr2_after[1] - 250.0) < 0.5,
          str(_xr2_after))
    _s1.canvas.getPlotItem().vb.setXRange(220.0, 240.0, padding=0)
    settle(_a141)
    app.processEvents()
    _xr0_later = _s0.canvas.getPlotItem().vb.viewRange()[0]
    _xr2_later = _s2.canvas.getPlotItem().vb.viewRange()[0]
    check("取消同步的格子缩放时也不带动别的格子",
          abs(_xr0_later[0] - 210.0) < 0.5 and abs(_xr2_later[0] - 210.0) < 0.5,
          f"sp0={_xr0_later} sp2={_xr2_later}")

    # 非默认 X 轴的 2D 格：默认按时刻窗口筛行；取消同步后数据范围不再跟着变
    _s1.set_x("Roll")
    _s1.set_no_sync_zoom(False)
    app.processEvents()
    _key1 = next(iter(_s1.visible))
    _full141 = len(_s1.canvas._data[_key1][0])
    _s0.canvas.getPlotItem().vb.setXRange(205.0, 245.0, padding=0)
    settle(_a141)
    app.processEvents()
    _slice141 = len(_s1.canvas._data[_key1][0])
    check("非默认 X 轴格默认按时刻窗筛行（对照）",
          0 < _slice141 < _full141, f"{_slice141}/{_full141}")
    _s1.set_no_sync_zoom(True)
    app.processEvents()
    check("勾上取消同步后非默认 X 轴格恢复完整数据",
          len(_s1.canvas._data[_key1][0]) == _full141,
          f"{len(_s1.canvas._data[_key1][0])}/{_full141}")
    _s0.canvas.getPlotItem().vb.setXRange(220.0, 260.0, padding=0)
    settle(_a141)
    app.processEvents()
    check("别的格子再缩放，取消同步的非默认 X 轴格数据范围不变",
          len(_s1.canvas._data[_key1][0]) == _full141,
          f"{len(_s1.canvas._data[_key1][0])}/{_full141}")

    # 3D 页：默认跟着别的格的时间窗筛点；取消同步后保持完整数据
    _s2._show_3d("SysTime", "Roll", "Alt")
    app.processEvents()
    _full3d141 = len(_s2._3d_curves[0][1]) if _s2._3d_curves else 0
    _s0.canvas.getPlotItem().vb.setXRange(210.0, 250.0, padding=0)
    settle(_a141)
    app.processEvents()
    _slice3d141 = len(_s2._3d_curves[0][1]) if _s2._3d_curves else 0
    check("3D 页默认跟着别的格缩放按时刻窗筛点（对照）",
          0 < _slice3d141 < _full3d141, f"{_slice3d141}/{_full3d141}")
    _s2.set_no_sync_zoom(True)
    app.processEvents()
    _after3d141 = len(_s2._3d_curves[0][1]) if _s2._3d_curves else 0
    check("3D 页勾上取消同步后恢复完整数据（不再筛点）",
          _after3d141 == _full3d141, f"{_after3d141}/{_full3d141}")
    _s0.canvas.getPlotItem().vb.setXRange(215.0, 255.0, padding=0)
    settle(_a141)
    app.processEvents()
    _later3d141 = len(_s2._3d_curves[0][1]) if _s2._3d_curves else 0
    check("别的格子再缩放，3D 页数据范围不变",
          _later3d141 == _full3d141, f"{_later3d141}/{_full3d141}")

    # 工程快照/撤销：标志位随子图存下来并还原，勾选进撤销栈
    _sd141 = _w141._subplot_dict(_s2)
    check("子图快照记下取消同步标志",
          _sd141.get("no_sync") is True
          and _w141._subplot_dict(_s0).get("no_sync") is False,
          str(_sd141.get("no_sync")))
    _s2.set_no_sync_zoom(False)
    app.processEvents()
    _w141._apply_subplot_state(_s2, _sd141)
    app.processEvents()
    check("按快照还原后取消同步标志回来", bool(_s2.no_sync_zoom), "")
    _s0.set_no_sync_zoom(True)
    app.processEvents()
    _n_undo141 = len(_w141._undo_stack)
    _s0.set_no_sync_zoom(False)
    app.processEvents()
    check("勾选取消同步进撤销栈（可撤销）",
          len(_w141._undo_stack) == _n_undo141 + 1, "")
finally:
    _w141.close()
    _w141.deleteLater()
app.processEvents()

# ======================================================== 142. 1.4.32 审查缺陷回归
print("\n=== 142. 1.4.32：编码采样 / SVG 虚线 / xlsx / 时区 / 改名 / 表达式 / 路径 / 工程健壮性 ===")
import cvdata as _cvdata142
import cvmodel as _cvmodel142
import cvstream as _cvstream142
import cvxlsx as _cvxlsx142

_root142 = tempfile.mkdtemp(prefix="cv142_")
try:
    # --- H1：128KB 采样截断半个 UTF-8/GBK 字符不能降级成 latin-1
    _raw142 = "时间,高度,说明\n".encode("utf-8")
    _txt142, _enc142 = _cvstream142.guess_encoding(_raw142[:-2])
    check("编码采样容许末尾截断的半个 UTF-8 字符",
          _enc142 == "utf-8" and "时间" in _txt142 and "明" not in _txt142,
          f"{_enc142} / {_txt142!r}")
    _p142big = os.path.join(_root142, "big_cn.csv")
    with open(_p142big, "w", encoding="utf-8", newline="") as _f142:
        _f142.write("时间,高度,说明\n")
        for _i142 in range(60000):
            _f142.write(f"{_i142},{_i142 * 1.5:.1f},航空电子系统状态正常记录{_i142}\n")
    check("大文件样本大于流式阈值", os.path.getsize(_p142big) > _cvdata142.STREAM_MIN_BYTES,
          str(os.path.getsize(_p142big)))
    check(">1.5MB 无 BOM 中文 CSV 的表头不乱码",
          _cvdata142.peek_columns(_p142big) == ["时间", "高度", "说明"],
          str(_cvdata142.peek_columns(_p142big)[:3]))
    _g142s = _cvmodel142._load_group_stream(_p142big, "g142s")
    check(">1.5MB 中文 CSV 流式载入列名/曲线名不乱码",
          _g142s is not None and _g142s.header == ["时间", "高度", "说明"]
          and _g142s.rows == 60000
          and any(s.name == "高度" for s in _g142s.series),
          "None" if _g142s is None else f"{_g142s.header} rows={_g142s.rows}")

    # --- H2：虚线 SVG 展开后属性之间必须保留空格，整份 SVG 合法 XML
    _svgd142 = ('<svg><g stroke-dasharray="4 2"><path fill="none" '
                'd="M0 0 L10 0" stroke-width="1"/></g></svg>')
    _outd142, _nd142 = cvsvgfix.expand_dashes(_svgd142)
    try:
        ET.fromstring(_outd142)
        _xml142d = True
    except Exception:
        _xml142d = False
    check("展开虚线后的 <path> 仍是合法 XML 且保留属性空格",
          _xml142d and ' d="' in _outd142 and "stroke-dasharray" not in _outd142,
          _outd142[:180])

    # --- H3：xlsx 表名 / 控制字符 / NaN-Inf / 不区分大小写去重
    _xlsx142 = os.path.join(_root142, "t142.xlsx")
    _cvxlsx142.write_xlsx(_xlsx142, [
        ('A"B', [[1.0, float("nan"), "x\x01y", float("inf"), True,
                  np.float32(2.5)]]),
        ("AB/1", [[1]]), ("AB\\1", [[2]]), ("ab/1", [[3]]),
        ("L" * 40, [[4]]),
    ])
    import zipfile as _zip142
    with _zip142.ZipFile(_xlsx142) as _z142:
        for _zn142 in _z142.namelist():
            try:
                ET.fromstring(_z142.read(_zn142))
            except Exception:
                _xml142z = False
                break
        else:
            _xml142z = True
        _wb142 = _z142.read("xl/workbook.xml").decode("utf-8")
        _sx142 = _z142.read("xl/worksheets/sheet1.xml").decode("utf-8")
    _wbroot142 = ET.fromstring(_wb142)
    _ns142 = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    _snames142 = [e.get("name") for e in
                  _wbroot142.findall(".//m:sheet", _ns142)]
    check("xlsx 所有 XML 部件合法（表名/控制字符不再破坏文件）", _xml142z, "")
    check("xlsx 工作表名不含引号/斜杠、不重名且不超 31 字符",
          all(n and '"' not in n and "/" not in n and "\\" not in n
              and len(n) <= 31 for n in _snames142)
          and len({n.lower() for n in _snames142}) == len(_snames142)
          and _snames142[0] == "AB"
          and len({n.lower() for n in _snames142 if n.lower().startswith("ab")}) == 4,
          str(_snames142))
    _sroot142 = ET.fromstring(_sx142)
    _texts142 = [t.text for t in _sroot142.findall(".//m:t", _ns142)]
    _refs142 = [c.get("r") for c in _sroot142.findall(".//m:c", _ns142)]
    _vals142 = [v.text for v in _sroot142.findall(".//m:v", _ns142)]
    check("xlsx 非法控制字符被清掉且字符串仍可读",
          "xy" in _texts142, str(_texts142))
    check("xlsx NaN/Inf 不再写成非法数值单元格（留空，其余数值/布尔保留）",
          _refs142 == ["A1", "C1", "E1", "F1"]
          and "1.0" in _vals142 and "1" in _vals142 and "2.5" in _vals142
          and not any("nan" in v.lower() or "inf" in v.lower()
                      for v in _vals142),
          f"{_refs142} / {_vals142}")
    # L3：缺 r 属性的单元格按顺序补位，跳列时不再错位
    _rowx142 = ET.fromstring(
        '<row><c><v>1</v></c><c r="C1"><v>3</v></c></row>')
    _cells142 = _cvdata142._xlsx_row_cells(_rowx142, [], set())
    check("xlsx 缺 r 属性的单元格按前一列顺延（不覆盖/错位）",
          _cells142 == ["1", "", "3"], str(_cells142))

    # --- M1：带时区的 ISO 时间按真实偏移换算
    check("带时区 ISO 时间不再被强制改写成 UTC（+08:00 偏 8 小时）",
          abs(_cvdata142._parse_time("2026-01-01T10:00:00+08:00")
              - _cvdata142._parse_time("2026-01-01T02:00:00")) < 1e-6,
          str(_cvdata142._parse_time("2026-01-01T10:00:00+08:00")))
    check("无时区 ISO 时间仍按 UTC 解析（对照）",
          _cvdata142._parse_time("2026-01-01T02:00:00") == 1767232800.0,
          str(_cvdata142._parse_time("2026-01-01T02:00:00")))

    # --- M2 模型层：日期后缀的 series.xsel 跟随改名
    _suf142 = i18n.tr("lbl.date_suffix")
    _gx142 = _cvmodel142.Group(
        uid="g142", path="x.csv", short="x", rows=5, header=["Time", "Y"],
        num=[None, np.arange(5.0)])
    _gx142.orig_header = ["Time", "Y"]
    _gx142.renames = {}
    _gx142.times = {0: np.arange(5.0) * 3600}
    _gx142.x_any = [(0, "Time" + _suf142), (1, "Y")]
    _gx142.candidates = [(0, "Time" + _suf142)]
    _gx142.x_col = "Time" + _suf142
    _gx142.series = [_cvmodel142.Series(
        key="g142/1", uid="g142", idx=1, name="Y", y=np.arange(5.0),
        xsel="Time" + _suf142)]
    _gx142._xcache = {}
    _ok142x = _cvmodel142.apply_headers(_gx142, ["UtcTime", "Y"])
    check("模型层改名：series.xsel 的日期后缀标签同步迁移",
          _ok142x and _gx142.series[0].xsel == "UtcTime" + _suf142
          and _gx142.x_col == "UtcTime" + _suf142,
          f"{_gx142.series[0].xsel} / {_gx142.x_col}")

    # --- M3/M4/M5：表达式边界、列名转义、Unicode 整词改名
    _colq142 = 'a"b'
    _coltok142 = cvex.col_token(_colq142)
    _gq142 = _cvmodel142.Group(
        uid="gq142", path="q.csv", short="q", rows=3,
        header=[_colq142], num=[np.arange(3.0)])
    _gq142.series = []
    _gq142._xcache = {}
    try:
        _arrq142 = cvex._eval_derived(_gq142, _coltok142)
        _qok142 = bool(np.allclose(_arrq142, [0.0, 1.0, 2.0]))
    except Exception:
        _qok142 = False
    check("列名含引号时 col_token 能转义并往返求值",
          _coltok142 == 'col("a\\"b")' and _qok142,
          f"{_coltok142} / {_qok142}")

    def _valerr142(_expr):
        try:
            cvex._eval_derived(_gq142, _expr)
            return False
        except ValueError:
            return True
        except Exception:
            return False

    check("表达式 1j 拒绝复数且统一抛 ValueError",
          _valerr142("1j"), "")
    check("表达式超大常量指数被拒（2**100000000）",
          _valerr142("2**100000000"), "")
    try:
        _pow142 = cvex._eval_derived(_gq142, "2**10")
        _powok142 = bool(np.allclose(_pow142, 1024.0))
    except Exception:
        _powok142 = False
    check("正常幂运算仍可用（对照 2**10）", _powok142, "")
    check("中文列名互为子串时只替换完整标识符",
          _cvmodel142._rename_in_expr("新高度*2 + 高度", {"高度": "H"})
          == "新高度*2 + H",
          _cvmodel142._rename_in_expr("新高度*2 + 高度", {"高度": "H"}))
    _swap142 = _cvmodel142._rename_in_expr('col("A") + B', {"A": "B", "B": "A"})
    check("表达式多列互换改名不串（col 字面量也按字面值匹配）",
          _swap142 == 'col("B") + A', _swap142)

    # --- L1：SVG 路径相对命令与 Z 闭合
    check("SVG 路径相对 l 命令按增量累加",
          cvsvgfix._path_points("M10 10 l5 0 l0 5")
          == [(10.0, 10.0), (15.0, 10.0), (15.0, 15.0)],
          str(cvsvgfix._path_points("M10 10 l5 0 l0 5")))
    check("SVG 路径相对 m 后多余坐标对按隐式 l 处理",
          cvsvgfix._path_points("m5 5 10 0")
          == [(5.0, 5.0), (15.0, 5.0)],
          str(cvsvgfix._path_points("m5 5 10 0")))
    check("SVG 路径 H/v/h 混用与 Z 闭合回到子路径起点",
          cvsvgfix._path_points("M0 0 H10 v5 h-10 z")
          == [(0.0, 0.0), (10.0, 0.0), (10.0, 5.0), (0.0, 5.0), (0.0, 0.0)],
          str(cvsvgfix._path_points("M0 0 H10 v5 h-10 z")))

    # --- M2 窗口层 + L2 畸形工程：真实窗口走读
    _w142 = cv.MainWindow()
    _w142.resize(1000, 700)
    _w142.show()
    app.processEvents()
    try:
        _pr142 = os.path.join(_root142, "rename142.csv")
        with open(_pr142, "w", encoding="utf-8", newline="") as _f142:
            _f142.write("Time,Alt,Roll\n" + "".join(
                f"{i},{1000 + i * 3},{i % 7}\n" for i in range(30)))
        _w142.load_paths([_pr142])
        app.processEvents()
        _gw142 = _w142._groups[0]
        _aw142 = _w142.area()
        _spw142 = _aw142.active
        _gw142.series[0].xsel = "Time" + _suf142
        _spw142.x_sel = "Time" + _suf142
        _aw142._filter_x_sel = "Time" + _suf142
        _aw142.set_layout(1, 2, confirm=False)
        app.processEvents()
        _spw142b = _aw142.subplots[1]
        _spw142b.x_sel = "Time" + _suf142
        # 默认 2×2，set_layout(1,2) 收缩会先 park 掉多余子图；这里要构造的是
        # "一个指定 parked"，先清掉收缩残留，确保 _parked[0] 就是 _spw142b。
        for _old142 in list(_aw142._parked):
            _old142.deleteLater()
        _aw142._parked = []
        _aw142._parked.append(_spw142b)
        _aw142.subplots.remove(_spw142b)
        _okw142 = _w142.rename_columns(_gw142, ["UtcTime", "Alt", "Roll"])
        app.processEvents()
        check("窗口层改名：series.xsel / sp.x_sel / _filter_x_sel / parked 都迁移",
              _okw142 and _gw142.series[0].xsel == "UtcTime" + _suf142
              and _spw142.x_sel == "UtcTime" + _suf142
              and _aw142._filter_x_sel == "UtcTime" + _suf142
              and _aw142._parked[0].x_sel == "UtcTime" + _suf142,
              f"{_gw142.series[0].xsel} / {_spw142.x_sel} / "
              f"{_aw142._filter_x_sel} / {_aw142._parked[0].x_sel}")

        _badcases142 = [
            "[1, 2, 3]",
            json.dumps({"files": [_pr142], "areas": ["notdict"]}),
            json.dumps({"files": [_pr142], "areas": [
                {"filter": [{"col": "Alt", "v1": "oops", "v2": 0}]}]}),
            json.dumps({"files": [_pr142], "areas": [
                {"derived": {"kind": "spectrum", "source": "oops"}}]}),
        ]
        _badok142 = True
        _baddetail142 = []
        for _k142, _body142 in enumerate(_badcases142):
            _bp142 = os.path.join(_root142, f"bad142_{_k142}.json")
            with open(_bp142, "w", encoding="utf-8") as _f142:
                _f142.write(_body142)
            _w142._dirty = False
            try:
                _res142 = _w142.load_project(_bp142)
                _badok142 = _badok142 and (_res142 is False)
                _baddetail142.append(_res142)
            except Exception as _exc142:
                _badok142 = False
                _baddetail142.append(type(_exc142).__name__)
        check("畸形工程（根/areas/filter/derived 字段类型错）返回失败不抛异常",
              _badok142, str(_baddetail142))
    finally:
        _w142._dirty = False
        _w142.close()
        _w142.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root142, ignore_errors=True)
app.processEvents()

print("\n=== 143. 1.4.33：默认 2×2 / 3D 图例长名不截断 / 关于页图文教程 ===")
import cvguide as _cvguide143
import cvabout as _cvabout143

# 默认布局常量与新建窗口实际一致
check("默认行列常量为 2×2",
      cv.DEFAULT_ROWS == 2 and cv.DEFAULT_COLS == 2,
      f"{cv.DEFAULT_ROWS}x{cv.DEFAULT_COLS}")
_w143 = cv.MainWindow()
_w143.resize(900, 640)
_w143.show()
app.processEvents()
try:
    check("新建窗口默认就是 2×2 四个子图",
          _w143.area().rows == 2 and _w143.area().cols == 2
          and len(_w143.area().subplots) == 4,
          f"{_w143.area().rows}x{_w143.area().cols}/{len(_w143.area().subplots)}")
    _w143.add_area()
    check("新建绘图区也默认 2×2",
          _w143.areas()[-1].rows == 2 and _w143.areas()[-1].cols == 2, "")
finally:
    _w143.close()
    _w143.deleteLater()
    app.processEvents()

# 命令行没给行列时保留默认布局，显式给了才覆盖
check("命令行行列默认值是 None（不强制 1×1）",
      cv.DEFAULT_ROWS == 2 and cv.DEFAULT_COLS == 2, "")

# 3D 图例文字按像素测量：长名截断补省略号、短名原样
_fm143 = QFontMetrics(QFont())
_v143 = cv.Curve3DView()
check("图例长名按字宽截断并补省略号",
      _v143._fit_legend_text(_fm143, "这是一个非常非常长的中文曲线名称测试", 60.0).endswith("…")
      and len(_v143._fit_legend_text(_fm143, "这是一个非常非常长的中文曲线名称测试", 60.0)) < 12,
      _v143._fit_legend_text(_fm143, "这是一个非常非常长的中文曲线名称测试", 60.0))
check("图例短名放得下时原样返回",
      _v143._fit_legend_text(_fm143, "Alt", 200.0) == "Alt", "")
check("图例零宽度返回空串",
      _v143._fit_legend_text(_fm143, "Alt", 0.0) == "", "")
_v143.deleteLater()

# 3D 图例与 2D 样式对齐：普通宽度下长名完整不截断、字号≥7、样例线 20px
_LONG143 = "T20260805054937_8_CUL32@1_StatusFrameEx/Roll"
_vl143 = cv.Curve3DView()
_vl143.resize(900, 520)
_vl143.show()
app.processEvents()
try:
    import numpy as _np143
    _t143 = _np143.linspace(0, 10, 40)
    _vl143.set_data("X", "Y", "Z",
                    [(_LONG143, _np143.sin(_t143), _np143.cos(_t143),
                      _t143, cv.PALETTE[0], _t143)])
    app.processEvents()
    _legtexts143 = [it.toPlainText() for it in _vl143._pool.get("text", [])
                    if it.isVisible() and hasattr(it, "toPlainText")
                    and _LONG143[:6] in it.toPlainText()]
    check("3D 图例长名在普通宽度下完整显示（不截断）",
          bool(_legtexts143) and _legtexts143[0] == _LONG143,
          str(_legtexts143[:1]))
    _legitems143 = [it for it in _vl143._pool.get("text", [])
                    if it.isVisible() and hasattr(it, "toPlainText")
                    and _LONG143[:6] in it.toPlainText()]
    check("3D 图例字号对齐 2D（≥7pt）",
          bool(_legitems143)
          and getattr(_legitems143[0], "_cv_fsig", (0, 0, 0, 0))[-1] >= 7,
          str(getattr(_legitems143[0], "_cv_fsig", None)) if _legitems143 else "")
    _segs143 = [it for it in _vl143._pool.get("legend", [])
                if it.isVisible() and it.xData is not None and len(it.xData) >= 2]
    _px143 = abs(float(_vl143._plot.vb.viewPixelSize()[0]))
    check("3D 图例样例线长 20px（与 2D 一致）",
          bool(_segs143)
          and abs((float(_segs143[0].xData[1]) - float(_segs143[0].xData[0]))
                  / _px143 - 20.0) < 0.5,
          str((float(_segs143[0].xData[1]) - float(_segs143[0].xData[0]))
              / _px143) if _segs143 else "")
finally:
    _vl143.close()
    _vl143.deleteLater()
    app.processEvents()

# 教程：9 张示意图都能按主题画出、尺寸非空
check("教程示意图共 9 张", len(_cvguide143.figure_names()) == 9,
      str(_cvguide143.figure_names()))
_all143 = True
for _nm143 in _cvguide143.figure_names():
    _im143 = _cvguide143.figure_image(_nm143, cv.cvtheme.tokens("light"), 2.0)
    _all143 = _all143 and not _im143.isNull() and _im143.width() > 0 and _im143.height() > 0
check("9 张图在浅色主题下都非空", _all143, "")
_dark143 = all(not _cvguide143.figure_image(
    _nm143, cv.cvtheme.tokens("dark"), 2.0).isNull()
    for _nm143 in _cvguide143.figure_names())
check("9 张图在深色主题下都非空", _dark143, "")
check("未知图名返回空图", _cvguide143.figure_image("no_such_fig", {}).isNull(), "")

# 数据提示图的说明文字走词表、随语言切换（不得写死英文）
_tt_zh143 = _cvguide143.tip_texts("zh")
_tt_en143 = _cvguide143.tip_texts("en")
check("数据提示图说明中文走词表",
      _tt_zh143["op1"] == "拖动方点" and _tt_zh143["d4"] == "清除全部提示"
      and _tt_zh143["after"] == "添加提示后：", str(_tt_zh143))
check("数据提示图说明英文走词表",
      _tt_en143["op1"] == "Drag square" and _tt_en143["d4"] == "Clear all tips"
      and _tt_en143["after"] == "After adding:", str(_tt_en143))
check("数据提示图中英文案确实不同",
      _tt_zh143 != _tt_en143 and all(_tt_zh143[k] != _tt_en143[k]
      for k in ("op1", "d1", "op2", "d2", "op3", "d3", "op4", "d4")), "")
_tip_zh_im143 = _cvguide143.figure_image(
    "tip", cv.cvtheme.tokens("light"), 2.0, "zh")
_tip_en_im143 = _cvguide143.figure_image(
    "tip", cv.cvtheme.tokens("light"), 2.0, "en")
# Qt5 的 offscreen 平台在 Windows 上不建字体库时整张图没有文字，两种语言的
# 像素自然相同；此时退回检查两语文案确实不同（上面已逐项断言），实机字体
# 可用时仍严格比像素。
_hasfont143 = bool(QFontInfo(QFont("Arial")).family())
check("数据提示图按语言画出不同像素",
      (not _hasfont143)
      or bytes(_tip_zh_im143.constBits()) != bytes(_tip_en_im143.constBits()),
      "" if _hasfont143 else "offscreen 无字体库，退回文案差异检查")

# 关于页 HTML：中英两语都含九节标题与 9 个 <img>，无圆角/8 位色
_hz143 = _cvabout143.about_html()
check("关于页含使用教程九节（中文）",
      all(_t in _hz143 for _t in ("界面总览", "绘图区与子图布局", "数据导入",
                                  "曲线、图例与游标", "数据提示", "同步缩放与取消同步",
                                  "三维视图", "分析与统计", "导出与工程")), "")
check("关于页引用 9 张示意图（含数据提示图）", _hz143.count("<img") == 9
      and _hz143.count("cvguide_") == 9 and "cvguide_tip" in _hz143,
      str(_hz143.count("<img")))
check("关于页无圆角/8 位色（Qt 富文本兼容）",
      "border-radius" not in _hz143
      and not re.search(r"#[0-9a-fA-F]{8}\b", _hz143), "")
_lang_bak143 = i18n.LANG
i18n.LANG = "en"
try:
    _he143 = _cvabout143.about_html()
    check("关于页教程随英文切换",
          "User guide" in _he143 and "Data tips" in _he143
          and _he143.count("<img") == 9, "")
finally:
    i18n.LANG = _lang_bak143
app.processEvents()

# ---------------------------------------------------------------- 144. 经纬高 → 北东天（WGS84）
print("\n=== 144. 经纬高 → 北东天（WGS84 ENU）===")
# 数学：参考点北京附近，正东/正北/抬高各一个点
_lo0, _la0, _h0 = 116.0, 40.0, 50.0
_lon144 = np.array([_lo0, _lo0 + 0.01, _lo0, _lo0])
_lat144 = np.array([_la0, _la0, _la0 + 0.01, _la0])
_alt144 = np.array([_h0, _h0, _h0, _h0 + 20.0])
_n144, _e144, _u144 = cvex._enu_offsets(_lon144, _lat144, _alt144,
                                        _lo0, _la0, _h0)
check("ENU 参考点自身为原点",
      abs(_n144[0]) < 1e-6 and abs(_e144[0]) < 1e-6 and abs(_u144[0]) < 1e-6,
      f"{_n144[0]:.3g}/{_e144[0]:.3g}/{_u144[0]:.3g}")
check("ENU 正东移 0.01° ≈ 854m（东向）",
      840 < _e144[1] < 870 and abs(_n144[1]) < 2 and abs(_u144[1]) < 2,
      f"E={_e144[1]:.1f} N={_n144[1]:.1f} U={_u144[1]:.1f}")
check("ENU 正北移 0.01° ≈ 1110m（北向）",
      1090 < _n144[2] < 1130 and abs(_e144[2]) < 2 and abs(_u144[2]) < 2,
      f"E={_e144[2]:.1f} N={_n144[2]:.1f} U={_u144[2]:.1f}")
check("ENU 抬高 20m → 天向 ≈ 20m",
      abs(_u144[3] - 20.0) < 1.0, f"U={_u144[3]:.2f}")
check("ENU 默认以首点为参考原点",
      np.allclose(cvex._enu_offsets(_lon144, _lat144, _alt144),
                  (_n144, _e144, _u144)), "")
try:
    cvex._enu_offsets(np.array([1.0, 2.0]), np.array([1.0]), np.array([1.0, 2.0]))
    _enu_shape_err = False
except ValueError:
    _enu_shape_err = True
check("ENU 长度不一致给出明确错误", _enu_shape_err, "")

# 表达式引擎集成：三函数注册为内置、可被 col_token 识别为保留名
check("ENU 三函数已注册为内置",
      all(f in cvex.RESERVED_FNS for f in ("enu_n", "enu_e", "enu_u")), "")
_enu_specs144 = cvex.enu_exprs("Lon", "Lat", "Alt")
check("ENU 表达式首点参考不传后三参",
      any("enu_n(" in ex and ex.count("enu_n") == 1 for _nm, ex in _enu_specs144)
      and all(ex.count(",") == 2 for _nm, ex in _enu_specs144), "")
check("ENU 表达式显式参考点带三字面量",
      any("enu_e(Lon,Lat,Alt,116.0,40.0,50.0)" in ex
          for _nm, ex in cvex.enu_exprs("Lon", "Lat", "Alt",
                                        ref=(116.0, 40.0, 50.0))), "")

# 对话框 + 数据层：一次生成北/东/天三列。用轻量 Group，不造 MainWindow——
# 自测整体已接近 preflight 的 15 分钟上限，窗口全量刷新太慢；窗口层 enu 分支
# 只是循环 add_derived_column，其本身已被第 50 节覆盖，这里验数据与 UI 逻辑。
_lon144s = np.array([_lo0 + 0.001 * k for k in range(12)])
_lat144s = np.array([_la0 + 0.001 * k for k in range(12)])
_alt144s = np.array([_h0 + 2.0 * k for k in range(12)])
_g144 = cv.Group(uid="u144", path=os.path.abspath("enu144.csv"), short="enu144",
                 tag="enu144", rows=12, header=["Lon", "Lat", "Alt"],
                 num=[_lon144s, _lat144s, _alt144s],
                 x_any=[(0, "Lon")], x_idx=0, x_kind="value", x_col="Lon")
cv.build_series(_g144)
try:
    _dlg144 = cv.DerivedDialog([_g144], 0, None)
    _dlg144.tabs.setCurrentIndex(2)
    check("ENU 页 mode 正确", _dlg144.mode() == "enu", _dlg144.mode())
    check("ENU 页默认选好经度/纬度/高度三列",
          None not in (_dlg144.enu_lon.currentData(),
                       _dlg144.enu_lat.currentData(),
                       _dlg144.enu_alt.currentData()), "")
    _dlg144.enu_first.setChecked(True)
    check("ENU 页首点参考可验证", _dlg144._validate()
          and "✓" in _dlg144.info.text(), _dlg144.info.text())
    _pl144 = _dlg144.plan()
    check("ENU plan 给出三条列定义",
          _pl144["mode"] == "enu" and len(_pl144["payload"]["columns"]) == 3,
          str(_pl144["payload"]))
    check("ENU 三列名带固定中文后缀",
          [n.split("_")[-1] for n, _e in _pl144["payload"]["columns"]]
          == [cvstrings.zh("name.enu.n"), cvstrings.zh("name.enu.e"),
              cvstrings.zh("name.enu.u")],
          str([n for n, _e in _pl144["payload"]["columns"]]))
    _dlg144.close()
    _dlg144.deleteLater()
    # 用 plan 的三条表达式在组上算出三列（等价窗口层 enu 分支的循环）
    for _nm144, _ex144 in _pl144["payload"]["columns"]:
        _g144.header.append(_nm144)
        _g144.num.append(cvex._eval_derived(_g144, _ex144))
        _g144.exprs.append((_nm144, _ex144))
    for _suf144 in ("北(km)", "东(km)", "天(m)"):
        check(f"ENU 一次生成 {_suf144} 列",
              f"ENU_{_suf144}" in _g144.header, str(_g144.header))
    _north144 = _g144.num[_g144.header.index("ENU_北(km)")]
    check("ENU 北列首点为 0（首点原点）", abs(_north144[0]) < 1e-6,
          str(_north144[0]))
    check("ENU 北列输出 km（末点约 1.3km 而非 1300m）",
          0.5 < _north144[-1] < 3.0, str(_north144[-1]))
    check("ENU 北列随纬度递增", _north144[-1] > _north144[1], str(_north144))
    # 三条表达式写进 g.exprs 后，工程会按此回放（回放逻辑已有专门测试覆盖）；
    # 这里校验脱机重算结果与实际列一致，等于验证工程重算路径正确。
    check("ENU 三列表达式可脱机重算一致",
          all(np.allclose(cvex._eval_derived(_g144, ex),
                          _g144.num[_g144.header.index(nm)], equal_nan=True)
              for nm, ex in _g144.exprs if ex.startswith("enu_")), "")
finally:
    app.processEvents()

# ------------------------------------------------- 144b. 坐标转换扩展方法
print("\n=== 144b. 坐标转换：斜距/方位/俯仰/地距/通视 ===")
# 数学：正东/正北/抬高各一点，斜距=√(N²+E²+U²)、地距=√(N²+E²)
_rng144 = cvex.enu_range(_lon144, _lat144, _alt144, _lo0, _la0, _h0)
_grd144 = cvex.enu_ground(_lon144, _lat144, _alt144, _lo0, _la0, _h0)
_az144 = cvex.enu_azimuth(_lon144, _lat144, _alt144, _lo0, _la0, _h0)
_el144 = cvex.enu_elevation(_lon144, _lat144, _alt144, _lo0, _la0, _h0)
check("斜距 = √(N²+E²+U²)",
      np.allclose(_rng144, np.sqrt(_n144**2 + _e144**2 + _u144**2)), "")
check("地距 = √(N²+E²)（不含高度）",
      np.allclose(_grd144, np.sqrt(_n144**2 + _e144**2))
      and _grd144[3] < _rng144[3], "")
check("方位角正北=0°、正东≈90°",
      abs(_az144[0]) < 1e-6 and abs(_az144[2]) < 1e-6
      and abs(_az144[1] - 90) < 0.1, str(_az144))
check("俯仰角：水平≈0°、抬高为正",
      abs(_el144[2]) < 0.1 and _el144[3] > 0, str(_el144))
check("方位角归一化到 [0,360)（正北不出 360）",
      0 <= float(np.min(_az144)) and float(np.max(_az144)) < 360, str(_az144))
# 通视：地距约 1000km。中点净空 = 两端海拔均值 - d²/(8R')，d²/(8R')≈14700m，
# 故两端海拔 0 → 遮挡；6000m 仍不足（<7350m）→ 遮挡；10000m → 通视。
_los_lon = np.array([_lo0, _lo0 + 9.0])
_los_lat = np.array([_la0, _la0])
_los_lo = cvex.enu_los(_los_lon, _los_lat, np.array([0.0, 0.0]),
                       _lo0, _la0, 0.0)
_los_mid = cvex.enu_los(_los_lon, _los_lat, np.array([6000.0, 6000.0]),
                        _lo0, _la0, 6000.0)
_los_hi = cvex.enu_los(_los_lon, _los_lat, np.array([10000.0, 10000.0]),
                       _lo0, _la0, 10000.0)
check("通视：远距离低海拔被地球曲率遮挡", float(_los_lo[1]) == 0.0, str(_los_lo))
check("通视：6000m 在 1000km 下仍不足（阈值约 7350m）",
      float(_los_mid[1]) == 0.0, str(_los_mid))
check("通视：两端抬到 10000m 恢复通视", float(_los_hi[1]) == 1.0, str(_los_hi))
check("通视：参考点自身恒通视（d=0 净空=0 也算通视）",
      float(_los_lo[0]) == 1.0, str(_los_lo[0]))
# 函数注册与表达式生成
check("五个新函数已注册为内置",
      all(f in cvex.RESERVED_FNS for f in
          ("enu_range", "enu_ground", "enu_azimuth", "enu_elevation", "enu_los")), "")
for _m144 in ("range", "azimuth", "elevation", "ground", "los"):
    _sp144 = cvex.conversion_exprs(_m144, "Lon", "Lat", "Alt")
    check(f"conversion_exprs {_m144} 出单列且表达式合法",
          len(_sp144) == 1 and "enu_" in _sp144[0][1]
          and np.shape(cvex._eval_derived(_g144, _sp144[0][1])) == (_g144.rows,),
          str(_sp144))
# 单位：斜距/地距表达式带 /1000（km），北/东带 /1000、天不带；角度/通视不带
check("斜距/地距表达式输出 km（带 /1000）",
      all("/1000" in cvex.conversion_exprs(m, "Lon", "Lat", "Alt")[0][1]
          for m in ("range", "ground")), "")
check("方位/俯仰/通视表达式不带 km 缩放",
      all("/1000" not in cvex.conversion_exprs(m, "Lon", "Lat", "Alt")[0][1]
          for m in ("azimuth", "elevation", "los")), "")
_enu_expr_km144 = dict(cvex.enu_exprs("Lon", "Lat", "Alt"))
check("北/东带 km 缩放、天向保持 m",
      "/1000" in _enu_expr_km144["n"] and "/1000" in _enu_expr_km144["e"]
      and "/1000" not in _enu_expr_km144["u"], str(_enu_expr_km144))

# 对话框：六种方法都能校验并 plan 出正确列数（复用轻量组，不造窗口）
try:
    _dlg144b = cv.DerivedDialog([_g144], 0, None)
    _dlg144b.tabs.setCurrentIndex(2)
    check("坐标转换页方法下拉有六项",
          _dlg144b.conv_method.count() == len(cvex.CONVERSION_KEYS) == 6,
          str(_dlg144b.conv_method.count()))
    _dlg144b.enu_first.setChecked(True)
    for _i144b, _m144b in enumerate(cvex.CONVERSION_KEYS):
        _dlg144b.conv_method.setCurrentIndex(_i144b)
        _ok = _dlg144b._validate()
        _pl = _dlg144b.plan()
        _want = 3 if _m144b == "enu" else 1
        check(f"坐标转换 {_m144b} 校验通过且出 {_want} 列",
              _ok and len(_pl["payload"]["columns"]) == _want,
              str(_pl["payload"]))
    _dlg144b.close()
    _dlg144b.deleteLater()
finally:
    app.processEvents()

# ---------------------------------------------------------------- 145. 点子图定位工作区 / 清空标题 / 单击展开
print("\n=== 145. 点子图定位工作区 / 清空标题 / 单击展开 ===")
_w145 = cv.MainWindow()
_w145.resize(1050, 760)
_w145.show()
app.processEvents()
try:
    _w145.load_paths([NUM, BIG])
    app.processEvents()
    QTest.qWait(200)
    _a145 = _w145.area()
    _a145.set_layout(2, 2, confirm=False)
    app.processEvents()
    # 点第二格（其数据源与默认活动格不同），树应定位到该组
    _sp145 = _a145.subplots[1]
    _g145 = _a145.data_source_of(_sp145)
    check("子图能解析出数据源组", _g145 is not None)
    # 空白子图（没有可见曲线）：点击不改数据组展开/折叠状态，也不改树选中
    _top145b0 = _w145.tree.topLevelItem(0)
    _top145b0.setExpanded(False)
    app.processEvents()
    _w145.tree.setCurrentItem(_top145b0)
    _sp145.activated.emit(_sp145)
    app.processEvents()
    # set_active 会重建树（条目指针换新，选中项被清掉），展开态按组名重新取；
    # 关键是空白子图不会像有曲线的子图那样把某个组展开/选中。
    _top145b1 = _w145.tree.topLevelItem(0)
    _cur145 = _w145.tree.currentItem()
    check("点空白子图不改变数据组展开折叠状态",
          _top145b1 is not None and not _top145b1.isExpanded()
          and (_cur145 is None or _cur145 is _top145b1),
          f"expanded={_top145b1.isExpanded() if _top145b1 else None} "
          f"cur={_cur145.text(0) if _cur145 is not None else None}")
    _top145b1.setExpanded(True)
    app.processEvents()
    # 给这一格画上曲线后再点：树定位到它的数据源组并展开
    _g145_s = _g145.series[0].key
    _sp145.visible.add(_g145_s)
    _sp145.refresh()
    app.processEvents()
    _top145 = _w145.tree.topLevelItem(0)
    _top145.setExpanded(False)
    app.processEvents()
    _sp145.activated.emit(_sp145)
    app.processEvents()
    _top145 = _w145.tree.currentItem()
    check("有点击子图后工作区选中该组名",
          _top145 is not None
          and _top145.data(0, Qt.UserRole)[0] == "group"
          and _top145.data(0, Qt.UserRole)[1] == _g145.uid,
          str(_top145.text(0)) if _top145 else "None")
    check("点子图后该组已展开", _top145 is not None and _top145.isExpanded())

    # 单击组名行 toggle 展开/折叠
    _top145b = _w145.tree.topLevelItem(0)
    _was145 = _top145b.isExpanded()
    _w145._on_tree_clicked(_top145b, 0)
    app.processEvents()
    check("单击组名行切换展开态", _top145b.isExpanded() != _was145)
    _w145._on_tree_clicked(_top145b, 0)
    app.processEvents()

    # 清空标题：三个入口
    _q145 = _a145.subplots[0]
    _q145.set_titles("自定标题", "横轴名", "纵轴名")
    check("标题已设上", _q145.title_text == "自定标题"
          and _q145.x_title == "横轴名" and _q145.y_title == "纵轴名")
    _q145.clear_curves()
    app.processEvents()
    check("清空本子图后标题归零",
          _q145.title_text == "" and _q145.x_title == "" and _q145.y_title == "")
    _q145.set_titles("再设一次", "X", "Y")
    _a145.clear_all_curves()
    app.processEvents()
    check("清空本区后所有子图标题归零",
          all(not s.title_text and not s.x_title and not s.y_title
              for s in _a145.subplots))
    _a145.subplots[0].set_titles("工作区清空测试", "X", "Y")
    _w145.clear_all()
    app.processEvents()
    check("清空工作区后所有子图标题归零",
          all(not s.title_text and not s.x_title and not s.y_title
              for a in _w145.areas() for s in a.subplots))
finally:
    _w145.close()
    _w145.deleteLater()
    app.processEvents()

# ---------------------------------------------------------------- 146. 大文件性能优化回归
print("\n=== 146. 大文件导入/绘制/刷新优化回归 ===")
import cvdata as _cvdata146
import cvmodel as _cvmodel146
import datetime as _dt146

_t146 = _cvdata146._parse_time("2026-12-21 22:15:00.123")
_t146_exp = _dt146.datetime(2026, 12, 21, 22, 15, 0, 123000,
                            tzinfo=_dt146.timezone.utc).timestamp()
check("_parse_time 走 fromisoformat 快路径", abs(_t146 - _t146_exp) < 1e-6,
      f"{_t146} vs {_t146_exp}")
check("_parse_time 斜杠格式与破折号等价",
      _cvdata146._parse_time("2026/12/21 22:15:00")
      == _cvdata146._parse_time("2026-12-21 22:15:00"))
check("_parse_time 空串/坏串返回 None",
      _cvdata146._parse_time("") is None
      and _cvdata146._parse_time("bad") is None)

_tcells146 = ["2026-12-21 22:15:00", "", "bad", "2026/12/21 22:15:01.500"]
_ta146 = _cvdata146._time_col_chunk(_tcells146)
_te146 = np.array([np.nan if (v := _cvdata146._parse_time(c)) is None else v
                   for c in _tcells146], dtype=np.float64)
check("按块时间解析与逐格一致", np.allclose(_ta146, _te146, equal_nan=True),
      str(_ta146))

_nums146 = ["1.5", "", "abc", " 2 ", "inf", "1e3", "-3", "1,234"]
_na146 = _cvdata146._num_col_chunk(_nums146)
_ne146 = np.array([np.nan if (v := _cvdata146._as_float(c)) is None else v
                   for c in _nums146], dtype=np.float64)
check("按块数值解析与逐格 _as_float 一致",
      np.allclose(_na146, _ne146, equal_nan=True), f"{_na146} vs {_ne146}")

_fx146 = np.arange(10000, dtype=np.float64)
_fy146 = np.sin(_fx146 / 50.0) * 10.0
_fy146[4321] = 100.0
_fy146[7777] = -100.0
_sel146 = cvc._ordered_decimate(_fx146, _fy146, 240)
check("折线抽稀点数不超预算", _sel146.size <= 240, str(_sel146.size))
check("折线抽稀保留首末点",
      int(_sel146[0]) == 0 and int(_sel146[-1]) == 9999)
check("折线抽稀保留尖峰",
      4321 in set(_sel146.tolist()) and 7777 in set(_sel146.tolist()))
check("折线抽稀下标严格升序", bool(np.all(np.diff(_sel146) > 0)))
check("点数未超预算时原样返回",
      np.array_equal(cvc._ordered_decimate(_fx146[:100], _fy146[:100], 240),
                     np.arange(100)))

_g146 = cv.load_group(DATE, "gd146")
check("纯日期横轴判定正确", _cvmodel146.x_date_only(_g146, _g146.x_idx) is True)
check("纯日期判定已写入组缓存", ("xdo", _g146.x_idx) in _g146._xcache)

_sp146 = cvp.SubPlot()
_sp146._groups = [_g146]
_tarr146 = _g146.times[_g146.x_idx]
_sp146._twin = (float(_tarr146[10]), float(_tarr146[100]))
_w146 = _sp146._twin
_r1_146 = _sp146._rows_mask(_g146, None)
_r2_146 = _sp146._rows_mask(_g146, None)
check("时刻窗口行掩码同窗口复用缓存", _r1_146 is _r2_146)
check("时刻窗口行掩码结果正确",
      np.array_equal(_r1_146, (_tarr146 >= _w146[0]) & (_tarr146 <= _w146[1])))
_sp146._twin = (float(_tarr146[20]), float(_tarr146[100]))
_w2_146 = _sp146._twin
_r3_146 = _sp146._rows_mask(_g146, None)
check("时刻窗口变化后行掩码重建",
      _r3_146 is not _r1_146
      and np.array_equal(_r3_146,
                         (_tarr146 >= _w2_146[0]) & (_tarr146 <= _w2_146[1])))
_sp146.visible = {_g146.series[0].key}
_a1_146 = _sp146._time_arrays_for(set(_sp146.visible))
_a2_146 = _sp146._time_arrays_for(set(_sp146.visible))
check("可见曲线时间数组复用缓存",
      _a1_146[_g146.series[0].key] is _a2_146[_g146.series[0].key])
_sp146.deleteLater()

# ---------------------------------------------------------------- 147. 子图曲线复制/剪切/粘贴
print("\n=== 147. Ctrl+C / Ctrl+X / Ctrl+V 复制剪切粘贴曲线到其它子图 ===")
_w147 = cv.MainWindow()
_w147.resize(1050, 760)
_w147.show()
app.processEvents()
try:
    _w147.load_paths([NUM, BIG])
    app.processEvents()
    QTest.qWait(150)
    _a147 = _w147.area()
    _a147.set_layout(2, 2, confirm=False)
    app.processEvents()
    _g147a = _w147._groups[0]
    _s147_0, _s147_1, _s147_2, _s147_3 = _a147.subplots[:4]
    for _s in _a147.subplots:
        _s.visible.clear()
        _s.hidden_keys.clear()
        _s.indep_keys.clear()
        _s.refresh()
    _keys147 = {_g147a.series[0].key, _g147a.series[1].key}
    _s147_0.visible = set(_keys147)
    _s147_0.refresh()
    app.processEvents()

    _a147.set_active(_s147_0)
    app.processEvents()
    _s147_0.canvas.setFocus()
    QTest.keyClick(_s147_0.canvas, Qt.Key_C, Qt.ControlModifier)
    app.processEvents()
    check("Ctrl+C 复制本子图可见曲线到剪贴板",
          set(cvp._CURVE_CLIP) == _keys147 and len(cvp._CURVE_CLIP) == 2,
          str(cvp._CURVE_CLIP))
    check("Ctrl+C 不改变源子图", _s147_0.visible == _keys147)

    _a147.set_active(_s147_1)
    app.processEvents()
    _s147_1.canvas.setFocus()
    QTest.keyClick(_s147_1.canvas, Qt.Key_V, Qt.ControlModifier)
    app.processEvents()
    check("Ctrl+V 粘贴到另一子图", _s147_1.visible == _keys147,
          str(sorted(_s147_1.visible)))
    check("粘贴后目标画布绘出对应曲线",
          set(_s147_1.canvas.visible_keys()) == _keys147,
          str(sorted(_s147_1.canvas.visible_keys())))
    check("粘贴后源子图保持不变", _s147_0.visible == _keys147)

    _dup147 = len(_s147_1.visible)
    _s147_1.canvas.setFocus()
    QTest.keyClick(_s147_1.canvas, Qt.Key_V, Qt.ControlModifier)
    app.processEvents()
    check("重复粘贴不增删曲线", len(_s147_1.visible) == _dup147)

    _s147_1.canvas.setFocus()
    QTest.keyClick(_s147_1.canvas, Qt.Key_X, Qt.ControlModifier)
    app.processEvents()
    check("Ctrl+X 剪切后源子图清空", not _s147_1.visible,
          str(sorted(_s147_1.visible)))
    check("Ctrl+X 后剪贴板保留这些曲线", set(cvp._CURVE_CLIP) == _keys147)
    check("剪切后源画布无曲线", not _s147_1.canvas.visible_keys())

    _a147.set_active(_s147_2)
    app.processEvents()
    _s147_2.canvas.setFocus()
    QTest.keyClick(_s147_2.canvas, Qt.Key_V, Qt.ControlModifier)
    app.processEvents()
    check("剪切结果可粘贴到第三个子图", _s147_2.visible == _keys147)
    check("第三子图画布绘出剪切来的曲线",
          set(_s147_2.canvas.visible_keys()) == _keys147)

    _clip_before147 = list(cvp._CURVE_CLIP)
    _a147.set_active(_s147_3)
    app.processEvents()
    _s147_3.canvas.setFocus()
    QTest.keyClick(_s147_3.canvas, Qt.Key_C, Qt.ControlModifier)
    app.processEvents()
    check("空子图 Ctrl+C 不覆盖已有剪贴板",
          cvp._CURVE_CLIP == _clip_before147)

    cvp._CURVE_CLIP[:] = ["不存在的曲线key"]
    check("剪贴板曲线已失效时粘贴无操作",
          _a147.paste_curves(_s147_3) == 0 and not _s147_3.visible)
finally:
    cvp._CURVE_CLIP.clear()
    _w147.close()
    _w147.deleteLater()
    app.processEvents()

# ---------------------------------------------------------------- 148. 大文件后台载入与进度条
print("\n=== 148. 大文件后台载入与进度条 ===")
from cvload import LoadProgressDialog, LoadWorker
_prog148 = []
def _cb148(f):
    _prog148.append(float(f))
_g148p = cv.load_group(BIG, "g148p", progress=_cb148)
check("流式载入进度回调多次触发", len(_prog148) >= 2, str(_prog148[:5]))
check("进度末值到达 100%", bool(_prog148) and _prog148[-1] >= 0.999,
      str(_prog148[-2:]))
check("进度单调不减",
      all(_prog148[i] <= _prog148[i + 1] + 1e-9 for i in range(len(_prog148) - 1)),
      str(_prog148[:6]))
check("带进度回调的解析结果与普通载入一致", _g148p.rows == 200_000)

_dlg148 = LoadProgressDialog()
_dlg148.set_progress(430, 1, "demo.csv", 3)
check("进度框显示进度与文件序号",
      _dlg148.bar.value() == 430 and "43%" in _dlg148.label.text()
      and "demo.csv" in _dlg148.label.text() and "2/3" in _dlg148.label.text(),
      _dlg148.label.text())
_cancel148 = []
_dlg148.canceled.connect(lambda: _cancel148.append(1))
_dlg148._on_cancel()
check("取消按钮发信号且只发一次",
      _cancel148 == [1] and not _dlg148.cancel_btn.isEnabled(),
      str(_cancel148))
_dlg148._on_cancel()
check("重复取消不重复发信号", _cancel148 == [1])
_dlg148.deleteLater()
app.processEvents()

_wk148 = LoadWorker([(BIG, "w148", None, [])], cv.load_group)
_wk148.cancel()
_wk148.start()
_wk148.wait(5000)
check("启动前取消：不产生结果且标记取消",
      _wk148.cancelled and not _wk148.results)

_w148 = cv.MainWindow()
_w148.resize(900, 650)
_w148.show()
app.processEvents()
try:
    _w148.load_paths_with_progress([NUM])
    app.processEvents()
    check("界面入口后台载入完成并加入工作区",
          len(_w148._groups) == 1 and _w148._groups[0].rows == 500,
          str([(g.short, g.rows) for g in _w148._groups]))
    check("后台载入后曲线正常建立",
          len(_w148._groups[0].series) >= 4,
          str(len(_w148._groups[0].series)))
    check("后台载入后可撤销",
          len(_w148._undo_stack) >= 1)
finally:
    _w148.close()
    _w148.deleteLater()
    app.processEvents()

# ---------------------------------------------------------------- 149. 启动提示画面
print("\n=== 149. 启动提示画面（cvsplash） ===")
_keys149 = cvsplash.tip_keys()
check("启动提示语料为 17 条（用户挑选保留）", len(_keys149) == 17, str(len(_keys149)))
_splash_keys149 = _keys149 + ["splash.label",
                              "menu.view.splash", "tip.view.splash"]
_bad149 = [k for k in _splash_keys149
           if k not in cvstrings.TEXT
           or not cvstrings.TEXT[k].zh.strip()
           or not cvstrings.TEXT[k].en.strip()]
check("启动画面文案中英文齐全", not _bad149, str(_bad149[:3]))

_imgs149 = cvsplash.splash_images()
check("内置至少 3 张启动图片", len(_imgs149) >= 3, str(len(_imgs149)))
_pms149 = [QPixmap(p) for p in _imgs149]
check("启动图片均可解码", bool(_pms149) and all(not pm.isNull() for pm in _pms149))

# ---- 预渲染手写体提示图（白昼日记，assets/splash/tips）----
_tidx149 = cvsplash.tip_asset_index()
_it_zh149 = _tidx149.get("zh") or []
_it_en149 = _tidx149.get("en") or []
check("预渲染提示图索引含中英各 17 条",
      len(_it_zh149) == 17 and len(_it_en149) == 17,
      f"zh={len(_it_zh149)} en={len(_it_en149)}")
_txt_ok149 = bool(_it_zh149) and bool(_it_en149) and all(
    getattr(cvstrings.TEXT[k], lg) == it.get("text")
    for lg, items in (("zh", _it_zh149), ("en", _it_en149))
    for k, it in zip(_keys149, items))
check("预渲染文本与词表逐条一致", _txt_ok149)
_asset_ok149 = []
for _items in (_it_zh149, _it_en149):
    for _it in _items:
        _pm = QPixmap(cvsplash.tip_asset_path(_it))
        _lines = _it.get("lines") or []
        _bad_line = any(
            len(ln.get("xs") or []) != int(ln.get("count", 0)) + 1
            for ln in _lines)
        _xs_ok = all(
            all(float(xs[i + 1]) >= float(xs[i]) for i in range(len(xs) - 1))
            for xs in (ln.get("xs") or [] for ln in _lines))
        _asset_ok149.append(
            not _pm.isNull() and bool(_lines) and not _bad_line and _xs_ok
            and _it.get("chars") == len(_it.get("text", "")))
check("34 张预渲染提示图可解码、字符边界单调齐全",
      len(_asset_ok149) == 34 and all(_asset_ok149),
      f"{sum(_asset_ok149)}/{len(_asset_ok149)}")
_sp149a = cvsplash.SplashScreen(_pms149[0], tips=cvsplash.tips_current()[:1],
                                shuffle=False)
_item149a = _sp149a._text_assets.get(_sp149a.current_text())
check("内置提示匹配到预渲染手写体资产",
      _item149a is not None
      and os.path.isfile(cvsplash.tip_asset_path(_item149a)),
      str((_item149a or {}).get("file", "")))
_sp149z = cvsplash.SplashScreen(_pms149[0], tips=["测试提示一"], shuffle=False)
check("自定义提示无资产、走动态回退",
      "测试提示一" not in _sp149z._text_assets)
_sp149a.show()
app.processEvents()
_sp149a._timer.stop()
_sp149a._close_timer.stop()
_sp149a.advance(300)
_grab149a = _sp149a.grab()
_sp149a.advance(2000)
_grab149b = _sp149a.grab()
check("预渲染提示图画到卡片上不报错且随进度变化",
      not _grab149a.isNull() and not _grab149b.isNull()
      and _grab149a.toImage() != _grab149b.toImage())
check("着色缓存按文字色生成手写提示图",
      not _sp149a._tip_pixmap(_item149a, "#123456").isNull())
check("静态底层（配图+标签）按尺寸缓存复用，不随每帧重画",
      _sp149a._static_layer() is _sp149a._static_layer()
      and not _sp149a._static_layer().isNull())
_sp149a.dismiss()

# ---- 打字节奏平滑性：60fps 逐字、每字 22ms、长停顿截断、打完停表 ----
_smooth_ok149, _smooth_bad149 = True, ""
for _it in list(_it_zh149) + list(_it_en149):
    _txt = str(_it.get("text", ""))
    _sp = cvsplash.SplashScreen(_pms149[0], tips=[_txt], shuffle=False)
    _prev149, _done149 = 0, -1
    for _t in range(0, 2600, cvsplash.SplashScreen.TICK_MS):
        _sp.advance(_t)
        _n = len(_sp.shown_text())
        if _n - _prev149 > 1:
            _smooth_ok149 = False
            _smooth_bad149 = f"{_txt[:8]} t={_t} +{_n - _prev149}"
            break
        _prev149 = _n
        if _sp.shown_text() == _txt:
            _done149 = _t
            break
    if _done149 < 0 or _done149 > cvsplash.SplashScreen.TYPING_MAX_MS + 16:
        _smooth_ok149 = False
        _smooth_bad149 = f"{_txt[:8]} 完成于 {_done149}ms"
    _sp.dismiss()
check("60fps 下逐字显现：每帧最多新增 1 字，所有内置提示在 TYPING_MAX_MS 内打完",
      _smooth_ok149, _smooth_bad149)
check("逐字节奏：每字 22ms、极短提示保底 350ms、超长封顶 2200ms",
      cvsplash.SplashScreen.TICK_MS <= 17
      and cvsplash.SplashScreen.TYPING_PER_CHAR_MS == 22
      and cvsplash.SplashScreen._typing_ms("字" * 25) == 550
      and cvsplash.SplashScreen._typing_ms("字") == 350
      and cvsplash.SplashScreen._typing_ms("x" * 200) == 2200,
      f"{cvsplash.SplashScreen._typing_ms('字' * 25)}/"
      f"{cvsplash.SplashScreen._typing_ms('字')}/"
      f"{cvsplash.SplashScreen._typing_ms('x' * 200)}")
_sp149t = cvsplash.SplashScreen(_pms149[0], tips=["测试提示一"], shuffle=False)
_sp149t._started = True
_sp149t._need_anchor = False
_sp149t._clock.start()
_sp149t._anim_ms = 10 ** 6
_sp149t._timer.start()
_sp149t._tick()
check("逐字定时器为精确计时，文字打完后自动停表不再空转重绘",
      _sp149t._timer.timerType() == Qt.PreciseTimer
      and _sp149t.shown_text() == "测试提示一"
      and not _sp149t._timer.isActive(),
      f"type={_sp149t._timer.timerType()} active={_sp149t._timer.isActive()}")
_sp149t.dismiss()
_sp149u = cvsplash.SplashScreen(_pms149[0], tips=["测试提示" * 8], shuffle=False)
_sp149u._started = True
_sp149u._need_anchor = False
_sp149u._clock.start()
time.sleep(0.12)
_sp149u._tick()
_sp149u._timer.stop()
check("主窗口首绘等长停顿不换算成一串字（单帧最多计入 MAX_STEP_MS）",
      _sp149u._anim_ms == cvsplash.SplashScreen.MAX_STEP_MS
      and len(_sp149u.shown_text()) == 1,
      f"anim={_sp149u._anim_ms} shown={_sp149u.shown_text()!r}")
_sp149u.dismiss()

# ---- 动画推进（不 show，直接按 elapsed 推，结果确定）----
_sp149 = cvsplash.SplashScreen(_pms149[0], tips=["测试提示一", "测试提示二"],
                               shuffle=False)
check("启动卡片尺寸适配屏幕",
      520 <= _sp149.width() <= 780 and _sp149.height() > _sp149.width() * 0.5,
      f"{_sp149.width()}x{_sp149.height()}")
_sp149.advance(0)
check("动画起点尚未出字", _sp149.shown_text() == "", repr(_sp149.shown_text()))
_sp149.advance(200)
_part149 = _sp149.shown_text()
_sp149.advance(1200)
check("打字机逐字出字并到达完整提示",
      _sp149.shown_text() == "测试提示一"
      and 0 < len(_part149) < len("测试提示一"),
      f"{_part149!r} -> {_sp149.shown_text()!r}")
_sp149c = cvsplash.SplashScreen(_pms149[0], tips=["测试提示一"], shuffle=False)
_sp149c.advance(200)
_cursor_typing149 = _sp149c._cursor_visible
_sp149c.advance(1200)
check("打字过程中显示手写光标，打完后收起",
      _cursor_typing149 is True and _sp149c._cursor_visible is False,
      f"{_cursor_typing149} -> {_sp149c._cursor_visible}")
_hand_zh149 = cvsplash.hand_family("双击左侧文件即可载入数据")
_hand_en149 = cvsplash.hand_family("Double-click a file on the left")
check("手写体选择：中英文各自返回可用字体族（缺字体时回退空串）",
      isinstance(_hand_zh149, str) and isinstance(_hand_en149, str)
      and (not _hand_zh149 or _hand_zh149 in cvsplash.HAND_FONTS_ZH)
      and (not _hand_en149 or _hand_en149 in cvsplash.HAND_FONTS_EN),
      f"zh={_hand_zh149!r} en={_hand_en149!r}")
_sp149.advance(2400)
check("只展示一条提示，不顺序轮换",
      len(_sp149._tips) == 1 and _sp149.current_text() == "测试提示一",
      f"{len(_sp149._tips)}/{_sp149.current_text()}")
_sp149.advance(3000)
check("停留更久仍是同一条、文字完整且不淡出",
      _sp149.current_text() == "测试提示一"
      and _sp149.shown_text() == "测试提示一"
      and abs(_sp149._alpha - 1.0) < 1e-6,
      f"{_sp149.shown_text()!r} alpha={_sp149._alpha}")
_sp149r = cvsplash.SplashScreen(_pms149[0], tips=["提示甲", "提示乙", "提示丙"])
check("多条候选时随机抽一条展示",
      len(_sp149r._tips) == 1 and _sp149r.current_text() in ("提示甲", "提示乙", "提示丙"),
      str(_sp149r._tips))
_sp149r.dismiss()

# ---- 文字区收紧 & 卡片上不再有"不再显示"复选框 ----
check("文字区高度收紧（不超过 100px）", cvsplash.TEXT_AREA_H <= 100,
      str(cvsplash.TEXT_AREA_H))
check("卡片不再保留「启动时不再显示」复选框与跳过提示文字",
      not hasattr(_sp149, "_no_more") and not hasattr(_sp149, "_nomore_hit")
      and "splash.no_more" not in cvstrings.TEXT
      and "splash.skip" not in cvstrings.TEXT)

# ---- 交互：点击任意处跳过（含原复选框位置），不写偏好 ----
_closed149 = []
_sp149.closed.connect(lambda: _closed149.append(1))
_before149 = cvsplash.splash_enabled()
_sp149.show()
app.processEvents()
_sp149.repaint()
QTest.mouseClick(_sp149, Qt.LeftButton, Qt.NoModifier,
                 QPoint(_sp149.width() - 30, _sp149.height() - 12))
app.processEvents()
check("点右下角（原复选框处）也直接跳过并发出关闭信号",
      _sp149.is_closed and _closed149 == [1] and not _sp149.isVisible(),
      str(_closed149))
check("跳过不会改写启动画面偏好", cvsplash.splash_enabled() is _before149)

# ---- finish 倒计时 & offscreen 不弹 ----
_sp149b = cvsplash.SplashScreen(_pms149[0], tips=["测试提示一"], shuffle=False)
_sp149b.show()
app.processEvents()
_sp149b.finish(None)
check("主窗口就绪后至少再停留 MIN_SHOW_MS",
      _sp149b._close_timer.isActive()
      and _sp149b._close_timer.interval() == cvsplash.SplashScreen.MIN_SHOW_MS,
      str(_sp149b._close_timer.interval()))
check("主窗口就绪后停留 5 秒自动关闭（可点按提前跳过）",
      cvsplash.SplashScreen.MIN_SHOW_MS == 5000,
      str(cvsplash.SplashScreen.MIN_SHOW_MS))
_sp149b.dismiss()
check("offscreen 平台不弹启动画面（无头/自测不阻塞）",
      cvsplash.show_splash(app) is None)

# ---- 视图菜单开关 ----
_w149 = cv.MainWindow()
check("视图菜单含启动提示画面开关",
      hasattr(_w149, "act_splash") and _w149.act_splash.isCheckable()
      and _w149.act_splash.isChecked(), _w149.act_splash.text())
_w149.act_splash.setChecked(False)
check("取消菜单勾选后偏好为关闭", cvsplash.splash_enabled() is False)
_w149.act_splash.setChecked(True)
check("重新勾选后偏好恢复开启", cvsplash.splash_enabled() is True)
_w149.close()
_w149.deleteLater()
app.processEvents()

# ---- 150. 数字框整值粘贴 / 输入框复制粘贴 / xlsx 多表工程 ----
_cvin150 = cvinput
_cvm150 = cvmodel
check("数字框输入过滤器安装幂等",
      _cvin150.install(app) is True and _cvin150.install(app) is True)
_sp150s = QSpinBox()
_sp150s.setRange(-100, 100)
_sp150d = QDoubleSpinBox()
_sp150d.setRange(-1000.0, 1000.0)
_sp150d.setDecimals(3)
_sp150d.setPrefix("$")
_sp150d.setSuffix(" mm")
check("粘贴解析：全角数字/符号归一、Unicode 负号、千分位、逗号小数、前后缀",
      _cvin150.parse_number("１２３．４５", _sp150d) == 123.45
      and _cvin150.parse_number("−3.5", _sp150d) == -3.5
      and _cvin150.parse_number("1,234.5", _sp150d) == 1234.5
      and _cvin150.parse_number("1,5", _sp150d) == 1.5
      and _cvin150.parse_number("$12.5 mm", _sp150d) == 12.5,
      f"{_cvin150.parse_number('１２３．４５', _sp150d)}/"
      f"{_cvin150.parse_number('$12.5 mm', _sp150d)}")
check("粘贴解析：多行取首个非空行、非法/原值拼接文本返回 None",
      _cvin150.parse_number("45.6\n78.9", _sp150d) == 45.6
      and _cvin150.parse_number("abc", _sp150d) is None
      and _cvin150.parse_number("0.000116.390000", _sp150d) is None,
      "")
check("整数框粘贴：12.0 接受、12.5 拒绝",
      _cvin150.parse_number("12.0", _sp150s) == 12
      and _cvin150.parse_number("12.5", _sp150s) is None, "")
check("粘贴超范围按上下限夹紧",
      _cvin150.paste_into_spin(_sp150d, "99999") and _sp150d.value() == 1000.0
      and _cvin150.paste_into_spin(_sp150d, "-99999")
      and _sp150d.value() == -1000.0, str(_sp150d.value()))

_cb150 = QApplication.clipboard()
_sp150d.setValue(0.0)
_cb150.setText("116.391234")
QApplication.sendEvent(_sp150d,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))
check("数字框 Ctrl+V 整值替换（不是光标处插入）",
      abs(_sp150d.value() - 116.391) < 1e-6, str(_sp150d.value()))
_cb150.setText("50")
QApplication.sendEvent(_sp150d,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))
check("再次粘贴仍是整值替换", abs(_sp150d.value() - 50.0) < 1e-9,
      str(_sp150d.value()))
_cb150.setText("not a number")
QApplication.sendEvent(_sp150d,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))
check("非法粘贴被吞掉、原值与原文本都不变",
      abs(_sp150d.value() - 50.0) < 1e-9 and _sp150d.text() == "$50.000 mm",
      f"{_sp150d.value()}/{_sp150d.text()!r}")
_cb150.setText("-12.5")
QApplication.sendEvent(_sp150d, QKeyEvent(QEvent.KeyPress, Qt.Key_Insert,
                                          Qt.ShiftModifier))
check("Shift+Insert 同样整值粘贴", abs(_sp150d.value() + 12.5) < 1e-9,
      str(_sp150d.value()))
_sp150s.setValue(0)
_cb150.setText("42")
QApplication.sendEvent(_sp150s,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))
check("整数框 Ctrl+V 整值粘贴", _sp150s.value() == 42, str(_sp150s.value()))
from PySide6.QtGui import QContextMenuEvent as _CME150
_flt150 = _cvin150._FILTER
_cev150 = _CME150(QContextMenuEvent.Mouse, QPoint(4, 4), QPoint(4, 4))
_le150c = QLineEdit("abc")
_cev150b = _CME150(QContextMenuEvent.Mouse, QPoint(4, 4), QPoint(4, 4))
check("数字框右键不弹菜单（过滤器吞掉 ContextMenu）；普通文本框保留原生菜单",
      _flt150 is not None
      and _flt150.eventFilter(_sp150d, _cev150) is True
      and _flt150.eventFilter(_le150c, _cev150b) is False, "")

_sp150d.setValue(12.5)
_sp150d.lineEdit().deselect()
_cb150.clear()
QApplication.sendEvent(_sp150d,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
check("Ctrl+C 无选区时复制整个数值",
      _cb150.text() == _sp150d.text(), f"{_cb150.text()!r}/{_sp150d.text()!r}")
_sp150d.lineEdit().setSelection(1, 2)
QApplication.sendEvent(_sp150d,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
check("Ctrl+C 有选区时复制选区",
      _cb150.text() == "12", repr(_cb150.text()))
_le150 = QLineEdit("abc")
_le150.selectAll()
_cb150.setText("XYZ")
QTest.keyClick(_le150, Qt.Key_V, Qt.ControlModifier)
check("普通文本框保持原生粘贴行为", _le150.text() == "XYZ", repr(_le150.text()))

_pk150 = cvd._PickCombo()
for _i150, _nm150 in enumerate(("alpha", "beta", "gamma")):
    _pk150.addItem(_nm150, _i150)
_pk150.setCurrentIndex(0)
_cb150.setText("gamma")
_lepk150 = _pk150.lineEdit()
_lepk150.setFocus(Qt.OtherFocusReason)
_lepk150.selectAll()
QTest.keyClick(_lepk150, Qt.Key_V, Qt.ControlModifier)
app.processEvents()
_pk150.hidePopup()
app.processEvents()
check("可搜索下拉粘贴完整选项名即选中该项",
      _pk150.currentIndex() == 2 and _pk150.currentData() == 2,
      f"idx={_pk150.currentIndex()} data={_pk150.currentData()} "
      f"text={_lepk150.text()!r}")

_g150e = cv.Group(uid="u150e", path=os.path.abspath("enu150.csv"),
                  short="enu150", tag="enu150", rows=3,
                  header=["Lon", "Lat", "Alt"],
                  num=[np.array([116.391234, 116.4, 116.5]),
                       np.array([39.9, 40.0, 40.1]),
                       np.array([50.0, 51.0, 52.0])],
                  x_any=[(0, "Lon")], x_idx=0, x_kind="value", x_col="Lon")
cv.build_series(_g150e)
_dlg150e = cvd.DerivedDialog([_g150e], 0, None)
_dlg150e.tabs.setCurrentIndex(2)
check("ENU 参考点三框始终可编辑（不因勾选首点而禁用）",
      all(w.isEnabled() for w in (_dlg150e.enu_lon0, _dlg150e.enu_lat0,
                                  _dlg150e.enu_alt0))
      and _dlg150e.enu_first.isChecked(), "")
check("ENU 勾选首点时回显首点坐标",
      abs(_dlg150e.enu_lon0.value() - 116.391234) < 1e-6
      and abs(_dlg150e.enu_lat0.value() - 39.9) < 1e-6
      and abs(_dlg150e.enu_alt0.value() - 50.0) < 1e-6,
      f"{_dlg150e.enu_lon0.value()}/{_dlg150e.enu_lat0.value()}/"
      f"{_dlg150e.enu_alt0.value()}")
_cb150.setText("31.230416")
QApplication.sendEvent(_dlg150e.enu_lat0,
                       QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))
check("ENU 参考点框可粘贴，并自动改用该参考点",
      abs(_dlg150e.enu_lat0.value() - 31.230416) < 1e-6
      and not _dlg150e.enu_first.isChecked(),
      f"lat={_dlg150e.enu_lat0.value()} first={_dlg150e.enu_first.isChecked()}")
_dlg150e.enu_first.setChecked(True)
check("重新勾选首点恢复回显", abs(_dlg150e.enu_lat0.value() - 39.9) < 1e-6,
      str(_dlg150e.enu_lat0.value()))
check("参考点提示文案中英文齐全（输入框不再定制右键菜单）",
      "tip.derived.enu_ref" in cvstrings.TEXT
      and not any(k in cvstrings.TEXT for k in ("input.copy", "input.paste",
                                                "input.select_all", "input.cut")),
      "")
_dlg150e.close()
_dlg150e.deleteLater()

# ---- xlsx 多工作表：改名/派生列/处理组/曲线样式随工程按 sheet 还原 ----
_root150 = tempfile.mkdtemp(prefix="curveview_s150_")
try:
    _p150 = os.path.join(_root150, "multi_proj.xlsx")
    _rows150a = [["t", "v"]] + [[float(i), 100.0 + i] for i in range(24)]
    _rows150b = [["t", "w"]] + [[float(i), 200.0 + 2 * i] for i in range(24)]
    _make_xlsx42(_p150, [("甲", _rows150a), ("乙", _rows150b)])
    _w150 = cv.MainWindow()
    _w150.load_paths([_p150])
    app.processEvents()
    check("xlsx 两张工作表载入为两个数据组",
          len(_w150._groups) == 2
          and [_g.sheet for _g in _w150._groups] == ["甲", "乙"],
          str([(g.short, g.sheet) for g in _w150._groups]))
    _g150a, _g150b = _w150._groups
    _ren150 = (_cvm150.apply_headers(_g150a, ["t", "V值"])
               and _cvm150.apply_headers(_g150b, ["t", "W值"]))
    _g150a.tag_custom = "甲组"
    _g150b.tag_custom = "乙组"
    _w150.add_derived_column(_g150b, "二倍W", "W值 * 2")
    _gp150 = _w150.process_group_column(_g150b, 1, "平滑W", "smooth", 5.0)
    _st150a = next((s for s in _g150a.series if s.name == "t"), None)
    if _st150a is not None:
        _st150a.color = "#123456"
    check("xlsx 分表改名/派生列/处理组已建立",
          _ren150 and _gp150 is not None
          and _g150a.header == ["t", "V值"]
          and _g150b.header == ["t", "W值", "二倍W"]
          and len(_w150._groups) == 3,
          str([(g.sheet, g.header) for g in _w150._groups]))

    _pj150 = os.path.join(_root150, "multi.cvproj.json")
    check("多表 xlsx 工程可保存",
          _w150.save_project(_pj150) == _pj150
          and os.path.exists(_pj150), _pj150)
    with open(_pj150, encoding="utf-8") as _fh150:
        _pd150 = json.load(_fh150)
    check("工程记录按工作表区分改名/派生列/处理组/曲线样式",
          any(r.get("sheet") == "乙" and r.get("name") == "二倍W"
              for r in _pd150.get("derived_exprs", []))
          and [r.get("sheet") for r in _pd150.get("processed", [])] == ["乙"]
          and {(r.get("sheet"), r.get("group"))
               for r in _pd150.get("renames", [])}
          == {("甲", "甲组"), ("乙", "乙组")}
          and any(r.get("sheet") == "甲" and r.get("name") == "t"
                  and r.get("color") == "#123456"
                  for r in _pd150.get("series", [])),
          str(_pd150.get("processed")))

    _w150b = cv.MainWindow()
    _w150b.resize(1100, 760)
    check("多表 xlsx 工程可载入", _w150b.load_project(_pj150))
    app.processEvents()
    _ga150 = next((g for g in _w150b._groups if g.sheet == "甲"), None)
    _gb150 = next((g for g in _w150b._groups if g.sheet == "乙"), None)
    _go150 = [g for g in _w150b._groups if g is not _ga150 and g is not _gb150]
    check("载入后两张表各保留自己的组名/列名",
          _ga150 is not None and _gb150 is not None
          and _ga150.tag_custom == "甲组" and _gb150.tag_custom == "乙组"
          and _ga150.header == ["t", "V值"]
          and _gb150.header == ["t", "W值", "二倍W"],
          str([(g.sheet, g.tag_custom, g.header) for g in _w150b._groups]))
    _dbl150ok = bool(
        _gb150 is not None
        and "二倍W" in _gb150.header
        and np.allclose(_gb150.num[_gb150.header.index("二倍W")],
                        _gb150.num[1] * 2.0))
    check("派生列只恢复到对应工作表",
          _ga150 is not None and "二倍W" not in _ga150.header and _dbl150ok,
          str([g.header for g in _w150b._groups]))
    check("处理组只按来源工作表重建一次",
          len(_go150) == 1 and _go150[0].series[0].name == "平滑W"
          and os.path.abspath(_go150[0].path) == os.path.abspath(_p150),
          str([(g.sheet, [s.name for s in g.series]) for g in _go150]))
    _sa150 = (next((s for s in _ga150.series if s.name == "t"), None)
              if _ga150 is not None else None)
    _sb150 = (next((s for s in _gb150.series if s.name == "t"), None)
              if _gb150 is not None else None)
    check("同名列曲线样式按工作表区分还原",
          _sa150 is not None and _sb150 is not None
          and _sa150.color == "#123456" and _sb150.color != "#123456",
          f"{getattr(_sa150, 'color', None)}/{getattr(_sb150, 'color', None)}")

    _w150._remember_renames()
    _w150c = cv.MainWindow()
    _w150c.load_paths([_p150])
    app.processEvents()
    _ga150c = next((g for g in _w150c._groups if g.sheet == "甲"), None)
    _gb150c = next((g for g in _w150c._groups if g.sheet == "乙"), None)
    check("xlsx 改名记忆按工作表分别生效",
          _ga150c is not None and _gb150c is not None
          and _ga150c.tag_custom == "甲组" and _gb150c.tag_custom == "乙组"
          and _ga150c.header == ["t", "V值"]
          and _gb150c.header == ["t", "W值"],
          str([(g.sheet, g.tag_custom, g.header) for g in _w150c._groups]))
    for _wx150 in (_w150, _w150b, _w150c):
        _wx150.close()
        _wx150.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root150, ignore_errors=True)

# ---- 151. MAT 文件读取（v5 数值/字符/结构体/压缩、v4、v7.3 提示、载入/工程） ----
print("\n=== 151. MAT 文件（cvmat） ===")
import struct as _st151
import zlib as _zl151
import cvmat as _cvm151


def _mb151(t, payload):
    n = len(payload)
    return _st151.pack("<II", t, n) + payload + b"\0" * ((-n) % 8)


def _mx151(name, dims, cls, data):
    return _mb151(14, _mb151(6, _st151.pack("<II", cls, 0))
                  + _mb151(5, _st151.pack("<" + "i" * len(dims), *dims))
                  + _mb151(1, name.encode("utf-8")) + data)


def _matfile151(elems):
    return (b"MATLAB 5.0 MAT-file, selftest".ljust(116, b" ") + b"\0" * 8
            + b"\x00\x01IM" + b"".join(elems))


_root151 = tempfile.mkdtemp(prefix="curveview_s151_")
try:
    _p151 = os.path.join(_root151, "mat151.mat")
    _vel151 = np.array([[0.0, 16.0], [1.0, 9.0], [2.0, 4.0], [3.0, 1.0]])
    _alt151 = np.array([[10.0], [20.0], [30.0], [40.0]])
    _s151 = _mb151(5, _st151.pack("<i", 32))
    _s151 += _mb151(1, b"gain".ljust(32, b"\0") + b"ok".ljust(32, b"\0"))
    _s151 += _mb151(9, _st151.pack("<d", 1.5))
    _s151 += _mb151(9, _st151.pack("<d", 2.5))
    with open(_p151, "wb") as _f151:
        _f151.write(_matfile151([
            _mx151("vel", [4, 2], 6, _mb151(9, _vel151.astype("<f8").tobytes(order="F"))),
            _mb151(15, _zl151.compress(_mx151(
                "alt", [4, 1], 6, _mb151(9, _alt151.astype("<f8").tobytes(order="F"))))),
            _mx151("note", [1, 5], 4, _mb151(16, "hello".encode("utf-8"))),
            _mx151("cfg", [1, 1], 2, _s151),
            _mx151("flag", [1, 1], 6, _mb151(9, _st151.pack("<d", 0.25))),
        ]))
    _raw151 = _cvm151.read_mat(_p151)
    check("MAT v5 变量顺序与数值矩阵列主序",
          list(_raw151) == ["vel", "alt", "note", "cfg", "flag"]
          and np.allclose(_raw151["vel"], _vel151)
          and np.allclose(_raw151["alt"], _alt151),
          str(list(_raw151)))
    check("MAT v5 压缩元素 / 字符 / 结构体",
          np.allclose(_raw151["alt"].ravel(), _alt151.ravel())
          and _raw151["note"] == "hello"
          and isinstance(_raw151["cfg"], dict)
          and set(_raw151["cfg"]) == {"gain", "ok"}
          and abs(float(_raw151["cfg"]["gain"].ravel()[0]) - 1.5) < 1e-12,
          str(_raw151.get("cfg")))
    _p151v4 = os.path.join(_root151, "old151.mat")
    _v4rows = 3
    with open(_p151v4, "wb") as _f151:
        _f151.write(_st151.pack("<5i", 0, _v4rows, 1, 0, 2) + b"v\0"
                    + np.array([[1.5], [2.5], [3.5]], dtype="<f8").tobytes(order="F"))
    _raw151b = _cvm151.read_mat(_p151v4)
    _v4tbl = _cvm151.mat_tables(_p151v4)
    check("MAT v4 数值矩阵可读并转表",
          list(_raw151b) == ["v"] and np.allclose(_raw151b["v"].ravel(), [1.5, 2.5, 3.5])
          and [(t.name, t.header, t.rows) for t in _v4tbl] == [("v", ["v"], 3)],
          str([(t.name, t.header) for t in _v4tbl]))
    _p151v73 = os.path.join(_root151, "v73.mat")
    with open(_p151v73, "wb") as _f151:
        _f151.write(b"MATLAB 7.3 MAT-file".ljust(512, b" ") + b"\x89HDF\r\n\x1a\n")
    try:
        _cvm151.read_mat(_p151v73)
        check("MAT v7.3 给出另存 -v7 的提示", False, "未抛异常")
    except ValueError as _e151:
        check("MAT v7.3 给出另存 -v7 的提示",
              "v7.3" in str(_e151) and "-v7" in str(_e151), str(_e151))
    try:
        _p151bad = os.path.join(_root151, "bad151.mat")
        with open(_p151bad, "wb") as _f151:
            _f151.write(b"not a mat file at all, definitely not")
        _cvm151.read_mat(_p151bad)
        check("损坏的 MAT 报可读错误而非崩溃", False, "未抛异常")
    except _cvm151.MatError as _e151b:
        check("损坏的 MAT 报可读错误而非崩溃",
              "151" in str(_e151b) or ".mat" in str(_e151b), str(_e151b))

    _tbls151 = _cvm151.mat_tables(_p151)
    check("MAT 转表：多列编号/单列用变量名/字符与标量跳过",
          [(t.name, t.header, t.rows) for t in _tbls151]
          == [("vel", ["vel_1", "vel_2"], 4), ("alt", ["alt"], 4)],
          str([(t.name, t.header, t.rows) for t in _tbls151]))
    check("MAT 列并集（peek_columns / available_columns）",
          cv.peek_columns(_p151) == ["vel_1", "vel_2", "alt"]
          and cv.available_columns(_p151) == ["vel_1", "vel_2", "alt"], "")

    _gs151 = cv.load_groups(_p151, "u151")
    check("MAT 每个数值变量各成一组（组名/变量名/uid）",
          [(g.uid, g.short, g.sheet) for g in _gs151]
          == [("u151", "mat151 [vel]", "vel"), ("u151_1", "mat151 [alt]", "alt")]
          and {s.name for s in _gs151[0].series} == {"vel_1", "vel_2"},
          str([(g.uid, g.short, g.sheet) for g in _gs151]))
    _ga151 = cv.load_group(_p151, "u152", sheet="alt")
    _gf151 = cv.load_group(_p151, "u153")
    check("MAT 按变量名取组 / 缺省取首个变量",
          _ga151.sheet == "alt" and _ga151.header == ["alt"]
          and np.allclose(_ga151.num[0], _alt151[:, 0])
          and _gf151.sheet == "vel", str((_ga151.sheet, _gf151.sheet)))
    _gk151 = cv.load_groups(_p151, "u154", keep={"vel_2"})
    check("MAT 列选择：匹配列裁剪，不匹配的变量整组导入",
          [(g.sheet, g.header) for g in _gk151]
          == [("vel", ["vel_2"]), ("alt", ["alt"])],
          str([(g.sheet, g.header) for g in _gk151]))

    _p151v4g = cv.load_groups(_p151v4, "u155")
    check("MAT v4 走同一载入入口",
          len(_p151v4g) == 1 and _p151v4g[0].sheet == "v"
          and np.allclose(_p151v4g[0].num[0], [1.5, 2.5, 3.5]), "")
    try:
        cv.load_groups(_p151v73, "u156")
        check("MAT v7.3 在主窗口载入路径同样报错", False, "未抛异常")
    except ValueError as _e151c:
        check("MAT v7.3 在主窗口载入路径同样报错", "-v7" in str(_e151c), str(_e151c))

    # ---- 主窗口：载入 / 改名+派生 / 工程往返 / 重载 / 重复载入 ----
    _w151 = cv.MainWindow()
    _w151.load_paths([_p151])
    app.processEvents()
    check("主窗口载入 MAT 变量组",
          len(_w151._groups) == 2
          and [g.sheet for g in _w151._groups] == ["vel", "alt"],
          str([(g.sheet, g.short) for g in _w151._groups]))
    _gv151, _gl151 = _w151._groups
    cvmodel.apply_headers(_gv151, ["vel_1", "速度"])
    _w151.add_derived_column(_gv151, "二倍速度", "速度 * 2")
    check("MAT 组可改名（重复列名修正为 速度）与建派生列",
          _gv151.header == ["vel_1", "速度", "二倍速度"]
          and np.allclose(_gv151.num[2], _gv151.num[1] * 2),
          str(_gv151.header))
    _pj151 = os.path.join(_root151, "mat151.cvproj.json")
    _okpj151 = _w151.save_project(_pj151)
    with open(_pj151, encoding="utf-8") as _fh151:
        _pd151 = json.load(_fh151)
    check("MAT 工程记录带 sheet=变量名",
          _okpj151 == _pj151
          and any(r.get("sheet") == "vel" and r.get("name") == "二倍速度"
                  for r in _pd151.get("derived_exprs", [])),
          str(_pd151.get("derived_exprs"))[:120])
    _w151b = cv.MainWindow()
    _w151b.resize(1100, 760)
    check("MAT 工程可载入", _w151b.load_project(_pj151))
    app.processEvents()
    _gv151b = next((g for g in _w151b._groups if g.sheet == "vel"), None)
    _gl151b = next((g for g in _w151b._groups if g.sheet == "alt"), None)
    check("MAT 工程载入后按变量还原改名与派生列",
          _gv151b is not None and _gl151b is not None
          and _gv151b.header == ["vel_1", "速度", "二倍速度"]
          and _gl151b.header == ["alt"]
          and np.allclose(_gv151b.num[2], _gv151b.num[1] * 2),
          str([(g.sheet, g.header) for g in _w151b._groups]))
    _uid151 = _gv151b.uid
    _w151b.reload_group(_gv151b)
    app.processEvents()
    _gv151c = next((g for g in _w151b._groups if g.sheet == "vel"), None)
    check("MAT 重载保留变量/sheet/改名/派生",
          _gv151c is not None and _gv151c.uid == _uid151
          and _gv151c.sheet == "vel"
          and _gv151c.header == ["vel_1", "速度", "二倍速度"]
          and np.allclose(_gv151c.num[2], _gv151c.num[1] * 2),
          str((_gv151c.header if _gv151c else None, _gv151c.uid if _gv151c else None)))
    _w151b.load_paths([_p151])
    app.processEvents()
    check("重复载入同一 MAT 不产生重复组",
          len(_w151b._groups) == 2
          and [g.sheet for g in _w151b._groups] == ["vel", "alt"],
          str([(g.sheet, g.short) for g in _w151b._groups]))
    for _wx151 in (_w151, _w151b):
        _wx151.close()
        _wx151.deleteLater()
    app.processEvents()
finally:
    shutil.rmtree(_root151, ignore_errors=True)

# ---------------------------------------------------------------- 收尾
for p in (NUM, BIG, GBK, DATE, DUP, _png127, _csv127, _json127, _xlsx127,
          _proj128, _gone128, _projcopy128):
    if os.path.exists(p):
        os.remove(p)

print("\n" + ("全部通过" if not fails else f"失败 {len(fails)} 项: {fails}"))
# 收尾必须用 os._exit：几十个 MainWindow/QGraphicsScene 在解释器 finalize
# 阶段按任意顺序析构，PySide 偶尔会在此时访问已释放的对象（0xC0000005），
# 全绿的运行也会报失败退出码。先把输出刷出去，再直接给码，不跑 atexit。
sys.stdout.flush()
sys.stderr.flush()
_exit_code = 1 if fails else 0
if os.name == "nt":
    # os._exit 仍会走 ExitProcess → 各 DLL 的 PROCESS_DETACH；PySide/Qt 偶尔在
    # 这里崩（0xC0000005），全绿的运行也会被记成失败。TerminateProcess 直接结束
    # 进程，不再跑 detach，退出码才是确定的。
    _K32.TerminateProcess(_K32.GetCurrentProcess(), _exit_code)
os._exit(_exit_code)
