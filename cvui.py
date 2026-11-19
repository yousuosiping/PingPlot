"""PingPlot 的小型 UI 构件与样式常量（Qt 依赖，但不依赖主窗口）。

阶段 D 拆分第五刀的一部分：对话框和画布都要用的几样东西集中在这里——
线型表与 Qt 画笔映射、网格/刻度选项、统一的"确定/取消"按钮盒、预设色板。
curveview.py 以原名 import 回来，cv._ok_cancel / cv.LINE_STYLES 等引用不变。

主题色在这里也留一份全局名（和 curveview 同样的写法），靠 cvtheme 的
刷新回调在切主题时同步，避免"复制出去的那份永远停在浅色"。
"""
from __future__ import annotations

import cvtheme
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox

# ---------------------------------------------------------------- 主题色（会刷新）
# 显式逐个赋值而不是 globals().update()：linter 才看得见这些名字。
_TOK = cvtheme.current_tokens()
FG = _TOK["FG"]
FG_MUTED = _TOK["FG_MUTED"]
FG_FAINT = _TOK["FG_FAINT"]
PLOT_BG = _TOK["PLOT_BG"]
PLOT_FG = _TOK["PLOT_FG"]
ACCENT = _TOK["ACCENT"]
BORDER = _TOK["BORDER"]
PANEL_BG = _TOK["PANEL_BG"]
PALETTE: list[str] = _TOK["PALETTE"]
_TOKEN_KEYS = ("FG", "FG_MUTED", "FG_FAINT", "PLOT_BG", "PLOT_FG",
               "ACCENT", "BORDER", "PANEL_BG")


def refresh_tokens() -> None:
    """切主题时由 cvtheme 回调：把本模块的 token 全局名换成新主题的。"""
    global PALETTE
    t = cvtheme.current_tokens()
    g = globals()
    for k in _TOKEN_KEYS:
        g[k] = t[k]
    PALETTE = t["PALETTE"]


refresh_tokens()
cvtheme.add_refresher(refresh_tokens)

# 曲线线型（显示名, 内部名）与 Qt 画笔的映射
LINE_STYLES = (
    ("实线", "solid"),
    ("虚线", "dash"),
    ("点线", "dot"),
    ("点划线", "dashdot"),
    ("双点划线", "dashdotdot"),
)
_LS2QT = {
    "solid": Qt.SolidLine, "dash": Qt.DashLine, "dot": Qt.DotLine,
    "dashdot": Qt.DashDotLine, "dashdotdot": Qt.DashDotDotLine,
}


def _ok_cancel(parent, ok_text: str = "确定") -> QDialogButtonBox:
    """统一的"确定/取消"按钮盒（六七个对话框共用一套文案）。"""
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent)
    box.button(QDialogButtonBox.Ok).setText(ok_text)
    box.button(QDialogButtonBox.Cancel).setText("取消")
    return box

def _preset_colors() -> tuple[str, ...]:
    """预设色板：当前主题的调色板 + 前景/灰阶/底色（切主题后跟着变）。"""
    return tuple(PALETTE) + (PLOT_FG, FG_MUTED, FG_FAINT, PLOT_BG)

GRID_CHOICES = (
    ("不显示", "none"),
    ("显示主网格线", "major"),
    ("显示主次网格线", "both"),
)

TICK_CHOICES = (
    ("不显示", "none"),
    ("显示主刻度线", "major"),
    ("显示主次刻度线", "both"),
)
