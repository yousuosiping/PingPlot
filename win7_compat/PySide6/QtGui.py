# -*- coding: utf-8 -*-
"""PySide6.QtGui 的 Win7 兼容转发（实际来自 PySide2.QtGui）。"""
from __future__ import annotations

from PySide2 import QtCore as _qtcore
from PySide2 import QtGui as _qtgui
from PySide2 import QtWidgets as _qtwidgets
from PySide2.QtGui import *  # noqa: F401,F403

# Qt6 里 QAction / QActionGroup 挪到了 QtGui；Qt5 还在 QtWidgets。
# 源码统一从 QtGui 导入，这里转发过去。
QAction = _qtwidgets.QAction
QActionGroup = _qtwidgets.QActionGroup


class QFontDatabase(_qtgui.QFontDatabase):
    """Qt5 的 families() 是实例方法，Qt6 改成静态；源码按静态调用。"""

    @staticmethod
    def families(writingSystem=None):
        db = _qtgui.QFontDatabase()
        if writingSystem is None:
            return db.families()
        return db.families(writingSystem)

    @staticmethod
    def writingSystems():
        return _qtgui.QFontDatabase().writingSystems()

    @staticmethod
    def standardSizes():
        return _qtgui.QFontDatabase().standardSizes()


def _patch_gui() -> None:
    from PySide2.QtCore import QPointF

    # 鼠标事件补 position()/globalPosition()（Qt6 语义，返回 QPointF）
    if not hasattr(_qtgui.QMouseEvent, "position"):
        _qtgui.QMouseEvent.position = _qtgui.QMouseEvent.localPos
    if not hasattr(_qtgui.QMouseEvent, "globalPosition"):
        _qtgui.QMouseEvent.globalPosition = (
            lambda self: QPointF(self.globalPos()))
    # QWheelEvent 5.15 已有 position()；老版本没有时退回 posF()/pos()
    if not hasattr(_qtgui.QWheelEvent, "position"):
        _qtgui.QWheelEvent.position = _qtgui.QWheelEvent.posF
    if not hasattr(_qtgui.QWheelEvent, "globalPosition"):
        def _wheel_gpos(self):
            fn = getattr(self, "globalPosF", None)
            if fn is not None:
                return fn()
            return QPointF(self.globalPos())
        _qtgui.QWheelEvent.globalPosition = _wheel_gpos
    if hasattr(_qtgui, "QDropEvent") and not hasattr(_qtgui.QDropEvent, "position"):
        _qtgui.QDropEvent.position = lambda self: QPointF(self.pos())

    # Qt6 的 QDrag.exec() / QDrag.exec_()：Qt5 只有 exec_()
    _drag = getattr(_qtgui, "QDrag", None)
    if _drag is not None and not hasattr(_drag, "exec"):
        _drag.exec = _drag.exec_


_patch_gui()
