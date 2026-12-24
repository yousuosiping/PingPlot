# -*- coding: utf-8 -*-
"""PySide6.QtCore 的 Win7 兼容转发（实际来自 PySide2.QtCore）。"""
from __future__ import annotations

from PySide2 import QtCore as _qtcore
from PySide2.QtCore import *  # noqa: F401,F403


def _patch_event_position() -> None:
    """Qt5 事件用 localPos()/globalPos()；Qt6 代码用 position()/globalPosition()。

    补在类对象上而不是逐处改调用点：正式版（PySide6）本来就有这两个方法，
    Win7 版把缺失的方法补成返回 QPointF（与 Qt6 一致，调用方还会 .toPoint()）。
    """
    from PySide2.QtCore import QPointF

    def _pos(self):
        fn = getattr(self, "localPos", None)
        if fn is not None:
            return fn()
        fn = getattr(self, "posF", None)
        if fn is not None:
            return fn()
        return QPointF(self.pos())

    def _gpos(self):
        fn = getattr(self, "globalPos", None)
        if fn is not None:
            return QPointF(fn())
        fn = getattr(self, "screenPos", None)
        if fn is not None:
            return QPointF(fn())
        return _pos(self)

    for _name in ("QEvent", "QMouseEvent", "QWheelEvent", "QDropEvent",
                  "QDragMoveEvent", "QDragEnterEvent", "QHoverEvent",
                  "QTabletEvent", "QContextMenuEvent"):
        _cls = getattr(_qtcore, _name, None)
        if _cls is None:
            continue
        if not hasattr(_cls, "position"):
            try:
                setattr(_cls, "position", _pos)
            except (AttributeError, TypeError):
                pass
        if not hasattr(_cls, "globalPosition"):
            try:
                setattr(_cls, "globalPosition", _gpos)
            except (AttributeError, TypeError):
                pass


_patch_event_position()
