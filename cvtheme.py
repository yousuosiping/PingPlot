"""界面主题：多套预设配色，QSS 由同一份模板按主题生成。

本模块只做颜色运算与字符串模板，不依赖 Qt —— 运行时切换（应用到窗口、
重绘已存在的图元）由 curveview 的 `apply_theme()` 驱动。

每套主题只写 11 个基础色 + 曲线调色板 + 三个标记色，其余（悬停/选中/禁用/
表头/图例底…）由 mix()/shade() 从基础色派生：亮色主题自动往深里走，暗色主题
自动往亮里走，新增主题时不用手工凑二十多个色值。

模块级常量（PLOT_BG / QSS …）是"默认主题"的快照，供 `from cvtheme import ...`
的老代码与自测使用；切换主题时 curveview 会用 tokens() 的结果覆盖自己的全局名。
"""
from __future__ import annotations

import cvlog

DEFAULT_THEME = "light"

# 主题表。曲线调色板一律给足 20 色（每 4 条一个色系轮换），且与各自的画布底色
# 成对挑选：浅色主题用压得住白底的深色，暗色主题整组提亮，换主题不出现"糊在底上"。
THEMES: dict[str, dict] = {
    "light": {
        "label": "浅色",
        "dark": False,
        "ui_bg": "#f6f7f9",
        "panel_bg": "#ffffff",
        "border": "#e2e5eb",
        "fg": "#1b1f24",
        "fg_muted": "#6b7280",
        "fg_faint": "#a3aab6",
        "plot_bg": "#ffffff",
        "plot_fg": "#111111",
        "grid": "#3f4653",
        "cursor": "#9aa3af",
        "accent": "#3b7fd4",
        "event_color": "#8b5cf6",
        "ab_a": "#d93b3b",
        "ab_b": "#1f6fd0",
        "palette": [
            "#d93b3b", "#1f6fd0", "#2f9e44", "#e08b00",
            "#8f4fd1", "#0f9b9b", "#c93a7a", "#5c6b7a",
            "#7a8b1f", "#4b5f8f", "#a35b2a", "#2d7d6e",
            "#e2574c", "#3f8efc", "#6aa726", "#f2a20c",
            "#a86ce0", "#14a3a3", "#d44f9b", "#8b95a3",
        ],
    },
    "dark": {
        "label": "深色",
        "dark": True,
        "ui_bg": "#16181c",
        "panel_bg": "#1e2126",
        "border": "#2f343d",
        "fg": "#e6e9ef",
        "fg_muted": "#9aa3b0",
        "fg_faint": "#6b7480",
        # 画布比面板再深一档：曲线是前景，底色要退到后面去
        "plot_bg": "#17191d",
        "plot_fg": "#e9edf2",
        "grid": "#59616e",
        "cursor": "#7d8796",
        "accent": "#4d9bff",
        "event_color": "#b197fc",
        "ab_a": "#ff6b6b",
        "ab_b": "#57a8ff",
        "palette": [
            "#ff6b6b", "#57a8ff", "#51cf66", "#ffc53d",
            "#b197fc", "#38d9a9", "#f783ac", "#adb5bd",
            "#c0ca33", "#8fa8e8", "#ffa94d", "#63d9cf",
            "#ff8787", "#74c0fc", "#a9e34b", "#ffd43b",
            "#d0bfff", "#66d9e8", "#faa2c1", "#ced4da",
        ],
    },
    "midnight": {
        "label": "午夜蓝",
        "dark": True,
        "ui_bg": "#0f1620",
        "panel_bg": "#172232",
        "border": "#27364a",
        "fg": "#dbe6f2",
        "fg_muted": "#8fa3bb",
        "fg_faint": "#647890",
        "plot_bg": "#111a26",
        "plot_fg": "#e2ecf7",
        "grid": "#55687f",
        "cursor": "#6f88a3",
        "accent": "#45b8e8",
        "event_color": "#b49cff",
        "ab_a": "#ff7b7b",
        "ab_b": "#5eb0ff",
        "palette": [
            "#ff7b7b", "#5eb0ff", "#5ce08a", "#ffcb52",
            "#b49cff", "#4be0c8", "#ff8fc0", "#9fb3c8",
            "#c8d94f", "#8fb0f0", "#ffb066", "#5fd6c9",
            "#ff9090", "#86c8ff", "#b6e35a", "#ffd966",
            "#cdb8ff", "#7fe3ea", "#ffb3cf", "#c3d0dc",
        ],
    },
    "warm": {
        "label": "暖砂",
        "dark": False,
        "ui_bg": "#f4efe4",
        "panel_bg": "#fbf7ee",
        "border": "#e0d7c6",
        "fg": "#2b241c",
        "fg_muted": "#6f6353",
        "fg_faint": "#a79a86",
        "plot_bg": "#fdfaf3",
        "plot_fg": "#1f1a14",
        "grid": "#4a4238",
        "cursor": "#a1957f",
        "accent": "#b5651d",
        "event_color": "#8f5cc4",
        "ab_a": "#b83a2e",
        "ab_b": "#20609e",
        "palette": [
            "#b83a2e", "#20609e", "#3d7a34", "#b57500",
            "#6f45a3", "#157a72", "#a83863", "#5b5346",
            "#6b7a1e", "#43567c", "#8a4a1f", "#2a6b5e",
            "#c24639", "#2f76c8", "#5d8a26", "#c98500",
            "#8f5cc4", "#1f8b8b", "#b84a7d", "#7a7266",
        ],
    },
    "contrast": {
        "label": "高对比",
        "dark": True,
        "ui_bg": "#000000",
        "panel_bg": "#0d0d0d",
        "border": "#4a4a4a",
        "fg": "#ffffff",
        "fg_muted": "#c9c9c9",
        "fg_faint": "#8a8a8a",
        "plot_bg": "#000000",
        "plot_fg": "#ffffff",
        "grid": "#8f8f8f",
        "cursor": "#bfbfbf",
        "accent": "#ffd400",
        "event_color": "#e6a8ff",
        "ab_a": "#ff2d2d",
        "ab_b": "#2d8cff",
        "palette": [
            "#ff2d2d", "#2d8cff", "#22cc55", "#ffd000",
            "#cc66ff", "#00cccc", "#ff4fa3", "#a0a0a0",
            "#ccdd00", "#6f8fff", "#ff8c00", "#00e0b0",
            "#ff6666", "#66baff", "#99e600", "#ffbb00",
            "#dda0ff", "#40e0e0", "#ff99cc", "#d0d0d0",
        ],
    },
}


def theme_names() -> list[str]:
    """预设主题的内部名，顺序即菜单顺序（浅色在最前，作为默认）。"""
    return list(THEMES)


def theme_label(name: str) -> str:
    return THEMES.get(name, THEMES[DEFAULT_THEME])["label"]


# ------------------------------------------------- 当前主题（跨模块的唯一真源）
# curveview.apply_theme() 会把 token 灌进自己的全局名，那是"快照"式更新；
# 搬到别的模块的代码（如 cvmodel._color_for）拿不到那份快照，改读这里。
# 两边同步由 apply_theme() 调 set_current() 保证。
_CURRENT = DEFAULT_THEME
_TOK_CACHE: dict[str, dict] = {}
_REFRESHERS: list = []


def add_refresher(fn) -> None:
    """登记"主题变了请刷新你自己的 token 全局名"的回调（幂等）。

    curveview 用 globals().update() 刷新自己的那份；其它模块（cvui/cvdialogs）
    各有自己的 token 全局名，靠这个回调同步，避免各写一套监听。
    """
    if fn not in _REFRESHERS:
        _REFRESHERS.append(fn)


def watch_tokens(g: dict, keys, palette: bool = False) -> None:
    """把某个模块的 token 全局名绑到当前主题：先写一遍，之后切主题自动重写。

    g 传 ``globals()``。原先 cvcanvas/cvplot/cvui/cvdialogs/cvexport/cvtree
    各自复制了一份几乎一样的 refresh_tokens()，改一处容易漏，收在这里一份。
    """
    def refresh() -> None:
        t = current_tokens()
        for k in keys:
            g[k] = t[k]
        if palette:
            g["PALETTE"] = t["PALETTE"]

    refresh()
    add_refresher(refresh)


def set_current(name: str) -> str:
    """记录当前主题名（非法名退回默认），并通知所有已登记的模块刷新。"""
    global _CURRENT
    _CURRENT = name if name in THEMES else DEFAULT_THEME
    for fn in tuple(_REFRESHERS):
        try:
            fn()
        except Exception as exc:        # noqa: BLE001
            # 一个模块没刷上不该拦住其余模块，否则整窗停在半新半旧；
            # 但"某块颜色不变"这类问题只能靠日志定位，所以点名回调。
            cvlog.warn_failed(
                f"theme refresher {getattr(fn, '__qualname__', fn)}", exc)
    return _CURRENT


def current() -> str:
    return _CURRENT


def current_tokens() -> dict:
    """当前主题的 token 字典（按主题缓存，切换时才重建）。"""
    got = _TOK_CACHE.get(_CURRENT)
    if got is None:
        got = _TOK_CACHE[_CURRENT] = tokens(_CURRENT)
    return got


def current_palette() -> list[str]:
    """当前主题的曲线调色板（按列名取色用）。"""
    return current_tokens()["PALETTE"]


# ---------------------------------------------------------------- 颜色运算
def _rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(
        f"{max(0, min(255, int(round(v)))):02x}" for v in rgb)


def mix(a: str, b: str, t: float) -> str:
    """a、b 之间的线性插值（t=0 → a，t=1 → b）。"""
    t = max(0.0, min(1.0, float(t)))
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return _hex((ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t))


def shade(color: str, amount: float) -> str:
    """amount>0 往白提亮，<0 往黑压暗（绝对值 = 混合比例）。"""
    amount = float(amount)
    return mix(color, "#ffffff" if amount > 0 else "#000000", abs(amount))


def _ink_on(bg: str) -> str:
    """给定底色返回可读的正文色（相对亮度的粗判，用于输入框选中文字）。"""
    r, g, b = _rgb(bg)
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    return "#111111" if lum > 0.55 else "#f4f7fb"


# ---------------------------------------------------------------- 主题 token
def tokens(name: str = DEFAULT_THEME) -> dict:
    """把一套主题展开成绘制/样式要用的全部颜色，键名即 curveview 的全局名。"""
    key = name if name in THEMES else DEFAULT_THEME
    t = THEMES[key]
    dark = bool(t["dark"])
    ui, panel, border = t["ui_bg"], t["panel_bg"], t["border"]
    fg, muted, faint = t["fg"], t["fg_muted"], t["fg_faint"]
    plot_bg, plot_fg = t["plot_bg"], t["plot_fg"]
    accent = t["accent"]
    # 悬停/按下：亮色底朝文字色走一点（变深），暗色底同理（变亮）
    sel_text = mix(panel, accent, 0.45)
    # 轴刻度行上的时间块（A/B 时刻、事件时刻）：亮色主题是深底白字，
    # 暗色主题翻成浅一档的深灰底亮字，都靠"与画布底反向"来抢眼。
    chip_bg = mix(plot_bg, plot_fg, 0.16 if dark else 0.78)
    return {
        "THEME_NAME": key,
        "THEME_DARK": dark,
        "UI_BG": ui,
        "PANEL_BG": panel,
        "BORDER": border,
        "FG": fg,
        "FG_MUTED": muted,
        "FG_FAINT": faint,
        "PLOT_BG": plot_bg,
        "PLOT_FG": plot_fg,
        "GRID": t["grid"],
        "CURSOR": t["cursor"],
        "ACCENT": accent,
        "HOVER_BG": mix(panel, fg, 0.07),
        "PRESS_BG": mix(panel, fg, 0.14),
        "SEL_BG": mix(panel, accent, 0.30 if dark else 0.20),
        "SEL_FG": shade(accent, 0.30) if dark else shade(accent, -0.42),
        "SEL_TEXT": sel_text,
        "SEL_INK": _ink_on(sel_text),
        "ALT_ROW": mix(panel, ui, 0.55),
        "HEADER_BG": mix(panel, fg, 0.05),
        "HEADER_LINE": mix(border, fg, 0.06),
        "HOVER_BORDER": mix(border, fg, 0.14),
        "FOCUS_BORDER": mix(border, accent, 0.55),
        "DISABLED_BG": mix(panel, ui, 0.70),
        "DISABLED_BORDER": mix(border, panel, 0.45),
        # 图上辅助线/标注框：从画布底色朝字色走，暗底自动变浅
        "DIM_LINE": mix(plot_bg, plot_fg, 0.30),
        "ANN_BORDER": mix(plot_bg, plot_fg, 0.45),
        # 工具条上的 ‹ › + ×：浅色主题要纯黑（灰调在这几个细笔画字符上
        # 看着发虚），暗色主题纯黑会糊进底里，仍用正文色。
        "ARROW_FG": "#000000" if not dark else fg,
        "MARKER_OUTLINE": plot_bg,
        "AXIS_CHIP_BG": chip_bg,
        "AXIS_CHIP_FG": _ink_on(chip_bg),
        "LEGEND_BG": panel,
        "LEGEND_ALPHA": 232 if dark else 218,
        "EVENT_COLOR": t["event_color"],
        "AB_A": t["ab_a"],
        "AB_B": t["ab_b"],
        "PALETTE": list(t["palette"]),
    }


# ---------------------------------------------------------------- 全局 QSS
def qss(name: str = DEFAULT_THEME) -> str:
    """整套控件样式表。所有颜色都从 token 来，模板结构与浅色版逐条对应。"""
    c = tokens(name)
    return f"""
QMainWindow {{ background: {c['UI_BG']}; border: 1px solid {c['BORDER']}; }}
QWidget#sidePanel {{ background: {c['UI_BG']}; }}
QWidget#pathBar {{ background: {c['UI_BG']}; }}
/* 绘图区头部：画布底色 + 一条发丝线。按钮一律无边框（QPushButton#flatBtn）：
   带圆角的描边按钮贴在分隔线旁边，总要留出几像素空隙，看着像"没对齐"。 */
QWidget#areaHeader {{ background: {c['PLOT_BG']}; border-left: 1px solid {c['BORDER']}; }}
QWidget#areaBody {{ background: {c['PLOT_BG']}; }}
/* 活动子图：整格描一道 2px 强调色外框。
   非活动态用"2px 透明边"占位，切换时布局不动，子图不会跳一下。 */
QFrame#subFrame {{
    background: {c['PLOT_BG']}; border: 2px solid transparent; border-radius: 0px;
}}
QFrame#subFrame[active="true"] {{
    background: {c['PLOT_BG']}; border: 2px solid {c['ACCENT']}; border-radius: 0px;
}}
QFrame#subFrame[dropTarget="true"] {{
    background: {c['PLOT_BG']}; border: 2px dashed {c['ACCENT']}; border-radius: 0px;
}}
QToolButton#dragGrip {{
    border: none; background: transparent; color: {c['FG_FAINT']};
    font-size: 13px; padding: 0px;
}}
QToolButton#dragGrip:hover {{ background: {c['HOVER_BG']}; color: {c['FG']}; border-radius: 4px; }}
QToolBar {{
    background: {c['PANEL_BG']}; border: none; border-bottom: 1px solid {c['BORDER']};
    spacing: 3px; padding: 0px 8px;
}}
QToolButton {{ color: {c['FG']}; padding: 4px 9px; border-radius: 6px; border: none; }}
QToolButton:hover {{ background: {c['HOVER_BG']}; }}
QToolButton:checked {{ background: {c['SEL_BG']}; color: {c['SEL_FG']}; }}
QToolButton:pressed {{ background: {c['PRESS_BG']}; }}
/* 菜单项下移 4px（1.4.30）：菜单项的垂直位置只认 QMenuBar 自己的 padding，
   QMenuBar::item 的 padding/margin 怎么改都不动（被 QStyle 内部吃掉了）。
   原来 padding 0 时菜单项顶在 y=0、文字中线在 12，而左边的品牌图标与右边的
   三键都在 16，三者差 4px 看着不齐。加 4px 后菜单文字也落到 16。
   这条只管菜单项：三键不是 cornerWidget 了（见 curveview._build_window_buttons），
   是自己定位在 y=0 的子控件，不受这里影响，贴边悬停照旧。 */
QMenuBar {{
    background: {c['PANEL_BG']}; color: {c['FG']};
    border-bottom: 1px solid {c['BORDER']}; padding: 4px 4px 0px 4px;
}}
QMenuBar::item {{ padding: 4px 10px; border-radius: 5px; background: transparent; }}
QMenuBar::item:selected {{ background: {c['HOVER_BG']}; }}
QMenuBar::item:pressed {{ background: {c['PRESS_BG']}; }}
/* 无边框窗口：菜单栏右端的窗口按钮。字号演变：26x18 / 13px → 40x30 / 17px
   → 1.4.29 试过 26px（1.5 倍）→ 1.4.30 按用户意见回到 17px：26px 在 32px
   高的格子里太满，且三个符号的墨迹底部被挤得不一样高。
   padding-bottom 2px：17px 的 − 与 × 字形在 em 框里偏下约 2px，抬 2px 后
   符号中线才和左边图标、菜单文字一样落在 16；□ 天生再低 1px，肉眼看不出来。
   关闭键 hover 用系统红，形状不变，免得和普通按钮混在一起认不出来。 */
QToolButton#winBtn, QToolButton#winBtnMax, QToolButton#winBtnClose {{
    border: none; background: transparent; color: {c['FG_MUTED']};
    font-size: 17px; padding: 0 0 2px 0; border-radius: 5px;
}}
/* □（最大化）的墨迹在 em 框里比 − / × 又低 1px，多抬 1px 才和另两个齐。 */
QToolButton#winBtnMax {{ padding-bottom: 3px; }}
QToolButton#winBtn:hover, QToolButton#winBtnMax:hover {{ background: {c['HOVER_BG']}; color: {c['FG']}; }}
QToolButton#winBtnClose:hover {{ background: #C42B1C; color: #FFFFFF; }}
QMenu {{
    background: {c['PANEL_BG']}; border: 1px solid {c['BORDER']};
    border-radius: 8px; padding: 4px;
}}
QMenu::item {{ padding: 4px 18px; border-radius: 4px; color: {c['FG']}; }}
QMenu::item:selected {{ background: {c['SEL_BG']}; }}
/* 浮出的临时提示（原状态栏）：浅底 + 细边框，盖在绘图区上不抢眼；
   只活几秒，所以不给它描阴影，免得像一张"卡片"停在图上。 */
QLabel#toastLabel {{
    background: {c['UI_BG']}; color: {c['FG']};
    border: 1px solid {c['BORDER']}; border-radius: 6px; padding: 5px 10px;
}}
QTreeWidget {{
    background: {c['PANEL_BG']}; border: 1px solid {c['BORDER']}; border-radius: 8px;
    alternate-background-color: {c['ALT_ROW']}; outline: none;
}}
QTreeWidget::item {{ padding: 1px 0px; color: {c['FG']}; border-radius: 4px; }}
QTreeWidget::item:selected {{ background: {c['SEL_BG']}; color: {c['FG']}; }}
/* 分支/缩进那一格也要跟着选中色，否则选中行最左侧会多出一块"系统高亮"
   的小矩形（和行底不同色，看着像多画了个框） */
QTreeWidget::branch {{ background: transparent; border: none; }}
QTreeWidget::branch:selected {{ background: {c['SEL_BG']}; border: none; }}
/* 底部 AB 统计面板：画布底色 + 一条发丝线，和绘图区头部对称 */
QWidget#bottomPanel {{ background: {c['PLOT_BG']}; border-top: 1px solid {c['BORDER']}; }}
/* 分栏把手：平时透明，悬停才显出来，提示这里可以拖动 */
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {c['SEL_BG']}; }}
/* A-B 统计表开了交替行色：不写这条时交替行取 Fusion 调色板的浅色
   AlternateBase，暗色主题下就变成"浅底浅字"，整行看不见。 */
QTableWidget {{
    background: {c['PANEL_BG']}; border: 1px solid {c['BORDER']}; border-radius: 8px;
    gridline-color: {c['HEADER_LINE']}; alternate-background-color: {c['ALT_ROW']};
}}
QTableWidget::item {{ padding: 2px 6px; color: {c['FG']}; }}
QTableWidget::item:selected {{ background: {c['SEL_BG']}; color: {c['FG']}; }}
QDialog {{ background: {c['UI_BG']}; }}
QListWidget {{
    background: {c['PANEL_BG']}; border: 1px solid {c['BORDER']}; border-radius: 8px;
    outline: none;
}}
QListWidget::item {{ padding: 4px 6px; color: {c['FG']}; border-radius: 4px; }}
QListWidget::item:selected {{ background: {c['SEL_BG']}; color: {c['FG']}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {c['PANEL_BG']}; border: 1px solid {c['BORDER']}; border-radius: 7px;
    padding: 3px 7px; color: {c['FG']};
    selection-background-color: {c['SEL_TEXT']}; selection-color: {c['SEL_INK']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {c['FOCUS_BORDER']};
}}
/* 不可编辑时明显淡下去：筛选里"仅介于需要值2"，值2 关掉时要看得出来 */
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {c['FG_FAINT']}; background: {c['DISABLED_BG']}; border-color: {c['DISABLED_BORDER']};
}}
QComboBox::drop-down {{ border: none; width: 18px; }}
/* 绘图区头部的"行/列"微调框：只有一位数，通用规则的 7px 内边距会把数字挤到
   一根线，这里收到 4px；底部 12px 留给左右箭头（数字占上半，鼠标移到底部
   就不会变成文字光标）。系统微调按钮压成 0 宽——Fusion 的按钮自带方形
   bevel，套在圆角框里会把右边削成直角；箭头由 _TinySpin 自己画在底部。 */
QSpinBox#layoutSpin {{ padding: 1px 4px 12px 4px; }}
QSpinBox#layoutSpin::up-button, QSpinBox#layoutSpin::down-button {{
    width: 0px; border: none; background: transparent;
}}
QComboBox QAbstractItemView {{
    border: 1px solid {c['BORDER']}; background: {c['PANEL_BG']};
    selection-background-color: {c['SEL_BG']}; selection-color: {c['FG']}; outline: none;
}}
QPushButton {{
    background: {c['PANEL_BG']}; border: 1px solid {c['BORDER']}; border-radius: 7px;
    padding: 4px 12px; color: {c['FG']};
}}
QPushButton:hover {{ background: {c['HOVER_BG']}; border-color: {c['HOVER_BORDER']}; }}
QPushButton:pressed {{ background: {c['PRESS_BG']}; }}
/* 绘图区头部的按钮：默认完全透明（和 A / A-B 一致），只在悬停/按下时浮一层
   底色；不再用灰底方块，几个按钮看起来才是等距的一排。 */
QPushButton#flatBtn {{
    background: transparent; border: none; border-radius: 7px;
    padding: 4px 7px; color: {c['FG']};
}}
QPushButton#flatBtn:hover {{ background: {c['HOVER_BG']}; }}
QPushButton#flatBtn:pressed {{ background: {c['PRESS_BG']}; }}
/* 开关型头部按钮：开启时用强调色底 */
QPushButton#flatBtn:checked {{ background: {c['SEL_BG']}; color: {c['SEL_FG']}; }}
/* 标签页（更改曲线、派生列）：页框要跟主题走。以前不写 pane 规则，Fusion
   的浅色页面底色会在暗色主题下漏出一大块白；标签底边又正好压在这块白边上，
   看着像"按钮和方框边界重合"。现在 pane 给主题底色 + 细边，标签留 4px 下边距。 */
QTabWidget::pane {{
    border: 1px solid {c['BORDER']}; border-radius: 8px;
    background: {c['UI_BG']};
}}
QTabBar {{ background: transparent; }}
QTabBar::tab {{
    background: transparent; color: {c['FG_MUTED']}; border: none;
    padding: 5px 14px; margin: 4px 3px 4px 3px; border-radius: 8px;
}}
QTabBar::tab:selected {{ background: {c['PANEL_BG']}; color: {c['FG']}; }}
QTabBar::tab:hover {{ background: {c['HOVER_BG']}; color: {c['FG']}; }}
QTabBar::tab:selected:hover {{ background: {c['PANEL_BG']}; }}
QHeaderView::section {{
    background: {c['HEADER_BG']}; border: none; border-right: 1px solid {c['HEADER_LINE']};
    padding: 4px 5px; color: {c['FG_MUTED']};
}}
/* 滚动条：Fusion 默认是浅凹槽 + 白滑块，暗色主题下白得刺眼。滑轨透明，
   滑块取"面板色朝文字色"的中间调（暗色自动变浅、亮色自动变深），
   悬停再走一档、按下用强调色点缀；上下箭头一律去掉，省出宽度。 */
QScrollBar:vertical {{
    background: transparent; width: 11px; margin: 2px 1px 2px 2px;
}}
QScrollBar:horizontal {{
    background: transparent; height: 11px; margin: 2px 2px 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: {mix(c['PANEL_BG'], c['FG'], 0.22)};
    min-height: 24px; border-radius: 4px; margin: 2px 0px;
}}
QScrollBar::handle:horizontal {{
    background: {mix(c['PANEL_BG'], c['FG'], 0.22)};
    min-width: 24px; border-radius: 4px; margin: 0px 2px;
}}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
    background: {mix(c['PANEL_BG'], c['FG'], 0.38)};
}}
QScrollBar::handle:vertical:pressed, QScrollBar::handle:horizontal:pressed {{
    background: {mix(c['PANEL_BG'], c['ACCENT'], 0.55)};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px; height: 0px; border: none; background: transparent;
}}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QLabel {{ color: {c['FG']}; }}
/* 小标题/提示文字：图注、字段名、"提示："这类说明性文字 */
QLabel#capLabel {{ color: {c['FG']}; font-size: 12px; }}
QLabel#hintLabel {{ color: {c['FG_MUTED']}; }}
/* 复选框/单选：QSS 不写颜色时走 Fusion 的浅色调色板，暗色主题下文字是黑的、
   指示框是白的，跟底色撞在一起。文字跟前景色走，指示框自己描边填底：
   选中直接填强调色（暗底上足够明显），悬停时描边提亮。 */
QCheckBox, QRadioButton {{ color: {c['FG']}; spacing: 6px; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {c['FG_FAINT']}; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 13px; height: 13px; border-radius: 3px;
    background: {c['PANEL_BG']};
    border: 1px solid {mix(c['PANEL_BG'], c['FG'], 0.45)};
}}
QRadioButton::indicator {{ border-radius: 7px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {c['ACCENT']};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {c['ACCENT']}; border: 1px solid {c['ACCENT']};
}}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    background: {c['DISABLED_BG']}; border-color: {c['DISABLED_BORDER']};
}}
QCheckBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled {{
    background: {c['DISABLED_BORDER']}; border-color: {c['DISABLED_BORDER']};
}}
/* 子图头部与绘图区头部的图标按钮：‹ › 翻页、书签、事件、A/A-B */
/* 竖工具条里"导航 / 带菜单 / 纯动作"三段之间的发丝线 */
QFrame#toolSep {{ background: {c['BORDER']}; border: none; }}
QToolButton#arrowBtn {{
    border: none; background: transparent; color: {c['ARROW_FG']}; padding: 0px;
}}
QToolButton#arrowBtn:hover {{
    background: {c['HOVER_BG']}; color: {c['ARROW_FG']}; border-radius: 4px;
}}
QToolButton#arrowBtn:pressed {{ background: {c['PRESS_BG']}; border-radius: 4px; }}
QToolButton#arrowBtn:disabled {{ color: {c['FG_FAINT']}; }}
QToolButton#chipMuted {{
    border: none; border-radius: 5px; padding: 0 2px;
    color: {c['FG']}; background: transparent;
}}
QToolButton#chipMuted:hover {{ background: {c['HOVER_BG']}; color: {c['FG']}; }}
QToolTip {{
    background: {c['PANEL_BG']}; color: {c['FG']};
    border: 1px solid {c['BORDER']}; padding: 3px 6px;
}}
"""


# ------------------------------------------------- 默认主题的模块级快照
# 老代码 `from cvtheme import PLOT_BG, QSS, ...` 照旧可用；切换主题时
# curveview.apply_theme() 会用自己的全局名覆盖，不依赖这里的快照。
globals().update(tokens(DEFAULT_THEME))
QSS = qss(DEFAULT_THEME)
