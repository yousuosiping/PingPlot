# -*- coding: utf-8 -*-
"""PySide6.QtWidgets 的 Win7 兼容转发（实际来自 PySide2.QtWidgets）。"""
from __future__ import annotations

from PySide2 import QtCore as _qtcore
from PySide2 import QtWidgets as _qtwidgets
from PySide2.QtWidgets import *  # noqa: F401,F403


def _patch_widgets() -> None:
    # Qt6 把 exec_() 统一成 exec()；Qt5 只有 exec_()。
    for _name in ("QDialog", "QMenu", "QApplication", "QFileDialog",
                  "QInputDialog", "QMessageBox", "QProgressDialog",
                  "QColorDialog", "QFontDialog", "QAbstractItemView",
                  "QComboBox", "QMainWindow", "QWidget"):
        _cls = getattr(_qtwidgets, _name, None)
        if _cls is None:
            continue
        if not hasattr(_cls, "exec") and hasattr(_cls, "exec_"):
            try:
                setattr(_cls, "exec", _cls.exec_)
            except (AttributeError, TypeError):
                pass

    # 图形场景鼠标事件（Qt5 在 QtWidgets 里）补 Qt6 的 position()/globalPosition()
    _gsme = getattr(_qtwidgets, "QGraphicsSceneMouseEvent", None)
    if _gsme is not None:
        from PySide2.QtCore import QPointF
        if not hasattr(_gsme, "position"):
            _gsme.position = _gsme.pos
        if not hasattr(_gsme, "globalPosition"):
            _gsme.globalPosition = lambda self: QPointF(self.screenPos())


_patch_widgets()
