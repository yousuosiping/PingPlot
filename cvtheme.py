"""界面主题：颜色、调色板、全局 QSS。

从 curveview.py 拆出；只依赖颜色常量，不依赖 Qt。
"""
from __future__ import annotations

# ------------------------------------------------------------------ 主题
# 浅色主题（默认）。

UI_BG = "#f6f7f9"
PANEL_BG = "#ffffff"
BORDER = "#e2e5eb"
FG = "#1b1f24"
FG_MUTED = "#6b7280"
# 再淡一档：文件列表里"看见了但载不进来"的条目用这个色，比正文淡、仍能读清
FG_FAINT = "#a3aab6"
PLOT_BG = "#ffffff"
# 图上的文字一律用近黑：白底图表要经得起打印/缩放，灰色刻度在报告里最先糊掉。
PLOT_FG = "#111111"
# 轴线与子图方框：同样是近黑（网格线由它按 alpha 变淡，学不到别处去）
GRID = "#3f4653"
CURSOR = "#9aa3af"
ACCENT = "#3b7fd4"

# 白底上能分辨的调色板（暗色那套的浅黄/浅青在白底会糊）
PALETTE = [
    "#d93b3b", "#1f6fd0", "#2f9e44", "#e08b00",
    "#8f4fd1", "#0f9b9b", "#c93a7a", "#5c6b7a",
    "#7a8b1f", "#4b5f8f", "#a35b2a", "#2d7d6e",
    "#e2574c", "#3f8efc", "#6aa726", "#f2a20c",
    "#a86ce0", "#14a3a3", "#d44f9b", "#8b95a3",
]

QSS = f"""
QMainWindow {{ background: {UI_BG}; }}
QWidget#sidePanel {{ background: {UI_BG}; }}
QWidget#pathBar {{ background: {UI_BG}; }}
/* 绘图区头部：白底 + 一条发丝线。按钮一律无边框（QPushButton#flatBtn）：
   带圆角的描边按钮贴在分隔线旁边，总要留出几像素空隙，看着像"没对齐"。 */
QWidget#areaHeader {{ background: {PLOT_BG}; border-bottom: 1px solid {BORDER}; }}
QWidget#areaBody {{ background: {PLOT_BG}; }}
/* 活动子图：整格描一道 2px 强调色外框。
   非活动态用"2px 透明边"占位，切换时布局不动，子图不会跳一下。 */
QFrame#subFrame {{
    background: {PLOT_BG}; border: 2px solid transparent; border-radius: 0px;
}}
QFrame#subFrame[active="true"] {{
    background: {PLOT_BG}; border: 2px solid {ACCENT}; border-radius: 0px;
}}
QFrame#subFrame[dropTarget="true"] {{
    background: {PLOT_BG}; border: 2px dashed {ACCENT}; border-radius: 0px;
}}
QToolButton#dragGrip {{
    border: none; background: transparent; color: {FG_FAINT};
    font-size: 13px; padding: 0px;
}}
QToolButton#dragGrip:hover {{ background: #e6e9ef; color: {FG}; border-radius: 4px; }}
QToolBar {{
    background: {PANEL_BG}; border: none; border-bottom: 1px solid {BORDER};
    spacing: 3px; padding: 0px 8px;
}}
QToolButton {{ color: {FG}; padding: 4px 9px; border-radius: 6px; border: none; }}
QToolButton:hover {{ background: #eef1f6; }}
QToolButton:checked {{ background: #dfe9f7; color: #17539b; }}
QToolButton:pressed {{ background: #e4e8ef; }}
QMenuBar {{
    background: {PANEL_BG}; color: {FG};
    border-bottom: 1px solid {BORDER}; padding: 1px 4px;
}}
QMenuBar::item {{ padding: 4px 10px; border-radius: 5px; background: transparent; }}
QMenuBar::item:selected {{ background: #eef1f6; }}
QMenuBar::item:pressed {{ background: #e4e8ef; }}
QMenu {{
    background: {PANEL_BG}; border: 1px solid {BORDER};
    border-radius: 8px; padding: 4px;
}}
QMenu::item {{ padding: 4px 18px; border-radius: 4px; color: {FG}; }}
QMenu::item:selected {{ background: #dfe9f7; }}
QStatusBar {{ background: {UI_BG}; border-top: 1px solid {BORDER}; }}
QStatusBar QLabel {{ color: {FG}; }}
QTreeWidget {{
    background: {PANEL_BG}; border: 1px solid {BORDER}; border-radius: 8px;
    alternate-background-color: #fafbfc; outline: none;
}}
QTreeWidget::item {{ padding: 1px 0px; color: {FG}; border-radius: 4px; }}
QTreeWidget::item:selected {{ background: #dfe9f7; color: {FG}; }}
/* 分支/缩进那一格也要跟着选中色，否则选中行最左侧会多出一块"系统高亮"
   的小矩形（和行底不同色，看着像多画了个框） */
QTreeWidget::branch {{ background: transparent; border: none; }}
QTreeWidget::branch:selected {{ background: #dfe9f7; border: none; }}
/* 底部 AB 统计面板：白底 + 一条发丝线，和绘图区头部对称 */
QWidget#bottomPanel {{ background: {PLOT_BG}; border-top: 1px solid {BORDER}; }}
/* 分栏把手：平时透明，悬停才显出来，提示这里可以拖动 */
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: #dfe9f7; }}
QTableWidget {{
    background: {PANEL_BG}; border: 1px solid {BORDER}; border-radius: 8px;
    gridline-color: #eef0f4;
}}
QTableWidget::item {{ padding: 2px 6px; color: {FG}; }}
QTableWidget::item:selected {{ background: #dfe9f7; color: {FG}; }}
QDialog {{ background: {UI_BG}; }}
QListWidget {{
    background: {PANEL_BG}; border: 1px solid {BORDER}; border-radius: 8px;
    outline: none;
}}
QListWidget::item {{ padding: 4px 6px; color: {FG}; border-radius: 4px; }}
QListWidget::item:selected {{ background: #dfe9f7; color: {FG}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {PANEL_BG}; border: 1px solid {BORDER}; border-radius: 7px;
    padding: 3px 7px; color: {FG}; selection-background-color: #bcd6f6;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid #86aee2;
}}
/* 不可编辑时明显淡下去：筛选里"仅介于需要值2"，值2 关掉时要看得出来 */
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {FG_FAINT}; background: #f4f5f8; border-color: #eceef2;
}}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    border: 1px solid {BORDER}; background: {PANEL_BG};
    selection-background-color: #dfe9f7; selection-color: {FG}; outline: none;
}}
QPushButton {{
    background: {PANEL_BG}; border: 1px solid {BORDER}; border-radius: 7px;
    padding: 4px 12px; color: {FG};
}}
QPushButton:hover {{ background: #f1f3f7; border-color: #d3d8e0; }}
QPushButton:pressed {{ background: #e6e9ef; }}
/* 绘图区头部的按钮：默认完全透明（和 A / A-B 一致），只在悬停/按下时浮一层
   浅底；不再用灰底方块，几个按钮看起来才是等距的一排。 */
QPushButton#flatBtn {{
    background: transparent; border: none; border-radius: 7px;
    padding: 4px 7px; color: {FG};
}}
QPushButton#flatBtn:hover {{ background: #eef1f6; }}
QPushButton#flatBtn:pressed {{ background: #e4e8ef; }}
/* 开关型头部按钮：开启时用强调色底 */
QPushButton#flatBtn:checked {{ background: #dfe9f7; color: #17539b; }}
/* 不给 tab 部件的 pane 子控件写规则：只要写了（哪怕 border: none），Qt 就会在
   tab 栏最顶上多画一条 1px 的白线——页面本身有自己的白底，这条线纯属多余。 */
QTabBar {{ background: transparent; }}
QTabBar::tab {{
    background: transparent; color: {FG_MUTED}; border: none;
    padding: 5px 14px; margin: 5px 3px 0px 3px; border-radius: 8px;
}}
QTabBar::tab:selected {{ background: {PANEL_BG}; color: {FG}; }}
QTabBar::tab:hover {{ background: #eceff4; color: {FG}; }}
QTabBar::tab:selected:hover {{ background: {PANEL_BG}; }}
QHeaderView::section {{
    background: #f2f4f7; border: none; border-right: 1px solid #e8ebf0;
    padding: 4px 5px; color: {FG_MUTED};
}}
QLabel {{ color: {FG}; }}
"""

