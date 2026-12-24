# -*- coding: utf-8 -*-
"""Win7 兼容层：把 PySide2 (Qt 5.15) 以 ``PySide6`` 的名字暴露给源码。

Python 3.8 是最后支持 Windows 7 的 CPython，而 PySide6 / Qt 6 只支持
Windows 10+。Win7 打包版因此用 PySide2 5.15（Qt 5.15，最后支持 Win7 的
Qt 系列）作为运行时；源码不需要改 import，只需在构建/运行 Python 3.8
时让本目录排在 sys.path 前面。

这里只补齐源码实际用到的 PySide6 差异：Qt6 新增的鼠标事件 position() /
globalPosition()、QAction 的导入模块位置、QDialog.exec() 命名、
QFontDatabase 静态 families() 等。补丁集中在本目录，正式版仍直接运行在
PySide6 上。
"""
from __future__ import annotations

import os

from PySide2 import __version__ as _pyside2_version

# Qt6 默认开启高 DPI 缩放；Qt5（5.6+）要显式打开，否则在 125%/150%/250%
# 缩放的屏幕上整个界面仍按 100% 画：窗口和 1px 坐标轴/边框线看着偏小偏细，
# 和正式版（Qt6）不是同一个观感。舍入策略也跟 Qt6 默认的 PassThrough 对齐
# （Qt5 默认会取整到 100%/200%），必须在 QGuiApplication 构造前设置。
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
os.environ.setdefault("QT_SCALE_FACTOR_ROUNDING_POLICY", "PassThrough")

__version__ = _pyside2_version
__win7_compat__ = True
