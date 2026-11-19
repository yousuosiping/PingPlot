# -*- coding: utf-8 -*-
"""PingPlot 中英文切换（v106+）。

设计要点
--------
1. 词典 ZH2EN 以"中文原文 -> 英文"存放。原文统一按中文写，英文模式下由
   ``t()`` 做**最长片段优先**的分段替换——这样 f-string 拼出来的动态文本
   （如 ``f"共 {n} 条候选"``）里的中文片段也能翻，不必为每条动态文本单列。
2. ``t()`` 无论当前语言，都会把"渲染结果 -> 中文原文"登记进反查表 ``_SRC``。
   这是即时切换的关键：只有**经过 t() 的文本**才会被 ``retranslate_tree``
   改动，数据列名 / 文件名 / 图例名 / 用户自定义标题从没进过 t()，因此切换
   语言时不会被误翻译。
3. ``LANG`` 存 "zh"/"en"，偏好写进 settings.json 的 ``lang`` 键（与主题同源）。
4. 内部 key（线型 solid、标记 o_open、筛选条件、窗函数等）不进词典；它们的
   显示名即便被 t() 翻成英文，读回一律走 currentData，逻辑不受影响。

稳定 key 通道（#8/#18，P0 起）
------------------------------
上面 1-4 是**旧机制**，靠"中文原文 + 子串替换 + show 扫全树"兜底，问题在
355 个片段键、98 个只能整串匹配的短词、无上下文、``_SRC`` 无限增长。

新通道另起一套、与旧机制**并存且互不干扰**：

* ``tr("hint.points", n=3)``：按稳定 key 查 ``cvstrings.TEXT``，具名占位符渲染；
  查不到就返回 key 本身并记进 ``MISSING``（自测能看见，不再静默漏译）。
* ``set_text(widget, "btn.add", slot="text")``：把控件某个文本槽**绑到 key 上**
  （键存在控件自身的 ``_tr_bind`` 字典里），立即按当前语言渲染。
* ``retranslate_keys(root)``：切语言时只遍历带绑定槽的控件，按 key 重渲染。
  —— 幂等、有界，不依赖反查表，因此不会出现 M1 那类"往返错乱"。

``tr()`` 的输出**绝不再经过 t()**，两套的输入集因此不相交：P1-P3 逐步把裸中文
字面量换成 key，P4 再拆掉旧机制。
"""
from __future__ import annotations

import json
import os
import cvconfig
import cvstrings
from typing import Any

# ---------------------------------------------------------------- 语言状态
LANG = "zh"                       # "zh" | "en"，由 init_from_settings() 覆盖
_SRC: dict[str, str] = {}         # 渲染结果 -> 中文原文（可逆刷新用）
_KEYS: list[str] | None = None    # 词典 key 按长度降序缓存
_PROTECTED: set[str] = set()      # 数据文本（列名/组名等）——永不翻译

# -------- 数据文本保护：用户数据列名即便与词典 key 相同也不许翻 --------
def protect(texts) -> None:
    """把一批字符串登记为"数据文本"，翻译时原样保留。

    由 MainWindow 在载入数据后收集 g.header / series 名 / 自定义标题调用。
    """
    for s in texts:
        if isinstance(s, str) and s:
            _PROTECTED.add(s)


def clear_protected() -> None:
    _PROTECTED.clear()

# ---------------------------------------------------------------- 词典
# 说明：以中文为 key；片段条目刻意带上前导/尾随空格，拼接后英文语序才自然。
ZH2EN: dict[str, str] = {
    # —— 通用按钮 / 确认 ——
    "确定": "OK", "取消": "Cancel", "应用": "Apply", "关闭": "Close",
    "保存": "Save", "载入": "Load", "添加": "Add", "删除": "Delete",
    "重命名": "Rename", "编辑": "Edit", "选择": "Select", "选择列": "Select columns",
    "选择列…": "Select columns…", "选择列…（可输入关键字筛选）": "Select columns… (type to filter)",
    "（选择列…）": "(Select columns…)", "点击选择列（可输入关键字筛选）：": "Click to select a column (type to filter):",
    "开始": "Start", "结束": "End", "名称": "Name", "名称：": "Name:",
    "值 1": "Value 1", "值 2": "Value 2", "选": "Pick", "列": "Column",
    "取消选择": "Deselect", "未选": "Unselected", "（空）": "(empty)",
    "（自动）": "(Auto)", "（不显示标题）": "(no title)", "（跟随应用默认）": "(follow app default)",
    "（北京时间）": "(Beijing time)", "（日期）": "(date)", "（取 A-B 区间）": "(A-B range)",
    "（取全部数据）": "(all data)", "（再双击取消）": "(double-click again to clear)",
    "（自动时间列）": "(auto time column)", "（北京时间，按 hh:mm:ss 显示）": "(Beijing time, hh:mm:ss)",
    "是": "Yes", "否": "No", "真": "True", "过滤曲线…": "Filter curves…",

    # —— 文件 / 数据 ——
    "文件": "File", "数据组": "Data group", "曲线": "Curve", "曲线数据.csv": "curve_data.csv",
    "数据目录": "Data directory", "数据文件": "Data file", "数据文件不存在，无法重新载入": "Data file not found; cannot reload",
    "数据文件已移动，请选择新的数据目录": "Data files have moved; please choose the new data directory",
    "工作目录": "Working directory", "输入目录后回车": "Type a directory and press Enter",
    "上一级目录": "Parent directory", "浏览目录…": "Browse…",
    "选择工作目录": "Select working directory", "打开此文件夹": "Open this folder",
    "在资源管理器中打开工作目录": "Open working directory in Explorer",
    "目录不存在：": "Directory does not exist: ", "目录不存在": "Directory does not exist",
    "读目录失败：": "Failed to read directory: ", "打开失败：": "Failed to open: ",
    " 是空目录": " is an empty directory", " 下没有可载入的数据文件（": " has no loadable data files (",
    "已跳过 ": "Skipped ", " 个文件夹/非数据文件": " folders/non-data files",
    "没有可载入的数据文件": "No loadable data files", "选中项里没有可载入的数据文件": "No loadable data files in selection",
    "导入数据…": "Import data…", "打开数据文件（可多选）": "Open data files (multiple allowed)",
    "载入数据文件（csv/txt/tsv/dat/xlsx），可重复给出多个": "Load data files (csv/txt/tsv/dat/xlsx); repeatable",
    "指定 X 轴列名；none 表示用序号": "Specify X-axis column; 'none' uses row index",
    "只画这些列，逗号分隔（列名）": "Plot only these columns (comma-separated)",
    "载入后自动勾选这些列（逗号分隔）": "Auto-select these columns after load (comma-separated)",
    "保留全零/常量列": "Keep all-zero/constant columns",
    "列出 CSV 的列名后退出": "List CSV column names and exit",
    "启动时的工作目录": "Working directory at startup",
    "重新载入该文件": "Reload this file", "从工作区移除该文件": "Remove file from workspace",
    "重新载入失败：": "Reload failed: ", "已重新载入：": "Reloaded: ",
    "已重定位 ": "Relocated ", "已重新定位 ": "Relocated ",
    "在所选目录里没有找到同名文件": "No file with the same name found in the chosen directory",
    "可用的列": "Available columns", "可用列：": "Available columns: ",
    "选择要载入的列": "Select columns to load", "可选列": "Available", "已选列": "Selected",
    "在左栏筛选列…": "Filter columns on the left…", "过滤列名…": "Filter column names…",
    "加入 →": "Add →", "← 移回": "← Remove", "全部加入 ⇉": "Add all ⇉", "全部移回 ⇇": "Remove all ⇇",
    " 共 ": " of ", " 列（超过 ": " columns (over ", " 列）。\n左栏可 Shift/Ctrl 多选，或按住左键拖过一段；双击/箭头加入右栏。未选列不解析、不占内存。":
        " columns).\nLeft: Shift/Ctrl multi-select or drag; double-click/arrows to move right. Unselected columns are not parsed.",
    "这一组 ": "This group: ", " 列 · 工作区共 ": " columns · workspace total ",
    "\n曲线取自这个数据文件": "\nCurves come from this data file",
    "：工作簿里没有数据": ": no data in workbook", "：旧版 .xls 不支持，请另存为 .xlsx 或 CSV": ": legacy .xls unsupported; save as .xlsx or CSV",
    "：不是有效的 xlsx": ": not a valid xlsx", "文件里没有可用的表格数据": "No usable tabular data in file",
    "只有表头，没有数据行": "Header only, no data rows", "没有数值列：": "No numeric columns: ",
    "：没有找到可用的数值列": ": no usable numeric columns",
    ": 没找到可画的数值列（用 --list-columns 看列名）": ": no plottable numeric columns (use --list-columns)",
    "没有选择任何列": "No columns selected", "：已取消列选择": ": column selection cancelled",
    "：没有选择任何列，已跳过": ": no columns selected, skipped",
    "表达式为空": "Expression is empty", "<表达式>": "<expression>",
    "表达式里不允许：": "Expression not allowed: ", "只能调用 sin/cos/col/deriv/smooth 等内置函数": "Only built-ins like sin/cos/col/deriv/smooth are allowed",
    "表达式算不了：": "Cannot evaluate expression: ", "结果长度 ": "Result length ",
    " 与数据行数 ": " vs. data rows ", " 不一致": " mismatch",

    # —— 工作区 / 面板 ——
    "工作区": "Workspace", "工作区已清空": "Workspace cleared", "清空工作区": "Clear workspace",
    "清空整个工作区…": "Clear entire workspace…", "移除全部已载入的数据？": "Remove all loaded data?",
    "清空整个工作区": "Clear entire workspace", "全部折叠": "Collapse all", "全部展开": "Expand all",
    "点击折叠/展开工作区": "Click to collapse/expand workspace", "一键折叠/展开所有文件分组": "Collapse/expand all file groups",
    "勾选 → 画到当前子图；双击列名高亮；右键组名可移除文件": "Check → plot to current subplot; double-click column to highlight; right-click group to remove file",
    "大小": "Size", "修改时间": "Modified", "\n修改时间：": "\nModified: ",
    "序号": "No.", "序号（行号）": "Index (row no.)", "自动（该文件默认横轴）": "Auto (file default X)",
    "自动：": "Auto: ", "自动时间列": "Auto time column", "恢复为自动时间列": "Restore auto time column",
    "：横轴恢复为自动时间列": ": X-axis restored to auto time", "：横轴 = ": ": X-axis = ",
    "X 轴数据列 — ": "X-axis data column — ", "设置 X 轴数据列…": "Set X-axis data column…",
    "选择横轴变量": "Select X-axis variable", "选择真值来源列": "Select reference column",
    "\n当前用作 X 轴（右键组名可改）": "\nCurrently used as X-axis (right-click group to change)",
    "\nX 轴：": "\nX-axis: ", "\n右键可改 X 轴数据列；双击展开/收起": "\nRight-click to change X-axis; double-click to expand",
    "\n双击展开/收起该组": "\nDouble-click to expand/collapse group", "高亮：": "Highlight: ",
    "衍生": "Derived", "派生": "Derivative", "源曲线": "Source curve", "处理": "Process",
    "自定义数据": "Custom data", "自定义数据…": "Custom data…",
    "先载入数据再建自定义数据": "Load data before creating custom data",
    "已添加自定义数据：": "Custom data added: ", "已生成处理曲线：": "Processed curve generated: ",
    "新列名，如 Alt_ft": "New column name, e.g. Alt_ft", "如 Alt*3.28084 或 deriv(Alt)": "e.g. Alt*3.28084 or deriv(Alt)",
    "新列名": "New column name", "列名": "Column name", "表达式": "Expression",
    "可用：列名直接写；col(\"列名\") 取带空格/中文的列；sin/cos/sqrt/abs/exp/log/where/clip；deriv(y)/integ(y)/smooth(y,n) 默认用该组横轴。":
        "Use column names directly; col(\"name\") for names with spaces; sin/cos/sqrt/abs/exp/log/where/clip; deriv(y)/integ(y)/smooth(y,n) use the group's X-axis.",
    "验证": "Validate", "参数 1": "Param 1", "参数 2（带通用）": "Param 2 (generic)",
    "参数 1 = 截止频率 Hz": "Param 1 = cutoff frequency (Hz)",
    "参数 1 = 低截止 Hz，参数 2 = 高截止 Hz": "Param1 = low cutoff Hz, Param2 = high cutoff Hz",
    "参数 1 = 窗口点数（自动取奇数）": "Param 1 = window length (odd)",
    "参数 1 = 重采样步长（与横轴同单位）": "Param 1 = resample step (X-axis units)",
    "✗ 参数 1 必须大于 0": "✗ Param 1 must be > 0", "✗ 低截止须在 0 与高截止之间": "✗ Low cutoff must be between 0 and high cutoff",
    "✗ 请选择源曲线": "✗ Please select a source curve", "✗ 没有数据组": "✗ No data group",
    "✓ 处理 ": "✓ Processed ", "滤波与重采样": "Filter & resample",
    "低通滤波": "Low-pass filter", "高通滤波": "High-pass filter", "带通滤波": "Band-pass filter",
    "滑动平均": "Moving average", "重采样": "Resample",

    # —— 绘图区 / 子图 ——
    "绘图区 1": "Plot area 1", "绘图区 ": "Plot area ", "绘图区": "Plot area",
    "绘图区只有 ": "Plot area is only ", "，导出会缺内容：请把窗口或分隔条拉大后再导": " — export may clip; enlarge the window or splitter first",
    "新建绘图区": "New plot area", "上一个绘图区": "Previous plot area", "下一个绘图区": "Next plot area",
    "关闭本绘图区": "Close this plot area", "关闭本绘图区（至少保留一个）": "Close this plot area (keep at least one)",
    "至少保留一个绘图区": "Keep at least one plot area", "重命名本绘图区…": "Rename this plot area…",
    "重命名绘图区": "Rename plot area", "切换绘图区\n右键：重命名 / 新建 / 关闭": "Switch plot area\nRight-click: rename / new / close",
    "清空本区：清掉本绘图区所有子图的曲线（数据仍留在工作区）": "Clear area: remove curves from all subplots (data stays in workspace)",
    "自动缩放：把本绘图区所有子图缩放到各自数据的范围": "Auto-scale all subplots in this area to their data ranges",
    "本绘图区没有曲线可清": "No curves in this plot area to clear", "已清空本区 ": "Cleared area: ",
    " 放大": " zoomed", "已复制到新绘图区：": "Copied to new plot area: ",
    "复制整个绘图区到剪贴板：2 倍分辨率位图": "Copy whole plot area to clipboard: 2x bitmap",
    "子图": "Subplot", "子图 ": "Subplot ", "子图标题": "Subplot title",
    "横轴标题": "X-axis title", "纵轴标题": "Y-axis title", "更改标题": "Change titles",
    "更改标题…": "Change titles…",
    "留空即用括号里的自动标题（横轴是所选列名，纵轴按样式）。填了以填的为准，导出图片时一起带上。":
        "Leave blank to use the automatic title in brackets; otherwise your text wins and is included in exported images.",
    "当前子图": "Current subplot", "当前绘图区": "Current plot area", "全部绘图区": "All plot areas",
    "子图行数": "Subplot rows", "子图列数": "Subplot columns", "子图行数（默认 1）": "Subplot rows (default 1)",
    "子图列数（默认 1）": "Subplot columns (default 1)", "调整栏数": "Adjust grid",
    "等分网格。confirm 保留兼容：现在的多余子图只是收起，不删除。": "Equal grid; extra subplots are hidden, not deleted.",
    "自定义每行的格数，如 [2, 3, 1]；行内等宽。": "Cells per row, e.g. [2, 3, 1]; equal width within a row.",
    "自定义每列的格数，如 [1, 2]；列内等高。": "Cells per column, e.g. [1, 2]; equal height within a column.",
    "自定义布局：每行/每列的格数可以不同\n拖子图右上角的 ⠿ 还能交换位置": "Custom layout: different cell counts per row/column\nDrag ⠿ on a subplot to swap positions",
    "自定义每行列数…": "Custom rows/columns…", "自定义每列行数…": "Custom columns/rows…",
    "恢复等分网格": "Restore equal grid", "自定义布局": "Custom layout", "布局": "Layout",
    "每行": "Per row", "每列": "Per column", "格数（逗号分隔，如 2,3,1）：": "Cell counts (comma-separated, e.g. 2,3,1):",
    "按住拖到另一个子图：交换位置": "Drag onto another subplot to swap",

    # —— 更改曲线 ——
    "更改曲线…": "Change curves…", "更改曲线 — ": "Change curves — ",
    "X 轴": "X axis", "Y 轴": "Y axis", "Z 轴": "Z axis", "图例名": "Legend name", "标记": "Marker",
    "独立Y": "Indep Y", "独立 Y 轴": "Independent Y axis", "独立 Y 轴曲线": "Independent Y-axis curves",
    "显示": "Show", "颜色": "Color", "线型": "Line style", "改颜色": "Change color",
    "本子图横轴": "This subplot's X axis", "各行的 X 轴选「跟随子图」时用这一列": "Used when a row's X axis is set to 'Follow subplot'",
    "只影响 X 轴选「跟随子图」的行；逐行选了的各行各用各的": "Affects only rows set to 'Follow subplot'; rows with an explicit X use their own",
    "＋ 添加曲线…": "+ Add curve…", "从工作区已有数据里挑一条加到本子图": "Pick a curve from the workspace to add to this subplot",
    "“显示”取消勾选＝隐藏（仍在表里，可随时勾回）；“删除”才真正从本子图移除。「数据组 / 列名 / X 轴」三列点开就能改，改完整行换成那条曲线；X 轴选「跟随子图」= 用上排那个基准横轴。颜色/线型/标记是整条曲线的属性，别处引用到同一条也会跟着变。":
        "Uncheck 'Show' to hide (stays in the table); 'Delete' removes it from this subplot. Click 'Data group / Column / X axis' to change. 'Follow subplot' uses the base X above. Color/line style/marker belong to the curve, so other references change too.",
    "这条曲线来自哪个文件；换了会取该文件里的同名那一列": "Which file this curve comes from; switching picks the same-named column",
    "这条曲线画哪一列（纵轴数据）": "Which column this curve plots (Y data)",
    "这条曲线的横轴列；“跟随子图”= 用上排的基准横轴": "This curve's X column; 'Follow subplot' uses the base X above",
    "这一条在图例里显示的名字；留空＝用列名。只改图例文字，不影响导出与数据组归属": "Legend text for this curve; blank uses the column name. Does not affect export or group",
    "数据点标记的形状（总开关在「绘图样式 → 数据点」）": "Marker shape (master switch in 'Plot style → Data points')",
    "从本子图移除（工作区数据保留）": "Remove from this subplot (workspace data kept)",
    "跟随子图": "Follow subplot", "工作区里没有可添加的曲线了": "No more curves in the workspace to add",
    "曲线样式 — ": "Curve style — ", "数据点形状": "Marker shape",
    "勾选的曲线各用一条左侧独立轴，其余用主左轴；\n读数仍显示原始值。": "Checked curves use their own left axis; others use the main axis.\nReadouts show raw values.",
    "X 轴列": "X column", "Y 轴列": "Y column", "Z 轴列": "Z column",
    "3D 曲线（指定 X / Y / Z 列）": "3D curve (specify X / Y / Z columns)",
    "3D 曲线（指定 X / Y / Z 列）…": "3D curve (specify X / Y / Z columns)…",
    "一条三维折线：X/Y/Z 各取一列，按当前筛选后的行画。左键拖动旋转、滚轮缩放，右键可切回 2D。": "A 3D line: pick X/Y/Z columns, drawn from filtered rows. Drag to rotate, wheel to zoom, right-click to switch back to 2D.",
    "这三列没有可用数据，换 X/Y/Z 试试": "No data in these three columns; try other X/Y/Z",
    "X（各曲线不同：": "X (varies per curve: ", "原始值": "Raw values", "归一化 0-1": "Normalize 0-1",

    # —— 菜单 / 3D 视角 / 显示方式 ——
    "视图": "View", "帮助": "Help", "界面主题": "Theme", "界面主题：": "Theme: ",
    "撤销": "Undo", "重做": "Redo", "没有可撤销的操作": "Nothing to undo", "已撤销": "Undone",
    "没有可重做的操作": "Nothing to redo", "已重做": "Redone",
    "左栏（文件 / 工作区）": "Left panel (Files / Workspace)",
    "显示/隐藏左侧面板，快捷键 F9": "Toggle left panel (F9)",
    "底栏（AB 区间统计）": "Bottom panel (A-B statistics)",
    "显示/隐藏底部统计面板，快捷键 F10": "Toggle bottom panel (F10)",
    "AB 区间统计": "A-B interval statistics", "显示方式": "Display mode",
    "堆叠显示（各曲线错开）": "Stacked (offset curves)", "归一化（堆叠）": "Normalized (stacked)",
    "3D 视角": "3D view",
    "等轴（iso）": "Isometric", "XY 平面": "XY plane", "XZ 平面": "XZ plane", "YZ 平面": "YZ plane",
    "复位视角": "Reset view", "转为二维曲线（保留 X/Y 轴）": "Convert to 2D (keep X/Y axes)",
    "峰谷值": "Peak / valley", "添加文字标注": "Add text annotation", "添加文字标注…": "Add text annotation…",
    "编辑文字标注": "Edit text annotation", "标注": "Annotation", "文字：": "Text: ",
    "清空本子图": "Clear this subplot", "复制子图到剪贴板": "Copy subplot to clipboard",
    "复制到新绘图区（放大观察）": "Copy to new plot area (zoom in)",
    "导出子图…": "Export subplot…", "导出图片": "Export image", "批量导出图片…": "Batch export images…",
    "批量导出图片": "Batch export images", "导出当前绘图区…": "Export current plot area…",
    "导出当前绘图区为图片": "Export current plot area as image",
    "每个绘图区的每个子图各导出一张图片": "Export one image per subplot in every plot area",
    "导出数据": "Export data", "导出数据…": "Export data…",
    "导出勾选的曲线数据为 CSV（可选 A-B 区间）": "Export selected curves to CSV (optional A-B range)",
    "保存绘图设置…": "Save plot setup…", "载入绘图设置…": "Load plot setup…",
    "把当前的文件列表、子图布局、数据范围、AB 区间、颜色线型等存成一个工程文件": "Save file list, layout, ranges, A-B interval, colors and line styles to a project file",
    "打开工程文件：自动载入数据并还原绘图": "Open a project file: auto-load data and restore the plot",
    "生成新数据：表达式计算，或滤波/平滑/重采样": "Generate data: expressions or filtering/smoothing/resampling",
    "退出": "Exit", "字体、字号、网格线、刻度线、边框、轴标题、对数 Y、线宽": "Font, size, grid, ticks, border, axis titles, log Y, line width",
    "关于 ": "About ",

    # —— 绘图样式 ——
    "绘图样式": "Plot style", "字体": "Font", "粗体": "Bold", "斜体": "Italic", "字形": "Font style",
    "相对字号：100 = 按子图大小自动\n单格时自动偏大、多格时自动偏小，保持各布局下观感一致":
        "Relative size: 100 = auto by subplot size\nlarger for single-cell, smaller for multi-cell layouts",
    "字号": "Font size", "网格线": "Grid lines", "刻度线": "Tick marks", "网格浓度": "Grid density",
    "显示绘图边框": "Show plot border", "显示轴标题": "Show axis titles", "对数 Y 轴": "Log Y axis",
    "显示主网格线": "Show major grid", "显示主次网格线": "Show major & minor grid",
    "显示主刻度线": "Show major ticks", "显示主次刻度线": "Show major & minor ticks",
    "边框": "Border", "轴标题": "Axis titles", "坐标轴": "Axes", "图例": "Legend",
    "图例前带数据名": "Prefix legend with data name",
    "多组数据画在同一格时，图例显示为「文件名/列名」，免得同名曲线分不清\n关掉就只写列名（名字太长时可关）":
        "When multiple groups share a cell, show 'file/column' to disambiguate\nOff shows only the column name",
    "相对线宽：100 = 按子图大小自动": "Relative width: 100 = auto by subplot size", "曲线线宽": "Curve line width",
    "显示数据点标记": "Show data-point markers", "数据点": "Data points",
    "相对大小：100 = 随子图大小自动，和线宽同一口径": "Relative size: 100 = auto by subplot size, same scale as line width",
    "标记大小": "Marker size", "应用范围": "Apply to",
    "在每条曲线的采样点上打标记。\n形状逐条不同，在「更改曲线」的「标记」列里改。\n当前视野超过 ":
        "Draw markers at sample points.\nShapes differ per curve (set in 'Change curves → Marker').\nWhen the current view exceeds ",
    " 个点时先不画，放大后自动恢复。": " points, markers are hidden until you zoom in.",
    " 点时先不画，放大后自动恢复": " points, hidden until zoom-in",
    "形状逐条在「更改曲线」的「标记」列里改": "Set each shape in 'Change curves → Marker'",
    " 个点，超过标记上限 ": " points, over the marker limit ",
    "，这一屏先不画标记（放大后自动恢复）": " — markers hidden this view (return on zoom-in)",
    "，已暂时隐藏数据点标记（放大后自动恢复）": ", data-point markers temporarily hidden (return on zoom-in)",
    "样式已更新（": "Style updated (",

    # —— 筛选 ——
    "数据筛选（整区跨数据源，按横轴区间生效）": "Data filter (area-wide, by X range)",
    "筛选数据（整区跨数据源，按横轴区间生效）": "Filter data (area-wide, by X range)",
    "整区跨数据源筛选：规则在“筛选依据数据源”上计算，转成横轴区间后作用于本区所有数据源；没有该横轴列的数据源跳过。":
        "Area-wide cross-source filter: rules are evaluated on the reference source, converted to X ranges, then applied to all sources; sources without that X column are skipped.",
    "规则在所选数据源上计算，转成横轴区间后作用于整个绘图区的所有数据源；没有该横轴列的数据源会跳过、不筛选。":
        "Rules are evaluated on the selected source, converted to X ranges, then applied to all sources; sources without that X column are skipped.",
    "选择筛选变量": "Select filter variable", "筛选依据数据源：": "Filter reference source: ",
    "\n依据数据源：": "\nReference source: ", "\n横轴：": "\nX axis: ", "\n条件：\n": "\nCondition:\n",
    "条件": "Condition", "添加条件": "Add condition", "删除所选": "Delete selected",
    "勾选后可点「删除所选」": "Check rows, then 'Delete selected'",
    "介于/不介于的第二个值": "Second value for between/not-between",
    "仅介于/不介于需要第二个值": "Only between/not-between needs a second value",
    "等于": "Equal", "不等于": "Not equal", "大于": "Greater than", "大于等于": "Greater or equal",
    "小于": "Less than", "小于等于": "Less or equal", "介于": "Between", "不介于": "Not between",
    "还没有可筛选的数据列，先载入数据": "No filterable columns yet; load data first",
    "跨数据源筛选（依据 ": "Cross-source filter (based on ", " 个条件，": " conditions, ",
    " 命中 ": " matched ", " 行；其他数据源按横轴区间同步裁剪": " rows; other sources trimmed to the same X ranges",
    "已清除筛选": "Filter cleared", "已设 ": "Set ", " 个筛选条件\n": " filter conditions\n",

    # —— A-B / 书签 / 时间点 / 真值 ——
    "双线 A-B：点一下开启，再点一下关闭\n区间统计（拖动竖线，其它子图跟着走）":
        "A-B cursors: click once to enable, again to disable\nInterval stats (drag a line; other subplots follow)",
    "双线 A-B：区间统计（拖动任一格的竖线，其它子图跟着走）": "A-B cursors: interval stats (drag any line; others follow)",
    "已关闭游标": "Cursors closed", "开启绘图区头部的「AB 分析」后，这里给出区间统计":
        "Enable 'AB analysis' in the plot header to see interval stats here",
    "先画曲线、打开 AB 分析，再设真值": "Plot curves and enable AB analysis before setting references",
    "区间书签": "Interval bookmarks", "保存/切换常用的 A-B 区间": "Save/switch common A-B intervals",
    "保存当前 A-B…": "Save current A-B…", "管理书签…": "Manage bookmarks…",
    "保存区间书签": "Save interval bookmark", "区间 ": "Interval ",
    "先打开 A-B 双游标，再保存区间书签": "Enable A-B cursors before saving a bookmark",
    "已保存区间书签：": "Bookmark saved: ", "已切换到书签：": "Switched to bookmark: ", "书签_": "bookmark_",
    "书签数": "Bookmarks",
    "时间点": "Time point", "时间点管理": "Time points", "管理时间点…": "Manage time points…",
    "添加时间点": "Add time point", "添加…": "Add…", "定位": "Locate",
    "在时刻点上打标记（起飞/着陆/拉杆…），各子图同步竖线": "Mark events (takeoff/landing/input…); lines sync across subplots",
    "当前没有时间点": "No time points", "清空时间点": "Clear time points",
    "已清空 ": "Cleared ", " 个时间点": " time points", "时间点 ": "Time point ",
    "删除全部 ": "Delete all ", " 个时间点？": " time points?",
    "可留空：竖线旁不显示名字": "May be blank: no name shown by the line",
    "时间点在横轴上的位置；勾选条件时以条件算出的点为准": "X position of the point; if condition is checked, the located point wins",
    "按条件定位：取第一个满足条件的点": "Locate by condition: use the first matching point",
    "当前没有可用的数据列，只能按时刻添加。": "No usable data columns; add by time only.",
    "第一个满足条件的点：": "First matching point: ",
    "没有采样点满足该条件，阈值调一调再试。": "No samples satisfy the condition; adjust the threshold.",
    "没有采样点满足该条件，请调整阈值。": "No samples satisfy the condition; adjust the threshold.",
    "时刻需要是有限数值。": "Time must be a finite number.", "时刻需要是数字。": "Time must be a number.",
    "读数框贴曲线交点，时刻块贴横轴刻度行（与 A-B 的 A 一致）": "Readout box at the curve crossing, time block at the X tick row (like A-B's A)",
    "显示曲线读数": "Show curve readout", "简化显示（不画竖线）": "Simplified (no vertical line)",
    "简化形态：读数框换成三行（名称 / X / Y）；关掉后只剩交点圆点": "Simplified: readout becomes three lines (name / X / Y); off leaves just the crossing dot",
    "不画竖线与轴下时刻块，读数框换成三行：名称 / X: … / Y: …": "No line or time block; readout becomes name / X: … / Y: …",
    "读数": "Readout", "简化": "Simple",
    "真值…": "Reference…", "真值设置（均方根误差的参考）": "Reference values (for RMSE)",
    "为每条曲线分别设定 RMSE（均方根误差）的参考真值：\n不设 / 手动输入常量 / 选数据里的某一列":
        "Set an RMSE reference per curve:\nnone / manual constant / select a data column",
    "每条曲线单独设真值；不设的曲线，均方根误差显示「—」。常量与所选列都按 AB 区间内的同一批行对齐。":
        "Each curve has its own reference; unset curves show '—' for RMSE. Constants and selected columns align to the same A-B rows.",
    "真值来源": "Reference source", "常量值": "Constant", "不设（RMSE 显示 —）": "None (RMSE shows —)",
    "手动输入常量": "Enter constant", "选数据列（可搜索）…": "Select data column (searchable)…",
    " 条设了真值": " curves have references",

    # —— 频谱 ——
    "频谱分析设置": "Spectrum settings", "窗函数": "Window function",
    "矩形（无窗）": "Rectangular (no window)", "汉宁窗": "Hann", "汉明窗": "Hamming",
    "布莱克曼窗": "Blackman", "平顶窗": "Flat top", "去趋势": "Detrend",
    "去线性趋势": "Remove linear trend", "去均值": "Remove mean", "不处理": "None",
    "输出": "Output", "幅值谱": "Amplitude spectrum", "功率谱": "Power spectrum",
    "功率谱密度": "Power spectral density", "功率谱密度 PSD": "Power spectral density (PSD)",
    "幅值": "Amplitude", "幅值 (dB)": "Amplitude (dB)", "功率": "Power",
    "1 = 整段；>1 用 Welch 分段平均（重叠 50%）": "1 = whole segment; >1 uses Welch averaging (50% overlap)",
    "分段平均段数": "Welch segments", "分段重叠": "Segment overlap",
    "分段 >1 时按 Welch 平均，频谱更平滑、频率分辨率下降。\nPSD 单位是 值²/Hz；dB 以 1 为参考。":
        "Segments >1 use Welch averaging: smoother spectrum, lower resolution.\nPSD unit is value²/Hz; dB referenced to 1.",
    "分析": "Analyze", "频率 (Hz)": "Frequency (Hz)", "频率 (1/采样)": "Frequency (1/sample)",
    "频率 (1/": "Frequency (1/", " 段平均": " segment average",
    "当前子图没有曲线，无法做频谱": "Current subplot has no curves to analyze",
    "这已经是频谱图，不能再做一次频谱分析": "Already a spectrum; cannot analyze again",
    "这已经是频谱图，不能再做频谱分析": "Already a spectrum; cannot analyze again",
    "没有足够的数据点做频谱（每条至少 8 点）": "Not enough points for a spectrum (at least 8 per curve)",
    "频谱 · ": "Spectrum · ", "已生成 ": "Generated ", " 条频谱": " spectra", "，见新绘图区": " — see new plot area",
    "对当前子图的可见曲线做单边幅值谱，另开一个「频谱」绘图区\nAB 分析开启时只对 [A, B] 区间做谱":
        "One-sided amplitude spectrum of visible curves in a new 'Spectrum' area\nWith AB analysis on, only the [A, B] range is used",

    # —— 导出 / 工程 ——
    "保存绘图设置": "Save plot setup", "绘图设置已保存：": "Plot setup saved: ", "保存失败：": "Save failed: ",
    "还没有数据可存": "No data to save", "载入绘图设置": "Load plot setup",
    "工程文件里记的数据文件都不在了": "Data files recorded in the project are missing",
    "已载入绘图设置：": "Plot setup loaded: ", " 组数据": " data groups",
    "曲线工程 (*.json);;所有文件 (*)": "Curve project (*.json);;All files (*)",
    "导出统计": "Export stats", "把当前 AB 统计表导出为 CSV（可用 Excel 打开）": "Export the A-B stats table to CSV (openable in Excel)",
    "导出统计报告": "Export statistics report", "导出报告失败：": "Export report failed: ",
    "Excel 工作簿 (*.xlsx)": "Excel workbook (*.xlsx)", "CurveView 统计报告": "CurveView Statistics Report",
    "生成时间": "Generated", "组数": "Groups", "绘图区数": "Plot areas",
    "子图数": "Subplots", "可见曲线": "Visible curves", "A/B 区间": "A/B range",
    "汇总": "Summary", "统计报告已导出：": "Statistics report exported: ",
    "当前没有可导出的 AB 统计（先打开 AB 分析）": "No A-B stats to export (enable AB analysis first)",
    "导出统计结果": "Export statistics", "统计已导出：": "Statistics exported: ",
    "没有可导出的数据点": "No data points to export", "CSV (*.csv);;所有文件 (*)": "CSV (*.csv);;All files (*)",
    "数据已导出：": "Data exported: ", " 条曲线）": " curves)",
    "选择导出文件夹": "Select export folder", "没有导出任何图片": "No images exported",
    "批量导出完成：": "Batch export complete: ", " 张图 → ": " images → ",
    "图片格式：": "Image format: ",
    "PNG 图片 (*.png)": "PNG image (*.png)", "SVG 矢量图 (*.svg)": "SVG vector (*.svg)",
    "PDF 文档 (*.pdf)": "PDF document (*.pdf)", "JPEG 图片 (*.jpg *.jpeg)": "JPEG image (*.jpg *.jpeg)",
    "BMP 图片 (*.bmp)": "BMP image (*.bmp)", "TIFF 图片 (*.tif *.tiff)": "TIFF image (*.tif *.tiff)",
    "WebP 图片 (*.webp)": "WebP image (*.webp)", "＋SVG 矢量": "+ SVG vector",
    "导出失败：": "Export failed: ", "已导出 ": "Exported ", " 矢量，": " vector, ",
    "写入失败": "Write failed", "当前环境没有可用的图片写入器": "No image writer available in this environment",
    "当前环境没有 QtSvg，无法导出 SVG": "QtSvg unavailable; cannot export SVG",
    "导出图边缘有内容溢出，若有缺边请调大窗口后重导": "Content overflows the exported image; enlarge the window and retry if edges are clipped",
    "已复制到剪贴板（2 倍位图": "Copied to clipboard (2x bitmap", "），可粘贴到 Word": "), paste into Word",
    "，可直接粘贴进 Word/WPS": ", paste directly into Word/WPS",

    # —— 撤销 / 恢复 / 关于 ——
    "检测到上次没有正常退出，要恢复当时的绘图设置吗？\n（": "The last session did not exit normally. Restore its plot setup?\n(",
    " 个数据文件，": " data files, ", " 个绘图区）": " plot areas)",
    "恢复上次会话": "Restore last session", "当前绘图设置还没保存，要先保存吗？": "Current plot setup is unsaved. Save it first?",
    "PySide6 + pyqtgraph 实现；CSV / 文本 / Excel 导入，多子图对比、AB 游标统计、频谱、3D 正交投影、时间点与书签标记。":
        "Built with PySide6 + pyqtgraph; CSV/text/Excel import, multi-subplot comparison, A-B cursor stats, spectra, 3D orthographic projection, time points and bookmarks.",
    " — 通用曲线查看器": " — general-purpose curve viewer",

    # —— 动态片段（f-string 拼接）——
    "共 ": "Total ", " 条候选": " candidates", " 条曲线": " curves", " 点，范围 ": " points, range ",
    "当前视野约 ": "Current view ≈ ", "个数据文件": "data files", " 个数据文件": " data files",
    " 列": " columns", " 点": " points", " 天": " days", "秒": "s", "时间": "Time", "日期": "Date", "数值": "Value",
    "初值": "Initial", "终值": "Final", "起点": "From", "终点": "To", "数据量": "Count",
    "增量": "Delta", "峰值": "Peak", "谷值": "Valley", "峰值点": "Peak point", "谷值点": "Valley point",
    "均值": "Mean", "中位数": "Median", "标准差": "Std dev", "峰峰值": "Peak-to-peak", "斜率": "Slope",
    "主频": "Dominant freq", "积分": "Integral", "间隔": "Interval", "    间隔 ": "    Interval ",
    "高亮": "Highlight", " 个点，超过上限 ": " points, over limit ", "：这一屏不画标记，缩放到点数少于该值时自动恢复":
        ": markers hidden this view; return when zoomed below the limit",
    "已复制": "Copied",

    # —— 语言菜单自身 ——
    "语言": "Language", "中文": "Chinese", "English": "English", "跟随系统": "Follow system",

    # —— 补充：线型/标记的显示名（内部 key 是 solid/o_open 等，不冲突）——
    "实线": "Solid", "虚线": "Dashed", "点线": "Dotted", "点划线": "Dash-dot",
    "双点划线": "Dash-dot-dot", "空心圆": "Open circle", "实心圆": "Filled circle",
    "方块": "Square", "三角": "Triangle", "菱形": "Diamond", "叉": "Cross", "十字": "Plus",
    # —— 补充：零散界面词 ——
    "全部数据": "All data", "只导 A-B 区间": "Export A-B range only", "范围": "Range",
    "区间": "Span", "书签": "Bookmark", "时刻": "Moment", "北京": "Beijing",
    "错误：": "Error: ", " 组 / ": " groups / ", " 条": " items",
    "\n双击进入该目录": "\nDouble-click to enter this folder",
    "错误：没有名为 ": "Error: no column named ",
    "--list-columns 需要同时给 --csv": "--list-columns requires --csv as well",

    # —— v107.1：短词保护后必须整句命中的长文本（tooltip/placeholder/状态）——
    "本地时间": "Local time", "不显示": "Hide",
    "输入关键字筛选…（回车选第一条）": "Type keywords to filter… (Enter to select first)",
    "添加曲线": "Add curve",
    "曲线取自哪个数据文件（数据组）": "Which data file (group) this curve comes from",
    "该数据组里的哪一列": "Which column in this group",
    "已选 ": "Selected ", "先选一列。": "Select a column first. ", "列：": "Column: ",
    "时间列（自动）": "Time column (auto)",
    "当前绘图区没有开启 A-B 区间": "A-B interval is not enabled in the current plot area",
    "所有绘图区": "All plot areas", "整个绘图区": "Entire plot area",
    "关闭 ": "Close ",
    "点击折叠/展开文件区\n文件夹：双击进入；数据文件：双击载入（多选后按 Enter 一起载入）\n"
    "灰色文件不能载入，只是列出来便于对照\n右键可在资源管理器中打开":
        "Click to collapse/expand the Files section\n"
        "Folder: double-click to open; Data file: double-click to load (select several, then Enter)\n"
        "Grayed-out files cannot be loaded; they are listed for reference only\n"
        "Right-click to open in File Explorer",
    "文件夹：双击进入\n数据文件（csv/txt/tsv/dat/xlsx）：双击载入，选中多个后按 Enter 一起载入\n"
    "灰色文件不能载入，只是列出来便于对照\n右键可在资源管理器中打开":
        "Folder: double-click to open\n"
        "Data file (csv/txt/tsv/dat/xlsx): double-click to load; select several, then Enter\n"
        "Grayed-out files cannot be loaded; they are listed for reference only\n"
        "Right-click to open in File Explorer",
    "\n不是数据文件，双击不载入": "\nNot a data file; double-click does not load",
    "\n已载入": "\nLoaded",
    "：不是数据文件，只支持 ": ": not a data file; only ",
    "已载入 ": "Loaded ", " 个文件，工作区共 ": " files; workspace has ",
    " 点，默认全不选": " points; none selected by default",
    "载入失败：": "Load failed: ",
    "没有可导出的曲线（先勾选曲线）": "No curves to export (select curves first)",
    "没有可用的数据组": "No data groups available",
    " 的列，无法作为 X 轴": " column(s) cannot be used as the X axis",
    "  相近的列：": "  Similar columns: ",
    "  用 --list-columns 查看全部列名；用 --x none 改用序号":
        "  Use --list-columns to list all column names; use --x none for indices",
    "警告：这些列不存在，已忽略：": "Warning: these columns do not exist and were ignored: ",
    "错误：--columns 没有匹配到任何列": "Error: --columns matched no columns",
    "警告：--select 没有匹配到任何列：": "Warning: --select matched no columns: ",
    "所有文件 (*)": "All files (*)",
    # 带数字后缀的计数片段（含标点，可子串替换；"列"单字本身受保护）
    " 列）": " columns)", " 列)": " columns)",
    "数据文件 (*.csv *.txt *.tsv *.dat *.tab *.xlsx *.xlsm);;所有文件 (*)":
        "Data files (*.csv *.txt *.tsv *.dat *.tab *.xlsx *.xlsm);;All files (*)",
    # —— 主题显示名 ——
    "浅色": "Light", "暗黑": "Dark", "午夜蓝": "Midnight blue",
    "暖砂": "Warm sand", "高对比": "High contrast",
}

# 不翻译的显示名（内部 key 的中文显示名，仍可翻译显示——保留在词典里由 t 决定）


def _ensure_keys() -> list[str]:
    """按长度排序的键缓存（长键优先，避免短片段先吃掉长片段的一部分）。

    数量对不上就重建：ZH2EN 在运行期被增删时（自测、未来的动态词条），
    缓存里的旧键可能已不在词典里。P4 拆掉旧机制后此函数一并删除。
    """
    global _KEYS
    if _KEYS is None or len(_KEYS) != len(ZH2EN):
        _KEYS = sorted(ZH2EN, key=len, reverse=True)
    return _KEYS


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


def _substring_safe(key: str, whole_text: str) -> bool:
    """判断一个词典 key 能否在整句里做子串替换。

    单个/双个纯汉字词（是/选/列/显示/文件/载入…）若在长句里逐字替换，会
    把"不是"翻成"不Yes"、"筛选"翻成"筛Pick"、"文件夹"翻成"File夹"——
    这类词只允许"整串恰好相等"时替换（如按钮"确定"），不做子串替换。
    含空格或标点的片段（" 条"、" 组 / "、"，工作区共 "）是刻意的拼接
    片段，保留子串能力。
    """
    if key == whole_text:
        return True
    if len(key) <= 2 and all("\u4e00" <= ch <= "\u9fff" for ch in key):
        return False
    return True


def t(text: Any) -> Any:
    """翻译一段界面文本。

    - 中文模式：原样返回（但仍登记反查表，标记为"可翻译文本"）。
    - 英文模式：按最长片段优先替换 ZH2EN 中的条目；易误伤的短词只在整串
      相等时替换（见 _substring_safe）。
    非字符串原样返回。
    """
    if not isinstance(text, str) or not text:
        return text
    if text in _PROTECTED:          # 整串就是数据列名等：永不翻译
        return text
    out = text
    # M3：数据名拼进句子（如 f"X 轴数据列 — {g.tag}"）时，tag 若恰是词典
    # key（"绘图区""数据文件"），整串判断挡不住，会被当界面词误翻。先把本句
    # 中实际出现的受保护片段替换成无中文占位符，翻译后再还原。长片段优先，
    # 避免短片段先占掉长片段的一部分。
    slots: dict[str, str] = {}
    if _PROTECTED and LANG == "en":
        for i, frag in enumerate(sorted(_PROTECTED, key=len, reverse=True)):
            if frag and frag in out:
                ph = f"\x00P{i}\x00"
                out = out.replace(frag, ph)
                slots[ph] = frag
    if LANG == "en":
        for k in _ensure_keys():
            if k in out and _substring_safe(k, text):
                en = ZH2EN.get(k)
                # 键缓存与词典偶发不同步时（运行期增删词条）宁可漏翻一句，
                # 也不能让 KeyError 冒到界面线程上。
                if en is None:
                    continue
                out = out.replace(k, en)
    for ph, frag in slots.items():
        out = out.replace(ph, frag)
    # 登记：只有走到这里的文本才参与即时切换（数据文本从不经过 t）。
    if out not in _SRC:
        _SRC[out] = text
    return out


def _to_zh(text: str) -> str:
    """把当前显示文本还原成中文原文；没登记过的原样返回。"""
    return _SRC.get(text, text)


# ---------------------------------------------------------------- 稳定 key 通道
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
        elif slot.startswith("header:"):        # QTableWidget 表头某一列
            from PySide6.QtWidgets import QTableWidgetItem
            obj.setHorizontalHeaderItem(int(slot[7:]), QTableWidgetItem(text))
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


# ---------------------------------------------------------------- 控件树刷新
def _has_key(s: str) -> bool:
    """文本里是否含有词典 key（用于判断"值不值得翻译"）。"""
    for k in _ensure_keys():
        if k in s:
            return True
    return False


def _convert(cur: str, *, exact_only: bool) -> str:
    """把当前文本转成目标语言。

    - exact_only=True：仅当整串是词典 key（或已登记）时才翻——用于数据列表面板。
    - exact_only=False：允许子串替换——用于纯界面控件。
    返回新文本；不变则原样返回。
    """
    if not isinstance(cur, str) or not cur:
        return cur
    if cur in _PROTECTED:            # 数据文本：永不翻译
        return cur
    # 已登记过：用登记的中文原文重算（可双向还原）
    if cur in _SRC:
        return t(_SRC[cur])
    # 未登记：当前多半是中文原文。判断是否需要翻译
    if LANG == "zh":
        return cur                     # 中文模式下不动未登记文本
    if exact_only:
        if cur not in ZH2EN:
            return cur
        new = ZH2EN[cur]
    else:
        if not _has_key(cur):
            return cur
        new = t(cur)
    if new != cur:
        _SRC.setdefault(new, cur)      # 登记：译文 -> 中文原文
    return new


def retranslate_tree(root: Any) -> None:
    """递归重译 root 下所有文本（菜单、按钮、标签、表头、combo 项…）。

    安全网：数据列名 / 文件名 / 图例名 / 用户自定义标题通常不在词典里，
    不会被翻；combo 项与表格表头用 exact_only（整串匹配），进一步避免把
    "时间序列"这类含词典子串的列名翻坏。纯界面控件（菜单/按钮/标签/
    tooltip/标题）用子串翻译，以覆盖 f-string 拼出的动态提示。
    """
    from PySide6.QtCore import QObject, Qt
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView,
                                   QComboBox, QGroupBox, QLabel, QLineEdit,
                                   QMenu, QMenuBar, QTabWidget, QTableView,
                                   QTableWidget, QTreeWidget, QWidget)

    def tr(attr_get, attr_set, obj, *, exact: bool = False):
        try:
            cur = attr_get()
        except Exception:
            return
        new = _convert(cur, exact_only=exact)
        if new != cur:
            try:
                attr_set(new)
            except Exception:
                pass

    seen: set[int] = set()

    def walk(obj):
        if obj is None or id(obj) in seen:
            return
        seen.add(id(obj))
        # 菜单 / 动作（纯界面，允许子串）
        if isinstance(obj, (QAction, QMenu, QMenuBar)):
            tr(lambda o=obj: o.text(), lambda v, o=obj: o.setText(v), obj)
            tr(lambda o=obj: o.toolTip(), lambda v, o=obj: o.setToolTip(v), obj)
            if isinstance(obj, QMenu):
                tr(lambda o=obj: o.title(), lambda v, o=obj: o.setTitle(v), obj)
        # 按钮 / 标签 / 分组框（纯界面）
        if isinstance(obj, (QAbstractButton, QLabel, QGroupBox)):
            tr(lambda o=obj: o.text(), lambda v, o=obj: o.setText(v), obj)
        if isinstance(obj, QWidget):
            tr(lambda o=obj: o.windowTitle(), lambda v, o=obj: o.setWindowTitle(v), obj)
            tr(lambda o=obj: o.toolTip(), lambda v, o=obj: o.setToolTip(v), obj)
            tr(lambda o=obj: o.statusTip(), lambda v, o=obj: o.setStatusTip(v), obj)
        if isinstance(obj, QLineEdit):
            tr(lambda o=obj: o.placeholderText(), lambda v, o=obj: o.setPlaceholderText(v), obj)
        if isinstance(obj, QTabWidget):
            for i in range(obj.count()):
                tr(lambda i=i, o=obj: o.tabText(i), lambda v, i=i, o=obj: o.setTabText(i, v), obj)
        # combo 项：exact_only（但内部 key 的显示名如"实线"在词典里，会翻——安全）
        if isinstance(obj, QComboBox):
            for i in range(obj.count()):
                tr(lambda i=i, o=obj: o.itemText(i), lambda v, i=i, o=obj: o.setItemText(i, v), obj, exact=True)
        # 表格表头：exact_only。orient 必须用 Qt.Orientation 枚举——传整数
        # 1/2 在 PySide6 会抛 TypeError 被吞，表头就永远翻不了（v1.2.15 修）。
        if isinstance(obj, QAbstractItemView):
            model = obj.model()
            if model is not None:
                for orient, role_h in ((Qt.Horizontal, True), (Qt.Vertical, False)):
                    try:
                        n = model.columnCount() if role_h else model.rowCount()
                    except Exception:
                        continue
                    for i in range(min(n, 64)):
                        try:
                            cur = model.headerData(i, orient)
                        except Exception:
                            continue
                        new = _convert(cur, exact_only=True)
                        if new != cur:
                            try:
                                model.setHeaderData(i, orient, new)
                            except Exception:
                                pass
            # 单元格控件（setCellWidget 放进去的下拉/输入框/按钮）不在
            # obj.children() 里，必须显式取出逐个 walk，否则它们的 tooltip /
            # placeholder / 下拉项全漏译（"更改曲线"界面中文残留的根因）。
            if isinstance(obj, QTableView):
                try:
                    rows, cols = obj.model().rowCount(), obj.model().columnCount()
                    for r in range(min(rows, 200)):
                        for c in range(min(cols, 64)):
                            cw = obj.cellWidget(r, c)
                            if cw is not None:
                                walk(cw)
                except Exception:
                    pass
        # 树/表的 item 不是 QObject（不在 findChildren 里），其 text/tooltip
        # 是载入数据后动态设置的，必须单独遍历。text 用 exact_only（数据列名
        # 如"高度"已在 _PROTECTED 保护，不会误翻）；tooltip 用子串（含路径 +
        # f-string 拼接的固定中文，如"双击进入该目录"" 点，范围 "）。
        if isinstance(obj, (QTreeWidget, QTableWidget)):
            seen_items: set[int] = set()

            def walk_item(it):
                if it is None or id(it) in seen_items:
                    return
                seen_items.add(id(it))
                ncols = obj.columnCount()
                for c in range(min(ncols, 64)):
                    tr(lambda i=it, c=c: i.text(c),
                       lambda v, i=it, c=c: i.setText(c, v), obj, exact=True)
                    tr(lambda i=it, c=c: i.toolTip(c),
                       lambda v, i=it, c=c: i.setToolTip(c, v), obj)
                for k in range(it.childCount()):
                    walk_item(it.child(k))

            try:
                if isinstance(obj, QTreeWidget):
                    for i in range(obj.topLevelItemCount()):
                        walk_item(obj.topLevelItem(i))
                else:  # QTableWidget
                    for r in range(min(obj.rowCount(), 200)):
                        for c in range(min(obj.columnCount(), 64)):
                            walk_item(obj.item(r, c))
            except Exception:
                pass
        # 递归子节点：必须用 findChildren（递归所有后代），不能用 children()。
        # children() 只返回直接子对象，且经 QStackedWidget/QTabWidget 等容器时
        # 有子对象在 PySide6 里根本不出现在 children() 中——工具条 flatBtn 的
        # tooltip 就因此漏译。findChildren 会下钻到全部后代，seen 去重防重复。
        if isinstance(obj, QObject):
            for child in obj.findChildren(QObject):
                walk(child)

    walk(root)


# ---------------------------------------------------------------- 全局 Show 过滤器
_FILTER_INSTALLED = False


def install_show_filter(app: Any) -> None:
    """给 QApplication 装事件过滤器：对话框/菜单 show 时自动翻译其文本。

    这样各对话框源码无需逐个改——它们 show 之前文本还是中文，show 当下被
    本过滤器重译为当前语言；关掉再开、或切换语言后再开，都会重新走一遍。
    """
    global _FILTER_INSTALLED
    if _FILTER_INSTALLED:
        return
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QDialog, QMenu, QMessageBox

    class _ShowFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Show:
                if isinstance(obj, (QDialog, QMenu, QMessageBox)):
                    try:
                        # 兜底：确保数据列名已登记为"永不翻译"（duck typing，
                        # 不 import curveview，避免循环依赖）。只认带该方法的窗口。
                        top = obj.window()
                        if top is not None and hasattr(top, "_protect_data_texts"):
                            top._protect_data_texts()
                        retranslate_tree(obj)
                        # key 绑定的控件按 key 精确重渲染（新机制，后跑为准）
                        retranslate_keys(obj)
                    except Exception:
                        pass
            return False

    app.installEventFilter(_ShowFilter(app))
    _FILTER_INSTALLED = True
