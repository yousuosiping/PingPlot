# -*- coding: utf-8 -*-
"""工作区顶部的「组名条」：始终列出所有数据组，滚到哪就点亮哪一组。

树的缩进是 0（扁平列表），一屏塞得下十几行；数据一多滚两下，某一行到底属于
哪份文件就分不出来了——用户报的"工作区滚动时看不出数据是哪个组的"。这条
常驻在树上方、不进树自己的滚动区：

  · 每个数据组一枚小按钮，永远都在；按面板宽度自动换行（最多三行，再多
    才横向省略），不占树的竖直滚动空间；
  · 树滚到哪，就把"最上面那一行所属的组"点亮（加粗 + 主题色 + 浅色药丸底）；
  · 点一下直接跳到该组（展开 + 滚到视野顶部），省得在长列表里翻。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QToolButton, QWidget

import cvtheme

_TOK = cvtheme.current_tokens()
_FG = _TOK["FG"]
_FG_MUTED = _TOK["FG_MUTED"]
_ACCENT = _TOK["ACCENT"]
_PILL = "rgba(125,125,150,0.16)"
_PILL_BORDER = "rgba(125,125,150,0.30)"

cvtheme.watch_tokens(globals(), ("FG", "FG_MUTED", "ACCENT"))

_MAX_CHIP = 14          # 单枚按钮最多显示几个字，再长就省略（完整名进提示）
_ROW_H = 20             # 每行高度（含 1px 间隔）
_MAX_ROWS = 3


class GroupNameBar(QWidget):
    """所有数据组名的一排常驻按钮（宽度不够就换行，不走横向滚动条）。"""

    picked = Signal(str)                # 点了某个组（uid）

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("groupNameBar")
        self._lay = QGridLayout(self)
        self._lay.setContentsMargins(0, 1, 0, 1)
        self._lay.setHorizontalSpacing(3)
        self._lay.setVerticalSpacing(1)
        self._lay.setColumnStretch(99, 1)     # 右侧留空，按钮从左边排起
        self._btns: list[QToolButton] = []
        self._uids: list[str] = []
        self._sig: tuple = ()
        self._active = ""
        self._styled = None
        self._rows = 1
        self._apply_height()
        self.setVisible(False)

    # -- 构建 ---------------------------------------------------------
    def set_groups(self, items: list[tuple[str, str, str]]) -> None:
        """``items`` = [(uid, 显示名, 完整提示名)]；一律按当前组列表重建。"""
        sig = tuple(items)
        if sig == self._sig:
            return
        self._sig = sig
        was = self._active
        for b in self._btns:
            b.setParent(None)
            b.deleteLater()
        self._btns = []
        self._uids = []
        for uid, text, tip in items:
            b = QToolButton(self)
            b.setAutoRaise(True)
            b.setText(text if len(text) <= _MAX_CHIP else text[:_MAX_CHIP - 1] + "…")
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.setFixedHeight(_ROW_H - 2)
            b.clicked.connect(lambda _c=False, u=uid: self.picked.emit(u))
            self._btns.append(b)
            self._uids.append(uid)
        self.setVisible(bool(items))
        self._active = ""
        self._styled = None
        self._reflow()
        if was:
            self.set_active(was)

    def _reflow(self) -> None:
        """按当前宽度把按钮排进若干行；行数变化时同步控件高度。"""
        while self._lay.count():
            self._lay.takeAt(0)
        parent = self.parentWidget()
        avail = self.width() or (parent.width() if parent is not None else 240)
        avail = max(60, avail)
        x = row = 0
        rows = 1
        for i, b in enumerate(self._btns):
            w = max(34, b.sizeHint().width())
            if x and x + w > avail and rows < _MAX_ROWS:
                row += 1
                x = 0
                rows += 1
            self._lay.addWidget(b, row, i, Qt.AlignLeft)
            x += w + 3
        if rows != self._rows:
            self._rows = rows
            self._apply_height()

    def _apply_height(self) -> None:
        self.setFixedHeight(self._rows * _ROW_H + 1)

    def resizeEvent(self, ev) -> None:      # noqa: N802 (Qt 命名)
        super().resizeEvent(ev)
        self._reflow()

    def set_active(self, uid: str) -> None:
        """点亮当前所在组：加粗 + 主题色 + 浅色底，其余回到次要文字色。"""
        if uid == self._styled:
            self._active = uid
            return
        self._active = uid
        self._styled = uid
        for u, b in zip(self._uids, self._btns):
            if u == uid:
                b.setStyleSheet(
                    f"QToolButton{{color:{_FG};font-weight:600;font-size:11px;"
                    f"background:{_PILL};border:1px solid {_PILL_BORDER};"
                    "border-radius:8px;padding:0 6px;}}")
            else:
                b.setStyleSheet(
                    f"QToolButton{{color:{_FG_MUTED};font-size:11px;"
                    "background:transparent;border:1px solid transparent;"
                    "border-radius:8px;padding:0 6px;}}"
                    f"QToolButton:hover{{color:{_FG};background:{_PILL};}}")
        self._reflow()

    def refresh_theme(self) -> None:
        """切主题后按新 token 重刷一遍按钮（内联样式不走窗口样式表）。"""
        self._styled = None
        self.set_active(self._active)

    def clear(self) -> None:
        self.set_groups([])
