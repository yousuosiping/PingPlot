# -*- coding: utf-8 -*-
"""PingPlot 配置目录：**唯一**的存放位置计算来源。

curveview.py（偏好/恢复）与 cvi18n.py（语言偏好）原先各自实现了一份
``_settings_path``，改动其一容易漏同步。这里下沉公共的目录计算，两边各自
保留可 patch 的 ``_settings_path`` 薄委托（自测依赖 patch 它做隔离），因此
读写语义（curveview 通用 merge、cvi18n 专写 lang）保持原样、互不干扰。

版本 1.2.17（阶段 A / 架构优化 #6）。
"""
from __future__ import annotations

import os
import tempfile

APP_DIR_NAME = "curveview"


def app_dir() -> str:
    """应用数据目录：优先 LOCALAPPDATA，退化到系统临时目录。

    环境变量 ``CURVEVIEW_CONFIG_DIR`` 可以整体改到这里（自测、便携运行用）：
    自测会开关窗口并把偏好写盘，指到临时目录才不会动开发机上的真实设置。
    """
    ov = os.environ.get("CURVEVIEW_CONFIG_DIR")
    if ov:
        return ov
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, APP_DIR_NAME)


def settings_path() -> str:
    """界面偏好（主题/语言等）文件位置，和崩溃恢复文件同目录。"""
    return os.path.join(app_dir(), "settings.json")


def recovery_path() -> str:
    """崩溃恢复文件位置。"""
    return os.path.join(app_dir(), "recovery.json")


def remove_recovery() -> None:
    """删掉崩溃恢复文件（不存在算成功）。

    curveview 里的 ``_remove_recovery`` 只是这个的薄委托；工程保存/载入的
    mixin（cvproject）也直接调这里，省得反向 import curveview 成环。
    """
    try:
        os.remove(recovery_path())
    except OSError:
        pass
