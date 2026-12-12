# -*- coding: utf-8 -*-
"""工作区的「组名行吸顶」：拿树自己的表头当那一条不动的行。

树的缩进是 0（扁平列表），数据一多滚两下，视口里只剩一串曲线名，分不清
它们属于哪份文件。这里既不另加一排常驻按钮，也不在树上面盖一层浮条——
盖住会压掉下面半行，留位又得改视口几何（QTreeView 每次 layout 都会把
viewportMargins 打回原样）。直接用 QTreeWidget 的表头，它天生就在顶部、
不参与滚动：

  · 视口顶边还露着组名行时，表头写"共有几组"（不重复下面那一行）；
  · 滚进某组的曲线里之后，表头换成那一组的组名（箭头 + 名字 + 曲线数）；
  · 点表头直接跳回该组（展开 + 滚到视野顶部）。
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

import cvi18n as i18n
import cvtheme

_TOK = cvtheme.current_tokens()
_BG = _TOK["PANEL_BG"]
_FG = _TOK["FG"]
_BORDER = _TOK["BORDER"]

cvtheme.watch_tokens(globals(), ("PANEL_BG", "FG", "BORDER"))


class StickyGroupHeader:
    """把"视口顶边所属组的组名"写进树的表头（表头不随列表滚动）。"""

    def __init__(self, tree: QTreeWidget, on_click=None) -> None:
        self._tree = tree
        self._on_click = on_click
        self._uid = ""
        self._last: tuple | None = None
        self._pending = False
        self._dead = False          # 树已销毁（关窗后挂着的单次定时器要认得）
        if tree.headerItem() is None:
            tree.setHeaderItem(QTreeWidgetItem([""]))
        hdr = tree.header()
        hdr.setSectionsClickable(True)
        hdr.setSectionsMovable(False)
        hdr.setHighlightSections(False)
        hdr.setSortIndicatorShown(False)
        hdr.sectionClicked.connect(self._on_section)
        # 滚动条先发 valueChanged、树后调偏移量，当场算几何会拿到上一帧的位置；
        # 推到下一轮事件循环再算（合并成一次，连滚也只算一遍）。
        tree.verticalScrollBar().valueChanged.connect(self._queue)
        tree.verticalScrollBar().rangeChanged.connect(self._queue)
        tree.destroyed.connect(self._on_tree_gone)
        self.refresh_theme()
        self.sync()

    # -- 外观 ---------------------------------------------------------
    def refresh_theme(self) -> None:
        """表头按树的面板色重刷（全局表头样式是灰底灰字，这里要像组名行）。"""
        if self._dead:
            return
        self._tree.header().setStyleSheet(
            "QHeaderView::section {"
            f" background: {_BG}; color: {_FG}; border: none;"
            f" border-bottom: 1px solid {_BORDER};"
            " padding: 1px 4px; font-weight: 600; }"
        )

    # -- 同步 ---------------------------------------------------------
    def _on_tree_gone(self, *_a) -> None:
        self._dead = True

    def _queue(self, *_a) -> None:
        if self._pending or self._dead:
            return
        self._pending = True
        QTimer.singleShot(0, self._run)

    def _run(self) -> None:
        self._pending = False
        if self._dead:
            return
        try:
            self.sync()
        except RuntimeError:        # 窗口正在销毁：C++ 侧对象已经没了
            self._dead = True

    def current_uid(self) -> str:
        """现在吸顶的是哪个组（表头写"工作区"时为空串）。"""
        return self._uid

    def sync(self, *_a) -> None:
        """看视口最上面那一行：是曲线就把它那一组写进表头，是组名行就不写。

        判据只认"顶边那一行属于谁"，不去数字段有几个组滚出去了——按组行
        位置推，恰好贴顶时会把**上一组**算成当前组（它的行刚刚滚出去一格），
        表头就落在错的组上。
        """
        tree = self._tree
        if self._dead:
            return
        pinned = None
        if tree.topLevelItemCount() and tree.viewport().height() > 4:
            top = tree.itemAt(2, 2)          # 视口左上角那一行
            if top is not None:
                grp = top.parent() or top
                if grp is not top:
                    pinned = grp             # 顶边是曲线行 → 钉它所属的组
                elif tree.visualItemRect(grp).top() < 0:
                    pinned = grp             # 组名行自己被切掉一截 → 盖住它
        data = pinned.data(0, Qt.UserRole) if pinned is not None else None
        if data and data[0] == "group":
            self._set(data[1], pinned.text(0), pinned.toolTip(0))
        else:
            # 顶上正露着组名行：别再写一遍组名（同一句会连着出现两次），
            # 改成"共几组"——既占住这一行，也不和面板标题、下面的组名行重复
            n = sum(1 for i in range(tree.topLevelItemCount())
                    if not tree.topLevelItem(i).isHidden())
            self._set("", i18n.tr("tree.group_summary", n=n),
                      i18n.tr("tree.group_summary.tip"))

    def _set(self, uid: str, text: str, tip: str) -> None:
        sig = (uid, text, tip)
        if sig == self._last:
            return
        self._last = sig
        self._uid = uid
        item = self._tree.headerItem()
        if item is not None:
            item.setText(0, text)
            item.setToolTip(0, tip)
        self._tree.header().setCursor(
            Qt.PointingHandCursor if uid else Qt.ArrowCursor)

    def _on_section(self, _idx: int) -> None:
        if self._uid and self._on_click is not None:
            self._on_click(self._uid)
