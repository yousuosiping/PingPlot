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
# 这里写成普通元组是为了对齐好读（一行一对），下面统一转成 Entry。
_RAW: dict[str, tuple[str, str]] = {
    # ===== 菜单栏（P1） =====
    "menu.file": ("文件", "File"),
    "menu.file.import": ("导入数据…", "Import data…"),
    "menu.file.save_proj": ("保存绘图…", "Save plot…"),
    "tip.file.save_proj": ("保存文件/布局/范围/样式为工程",
                        "Save files, layout, ranges and styles to a project"),
    "menu.file.load_proj": ("载入绘图…", "Load plot…"),
    "tip.file.load_proj": ("打开工程文件：自动载入数据并还原绘图",
                           "Open a project file: auto-load data and restore the plot"),
    "menu.file.derived": ("自定义数据…", "Custom data…"),
    "tip.file.derived": ("表达式计算或滤波/重采样生成新数据",
                         "Generate data by expression or filtering/resampling"),
    "menu.file.export_data": ("导出数据…", "Export data…"),
    "tip.file.export_data": ("导出勾选曲线为 CSV",
                             "Export selected curves to CSV"),
    "menu.file.quit": ("退出", "Exit"),
    "menu.style": ("绘图样式", "Plot style"),
    "tip.style": ("字体/网格/刻度/边框/轴标题/线宽",
                  "Font, grid, ticks, border, axis title, line width"),
    "menu.export_img": ("导出图片", "Export image"),
    "menu.export_img.current": ("导出当前绘图区…", "Export current plot area…"),
    "tip.export_img.current": ("导出当前绘图区为图片",
                               "Export current plot area as image"),
    "menu.export_img.batch": ("批量导出图片…", "Batch export images…"),
    "tip.export_img.batch": ("每个绘图区的每个子图各导出一张图片",
                             "Export one image per subplot in every plot area"),
    "menu.view": ("视图", "View"),
    "menu.view.undo": ("撤销", "Undo"),
    "menu.view.redo": ("重做", "Redo"),
    "menu.view.side": ("左栏（文件 / 工作区）", "Left panel (Files / Workspace)"),
    "tip.view.side": ("显示/隐藏左侧面板，快捷键 F9", "Toggle left panel (F9)"),
    "menu.view.bottom": ("底栏（A-B 区间统计）", "Bottom panel (A-B statistics)"),
    "tip.view.bottom": ("显示/隐藏底部统计面板（F10）", "Toggle bottom panel (F10)"),
    "menu.view.theme": ("界面主题", "Theme"),
    "theme.light": ("浅色", "Light"),
    "theme.dark": ("深色", "Dark"),
    "theme.midnight": ("午夜蓝", "Midnight blue"),
    "theme.warm": ("暖砂", "Warm sand"),
    "theme.contrast": ("高对比", "High contrast"),
    "menu.view.lang": ("语言", "Language"),
    "menu.view.cursor": ("游标效果", "Cursor effects"),
    "cursor.vline": ("显示竖线", "Show vertical line"),
    "cursor.readout": ("显示读数", "Show readout"),
    "cursor.timeblock": ("显示时间块", "Show time block"),
    "cursor.scope": ("作用范围", "Scope"),
    "cursor.scope.all": ("所有子图", "All subplots"),
    "cursor.scope.sub": ("当前子图", "Current subplot"),
    "cursor.off_all": ("全部关闭", "Turn all off"),
    "menu.about": ("关于", "About"),
    # 无边框窗口的窗口按钮（标题栏已去掉，这三颗挂在菜单栏右端）
    "win.min": ("最小化", "Minimize"),
    "win.max": ("最大化 / 还原", "Maximize / Restore"),
    "win.close": ("关闭", "Close"),

    # ---- P2 公共按钮：_ok_cancel 一套覆盖全部对话框，改这里就等于改 17 处。
    "btn.ok": ("确定", "OK"),
    "btn.cancel": ("取消", "Cancel"),
    "btn.save": ("保存", "Save"),
    "btn.discard": ("不保存", "Don't Save"),
    "btn.apply": ("应用", "Apply"),
    "btn.load": ("载入", "Load"),
    "btn.analyze": ("分析", "Analyze"),

    # ---- P2 TitleDialog
    "dlg.title.window": ("更改标题", "Change titles"),
    "dlg.title.sub": ("子图标题", "Subplot title"),
    "dlg.title.x": ("横轴标题", "X-axis title"),
    "dlg.title.y": ("纵轴标题", "Y-axis title"),
    "dlg.title.ph_none": ("（不显示标题）", "(no title)"),
    # 占位文字带自动值：旧实现是 f"自动：{v or '（空）'}"，靠 "自动：" 片段翻，
    # 现在改成整句 key + 具名占位符，空值单独一条 key（见 dlg.title.empty）。
    "dlg.title.ph_auto": ("自动：{val}", "Auto: {val}"),
    "dlg.title.empty": ("（空）", "(empty)"),
    "dlg.title.tip": (
        "留空即用括号里的自动标题（横轴是所选列名，纵轴按样式）；"
        "填写后以填写内容为准，导出图片时一起带上。",
        "Leave blank to use the automatic title in brackets; otherwise your "
        "text wins and is included in exported images."),

    # ---- P2 AxisDialog
    "dlg.axis.window": ("选择横轴变量", "Select X-axis variable"),
    "dlg.axis.filter_ph": ("输入关键字筛选…（回车选第一条）",
                          "Type keywords to filter… (Enter to select first)"),

    # ---- P2 通用短语：同一句话出现在多个窗里就共用一个 key，别各写一份译文——
    #      三份译文迟早会漂移成三种说法。
    #      旧英文靠 "共 " + " 条候选" 两个片段拼出 "Total N candidates"，语序是蒙对的；
    #      改占位符后语义明确，将来要换说法也只改这一处。
    "hint.candidates": ("共 {n} 条候选", "Total {n} candidates"),

    # ---- P2 AddCurveDialog
    "dlg.addcurve.window": ("添加曲线", "Add curve"),
    "tip.addcurve.group": ("曲线取自哪个数据文件（数据组）",
                           "Which data file (group) this curve comes from"),
    "tip.addcurve.name": ("该数据组里的哪一列", "Which column in this group"),
    "lbl.addcurve.group": ("数据组", "Data group"),
    "lbl.addcurve.name": ("列名", "Column name"),
    "btn.add": ("添加", "Add"),
    # 组名是数据（文件名），只翻括号里的列数，所以做成占位符而不是拼接。
    "dlg.addcurve.group_item": ("{tag}（{n} 列）", "{tag} ({n} cols)"),
    "dlg.addcurve.count_group": ("这一组 {n} 列 · 工作区共 {all} 条候选",
                                 "{n} columns in this group · "
                                 "{all} candidates total"),
    "tip.addcurve.group_dyn": ("{tag} · 数据文件", "{tag} · data file"),

    # ---- P2 ColumnSelectDialog
    "dlg.cols.window": ("选择要载入的列", "Select columns to load"),
    "dlg.cols.tip": (
        "{name} 共 {n} 列（超过 {thr} 列）。\n"
        "左栏可 Shift/Ctrl 多选，或按住左键拖过一段；双击/箭头加入右栏。"
        "未选列不解析、不占内存。",
        "{name} has {n} columns (over {thr}).\n"
        "Left list: Shift/Ctrl multi-select or drag across a range; "
        "double-click or the arrows move to the right. "
        "Unselected columns are neither parsed nor kept in memory."),
    "dlg.cols.filter_ph": ("在左栏筛选列…", "Filter columns on the left…"),
    "dlg.cols.available": ("可选列", "Available"),
    "dlg.cols.selected": ("已选列", "Selected"),
    "btn.cols.add": ("加入 →", "Add →"),
    "btn.cols.remove": ("← 移回", "← Remove"),
    "btn.cols.add_all": ("全部加入 ⇉", "Add all ⇉"),
    "btn.cols.remove_all": ("全部移回 ⇇", "Remove all ⇇"),
    "dlg.cols.count": ("已选 {n} / {all} 列", "Selected {n} / {all} columns"),

    # ---- 选列弹窗（FilterRuleDialog：参考值的"选数据列…"还在用）
    "dlg.cols.pick_filter": ("选择筛选变量", "Select filter variable"),

    # ---- P2 CurveStyleDialog
    "dlg.cstyle.window": ("曲线样式 — {name}", "Curve style — {name}"),
    "lbl.cstyle.color": ("颜色", "Color"),
    "lbl.cstyle.line": ("线型", "Line style"),
    "lbl.cstyle.mark": ("数据点形状", "Marker shape"),


    # ---- P2 IndepAxisDialog
    "dlg.indep.window": ("独立 Y 轴曲线", "Independent Y-axis curves"),
    "dlg.indep.tip": ("勾选的曲线各用一条左侧独立轴，其余用主左轴；\n"
                      "读数仍显示原始值。",
                      "Checked curves use their own left axis; others use the "
                      "main axis.\nReadouts show raw values."),

    # ---- P2 ExportDataDialog
    "dlg.export.window": ("导出数据", "Export data"),
    "lbl.export.scope": ("作用域", "Scope"),
    "lbl.export.range": ("数据区间", "Span"),
    "dlg.export.scope_sub": ("当前子图", "Current subplot"),
    "dlg.export.scope_area": ("当前绘图区", "Current plot area"),
    "dlg.export.scope_all": ("全部绘图区", "All plot areas"),
    "dlg.export.all": ("全部数据", "All data"),
    "dlg.export.ab_only": ("只导 A-B 区间", "Export A-B range only"),
    "tip.export.no_ab": ("当前绘图区没有开启 A-B 区间",
                         "A-B interval is not enabled in the current plot area"),

    # ---- P2 通用标签/按钮（跨窗复用：书签窗与时间点窗的表头、按钮）
    "lbl.name": ("名称", "Name"),
    "lbl.moment": ("时刻", "Moment"),
    "lbl.condition": ("条件", "Condition"),
    "lbl.show": ("显示", "Show"),
    "btn.rename": ("重命名", "Rename"),
    "btn.delete": ("删除", "Delete"),
    "btn.close": ("关闭", "Close"),

    # ---- P2 BookmarkDialog
    "dlg.bm.window": ("区间书签", "Interval bookmarks"),
    "lbl.bm.start": ("开始", "Start"),
    "lbl.bm.end": ("结束", "End"),
    "lbl.bm.span": ("间隔", "Interval"),

    # ---- P2 EventDialog
    "dlg.event.window": ("标记管理", "Marks"),
    "lbl.event.on": ("启用", "On"),
    "lbl.event.moment": ("定位条件", "Position"),
    "tip.event.cond": ("双击可修改定位条件", "Double-click to edit the condition"),
    "lbl.event.readout": ("读数", "Readout"),
    "lbl.event.simple": ("简化", "Simple"),
    "btn.event.add": ("添加…", "Add…"),
    "btn.event.goto": ("定位", "Locate"),

    # ---- P2 AddEventDialog
    "dlg.addevent.window": ("添加标记", "Add mark"),
    "dlg.addevent.edit.window": ("编辑定位条件", "Edit condition"),
    "dlg.addevent.name_ph": ("可留空：竖线旁不显示名字",
                             "May be blank: no name shown by the line"),
    "tip.addevent.moment": ("标记位置；按条件时取条件定位的点",
                            "Mark position; by condition when enabled"),
    "chk.addevent.by_cond": ("按条件定位：取第一个满足条件的点",
                             "Locate by condition: use the first matching point"),
    "tip.addevent.col": ("条件定位用的变量",
                         "Variable for condition-based locating"),
    "chk.addevent.readout": ("显示曲线读数", "Show curve readout"),
    "tip.addevent.readout": ("读数贴交点，时刻贴横轴",
                              "Readout at crossing, time at X axis"),
    "tip.addevent.readout_simple": ("读数只留名称/X/Y，关掉只剩交点",
                                    "Name/X/Y readout; off leaves just the dot"),
    "chk.addevent.simple": ("简化显示（不画竖线）", "Simplified (no vertical line)"),
    "tip.addevent.simple": ("不画竖线，读数改为三行文本",
                             "No vertical line; readout as three text lines"),
    "hint.addevent.no_cols": ("当前没有可用的数据列，只能按时刻添加。",
                              "No usable data columns; add by time only."),
    "err.addevent.pick": ("先选一列。", "Select a column first."),
    # 预览与点确定两处原先是两句意思相同、措辞略异的提示，统一成一条：
    # 同一个状态不该有两种说法。
    "err.addevent.no_match": ("没有采样点满足该条件，请调整阈值。",
                              "No samples satisfy the condition; adjust the threshold."),
    "hint.addevent.first_match": ("第一个满足条件的点：{x}",
                                  "First matching point: {x}"),
    "err.addevent.bad_time": ("时刻需要是数字。", "Time must be a number."),
    "err.addevent.finite": ("时刻需要是有限数值。", "Time must be a finite number."),

    # ---- P2-5 比较运算符（FilterRule.OPS 的显示名，筛选/参考值/派生列共用一个）
    "op.eq": ("等于", "Equal"),
    "op.ne": ("不等于", "Not equal"),
    "op.gt": ("大于", "Greater than"),
    "op.ge": ("大于等于", "Greater or equal"),
    "op.lt": ("小于", "Less than"),
    "op.le": ("小于等于", "Less or equal"),
    "op.between": ("介于", "Between"),
    "op.notbetween": ("不介于", "Not between"),

    # ---- P2-5 FilterDialog
    "dlg.filter.window": ("数据筛选", "Data filter"),
    "dlg.filter.tip": (
        "规则在所选数据源上算成横轴区间，作用于整个绘图区；"
        "缺少该横轴列的数据源跳过。",
        "Rules are evaluated on the selected source, converted to X ranges, then "
        "applied to the whole plot area; sources without that X column are skipped."),
    "lbl.filter.source": ("筛选依据数据源：", "Filter reference source: "),
    "hdr.filter.pick": ("启用", "On"),
    "hdr.filter.col": ("列", "Column"),
    "hdr.filter.op": ("条件", "Condition"),
    "hdr.filter.v1": ("值 1", "Value 1"),
    "hdr.filter.v2": ("值 2", "Value 2"),
    "btn.filter.add": ("添加条件", "Add condition"),
    "btn.filter.del": ("删除所选", "Delete selected"),
    "tip.filter.pick": ("勾选生效，取消勾选暂停；选中行才能删",
                        "Checked = active; unchecked = paused; select to delete"),
    # v2 是有值/无值两种说法，各占一条；不要用 f-string 拼，切语言时拼不回来
    "tip.filter.v2": ("介于/不介于的第二个值",
                      "Second value for between/not-between"),
    "tip.filter.col": ("筛选变量（可输入关键字过滤）",
                       "Filter variable (type to search)"),
    "tip.filter.v2_off": ("仅介于/不介于需要第二个值",
                          "Only between/not-between needs a second value"),

    # ---- P2-5 TruthDialog
    "dlg.truth.window": ("参考值设置", "Reference values"),
    "dlg.truth.tip": (
        "每条曲线单独设参考值；不设的曲线，均方根误差显示「—」。"
        "常量与所选列都按 A-B 区间内的同一批行对齐。",
        "Each curve has its own reference; unset curves show '—' for RMSE. "
        "Constants and selected columns align to the same A-B rows."),
    "dlg.truth.filter_ph": ("过滤曲线…", "Filter curves…"),
    "hdr.truth.curve": ("曲线", "Curve"),
    "hdr.truth.src": ("参考值来源", "Reference source"),
    "hdr.truth.const": ("常量值", "Constant"),
    "dlg.truth.mode_none": ("不设（RMSE 显示 —）", "None (RMSE shows —)"),
    "dlg.truth.mode_const": ("手动输入常量", "Enter constant"),
    "dlg.truth.mode_pick": ("选数据列（可搜索）…", "Select data column (searchable)…"),
    "dlg.truth.mode_col": ("列：{val}", "Column: {val}"),
    "dlg.truth.pick_title": ("选择参考值来源列", "Select reference column"),

    # ---- P2-5 SpectrumDialog
    "dlg.spec.window": ("频谱分析设置", "Spectrum settings"),
    "lbl.spec.win": ("窗函数", "Window function"),
    "lbl.spec.detrend": ("去趋势", "Detrend"),
    "lbl.spec.output": ("输出", "Output"),
    "lbl.spec.segments": ("平均段数", "Welch segments"),
    "lbl.spec.overlap": ("分段重叠", "Segment overlap"),
    "tip.spec.segments": ("1=整段，>1 为 Welch 分段（重叠 50%）",
                          "1=whole, >1=Welch segments (50% overlap)"),
    "dlg.spec.tip": ("分段 >1 时按 Welch 平均，频谱更平滑、频率分辨率下降。\n"
                     "PSD 单位是 值²/Hz；dB 以 1 为参考。",
                     "Segments > 1 average by Welch: smoother spectrum, "
                     "lower frequency resolution.\n"
                     "PSD is in value²/Hz; dB is referenced to 1."),
    "spec.win.rect": ("矩形（无窗）", "Rectangular (no window)"),
    "spec.win.hann": ("汉宁窗", "Hann"),
    "spec.win.hamming": ("汉明窗", "Hamming"),
    "spec.win.blackman": ("布莱克曼窗", "Blackman"),
    "spec.win.flattop": ("平顶窗", "Flat top"),
    "spec.detrend.linear": ("去线性趋势", "Remove linear trend"),
    "spec.detrend.mean": ("去均值", "Remove mean"),
    "spec.detrend.none": ("不处理", "None"),
    "spec.out.amp": ("幅值谱", "Amplitude spectrum"),
    "spec.out.power": ("功率谱", "Power spectrum"),
    "spec.out.psd": ("功率谱密度 PSD", "Power spectral density (PSD)"),
    "spec.out.db": ("幅值 (dB)", "Amplitude (dB)"),

    # ---- P2-6 CurveConfigDialog（更改曲线）
    "dlg.cc.window": ("更改曲线 — {name}", "Curve settings — {name}"),
    "cc.show": ("显示", "Show"),
    "cc.group": ("数据组", "Data group"),
    "cc.x": ("X 轴", "X axis"),
    "cc.y": ("Y 轴", "Y axis"),
    "cc.legend": ("图例名", "Legend name"),
    "cc.color": ("颜色", "Color"),
    "cc.line": ("线型", "Line style"),
    "cc.mark": ("标记", "Marker"),
    "cc.indep": ("独立 Y", "Indep Y"),
    "cc.del": ("删除", "Delete"),
    "btn.cc.add": ("＋ 添加曲线…", "+ Add curve…"),
    "lbl.cc.mode": ("显示：", "Show:"),
    "tip.cc.mode": ("当前子图画 2D 还是 3D",
                    "Whether this subplot draws in 2D or 3D"),
    "radio.cc.2d": ("2D 曲线", "2D curves"),
    "radio.cc.3d": ("3D 曲线", "3D curves"),
    "hint.cc.no3d": ("已选 3D，但尚未配置任何 3D 曲线：请先在 3D 页添加一行",
                     "3D is selected but no 3D curve is configured; "
                     "add a row on the 3D page first"),
    "tip.cc.add": ("从工作区已有数据里挑一条加到本子图",
                   "Pick a curve from the workspace to add to this subplot"),
    "dlg.cc.tip": (
        "“显示”取消勾选＝隐藏（仍在表里，可随时勾回）；“删除”才是从本子图移除。"
        "「数据组 / Y 轴 / X 轴」三列点开就能改，改完整行换成那条曲线；"
        "颜色/线型/标记属于曲线本身，别处引用同一条也会跟着变。",
        "Unchecking 'Show' hides a curve but keeps the row; only 'Delete' "
        "removes it from this subplot. The Data group / Y / X cells are "
        "editable in place and switching them retargets the whole row. "
        "Color, line style and marker belong to the curve itself, "
        "so other references change too."),
    # 英文故意用"Curve count: N"而不是"N curves"：占位符替换没有复数规则，
    # N=1 时会渲染成 "1 curves"。凡是带计数的句子都照这个办法绕开单复数。
    "hint.cc.count": ("共 {n} 条曲线", "Curve count: {n}"),

    # ---- 3D 曲线（逐行配置：一组 + 三列 = 一条折线）
    "dlg.p3.window": ("3D 曲线", "3D curves"),
    "dlg.p3.tip": (
        "一行一条三维折线：选一个数据组和组内的 X / Y / Z 三列。"
        "图例名留空用数据组名，颜色默认按组分、可逐行改。",
        "One row per 3D line: pick a data group and its X / Y / Z columns. "
        "Blank legend uses the group name; colors default per group "
        "and can be changed per row."),
    "p3.z": ("Z 轴", "Z axis"),
    "p3.tip.col": ("这一轴取组内哪一列", "Which column of the group this axis uses"),
    "tip.p3.row_mark": (
        "三维折线上的标记形状；选「自动」只画线、不画点",
        "Marker shape drawn on the 3D line; 'Auto' draws the line only"),
    # ---- 「更改曲线」的两张设置面（2D 表 + 3D 表共用一个窗口）
    "dlg.p3.full_title": ("没有更多数据组", "No more data groups"),
    "dlg.p3.full": ("每个数据组都已有一行；直接改现有行即可。",
                    "Every data group already has a row; edit an existing one."),

    "tip.cc.row_group": (
        "这条曲线来自哪个文件；换了会取该文件里的同名那一列",
        "Which file this curve comes from; "
        "switching picks the same-named column"),
    "tip.cc.row_group_n": ("{path} · {n} 列", "{path} · {n} cols"),
    "tip.cc.row_y": ("这条曲线画哪一列（纵轴数据）",
                     "Which column this curve plots (Y data)"),
    "tip.cc.row_y_span": ("{name} · {n} 点 [{lo}, {hi}]",
                          "{name} · {n} pts [{lo}, {hi}]"),
    "tip.cc.row_x": ("横轴列；跟随子图＝用子图横轴",
                     "X column; Follow subplot = use subplot X"),
    "tip.cc.row_legend": ("图例显示名；留空用列名，不改数据归属",
                          "Legend name; blank uses column name, data unchanged"),
    "tip.cc.row_color": ("改颜色", "Change color"),
    "tip.cc.row_mark": ("标记形状（总开关在绘图样式）",
                        "Marker shape (master switch in plot style)"),
    "tip.cc.row_del": ("从本子图移除（工作区数据保留）",
                       "Remove from this subplot (workspace data kept)"),
    "cc.follow": ("跟随子图", "Follow subplot"),

    # ---- P2-7 DerivedDialog（自定义数据）
    "dlg.derived.window": ("自定义数据", "Custom data"),
    # 与 cc.group 同义，但一个是表头（求短）、一个是表单标签（可长），
    # 分开成两条：改其中一个的文案不必牵动另一个。
    "lbl.derived.group": ("数据组", "Data group"),
    "lbl.derived.name": ("列名", "Column name"),
    "ph.derived.name": ("新列名，如 Alt_ft", "New column name, e.g. Alt_ft"),
    "lbl.derived.expr": ("表达式", "Expression"),
    "ph.derived.expr": ("如 Alt*3.28084 或 deriv(Alt)", "e.g. Alt*3.28084 or deriv(Alt)"),
    "tip.derived.expr": ("函数名 + 列名直接写，复杂列名用 col(\"列名\")",
                         "Functions and column names; col(\"name\") for special names"),
    "tab.derived.expr": ("表达式", "Expression"),
    "tab.derived.proc": ("滤波与重采样", "Filter & resample"),
    "tab.derived.enu": ("坐标转换", "Coordinate conversion"),
    "lbl.derived.conv_method": ("转换方法", "Conversion"),
    "m.conv.enu": ("经纬高→北东天（3 列）", "LLH→ENU (3 cols)"),
    "m.conv.range": ("斜距 (m)", "Slant range (m)"),
    "m.conv.azimuth": ("方位角 (°)", "Azimuth (°)"),
    "m.conv.elevation": ("俯仰角 (°)", "Elevation (°)"),
    "m.conv.ground": ("地距 (m)", "Ground range (m)"),
    "m.conv.los": ("通视 (1/0)", "Line of sight (1/0)"),
    "lbl.derived.enu_lon": ("经度列 (°)", "Longitude col (°)"),
    "lbl.derived.enu_lat": ("纬度列 (°)", "Latitude col (°)"),
    "lbl.derived.enu_alt": ("高度列 (m)", "Height col (m)"),
    "lbl.derived.enu_prefix": ("列名前缀", "Name prefix"),
    "ph.derived.enu_prefix": ("如 Pos，生成 Pos_北(km)/东(km)/天(m)",
                              "e.g. Pos → Pos_N(km)/E(km)/U(m)"),
    "chk.derived.enu_first": ("以第一点作为参考原点", "Use first point as reference origin"),
    "lbl.derived.enu_lon0": ("参考经度 (°)", "Ref longitude (°)"),
    "lbl.derived.enu_lat0": ("参考纬度 (°)", "Ref latitude (°)"),
    "lbl.derived.enu_alt0": ("参考高度 (m)", "Ref height (m)"),
    "hint.derived.enu": ("WGS84 椭球精确转换；经纬度按度、高度按米，以参考原点为基准。"
                         "北/东/地距/斜距输出 km，天向高度差输出 m；方位角正北 0° 顺时针，"
                         "俯仰角水平 0° 向上为正；通视=1 表示不被地球曲率遮挡"
                         "（等效 4/3 地球半径，不含地形）。",
                         "Exact WGS84 conversion; degrees for lon/lat, meters for height, "
                         "relative to the reference origin. North/East/ground/range in km, "
                         "Up height difference in m; azimuth 0° at north clockwise, elevation "
                         "0° at horizon up positive; LOS=1 means not blocked by Earth curvature "
                         "(4/3 Earth radius, no terrain)."),
    "ok.derived.enu": ("✓ 将生成 3 列：{prefix}_北(km) / {prefix}_东(km) / {prefix}_天(m)",
                       "✓ Creating 3 columns: {prefix}_N(km) / {prefix}_E(km) / {prefix}_U(m)"),
    "ok.derived.conv": ("✓ 将生成 1 列：{prefix}_{suffix}（{unit}）",
                        "✓ Creating 1 column: {prefix}_{suffix} ({unit})"),
    "unit.conv.range": ("km", "km"),
    "unit.conv.azimuth": ("°", "°"),
    "unit.conv.elevation": ("°", "°"),
    "unit.conv.ground": ("km", "km"),
    "unit.conv.los": ("0/1", "0/1"),
    "lbl.derived.src": ("源曲线", "Source curve"),
    "lbl.derived.method": ("处理", "Process"),
    "lbl.derived.p1": ("参数 1", "Param 1"),
    "lbl.derived.p2": ("参数 2（通用）", "Param 2 (generic)"),
    "lbl.derived.new_name": ("新列名", "New column name"),
    "btn.derived.test": ("验证", "Validate"),
    "hint.derived.cols": ("可用列：{names}{dots}", "Available columns: {names}{dots}"),
    "hint.derived.cols_more": ("…", "…"),
    "m.lowpass": ("低通滤波", "Low-pass filter"),
    "m.highpass": ("高通滤波", "High-pass filter"),
    "m.bandpass": ("带通滤波", "Band-pass filter"),
    "m.smooth": ("滑动平均", "Moving average"),
    "m.resample": ("重采样", "Resample"),
    "hint.derived.p_cutoff": ("参数 1 = 截止频率 Hz", "Param 1 = cutoff frequency (Hz)"),
    "hint.derived.p_band": ("参数 1 = 低截止 Hz，参数 2 = 高截止 Hz",
                            "Param 1 = low cutoff Hz, Param 2 = high cutoff Hz"),
    "hint.derived.p_win": ("参数 1 = 窗口点数（自动取奇数）",
                           "Param 1 = window length (odd)"),
    "hint.derived.p_step": ("参数 1 = 重采样步长（与横轴同单位）",
                            "Param 1 = resample step (X-axis units)"),
    "err.derived.no_group": ("✗ 没有数据组", "✗ No data group"),
    "err.derived.p1_le0": ("✗ 参数 1 必须大于 0", "✗ Param 1 must be > 0"),
    "err.derived.band": ("✗ 低截止须在 0 与高截止之间",
                         "✗ Low cutoff must be between 0 and high cutoff"),
    "err.derived.no_src": ("✗ 请选择源曲线", "✗ Please select a source curve"),
    "err.derived.enu_col": ("✗ 请选择经度、纬度、高度三列",
                            "✗ Pick longitude, latitude and height columns"),
    "err.derived.enu_same": ("✗ 经度、纬度、高度不能是同一列",
                             "✗ Longitude, latitude and height must differ"),
    "name.enu.n": ("北(km)", "N(km)"),
    "name.enu.e": ("东(km)", "E(km)"),
    "name.enu.u": ("天(m)", "U(m)"),
    "name.conv.range": ("斜距(km)", "Range(km)"),
    "name.conv.azimuth": ("方位角(°)", "Azimuth(°)"),
    "name.conv.elevation": ("俯仰角(°)", "Elevation(°)"),
    "name.conv.ground": ("地距(km)", "Ground(km)"),
    "name.conv.los": ("通视", "LOS"),
    "ok.derived.proc": ("✓ 处理 {name}（{method}）", "✓ Processing {name} ({method})"),
    "ok.derived.expr": ("✓ {n} 点，范围 {lo} ~ {hi}", "✓ {n} points, range {lo} ~ {hi}"),
    "lbl.derived.curve": ("曲线", "Curve"),

    # ---- P2-7 扩充：插入工具条 + 「已定义」管理页
    # 列名/运算符/函数都做成下拉，是为了不用手打那些中文列名与带单位的列名，
    # 也免得把 deriv 拼成 derivate 之类。表达式框仍可手改，复杂式子不丢。
    "lbl.derived.insert_col": ("列", "Column"),
    "lbl.derived.insert_op": ("运算符", "Operator"),
    "lbl.derived.insert_fn": ("函数", "Function"),
    "btn.derived.insert": ("插入", "Insert"),
    "tip.derived.insert": ("插到光标处；特殊列名自动包 col()",
                           "Insert at caret; special names wrapped as col()"),
    "tab.derived.manage": ("已定义", "Defined"),
    "col.derived.name": ("名称", "Name"),
    "col.derived.type": ("类型", "Type"),
    "col.derived.def": ("定义", "Definition"),
    "kind.derived.expr": ("表达式", "Expression"),
    "kind.derived.proc": ("处理结果", "Processed"),
    "btn.derived.edit": ("编辑", "Edit"),
    "btn.derived.delete": ("删除", "Delete"),
    "btn.derived.new": ("新建", "New"),
    "btn.derived.stop_edit": ("放弃修改", "Stop editing"),
    "lbl.derived.editing": ("正在修改：{name}（点「确定」保存，或点「放弃修改」）",
                            "Editing: {name} (OK to save, or Stop editing)"),
    "hint.derived.empty": (
        "还没有自定义数据。在「表达式」或「滤波与重采样」页新建，建好的会列在这里。",
        "No custom data yet. Create one under Expression or Filter & resample; "
        "it will be listed here."),
    "hint.derived.pending_del": ("已标记删除 {n} 项，点「确定」后生效",
                                 "{n} item(s) marked for deletion; OK to apply"),
    "tip.derived.proc_def": ("源列「{src}」→ {method}（{p1} / {p2}）",
                             "source “{src}” → {method} ({p1} / {p2})"),
    "err.derived.no_col": ("✗ 先选一列再插入", "✗ Pick a column first"),
    "err.derived.missing": ("✗ 找不到自定义数据：{name}",
                            "✗ Custom data not found: {name}"),
    "err.derived.self_ref": ("✗ 新表达式不能引用它自己（{name}）",
                             "✗ The new expression must not reference itself ({name})"),
    "err.derived.in_use": ("✗ {name} 正被 {by} 的表达式引用，先改那一列再删",
                           "✗ {name} is referenced by {by}; edit that one first"),
    "status.derived_updated": ("已更新自定义数据：{name}",
                               "Custom data updated: {name}"),
    "status.derived_removed": ("已删除自定义数据：{name}",
                               "Custom data removed: {name}"),

    # ---- P2-8 StyleDialog（绘图样式）
    "dlg.style.window": ("绘图样式", "Plot style"),
    # 分组标题：一页拆成五组，标签对着各自的控件，不再一大条表单挤在一起
    "grp.style.font": ("字体", "Font"),
    "grp.style.grid": ("网格与刻度", "Grid & ticks"),
    "grp.style.show": ("显示选项", "Display"),
    "grp.style.curve": ("曲线尺寸", "Curve size"),
    "grp.style.digits": ("读数与统计", "Readouts & statistics"),
    "grp.style.scope": ("应用范围", "Apply to"),
    "lbl.style.font": ("字体", "Font"),
    "dlg.style.font_default": ("（跟随应用默认）", "(follow app default)"),
    "lbl.style.shape": ("字形", "Font style"),
    "chk.style.bold": ("粗体", "Bold"),
    "chk.style.italic": ("斜体", "Italic"),
    "lbl.style.size": ("字号", "Font size"),
    "tip.style.size": ("相对字号：100 = 按子图大小自动",
                       "Relative size: 100 = auto by subplot size"),
    "lbl.style.grid": ("网格线", "Grid lines"),
    "lbl.style.ticks": ("刻度线", "Tick marks"),
    "lbl.style.alpha": ("网格线深浅", "Grid opacity"),
    # 网格与刻度的"不显示"是同一句话，共用一条：改文案时不必改两处
    "choice.none": ("不显示", "Hide"),
    "grid.major": ("显示主网格线", "Show major grid"),
    "grid.both": ("显示主次网格线", "Show major & minor grid"),
    "tick.major": ("显示主刻度线", "Show major ticks"),
    "tick.both": ("显示主次刻度线", "Show major & minor ticks"),
    "chk.style.box": ("显示绘图边框", "Show plot border"),
    "chk.style.axis": ("显示轴标题", "Show axis titles"),
    "chk.style.logy": ("对数 Y 轴", "Log Y axis"),
    "chk.style.legend": ("图例前带数据名", "Prefix legend with data name"),
    "tip.style.legend": ("多组叠加时加文件名前缀，关掉只写列名",
                         "Prefix with file name for overlapping groups; off = column only"),
    "lbl.style.row_box": ("边框", "Border"),
    "lbl.style.row_axis": ("轴标题", "Axis titles"),
    "lbl.style.row_axes": ("坐标轴", "Axes"),
    "lbl.style.row_legend": ("图例", "Legend"),
    "lbl.style.linewidth": ("曲线线宽", "Curve line width"),
    "tip.style.linewidth": ("相对线宽：100 = 按子图大小自动",
                            "Relative width: 100 = auto by subplot size"),
    "lbl.style.row_marks": ("数据点", "Data points"),
    "chk.style.marks": ("显示数据点标记", "Show data-point markers"),
    "tip.style.marks": ("视野超 {n} 点时不画，放大后恢复",
                        "Hidden above {n} visible points; returns on zoom-in"),
    "lbl.style.marksize": ("标记大小", "Marker size"),
    "tip.style.marksize": (
        "相对大小：100 = 随子图大小自动，和线宽同一口径",
        "Relative size: 100 = auto by subplot size, same scale as line width"),
    "lbl.style.readout_digits": ("读数小数位", "Readout decimals"),
    "tip.style.readout_digits": ("图上 A-B / 标记 / 游标读数的小数位",
                                 "Decimals for A-B / mark / cursor readouts"),
    "lbl.style.stat_digits": ("统计小数位", "Statistics decimals"),
    "tip.style.stat_digits": ("统计数值列固定小数位；时间与点数不适用",
                              "Fixed decimals for numeric statistics; "
                              "time and counts excluded"),
    "lbl.style.scope": ("应用范围", "Apply to"),
    "scope.sub": ("当前子图", "Current subplot"),
    "scope.area": ("整个绘图区", "Entire plot area"),
    "scope.all": ("所有绘图区", "All plot areas"),
    "hint.style.mark_shape": ("形状逐条在「更改曲线」的「标记」列里改",
                              "Set each shape in the 'Marker' column of "
                              "'Change curves'"),

    # ---- P3-1 基础词表：线型 / 标记形状 / A-B 列 / 横轴
    # 这几张表（LINE_STYLES、MARKER_STYLES、AB_COLUMNS）第二列都是内部值，
    # 写进工程文件与导出、参与逻辑判断；第一列从此只是词表 key。
    "ls.solid": ("实线", "Solid"),
    "ls.dash": ("虚线", "Dashed"),
    "ls.dot": ("点线", "Dotted"),
    "ls.dashdot": ("点划线", "Dash-dot"),
    "ls.dashdotdot": ("双点划线", "Dash-dot-dot"),
    "mk.o_open": ("空心圆", "Open circle"),
    "mk.o": ("实心圆", "Filled circle"),
    "mk.s": ("方块", "Square"),
    "mk.t": ("三角", "Triangle"),
    "mk.d": ("菱形", "Diamond"),
    "mk.x": ("叉", "Cross"),
    "mk.plus": ("十字", "Plus"),
    "mk.auto": ("（自动）", "(Auto)"),
    "ab.sub": ("子图", "Subplot"),
    "ab.name": ("曲线", "Curve"),
    "ab.t0": ("起点", "From"),
    "ab.t1": ("终点", "To"),
    "ab.span": ("间隔", "Interval"),
    "ab.n": ("数据量", "Count"),
    "ab.y0": ("初值", "Initial"),
    "ab.y1": ("终值", "Final"),
    "ab.delta": ("增量", "Delta"),
    "ab.vmax": ("峰值", "Peak"),
    "ab.vmin": ("谷值", "Valley"),
    "ab.vmax_x": ("峰值点", "Peak point"),
    "ab.vmin_x": ("谷值点", "Valley point"),
    "ab.mean": ("均值", "Mean"),
    "ab.median": ("中位数", "Median"),
    "ab.std": ("标准差", "Std dev"),
    "ab.p2p": ("峰峰值", "Peak-to-peak"),
    "ab.slope": ("斜率", "Slope"),
    "ab.rmse": ("RMSE", "RMSE"),        # 缩写两边一致，但留在表里便于统一替换口径
    "ab.fdom": ("主频", "Dominant freq"),
    "ab.integ": ("积分", "Integral"),
    "x.auto": ("自动（该文件默认横轴）", "Auto (file default X)"),
    "x.auto_short": ("时间列（自动）", "Time column (auto)"),
    "x.kind_time": ("日期", "Date"),
    "x.kind_value": ("数值", "Value"),
    "x.mixed": ("X（各曲线不同：{kinds}）", "X (differs per curve: {kinds})"),
    "x.index": ("序号（行号）", "Index (row no.)"),
    "x.index_label": ("序号", "No."),
    "x.auto_prefix": ("自动：{label}", "Auto: {label}"),
    "x.bj_suffix": ("（北京时间）", "(Beijing time)"),
    # 导出报告：表头与 sheet 名属界面语义，跟随界面语言；数据本身（文件名、
    # 曲线名、用户设的轴标题）永不翻译。
    "exp.bookmark": ("书签", "Bookmark"),
    "exp.report.title": ("{app} 统计报告", "{app} statistics report"),
    "exp.report.generated": ("生成时间", "Generated"),
    "exp.report.files": ("数据文件", "Data files"),
    "exp.report.files_sep": ("；", "; "),
    "exp.report.groups": ("组数", "Groups"),
    "exp.report.areas": ("绘图区数", "Plot areas"),
    "exp.report.area": ("绘图区", "Plot area"),
    "exp.report.subplots": ("子图数", "Subplots"),
    "exp.report.visible": ("可见曲线", "Visible curves"),
    "exp.report.ab": ("A-B 区间", "A-B range"),
    "exp.report.bookmarks": ("书签数", "Bookmarks"),
    "exp.report.sheet": ("汇总", "Summary"),
    "exp.report.sheet_bm": ("书签_{n}_{area}", "Bookmarks {n} {area}"),
    "x.time": ("时间", "Time"),
    # ===== 绘图区表头（P3-2）。这些控件长期存活，必须 set_text 绑定 =====
    "area.prev": ("上一个绘图区", "Previous plot area"),
    "area.next": ("下一个绘图区", "Next plot area"),
    "area.add": ("新建绘图区", "New plot area"),
    "area.copy": ("复制本绘图区到新绘图区", "Duplicate this plot area"),
    "area.copy_suffix": (" 副本", " copy"),
    "area.copy_no_derived": ("频谱等派生绘图区不能复制", "Derived areas can't be duplicated"),
    "area.close": ("关闭本绘图区（至少保留一个）",
                   "Close this plot area (keep at least one)"),
    "area.combo_tip": ("切换绘图区（右键可重命名/新建/关闭）",
                       "Switch area (right-click: rename / new / close)"),
    "area.layout": ("布局", "Layout"),
    "area.times": ("×", "×"),
    "area.rows_tip": ("子图行数", "Subplot rows"),
    "area.cols_tip": ("子图列数", "Subplot columns"),
    "area.grid": ("调整格数", "Adjust grid"),
    "area.grid_tip": (
        "自定义布局：每行/每列的格数可以不同\n拖子图右上角的 ⠿ 还能交换位置",
        "Custom layout: rows and columns can have different cell counts\n"
        "Drag the ⠿ handle at a subplot's top-right corner to swap positions"),
    "area.grid.rows": ("自定义每行格数…", "Custom cells per row…"),
    "area.grid.cols": ("自定义每列格数…", "Custom cells per column…"),
    "area.grid.equal": ("恢复等分网格", "Restore equal grid"),
    "area.cursor": ("游标", "Cursor"),
    "area.cursor_tip": (
        "游标显示效果：竖线 / 读数 / 时间块，可选作用于当前或全部子图",
        "Cursor display: line / readout / time block, for the current or all subplots"),
    "area.filter_tip": ("筛选数据（整区生效）", "Filter data (area-wide)"),
    "area.spec_tip": (
        "对当前子图可见曲线做频谱，另开一个「频谱」绘图区；只取 A-B 区间内的数据\n"
        "可选幅值/功率/功率谱密度/dB，支持窗函数与 Welch 分段",
        "Analyze visible curves in a new spectrum plot area using only the "
        "A-B range\nAmplitude / power / PSD / dB, with windows and Welch segmentation"),
    "area.ab_tip": (
        "双线 A-B：点一下开启，再点一下关闭\n区间统计（拖动竖线，其它子图跟着走）",
        "A-B cursors: click to turn on, click again to turn off\n"
        "Interval statistics (drag a line and other subplots follow)"),
    "area.bm": ("书签", "Bookmark"),
    "area.bm_tip": ("保存/切换常用的 A-B 区间",
                    "Save / switch frequently used A-B ranges"),
    "area.bm.save": ("保存当前 A-B…", "Save current A-B…"),
    "area.bm.manage": ("管理书签…", "Manage bookmarks…"),
    "area.ev": ("标记", "Mark"),
    "area.ev_tip": ("在任意时刻打标记，各子图同步一条竖线",
                    "Mark moments (takeoff / landing / stick input…); "
                    "a vertical line appears in every subplot"),
    "area.ev.add": ("添加标记", "Add mark"),
    "area.ev.manage": ("管理标记…", "Manage marks…"),
    "area.ev.clear": ("清空标记", "Clear marks"),
    "area.copy_tip": (
        "复制整个绘图区到剪贴板：2 倍分辨率位图，可直接粘贴进 Word/WPS",
        "Copy the whole plot area to the clipboard: 2x bitmap, "
        "ready to paste into Word/WPS"),
    # 有 SVG 时换用这条，而不是把译文当参数拼进去——参数不会跟着切语言
    "area.copy_tip_svg": (
        "复制整个绘图区到剪贴板：2 倍分辨率位图＋SVG 矢量，可直接粘贴进 Word/WPS",
        "Copy the whole plot area to the clipboard: 2x bitmap + SVG vector, "
        "ready to paste into Word/WPS"),
    "area.clear_tip": ("清空本区曲线（数据保留）",
                       "Clear curves in this area (data kept)"),
    "area.scale_tip": ("把所有子图缩放到各自数据范围",
                       "Fit every subplot to its data"),
    # ===== 子图右键菜单（P3-2）。每次弹出重建，用 tr() 直接渲染 =====
    "sub.edit_curves": ("更改曲线…", "Change curves…"),
    "sub.view3d": ("3D 视角", "3D view"),
    "sub.iso": ("等轴（iso）", "Isometric"),
    "sub.xy": ("XY 平面", "XY plane"),
    "sub.xz": ("XZ 平面", "XZ plane"),
    "sub.yz": ("YZ 平面", "YZ plane"),
    "sub.reset_view": ("复位视角", "Reset view"),
    "sub.to_2d": ("转为二维曲线", "Convert to 2D"),
    "sub.display": ("显示方式", "Display mode"),
    "sub.raw": ("原始值", "Raw values"),
    "sub.norm": ("归一化 0-1", "Normalize 0-1"),
    "sub.stack": ("堆叠显示", "Stacked"),
    "sub.noautoy": ("取消自动缩放纵轴范围", "Don't auto-fit Y range"),
    "tip.sub.noautoy": ("横轴缩放不再自动调整纵轴范围",
                        "X zoom no longer refits the Y range"),
    "sub.nosync": ("取消同步缩放", "Don't sync zoom"),
    "tip.sub.nosync": ("其他子图缩放时不缩放本图，横轴与数据范围都不随之变化",
                       "Other subplots' zoom won't move this one or change "
                       "its data range"),
    "sub.extremes": ("峰谷值", "Peak / valley"),
    "sub.annotation": ("添加文字标注…", "Add text annotation…"),
    "sub.arrow": ("添加箭头", "Add arrow"),
    "hint.arrow.draw": ("在画布上按住左键拖动绘制箭头；画完可拖两端调整，Esc 取消",
                        "Drag on the canvas to draw an arrow; drag either end to "
                        "adjust it later. Esc cancels"),
    "sub.titles": ("更改标题…", "Change titles…"),
    "sub.clear_tips": ("清除数据提示", "Clear data tips"),
    "sub.clear_tips_all": ("清除本区所有数据提示（{n} 个）",
                           "Clear all data tips in this area ({n})"),
    "hint.tips.cleared": ("已清除 {n} 个数据提示", "Cleared {n} data tips"),
    "legend.float_tip": ("按住拖到任意位置；双击收回本子图",
                         "Drag anywhere; double-click to put it back"),
    "sub.clear": ("清空本子图", "Clear this subplot"),
    "sub.copy": ("复制子图到剪贴板", "Copy subplot to clipboard"),
    "sub.copy_new": ("复制到新绘图区", "Copy to new plot area"),
    "sub.export": ("导出子图…", "Export subplot…"),
    # ===== 绘图区/子图的提示、对话框与频谱（P3-2b）=====
    "dlg.layout.title": ("自定义布局", "Custom layout"),
    "dlg.layout.prompt_row": ("每行格数（逗号分隔，如 2,3,1）：",
                              "Cells per row (comma-separated, e.g. 2,3,1):"),
    "dlg.layout.prompt_col": ("每列格数（逗号分隔，如 1,2）：",
                              "Cells per column (comma-separated, e.g. 1,2):"),
    "dlg.annotation.title": ("添加文字标注", "Add text annotation"),
    "dlg.annotation.prompt": ("文字：", "Text:"),
    "dlg.bm.title": ("保存区间书签", "Save interval bookmark"),
    "dlg.bm.prompt": ("名称：", "Name:"),
    "dlg.bm.default": ("区间 {n}", "Range {n}"),
    "dlg.ev.clear_title": ("清空标记", "Clear marks"),
    "dlg.ev.clear_msg": ("删除全部 {n} 个标记？", "Delete all marks ({n})?"),
    "hint.indep.title": ("独立 Y 轴", "Independent Y axis"),
    # 默认名字在"生成那一刻"渲染一次，之后就是数据：切语言不会改已起的名字。
    "name.subplot": ("子图 {n}", "Subplot {n}"),
    "name.area": ("绘图区 {n}", "Plot area {n}"),
    "name.event": ("标记 {n}", "Mark {n}"),
    "tip.drop_swap": ("按住拖到另一个子图：交换位置",
                      "Drag onto another subplot to swap positions"),
    "hint.filter.none": ("还没有可筛选的数据列，先载入数据",
                         "No filterable data columns yet — load data first"),
    "hint.filter.applied": (
        "跨数据源筛选（依据 {src}）：{n} 个条件，{src} 命中 {kept}/{rows} 行；"
        "其他数据源按横轴区间同步裁剪",
        "Cross-source filter (base {src}): conditions {n}; "
        "{src} matched {kept}/{rows} rows; other sources trimmed by X range"),
    "hint.filter.cleared": ("已清除筛选", "Filter cleared"),
    "hint.filter.tip": (
        "整区跨数据源筛选：规则在依据数据源上算成横轴区间，作用于本区所有数据源。",
        "Area-wide cross-source filter: rules on the base source become X "
        "ranges applied to every source in this area."),
    "hint.filter.set": ("已设 {n} 个筛选条件", "Conditions set: {n}"),
    "hint.filter.source": ("依据数据源：{src}", "Base source: {src}"),
    "hint.filter.x": ("横轴：{x}", "X axis: {x}"),
    "hint.filter.conds": ("条件：", "Conditions:"),
    "hint.filter.auto_time": ("自动时间列", "Auto time column"),
    "hint.ab.on": ("双线 A-B：区间统计（拖动任一格的竖线，其它子图跟着走）",
                   "A-B cursors: interval statistics "
                   "(drag a line in any subplot; the others follow)"),
    "hint.ab.off": ("已关闭游标", "Cursors off"),
    "hint.ev.none": ("当前没有标记", "No marks"),
    "hint.ev.cleared": ("已清空 {n} 个标记", "Marks cleared: {n}"),
    "hint.bm.saved": ("已保存区间书签：{name}", "Interval bookmark saved: {name}"),
    "hint.bm.applied": ("已切换到书签：{name}", "Switched to bookmark: {name}"),
    "hint.bm.no_ab": ("先打开 A-B 双游标，再保存区间书签",
                      "Turn on A-B cursors before saving an interval bookmark"),
    "hint.clear.empty": ("本绘图区没有曲线可清", "No curves to clear in this area"),
    "hint.clear.done": ("已清空本区 {n} 条曲线", "Curves cleared from this area: {n}"),
    "hint.curves.copy": ("已复制 {n} 条曲线：点目标子图，按 Ctrl+V 粘贴",
                         "Copied {n} curve(s): click the target subplot, then Ctrl+V to paste"),
    "hint.curves.cut": ("已剪切 {n} 条曲线：点目标子图，按 Ctrl+V 粘贴",
                        "Cut {n} curve(s): click the target subplot, then Ctrl+V to paste"),
    "hint.curves.paste": ("已粘贴 {n} 条曲线", "Pasted {n} curve(s)"),
    "hint.curves.empty": ("当前子图没有可复制的曲线",
                          "No curves to copy in this subplot"),
    "hint.curves.none": ("剪贴板里没有可粘贴的曲线", "No curves to paste"),
    "hint.curves.same": ("这些曲线已经在当前子图里",
                         "These curves are already in this subplot"),
    "spec.no_curves": ("当前子图没有曲线，无法做频谱",
                       "No curves in this subplot; cannot compute a spectrum"),
    "spec.already": ("这已经是频谱图，不能再做一次频谱分析",
                     "Already a spectrum — cannot analyze again"),
    "spec.already_short": ("已是频谱图", "Already a spectrum"),
    "spec.need_ab": ("请先开启 A-B 区间，再对区间内数据做频谱",
                     "Turn on the A-B interval before computing a spectrum"),
    "spec.need_ab_short": ("需先开 A-B 区间", "A-B interval required"),
    "spec.no_ab_ev": ("频谱图不支持 A-B 区间与标记",
                      "A-B interval and time marks are unavailable on spectra"),
    "spec.too_few": ("没有足够的数据点做频谱（每条至少 8 点）",
                     "Not enough points for a spectrum (at least 8 per curve)"),
    "spec.freq_hz": ("频率 (Hz)", "Frequency (Hz)"),
    "spec.freq_inv": ("频率 (1/{xlabel})", "Frequency (1/{xlabel})"),
    "spec.freq_sample": ("频率 (1/采样)", "Frequency (1/sample)"),
    "spec.area_name": ("频谱 · {name}", "Spectrum · {name}"),
    "spec.span_ab": ("（取 A-B 区间）", " (A-B range)"),
    "spec.seg_note": ("，{n} 段平均", ", segments averaged: {n}"),
    "spec.done": ("已生成 {n} 条频谱{span}{seg}，见新绘图区",
                  "Spectra generated: {n}{span}{seg}. See the new plot area."),
    "spec.yamp": ("幅值", "Amplitude"),
    "spec.ypower": ("功率", "Power"),
    "spec.ypsd": ("功率谱密度", "Power spectral density"),
    "spec.ydb": ("幅值 (dB)", "Amplitude (dB)"),
}

_RAW.update({
    # ===== P3-3：主窗口 / 文件树 / 状态栏 =====
    "err.no_numeric_col": ("：没有找到可用的数值列", ": no usable numeric columns"),
    "err.no_plottable_col": ("{base}: 没找到可画的数值列（用 --list-columns 看列名）",
                             "{base}: no plottable numeric columns (use --list-columns to list names)"),
    "lbl.date_suffix": ("（日期）", " (date)"),
    "main.status.nothing_undo": ("没有可撤销的操作", "Nothing to undo"),
    "main.status.undone": ("已撤销", "Undone"),
    "main.status.nothing_redo": ("没有可重做的操作", "Nothing to redo"),
    "main.status.redone": ("已重做", "Redone"),
    "main.recover.title": ("恢复上次会话", "Restore last session"),
    "main.recover.text": (
        "检测到上次没有正常退出，要恢复当时的绘图吗？\n（{files} 个数据文件，{areas} 个绘图区）",
        "The last session did not exit normally. Restore its plot?\n({files} data files, {areas} plot areas)"),
    "main.close.title": ("关闭 {name}", "Close {name}"),
    "main.close.unsaved": ("当前绘图还没保存，要先保存吗？",
                           "Current plot is unsaved. Save it first?"),
    "main.path.title": ("工作目录", "Working directory"),
    "main.path.enter": ("输入目录后回车", "Type a directory and press Enter"),
    "main.path.parent": ("上一级目录", "Parent directory"),
    "main.path.browse": ("浏览目录…", "Browse…"),
    "tree.files.title": ("文件", "Files"),
    "tree.files.tip": ("点击折叠/展开；双击文件载入",
                       "Click to fold; double-click a file to load"),
    "tree.size": ("大小", "Size"),
    "tree.modified": ("修改时间", "Modified"),
    "tree.files.tree_tip": (
        "文件夹：双击进入\n数据文件（csv/txt/tsv/dat/xlsx）：双击载入，选中多个后按 Enter 一起载入\n"
        "绘图设置（json）：双击载入工程，会按工程里的文件和布局重铺当前绘图区\n"
        "灰色文件不能载入，只是列出来便于对照\n右键可在资源管理器中打开",
        "Folder: double-click to open\nData file (csv/txt/tsv/dat/xlsx): double-click to load; "
        "select several, then Enter\nPlot settings (json): double-click to restore the project; "
        "rebuilds the current plots from the files and layout saved in it\n"
        "Grayed-out files cannot be loaded; listed for reference only\n"
        "Right-click to open in File Explorer"),
    "tree.workspace.title": ("工作区", "Workspace"),
    "tree.workspace.tip": ("点击折叠/展开工作区", "Click to collapse/expand workspace"),
    # 工作区顶上那条"组名行栈"：一行都没滚出去时写这句，滚进某组后
    # 依次摞上"滚出视口的组名"，最后一行就是正在看的那一组（见 cvsticky）
    "tree.group_summary": ("{n} 个数据组", "{n} data groups"),
    "tree.group_summary.tip": ("往下滚时，滚出视口的组名会一行行摞在这里，点哪行跳哪组",
                               "As you scroll, the groups above are stacked here; "
                               "click a row to jump to that group"),
    "tree.sticky_more": ("↑ 前面还有 {n} 组", "↑ {n} groups above"),
    "tree.sticky_more.tip": ("点这里挑一个跳过去", "Click to pick one above"),
    "tree.collapse_all": ("全部折叠", "Collapse all"),
    "tree.collapse_all.tip": ("折叠/展开所有文件分组", "Collapse/expand all file groups"),
    "tree.filter.ph": ("过滤列名…", "Filter column names…"),
    "tree.tree.tip": ("勾选列名画到当前子图",
                      "Check a column to plot it in the current subplot"),
})
_RAW.update({
    # ===== P3-3：语言 / 关于 / A-B 面板 / 绘图区 =====
    "lang.zh": ("中文", "Chinese"), "lang.en": ("English", "English"),
    # status.lang.zh/en 与 hint.theme 已删：切主题/切语言不再弹提示——菜单勾选
    # 与整窗换色本身就是反馈，右下角只留给需要解释的操作结果。
    "ab.title": ("A-B 区间统计", "A-B interval statistics"),
    "btn.truth": ("设置参考值", "Set reference"),
    "tip.truth.button": ("逐条设 RMSE 参考：常量或某一列",
                         "Set RMSE reference per curve: constant or column"),
    "btn.export_stats": ("导出统计", "Export stats"),
    "tip.export_stats": ("导出 A-B 统计表为 CSV",
                         "Export A-B statistics to CSV"),
    "ab.info": ("A = {a}    B = {b}    间隔 {span}    {n} 条曲线",
                "A = {a}    B = {b}    span {span}    {n} curves"),
    "ab.hint": ("开启绘图区头部的「A-B 分析」后，这里给出区间统计",
                "Enable 'A-B analysis' in the plot header to see interval stats here"),
    "ab.truth_count": ("{n}/{total} 条设了参考值", "{n}/{total} curves have references"),
    "ab.plot_first": ("先画曲线、打开 A-B 分析，再设参考值",
                      "Plot curves and enable A-B analysis before setting references"),
    "area.rename": ("重命名本绘图区…", "Rename this plot area…"),
    "area.zoom_suffix": (" 放大", " zoomed"),
    "area.copied": ("已复制到新绘图区：{name}", "Copied to new plot area: {name}"),
    "area.applied_suffix": ("（套用）", " (applied)"),
    "tree.menu.apply_settings": ("套用当前绘图区设置到本数据源…",
                                  "Apply current plot settings to this source…"),
    "dlg.apply.window": ("跨数据源套用绘图设置", "Apply plot settings across sources"),
    "dlg.apply.src": ("模板绘图区：{area}　数据源：{group}",
                      "Template area: {area}   Source: {group}"),
    "dlg.apply.target": ("目标数据源：{group}", "Target source: {group}"),
    "dlg.apply.where": ("套用到", "Apply to"),
    "dlg.apply.new_area": ("新建绘图区", "New plot area"),
    "dlg.apply.hint": ("按列序号对应：模板第 N 列套到目标第 N 列；"
                       "目标缺少的列自动跳过。可取消勾选不需要的列。",
                       "Match by column position: template column N maps to "
                       "target column N. Missing columns are skipped; uncheck "
                       "columns you do not want."),
    "dlg.apply.hdr_pick": ("套用", "Use"),
    "dlg.apply.hdr_idx": ("列序", "No."),
    "dlg.apply.hdr_src": ("模板列", "Template column"),
    "dlg.apply.hdr_dst": ("目标列", "Target column"),
    "dlg.apply.none": ("— 无对应列 —", "— no matching column —"),
    "dlg.apply.scope_layout": ("布局与每格显示内容", "Layout and per-cell content"),
    "dlg.apply.scope_style": ("曲线与子图样式", "Curve and subplot styles"),
    "dlg.apply.scope_analysis": ("A-B 区间与标记", "A-B interval and marks"),
    "dlg.apply.scope_filter": ("筛选规则", "Filter rules"),
    "dlg.apply.no_cols": ("两个数据源没有可对应的列", "No matching columns between the two sources"),
    "dlg.apply.done": ("已把「{src}」的设置套用到「{dst}」",
                       "Applied settings from {src} to {dst}"),
    "dlg.apply.same": ("目标数据源与模板相同，仍按列序号套用一次",
                       "Target is the same source as the template; applying by column position anyway"),
    "area.keep_one": ("至少保留一个绘图区", "Keep at least one plot area"),
    "area.rename_title": ("重命名绘图区", "Rename plot area"),
    "area.name_prompt": ("名称：", "Name: "),
    "style.updated": ("样式已更新（{scope}）", "Style updated ({scope})"),
})
_RAW.update({
    # ===== P3-3：文件区 / 载入 / 重载 / 自定义数据 / CLI =====
    "status.dir_missing": ("目录不存在：{path}", "Directory does not exist: {path}"),
    "status.dir_read_fail": ("读目录失败：{exc}", "Failed to read directory: {exc}"),
    "tree.enter_dir": (" · 双击进入", " · double-click to open"),
    "tree.parent_dir": ("..", ".."),
    "tree.parent_dir_tip": ("上一级：{path}",
                            "Parent: {path}"),
    "tree.modified_tip": (" · 改于 {time}", " · modified {time}"),
    "tree.not_data": (" · 非数据文件", " · not a data file"),
    "tree.project_tip": (" · 工程文件", " · project file"),
    "tree.loaded": (" · 已载入", " · loaded"),
    "tree.empty_dir": ("{path} 是空目录", "{path} is an empty directory"),
    "tree.no_data_files": ("{path} 下没有可载入的数据文件（{exts}）",
                           "{path} has no loadable data files ({exts})"),
    "dlg.pick_workdir": ("选择工作目录", "Select working directory"),
    "status.no_selected_data": ("选中项里没有可载入的数据文件", "No loadable data files in selection"),
    "status.skipped_n": ("已跳过 {n} 个文件夹/非数据文件", "Skipped {n} folders/non-data files"),
    "err.not_data_support": ("{name}：不是数据文件，只支持 {exts}",
                             "{name}: not a data file; only {exts} are supported"),
    "menu.open_folder": ("打开此文件夹", "Open this folder"),
    "menu.open_workdir": ("在资源管理器中打开工作目录", "Open working directory in Explorer"),
    "err.open_failed": ("打开失败：{exc}", "Failed to open: {exc}"),
    "status.cols_none": ("{name}：没有选择任何列，已跳过",
                         "{name}: no columns selected, skipped"),
    "status.cols_cancel": ("{name}：已取消列选择", "{name}: column selection cancelled"),
    "status.loaded_n": ("已载入 {ok} 个文件，工作区共 {groups} 组 / {points} 点，默认全不选",
                        "Loaded {ok} files; workspace has {groups} groups / {points} points, none selected"),
    "status.load_failed": ("载入失败：{msg}", "Load failed: {msg}"),
    "status.load_cancelled": ("已取消载入（已载入 {ok} 个文件）",
                              "Load cancelled ({ok} files loaded)"),
    "dlg.loading.title": ("正在载入数据", "Loading data"),
    "dlg.loading.ready": ("准备读取数据…", "Preparing to read data…"),
    "dlg.loading.label": ("正在读取 {name}（{i}/{n}）… {pct}%",
                          "Reading {name} ({i}/{n})… {pct}%"),
    "dlg.loading.cancelling": ("正在取消…", "Cancelling…"),
    "err.data_missing_reload": ("数据文件不存在，无法重新载入", "Data file not found; cannot reload"),
    "err.reload_failed": ("重新载入失败：{exc}", "Reload failed: {exc}"),
    "status.reloaded": ("已重新载入：{name}", "Reloaded: {name}"),
    "dlg.data_dir": ("数据目录", "Data directory"),
    "status.relocated_n": ("已重定位 {n} 个数据文件", "Relocated {n} data files"),
    "status.relocate_none": ("在所选目录里没有找到同名文件",
                             "No file with the same name found in the chosen directory"),
    "name.derived": ("派生{n}", "Derived {n}"),
    "err.no_data_group": ("没有可用的数据组", "No data groups available"),
    "status.derived_added": ("已添加自定义数据：{name}", "Custom data added: {name}"),
    "status.processed_added": ("已生成处理曲线：{name}", "Processed curve generated: {name}"),
    "status.load_first_derived": ("先载入数据再建自定义数据", "Load data before creating custom data"),
    "dlg.open_data": ("打开数据文件（可多选）", "Open data files (multiple allowed)"),
    "file.filter.data": ("数据文件 (*.csv *.txt *.tsv *.dat *.tab *.xlsx *.xlsm);;所有文件 (*)",
                         "Data files (*.csv *.txt *.tsv *.dat *.tab *.xlsx *.xlsm);;All files (*)"),
    "status.title_groups": ("{name} — {n} 组数据", "{name} — {n} data groups"),
    "status.readout_more": ("    …共 {n} 条", "    …{n} items total"),
    # ----- CLI -----
    "cli.description": ("{name} {version} — 通用曲线查看器", "{name} {version} — general-purpose curve viewer"),
    "arg.csv.metavar": ("文件", "FILE"),
    "arg.csv.help": ("载入数据文件（csv/txt/tsv/dat/xlsx），可重复给出多个",
                     "Load data files (csv/txt/tsv/dat/xlsx); repeatable"),
    "arg.x.help": ("指定 X 轴列名；none 表示用序号", "Specify X-axis column; 'none' uses row index"),
    "arg.columns.help": ("只画这些列，逗号分隔（列名）", "Plot only these columns (comma-separated)"),
    "arg.select.help": ("载入后自动勾选这些列（逗号分隔）", "Auto-select these columns after load (comma-separated)"),
    "arg.rows.help": ("子图行数（默认 2）", "Subplot rows (default 2)"),
    "arg.cols.help": ("子图列数（默认 2）", "Subplot columns (default 2)"),
    "arg.keep.help": ("保留全零/常量列", "Keep all-zero/constant columns"),
    "arg.list.help": ("列出 CSV 的列名后退出", "List CSV column names and exit"),
    "arg.workdir.help": ("启动时的工作目录", "Working directory at startup"),
    # —— 工程文件（.cvproj.json）——
    "arg.project.metavar": ("工程", "PROJECT"),
    "arg.project.help": ("打开工程文件（.cvproj.json），布局/样式/AB/事件一并还原；"
                         "与 --csv 二选一",
                         "Open a project file (.cvproj.json) restoring layout, styles, "
                         "A-B range and events; mutually exclusive with --csv"),
    "arg.saveproj.metavar": ("工程", "PROJECT"),
    "arg.saveproj.help": ("把当前数据与全部绘图设置存成工程文件后退出（与 --project 合用"
                          "即“读入—改—存回”）",
                          "Save the current data and all plot settings to a project file and "
                          "exit (with --project: load, tweak, save back)"),
    "arg.relocate.metavar": ("目录", "DIR"),
    "arg.relocate.help": ("工程里的数据文件找不到时，到这个目录按文件名查找",
                          "Directory to search by filename when the project's data files "
                          "are missing"),
    "cli.list_needs_csv": ("--list-columns 需要同时给 --csv", "--list-columns requires --csv as well"),
    "cli.error": ("错误：{msg}", "Error: {msg}"),
    "cli.index_word": ("序号", "Number"),
    "cli.no_column_x": ("错误：没有名为 {want!r} 的列，无法作为 X 轴",
                        "Error: no column named {want!r} cannot be used as X axis"),
    "cli.near_cols": ("  相近的列：{names}", "  Similar columns: {names}"),
    "cli.list_hint": ("  用 --list-columns 查看全部列名；用 --x none 改用序号",
                      "  Use --list-columns to list all names; use --x none for indices"),
    "cli.warn_missing": ("警告：这些列不存在，已忽略：{names}",
                         "Warning: these columns do not exist and were ignored: {names}"),
    "cli.err_columns_none": ("错误：--columns 没有匹配到任何列", "Error: --columns matched no columns"),
    "cli.warn_select_none": ("警告：--select 没有匹配到任何列：{names}",
                             "Warning: --select matched no columns: {names}"),
    # ----- CLI：工程文件（--project / --save-project / --relocate） -----
    "cli.project_xor_csv": ("--project 与 --csv 不能同时给：工程文件里已经记着数据文件清单",
                            "--project and --csv cannot be combined: the project already "
                            "lists its data files"),
    "cli.project_no_cols": ("--project 不与 --columns / --x 合用：工程里已经存着列选择与横轴，"
                            "要改请在界面里改完重存一次",
                            "--project cannot be combined with --columns / --x: the project "
                            "already stores its column selection and X axis"),
    "cli.proj_no_file": ("找不到工程文件：{path}", "No such project file: {path}"),
    "cli.proj_data_missing": ("工程引用的 {n} 个数据文件不存在：",
                              "{n} data file(s) referenced by the project are missing:"),
    "cli.proj_relocate_hint": ("  用 --relocate 目录 指到这些文件现在所在的文件夹",
                               "  Use --relocate DIR to point at the folder they live in now"),
    "cli.proj_load_failed": ("工程载入失败：{path}（文件可能损坏或不是工程文件）",
                             "Failed to load project: {path} (corrupt or not a project file)"),
    "cli.proj_nothing_to_save": ("没有数据可存成工程（先给 --csv 或 --project）",
                                 "Nothing to save (provide --csv or --project first)"),
    "cli.proj_save_failed": ("工程存盘失败：{path}", "Failed to save project: {path}"),
    "cli.saved_proj": ("已保存工程：{path}", "Project saved: {path}"),
    # ----- CLI：无头导出（--export-png / --stats-out） -----
    "arg.export.metavar": ("路径", "PATH"),
    "arg.export.help": ("无头导出绘图区图片后退出（扩展名定格式：png/jpg/webp/bmp/svg/pdf）",
                        "Render the plot area to an image and exit (format by extension: png/jpg/webp/bmp/svg/pdf)"),
    "arg.stats.metavar": ("路径", "PATH"),
    "arg.stats.help": ("无头导出曲线统计后退出（.csv / .json / .xlsx）",
                       "Write per-curve statistics and exit (.csv / .json / .xlsx)"),
    "arg.size.help": ("无头出图的画布尺寸，如 1600x900（默认 1600x900）",
                      "Canvas size for headless images, e.g. 1600x900 (default 1600x900)"),
    "arg.ab.metavar": ("A,B", "A,B"),
    "arg.ab.help": ("统计/出图区间，如 2026-07-01 10:00:00,2026-07-01 10:05:00",
                    "Range for stats/plot, e.g. 2026-07-01 10:00:00,2026-07-01 10:05:00"),
    "arg.json.help": ("把结果以 JSON 打到 stdout（给程序读）",
                      "Print the result as JSON on stdout (for programs)"),
    "arg.theme.help": ("主题：light / dark（默认沿用上次设置）",
                       "Theme: light / dark (defaults to the last used)"),
    "cli.headless_needs_data": ("--export-png / --stats-out 需要同时给 --csv 或 --project",
                                "--export-png / --stats-out require --csv or --project"),
    "cli.bad_size": ("尺寸写法不对：{text}（应为 1600x900 这样的“宽x高”）",
                     "Bad size: {text} (expected WIDTHxHEIGHT such as 1600x900)"),
    "cli.size_too_small": ("尺寸太小：{w}x{h}（最小 {minw}x{minh}）",
                           "Size too small: {w}x{h} (min {minw}x{minh})"),
    "cli.size_too_big": ("尺寸超出上限：单边最多 {n} 像素",
                         "Size too large: at most {n} px per side"),
    "cli.bad_ab": ("区间写法不对：{text}（应为 A,B 两个值）",
                   "Bad range: {text} (expected two values A,B)"),
    "cli.bad_ab_value": ("区间端点认不出：{value}（用数字或完整日期时间）",
                         "Cannot read range endpoint: {value} (use a number or full date-time)"),
    "cli.ab_empty": ("区间两端相同，没有可取的数据",
                     "Range endpoints are equal; nothing to select"),
    "cli.no_area": ("没有可导出的绘图区", "No plot area to export"),
    "cli.bad_image_ext": ("不认识的图片扩展名：.{ext}", "Unknown image extension: .{ext}"),
    "cli.write_failed": ("写文件失败：{path}", "Failed to write: {path}"),
    "cli.render_failed": ("渲染失败（画布太小或还没布局好）",
                          "Render failed (canvas too small or not laid out)"),
    "cli.no_series": ("没有可见曲线，统计为空（用 --select 勾选列）",
                      "No visible curves; nothing to summarize (use --select)"),
    "cli.saved_img": ("已保存图片：{path}", "Image saved: {path}"),
    "cli.saved_stats": ("已保存统计：{path}（{n} 条曲线）",
                        "Statistics saved: {path} ({n} curves)"),
    "cli.stats.sheet": ("统计", "Statistics"),
    "cli.col.file": ("文件", "File"),
    "cli.col.label": ("曲线", "Curve"),
    "cli.col.xkind": ("横轴类型", "X axis"),
    "cli.col.x0": ("起点", "Start"),
    "cli.col.x1": ("终点", "End"),
    "cli.col.n": ("点数", "Points"),
    "cli.col.span": ("跨度", "Span"),
    "cli.col.min": ("最小", "Min"),
    "cli.col.max": ("最大", "Max"),
    "cli.col.mean": ("平均", "Mean"),
    "cli.col.median": ("中位", "Median"),
    "cli.col.std": ("标准差", "Std dev"),
    "cli.col.rms": ("有效值", "RMS"),
    "cli.col.p2p": ("峰峰值", "Peak-to-peak"),
    "cli.col.zc": ("过零次数", "Zero crossings"),
    "cli.col.slope": ("斜率", "Slope"),
    "cli.col.first": ("首值", "First"),
    "cli.col.last": ("末值", "Last"),
    "cli.col.delta": ("变化量", "Delta"),
    "cli.xkind.time": ("时间", "time"),
    "cli.xkind.value": ("数值", "value"),
    "cli.xkind.index": ("序号", "index"),
})
_RAW.update({
    "area.close_short": ("关闭本绘图区", "Close this plot area"),
})
_RAW.update({
    "expr.empty": ("表达式为空", "Expression is empty"),
    "expr.no_column": ("没有数值列：{name}", "No numeric column: {name}"),
    "expr.not_allowed": ("表达式里不允许：{node}", "Not allowed in expression: {node}"),
    "expr.complex": ("不支持复数", "Complex numbers are not supported"),
    "expr.pow_too_large": ("指数过大（绝对值不能超过 {limit}）",
                           "Exponent too large (absolute value must be ≤ {limit})"),
    "expr.only_builtins": ("只能调用 sin/cos/col/deriv/smooth 等内置函数",
                           "Only built-ins like sin/cos/col/deriv/smooth are allowed"),
    "expr.eval_failed": ("表达式算不了：{exc}", "Cannot evaluate expression: {exc}"),
    "expr.length_mismatch": ("结果长度 {shape} 与数据行数 {rows} 不一致",
                             "Result length {shape} does not match {rows} data rows"),
    "expr.enu_shape": ("经纬、高度三列长度必须一致",
                       "Longitude, latitude and height arrays must have equal length"),
})
_RAW.update({
    "hdr.column": ("列{n}", "Column {n}"),
    "err.data.no_table": ("文件里没有可用的表格数据", "No usable tabular data in file"),
    "err.data.header_only": ("只有表头，没有数据行", "Header only, no data rows"),
    "err.data.bad_xlsx": ("{name}：不是有效的 xlsx", "{name}: not a valid xlsx"),
    "err.data.workbook_empty": ("{name}：工作簿里没有数据", "{name}: no data in workbook"),
    "err.data.xls_unsupported": ("{name}：旧版 .xls 不支持，请另存为 .xlsx 或 CSV",
                                  "{name}: legacy .xls unsupported; save as .xlsx or CSV"),
    "err.data.no_columns": ("没有选择任何列", "No columns selected"),
})
_RAW.update({
    "span.days_int": ("{n} 天", "{n} days"),
    "span.days_float": ("{n} 天", "{n} days"),
})
_RAW.update({
    "plot.stacked_norm": ("归一化（堆叠）", "Normalized (stacked)"),
    "hint.marks_budget": ("当前视野约 {n} 个点，超过上限 {max}：这一屏不画标记，放大后自动恢复",
                          "About {n} points in view, over the {max} limit: markers are hidden this screen and return when you zoom in"),
    "hint.tip.miss": ("按住 Shift 点击曲线上的数据点即可添加数据提示",
                      "Shift-click a data point on a curve to add a data tip"),
    "hint.tip.added": ("已添加数据提示：拖方点沿线滑动，拖文字换贴角，Delete 删除",
                       "Data tip added: drag the square along the curve, drag the text to change its corner, Delete to remove"),
    "dlg.annotation.edit": ("编辑文字标注", "Edit text annotation"),
    "btn.annotation": ("标注", "Annotation"),
})
_RAW.update({
    "dlg.add_curve.title": ("添加曲线", "Add curve"),
    "dlg.add_curve.empty": ("工作区里没有可添加的曲线了", "No more curves in the workspace to add"),
})
_RAW.update({
    "proj.no_data": ("还没有数据可存", "No data to save"),
    "proj.save_title": ("保存绘图", "Save plot"),
    "proj.filter": ("曲线工程 (*.json);;所有文件 (*)", "Curve project (*.json);;All files (*)"),
    "proj.save_failed": ("保存失败：{exc}", "Save failed: {exc}"),
    "proj.saved": ("绘图已保存：{name}", "Plot saved: {name}"),
    "proj.load_title": ("载入绘图", "Load plot"),
    "proj.load_failed": ("载入失败：{exc}", "Load failed: {exc}"),
    "proj.relocate_prompt": ("数据文件已移动，请选择新的数据目录",
                             "Data files have moved; choose the new data directory"),
    "proj.relocated_n": ("已重新定位 {n} 个数据文件", "Relocated {n} data files"),
    "proj.data_missing": ("工程文件里记的数据文件都不在了",
                          "Data files recorded in the project are all missing"),
    "proj.loaded": ("已载入绘图：{name}", "Plot loaded: {name}"),
})
_RAW.update({
    "tree.cleared": ("工作区已清空", "Workspace cleared"),
    "tree.group": ("{arrow} {tag}  ({n} 列)", "{arrow} {tag}  ({n} columns)"),
    "tree.group_tip": ("{path}", "{path}"),
    "tree.group_x_tip": ("{path} · X={x}", "{path} · X={x}"),
    "tree.series_tip": ("{n} 点，范围 {lo} ~ {hi}", "{n} points, range {lo} ~ {hi}"),
    "tree.x_mark_tip": (" · 当前 X 轴", " · current X axis"),
    "tree.x_axis_title": ("X 轴数据列 — {tag}", "X-axis column — {tag}"),
    "tree.x_auto_restored": ("{tag}：横轴恢复为自动时间列", "{tag}: X-axis restored to auto time"),
    "tree.x_set": ("{tag}：横轴 = {label}", "{tag}: X axis = {label}"),
    "tree.x_set_bj": ("{tag}：横轴 = {label}（北京时间，按 hh:mm:ss 显示）",
                      "{tag}: X axis = {label} (Beijing time, hh:mm:ss)"),
    "tree.expand_all": ("全部展开", "Expand all"),
    "tree.menu.clear": ("清空整个工作区…", "Clear entire workspace…"),
    "tree.menu.reload": ("重新载入该文件", "Reload this file"),
    "tree.menu.derived": ("自定义数据…", "Custom data…"),
    "tree.menu.set_x": ("设置 X 轴数据列…", "Set X-axis column…"),
    "tree.menu.remove": ("从工作区移除该文件", "Remove file from workspace"),
    "tree.menu.auto_x": ("恢复为自动时间列", "Restore auto time column"),
    "tree.menu.rename_group": ("重命名数据组…", "Rename data set…"),
    "tree.menu.rename_cols": ("重命名列…", "Rename columns…"),
    "tree.clear_title": ("清空工作区", "Clear workspace"),
    "tree.clear_ask": ("移除全部已载入的数据？", "Remove all loaded data?"),
    # ---- 重命名（只改显示，不动原始文件） ----
    "dlg.rename.window": ("重命名数据组", "Rename data set"),
    "dlg.rename.label": ("显示名", "Display name"),
    "dlg.rename.hint": ("只改工作区和图例上显示的名字，原始文件名与数据不变；"
                        "设置会随程序保存，下次打开沿用。",
                        "Only the name shown in the workspace and legend changes; "
                        "the source file and its data stay untouched. The setting is "
                        "saved and reused next time."),
    "dlg.rename_cols.window": ("重命名列 — {tag}", "Rename columns — {tag}"),
    "dlg.rename_cols.hint": ("左边是文件里的原列名，右边改成你想看到的名字："
                             "只影响界面显示（树、图例、轴标题、导出表头），"
                             "原始文件一个字节都不改。",
                             "Left is the original column name in the file, right is "
                             "the name you want to see. Only the interface changes "
                             "(tree, legend, axis titles, exported headers); the "
                             "source file is left byte-for-byte untouched."),
    "dlg.rename_cols.col_orig": ("原列名", "Original"),
    "dlg.rename_cols.col_new": ("显示名", "Display name"),
    "dlg.rename_cols.reset": ("全部恢复原名", "Reset all names"),
    "err.rename.empty": ("名字不能为空。", "Name cannot be empty."),
    "err.rename.dup": ("已经有同名的列：{name}", "A column with this name exists: {name}"),
    "status.rename_group": ("数据组已改名为 {name}（原始文件未改）",
                            "Data set renamed to {name} (source file untouched)"),
    "status.rename_cols": ("已改 {n} 个列名（原始文件未改）",
                           "Renamed {n} columns (source file untouched)"),
    "status.rename_reset": ("列名已全部恢复原名", "All column names reset"),
})
_RAW.update({
    "exp.filter.png": ("PNG 图片 (*.png)", "PNG image (*.png)"),
    "exp.filter.svg": ("SVG 矢量图 (*.svg)", "SVG vector (*.svg)"),
    "exp.filter.pdf": ("PDF 文档 (*.pdf)", "PDF document (*.pdf)"),
    "exp.filter.jpg": ("JPEG 图片 (*.jpg *.jpeg)", "JPEG image (*.jpg *.jpeg)"),
    "exp.filter.bmp": ("BMP 图片 (*.bmp)", "BMP image (*.bmp)"),
    "exp.filter.tif": ("TIFF 图片 (*.tif *.tiff)", "TIFF image (*.tif *.tiff)"),
    "exp.filter.webp": ("WebP 图片 (*.webp)", "WebP image (*.webp)"),
    "exp.report.dialog": ("导出统计报告", "Export statistics report"),
    "exp.report.filter": ("Excel 工作簿 (*.xlsx)", "Excel workbook (*.xlsx)"),
    "exp.report.failed": ("导出报告失败：{exc}", "Export report failed: {exc}"),
    "exp.report.saved": ("统计报告已导出：{name}", "Statistics report exported: {name}"),
    "exp.ab.none": ("当前没有可导出的 A-B 统计（先打开 A-B 分析）",
                    "No A-B stats to export (enable A-B analysis first)"),
    "exp.ab.dialog": ("导出统计结果", "Export statistics"),
    "exp.ab.saved": ("统计已导出：{name}", "Statistics exported: {name}"),
    "exp.ab.failed": ("导出失败：{exc}", "Export failed: {exc}"),
    "exp.err.no_points": ("没有可导出的数据点", "No data points to export"),
    "exp.data.default_name": ("曲线数据.csv", "curve_data.csv"),
    "exp.data.dialog": ("导出数据", "Export data"),
    "exp.data.filter": ("CSV (*.csv);;所有文件 (*)", "CSV (*.csv);;All files (*)"),
    "exp.no_curves": ("没有可导出的曲线（先勾选曲线）", "No curves to export (select curves first)"),
    "exp.data.failed": ("导出失败：{exc}", "Export failed: {exc}"),
    "exp.data.saved": ("数据已导出：{name}（{n} 条曲线）",
                       "Data exported: {name} ({n} curves)"),
    "exp.batch.dialog": ("批量导出图片", "Batch export images"),
    "exp.batch.format": ("图片格式：", "Image format: "),
    "exp.batch.folder": ("选择导出文件夹", "Select export folder"),
    "exp.batch.none": ("没有导出任何图片", "No images exported"),
    "exp.batch.done": ("批量导出完成：{n} 张图 → {folder}",
                       "Batch export complete: {n} images → {folder}"),
    "exp.too_small": ("绘图区只有 {w}×{h}，导出会缺内容：请把窗口或分隔条拉大后再导",
                      "Plot area is only {w}×{h}; export may clip. Enlarge the window or splitter first"),
    "exp.edge": ("导出图边缘有内容溢出，若有缺边请调大窗口后重导",
                 "Content overflows the exported image; enlarge the window and retry if clipped"),
    "exp.no_writer": ("当前环境没有可用的图片写入器", "No image writer available in this environment"),
    "exp.img.dialog": ("导出图片", "Export image"),
    "exp.write_failed": ("写入失败", "Write failed"),
    "exp.failed": ("导出失败：{exc}", "Export failed: {exc}"),
    "exp.saved_img": ("已导出 {name}（{fmt} {w}×{h}）",
                      "Exported {name} ({fmt} {w}×{h})"),
    "exp.no_svg": ("当前环境没有 QtSvg，无法导出 SVG", "QtSvg unavailable; cannot export SVG"),
    "exp.vector_saved": ("已导出 {name}（{fmt} 矢量，{w}×{h}）",
                         "Exported {name} ({fmt} vector, {w}×{h})"),
    "exp.vector_note": ("＋SVG 矢量", "+ SVG vector"),
    "exp.clipboard": ("已复制到剪贴板（2 倍位图{note}），可粘贴到 Word/WPS",
                      "Copied to clipboard (2x bitmap{note}); paste into Word/WPS"),
})
_RAW.update({
    "err.xlsx.no_sheets": ("没有可写的工作表", "No sheets to write"),
})
_RAW.update({
    # 关于窗口的内嵌 HTML 功能介绍：整篇随语言切换，占位符由 cvabout 注入
    "about.html": (
        '<p style="margin:0;"><span style="font-size:21px;"><b style="color:{fg};">{name}</b></span><span style="font-size:12px; color:{muted};">&nbsp;&nbsp;v{version}</span></p>\n'
        '<p style="margin:3px 0 0 0; color:{muted}; font-size:12px;">多通道曲线查看与分析工具</p>\n'
        '<p style="margin:12px 0 14px 0;"><hr></p>\n'
        '<table width="100%" cellspacing="0" cellpadding="0">\n'
        '<tr><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">数据导入</b></p><p style="margin:0; color:{fg}; font-size:12px;">CSV / TXT / TSV / DAT / Excel，可多选或拖拽载入；自动识别时间列，任意列都能指定为横轴。</p></td><td width="12"></td><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">绘图与布局</b></p><p style="margin:0; color:{fg}; font-size:12px;">多绘图区、每区多子图；可自定义每行格数，拖子图右上角把手即可交换位置。</p></td></tr>\n'
        '<tr><td height="12"></td></tr>\n'
        '<tr><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">曲线与坐标</b></p><p style="margin:0; color:{fg}; font-size:12px;">逐行指定数据组、X/Y/Z 列、颜色、线型与标记；支持独立 Y 轴、归一化、堆叠显示与对数 Y 轴。</p></td><td width="12"></td><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">分析与统计</b></p><p style="margin:0; color:{fg}; font-size:12px;">A-B 双游标区间统计、Welch 频谱、按条件筛选；设定参考值即可算 RMSE。</p></td></tr>\n'
        '<tr><td height="12"></td></tr>\n'
        '<tr><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">标注与工具</b></p><p style="margin:0; color:{fg}; font-size:12px;">标记与书签共用同步竖线；文字标注与箭头可直接拖动；一键标出峰谷值。</p></td><td width="12"></td><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">导出与设置</b></p><p style="margin:0; color:{fg}; font-size:12px;">导出 2 倍 PNG、SVG、PDF 矢量图，或复制绘图区；整个绘图可存为工程。</p></td></tr>\n'
        '</table>\n'
        '<p style="margin:14px 0 0 0; color:{muted}; font-size:11px;">基于 PySide6 + pyqtgraph 构建</p>\n',
        '<p style="margin:0;"><span style="font-size:21px;"><b style="color:{fg};">{name}</b></span><span style="font-size:12px; color:{muted};">&nbsp;&nbsp;v{version}</span></p>\n'
        '<p style="margin:3px 0 0 0; color:{muted}; font-size:12px;">Multi-channel curve viewer and analysis tool</p>\n'
        '<p style="margin:12px 0 14px 0;"><hr></p>\n'
        '<table width="100%" cellspacing="0" cellpadding="0">\n'
        '<tr><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">Data import</b></p><p style="margin:0; color:{fg}; font-size:12px;">CSV / TXT / TSV / DAT / Excel, loaded by multi-select or drag-drop. The time column is detected; any column can serve as X.</p></td><td width="12"></td><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">Plot & layout</b></p><p style="margin:0; color:{fg}; font-size:12px;">Several plot areas, each holding many subplots. Set cells per row, drag a subplot\'s corner handle to swap.</p></td></tr>\n'
        '<tr><td height="12"></td></tr>\n'
        '<tr><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">Curves & axes</b></p><p style="margin:0; color:{fg}; font-size:12px;">Per row: data group, X/Y/Z column, color, line style and marker. Independent Y, normalize, stacked, log Y.</p></td><td width="12"></td><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">Analysis</b></p><p style="margin:0; color:{fg}; font-size:12px;">A-B cursor interval statistics, Welch spectrum, condition filter; set reference values to get RMSE.</p></td></tr>\n'
        '<tr><td height="12"></td></tr>\n'
        '<tr><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">Annotations</b></p><p style="margin:0; color:{fg}; font-size:12px;">Time cursor and bookmarks share vertical lines; notes and arrows drag on the canvas; one click marks peaks.</p></td><td width="12"></td><td width="50%" style="{card}"><p style="margin:0 0 5px 0;"><b style="color:{accent}; font-size:13px;">Export</b></p><p style="margin:0; color:{fg}; font-size:12px;">2x PNG, SVG and PDF vector output, or copy a plot area; save the whole plot as a project.</p></td></tr>\n'
        '</table>\n'
        '<p style="margin:14px 0 0 0; color:{muted}; font-size:11px;">Built with PySide6 + pyqtgraph</p>\n'
    ),
})
_RAW.update({
    # 关于窗口里的详细使用教程：8 章，每章一张 QPainter 示意图。
    # 图片用相对 URL "cvguide_<名字>" 引用，由 cvabout 的浏览器子类按主题现画。
    # 样式只用 Qt 富文本支持的属性（无圆角、无 8 位色），占位符由 cvabout 注入。
    "guide.html": (
        '<p style="margin:16px 0 6px 0;"><b style="color:{accent}; font-size:16px;">使用教程</b></p>\n'
        '<p style="margin:0 0 4px 0; color:{muted}; font-size:11px;">按下面九节快速上手，图示中的编号与要点一一对应。</p>\n'
        # 1 总览
        '<p style="margin:12px 0 3px 0;"><b style="color:{fg}; font-size:13px;">1. 界面总览</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">主窗口分四块：左侧数据与曲线树、中间绘图区（默认 2×2 个子图）、右侧工具栏、底部统计栏。图上编号对应下列要点。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_overview" width="660" height="330"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> 菜单栏：文件 / 绘图样式 / 导出图片 / 视图 / 关于</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 曲线树：勾选框控制显隐，色块就是曲线颜色</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">③</b> 底部统计栏：A-B 区间的逐列统计结果</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">④</b> 右侧工具栏：布局、缩放、游标等快捷按钮</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">⑤</b> 绘图区：每格是独立子图，可各自指定 X/Y/Z 列</p>\n'
        # 2 布局
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">2. 绘图区与子图布局</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">新建绘图区默认就是 2×2；用工具栏的布局按钮与行列微调框可改成任意格数。拖动子图右上角的把手，即可把两格交换位置。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_layout" width="660" height="214"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> 拖动把手把 1 号子图与 4 号子图交换</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 布局按钮设定网格</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">③</b> 行列微调框：本例为 2×2</p>\n'
        # 3 数据
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">3. 数据导入</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">支持 CSV / TXT / TSV / DAT / Excel，多选或直接拖入窗口即可载入。程序自动识别时间列，任意列都能指定为横轴。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_data" width="660" height="216"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> 把数据文件拖进窗口</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 导入后形成数据树，Time 自动用作 X 轴</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">③</b> 勾选列即绘图，可随时改列角色</p>\n'
        '<p style="margin:6px 0 0 0; color:{fg}; font-size:12px;">「文件 → 自定义数据…」可从已有列生成新列：表达式支持 deriv / integ / smooth 等函数；'
        '「坐标转换」页选经度/纬度/高度三列与参考原点（默认首点），按 WGS84 生成：北东天（一次 3 列）、斜距、方位角、俯仰角、地距、通视（各 1 列）。'
        '北/东/地距/斜距单位为 km，天向高度差为 m；通视只判地球曲率（等效 4/3 地球半径），不含地形遮挡。</p>\n'
        # 4 曲线
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">4. 曲线、图例与游标</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">每条曲线可单独设颜色、线型、数据点标记与 Y 轴。图例线段长度与 2D 一致、标记居中，过长的名字会截断补省略号；A-B 双游标框出区间并读数。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_curves" width="660" height="228"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> 鼠标悬停读数框，直接贴着数据点</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 子图图例：本色线段 + 标记 + 曲线名</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">③</b> A-B 双游标与区间高亮</p>\n'
        # 5 数据提示
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">5. 数据提示</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">按住 Shift 在曲线上左键点一下即可添加数据提示：方点吸附到最近的采样点，读数框贴着该点显示 X/Y 值。之后拖动方点可沿线滑动换点，拖动读数框可换贴角；按 Delete 删除选中的提示，子图右键菜单可一键清除本格或本区全部提示。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_tip" width="660" height="206"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> 方点：吸附到最近的采样点，拖动可沿线换点</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 读数框：贴点显示读数，拖动换贴角，Delete 删除</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">③</b> 按住 Shift + 左键在曲线上添加；右键菜单一键清除</p>\n'
        # 5 同步
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">6. 同步缩放与取消同步</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">默认同一绘图区内的子图联动缩放。子图右键菜单的「显示方式」里勾选取消同步缩放后，该子图固定量程、不再随其他子图缩放；3D 图与非默认 X 列的 2D 图本来就不参与联动。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_sync" width="660" height="206"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> 联动的两格：视野始终一致</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 取消同步的子图（锁形）：留在完整量程</p>\n'
        # 6 3D
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">7. 三维视图</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">切到 3D 页后给曲线指定 X/Y/Z 三列即可画出空间曲线。左键拖动旋转、右键拖动平移、滚轮缩放；右上角图例按像素测量，长名字也能完整显示。四个视角预设可一键对齐。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_view3d" width="660" height="264"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> 左键旋转 / 右键平移 / 滚轮缩放</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">③</b> 3D 图例：文字按实际宽度右对齐，不截断</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">④</b> 视角预设：ISO / XY / XZ / YZ</p>\n'
        # 7 分析
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">8. 分析与统计</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">A-B 游标区间对各曲线给出均值、极值、标准差等；频谱子图用 Welch 法显示主频；设定参考值后自动算出 RMSE。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_analysis" width="660" height="232"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">①</b> A-B 区间统计表</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">②</b> Welch 频谱：两个明显的峰</p>\n'
        # 8 导出
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">9. 导出与工程</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">可导出 2 倍 PNG、SVG / PDF 矢量图与 CSV 数据，或把绘图区复制到剪贴板；整个绘图状态还能存成工程文件，随时恢复。</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_export" width="660" height="198"></p>\n'
        '<p style="margin:14px 0 0 0; color:{muted}; font-size:11px;">图示为示意，具体按钮以当前界面为准。</p>\n',
        # ---- English ----
        '<p style="margin:16px 0 6px 0;"><b style="color:{accent}; font-size:16px;">User guide</b></p>\n'
        '<p style="margin:0 0 4px 0; color:{muted}; font-size:11px;">Nine short sections to get started; numbered badges in each figure match the notes below.</p>\n'
        '<p style="margin:12px 0 3px 0;"><b style="color:{fg}; font-size:13px;">1. Window overview</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">Four areas: data & curve tree on the left, plot area in the middle (2x2 subplots by default), toolbar on the right, statistics bar at the bottom. Badges map to the notes.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_overview" width="660" height="330"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> Menu bar: File / Plot style / Export / View / About</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Curve tree: checkboxes toggle visibility, color chips match curves</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">3</b> Statistics bar: per-column results over the A-B interval</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">4</b> Toolbar: layout, zoom, cursor shortcuts</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">5</b> Plot area: each cell is an independent subplot with its own X/Y/Z columns</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">2. Plot areas & subplot layout</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">A new plot area starts as 2x2; the layout button and row/column spinboxes set any grid. Drag the handle at a subplot top-right corner to swap two cells.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_layout" width="660" height="214"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> Drag the handle to swap subplot 1 and 4</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Layout button picks the grid</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">3</b> Row/column spinboxes: 2x2 here</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">3. Data import</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">CSV / TXT / TSV / DAT / Excel: multi-select or drag into the window. The time column is detected automatically, and any column can serve as X.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_data" width="660" height="216"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> Drop data files into the window</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Imported data forms a tree; Time becomes X</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">3</b> Checked columns are plotted; roles can change anytime</p>\n'
        '<p style="margin:6px 0 0 0; color:{fg}; font-size:12px;">File → Custom data… derives new columns from existing ones: expressions support deriv / integ / smooth and more. '
        'The Coordinate conversion tab takes longitude / latitude / height columns plus a reference origin (first point by default) and produces, on WGS84: '
        'North/East/Up (3 cols at once), slant range, azimuth, elevation, ground range, line-of-sight (1 col each). '
        'North/East/ground/range in km, Up height difference in m; LOS checks Earth curvature only (equivalent 4/3 Earth radius), not terrain.</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">4. Curves, legend & cursor</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">Each curve has its own color, line style, marker and Y axis. Legend samples match the 2D length with a centered marker; long names are truncated with an ellipsis. The A-B double cursor marks an interval and reads values.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_curves" width="660" height="228"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> Hover readout box, anchored to the data point</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Subplot legend: colored segment + marker + name</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">3</b> A-B double cursor and shaded interval</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">5. Data tips</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">Shift + left-click on a curve to add a data tip: the square snaps to the nearest sample and a readout box shows its X/Y values. Drag the square to slide along the curve, drag the box to change its corner; press Delete to remove the selected tip, or use the subplot right-click menu to clear tips in one cell or the whole area.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_tip" width="660" height="206"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> Square: snaps to the nearest sample, drag to slide along the curve</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Readout box: values by the point, drag to change corner, Delete to remove</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">3</b> Shift + left-click to add; right-click menu clears all tips</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">6. Sync zoom & opting out</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">Subplots in one area zoom together by default. Check "no sync zoom" in a subplot right-click menu to pin its range; 3D views and 2D plots with a non-default X column never join sync.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_sync" width="660" height="206"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> Linked cells share the exact view range</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Opted-out subplot (lock): stays at full range</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">7. 3D view</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">Switch to the 3D page, assign X/Y/Z columns, and the space curve appears. Left-drag rotates, right-drag pans, the wheel zooms; the legend is measured in pixels so long names stay complete. Four presets snap the angle.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_view3d" width="660" height="264"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Left-drag rotate / right-drag pan / wheel zoom</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">3</b> 3D legend: right-aligned by real width, never truncated</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">4</b> View presets: ISO / XY / XZ / YZ</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">8. Analysis & statistics</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">A-B interval statistics give mean, extrema and standard deviation; the spectrum subplot shows dominant frequencies via Welch; set a reference to get RMSE.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_analysis" width="660" height="232"></p>\n'
        '<p style="margin:3px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">1</b> A-B interval statistics table</p>\n'
        '<p style="margin:2px 0 0 12px; color:{fg}; font-size:12px;"><b style="color:{accent};">2</b> Welch spectrum: two clear peaks</p>\n'
        '<p style="margin:13px 0 3px 0;"><b style="color:{fg}; font-size:13px;">9. Export & projects</b></p>\n'
        '<p style="margin:0 0 5px 0; color:{fg}; font-size:12px;">Export 2x PNG, SVG / PDF vectors and CSV, or copy a plot area to the clipboard; the whole plot state can be saved as a project and restored later.</p>\n'
        '<p align="center" style="margin:0;"><img src="cvguide_export" width="660" height="198"></p>\n'
        '<p style="margin:14px 0 0 0; color:{muted}; font-size:11px;">Figures are illustrative; refer to the current UI for exact buttons.</p>\n'
    ),
})

_RAW.update({
    # 数据提示示意图（cvguide._fig_tip）里的操作说明：随界面语言切换。
    # 图内其余字符（A-B、X/Y、Hz、2×2 等）是符号或示例列名，语言无关。
    "guide.fig.tip.after": ("添加提示后：", "After adding:"),
    "guide.fig.tip.shift": ("Shift", "Shift"),
    "guide.fig.tip.click": ("+ 点击", "+ click"),
    "guide.fig.tip.drag_square": ("拖动方点", "Drag square"),
    "guide.fig.tip.snap_sample": ("沿线吸附采样点", "Snap to samples"),
    "guide.fig.tip.drag_readout": ("拖动读数框", "Drag readout"),
    "guide.fig.tip.change_corner": ("更换贴角", "Change corner"),
    "guide.fig.tip.delete": ("按 Delete", "Delete"),
    "guide.fig.tip.remove": ("删除此提示", "Remove this tip"),
    "guide.fig.tip.right_click": ("右键", "Right-click"),
    "guide.fig.tip.clear": ("清除全部提示", "Clear all tips"),
})

_RAW.update({
    # ===== 启动提示画面（cvsplash）=====
    "splash.label": ("小贴士", "TIP"),
    "splash.skip": ("点击任意处跳过", "Click anywhere to skip"),
    "splash.no_more": ("启动时不再显示", "Don't show on startup"),
    "menu.view.splash": ("启动时显示提示画面", "Show startup tips"),
    "tip.view.splash": (
        "每次启动时先显示一张图和使用提示；点击或按任意键可跳过",
        "Show an image and a usage tip at startup; click or press any key to skip"),
    # 启动时随机轮换的使用指南（每条尽量不超过两行）
    "splash.tip.01": (
        "双击左侧文件即可载入数据，再勾选列名把曲线画出来。",
        "Double-click a file on the left to load it, then tick columns to plot them."),
    "splash.tip.02": (
        "勾选工作区里的列名，曲线会加进当前子图。",
        "Tick a column in the workspace to add its curve to the active subplot."),
    "splash.tip.03": (
        "左键框选缩放，右键拖动平移，滚轮也能缩放。",
        "Left-drag to zoom to a box, right-drag to pan, and use the wheel to zoom."),
    "splash.tip.04": (
        "右键子图可以更改标题、复制到剪贴板或单独导出。",
        "Right-click a subplot to change its title, copy it or export it separately."),
    "splash.tip.05": (
        "打开 A-B 游标后拖动两条竖线，底栏统计会即时更新。",
        "Turn on A-B cursors and drag the two lines; the bottom stats update live."),
    "splash.tip.06": (
        "按 Ctrl+Z 撤销，按 Ctrl+Shift+Z 重做，放心调整。",
        "Press Ctrl+Z to undo and Ctrl+Shift+Z to redo; feel free to experiment."),
    "splash.tip.07": (
        "在“视图 → 界面主题”里可以切换浅色、深色等五种主题。",
        "Switch among five themes, light or dark, under View → Theme."),
    "splash.tip.08": (
        "右侧竖条的漏斗按钮可以按条件筛选数据，整区生效。",
        "The funnel button on the right filters data by conditions for the whole area."),
    "splash.tip.09": (
        "频谱分析前先打开 A-B 游标，再点右侧的频谱按钮。",
        "Before running a spectrum, turn on the A-B cursors and click the spectrum button."),
    "splash.tip.10": (
        "书签菜单可以保存当前 A-B 区间，方便来回对比。",
        "Save the current A-B range as a bookmark for quick comparisons."),
    "splash.tip.11": (
        "右侧时间点按钮可以在曲线上插旗，标记关键事件时刻。",
        "Use the pin button on the right to flag key moments on the curves."),
    "splash.tip.12": (
        "导出图片支持 PNG、SVG 和 PDF，矢量图放大也不糊。",
        "Export images as PNG, SVG or PDF; vector files stay sharp at any zoom."),
    "splash.tip.13": (
        "“导出图片”菜单里可以一次批量导出所有子图。",
        "Batch export every subplot at once from the export menu."),
    "splash.tip.14": (
        "右侧的行、列数字可以随时调整当前绘图区的子图布局。",
        "The row and column spinners on the right rearrange the active plot area."),
    "splash.tip.15": (
        "选中子图按 Ctrl+C，点到另一个子图按 Ctrl+V 就能粘贴曲线。",
        "Select a subplot, press Ctrl+C, then click another and press Ctrl+V to paste curves."),
    "splash.tip.16": (
        "按住 Shift 点击曲线可以添加数据提示，拖动读数框改位置。",
        "Shift-click a curve to add a data tip; drag the readout to reposition it."),
    "splash.tip.17": (
        "数据里混有异常行？先用筛选条件剔除，再画图分析。",
        "Bad rows in your data? Filter them out first, then plot."),
    "splash.tip.18": (
        "工作区上方的搜索框可以按列名快速过滤，长列表也不怕。",
        "The search box above the workspace filters columns by name."),
    "splash.tip.19": (
        "右键数据组可以重命名数据组和显示列名，不会改动原文件。",
        "Right-click a data group to rename it or its columns without changing the file."),
    "splash.tip.20": (
        "保存绘图（工程文件）会记住布局、样式和 A-B 区间。",
        "Saving a plot project keeps the layout, styles and A-B ranges for next time."),
    "splash.tip.21": (
        "命令行也能出图：--csv 配合 --export-png，适合写进批处理。",
        "Batch export from the command line: pair --csv with --export-png."),
    "splash.tip.22": (
        "载入大文件时有进度条，点取消就能立刻中止，不用干等。",
        "Large files load with a progress bar; click Cancel to stop right away."),
    "splash.tip.23": (
        "想从空间角度看数据？在“更改曲线”里切到 3D 页指定 X/Y/Z。",
        "View data in 3D: open Change curves, go to the 3D page and pick X/Y/Z."),
    "splash.tip.24": (
        "按 F9 收起左侧栏，按 F10 开关底部统计面板，视野更大。",
        "Press F9 to hide the side panel and F10 to toggle the bottom stats panel."),
    "splash.tip.25": (
        "界面语言可以随时在“视图 → 语言”里切换，中英文即时生效。",
        "Switch between Chinese and English anytime under View → Language."),
    "splash.tip.26": (
        "同一绘图区的子图默认联动缩放，方便对齐时间位置。",
        "Subplots in one area zoom together by default to keep time positions aligned."),
    "splash.tip.27": (
        "子图上的曲线太多？右键子图进入“更改曲线”逐条勾选。",
        "Too many curves? Right-click a subplot, open Change curves and pick them one by one."),
    "splash.tip.28": (
        "数据提示的读数框可以拖到不挡曲线的角落。",
        "Drag a data tip's readout to a corner where it hides no curves."),
    "splash.tip.29": (
        "高对比主题在投影或强光环境下更清晰，汇报前可以试试。",
        "The high-contrast theme reads better on projectors and in bright rooms."),
    "splash.tip.30": (
        "在工作区右键一条曲线，可以改它的颜色、线型和数据点标记。",
        "Right-click a curve in the workspace to change its color, line style and markers."),
})

TEXT: dict[str, Entry] = {k: Entry(*v) for k, v in _RAW.items()}


def zh(key: str, **kw: object) -> str:
    """取固定中文，不看当前语言。

    **注意：导出表头不再用它。** 导出的是给人看的表，表头属界面语义，
    必须跟随界面语言（见 cvexport 里各 export_* 用 i18n.tr）。这个函数只留给
    "明知要中文、与界面无关"的少数场景（如生成中文模板）。
    """
    ent = TEXT.get(key)
    return (ent.zh if ent else key).format(**kw)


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
