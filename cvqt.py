# -*- coding: utf-8 -*-
"""运行环境兼容开关（在 import pyqtgraph 之前导入）。

Win7 版运行时是 Python 3.8 + PySide2（Qt 5.15）：源码 import 的是 PySide6，
由 ``win7_compat/PySide6`` 兼容层转发到 PySide2。pyqtgraph 会按模块可用性
自己挑绑定，看到 PySide6 兼容层后会去找不存在的 shiboken6，所以必须先把
绑定锁到 PySide2。正式版（Python 3.13 + PySide6）不做任何改动。
"""
from __future__ import annotations

import os
import sys

if sys.version_info < (3, 9):
    os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide2")


def apply_ui_defaults(app) -> None:
    """Win7 版（Qt5）界面默认字体对齐正式版（Qt6）。

    Qt5 中文 Windows 的 ``QApplication`` 默认字体取自系统消息字体，是
    SimSun/宋体 9pt；Qt6 是 Microsoft YaHei UI 9pt。界面控件没写字体族
    （QSS 只设字号），不补这一步 Win7 版整个界面会从雅黑变宋体。没有该
    字体时退回微软雅黑；正式版（Qt6）本身已正确，不做事。

    注意：不要在兼容层里子类化 ``QApplication``——PySide2 下 Python 子类
    在解释器收尾析构时会触发访问冲突（进程以 0xC0000005 退出，命令行错误
    路径拿不到退出码 2）；改由入口在 ``QApplication`` 构造完成后调用本函数。
    """
    if sys.version_info >= (3, 9) or app is None:
        return
    try:
        from PySide6.QtGui import QFontDatabase
        fams = set(QFontDatabase.families())
        family = next((n for n in ("Microsoft YaHei UI", "Microsoft YaHei")
                       if n in fams), "")
        if not family:
            return
        f = app.font()
        if f.family() != family or f.pointSize() != 9:
            f.setFamily(family)
            f.setPointSize(9)
            app.setFont(f)
    except Exception:  # noqa: BLE001 —— 字体兜底失败不该拦住启动
        pass
