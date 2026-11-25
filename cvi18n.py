# -*- coding: utf-8 -*-
"""PingPlot 国际化（稳定 key 通道，P4 后唯一机制）。

设计要点
--------
1. 每条界面文案在 ``cvstrings.TEXT`` 里有稳定 key 与 zh/en 双语；
   ``tr(key, **kw)`` 按当前语言查表并用**具名占位符**渲染。
2. 常驻控件用 ``set_text(widget, key, slot=...)`` 把 key 记在控件自身
   （``_tr_bind``），切语言时 ``retranslate_keys(root)`` 按 key 重渲染。
   有界、幂等，不做子串替换、不扫全树、不靠反查表。
3. 数据文本（列名/文件名/曲线名/用户标题）永不进 tr —— 它们不是 key，
   从结构上避免被误翻。
4. 查不到 key 返回 key 本身并记进 ``MISSING``（自测可见，不静默）。

P4（2026-11-19）：已删除旧 ``ZH2EN``/``_SRC``/``_PROTECTED``/``t()``/
``retranslate_tree``/show 扫树。本模块只保留稳定 key 一条路径。
"""
from __future__ import annotations

import json
import os
from typing import Any

import cvconfig
import cvstrings

# ---------------------------------------------------------------- 语言状态
LANG = "zh"                       # "zh" | "en"，由 init_from_settings() 覆盖


def _settings_path() -> str:
    return cvconfig.settings_path()


def init_from_settings() -> str:
    """启动时从偏好读取语言（缺失/损坏都按中文）。"""
    global LANG
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        lang = data.get("lang", "zh") if isinstance(data, dict) else "zh"
    except (OSError, ValueError):
        lang = "zh"
    LANG = lang if lang in ("zh", "en") else "zh"
    return LANG


def set_lang(lang: str) -> None:
    """切换语言并写偏好。lang 只接受 'zh'/'en'。"""
    global LANG
    LANG = lang if lang in ("zh", "en") else "zh"
    try:
        os.makedirs(os.path.dirname(_settings_path()), exist_ok=True)
        with open(_settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data["lang"] = LANG
    try:
        with open(_settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


_MISSING: set[str] = set()        # 查表失败的 key（自测/开发期可见，不静默）


def missing_keys() -> set[str]:
    """返回目前为止查表失败的 key 集合（副本）。"""
    return set(_MISSING)


def clear_missing() -> None:
    _MISSING.clear()


def tr(key: str, **kw: Any) -> str:
    """按稳定 key 取当前语言文本，并用具名占位符渲染。

    - 查不到 key（或对应语言缺条目）→ 返回 key 本身，并记进 ``MISSING``。
      宁可界面上出现 "dlg.style.title" 这种显眼的 key，也不要静默显示中文/空白。
    - ``{n}`` 之类的具名占位符由调用方以关键字传入；占位符对不上同样记 MISSING。
    - 输出**不再经过 t()**：两套机制输入集不相交（见模块文档）。
    """
    if not isinstance(key, str) or not key:
        return key
    ent = cvstrings.TEXT.get(key)
    if ent is None:
        _MISSING.add(key)
        return key
    text = ent.en if LANG == "en" else ent.zh
    if not text:
        _MISSING.add(key)
        return text or key
    if kw:
        try:
            text = text.format(**kw)
        except (KeyError, IndexError, ValueError):
            _MISSING.add(key)
    return text


# 控件上保存"哪个槽绑了哪个 key"的属性名；值是 {slot: (key, kw)}。
_TR_BIND = "_tr_bind"


def _render_slot(obj: Any, slot: str, key: str, kw: dict) -> None:
    """把 key 渲染进控件的某个文本槽。槽名见 set_text() 的说明。"""
    text = tr(key, **kw)
    try:
        if slot == "text":
            obj.setText(text)
        elif slot == "tooltip":
            obj.setToolTip(text)
        elif slot == "window_title":
            obj.setWindowTitle(text)
        elif slot == "title":            # QMenu / QGroupBox
            obj.setTitle(text)
        elif slot == "placeholder":
            obj.setPlaceholderText(text)
        elif slot.startswith("tab:"):
            obj.setTabText(int(slot[4:]), text)
        elif slot.startswith("item:"):   # QComboBox 项
            obj.setItemText(int(slot[5:]), text)
        elif slot.startswith("table_item:"):   # QTableWidgetItem: row:col
            r, c = slot[11:].split(":")
            obj.setText(int(r), int(c), text)
        elif slot.startswith("cell_tip:"):      # QTableWidget 某个格子的 tooltip
            # 为什么挂在 table 上而不是那个 QTableWidgetItem 上：item 不是 QObject，
            # findChildren 找不到它，绑定在它身上切语言时永远不会被重渲染。
            r, c = slot[9:].split(":")
            it = obj.item(int(r), int(c))
            if it is not None:
                it.setToolTip(text)
        elif slot.startswith("header:"):        # QTableWidget / QTreeWidget 表头某一列
            from PySide6.QtWidgets import QTableWidgetItem
            i = int(slot[7:])
            if hasattr(obj, "headerItem"):
                # QTreeWidget 的表头是唯一的 headerItem，没有
                # setHorizontalHeaderItem —— 早先按 QTableWidget 的方式设，
                # 抛 AttributeError 被下面吞掉，于是文件区表头永远是建控件
                # 那一刻的中文，切语言不跟着变。
                it = obj.headerItem()
                if it is not None:
                    it.setText(i, text)
            else:
                obj.setHorizontalHeaderItem(i, QTableWidgetItem(text))
    except (AttributeError, TypeError, IndexError, RuntimeError):
        # 控件已被销毁或槽型不匹配：文本没设上也别炸，MISSING 里已有记录
        pass


def set_text(obj: Any, key: str, slot: str = "text", **kw: Any) -> str:
    """把控件的一个文本槽绑到稳定 key 上并立即渲染，返回渲染结果。

    slot 取值：text / tooltip / window_title / title / placeholder /
    ``tab:<i>`` / ``item:<i>`` / ``header:<i>`` / ``table_item:<r>:<c>`` /
    ``cell_tip:<r>:<c>``。
    绑定信息挂在控件自身的 ``_tr_bind`` 上（不是全局表），所以切语言时无需
    反查、也不会随运行时间增长。
    """
    book = getattr(obj, _TR_BIND, None)
    if book is None:
        book = {}
        try:
            setattr(obj, _TR_BIND, book)
        except (AttributeError, TypeError):
            return tr(key, **kw)
    book[slot] = (key, dict(kw))
    _render_slot(obj, slot, key, kw)
    return tr(key, **kw)


def text_of(obj: Any, slot: str = "text") -> str:
    """读回控件某槽当前绑定（自测与调试用）；没绑定时返回空串。"""
    book = getattr(obj, _TR_BIND, None) or {}
    item = book.get(slot)
    return item[0] if item else ""


def unbind(obj: Any, slot: str = "") -> None:
    """清掉控件上的 key 绑定（内容要重建前调用）。slot 留空则全清。

    为什么需要它：``item:<i>`` 这类按序号绑定的槽，在 combo 重新填内容后
    序号所指的东西已经换人了。不清掉的话，切语言时会按旧序号去渲染，
    轻则改错项、重则 IndexError（虽然被 _render_slot 吞掉，但绑定表越来越脏）。
    """
    book = getattr(obj, _TR_BIND, None)
    if not book:
        return
    if slot:
        book.pop(slot, None)
    else:
        book.clear()


def retranslate_keys(root: Any) -> int:
    """按 key 重渲染 root 及其后代上所有已绑定的文本槽，返回刷新条数。

    与 ``retranslate_tree`` 的分工：那个按"文本内容"猜着翻（旧机制），这个按
    "控件自己记着的 key"精确重渲染（新机制）。切语言时先跑旧的、再跑新的，
    新机制后跑，因此 key 绑定的控件不会被旧机制二次改写。
    """
    from PySide6.QtCore import QObject

    targets = [root]
    if isinstance(root, QObject):
        try:
            targets += root.findChildren(QObject)
        except RuntimeError:
            pass
    seen: set[int] = set()
    n = 0
    for obj in targets:
        if obj is None or id(obj) in seen:
            continue
        seen.add(id(obj))
        book = getattr(obj, _TR_BIND, None)
        if not book:
            continue
        for slot, (key, kw) in list(book.items()):
            _render_slot(obj, slot, key, kw)
            n += 1
    return n


