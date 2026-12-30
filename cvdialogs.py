"""PingPlot 的全部对话框与小部件（Qt 依赖，不依赖主窗口）。

阶段 D 拆分第五刀：curveview.py 里 20 多个 QDialog 以及它们专用的小部件
（列选择列表、列选择按钮、筛选规则、频谱选项…）搬到这里。对话框只与
"传进来的数据"和"回调"打交道，不需要知道 MainWindow 的存在，所以这一层
可以整块搬走；curveview.py 以原名 import 回来，cv.CurveConfigDialog 等
既有引用（含自测）保持有效。

主题色在本模块留一份全局名，切主题时由 cvtheme 的刷新回调同步。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFontDatabase, QIcon, QPainter, QPen,
                           QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                               QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QRadioButton, QSpinBox,
                               QStackedWidget, QTabWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget, QWidgetAction)

import cvi18n as i18n
import cvtheme
import cvstrings
import cvexpr
from cvexpr import _eval_derived, col_token, expr_refs
from cvdata import COLUMN_PICK_THRESHOLD, _parse_time
from cvformat import _fmt_value
from cvmodel import (MARK_UNSET, MARKER_STYLES, X_AUTO,
                     X_INDEX, Curve3DRow, Group, PlotStyle, Series,
                     _MARK_CYCLE, _color_for, _mark_parts, _next_free_mark,
                     assign_3d_colors, group_x_choices)
from cvui import (GRID_CHOICES, LINE_STYLES, TICK_CHOICES, _LS2QT,
                  _ok_cancel, _preset_colors)

if TYPE_CHECKING:      # 仅为类型注解；运行时按鸭子类型用，不真的导入主窗口
    from curveview import SubPlot

# ---------------------------------------------------------------- 主题色（会刷新）
_TOK = cvtheme.current_tokens()
FG = _TOK["FG"]
FG_MUTED = _TOK["FG_MUTED"]
PLOT_BG = _TOK["PLOT_BG"]
ACCENT = _TOK["ACCENT"]
BORDER = _TOK["BORDER"]
PANEL_BG = _TOK["PANEL_BG"]
_TOKEN_KEYS = ("FG", "FG_MUTED", "PLOT_BG", "ACCENT", "BORDER", "PANEL_BG")


cvtheme.watch_tokens(globals(), _TOKEN_KEYS)


# ------------------------------------------------ 可搜索下拉（长变量列表共用）

class _SearchCombo(QComboBox):
    """可打字搜索、点框体任意位置都能弹出列表的下拉框。

    绘图样式里的字体，以及所有"从一长串变量里选一个"的地方（数据组、列名、
    横轴/三轴列、筛选的数据源）都用它或它的子类 _PickCombo。这些位置原来为了
    "能搜索"改成 editable，结果踩了两个坑，用户看到的现象就是"下拉菜单出不来了"：

    1. **可编辑的 combo 点正文不再弹列表**——只读时点框体任何地方都会弹，改
       成 editable 后 Qt 把点正文当成"定位光标"，只有右端 18px 的箭头才弹。
       用户按老习惯点框体，什么都没发生。
    2. 再挂 QCompleter(PopupCompletion) 之后，补全器 popup 和 combo 自己的
       列表抢鼠标，点箭头也常常一闪就关；而且那个 popup 是没吃主题样式的裸
       QListView，出来了也不像下拉。

    所以这里显式摘掉补全器（可编辑的 QComboBox 会自带一个，见 __init__），
    搜索全部自己做：
    * 左键点框体任意位置 → 打开列表（和只读 combo 的手感一致），焦点仍留在
      输入框，点完立刻能打字；
    * 打字按子串过滤列表行（隐藏不匹配项），有匹配就顺手弹出；
    * 箭头/代码调 showPopup 一律先恢复全部行，弹的永远是完整列表；
    * currentData() 为 None（用户直接敲了新字体名）由调用处回退 currentText
      或原值，这部分行为不变。

    3. **列表弹出后会把键盘抢走**——Windows 上popup 容器 grab 键盘，敲的字
       落到列表视图里，QListView 按首字母跳高亮，输入框一个字也收不到；用户
       看到的也是"直接按首字母搜索"。所以弹出后给容器和视图都装上过滤器，
       编辑类按键一律转回输入框（方向键/回车/Esc 仍留给列表自己）。

    弹列表的时机定在**松手**而不是按下：在 Windows 上按下时 showPopup 会立刻
    建立鼠标 grab，紧接着那次松手被下拉窗口收走，位置又落在列表之外，于是它
    自己调 hidePopup——用户看到的就是"列表闪一下就没了"。松手之后再弹就没有
    后续鼠标事件了。按下只记位置，顺带让输入框正常定位光标/拖选；位移小于
    6px 才算点击，拖选文字不会误弹。
    """

    # 按下到松开允许的位移（px）：超过就算拖选，不弹列表
    _CLICK_SLOP = 6
    # 这些键永远属于输入框，不能让列表拿去做首字母跳转
    _EDIT_KEYS = frozenset((Qt.Key_Backspace, Qt.Key_Delete, Qt.Key_Left,
                            Qt.Key_Right, Qt.Key_Home, Qt.Key_End))
    _EDIT_MOD_KEYS = frozenset((Qt.Key_A, Qt.Key_C, Qt.Key_V,
                                Qt.Key_X, Qt.Key_Z, Qt.Key_Y))

    @classmethod
    def _is_edit_key(cls, ev) -> bool:
        key = ev.key()
        if key in cls._EDIT_KEYS:
            return True
        mods = ev.modifiers()
        if mods & Qt.AltModifier:             # Alt 组合留给系统/菜单
            return False
        if mods & (Qt.ControlModifier | Qt.MetaModifier):
            return key in cls._EDIT_MOD_KEYS   # Ctrl+A/V/C/X/撤销重做
        text = ev.text()
        # Tab/Enter/Esc/上下键的 text 都不可打印，自然留给列表处理
        return bool(text) and all(ch.isprintable() for ch in text)

    def _feed_edit(self, ev) -> bool:
        """把按键原样交给输入框，让它自己走 textEdited → 列表过滤。"""
        le = self.lineEdit()
        if le is None:
            return False
        if not le.hasFocus():
            le.setFocus(Qt.OtherFocusReason)
        QApplication.sendEvent(le, ev)
        return True

    def _hook_popup(self) -> None:
        """列表展开后给弹窗容器装过滤器，抢走的按键要能送回输入框。"""
        view = self.view()
        win = view.window()
        if win is not view and win is not self and win is not self.window():
            win.installEventFilter(self)
        view.installEventFilter(self)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._press_global = None             # 左键按下时的全局坐标
        self.setEditable(True)
        # 可编辑的 QComboBox 会自建一个 QCompleter（不是我们设的）。列表展开时
        # 它按前缀补全，并把补全结果整条写回输入框：敲 "d" 的瞬间文本变成
        # "delta_a"，接着敲 "e" 又从 "delta_a" 后面接、再被替换——用户看到的就是
        # "下拉直接按首字母搜索，完整文字打不进去"。摘掉它，搜索只归 _filter_rows
        # 管：只隐藏不匹配的列表行，绝不动输入框里的字。
        self.setCompleter(None)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(16)
        self.lineEdit().textEdited.connect(self._filter_rows)
        # 输入框盖住了框体绝大部分（QSS padding 之外只剩几像素边沿），
        # 点它的事件到不了 mousePressEvent，必须单独盯一下。
        self.lineEdit().installEventFilter(self)

    def _show_all_rows(self) -> None:
        view = self.view()
        for i in range(self.count()):
            if view.isRowHidden(i):
                view.setRowHidden(i, False)

    def _filter_rows(self, text: str) -> int:
        """打字过滤：子串匹配（大小写不敏感），只在用户输入时生效。

        返回还留在列表里的行数，让子类决定要不要把高亮拉回第一行。
        """
        self._show_all_rows()
        needle = (text or "").strip().lower()
        if not needle:
            return self.count()
        view = self.view()
        hits = 0
        for i in range(self.count()):
            miss = needle not in self.itemText(i).lower()
            view.setRowHidden(i, miss)
            if not miss:
                hits += 1
        if hits and not view.isVisible():
            # 这里要弹的是**筛过**的列表，所以绕开 showPopup() 里的
            # “恢复全部行”，直接走基类实现；否则刚过滤完就被自己还原了。
            super().showPopup()
            self._hook_popup()
        elif not hits and view.isVisible():
            self.hidePopup()          # 一个都不匹配就别留一个空列表杵着
        return hits

    def showPopup(self) -> None:              # noqa: N802
        self._show_all_rows()                 # 点开永远给完整列表
        super().showPopup()
        self._hook_popup()

    def _open_list(self) -> None:
        """弹列表并把焦点/全选交给输入框：点完直接打字就是"搜"。"""
        self.showPopup()
        le = self.lineEdit()
        if le is not None:
            le.setFocus(Qt.MouseFocusReason)
            le.selectAll()                    # 旧字体名不必先删

    def _is_click(self, ev) -> bool:
        """按下→松开的位移是否还在"单击"范围内。"""
        if self._press_global is None:
            return True
        delta = ev.globalPosition().toPoint() - self._press_global
        return delta.manhattanLength() <= self._CLICK_SLOP

    def mousePressEvent(self, ev) -> None:    # noqa: N802
        if ev.button() != Qt.LeftButton:
            super().mousePressEvent(ev)
            return
        # 只记位置：这里 showPopup 会被随后的松手关掉（见类注释）
        self._press_global = ev.globalPosition().toPoint()
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.LeftButton and self._press_global is not None:
            if self._is_click(ev):
                self._press_global = None
                self._open_list()
                ev.accept()
                return
            self._press_global = None
        super().mouseReleaseEvent(ev)

    def eventFilter(self, obj, ev) -> bool:   # noqa: N802
        """输入框上的左键 = 松手后打开列表。

        可编辑 combo 的 QLineEdit 子控件实测占满中间区域（220×24 的框，输入框
        是 8,4,186,16），点在它上面的事件根本到不了 self.mousePressEvent——只有
        顶部/底部几像素边沿和右端箭头落得进来。用户看到的就是"只有点靠上边沿
        才弹"。这里在输入框上补一次，同样等松手再弹。
        """
        # 列表展开时键盘可能落在弹窗容器或视图上（Windows 上它们 grab 键盘）。
        # 编辑类按键拦下来送回输入框；方向键/回车/Esc/Tab 放行，列表照常导航。
        if (ev.type() == QEvent.KeyPress and self.view().isVisible()
                and self._is_edit_key(ev)
                and (obj is self.view() or obj is self.view().window())
                and obj is not self.window()):
            return self._feed_edit(ev)
        if obj is self.lineEdit():
            et = ev.type()
            if (et in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease)
                    and ev.button() == Qt.LeftButton):
                if et == QEvent.MouseButtonPress:
                    self._press_global = ev.globalPosition().toPoint()
                    # 不消费：输入框要正常定位光标、允许拖选文字
                    return False
                if self._press_global is not None and self._is_click(ev):
                    self._press_global = None
                    if not self.view().isVisible():
                        self._open_list()
                        return True
                    return False
                self._press_global = None
                return False
        return super().eventFilter(obj, ev)


class _PickCombo(_SearchCombo):
    """只能从列表里挑的"可搜索下拉"：数据组、列名、横轴/三轴列都用它。

    和 _SearchCombo 只差取值语义：那边允许敲一个列表里没有的值（字体名可以
    是系统里任意字符串），这边不行——数据组和列名必须是确实存在的一项，敲错
    一个字母也不能当新值带下去。于是：

    * 打字只用来过滤列表；回车落到第一条匹配项（列表开着时优先用高亮行），
      一条都不匹配就还原成原值；
    * 列表收起或焦点离开时，输入框还原成当前项的文字，格子里不留半截搜索词；
    * 弹出列表至少 320px 宽：表格列只有 150 来像素，长列名在下拉里再被截掉，
      搜索就白做了。

    取值一律走 currentData()（跟的是 currentIndex），所以打字过程中的
    currentText() 不影响调用方读到的值。
    """

    _POPUP_MIN_WIDTH = 320

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._filtering = False
        self._exact_needle = ""
        self._exact_timer = QTimer(self)
        self._exact_timer.setSingleShot(True)
        self._exact_timer.setInterval(0)
        self._exact_timer.timeout.connect(self._commit_exact_pending)
        self.view().setMinimumWidth(self._POPUP_MIN_WIDTH)
        self.setMaxVisibleItems(12)        # 再多就靠打字，滚动条留着
        self.lineEdit().returnPressed.connect(self._commit_first_match)

    def _filter_rows(self, text: str) -> None:
        # 基类在"一条都不匹配"时会自己收起列表；那一下不能算"用户选完了"，
        # 否则刚敲到一半的搜索词会被还原，接着打字就从旧名字后面接上了。
        self._filtering = True
        try:
            hits = super()._filter_rows(text)
            # 输入/粘贴的文字恰好等于某个选项（忽略大小写）时选中它：粘贴列名
            # 后不必再按回车，焦点离开或点"确定"也不会退回旧列。**不能在这里
            # 同步 setCurrentIndex**——currentIndexChanged 的槽常会重建下拉
            # （如更改曲线表格），会把刚过滤好的列表和取值冲回旧项；延到本轮
            # 事件处理完再落定（见 _commit_exact_pending）。
            needle = (text or "").strip().lower()
            if needle:
                for i in range(self.count()):
                    if self.itemText(i).strip().lower() == needle:
                        if i != self.currentIndex():
                            self._exact_needle = needle
                            self._exact_timer.start()
                        break
            # 高亮跟着过滤走：过滤后列表第一行就是"首选"，回车即取它。
            # 只动列表自己的 currentIndex，combo 的取值仍等回车才改（实测不联动）。
            if hits:
                for i in range(self.count()):
                    if not self.view().isRowHidden(i):
                        self.view().setCurrentIndex(self.model().index(i, 0))
                        break
        finally:
            self._filtering = False

    def _commit_exact_pending(self) -> None:
        """延迟落定精确匹配：输入/粘贴的文字正好是某个选项时选中它。"""
        needle = self._exact_needle
        self._exact_needle = ""
        if not needle:
            return
        for i in range(self.count()):
            if self.itemText(i).strip().lower() == needle:
                if i != self.currentIndex():
                    self.setCurrentIndex(i)
                break

    def _commit_first_match(self) -> None:
        """回车：落到第一条匹配项。

        打字只过滤列表、不动 currentIndex，所以"首选"得自己算：列表开着就取
        高亮行（上下键浏览过就跟着走），列表已被收起就按同一套子串规则重新
        找第一条。一条都不匹配则还原成原值——这里不能"不动"，否则半截搜索词
        会跟着对话框一起交出去（调用方读的虽是 currentData，但人眼看着是错的）。
        """
        self._exact_needle = ""
        self._exact_timer.stop()
        le = self.lineEdit()
        needle = (le.text() if le is not None else "").strip().lower()
        if not needle:
            self.hidePopup()              # 没搜索词：回车只是把列表收起来
            return
        view = self.view()
        if view.isVisible():
            row = view.currentIndex().row()
            if 0 <= row < self.count() and not view.isRowHidden(row):
                self.setCurrentIndex(row)
                self.hidePopup()
                return
        for i in range(self.count()):
            if needle in self.itemText(i).lower():
                self.setCurrentIndex(i)
                self.hidePopup()
                return
        self._restore_text()              # 一条都不匹配：回到原值
        self.hidePopup()

    def _restore_text(self) -> None:
        """输入框回到当前项的名字。currentIndex 为 -1 时无能为力，保持原样。"""
        i = self.currentIndex()
        if i < 0:
            return
        le = self.lineEdit()
        if le is not None and le.text() != self.itemText(i):
            le.setText(self.itemText(i))

    def hidePopup(self) -> None:              # noqa: N802
        super().hidePopup()
        if not self._filtering:
            self._restore_text()

    def focusOutEvent(self, ev) -> None:      # noqa: N802
        super().focusOutEvent(ev)
        if not self.view().isVisible():
            self._restore_text()


# ------------------------------------------------------------------ 选轴对话框


class AxisDialog(QDialog):
    """挑横轴变量：一个筛选框 + 一个固定大小的列表。"""

    def __init__(self, items: list[tuple[str, str]], current: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.axis.window", slot="window_title")
        self.resize(330, 430)
        self.setMinimumSize(280, 300)

        self.selected = current
        self._items = list(items)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.edit = QLineEdit(self)
        i18n.set_text(self.edit, "dlg.axis.filter_ph", slot="placeholder")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        self.edit.returnPressed.connect(self._accept_first)
        lay.addWidget(self.edit)

        self.listw = QListWidget(self)
        self.listw.setUniformItemSizes(True)
        self.listw.itemDoubleClicked.connect(lambda _i: self._accept())
        lay.addWidget(self.listw, 1)

        self.count_label = QLabel("", self)
        self.count_label.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(self.count_label)

        box = _ok_cancel(self)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._populate()
        self.edit.setFocus()

    def _populate(self) -> None:
        key = self.edit.text().strip().lower()
        keep = self.listw.currentItem()
        keep_val = keep.data(Qt.UserRole) if keep is not None else self.selected

        self.listw.clear()
        shown = 0
        for label, val in self._items:
            if key and key not in label.lower():
                continue
            # 当前生效的那条打勾并加粗，一眼能看出"现在是什么"
            item = QListWidgetItem(("✓ " if val == self.selected else "   ") + label)
            item.setData(Qt.UserRole, val)
            if val == self.selected:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.listw.addItem(item)
            shown += 1
            if val == keep_val:
                self.listw.setCurrentItem(item)

        # 每次筛选都重绑一遍：kw 里的 n 跟着更新，切语言时才不会拿旧计数渲染。
        i18n.set_text(self.count_label, "hint.candidates", n=shown)
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)

    def _refilter(self, _text: str) -> None:
        self._populate()

    def _accept_first(self) -> None:
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)
        self._accept()

    def _accept(self) -> None:
        item = self.listw.currentItem()
        if item is not None:
            self.selected = item.data(Qt.UserRole)
        self.accept()


class AddCurveDialog(QDialog):
    """添加曲线：一行两列——左边选数据组，右边选列名。

    要的是"选一条曲线"这件小事，不该把整个工作区的列摊成一张表让人滚。
    组多的时侯先在左列挑文件，右列就只剩这个文件的列；键盘上下键能直接选。
    """

    def __init__(self, rows: list[tuple[str, str, str]],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.addcurve.window", slot="window_title")
        self.selected = ""
        self._rows = list(rows)          # (数据组, 列名, key)
        self._tag = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.setColumnStretch(1, 1)

        # 两个都是可搜索下拉：组多的工程、列几百个的文件，靠翻列表找不到
        self.gcombo = _PickCombo(self)
        self.gcombo.setToolTip(i18n.tr("tip.addcurve.group"))
        self.gcombo.currentIndexChanged.connect(self._on_group)
        self.ncombo = _PickCombo(self)
        self.ncombo.setToolTip(i18n.tr("tip.addcurve.name"))
        # 长文件名不该把窗口撑到半屏：按"最短内容长度"定宽，长名字靠 tooltip
        for _c in (self.gcombo, self.ncombo):
            _c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            _c.setMinimumContentsLength(20)
        for r, (cap, w) in enumerate((("lbl.addcurve.group", self.gcombo),
                                      ("lbl.addcurve.name", self.ncombo))):
            lab = QLabel(self)
            i18n.set_text(lab, cap)
            lab.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
            form.addWidget(lab, r, 0)
            form.addWidget(w, r, 1)
        lay.addLayout(form)

        self.count_label = QLabel("", self)
        self.count_label.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        self.count_label.setWordWrap(True)
        lay.addWidget(self.count_label)
        lay.addStretch(1)

        box = _ok_cancel(self)
        i18n.set_text(box.button(QDialogButtonBox.Ok), "btn.add")
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._fill_groups()
        self.gcombo.setFocus()

    def _fill_groups(self) -> None:
        """左列：每个数据组一行（保持传入顺序）。有几条候选就报几列。"""
        seen: dict[str, int] = {}
        for tag, _name, _key in self._rows:
            seen[tag] = seen.get(tag, 0) + 1
        self.gcombo.blockSignals(True)
        # 组项是按序号绑 key 的，重填前先清绑定：否则旧序号会指到别人身上
        i18n.unbind(self.gcombo)
        self.gcombo.clear()
        for i, (tag, n) in enumerate(seen.items()):
            # tag 是数据组名（文件名），只有括号里的列数跟着语言变
            self.gcombo.addItem("", tag)
            i18n.set_text(self.gcombo, "dlg.addcurve.group_item",
                          slot=f"item:{i}", tag=tag, n=n)
        self.gcombo.blockSignals(False)
        if seen:
            self.gcombo.setCurrentIndex(0)
            self._fill_names(self.gcombo.currentData() or "")
        else:
            self._fill_names("")

    def _fill_names(self, tag: str) -> None:
        """右列：换组就换一组列名，默认选第一条。"""
        self._tag = str(tag or "")
        self.ncombo.clear()
        for t, name, key in self._rows:
            if t == self._tag:
                self.ncombo.addItem(name, key)
        if self.ncombo.count():
            self.ncombo.setCurrentIndex(0)
        total = sum(1 for t, _n, _k in self._rows if t == self._tag)
        # 两个分支押在同一个控件槽上：谁最后说话谁作数，切语言时按新 key 重渲染
        if self._tag:
            i18n.set_text(self.count_label, "dlg.addcurve.count_group",
                          n=total, all=len(self._rows))
        else:
            i18n.set_text(self.count_label, "hint.candidates", n=len(self._rows))
        if self._tag:
            i18n.set_text(self.gcombo, "tip.addcurve.group_dyn",
                          slot="tooltip", tag=self._tag)
        else:
            i18n.set_text(self.gcombo, "tip.addcurve.group", slot="tooltip")

    def _on_group(self, _idx: int) -> None:
        self._fill_names(self.gcombo.currentData() or "")

    def _accept(self) -> None:
        val = self.ncombo.currentData()
        if val:
            self.selected = str(val)
            self.accept()

    # 供别的代码/测试按"列名"取当前选择
    def current_key(self) -> str:
        return str(self.ncombo.currentData() or "")


# ------------------------------------------------------------------ 曲线样式 / 数据筛选


@dataclass
class FilterRule:
    """一条数据筛选规则：列名 + 比较 + 参数（介于用 v1、v2，其余只用 v1）。"""

    col: str
    op: str            # eq ne gt ge lt le between notbetween
    v1: float = 0.0
    v2: float = 0.0
    by_group: dict[str, str] = field(default_factory=dict)
    # 关掉的条件仍留在筛选表里，方便再勾回来；计算掩码时直接跳过。
    # 排在最后，老代码按位置传前四个参数的行为不受影响。
    on: bool = True

    # 值不是成品文案而是词表 key：这里只回答"哪个运算符"，显示名由 i18n 决定。
    # 逻辑与工程文件读写的都是键（self.op），所以译文怎么改都不影响筛选结果。
    OPS = {
        "eq": "op.eq", "ne": "op.ne",
        "gt": "op.gt", "ge": "op.ge",
        "lt": "op.lt", "le": "op.le",
        "between": "op.between", "notbetween": "op.notbetween",
    }

    def apply(self, a: np.ndarray) -> np.ndarray:
        """对一列数值算行掩码（NaN 行一律 False）。"""
        ok = np.isfinite(a)
        with np.errstate(invalid="ignore"):
            if self.op == "eq":
                m = a == self.v1
            elif self.op == "ne":
                m = a != self.v1
            elif self.op == "gt":
                m = a > self.v1
            elif self.op == "ge":
                m = a >= self.v1
            elif self.op == "lt":
                m = a < self.v1
            elif self.op == "le":
                m = a <= self.v1
            elif self.op == "notbetween":
                m = (a < self.v1) | (a > self.v2)
            else:                                   # between（默认）
                m = (a >= self.v1) & (a <= self.v2)
        return m & ok

    def describe(self, col: str | None = None) -> str:
        # op 不在表里（工程文件被手改过）时原样回显，不去查词典——否则 MISSING
        # 会被这种脏数据污染，真正该补的译文反而看不出来。
        name = i18n.tr(k) if (k := self.OPS.get(self.op)) else self.op
        col = self.col if col is None else col
        if self.op in ("between", "notbetween"):
            return f"{col} {name} [{_fmt_value(self.v1)}, {_fmt_value(self.v2)}]"
        return f"{col} {name} {_fmt_value(self.v1)}"


VALUE_DECIMALS = 2          # 条件阈值默认显示的小数位
VALUE_DECIMALS_MAX = 6      # 内部保留的位数：显示 2 位，但仍允许输入更精细的阈值


class ValueSpinBox(QDoubleSpinBox):
    """条件阈值输入框：默认只显示 2 位小数（3 位的 "0.000" 在窄格子里太长）。

    小数位之所以不直接设成 2：老版本默认 3 位，工程里可能存着 12.345 这类
    阈值，输入框只留 2 位的话，打开对话框点一下「应用」就把它四舍五入成
    12.35 了。这里内部留到 VALUE_DECIMALS_MAX 位，只把显示时的多余尾巴剪掉：
    32 显示 "32.00"，12.345 显示 "12.345"，既看着是 2 位，精度也不丢。
    """

    def __init__(self, value: float = 0.0, parent=None) -> None:
        super().__init__(parent)
        self.setRange(-1e12, 1e12)
        self.setDecimals(VALUE_DECIMALS_MAX)
        self.setSingleStep(0.1)
        self.setValue(float(value))

    def textFromValue(self, v: float) -> str:        # noqa: N802  Qt 虚函数命名
        v = float(v)
        if v == 0:
            v = 0.0                                  # 别显示成 "-0.00"
        text = f"{v:.{self.decimals()}f}"
        head, _, tail = text.partition(".")
        if not tail:
            return text
        # 剪掉 2 位之后的 0；不够 2 位就补 0，保证看上去始终是两位小数
        return f"{head}.{tail.rstrip('0').ljust(VALUE_DECIMALS, '0')}"


class CurveStyleDialog(QDialog):
    """单条曲线的颜色、线型与数据点形状：预设色板 + 预设线型，点一下就选。"""

    def __init__(self, name: str, color: str, lstyle: str, parent=None,
                 mark: str = "") -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.cstyle.window", slot="window_title", name=name)
        self.setMinimumWidth(360)
        self._color = color
        self._lstyle = lstyle if lstyle in _LS2QT else "solid"
        # 认不出的形状（旧工程/手改的 json）退回第一档，不让按钮全部失去选中态
        self._mark = mark if any(mark == k for _t, k in MARKER_STYLES) else _MARK_CYCLE[0]
        self._color_btns: dict[str, QPushButton] = {}
        self._style_btns: dict[str, QPushButton] = {}
        self._mark_btns: dict[str, QPushButton] = {}

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        cap1 = QLabel()
        i18n.set_text(cap1, "lbl.cstyle.color")
        cap1.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap1)

        grid = QGridLayout()
        grid.setSpacing(6)
        for i, hex_color in enumerate(_preset_colors()):
            b = QPushButton()
            b.setFixedSize(26, 26)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(hex_color)
            b.setStyleSheet(
                f"QPushButton {{ background: {hex_color}; border: 1px solid {BORDER};"
                f" border-radius: 6px; }}")
            b.clicked.connect(lambda _c=False, h=hex_color: self._set_color(h))
            grid.addWidget(b, i // 8, i % 8)
            self._color_btns[hex_color] = b
        lay.addLayout(grid)

        cap2 = QLabel()
        i18n.set_text(cap2, "lbl.cstyle.line")
        cap2.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap2)

        row = QHBoxLayout()
        row.setSpacing(6)
        for s_key, key in LINE_STYLES:
            b = QPushButton()
            b.setFixedSize(54, 28)
            b.setCursor(Qt.PointingHandCursor)
            i18n.set_text(b, s_key, slot="tooltip")
            b.setIcon(_line_icon(key))
            b.setIconSize(QSize(44, 14))
            b.clicked.connect(lambda _c=False, k=key: self._set_lstyle(k))
            row.addWidget(b)
            self._style_btns[key] = b
        row.addStretch(1)
        lay.addLayout(row)

        cap3 = QLabel()
        i18n.set_text(cap3, "lbl.cstyle.mark")
        cap3.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(cap3)

        mrow = QHBoxLayout()
        mrow.setSpacing(6)
        for s_key, key in MARKER_STYLES:
            b = QPushButton()
            b.setFixedSize(40, 28)
            b.setCursor(Qt.PointingHandCursor)
            i18n.set_text(b, s_key, slot="tooltip")
            b.setIcon(_mark_icon(key))
            b.setIconSize(QSize(28, 16))
            b.clicked.connect(lambda _c=False, k=key: self._set_mark(k))
            mrow.addWidget(b)
            self._mark_btns[key] = b
        mrow.addStretch(1)
        lay.addLayout(mrow)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._sync()

    # -- 选择 ----------------------------------------------------------
    def _set_color(self, hex_color: str) -> None:
        self._color = hex_color
        self._sync()

    def _set_lstyle(self, key: str) -> None:
        self._lstyle = key
        self._sync()

    def _set_mark(self, key: str) -> None:
        self._mark = key
        self._sync()

    def _sync(self) -> None:
        """选中的色块加一圈深色描边（其余保持细边），线型/形状按钮同理。"""
        for hex_color, b in self._color_btns.items():
            on = hex_color.lower() == self._color.lower()
            b.setStyleSheet(
                f"QPushButton {{ background: {hex_color};"
                f" border: {3 if on else 1}px solid "
                f"{ACCENT if on else BORDER}; border-radius: 6px; }}")
        for key, b in self._style_btns.items():
            on = key == self._lstyle
            b.setStyleSheet(
                f"QPushButton {{ background: {PANEL_BG}; color: {FG};"
                f" border: {3 if on else 1}px solid {ACCENT if on else BORDER};"
                f" border-radius: 6px; }}")
        for key, b in self._mark_btns.items():
            on = key == self._mark
            b.setStyleSheet(
                f"QPushButton {{ background: {PANEL_BG}; color: {FG};"
                f" border: {3 if on else 1}px solid {ACCENT if on else BORDER};"
                f" border-radius: 6px; }}")

    def result_style(self) -> tuple[str, str]:
        return self._color, self._lstyle

    def result_mark(self) -> str:
        """单独取形状：result_style 保持两元组，旧调用方不用改。"""
        return self._mark


def _mark_icon(mark: str) -> QIcon:
    """标记形状小图标：30×18 的方格，按目标形状画一个。"""
    pm = QPixmap(30, 18)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    symbol, filled = _mark_parts(mark)
    p.setPen(QPen(QColor(FG), 1.6))
    p.setBrush(QColor(FG) if filled else Qt.NoBrush)
    cx, cy, r = 15.0, 9.0, 5.0
    if symbol == "o":
        p.drawEllipse(QPointF(cx, cy), r, r)
    elif symbol == "s":
        p.drawRect(QRectF(cx - r, cy - r, 2 * r, 2 * r))
    elif symbol == "t":
        p.drawPolygon(QPolygonF([QPointF(cx, cy - r - 1.0),
                                 QPointF(cx + r + 1.0, cy + r),
                                 QPointF(cx - r - 1.0, cy + r)]))
    elif symbol == "d":
        p.drawPolygon(QPolygonF([QPointF(cx, cy - r - 1.0),
                                 QPointF(cx + r, cy),
                                 QPointF(cx, cy + r + 1.0),
                                 QPointF(cx - r, cy)]))
    elif symbol == "x":
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
        p.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
    else:                                   # "+" 以及任何没认出来的形状
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - r - 1.0, cy), QPointF(cx + r + 1.0, cy))
        p.drawLine(QPointF(cx, cy - r - 1.0), QPointF(cx, cy + r + 1.0))
    p.end()
    return QIcon(pm)


def _line_icon(key: str) -> QIcon:
    """线型小图标：一条 44×14 的线，按目标线型画。"""
    pm = QPixmap(44, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(FG), 2.0)
    pen.setStyle(_LS2QT.get(key, Qt.SolidLine))
    p.setPen(pen)
    p.drawLine(2, 7, 42, 7)
    p.end()
    return QIcon(pm)


def _dedupe_rules(rules: list[FilterRule]) -> list[FilterRule]:
    out: list[FilterRule] = []
    seen: set[tuple] = set()
    for r in rules:
        k = (r.col, r.op, round(r.v1, 12), round(r.v2, 12),
             tuple(sorted(r.by_group.items())), bool(getattr(r, "on", True)))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


class _ColumnList(QListWidget):
    """左栏：支持 Shift/Ctrl 和按住左键拖过一段连续多选。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSelectionMode(QListWidget.ExtendedSelection)
        self.setUniformItemSizes(True)
        self._anchor = -1
        self._drag = False

    def mousePressEvent(self, ev) -> None:      # noqa: N802
        idx = self.indexAt(ev.position().toPoint())
        self._anchor = idx.row() if idx.isValid() else -1
        mods = ev.modifiers()
        self._drag = (idx.isValid() and not (mods & (Qt.ShiftModifier | Qt.ControlModifier)))
        if self._drag:
            self.clearSelection()
            self.setCurrentRow(self._anchor)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:       # noqa: N802
        if not self._drag or self._anchor < 0:
            super().mouseMoveEvent(ev)
            return
        idx = self.indexAt(ev.position().toPoint())
        if idx.isValid():
            lo, hi = sorted((self._anchor, idx.row()))
            self.clearSelection()
            for r in range(lo, hi + 1):
                self.item(r).setSelected(True)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:    # noqa: N802
        self._drag = False
        super().mouseReleaseEvent(ev)


class ColumnSelectDialog(QDialog):
    """宽表载入前的列选择：左栏候选、右栏已选，支持批量移动。"""

    def __init__(self, header: list[str], path: str, parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.cols.window", slot="window_title")
        self.resize(720, 580)
        self._all = list(header)
        lay = QVBoxLayout(self)
        # 文件名和列数是数据，只有整句骨架会跟着语言变，所以做成占位符
        tip = QLabel()
        i18n.set_text(tip, "dlg.cols.tip", name=os.path.basename(path),
                      n=len(header), thr=COLUMN_PICK_THRESHOLD)
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)
        self.edit = QLineEdit()
        i18n.set_text(self.edit, "dlg.cols.filter_ph", slot="placeholder")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        lay.addWidget(self.edit)

        body = QHBoxLayout()
        left_box = QVBoxLayout()
        _lbl_avail = QLabel()
        i18n.set_text(_lbl_avail, "dlg.cols.available")
        left_box.addWidget(_lbl_avail)
        self.available = _ColumnList()
        for name in self._all:
            it = QListWidgetItem(name)
            it.setSizeHint(QSize(0, 22))
            self.available.addItem(it)
        left_box.addWidget(self.available, 1)
        body.addLayout(left_box, 1)

        mid = QVBoxLayout()
        mid.addStretch(1)
        self.btn_add = QPushButton()
        self.btn_remove = QPushButton()
        self.btn_all = QPushButton()
        self.btn_none = QPushButton()
        for btn, key in ((self.btn_add, "btn.cols.add"),
                         (self.btn_remove, "btn.cols.remove"),
                         (self.btn_all, "btn.cols.add_all"),
                         (self.btn_none, "btn.cols.remove_all")):
            i18n.set_text(btn, key)
        self.btn_add.clicked.connect(self._move_right)
        self.btn_remove.clicked.connect(self._move_left)
        self.btn_all.clicked.connect(self._move_all)
        self.btn_none.clicked.connect(self._move_none)
        for b in (self.btn_add, self.btn_remove, self.btn_all, self.btn_none):
            mid.addWidget(b)
        mid.addStretch(1)
        body.addLayout(mid)

        right_box = QVBoxLayout()
        _lbl_sel = QLabel()
        i18n.set_text(_lbl_sel, "dlg.cols.selected")
        right_box.addWidget(_lbl_sel)
        self.selected = _ColumnList()
        right_box.addWidget(self.selected, 1)
        body.addLayout(right_box, 1)
        lay.addLayout(body, 1)

        self.count_label = QLabel()
        lay.addWidget(self.count_label)
        self.available.itemDoubleClicked.connect(lambda _it: self._move_right())
        self.selected.itemDoubleClicked.connect(lambda _it: self._move_left())
        self._update_count()
        box = _ok_cancel(self, "btn.load")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _move_right(self) -> None:
        for it in list(self.available.selectedItems()):
            self.available.takeItem(self.available.row(it))
            self.selected.addItem(it)
        self._update_count()

    def _move_left(self) -> None:
        for it in list(self.selected.selectedItems()):
            self.selected.takeItem(self.selected.row(it))
            self.available.addItem(it)
        self._update_count()

    def _move_all(self) -> None:
        while self.available.count():
            self.selected.addItem(self.available.takeItem(0))
        self._update_count()

    def _move_none(self) -> None:
        while self.selected.count():
            self.available.addItem(self.selected.takeItem(0))
        self._update_count()

    def _update_count(self) -> None:
        i18n.set_text(self.count_label, "dlg.cols.count",
                      n=self.selected.count(), all=len(self._all))

    def _refilter(self, text: str) -> None:
        key = text.strip().lower()
        for i in range(self.available.count()):
            it = self.available.item(i)
            it.setHidden(bool(key) and key not in it.text().lower())

    def selected_columns(self) -> list[str]:
        return [self.selected.item(i).text() for i in range(self.selected.count())]


class BookmarkDialog(QDialog):
    """A-B 区间书签：双击/应用切换，名称可改，删除不需要的。"""

    def __init__(self, area, parent=None) -> None:
        super().__init__(parent)
        self.area = area
        i18n.set_text(self, "dlg.bm.window", slot="window_title")
        self.resize(460, 300)
        self._filling = False           # 屏蔽填表时触发的 itemChanged
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "", "", ""])
        for _i, _k in enumerate(("lbl.name", "lbl.bm.start", "lbl.bm.end",
                                 "lbl.bm.span")):
            i18n.set_text(self.table, _k, slot=f"header:{_i}")
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 只有名称列可编辑；起止/间隔是只读快照，改了没有意义
        self.table.setEditTriggers(QTableWidget.DoubleClicked
                                   | QTableWidget.EditKeyPressed)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(self._on_double)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b_apply = QPushButton()
        b_rename = QPushButton()
        b_del = QPushButton()
        b_close = QPushButton()
        for _b, _k in ((b_apply, "btn.apply"), (b_rename, "btn.rename"),
                       (b_del, "btn.delete"), (b_close, "btn.close")):
            i18n.set_text(_b, _k)
        b_apply.clicked.connect(self._apply)
        b_rename.clicked.connect(self._rename)
        b_del.clicked.connect(self._delete)
        b_close.clicked.connect(self.reject)
        row.addWidget(b_apply)
        row.addWidget(b_rename)
        row.addWidget(b_del)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        bms = self.area.ab_bookmarks
        self._filling = True
        try:
            self.table.setRowCount(len(bms))
            for i, bm in enumerate(bms):
                self.table.setItem(i, 0, QTableWidgetItem(str(bm.get("name", ""))))
                for j, v in enumerate((bm.get("a"), bm.get("b")), start=1):
                    item = QTableWidgetItem(_fmt_value(float(v), 2))
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    self.table.setItem(i, j, item)
                span = abs(float(bm.get("b", 0)) - float(bm.get("a", 0)))
                item = QTableWidgetItem(_fmt_value(span, 3))
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, 3, item)
        finally:
            self._filling = False

    def _index(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _on_double(self, index) -> None:
        # 名称列交给编辑器，其余列双击＝应用并定位
        if index.column() == 0:
            return
        self._apply()

    def _rename(self) -> None:
        i = self._index()
        if i >= 0:
            self.table.setCurrentCell(i, 0)
            self.table.editItem(self.table.item(i, 0))

    def _on_item_changed(self, item) -> None:
        """名称列编辑落定 → 写回书签并通知工程已改；空名回退旧值。"""
        if self._filling or item.column() != 0:
            return
        i = item.row()
        if not (0 <= i < len(self.area.ab_bookmarks)):
            return
        name = item.text().strip()
        if not name:
            self._filling = True
            item.setText(str(self.area.ab_bookmarks[i].get("name", "")))
            self._filling = False
            return
        if name == self.area.ab_bookmarks[i].get("name", ""):
            return
        self.area.ab_bookmarks[i]["name"] = name
        self.area.changed.emit()

    def _apply(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.goto_ab_bookmark(i)
            self.accept()

    def _delete(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.delete_ab_bookmark(i)
            self._fill()


class AddEventDialog(QDialog):
    """添加时间点：名称（可空）、时刻，或按条件取第一个满足点。

    条件与「筛选数据」同一套：列 + 运算符 + 阈值。区别只是这里不裁剪数据，
    只在命中行里取第一行的横轴值当时间点的时刻。
    """

    def __init__(self, area, x0: float, parent=None, edit: bool = False) -> None:
        super().__init__(parent)
        self.area = area
        self.x_value = float(x0)
        # 管理表里改定位条件时复用这个对话框；只有标题不同
        i18n.set_text(self, "dlg.addevent.edit.window" if edit
                      else "dlg.addevent.window", slot="window_title")
        # 按条件定位时顺带记下命中行的"时刻"：自定义横轴下同一个 x 会对应
        # 好几行，只有时刻能把读数对回用户选中的那一行。
        self.t_value: float | None = None
        self._col = ""
        self.resize(470, 260)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(6)

        self.name_edit = QLineEdit()
        i18n.set_text(self.name_edit, "dlg.addevent.name_ph", slot="placeholder")
        _lbl_name = QLabel()
        i18n.set_text(_lbl_name, "lbl.name")
        form.addRow(_lbl_name, self.name_edit)

        self.x_edit = QLineEdit(_fmt_value(self.x_value, 4))
        i18n.set_text(self.x_edit, "tip.addevent.moment", slot="tooltip")
        _lbl_moment = QLabel()
        i18n.set_text(_lbl_moment, "lbl.moment")
        form.addRow(_lbl_moment, self.x_edit)

        self.chk_cond = QCheckBox()
        i18n.set_text(self.chk_cond, "chk.addevent.by_cond")
        self.chk_cond.toggled.connect(self._sync_cond_enabled)
        form.addRow(self.chk_cond)

        row = QHBoxLayout()
        row.setSpacing(6)
        # 列名和旁边的运算符、阈值一样就地选（候选列在 __init__ 末尾才拿到，
        # 那时才 addItem，见下面的 event_source）。
        self.col_combo = _PickCombo()
        i18n.set_text(self.col_combo, "tip.addevent.col", slot="tooltip")
        self.op_combo = QComboBox()
        # OPS 里存的是 i18n 键（"op.gt"），不是给人看的文本：直接拿它当
        # addItem 的 text，下拉里就显示成 "op.eq/op.gt"，中英都不是。
        for _i, (key, s_key) in enumerate(FilterRule.OPS.items()):
            self.op_combo.addItem("", key)
            i18n.set_text(self.op_combo, s_key, slot=f"item:{_i}")
        self.op_combo.currentIndexChanged.connect(self._update_preview)
        self.v1 = ValueSpinBox()
        self.v2 = ValueSpinBox()
        for sp in (self.v1, self.v2):
            sp.setFixedWidth(86)
            sp.setKeyboardTracking(False)   # 别每敲一个字符就扫一遍数据
            sp.valueChanged.connect(self._update_preview)
        row.addWidget(self.col_combo, 1)
        row.addWidget(self.op_combo)
        row.addWidget(self.v1)
        row.addWidget(self.v2)
        _lbl_cond = QLabel()
        i18n.set_text(_lbl_cond, "lbl.condition")
        form.addRow(_lbl_cond, row)

        self.chk_readings = QCheckBox()
        i18n.set_text(self.chk_readings, "chk.addevent.readout")
        i18n.set_text(self.chk_readings, "tip.addevent.readout", slot="tooltip")
        self.chk_readings.setChecked(True)
        self.chk_simple = QCheckBox()
        i18n.set_text(self.chk_simple, "chk.addevent.simple")
        i18n.set_text(self.chk_simple, "tip.addevent.simple", slot="tooltip")
        self.chk_simple.toggled.connect(self._sync_simple)
        flags = QHBoxLayout()
        flags.addWidget(self.chk_readings)
        flags.addWidget(self.chk_simple)
        flags.addStretch(1)
        _lbl_show = QLabel()
        i18n.set_text(_lbl_show, "lbl.show")
        form.addRow(_lbl_show, flags)
        lay.addLayout(form)

        self.hint = QLabel("")
        self.hint.setObjectName("hintLabel")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint, 1)

        box = _ok_cancel(self)
        i18n.set_text(box.button(QDialogButtonBox.Ok), "btn.add")
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._cols, _g = area.event_source()
        for _c in self._cols:
            self.col_combo.addItem(_c, _c)
        if self._cols:
            self._col = self._cols[0]
            self.col_combo.setCurrentIndex(0)
            self.col_combo.currentIndexChanged.connect(self._on_col_pick)
        else:
            self.chk_cond.setEnabled(False)
        self._sync_cond_enabled(False)

    # -- 条件 ----------------------------------------------------------
    def _sync_cond_enabled(self, on: bool) -> None:
        for w in (self.col_combo, self.op_combo, self.v1, self.v2):
            w.setEnabled(bool(on))
        self._update_preview()

    def _sync_simple(self, on: bool) -> None:
        """简化形态只影响时刻块的画法；读数是否显示仍由读数开关自己决定。"""
        i18n.set_text(self.chk_readings,
                      "tip.addevent.readout_simple" if on else "tip.addevent.readout",
                      slot="tooltip")

    def _on_col_pick(self, *_a) -> None:
        """条件列换了：重新取第一满足点，下面那行预览跟着变。"""
        col = self.col_combo.currentData()
        if col:
            self._col = str(col)
        self._update_preview()

    def _eval(self) -> float | None:
        if not self._col:
            return None
        op = str(self.op_combo.currentData() or "gt")
        return self.area.first_x_where(
            self._col, op, float(self.v1.value()), float(self.v2.value()))

    def _hint(self, key: str = "", **kw) -> None:
        """状态行：给 key 就绑上（切语言跟着变），空则清空并解绑。"""
        if key:
            i18n.set_text(self.hint, key, **kw)
        else:
            i18n.unbind(self.hint)
            self.hint.setText("")

    def _update_preview(self, *_a) -> None:
        # 没有可用列时这条提示是常驻的：原先放在 __init__ 里设一次，紧接着
        # _sync_cond_enabled → _update_preview 就把 hint 清空了，用户其实看不到。
        if not self._cols:
            self._hint("hint.addevent.no_cols")
            return
        if not self.chk_cond.isChecked():
            self._hint()
            return
        if not self._col:
            self._hint("err.addevent.pick")
            return
        x = self._eval()
        if x is None:
            self._hint("err.addevent.no_match")
        else:
            self._hint("hint.addevent.first_match", x=_fmt_value(x, 4))

    def _accept(self) -> None:
        if self.chk_cond.isChecked():
            x = self._eval()
            if x is None:
                self._hint("err.addevent.no_match")
                return
            self.x_value = float(x)
            self.t_value = getattr(self.area, "_last_where_t", None)
        else:
            self.t_value = None
            try:
                x = float(self.x_edit.text().strip())
            except ValueError:
                self._hint("err.addevent.bad_time")
                return
            if not np.isfinite(x):
                self._hint("err.addevent.finite")
                return
            self.x_value = x
        self.accept()

    def event_name(self) -> str:
        return self.name_edit.text().strip()

    def readings_on(self) -> bool:
        return self.chk_readings.isChecked()

    def simple_on(self) -> bool:
        return self.chk_simple.isChecked()

    def set_condition(self, cond: dict | None) -> None:
        """把已有条件装回对话框（管理表里编辑时用）。"""
        if not cond:
            self.chk_cond.setChecked(False)
            return
        col = str(cond.get("col") or "")
        i = self.col_combo.findData(col)
        if i >= 0:
            self.col_combo.setCurrentIndex(i)
        self._col = col or self._col
        op = str(cond.get("op") or "gt")
        i = self.op_combo.findData(op)
        if i >= 0:
            self.op_combo.setCurrentIndex(i)
        self.v1.setValue(float(cond.get("v1", 0.0)))
        self.v2.setValue(float(cond.get("v2", 0.0)))
        self.chk_cond.setChecked(True)
        self._sync_cond_enabled(True)
        self._update_preview()

    def condition(self) -> dict | None:
        """当前条件（没勾「按条件定位」就是 None）。存进标记里供管理表显示。"""
        if not self.chk_cond.isChecked() or not self._col:
            return None
        return {"col": self._col,
                "op": str(self.op_combo.currentData() or "gt"),
                "v1": float(self.v1.value()), "v2": float(self.v2.value())}


class EventDialog(QDialog):
    """时间点管理：启用/停用、改名字、改定位、切换时刻、删除。"""

    def __init__(self, area, parent=None) -> None:
        super().__init__(parent)
        self.area = area
        i18n.set_text(self, "dlg.event.window", slot="window_title")
        self.resize(640, 320)
        self._filling = False
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "", "", "", ""])
        for _i, _k in enumerate(("lbl.event.on", "lbl.name",
                                 "lbl.event.moment", "lbl.event.readout",
                                 "lbl.event.simple")):
            i18n.set_text(self.table, _k, slot=f"header:{_i}")
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 名称和时刻双击才编辑；开关列只勾选，不进入文字编辑
        self.table.setEditTriggers(QTableWidget.DoubleClicked
                                   | QTableWidget.EditKeyPressed)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        # 勾选列给定宽：ResizeToContents 在空文本 + 只有勾选框时会算出很窄的
        # 格子（Qt 版本/主题不同会画出一个细长矩形），固定宽度后稳定显示。
        for _c in (0, 3, 4):
            hh.setSectionResizeMode(_c, QHeaderView.Fixed)
            hh.resizeSection(_c, 56)
        hh.setSectionResizeMode(2, QHeaderView.Interactive)
        hh.resizeSection(2, 120)
        self.table.doubleClicked.connect(self._on_double)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        b_add = QPushButton()
        b_goto = QPushButton()
        b_del = QPushButton()
        b_close = QPushButton()
        for _b, _k in ((b_add, "btn.event.add"), (b_goto, "btn.event.goto"),
                       (b_del, "btn.delete"), (b_close, "btn.close")):
            i18n.set_text(_b, _k)
        b_add.clicked.connect(self._add)
        b_goto.clicked.connect(self._goto)
        b_del.clicked.connect(self._delete)
        b_close.clicked.connect(self.reject)
        # 名字和定位条件都能在表里双击直接改，不需要单独的「重命名」按钮
        for b in (b_add, b_goto, b_del):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self._fill()

    def _moment_text(self, x: float) -> str:
        """时刻列的显示文本：时间轴按刻度格式，其它轴按数字。"""
        sp = self.area.active if self.area.active in self.area.subplots else None
        if sp is None and self.area.subplots:
            sp = self.area.subplots[0]
        try:
            return sp.canvas._ab_fmt_x(float(x))
        except (AttributeError, TypeError, ValueError):
            return _fmt_value(float(x), 2)

    @staticmethod
    def _condition_text(ev: dict) -> str:
        """定位条件列：按条件建的标记显示"列 + 逻辑 + 阈值"，手动的显示时刻。"""
        cond = ev.get("cond")
        if not isinstance(cond, dict) or not cond.get("col"):
            return ""
        return FilterRule(str(cond.get("col", "")),
                          str(cond.get("op", "gt")),
                          float(cond.get("v1", 0.0)),
                          float(cond.get("v2", 0.0))).describe()

    def _fill(self) -> None:
        self._filling = True
        try:
            self.table.setRowCount(len(self.area.event_marks))
            for i, ev in enumerate(self.area.event_marks):
                self.table.setItem(
                    i, 0, self._flag_item(bool(ev.get("on", True))))
                self.table.setItem(
                    i, 1, QTableWidgetItem(str(ev.get("name", ""))))
                # 按条件建的标记显示条件本身（列/逻辑/值），双击重开条件框；
                # 手动定位的仍直接改时刻文本。
                txt = self._condition_text(ev) or self._moment_text(ev.get("x", 0.0))
                it = QTableWidgetItem(txt)
                if self._condition_text(ev):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setToolTip(i18n.tr("tip.event.cond"))
                self.table.setItem(i, 2, it)
                self.table.setItem(
                    i, 3, self._flag_item(bool(ev.get("readings", True))))
                self.table.setItem(
                    i, 4, self._flag_item(bool(ev.get("simple", False))))
        finally:
            self._filling = False

    def _index(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _on_double(self, index) -> None:
        if index.column() == 2:
            # 条件建的标记：定位条件那格不可直接输入，双击重开条件框
            if 0 <= index.row() < len(self.area.event_marks) \
                    and self.area.event_marks[index.row()].get("cond"):
                self._edit_condition(index.row())
            return
        if index.column() == 1:
            return
        self._goto()

    def _edit_condition(self, i: int) -> None:
        ev = self.area.event_marks[i]
        dlg = AddEventDialog(self.area, float(ev.get("x", 0.0)), self, edit=True)
        dlg.name_edit.setText(str(ev.get("name", "")))
        dlg.set_condition(ev.get("cond"))
        if dlg.exec() != QDialog.Accepted:
            return
        cond = dlg.condition()
        if cond is None:
            return
        self.area.set_event_cond(i, cond, dlg.x_value,
                                 getattr(dlg, "t_value", None))
        self._fill()

    @staticmethod
    def _flag_item(on: bool) -> QTableWidgetItem:
        """只带勾选框的格子（不能输入文字）。"""
        it = QTableWidgetItem("")
        it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        return it

    @staticmethod
    def _parse_moment(text: str) -> float | None:
        """接受纯数字，也接受 2026-07-01 10:00:00 这类日期时间。"""
        s = (text or "").strip()
        if not s:
            return None
        try:
            v = float(s)
        except ValueError:
            v = None
        if v is not None:
            return v if np.isfinite(v) else None
        return _parse_time(s)

    def _on_item_changed(self, item) -> None:
        if self._filling:
            return
        i = item.row()
        if not (0 <= i < len(self.area.event_marks)):
            return
        ev = self.area.event_marks[i]
        col = item.column()
        if col == 0:
            on = item.checkState() == Qt.Checked
            if on != bool(ev.get("on", True)):
                self.area.set_event_flag(i, "on", on)
        elif col == 1:
            # 允许清空：空名只是"竖线旁不写名字"，时间点本身还在
            name = item.text().strip()
            if name != str(ev.get("name", "")):
                self.area.rename_event(i, name)
        elif col == 2:
            # 条件定位的格子只读，位置由条件框重算，不接受手输时刻
            if ev.get("cond"):
                return
            want = self._parse_moment(item.text())
            if want is None or not self.area.set_event_x(i, want):
                # 改不动（写错/没变）：把格子恢复成实际值，别留个假数字
                self._filling = True
                try:
                    item.setText(self._moment_text(ev.get("x", 0.0)))
                finally:
                    self._filling = False
        elif col == 3:
            on = item.checkState() == Qt.Checked
            if on != bool(ev.get("readings", True)):
                self.area.set_event_flag(i, "readings", on)
        elif col == 4:
            on = item.checkState() == Qt.Checked
            if on != bool(ev.get("simple", False)):
                self.area.set_event_flag(i, "simple", on)

    def _add(self) -> None:
        self.area._add_event_here()
        self._fill()

    def _goto(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.goto_event(i)

    def _delete(self) -> None:
        i = self._index()
        if i >= 0:
            self.area.delete_event(i)
            self._fill()


class FilterRuleDialog(QDialog):
    """挑一条筛选规则的列名：和「设置横轴」同一个样子。"""

    def __init__(self, columns: list[str], current: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.cols.pick_filter", slot="window_title")
        self.resize(330, 430)
        self.setMinimumSize(280, 300)
        self.selected = current
        self._items = [(n, n) for n in columns]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.edit = QLineEdit(self)
        i18n.set_text(self.edit, "dlg.axis.filter_ph", slot="placeholder")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        self.edit.returnPressed.connect(self._accept_first)
        lay.addWidget(self.edit)

        self.listw = QListWidget(self)
        self.listw.setUniformItemSizes(True)
        self.listw.itemDoubleClicked.connect(lambda _i: self._accept())
        # 列表本身就是滚动栏：对话框高度压到 430，列名再多也只在这个框里滚
        self.listw.setMinimumHeight(200)
        lay.addWidget(self.listw, 1)

        self.count_label = QLabel("", self)
        self.count_label.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(self.count_label)

        box = _ok_cancel(self)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._populate()
        self.edit.setFocus()

    def _populate(self) -> None:
        key = self.edit.text().strip().lower()
        self.listw.clear()
        shown = 0
        for label, val in self._items:
            if key and key not in label.lower():
                continue
            item = QListWidgetItem(("✓ " if val == self.selected else "   ") + label)
            item.setData(Qt.UserRole, val)
            if val == self.selected:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.listw.addItem(item)
            shown += 1
        # 每次筛选都重绑一遍：kw 里的 n 跟着更新，切语言时才不会拿旧计数渲染。
        i18n.set_text(self.count_label, "hint.candidates", n=shown)
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)

    def _refilter(self, _text: str) -> None:
        self._populate()

    def _accept_first(self) -> None:
        if self.listw.currentRow() < 0 and self.listw.count():
            self.listw.setCurrentRow(0)
        self._accept()

    def _accept(self) -> None:
        item = self.listw.currentItem()
        if item is not None:
            self.selected = item.data(Qt.UserRole)
        self.accept()


class FilterDialog(QDialog):
    """数据筛选规则编辑器（条件之间是与的关系）。"""

    def __init__(self, columns: list[str], rules: list[FilterRule], parent=None,
                 source_name: str = "",
                 sources: list[tuple[str, str, list[str]]] | None = None,
                 source_uid: str = "") -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.filter.window", slot="window_title")
        self.setMinimumSize(560, 390)
        self._columns = list(columns)
        self._source_name = source_name
        self._sources = list(sources or [])
        self._source_uid = source_uid or (self._sources[0][0] if self._sources else "")
        self._saved_rules: dict[str, list[FilterRule]] = {
            self._source_uid: list(rules)}

        lay = QVBoxLayout(self)
        if self._sources:
            row_src = QHBoxLayout()
            _lbl_src = QLabel()
            i18n.set_text(_lbl_src, "lbl.filter.source")
            row_src.addWidget(_lbl_src)
            self.source_combo = _PickCombo()
            for uid, tag, _cols in self._sources:
                self.source_combo.addItem(tag, uid)
            at = max(0, self.source_combo.findData(self._source_uid))
            self.source_combo.setCurrentIndex(at)
            self.source_combo.currentIndexChanged.connect(self._switch_source)
            row_src.addWidget(self.source_combo, 1)
            lay.addLayout(row_src)
        tip = QLabel()
        i18n.set_text(tip, "dlg.filter.tip")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["", "", "", "", ""])
        for _i, _k in enumerate(("hdr.filter.pick", "hdr.filter.col",
                                 "hdr.filter.op", "hdr.filter.v1",
                                 "hdr.filter.v2")):
            i18n.set_text(self.table, _k, slot=f"header:{_i}")
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        # 值 1 / 值 2 平分剩余宽度；原来只让最后一列 stretch，值 2 比值 1 宽出一截
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.resizeSection(0, 46)
        hh.resizeSection(1, 190)
        hh.resizeSection(2, 110)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_add = QPushButton()
        self.btn_del = QPushButton()
        i18n.set_text(self.btn_add, "btn.filter.add")
        i18n.set_text(self.btn_del, "btn.filter.del")
        self.btn_add.clicked.connect(
            lambda: self._add_rule(FilterRule(self._columns[0] if self._columns else "",
                                              "between")))
        self.btn_del.clicked.connect(self._del_selected)
        row.addWidget(self.btn_add)
        row.addWidget(self.btn_del)
        row.addStretch(1)
        lay.addLayout(row)

        box = _ok_cancel(self, "btn.apply")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        self._rebuild_rules(rules)

    def _rebuild_rules(self, rules: list[FilterRule]) -> None:
        self.table.setRowCount(0)
        for r in rules:
            self._add_rule(r)
        if self.table.rowCount() == 0 and self._columns:
            self._add_rule(FilterRule(self._columns[0], "between"))

    def _switch_source(self, _idx: int) -> None:
        """切换依据数据源：保存当前规则，换成该源的列和它自己的草稿。"""
        if self._source_uid:
            self._saved_rules[self._source_uid] = self.rules()
        uid = self.source_combo.currentData()
        self._source_uid = str(uid)
        cols = next((c for u, _t, c in self._sources if u == uid), [])
        self._columns = list(cols)
        self._source_name = next((t for u, t, _c in self._sources if u == uid), "")
        self._rebuild_rules(self._saved_rules.get(self._source_uid, []))

    def selected_uid(self) -> str:
        return self._source_uid

    def _add_rule(self, rule: FilterRule) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)

        # 第一列是"启用"：勾选 = 这条条件生效，取消勾选只是暂时停用，
        # 条件本身留在表里，再勾回来就恢复。删除按"选中行"处理，不再借用勾选框。
        pick = QTableWidgetItem()
        pick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        pick.setCheckState(Qt.Checked if bool(getattr(rule, "on", True))
                           else Qt.Unchecked)
        self.table.setItem(r, 0, pick)
        # 必须等 item 进了表格再绑：cell_tip 槽是靠 table.item(r,c) 找到它的
        i18n.set_text(self.table, "tip.filter.pick", slot=f"cell_tip:{r}:0")
        # 列名和同排的运算符、阈值一样就地选。以前是"按钮→选列窗口→再点→确定"，
        # 改一条规则的列要三次点击，而且这个对话框本身已经是模态了，再弹一层
        # 反而容易用 Esc 连人带窗一起关掉。
        col_combo = _PickCombo()
        for _name in self._columns:
            col_combo.addItem(_name, _name)
        if rule.col:
            _at = col_combo.findData(rule.col)
            if _at < 0:
                # 载入的工程里可能留着一条指向已不存在列的规则（列被改名/换源）。
                # 补一项把它原样显示出来，别悄悄改成第一列——那等于替用户改规则。
                col_combo.addItem(rule.col, rule.col)
                _at = col_combo.count() - 1
            col_combo.setCurrentIndex(_at)
        i18n.set_text(col_combo, "tip.filter.col", slot="tooltip")
        self.table.setCellWidget(r, 1, col_combo)

        op_combo = QComboBox()
        for i, (key, s_key) in enumerate(FilterRule.OPS.items()):
            op_combo.addItem("", key)
            i18n.set_text(op_combo, s_key, slot=f"item:{i}")
        ops = list(FilterRule.OPS)
        op_combo.setCurrentIndex(ops.index(rule.op) if rule.op in ops
                                 else ops.index("between"))
        self.table.setCellWidget(r, 2, op_combo)

        # 显示 2 位小数（见 ValueSpinBox）：默认值 0 也不会写成 "0.000"
        v1 = ValueSpinBox(rule.v1)
        self.table.setCellWidget(r, 3, v1)

        v2 = ValueSpinBox(rule.v2)
        self.table.setCellWidget(r, 4, v2)

        op_combo.currentIndexChanged.connect(lambda _i, c=v2: self._sync_op(row=op_combo, v2=c))
        self._sync_op(op_combo, v2)
        self.table.resizeRowToContents(r)

    def _sync_op(self, row: QComboBox, v2: QDoubleSpinBox) -> None:
        op = row.currentData()
        two = op in ("between", "notbetween")
        v2.setEnabled(two)
        # 两句话押在同一个槽上，谁最后设谁作数；切语言按当前状态重渲染
        i18n.set_text(v2, "tip.filter.v2" if two else "tip.filter.v2_off",
                      slot="tooltip")

    def _del_selected(self) -> None:
        """删掉选中的行（第一列的勾现在表示"启用"，不能拿来当删除标记）。"""
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)

    def rules(self) -> list[FilterRule]:
        out = []
        for r in range(self.table.rowCount()):
            col_w = self.table.cellWidget(r, 1)
            op_w = self.table.cellWidget(r, 2)
            v1 = self.table.cellWidget(r, 3)
            v2 = self.table.cellWidget(r, 4)
            # 取 currentData()：这是可搜索下拉，正在打字时 currentText() 是搜索词，
            # 用户敲完没回车就直接点「应用」会把它当列名写进规则。
            data = col_w.currentData() if col_w is not None else None
            col = str(data) if data else ""
            if not col and col_w is not None:
                col = col_w.currentText().strip()
            op = op_w.currentData() if op_w else "between"
            if not col:
                continue
            pick = self.table.item(r, 0)
            on = pick is None or pick.checkState() == Qt.Checked
            out.append(FilterRule(col=col, op=op,
                                  v1=float(v1.value()), v2=float(v2.value()),
                                  on=on))
        return out


class TruthDialog(QDialog):
    """每条曲线各自的参考值（均方根误差的参考）。"""

    def __init__(self, curves: list[tuple[str, str]], columns: list[str],
                 modes: dict[str, tuple[str, object]], parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.truth.window", slot="window_title")
        self.setMinimumSize(700, 420)
        self._columns = list(columns)
        self._rows: list[tuple[str, str, QComboBox, QDoubleSpinBox]] = []
        self._pick_prev = ""

        lay = QVBoxLayout(self)
        tip = QLabel()
        i18n.set_text(tip, "dlg.truth.tip")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)

        self.edit = QLineEdit()
        i18n.set_text(self.edit, "dlg.truth.filter_ph", slot="placeholder")
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self._refilter)
        lay.addWidget(self.edit)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["", "", ""])
        for _i, _k in enumerate(("hdr.truth.curve", "hdr.truth.src",
                                 "hdr.truth.const")):
            i18n.set_text(self.table, _k, slot=f"header:{_i}")
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.resizeSection(1, 240)
        hh.resizeSection(2, 120)
        lay.addWidget(self.table, 1)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

        for key, label in curves:
            self._add_row(key, label, modes.get(key, ("none", None)))

    def _add_row(self, key: str, label: str, mode: tuple[str, object]) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)

        it = QTableWidgetItem(label)
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setData(Qt.UserRole, key)
        self.table.setItem(r, 0, it)

        combo = QComboBox()
        # (词表 key, 逻辑值)：文本由 key 决定，读值一律走 currentData，
        # 所以翻译成什么语言都不影响 modes() 的返回。
        for _i, (_k, _d) in enumerate(
                (("dlg.truth.mode_none", ("none", None)),
                 ("dlg.truth.mode_const", ("const", None)),
                 ("dlg.truth.mode_pick", ("pick", None)))):
            combo.addItem("", _d)
            i18n.set_text(combo, _k, slot=f"item:{_i}")
        kind, val = mode
        idx = 0
        if kind == "col" and val:
            # 当前选中的列直接作为一个下拉项显示，免得每次都要再点开搜索框
            combo.addItem("", ("col", val))
            idx = combo.count() - 1
            i18n.set_text(combo, "dlg.truth.mode_col", slot=f"item:{idx}", val=val)
        elif kind == "const":
            idx = 1
        combo.setCurrentIndex(idx)
        self.table.setCellWidget(r, 1, combo)

        spin = QDoubleSpinBox()
        spin.setRange(-1e12, 1e12)
        spin.setDecimals(3)
        spin.setSingleStep(0.1)
        spin.setValue(float(val) if kind == "const" and val is not None else 0.0)
        spin.setEnabled(kind == "const")
        self.table.setCellWidget(r, 2, spin)
        # 连接必须放在 spin 建好之后：setCurrentIndex 会同步发一次信号，
        # 早连的话回调里 local 变量 spin 还不存在（UnboundLocalError）
        combo.currentIndexChanged.connect(
            lambda _i, c=combo, s=spin: self._on_mode_changed(c, s))

        self._rows.append((key, label.lower(), combo, spin))

    def _on_mode_changed(self, combo: QComboBox, spin: QDoubleSpinBox) -> None:
        """切到「选数据列…」：弹搜索窗口，选完折回下拉的展示项。"""
        data = combo.currentData()
        if data and data[0] == "pick":
            prev = self._pick_prev or (self._columns[0] if self._columns else "")
            dlg = FilterRuleDialog(self._columns, prev, self)
            i18n.set_text(dlg, "dlg.truth.pick_title", slot="window_title")
            combo.blockSignals(True)
            if dlg.exec() == QDialog.Accepted and dlg.selected:
                self._pick_prev = dlg.selected
                combo.setItemData(combo.currentIndex(), ("col", dlg.selected))
                i18n.set_text(combo, "dlg.truth.mode_col",
                              slot=f"item:{combo.currentIndex()}", val=dlg.selected)
            else:
                # 取消：退回上一个有效选择（不设/常量/某列），不留一个悬空的"选…"
                back = next((i for i in range(combo.count())
                             if (d := combo.itemData(i)) and d[0] in ("none", "const", "col")),
                            1)
                combo.setCurrentIndex(back)
            combo.blockSignals(False)
            self._pick_prev = ""
        data = combo.currentData()
        spin.setEnabled(bool(data) and data[0] == "const")

    def _refilter(self, text: str) -> None:
        key = text.strip().lower()
        for r, (_k, label, _c, _s) in enumerate(self._rows):
            self.table.setRowHidden(r, bool(key) and key not in label)

    def modes(self) -> dict[str, tuple[str, object]]:
        """读回设定：没设参考值的曲线不写进字典（默认就是 none）。"""
        out: dict[str, tuple[str, object]] = {}
        for key, _label, combo, spin in self._rows:
            kind, val = combo.currentData()
            if kind == "const":
                out[key] = ("const", float(spin.value()))
            elif kind == "col":
                out[key] = ("col", val)
        return out


# ------------------------------------------------------------------ 频谱辅助


# 每项是 (词表 key, 内部值)。内部值写进工程文件、参与算法分派，永不翻译；
# 显示名由 key 决定，所以这三张表本身不含任何语言相关内容。
SPECTRUM_WINDOWS = (
    ("spec.win.rect", "rect"),
    ("spec.win.hann", "hann"),
    ("spec.win.hamming", "hamming"),
    ("spec.win.blackman", "blackman"),
    ("spec.win.flattop", "flattop"),
)
SPECTRUM_DETRENDS = (("spec.detrend.linear", "linear"),
                     ("spec.detrend.mean", "mean"),
                     ("spec.detrend.none", "none"))
SPECTRUM_OUTPUTS = (
    ("spec.out.amp", "amp"),
    ("spec.out.power", "power"),
    ("spec.out.psd", "psd"),
    ("spec.out.db", "db"),
)


@dataclass
class SpectrumOptions:
    window: str = "hann"
    detrend: str = "linear"
    output: str = "amp"
    segments: int = 1
    overlap: float = 0.5

    def to_dict(self) -> dict:
        return {"window": self.window, "detrend": self.detrend,
                "output": self.output, "segments": int(self.segments),
                "overlap": float(self.overlap)}

    @classmethod
    def from_dict(cls, d: dict | None) -> "SpectrumOptions":
        d = d or {}
        o = cls()
        if d.get("window") in {k for _t, k in SPECTRUM_WINDOWS}:
            o.window = str(d["window"])
        if d.get("detrend") in {k for _t, k in SPECTRUM_DETRENDS}:
            o.detrend = str(d["detrend"])
        if d.get("output") in {k for _t, k in SPECTRUM_OUTPUTS}:
            o.output = str(d["output"])
        try:
            o.segments = max(1, min(32, int(d.get("segments", 1))))
            o.overlap = max(0.0, min(0.9, float(d.get("overlap", 0.5))))
        except (TypeError, ValueError):
            pass
        return o


class SpectrumDialog(QDialog):
    """频谱增强选项：窗、去趋势、输出类型、Welch 分段平均。"""

    def __init__(self, opt: SpectrumOptions, parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.spec.window", slot="window_title")
        self.setMinimumWidth(380)
        form = QFormLayout(self)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)

        def _combo(table, cur, label_key):
            """建一个"选项来自词表"的下拉，标签也绑 key，一并挂进表单。"""
            c = QComboBox()
            for i, (k, val) in enumerate(table):
                c.addItem("", val)
                i18n.set_text(c, k, slot=f"item:{i}")
            c.setCurrentIndex(max(0, c.findData(cur)))
            lab = QLabel()
            i18n.set_text(lab, label_key)
            form.addRow(lab, c)
            return c

        self.win = _combo(SPECTRUM_WINDOWS, opt.window, "lbl.spec.win")
        self.detr = _combo(SPECTRUM_DETRENDS, opt.detrend, "lbl.spec.detrend")
        self.out = _combo(SPECTRUM_OUTPUTS, opt.output, "lbl.spec.output")
        self.seg = QSpinBox()
        self.seg.setRange(1, 32)
        self.seg.setValue(max(1, int(opt.segments)))
        i18n.set_text(self.seg, "tip.spec.segments", slot="tooltip")
        _lbl_seg = QLabel()
        i18n.set_text(_lbl_seg, "lbl.spec.segments")
        form.addRow(_lbl_seg, self.seg)
        self.ov = QComboBox()
        # 百分比是数字+符号，各语言一致，不进词表
        for text, val in (("50%", 0.5), ("0%", 0.0), ("75%", 0.75)):
            self.ov.addItem(text, val)
        self.ov.setCurrentIndex(max(0, self.ov.findData(opt.overlap)))
        _lbl_ov = QLabel()
        i18n.set_text(_lbl_ov, "lbl.spec.overlap")
        form.addRow(_lbl_ov, self.ov)
        tip = QLabel()
        i18n.set_text(tip, "dlg.spec.tip")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        form.addRow("", tip)
        box = _ok_cancel(self, "btn.analyze")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self.seg.valueChanged.connect(
            lambda v: self.ov.setEnabled(int(v) > 1))
        self.ov.setEnabled(self.seg.value() > 1)

    def options(self) -> SpectrumOptions:
        return SpectrumOptions(
            window=self.win.currentData(),
            detrend=self.detr.currentData(),
            output=self.out.currentData(),
            segments=self.seg.value(),
            overlap=float(self.ov.currentData()),
        )

class TitleDialog(QDialog):
    """子图标题 + 横轴标题 + 纵轴标题，一处改完。

    留空 = 用自动的那个（占位文字写的就是自动值），所以"清空"不是把标题
    弄没，而是交还给数据自己说话。
    """

    def __init__(self, title: str, x_title: str, y_title: str,
                 auto_x: str, auto_y: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.title.window", slot="window_title")
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(8)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)

        def _row(key: str, widget: QWidget) -> None:
            """表单行：标签自建才能绑 key（addRow 传字符串只会建个匿名 QLabel）。"""
            lbl = QLabel(self)
            i18n.set_text(lbl, key)
            form.addRow(lbl, widget)

        self.title_edit = QLineEdit(title or "", self)
        i18n.set_text(self.title_edit, "dlg.title.ph_none", slot="placeholder")
        self.title_edit.setClearButtonEnabled(True)
        _row("dlg.title.sub", self.title_edit)

        # 占位文字里的自动值随数据变：把"（空）"单独做成一条 key，只把结果当参数传，
        # 否则空值那半句会硬编码在 f-string 里、切语言时漏掉。
        empty = i18n.tr("dlg.title.empty")
        self.x_edit = QLineEdit(x_title or "", self)
        i18n.set_text(self.x_edit, "dlg.title.ph_auto", slot="placeholder",
                      val=auto_x or empty)
        self.x_edit.setClearButtonEnabled(True)
        _row("dlg.title.x", self.x_edit)

        self.y_edit = QLineEdit(y_title or "", self)
        i18n.set_text(self.y_edit, "dlg.title.ph_auto", slot="placeholder",
                      val=auto_y or empty)
        self.y_edit.setClearButtonEnabled(True)
        _row("dlg.title.y", self.y_edit)
        lay.addLayout(form)

        tip = QLabel(self)
        tip.setWordWrap(True)
        i18n.set_text(tip, "dlg.title.tip")
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(tip)

        box = _ok_cancel(self, "btn.ok")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def result_titles(self) -> tuple[str, str, str]:
        return (self.title_edit.text().strip(),
                self.x_edit.text().strip(),
                self.y_edit.text().strip())

# "更改曲线"表格的列：一个控件里把"画哪几条 + 各自对着什么画"全说清。
# 2D / 3D 用同一套列序：显示/组/X/Y 之后那一格两种模式各占一格——
# 2D 是「独立 Y 轴」，3D 是「Z 轴」——后面图例/颜色/线型/标记/删除完全相同。
# 这样切模式时除那一格外整张表不动，看着就是同一个界面。
CC_COLUMNS = ("cc.show", "cc.group", "cc.x", "cc.y", "cc.indep",
              "cc.legend", "cc.color", "cc.line", "cc.mark", "cc.del")
(CC_SHOW, CC_GROUP, CC_X, CC_Y, CC_INDEP, CC_LEGEND, CC_COLOR, CC_LINE,
 CC_MARK, CC_DEL) = range(len(CC_COLUMNS))

# 两表共用同一套列宽：取原来两张表各自所需宽度的较大值，X/Y/Z 的列选按钮
# 和 2D 的可搜索下拉都放得下。切模式时列边界一像素不动，只有第 5 列的
# 表头文字从「独立Y」变成「Z 轴」，不再有整张表左右跳的感觉。
CC_COL_WIDTHS = (46, 168, 150, 168, 118, 130, 46, 104, 96, 78)


def _setup_cc_table(table: QTableWidget, columns: tuple[str, ...]) -> None:
    """「更改曲线」两张表共用的表头与列宽设置。"""
    table.setHorizontalHeaderLabels([""] * len(columns))
    for i, key in enumerate(columns):
        i18n.set_text(table, key, slot=f"header:{i}")
    table.verticalHeader().setVisible(False)
    table.setSelectionMode(QTableWidget.NoSelection)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    hh = table.horizontalHeader()
    hh.setStretchLastSection(False)
    for col, width in enumerate(CC_COL_WIDTHS):
        hh.setSectionResizeMode(col, QHeaderView.Interactive)
        hh.resizeSection(col, width)


class CurveConfigDialog(QDialog):
    """更改曲线：一张表，一行一条曲线。

    以前 X 轴单独一页、Y 轴另一页，改一条曲线的颜色要来回切页；现在合并
    成一张表——"数据组"和"Y 轴"各占一列，不再把"组名/列名"拼进同一个格子
    （拼在一起时长文件名会把列名挤没），X 轴也能逐条选。

    本窗口只收集意图，点确定后由 SubPlot.apply_curve_config 一次性落地，
    这样取消就是真的什么都没改。
    """

    def __init__(self, sp: "SubPlot", parent: QWidget | None = None,
                 tab: int = 0, rows_3d: list | None = None) -> None:
        super().__init__(parent)
        self.sp = sp
        i18n.set_text(self, "dlg.cc.window", slot="window_title",
                      name=sp.display_name())
        self.resize(1140, 600)
        self.setMinimumSize(820, 460)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 绘制模式是唯一开关：没有标签页可以"偷切"到另一套设置——
        # 选了 2D 就只看 2D 表，选了 3D 就只看 3D 表；两套行配置各自留着，
        # 来回切不丢。表里除「独立 Y 轴 / Z 轴」那一格外列序完全相同。
        mode = QHBoxLayout()
        mode.setSpacing(10)
        lbl = QLabel(self)
        i18n.set_text(lbl, "lbl.cc.mode")
        i18n.set_text(lbl, "tip.cc.mode", slot="tooltip")
        mode.addWidget(lbl)
        self.rb_2d = QRadioButton(i18n.tr("radio.cc.2d"), self)
        self.rb_3d = QRadioButton(i18n.tr("radio.cc.3d"), self)
        mode.addWidget(self.rb_2d)
        mode.addWidget(self.rb_3d)
        started_3d = bool(getattr(sp, "_in_3d", False)) or bool(tab)
        (self.rb_3d if started_3d else self.rb_2d).setChecked(True)
        self.rb_2d.toggled.connect(lambda on: self._on_mode_pick(on))
        mode.addStretch(1)
        root.addLayout(mode)
        self._mode_sync = False

        self.pages = QStackedWidget(self)
        self.pages.addWidget(self._build_2d_page())
        groups = list(getattr(sp, "_groups", []) or [])
        seed3d = (list(rows_3d) if rows_3d is not None
                  else list(getattr(sp, "_3d_rows", []) or []))
        self.d3 = Curve3DTableWidget(groups, seed3d, self)
        self.pages.addWidget(self.d3)
        self.pages.currentChanged.connect(self._on_page_changed)
        self.pages.setCurrentIndex(1 if started_3d else 0)
        root.addWidget(self.pages, 1)

        box = _ok_cancel(self, "btn.apply")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

        self.entries: list[dict] = []
        self._seed()
        self._sync_count()

    # -- 2D / 3D 模式 ---------------------------------------------------
    def want_3d(self) -> bool:
        """点「应用」后这一格要画三维吗（用户在这个对话框里明确选的）。"""
        return bool(self.rb_3d.isChecked())

    def _on_mode_pick(self, _on: bool) -> None:
        """选了 2D/3D：设置面跟到对应那一页（只换表，不改任何数据）。"""
        if self._mode_sync:
            return
        self._mode_sync = True
        try:
            self.pages.setCurrentIndex(1 if self.rb_3d.isChecked() else 0)
        finally:
            self._mode_sync = False

    def _on_page_changed(self, index: int) -> None:
        """换了设置面：把模式单选也拨过去，免得"看着 3D、应用出 2D"。"""
        if self._mode_sync:
            return
        self._mode_sync = True
        try:
            (self.rb_3d if index == 1 else self.rb_2d).setChecked(True)
        finally:
            self._mode_sync = False

    # -- 2D 那一页 ------------------------------------------------------
    def _build_2d_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)

        self.table = QTableWidget(0, len(CC_COLUMNS), page)
        # 列宽/表头与 3D 表共用一套，切模式时只有第 5 列的名字变
        _setup_cc_table(self.table, CC_COLUMNS)
        lay.addWidget(self.table, 1)

        bar = QHBoxLayout()
        add = QPushButton(page)
        i18n.set_text(add, "btn.cc.add")
        i18n.set_text(add, "tip.cc.add", slot="tooltip")
        add.clicked.connect(self._add_curve)
        bar.addWidget(add)
        bar.addStretch(1)
        self.count = QLabel("", page)
        self.count.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        bar.addWidget(self.count)
        lay.addLayout(bar)

        tip = QLabel(page)
        tip.setObjectName("cc_page_tip")
        i18n.set_text(tip, "dlg.cc.tip")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(tip)
        return page

    def rows_3d_changed(self) -> bool:
        """3D 那一页有没有被用户动过（决定点确定时要不要连带下发）。"""
        return bool(getattr(self.d3, "is_dirty", lambda: False)())

    # -- 表格 ----------------------------------------------------------
    def selected_x(self) -> str:
        """本子图的基准横轴（各行选"跟随子图"时就用它）。

        顶栏的输入框已经去掉：基准横轴就是子图自己的横轴，要改它请用子图
        右键菜单里的「设置横轴」；只想改某一条曲线就改那一行的 X 列。
        """
        return self.sp.x_sel

    def _seed(self) -> None:
        """列出"属于本子图"的曲线 = 现有可见 + 已隐藏的。"""
        groups = list(getattr(self.sp, "_groups", []) or [])
        by_key = {s.key: (g, s) for g in groups for s in g.series}
        order: list[str] = []
        for key in list(self.sp.visible) + [k for k in self.sp.hidden_keys
                                            if k not in self.sp.visible]:
            if key in by_key and key not in order:
                order.append(key)
        order.sort(key=lambda k: by_key[k][0].uid + f"/{by_key[k][1].idx:04d}")
        for key in order:
            g, s = by_key[key]
            self._add_row(g, s, shown=key in self.sp.visible,
                          indep=key in self.sp.indep_keys)

    def _add_row(self, g: Group, s: Series, shown: bool = True,
                 indep: bool = False) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        entry = {"key": s.key, "row": row, "group": g, "series": s}

        chk = QTableWidgetItem()
        chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        chk.setCheckState(Qt.Checked if shown else Qt.Unchecked)
        self.table.setItem(row, CC_SHOW, chk)
        entry["chk"] = chk

        # 数据组 / Y 轴 / X 轴：三个都能点开改。以前前两个是死文字，选错了
        # 只能删掉重加；现在点一下就能换文件（换同名列）或换列，整行跟着走。
        # 三个都是可搜索下拉：列多到上百个时，滚列表找不到要的那一列。
        gcombo = _PickCombo()
        for gr in (getattr(self.sp, "_groups", []) or []):
            gcombo.addItem(gr.tag or gr.short, gr.uid)
        i18n.set_text(gcombo, "tip.cc.row_group", slot="tooltip")
        gcombo.setCurrentIndex(max(0, gcombo.findData(g.uid)))
        gcombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=gcombo: self._on_group_pick(e, c.currentData()))
        self.table.setCellWidget(row, CC_GROUP, gcombo)
        entry["gcombo"] = gcombo

        ycombo = _PickCombo()
        i18n.set_text(ycombo, "tip.cc.row_y", slot="tooltip")
        ycombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=ycombo: self._on_series_pick(e, c.currentData()))
        self.table.setCellWidget(row, CC_Y, ycombo)
        entry["ycombo"] = ycombo

        combo = _PickCombo()
        i18n.set_text(combo, "tip.cc.row_x", slot="tooltip")
        self.table.setCellWidget(row, CC_X, combo)
        entry["xcombo"] = combo
        self._fill_series_combos(entry, g, s)

        # 图例名：留空＝用列名；填了只改图例文字，导出仍按原列名
        nameedit = QLineEdit(s.legend or "", self.table)
        nameedit.setPlaceholderText(s.name)
        i18n.set_text(nameedit, "tip.cc.row_legend", slot="tooltip")
        self.table.setCellWidget(row, CC_LEGEND, nameedit)
        entry["nameedit"] = nameedit

        btn = QPushButton()
        btn.setFixedSize(26, 22)
        btn.setCursor(Qt.PointingHandCursor)
        i18n.set_text(btn, "tip.cc.row_color", slot="tooltip")
        self._paint_swatch(btn, s.color)
        btn.clicked.connect(lambda _c=False, e=entry: self._pick_color(e))
        self.table.setCellWidget(row, CC_COLOR, btn)
        entry["color"] = s.color
        entry["btn"] = btn

        lcombo = QComboBox()
        for _i, (_k, val) in enumerate(LINE_STYLES):
            lcombo.addItem("", val)
            i18n.set_text(lcombo, _k, slot=f"item:{_i}")
        lcombo.setCurrentIndex(max(0, lcombo.findData(s.lstyle)))
        lcombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=lcombo: e.update(lstyle=c.currentData()))
        self.table.setCellWidget(row, CC_LINE, lcombo)
        entry["lstyle"] = s.lstyle
        entry["lcombo"] = lcombo

        mcombo = QComboBox()
        mcombo.addItem("", "")
        i18n.set_text(mcombo, MARK_UNSET, slot="item:0")
        for _i, (_k, mkey) in enumerate(MARKER_STYLES, start=1):
            mcombo.addItem(_mark_icon(mkey), "", mkey)
            i18n.set_text(mcombo, _k, slot=f"item:{_i}")
        mcombo.setCurrentIndex(max(0, mcombo.findData(s.mark or "")))
        i18n.set_text(mcombo, "tip.cc.row_mark", slot="tooltip")
        mcombo.currentIndexChanged.connect(
            lambda _i, e=entry, c=mcombo: e.update(mark=c.currentData() or ""))
        self.table.setCellWidget(row, CC_MARK, mcombo)
        entry["mark"] = s.mark
        entry["mcombo"] = mcombo

        ichk = QTableWidgetItem()
        ichk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        ichk.setCheckState(Qt.Checked if indep else Qt.Unchecked)
        self.table.setItem(row, CC_INDEP, ichk)
        entry["indep"] = ichk

        dele = QPushButton()
        i18n.set_text(dele, "cc.del")
        dele.setFixedSize(58, 24)
        i18n.set_text(dele, "tip.cc.row_del", slot="tooltip")
        dele.clicked.connect(lambda _c=False, e=entry: self._delete_row(e))
        self.table.setCellWidget(row, CC_DEL, dele)
        entry["deleted"] = False
        self.entries.append(entry)

    def _sync_count(self) -> None:
        n = sum(1 for e in self.entries if not e["deleted"])
        i18n.set_text(self.count, "hint.cc.count", n=n)

    # -- 逐行换曲线（数据组 / 列名 / X 轴） ----------------------------
    def _fill_series_combos(self, entry: dict, g: Group, s: Series) -> None:
        """把这一行的「数据组 / 列名 / X 轴」三个下拉灌成 g、s 的现场值。

        灌值期间一律屏蔽信号：这里是"照着现场摆控件"，不是用户在选，
        不屏蔽会自己触发一轮换绑，把别的行也搅乱。
        """
        gcombo = entry["gcombo"]
        gi = gcombo.findData(g.uid)
        if gi < 0:                      # 该组不在下拉里（理论上不会）也补上
            gcombo.blockSignals(True)
            gcombo.addItem(g.tag or g.short, g.uid)
            gi = gcombo.count() - 1
            gcombo.blockSignals(False)
        if gi != gcombo.currentIndex():
            gcombo.blockSignals(True)
            gcombo.setCurrentIndex(gi)
            gcombo.blockSignals(False)
        i18n.set_text(gcombo, "tip.cc.row_group_n", slot="tooltip",
                      path=g.path, n=len(g.series))

        ycombo = entry["ycombo"]
        ycombo.blockSignals(True)
        ycombo.clear()
        for t in g.series:
            ycombo.addItem(t.name, t.key)
        yi = ycombo.findData(s.key)
        ycombo.setCurrentIndex(yi if yi >= 0 else 0)
        ycombo.blockSignals(False)
        i18n.set_text(ycombo, "tip.cc.row_y_span", slot="tooltip",
                      name=s.name, n=len(s), lo=f"{s.lo:.6g}", hi=f"{s.hi:.6g}")

        xcombo = entry["xcombo"]
        xcombo.blockSignals(True)
        xcombo.clear()
        xcombo.addItem("", None)
        i18n.set_text(xcombo, "cc.follow", slot="item:0")
        for text, val in group_x_choices(g):
            xcombo.addItem(text, val)
            # 前两项是固定选项（自动 / 序号），补绑 key 才能在切语言时刷新；
            # 其余项是列名（数据），永远不翻
            if val == X_AUTO:
                i18n.set_text(xcombo, "x.auto", slot=f"item:{xcombo.count() - 1}")
            elif val == X_INDEX:
                i18n.set_text(xcombo, "x.index", slot=f"item:{xcombo.count() - 1}")
        xi = 0 if s.xsel is None else xcombo.findData(s.xsel)
        xcombo.setCurrentIndex(xi if xi >= 0 else 0)
        xcombo.blockSignals(False)

        nameedit = entry.get("nameedit")
        if nameedit is not None:
            nameedit.setText(s.legend or "")
            nameedit.setPlaceholderText(s.name)

    def _on_group_pick(self, entry: dict, uid: str) -> None:
        """换数据组：优先取同名列，该组没有同名列就取第一列。"""
        g = next((gr for gr in (getattr(self.sp, "_groups", []) or [])
                  if gr.uid == uid), None)
        if g is None or not g.series:
            return
        cur = entry["series"]
        s = next((t for t in g.series if t.name == cur.name), g.series[0])
        self._rebind(entry, g, s)

    def _on_series_pick(self, entry: dict, key: str) -> None:
        """换列名：这一行直接改画另一条曲线。"""
        if not key:
            return
        hit = next(((gr, t) for gr in (getattr(self.sp, "_groups", []) or [])
                    for t in gr.series if t.key == key), None)
        if hit is None:
            return
        self._rebind(entry, *hit)

    def _rebind(self, entry: dict, g: Group, s: Series) -> None:
        """把一行换到另一条曲线上；颜色/线型/形状/横轴跟着新曲线走。

        同一条曲线在本格只占一行：别的行还占着它，就把那一行撤掉——两行
        画同一条曲线，删哪一行都删不干净，留着只会让人以为删不掉。
        """
        if entry["deleted"] or (entry["key"] == s.key and entry["group"] is g):
            return
        for other in self.entries:
            if other is not entry and not other["deleted"] and other["key"] == s.key:
                other["deleted"] = True
                self.table.hideRow(other["row"])
        entry["key"], entry["group"], entry["series"] = s.key, g, s
        self._fill_series_combos(entry, g, s)
        entry["color"] = s.color
        self._paint_swatch(entry["btn"], s.color)
        entry["lstyle"] = s.lstyle
        lc = entry["lcombo"]
        lc.blockSignals(True)
        lc.setCurrentIndex(max(0, lc.findData(s.lstyle)))
        lc.blockSignals(False)
        # 形状：新曲线的形状若和本表里别人撞了，先给它留一个空位
        marks = {str(e.get("mark") or "") for e in self.entries
                 if e is not entry and not e["deleted"]}
        mark = s.mark if (s.mark and s.mark not in marks) else _next_free_mark(marks)
        entry["mark"] = mark
        mc = entry["mcombo"]
        mc.blockSignals(True)
        mc.setCurrentIndex(max(0, mc.findData(mark)))
        mc.blockSignals(False)
        self._sync_count()

    def _add_curve(self) -> None:
        """从工作区已有曲线里挑一条加进来（一行两列：先挑数据组，再挑列名）。"""
        existing = {e["key"] for e in self.entries if not e["deleted"]}
        rows: list[tuple[str, str, str]] = []
        for g in self.sp._groups:
            for s in g.series:
                if s.key in existing or not s.name:
                    continue
                rows.append((g.tag or g.short, s.name, s.key))
        if not rows:
            QMessageBox.information(self, i18n.tr("dlg.add_curve.title"),
                                    i18n.tr("dlg.add_curve.empty"))
            return
        dlg = AddCurveDialog(rows, self)
        if dlg.exec() != QDialog.Accepted or not dlg.selected:
            return
        hit = next(((g, s) for g in self.sp._groups for s in g.series
                    if s.key == dlg.selected), None)
        if hit is None:
            return
        g, s = hit
        # 新加进来的曲线：没形状的要定一个，形状撞了也要换——别组数据是
        # 各自从"空心圆"发起来的，两组混在一格就全是同一个 symbol。
        used = {str(e.get("mark") or "") for e in self.entries
                if not e["deleted"]}
        used |= {t.mark for gr in self.sp._groups for t in gr.series
                 if t.mark and t.key in self.sp.visible}
        if not s.mark or s.mark in used:
            s.mark = _next_free_mark(used)
        self._add_row(g, s, shown=True, indep=False)
        self._sync_count()

    # -- 颜色 ----------------------------------------------------------
    @staticmethod
    def _paint_swatch(btn: QPushButton, hex_color: str) -> None:
        btn.setStyleSheet(
            f"QPushButton {{ background:{hex_color};"
            f" border:1px solid {BORDER}; border-radius:4px; }}")

    def _color_menu(self, entry: dict) -> QMenu:
        """色板：一格一色，点一下就换。"""
        m = QMenu(self)
        panel = QWidget(m)
        grid = QGridLayout(panel)
        grid.setSpacing(5)
        for i, hex_color in enumerate(_preset_colors()):
            sw = QPushButton()
            sw.setFixedSize(26, 26)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(hex_color)
            sw.setStyleSheet(
                f"QPushButton {{ background:{hex_color};"
                f" border:1px solid {BORDER}; border-radius:6px; }}")
            sw.clicked.connect(
                lambda _c=False, h=hex_color, e=entry, w=m: self._set_color(e, h, w))
            grid.addWidget(sw, i // 8, i % 8)
        act = QWidgetAction(m)
        act.setDefaultWidget(panel)
        m.addAction(act)
        return m

    def _set_color(self, entry: dict, hex_color: str, menu: QMenu) -> None:
        entry["color"] = hex_color
        self._paint_swatch(entry["btn"], hex_color)
        menu.hide()

    def _pick_color(self, entry: dict) -> None:
        btn = entry["btn"]
        m = self._color_menu(entry)
        m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _delete_row(self, entry: dict) -> None:
        entry["deleted"] = True
        self.table.hideRow(entry["row"])
        self._sync_count()

    def result_rows(self) -> list[dict]:
        """读回每条曲线的最终意图（读控件现场值，不依赖信号是否触发过）。"""
        out = []
        for e in self.entries:
            out.append({
                "key": e["key"],
                "deleted": bool(e["deleted"]),
                "shown": e["chk"].checkState() == Qt.Checked,
                "indep": e["indep"].checkState() == Qt.Checked,
                "color": str(e["color"]),
                "lstyle": str(e["lstyle"]),
                "mark": str(e.get("mark") or ""),
                "legend": str(e["nameedit"].text()).strip()
                if e.get("nameedit") is not None else "",
                # None = 跟随子图；"" = 该文件自动时间列；X_INDEX = 行号
                "xsel": e["xcombo"].currentData(),
            })
        return out

# "3D 曲线"表格的列：一行 = 一个数据组 + 组内三列 = 一条三维折线。
# 沿用「更改曲线」的 show/group/legend/color/del 表头，三轴单独三列，
# 标记形状也单独一列（和 2D 那张表同一个下拉）。
# 前四列与后五列直接复用 2D 的 key，只有第 5 列是「Z 轴」：
# 这样两张表的表头文字逐列相同，切换时真的只有那一格换名字。
P3_COLUMNS = ("cc.show", "cc.group", "cc.x", "cc.y", "p3.z",
              "cc.legend", "cc.color", "cc.line", "cc.mark", "cc.del")
(P3_SHOW, P3_GROUP, P3_X, P3_Y, P3_Z, P3_LEGEND, P3_COLOR, P3_LINE,
 P3_MARK, P3_DEL) = range(len(P3_COLUMNS))


class Curve3DTableWidget(QWidget):
    """3D 逐行配置表：一行 = 一个数据组 + X/Y/Z 三列 + 图例名/标记/颜色。

    单独抽成控件是因为它有两个宿主：「更改曲线」的 3D 设置面，以及
    脚本用的 Plot3DDialog。两边读的是同一份 result_rows()，不会出现
    "两套 3D 配置"。
    """

    changed = Signal()

    def __init__(self, groups: list, rows: list, parent=None) -> None:
        super().__init__(parent)
        self.groups = list(groups or [])
        # 和 3D 页同一份默认配色：色块和实际曲线必须是一个颜色
        self._auto_colors = assign_3d_colors(list(rows or []))
        self._dirty = False

        root = QVBoxLayout(self)
        # 和 2D 那一页同样的上边距，切模式时表格不会上下跳
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(8)

        self.table = QTableWidget(0, len(P3_COLUMNS), self)
        # 列宽/表头与 2D 表共用一套
        _setup_cc_table(self.table, P3_COLUMNS)
        root.addWidget(self.table, 1)

        bar = QHBoxLayout()
        add = QPushButton(self)
        i18n.set_text(add, "btn.cc.add")
        add.clicked.connect(self._add_curve)
        bar.addWidget(add)
        bar.addStretch(1)
        self.count = QLabel("", self)
        self.count.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        bar.addWidget(self.count)
        root.addLayout(bar)

        # 提示语和 2D 那一页一样放在表格下方（原来在表格上方，两个模式
        # 切来切去时文字会上下跳，看着不像同一个界面）
        tip = QLabel(self)
        tip.setObjectName("cc_page_tip")
        i18n.set_text(tip, "dlg.p3.tip")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        root.addWidget(tip)

        self.entries: list[dict] = []
        for r in rows or []:
            self._add_row(r)
        if not self.entries and self.groups:
            self._add_curve()
        self._sync_count()
        # 构造时自动补的那一行不算"用户改过"：否则随手打开一次「更改曲线」
        # 就会把一份空配置下发成真正的 3D 配置
        self._dirty = False

    # -- 变更标记 ------------------------------------------------------
    def is_dirty(self) -> bool:
        """用户动过这张表没有（决定"更改曲线"要不要连带下发 3D 配置）。"""
        return self._dirty

    def _touch(self) -> None:
        self._dirty = True
        self.changed.emit()

    # -- 行 ------------------------------------------------------------
    def _group_of(self, path: str) -> "Group | None":
        try:
            ap = os.path.abspath(str(path))
        except (TypeError, ValueError):
            return None
        return next((g for g in self.groups if os.path.abspath(g.path) == ap),
                    None)

    def _add_row(self, row: "Curve3DRow") -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        g = self._group_of(row.group) or (self.groups[0] if self.groups else None)
        entry: dict = {"row": r, "deleted": False}

        # 用真 QCheckBox 而不是 QTableWidgetItem 的 CheckStateRole：后者在
        # 空文本格上只对"未勾选"画出空框，勾上了反而整格空白（实测截图）
        chk = QCheckBox(self.table)
        chk.setChecked(bool(row.show))
        chk.setStyleSheet("margin-left:12px;")
        chk.stateChanged.connect(lambda _s: self._touch())
        self.table.setCellWidget(r, P3_SHOW, chk)
        entry["chk"] = chk

        gcombo = _PickCombo()
        for gr in self.groups:
            gcombo.addItem(gr.tag or gr.short, os.path.abspath(gr.path))
        if not self.groups:
            gcombo.addItem("", "")
        if g is not None:
            gcombo.setCurrentIndex(max(0, gcombo.findData(os.path.abspath(g.path))))
        gcombo.currentIndexChanged.connect(
            lambda _i, e=entry: self._on_group_pick(e))
        self.table.setCellWidget(r, P3_GROUP, gcombo)
        entry["gcombo"] = gcombo

        for key in ("xcombo", "ycombo", "zcombo"):
            combo = _PickCombo()
            i18n.set_text(combo, "p3.tip.col", slot="tooltip")
            combo.currentIndexChanged.connect(lambda _i: self._touch())
            self.table.setCellWidget(
                r, {"xcombo": P3_X, "ycombo": P3_Y, "zcombo": P3_Z}[key], combo)
            entry[key] = combo
        self._fill_cols(entry, g, (row.x, row.y, row.z))

        nameedit = QLineEdit(row.legend, self.table)
        i18n.set_text(nameedit, "tip.cc.row_legend", slot="tooltip")
        if g is not None:
            nameedit.setPlaceholderText(g.tag or g.short)
        nameedit.textEdited.connect(lambda _s: self._touch())
        self.table.setCellWidget(r, P3_LEGEND, nameedit)
        entry["nameedit"] = nameedit

        # 标记形状：和「更改曲线」同一个下拉（第一项"自动"= 3D 里不画点）
        mcombo = QComboBox()
        mcombo.addItem("", "")
        i18n.set_text(mcombo, MARK_UNSET, slot="item:0")
        for _i, (_k, mkey) in enumerate(MARKER_STYLES, start=1):
            mcombo.addItem(_mark_icon(mkey), "", mkey)
            i18n.set_text(mcombo, _k, slot=f"item:{_i}")
        mcombo.setCurrentIndex(max(0, mcombo.findData(row.mark or "")))
        i18n.set_text(mcombo, "tip.p3.row_mark", slot="tooltip")
        mcombo.currentIndexChanged.connect(lambda _i: self._touch())
        self.table.setCellWidget(r, P3_MARK, mcombo)
        entry["mcombo"] = mcombo

        btn = QPushButton()
        btn.setFixedSize(26, 22)
        btn.setCursor(Qt.PointingHandCursor)
        i18n.set_text(btn, "tip.cc.row_color", slot="tooltip")
        color = (row.color
                 or self._auto_colors.get(os.path.abspath(row.group), "")
                 or (_color_for(g.tag or g.short) if g else ACCENT))
        self._paint_swatch(btn, color)
        btn.clicked.connect(lambda _c=False, e=entry: self._pick_color(e))
        self.table.setCellWidget(r, P3_COLOR, btn)
        entry["btn"] = btn
        entry["color"] = color
        entry["color_manual"] = bool(row.color)

        # 线型和 2D 同一套：两表列序统一后，3D 也要能逐条改实线/虚线。
        lcombo = QComboBox()
        for _i, (_k, val) in enumerate(LINE_STYLES):
            lcombo.addItem("", val)
            i18n.set_text(lcombo, _k, slot=f"item:{_i}")
        lcombo.setCurrentIndex(max(0, lcombo.findData(row.lstyle or "solid")))
        lcombo.currentIndexChanged.connect(lambda _i: self._touch())
        self.table.setCellWidget(r, P3_LINE, lcombo)
        entry["lcombo"] = lcombo

        dele = QPushButton()
        i18n.set_text(dele, "cc.del")
        dele.setFixedSize(58, 24)
        dele.clicked.connect(lambda _c=False, e=entry: self._delete_row(e))
        self.table.setCellWidget(r, P3_DEL, dele)
        self.entries.append(entry)

    def _fill_cols(self, entry: dict, g: "Group | None",
                   prefer: tuple[str, str, str]) -> None:
        """灌三列下拉；这里是摆控件，不是用户选，全程屏蔽信号。"""
        names = [n for n in (g.header if g is not None else []) if n]
        for key, want in zip(("xcombo", "ycombo", "zcombo"), prefer):
            cb = entry[key]
            cb.blockSignals(True)
            cb.clear()
            for n in names:
                cb.addItem(n, n)
            i = cb.findData(want)
            cb.setCurrentIndex(i if i >= 0 else 0)
            cb.blockSignals(False)

    def _on_group_pick(self, entry: dict) -> None:
        """换组：尽量保住原来的列名（新组有同名列就对上），图例名跟新组走。"""
        g = self._group_of(str(entry["gcombo"].currentData() or ""))
        if g is None:
            return
        prefer = tuple(str(entry[k].currentData() or "")
                       for k in ("xcombo", "ycombo", "zcombo"))
        self._fill_cols(entry, g, prefer)
        entry["nameedit"].setPlaceholderText(g.tag or g.short)
        if not entry["color_manual"]:
            path = os.path.abspath(g.path)
            color = self._auto_colors.get(path) or next(
                (str(e["color"]) for e in self.entries
                 if e is not entry and not e["deleted"]
                 and os.path.abspath(str(e["gcombo"].currentData() or "")) == path),
                None) or _color_for(g.tag or g.short)
            entry["color"] = color
            self._paint_swatch(entry["btn"], color)
        self._touch()

    def _add_curve(self) -> None:
        """从还没上榜的数据组里挑一个，默认取该组前三列。"""
        used = {str(e["gcombo"].currentData() or "")
                for e in self.entries if not e["deleted"]}
        g = next((gr for gr in self.groups
                  if os.path.abspath(gr.path) not in used), None)
        if g is None:
            QMessageBox.information(self, i18n.tr("dlg.p3.full_title"),
                                    i18n.tr("dlg.p3.full"))
            return
        names = [n for n in g.header if n]

        def pick(i: int) -> str:
            return names[i] if len(names) > i else (names[0] if names else "")

        self._add_row(Curve3DRow(group=os.path.abspath(g.path),
                                 x=pick(0), y=pick(1), z=pick(2)))
        self._touch()
        self._sync_count()

    def _delete_row(self, entry: dict) -> None:
        entry["deleted"] = True
        self.table.hideRow(entry["row"])
        self._sync_count()
        self._touch()

    def _sync_count(self) -> None:
        n = sum(1 for e in self.entries if not e["deleted"])
        i18n.set_text(self.count, "hint.cc.count", n=n)

    # -- 颜色（与「更改曲线」同款色板，但不改那边的代码） ----------------
    @staticmethod
    def _paint_swatch(btn: QPushButton, hex_color: str) -> None:
        btn.setStyleSheet(
            f"QPushButton {{ background:{hex_color};"
            f" border:1px solid {BORDER}; border-radius:4px; }}")

    def _pick_color(self, entry: dict) -> None:
        m = QMenu(self)
        panel = QWidget(m)
        grid = QGridLayout(panel)
        grid.setSpacing(5)
        for i, hex_color in enumerate(_preset_colors()):
            sw = QPushButton()
            sw.setFixedSize(26, 26)
            sw.setCursor(Qt.PointingHandCursor)
            sw.setToolTip(hex_color)
            sw.setStyleSheet(
                f"QPushButton {{ background:{hex_color};"
                f" border:1px solid {BORDER}; border-radius:6px; }}")
            sw.clicked.connect(
                lambda _c=False, h=hex_color, e=entry, w=m: self._set_color(e, h, w))
            grid.addWidget(sw, i // 8, i % 8)
        act = QWidgetAction(m)
        act.setDefaultWidget(panel)
        m.addAction(act)
        m.exec(entry["btn"].mapToGlobal(entry["btn"].rect().bottomLeft()))

    def _set_color(self, entry: dict, hex_color: str, menu: QMenu) -> None:
        entry["color"] = hex_color
        entry["color_manual"] = True
        self._paint_swatch(entry["btn"], hex_color)
        menu.hide()
        self._touch()

    def result_rows(self) -> list[dict]:
        """读回每行的最终意图（读控件现场值，不依赖信号是否触发过）。"""
        out = []
        for e in self.entries:
            out.append({
                "show": bool(e["chk"].isChecked()),
                "group": str(e["gcombo"].currentData() or ""),
                "x": str(e["xcombo"].currentData() or ""),
                "y": str(e["ycombo"].currentData() or ""),
                "z": str(e["zcombo"].currentData() or ""),
                "legend": str(e["nameedit"].text()).strip(),
                "mark": str(e["mcombo"].currentData() or ""),
                "color": str(e["color"]),
                "lstyle": str(e["lcombo"].currentData() or ""),
                "deleted": bool(e["deleted"]),
            })
        return out


class Plot3DDialog(QDialog):
    """3D 曲线配置对话框（老入口）：把 Curve3DTableWidget 包一层。

    主入口已合并进「更改曲线」的 3D 设置面；这里只留给脚本调用，
    读回的数据结构与合并前完全一致。
    """

    def __init__(self, groups: list, rows: list, parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.p3.window", slot="window_title")
        self.resize(1000, 440)
        self.setMinimumSize(800, 340)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        self.widget = Curve3DTableWidget(groups, rows, self)
        root.addWidget(self.widget, 1)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

    # 老脚本/自测直接读 dlg.table、dlg.entries，这里转一手保持兼容
    @property
    def table(self) -> QTableWidget:
        return self.widget.table

    @property
    def entries(self) -> list[dict]:
        return self.widget.entries

    def _delete_row(self, entry: dict) -> None:
        self.widget._delete_row(entry)

    def result_rows(self) -> list[dict]:
        return self.widget.result_rows()

# ------------------------------------------------------------------ 样式对话框


# 字体家族名里的粗细/斜体后缀：去掉最后一个词后若仍是另一个家族，
# 且该词在这些后缀里，就认定是变体（如 "Segoe UI" + "Semibold"）
_VARIANT_TAILS = {
    "bold", "semibold", "semilight", "light", "regular", "italic", "oblique",
    "black", "thin", "heavy", "medium", "extralight", "extrabold",
    "demibold", "narrow", "condensed",
}


def _font_families_for_dialog() -> list[str]:
    """样式对话框的字体清单：全部字体、剔除变体家族、中文字体排前。"""
    all_fams = list(QFontDatabase.families())
    cn_fams = list(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    if len(all_fams) < 2:                 # offscreen 等无字体环境
        return list(dict.fromkeys(cn_fams or [QApplication.font().family()]))
    fam_set = set(all_fams)
    cn_set = set(cn_fams)

    def is_variant(f: str) -> bool:
        parts = f.split(" ")
        if len(parts) < 2:
            return False
        return (" ".join(parts[:-1]) in fam_set
                and parts[-1].lower() in _VARIANT_TAILS)

    kept = [f for f in all_fams if f and not is_variant(f)]
    return [f for f in kept if f in cn_set] + [f for f in kept if f not in cn_set]


class ExportDataDialog(QDialog):
    """导出数据：范围 / 是否只导 A-B 区间（固定宽表）。"""

    def __init__(self, has_ab: bool, parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.export.window", slot="window_title")
        self.setMinimumWidth(320)
        form = QFormLayout(self)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setSpacing(8)
        self.scope = QComboBox()
        for i, (key, val) in enumerate((("dlg.export.scope_sub", "sub"),
                                        ("dlg.export.scope_area", "area"),
                                        ("dlg.export.scope_all", "all"))):
            self.scope.addItem("", val)
            i18n.set_text(self.scope, key, slot=f"item:{i}")
        self.scope.setCurrentIndex(1)
        _lbl_scope = QLabel()
        i18n.set_text(_lbl_scope, "lbl.export.scope")
        form.addRow(_lbl_scope, self.scope)
        self.range = QComboBox()
        # 两项都绑 key：读回一律走 currentData，文本翻不翻都不影响逻辑
        self.range.addItem("", False)
        i18n.set_text(self.range, "dlg.export.all", slot="item:0")
        self.range.addItem("", True)
        i18n.set_text(self.range, "dlg.export.ab_only", slot="item:1")
        self.range.setEnabled(has_ab)
        if not has_ab:
            i18n.set_text(self.range, "tip.export.no_ab", slot="tooltip")
        _lbl_range = QLabel()
        i18n.set_text(_lbl_range, "lbl.export.range")
        form.addRow(_lbl_range, self.range)
        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def options(self) -> tuple[str, bool]:
        return (self.scope.currentData(), bool(self.range.currentData()))


class IndepAxisDialog(QDialog):
    """选择哪些可见曲线走独立 Y 轴。"""

    def __init__(self, entries: list[tuple[str, str]], checked,
                 parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.indep.window", slot="window_title")
        self.setMinimumWidth(300)
        self._entries = list(entries)
        lay = QVBoxLayout(self)
        tip = QLabel()
        i18n.set_text(tip, "dlg.indep.tip")
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        # 一格十几条曲线时列表还能翻，几十条就得靠搜：按子串过滤行，
        # 勾选状态留在项上，过滤只是把不匹配的行藏起来，不影响 keys()
        self.filter_edit = QLineEdit()
        i18n.set_text(self.filter_edit, "dlg.axis.filter_ph", slot="placeholder")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._refilter)
        lay.addWidget(self.filter_edit)
        self.listw = QListWidget()
        self.listw.setSpacing(0)
        self.listw.setUniformItemSizes(True)
        checked = set(checked or ())
        for key, label in self._entries:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
            it.setSizeHint(QSize(0, 24))
            self.listw.addItem(it)
        lay.addWidget(self.listw, 1)
        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _refilter(self, text: str) -> None:
        needle = (text or "").strip().lower()
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            self.listw.setRowHidden(
                i, bool(needle) and needle not in it.text().lower())

    def keys(self) -> set[str]:
        out = set()
        for i in range(self.listw.count()):
            it = self.listw.item(i)
            if it.checkState() == Qt.Checked:
                out.add(str(it.data(Qt.UserRole)))
        return out


class DerivedDialog(QDialog):
    """统一的新建数据对话框：表达式 / 滤波与重采样两页，共用数据组与验证栏。

    两者本质都是"从已有列生成新数据"，只是算法不同；合成一个窗口后，
    文件菜单和组右键都只留一个「自定义数据…」入口，不必记两个对话框。
    """

    # (词表 key, 内部值, 默认列名后缀)。
    # 第三项是固定中文而不是界面文案：它拼出来的是"数据"（新列名），会写进
    # 工程文件，绝不能随界面语言变——否则同一个工程在中英文下会生成两个
    # 不同的列名，来回切语言就多出重复列。
    METHODS = (("m.lowpass", "lowpass", cvstrings.zh("m.lowpass")),
               ("m.highpass", "highpass", cvstrings.zh("m.highpass")),
               ("m.bandpass", "bandpass", cvstrings.zh("m.bandpass")),
               ("m.smooth", "smooth", cvstrings.zh("m.smooth")),
               ("m.resample", "resample", cvstrings.zh("m.resample")))

    def __init__(self, groups: list[Group], index: int = 0, parent=None,
                 tab: str = "expr", items_fn=None) -> None:
        super().__init__(parent)
        self.groups = groups
        # 管理页的"已定义"清单由窗口层给（它知道处理结果对应哪个独立组）；
        # 不传就退回只看本组内的 exprs/processed，够用但不显示组是否还在。
        self._items_fn = items_fn
        # 编辑目标：("expr", 旧列名) / ("proc", 旧结果名)；None = 新建
        self._edit_target: tuple[str, str] | None = None
        # 管理页里点了删除、等确定后由窗口层执行（取消则什么都不做）
        self._pending_delete: list[tuple[str, str]] = []
        self._rows: list[dict] = []
        i18n.set_text(self, "dlg.derived.window", slot="window_title")
        self.setMinimumWidth(480)
        root = QVBoxLayout(self)
        root.setSpacing(8)

        # 数据组两页共用：切组时表达式的可用列、处理的源曲线一起刷新。
        # 组和源列都用可搜索下拉：一个文件几百列，翻列表选源列太费劲。
        top = QFormLayout()
        top.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.group_combo = _PickCombo()
        for g in groups:
            self.group_combo.addItem(g.tag, g.uid)
        self.group_combo.setCurrentIndex(max(0, min(index, len(groups) - 1)))
        _lbl_g = QLabel()
        i18n.set_text(_lbl_g, "lbl.derived.group")
        top.addRow(_lbl_g, self.group_combo)
        root.addLayout(top)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # -- 表达式页 --
        expr_page = QWidget()
        ef = QFormLayout(expr_page)
        ef.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        ef.setSpacing(8)
        self.name_edit = QLineEdit()
        i18n.set_text(self.name_edit, "ph.derived.name", slot="placeholder")
        _lbl_n = QLabel()
        i18n.set_text(_lbl_n, "lbl.derived.name")
        ef.addRow(_lbl_n, self.name_edit)
        self.expr_edit = QLineEdit()
        i18n.set_text(self.expr_edit, "ph.derived.expr", slot="placeholder")
        self.expr_edit.textChanged.connect(lambda _t: self._clear_info())
        _lbl_e = QLabel()
        i18n.set_text(_lbl_e, "lbl.derived.expr")
        ef.addRow(_lbl_e, self.expr_edit)
        # 插入工具条：列名/运算符/函数都从下拉来，不用手打中文列名，
        # 也不会把 deriv 拼错。表达式框仍可手改，复杂式子不丢表达力。
        ef.addRow(*self._insert_bar("col"))
        ef.addRow(*self._insert_bar("op"))
        ef.addRow(*self._insert_bar("fn"))
        tip = QLabel()
        i18n.set_text(tip, "tip.derived.expr")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        ef.addRow("", tip)
        self.tabs.addTab(expr_page, "")
        i18n.set_text(self.tabs, "tab.derived.expr", slot="tab:0")

        # -- 滤波与重采样页（低通/高通/带通/滑动平均/重采样）--
        proc_page = QWidget()
        pf = QFormLayout(proc_page)
        pf.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pf.setSpacing(8)
        self.col = _PickCombo()
        _lbl_src = QLabel()
        i18n.set_text(_lbl_src, "lbl.derived.src")
        pf.addRow(_lbl_src, self.col)
        self.method = QComboBox()
        for _i, (_k, _v, _tail) in enumerate(self.METHODS):
            self.method.addItem("", _v)
            i18n.set_text(self.method, _k, slot=f"item:{_i}")
        _lbl_m = QLabel()
        i18n.set_text(_lbl_m, "lbl.derived.method")
        pf.addRow(_lbl_m, self.method)
        self.p1 = QDoubleSpinBox()
        self.p1.setRange(0.0, 1e9)
        self.p1.setDecimals(4)
        self.p1.setValue(5.0)
        self.p2 = QDoubleSpinBox()
        self.p2.setRange(0.0, 1e9)
        self.p2.setDecimals(4)
        self.p2.setValue(20.0)
        _lbl_p1 = QLabel()
        i18n.set_text(_lbl_p1, "lbl.derived.p1")
        pf.addRow(_lbl_p1, self.p1)
        _lbl_p2 = QLabel()
        i18n.set_text(_lbl_p2, "lbl.derived.p2")
        pf.addRow(_lbl_p2, self.p2)
        self.proc_name = QLineEdit()
        _lbl_nn = QLabel()
        i18n.set_text(_lbl_nn, "lbl.derived.new_name")
        pf.addRow(_lbl_nn, self.proc_name)
        self.tabs.addTab(proc_page, "")
        i18n.set_text(self.tabs, "tab.derived.proc", slot="tab:1")

        # -- 坐标转换页（WGS84；北东天/斜距/方位/俯仰/地距/通视）--
        # 所有方法共享同一组输入（经度/纬度/高度 + 参考点），切换方法时输入区
        # 不动，只换输出列与提示。参考点三个数值框压在一行，界面更紧凑。
        enu_page = QWidget()
        uf = QFormLayout(enu_page)
        uf.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        uf.setSpacing(6)
        self.conv_method = QComboBox()
        for _i, _k in enumerate(cvexpr.CONVERSION_KEYS):
            self.conv_method.addItem("", _k)
            i18n.set_text(self.conv_method, f"m.conv.{_k}", slot=f"item:{_i}")
        _lbl_conv = QLabel()
        i18n.set_text(_lbl_conv, "lbl.derived.conv_method")
        uf.addRow(_lbl_conv, self.conv_method)
        self.enu_lon = _PickCombo()
        self.enu_lat = _PickCombo()
        self.enu_alt = _PickCombo()
        _lbl_elon = QLabel()
        i18n.set_text(_lbl_elon, "lbl.derived.enu_lon")
        uf.addRow(_lbl_elon, self.enu_lon)
        _lbl_elat = QLabel()
        i18n.set_text(_lbl_elat, "lbl.derived.enu_lat")
        uf.addRow(_lbl_elat, self.enu_lat)
        _lbl_ealt = QLabel()
        i18n.set_text(_lbl_ealt, "lbl.derived.enu_alt")
        uf.addRow(_lbl_ealt, self.enu_alt)
        self.enu_first = QCheckBox()
        i18n.set_text(self.enu_first, "chk.derived.enu_first")
        self.enu_first.setChecked(True)
        uf.addRow("", self.enu_first)
        # 参考点三个数并排一行：各带短标签。**始终可编辑/可粘贴**——勾选
        # 首点时框里回显首点坐标（只是预览），一旦手动改值或粘贴就自动
        # 取消勾选、改用这里填的参考点。以前勾选时禁用三框，用户想粘坐标
        # 粘不进去，正是"有的输入框无法粘贴"的由来。
        self._enu_syncing = False
        self.enu_lon0 = QDoubleSpinBox()
        self.enu_lat0 = QDoubleSpinBox()
        self.enu_alt0 = QDoubleSpinBox()
        for sp, lo, hi in ((self.enu_lon0, -180.0, 180.0),
                           (self.enu_lat0, -90.0, 90.0),
                           (self.enu_alt0, -1e7, 1e7)):
            sp.setRange(lo, hi)
            sp.setDecimals(6)
            i18n.set_text(sp, "tip.derived.enu_ref", slot="tooltip")
            sp.valueChanged.connect(self._on_enu_manual_edit)
        ref_row = QHBoxLayout()
        ref_row.setSpacing(4)
        for _sp, _key in ((self.enu_lon0, "lbl.derived.enu_lon0"),
                          (self.enu_lat0, "lbl.derived.enu_lat0"),
                          (self.enu_alt0, "lbl.derived.enu_alt0")):
            _lab = QLabel()
            i18n.set_text(_lab, _key)
            ref_row.addWidget(_lab)
            ref_row.addWidget(_sp, 1)
        uf.addRow("", ref_row)
        for _combo in (self.enu_lon, self.enu_lat, self.enu_alt):
            _combo.currentIndexChanged.connect(self._sync_enu)
        self.enu_prefix = QLineEdit()
        i18n.set_text(self.enu_prefix, "ph.derived.enu_prefix", slot="placeholder")
        self.enu_prefix.setText("ENU")
        _lbl_epfx = QLabel()
        i18n.set_text(_lbl_epfx, "lbl.derived.enu_prefix")
        uf.addRow(_lbl_epfx, self.enu_prefix)
        tip_enu = QLabel()
        i18n.set_text(tip_enu, "hint.derived.enu")
        tip_enu.setWordWrap(True)
        tip_enu.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        uf.addRow("", tip_enu)
        self.enu_first.toggled.connect(self._sync_enu)
        self.conv_method.currentIndexChanged.connect(self._sync_enu)
        self.tabs.addTab(enu_page, "")
        i18n.set_text(self.tabs, "tab.derived.enu", slot="tab:2")

        # -- 已定义页（查看 / 修改 / 删除）--
        manage = QWidget()
        mv = QVBoxLayout(manage)
        mv.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.btn_new = QPushButton()
        i18n.set_text(self.btn_new, "btn.derived.new")
        self.btn_new.clicked.connect(self._start_new)
        self.btn_edit = QPushButton()
        i18n.set_text(self.btn_edit, "btn.derived.edit")
        self.btn_edit.clicked.connect(self._on_edit)
        self.btn_del = QPushButton()
        i18n.set_text(self.btn_del, "btn.derived.delete")
        self.btn_del.clicked.connect(self._on_delete)
        self.btn_stop_edit = QPushButton()
        i18n.set_text(self.btn_stop_edit, "btn.derived.stop_edit")
        self.btn_stop_edit.clicked.connect(self._cancel_edit)
        self.edit_lbl = QLabel()
        self.edit_lbl.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        bar.addWidget(self.btn_new)
        bar.addWidget(self.btn_edit)
        bar.addWidget(self.btn_del)
        bar.addStretch(1)
        bar.addWidget(self.edit_lbl)
        bar.addWidget(self.btn_stop_edit)
        mv.addLayout(bar)
        self.table = QTableWidget(0, 3)
        for c, key in enumerate(("col.derived.name", "col.derived.type",
                                 "col.derived.def")):
            self.table.setHorizontalHeaderItem(c, QTableWidgetItem(i18n.tr(key)))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._sync_edit_bar)
        self.table.itemDoubleClicked.connect(lambda _i: self._on_edit())
        mv.addWidget(self.table, 1)
        self.manage_hint = QLabel()
        self.manage_hint.setWordWrap(True)
        self.manage_hint.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        mv.addWidget(self.manage_hint)
        self.tabs.addTab(manage, "")
        i18n.set_text(self.tabs, "tab.derived.manage", slot="tab:3")

        # 验证/确认栏两页共用，错误信息也落在同一处
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        root.addWidget(self.info)
        row = QHBoxLayout()
        self.btn_test = QPushButton()
        i18n.set_text(self.btn_test, "btn.derived.test")
        self.btn_test.clicked.connect(self._validate)
        row.addWidget(self.btn_test)
        row.addStretch(1)
        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        root.addLayout(row)

        self.group_combo.currentIndexChanged.connect(self._sync_columns)
        self.method.currentIndexChanged.connect(self._sync_proc)
        self.col.currentIndexChanged.connect(self._sync_proc)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.setCurrentIndex({"process": 1, "enu": 2, "manage": 3}.get(tab, 0))
        self._sync_columns()

    def group(self) -> Group | None:
        uid = self.group_combo.currentData()
        return next((g for g in self.groups if g.uid == uid), None)

    def mode(self) -> str:
        """当前页：expr=表达式，process=滤波与重采样，enu=经纬高转北东天，manage=已定义。"""
        i = self.tabs.currentIndex()
        return {1: "process", 2: "enu", 3: "manage"}.get(i, "expr")

    def _clear_info(self) -> None:
        """清空验证栏。必须同时解绑：只 setText("") 的话，切语言时
        retranslate_keys 会把上一条提示按旧 key 又渲染回来。"""
        i18n.unbind(self.info)
        self.info.setText("")

    def _sync_columns(self) -> None:
        """切数据组：重建插入列/源曲线下拉，刷新管理页。"""
        # 编辑目标属于上一组，切组即作废（不清会拿着 A 组的旧列名去改 B 组）
        self._cancel_edit()
        g = self.group()
        if g is None:
            return
        names = [h for h, a in zip(g.header, g.num) if a is not None]
        # 原来这里把"可用列：…"setText 到验证栏，但紧接着的 _sync_proc() 就把
        # 同一个槽覆盖成"参数 1 = …"，用户从来没见过这行字。改放进 tooltip：
        # 既不跟方法提示抢槽，hover 也照样看得到。
        i18n.set_text(self.info, "hint.derived.cols", slot="tooltip",
                      names="、".join(names[:12]),
                      dots=i18n.tr("hint.derived.cols_more") if len(names) > 12 else "")
        self.col_pick.clear()
        self.col.clear()
        self.enu_lon.clear()
        self.enu_lat.clear()
        self.enu_alt.clear()
        for i, h in enumerate(g.header):
            if g.num[i] is not None and h:
                self.col.addItem(h, i)       # 处理页按下标取源列
                self.col_pick.addItem(h, h)  # 表达式按列名引用（col("…") 也用它）
                # ENU 三列按下标取（col_token 用 header 还原表达式 token）
                self.enu_lon.addItem(h, i)
                self.enu_lat.addItem(h, i)
                self.enu_alt.addItem(h, i)
        # 三列默认错开：经度=第 0 列、纬度=第 1 列、高度=第 2 列（有就选）
        for combo, at in ((self.enu_lon, 0), (self.enu_lat, 1), (self.enu_alt, 2)):
            if combo.count() > at:
                combo.setCurrentIndex(at)
        self._sync_enu()
        # 切组后上一组留下的验证结果/提示都作废，交给当前页重建
        self._clear_info()
        self._sync_proc()
        self._reload_manage()

    def _sync_enu(self, _checked: object = None) -> None:
        """参考原点：勾选"用首点"时把首点坐标回显进三个参考点框（仍可编辑、
        可粘贴）；手动改任一个框会自动取消勾选，改用它当参考点。"""
        if self.enu_first.isChecked():
            g = self.group()
            vals: list[float] = []
            for idx in (self.enu_lon.currentData(), self.enu_lat.currentData(),
                        self.enu_alt.currentData()):
                v = 0.0
                try:
                    arr = g.num[int(idx)] if (g is not None and idx is not None) else None
                    if arr is not None and len(arr):
                        f = float(arr[0])
                        if np.isfinite(f):
                            v = f
                except (TypeError, ValueError, IndexError):
                    pass
                vals.append(v)
            self._enu_syncing = True
            try:
                for sp, v in zip((self.enu_lon0, self.enu_lat0, self.enu_alt0),
                                 vals):
                    sp.setValue(v)
            finally:
                self._enu_syncing = False
        if self.tabs.currentIndex() == 2:
            self._clear_info()

    def _on_enu_manual_edit(self, _value: float = 0.0) -> None:
        """参考点被粘贴/键入/微调：从"用首点"切到"手动参考点"。"""
        if self._enu_syncing or not self.enu_first.isChecked():
            return
        self.enu_first.setChecked(False)

    def _conv_method(self) -> str:
        return self.conv_method.currentData() or "enu"

    def _conv_suffixes(self) -> dict[str, str]:
        """方法 → {suffix key: 中文列名后缀}（固定中文，写进工程稳定）。"""
        return {
            "n": cvstrings.zh("name.enu.n"),
            "e": cvstrings.zh("name.enu.e"),
            "u": cvstrings.zh("name.enu.u"),
            "range": cvstrings.zh("name.conv.range"),
            "azimuth": cvstrings.zh("name.conv.azimuth"),
            "elevation": cvstrings.zh("name.conv.elevation"),
            "ground": cvstrings.zh("name.conv.ground"),
            "los": cvstrings.zh("name.conv.los"),
        }

    def _sync_proc(self) -> None:
        key = self.method.currentData()
        # 四种提示押在同一个槽上，谁最后设谁作数；切语言时按当前方法重渲染。
        # 只在处理页可见时写：否则从处理页切回表达式页，底部还挂着"参数 1 =
        # 截止频率"，跟表达式一点关系都没有。
        if key in ("lowpass", "highpass"):
            hint = "hint.derived.p_cutoff"
            self.p2.setEnabled(False)
        elif key == "bandpass":
            hint = "hint.derived.p_band"
            self.p2.setEnabled(True)
        elif key == "smooth":
            hint = "hint.derived.p_win"
            self.p2.setEnabled(False)
        else:
            hint = "hint.derived.p_step"
            self.p2.setEnabled(False)
        if self.tabs.currentIndex() == 1:
            i18n.set_text(self.info, hint)
        idx = self.col.currentData()
        base = (self.group().header[idx] if (self.group() is not None
                                             and idx is not None)
                else i18n.tr("lbl.derived.curve"))
        # 默认列名用 METHODS 第三项（语言无关），不用 currentText()——
        # 后者在英文态会把列名变成 "Alt Low-pass filter"，写进工程就改不回来了
        tail = next((t for _k, v, t in self.METHODS if v == key), "")
        self.proc_name.setText(f"{base} {tail}".strip())

    def process_values(self):
        """返回 (源列下标, 新列名, 方法, 参数1, 参数2)。"""
        return (int(self.col.currentData() or 0), self.proc_name.text().strip(),
                str(self.method.currentData()), float(self.p1.value()),
                float(self.p2.value()))

    # -- 表达式插入（列名 / 运算符 / 函数）-----------------------------
    #
    # 中文列名不是合法标识符，表达式里只能写成 col("高度")——手打既容易漏引号
    # 又容易把括号配错。这里把列名、运算符、函数都做成下拉，插到光标处；
    # 表达式框本身仍然可编辑，复杂式子（嵌套、条件）不会因为下拉而做不了。

    # (显示文本, 真正插进表达式的符号)：× ÷ 比 * / 好认，但表达式必须用 * /
    OPS = (("+", "+"), ("−", "-"), ("×", "*"), ("÷", "/"), ("^", "^"),
           ("%", "%"), ("(", "("), (")", ")"), (",", ","),
           ("<", "<"), ("<=", "<="), (">", ">"), (">=", ">="),
           ("==", "=="), ("!=", "!="))
    FNS = ("deriv", "integ", "smooth", "sin", "cos", "tan", "sqrt", "abs",
           "exp", "log", "log10", "where", "clip", "minimum", "maximum")

    def _insert_bar(self, kind: str) -> tuple[QLabel, QWidget]:
        """一行的"下拉 + 插入"，返回 (标签, 容器) 给 QFormLayout.addRow。"""
        lbl = QLabel()
        i18n.set_text(lbl, {"col": "lbl.derived.insert_col",
                            "op": "lbl.derived.insert_op",
                            "fn": "lbl.derived.insert_fn"}[kind])
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        if kind == "col":
            self.col_pick = _PickCombo()
            h.addWidget(self.col_pick, 1)
        elif kind == "op":
            self.op_pick = QComboBox()
            for text, val in self.OPS:
                self.op_pick.addItem(text, val)
            h.addWidget(self.op_pick, 1)
        else:
            self.fn_pick = QComboBox()
            for fn in self.FNS:
                self.fn_pick.addItem(fn, fn)
            h.addWidget(self.fn_pick, 1)
        btn = QPushButton()
        i18n.set_text(btn, "btn.derived.insert")
        btn.clicked.connect(lambda _=False, k=kind: self._insert_from(k))
        h.addWidget(btn)
        return lbl, row

    def _insert_from(self, kind: str) -> None:
        if kind == "col":
            name = self.col_pick.currentData()
            if not name:
                i18n.set_text(self.info, "err.derived.no_col")
                return
            self._insert_text(col_token(str(name)))
        elif kind == "op":
            self._insert_text(str(self.op_pick.currentData()), pad=True)
        else:
            # 补上右括号，光标停在括号里：省得用户再去找 ")"，也不会漏配
            self._insert_text(f"{self.fn_pick.currentData()}()", back=1)
        self._clear_info()

    def _insert_text(self, txt: str, pad: bool = False, back: int = 0) -> None:
        """在表达式框光标处插入；运算符前后补空格，已经有的不重复。"""
        e = self.expr_edit
        if pad:
            pos = e.cursorPosition()
            s = e.text()
            if s[:pos] and not s[:pos].endswith(" "):
                txt = " " + txt
            if not s[pos:].startswith(" "):
                txt += " "
        e.insert(txt)
        if back:
            e.setCursorPosition(e.cursorPosition() - back)
        e.setFocus()

    # -- 「已定义」管理页 ----------------------------------------------

    def _item_def(self, it: dict) -> str:
        """定义摘要：表达式原文，或"源列 → 方法（参数）"。"""
        if it.get("kind") == "expr":
            return str(it.get("expr", ""))
        g = self.group()
        col = int(it.get("col", 0) or 0)
        src = (g.header[col] if g is not None and 0 <= col < len(g.header)
               else "?")
        key = next((k for k, v, _t in self.METHODS
                    if v == it.get("method")), "")
        return i18n.tr(
            "tip.derived.proc_def", src=src,
            method=i18n.tr(key) if key else str(it.get("method", "")),
            p1=f"{float(it.get('p1', 0) or 0):g}",
            p2=f"{float(it.get('p2', 0) or 0):g}")

    def _reload_manage(self) -> None:
        """重建"已定义"表格（已在本次标记删除的不再显示）。"""
        g = self.group()
        items: list[dict] = []
        if g is not None:
            items = list(self._items_fn(g)) if self._items_fn else (
                [{"kind": "expr", "name": n, "expr": e} for n, e in g.exprs]
                + [{"kind": "proc", "name": str(r.get("name", "")),
                    "method": r.get("method"), "p1": r.get("p1", 0),
                    "p2": r.get("p2", 0), "col": r.get("col", 0)}
                   for r in g.processed])
        items = [it for it in items
                 if (it["kind"], it["name"]) not in self._pending_delete]
        self._rows = items
        self.table.setRowCount(len(items))
        for r, it in enumerate(items):
            texts = (it["name"],
                     i18n.tr("kind.derived.expr" if it["kind"] == "expr"
                             else "kind.derived.proc"),
                     self._item_def(it))
            for c, text in enumerate(texts):
                cell = QTableWidgetItem(str(text))
                cell.setToolTip(str(text))
                self.table.setItem(r, c, cell)
        self.table.setVisible(bool(items))
        self._sync_edit_bar()
        if self._pending_delete:
            i18n.set_text(self.manage_hint, "hint.derived.pending_del",
                          n=len(self._pending_delete))
        elif items:
            i18n.unbind(self.manage_hint)
            self.manage_hint.setText("")
        else:
            i18n.set_text(self.manage_hint, "hint.derived.empty")

    def _current_item(self) -> dict | None:
        r = self.table.currentRow()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    def _sync_edit_bar(self) -> None:
        has = self._current_item() is not None
        self.btn_edit.setEnabled(has)
        self.btn_del.setEnabled(has)

    def _update_edit_label(self) -> None:
        if self._edit_target:
            i18n.set_text(self.edit_lbl, "lbl.derived.editing",
                          name=self._edit_target[1])
            self.edit_lbl.setVisible(True)
        else:
            i18n.unbind(self.edit_lbl)
            self.edit_lbl.setText("")
            self.edit_lbl.setVisible(False)
        self.btn_stop_edit.setVisible(bool(self._edit_target))

    def _cancel_edit(self) -> None:
        self._edit_target = None
        self.name_edit.clear()
        self.expr_edit.clear()
        self._update_edit_label()

    def _start_new(self) -> None:
        self._cancel_edit()
        self.tabs.setCurrentIndex(0)

    def _on_tab_changed(self, i: int) -> None:
        """编辑中切到别的页 = 放弃这次修改；顺便把底部提示换成当前页该说的。

        否则从处理页切到管理页，底下还挂着"参数 1 = 截止频率 Hz"，跟表格
        毫无关系，看着像表格在说要填参数。
        """
        if self._edit_target:
            want = 0 if self._edit_target[0] == "expr" else 1
            if i != want:
                self._cancel_edit()
        is_manage = i == 3
        self.info.setVisible(not is_manage)
        # 管理页没有可验证的东西：藏起来，底部只留确定/取消，免得让人以为
        # 选中的那一行还需要"验证"一下
        self.btn_test.setVisible(not is_manage)
        self.btn_test.setEnabled(not is_manage)
        if is_manage:
            return
        if i == 1:
            self._sync_proc()
        else:
            self._clear_info()

    def _on_edit(self) -> None:
        it = self._current_item()
        if it is None:
            return
        if it["kind"] == "expr":
            self.name_edit.setText(it["name"])
            self.expr_edit.setText(str(it.get("expr", "")))
            self._edit_target = ("expr", it["name"])
            self.tabs.setCurrentIndex(0)
        else:
            idx = self.col.findData(int(it.get("col", 0) or 0))
            if idx >= 0:
                self.col.setCurrentIndex(idx)
            mi = self.method.findData(str(it.get("method", "")))
            if mi >= 0:
                self.method.setCurrentIndex(mi)
            self.p1.setValue(float(it.get("p1", 0) or 0))
            self.p2.setValue(float(it.get("p2", 0) or 0))
            # 源列/方法一变，_sync_proc 会重算默认名，所以名字最后回填
            self.proc_name.setText(it["name"])
            self._edit_target = ("proc", it["name"])
            self.tabs.setCurrentIndex(1)
        self._update_edit_label()
        self._clear_info()

    def _on_delete(self) -> None:
        it = self._current_item()
        if it is None:
            return
        if self._edit_target and self._edit_target[1] == it["name"]:
            self._cancel_edit()
        key = (it["kind"], it["name"])
        if key not in self._pending_delete:
            self._pending_delete.append(key)
        self._reload_manage()

    def _enu_specs(self, g: Group) -> list[tuple[str, str]]:
        """坐标转换页 → [(列名, 表达式)]。北东天出三条，其余方法各出一条。
        列名后缀固定中文（写进工程稳定），前缀取用户输入；列名用 col_token
        转成表达式 token。"""
        li, ai, hi = (self.enu_lon.currentData(), self.enu_lat.currentData(),
                      self.enu_alt.currentData())
        tokens = [col_token(g.header[i]) for i in (li, ai, hi)]
        ref = None if self.enu_first.isChecked() else (
            self.enu_lon0.value(), self.enu_lat0.value(), self.enu_alt0.value())
        prefix = self.enu_prefix.text().strip() or "ENU"
        method = self._conv_method()
        suffix_zh = self._conv_suffixes()
        specs = cvexpr.conversion_exprs(method, *tokens, ref=ref)
        return [(f"{prefix}_{suffix_zh[k]}", expr) for k, expr in specs]

    def _validate_enu(self, g: Group) -> bool:
        """坐标转换页校验：三列齐全且互不相同，各表达式都能算出行数一致的结果。"""
        li, ai, hi = (self.enu_lon.currentData(), self.enu_lat.currentData(),
                      self.enu_alt.currentData())
        if li is None or ai is None or hi is None:
            i18n.set_text(self.info, "err.derived.enu_col")
            return False
        if len({li, ai, hi}) != 3:
            i18n.set_text(self.info, "err.derived.enu_same")
            return False
        try:
            specs = self._enu_specs(g)
            for _name, expr in specs:
                arr = _eval_derived(g, expr)
                if arr.shape != (g.rows,):
                    raise ValueError(i18n.tr("expr.length_mismatch",
                                             shape=arr.shape, rows=g.rows))
        except ValueError as exc:
            i18n.unbind(self.info)
            self.info.setText(f"✗ {exc}")
            return False
        prefix = self.enu_prefix.text().strip() or "ENU"
        method = self._conv_method()
        if method == "enu":
            i18n.set_text(self.info, "ok.derived.enu", prefix=prefix)
        else:
            suffix = cvstrings.zh("name.conv." + method)
            unit = cvstrings.zh("unit.conv." + method)
            i18n.set_text(self.info, "ok.derived.conv",
                          prefix=prefix, suffix=suffix, unit=unit)
        return True

    def plan(self) -> dict:
        """确定后要做什么：删哪些 + 新建/更新哪一项（删除先执行）。"""
        mode = self.mode()
        if mode == "process":
            col, name, method, p1, p2 = self.process_values()
            payload = {"col": col, "name": name, "method": method,
                       "p1": p1, "p2": p2}
        elif mode == "enu":
            payload = {"columns": self._enu_specs(self.group())}
        else:
            payload = {"name": self.name_edit.text().strip(),
                       "expr": self.expr_edit.text().strip()}
        return {"mode": mode, "edit": self._edit_target,
                "payload": payload, "deletes": list(self._pending_delete)}

    def _has_input(self) -> bool:
        """这一页有没有"要新建/修改"的内容；管理页没有（只提交删除）。"""
        if self._edit_target:
            return True
        if self.mode() in ("process", "enu"):
            return True          # 这两页有默认参数，点确定就是按默认值建
        if self.mode() == "manage":
            return False
        return bool(self.name_edit.text().strip()
                    or self.expr_edit.text().strip())

    def _validate(self) -> bool:
        g = self.group()
        if g is None:
            i18n.set_text(self.info, "err.derived.no_group")
            return False
        if self.mode() == "enu":
            return self._validate_enu(g)
        if self.mode() == "process":
            key = self.method.currentData()
            p1 = self.p1.value()
            if key in ("lowpass", "highpass", "resample") and p1 <= 0:
                i18n.set_text(self.info, "err.derived.p1_le0")
                return False
            if key == "bandpass" and not (0 < p1 < self.p2.value()):
                i18n.set_text(self.info, "err.derived.band")
                return False
            idx = self.col.currentData()
            if idx is None or g.num[idx] is None:
                i18n.set_text(self.info, "err.derived.no_src")
                return False
            i18n.set_text(self.info, "ok.derived.proc", name=g.header[idx],
                          method=self.method.currentText())
            return True
        try:
            # 编辑已存在的列时不许引用自己：原位替换时 num 里还是旧值，
            # 算得出来但等于拿旧值迭代，看着像没生效。
            if (self._edit_target and self._edit_target[0] == "expr"
                    and self._edit_target[1] in expr_refs(self.expr_edit.text())):
                i18n.set_text(self.info, "err.derived.self_ref",
                              name=self._edit_target[1])
                return False
            arr = _eval_derived(g, self.expr_edit.text())
        except ValueError as exc:
            # exc 是表达式引擎抛的中文消息（数据层，未走词表）：这里只保证
            # 不再挂着上一条 key，切语言不会把它又渲染回来
            i18n.unbind(self.info)
            self.info.setText(f"✗ {exc}")
            return False
        finite = arr[np.isfinite(arr)]
        lo = f"{finite.min():.6g}" if finite.size else "—"
        hi = f"{finite.max():.6g}" if finite.size else "—"
        i18n.set_text(self.info, "ok.derived.expr", n=arr.size, lo=lo, hi=hi)
        return True

    def accept(self) -> None:
        # 管理页只做了删除、没填任何东西：直接放行，让窗口层去执行删除；
        # 否则会被"表达式为空"的校验挡住，变成"想删删不掉"。
        if not self._has_input():
            super().accept()
            return
        if self._validate():
            super().accept()


class StyleDialog(QDialog):
    """绘图属性：字体、网格、边框、轴标签、对数 Y、线宽、读数位数。"""

    def __init__(self, style: PlotStyle, parent: QWidget | None = None,
                 scopes: tuple[str, ...] = ("sub", "area", "all"),
                 points: int = 0, scope_points: dict[str, int] | None = None) -> None:
        # points / scope_points 只为兼容老调用保留：标记提示已取消，画布
        # 自己按视野决定画不画点，这里不再数点、不再往对话框里塞说明。
        super().__init__(parent)
        i18n.set_text(self, "dlg.style.window", slot="window_title")
        self.setMinimumWidth(440)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        def _section(key: str) -> QFormLayout:
            """一个分组：标题固定，里面的表单行标签右对齐、宽度一致。"""
            box = QGroupBox()
            i18n.set_text(box, key, slot="title")
            form = QFormLayout(box)
            form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
            form.setSpacing(6)
            form.setContentsMargins(10, 8, 10, 8)
            root.addWidget(box)
            return form

        self._form_labels: list[QLabel] = []

        def _row(form: QFormLayout, key: str, w: QWidget) -> None:
            """表单一行：标签自己建（addRow 传字符串只会生成匿名 QLabel，
            拿不到引用也就绑不了 key）。"""
            lab = QLabel()
            i18n.set_text(lab, key)
            self._form_labels.append(lab)
            form.addRow(lab, w)

        # 按"控件形态"分组：下拉/数字框各归一堆，开关项单独一堆。原来一格里
        # 输入框和复选框交替出现，从上往下看节奏很乱；分开后每组内部形态一致。
        form_font = _section("grp.style.font")
        form_grid = _section("grp.style.grid")
        form_show = _section("grp.style.show")
        form_curve = _section("grp.style.curve")
        form_digits = _section("grp.style.digits")
        form_scope = _section("grp.style.scope")


        # 名字别用 font/size/width：QWidget 自带同名方法，被实例属性遮住后
        # Qt 内部或调试代码里一调 self.width() 就会 TypeError。
        # 列出系统全部字体，但**粗细/斜体变体家族不要**（"Segoe UI Semibold"
        # 这类）——字形交给下面的粗体/斜体开关；变体挤在列表里只会把主字体
        # 淹没。支持中文的字体排在前面（中文界面里最常选），其余跟在后面。
        self.font_combo = _SearchCombo()
        self.font_combo.addItem("", "")
        i18n.set_text(self.font_combo, "dlg.style.font_default", slot="item:0")
        for fam in _font_families_for_dialog():
            self.font_combo.addItem(fam, fam)
        if style.font_family:
            fi = self.font_combo.findData(style.font_family)
            if fi >= 0:
                self.font_combo.setCurrentIndex(fi)
            else:                      # 系统里已不存在的字体：补一项保证可见
                self.font_combo.insertItem(1, style.font_family, style.font_family)
                self.font_combo.setCurrentIndex(1)
        # 字体多到几百项：可输入子串过滤，点箭头弹完整列表（第15条）。
        # currentData() 对用户输入的新字体返回 None，取值处回退 currentText。
        self.font_combo.setMaximumWidth(220)
        _row(form_font, "lbl.style.font", self.font_combo)

        # 字形独立于字体家族：变体家族不进上面的列表，粗斜体在这里勾
        shape = QWidget()
        sl = QHBoxLayout(shape)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(12)
        self.bold_chk = QCheckBox()
        i18n.set_text(self.bold_chk, "chk.style.bold")
        self.bold_chk.setChecked(style.font_bold)
        self.italic_chk = QCheckBox()
        i18n.set_text(self.italic_chk, "chk.style.italic")
        self.italic_chk.setChecked(style.font_italic)
        sl.addWidget(self.bold_chk)
        sl.addWidget(self.italic_chk)
        sl.addStretch(1)
        _row(form_font, "lbl.style.shape", shape)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(50, 300)
        self.size_spin.setValue(style.font_size)
        self.size_spin.setSuffix(" %")
        i18n.set_text(self.size_spin, "tip.style.size", slot="tooltip")
        self.size_spin.setMaximumWidth(110)
        _row(form_font, "lbl.style.size", self.size_spin)

        self.grid = QComboBox()
        for _i, (_k, _v) in enumerate(GRID_CHOICES):
            self.grid.addItem("", _v)
            i18n.set_text(self.grid, _k, slot=f"item:{_i}")
        gi = self.grid.findData(style.grid)
        self.grid.setCurrentIndex(gi if gi >= 0 else 1)
        self.grid.setMaximumWidth(180)
        _row(form_grid, "lbl.style.grid", self.grid)

        self.ticks = QComboBox()
        for _i, (_k, _v) in enumerate(TICK_CHOICES):
            self.ticks.addItem("", _v)
            i18n.set_text(self.ticks, _k, slot=f"item:{_i}")
        ti = self.ticks.findData(style.ticks)
        self.ticks.setCurrentIndex(ti if ti >= 0 else 1)
        self.ticks.setMaximumWidth(180)
        _row(form_grid, "lbl.style.ticks", self.ticks)

        self.alpha = QSpinBox()
        self.alpha.setRange(5, 100)
        self.alpha.setValue(int(round(style.grid_alpha * 100)))
        self.alpha.setSuffix(" %")
        self.alpha.setMaximumWidth(110)
        _row(form_grid, "lbl.style.alpha", self.alpha)

        def chk(label_key: str, on: bool, tip_key: str = "") -> QCheckBox:
            c = QCheckBox()
            i18n.set_text(c, label_key)
            c.setChecked(on)
            if tip_key:
                i18n.set_text(c, tip_key, slot="tooltip")
            return c

        self.box = chk("chk.style.box", style.box)
        self.axis_labels = chk("chk.style.axis", style.axis_labels)
        self.log_y = chk("chk.style.logy", style.log_y)
        self.legend_tag = chk("chk.style.legend", style.legend_tag,
                              "tip.style.legend")
        for label_key, w in (("lbl.style.row_box", self.box),
                             ("lbl.style.row_axis", self.axis_labels),
                             ("lbl.style.row_axes", self.log_y),
                             ("lbl.style.row_legend", self.legend_tag)):
            _row(form_show, label_key, w)

        self.lw_spin = QDoubleSpinBox()
        self.lw_spin.setRange(20, 300)
        self.lw_spin.setSingleStep(10)
        self.lw_spin.setDecimals(0)
        self.lw_spin.setValue(style.line_width)
        self.lw_spin.setSuffix(" %")
        i18n.set_text(self.lw_spin, "tip.style.linewidth", slot="tooltip")
        self.lw_spin.setMaximumWidth(110)
        _row(form_curve, "lbl.style.linewidth", self.lw_spin)

        # 数据点标记：这里只有"画不画 / 多大"，形状逐条在
        # 「更改曲线 → Y 轴」里定——和颜色一样，形状是曲线自己的身份。
        self.marks_chk = QCheckBox()
        i18n.set_text(self.marks_chk, "chk.style.marks")
        self.marks_chk.setChecked(style.marks)
        # 不再给标记加提示：点多了画布自己不画、放大了自己回来，
        # 对话框里再摆一行橙色说明只会把这一页撑得又长又乱。
        _row(form_show, "lbl.style.row_marks", self.marks_chk)

        self.mark_size_spin = QSpinBox()
        self.mark_size_spin.setRange(30, 300)
        self.mark_size_spin.setSingleStep(10)
        self.mark_size_spin.setValue(int(round(style.mark_size)))
        self.mark_size_spin.setSuffix(" %")
        i18n.set_text(self.mark_size_spin, "tip.style.marksize", slot="tooltip")
        self.mark_size_spin.setMaximumWidth(110)
        _row(form_curve, "lbl.style.marksize", self.mark_size_spin)

        # 读数小数位：图上（A-B / 标记 / 游标）与底栏统计表分开设。
        # 0~6 位；0 表示取整，6 是精度上限（再多没有物理意义，还挤读数框）。
        self.readout_digits = QSpinBox()
        self.readout_digits.setRange(0, 6)
        self.readout_digits.setValue(getattr(style, "readout_digits", 2))
        i18n.set_text(self.readout_digits, "tip.style.readout_digits",
                      slot="tooltip")
        self.readout_digits.setMaximumWidth(110)
        _row(form_digits, "lbl.style.readout_digits", self.readout_digits)

        self.stat_digits = QSpinBox()
        self.stat_digits.setRange(0, 6)
        self.stat_digits.setValue(getattr(style, "stat_digits", 2))
        i18n.set_text(self.stat_digits, "tip.style.stat_digits", slot="tooltip")
        self.stat_digits.setMaximumWidth(110)
        _row(form_digits, "lbl.style.stat_digits", self.stat_digits)

        self.scope = QComboBox()
        # 顺序就是 scopes 的顺序，绑定按下标；未登记的范围值原样显示（数据）
        for i, s in enumerate(scopes):
            self.scope.addItem("", s)
            if f"scope.{s}" in cvstrings.TEXT:
                i18n.set_text(self.scope, f"scope.{s}", slot=f"item:{i}")
        # 默认所有绘图区：调样式多半是想全局统一，逐区调是少数场景
        di = self.scope.findData("all")
        if di >= 0:
            self.scope.setCurrentIndex(di)
        self.scope.setMaximumWidth(180)
        _row(form_scope, "lbl.style.scope", self.scope)

        # 每个 QGroupBox 有自己的 QFormLayout，标签列各算各的宽——不统一时
        # 六组的左边缘会参差。取全表最宽标签统一宽度，标签与控件从同一条
        # 竖线起，扫视时不会一格一个缩进。
        _lab_w = max((lab.sizeHint().width() for lab in self._form_labels),
                     default=0)
        for lab in self._form_labels:
            lab.setFixedWidth(_lab_w)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addStretch(1)
        root.addWidget(box)

    def result_style(self) -> PlotStyle:
        _idx = self.font_combo.currentIndex()
        _text = self.font_combo.currentText().strip()
        # 从列表里选：文本就是该项文本 → 用 data（默认项 data="" 保持空串语义）。
        # 用户直接敲了新字体名：文本和当前项对不上，就得用敲进去的文本——
        # 只看 currentData() 不够，editable 下手输时它仍是旧项的数据。
        if _text and _text != self.font_combo.itemText(_idx).strip():
            fam = _text
        else:
            _fam_data = self.font_combo.currentData()
            fam = "" if _fam_data is None else _fam_data
        return PlotStyle(
            font_family=fam,
            font_size=int(self.size_spin.value()),
            font_bold=self.bold_chk.isChecked(),
            font_italic=self.italic_chk.isChecked(),
            grid=self.grid.currentData(),
            ticks=self.ticks.currentData(),
            grid_alpha=self.alpha.value() / 100.0,
            box=self.box.isChecked(),
            axis_labels=self.axis_labels.isChecked(),
            log_y=self.log_y.isChecked(),
            line_width=float(self.lw_spin.value()),
            legend_tag=self.legend_tag.isChecked(),
            marks=self.marks_chk.isChecked(),
            mark_size=float(self.mark_size_spin.value()),
            readout_digits=int(self.readout_digits.value()),
            stat_digits=int(self.stat_digits.value()),
        )

    def scope_value(self) -> str:
        return self.scope.currentData()


# ------------------------------------------------------------------ 跨数据源套用设置


class ApplySettingsDialog(QDialog):
    """把当前绘图区的设置按列序号套用到另一数据源。

    只负责"选目标区 + 选列 + 选范围 + 展示列对应表"；真正的设置搬运在
    MainWindow._apply_settings_to_group（cvproject）里做，对话框不碰数据。
    """

    def __init__(self, src_area: str, src_group: str, target_group: str,
                 areas: list[tuple[int, str]],
                 pairs: list[tuple[int, str, str | None]],
                 parent=None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.apply.window", slot="window_title")
        self.setMinimumSize(520, 420)
        self._pairs = list(pairs)

        lay = QVBoxLayout(self)

        lbl_src = QLabel()
        i18n.set_text(lbl_src, "dlg.apply.src", area=src_area, group=src_group)
        lbl_src.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(lbl_src)
        lbl_dst = QLabel()
        i18n.set_text(lbl_dst, "dlg.apply.target", group=target_group)
        lbl_dst.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(lbl_dst)

        row_where = QHBoxLayout()
        lbl_where = QLabel()
        i18n.set_text(lbl_where, "dlg.apply.where")
        row_where.addWidget(lbl_where)
        self.target_combo = QComboBox()
        self.target_combo.addItem(i18n.tr("dlg.apply.new_area"), -1)
        for idx, name in areas:
            self.target_combo.addItem(name, idx)
        row_where.addWidget(self.target_combo, 1)
        lay.addLayout(row_where)

        tip = QLabel()
        i18n.set_text(tip, "dlg.apply.hint")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{FG_MUTED}; font-size:12px;")
        lay.addWidget(tip)

        self.table = QTableWidget(len(pairs), 4, self)
        for _i, _k in enumerate(("dlg.apply.hdr_pick", "dlg.apply.hdr_idx",
                                 "dlg.apply.hdr_src", "dlg.apply.hdr_dst")):
            i18n.set_text(self.table, _k, slot=f"header:{_i}")
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(1, 48)
        for r, (idx, src_name, dst_name) in enumerate(pairs):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked if dst_name is not None else Qt.Unchecked)
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, QTableWidgetItem(str(idx + 1)))
            self.table.setItem(r, 2, QTableWidgetItem(src_name))
            self.table.setItem(r, 3, QTableWidgetItem(
                dst_name if dst_name is not None else i18n.tr("dlg.apply.none")))
        lay.addWidget(self.table, 1)

        self.scopes: dict[str, QCheckBox] = {}
        row_scope = QHBoxLayout()
        for key, label in (("layout", "dlg.apply.scope_layout"),
                           ("style", "dlg.apply.scope_style"),
                           ("analysis", "dlg.apply.scope_analysis"),
                           ("filter", "dlg.apply.scope_filter")):
            chk = QCheckBox()
            i18n.set_text(chk, label)
            chk.setChecked(True)
            row_scope.addWidget(chk)
            self.scopes[key] = chk
        lay.addLayout(row_scope)

        box = _ok_cancel(self, "btn.apply")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def selected_target_index(self) -> int:
        """-1 = 新建绘图区；>=0 = 已有绘图区的 tab 序号。"""
        return int(self.target_combo.currentData() or -1)

    def selected_scopes(self) -> set[str]:
        return {k for k, c in self.scopes.items() if c.isChecked()}

    def selected_pairs(self) -> list[tuple[int, str, str]]:
        """用户勾选的列对应：(源列序, 源列名, 目标列名)。"""
        out: list[tuple[int, str, str]] = []
        for r, (idx, src_name, dst_name) in enumerate(self._pairs):
            item = self.table.item(r, 0)
            if dst_name is None or item is None or item.checkState() != Qt.Checked:
                continue
            out.append((idx, src_name, dst_name))
        return out



# ---------------------------------------------------------------- 重命名
class RenameDialog(QDialog):
    """单行改名（数据组名）。

    改的是软件里显示的名字，**原始文件名/路径一律不动**，所以这里只回一句话，
    由调用方决定写到哪儿（Group.tag_custom + 工程/偏好）。
    """

    def __init__(self, text: str, title_key: str, label_key: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        i18n.set_text(self, title_key, slot="window_title")
        self.resize(400, 0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        cap = QLabel(self)
        i18n.set_text(cap, label_key)
        lay.addWidget(cap)

        self.edit = QLineEdit(self)
        self.edit.setText(str(text or ""))
        self.edit.selectAll()
        self.edit.returnPressed.connect(self.accept)
        lay.addWidget(self.edit)

        hint = QLabel(self)
        i18n.set_text(hint, "dlg.rename.hint")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(hint)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def value(self) -> str:
        return re.sub(r"\s+", " ", self.edit.text()).strip()

    def accept(self) -> None:
        if not self.value():
            QMessageBox.warning(self, self.windowTitle(),
                                i18n.tr("err.rename.empty"))
            return
        super().accept()


class RenameColumnsDialog(QDialog):
    """整表改列名：左列是文件里的原名（只读），右列是界面显示名（可改）。

    一次能改多列；确定时校验空名与重名，不合法就停在窗口里。
    """

    def __init__(self, group: Group, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        i18n.set_text(self, "dlg.rename_cols.window", slot="window_title",
                      tag=group.tag or group.short)
        self._group = group
        self.resize(560, 480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        hint = QLabel(self)
        i18n.set_text(hint, "dlg.rename_cols.hint")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{FG_MUTED}; font-size:11px;")
        lay.addWidget(hint)

        self.table = QTableWidget(len(group.header), 2, self)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        i18n.set_text(self.table, "dlg.rename_cols.col_orig", slot="header:0")
        i18n.set_text(self.table, "dlg.rename_cols.col_new", slot="header:1")
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for r, name in enumerate(group.header):
            orig = group.orig_header[r] if r < len(group.orig_header) else name
            it0 = QTableWidgetItem(orig)
            it0.setFlags(it0.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, 0, it0)
            self.table.setItem(r, 1, QTableWidgetItem(name))
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_reset = QPushButton(self)
        i18n.set_text(self.btn_reset, "dlg.rename_cols.reset")
        self.btn_reset.clicked.connect(self._reset_all)
        row.addWidget(self.btn_reset)
        row.addStretch(1)
        lay.addLayout(row)

        box = _ok_cancel(self)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _reset_all(self) -> None:
        """右列全部填回原列名（还没确定，等于"改回原名"）。"""
        for r in range(self.table.rowCount()):
            orig = self.table.item(r, 0)
            cell = self.table.item(r, 1)
            if orig is not None and cell is not None:
                cell.setText(orig.text())

    def names(self) -> list[str]:
        out: list[str] = []
        for r in range(self.table.rowCount()):
            cell = self.table.item(r, 1)
            out.append(re.sub(r"\s+", " ", cell.text() if cell else "").strip())
        return out

    def accept(self) -> None:
        names = self.names()
        if any(not n for n in names):
            QMessageBox.warning(self, self.windowTitle(),
                                i18n.tr("err.rename.empty"))
            return
        dup = next((n for n in names if names.count(n) > 1), "")
        if dup:
            QMessageBox.warning(self, self.windowTitle(),
                                i18n.tr("err.rename.dup", name=dup))
            return
        super().accept()
