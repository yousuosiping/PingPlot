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
TEXT: dict[str, Entry] = {
    # P0 只打地基，不迁移任何现有文本（这一期不改变任何显示）。
    # P1 起按界面区域分批填入，键名形如：
    #   "menu.file": ("文件", "File"),
    #   "btn.add_curve": ("添加曲线…", "Add curve…"),
    #   "hint.points": ("共 {n} 点，范围 {lo} – {hi}", "{n} points, range {lo} – {hi}"),
}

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
