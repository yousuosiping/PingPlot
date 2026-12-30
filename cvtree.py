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
import re
import time
import cvprof

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QMenu,
                               QMessageBox, QTreeWidgetItem)

import cvi18n as i18n
import cvmodel
import cvtheme
from cvapp import APP_TITLE
from cvdialogs import (AxisDialog, CurveStyleDialog, RenameColumnsDialog,
                       RenameDialog)
from cvmodel import (X_AUTO, X_INDEX, _MARK_CYCLE, _is_bj_time_col,
                     group_x_choices, group_x_label, set_group_x)

# ---------------------------------------------------------------- 主题色（会刷新）
_TOK = cvtheme.current_tokens()
PALETTE: list[str] = _TOK["PALETTE"]


cvtheme.watch_tokens(globals(), ("PALETTE",))


class TreeControllerMixin:
    """工作区树相关方法（由 MainWindow 继承，self 就是主窗口）。"""

    def _alive(self, key: str) -> bool:
        return any(s.key == key for g in self._groups for s in g.series)

    def _next_uid(self) -> str:
        self._uid += 1
        return f"g{self._uid}"

    def _assign_colors(self) -> None:
        """给曲线分配颜色，顺手补上默认标记形状（两条一起区分"这是哪条"）。

        配色按数据组轮转：新组从游标处接着排，并避开已有组的起始色；组内
        按曲线顺序依次取调色板下一位。因此导入多份同结构文件时，每个组的
        颜色顺序不同，同名列在不同组里也能一眼分开。分配过的颜色记在
        g.color_of 里，后续刷新/新增派生列/改颜色都只补不改。
        """
        pal = list(PALETTE) or ["#d93b3b"]
        n = len(pal)
        cursor = int(getattr(self, "_color_cursor", 0)) % n
        global_used = set()
        for g in self._groups:
            cmap = getattr(g, "color_of", None)
            if isinstance(cmap, dict):
                global_used.update(cmap.values())
        for g in self._groups:
            cmap = getattr(g, "color_of", None)
            if not isinstance(cmap, dict):
                cmap = {}
                g.color_of = cmap
            if not cmap:
                # 新数据组：选一个不与现有组重复的起始色位，接着游标排
                starts = {int(getattr(x, "color_offset", 0)) % n
                          for x in self._groups
                          if x is not g and getattr(x, "color_of", None)}
                start = cursor
                while start in starts and len(starts) < n:
                    start = (start + 1) % n
                g.color_offset = start
                for j, s in enumerate(g.series):
                    col = pal[(start + j) % n]
                    cmap[s.name.lower()] = col
                    global_used.add(col)
                cursor = (start + max(1, len(g.series))) % n
            else:
                # 已有组（新增派生列、改名等）：只给没记账的列补色。
                # 先找全工作区都没用过的色，实在没有才只看本组不重样。
                used = set(cmap.values())
                start = int(getattr(g, "color_offset", 0)) % n
                for s in g.series:
                    k = s.name.lower()
                    if k not in cmap:
                        pick = next((pal[(start + j) % n] for j in range(n)
                                     if pal[(start + j) % n] not in global_used),
                                    None)
                        if pick is None:
                            pick = next((pal[(start + j) % n] for j in range(n)
                                         if pal[(start + j) % n] not in used), None)
                        if pick is None:
                            pick = pal[(start + len(cmap)) % n]
                        cmap[k] = pick
                        used.add(pick)
                        global_used.add(pick)
            # 同一份数据里形状不重样；用户改过的颜色/形状一律不动，只补空的
            used_marks = {s.mark for s in g.series if s.mark}
            for s in g.series:
                k = s.name.lower()
                s.color = cmap[k]
                if not s.mark:
                    s.mark = next((m for m in _MARK_CYCLE if m not in used_marks),
                                  _MARK_CYCLE[0])
                    used_marks.add(s.mark)
                # 兼容旧记账：保留一份按列名的最后颜色，主题换算等旧路径仍读它
                self._color_of[k] = s.color
        self._color_cursor = cursor

    def _retag_groups(self) -> None:
        """给每组算显示名：用文件名原样；重名的才补父目录区分。

        以前会先剥掉所有文件名的公共前缀（"2026-05-12_flight" 之类），
        省了宽度却把名字弄成了半截；现在照原名显示，只有真重名
        （a/d/x.csv 与 b/d/x.csv）才加"（父目录）"和后缀编号。

        用户手改过的名字（``tag_custom``）原样保留，并先占位——自动名
        绕开它们，否则新加一个同名文件就把用户的名字挤成"x 2"。
        """
        base = [g.short for g in self._groups]
        dup = {b for b in base if base.count(b) > 1}
        used: set[str] = {g.tag_custom for g in self._groups if g.tag_custom}
        for g, b in zip(self._groups, base):
            if g.tag_custom:
                g.tag = g.tag_custom
                continue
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

    # -- 重命名（只改显示名，不动原始文件）-----------------------------
    def _ask_rename_group(self, uid: str) -> None:
        """改数据组的显示名。文件名、路径、数据都不动。"""
        g = self._group_by_uid(uid)
        if g is None:
            return
        dlg = RenameDialog(g.tag_custom or g.tag, "dlg.rename.window",
                           "dlg.rename.label", self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.rename_group(g, dlg.value())

    def rename_group(self, g, name: str) -> bool:
        """落地组改名：清成空串等于恢复自动命名。"""
        name = (name or "").strip()
        if not name or name == (g.tag_custom or g.tag):
            return False
        self._record_undo()
        g.tag_custom = "" if name == g.short else name
        self._retag_groups()
        for a in self.areas():
            for sp in a.subplots:
                sp.refresh()          # 图例里带组名（多数据源叠图时）
        self._rebuild_tree()
        self._refresh_files()
        self._mark_dirty()
        self._remember_renames()
        self._flash(i18n.tr("status.rename_group", name=g.tag), 6000)
        return True

    def _ask_rename_columns(self, uid: str) -> None:
        g = self._group_by_uid(uid)
        if g is None:
            return
        if not g.header:
            return
        dlg = RenameColumnsDialog(g, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.rename_columns(g, dlg.names())

    def rename_columns(self, g, names: list[str]) -> bool:
        """落地列改名：先改数据组，再把窗口层按列名存的东西一起搬过去。"""
        old = list(g.header)
        want = [re.sub(r"\s+", " ", str(n or "")).strip() for n in names]
        if not cvmodel.can_rename(g, want):
            return False
        self._record_undo()          # 撤销点必须记在改之前，否则撤销回去还是新名
        cvmodel.apply_headers(g, want)
        mapping = {o: n for o, n in zip(old, g.header) if o != n}
        self._sweep_rename_refs(g, mapping)
        for a in self.areas():
            a.set_groups(self._groups)
            for sp in a.subplots:
                sp.refresh()
        self._rebuild_tree()
        self._refresh_files()
        self._mark_dirty()
        self._remember_renames()
        self._flash(i18n.tr("status.rename_cols", n=len(mapping)), 6000)
        return True

    def _sweep_rename_refs(self, g, mapping: dict[str, str]) -> None:
        """把"窗口层按列名存"的引用一起搬到新名字上。

        数据组内部（header/series/统一横轴/表达式/候选轴）由
        ``cvmodel.apply_headers`` 负责；这里管子图的横轴选择、3D 行配置、
        派生绘图区的来源列、筛选规则，以及自动配色按列名记的那本账——
        漏一处就是"改完名颜色变了 / 3D 曲线空了 / 筛选没在筛"。
        """
        if not mapping:
            return

        def conv(name):
            """带日期后缀的标签（Time（日期））也要跟着列改名走。"""
            if not isinstance(name, str) or not name:
                return name
            for o, n in mapping.items():
                hit = cvmodel._relabel(name, o, n)
                if hit != name:
                    return hit
            return name

        # 1) 自动配色按"列名小写"记账：不搬的话改名后颜色会重抽一遍。
        #    每组有自己的配色账本；全局 _color_of 是兼容旧路径的汇总账。
        cmap = getattr(g, "color_of", None)
        if isinstance(cmap, dict):
            for o, n in mapping.items():
                if o.lower() in cmap:
                    cmap[n.lower()] = cmap.pop(o.lower())
        for o, n in mapping.items():
            if o.lower() in self._color_of:
                self._color_of[n.lower()] = self._color_of.pop(o.lower())
        # 2) 各子图的横轴选择、3D 行配置、派生绘图区来源列
        #    收起的子图（_parked）也要搬，恢复布局后不能还指着旧列名；
        #    筛选依据横轴 _filter_x_sel 同样是按列名/带后缀标签存的。
        for a in self.areas():
            if isinstance(getattr(a, "derived", None), dict):
                a.derived["x"] = conv(a.derived.get("x") or "")
            if isinstance(getattr(a, "_filter_x_sel", None), str):
                a._filter_x_sel = conv(a._filter_x_sel)
            for sp in list(a.subplots) + list(getattr(a, "_parked", []) or []):
                sp.x_sel = conv(sp.x_sel)
                for r in getattr(sp, "_3d_rows", []) or []:
                    r.x, r.y, r.z = conv(r.x), conv(r.y), conv(r.z)
                if getattr(sp, "_3d_cols", None):
                    sp._3d_cols = tuple(conv(c) for c in sp._3d_cols)
        # 3) 筛选规则（跨绘图区共享，改一次就够）。规则是 FilterRule 数据类，
        #    但工程/自测里也见过 dict 形态，两种都认。
        _ap = os.path.abspath(g.path)
        for rule in self._shared_marks.filter_rules:
            col = getattr(rule, "col", None)
            if isinstance(col, str):
                rule.col = conv(col)
            elif isinstance(rule, dict) and isinstance(rule.get("col"), str):
                rule["col"] = conv(rule["col"])
            by_group = getattr(rule, "by_group", None)
            if isinstance(by_group, dict):
                for key, val in list(by_group.items()):
                    if os.path.abspath(str(key)) == _ap:
                        by_group[key] = conv(str(val))
        # 4) 标记的定位条件也是按列名引用的，漏掉的话改名后仍指向旧列名，
        #    重开条件框就找不到那一列了
        for ev in self._shared_marks.events:
            cond = ev.get("cond") if isinstance(ev, dict) else None
            if isinstance(cond, dict) and isinstance(cond.get("col"), str):
                cond["col"] = conv(cond["col"])

    def remove_group(self, uid: str) -> None:
        self._record_undo()
        self._groups = [g for g in self._groups if g.uid != uid]
        alive = {s.key for g in self._groups for s in g.series}
        self._retag_groups()
        for a in self.areas():
            # 先把失效曲线从各格的可见集合里摘掉，再统一 set_groups 刷一次。
            # 原先 set_groups 里每格刷一遍、循环里又刷一遍，双倍开销；换了数据源
            # 还会把所有曲线签名作废重切。大文件多子图时移除一组要卡 1~2 秒。
            for sp in a.subplots:
                sp.visible &= alive
                sp.hidden_keys &= alive
                sp.indep_keys &= alive          # 失效曲线的独立轴标记一并清掉
            a.set_groups(self._groups)
            # 参考值模式按 area 存，键是曲线 key；失效 key 不清理会让底栏
            # 「N 条设了参考值」分子 > 分母（与 apply_curve_config 的对照清理一致）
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
                    sp.canvas.set_x_axis("index", i18n.tr("x.index_label"))

    def clear_all(self) -> None:
        """清空整个工作区（数据、色板、所有子图）。"""
        self._groups.clear()
        self._color_of.clear()          # 清空后重新开始分配，避免色号越用越偏
        self._color_cursor = 0
        for a in self.areas():
            a.set_groups([])
            a.truth_modes.clear()               # 清空工作区时参考值/独立轴状态一并归零
            for sp in a.subplots:
                sp.visible.clear()
                sp.hidden_keys.clear()
                sp.indep_keys.clear()
                sp.set_titles("", "", "")   # 工作区清空：标题一并归零
                sp.canvas.clear_data()
                sp.canvas.set_x_axis("index", i18n.tr("x.index_label"))
        self.tree.clear()
        self._sync_sticky()         # 清空后顶边那行组名不能还留着
        self.btn_fold.setEnabled(False)
        self._readout.setText("—")
        self.setWindowTitle(APP_TITLE)
        self._refresh_files()
        self._mark_dirty()
        self._flash(i18n.tr("tree.cleared"), 4000)

    def _rebuild_tree(self) -> None:
        """树上的勾选状态始终等于「当前活动子图」的可见集合。"""
        self._tree_rebuilding = True
        self._tree_rebuild_until = time.monotonic() + 0.15
        sp = self.subplot()
        vis = sp.visible if sp is not None else set()
        self._syncing = True
        try:
            # 重建前先把"哪些分组是收起的"取回来：树的 item 全部作废，
            # 光靠 _ws_folded 这个全局开关会把用户单独收起的几组一起展开。
            shut = set(getattr(self, "_ws_shut", set()))
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                data = it.data(0, Qt.UserRole)
                if data and data[0] == "group" and not it.isExpanded():
                    shut.add(data[1])
            self._ws_shut = shut
            self.tree.clear()
            for g in self._groups:
                folded = g.uid in shut
                arrow = "▸" if folded else "▾"
                top = QTreeWidgetItem([i18n.tr("tree.group", arrow=arrow, tag=g.tag,
                                               n=len(g.series))])
                top.setFlags(top.flags() & ~Qt.ItemIsUserCheckable)
                top.setData(0, Qt.UserRole, ("group", g.uid))
                top.setToolTip(0, i18n.tr("tree.group_tip", path=g.path))
                f = top.font(0)
                f.setBold(True)
                top.setFont(0, f)
                top.setToolTip(0, i18n.tr("tree.group_x_tip", path=g.path,
                                           x=group_x_label(g)))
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
                    ch.setToolTip(0, i18n.tr("tree.series_tip", n=len(s),
                                              lo=f"{s.lo:.6g}", hi=f"{s.hi:.6g}"))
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
                        ch.setToolTip(0, ch.toolTip(0) + i18n.tr("tree.x_mark_tip"))
                    ch.setIcon(0, QIcon(pm))
                    top.addChild(ch)
                top.setExpanded(not folded)
        finally:
            self._syncing = False
        self.btn_fold.setEnabled(bool(self._groups))
        self._apply_filter(self.filter.text())
        self._tree_rebuilding = False
        self._sync_sticky()

    # -- 组名行吸顶 ----------------------------------------------------
    def _sync_sticky(self, *_a) -> None:
        """重算"哪一个组名行该钉在视口顶边"（滚动/折叠/重建/过滤后都要来一次）。"""
        st = getattr(self, "sticky", None)
        if st is not None:
            st.sync()

    def _jump_to_group(self, uid: str) -> None:
        """点组名条：展开该组并滚到视野顶部（再点一次就把它收起/展开切换）。"""
        tre = getattr(self, "tree", None)
        if tre is None:
            return
        for i in range(tre.topLevelItemCount()):
            it = tre.topLevelItem(i)
            data = it.data(0, Qt.UserRole)
            if not (data and data[0] == "group" and data[1] == uid):
                continue
            it.setExpanded(True)            # 收起状态下点组名，期望是"给我看这组的数据"
            tre.setCurrentItem(it)
            tre.scrollToItem(it, QAbstractItemView.PositionAtTop)
            self._sync_sticky()
            return

    def _group_by_uid(self, uid: str):
        return next((g for g in self._groups if g.uid == uid), None)

    def _ask_group_x(self, uid: str) -> None:
        """改某份数据的统一横轴（列表与「设置横轴」同形：可搜索 + 滚动）。"""
        g = self._group_by_uid(uid)
        if g is None:
            return
        items = group_x_choices(g)
        dlg = AxisDialog(items, getattr(g, "x_col", X_AUTO), self)
        dlg.setWindowTitle(i18n.tr("tree.x_axis_title", tag=g.tag))
        if dlg.exec() == QDialog.Accepted:
            self._set_group_x(uid, dlg.selected)

    def _set_group_x(self, uid: str, sel: str) -> None:
        """设定某份数据的统一横轴，并让**没自定义横轴**的子图跟着换。"""
        g = self._group_by_uid(uid)
        if g is None or not set_group_x(g, sel):
            return
        if sel == X_AUTO:
            self._flash(i18n.tr("tree.x_auto_restored", tag=g.tag), 5000)
        else:
            key = ("tree.x_set_bj" if _is_bj_time_col(sel) else "tree.x_set")
            self._flash(i18n.tr(key, tag=g.tag, label=group_x_label(g)), 5000)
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
        # 记进"收起的分组"：树下一次重建（勾曲线、切子图、改筛选都会触发）
        # 要照这份记录还原，不能又按全局开关一把展开。
        if not getattr(self, "_ws_shut", None):
            self._ws_shut = set()
        if item.isExpanded():
            self._ws_shut.discard(data[1])
        else:
            self._ws_shut.add(data[1])
        arrow = "▾" if item.isExpanded() else "▸"
        item.setText(0, i18n.tr("tree.group", arrow=arrow, tag=g.tag,
                                     n=len(g.series)))
        self._sync_sticky()

    def _toggle_fold_all(self) -> None:
        """一键折叠 / 展开工作区里所有文件分组。"""
        self._ws_folded = not self._ws_folded
        # 全局开关也写进逐组记录：否则下一次树重建（点曲线、切子图）又按
        # "没记录 = 展开"把刚折叠的一整片重新铺开。
        if self._ws_folded:
            self._ws_shut = {g.uid for g in self._groups}
        else:
            self._ws_shut.clear()
        # 折叠态文字按当前语言现取现渲染（切语言后首次点按即生效）。
        # P4 后走稳定 key 通道；旧 i18n.t()/show 扫树机制已删除。
        self.btn_fold.setText(i18n.tr("tree.expand_all" if self._ws_folded
                                       else "tree.collapse_all"))
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(not self._ws_folded)
        self._sync_sticky()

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
        self._sync_sticky()

    @cvprof.timed('_on_tree_changed')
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

    def _on_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        """单击组名行：展开/折叠该组；数据列行不接管（留给勾选）。"""
        data = item.data(0, Qt.UserRole)
        if not data or data[0] != "group":
            return
        item.setExpanded(not item.isExpanded())

    def _on_subplot_clicked(self, sp) -> None:
        """点子图：工作区树高亮它的数据源组名，并滚到该组的数据列。

        连接顺序见 cvplot：set_active 先切活动格并重建树，这里再定位。
        空白子图（没有画着任何曲线）不碰工作区树——它的"数据源"只是
        ``data_source_of`` 回退到的第一组，拿去定位/展开会莫名其妙改变
        别组的展开折叠状态；只切活动格即可。
        """
        tre = getattr(self, "tree", None)
        if tre is None or sp is None:
            return
        has_data = False
        try:
            has_data = bool(sp.canvas.visible_keys())
        except Exception:               # noqa: BLE001  兜底：取不到就按可见集合算
            has_data = bool(getattr(sp, "visible", None))
        if not has_data and getattr(sp, "_in_3d", False):
            has_data = bool(getattr(sp, "_3d_curves", None))
        if not has_data:
            return
        area = getattr(sp, "owner_area", None)
        g = area.data_source_of(sp) if area is not None else None
        if g is None:
            return
        top = None
        for i in range(tre.topLevelItemCount()):
            it = tre.topLevelItem(i)
            data = it.data(0, Qt.UserRole)
            if data and data[0] == "group" and data[1] == g.uid:
                top = it
                break
        if top is None:
            return
        if not top.isExpanded():
            top.setExpanded(True)       # 收起状态下点子图，期望能看到数据列
        tre.setCurrentItem(top)         # 组名行走选中态 = 高亮
        tre.scrollToItem(top, QAbstractItemView.PositionAtTop)
        self._sync_sticky()

    def _build_tree_menu(self, pos) -> QMenu | None:
        """工作区右键菜单（构建与弹出分开：测试可以只建菜单、不弹模态框）。"""
        item = self.tree.itemAt(pos)
        data = item.data(0, Qt.UserRole) if item is not None else None
        if item is not None and data and data[0] == "series":
            return None
        menu = QMenu(self)
        if item is None:
            menu.addAction(i18n.tr("tree.menu.clear"), self._ask_clear_all)
            return menu
        if data and data[0] == "group":
            g = self._group_by_uid(data[1])
            menu.addAction(i18n.tr("tree.menu.rename_group"),
                           lambda: self._ask_rename_group(data[1]))
            menu.addAction(i18n.tr("tree.menu.rename_cols"),
                           lambda: self._ask_rename_columns(data[1]))
            menu.addSeparator()
            menu.addAction(i18n.tr("tree.menu.reload"), lambda: self.reload_group(g))
            menu.addAction(i18n.tr("tree.menu.apply_settings"),
                           lambda: self.apply_settings_to_group(g))
            menu.addAction(i18n.tr("tree.menu.derived"), lambda: self.open_derived_dialog(g))
            menu.addAction(i18n.tr("tree.menu.set_x"), lambda: self._ask_group_x(data[1]))
            menu.addAction(i18n.tr("tree.menu.remove"), lambda: self.remove_group(data[1]))
            act = menu.addAction(i18n.tr("tree.menu.auto_x"),
                                 lambda: self._set_group_x(data[1], X_AUTO))
            act.setEnabled(g is not None and getattr(g, "x_col", X_AUTO) != X_AUTO)
            return menu
        return menu

    def _ask_clear_all(self) -> None:
        if QMessageBox.question(
            self, i18n.tr("tree.clear_title"), i18n.tr("tree.clear_ask"),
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
        if act is not None and act.text() == i18n.tr("tree.menu.clear"):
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
        owner = next((g for g in self._groups for x in g.series if x is s), None)
        cmap = getattr(owner, "color_of", None) if owner is not None else None
        if isinstance(cmap, dict) and s.color:
            cmap[s.name.lower()] = s.color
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
