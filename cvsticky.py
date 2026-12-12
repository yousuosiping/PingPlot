# -*- coding: utf-8 -*-
"""工作区顶部那一条「组名行栈」：滚出视口的组名按顺序摞在列表上面。

树只有一行表头，滚进第三份文件里就只剩它自己的名字，想点第一份得先滚回
去。这里在树的上方放一条**自己画的行栈**（不是盖在列表上的浮层，也不是另
加一排常驻按钮）：

  · 已经滚出视口上边的组，按原顺序一行一个摞起来，最后一行就是正在看
    的那一组（左侧一道强调色，字色更亮）；
  · 一行都没滚出去 → 只写「N 个数据组」，不重复下面那行组名；
  · 组太多时只留最后几行，最上面折成「↑ 前面还有 N 组」，点开是个菜单，
    可以挑任意一组跳过去；
  · 点任意一行 = 展开该组 + 滚到视野顶部（走 cvtree._jump_to_group）。

行高取列表里组名行的实际高度，字重也是粗体，所以它看起来就是列表接着往
上长出来的几行，而不是另一块界面。
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QApplication, QMenu, QSizePolicy, QWidget

import cvi18n as i18n
import cvtheme

# 主题色（切主题时 cvtheme 会把这些全局名重写一遍，见 watch_tokens）
_TOK = cvtheme.current_tokens()
PANEL_BG = _TOK["PANEL_BG"]
FG = _TOK["FG"]
FG_MUTED = _TOK["FG_MUTED"]
BORDER = _TOK["BORDER"]
ACCENT = _TOK["ACCENT"]
HOVER_BG = _TOK["HOVER_BG"]

cvtheme.watch_tokens(globals(), ("PANEL_BG", "FG", "FG_MUTED",
                                 "BORDER", "ACCENT", "HOVER_BG"))


class StickyGroupHeader(QWidget):
    """把"滚出视口的那些组"摞成几行钉在列表顶上（每行可点，跳回该组）。"""

    _MAX_ROWS = 5          # 最多摞 5 行：再多就把前面的折成「还有 N 组」
    _PAD_L = 4             # 与列表里组名行的左边距对齐（实测列表字从 x=4 起）
    _PAD_R = 6

    def __init__(self, tree, on_click=None, parent=None) -> None:
        super().__init__(parent)
        self._tree = tree
        self._on_click = on_click
        self._rows: list[tuple[str, str, str]] = []   # (uid, 文本, 提示)；uid 空 = 不可点
        self._more: list[tuple[str, str]] = []        # 折进「还有 N 组」里的那些组
        self._uid = ""
        self._hover = -1
        self._press = -1
        self._pending = False
        self._dead = False          # 树已销毁（关窗后挂着的单次定时器要认得）

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setCursor(Qt.ArrowCursor)

        # 滚动条先发 valueChanged、树后调偏移量，当场算几何会拿到上一帧的位置；
        # 推到下一轮事件循环再算（合并成一次，连滚也只算一遍）。
        tree.verticalScrollBar().valueChanged.connect(self._queue)
        tree.verticalScrollBar().rangeChanged.connect(self._queue)
        tree.destroyed.connect(self._on_tree_gone)
        self.sync()

    # -- 外观 ---------------------------------------------------------
    def refresh_theme(self) -> None:
        """换主题后按新 token 重绘（颜色是模块全局名，已被 cvtheme 重写）。"""
        if not self._dead:
            self.update()

    def _font(self) -> QFont:
        base = self._tree.font() if self._tree is not None else self.font()
        f = QFont(base)
        f.setBold(True)             # 和列表里的组名行一样粗
        return f

    def _row_h(self) -> int:
        """行高取列表里组名行的实际高度：粘上去的几行要跟下面严丝合缝。"""
        h = 0
        tre = self._tree
        if tre is not None:
            try:
                for i in range(tre.topLevelItemCount()):
                    it = tre.topLevelItem(i)
                    if it.isHidden():        # 过滤掉的行没有几何，换下一个
                        continue
                    h = int(tre.visualItemRect(it).height())
                    break
            except RuntimeError:
                self._dead = True
                return 18
        if h <= 0:
            h = QFontMetrics(self._font()).height() + 4
        return max(14, h)

    def sizeHint(self) -> QSize:                      # noqa: N802 (Qt 命名)
        return QSize(140, max(1, len(self._rows)) * self._row_h())

    def minimumSizeHint(self) -> QSize:               # noqa: N802 (Qt 命名)
        return QSize(1, self._row_h())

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
        """现在栈底（也就是正在看）的是哪个组（只写着"共几组"时为空串）。"""
        return self._uid

    def rows(self) -> list[tuple[str, str]]:
        """当前摞着哪几行（uid, 文本），自测和调试用。"""
        return [(u, t) for (u, t, _tip) in self._rows]

    def more_uids(self) -> list[str]:
        """被折进「还有 N 组」里的那些组（顺序同列表）。"""
        return [u for (u, _t) in self._more]

    def sync(self, *_a) -> None:
        """重算行栈：看哪些组名行已经滚到视口上边去了。

        判据只认"这一组的行顶边是否为负"，不数滚过了多少像素——组行恰好
        贴顶时它的 top 就是 0，仍旧算"看得见"，不该再钉一份。
        """
        if self._dead:
            return
        rows, more = self._compute()
        self._rows, self._more = rows, more
        self._uid = rows[-1][0] if rows else ""
        h = max(1, len(rows)) * self._row_h()
        if h != self.height():
            self.setFixedHeight(h)      # 占位（不是盖在列表上），列表整体下移
        self.update()

    def _compute(self):
        tre = self._tree
        n_vis = 0
        above: list[tuple[str, str, str]] = []
        for i in range(tre.topLevelItemCount()):
            it = tre.topLevelItem(i)
            if it.isHidden():
                continue
            n_vis += 1
            r = tre.visualItemRect(it)
            if r.height() <= 0 or r.top() >= 0:
                continue                # 组名行还露在视口里，不用钉
            data = it.data(0, Qt.UserRole) or ("", "")
            above.append((str(data[1]), it.text(0), it.toolTip(0) or ""))
        if not above:
            return ([("", i18n.tr("tree.group_summary", n=n_vis),
                      i18n.tr("tree.group_summary.tip"))], [])
        more: list[tuple[str, str]] = []
        if len(above) > self._MAX_ROWS:
            cut = above[:-(self._MAX_ROWS - 1)]
            more = [(u, t) for (u, t, _tip) in cut]
            above = ([("", i18n.tr("tree.sticky_more", n=len(more)),
                       i18n.tr("tree.sticky_more.tip"))]
                     + above[-(self._MAX_ROWS - 1):])
        return above, more

    # -- 画 -----------------------------------------------------------
    def _row_rect(self, i: int) -> QRect:
        n = max(1, len(self._rows))
        h = self.height()
        y0 = int(round(i * h / n))
        y1 = int(round((i + 1) * h / n))
        return QRect(0, y0, self.width(), max(1, y1 - y0))

    def _row_at(self, y: float) -> int:
        n = len(self._rows)
        if n <= 0 or self.height() <= 0:
            return -1
        return min(max(int(y * n / self.height()), 0), n - 1)

    def paintEvent(self, _ev) -> None:                # noqa: N802 (Qt 命名)
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PANEL_BG))
        n = len(self._rows)
        if not n:
            return
        p.setFont(self._font())
        fm = QFontMetrics(p.font())
        for i, (uid, text, _tip) in enumerate(self._rows):
            r = self._row_rect(i)
            cur = bool(uid) and i == n - 1
            if uid and i == self._hover:
                p.fillRect(r, QColor(HOVER_BG))
            if cur:
                # 正在看的那一组：左边一道强调色，字色用正文色，其余行压暗
                p.fillRect(QRect(r.left(), r.top() + 1, 2, r.height() - 1),
                           QColor(ACCENT))
            p.setPen(QColor(FG if cur else FG_MUTED))
            pad = self._PAD_L
            avail = max(10, r.width() - pad - self._PAD_R)
            p.drawText(r.adjusted(pad, 0, -self._PAD_R, 0),
                       Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(text, Qt.ElideRight, avail))
            if i:
                # 行间一道很淡的发丝线：让人看出是好几行、每行都能点
                line = QColor(BORDER)
                line.setAlpha(120)
                p.setPen(line)
                p.drawLine(r.left() + self._PAD_L, r.top(),
                           r.right() - self._PAD_R, r.top())

    # -- 交互 ---------------------------------------------------------
    def _clickable(self, i: int) -> bool:
        if not (0 <= i < len(self._rows)):
            return False
        return bool(self._rows[i][0]) or (i == 0 and bool(self._more))

    def mouseMoveEvent(self, ev) -> None:             # noqa: N802 (Qt 命名)
        i = self._row_at(ev.position().y())
        if i != self._hover:
            self._hover = i
            self.setCursor(Qt.PointingHandCursor if self._clickable(i)
                           else Qt.ArrowCursor)
            # 行上只写组名 + 列数，完整路径放悬停提示里（和列表里的组名行一致）
            self.setToolTip(self._rows[i][2] if i >= 0 else "")
            self.update()

    def leaveEvent(self, _ev) -> None:                # noqa: N802 (Qt 命名)
        if self._hover >= 0:
            self._hover = -1
            self.setCursor(Qt.ArrowCursor)
            self.update()

    def mousePressEvent(self, ev) -> None:            # noqa: N802 (Qt 命名)
        self._press = self._row_at(ev.position().y())
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:          # noqa: N802 (Qt 命名)
        i = self._row_at(ev.position().y())
        pressed, self._press = self._press, -1
        if i < 0 or i != pressed:
            return
        uid = self._rows[i][0] if i < len(self._rows) else ""
        if uid:
            if self._on_click is not None:
                self._on_click(uid)
        elif i == 0 and self._more:
            self._open_more()

    def _open_more(self) -> None:
        """「还有 N 组」点开：把折起来的那几组列成菜单，挑一个跳过去。"""
        m = QMenu(self)
        for uid, text in self._more:
            act = m.addAction(text)
            act.setData(uid)
        chosen = m.exec(self.mapToGlobal(QPoint(0, 0)))
        if chosen is not None and self._on_click is not None:
            uid = chosen.data()
            if uid:
                self._on_click(uid)

    def wheelEvent(self, ev) -> None:                 # noqa: N802 (Qt 命名)
        """鼠标停在粘住的这几行上也能滚列表（否则这里像块死区）。"""
        tre = self._tree
        if tre is None or self._dead:
            return
        ev.accept()
        try:
            QApplication.sendEvent(tre.viewport(), ev)
        except RuntimeError:
            self._dead = True
