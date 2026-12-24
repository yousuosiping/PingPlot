# -*- coding: utf-8 -*-
"""PySide6.QtTest 的 Win7 兼容转发（自测用；实际来自 PySide2.QtTest）。"""
from __future__ import annotations

try:
    from PySide2.QtTest import *  # noqa: F401,F403
except ImportError:  # pragma: no cover - 运行版不依赖
    pass
