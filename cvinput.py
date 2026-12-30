# -*- coding: utf-8 -*-
"""数字输入框（QSpinBox / QDoubleSpinBox）的复制/粘贴增强。

Qt 默认把粘贴当成"在光标处插入"：点进一个显示成 ``0.000000`` 的数字框，
光标停在中间，Ctrl+V 粘贴 ``116.39`` 会得到非法的 ``0.000116.390000``，
控件直接拒收——用户看到的现象就是"粘贴没反应"。这里在 QApplication 上
挂一个幂等的事件过滤器：

* 数字框里 Ctrl+V / Shift+Insert 一律按**整值替换**处理：先清洗文本
  （全角数字、全角符号、Unicode 负号、前后缀、千分位、空白），再 setValue；
* 没有选中文本时 Ctrl+C 复制整个数值（有选区照常复制选区）；
* 右键菜单换成同源的 复制 / 粘贴 / 全选，不依赖原生菜单的"插入"语义。

只影响 QAbstractSpinBox（含其内部 QLineEdit）；普通 QLineEdit 和可编辑
下拉框保持 Qt 原生行为。
"""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QLineEdit,
                               QMenu, QSpinBox)

import cvi18n as i18n

_FULLWIDTH = str.maketrans({
    "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
    "５": "5", "６": "6", "７": "7", "８": "8", "９": "9",
    "．": ".", "，": ",", "＋": "+", "－": "-", "　": " ",
})
_MINUS_CHARS = "\u2212\u2013\u2014"          # − – —
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d*)?$")

_FILTER = None


def _spin_of(obj):
    """事件接收者 → 对应的数字框（本身或内部 QLineEdit）。"""
    if isinstance(obj, QAbstractSpinBox):
        return obj
    if isinstance(obj, QLineEdit):
        p = obj.parent()
        if isinstance(p, QAbstractSpinBox):
            return p
    return None


def _clean_number(text, spin) -> str:
    """粘贴文本 → 纯数字串（去空白/前后缀/千分位、全角与 Unicode 负号归一）。"""
    raw = str(text or "").replace("\r", "\n")
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
    if not lines:
        return ""
    s = lines[0].translate(_FULLWIDTH)
    for ch in _MINUS_CHARS:
        s = s.replace(ch, "-")
    s = s.replace("\u00a0", " ").strip()
    pre = (spin.prefix() or "").strip() if hasattr(spin, "prefix") else ""
    suf = (spin.suffix() or "").strip() if hasattr(spin, "suffix") else ""
    if pre and s.startswith(pre):
        s = s[len(pre):].strip()
    if suf and s.endswith(suf):
        s = s[:-len(suf)].strip()
    s = "".join(s.split()).replace("'", "").replace("_", "")
    if not s:
        return ""
    if "," in s:
        if _THOUSANDS.match(s):
            s = s.replace(",", "")
        elif s.count(",") == 1 and "." not in s:
            s = s.replace(",", ".")      # 1,5 → 1.5
        else:
            s = s.replace(",", "")
    # 常见的尾巴单位（° / %）不参与数值解析
    s = s.rstrip("°%").strip()
    return s


def parse_number(text, spin):
    """清洗并解析成数值；非法返回 None。整数框拒绝非整数值（12.0 算 12）。"""
    s = _clean_number(text, spin)
    if not s:
        return None
    try:
        if isinstance(spin, QSpinBox):
            if re.fullmatch(r"[+-]?\d+", s):
                return int(s)
            f = float(s)
            if not math.isfinite(f) or f != int(f):
                return None
            return int(f)
        f = float(s)
        if not math.isfinite(f):
            return None
        return f
    except (TypeError, ValueError, OverflowError):
        return None


def paste_into_spin(spin, text: str | None = None) -> bool:
    """把剪贴板文本作为**整个数值**粘进数字框；超出范围按控件上下限夹紧。"""
    if text is None:
        cb = QApplication.clipboard()
        text = cb.text() if cb is not None else ""
    val = parse_number(text, spin)
    if val is None:
        return False
    try:
        if isinstance(spin, QSpinBox):
            val = max(int(spin.minimum()), min(int(spin.maximum()), int(val)))
        else:
            val = max(float(spin.minimum()), min(float(spin.maximum()), float(val)))
        spin.setValue(val)
        spin.interpretText()
        return True
    except (TypeError, ValueError, OverflowError):
        return False


def copy_from_spin(spin) -> bool:
    """复制数字框：有选区复制选区，没有选区复制整个数值文本。"""
    le = spin.lineEdit()
    if le is None:
        return False
    txt = le.selectedText().replace("\u2029", "\n") or spin.text()
    if not txt:
        return False
    cb = QApplication.clipboard()
    if cb is None:
        return False
    cb.setText(txt)
    return True


def _show_spin_menu(spin, global_pos) -> None:
    menu = QMenu(spin)
    le = spin.lineEdit()
    enabled = bool(spin.isEnabled() and not spin.isReadOnly())
    act_copy = menu.addAction(i18n.tr("input.copy"))
    act_copy.setEnabled(enabled)
    act_paste = menu.addAction(i18n.tr("input.paste"))
    cb = QApplication.clipboard()
    act_paste.setEnabled(enabled and bool(cb is not None and cb.text()))
    menu.addSeparator()
    act_all = menu.addAction(i18n.tr("input.select_all"))
    act_all.setEnabled(bool(spin.isEnabled()))
    chosen = menu.exec(global_pos)
    if chosen is act_copy:
        copy_from_spin(spin)
    elif chosen is act_paste:
        paste_into_spin(spin)
    elif chosen is act_all and le is not None:
        le.setFocus(Qt.OtherFocusReason)
        le.selectAll()


class _InputFilter(QObject):
    """挂在 QApplication 上的数字框粘贴/复制/右键菜单过滤器。"""

    def eventFilter(self, obj, ev) -> bool:      # noqa: N802
        spin = _spin_of(obj)
        if spin is None:
            return False
        et = ev.type()
        if et == QEvent.KeyPress:
            if not spin.isEnabled() or spin.isReadOnly():
                return False
            key = ev.key()
            mods = ev.modifiers()
            if mods & Qt.AltModifier:
                return False
            ctrl = bool(mods & (Qt.ControlModifier | Qt.MetaModifier))
            shift = bool(mods & Qt.ShiftModifier)
            if ((ctrl and not shift and key == Qt.Key_V)
                    or (shift and not ctrl and key == Qt.Key_Insert)):
                paste_into_spin(spin)
                ev.accept()
                return True          # 非法文本也吞掉，别退回"光标处插入"
            if (ctrl and key == Qt.Key_C) or (ctrl and not shift
                                              and key == Qt.Key_Insert):
                if copy_from_spin(spin):
                    ev.accept()
                    return True
                return False
        elif et == QEvent.ContextMenu:
            if not spin.isEnabled():
                return False
            try:
                pos = ev.globalPos()
            except AttributeError:
                pos = spin.mapToGlobal(spin.rect().center())
            _show_spin_menu(spin, pos)
            return True
        return False


def install(app=None) -> bool:
    """幂等安装过滤器；没有 QApplication 时返回 False。"""
    global _FILTER
    app = app or QApplication.instance()
    if app is None:
        return False
    if _FILTER is not None:
        try:
            if _FILTER.parent() is app:
                return True
        except RuntimeError:          # 底层 C++ 对象已销毁（测试重建应用）
            _FILTER = None
    flt = _InputFilter(app)
    app.installEventFilter(flt)
    _FILTER = flt
    return True
