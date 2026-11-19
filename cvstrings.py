# -*- coding: utf-8 -*-
"""双语词表：稳定 key → (中文, 英文)。

架构优化 #8/#18 的落点。界面文本不再"以中文原文当键、靠子串替换兜底"，
而是每一条都有稳定 key，中英并列存放：

    "hint.points": ("共 {n} 点，范围 {lo} – {hi}", "{n} points, range {lo} – {hi}"),

三点约定：

1. **具名占位符**：一律 ``{n}`` / ``{lo}``，禁止位置式 ``{}``。顺序语言不同时
   位置式必然错位，具名才能让英文自己排语序。
2. **键名分级**：``<区域>.<对象>.<用途>``，区域用 menu / dlg / btn / tip / hint /
   lbl / err / q 这类固定词，便于按批迁移与检索。
3. **改中文文案不丢译文**：译文挂 key 上，不挂中文原文上——这正是旧方案做不到的。

词表是普通 Python 模块而不是外置 JSON：打进 exe 零风险（进 hiddenimports 即可），
需要给人校对时用 ``tools/export_strings.py`` 导出 CSV。
"""
from __future__ import annotations

from typing import NamedTuple


class Entry(NamedTuple):
    """一条双语文本。zh 是唯一权威原文，en 是译文。"""

    zh: str
    en: str


# 命名约定见模块文档；新增条目务必两边都写，自测会查占位符是否对齐。
# 这里写成普通元组是为了对齐好读（一行一对），下面统一转成 Entry。
_RAW: dict[str, tuple[str, str]] = {
    # ===== 菜单栏（P1） =====
    "menu.file": ("文件", "File"),
    "menu.file.import": ("导入数据…", "Import data…"),
    "menu.file.save_proj": ("保存绘图设置…", "Save plot setup…"),
    "tip.file.save_proj": (
        "把当前的文件列表、子图布局、数据范围、AB 区间、颜色线型等存成一个工程文件",
        "Save file list, layout, ranges, A-B interval, colors and line styles "
        "to a project file"),
    "menu.file.load_proj": ("载入绘图设置…", "Load plot setup…"),
    "tip.file.load_proj": ("打开工程文件：自动载入数据并还原绘图",
                           "Open a project file: auto-load data and restore the plot"),
    "menu.file.derived": ("自定义数据…", "Custom data…"),
    "tip.file.derived": ("生成新数据：表达式计算，或滤波/平滑/重采样",
                         "Generate data: expressions or filtering/smoothing/resampling"),
    "menu.file.export_data": ("导出数据…", "Export data…"),
    "tip.file.export_data": ("导出勾选的曲线数据为 CSV（可选 A-B 区间）",
                             "Export selected curves to CSV (optional A-B range)"),
    "menu.file.quit": ("退出", "Exit"),
    "menu.style": ("绘图样式", "Plot style"),
    "tip.style": ("字体、字号、网格线、刻度线、边框、轴标题、对数 Y、线宽",
                  "Font, size, grid, ticks, border, axis titles, log Y, line width"),
    "menu.export_img": ("导出图片", "Export image"),
    "menu.export_img.current": ("导出当前绘图区…", "Export current plot area…"),
    "tip.export_img.current": ("导出当前绘图区为图片",
                               "Export current plot area as image"),
    "menu.export_img.batch": ("批量导出图片…", "Batch export images…"),
    "tip.export_img.batch": ("每个绘图区的每个子图各导出一张图片",
                             "Export one image per subplot in every plot area"),
    "menu.view": ("视图", "View"),
    "menu.view.undo": ("撤销", "Undo"),
    "menu.view.redo": ("重做", "Redo"),
    "menu.view.side": ("左栏（文件 / 工作区）", "Left panel (Files / Workspace)"),
    "tip.view.side": ("显示/隐藏左侧面板，快捷键 F9", "Toggle left panel (F9)"),
    "menu.view.bottom": ("底栏（AB 区间统计）", "Bottom panel (A-B statistics)"),
    "tip.view.bottom": ("显示/隐藏底部统计面板，快捷键 F10", "Toggle bottom panel (F10)"),
    "menu.view.theme": ("界面主题", "Theme"),
    "menu.view.lang": ("语言", "Language"),
    "menu.help": ("帮助", "Help"),
    "menu.help.about": ("关于 {name}", "About {name}"),
}

TEXT: dict[str, Entry] = {k: Entry(*v) for k, v in _RAW.items()}

LANGS = ("zh", "en")
DEFAULT_LANG = "zh"


def keys() -> list[str]:
    """全部 key（排序后返回，便于校对与 diff）。"""
    return sorted(TEXT)


def placeholders(template: str) -> set[str]:
    """取出模板里的具名占位符，如 "{n} 点 / {lo}-{hi}" → {"n","lo","hi"}。"""
    import string

    out: set[str] = set()
    try:
        for _lit, field, _spec, _conv in string.Formatter().parse(template):
            if field:
                out.add(field.split(".")[0].split("[")[0])
    except ValueError:
        # 花括号写错（如单独的 "{"）：当作没有占位符，由自测的"模板可格式化"抓
        return set()
    return out


def problems() -> list[str]:
    """词表结构自检：返回问题清单，空列表表示健康。

    查四件事：双语齐全、非空、占位符两边一致、key 名符合约定（含 "."）。
    """
    bad: list[str] = []
    for key, ent in TEXT.items():
        if "." not in key:
            bad.append(f"{key}: 键名缺少区域前缀")
        if not ent.zh:
            bad.append(f"{key}: 缺中文")
        if not ent.en:
            bad.append(f"{key}: 缺英文")
        pz, pe = placeholders(ent.zh), placeholders(ent.en)
        if pz != pe:
            bad.append(f"{key}: 占位符不一致 zh={sorted(pz)} en={sorted(pe)}")
    return bad
