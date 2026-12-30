# -*- coding: utf-8 -*-
"""工程存取层：.cvproj 的序列化/反序列化（含窗口状态、子图样式、派生列重建）。

阶段 D 拆分第十刀（MainWindow → mixin）。这一层只做"内存 ↔ JSON 文件"的搬运：
``_project_dict()`` 把当前工作区摊平成可存盘的字典（+ 版本号），
``_apply_project()`` 再按版本逐级还原；两者之间夹着路径重定位、列选择恢复、
派生列重算等修补。不碰界面控件构建，也不碰绘图区内部。

方法体从 curveview.py 原样搬来，仍以 ``self`` 访问主窗口状态，由 MainWindow
继承；``win.save_project()/load_project()`` 等调用点全部照旧。

两处必须改写的地方（拆分时才出现）：
  * ``_replace_paths`` 是 staticmethod 且自我递归，类名由 ``MainWindow``
    改成 ``ProjectStoreMixin``；
  * ``_remove_recovery()`` 原先是 curveview 的模块函数，这里改调
    ``cvconfig.remove_recovery()``——否则 cvproject 反向 import curveview 会成环。
"""
from __future__ import annotations

import json
import os
import cvi18n as i18n
from dataclasses import asdict, fields
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtWidgets import QApplication, QFileDialog

import cvconfig
from cvdialogs import FilterRule, SpectrumOptions, _dedupe_rules
import cvmodel
from cvmodel import X_AUTO, Curve3DRow, PlotStyle

if TYPE_CHECKING:      # 只在类型注解里出现，运行时不导入，避免循环依赖
    from cvplot import PlotArea


def project_files(path: str) -> list[str]:
    """只读工程里记录的数据文件清单（不载入、不弹框、不改任何状态）。

    给命令行报错用：``load_project()`` 只回一个 False，命令行那边分不清是
    "工程文件本身坏了"还是"工程好着、但它引用的数据搬走了"。后者要能列出
    具体是哪几个文件，否则用户只知道"载入失败"，无从下手。
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    return [str(p) for p in (data.get("files") or []) if p]


class ProjectStoreMixin:
    """工程存取相关方法（由 MainWindow 继承，self 就是主窗口）。"""

    def _style_kw(self, d) -> dict:
        """工程文件里的样式字典 → PlotStyle 关键字（忽略未知字段，向前兼容）。"""
        names = {f.name for f in fields(PlotStyle)}
        kw = {k: v for k, v in (d or {}).items() if k in names}
        if getattr(self, "_proj_version", 2) < 2 and "line_width" in kw:
            try:
                kw["line_width"] = float(kw["line_width"]) / 3.0
            except (TypeError, ValueError):
                kw.pop("line_width", None)
        return kw

    def _subplot_dict(self, sp) -> dict:
        (x0, x1), (y0, y1) = sp.canvas.getPlotItem().vb.viewRange()
        return {
            "x": sp.x_sel,
            # 三个标题都要存：标题是"这张图叫什么"，丢了等于白命名
            "title": sp.title_text,
            "x_title": getattr(sp, "x_title", ""),
            "y_title": getattr(sp, "y_title", ""),
            "visible": [r for k in sp.visible
                        if (r := self._series_ref_of_key(k))],
            # 隐藏但仍属于本子图的曲线：不画，但下次开对话框还在表里
            "hidden": [r for k in sp.hidden_keys
                       if (r := self._series_ref_of_key(k))],
            "xrange": [float(x0), float(x1)],
            "yrange": [float(y0), float(y1)],
            "style": asdict(sp.pstyle),
            "indep": [ref for k in sp.indep_keys
                      if (ref := self._series_ref_of_key(k))],
            "annotations": sp.canvas.annotation_state(),
            # 数据提示：key/行号 + 落点坐标。载入时若行号因换筛选失效，
            # 按 x 找回最近的一行（见 Canvas.set_tips）。
            "data_tips": sp.canvas.tip_state(),
            "view": sp.view_mode,
            "stack": bool(sp.stack),
            # 关掉"纵向自动跟随"：横向缩放不再重设纵轴（老工程没有这个键 = 开）
            "auto_yfit": bool(getattr(sp.canvas, "auto_yfit", True)),
            # 取消同步缩放：这格退出联动（老工程没有这个键 = 参与联动）
            "no_sync": bool(getattr(sp, "no_sync_zoom", False)),
            "3d": list(sp._3d_cols) if (sp._in_3d and sp._3d_cols) else None,
            # 逐行配置是唯一真源；"3d" 只留给老版本工程读（新工程两边都写）
            "3d_rows": [asdict(r) for r in getattr(sp, "_3d_rows", [])],
        }

    def _area_dict(self, a: "PlotArea") -> dict:
        truth = []
        for k, mode in a.truth_modes.items():
            ref = self._series_ref_of_key(k)
            if ref:
                truth.append([ref, [mode[0], mode[1]]])
        return {
            "name": a.area_name, "rows": a.rows, "cols": a.cols,
            "row_counts": a.row_counts, "col_counts": a.col_counts,
            "style": asdict(a.default_style),
            # v56：整区一套跨源规则 + 依据数据源 + 计算时的横轴
            "filter": [{"col": r.col, "op": r.op, "v1": r.v1, "v2": r.v2,
                        "on": bool(getattr(r, "on", True))}
                       for r in a.filter_rules],
            "filter_source": a._filter_source_path,
            "filter_x": a._filter_x_sel,
            "ab": {"on": bool(a.ab_on), "mode": a.ab_mode,
                   "a": float(a.ab_a), "b": float(a.ab_b)},
            "bookmarks": [dict(b) for b in a.ab_bookmarks],
            "events": [dict(e) for e in a.event_marks],
            "truth": truth,
            "derived": getattr(a, "derived", None),
            "subplots": [self._subplot_dict(sp) for sp in a.subplots],
            # 收起的子图也要存：恢复布局时原样放回
            "parked": [self._subplot_dict(sp) for sp in a._parked],
            "active": (a.subplots.index(a.active)
                       if a.active in a.subplots else 0),
        }

    @staticmethod
    def _replace_paths(obj, mapping: dict[str, str]):
        """递归把工程 JSON 里的旧绝对路径替换成新路径。"""
        if isinstance(obj, str):
            ap = os.path.normcase(os.path.abspath(obj)) if obj else obj
            return mapping.get(ap, obj)
        if isinstance(obj, list):
            return [ProjectStoreMixin._replace_paths(v, mapping) for v in obj]
        if isinstance(obj, dict):
            return {k: ProjectStoreMixin._replace_paths(v, mapping) for k, v in obj.items()}
        return obj

    def _project_dict(self) -> dict:
        # 逐条曲线的颜色/线型/点形状：键（uid/idx）每次载入都会变，只能按"文件+列名"记
        series = [{"group": os.path.abspath(g.path), "sheet": g.sheet,
                   "name": s.name,
                   "color": s.color, "lstyle": s.lstyle, "mark": s.mark,
                   "legend": s.legend, "xsel": s.xsel}
                  for g in self._groups for s in g.series]
        return {
            "app": "curveview", "version": 3,
            "files": [os.path.abspath(g.path) for g in self._groups],
            # M2：宽表（>200 列）用户选过的列要随工程存下来，否则重新载入时
            # 既弹选择框又丢列选择。列名按**文件里的原名**写（g.header 可能
            # 被用户改过名），否则重新载入时一列都对不上，整份数据会被裁空。
            # 用 list of dict 而非 dict，让 _replace_paths 能随文件搬迁改 path。
            "column_keeps": [
                {"path": os.path.abspath(g.path),
                 "cols": [g.orig_of(c) for c in g.header]}
                for g in self._groups if getattr(g, "kept_columns", None)
            ],
            "series": series,
            # 组名/列名的手改记录：改的只是界面显示，原始文件不动。
            # 工程换台机器打开时名字也跟着走，所以必须存进工程而不是只存偏好。
            "renames": self._rename_records(),
            "derived_exprs": [
                {"group": os.path.abspath(g.path), "sheet": g.sheet,
                 "name": name, "expr": expr}
                for g in self._groups for name, expr in g.exprs],
            "processed": [
                {"group": os.path.abspath(g.path), "sheet": g.sheet, **rec}
                for g in self._groups for rec in g.processed],
            "current": self.tabs.currentIndex(),
            "window": self._window_state(),
            "areas": [self._area_dict(a) for a in self.areas()],
        }

    def _window_state(self) -> dict:
        g = self.geometry()
        return {
            "x": g.x(), "y": g.y(), "w": g.width(), "h": g.height(),
            "max": self.isMaximized(),
            "side": self.side_panel.isVisible(),
            "bottom": self.bottom_panel.isVisible(),
            "hsplit": self._split.sizes(),
            "vsplit": self._vsplit.sizes(),
            "side_split": self._side_vsplit.sizes(),
            "workdir": self._workdir,
        }

    def _apply_window_state(self, st: dict | None) -> None:
        if not isinstance(st, dict):
            return
        try:
            w, h = int(st.get("w", 0)), int(st.get("h", 0))
        except (TypeError, ValueError):
            w = h = 0
        if w >= 480 and h >= 320:
            av = QApplication.primaryScreen().availableGeometry()
            # 尺寸也要收敛：以前只夹位置，偏好里存着换屏前的大窗口（如
            # 3120x1960 落到 3000x2080 屏）时 Qt 会拒绝 resize 并刷警告，
            # 接着布局跟几何不一致，右侧工具条/关闭按钮会被挤出可视区。
            w = max(480, min(w, av.width()))
            h = max(320, min(h, av.height()))
            x = int(st.get("x", av.left() + 40))
            y = int(st.get("y", av.top() + 40))
            # 至少露出 240/160px 找得回窗口；窗口本身比这大时按实际尺寸
            # 往回收，保证整扇窗都落在可用区内。
            x = max(av.left(), min(x, max(av.left(), av.right() - max(240, w))))
            y = max(av.top(), min(y, max(av.top(), av.bottom() - max(160, h))))
            self.resize(w, h)
            self.move(x, y)
        for key, split in (("hsplit", self._split), ("vsplit", self._vsplit),
                           ("side_split", self._side_vsplit)):
            sizes = st.get(key)
            if sizes and len(sizes) == 2:
                split.setSizes([max(0, int(v)) for v in sizes])
        if "side" in st:
            self.act_side.setChecked(bool(st["side"]))
        if "bottom" in st:
            self.act_bottom.setChecked(bool(st["bottom"]))
        if st.get("workdir") and os.path.isdir(st["workdir"]):
            self.set_workdir(st["workdir"])
        if st.get("max"):
            self.showMaximized()

    def _apply_project_renames(self, data: dict) -> None:
        """套用工程里记的组名/列名。

        先把工作区里各组恢复成文件原名，再按工程记录重放——否则上次留在
        偏好里的改名会渗进这个工程（工程没提到某列，就该显示原列名）。
        """
        recs = {}
        legacy: dict[str, dict] = {}
        for rec in data.get("renames") or []:
            if isinstance(rec, dict) and rec.get("path"):
                path = os.path.normcase(os.path.abspath(str(rec["path"])))
                sheet = str(rec.get("sheet") or "")
                recs[(path, sheet)] = rec
                if not sheet:
                    legacy[path] = rec     # 旧工程只有 path，没记工作表
        changed = False
        for g in self._groups:
            cvmodel.reset_renames(g)
            g.tag_custom = ""
            # reset_renames 可能把列名恢复成文件原名：配色账本的键同步对齐
            g.color_of = {s.name.lower(): s.color for s in g.series if s.color}
            norm = os.path.normcase(os.path.abspath(g.path))
            rec = recs.get((norm, g.sheet))
            if rec is None and g.sheet:
                rec = legacy.get(norm)
            rec = rec or {}
            cols = rec.get("columns")
            if isinstance(cols, dict) and cols:
                want = [str(cols.get(h, h)) for h in g.header]
                if cvmodel.apply_headers(g, want):
                    changed = True
                    # 改名不改颜色，但组内配色账本的键要跟着换成新列名
                    g.color_of = {s.name.lower(): s.color for s in g.series
                                  if s.color}
            name = str(rec.get("group") or "").strip()
            if name:
                g.tag_custom = name
                changed = True
        if changed:
            self._retag_groups()
            self._rebuild_tree()

    def _apply_series_styles(self, data: dict) -> None:
        for rec in (data.get("series") or []):
            ap = os.path.abspath(str(rec.get("group", "")))
            sheet = rec.get("sheet")
            for g in self._groups:
                if os.path.abspath(g.path) != ap:
                    continue
                if sheet is not None and str(sheet) != g.sheet:
                    continue
                s = next((s for s in g.series if s.name == rec.get("name")), None)
                if s is not None:
                    cvmodel.apply_series_record(s, rec)
                    cmap = getattr(g, "color_of", None)
                    if isinstance(cmap, dict) and s.color:
                        cmap[s.name.lower()] = s.color

    def save_project(self, path: str | None = None) -> str | None:
        """把文件列表 + 布局 + 数据范围 + AB 区间 + 颜色线型存成工程文件。"""
        if not self._groups:
            self._flash(i18n.tr("proj.no_data"), 5000)
            return None
        if path is None:
            base = os.path.join(self._last_export_dir, "curveview.cvproj.json")
            path, _ = QFileDialog.getSaveFileName(
                self, i18n.tr("proj.save_title"), base, i18n.tr("proj.filter"))
            if not path:
                return None
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._project_dict(), f, ensure_ascii=False, indent=2)
        except OSError as e:
            self._flash(i18n.tr("proj.save_failed", exc=e), 8000)
            return None
        self._project_path = path
        self._last_export_dir = os.path.dirname(path)
        self._dirty = False
        cvconfig.remove_recovery()
        self._flash(i18n.tr("proj.saved", name=os.path.basename(path)), 6000)
        return path

    def _reset_for_project(self) -> None:
        """载入工程前清场：只留一个空绘图区、清掉旧数据。"""
        while self.tabs.count() > 1:
            self.tabs.removeTab(self.tabs.count() - 1)
        self._groups = []
        self._uid = 0
        self._color_of.clear()
        self._color_cursor = 0
        first = self.areas()[0]
        first.set_layout(1, 1, confirm=False)
        first.set_groups([])

    def _apply_subplot_state(self, sp, sd: dict) -> None:
        st = sd.get("style")
        if st:
            sp.set_style(PlotStyle(**self._style_kw(st)))
        x_sel = sd.get("x")
        if x_sel is not None:
            sp.set_x(cvmodel.normalize_xsel(x_sel))
        sp.set_titles(sd.get("title", ""), sd.get("x_title", ""),
                      sd.get("y_title", ""))
        sp.canvas.set_annotations(sd.get("annotations") or [])
        sp.view_mode = sd.get("view") if sd.get("view") in ("raw", "norm") else "raw"
        sp.stack = bool(sd.get("stack"))
        sp.canvas.auto_yfit = bool(sd.get("auto_yfit", True))
        sp.no_sync_zoom = bool(sd.get("no_sync", False))
        sp.indep_keys = {k for k in (self._key_for_ref(r)
                                     for r in sd.get("indep", sd.get("right", []))) if k}
        keys = {self._key_for_ref(r) for r in sd.get("visible", [])}
        sp.visible = {k for k in keys if k}
        hidden = {self._key_for_ref(r) for r in sd.get("hidden", [])}
        sp.hidden_keys = {k for k in hidden if k} - sp.visible
        sp.refresh()
        # 提示必须在曲线喂进来之后再落地：key→数据的映射是 refresh 建的
        sp.canvas.set_tips(sd.get("data_tips") or [])
        d3r = sd.get("3d_rows")
        if d3r:
            # 逐行配置：按字段名过滤，老工程多出来的键不会把构造打挂
            names = {f.name for f in fields(Curve3DRow)}
            rows = [Curve3DRow(**{k: v for k, v in rec.items() if k in names})
                    for rec in d3r if isinstance(rec, dict)]
            if rows:
                # 只在"存盘时正停在 3D 页"才切过去：3D 配置可以来自「更改
                # 曲线」的 3D 标签页，那种情况用户是留在 2D 的
                sp._apply_3d_config(rows, switch=bool(sd.get("3d")))
        else:
            d3 = sd.get("3d")            # 老工程只有三列名，给每组播一行
            if d3 and len(d3) == 3:
                sp._show_3d(str(d3[0]), str(d3[1]), str(d3[2]))
        xr = sd.get("xrange")
        yr = sd.get("yrange")
        # 照快照重放每格视野时临时关掉联动：否则逐格 setXRange 会互相广播，
        # 最后一格的全量范围覆盖掉前面刚恢复好的窗口（多格区复制/载入工程时
        # 尤其明显——2×2 默认布局放大了这个问题）。
        area = getattr(sp, "owner_area", None)
        old_guard = getattr(area, "_link_guard", False) if area is not None else False
        if area is not None:
            area._link_guard = True
        try:
            if xr and len(xr) == 2:
                sp.canvas.getPlotItem().vb.setXRange(float(xr[0]), float(xr[1]),
                                                     padding=0)
            if yr and len(yr) == 2:
                sp.canvas.getPlotItem().vb.setYRange(float(yr[0]), float(yr[1]),
                                                     padding=0)
        except (TypeError, ValueError):
            pass
        finally:
            if area is not None:
                area._link_guard = old_guard

    def _apply_area_dict(self, a, idx: int, ad: dict,
                         write_shared: bool | str = True) -> None:
        """把一份 area 快照落到 ``a`` 上。

        ``write_shared`` 管筛选规则 / 时间点标记 / A-B 书签这三样**全区共享**
        的列表：共享后它们只该被写一次（第一个绘图区），否则撤销重放、载入
        多区工程时会拿每区的旧内容反复覆盖同一份共享表。传 ``"rules"`` 表示
        只写筛选规则（「套用设置到另一个数据源」要改写列名，但不该动标记）。
        """
        write_rules = write_shared is True or write_shared == "rules"
        write_marks = write_shared is True or write_shared == "marks"
        if ad.get("name"):
            a.area_name = ad["name"]
            self.tabs.setTabText(idx, a.area_name)
        rows = int(ad.get("rows", 1))
        cols = int(ad.get("cols", 1))
        rc, cc = ad.get("row_counts"), ad.get("col_counts")
        if rc:
            a.set_row_counts([int(v) for v in rc])
        elif cc:
            a.set_col_counts([int(v) for v in cc])
        else:
            # 撤销/载入是照快照重放，子图状态按索引对应，不能按"保位"重排
            a.set_layout(rows, cols, confirm=False, keep_positions=False)
        st = ad.get("style")
        if st:
            a.apply_style(PlotStyle(**self._style_kw(st)))
        # v56：整区跨源筛选。旧工程 filter_by_src 取第一份非空规则 + 对应源。
        #
        # 顺序有讲究：筛选规则与行掩码**先**算好并下发，然后才重放每格的
        # 子图状态。子图状态里那次 refresh() 就顺手按新掩码切好曲线了；
        # 反过来（先重放状态、再 push 掩码）等于每格切两遍曲线——撤销 27 格
        # 的工程时，这一处就是两百多毫秒里的主要一截。
        recs = ad.get("filter") or []
        src_path = str(ad.get("filter_source") or "")
        by_src = ad.get("filter_by_src") or {}
        if not recs and by_src:
            for path, rs in by_src.items():
                if rs:
                    recs, src_path = rs, path
                    break
        rules = [FilterRule(r.get("col", ""), r.get("op", "between"),
                            float(r.get("v1", 0.0)), float(r.get("v2", 0.0)),
                            on=bool(r.get("on", True)))
                 for r in recs if r.get("col")]
        if not src_path and a._groups:
            src_path = os.path.abspath(a._groups[0].path)
        if write_rules:
            a.filter_rules = _dedupe_rules(rules)
        a._filter_source_path = src_path
        # 筛选"依据的横轴"要用快照里的值：子图状态重放前读 subplots[0].x_sel
        # 拿到的是旧选择。
        sd0 = (ad.get("subplots") or [{}])
        a._filter_x_sel = cvmodel.normalize_xsel(
            str(ad.get("filter_x") or
                (sd0[0].get("x") if sd0 else X_AUTO) or X_AUTO))
        a._filter_ver += 1
        masks = a._compute_filter_masks()
        for sp in a.subplots:
            sp.set_filter(masks, a._filter_ver)
        for sp, sd in zip(a.subplots, ad.get("subplots") or []):
            self._apply_subplot_state(sp, sd)
        # 工程快照里的收起子图。1.4.33：默认布局改成 2×2 后，set_layout 收缩
        # 会把默认多出来的子图先 park 进 a._parked；这里若直接 append 快照的
        # parked 就翻倍（1+3 → 1+6）。优先复用这些已隐藏的残留对象，多余的
        # 收起对象 deleteLater 掉（它们已从网格摘下，仅剩空壳），再按快照补建。
        parked_specs = ad.get("parked") or []
        spare = list(a._parked)
        a._parked = []
        for pi, sd in enumerate(parked_specs):
            sp = spare[pi] if pi < len(spare) else a._new_subplot()
            self._apply_subplot_state(sp, sd)
            sp.hide()
            a._parked.append(sp)
        for sp in spare[len(parked_specs):]:
            sp.deleteLater()
        if a.subplots:
            try:
                ai = int(ad.get("active", 0))
            except (TypeError, ValueError):
                ai = 0
            a.set_active(a.subplots[max(0, min(ai, len(a.subplots) - 1))])
        # 补上这一步之后才建出来的格子（set_layout 扩容出来的）也要拿到掩码；
        # refresh=False：上面每格都已经按新掩码刷过了。
        a._push_filter(masks, refresh=False)
        a._sync_filter_btn()

        if write_marks:
            a.ab_bookmarks = [dict(b) for b in (ad.get("bookmarks") or [])
                              if b.get("name")]
            # 空名字的时间点也要留：名字现在只是"可选标签"，位置才是时间点本体
            a.event_marks = []
            for _e in (ad.get("events") or []):
                try:
                    _x = float(_e.get("x", 0.0))
                except (TypeError, ValueError):
                    continue
                if np.isfinite(_x):
                    _d = dict(_e)
                    _d["x"] = _x
                    a.event_marks.append(_d)
        a._sync_events_all()
        ab = ad.get("ab") or {}
        if ab.get("on"):
            a.set_ab_mode(str(ab.get("mode") or "two"))
            a.set_ab(float(ab.get("a", a.ab_a)), float(ab.get("b", a.ab_b)))
        else:
            a.set_ab_mode("off")
            # A-B 关着也要留住 A/B 的位置：复制绘图区、重开工程后打开 A-B
            # 应该回到同一段，不该跳回 0/1。
            try:
                a.ab_a = float(ab.get("a", a.ab_a))
                a.ab_b = float(ab.get("b", a.ab_b))
            except (TypeError, ValueError):
                pass
        tm = {}
        for ref, mode in (ad.get("truth") or []):
            k = self._key_for_ref(ref)
            if k and mode:
                tm[k] = (mode[0], mode[1])
        a.truth_modes = tm
        a._ab_update()

    def _rebuild_derived_area(self, target_idx: int, ad: dict) -> None:
        """频谱这类派生区：按记录的来源参数重新生成一次。"""
        d = ad.get("derived") or {}
        if d.get("kind") != "spectrum":
            return
        areas = self.areas()
        src_idx = int(d.get("source", 0))
        if not (0 <= src_idx < len(areas)):
            return
        src = areas[src_idx]
        if not src.subplots:
            return
        sub_i = max(0, min(int(d.get("sub", 0)), len(src.subplots) - 1))
        src.set_active(src.subplots[sub_i])
        if d.get("x"):
            src.subplots[sub_i].set_x(d["x"])
        ab = d.get("ab")
        if ab and len(ab) == 2:
            src.set_ab_mode("two")
            src.set_ab(float(ab[0]), float(ab[1]))
        before = len(self.areas())
        src.make_spectrum(SpectrumOptions.from_dict(d.get("spectrum")))
        if len(self.areas()) <= before:
            return
        newa = self.areas()[-1]
        if ad.get("name"):
            newa.area_name = ad["name"]
        # 派生区不套"可见曲线"（它的曲线是生成的），只还原样式
        for sp, sd in zip(newa.subplots, ad.get("subplots") or []):
            st = sd.get("style")
            if st:
                sp.set_style(PlotStyle(**self._style_kw(st)))
            yr = sd.get("yrange")
            if yr and len(yr) == 2:
                try:
                    sp.canvas.getPlotItem().vb.setYRange(
                        float(yr[0]), float(yr[1]), padding=0)
                except (TypeError, ValueError):
                    pass
        i = self.tabs.indexOf(newa)
        if i >= 0:
            self.tabs.removeTab(i)
            self.tabs.insertTab(min(target_idx, self.tabs.count()), newa,
                                newa.area_name)

    def _apply_project(self, data: dict) -> None:
        specs = data.get("areas") or []
        normal = [ad for ad in specs if not ad.get("derived")]
        derived = [(i, ad) for i, ad in enumerate(specs) if ad.get("derived")]
        while len(self.areas()) < len(normal):
            self.add_area()
        for idx, ad in enumerate(normal):
            # 共享项只按第一个绘图区恢复一次
            self._apply_area_dict(self.areas()[idx], idx, ad,
                                  write_shared=(idx == 0))
        for target_idx, ad in derived:
            self._rebuild_derived_area(target_idx, ad)
        cur = int(data.get("current", 0) or 0)
        self.tabs.setCurrentIndex(max(0, min(cur, self.tabs.count() - 1)))
        self._sync_area_selectors()
        self._apply_window_state(data.get("window"))
        # 工程里 AB 双线是开的：底栏必须回来（窗口状态可能是当时关着的）
        if any(a.ab_on and a.ab_mode == "two" for a in self.areas()):
            self._bottom_hidden_by_user = False
            self.act_bottom.setChecked(True)

    def load_project(self, path: str | None = None,
                     relocate_dir: str | None = None) -> bool:
        """载入工程：重新读数据文件，再把布局/范围/AB/颜色线型还原。"""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, i18n.tr("proj.load_title"), self._last_export_dir,
                i18n.tr("proj.filter"))
            if not path:
                return False
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            self._flash(i18n.tr("proj.load_failed", exc=e), 8000)
            return False
        if not isinstance(data, dict):
            self._flash(i18n.tr("proj.load_failed",
                                exc="project root must be a JSON object"), 8000)
            return False
        files_val = data.get("files")
        if files_val is not None and not isinstance(files_val, list):
            self._flash(i18n.tr("proj.load_failed",
                                exc="'files' must be a list"), 8000)
            return False
        specs_val = data.get("areas") or []
        if (not isinstance(specs_val, list)
                or any(not isinstance(ad, dict) for ad in specs_val)):
            self._flash(i18n.tr("proj.load_failed",
                                exc="'areas' must be a list of objects"), 8000)
            return False
        raw_files = [p for p in (data.get("files") or []) if p]
        missing = [p for p in raw_files
                   if not os.path.exists(p)]
        if missing:
            if relocate_dir is None:
                relocate_dir = QFileDialog.getExistingDirectory(
                    self, i18n.tr("proj.relocate_prompt"),
                    os.path.dirname(path))
            if relocate_dir and os.path.isdir(relocate_dir):
                found = {}
                for p in missing:
                    cand = os.path.join(relocate_dir, os.path.basename(p))
                    if os.path.exists(cand):
                        found[os.path.normcase(os.path.abspath(p))] =                             os.path.abspath(cand)
                if found:
                    data = self._replace_paths(data, found)
                    raw_files = [found.get(os.path.normcase(os.path.abspath(p)), p)
                                 for p in raw_files]
                    self._flash(i18n.tr("proj.relocated_n", n=len(found)), 6000)
        files = [p for p in raw_files if p and os.path.exists(p)]
        if not files:
            self._flash(i18n.tr("proj.data_missing"), 9000)
            return False
        self._last_export_dir = os.path.dirname(path)
        self._project_path = path
        # 旧工程（version 1）的线宽是"300=默认"，载入时按 /3 换算成新口径
        try:
            self._proj_version = int(data.get("version", 1))
        except (TypeError, ValueError):
            self._proj_version = 1
        self._loading = True
        try:
            self._reset_for_project()
            # M2：宽表的列选择随工程保存，载入时还原，免弹框且不丢列。
            # column_keeps 的 path 已随 data 一起被 _replace_paths 更新。
            keeps = {
                os.path.normcase(os.path.abspath(rec["path"])): list(rec.get("cols") or [])
                for rec in (data.get("column_keeps") or [])
                if isinstance(rec, dict) and rec.get("path")
            }
            self.load_paths(files, keeps=keeps)
            self._apply_project_renames(data)
            self._apply_derived_exprs(data)
            self._apply_processed(data)
            self._apply_series_styles(data)
            self._apply_project(data)
        except (AttributeError, TypeError, ValueError, KeyError, IndexError) as e:
            # 手改坏/截断的工程 JSON：字段类型不对（areas 元素不是 dict、
            # filter.v1 非数字、derived.source 非数字……）不能把异常抛到
            # 事件循环里，统一给出“载入失败”提示并清掉半载入状态。
            self._flash(i18n.tr("proj.load_failed", exc=e), 8000)
            try:
                self._reset_for_project()
            except Exception:               # noqa: BLE001
                pass
            return False
        finally:
            self._loading = False
        self._dirty = False
        cvconfig.remove_recovery()
        self._flash(i18n.tr("proj.loaded", name=os.path.basename(path)), 7000)
        return True

    # ---- 跨数据源套用绘图设置 ----------------------------------------
    # 需求10：当前绘图区已配好的设置，按"列序号对应"搬到另一数据源。
    # 复用工程存取的快照/落地通道：把源区 _area_dict() 里的曲线引用
    # ([路径, 列名]) 按列序改写到目标数据源，再交给 _apply_area_dict() 落地。
    _AREA_SCOPE_FIELDS = {
        "layout": ("rows", "cols", "row_counts", "col_counts", "active"),
        "style": ("style",),
        "analysis": ("ab", "bookmarks", "events", "truth"),
        "filter": ("filter", "filter_source", "filter_x"),
    }
    _SP_STYLE_FIELDS = frozenset(
        ("style", "title", "x_title", "y_title", "annotations", "auto_yfit"))

    @staticmethod
    def _map_settings_ref(ref, name_map: dict[str, str],
                          src_path: str, dst_path: str):
        """把一条 [路径, 列名] 引用改写为目标数据源的同列引用。

        返回 None 表示"这条引用不属于源数据源"——保留原样（别的数据源仍画着）。
        """
        if not isinstance(ref, (list, tuple)) or len(ref) < 2:
            return None
        p, name = str(ref[0]), str(ref[1])
        if os.path.normcase(os.path.abspath(p)) != os.path.normcase(os.path.abspath(src_path)):
            return None
        return [dst_path, name_map.get(name, name)]

    @staticmethod
    def _map_settings_col(name: str, name_map: dict[str, str]) -> str:
        """横轴/筛选/3D 的列名引用：命中映射表才换，X_AUTO / 行号原样保留。"""
        if not name:
            return name
        return name_map.get(name, name)

    @staticmethod
    def _merge_settings_subplots(src_list: list[dict], dst_list: list[dict],
                                 scopes: set[str]) -> list[dict]:
        """按作用域逐字段合并子图快照：没勾选的字段保留目标区自己的值。"""
        out: list[dict] = []
        for i, s in enumerate(src_list):
            d = dst_list[i] if i < len(dst_list) else {}
            rec: dict = {}
            for k, v in s.items():
                group = "style" if k in ProjectStoreMixin._SP_STYLE_FIELDS else "layout"
                rec[k] = v if group in scopes else d.get(k, v)
            out.append(rec)
        return out

    def apply_area_settings_to_group(self, src, src_group, dst_group,
                                     target, target_idx: int,
                                     pairs: list[tuple[int, str, str]],
                                     scopes: set[str]) -> None:
        """把 src 的绘图设置按列序号套到 target（target 展示 dst_group）。"""
        name_map = {str(s): str(d) for _idx, s, d in pairs}
        src_path, dst_path = os.path.abspath(src_group.path), os.path.abspath(dst_group.path)
        sd = self._area_dict(src)          # 源区快照（含全部字段，后面按作用域筛）
        td = self._area_dict(target)       # 目标区快照（未勾选字段从这里取）

        # 先把源快照里所有曲线引用改写到目标数据源
        def refmap(ref):
            return self._map_settings_ref(ref, name_map, src_path, dst_path)

        for key in ("subplots", "parked"):
            for spd in sd.get(key) or []:
                for f in ("visible", "hidden", "indep"):
                    new = []
                    for ref in spd.get(f) or []:
                        got = refmap(ref)
                        new.append(got if got is not None else ref)
                    spd[f] = new
                spd["x"] = self._map_settings_col(spd.get("x", ""), name_map)
                spd["3d"] = [self._map_settings_col(c, name_map) for c in spd.get("3d") or []]
                rows = []
                for row in spd.get("3d_rows") or []:
                    r = dict(row)
                    rp = r.get("group", "")
                    if os.path.normcase(os.path.abspath(str(rp))) == os.path.normcase(src_path):
                        r["group"] = dst_path
                        for axis in ("x", "y", "z"):
                            col = self._map_settings_col(str(r.get(axis, "")), name_map)
                            if not col:
                                r = None
                                break
                            r[axis] = col
                    if r is not None:
                        rows.append(r)
                spd["3d_rows"] = rows

        # 参考值：引用 + "取某列"模式里的列名都要换
        truth = []
        for ref, mode in sd.get("truth") or []:
            got = refmap(ref)
            if got is None:
                continue
            m = [mode[0], mode[1]]
            if m[0] == "col":
                m[1] = self._map_settings_col(str(m[1]), name_map)
            truth.append([got, m])
        sd["truth"] = truth

        # 筛选：列名 + 依据数据源 + 依据横轴
        rules = []
        for r in sd.get("filter") or []:
            rr = dict(r)
            rr["col"] = self._map_settings_col(str(rr.get("col", "")), name_map)
            if rr["col"]:
                rules.append(rr)
        sd["filter"] = rules
        fsrc = str(sd.get("filter_source") or "")
        if fsrc and os.path.normcase(os.path.abspath(fsrc)) == os.path.normcase(src_path):
            sd["filter_source"] = dst_path
        sd["filter_x"] = self._map_settings_col(str(sd.get("filter_x") or ""), name_map)

        # 按作用域组装最终字典：未勾选的字段用目标区自己的快照
        ad: dict = {}
        for group, keys in self._AREA_SCOPE_FIELDS.items():
            for k in keys:
                ad[k] = sd.get(k) if group in scopes else td.get(k)
        ad["subplots"] = self._merge_settings_subplots(
            sd.get("subplots") or [], td.get("subplots") or [], scopes)
        ad["parked"] = self._merge_settings_subplots(
            sd.get("parked") or [], td.get("parked") or [], scopes)
        # 名字和派生区（频谱）不跨数据源搬运
        ad.pop("name", None)
        ad.pop("derived", None)

        self._record_undo()
        # 这是"把版式/曲线设置套到另一个数据源"：筛选规则要跟着列名改写，
        # 标记和书签是时刻/区间，不跨数据源搬
        self._apply_area_dict(target, target_idx, ad, write_shared="rules")
        self._mark_dirty()
