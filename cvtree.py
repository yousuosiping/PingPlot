# -*- coding: utf-8 -*-
"""工作区树层：数据组的增删、配色分配、树条目重建与右键菜单。

阶段 D 拆分第九刀（MainWindow → mixin）。这一层管的是"工作区里有哪些数据组、
树上怎么显示、右键能干什么"，不碰绘图区内部（那是 cvplot 的事），也不碰
文件浏览（仍在主窗口）。

方法体从 curveview.py 原样搬来，仍以 ``self`` 访问主窗口状态
（``_groups`` / ``_color_of`` / ``tree`` / ``btn_fold`` 等），由 MainWindow 继承。
外部 ``win.remove_group()``、自测按类调用的写法全部照旧。

主题色（自动配色用的 PALETTE）在本模块留一份全局名，切主题时由 cvtheme
的刷新回调同步——和其它下沉模块同一套做法。
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QMenu, QMessageBox, QTreeWidgetItem

import cvi18n as i18n
import cvtheme
from cvapp import APP_TITLE
from cvdialogs import AxisDialog, CurveStyleDialog
from cvmodel import (X_AUTO, X_INDEX, _MARK_CYCLE, _is_bj_time_col,
                     group_x_choices, group_x_label, set_group_x)

# ---------------------------------------------------------------- 主题色（会刷新）
_TOK = cvtheme.current_tokens()
PALETTE: list[str] = _TOK["PALETTE"]


def refresh_tokens() -> None:
    """切主题时由 cvtheme 回调：把本模块的 token 全局名换成新主题的。"""
    global PALETTE
    PALETTE = cvtheme.current_tokens()["PALETTE"]


cvtheme.add_refresher(refresh_tokens)


class TreeControllerMixin:
    """工作区树相关方法（由 MainWindow 继承，self 就是主窗口）。"""

    def _alive(self, key: str) -> bool:
        return any(s.key == key for g in self._groups for s in g.series)

    def _next_uid(self) -> str:
        self._uid += 1
        return f"g{self._uid}"

    def _assign_colors(self) -> None:
        """给列名分配颜色，顺手补上默认标记形状（两条一起区分"这是哪条"）。"""
        used = set(self._color_of.values())
        for g in self._groups:
            # 同一份数据里形状不重样；用户改过的颜色/形状一律不动，只补空的
            used_marks = {s.mark for s in g.series if s.mark}
            for s in g.series:
                k = s.name.lower()
                if k not in self._color_of:
                    pick = next((c for c in PALETTE if c not in used), None)
                    if pick is None:
                        pick = PALETTE[len(self._color_of) % len(PALETTE)]
                    self._color_of[k] = pick
                    used.add(pick)
                s.color = self._color_of[k]
                if not s.mark:
                    s.mark = next((m for m in _MARK_CYCLE if m not in used_marks),
                                  _MARK_CYCLE[0])
                    used_marks.add(s.mark)

    def _retag_groups(self) -> None:
        """给每组算显示名：用文件名原样；重名的才补父目录区分。

        以前会先剥掉所有文件名的公共前缀（"2026-05-12_flight" 之类），
        省了宽度却把名字弄成了半截；现在照原名显示，只有真重名
        （a/d/x.csv 与 b/d/x.csv）才加"（父目录）"和后缀编号。
        """
        base = [g.short for g in self._groups]
        dup = {b for b in base if base.count(b) > 1}
        used: set[str] = set()
        for g, b in zip(self._groups, base):
            tag = b
            if b in dup:
                parent = os.path.basename(os.path.dirname(g.path)) or "?"
                tag = f"{b}（{parent}）"
            while tag in used:            # 父目录也重名（a/d/x.csv 与 b/d/x.csv）
                i = 2
                while f"{tag} {i}" in used:
                    i += 1
                tag = f"{tag} {i}"
            used.add(tag)
            g.tag = tag

    def remove_group(self, uid: str) -> None:
        self._record_undo()
        self._groups = [g for g in self._groups if g.uid != uid]
        alive = {s.key for g in self._groups for s in g.series}
        self._hl_key = None
        self._retag_groups()
        for a in self.areas():
            a.set_groups(self._groups)
            for sp in a.subplots:
                sp.visible &= alive
                sp.hidden_keys &= alive
                sp.indep_keys &= alive          # 失效曲线的独立轴标记一并清掉
                sp.refresh()
            # 真值模式按 area 存，键是曲线 key；失效 key 不清理会让底栏
            # 「N 条设了真值」分子 > 分母（与 apply_curve_config 的对照清理一致）
            for key in [k for k in a.truth_modes if k not in alive]:
                a.truth_modes.pop(key, None)
        self._rebuild_tree()
        self._refresh_files()
        if not self._groups:
            for a in self.areas():
                for sp in a.subplots:
                    sp.visible.clear()
                    sp.hidden_keys.clear()
                    sp.canvas.clear_data()
                    sp.canvas.set_x_axis("index", "序号")

    def clear_all(self) -> None:
        """清空整个工作区（数据、色板、所有子图）。"""
        self._groups.clear()
        self._color_of.clear()          # 清空后重新开始分配，避免色号越用越偏
        self._hl_key = None
        for a in self.areas():
            a.set_groups([])
            a.truth_modes.clear()               # 清空工作区时真值/独立轴状态一并归零
            for sp in a.subplots:
                sp.visible.clear()
                sp.hidden_keys.clear()
                sp.indep_keys.clear()
                sp.canvas.clear_data()
                sp.canvas.set_x_axis("index", "序号")
        self.tree.clear()
        self.btn_fold.setEnabled(False)
        self._readout.setText("—")
        self.setWindowTitle(APP_TITLE)
        self._refresh_files()
        self._mark_dirty()
        self._flash("工作区已清空", 4000)

    def _rebuild_tree(self) -> None:
        """树上的勾选状态始终等于「当前活动子图」的可见集合。"""
        self._tree_rebuilding = True
        self._tree_rebuild_until = time.monotonic() + 0.15
        sp = self.subplot()
        vis = sp.visible if sp is not None else set()
        self._syncing = True
        try:
            self.tree.clear()
            for g in self._groups:
                arrow = "▸" if self._ws_folded else "▾"
                top = QTreeWidgetItem([i18n.t(f"{arrow} {g.tag}  ({len(g.series)} 列)")])
                top.setFlags(top.flags() & ~Qt.ItemIsUserCheckable)
                top.setData(0, Qt.UserRole, ("group", g.uid))
                top.setToolTip(0, f"{g.path}\n双击展开/收起该组")
                f = top.font(0)
                f.setBold(True)
                top.setFont(0, f)
                top.setToolTip(0, f"{g.path}\nX 轴：{group_x_label(g)}\n"
                                   "右键可改 X 轴数据列；双击展开/收起")
                self.tree.addTopLevelItem(top)
                # 不单列"X 轴数据列"提示行：直接把被选作 X 轴的那一列图标
                # 画成"色块 + X"，标记不显眼但一眼能认出来。
                if g.x_col == X_INDEX:
                    x_idx = None
                elif getattr(g, "x_col", X_AUTO) in ("", X_AUTO):
                    x_idx = g.x_idx
                else:
                    x_idx = next((i for i, n in g.x_any if n == g.x_col), None)
                for s in g.series:
                    ch = QTreeWidgetItem([s.name])
                    ch.setFlags(ch.flags() | Qt.ItemIsUserCheckable)
                    ch.setData(0, Qt.UserRole, ("series", s.key))
                    ch.setCheckState(0, Qt.Checked if s.key in vis else Qt.Unchecked)
                    ch.setToolTip(
                        0,
                        f"{len(s)} 点，范围 {s.lo:.6g} ~ {s.hi:.6g}",
                    )
                    pm = QPixmap(14, 14)
                    pm.fill(QColor(s.color))
                    if s.idx == x_idx:
                        # 不画 X（像"这列有问题"），画一个迷你坐标轴：横线+竖线+两个箭头
                        painter = QPainter(pm)
                        painter.setRenderHint(QPainter.Antialiasing)
                        light = QColor(s.color).lightness() > 150
                        pen = QPen(QColor("#111111" if light else "#ffffff"), 1.6)
                        pen.setCapStyle(Qt.RoundCap)
                        painter.setPen(pen)
                        painter.drawLine(3, 11, 3, 3)
                        painter.drawLine(3, 11, 11, 11)
                        painter.drawLine(3, 3, 1, 6)
                        painter.drawLine(3, 3, 5, 6)
                        painter.drawLine(11, 11, 8, 9)
                        painter.drawLine(11, 11, 8, 13)
                        painter.end()
                        ch.setToolTip(0, ch.toolTip(0) + "\n当前用作 X 轴（右键组名可改）")
                    ch.setIcon(0, QIcon(pm))
                    top.addChild(ch)
                top.setExpanded(not self._ws_folded)
        finally:
            self._syncing = False
        self.btn_fold.setEnabled(bool(self._groups))
        self._apply_filter(self.filter.text())
        self._tree_rebuilding = False

    def _group_by_uid(self, uid: str):
        return next((g for g in self._groups if g.uid == uid), None)

    def _ask_group_x(self, uid: str) -> None:
        """改某份数据的统一横轴（列表与「设置横轴」同形：可搜索 + 滚动）。"""
        g = self._group_by_uid(uid)
        if g is None:
            return
        items = group_x_choices(g)
        dlg = AxisDialog(items, getattr(g, "x_col", X_AUTO), self)
        dlg.setWindowTitle(f"X 轴数据列 — {g.tag}")
        if dlg.exec() == QDialog.Accepted:
            self._set_group_x(uid, dlg.selected)

    def _set_group_x(self, uid: str, sel: str) -> None:
        """设定某份数据的统一横轴，并让**没自定义横轴**的子图跟着换。"""
        g = self._group_by_uid(uid)
        if g is None or not set_group_x(g, sel):
            return
        if sel == X_AUTO:
            self._flash(f"{g.tag}：横轴恢复为自动时间列", 5000)
        else:
            self._flash(f"{g.tag}：横轴 = {group_x_label(g)}"
                        + ("（北京时间，按 hh:mm:ss 显示）" if _is_bj_time_col(sel) else ""),
                        5000)
        for a in self.areas():
            if g not in a._groups:
                continue
            # 只重切"跟随自动"的格子；自定义横轴的格子原样不动
            for sp in a.subplots:
                if sp.x_sel == X_AUTO:
                    sp.refresh()
            a.rescale_ab()          # 换了横轴单位，A/B 要按新轴重设
        self._rebuild_tree()

    def _on_group_fold_changed(self, item: QTreeWidgetItem) -> None:
        """展开/折叠后更新组名前的三角形（用文字，不占缩进）。"""
        data = item.data(0, Qt.UserRole)
        if not data or data[0] != "group":
            return
        g = self._group_by_uid(data[1])
        if g is None:
            return
        arrow = "▾" if item.isExpanded() else "▸"
        item.setText(0, i18n.t(f"{arrow} {g.tag}  ({len(g.series)} 列)"))

    def _toggle_fold_all(self) -> None:
        """一键折叠 / 展开工作区里所有文件分组。"""
        self._ws_folded = not self._ws_folded
        # 动态设的文本要过 i18n.t()：否则 Show 过滤器之后才触发的折叠切换
        # 会把按钮文字写回中文，英文态残留（同树 item tooltip 的成因）。
        self.btn_fold.setText(i18n.t("全部展开" if self._ws_folded else "全部折叠"))
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(not self._ws_folded)

    def _apply_filter(self, text: str) -> None:
        key = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            shown = 0
            for j in range(top.childCount()):
                ch = top.child(j)
                hide = bool(key) and key not in ch.text(0).lower()
                ch.setHidden(hide)
                shown += 0 if hide else 1
            top.setHidden(shown == 0)

    def _on_tree_changed(self, item: QTreeWidgetItem, _col: int) -> None:
        if self._syncing:
            return
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        sp = self.subplot()
        if sp is None:
            return
        kind, ident = data
        if kind != "series":
            return
        win = self.window()
        # 树重建后的程序性 itemChanged 不记撤销；用户操作不受时间窗影响。
        if time.monotonic() >= getattr(win, "_tree_rebuild_until", 0.0):
            if hasattr(win, "_record_undo"):
                win._record_undo()
        self._syncing = True
        try:
            if item.checkState(0) == Qt.Checked:
                sp.visible.add(ident)
                # 加进来的曲线如果形状和本格已有的撞了，先让它空出一个位置
                sp._ensure_mark(ident)
            else:
                sp.visible.discard(ident)
        finally:
            self._syncing = False
        # 勾选状态已经在树上改好了，refresh 引发的 changed 不必再把整棵树重建
        self._tree_dirty = True
        try:
            sp.refresh_later()
        finally:
            self._tree_dirty = False
        # 刚点过树（在绘图区以外）→ 高亮已被收起。这一下改的正是这格的
        # 内容，把它亮回来算是动作反馈，也知道曲线画去了哪里。
        a = self.area()
        if a is not None:
            a._ab_update()       # 加/减曲线后底栏统计必须跟着变
            if sp is a.active and not a._glow:
                a.set_active(sp)

    def _on_tree_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, Qt.UserRole)
        if not data or data[0] != "series":
            return
        key = data[1]
        self._hl_key = None if key == self._hl_key else key
        sp = self.subplot()
        self._hl_owner = sp
        if sp is not None:
            sp.canvas.set_highlight(self._hl_key)
        self._flash(f"高亮：{item.text(0)}（再双击取消）" if self._hl_key else "", 2500)

    def _build_tree_menu(self, pos) -> QMenu | None:
        """工作区右键菜单（构建与弹出分开：测试可以只建菜单、不弹模态框）。"""
        item = self.tree.itemAt(pos)
        data = item.data(0, Qt.UserRole) if item is not None else None
        if item is not None and data and data[0] == "series":
            return None
        menu = QMenu(self)
        if item is None:
            menu.addAction("清空整个工作区…", self._ask_clear_all)
            return menu
        if data and data[0] == "group":
            g = self._group_by_uid(data[1])
            menu.addAction("重新载入该文件", lambda: self.reload_group(g))
            menu.addAction("自定义数据…", lambda: self.open_derived_dialog(g))
            menu.addAction("设置 X 轴数据列…", lambda: self._ask_group_x(data[1]))
            menu.addAction("从工作区移除该文件", lambda: self.remove_group(data[1]))
            act = menu.addAction("恢复为自动时间列",
                                 lambda: self._set_group_x(data[1], X_AUTO))
            act.setEnabled(g is not None and getattr(g, "x_col", X_AUTO) != X_AUTO)
            return menu
        return menu

    def _ask_clear_all(self) -> None:
        if QMessageBox.question(
            self, "清空工作区", "移除全部已载入的数据？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes:
            self._record_undo()
            self.clear_all()

    def _on_tree_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        data = item.data(0, Qt.UserRole) if item is not None else None
        if data and data[0] == "series":
            # 右键曲线直接弹样式窗（原来还要多点一次菜单项）
            self._edit_curve_style(data[1])
            return
        menu = self._build_tree_menu(pos)
        if menu is None:
            return
        act = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if act is not None and act.text() == "清空整个工作区…":
            self._ask_clear_all()

    def _edit_curve_style(self, key: str) -> None:
        """改一条曲线的颜色/线型/数据点形状。Series 是全局共享的，改完全部绘图区一起刷新。"""
        s = next((s for g in self._groups for s in g.series if s.key == key), None)
        if s is None:
            return
        dlg = CurveStyleDialog(s.name, s.color, s.lstyle, self, mark=s.mark)
        if dlg.exec() != QDialog.Accepted:
            return
        s.color, s.lstyle = dlg.result_style()
        s.mark = dlg.result_mark()
        # 签名里带颜色/线型，refresh 会自动重喂这几条；别的曲线不受影响
        for a in self.areas():
            for sp in a.subplots:
                if key in sp.visible:
                    sp.refresh()
        self._rebuild_tree()      # 树上那一格的颜色图标跟着换

    def _series_ref_of_key(self, key: str):
        for g in self._groups:
            for s in g.series:
                if s.key == key:
                    return [os.path.abspath(g.path), s.name]
        return None

    def _key_for_ref(self, ref):
        try:
            path, name = ref[0], ref[1]
        except (TypeError, IndexError):
            return None
        ap = os.path.abspath(str(path))
        for g in self._groups:
            if os.path.abspath(g.path) == ap:
                s = next((s for s in g.series if s.name == name), None)
                if s is not None:
                    return s.key
        return None
