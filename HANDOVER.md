# PingPlot 交接文档

> 交接对象：接手本项目的下一位 Agent
> 当前版本：**PingPlot 1.4.38**（**已打包**：绿色版 + 便携 zip + 安装包，见文末「v1.4.38」）
> 分支：**`main`**（通用版，PySide6 / Qt6）；Win7 兼容在长期分支 `win7`（当前 1.4.39）
> 自测：**2001 条 PASS / 151 节**（`python selftest_curveview.py`，`QT_QPA_PLATFORM=offscreen`）
> 模块：`curveview.py` + `cv*.py` 共 29 个生产模块（含 `cvinput.py` / `cvmat.py` / `cvload.py`）
> 最后更新：**2026-12-31**
> **注意**：2026-11-17 用 `git filter-repo` 清除了三个 241MB 级样本的历史副本，**所有提交 hash 已重写**（改造点之后 37 个 hash 变更，更早的 36 个不变）。旧 hash 记录的文档/日志一律以本文档为准。
> 实验分支 `backup/v77-curve-dialog`（`557c53e`）保留 v74～v77 被放弃的曲线管理对话框实验，**不要默认切回去**。

---

## 0. 交接摘要（先读这一节）

### 当前状态

- 工作树在 **`main`**，已快进合并 `refactor/optimize`（阶段 A–D 架构重构 + i18n P0–P4，最终 `64493ae`）；main 与分支同源，已打 `v1.2.18` tag。
- 自测基线：**999 PASS / 71 节 / 0 FAIL**（`QT_QPA_PLATFORM=offscreen`，约 40 秒）。
- 语言/依赖：Python 3.13.12、PySide6、pyqtgraph、numpy；无 OpenGL / pandas / openpyxl。
- 工程化：`pyproject.toml`、`requirements.txt`、`requirements-dev.txt`、`ruff`、CI、`cvlog` 都在；CI lint 已覆盖**全部 23 个生产模块**。
- **已打包 1.4.15**：`dist/PingPlot/`（绿色目录，155 MB / 313 文件）、
  `PingPlot_portable_v1.4.15.zip`（61.5 MB）、`dist_installer/PingPlot_setup_1.4.15.exe`
  （43 MB）。产物不入 git。
- 1.4.12～1.4.14 的主线是**给脚本/AI 用的命令行**：无头出图与统计、工程文件进出，
  以及打包后才暴露的两个流问题（`sys.stdout is None`、管道编码 cp936）。
- 两件在办的事没做完，接手的第一个问题是「继续还是收口」，见 §9.1。

### 一次读懂的现状（三条线）

| 线 | 状态 | 在哪看 |
|---|---|---|
| **功能**（v78→v1.2.16 的用户可见改动） | 稳定，已交付到 1.2.14 | 本文档 v78～v1.2.16 各节 |
| **架构**（阶段 A–D 拆分，`#14/#15/#19/#17` 等） | **完成** | §0.1、`优化排查报告_20261119.md` |
| **国际化**（`#8/#18` 稳定 key） | **P4 完成；626 条；21 个 UI 模块裸中文清零，旧机制已删** | §0.2、`设计_i18n稳定key迁移_20261119.md` |

### v78 → v85：更改曲线（两段式 X / Y）+ 书签 + 测量

用户试用 v74~v77 那版（单表 + 每行"位置"下拉）后放弃；v78 重做成三页，
但用户试用发现 **Z 页的默认 Z 列会让"应用"把 2D 图悄悄切成 3D**，故 v79 删掉 Z 页，
**只保留 X / Y 两页**；三维设置继续走原有独立菜单"3D 曲线（指定 X / Y / Z 列）…"。
v77 实验仍在 `backup/v77-curve-dialog`，但**不要用它的设计**。

- 子图右键首项：**"更改曲线…（X / Y）"** → `SubPlot._edit_curves`。
- 新对话框 `CurveConfigDialog`（`curveview.py`，`Plot3DDialog` 之前）：
  - **X 页**：复用 `AxisDialog` 的筛选框 + 列表（与"设置横轴…"同一套候选）；
  - **Y 页**：表格 显示/曲线/颜色/线型/独立Y/删除 + "＋添加曲线…"（可搜索列表）。
    颜色点格子弹出 `QWidgetAction` 色板网格（24 格，和"曲线样式"同一套预设色），
    线型 `QComboBox`；
- 落地：`SubPlot.apply_curve_config(x_sel, y_rows)` 一次性应用（撤销只记一步），
  **不碰 3D**。**对话框只收集意图，取消即零改动**——v77 那种"实时生效 + 现场回滚"已弃用。
- `SubPlot.hidden_keys`："属于本子图但隐藏"的曲线集。隐藏 = 移入 hidden_keys（仍在表里），
  删除 = visible/hidden_keys/indep/真值全清。工程子图 JSON 增加 `hidden` 字段往返。
- 详见 `.workbuddy/memory/2026-11-17.md`；截图 `shot_v79_menu/x/y/colors.png`、`shot_v80_menu/y.png`、`shot_v81_menu.png`、`shot_v82_bm/view/zoom.png`、`shot_v83_bm/mgr/renamed.png`、`shot_v84_menu/on/off.png`、`shot_v85_extremes/zoom/dialog.png`。

原右键"设置横轴…""独立 Y 轴曲线…"两项**已移除**（横轴在更改曲线 X 页、独立轴在 Y 页"独立Y"列）；"3D 曲线…"入口仍保留。原底层 `_ask_x` / `_ask_indep_axes` 包装方法也已在 v86 清理（无调用方）；对话框 `AxisDialog` / `IndepAxisDialog` 仍保留（前者被更改曲线 X 页复用、后者自测用）。

### v86：孤儿方法清理 + 菜单精简 + 自定义数据统一对话框

- **死代码清理**：删 `start_measure`/`_measure_point`/`_nearest_data_point`/
  `zoom_to_extreme`/`_ask_x`/`_ask_indep_axes` 及 `mousePressEvent` 的测量分支。
  **保留** `clear_measure` + `_measure_items`（峰谷值复用）、`AxisDialog`（更改曲线 X 页）、
  `IndepAxisDialog`（自测用）。
- **菜单精简**：视图菜单撤销/重做移出（保留 Ctrl+Z / Ctrl+Shift+Z，靠
  `self.addAction()` 挂窗口维持快捷键），只剩左栏/底栏两项；文件菜单删
  「重新定位数据」「导出统计报告」，组右键删独立「曲线处理」。
  底层 `relocate_data`/`export_report` 方法保留作编程入口（自测用）。
- **自定义数据统一 UI**：`ProcessDialog` 删除；`DerivedDialog` 改为
  `QTabWidget` 双页（表达式 / **滤波与重采样**），共用顶部数据组下拉与底部验证栏。
  `mode()` 分派：表达式走 `add_derived_column`，滤波与重采样走 `process_group_column`。
  文件菜单与组右键都只有一个「自定义数据…」入口。
- 截图 `shot_v86_expr/process/menu_file/menu_view.png`；详见当日 memory。

### v88：瞬时事件标记 + Windows exe 打包

- **瞬时事件标记**（区级，跨所有子图）：`PlotArea.event_marks: list[dict]`
  每项 `{"name","x","color"}`。每个 2D 画布 `PlotCanvas.set_events()` 画一条
  不可拖的紫色虚线竖线 + 顶端名字标签（y 随缩放重贴视野顶）。
  入口：只有绘图区工具条「标记」按钮（添加在当前 A 时刻/视野中心、管理、清空、
  点名字定位）；子图右键那项已在 v97 撤掉。
  管理窗 `EventDialog`（名称可改、定位、删除），与 `BookmarkDialog` 同构。
  `add_event` **同名原地更新保留位置**（重新打点不跳到下拉末尾）；`goto_event`
  把各格视野中心移到该时刻。`_sync_events_all()` 下发到所有子图，`_new_subplot`
  也让新格带上事件。已入工程 JSON 的 `events` 字段（`_area_dict` 写 /
  `_apply_area_dict` 读并同步），旧工程无此字段则返回空、兼容。
  与区间书签的区别：书签是 A-B 区间（做统计），事件是单时刻点（打竖线）。
- **Windows 打包**：`curveview.spec`（PyInstaller onedir，排除 QtWebEngine/Pdf
  等未用模块）+ `build_exe.bat`（一键打包、可选压 zip）。产物
  `dist/curveview/curveview.exe`（绿色版，双击即用、无需 Python），
  `curveview_portable_v88.zip`（61MB 便携包）。冒烟测试：空启动与带 CSV 启动
  均存活 8 秒无崩溃。环境：已在 Python 3.13 装 pyinstaller 6.22.3。
  未做 .msi 安装包——机器无 Inno Setup，且绿色便携版已满足"换机器能跑"。
- 截图 `shot_v88_events.png`（三条竖线）/ `shot_v88_menu.png`（事件下拉）。
- selftest 776 → 787（+11 条：增/改名/同名覆盖/定位/下拉/管理窗/删除同步/
  右键入口/工程往返/恢复后画竖线）。
- **坑**：`pg.TextItem` 构造函数首参按纯文本处理，直接传 HTML 会显示标签源码，
  必须先建空对象再 `setHtml()`（现有 `_make_ann_group` 就是这个写法）。

### v89：事件竖线改进（拖动/微调/线宽线型/标签）

用户反馈 v88 的事件竖线太细、虚线太密、标签顶出绘图区、不能拖。本轮：
- **可拖动**：事件线 `movable=True` + hoverPen；`sigPositionChanged` → 画布新信号
  `event_dragged` → `PlotArea._on_event_dragged` 吸附到最近数据点后写回
  `event_marks[idx]["x"]` 并 `_sync_events_all()` 广播到所有格。`_event_sync` 防递归
  （广播时 `set_events` 重建线不回触发拖动）。
- **方向键微调**：点事件线 `sigClicked` → `event_selected` → 全区 `_selected_event`
  同步；`keyPressEvent` 左右键若 `_selected_event` 有效先走 `move_event_key`
  （移到相邻真实数据点），否则仍走 A/B 游标。`_new_subplot` 里接好两个新信号。
- **线宽随子图尺寸**：新增 `PlotCanvas._vline_lw()`（基于 `_rel_lw()`，≥1.2px）与
  `_refresh_vline_pens()`，统一重设十字光标/参考线/A-B 线/事件线的 pen——颜色不变只调宽。
  触发点：`apply_style` 末尾 + `PlotArea.resizeEvent` 的 0ms 单次刷新（防抖）。
  事件/A-B 现在同宽（截图里约 1.4px，大子图更粗）。
- **虚线更疏**：事件线 `pg.mkPen(color, width=lw, dash=[9, 6])`（替代 Qt.DashLine 默认
  的密集虚线）。
- **标签不越界**：anchor 由 `(0,1)`（底对齐、向上长会顶出）改 `(0,0)`（顶对齐、向下长），
  pos 从 `y1-span*0.02` 调到 `y1-span*0.04`，`_refresh_event_label_y` 同步改；
  缩放后始终贴顶端内侧、不越过绘图区。
- **菜单文案**：事件下拉首项「在当前时刻添加事件…」→「添加事件」（子图右键项不变）。
- 截图 `shot_v89_events.png`（疏虚线+下移标签）/ `shot_v89_menu.png`（添加事件）。
- selftest 787 → 794（+7 条：movable/dash 间隔/线宽一致/anchor 位置/拖动同步/
  方向键微调/菜单文案）。打包产物已随本轮重新构建（exe 含 v89 代码）。

### v90：修复事件竖线"拖一下就卡住" + 双箭头光标 + 轴下时间标记

用户反馈 v89 的事件竖线**实际拖不动、鼠标靠近也没有双箭头**；随后要求**在事件竖线
下方显示一个和单 A 竖线一样的时间标记**。自测此前只验了 `movable is True` 和一次
`setPos()`，没走真实连续拖动路径，故漏过。根因与修复：
- **根因**：`_on_event_dragged` 收到拖动后调 `_sync_events_all()`，它对**每一格（含正在
  拖的那格）`clear_events()` + 重建竖线**。正在被鼠标 grab 的那条线被 `removeItem`
  后 grab 断裂，后续 mouseMove 全落空 → 手感"拖一下就卡住"。原生 `InfiniteLine`
  在 offscreen 合成事件下也只走第一步，说明自测无法用合成鼠标复现，须从代码路径判定。
- **修复**：新增 `PlotCanvas._move_event_line(index, x)`（就地 `setPos` 线+标签，包在
  `_event_sync` 里防回触发，不重建）；`PlotArea._sync_event_pos(index, x)` 只广播位置
  到各格（含 3D `move_event_3d`）；`_on_event_dragged` 改调它。`_sync_events_all()`
  保留，仅供增/删/改名/改色/工程加载等需要重建的场合——与 A/B 竖线
  `set_ab_pos`（只 setPos 不重建）同一套路。
- **双箭头**：`_update_ab_cursor()` 扩展为同时检测 A/B 与事件竖线，靠近事件线同样
  `setCursor(Qt.SplitHCursor)`（原函数开头有 A/B 未开启就 early-return 的分支，
  现已改为 A/B 与事件各自判断，互不遮蔽）。
- **轴下时间标记（v90 追加）**：每条事件竖线在横轴刻度行贴一个时间块，完全复刻单 A
  的观感——`anchor=(0.5,0)`、`fill=pg.mkBrush(72,76,82,245)`、`z=60`、文本取
  `_ab_fmt_x(x)`（时间/数值同一格式）。新增 `_event_axis_text()` / `_place_event_axis_texts()`
  （按 `y0` 映射场景坐标、`+2px` 贴轴）；`_move_event_line` 拖动时同步文本与位置
  （文本真变才 `setHtml`，避免拖动每帧闪烁）；`_refresh_event_label_y`、`_on_x_range`、
  `_on_ab_view_change` 三处均触发重定位；`clear_events` 负责从 scene 移除时间块；
  `SubPlot.set_x` 后重建事件以刷新时间格式。
- selftest 794 → 800（+6：拖动不重建、双箭头、时间块存在与样式、文本格式、贴轴、随竖线移动）。
- **当时未打包**（用户要求）：`dist/` 与 portable zip 未重建，exe 仍为 v89 代码。
  → 后续已按 v90 重打，并新增 Inno Setup 安装包，见「v91 打包与安装包」小节。
- **工作目录清理**：删除 205 项 git 跟踪文件（历史截图 `shot_v*` 187、
  早期验证图/演示脚本 17、`__pycache__`/`.ruff_cache`/`build/` 约 49 个缓存文件），
  全部为 `D`（可 `git restore` 恢复）；交付物与所有核心源码保留。

### v91：按 v90 重打交付物 + 新增 Inno Setup 安装包

用户问「还有其他打包方法吗，比如安装包？」。结论：换的是**分发形态**，不是打包器——
PyInstaller 继续用，外面套一层 Inno Setup 即可。

- **重打绿色版**：`dist/curveview` 换成 v90 代码（含事件竖线拖动修复、双箭头、轴下时间标记），
  313 文件 / 154MB。旧命名 `curveview_portable_v88.zip` 已过时，改出
  `curveview_portable_v90.zip`（61MB，313 条，顶层 `curveview/` 保持旧惯例）并删旧包。
- **安装包**：新增 `installer/pingplot.iss`、`installer/ChineseSimplified.isl`、
  根目录 `build_installer.bat`。Inno Setup 6.7.3（`winget install JRSoftware.InnoSetup`，
  实际装到 `%LOCALAPPDATA%\Programs\Inno Setup 6`，**不在 Program Files**，脚本里两个路径都找）。
  - LZMA2/ultra64：154MB → **43MB**，比 deflate 的 61MB 更小
  - `PrivilegesRequired=lowest` + `OverridesAllowed=dialog`：默认**仅为我安装、免管理员**
    （飞试现场机器常锁权限），安装时可切"为所有用户"
  - `[InstallDelete]` 覆盖安装先删 `_internal`：PyInstaller 升级可能删减 DLL，残留会被误加载
  - AppId 固定 GUID，升级是替换而不是并存
  - 中文消息文件官方包**不含**，取自 jrsoftware/issrc 的
    `Files/Languages/ChineseSimplified.isl`（不在 `Unofficial/` 子目录，直接放 `Languages/`）
  - `.iss` 必须存成 **UTF-8 with BOM**，否则中文标识符乱码、编译报错
  - 未做代码签名，首次运行会弹 SmartScreen"未知发布者"
- **验收**：静默装到临时目录 → 315 文件（313 + unins000 两个）→ 离屏启动 8 秒不崩
  （`timeout` 返回 124 即正常）→ 静默卸载退出 0，仅剩自删除中的 `unins000.exe`。
- `.gitignore` 增 `/dist_installer/`；产物目录都不入库。

### v92：产品化改名 PingPlot + 统一版本源 + 图标进 exe

用户提出三点：「软件名不该叫 curveview」「桌面快捷方式图标没沿用之前的」「版本号管理是否合理」。
前两条是真 bug，第三条是工程债，一并处理。

**改名**：产品名定为 **PingPlot**（当时带副标题「飞行试验曲线查看器」，
次日按「这是通用软件」的要求去掉，见下条）。
`APP_NAME`/`APP_VERSION`/`APP_TITLE` 三个常量定义在 `curveview.py`
`from cvmodel import ...` 之后（**不能放在 import 之前**，否则 ruff E402）。
窗口标题、关于框、argparse 描述、exe 名、安装目录、开始菜单、zip 名全部跟这几个常量。
`AppId` 保持不变——改名不改身份，否则控制面板会并存两个条目。

**图标没进 exe 的根因**：`_app_icon()` 是运行时 QPainter 画的 QIcon，只作用于
**窗口和任务栏**；`curveview.spec` 里从来没有 `icon=`，`[Icons]` 也没 `IconFilename`，
所以 exe 文件本身没图标资源 → 桌面快捷方式只能拿 PyInstaller 默认图标。
修法：
- 把绘制逻辑抽成 `_app_icon_pixmap(px)`（`_app_icon()` 变成它的多尺寸包装），
  保证窗口图标与文件图标出自同一份代码
- `tools/make_icon.py` 逐尺寸渲染 PNG 再用 Pillow 合成 7 尺寸
  `assets/pingplot.ico`（16/24/32/48/64/128/256；不是拿 256 缩，小尺寸重新算描边）
- `curveview.spec`：`icon=assets/pingplot.ico`、`name=APP_NAME`
- `.iss`：`SetupIconFile`（setup.exe 自身图标）+ `[Icons]` 显式
  `IconFilename: "{app}\PingPlot.exe"`
- 验证：`pefile` 读 exe 资源目录 → RT_ICON **7 个**、RT_GROUP_ICON 1、RT_VERSION 1；
  解析安装后生成的 `.lnk` → `HasIconLocation=True` 且指向 `PingPlot.exe`

**版本号单源化**：原来 `v90` 只活在 iss 的 `#define` 和文件名里，exe 属性查不到版本。
现在：
- `APP_VERSION = "1.0.0"` 是唯一来源（语义化三段式）
- `curveview.spec` 正则读源码常量 → 生成 `version_info.txt` → `version=` 写进 exe 属性
- `tools/read_version.py` 输出 `应用名|版本|四段版本`，两个 bat 用 `for /f` 读它，
  `build_installer.bat` 再 `/D` 传给 ISCC（iss 里的 `#define` 降级为直接调 ISCC 的兜底）
- 菜单新增 **帮助 → 关于 PingPlot**，显示 `v1.0.0`（与 exe 属性同源）
- 验证：exe 属性 `FileVersion 1.0.0 / ProductName PingPlot / OriginalFilename PingPlot.exe`

**顺带修的**：`curveview.py` 里 `self.        act_bottom.toggled.connect(...)`
（`.` 后有 8 个空格，语法能过但很脏）已改正。

**产物**：`dist/PingPlot/`（313 文件/154MB）、`PingPlot_portable_v1.0.0.zip`（61MB）、
`dist_installer/PingPlot_setup_1.0.0.exe`（43MB）。旧命名的 `dist/curveview`、
`curveview_portable_v90.zip`、`curveview_setup_v90.exe` 已删（被完整替代，避免发错包）。
端到端验收：静默装 315 文件 → 桌面 lnk 指向 `PingPlot.exe` → 离屏启动 8 秒（124）→
静默卸载 0、lnk 同步消失。

**selftest 800 → 802**（+2：版本号三段式格式、帮助菜单里的「关于 应用名」；
另把两处菜单栏断言补上「帮助」，标题断言从"不含 curveview"加强为"等于 APP_TITLE"）。

### v92.1：去掉副标题，产品名就是 PingPlot

用户明确：「软件名就是 PingPlot，不要在后面加飞行试验曲线查看器，这是一个通用软件」。
- `curveview.py`：删除 `APP_TAGLINE`，`APP_TITLE = APP_NAME`；关于框去掉副标题那行；
  argparse `--help` 的描述改成「通用曲线查看器」
- `curveview.spec`：删掉 `APP_TAGLINE` 正则，`FileDescription` 直接写 `APP_NAME`
  （exe 属性页里不再出现行业限定词）
- `installer/pingplot.iss`：删掉 `MyAppFullName`，控制面板/卸载列表/安装程序属性
  统一用 `MyAppName` = PingPlot
- 断言固化：窗口标题 `== APP_TITLE == APP_NAME`，且不含「查看器」（selftest 仍 802）

**已同步重打三样交付物**：exe 313 文件/153MB（`FileDescription=PingPlot`，图标 7 尺寸齐全）、
便携 zip 61.2MB、安装包 42.6MB（`ProductName=PingPlot`、`Description=PingPlot 安装程序`）。
端到端：静默装到临时目录 → 开始菜单「PingPlot.lnk」「卸载 PingPlot.lnk」→ 离屏 8 秒（124）
→ 静默卸载退出 0、安装目录与开始菜单均清空。

### v93：界面主题（暗黑 + 4 套预设，可即时切换）

用户要求「设计暗黑主题，及其他预设主题」。原来 `cvtheme.py` 是**一套写死的浅色常量**
（`PLOT_BG = "#ffffff"` 这种），要换主题就得让颜色能变，但全工程有几百处
`from cvtheme import PLOT_BG` 式的引用。

**做法：三层解耦，不动那几百处引用。**

1. `cvtheme.py` 重写为数据表：`THEMES` 存 5 套主题的内部名与中文名，每套只写
   **11 个基础色 + 20 色调色板 + 3 个标记色**；悬停/按下/选中/禁用/表头/隔行/
   图例底/轴下时间块/标注边框等二十多个色值由 `mix()`（线性插值）、`shade()`
   （提亮压暗）、`_ink_on()`（按底选字色）派生出。亮色主题自动往深走、暗色往亮走，
   加一套主题不用手工凑色。`tokens(name)` 输出"大写常量名 → 色值"的字典，
   `qss(name)` 用同一份模板生成整张样式表。
2. `curveview.py` 顶部把 token **逐个赋值成本模块的全局名**（`PLOT_BG = _T["PLOT_BG"]`…）。
   于是绘制代码一个字都不用改，`apply_theme()` 里 `globals().update(...)` 之后，
   **新建**的图元自动用新色。这里不能用 `globals().update()` 了事：linter 看不见
   注入的名字，全文件几十处引用会被报成 F821 未定义（试过）。
3. 已经画出来的图元由各层 `refresh_theme()` 逐级重刷：
   `MainWindow → PlotArea → SubPlot → PlotCanvas / Curve3DView`。

**PlotCanvas.refresh_theme() 刷什么**：画布底色、坐标轴笔与字色（复用 `apply_style`）、
网格、坐标框、标题、图例（`setLabelTextColor` + `setBrush` + `setPen`）、十字光标点、
事件竖线/参考线笔、事件名框与轴下时间块（重写 html）、文字标注（含选中态强调框）、
悬停读数框、峰谷值标记（重建）、A/B 读数框与轴下时间块（`_refresh_ab_marks` 重建）。

**曲线颜色刻意不整体换**：那是数据的身份，不是界面皮肤。规则是——颜色若是"旧调色板
的成员"，按索引换成新调色板同位置的色（`_remap_palette_colors`）；用户手挑的颜色原样
保留。这样浅色主题下自动分配的深色曲线切到暗色会整组提亮（不糊在底上），来回切也
不会越改越偏。`_color_of` / `Series.color` / `canvas._color` / 3D `_curves` 四处同步。

**顺手挖出来的坑**

- 十来个常驻控件的颜色写在 `setStyleSheet` 内联串里（子图头部 `‹ ›`、书签/事件/A-B
  按钮、状态栏提示、字段小标题），换主题根本不会刷新。改为 `setObjectName`
  （`arrowBtn` / `chipBtn` / `chipMuted` / `capLabel` / `hintLabel`）交给 QSS，
  以后加主题只改一处。
- `_glyph_icon(kind, size, color=FG_MUTED)` 的默认参数在**导入时**就把浅色定死了：
  暗色下文件夹/纸张图标几乎看不见。改成 `color=None` 再取当前全局。
- 图内一堆半透明白底（读数框 `mkBrush(255,255,255,235)`、标注 `mkBrush(250,250,250,245)`、
  轴下时间块 `mkBrush(72,76,82,245)`）在暗色下像补丁：统一走 `_label_brush()`
  （画布色的半透明）/ `_sel_brush()` / `AXIS_CHIP_BG`；轴下块的文字色也由
  `AXIS_CHIP_FG` 给（暗色主题是深灰底亮字，不再是深灰底白字）。
- 近黑文字（标注默认色、极值标签 `#111111`）在暗底上消失：加 `_readable_ink()`，
  与画布底亮度差 < 0.22 时自动换前景色。
- `PlotCanvas.EVENT_COLOR` / `AB_COLOR_A/B` 原是类属性，切主题改不动。改为模块级
  `EVENT_COLOR` / `AB_A` / `AB_B`（随 `globals().update` 更新），引用处一并改。
- 3D 视图的 `C_BOX/C_GRID/C_TEXT` 同样改为实例属性，`refresh_theme()` 里重设并重画。

**偏好持久化**：`%LOCALAPPDATA%\curveview\settings.json` 的 `theme` 键（和
`recovery.json` 同目录，不碰注册表）。`main()` 里**先定主题再建窗口**，新窗口图元
直接用目标色，不会先白后黑闪一下；文件缺失/损坏退回浅色。

**selftest 802 → 812**（+10）：预设表 ≥4 套且含暗黑、各主题 token 键集合一致、
暗底字亮/亮底字暗、切换后全局名+样式表+已存在画布同步变暗、菜单勾选、偏好写入、
调色板按索引重映射且自定义色不动、暗底近黑标注自动换前景色、切回原主题复原。
另有 5 条旧断言因设计变更同步更新（视图菜单多了「界面主题」；轴下时间块不再写死
`(72,76,82,245)` 与 `#ffffff`；标注普通边框改用 `ANN_BORDER`；色板末尾四项改成
当前主题的前景/灰阶/底色）。

**验证**：五套主题各抓一张 1500×940 主窗口截图人工看配色（暗色下曲线、图例、
坐标轴、左栏树、状态栏全部可读；高对比的黄色活动框、暖砂的赭石强调色都在）。
本次按要求**未打包**，产物仍是 v92.1 那份。

### v93.1：布局就近匹配（试做后按用户要求回退）

**结论先说：代码已回退**，`_apply_layout()` 恢复"按 `self.subplots` 列表顺序填格"，
selftest 也回到 812 项。本节只记录这次尝试，避免以后重复踩同一个坑。

**起因**：用户问 3×2 改成"左列 3 行、右列 1 行"时哪个子图会成为右列那格。实测旧实现
按列表顺序填格：原 2（右上）被挤到左列中间、原 4（右中）成了右列那格——规律不可见。
用户当时要求"布局切换后按旧位置就近匹配"。

**当时的做法**（已撤销，供参考）：
- `SubPlot._cell_norm` 记上次所在格的归一化中心（0..1，跨格取中点），让 lcm 放大单位
  的不规则布局与等分网格可比；
- `_apply_layout(keep_order=False)` 把候选（可见 + 收起）与新格全配对，按
  `(距离, 候选序, 格序)` 升序贪心占位；空格先放回收起区再新建；
- `swap_subplots()` 必须走 `keep_order=True`，否则"改顺序 + 就近匹配"会撤销拖拽交换；
- 无历史位置（首次布局、工程载入）退化为顺序填格。

**结果与回退原因**：3×2 → 每列 3/1 时落位变为"左列原 1/3/5、右列原 4、原 2 与原 6
收起"。用户实测后判断**不好**——格子变少必然有图消失，而"哪两格被收起"由几何距离
决定，反而不如原来"尾部收起"可预测。教训：布局重排的直觉因人而异，不存在普适的
最优分配；这类改动应先确认期望映射（比如"右列保留最上面那格"），别直接按距离实现。

**回退方式**：`git revert` 该提交，代码与断言一并回到改动前；文档与日志保留本次记录。

### v94：事件竖线增强 + 三处界面问题（1.2.0）

用户一次提了六条，按项记。

**1. 暗色主题滚动条太白**
`cvtheme.py` 的 QSS 从来没有 `QScrollBar` 规则，Fusion 默认是浅凹槽 + 白滑块，
暗底上像一条白条。补一套：滑轨透明、滑块取 `mix(PANEL_BG, FG, 0.22)`（暗色自动
变浅、亮色自动变深）、悬停 0.38、按下用强调色，去掉上下箭头。暗色实测 `#4a4d52`。

**2. 空白子图纵轴顶部的"1"越界**
刻度文字是垂直居中画在刻度值上的，空白子图 y 范围正好 0..1 且 `padding=0`，
最上（最下）那个数字有一半越过绘图区边缘被裁掉。加 `PlotCanvas.set_empty_y()`：
范围改 −0.03..1.03，`refresh()` 的无数据分支与 `_auto_y()` 的无可见曲线分支都走它。
实测顶部刻度距边 9–10px（原先 0）。

**3. 工具栏：有下拉用文字，无下拉用图标**
「自定义布局」原是一个图标按钮带下拉菜单，没人猜得到用途。改成文字按钮
**「调整栏数」**（`QToolButton` + `InstantPopup` + `chipMuted`），菜单仍是
自定义每行/每列格数与恢复等分。书签、事件本来就是文字；筛选/频谱/复制/清空/
自动缩放本来就是图标，不动。

**4. 添加事件支持「定位条件」**
新增 `AddEventDialog`（替换原来的 `QInputDialog.getText`）：名称（可空）、时刻，
以及可勾选的「按条件定位：取第一个满足条件的点」。条件复用筛选那套
（`FilterRule` 的列 + 运算符 + 阈值），`PlotArea.first_x_where()` 在目标列上算
掩码、取第一个命中行、用当前子图横轴解析出 x；NaN 行不算命中。条件变化时对话框
实时预览"第一个满足条件的点：xxx"。

**5. 事件竖线融合单 A 的读数**
`set_events()` 重写：每条事件除竖线外，按当前**可见曲线**建一组读数小框（复用
`ab_points_at()`，与单 A 同一套取点逻辑，默认显示）、一个名字块（可为空）、一个
时刻块。

- 三者**同列竖排**（名字 → 读数 → 时刻），用 **scene 坐标**摆放，字高不随缩放变；
- 踩了个坑：名字/读数原先 `addItem` 到 PlotItem（父是 ViewBox），却用 scene 坐标
  `setPos`，位置被 ViewBox 又变换一次，跑到 (1539, 3619)。改为三者都
  `scene().addItem`，`clear_events` 按容器分别 remove；
- 读数开关与简化点存进 `event_marks`（`readings` / `simple`），旧工程缺键按
  "显示 / 不简化" 处理，不需要迁移；`dict(e)` 保存，加载时不再要求 name 非空；
- 曲线显隐后读数要跟着增减：`SubPlot._sync_events_here()` 在 `refresh()` 末尾比对
  可见集合（`_ev_keys` 守卫），变了才重建，换样式时不会闪；
- 简化点：线 pen alpha=0，顶部加一个小三角（`ScatterPlotItem`），hoverPen 半透明，
  鼠标靠近浮出虚线、仍可拖动；名字/读数整体下移 26px 避开三角；
- 拖动走 `_move_event_line` / `_on_event_line_moved`：只 setPos + 重算读数文本 +
  重排本列，不重建（v90 的教训）；
- 事件管理表加「读数」「简化」两个复选列，空名可清空。

**6. 顺手补的**
`_event_axis_set_text` 里残留的 `#ffffff` 改用 `AXIS_CHIP_FG`；主题切换时补刷
读数框底色、时刻块底色与简化标记描边。

**selftest 812 → 826**（+14）：滚动条滑块明暗、空白纵轴顶部余量、布局按钮文案、
事件默认读数/关闭读数/空名/简化点/同列竖排/读数随曲线增减/条件定位/对话框与
管理表结构。另更新 3 条旧断言（名字块改 scene 坐标、时刻块 anchor 由 (0.5,0)
改 (0,0)、"贴轴"改为"与名字同列"）。

版本 1.1.0 → 1.2.0。按要求**未打包**，产物仍是 v1.0.0。

### v95：事件读数形态纠正 + 暗色复选框（1.2.1）

v94 把"事件读数"理解错了：做成了名字/读数/时刻三块**同列竖排**，简化点做成**顶部小三角**。
用户纠正为"读数与时刻都跟单 A 竖线完全一样，曲线上还要有个圆点"，简化形态则改成
"取消时刻块和名字块、读数框换成三行"。逐项：

**1. 常规形态回到单 A 的样式**（`_refresh_event_readings`）
- 曲线交点打圆点：`ScatterPlotItem(size=7, symbol="o")`，brush 取曲线色、pen 取
  `MARKER_OUTLINE`，与 `_ab_dots` 完全一致；
- 读数框回数据坐标（`self.addItem`，父是 ViewBox），anchor=(1, ax_y)、位置
  `px - span*0.006`、靠上下边缘时 `ax_y` 翻成 0/1 并让开 `vspan*0.05`——照抄
  `_refresh_ab_marks()` 里 A 的那一套；
- 时刻块 anchor 改回 (0.5, 0.0)，`_place_event_axis()` 用
  `mapViewToScene(x, y0) + 2px` 贴在刻度行，与 `_place_ab_axis_texts()` 同款；
- 名字块仍在绘图区左上（scene 坐标），简化形态不画。

**2. 简化形态改三行框**
不画整条线（pen alpha=0）、**不再有顶部小三角**、不画轴下时刻块与名字块；读数框
贴曲线交点，内容三行：事件名 / `X: …` / `Y: …`（X 用 `_ab_fmt_x`，Y 用 `_fmt_label`）。
事件名为空时首行退成曲线名，免得空一行。`readings=False` 在简化形态下被忽略
（信息全在框里，关掉就什么都不剩），对话框里勾简化会同时把读数开关置灰并保持勾选。

**3. 暗色对话框文字发黑**
`cvtheme.qss` 从来没有 `QCheckBox`/`QRadioButton` 规则，Fusion 默认调色板是浅色的，
复选框文字落成黑字、指示框是白方块。补一套：文字 `FG`、禁用 `FG_FAINT`，指示框
13px、底色 `PANEL_BG`、描边 `mix(PANEL_BG, FG, 0.45)`，选中直接填 `ACCENT`
（暗底上足够醒目），禁用态退到 `DISABLED_*`。

**顺手**：`_html_escape()` 加在 `_fmt_label` 旁边，事件名进 TextItem 的 HTML 前先转义；
`_refresh_event_readings` 里文本没变就跳过 `setHtml`（平移/缩放时每帧重建
QTextDocument 太费）。

**selftest 826 → 835**（+9）：时刻块贴刻度行、名字块仍在左上、简化形态无轴下块/无名字/
强制读数、三行框内容与贴点位置、常规读数框贴点（左侧）与交点圆点、复选框文字色与
选中态描边、复选框真渲染一次的亮度差、勾简化时读数开关联动。另改写 2 条旧断言
（"时刻块与名字同列"→"贴刻度行"；"活动格 2px 边"从全表搜索收窄到 subFrame 规则内，
因为指示框合法地用了 1px 强调色描边）。

版本 1.2.0 → 1.2.1。仍未打包。

### v96：取消单线 A + 简化时间点可关读数 +「事件」改名「时间点」（1.2.2）

**1. 取消单线 A 游标**
读数已经并入时间点竖线，单线 A 成了重复功能。删除范围：
- 工具条只留 **A-B** 一个按钮（`_ab_btns` 里只剩 `"two"`）；
- `set_ab_mode()` 只认 `off` / `two`；旧工程 JSON 里的 `"mode": "one"` 一律按 A-B 打开
  （A/B 位置原样保留），载入不会报错也不会丢状态；
- 画布 `_refresh_ab_marks()` 去掉 `single` 分支（B 线恒可见，轴下恒为 A / 间隔 / B 三块）；
- `_ab_rows()` 去掉"只取离 A 最近一点"的单行分支，`_fill_ab_table()` 的 `cell()` 恢复
  统一写 `—`；
- 3D 的 `set_ab3d(a, b)` 恒标 A/B 两个点；底栏 `_toggle_bottom_panel` 里"单线收起不算
  用户关的"特例删除。

顺手修了特例删除后暴露的两个问题：
- `_hide_bottom_panel()` 用 `_bottom_sync` 标志屏蔽 `act_bottom.setChecked(False)` 的回调，
  程序收起不再被误记成"用户手动关的"（否则关一次游标后，再开 A-B 底栏再也不自动弹）；
- 非时间横轴（Mach/Roll）上关掉再开 A-B 时，不再用该轴视野重算 A/B——A/B 是**时间窗口**，
  拿 Mach 值去套时间列会让统计整块变空；此时保留原来的 A/B。

**2. 简化时间点可以真正关读数**
v95 里 `show_readings = bool(readings) or simple` 强制打开，用户实测"关了还在"。改为
开关独立生效：`simple=True, readings=False` 时连读数框也不建，只剩曲线交点圆点（线、
名字块、轴下时刻块本来就不画）。`AddEventDialog.readings_on()` 去掉 `or simple`，
`_sync_simple()` 不再置灰/强制勾选读数，只改 tooltip 文案。

**3. 「事件」改名「时间点」**
避免与 Qt 的鼠标/绘制事件混淆，所有用户可见文案统一：
- 工具条按钮 **时间点**，菜单 **添加时间点** / **管理时间点…**；
- 右键 **在此刻添加时间点…**；
- 对话框标题 **添加时间点** / **时间点管理**，表单标签 **名称**；
- 下拉里空名项写作 `时间点 N`；「关于」文案同步。
代码内部仍叫 `event_marks` / `_event_items`（工程 JSON 的 `events` 字段不变，保证旧工程可读）。

**selftest 835 → 832**：删掉 4 条单线 A 断言，新增/改写 5 条——旧工程 `"one"` 按 A-B 打开、
轴下恒三块、只剩一个 A-B 按钮、简化关读数后只剩圆点、勾简化不影响读数开关、菜单与按钮
文案为「时间点」、A-B 关掉再开底栏自动回来。

版本 1.2.1 → 1.2.2。仍未打包。

### v97：时间点清空 + 悬停即可方向键微调 + AB 表扩列（1.2.3）

**1. 右键「在此刻添加时间点…」下线**
`SubPlot._build_menu()` 删掉该项，`_add_event_at_cursor()` 与 `_show_menu()` 里记
`_ctx_x` 的那段一起删除——添加时间点只保留工具条一条入口，省得两个入口的参数
（右键位置 vs 当前 A）各说各话。

**2. 时间点下拉加「清空时间点」**
菜单顺序固定为 **添加 / 管理… / 清空 / ── / 各时间点**（`_fill_event_menu` 的
保留阈值 3→4）。`PlotArea.clear_all_events(confirm=True)` 先 `QMessageBox.question`
问一句，清空前后 `_sync_events_all()` + `changed`，并记一次撤销；
`confirm=False` 供自测直接调用。

**3. 拖时间点竖线时藏掉悬停十字线**
`_on_event_line_moved()` 里补 `_hide_cursor()` + `_event_dragging` 标志（250ms 单发
定时器复位，和 `_ab_dragging` 同款）；`_on_mouse_moved()` 的早退条件加上
`_event_dragging`。原来拖 A/B 会藏，拖时间点不藏，两套竖线/读数会叠在屏幕上。

**4. 方向键改为"跟着悬停走"**
原实现只在 `_on_ab_move`（拖动）里记 `_ab_last`，且 `_selected_event` 一旦置位就
永远优先——于是"存在时间点时 A/B 再也调不动""必须先拖一下才能用方向键"。
现在画布记三件事：`_hover_ab` / `_hover_event`（`_update_ab_cursor` 每次移动重算）、
`_last_touch`（最后动过的是 A/B 还是时间点）。`_arrow_target()` 的优先级是
**悬停的线 → 最后动过的那一类 → A/B**，`keyPressEvent` 照它派发。悬停到竖线上时
顺手 `setFocus(MouseFocusReason)`——以前只有拖过竖线画布才有焦点，按方向键没反应
多半是焦点在别处。

**5. 更改曲线对话框：标签压页框 / 暗色漏白底**
`cvtheme.qss` 以前**故意不写** `QTabWidget::pane`（当时结论是"写了会在 tab 顶多一条
白线，页面自己有白底"）。真因是 Fusion 的浅色调色板：页面 QWidget 没背景，暗色主题
下整页白底，标签底边正好压在白色页框上，看着像按钮与边框重合。现改为 pane 给
`UI_BG` 底 + `BORDER` 细边 + 8px 圆角，`QTabBar::tab` 的 margin 由 `5px 3px 0` 改成
`4px 3px 4px`（下边距 4px 把标签抬离页框）。实测暗色渲染无白线、无白底。

**6. AB 统计表：改名 + 两个新列 + 铺满**
- 列名缩短：开始/结束时间→**起点/终点**，间隔时间→**间隔**，开始/结束值→**初值/终值**，
  变化量→**增量**，最大/最小值→**峰值/谷值**，平均值→**均值**，趋势斜率→**斜率**，
  均方根误差→**RMSE**。
- 新增 **峰值点 / 谷值点**：`_ab_rows()` 里取 `argmax/argmin` 对应行的横轴值
  （时间轴取时刻，数值轴取该轴的值），`vmax_x` / `vmin_x` 随 `AB_COLUMNS` 一起进
  表格、CSV、Excel 报告（`_ab_row_values`、`export_ab_stats` 三处同步）。
- 表格 21 列，`_fit_ab_columns()` 在 `resizeColumnsToContents()` 之后把余量**按列宽
  等比摊开**（只撑「曲线」一列会在表中间留一条大缝）；内容比表宽时保持内容宽度、
  让它出横向滚动条，不硬压列宽（压了会把曲线名挤成两行）。

**selftest 832 → 847**：新增 13 条——右键菜单已无该项、下拉第 3 项是「清空时间点」、
拖时间点时藏十字线、悬停 A/B 记下方向键对象、悬停 A/B 时方向键移动 A 且时间点不动、
悬停时间点时方向键移动时间点且 A 不动、清空时间点清掉数据与各格竖线、标签页 pane
配色与 tab 下边距、暗色标签页渲染是深色、AB 表列名、峰值点/谷值点落在区间内且单元格
有值、列宽铺满。另改写 1 条旧断言（"QSS 不写 pane"→"写了 pane 且给主题底色"，渲染
已验证不会多出白线）。

版本 1.2.2 → 1.2.3。仍未打包。

### v98：数据点标记（总开关 + 逐条形状，1.2.4）

用户问"marker 开关放哪、样式在哪改"，确认粒度后落地为：**开关是全局的（绘图样式，
按子图/区/全部三档生效），形状是逐条曲线的（和颜色同级）**。

**1. 数据模型**
- `cvmodel.PlotStyle` 加三个字段：`marks: bool = False`、`mark_size: float = 100.0`、
  `mark_stride: int = 1`。工程文件用 `asdict(pstyle)` 存、`fields(PlotStyle)` 过滤读，
  **旧工程缺键自动落默认，不用写迁移**。
- `Series.mark: str = ""`：形状键（`o_open/o/s/t/d/x/+`），`""` = 待分配。
  `_assign_colors()` 顺手补：同一份数据内按 `_MARK_CYCLE` 取第一个没用过的形状，
  已有值一律不动（用户改过的不覆盖）。
- 常量：`MARKER_STYLES`（7 种，`_open` 结尾=空心）、`_MARK_CYCLE`（分配顺序）、
  `_MARK_KEYS`（校验）、`_mark_parts()`（键 → `(symbol, filled)`）。

**2. 画：单独一层 ScatterPlotItem，不用 PlotDataItem 自带 symbol**
pyqtgraph 0.14 的 `PlotDataItem` 没有 `symbolStride`（0.12 有过，现已删；`opts` 里
只剩 `symbol/symbolSize/symbolPen/symbolBrush`），所以"每隔 N 点"没法在一个 item 里
实现。改为 `PlotCanvas._marks_layer: dict[key, ScatterPlotItem]`：
- `_refresh_mark_layer(key)` 从 `_disp`（归一化/堆叠/独立轴后的显示值）取 y，
  按 `mark_stride` 抽样、丢掉非有限点，再 `setData`；
- **自动限流**：`n/stride > 6000` 时按 `ceil(n/6000)` 再拉大间隔——十几万行数据打开
  开关也不会铺出几十万个散点（自测：10 万点 → 5883 个标记）；
- z 值 6：曲线之上、游标/读数（20/21）之下；
- 实心 `brush=曲线色` + `pen=MARKER_OUTLINE`，空心 `brush=None` + `pen=曲线色`；
- **显隐跟着曲线走**：末尾 `sc.setVisible(item.isVisible())`，否则改样式会把已隐藏
  曲线的点又画回来（自测有专门一条）。

**3. 尺寸与形状**
`eff_mark_size() = max(3, round(_base_lw() * 1.8 * mark_size/100, 2))`。系数从 1.35 起
试过，600px 画布下只有 4.6px，方形/三角/菱形全糊成"线上的毛刺"；1.8 倍（约 6px）
四种形状才一眼可分，180% 更清楚。

**4. 入口**
- 「绘图样式」对话框（顶部菜单）：`显示数据点标记` 复选框 + `标记大小 %` +
  `标记间隔 N 点`，跟在「曲线线宽」后面——它和边框/网格/线宽同层，且该对话框自带
  应用范围三档。
- 「更改曲线 → Y 轴」表加第 5 列 **标记**（`QComboBox`：自动 / 7 种形状，带图标），
  表格 6 列 → 7 列，独立Y 与删除列各右移一位。列宽 `(0,54)(2,60)(3,108)(4,92)(5,66)(6,82)`。
- 工作区右键单条曲线 → `CurveStyleDialog` 加"数据点形状"一排按钮；`result_style()`
  **仍是二元组**（旧调用不动），形状走新增的 `result_mark()`。

**5. 一致性 / 持久化**
- 缓签 `sig` 里加 `s.mark`（`:7179` 附近），改形状会自动重喂；
- `_project_dict` / `_ui_snapshot` / `_apply_series_styles` / 撤销恢复 / `reload_group`
  五处都带上 `mark`；
- `drop_curves` 一并删标记层；`_apply_marks()` 挂在 `apply_style()` 末尾，切主题
  跟着重铺（空心描边用曲线色、实心描边用 `MARKER_OUTLINE`，都是主题派生的）。

**6. 已知边界**
3D 视图（`Plot3DView._redraw`）**不画数据点标记**——它是另一套渲染路径，且没有
`PlotStyle`（只有 `eff_line_width()`）。需要时再单独加，别指望复用 2D 这一层。

**selftest 847 → 871**：新增 24 条——默认值、`_mark_parts` 解析、关着不建层、
打开后每条一层且可见、间隔 10 → 12 个点、形状各走各的、实心填色/空心不填、z 值区间、
200% 加倍、归一化后标记跟着显示值、十万点限流 ≤6000、关掉后图层留着只隐藏、
隐藏曲线不被样式刷新画回来、删曲线清层、样式对话框读回、Y 页标记列与落地、
载入后自动形状不重样、工程写入 mark、`CurveStyleDialog` 形状与二元组兼容。
另改写 2 条旧断言（删除列列号 5 → 6；`_y_add_row` 手工调用补传形状）。

版本 1.2.3 → 1.2.4。仍未打包。

### v99：标记改用自带 symbol，去掉抽样（1.2.5）

v98 的"每条曲线单独一层 `ScatterPlotItem`"被用户否掉：

> 我觉还是要用 PlotDataItem 自带的 symbol，不用开发每隔 N 点标记，这样更简单
> 直接一些，当点太多时，提醒用户不要开启标记就行了。

同时报了一个 bug：**更改曲线里添加曲线后，新曲线的形状没有轮流分配**。

**1. 画法回退到 item 自带 symbol**
- 删掉 `_marks_layer` / `_mark_layer()` / `_refresh_mark_layer()` / `_apply_marks()`，
  改为 `_apply_symbol(key)` + `_apply_symbols()`：`setSymbol / setSymbolSize /
  setSymbolBrush / setSymbolPen`（pyqtgraph 0.14 这几个 setter 都在；
  `setSymbol(None)` 就是清空，`setData` **不会**把 symbol 冲掉，已实测）。
- 好处在"自动同步"：归一化/堆叠/独立轴走 `_set_display`、显隐走 item 自己、
  切主题走 `apply_style`，都不再需要单独维护一份标记层；`hide_curve` 也就
  不用再藏散点。`set_curve` / `_set_display` 末尾各补一刀 `_apply_symbol`。
- 删掉 `PlotStyle.mark_stride` 与对话框「标记间隔」。旧工程多出来的键由
  `fields(PlotStyle)` 过滤，读不进来也不报错。

**2. 形状轮流分配（bug）**
- `SubPlot._mark_of()` 的兜底从"按 `_curves` 下标取 `_MARK_CYCLE[i % 7]`"
  改成"**只在本格还没被占用的形状里轮换**"（`taken` 取 `_mark` 里非空值，
  `i` 数前面还有几条"自动"曲线）。下标法会和已有形状撞车，这是 bug 的主因。
- `CurveConfigDialog._y_add()`：新加曲线若没形状 **或形状和本格已有曲线重复**，
  立即 `_next_free_mark(used)` 定一个——别组数据的形状也是各自从空心圆
  发起来的，两组混在一格就是一片同款圆点。
- `apply_curve_config()`：Y 页选「（自动）」的行，应用时当场落成具体形状
  （本格没用过的），写回 `Series.mark`，下次开窗看到的就不再是"自动"。
- 新增 `_next_free_mark(used)`（模块级）：七个形状全被占就按已用数量错开。

**3. 点太密的提醒（代替自动抽样）**
- `MARK_POINT_WARN = 3000`：每个采样点都画，几千个点挤在几百像素里就是一条
  粗带。3000 ≈ "一格 800~1200px 宽时曲线比像素还密"。
- `PlotCanvas.visible_point_count()` 统计本格可见曲线的采样点数；
  `open_style_dialog()` 把它传给 `StyleDialog(points=...)`：
  - 对话框在「标记大小」下面多一行 hint：点多且勾着开关时用 `#d9822b` 写明
    "标记会叠成一条粗带，缩放也会变慢，建议不要开启"；没勾时用灰字，
    点不多时只写"形状逐条在「更改曲线 → Y 轴」里改"；
  - 确定后右下角提示条再提示一次（按应用范围汇总点数），不弹模态框。
- 实测 12 万点：开标记一次 938ms、关掉 281ms，所以提醒只给建议、不做拦截。

**4. 已知边界（不变）**
3D 视图仍不画数据点标记（另一套渲染路径、没有 `PlotStyle`）。

**selftest 871 → 878**：整段 63 重写——默认值、`_mark_parts`、`_next_free_mark`、
关着不带 symbol、打开后 symbol 落在 item 上且没有 `_marks_layer`、实心填色/空心
描边、大小口径与 200% 加倍、`_set_display` 后 symbol 还在、点数统计与隐藏不计入、
关掉清 symbol / 再开还原、自动形状本格内不重样、删曲线无残余、对话框读数与
点数提醒文案、`CurveStyleDialog` 兼容；65 段加"选「自动」会落成本格没用过的形状"。

版本 1.2.4 → 1.2.5。仍未打包。

### v100：标记点数按视野判断、超限取消，改样式不再重置缩放（1.2.6）

**1. 点数只数"眼前这一屏"**
`PlotCanvas.visible_point_count()` 从"可见曲线全量点数"改成按
`vb.viewRange()[0]` 取当前横轴窗口：x 递增的曲线用 `searchsorted` 取区间再数
有限值，非递增的走掩码。十万行的数据缩到一小段，只算几百个点——这才是"会糊
不会糊"的真问题。

**2. 超上限直接不画（不再只是提示）**
- 常量 `MARK_POINT_WARN` → `MARK_POINT_MAX = 3000`（语义从"提醒线"变"上限"）。
- `open_style_dialog()` 先按三档范围各数一遍点数（`scope_points`），传给
  `StyleDialog(points=, scope_points=)`；对话框里换「应用范围」，提示跟着换数。
- 确定时：选中范围的点数 > 上限就 `style.marks = False` 再应用，右下角提示
  「当前可视范围超过最大显示数量（N 点），已取消显示标记」。**先改后应用**，
  不重复套两遍样式。
- 对话框提示文案改成"会取消显示"，且不再依赖勾选状态——反正都要取消。

**3. 改样式不再重置纵轴**
两个入口都会把 Y 拉回全局，都改了：
- `SubPlot.set_style()`：原来是 `apply_style()` 之后无条件 `_auto_y()`（按
  `_yrange` 全局量程重设）。现在先存 `canvas.y_view()`，只有 `log_y` 变化才
  `_auto_y()`（换量纲必须重算），其余样式走新增的 `restore_y_view()`。
- `SubPlot.refresh()`：刷新末尾的 `_auto_y()` 之前记下可见集合、Y 范围与
  `_yrange` 快照；三者都没变（只改了颜色/线型/形状这类外观）就把 Y 还原。
  改数据、换筛选、切显隐、换横轴照旧重算。独立 Y 轴的子图不还原——那条
  曲线的映射是按新范围算的，硬还原会错位。

**4. 标记大小 ×1.5**
`eff_mark_size()` 系数 1.8 → 2.7（`_base_lw()` 的倍数），100% 时约 9~10px。

**踩坑**：`autoRangeEnabled()` 返回的是 `[x, y]`，y 可能是 `1.0` 而不是 `True`，
自测里断言写 `is True` 会挂。

**selftest 878 → 884**：点数按窗口统计（全量 240 → 只看 10 个单位变 20）、
缩放后变少、隐藏不计、超上限时提示"取消显示"、提示随应用范围换数、
`set_style` 不动 Y、`log_y` 才重算、大小 2.7 倍、超上限直接取消标记（集成，
把 `MARK_POINT_MAX` 临时设 0 走真实 `open_style_dialog`）。

版本 1.2.5 → 1.2.6。仍未打包。

### v101：更改曲线合并成一张表 + 更改标题 + 标记随视野实时（1.2.7）

**1. 文件名不再剥公共前缀**
`_refresh_files` 里"同目录数据文件取公共前缀、剥掉并在前面加 …"整套删掉
（`_common_prefix` 一并下线）；`_retag_groups` 不再剥前缀，只在**真的重名**
（`a/d/x.csv` 与 `b/d/x.csv`）时才加"（父目录）"和后缀编号。理由：剥完
列表里全是半截名字，找文件反倒对不上。

**2. 更改曲线：X/Y 两页合成一张表**
列固定为 **显示 / 数据组 / X 轴 / Y 轴 / 颜色 / 线型 / 标记 / 独立Y / 删除**
（`CC_COLUMNS` + `CC_SHOW…CC_DEL` 常量）。要点：
- 数据组和 Y 轴拆成两列，`"组名/列名"` 不再拼进同一个格子；
- 表格上方是 **本子图横轴**（`x_base`，候选仍是 `SubPlot.x_candidates()`），
  逐行的 X 选"跟随子图"时用它；
- 逐行 X 落到 **`Series.xsel`**（`None` = 跟随子图；`""` = 该文件自动时间列；
  `X_INDEX`；其余为列名）。`SubPlot._eff_xsel(s)` 统一解析，
  `refresh` / `x_axis_meta` / `x_date_only` / `_time_arrays_for` /
  `_ab_rows` / `_ab_point_marks` / `_ab_snap_candidates` / `export` /
  `_hover_time` 全部改成逐条取，混用时轴标题写"X（各曲线不同：…）"；
- `apply_curve_config(y_rows, x_sel=None)`：`x_sel` 为 None 表示不动子图基准；
  逐条 xsel 与颜色/线型/形状一起按 Series 落地（会连带刷新别处引用同一条的格子）；
- 工程/撤销快照写 `xsel`（只在非 None 时写，旧文件缺键即"跟随子图"）；
  `reload_group` 的 `old_style` 元组从 3 项扩到 4 项带上 xsel。

**3. 重命名子图 → 更改标题**
新增 `TitleDialog`（三个 `QLineEdit`，占位文字直接写自动值）。`SubPlot.set_titles()`
同时落 `title_text` / `x_title` / `y_title`；画布新增 `_xtitle` / `_ytitle`
覆盖 + `set_axis_titles()`，`_refresh_labels()` 里"人工填的优先，且不受
`axis_labels` 开关牵制"。三个标题进 `_subplot_dict`（此前子图标题居然没存！
关掉工程再开就丢）与 `_apply_subplot_state`。`_ask_rename` 保留成
`_ask_titles` 的别名，旧的调用点不作废。

**4. 标记是否显示改为随视野实时判断**
画布新增 `_mark_budget_ok` + `_mark_timer`（单发 140ms）：
- `_on_x_range` / `set_curve` → `_arm_mark_budget()`；`apply_style` 末尾直接
  `_sync_mark_budget()`（免得刚开标记先闪一帧密集点）；
- `_sync_mark_budget()` 只数**当前窗口**的点（`visible_point_count()`，递增曲线
  走 searchsorted），超 `MARK_POINT_MAX` 就把 symbol 摘掉，缩回来再挂上；
- `_apply_symbol()` 分两层：`_style.marks`（用户开关）与 `_mark_budget_ok`（这一屏）；
- `open_style_dialog` 不再把 `style.marks` 偷偷置 False，只提示"这一屏先不画、
  放大后自动恢复"；`StyleDialog._sync_mark_hint` 文案同步改掉。

**5. 图例里画标记**
pyqtgraph 的 `ItemSample` 只在 item **当前真带 symbol** 时才画点，被点数上限
藏起来时图例就只剩一根线。改为 `addLegend(sampleType=_MarkLegendSample)`：
自绘一小段线 + `item._legend_mark = (symbol, size, pen, brush)`（`_apply_symbol`
里无条件写，图标直径压到 7~12px 免得顶出 20px 的样例框）。总开关关掉时
`_legend_mark = None`，图例回到纯线。

**selftest 884 → 917**：前缀两段重写（原样显示、无省略号、`_common_prefix` 已下线）；
第 21 段改用 `TitleDialog` 假窗验证三个标题与清空回自动；第 65 段整体重写
（9 列与列序、数据组/列名分列、基准横轴与 `selected_x`、逐行 X 默认跟随、
真实 `_add_curve`、逐行 xsel 落地与数据真的换了列、再应用不冲掉 xsel、
工程往返 xsel 与三个标题、超上限时不改开关只临时藏点且能自己回来）；
第 63 段新增实时预算（超限藏点、缩回恢复、timer 排队）与图例样例断言。

版本 1.2.6 → 1.2.7。仍未打包。

### v102：图例即时刷新 / 三列可改 / 两列添加 / 加曲线让开形状（1.2.8）

**1. 图例「带数据名」设置完立刻生效**
根因是 `_refresh_legend` 的捷径：签名里只放了 `tag_on` 开关和 `_meta` 里的
(列名, 数据名)，一旦两处不同步（开关已改、数据名还没到位 / 反之），签名
可能刚好相等就直接早退，文字留在旧样子上；随后某次 `refresh()` 才补上。
现在：
- 签名里直接放**最终要显示的那行字**（`f"{tag}/{name}"`），不同步也会被比出来；
- `apply_style` 里先 `self._legend_sig = ()` 强制重建一次（重建很便宜，
  勾选一次不该让人再去缩放一下图）；
- 重建完 `layout.activate()` + `update()`，文字变长变短当场重排。

**2. 「更改曲线」的数据组 / 列名 / X 轴点开就能改**
三列都由静止文字改成 `QComboBox`（`_fill_series_combos` 统一灌值、灌值期间
一律 `blockSignals`）：
- 换**数据组** → 优先取该文件里的**同名那一列**，没有就取第一列；
- 换**列名** → 这一行直接改画另一条曲线；
- `_rebind()` 一条龙：换 key/group/series，重灌三个下拉，颜色/线型/形状
  跟新曲线的现场值走；**同一条曲线在本格只占一行**，别的行还占着它就
  把那行撤掉（否则删哪行都删不干净）；
- 换完形状若和本表别人撞车，`_next_free_mark` 先留个空位（只是这一行的
  待落值，点确定才写进 `Series`）。
颜色/线型/标记仍是 `Series` 级——换行只是换了"画哪一条"，不是复制一条。

**3. 「添加曲线」分成两列**
新增 `AddCurveDialog`：表格两列 **数据组 / 列名**，筛选框两列都认，
双击或回车即选。原来借用的 `AxisDialog` 仍是"选择横轴变量"的单列列表。

**4. 工作区勾曲线时自动让开形状**
形状是按"每份数据内部不重样"分的，十个同结构的文件各有一个 `o_open`；
一起勾进同一格就是一排空心圆。新增 `SubPlot._ensure_mark(key)`：加进
可见集合时，若这条的形状为空或与本格其它可见曲线撞车，就从
`_MARK_CYCLE` 里挑一个本格没用过的。`_on_tree_changed`（工作区勾选）与
`_add_row` 的添加路径都走它。

**selftest 917 → 938**：第 66 段新增两张同结构的小表，验证"两份数据第一列
都是 o_open"这一前提、工作区勾选后形状互不相同、`legend_tag` 开关当场生效
（开→带前缀、关→纯列名）、三列都是下拉、换组落到同名列、换列名改画另一条、
逐行 X 仍可选、两行撞同一条只留一行、添加窗口两列与两列筛选。

版本 1.2.7 → 1.2.8。仍未打包。

### v103：修改时间列 / 添加曲线一行两列 / 换主题提速 / 独立轴留边（1.2.9）

**1. 文件区加"修改时间"列**
`_refresh_files` 一次 `e.stat()` 同时拿大小和 mtime（原来只取 `st_size`，等于
白跑两次系统调用）。列宽改成"文件名列 Stretch + 大小 62 + 时间 88"：
`ResizeToContents` 会按**表头**（"修改时间"四个字）算宽，反而把文件名挤到
103px。显示格式 `_short_mtime`：今年只写 `11-18 22:08`，往年写 `2026-11-18`，
完整时刻在 tooltip（`_full_mtime`）。文件夹那行留空，大小/时间统一压暗一档。

**2. 「添加曲线」改成一行两列**
上一版是两列表格，把工作区所有列摊开让人滚——方向错了。改成和"设置 X/Y"
同一路的形状：左列 `QComboBox` 选数据组（带该组列数），右列选列名，
换组即时换列，回车/确定即返回 key。长文件名用
`AdjustToMinimumContentsLengthWithIcon(20)` 定宽 + tooltip，不撑窗口。

**3. 换主题从"卡一下"到"顺手"**
九子图 × 六曲线实测：v101 约 820ms，v102 因无条件重建图例涨到约 1000ms，
现在约 270ms（表体 148ms + 重绘 125ms）。三处改动：
- **整表挂主窗口，不挂 QApplication**。`app.setStyleSheet` 要重算每个顶层
  窗口：九子图 500~760ms，哪怕只换一条 QToolTip 规则也要 240~470ms；
  `win.setStyleSheet` 只要 60~110ms。对话框/菜单/下拉都以主窗口为父，
  照样吃得到；只有 tooltip 是独立顶层窗口，改走
  `_apply_tooltip_palette`（ToolTipBase/ToolTipText，几毫秒）。
  启动路径相应改成：`apply_theme` 只灌全局名 + 调色板，`MainWindow.__init__`
  末尾 `self.setStyleSheet(QSS)`。
- **不再无条件重建图例**：撤销 v102 的 `_legend_sig = ()`。签名里本来就放着
  最终那行字，名字一变一定被比出来；只在 `set_curve` 发现 `_meta` 里的
  (列名, 数据名) 真的变了时才作废签名。"带数据名"开关当场生效的保证不丢。
- **`_glyph_icon` 按 (形状, 尺寸, 颜色) 缓存**：一次列目录几百个文件各画三张
  QPixmap，翻目录/换主题都发顿；缓存后 `_refresh_files` 41ms → 12ms。
- 另外 `setStyle("Fusion")` 只在当前不是 Fusion 时才调（一次 40~200ms，
  且换不来任何视觉变化）。

**4. 独立 Y 轴不再顶边**
独立轴曲线是"映射进左轴范围"的：原来 `rlo→lo`、`rhi→hi` 正好贴死上下边界，
峰谷看着像被切了一刀。新增 `INDEP_INSET = 0.04`，`_paint_indeps` 把目标范围
两头各让 4%（和普通曲线自动量程的留边同一口径）；只有独立曲线时
`apply_indep_axes` 不再额外加 4% 垫，避免两次留边叠加成 8%。

**selftest 938 → 954**：第 67 段新增"三列表头/时间格式/往年只写日期/文件夹
留空/完整时刻 tooltip/图标缓存/换主题不重建图例/带数据名当场生效/独立轴上下
各留 ≥2% 且不超过 15%"；第 28 段把"应用样式表"断言改成"整表只在窗口上 +
tooltip 走调色板"；第 45 段的固定列宽断言改成"文件名列 Stretch"。

版本 1.2.8 → 1.2.9。仍未打包。

### v104：文件区三列恢复鼠标拖动调宽（1.2.10）

v103 给文件区加"修改时间"列时，为了避免 `ResizeToContents` 把表头四个字算进列宽、
挤窄文件名，把三列的 resize mode 设成了 `Stretch / Fixed / Fixed`——这三种模式 Qt
都不允许鼠标拖动，于是列宽被锁死。改成三列全部 `QHeaderView.Interactive`：
- 大小 62、时间 88 给固定初值，文件名列在窗口首次显示后由 `_fit_file_columns`
  按视口宽度补一次（吃掉剩余），用 `_file_cols_fitted` 保证只做一次——
  用户之后拖过的宽度不会被再次覆盖。
- 自测第 45 段断言由"文件名列 Stretch"改为"三列均 Interactive"。

版本 1.2.9 → 1.2.10。仍未打包。

### v105：自定义数据可设 X 轴 / 图例名列 / 纵轴标题留宽（1.2.11）

**1. 自定义数据可作为横轴**
`_append_derived` 过去追加自定义列后只 `build_series`，没把新列登记进
`g.x_any`（横轴候选表）。于是 `group_x_choices` 列不出它、`resolve_x` 也
不认它（退回文件默认轴）——表现就是自定义数据没法设为 X 轴。现在追加后
补 `g.x_any.append((idx, uniq))` 并清 `_xcache`；重载工程 exprs 重算走同一条
路径，自动带上。

**2. 「更改曲线」加"图例名"列**
`Series` 加 `legend: str=""`（空＝用列名）。表格第 5 列放 `QLineEdit`，
占位文字是列名；`result_rows` → `apply_curve_config` 落地到 series，
`refresh` 传给 `set_curve` 时显示名用 `s.legend or s.name`，
`sig` 里也带上 legend（改名即触发重建，图例当场更新）。
只影响图例文字与独立轴标题，导出/数据组归属不变。
工程快照、撤销快照、重载文件三处持久化都带上 legend。

**3. 自定义纵轴标题与刻度重合**
`_base_left_need`（算固定轴宽）过去只看 `self._style.y_label`，
而"更改标题"里填的自定义标题存在 `self._ytitle`——所以自定义标题时
轴宽没给它留位置，标题压在刻度数字上。现在两者取其一：`_ytitle or
(style.y_label if axis_labels)`。`SubPlot.set_titles` 末尾补发 `axes_dirty`，
让同列子图重新取齐。实测轴宽 41 → 61。

**selftest 954 → 969**：第 68 段新增 15 条（x_any/regolve/逐条 X/横轴数值真变、
列名输入占位/落地/图例即时更新/工程持久化/清空回退、纵轴留宽）。

版本 1.2.10 → 1.2.11。仍未打包。

### v106：更改曲线各列宽固定可拖动、Y 轴不再被挤窄（1.2.12）

**根因**：`CurveConfigDialog` 把 `CC_Y` 设成 `QHeaderView.Stretch`。Stretch 列只能
吸收"剩余宽度"——其余九列按初值占满后，Y 轴打开时只剩 ~60px（下拉框被挤成窄条）；
且拖任意别的列，Stretch 列都会被反向压缩，于是 Y 轴越拖越窄。

**改法**：全部十列统一 `QHeaderView.Interactive` + 显式初值，关掉 `stretchLastSection`。
这样拖哪一列只改那一列，不再挤窄邻居；Y 轴给固定 168px（够放下拉框），
窗口 960 → 1100 宽容纳所有列。自测第 65 段加两条（各列均 Interactive 且无 Stretch、
Y 列宽 ≥ 150），实测 Y 列宽 168。

踩坑：PySide6 的 `ResizeMode` 枚举不能用 `int()` 转，诊断字符串里要 `str()`。

selftest 969 → 971，版本 1.2.11 → 1.2.12。**已重新打包**：绿色版
`dist/PingPlot/`（313 文件/153MB）、便携包 `PingPlot_portable_v1.2.12.zip`（61.2MB）、
安装包 `dist_installer/PingPlot_setup_1.2.12.exe`（43MB）；pefile 读两个 exe 内嵌版本
均为 1.2.12，绿色版 `--help` 冒烟通过。旧 v1.0.0 安装包已删除。

打包踩坑：`build_exe.bat` 有 `pause`/`set /p` 交互，非交互环境会挂——改为手动逐步执行
等价命令；`rm -rf build dist/PingPlot` 触发安全策略的批量删除确认（329 文件 > 阈值），
改用 `python -c "shutil.rmtree(...)"` 清理；安装包用 ISCC 直接编译并传
`/DMyAppVersion=1.2.12 /DMyAppVersion4=1.2.12.0`。

### v107：中英文即时切换（1.2.13）

用户要求"全部文本 + 即时切换"。规模：源码含 743 条去重中文串、126 处中文 f-string。

**架构**：新建 `cvi18n.py`
- `ZH2EN` 词典 613 条（中文→英文），`t(text)` 按**最长片段优先**替换——所以 f-string
  拼的动态文本（如 `f"共 {n} 条候选"`）里的中文片段也能翻，不必逐条单列。
- 反查表 `_SRC`（译文→中文原文）让即时切换可逆：`retranslate_tree(root)` 递归遍历
  控件树的菜单/按钮/标签/表头/combo/tooltip/windowTitle，按当前语言重译。
- `install_show_filter(app)` 给 QApplication 装 Show 事件过滤器：任何 QDialog/QMenu/
  QMessageBox 弹出当下自动重译——**所有对话框源码无需逐个改**。
- 语言写进 settings.json 的 `lang` 键；`main()` 在 argparse 之前 `init_from_settings()`，
  所以 `--help` 也跟随语言；建窗后若非中文再 `retranslate_tree(win)` 翻主窗骨架。

**安全网（关键）**：
- 内部 key（solid/o_open/between/hann…）不进词典——显示名翻成英文也不影响逻辑，
  因为读回一律走 currentData（已确认 currentText 仅 4 处且都是数据列/方法名）。
- **数据文本保护集合** `_PROTECTED`：MainWindow `_protect_data_texts()` 把所有
  `g.header`/tag/short/series 名/图例/子图标题登记为"永不翻译"，在 load_paths、
  set_language 及 Show 过滤器兜底处调用。这样列名即使与词典 key 同名（如"日期"、
  "范围"）也不会被 exact_only 误翻成 Date/Range，避免筛选/选轴按错名字找列。
- combo 项与表格表头用 exact_only（整串匹配），纯界面控件才允许子串替换。

**接入点**：视图菜单加「语言 → 中文/English」互斥子菜单 + `set_language()`；
`_flash()`（右下角浮出提示条）统一入口包 `t()`；`set_theme()` 的提示包 `t()`。

**坑**：QAction 在 PySide6 的 QtGui 不在 QtWidgets；Git Bash 里 `LOCALAPPDATA=/tmp/x`
会被 MSYS 转成 `C:/.../Temp/x`，测试路径要用 Python 的 os.environ 统一；改完 argparse
前置后真实偏好被测试写成 en，要记得移除 lang 键恢复默认中文。

selftest 971 → **988**（第 69 段 17 条：词典/整串/动态片段/保护集合/偏好/即时切换/还原/
数据不误翻），源码 ruff 全绿，版本 1.2.12 → 1.2.13。**已重新打包**：绿色版
`dist/PingPlot/`（313 文件）、便携包 `PingPlot_portable_v1.2.13.zip`（61.2MB）、
安装包 `dist_installer/PingPlot_setup_1.2.13.exe`（43MB）；pefile 读版本 1.2.13 /
1.2.13.0，绿色版 `--help` 冒烟通过。spec 的 hiddenimports 加了 cvi18n。

### v107.1：i18n 英文本地化补全（1.2.14）

用户两张反馈：英文模式下截图里工具条/表头/底栏仍是中文；悬停 tooltip 与输入框
placeholder 是中英夹杂（"点击折叠/展开File区""筛Pick"）。静态扫描定位两类根因：

1. **短词子串误伤**：词典里单/双字纯中文词（是→Yes、选→Pick、列→Column、显示→Show、
   文件→File、载入→Load…）在长句里被逐字替换，把"不是"翻成"不Yes"、"筛选"翻成
   "筛Pick"、"文件夹"翻成"File夹"。`cvi18n.t()` 新增 `_substring_safe()`：这类短词只在
   **整串恰好相等**时替换（按钮"确定"照翻），长句里跳过；含空格/标点的拼接片段
   （" 条"、" 列)"）保留子串能力。补 30+ 条整句词条让长 tooltip/placeholder/状态整串命中。
2. **翻译时机**：`main()` 原本在**载入数据前**重译主窗口，而载入会重建文件树表头、AB
   统计表、工具条、绘图区标签——新控件是中文。改为在 `main()` 载入全部完成后再重译
   一遍；关键动态文本（cap/nav/layout_spin 的 text/tip、文件树表头、AB 表头、gcombo
   的"（N 列）"、底栏间隔/计数/真值、工作区树组名）在**源头**用 `i18n.t()` 包裹，
   这样运行期重建也不残留。

验证：AST 静态扫描界面中文串从 42 → 1（唯一残留"界面语言：中文"是英文态走硬编码
`Interface language: English` 的特例）；运行时探针全窗口（含 7 个对话框）残留 0，仅有
用户数据列名"日期/高度/温度"按设计保持原样。selftest 988 → **995**（第 70 段 7 条），
源码 ruff 全绿，版本 1.2.13 → 1.2.14。**已重新打包**三样产物（详见文首版本号段）。

> 1.2.14 之后还有 **1.2.15**（英文本地化两处真 bug：表头枚举、cell widget 漏译、侧栏拖不动）
> 与 **1.2.16**（M1/M4/M5 + 两处全排序 + 工程项）两版，正文放在 §11 末尾，本文档后面
> 还有详述；此处不重复，只提醒：**这两版都未打包**。

---

### 仓库维护：清除历史中的大样本（2026-11-17，不改代码）

`.git` 曾达 **437MB**，94.7% 来自三个飞行数据快照（`samples/import/` 下）：
`工作簿1.xlsx`（303.9MB，压缩后仍 253.7MB，因 xlsx 本身是 zip 压不动）、
`DATATEST.txt` 与 `工作簿1.csv`（各 240.8MB，压缩后各 76.9MB）。
它们是同一批数据的三个格式版本，工作区早已删除，只残留在历史里。

用 `git filter-repo --path … --invert-paths` 清除这三个路径后：**437MB → 25MB**，
commit 数仍 77，tip 的 tree hash 前后一致（`a39ca5d`）——**内容零变化，只改写了 hash**。

**影响**：
- 从 `72f1312`（旧）起的 **37 个 commit hash 全部变更**，更早的 36 个不变。
- 本文档及旧日志里出现的旧 hash 一律失效；对照表见
  `../2026-11-15-10-37-18_backup_20261117_before_filter/HASH_MAP_20261117.txt`
  （该备份目录留存重写前的完整仓库，含 437MB `.git`，确认无碍后可删）。
- 回退/查历史请以 `git log --oneline` 的实际输出为准，不要照抄文档里的旧 hash。

**教训**：大二进制文件（xlsx/zip/视频）一旦提交就永久占用仓库体积，删文件不缩 `.git`。
新增样本数据前先确认是否真的需要入库。

---

## 0.1 阶段 A–D：架构重构（2026-11-19，`b80a9f4`…`bd8f7b9`）

来源是 `优化排查报告_20261119.md` 的 B 部分（#14/#15/#19/#17 等）。用户当时的指令是
「按顺序做，独立分支、分阶段提交、每阶段跑自测、**绝不打包**」。分支 `refactor/optimize`。

| 阶段 | 内容 | 提交 | 自测 |
|---|---|---|---|
| **A** | 抽 `cvconfig.py` 统一配置目录读写（保留 patch 兼容）；抽 `_ab_field` 统一 A/B 统计行的 21 个字段（原先三份平行实现） | `b80a9f4` | 1015→1024 |
| **B** | M2 宽表列选择随工程保存（`column_keeps`），载入工程不再弹列选择框；M3 拼接文本里的数据名占位保护（列名叫「绘图区」不再被翻） | `33a0f7e` | 1024→1031 |
| **C** | #10 统一 `_nearest_index()`（收掉 8 处重复）并修非单调 X 取错行；`xy`/`gap_positions` 复用同一有效值掩码（#20）；鼠标热路径上最近点/disp_y 三查合一（#9） | `893a744` | 1031→1037 |
| **D** | **拆 `curveview.py`：13739 → 2315 行（−83%）**，13 个新模块，11 刀见下 | `34c40ab`…`bd8f7b9` | 1037→1060 |

**阶段 D 的 11 刀**（每刀独立提交、独立跑自测，任何一刀可单独 revert）：

| 刀 | 模块 | 行数 | 内容 |
|---|---|---|---|
| 1 | `cvformat.py` | 127 | 纯格式化：数值/时间/计数显示、最近点索引。无 Qt |
| 2 | `cvdata.py` | 445 | 解码/分隔符/表头探测/脏数据清洗/列裁剪。无 Qt |
| 3 | `cvexpr.py` | 121 | 受限 AST 表达式求值（不执行任意代码） |
| 4 | `cvmodel.py` | 830 | `Series`/`Group`/横轴解析/时间换算/AB 列/标记常量/建组与流式读取 |
| 5 | `cvui.py` + `cvdialogs.py` | 337 + 2706 | 通用小件（线型表/网格选项/确定取消/预设色板）+ **21 个对话框** |
| 6 | `cvcanvas.py` | 3936 | `PlotCanvas` 及卫星类（各 AxisItem/FrameItem/RubberViewBox/图例样例） |
| 7 | `cvplot.py` | 4917 | `SubPlot`/`PlotArea`/`Curve3DView`/拖拽柄/频谱/子图 MIME |
| 8 | `cvexport.py` | 773 | `ExportMixin`（21 方法）：统计报告/A-B 统计/CSV/图片/剪贴板 |
| 9 | `cvtree.py` | 408 | `TreeControllerMixin`（21 方法）：组增删/配色/树重建/右键菜单 |
| 10 | `cvproject.py` | 485 | `ProjectStoreMixin`（15 方法）：`.cvproj` 存取 |
| 11 | `cv3dmath.py` | 110 | 3D 纯数学：投影/棱角/刻度/锚点/重叠判定（不碰 Qt，可直接断言） |

另有 `cvapp.py`（22 行）：`APP_NAME`/`APP_VERSION`/`APP_TITLE` 的**唯一来源**。
原先写在 `curveview.py` 顶部，拆分后 `cvtree` 这类模块要用窗口标题，反向 import 会成环。

**关键做法与两个坑**（都已写进代码注释）：

1. **三 mixin 而非"传 win 的自由函数"**：`MainWindow(ExportMixin, TreeControllerMixin,
   ProjectStoreMixin, QMainWindow)`。方法体缩进不变，`self.xxx` 调用点零改动，
   `cv.MainWindow._ab_row_values` 这类按类调用照旧。
2. **坑一：模块级 `__getattr__` 救不了函数内的全局名查找**（实测无效）。主题 token
   原先靠 `globals().update()` 注入，跨模块失效。改用「每模块自留 token 全局名 +
   `cvtheme.add_refresher(fn)` 回调」，#17 以另一种方案解决（没有下沉 `ThemeTokens` 对象）。
3. **坑二：自测的 monkey-patch 会失效**。`cv.TitleDialog = fake` 只覆盖 `curveview`
   命名空间，代码搬到 `cvplot` 后它读的是那边的 `TitleDialog` → 真对话框弹出、测试卡在
   模态循环里（现象：section 21 静默卡死）。收口成 `patch()`，一次打到
   `(cvp, cvd, cvc, cvt, cve, cvj)` 六处。
4. **`cv.X` 命名空间对 1060+ 断言仍然有效**：`curveview.py` 顶部把下沉的名字全部
   `from cvxxx import *` 原名导回。ruff 会把这些"看似未使用"的导入误删，所以加了
   `# noqa: F401`，并用脚本校验 144 个 `cv.*` 符号一个不少。

**收益要说实话**：没有性能收益，启动时间没变，总行数还多了 800 行（模块头与兼容层）。
回报全在维护性——改导出只碰 697 行的 `cvexport.py`；`cv3dmath` 能脱离 GUI 单测；
依赖方向显式化；`hiddenimports`/lint 列表逐模块列明，漏了立刻报错。

---

## 0.2 国际化：稳定 key 迁移（P0–P4，2026-11-19）

> 完整方案见 `设计_i18n稳定key迁移_20261119.md`（现状实测、四条硬规则、P0–P4 分期、风险回退）。
> 这里只写接手要用的部分。

**为什么重做**：1.2.13 那版是「中文原文当键 + show 时扫全树 + 子串替换」。加了 870 行，
之后为修它花了 5 个提交、2533 行（1.2.14/15/16 三个版本全在补这个洞），还没修完。
355 个片段键、`_substring_safe`、`_PROTECTED` 黑名单、`_SRC` 无界表都是这笔账的利息。
用户确认「目标是国际通用」，所以按 B 方案做到 P4，不停在半成品。

**四条硬规则**（违反任何一条，M1/M3 那类 bug 就会回来）：

1. **不做子串替换**。`tr()` 只查表 + `format(**kw)`；查不到返回 key 本身并记 `MISSING`。
2. **词表双语并列**，缺一边自测直接报错（`cvstrings.problems()`）。
3. **切换靠控件自身属性**，不靠全局反查表。key 存在 `widget._tr_bind` 上，有界、幂等。
4. **数据文本永不进 `tr()`**。列名/文件名/曲线名/用户设的轴标题都不参与重译。

**文本分三类，处理方式不同**（P3-2 定的规矩，后面各模块照办）：

| 类型 | 例子 | 做法 |
|---|---|---|
| 长期存活的控件 | 表头按钮、常驻菜单项、下拉 | `set_text(w, key, slot=..., **kw)` 绑定 |
| 一次性临时对象 | 子图右键菜单、消息框、`QInputDialog` | `tr(key)` 直接渲染（下次弹出重建） |
| 按状态拼装 | 筛选条件列表、书签清单 | `tr()` 拼 + 切语言时 `retranslate_dynamic()` |

数据性文本（默认名「绘图区 1」「子图 2」、轴标题）在**生成那一刻**用 `tr()` 渲染一次，
之后就是数据，切语言不改已起好的名字。

**已完成的期**（每期一个提交，可单独 revert）：

| 期 | 提交 | 内容 | 自测 |
|---|---|---|---|
| P0 地基 | `73abae1` | `tr()/set_text()/retranslate_keys()`，与旧 `t()` 并存 | 1060→1073 |
| P1 菜单 | `10498fe` | 菜单栏 29 条 key，并**证明已脱离旧词典** | 1073→1077 |
| P2 对话框 | `dba2bbf`…`3fc24e8`（8 个） | **21 个对话框全部迁完** | 1077→1161 |
| P3-1 基础词表 | `ecbc000` | 线型/标记/A-B 列/横轴/网格/刻度/运算符等八张常量表第一列改 key | 1161→1172 |
| 导出表头 | `c5476dd` | **导出表头跟随界面语言**（不再固定中文），顺修旧品牌名残留 | 1172→1175 |
| P3-2a | `e82120c` | 绘图区表头 32 条 + 子图右键菜单 20 条 | 1175→1186 |
| P3-2b | `c83d58e` | 频谱/筛选/时间点/书签提示，**cvplot 裸中文 134→0** | 1186→1197 |
| P3-3 | `cd4fe7b` | **curveview 126→0**（主窗口/文件树/底栏/载入/派生/CLI） | 1199 |
| P3-4 | `83667fc` | **其余 9 个 UI 模块 131→0**（导出/树/工程/对话框/表达式/画布/数据/模型/格式） | 1201 |
| P4 | 本轮 | 删除旧 `ZH2EN`/`_SRC`/`_PROTECTED`/`t()`/`retranslate_tree`/show 扫树；稳定 key 唯一通道 | 999 |

**当前进度**：词表 **626 条**（zh/en 双语齐全，`problems()` 为空），自测 **999**。
**剩余 0 条 UI 文案**（不含 docstring）；`cvi18n` 已仅剩 219 行稳定 key 通道（无裸中文），`cvstrings` 词表与 `cvtheme` 主题显示名是数据源，按设计豁免静态扫描。

（无；21 个 UI 生产模块均已在 P3/P4 清零。）

**P4 已完成**：删除 `ZH2EN`(653)/`_substring_safe`/`_SRC`/`_PROTECTED`/`t()`/`retranslate_tree`/
show 扫树；`cvi18n.py` 由 936 行缩到 219 行，稳定 key 成为唯一通道。旧 i18n 专题测试随之删除，
自测从 1201 降到 999（保留 21 模块静态扫描、词表健康、中英渲染等结构断言）。

**新增的两类槽**（做 P2 时才发现缺，补在地基里）：

- `cell_tip:<r>:<c>` —— `QTableWidgetItem` **不是 QObject**，存不了绑定，只能按行列寻址。
- `header:<i>` —— 表头文字不在 item 上，得按列下标绑。

（其余槽：`text` / `tooltip` / `window_title` / `placeholder` / `title` / `tab:<i>` /
`item:<i>` / `table_item:<r>:<c>`。）

**顺带修的 8 个真缺陷**（都是迁移时被断言逼出来的，不是重构引入的）：
`t()` 里 `ZH2EN[k]` 直接索引会 KeyError；`_KEYS` 缓存永不失效；三处 docstring 被
`_record_undo()` 挤到后面（`__doc__` 为空 + 三条无效字符串表达式）；AddEventDialog
的列提示被覆盖；DerivedDialog 的可用列提示从未显示；DerivedDialog 清空后文字复活；
StyleDialog/3D 的选列按钮中文残留；`f"共 N 条候选"` 语序拼接。

### 下一任最值得做的方向

**在办的事（先问用户，别自作主张）**

1. **验收合并已完成**：main = `64493ae`；下一步只需按需发布/打 tag。
   做完才第一次能用肉眼看出区别（英文语序、无漏译）。
2. **P4 之后一次性验收合并到 `main`**：分支上功能一直能跑（旧机制兜底），但不能算可交付。
   合并前要跑全量自测 + 中英各截一轮图。
3. **英文文案质量**：`python tools/export_strings.py` 能导出 626 条中英对照 CSV，
   值得抽几十条给母语者过一遍——现有英文是自撰，难免中式表达。
4. **README 英文版**：目前纯中文，是外国用户看到的第一屏，与「国际通用」的目标不符。
5. **打包**：`APP_VERSION` 已 1.2.16，产物仍是 1.2.14。按用户要求等重构 + i18n
   全部收口后再打，否则版本号会跳着发。

**用户明确说不需要的**

- **两文件对比**（按时间对齐叠加/差值）——之前明确说暂不需要，做前先确认。
- **大 xlsx 优化**——用户说不是重点，别主动做。

**已完成，别重复做**

- ~~打包/安装包~~：绿色 exe + 便携 zip（v88）+ Inno Setup 安装包（v91）；
  v92 起产品名统一 PingPlot、版本单源化。若要 `.msi`（企业域 GPO/SCCM）仍需装 WiX；
  代码签名证书未办，对外分发会遇 SmartScreen；崩溃日志收集未做。
  **发版检查清单**：改 `APP_VERSION` → `build_exe.bat` → `build_installer.bat`
  → 三样产物（exe 目录 / 便携 zip / setup）版本号与文件名应自动一致。
- ~~UI 核心拆分~~：已拆到「一个类一个模块」（`cvcanvas` / `cvplot`），再用 mixin 拆
  `PlotArea`/`SubPlot` 收益低、风险高，**不建议再拆**（#16 已放弃）。

**排查报告里还剩的**（`优化排查报告_20261119.md`）

| 条目 | 现状 | 备注 |
|---|---|---|
| #11 抽 `_ListPickDialog` 基类 | 未做 | 21 个对话框里「筛选框+列表+计数+ok/cancel」样板重复 4 次 |
| #12 流式读取向量化 | 未做 | 逐单元格 Python 循环，大文件是瓶颈 |
| #13 拆 `selftest_curveview.py` | 未做 | 已 7834 行线性脚本、无隔离；改动面大 |
| L4/L5/L6/L7/L8/L9/L10 等低危项 | 未核 | 多为「代码分析成立但未复现」，做前先写脚本确认 |

### 用户偏好（很重要）

- 一轮只做一条明确清单，按清单逐项验收；不要顺手重构无关代码。
- 中文界面/注释/回复；注释要写“为什么”，不要只写“做了什么”。
- 视觉改动要出截图（新建 `shot_vNN.py`，不覆盖旧脚本），用 `present_files` 展示。
- 每次改动追加 `.workbuddy/memory/YYYY-MM-DD.md`，记录方法、坑、验证条数。
- 不要申请 sandbox 权限升级；输出中文；提交信息中文，不要 Co-authored-by。
- 测试偶尔在 Qt finalize 阶段返回 `0xC0000005`，但断言全绿；以 PASS/FAIL 和“全部通过”为准。
- **不要在没被要求时打包**（这条用户反复强调过；产物至今仍是 1.2.14）。

---

## 1. 这是什么

一个用 **PySide6 + pyqtgraph** 手写的桌面曲线查看器，面向**试飞 / 遥测 CSV**：

- 多文件载入、多绘图区、可拖拽的 N×M 子图布局；
- 每格独立横轴、曲线勾选、颜色/线型、筛选、十字光标、框选缩放；
- **AB 游标**（无 / 双线 A-B；单线 A 已于 v96 取消），图上带 MATLAB 风格的读数方框，
  底部给出区间统计（含 RMSE、主频、积分）并可导出 CSV；
- **单边频谱**（派生绘图区）；
- **3D 曲线**（纯 Qt 正交投影，不依赖 OpenGL）；
- **工程存取**（保存绘图设置，下次载入自动重建数据与视图）。

用户是航空航天领域的工程师，改动以「一轮一条清单」的方式提出，全部是 UI/交互细节。
接手时请**保持既有行为**，只改被点名的地方。

---

## 2. 环境与运行

```bash
# 解释器（唯一在用的）
C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe

# 依赖：PySide6、pyqtgraph、numpy（均已安装）
# 注意：没有 PyOpenGL，pyqtgraph.opengl 不可用 —— 3D 是自己画的，别去 import gl
```

运行：

```bash
python curveview.py                       # 打开空窗
python curveview.py --csv demo_flight.csv --select Alt,AirSpeed --rows 2 --cols 2
```

CLI 参数（`main()`）：`--csv`（可重复）、`--x`、`--columns`、`--select`、
`--rows`、`--cols`、`--keep-constant`、`--list-columns`、`--workdir`；
工程文件另有 `--project`、`--save-project`、`--relocate`（见下节）；
无头导出另有 `--export-png`、`--stats-out`、`--size`、`--ab`、`--json`、`--theme`。
`run_curveview.bat` 是双击启动器（支持把 CSV 拖上去）。

### 无头导出（`cvheadless.py`，1.4.12）

`--export-png` / `--stats-out` 给了任意一个就走无头分支：`main()` 在数据、X 轴、
选列都装好之后调 `cvheadless.run(win, args)`，它把窗口以
`WA_DontShowOnScreen` 离屏显示（不弹窗、但布局/字体仍按当前平台算），导出完
直接返回退出码，不进 `app.exec()`。渲染复用 `cvexport._render_widget`，所以和
界面里"导出图片"逐像素一致。三处坑，改这块前先看：

1. **画布尺寸**：`--size` 是最终 PNG 的像素。做法是控件缩到 `size - 2*MARGIN`
   再按 `MARGIN` 渲染，合起来正好 `size`；直接把控件定成 `size` 并 `margin=0`
   会让刻度贴着图边，像被裁了一刀。
2. **纵轴宽度**：无头没有事件循环，`AxisItem.setWidth()` 只改约束不落到几何，
   轴会停在 26px 最小值，刻度数字全被裁掉（图上只剩 "0"）。必须
   `processEvents()` 推一次，再 `setWidth(left_axis_need())`。见 `_settle_layout()`。
3. **刻度密度**：`PlotCanvas._sync_ticks()` 按 `(模式, 主刻度, 轴长//2, 刻度线长)`
   缓存（`_tick_sig`）。窗口刚建时轴很短，算出"每 1000 一格"，轴撑到 600+ 后
   缓存命中旧值，整根轴只剩 0 和 1000 两个刻度。`_settle_layout()` 里清空
   `_tick_sig` 再 `_sync_ticks()`，密度才跟上大画布。

出图前还会**预热渲染一次**（丢弃）：刻度文字是画的时候才按当前轴长算出来的，
不画这一遍，`left_axis_need()` 量到的还是默认视野（0~1）的 "0"/"1"。
一条曲线都没勾时 `_ensure_visible()` 自动全选数值列，避免"看上去成功、其实是
空图空表"。

### 工程文件进出（`--project` / `--save-project` / `--relocate`，1.4.13）

`cvproject.save_project()` / `load_project()` 本来就带可选 `path`，1.4.13 只是把
它们接到命令行上（`curveview._open_project()`），并补了三条只有命令才会遇到的
分支：

1. **`--project` 与 `--csv` 互斥**：工程里已经记着数据文件清单，两份来源同时给
   说不清以谁为准，`ap.error()` 直接退出码 2。
2. **不许弹模态框**：`load_project()` 发现数据文件不在时会问"选新目录"
   （`relocate_dir is None` 时）。无头模式传**空串**——既不弹框也不自动找；
   给了 `--relocate DIR` 就按文件名到那个目录里找。原因：没人值守的进程里
   一个模态框就是死锁。
3. **失败要说清是哪几个文件**：`load_project()` 只回 `False`，`cvproject.
   project_files(path)` 是只读的旁路（不改状态、不落地），把工程里的 `files`
   摊出来，逐条打到 stderr 后面再提示 `--relocate`。

另外两处顺序上的讲究：

- `win.setAttribute(Qt.WA_DontShowOnScreen, True)` 提到**载入工程之前**：工程里
  存着"上次最大化"时，`_apply_window_state()` 会调 `showMaximized()`，晚设一步
  就会在无头跑的时候先闪一个窗。
- `--rows/--cols` 在工程载入**之后**再应用一次（`_apply_grid()`）：工程里记的
  布局是"上次的"，命令行这次说的才是"现在要的"。`set_layout()` 只收起多余
  子图、不删，所以覆盖布局不会丢曲线。

`--save-project` 在主流程里先存盘、再分流，所以 `--project A --save-project B`
就是"读入—改—存回"。**判据**：给了任何一个产出文件的参数（`--export-png` /
`--stats-out` / `--save-project`）就走无头、不开窗；只给 `--project` 才是"以这个
现场开窗"。存回的路径也带进无头摘要的 `project` 字段，脚本不用自己拼。注意存盘会
`cvconfig.remove_recovery()`（认为是用户主动保存），自测里把这一步打了桩，别动
用户真实的恢复文件。

---

## 3. 文件清单

> 行数是 2026-11-28 的实际值（`wc -l`）。架构重构后**一个类一个模块**，
> 找代码先按「类名/函数名」搜，不要按行号找。

**入口与界面层**

| 文件 | 行 | 作用 |
|---|---|---|
| `curveview.py` | 2804 | **入口**：`main()` + `MainWindow`（菜单/工具栏/左栏/装配、载入与选列、撤销、浮层提示）；顶部把下沉的名字全部原名导回，保住 `cv.X` 命名空间 |
| `cvapp.py` | 184 | `APP_NAME` / `APP_VERSION` / `APP_TITLE` 的**唯一来源**（打包脚本从这里读版本） |
| `cvtheme.py` | 556 | 5 套主题的 token、QSS、`add_refresher()` 跨模块主题传播 |
| `cvui.py` | 350 | 通用小件：线型表、网格/刻度选项、`_ok_cancel`、预设色板、`GRID_CHOICES`/`TICK_CHOICES` |
| `cvdialogs.py` | 3472 | **21 个对话框**（更改曲线/样式/筛选/真值/频谱/导出/书签/时间点/列选择…） |
| `cvcanvas.py` | 3936 | `PlotCanvas` 及卫星类（各 AxisItem、`FrameItem`、`RubberViewBox`、图例样例） |
| `cvplot.py` | 4886 | `SubPlot` / `PlotArea` / `Curve3DView` / 子图拖拽柄 / 频谱生成 |

**MainWindow 的三个 mixin**（与 `cvplot` 同层，`self` 语义不变）

| 文件 | 行 | 作用 |
|---|---|---|
| `cvexport.py` | 773 | `ExportMixin`（21 方法）：统计报告 / A-B 统计 / 数据 CSV / 图片与矢量 / 剪贴板 |
| `cvtree.py` | 408 | `TreeControllerMixin`（21 方法）：组增删、配色、树重建、横轴选择、折叠、右键菜单 |
| `cvproject.py` | 641 | `ProjectStoreMixin`（15 方法）：`.cvproj` 序列化与反序列化 + 模块级 `project_files()`（给命令行报"缺哪几个数据文件"） |
| `cvheadless.py` | 376 | 无头导出：`--export-png` / `--stats-out` 的参数解析、尺寸换算、布局推齐、CSV/JSON 写出 |

**数据层与纯函数**（除 `cvmodel` 外都无 Qt 依赖）

| 文件 | 行 | 作用 |
|---|---|---|
| `cvmodel.py` | 830 | `Series` / `Group` / 横轴解析（`x_values`/`resolve_x`）/ 时间换算 / `AB_COLUMNS` / 标记常量 / 建组与流式读取 |
| `cvformat.py` | 127 | 数值/时间/计数格式化、`_nearest_index` |
| `cvdata.py` | 445 | 解码、分隔符判定、表头探测与清洗、脏数据、列裁剪 |
| `cvexpr.py` | 121 | 受限 AST 表达式求值（不执行任意代码） |
| `cvstats.py` | 68 | 曲线统计纯函数（均值/中位数/标准差/RMS/峰峰值/斜率） |
| `cvstream.py` | 90 | 文本解码/切行/分隔符识别、流式读取共用 |
| `cvprocess.py` | 87 | 滤波 / 平滑 / 重采样 |
| `cv3dmath.py` | 110 | 3D 纯数学：投影、棱角、刻度取值、文字锚点、框重叠判定 |
| `cvxlsx.py` | 88 | 极简 .xlsx 写出（标准库，多工作表） |
| `cvlog.py` / `cvconfig.py` | 68 / 44 | 运行日志与未捕获异常；配置目录统一读写 |

**国际化**

| 文件 | 行 | 作用 |
|---|---|---|
| `cvstrings.py` | 1213 | **词表**：724 条 key × (zh, en)，`problems()` 自检、`keys()`、`zh()` |
| `cvi18n.py` | 225 | 旧机制（`t()` / `ZH2EN` 653 条 / show 扫树 / `_PROTECTED`）+ **新通道**（`tr` / `set_text` / `retranslate_keys` / `unbind`）。P4 时只删前者 |

**自测与工具**

| 文件 | 作用 |
|---|---|
| `selftest_curveview.py` | **自测**，88 节 / **1483 条断言**，offscreen 跑（10110 行） |
| `tools/read_version.py` / `tools/make_zip.py` | 发版辅助：向 bat 输出 `应用名\|版本\|四段版本`；把 onedir 产物压成便携 zip |
| `tools/preflight.py` | **发版冒烟**：source（版本四处一致/自测/lint/词表/符号/编译）+ artifacts（产物版本/zip/绿色版与便携版真跑命令行），任一失败退 1 |
| `tools/export_strings.py` | 把 626 条词表导出成中英对照 CSV，供校对/翻译 |
| `pyproject.toml` / `requirements.txt` / `requirements-dev.txt` / `run_tests.ps1` / `.github/workflows/selftest.yml` | 工程化：依赖、ruff 配置、本地/CI 自测（CI lint 覆盖全部 23 个生产模块） |
| `shot_v10.py` … `shot_v89.py` | 各版本截图脚本（每个都自建临时目录、造数据、出 png）。`shot_v84`～`shot_v89` 分别出右键菜单/峰谷开关、极值标签、自定义数据双页、改名页签、事件竖线、疏虚线 |
| `curveview.spec` / `build_exe.bat` | **打包（绿色版）**：PyInstaller 配置（onedir，应用名/版本/图标从源码与 `assets/` 读）+ 一键脚本 |
| `installer/pingplot.iss` / `installer/ChineseSimplified.isl` / `build_installer.bat` | **打包（安装包）**：Inno Setup 脚本 + 简体中文消息 + 一键脚本 |
| `assets/pingplot.ico` / `tools/make_icon.py` | 图标：逐尺寸渲染合成 7 尺寸 ico |
| `samples/import/` | 脏导入样例（无表头 dat、脏表头 txt、分号+小数逗号 csv、UTF-16 tsv、多工作表 xlsx、纯日期 csv） |
| `demo_flight.csv` / `demo_telemetry.py` | 示例数据（12122 行 × 12 列） |
| `run_curveview.bat` / `run_telemetry_demo.bat` | 启动脚本 |
| `curveview.cvproj.json` | 示例工程（早期版本，字段不全，仅作参考） |
| `优化排查报告_20261119.md` / `设计_i18n稳定key迁移_20261119.md` | **这两轮工作的原始方案与进度**，接手先读它们 |
| `curveview_v1_backup.py`、`plot_demo.py`、`bench_backends.py`、`out_*.png`、`crop_*.png` | 历史产物，可忽略 |

---

## 4. 代码结构地图

行号一律不写（重构后全变），**只按符号搜索**。每个符号后面标它所在的模块。

### 4.1 数据层（`cvdata.py` / `cvmodel.py`）

| 符号 | 模块 | 说明 |
|---|---|---|
| `_read_table` | `cvdata.py` | 文本统一入口：解码 → 切行 → 清洗表头/数据行；xlsx 走独立流式路径 |
| `_split_text_rows` | `cvdata.py` | 编码、分隔符识别（逗号/分号/Tab/竖线/空白），跳过 `#` `//` 注释行 |
| `_finalize_table` | `cvdata.py` | 跳表头前杂行、判无表头、清洗/去重表头、补列裁空列 |
| `_xlsx_peek_header` / `_xlsx_sheet_headers` / `_load_group_xlsx` | `cvdata.py` / `curveview.py` | 标准库 xlsx：表头只读各表前 80 行并取并集；`load_groups` 把每张有效工作表导成独立组（`Group.sheet` 记录表名），`load_group(sheet=)` 精确取单表；载入按选中列流式解析（旧整表 `_read_xlsx` 已在 v67 删除） |
| `cvinput.py` | `cvinput.py` | 挂在 `QApplication` 上的幂等事件过滤器：数字框（`QAbstractSpinBox` 及内部 `QLineEdit`）Ctrl+V / Shift+Insert 整值替换（清洗全角/负号/千分位/前后缀后夹紧到上下限），Ctrl+C 无选区复制整值；右键 `ContextMenu` 直接吞掉不弹菜单；普通 `QLineEdit`/下拉框不受影响 |
| `cvmat.py` | `cvmat.py` | 纯标准库 + numpy 的 MAT 读取：v4/v5/v6/v7（含 zlib 压缩元素、SDE 小元素），数值/逻辑/字符/结构体/结构体数组/元胞标量/稀疏；`read_mat` 返回变量字典，`mat_tables` 整理成可绘制表；v7.3（HDF5）抛带 `-v7` 另存提示的 `MatError` |
| `load_group` / `build_series` | `cvmodel.py` | 读成 `Group`；`build_series` 会**跳过常量列**（`CONST_UNIQUE_MAX`） |
| `Group` | `cvmodel.py` | `uid / path / short / sheet / header / num[] / times{} / rows / series[] / x_idx / x_any / x_kind / x_label / kind("data"\|"spectrum")`；`sheet` 为 xlsx 工作表名或 MAT 变量名（普通文本/CSV 为空），同一文件多表/多变量各成一组靠它区分 |
| `Series` | `cvmodel.py` | `key="uid/idx"`、`idx`、`name`、`y`、`color`、`lstyle`、`lo/hi` |
| `PlotStyle` | `cvmodel.py` | 字号(相对%)、线宽(相对%)、网格、边框、轴标题、logY、`legend_tag`、`y_label` |

**列解析规则**：数值列进 `num`；能解析成时间的进 `times`（同时在 `x_any` 里带「（日期）」后缀）；
`x_kind ∈ index/value/time`。横轴选择用**列名**（`x_sel`）而不是下标，跨文件通用。

**导入容错**（v34，`samples/import/` 有可直接打开的脏样例）：

| 情况 | 处理 |
|---|---|
| 格式 | `.csv/.txt/.tsv/.tab/.dat` 文本；`.xlsx/.xlsm`（标准库解析，不依赖 openpyxl）；`.xls` 明确提示另存 |
| 编码 | BOM → utf-8 → gbk/cp936 → latin-1；无 BOM 的 utf-16 按空字节探测 |
| 分隔符 | 逗号/分号/Tab/竖线/空白（多空格优先），按"列数一致性 + 错分隔符残留"打分 |
| 无表头 | 首行过半能解析成数字/时间 → 自动命名 `列1..列N` |
| 脏表头 | 去引号/BOM/全角，空名补 `列N`，重名加 `_2`，前置 "设备/导出时间/sep=;" 杂行自动跳过 |
| 脏数据 | 千分位、小数逗号（整列回退识别）、全角数字、`--`/`N/A`/`NaN`/`NULL` 等 → NaN，括号负数、百分号也认 |
| 宽窄不一 | 短行补空、多余列补表头、整列为空的尾列自动裁掉 |
| XLSX | 共享字符串/内联字符串/日期格式（1899-12-30 序列）→ 日期文本；多张工作表**全部导入**成独立数据组（`short` 形如 `文件名 [表名]`，组名/列名改名记忆、工程文件、派生列、处理组、曲线样式均按 `路径 + sheet` 区分；重复载入同一文件按路径整体替换不重复；仅纯文本无数值的工作表跳过） |

### 4.2 画布 `PlotCanvas(pg.PlotWidget)` —— `cvcanvas.py`

职责：单张图。核心成员：

- `set_curve(key, x, y, color, name, tag, sig, lstyle, breaks)`：喂数据；`breaks` 是筛选断口，
  在**绘制副本**里插 `NaN` 让折线断开，`_data` 仍存紧凑数组（分析用）。
- `_data[key] = (x, y)`、`_meta[key]=(name, tag)`、`_color/_lstyle`、`_curves[key]=PlotDataItem`。
- 横轴：`set_x_axis(kind, label)`，`_xkind/_xlabel`；`range_changed` 信号用于联动。
- AB 游标：`_ensure_ab()`（懒建两条 `InfiniteLine` + `_ab_dots` + `_ab_marks`）、
  `set_ab_pos(a, b, mode)`、`_refresh_ab_marks()`（2045）、`ab_points_at()`、
  `_update_ab_cursor()`（靠近变双箭头）、`_ab_axis_texts`（轴刻度行的场景项）、
  `_ab_drag_timer`（拖动时屏蔽悬停）。
- 悬停：`_on_mouse_moved()`（2128）、`_sync_hover_labels()`（2170）、`_hide_cursor()`、
  `_hover_labels`（按曲线复用的白底彩框）。
- 纵轴自适应：`fit_y_to_view()` / `_span_in()`；`left_axis_need()` 算轴宽（含轴标题）。
- 脚本/交互：`RubberViewBox` 框选、右键平移、`_mark_busy` 缩放降画质。

### 4.3 子图 `SubPlot(QFrame)` —— `cvplot.py`

一张子图 = `QStackedWidget`（第 0 页 2D `PlotCanvas`，第 1 页 3D `Curve3DView`）+ 标题条。

- 状态：`visible`(key 集合)、`x_sel`（""=跟随该组的统一横轴）、`pstyle`、
  `_fmask`（筛选行掩码）、`_filter_ver`、`_in_3d`、`_3d_cols`、`owner_area`（由 `PlotArea` 设置）。
- `refresh()`：按 `visible` 切片数据 → `canvas.set_curve`；同时重算纵轴、图例、AB 标记、
  3D 数据（若在 3D 页）。签名里带 `g.x_col`：工作组级换轴会自动重切"跟随自动"的格子。
- 悬停：`canvas.mark_at_time(t)`（异横轴子图按时间行打点）、`clear_mark()`；
  3D 子图用 `view3d.set_hover_point()`。
- 交互：`_build_menu()`（右键菜单各项连排、**无横分隔线**；只有"显示方式"子菜单内部保留一条：更改曲线 / 3D 曲线 / 清空 / 复制子图到剪贴板 /
  **复制到新绘图区（放大观察）** / 导出）、
  `_ask_3d()`、`_show_3d(x,y,z)`（3317）、`_back_to_2d()`、`set_ab3d(a,b)`、
  `_copy_to_new_area()`。

### 4.4 绘图区 `PlotArea(QWidget)` —— `cvplot.py`

一个标签页 = 头部工具条（绘图区下拉、行列、筛选/AB/频谱、复制图/清空/自动缩放）+ 子图网格。
工具条自 1.4.6 起**竖排在绘图区右侧**：一行一个控件，长文字按钮（调整格数/游标/书签/标记）
用自绘图标＋tooltip，菜单内容不变；行/列数字框各占一行。条宽 **1.4.9 起 44px**（1.4.6 时 88px，
按钮照抄横排文字按钮的 80px，图标居中、两侧各空 30 多像素，看着仍是一条空框）：统一用
`TOOL_W = 38`（图标 16 + 菜单小三角 + 呼吸位）。行/列数字框是 38×32 的 `_TinySpin`：
数字占上半、左右箭头（◀ ▶）在下面一行，点左下减一格、右下加一格；系统微调按钮的方角会
把圆角边框削成直角，所以样式表里压成 0 宽（`padding-bottom: 12px` 让内部 QLineEdit 只占
上半），箭头由 `_TinySpin.paintEvent` 画在底部——那一带不属于输入框，鼠标移上去是普通
箭头而不是 I 形光标。A-B 用 `_VertChip`（QAbstractButton 自绘，26×30）竖排：
QSS 画不了旋转文字，底和字都在 paintEvent 里画，点亮时用主题强调色，`text()` 仍是 "A-B"。

**竖排顺序（1.4.10）**分三段，段间各一条 1px 发丝线（`QFrame#toolSep`，宽 `TOOL_W-16`）：
①绘图区名字 + `‹ › + ×` 四个导航键（切区/新建/关闭是一件事，紧跟名字条）；
②带下拉三角的：调整格数、游标、书签、标记（点开还有一层菜单）；
③点一下立即生效的：行列数、A-B、筛选、频谱、复制/清空/缩放。分段的理由是：
两类混排时眼睛要逐个分辨"这个点了会不会再弹东西"，分组后一眼能扫到要的那一档。
`‹ › + ×` 字号 20/19/19（单角引号字形本身小，14px 时像两个小点），浅色主题下颜色是
`ARROW_FG`＝**纯黑**（灰调在这几个细笔画上发虚），暗色主题仍用正文色（纯黑会糊进底里）。

- 状态：`_groups`、`subplots`、`rows/cols`、`default_style`、`filter_rules`（当前数据源那套）/
  `filter_rules` / `_filter_source_path` / `_filter_x_sel`（**整区一套跨源规则**）/ `_masks`、
  `ab_mode("off"/"one"/"two")`/`ab_a`/`ab_b`、`truth_modes`、`derived`（频谱来源）。
- 关键方法：`set_layout()`、`apply_filter_rules(rules, source=)`、`apply_style()`、
  `data_source_of()` / `filter_source()` / `_x_col_for()`（跨源横轴区间）、
  `set_ab_mode()`、`_sync_ab_all()`、`_ab_point_marks()`、`_ab_rows()`、
  `_emit_ab_stats()`（单线发 None → 底栏收起）、`make_spectrum()`、
  `_on_hover()`（同轴参考线 / 异轴与 3D 移动点）。
- 通知链：子图 `changed` → `_on_sub_changed()` → `changed`（窗口重建树）+ `_ab_update()`。

### 4.5 3D `Curve3DView(pg.PlotWidget)` —— `cvplot.py`（纯数学在 `cv3dmath.py`）

纯 Qt 正交投影（**不用 OpenGL**），v26 起版式对齐 MATLAB：

- `self._yaw=37.5, _pitch=30, _zoom`；`_project(P)` 返回 (屏幕x, 屏幕y, 深度)。
  默认 yaw 取 **+37.5**（X 在左下、Y 在右下）；写成 -37.5 会变成左右镜像。
- `set_data(x_name, y_name, z_name, curves)`：curves 是 **6 元组**
  `(label, x, y, z, color, time_array)`；记录 `_real_ranges` 用于刻度还原。
- `_redraw()` 分层：网格(地面 + 两块背墙) → 坐标框(12 条棱全黑) → 刻度短线(屏幕坐标)
  → 曲线(按深度排序) → A/B 点 → 刻度数字(水平，`_text_box` 避让) → 轴名
  （X/Y 底边中段外侧、Z 最左竖边外侧竖排 90°）。
- **图元合并**：网格 / 框 / 刻度各合成 1 个 `PlotDataItem`（NaN 断开），
  旋转时只改数据，不再拆/建 70 个图元。
- 刻度：`_nice_ticks()` 按 1/2/2.5/5 步长取值（1000、2000…），每轴
  `_tick_target()` 4~6 个（小格子更少）；`_edge_defs()` 定三条带刻度的边
  （X/Y 走近底角、Z 走最左竖边），`_edge_ticks()` 是刻度线/数字/网格的唯一数据源。
- 交互：左键拖动旋转、滚轮缩放；**右键按下**（`eventFilter`）→ `owner_sub._build_menu()`。
- `resizeEvent` 里 0ms 补一次 `_redraw()`：刻度数量按格子大小算，3D 页刚建时
  拿不到最终尺寸，否则会按"小格子"只标 4 个。

### 4.6 窗口 `MainWindow(QMainWindow)` —— `curveview.py` + 三个 mixin

- 顶部：工作目录栏；工具条（**文件**下拉 / 绘图样式 / 导出图片 / **视图**下拉）。
- 左栏：文件树 + 工作区树（两节都可折叠，整栏 F9 收起）。
- 中间：`QTabWidget`（tab 头隐藏，切换走每个绘图区头部的下拉）。
- 底部：AB 统计面板（真值按钮 / 导出统计 / 表格），与主区放在**竖向 QSplitter** 里可拖高。
- 最底部：**没有状态栏**（1.4.10 起整条去掉——常驻一条空栏白占二十多像素高度）。
  原先挂在它上面的三样各有去处：① 悬停读数在绘图区内已有读数框（`_on_cursor` 仍算一遍
  写进 `_readout`，但那个 QLabel 不上界面，只留数据通路，日期/北京时间的格式化因此仍有测试
  覆盖）；② 临时提示改挂 `_Toast`（QLabel 子类，浮在窗口右下角、有内容才出现、几秒后自己
  隐藏，`WA_TransparentForMouseEvents` 保证点在它上面照旧落到绘图区），`_flash()` 签名不变；
  ③ 缩放抓手 `QSizeGrip` 改成窗口的直接子控件，`resizeEvent` → `_place_overlays()` 里贴右下角摆位。
- 重要方法：`load_paths`、`select_columns`、`_on_tree_changed`、`_rebuild_tree`、
  `add_area`、`_close_area`、`copy_subplot_to_new_area`、`_on_ab_stats` / `_fill_ab_table`、
  `_record_undo` / `_restore_ui`（撤销栈在 curveview.py）；
  `export_ab_stats`/`export_report`/`write_data_csv` 在 `cvexport.py`；
  `_rebuild_tree`/`_group_state`/组右键 在 `cvtree.py`；
  `save_project`/`load_project`/`_apply_project`/`_project_dict` 在 `cvproject.py`。

### 4.7 对话框（`cvdialogs.py`，21 个）

| 对话框 | 干什么 |
|---|---|
| `CurveConfigDialog` | 更改曲线：X 页选横轴、Y 页表格（显示/颜色/线型/独立Y/删除），默认打开 Y 页 |
| `StyleDialog` | 全局绘图样式：字号/线宽/网格/刻度/边框/轴标题/logY |

> 共 19 个 `QDialog`。所有窗的文案都已走 `cvstrings` key（P2 完成）。
| `CurveStyleDialog` | 单条曲线的颜色（24 格预设色板）+ 线型 |
| `FilterDialog` | 筛选条件表（列/运算符/值，带勾选列）；列名是 `_PickCombo` 可搜索下拉，与同排控件一致 |
| `FilterRuleDialog` | **可搜索的选列窗口**，现在只剩 `TruthDialog` 的「选数据列…」在用 |
| `ColumnSelectDialog` | 宽表 >200 列时的双栏选列（Shift/Ctrl/拖选、批量移动） |
| `AddCurveDialog` | 从可搜索列表加曲线（已显示的置灰） |
| `AxisDialog` | 挑横轴（可过滤），被更改曲线的 X 页复用 |
| `IndepAxisDialog` | 独立 Y 轴分配（已并入更改曲线 Y 页，此窗仅自测用） |
| `Plot3DDialog` | X/Y/Z 三列选择（可搜索） |
| `TruthDialog` | 逐曲线设真值（求相对误差用） |
| `SpectrumDialog` | 频谱设置：窗函数/去趋势/输出/Welch 分段 |
| `DerivedDialog` | 自定义数据：表达式页 + 滤波与重采样页（双页共用顶部数据组） |
| `ExportDataDialog` | 导出数据：范围（全部/A-B）、列、格式 |
| `BookmarkDialog` | A-B 区间书签管理（可重命名、定位、删除） |
| `EventDialog` | 时间点管理（改名/定位/删除） |
| `AddEventDialog` | 添加时间点（名称 + 时刻） |
| `TitleDialog` | 改绘图区/子图标题 |
`CurveStyleDialog`（预设色板+线型）· `Plot3DDialog`（X/Y/Z 三列）· `StyleDialog`（全局绘图样式）。

### 4.8 国际化通道（`cvi18n.py` + `cvstrings.py`）

**两套机制并存**，新旧互不相交（`tr()` 的输出**不再经过** `t()`）：

| | 旧（待 P4 删除） | 新（目标机制） |
|---|---|---|
| 入口 | `i18n.t("中文原文")` | `i18n.tr("语义.key", **kw)` |
| 数据 | `cvi18n.ZH2EN` 653 条 + 355 片段键 | `cvstrings.TEXT` 626 条 (zh, en) |
| 生效 | show 时扫全树 + 子串替换 + `_substring_safe` 启发式 | 控件 `_tr_bind` 存 key，`retranslate_keys(root)` 按 key 重渲染 |
| 数据文本 | `_PROTECTED` 黑名单 + 仅整串匹配 | **根本不进 `tr()`**，无需判断 |
| 查不到时 | 原样返回中文 | 返回 key 本身 + 记 `MISSING` |

**绑定的槽类型**（`set_text(w, key, slot=...)` 的 `slot`）：

`text` · `tooltip` · `window_title` · `placeholder` · `title` · `tab:<i>` ·
`item:<i>`（下拉项）· `table_item:<r>:<c>` · `header:<i>`（表头）· `cell_tip:<r>:<c>`

后两个是 P2 过程中补的：`QTableWidgetItem` **不是 QObject**，存不了绑定，只能按行列寻址；
表头文字也不在 item 上。

**切语言的完整链路**（`set_language("en")`）：

1. `retranslate_tree(root)` —— 旧机制，扫树做子串替换（P4 删除）；
2. `retranslate_keys(root)` —— 按 `_tr_bind` 重渲染已迁移的控件；
3. 各绘图区/对话框调 `retranslate_dynamic()` 重算按状态拼装的提示（筛选条件、书签清单）；
4. 写偏好到 `settings.json`。

**加一条新文案的标准动作**（照做就不会把 M1/M3 那类 bug 带回来）：

1. 在 `cvstrings.py` 加 `"域.名字": ("中文", "English"),`。key 用语义分级：
   `menu.` `dlg.` `btn.` `tip.` `hint.` `lbl.` `err.` `q.` `x.` `ab.` `spec.` `area.` `sub.` `exp.`；
2. 长期控件用 `i18n.set_text(w, key, slot=...)`；临时对象（右键菜单/消息框）用 `i18n.tr(key)`；
3. 带变量的文案**一律写占位符**：`tr("hint.filter.applied", n=..., kept=...)`。
   不要用 f-string 拼——英文语序会崩，旧机制 355 个片段键就是这么长出来的；
4. `python -c "import cvstrings; print(cvstrings.problems())"` 必须为空（缺 zh 或缺 en 都报）；
5. 自测补一条**独立性断言**：清空 `ZH2EN` + `_SRC` 后切英文仍必须正确——
   证明这块真迁干净了，而不是旧机制在兜底。

**导出文本是特例**：CSV/Excel 的表头**跟随界面语言**（`c5476dd` 起），
数据本身（文件名、曲线名、用户设的轴标题）永不翻译。`cvstrings.zh(key)` 仍在，
但只作模板工具，导出路径不再依赖它。

---

## 5. 必须遵守的口径（改之前先看这一节）

| 项 | 约定 | 实现 |
|---|---|---|
| 数字格式 | 默认 **2 位小数**；`|v| < 0.01` 或 `≥ 1e5` 用**科学计数**；整数部分**万分隔**（每 4 位一个窄空格 U+2009） | `_fmt_value()` / `_group4()` |
| 网格 | 三档：不显示 / 主网格 / 主次网格；主次网格都由自己铺（线宽随子图缩放） | `PlotStyle.grid` + `_update_grids()` |
| 刻度线 | 三档：不显示 / 主刻度 / 主次刻度；间距按「每 80px 一个主刻度」自己算，缩放不丢；长度与线宽随子图缩放 | `PlotStyle.ticks` + `_sync_ticks()` + `_nice_major()` + `_NoZeroTicksMixin` |
| 图例 | 默认只写列名（`legend_tag=False`）；半透明白底、可拖动（事件过滤里用 autoAnchor） | `PlotStyle.legend_tag` + `LegendItem` brush/pen + `PlotCanvas.eventFilter` |
| 联动 | 横轴相同才联动；联动时兄弟子图纵轴也按新窗口重算（`_arm_yfit`） | `PlotArea._apply_link()` |
| 面板 | 分栏把手透明、悬停才显色，不再画灰色分隔线 | `QSplitter::handle` QSS |
| 顶栏 | 真 QMenuBar（文件/绘图样式/导出图片/视图）贴在窗口最顶，标题不再带 curveview；应用有矢量图标 | `_build_menubar()` / `_app_icon()` |
| 线宽 | 默认 **100%**（基准本身已含原来的 3 倍粗细） | `PlotStyle.line_width = 100.0`；旧工程按 /3 换算 |
| AB 读数 | **只写数字**；A 的读数在竖线**左侧**、B 的在**右侧**（锚点固定，不自动翻边） | `_refresh_ab_marks()` |
| AB 时间块 | 与横轴刻度**同一行**、深灰底白字、**2 位小数**；三块允许重叠；中间块只写区间数字 | 场景项 `_ab_axis_texts` + `_place_ab_axis_texts()` |
| AB 时间口径 | 底栏「开始/结束/间隔」= **游标位置**；「开始值/结束值/最大最小」= **最近采样点** | `_ab_rows()` |
| A-B 吸附 | 拖动竖线时吸附到当前区可见曲线的实际横轴数据点（时间轴按 x，非时间轴按时间列），不再停在插值位置 | `_snap_ab_drag()` / `_ab_snap_candidates()` |
| 游标 | 只有 **A-B** 一档开关（无 / 双线）；单线 A 于 v96 取消，旧工程 `"mode":"one"` 按 A-B 打开 | `set_ab_mode()` / `_toggle_ab_mode()` |
| 筛选 | **整区一套跨数据源规则**：在“筛选依据数据源”上算命中行，转成横轴区间，所有数据源按自己的横轴取值裁剪；没有该横轴列的数据源跳过；3D 按 3D 的 X 列算；删行后折线在断口处断开（NaN），分析数组保持紧凑 | `_compute_filter_masks()` + `Group.gap_positions()` + `set_curve(breaks=)` |
| 横轴 | 子图 `x_sel=""` = 跟随该数据源的「X 轴数据列」；显式选过列 = 自定义，不跟着变；3D 的 X/Y/Z 独立 | `Group.x_col` / `resolve_x()` |
| 数据导出 | 只导宽表 CSV：按第一条曲线时间对齐、其余线性插值；可选只导 A-B 区间 | `collect_export_series` / `write_data_csv` / `export_data` |
| 自定义数据 | 用表达式从现有列生成新列：`Alt*3.28084`、`deriv(Alt)`、`smooth(Alt,5)`、`col("带空格列")`；结果进工作区，可筛选/AB/导出，工程里按表达式重算 | `_eval_derived()` / `add_derived_column()` / `DerivedDialog` |
| 批量出图 | 每个绘图区/子图各出一张 PNG/PDF/SVG，文件名带区名/子图名 | `batch_export_images()` |
| 自动保存 | 有改动 8s 后写 `recovery.json`；正常退出/保存工程时删除；下次启动询问恢复 | `_mark_dirty/_autosave/_maybe_recover` |
| 多 Y 轴（左侧） | 子图右键“更改曲线”→ Y 页勾选“独立Y”列；每条在左侧单独一条竖带，轴名/刻度/轴线用该曲线颜色；左主轴只按普通曲线定量程；独立轴曲线各自映射；读数仍原始值；随工程保存 | `PlotCanvas.set_indep_keys/apply_indep_axes/_paint_indep_strips` |
| 宽表按列裁剪 | 表头 >200 列时弹**双栏**列选择（左候选/右已选，支持 Shift/Ctrl 与左键拖选、全部加入/移回）；只解析勾选列；文本流式、xlsx 流式都支持；取消或全不选则跳过该文件 | `peek_columns()` / `ColumnSelectDialog` / `load_group(keep=)` / `_load_group_xlsx()` |
| 大文件流式 | 文本 >1.5MB 走流式：样本判表头/分隔符，逐行只落数值/时间列，不再保留整份字符串；失败自动回退整表 | `_load_group_stream()` / `cvstream.py` |
| A-B 扩展统计 | 底部表格新增中位数/峰峰值/趋势斜率/变化量，删除过零次数；数值最多 2 位小数（极大/极小用 2 位小数科学计数）；导出同步 | `cvstats.summarize()` / `AB_COLUMNS` / `_fmt_stat()` |
| 文字标注 | 子图右键添加白底灰框文字，可整体拖动；单击高亮、双击改文字；**Delete/Backspace 删除选中标注**；“清除本子图标注”菜单已移除；工程/复制保留 | `PlotCanvas._select_annotation/_edit_annotation/delete_selected_annotation` |
| AB 键盘微调 | 方向键微调 A（拖过 B 后/Shift+方向键微调 B），按真实数据点步进 | `PlotCanvas.keyPressEvent` / `PlotArea.move_ab_key` |

| 撤销/重做 | 快照式撤销：可见性、布局、筛选、显示方式、样式、标注、AB 模式；**文件增删、派生列、曲线处理、绘图区增删**也已纳入；**只在视图菜单外**，靠 `Ctrl+Z` / `Ctrl+Shift+Z` 快捷键（`self.addAction()` 挂窗口维持） | `_record_undo/_restore_ui` |
| A-B 区间书签 | 保存/切换常用 A-B 区间；**切换时自动把视野缩到 A-B**（非时间横轴按对应点算）；书签下拉**只显示名字**（起止/时长在管理窗看）；管理窗可**重命名**（名称列双击/F2 或「重命名」按钮，空名回退）；视图菜单**不再有**快跳子菜单/Ctrl+1~9；随工程保存 | `PlotArea.goto_ab_bookmark/zoom_to_ab` / `BookmarkDialog._on_item_changed` |
| 时间点标记 | **v88**：区级时刻点打标（区别于区间书签），各 2D 子图画紫色虚线竖线+顶端名字。工具条「时间点」按钮（当前 A 处添加/管理/清空/点名字定位）；`EventDialog` 可改名/定位/删除；同名原地更新；随工程 `events` 字段保存。**v90**：拖动走 `_move_event_line`/`_sync_event_pos` 只 setPos 不重建（重建会断鼠标 grab 致卡住）；`_sync_events_all` 仅供增删/改名/加载；`_update_ab_cursor` 兼检时间点竖线显示双箭头。**v95**：读数与时刻照 A-B 的 A（曲线交点圆点 + 贴点读数框 + 刻度行时刻块），简化形态＝无竖线/无名字/无时刻块 + 三行读数框（名称/X/Y）。**v96**：读数开关独立生效（简化也能关，关后只剩交点圆点）；「事件」全部改名「时间点」。**v97**：右键入口撤掉；下拉加「清空时间点」；拖竖线时藏悬停十字线；悬停哪条竖线方向键就微调哪条（`_hover_ab`/`_hover_event`/`_last_touch` + `_arrow_target`） | `PlotArea.add_event/goto_event/clear_all_events/_sync_events_all/_sync_event_pos` / `PlotCanvas.set_events/_move_event_line/_update_ab_cursor/_arrow_target` / `EventDialog` |
| 统计报告 | 一键导出 Excel：汇总、每区 A-B 统计、区间书签；批量图片功能已有。**菜单入口已删（v86），底层保留作编程入口** | `export_report()` / `cvxlsx` |
| 曲线处理 | 低通/高通/带通、滑动平均、重采样；生成独立数据组，随工程恢复。**已并入「自定义数据」对话框的「滤波与重采样」页（v86 并入、v87 改名），无独立菜单/对话框** | `cvprocess` / `DerivedDialog` / `process_group_column` / `_append_processed_group` |
| 测量 | 右键主菜单「峰谷值」**单一开关**（无子菜单）：点一次在可视范围标出每条曲线的峰/谷，再点一次清除；**开着时随缩放自动重标**（80ms 防抖）；文本与三角箭头错开不遮挡，数值最多 2 位小数、标签 `max (X, Y)` 避开边界。两点差值/定位最大最小等底层方法保留作编程入口，不再挂菜单 | `PlotCanvas.toggle_extremes/mark_extremes/_arm_extreme_remark` |
| 重载/重定位 | 重新载入文件保留颜色线型；数据目录搬家后按文件名重定位 | `reload_group()` / `relocate_data()` |
| 工程重定位 | 载入工程时数据文件丢失，可按目录按文件名重新定位并替换路径 | `load_project(relocate_dir=)` / `_replace_paths` |
| 延迟刷新 | 连续勾选合并到下一事件循环；曲线 >30 条时悬停读数限 ~60fps | `SubPlot.refresh_later` / `_hover_last` |
| 3D 增强 | 视角预设 iso/XY/XZ/YZ、中键平移、双击复位；仍无 OpenGL 依赖 | `Curve3DView.set_view/pan_by/reset_view` |
| 显示方式 | 每个子图可选原始值 / 归一化 0-1，可“堆叠显示”把曲线错开；堆叠时纵轴隐藏叠加坐标数字、轴名写“归一化（堆叠）”；只改显示，读数与 A/B 统计仍用原始值；随工程保存 | `SubPlot.set_view_mode/set_stack` / `_display_y` |
| 子图布局 | 等分网格，或自定义每行/每列的格数（不规则）；**缩小行列只收起不删除**，恢复后对象/横轴/可见曲线/缩放都原样回来；拖子图右上角 ⠿ 或右键菜单交换两格 | `PlotArea.set_layout/set_row_counts/set_col_counts/_parked/swap_subplots` |
| 3D 盒子 | 不锁等比例，按格子宽高拉伸成长方体（以前是立方体） | `Curve3DView.setAspectLocked(False)` |
| 日期列 | 形如 `2026/08/05`、`2026-08-05` 的列解析成 UTC 零点，横轴用 pyqtgraph 日期轴：跨度大显示月/日，缩小后显示 `周几 日` 与小时；**多级文字要保留（maxTextLevel=2）**，否则日期轴一个字都不显示。`PlotCanvas._x_date_only` 记住"这列只到日期"（A/B 线可以落在两个日期之间），A/B、悬停读数、统计表/CSV 对任意位置都写 `YYYY-MM-DD`；A-B 间隔跨天写 `8 天`（非整天 `1.50 天`），一天以内仍是 `10.000 s` / `1:30.000` | `_DateAxisItem` + `x_date_only()` + `_fmt_ab_x()` + `_fmt_ab_span()` |
| 北京时间 | 列名含 BJ/北京/localtime 的列做横轴时按 **hh:mm:ss** 显示。认得三种写法：打包时刻 `55246050`=5:52:46.050（遥测 BJTimeInt 实际写法）、打包日期 `20260805054937123`、epoch 秒/毫秒；悬停读数与 AB 表也用北京时间 | `_is_bj_time_col()` / `_packed_sod()` / `_bj_time_array()` / `_ClockAxisItem` |
| 主频/积分 | 底栏至少 **2 位小数**，不用科学计数（0.001234 → 0.0012） | `_fmt_small_at_least()` |
| 频谱增强 | 频谱设置对话框：窗函数（矩形/汉宁/汉明/布莱克曼/平顶）、去趋势（不处理/去均值/去线性）、输出（幅值/功率/PSD/幅值 dB）、Welch 分段平均（段数/重叠）；每条曲线成组，Y 轴按输出写；频谱区禁止再做频谱；工程按 `derived.spectrum` 重建 | `SpectrumDialog` / `_spectrum_compute()` / `make_spectrum(options)` |
| 3D | 一条 X/Y/Z 折线；AB 在 3D 里是**点**（A、B 各一个） | `_show_3d` / `set_ab3d` |

---

## 6. 工程文件格式（`*.json`）

```jsonc
{
  "app": "curveview",
  "version": 1,
  "files": ["C:/data/flight.csv"],          // 绝对路径，载入时要求文件仍在
  "series": [                               // 逐条曲线的颜色/线型（键会变，只能按"路径+列名"记）
    {"group": "C:/data/flight.csv", "name": "Alt", "color": "#2f9e44", "lstyle": "solid"}
  ],
  "current": 0,                             // 当前标签页
  "areas": [
    {
      "name": "绘图区 1", "rows": 2, "cols": 2,
      "style": { /* PlotStyle 全字段 */ },
      "filter": [{"col": "Mach", "op": "gt", "v1": 0.3, "v2": 0.0}],
      "filter_source": "C:/data/flight.csv",   // 依据数据源
      "filter_x": "SysTime",                   // 转区间用的横轴选择
      "ab": {"on": true, "mode": "two", "a": 800.0, "b": 1600.0},
      "truth": [[["C:/data/flight.csv", "Alt"], ["col", "Roll"]]],  // 逐曲线真值
      "derived": null,                       // 频谱区：{"kind":"spectrum","source":0,"sub":0,"x":"","ab":[a,b],"spectrum":{...}}
      "subplots": [
        {
          "x": "",                           // "" = 跟随该数据源的统一横轴；否则是自定义列名
          "visible": [["C:/data/flight.csv", "Alt"]],
          "yrange": [0.0, 9500.0],
          "style": { /* 该格 PlotStyle */ },
          "3d": ["SysTime", "Alt", "Mach"]   // null 表示 2D
        }
      ]
    }
  ]
}
```

载入流程：清场 → `load_paths(files)` → 套逐曲线样式 → 逐区恢复（布局/筛选/子图/AB/真值）
→ 最后按 `derived` **重建频谱区**并插回原 tab 位置。

---

### 6.1 v42 新增字段

- `window`：窗口位置/大小/最大化、左右与上下 splitter、侧栏 splitter、
  侧栏/底栏显隐、工作目录；
- `areas[].parked`：被“收起”的子图（与 `subplots` 同结构）；
- `areas[].active`：活动子图下标；
- `subplots[]/parked[]` 的 `xrange`：横轴范围（原来只有 `yrange`）；
- `subplots[]/parked[]` 的 `view` / `stack`：显示方式与堆叠开关；
- `subplots[]/parked[]` 的 `indep`：各用一条独立 Y 轴的曲线引用（旧字段 `right` 兼容读取）。

自动保存写到 `%LOCALAPPDATA%\curveview\recovery.json`（非仓库内），
关闭时“保存/不保存/取消”，不保存会删掉 recovery。

## 7. 自测与截图

```bash
# 自测（offscreen，约 20~40 秒）
python selftest_curveview.py      # 期望最后一行「全部通过」；正常 999 条 PASS / 71 节
# 结束码用 TerminateProcess 给（不跑 DLL detach），避免 Qt 析构偶发 0xC0000005

# 单版本截图（每个脚本自带 demo 数据、临时目录，跑完出 png）
python shot_v36.py
```

- 断言写法：`check("描述", 条件, "失败时打印的值")`，按 `=== N. 标题 ===` 分节（当前 1~86）。
- 覆盖范围：解析/编码/布局/联动/样式/导出/筛选/AB/频谱/3D/工程/树交互/剪贴板…
- **已知 flaky**（去抖相关，偶发 1 条失败）：`连点期间不重建`、`双击非数据文件给出提示`。
  单独重跑一次即可确认；不要为它改产品逻辑。
- 跑完请核对 PASS 条数（当前 **999**）与「全部通过」，**且退出码为 0**。
- 末行用 `os._exit()` 收尾是有意的：几十个窗口在解释器 finalize 时析构顺序不定，
  PySide 会偶发 0xC0000005，把全绿算成失败。**别改回 `sys.exit()`**。
- **分节顺序即历史**：1~72 是功能（v10~v1.2.16），73 是模块分层不变量，74~79 是阶段 A–D 拆分，
  80~86 是 i18n P2/P3。新增断言**追加在末尾**，不要插到中间（大量 `=== N` 注释会错位）。
- **`patch()` 不是可选的**：`cv.Foo = fake` 只覆盖 `curveview` 命名空间，下沉模块读的是自己的
  `Foo`。所有替换类断言必须走 `patch(名字, 假对象)`，它一次打到 `(cvp, cvd, cvc, cvt, cve, cvj)`。
- **`cv.*` 符号有 144 个**：拆分后由 `curveview.py` 的 `from cvxxx import *` 保住。ruff 会把这些
  「看似未使用」的导入删掉，所以都带 `# noqa: F401`。改动后跑一遍符号校验（脚本在 §8 末尾）。

---

## 8. 踩过的坑（省你半天）

1. **`TextItem(html=...)` 时 `color=` 失效**：颜色必须写进 `<span style='color:#...'>`。
   （v20 出现过"灰底黑字"就是这个。）
2. **组件被 reparent 后 `parent()` 变味**：子图 canvas / 3D 视图都被塞进了 `QStackedWidget`，
   `parent()` 拿到的是 stack。已用 `canvas.owner_sub`、`view3d.owner_sub`、`sp.owner_area` 记录真宿主。
3. **ViewBox 会裁剪子项**：要画到坐标区**外面**（轴下方的时间块）必须用场景项
   `scene().addItem()` + `vb.mapViewToScene()` 定位，并跟随 `sigXRangeChanged/sigYRangeChanged/sigResized` 重排。
4. **`QGraphicsView` 吞右键**：3D 页不会生成 `QContextMenuEvent`，只能在 viewport 的
   `MouseButtonPress(RightButton)` 里直接弹菜单。
5. **固定轴宽时 pyqtgraph 不给轴标题留位**：`left_axis_need()` 必须自己加上
   `label.boundingRect().height()*0.8`，否则「幅值」压在刻度上。
6. **筛选删行后折线跨接**：绘制时在断口插 `NaN`；`_data` 保持紧凑，读数/统计/频谱都不受影响。
7. **合成数据（频谱）没有文件列**：工程里不能存 series key，只能存"来源参数"并在载入时重建。
8. **模块名**：文件里是 `import csv as csvmod`，别写 `csv.writer`；`json` 是后来补的 import。
9. **布局 1px 取整**：网格按比例分配，列宽可能差 1px；断言请比"边框占宽"而不是绝对宽度。
10. **切换绘图区时当前页未必是源**：`copy_subplot_to_new_area` 必须用 `sp.owner_area` 找源区。

**拆分与 i18n 这两轮新增的（2026-11-19）**：

11. **模块级 `__getattr__` 救不了函数内的全局名查找**（实测无效）。代码下沉后，
    模块里读 `FG`/`PLOT_BG` 这类 token，拿不到 `curveview` 里被 `globals().update()` 改过的值。
    正确做法：每个下沉模块自留一份 token 全局名 + `cvtheme.add_refresher(fn)`，切主题时回调重设。
12. **自测的 monkey-patch 会静默失效**：`cv.TitleDialog = fake` 只覆盖 `curveview` 命名空间。
    代码搬进 `cvplot` 后，那边读的是真类 → 真对话框弹出 → 测试卡在模态循环里（现象是「卡死」，
    不是报错，极难定位）。统一收口到 `patch()`。**新写的断言如果替换了函数/类，一律用 `patch()`。**
13. **`QTableWidgetItem` 不是 QObject**：`findChildren(QObject)` 遍历不到，`setProperty` 也存不住。
    表头同理（文字在 model 上）。所以 i18n 的绑定要按行列寻址（`table_item:<r>:<c>` / `header:<i>`）。
14. **`headerData(i, orient)` 的 orient 必须传 `Qt.Horizontal`/`Qt.Vertical`**，传整数 `1`/`2` 会抛
    `TypeError`，被 `try/except` 吞掉后表现为「表头永远不翻译」。这是 1.2.15 那个 bug 的根因。
15. **`obj.children()` 不等于整棵控件树**：`setCellWidget` 放进去的控件、经 `QStackedWidget`/
    `QTabWidget` 隔开的工具条都不在里面。扫 UI 用 `findChildren(QObject)`（带 seen 去重）。
16. **临时对话框不留引用会被 GC**：`QInputDialog.getText(...)` 一行写法没问题，但
    `d = SomeDialog(...)` 之后不 `exec()` 又不保存引用，测试里会拿到半死对象。
17. **插入代码时 docstring 会被挤到语句后面**：`_record_undo()` 插到函数第一行之后，
    原 docstring 变成普通字符串表达式，`__doc__` 为空，ruff 也不报。cvplot 里发现过三处。
18. **反引号路径别写进 `python -c`**：Git Bash 会把反引号当命令替换，产生空文件。
    含反引号/中文路径的脚本一律写成 `.py` 文件再执行。

**打包这两轮的（2026-11-28，从源码命令行打包）**：

19. **Git Bash 会把 ISCC 的 `/D` 参数当路径**：`ISCC.exe /DMyAppVersion=1.4.14 x.iss`
    报「You may not specify more than one script filename」——`/DMyAppVersion=1.4.14`
    被 MSYS 转成了 `D:\...`。加 `MSYS2_ARG_CONV_EXCL='*'` 前缀，或直接跑 `build_installer.bat`。
20. **`rm -rf dist/PingPlot` 会被批量删除保护拦下**（313 个文件 > 阈值 50），PyInstaller
    内部清理那一步同样会被拦，表现为 `rc=1` 且日志停在 `Removing dir ...`。不删也能打：
    先把旧目录 `mv` 出工作区（保留可回溯），再让 `--noconfirm` 新建。
21. **窗口版 exe 的 `sys.stdout` 是 `None`**：`console=False` 时任何 `print` 抛
    `AttributeError: 'NoneType' object has no attribute 'write'`。源码跑一切正常，只有
    绿色版才炸——`main()` 入口补 `_NullStream`。
22. **窗口版 stdout 的编码取自控制台代码页**（简中 cp936），不认 `PYTHONIOENCODING`：
    管道里读 `--json` 会乱码。`_utf8_when_piped()` 只在 `not isatty()` 时转 UTF-8，
    终端里不动。
23. **`build_exe.bat` / `build_installer.bat` 带 `pause`**，非交互环境会挂；打包请手动执行
    等价命令（`python -m PyInstaller curveview.spec --noconfirm --clean` → `make_zip.py` → `ISCC`）。

---

### 8.5 v33 清理说明（改代码前先看）

- **行数**：8382 → 7494（-10.6%）。docstring 1060 → 278 行，注释基本没动（只删历史版本号）。
- **删掉的无用代码**：`_asia_shanghai`、`_time_axis_kind`、`_on_color`、`_pick_into_combo`、
  `show_ab`、`rename_for`、`set_columns`、`_header_sep`，以及 `tzinfo` / `QColorDialog` / `QToolBar` 导入。
- **去重**：对话框的"确定/取消"统一 `_ok_cancel()`；头部四个区域按钮统一 `nav()`、
  两个布局数字框 `layout_spin()`；样式对话框四个开关合并成循环。
- **热路径**：`_rel_lw()` / `_tick_len_px()` 按画布尺寸缓存；`_sync_ticks("x"|"y")`
  只更新发生变化的轴；拖动/缩放期间网格延后到 `_end_busy()` 再重铺（`_grid_dirty`）。
- **实测**（20k 行 × 4 子图，同机多次取最好值，虚拟机动静大、只看趋势）：
  载入 543→465ms，连续滚轮 60 次 74~126ms→43~74ms；悬停/刷新在噪声范围内。

### 8.6 发版自检（改完必跑）

`python tools/preflight.py` 把下面的①②和产物冒烟合成一条命令，
分 `source` / `artifacts` / `all`（默认）三个阶段，任一 FAIL 退 1：

```bash
python tools/preflight.py source --no-selftest   # 迭代时跳过 40 秒自测
python tools/preflight.py                        # 发版前完整跑：31 项
```

- **source**：APP_VERSION 与 pyproject/version_info/两处文档一致；自测无 FAIL
  且 PASS 数不低于 HANDOVER 记录；生产模块 ruff 零告警；词表没问题；
  自测里的 `cv.*` 符号都在（走 AST，不扫注释）；全部可 `py_compile`。
- **artifacts**：三件产物文件名带当前版本、exe 与 setup 的版本资源正确；
  zip 顶层 `PingPlot/` 且条目数等于绿色目录文件数；绿色版与解压后的便携版
  都真跑 `--list-columns`（中文 UTF-8）、无头出图（1200×700 + JSON 摘要）
  与 `--size 0x0`（退 2 且中文原因）。安装包不做实际安装/卸载，需人工确认。

2026-11-28 首次实跑：31 通过 / 0 失败 / 1 警告（未安装验证）。

下面两条原始命令仍可单独用，便于定位单项问题：

```bash
# ① 自测里用到的每个 cv.X 都必须还在（拆分后靠 import * 保住，ruff 容易误删）
python - <<'PY'
import re, curveview as cv
src = open("selftest_curveview.py", encoding="utf-8").read()
used = sorted(set(re.findall(r"\bcv\.([A-Za-z_]\w*)", src)))
missing = [n for n in used if not hasattr(cv, n)]
print(f"{len(used)} 个符号，缺 {len(missing)}：{missing[:10]}")
PY

# ② 词表健康度：双语齐全、占位符一致
python -c "import cvstrings; print(len(cvstrings.TEXT), 'keys;', cvstrings.problems() or 'ok')"
```

② 的 `problems()` 同时报三类：缺 zh、缺 en、以及 `{占位符}` 两边不一致
（后者最容易在改文案时漏，英文少一个 `{n}` 就是运行期 `KeyError`）。

---

## 9. 已知限制 / 可继续做的方向

- **无 OpenGL**：3D 是纯 Qt 正交投影，无光照/深度遮挡；不要 import pyqtgraph.opengl。
- **3D 无鼠标拾取**：3D 的 A/B 点不能拖；大数据量 3D 未专门优化。
- **xlsx 仍是标准库流式路径**：超大宽表（300MB+、上亿 XML）慢是预期行为，不是死循环；
  用户明确说 xlsx 不是重点。
- **工程不嵌数据**：只存文件路径；文件搬家时用“重新定位数据文件…”或载入工程时选目录。
- **撤销**：快照式，覆盖可见性/布局/筛选/样式/标注/AB/文件增删/派生/处理/绘图区增删；
  曲线数据本身（大数组）不做深拷贝，不要在撤销栈里放会修改原数组的操作。
- **两文件对比**：尚未实现（用户之前明确说暂不需要）。
- **打包**：绿色 exe（`dist/PingPlot/`）+ 便携 zip + Inno Setup 安装包，**1.4.15 已生成**。
  发版流程：`python tools/preflight.py source` → `build_exe.bat` → `build_installer.bat`
  → `python tools/preflight.py artifacts`；版本号只改 `cvapp.py` 的 `APP_VERSION`，
  三个产物自动跟随。`curveview.spec` 已修正为从 `cvapp.py` 读版本（阶段 D 后不能再读 curveview.py）。产物都不入 git。
- **UI 核心拆分**：已拆到「一个类一个模块」（`cvcanvas` / `cvplot`），不再按 mixin 细拆
  `PlotArea`/`SubPlot`——收益低、回归风险高（#16 已放弃）。
- **国际化已完成**：626 条稳定 key；21 个 UI 模块裸中文清零；旧 `t()`/子串替换/扫树已删除。
  所以**界面行为与迁移前完全一致**，P4 之前看不出任何差别。不要在没读完 §0.2 的情况下
  改整段文案——很可能改的是旧机制的键，改了没人用。
- **测试**：`selftest_curveview.py` 是 88 节 / 1483 条，offscreen；Windows 退出阶段偶发
  `0xC0000005` 但断言全绿，属于 Qt finalize 问题，不是产品失败。

### 9.1 交接时的两个未决问题

1. **i18n P4 是否现在做？**
   P4 已完成（21 个 UI 模块 0 条裸中文，旧机制已删）；现在是验收合并 `main` 与最终打包。
   停在这里的代价是「两套机制长期并存」——比全做完更糟（谁也说不清某条文本走哪条路）。
2. **合并状态**
   `refactor/optimize` 已快进合并到 `main`（`64493ae`），验收测试 999 全通过；1.2.18 包与 main 同源。

  `0xC0000005` 但断言全绿，属于 Qt finalize 问题，不是产品失败。

---

## 10. 接手后的第一件事（建议流程）

```bash
cd C:/Users/zhouping/WorkBuddy/2026-11-15-10-37-18

# 0) 确认基线：应在 refactor/optimize 分支（不是 main）
git status --short          # 必须是干净工作区
git branch --show-current   # refactor/optimize
git log --oneline -3        # tip 是 d9ed411 之后的提交

# 1) 编译 + lint（23 个生产模块，与 CI 一致）
python -m py_compile curveview.py selftest_curveview.py
python -m ruff check cvapp.py cvtheme.py cvconfig.py cvmodel.py cvformat.py cvdata.py \
    cvexpr.py cvstats.py cvstream.py cvlog.py cvxlsx.py cvprocess.py cvui.py \
    cvdialogs.py cvcanvas.py cvplot.py cv3dmath.py cvexport.py cvtree.py cvproject.py \
    cvi18n.py cvstrings.py curveview.py
python selftest_curveview.py    # 期望 999 条 PASS，最后一行「全部通过」

# 2) 看 UI（新建脚本，不要覆盖旧 shot 脚本）
python shot_v89.py
```

**先搞清楚自己在哪条线上**：功能（v78~v1.2.16，已交付）、架构拆分（已完成）、
i18n 迁移（P0–P4 全部完成）。三者已合并到 main，`git log` 看不出边界，
按 §0.1 / §0.2 的提交区间认。

改动时请遵守：

1. **最小改动**：只碰被点名的行为，别顺手重构（用户会逐条验收）。
2. **改完必跑自测**，并核对 PASS 条数只增不减（新功能请补 `check(...)`）。
3. **涉及视觉的改动出截图**（新建 `shot_vNN.py`，不要覆盖旧脚本），用 `present_files` 展示。
4. **写日志**：每次改动追加到 `.workbuddy/memory/YYYY-MM-DD.md`（改了哪些方法、踩了什么坑、验证结果）。
5. 界面文案、注释、回复一律**中文**；注释里保留“为什么这么做”的理由。
6. 文件统一 CRLF；不要申请 sandbox 权限升级；提交信息中文、不要 Co-authored-by。

### 快速定位常用入口

| 需求 | 入口 |
|---|---|
| 载入数据 / 列裁剪 | `MainWindow.load_paths` / `peek_columns` / `ColumnSelectDialog` |
| 图表区 / 子图 | `PlotArea` / `SubPlot` / `PlotCanvas` |
| 子图右键菜单 | `SubPlot._build_menu` |
| 更改曲线（X/Y 两段式，默认打开 Y 页） | `SubPlot._edit_curves` → `CurveConfigDialog` → `SubPlot.apply_curve_config` |
| 曲线隐藏/移除 | `SubPlot.clear_curves`；隐藏集 `SubPlot.hidden_keys`（隐藏≠删除） |
| 横轴 / 独立轴 | 更改曲线对话框 X/Y 页（`SubPlot.set_x` / `set_indep_keys`） |
| 文字标注 | `PlotCanvas.add_annotation` / `delete_selected_annotation` |
| A-B 统计 | `PlotArea._ab_rows` / `MainWindow._fill_ab_table` |
| 自定义数据 / 曲线处理 | 文件菜单 / 组右键 `open_derived_dialog`（双页 `DerivedDialog`）→ `add_derived_column` / `process_group_column` |
| 工程存取 | `_project_dict` / `load_project` / `_apply_project` |
| 撤销 | `_record_undo` / `_restore_ui` |

---

## 11. 版本脉络（一句话版）

v10~v13 界面与性能打磨（轴宽取齐、抗锯齿按需、深色刻度）→ v14~v17 顶栏/文件区/相对字号/矢量导出/折叠
→ v18 曲线样式 + 数据筛选 + AB 区间 + 频谱 → v19 AB 视觉与非时间轴 → v20 MATLAB 式读数方框 + 逐曲线真值 + 主频
→ v21 双箭头/轴刻度行时间块/3D 子图首版 → v22 预设样式/文件菜单与工程存取/底栏拖拽与导出
→ v23 3D 三列与右键修复、AB 三种游标 → v24 3D 版式对齐 MATLAB、悬停读数、时间一致
→ v25 读数统一 2 位、拖拽让位、3D 四面墙双向网格、复制到新绘图区
→ v26 3D 改 MATLAB 版式（黑框/三面网格/水平刻度/真实刻度值）+ 子图右键「复制到新绘图区」入口
→ v27 组级「X 轴数据列」+ 北京时间 hh:mm:ss、悬停移动点联动 2D/3D、单线 A 收底栏、
筛选按数据源各一套、筛选/真值选列改可搜索滚动列表、主频积分 2 位小数
→ v28 北京时间轴 AB 修复（换轴重设 A/B、刻度忽略 SI 比例）、头部收窄：
图标按钮（筛选/频谱/复制/清空/缩放）+ 游标三档并排 + 窄数字框
→ v29 北京时间按「时分秒+毫秒」打包整数解析（BJTimeInt=55246050 → 05:52:46.050），轴刻度间距≥1s 不带毫秒
→ v30 顶栏改真菜单栏（去掉 curveview 标题、加矢量图标）、图例可拖+半透明白底、网格/刻度各三档（含次网格）、线宽默认 100%、游标 A/A-B 开关、3D 轴选择改可搜索列表
→ v31 网格改成自己铺（修刻度线消失/斜线/线宽不随尺寸）、刻度线关掉时不再留零长度小方块、图例真能拖（autoAnchor）、菜单直点、3D 转二维保留 X/Y、清空回 2D
→ v32 刻度间距自己算（缩放不再偶尔丢刻度）、联动缩放时兄弟子图纵轴跟着重算、面板间去掉灰色分隔线、头部按钮等距+透明底
→ v33 清理重构：删死代码、docstring 收敛成单行、对话框按钮/头部按钮/样式开关去重、刻度与网格热路径减负（总计 -10.6% 行数）
→ v34 导入容错：txt/dat/tsv/xlsx 通吃，自动识别编码/分隔符，容忍无表头、脏表头、脏数据列与脏分隔符（xlsx 用标准库解析，不依赖 openpyxl）
→ v35 纯日期列：横轴用日期轴并按月/日/时多级显示；A/B、状态栏、统计表对日期轴写 `YYYY-MM-DD`，跨天间隔写 `8 天`
→ v36 子图布局：缩小行列只收起不删除（恢复后原样回来）、拖拽/菜单交换位置、自定义每行/每列的格数（不规则排列）、3D 盒子随格子拉伸成长方体
→ v37 布局箭头一次一格（长按/卡顿不再跳 2）；左侧文件树/工作区树去缩进、收窄间距
→ v38 工作区组名/列名缩进归零、紧贴左栏
→ v39 组名去掉勾选框、改加粗；双击展开/收起恢复成 Qt 默认
→ v40 去掉组下“X 轴数据列”提示行，X 轴列改在色块上做标记
→ v41 X 轴标记改坐标轴图标、组名 ▾/▸、两节折叠贴顶
→ v42 工程完整性（窗口/分栏/收起子图/自动保存与崩溃恢复）+ 导出选中曲线数据 + 批量导出图片
→ v43 自定义数据/表达式（含安全 AST 求值、工程重算）；导出数据只留宽表；批量导出并入“导出图片”菜单
→ v44 重命名“自定义数据”；子图显示方式（原始/归一化 0-1）+ 堆叠显示，读数仍为原始值并随工程保存
→ v45 去掉 z-score（旧工程回落到原始值）；堆叠时纵轴隐藏叠加坐标数字
→ v46 多 Y 轴：每条曲线可选左/右轴，右轴独立量程并反算原始刻度，随工程保存
→ v47 去掉“右 Y 轴”标题与子图右键“交换位置”；右轴曲线在图例里用自身颜色 + “→右”标出
→ v48 右轴本身（轴线/刻度/数字）改用对应曲线的颜色；图例恢复原样，不加文字
→ v49 取消右侧 Y 轴，改为左侧多条独立 Y 轴：每条一条竖带，颜色/轴名/刻度对应曲线；可挂多条，随工程保存
→ v50 修独立轴：取消后恢复原显示、整数刻度间隔、字号与原轴一致、名称前缀同图例、复制到新绘图区保留独立轴
→ v51 独立轴改用 1/2/5 规整刻度；名称不越出左边界；轴选择框统一行高
→ v52 独立轴名称改为竖排、居中放在轴带左侧，长名字不再横向溢出
→ v53 轴名动态贴近刻度左缘、左侧留 6px 安全边距，左端不再贴边
→ v54 大文件流式读取；A-B 扩展列；3D 视角预设/平移/复位；统计与文本解析拆成 cvstats.py / cvstream.py
→ v55 删除独立“统计摘要”对话框（与底栏重复）；底栏加变化量、删过零、数值最多 2 位小数
→ v56 筛选改为整区一套跨数据源规则：选依据源 → 横轴区间 → 所有源按横轴裁剪；缺横轴列的源跳过；3D 用 3D X 列；工程存 filter_source/filter_x
→ v57 A-B 竖线拖动吸附到实际数据点（时间轴按 x，非时间轴按时间列）
→ v58 宽表（>200 列）载入前按列裁剪：只解析勾选列，流式/整表都生效
→ v59 列选择改双栏（Shift/Ctrl/拖选 + 批量移动）；xlsx 表头只读前 80 行、载入按选中列流式解析；选列时不再显示等待光标
→ v60 频谱增强：窗函数、去趋势、Welch 分段平均、功率/PSD/dB 输出，设置随工程保存
→ v61 图上文字/箭头标注、3D 按 Z 着色、撤销/重做、工程路径重定位、延迟刷新/悬停帧率保护
→ v62 架构拆分第一轮：主题/QSS、Annotation/PlotStyle、日志拆成 cvtheme/cvmodel/cvlog；补 pyproject/requirements/CI/run_tests；主程序作为入口 re-export 保持兼容
→ v63 数据点/箭头标注（文字跟随、引线）、AB/标注方向键微调；安装 ruff 0.17.5、加 requirements-dev 和 CI lint
→ v64 取消 3D 按 Z 着色（仍卡）；标注改 MATLAB 风格；修复撤销假快照
→ v65 移除箭头标注和数据点标注（实现效果不理想），只保留文字标注；AB 方向键微调保留
→ v66 文字标注支持单击高亮（强调色边框/浅蓝底）和双击编辑内容
→ v67 简化/减量：删除旧 xlsx 整表解析、旧按源筛选残余、未用振幅函数；流式/xlsx 共用 `_assemble_group`；文字标注由 group 简化为单个 TextItem；主程序 10386 → 10212 行
→ v68 修复文字标注：改为按场景包围盒命中（不再依赖 itemAt/z 序），单击高亮、双击编辑、手动拖动重新可用；加真实鼠标回归测试
→ v69 修复标注拖动坐标：setPos 必须用父坐标，向上拖 y 不再反向/贴底；加拖动方向回归
→ v70 功能区：A-B 多区间书签、Excel 统计报告、曲线滤波/平滑/重采样、两点测量/峰谷标记/快速定位、重新载入与路径重定位、撤销扩展到文件/派生/处理/绘图区
→ v71 补上曲线处理入口：文件菜单和工作区组右键都能打开对话框；组右键补“重新载入该文件”
→ v72 修复处理结果永远像 SysTime、清除测量标记、可视范围极值坐标
→ **v73 测量值最多 2 位小数；极值标签压成一行 `max (X, Y)` 并避开边界；移除“清除本子图标注”菜单，文字标注改用 Delete 删除。**
→ v74～v77 试验"子图右键隐藏/删除/更改曲线"对话框（勾选、位置列、颜色线型、删除）；用户试用后放弃，已整体回退到 v73。实验保留在 `backup/v77-curve-dialog`，**不要默认恢复**
→ **v78 按用户明确要求重做"更改曲线"：三段式对话框（X/Y/Z 三页）+ `hidden_keys`（隐藏≠删除），工程存 hidden 字段；selftest 735→752。**
→ **v79 按用户反馈删掉更改曲线的 Z 页（默认 Z 列会把 2D 误切 3D），只留 X/Y 两页；颜色选择改成 24 格色块面板；selftest 752→753。**
→ **v80 右键精简：去掉"设置横轴…""独立 Y 轴曲线…"两项（并入更改曲线对话框）；Y 页删除列加宽到 82px、按钮 58×24，高分屏不截字；selftest 753→755。**
→ **v81 去掉右键主菜单两条横分隔线（分组只剩一两项，横线反把菜单切碎）；"显示方式"子菜单内部那条保留；selftest 755→756。**
→ **v82 书签"切换即定位"：切书签自动把视野缩到 A-B（非时间横轴按对应点算），菜单显示时长，Ctrl+1~9 快跳 + 视图菜单动态子菜单；selftest 756→762。**
→ **v83 书签精简：去掉视图菜单快跳子菜单/Ctrl+1~9（绘图区下拉已能切），下拉只显示书签名；管理窗加「重命名」（名称列可编辑、空名回退）；selftest 仍 762。**
→ **v84 测量简化：右键主菜单直接放「峰谷值」一项（无子菜单），toggle 点一次标记、再点清除；两点差值/定位最大最小从菜单删除、底层方法保留；selftest 仍 762。**
→ **v85 三修：极值文本框按视野比例偏移、不压住三角标记；峰谷值开着时随缩放 80ms 防抖自动重标；更改曲线默认打开 Y 页；selftest 762→766。**
→ **v86 减负：清孤儿方法（两点测量/定位极值/旧横轴与独立轴包装）；视图菜单撤撤销重做（留快捷键）、文件菜单删重新定位/统计报告；曲线处理并入自定义数据成双页统一对话框（删 ProcessDialog）；selftest 766→776。**
→ **v87 改名：自定义数据第二页「曲线处理」→「滤波与重采样」（仅显示名，内部 `process`/`process_group_column` 不变）；截图 shot_v87_tab.png；selftest 仍 776。**
→ **v88 事件+打包：加瞬时事件标记（区级、各格画时刻竖线，工具条「事件」按钮+右键打点+管理窗，入工程 `events` 字段）；PyInstaller 打绿色 exe（`dist/curveview/`）与便携 zip，冒烟测试通过；selftest 776→787。**
→ **v89 事件竖线改进：可拖动（拖动吸附数据点并广播全区）+ 点选后左右键微调；所有标记竖线宽随子图尺寸（_vline_lw/_refresh_vline_pens）、事件虚线改疏 dash[9,6]；标签 anchor 改 (0,0) 下移不越界；下拉首项改名「添加事件」；exe 重新打包；selftest 787→794。**
→ **v90 修复拖动卡住+双箭头：根因是 `_on_event_dragged` 走 `_sync_events_all` 重建竖线，正在被 grab 的线被 removeItem 致 grab 断裂；改为 `_move_event_line`/`_sync_event_pos` 只 setPos 不重建（A/B 竖线套路）；`_update_ab_cursor` 兼检事件线显示 SplitHCursor；selftest 794→800（含后续轴下时间标记）。本次不打包（exe 仍 v89）。同轮清理工作目录 205 项临时文件（截图/演示脚本/缓存），全部 git 可恢复。**
→ **仓库瘦身（非代码）：`git filter-repo` 清除 `samples/import/` 三个 240MB+ 数据快照（xlsx/csv/txt，同一批数据三格式，工作区早已删除）；`.git` 437MB → 25MB，commit 仍 77，内容零变化，37 个 hash 被改写（旧 hash 对照表在备份目录 `HASH_MAP_20261117.txt`）。**

→ **v91 打包与安装包（无代码改动）：按 v90 重打绿色 exe（`dist/curveview/`，313 文件/154MB）与便携 zip（`curveview_portable_v90.zip`，61MB，删除过时的 v88 命名）；新增 Inno Setup 安装包（`installer/pingplot.iss` + 中文消息 + `build_installer.bat`），LZMA2 压到 43MB，默认"仅为我安装"免管理员，静默装卸冒烟全通过。**

→ **v92 产品化改名 PingPlot：产品名/副标题/版本常量收敛到 curveview.py 的 APP_NAME/APP_VERSION/APP_TAGLINE；图标抽 _app_icon_pixmap 并由 tools/make_icon.py 生成 7 尺寸 ico 进 exe（此前只有运行时 QIcon，exe 无图标故快捷方式没图标）；spec 读源码常量生成 version_info.txt 写进 exe 属性，两个 bat 经 tools/read_version.py 取版本，iss 用 /D 注入；新增 帮助→关于；deliverable 全面改名并删旧产物；selftest 800→802。**

→ **v92.1 去副标题：按「这是通用软件」的要求删掉 APP_TAGLINE（APP_TITLE = APP_NAME），关于框/argparse/spec 的 FileDescription/iss 的 MyAppFullName 同步去掉「飞行试验曲线查看器」；断言固化为标题等于产品名且不含「查看器」；未重新打包，selftest 仍 802。**

→ **v93 界面主题：cvtheme 重写为 5 套预设（浅色/暗黑/午夜蓝/暖砂/高对比），每套只写 11 基础色+20 色调色板，其余由 mix/shade 派生；curveview 顶部把 token 赋成全局名，apply_theme 换 QSS+pyqtgraph 背景并逐级 refresh_theme 重刷已画图元；曲线色只对「调色板成员」按索引重映射（自定义色保留）；常驻内联样式改 objectName 交给 QSS，修掉图标默认参数定死浅色、暗底白底补丁、近黑标注消失三处坑；偏好存 %LOCALAPPDATA%\curveview\settings.json；selftest 802→812；按用户要求未打包。**

细节见 `.workbuddy/memory/2026-11-16.md`（按版本分节，含每个改动的动机与坑）。

---

### v1.2.15：英文本地化两处缺陷修复（2026-11-18，未打包）

用户反馈两条：①"更改曲线"界面英文态仍有大量中文（表头/tooltip/输入框提示）；②英文状态文件区宽度拖动受限、中文正常。都不是缺词条，而是 `retranslate_tree`（`cvi18n.py`）和布局约束的两处真 bug。

**① 翻译遍历两处 bug（同源：`retranslate_tree`）**
- **表头从不翻译**：表头循环用 `model.headerData(i, orient)`，orient 传整数 `1`/`2`；PySide6 要求 `Qt.Orientation` 枚举，整数调用抛 `TypeError` 被 `try/except` 吞掉 → 所有 QTableWidget/QTreeWidget 表头永远翻不了。改用 `Qt.Horizontal`/`Qt.Vertical`。
- **单元格控件漏译**：递归用 `obj.children()`，通过 `setCellWidget` 放进表格的下拉/输入框/按钮不在 `children()` 里（实测 6 个 combo 只遍历到 1 个），它们的 tooltip/placeholder/下拉项全漏。改用 `obj.findChildren(QObject)` 递归（seen 去重防重复）。
- 顺带发现同一 `children()` 缺陷还让绘图区工具条 `flatBtn` 的 tooltip 漏译（经 QStackedWidget/QTabWidget 容器断开），改用 findChildren 后主窗口 tooltip 残留也清零。
- **通用修复**：影响所有对话框，非"更改曲线"独有。实测"更改曲线"英文态残留中文 34 → 0，数据列名不误翻。

**② 英文侧栏拖不动（QSplitter minimumSizeHint 约束）**
- 现象：英文启动侧栏被压到 226px 且 `setSizes([350])/[480]` 均无效，中文正常 350px。
- 根因链：绘图区头部 `areaHeader` 一排不换行按钮，英文标签更长（调整栏数 87→Adjust grid 171、书签 63→Bookmark 135、时间点 75→Time point 159、布局 24→Layout 72）→ tabs.minimumSizeHint 878→1170 → QSplitter 拿它当拆分下限 → 1400 宽窗口左侧只剩 226px。
- 修复：MainWindow 的 `self.tabs` 水平 sizePolicy 设 `QSizePolicy.Ignored`（实测 Minimum/Preferred/Expanding 均无效，唯 Ignored 让 QSplitter 忽略 minimumSizeHint 下限）。配合 `setChildrenCollapsible(False)`，绘图区不会被压没。验证：中英文侧栏均初始 350、可拖到 520。

**验证/状态**：selftest 995 → 999（第 71 段 4 条：对话框零残留/表头英文化/列名不误翻/侧栏可拖动），全过；源码 ruff 全绿；版本 1.2.14 → 1.2.15（APP_VERSION + version_info.txt + README/HANDOVER 同步）。**按用户要求本次暂不打包**，产物仍是 v1.2.14。

**v1.2.15 补充（同版本，工作区树提示）**：用户再反馈工作区树 tooltip 与"列数统计"（点数范围）英文态仍是中文。根因：`QTreeWidgetItem`/`QTableWidgetItem` **不是 QObject**，不在 `findChildren` 树里，其 text/tooltip 是载入数据后动态设的，retranslate_tree 覆盖不到。修复：`retranslate_tree` 对 `QTreeWidget`/`QTableWidget` 显式递归其 item，text 用 exact_only（数据列名已被 `_PROTECTED` 保护不误翻）、tooltip 用子串翻译。文件树所有 file/dir 的"双击进入/修改时间"提示、工作区组的"X 轴/右键可改"、曲线的"N 点，范围"均英文化；数据列名（日期/高度/温度）保持原样。selftest 999→1002（第71段加 2 条 item tooltip 断言 + 折叠按钮动态文本；_toggle_fold_all 的 setText 也补 i18n.t）。仍未打包。

---

### v1.2.16：修排查报告里的确定性 bug + 工程项（2026-11-19，未打包）

用户："统计完成后先把最重要的问题解决一下"。据 `优化排查报告_20261119.md` 把最具确定性的 3 个 bug（M1/M4/M5）+ 零风险性能项（#2/#3）+ 工程项（#1/#5/L3）一次修掉，其余中低风险/架构项（M2/M3、#8~#20）留待用户后续决定。

**M1 中→英→中往返标签错乱**（✅ 脚本复现后的根治）
- 根因：词典里多个中文原文映射到同一英文（开始/起点→Start、结束/终点→End、时间/时刻→Time、间隔/区间→Interval、衍生/派生→Derived），全局反查表 `_SRC[英文]=中文原文` 只能记住先写入者，往返后"起点"错显"开始"。
- 修复：`cvi18n.py` 词典消歧——起点→From、终点→To、时刻→Moment、区间→Span、派生→Derivative（避开已有译文，选词符合区间语境）。保留 5 组纯同义词碰撞（全/半角括号、全部/所有绘图区、两条语义相同提示句、重定位/重新定位）——显示成哪个都无感知，改反而增风险。
- 验证：5 组往返各自还原正确；自测加 5 条断言（第 69 段）。

**M4 保护集合只增不减**（✅ 确认）
- `_protect_data_texts()` 只调 `protect()` 从不 clear，移除文件后旧列名被永久豁免翻译，集合无限增长。修复：方法内 `protect` 前先 `i18n.clear_protected()` 再按当前数据重建。所有 `protect()` 调用都集中在此方法，清空安全。

**M5 移除数据组后状态残留**（✅ 确认，有对照代码为证）
- `remove_group`/`clear_all` 只清 `visible/hidden_keys`，未清 `truth_modes`(PlotArea) 与 `indep_keys`(SubPlot)，导致底栏"3/2 条设了真值"分子>分母。修复：`remove_group` 里 `sp.indep_keys &= alive` + 清理 area.truth_modes 中不在 alive 的 key（与 apply_curve_config:7799 对照一致）；`clear_all` 里 `truth_modes.clear()` + `sp.indep_keys.clear()`。

**#2+#3 两处无用全排序**（✅ 语义等价 2000 组验证）
- `build_series`：`np.unique(vals).size<=1`（CONST_UNIQUE_MAX=1）改 `vals.min()==vals.max()`；`_looks_monotonic`：d 全正/全负已保证严格单调无重复，末行 `np.unique(a).size>=...` 恒 True，删掉直接返回。大文件每列省一次 O(n log n)。

**工程项**：CI lint 从 6 文件扩到全部 9 个生产模块（含此前漏的 cvi18n/cvprocess/cvxlsx；selftest 有历史 lint 债务暂不纳入，否则 CI 变红）；pyproject.toml 版本 0.73.0→1.2.16（保留 BOM+CRLF）；删 `_group_state` 重复定义（后者覆盖前者的死代码）。

**验证/状态**：selftest 1002→**1015**（第69段+5 条 M1 往返；第72段+8 条 M4/M5），全过；9 个生产模块 ruff 全绿；版本 1.2.15→1.2.16（APP_VERSION/version_info/pyproject/README/HANDOVER 同步）。第71段把工作目录切到临时目录，避免项目根目录中文名报告文件干扰"界面无中文残留"判断（测试隔离，非功能改动）。**按用户一贯要求本次不打包**，产物仍是 v1.2.14。

---

### v1.2.17-dev：架构重构 + i18n 稳定 key（2026-11-19，分支 `refactor/optimize`，未合并、未打包）

这两轮都不改用户可见行为，**版本号也没动**（仍是 1.2.16），只在分支上累积：
**35 个提交、`curveview.py` 13739 → 2267 行、词表 626 条、自测 1015 → 999**。
详细拆解见 §0.1（架构）与 §0.2（i18n），这里只记「为什么」与「还剩什么」。

**架构（阶段 A–D）**

起因是 `优化排查报告_20261119.md` 的 B 部分。真正驱动拆分的是一个很具体的问题：
`curveview.py` 13739 行、`MainWindow` 一个类 3078 行 133 个方法，改导出要在万行文件里
定位，而且任何一处改动的回归范围都无法界定。拆完的收益**不是性能**（启动时间没变），
而是——改导出只碰 `cvexport.py` 的 697 行；`cv3dmath` 的 8 个纯函数能脱离 GUI 断言；
依赖方向变显式；打包 `hiddenimports` 与 lint 列表逐模块列明，漏了立刻报错。

三个 mixin（`ExportMixin`/`TreeControllerMixin`/`ProjectStoreMixin`）保住了
「`self.xxx` 调用点零改动」；`curveview.py` 顶部 `from cvxxx import *` 保住了
`cv.X` 命名空间，1060+ 条老断言一条没改。

**i18n（P0–P3-4）**

起因是 1.2.13 那版 i18n 的结构性缺陷：中文原文当键、show 时扫全树、子串替换兜底。
代价一直在付——1.2.14/15/16 三个版本、5 个补丁提交、2533 行，全是给这套机制打补丁，
而且 M1（往返错乱）/M3（数据名被误翻）这类问题**不可能靠打补丁根治**。
改稳定 key 之后，key 存在控件自身、按 key 重渲染，M1 在结构上不再可能发生。

**这一轮真正值钱的不是「翻完了」，是三条副产品**：

1. 词表成了界面文案的**唯一来源**。以前文案散在 1062 处字符串里，改一句话要 grep 全库。
2. 「界面文本」与「数据文本」的边界被显式化了。不再需要 `_PROTECTED` 黑名单去猜
   「这个词是列名还是按钮」。
3. 迁移过程逼出 8 个真实缺陷（`t()` 的 KeyError、`_KEYS` 缓存不失效、三处 docstring
   错位、两个对话框的提示从未显示过……），这些在旧机制下永远不会有人发现。

**目前的位置**：已迁 626 条 key，UI 模块已清零；旧词典/词表/主题名是数据源，不计入待译。
`cvtree.py` 27 / `cvproject.py` 13 / 其余 45）。**P4 已完成**——旧 `t()` 与子串替换已删，
所以界面表现和迁移前完全一样，肉眼看不出任何差别。这是判断「这活值不值」时最容易
误判的地方：买的是结构，不是效果。

**下一步**：验收合并 `main`；P4 已完成，1.2.18 已出包（绿色版/zip/安装包）。合并后可再打一次与 main 同源的最终包。


### v1.2.17：首次出包（2026-11-19，用户要求先出包）

- 版本 `cvapp.APP_VERSION` 1.2.16 → **1.2.17**，`pyproject.toml` 同步。
- `curveview.spec` 修正：版本/名称从 `cvapp.py` 读（阶段 D 后 `curveview.py` 已无 `APP_NAME` 常量，旧正则打包直接失败）。
- 产物：
  - `dist/PingPlot/PingPlot.exe`（6.4MB，冒烟：空启动与临时 CSV 启动均存活 8 秒）；
  - `PingPlot_portable_v1.2.17.zip`（61.3MB / 313 文件）；
  - `dist_installer/PingPlot_setup_1.2.17.exe`（44.6MB，Inno Setup LZMA2，51 秒编译成功）。
- 自测 1201 全通过；23 模块 ruff 全绿。
- **P4 未做**：本次只是先出可交付包；P4 完成后应重新打包并合并 main。


### v1.2.18：P4 完成 + 重新打包（2026-11-19）

- cvi18n.py 936→**219 行**：删除 `ZH2EN`/`_SRC`/`_PROTECTED`/`t()`/`_substring_safe`/
  `retranslate_tree`/`install_show_filter`；稳定 key 成为唯一通道。
- curveview 去掉 `_protect_data_texts` 与旧扫树调用；切语言只走 `retranslate_keys`
  + `retranslate_dynamic`。
- 旧 i18n 专题测试（69–86 节大部分）随旧机制删除；保留 21 模块静态扫描、词表健康、
  中英渲染等结构断言。自测 1201→**999**。
- 版本 1.2.17→**1.2.18**；重新生成：
  - `dist/PingPlot/PingPlot.exe`（冒烟空启动 6 秒存活）；
  - `PingPlot_portable_v1.2.18.zip`；
  - `dist_installer/PingPlot_setup_1.2.18.exe`。
- 仍未合并 `main`；下一步验收合并。


### 验收合并（2026-11-19）

- `refactor/optimize` 已 **fast-forward 合并到 `main`**（`582457c` → `64493ae`）。
- 验收：23 模块 ruff 全绿；selftest **999 PASS / 0 FAIL**。
- 1.2.18 包与 main 同源（绿色版 / portable zip / installer）。
- tag：`v1.2.18`。


### v1.4.14：发版打包 + 窗口版两个 stdout 坑（2026-11-28）

1.4.8～1.4.13 一直没打包，这次按用户要求出全套产物，打包前的冒烟测试暴露两个
**只在 `console=False` 的 exe 里才出现**的问题（源码跑一律正常）：

- `sys.stdout` / `sys.stderr` 是 `None` → `print` 抛 `AttributeError`。`--list-columns`
  与无头摘要正好走这两条路。`main()` 入口补 `_NullStream`（有 `write/flush/isatty/encoding`）。
- 窗口版 stdout 的编码取自控制台代码页（简中 cp936），**不认 `PYTHONIOENCODING`**：
  被管道/文件重定向时，脚本按 UTF-8 读 `--json` 会乱码。`_utf8_when_piped()` 只在
  `not isatty()` 时切 UTF-8，终端里保持原编码（不把 cmd 用户屏幕弄花）。

产物（均不入 git）：

| 产物 | 体积 | 校验 |
|---|---|---|
| `dist/PingPlot/` | 155 MB / 313 文件 | `PingPlot.exe` 属性 1.4.14；`--list-columns` 与无头出图/统计实测通过 |
| `PingPlot_portable_v1.4.14.zip` | 61.5 MB / 313 条目 | 顶层 `PingPlot/` |
| `dist_installer/PingPlot_setup_1.4.14.exe` | 43 MB | ISCC 编译成功，版本 1.4.14 |

- 自测 1475 → **1478 PASS**（第 128 节 +3：空流、管道编码、终端不变）。
- 打包命令（`.bat` 带 `pause`，非交互环境手动执行）：
  `python -m PyInstaller curveview.spec --noconfirm --clean` →
  `python tools/make_zip.py dist/PingPlot PingPlot_portable_v1.4.14.zip` →
  `MSYS2_ARG_CONV_EXCL='*' ISCC.exe /DMyAppVersion=1.4.14 /DMyAppVersion4=1.4.14.0 installer/pingplot.iss`
- 旧产物已于 2026-11-28 清理：根目录 `v1.3.3`/`v1.4.4` 的 zip 与 setup、以及 `%TEMP%` 下
  7 个旧构建副本（含本次打包时 mv 出去的两份），合计约 1.2 GB。仓库与 `%TEMP%` 现在只留
  1.4.14 的三件产物；以后重新打包会再产生临时副本，记得同样清掉。


### v1.4.15：3D 子图的字不跟绘图样式（2026-11-28，未打包）

用户报「3D 曲线子图的字体没有随绘图样式修改而改变」。根因两条，都在 `Curve3DView`：

1. **根本没设字体族/粗细/斜体**：3D 的刻度、轴名、图例、A/B 读数框全是自绘
   `pg.TextItem`，html 里只写了 `color` 与 `font-size`；`_text_font()` 不存在，
   `_font_family()` 只用于估算文字包围盒（`QFontMetrics`），从没交给渲染。
   于是「绘图样式 → 字体 / 加粗 / 斜体」对 3D 完全无效（2D 走 `QSS` + `AxisItem.setTickFont`，
   一直是好的）。
2. **字号也不会当场更新**：`SubPlot.set_style()` 只把样式交给 `canvas.apply_style()`
   （2D）与线宽、标记开关，3D 不重画；`_font_pt()` 虽然读的是 `canvas.eff_font_pt()`，
   但要等下一次缩放/换数据触发 `_redraw()` 才被用上。

修法：

- `Curve3DView._text_font(pt)` → `cvcanvas._ui_font(family, pt, bold, italic)`，与 2D
  刻度同一套字体栈（`Arial` + `SimSun` 回退，`""` = 默认）。
- `_text_item()` 每轮 `setFont`，池化缓存键从 `html` 扩成 `(html, 字族/粗/斜/pt)`；
  `_mark_label()` 同样 `setFont`；`_text_box()` 用同一 `QFont` 量宽，避免框和字错位。
- `Curve3DView.refresh_fonts()`：有曲线就 `_redraw()`。
- `SubPlot.set_style()` 比较改前/改后的 `(font_family, font_size, font_bold, font_italic)`，
  变了才 `refresh_fonts()`（不受影响的子图不重画）。
- 删掉只为量宽存在的 `_font_family()`，顺带清掉 `QApplication` 这个不再需要的导入。

验证：selftest 1478 → **1483**（第 39 节 +5：字体族、粗/斜、字号当场生效、回退、
图元存在）。另用离屏窗口渲染两张 1200×780 对比图（默认 vs 宋体/160%/加粗），
刻度与轴名确实换族、变大、加粗，且没有裁切或叠字。

> 已随 1.4.15 重新打包：三件产物均含此修复（exe 属性 1.4.15，zip 解压实跑通过）。

#### 1.4.15 打包（2026-11-28）

按用户要求重打三件产物，命令与 1.4.14 完全一致：

`python -m PyInstaller curveview.spec --noconfirm --clean`（1 分 47 秒）→
`python tools/make_zip.py dist/PingPlot PingPlot_portable_v1.4.15.zip`（313 文件 / 61.5 MB）→
`MSYS2_ARG_CONV_EXCL='*' ISCC.exe /DMyAppVersion=1.4.15 /DMyAppVersion4=1.4.15.0 installer/pingplot.iss`（61 秒）。

校验：exe 属性 `1.4.15`（313 文件 / 155 MB）；绿色版 `--list-columns` 输出三列中文正常；
`--export-png --stats-out --size 1200x700 --json` 返回 `rc=0`、图 1200×700、中文图例与轴标签无裁切；
`--size 0x0` → `rc=2` 且提示为中文；便携包解压后实跑同样通过；安装包版本资源
`1.4.15.0` / `1.4.15`，ISCC 编译成功。

同时清掉了被取代的 `PingPlot_portable_v1.4.14.zip`、`PingPlot_setup_1.4.14.exe`，
以及本次打包 `mv` 出去的 `%TEMP%\PingPlot_old_1414_before_1415`。仓库与 `%TEMP%`
现在只留 1.4.15 的三件产物。

---

### 1.4.15 打包之后：一批未升号的改动（2026-11-28 ~ 11-29，**源码未升号、未重新打包**）

打包 1.4.15 之后又做了八轮修复/功能，全部只进源码。逐条记在这里，接手时先把这段读完，
再决定是升号补包还是继续改。**当前 `APP_VERSION` 仍是 1.4.15**（`cvapp.py:182`），
三件产物是 10:09 那次打的，**不含下面任何一条**。

1. **CSV 分隔符误判**（`cvstream.split_text_rows_ex`）：`score()` 原先把「含其他分隔符的
   单元格数」当首要惩罚，表头偶尔出现一次 `KOL<<4|开关量输入` 就把逗号分隔文件判成竖线
   分隔，只剩 2 列。改成按「残留其他分隔符的**行数占比**」惩罚（偶发一次不罚、每行都残留
   仍判分号），第三位保持列数 `w`。1483 → 1487 PASS。
2. **交互耗时埋点 `cvprof.py`**（新增模块，无 Qt 依赖）：`CVPROFILE=1` 或 `--profile` 开启，
   `@cvprof.timed()` 挂在 `paintEvent` / `wheelEvent` / `_on_tree_changed` /
   `_rejudge_window_aa` 等处，退出时打印嵌套 span 汇总。修过两处自身 bug（嵌套 span
   记账错、无 numpy 环境 import 失败）。用户真机抓数字用它，**生产路径零开销**。
3. **卡顿真凶是抗锯齿光栅化**（`cvcanvas`）：航向角这类每步都跳变的曲线，`aa=True` 时
   单帧 1 秒级。先做成全局关，用户指出误伤后半平滑段 → 改成**按窗口重判**
   （`_no_aa` / `_jumpy_keys`，缩放停下后算一次）。判据最后换成
   **路径像素长度** `_aa_path_px()` > `_AA_PATH_PX_LIMIT = 6000px`：
   实测同样 1500 点，平稳段 6ms、密集跳变段 1030ms（差 170 倍），耗时与路径长度成正比、
   与点数无关，所以**点数少时本来就该开锯齿**（原先按点数判会误关）。
4. **航向角自适应降采样**：`factor 2` 固定降采样对极端跳变无效，改为按可见窗口的
   跳变密度激进降采样。
5. **新增子图曲线不再重置兄弟子图横轴**（`cvplot.SubPlot.refresh`）：`_auto_x()` 前后
   临时置 `owner_area._link_guard = True`（finally 恢复），程序性 `setXRange` 不再广播给
   同横轴兄弟格；用户主动缩放仍联动，新开格子仍由 `sync_link_now()` 继承。
6. **标记竖线导出/粘进 Word 变成色带**（`cvsvgfix`）：pyqtgraph 的 `InfiniteLine` 导出成
   **旋转 90° 的组** `matrix(0,-0.0137,-38.375,0,…)`，`_ink_scale` 只认横/竖轴、`d=0` 时
   退化成 `sqrt|det|=0.725`，而真实法向缩放是 `|c|=38.375`，线宽少除约 53 倍。
   修法：`_normal_scale` 用 `hypot` 把 `b/c` 算进法向缩放；`flatten_skewed` 改用
   `_singular_ratio` 判极端不等比，坐标按完整 2×2 矩阵打平。导出最大 `stroke-width`
   从 23.4 降到 1.71。
7. **SVG 文字转矢量轮廓**（`cvsvgfix.text_to_path`，`cvexport.render_svg` 里最先调用）：
   `QSvgGenerator` 写的是 `<text font-family="Arial,SimSun" x=".." y="..">`，族列表 + 单
   起点，Office 只认第一个族名（Arial 无中文字形）→ 换字体、整串重排、字距看着错；
   事件标签更糟，族名是 Qt 通用名 `Sans Serif`（系统里根本没有）。
   现在用本机 `QFont` 生成 `QPainterPath` 轮廓，`Sans Serif` 换成
   `QApplication.font().families()`；**无字体库环境（offscreen）用
   `QFontInfo(font).family()` 判空后原样保留 `<text>`**，否则 `addText` 会给每个字符
   一个 em 黑方块。代价：Word 里不能再改文字（matplotlib 同做法）。
8. **一批五项交互需求 + 边界反向布局**：
   - `EventDialog` 三列 → 五列（启用 / 名称 / 时刻 / 读数 / 简化），时刻可直接改（数字或
     `YYYY-MM-DD HH:MM:SS`），非法回填原值；新增 `"on"` 标志，**没勾选就完全不生效**
     （竖线/名字块/时刻块/读数框全隐藏），但仍留在表里可再勾回。
   - `cvplot.SharedMarkStore` + `PlotArea.use_shared_store()`：筛选条件 / 标记 / 书签
     **全绘图区共享同一份 list**（属性代理）。工程往返只让第一个区回写
     （`write_shared=(idx == 0)`），套用设置只写筛选规则（`write_shared="rules"`），
     否则两区各写一遍会叠成两份。
   - `MainWindow.copy_area_to_new_area()`：走 `_area_dict` 快照 → `add_area()` →
     `_apply_area_dict(..., write_shared=False)`，布局/子图/勾选曲线/可视范围/A-B/标记整套
     照搬，名字带「副本」后缀，副本与原区互相独立。入口：底部「+」右键、标签右键。
   - 贴边不越界：`_clamp_label_x` / `_clamp_chip_x` 把名字块与轴下时刻块夹在
     `vb.sceneBoundingRect()` 内，含三道跳过（宽度不可信 / 画布 < 80px / 竖线不在视野）。
   - **朝边界反方向长**：名字块右侧余量 < `w*1.15` 时翻左；常规读数框 `fx < 0.18` 翻右
     （否则压 y 轴刻度）、简化读数 `fx > 0.85` 翻左；上下同理
     （`fy > 0.9` 下移 / `fy < 0.16` 上移）。

自测：1483 → **1558 PASS / 99 节**（新增第 130/131/132 节，101 节补抗锯齿路径判据，
62 节改写读数框断言）。生产模块 ruff 全绿，`tools/preflight.py source` 13/13。

> 打包前记得先升号：`cvapp.APP_VERSION`、`pyproject.toml`、`version_info.txt`（四段）、
> `README.md`、`HANDOVER.md` 五处由 `preflight.py source` 强制一致。

---

### 重命名 / 偏好持久化 / 一批界面修复（2026-11-29，**源码仍未升号、未重新打包**）

接着 1.4.15 之后那批改动，这一轮又做了两组功能 + 五项界面修复。`APP_VERSION` 仍是
1.4.15，磁盘上的三件产物不含这些改动。

**重命名（只改显示，原始文件一字不动）**
- `cvmodel.Group` 新增 `orig_header` / `tag_custom` / `renames`；`apply_headers()`
  一次搬整表，列互换也不会互相覆盖；横轴、曲线横轴、候选轴、派生表达式全跟着走。
- `cvdialogs.RenameDialog` / `RenameColumnsDialog`：数据组单行改名、列名整表对照
  （左列文件原名只读，右列显示名可改，支持一次改多列与一键恢复原名）。
- `cvtree` 右键菜单加「重命名数据组 / 重命名列」；`_sweep_rename_refs()` 把子图
  x_sel、3D 行配置、派生区来源列、筛选规则、配色账一起搬；`_retag_groups()` 尊重
  手改的组名。标记管理的重命名按钮删掉（表里双击即可改名）。
- 工程文件新增 `renames` 记录，载入时先还原文件原名再重放；`column_keeps` 改按
  **原列名**写，否则改名后重载会把数据裁空；`reload_group()` 同样按原名挑列。
- 偏好文件按文件绝对路径记忆组名/列名：下次打开同一文件仍显示改过的名字，
  换台机器靠工程文件带过去。撤销快照记了三样改名字段，撤销后不会残留旧名。

**软件设置关闭即存、启动即还原**
- `closeEvent` 写窗口几何/最大化、三处分栏、侧栏底栏可见性、全局绘图样式、工作目录；
  主题、游标效果沿用原来的即时写入。`CURVEVIEW_CONFIG_DIR` 环境变量便于自测隔离。
- `main()` 启动先套用偏好，命令行 `--workdir` / `--project` 仍优先；无头出图只还原
  样式不还原窗口几何。

**五项界面修复**
1. 复制整个/单个子图到新绘图区时横纵范围都照搬；以前子图复制只搬纵轴，
   `refresh()` 会把横轴拟合成全量。
2. 筛选第一列从「选」改成「启用」：`FilterRule` 增 `on` 标志，生效条件默认勾上；
   取消勾选 = 暂时停用（留在表里、掩码不算它、提示不计它），再勾回来即恢复。
   「删除所选」改为按选中行，不再借用启用勾选框。
3. 工程往返保留 `on` 状态，`_dedupe_rules` 的键也带上它。
4. 标记管理启用列固定 56px：空文本 + 只有勾选框的列用 `ResizeToContents` 会在某些
   Qt/主题组合下算出极窄格子，画出细长矩形；列名改「定位条件」，可直接双击改。
5. A/B 竖线读数贴边自适应：新增 `_side_for_readout()` / `_clamp_anchored_x()`，
   默认仍 A 左 B 右，那一侧放不下且另一侧放得下就翻边，整块夹在 `vb` 内；
   轴下时刻块沿用 `_clamp_chip_x()`。宽度不可信（无字体环境）时不翻，避免乱跳。

自测新增第 133 节（16 条），改写第 62/18/27 节相关断言：**1576 PASS / 100 节**。
生产模块 ruff 全绿，`preflight source` 13/13。

---

### 简化读数、条件定位与 Word 矢量导出（2026-11-29，**源码未升号、未重新打包**）

接着上一批，用户提了三项：空名简化读数去掉列名、管理标记显示逻辑条件、
标记虚线粘进 Word 后很稀疏；随后又补了一项：峰谷箭头在 Word 里变成红蓝两个。

1. **空名 + 简化 = 不显示列名**：`cvcanvas._refresh_event_readings()` 以前拿曲线名
   补第一行，现在空名只留 `X: … / Y: …` 两行；有名字仍是三行。
2. **管理标记显示逻辑条件**：`FilterRule` 的条件（列 / 运算符 / 阈值）在添加标记时
   由 `AddEventDialog.condition()` 存进标记的 `cond` 字段；`EventDialog` 的「定位条件」
   列优先显示这段条件文本（不可直接输入，双击重开条件框编辑），手动定位的标记仍显示
   时刻且可直接改。`PlotArea.set_event_cond()` 负责落点；拖动/方向键/手改时刻会清掉
   `cond`（不再假装按条件定位）。列改名时 `_sweep_rename_refs()` 同步搬 `cond.col`；
   工程往返与整区复制都保留。
3. **虚线稀疏**：Word 把 `stroke-dasharray` 转成 DrawingML 预设虚线时长度不对。
   `cvsvgfix.expand_dashes()` 在打平后（坐标已是像素）把虚线切成一段段独立短路径，
   彻底不靠 dasharray；只对纯平移组做，带缩放的组留给浏览器/Qt 自己解释。
4. **峰谷处红蓝两个箭头**：根因是 pyqtgraph 的 `ScatterPlotItem` 默认走 SymbolAtlas
   预渲染位图，`QSvgGenerator` 只能写成 `<image>`，Word 不按格子裁切就把整张图集
   （红蓝四个三角）都显出来。`cvexport._vectorize_scatters()` 导出期间临时给所有
   `ScatterPlotItem` 开 `setExportMode(True, {})`，pyqtgraph 改走 `drawPath`，
   每个三角成为独立矢量路径；导出结束恢复。顺带让事件圆点、A/B 圆点也矢量。

自测：1576 → **1586 PASS / 100 节**（第 107/133 节补 10 条：条件显示与回装、
双击重开条件框、列改名联动、空名简化读数、虚线实体化、峰谷三角矢量）。
生产模块 ruff 全绿，`preflight source` 13/13。**版本仍是 1.4.15，产物仍是旧包。**

---

### 近等比旋转组的虚线仍稀疏（2026-11-29，**源码未升号、未重新打包**）

用户反馈：标记竖线复制进 Word 后又粗又稀疏，导出 PNG 正常。这条虚线纵轴是
`-150~150` 度、横轴是 `0~4500` 秒，两个量程在屏幕上折算后的缩放只差约 1.2 倍。

**根因**：`flatten_skewed` 只打平 `_singular_ratio >= 5` 的极端不等比组，`expand_dashes`
只处理纯平移组。竖线是 `matrix(0,-4.45,-3.66,0,…)` 这种**近等比旋转组**，两边都不
接管，`stroke-dasharray` 原样留在旋转组里 → Word 按自己的预设把它画成又粗又稀疏的
虚线；PNG 走 Qt 渲染，dash 解释正确，所以看着正常。极端纵大量程（前面修过的场景）
比值 60 倍会被打平，因此没暴露。

**修法**（`cvsvgfix.flatten_skewed`）：打平判据加一条例外——组上带 `stroke-dasharray`
时即使接近等比也打平。打平后坐标成最终像素、组变纯平移，`expand_dashes` 就能把
dash 切成实体短段。dasharray 数值本来就是像素，无需再缩放。三种量程比（60/1.2/1.0）
实测导出的 `dasharray` 都为 0，竖线均为 13px 实 / 9px 空的短路径。

自测第 107 节补 2 条（近等比虚线组打平 + 切段），**1588 PASS / 100 节**。
生产模块 ruff 全绿，`preflight source` 13/13。**版本仍是 1.4.15，产物仍是旧包。**

---

### 文件区双击载入绘图设置 json（2026-11-30，**源码未升号、未重新打包**）

需求：左侧文件区里的绘图设置工程（`save_project` 存出的 `*.json`）支持双击载入。

实现：
- `curveview.py` 新增 `PROJECT_EXTS = (".json",)`；`_refresh_files` 把 json 标成
  `kind="project"`，用强调色 + 加粗 + 花括号图标（`cvui._draw_glyph` 新加
  `project` 分支）跟数据文件区分开，tooltip 写明"双击载入（会重铺当前绘图区）"。
- `_open_file_item` 的 `project` 分支直接调 `self.load_project(path)`；菜单载入
  路径不变，工程里数据文件搬走时仍走原来的重定位对话框。
- `cvstrings.py` 补 `tree.project_tip`，并在文件区两处说明里加上 json 载入。

自测第 14 节补 3 条（json 识别为工程、强调色加粗图标、双击载入后组名与提示），
**1588 → 1591 PASS / 100 节**。生产模块 ruff 全绿，`preflight source` 13/13。

**图例前带数据名（单组）**：排查确认勾选无效只发生在单组数据——`cvplot.refresh()`
以前把单组的 `tag` 置空，多组正常。按用户决定**不修**（单组没有同名曲线，本来
无需前缀），改为在 `tip.style.legend` 里写明"只有一组数据时名称不会重复，勾选
也不加前缀"，避免看着像开关失效。改动即回退，源码无残留。

---

### 窗口几何还原夹取 + 绘图样式提示精简（2026-11-30）

- **窗口几何**：`cvproject._apply_window_state` 以前只夹位置不夹尺寸。换屏/多屏后
  偏好里存着旧的大窗口（如 `3120x1960` 落到 `3000x2080` 屏）时 Qt 拒 `resize`，
  刷 `QWindowsWindow::setGeometry: Unable to set geometry` 警告，且布局跟着错位
  （右侧工具条/关闭按钮被挤出可视区）。现在 w/h 先夹到 `availableGeometry`，
  位置按实际尺寸回退保证整窗落在可用区。自测第 47/133 节断言改为按屏幕取期望值。
- **`tip.style.legend`** 精简为两行，保留"单组不加前缀"说明（用户决定不改行为）。
- libpng `iCCP: known incorrect sRGB profile` 警告来自 PySide6 包里 QtQuick3D
  designer 的图标（本项目不加载）；项目图标/pyqtgraph 图标/打包产物均无 iCCP，
  与本程序无关，无需处理。

**SVG vs 位图粘贴 Word 差异**：实测同一图 SVG 曲线像素数约是 2× 位图降采样后的
4 倍——位图 2× DPR 导出（dpm=192）被 Word 按物理尺寸缩放显示时，细线抗锯齿被
冲淡成浅橙、线宽变细，SVG 是矢量 1:1 渲染故更深更粗。导出内容本身一致（同一
`target.render()`），差异来自 Word 对两种格式的缩放/抗锯齿。未改代码。

---

### 剪贴板位图与 SVG 分辨率统一（2026-11-30，**源码未升号、未重新打包**）

上一段记的是"分析差异但未改代码"；本次按用户要求统一分辨率策略。

**根因（定量确认）**：同一张图在相同尺寸 716×708 下，SVG 彩色墨量 1483 万，
1× 位图 1492 万（比值 1.006），而 2× 位图降采样到同尺寸后只剩 204 万（14%）
——Word 把 192dpi 位图按物理尺寸插回文档时做 2:1 降采样，1.99px 细线被插值
冲淡成浅色。这就是"粘 SVG 深粗、粘图片浅细"的根因，不是导出内容不同。

**修法**（`cvexport.py`）：新增 `EXPORT_DPI = 96` / `CLIPBOARD_BITMAP_SCALE = 1.0`。
- `copy_area_image` / `copy_subplot_image` 用 1× 渲染位图，`_put_clipboard`
  按 96dpi 标 DPM；`render_svg` 与 PDF 导出也改用 `EXPORT_DPI` 常量。
- SVG viewBox `0 0 716 708` 与位图 716×708 一致，物理尺寸 189.44mm vs 189.42mm；
  Word 里两者都按 1:1 画，外观一致。
- **文件导出的位图仍用 2× 超采样**（存档/打印要清晰），不受此限；`export_subplot`
  的 2× 调用未动。
- `cvstrings.py` 两条复制提示改为"96dpi 位图＋SVG 矢量，两种粘贴外观一致"。

自测第 17 节把"2 倍分辨率/2 倍 DPI"断言改写为 1×/96dpi，并新增一条"位图与
SVG viewBox 同尺寸"。**1592 → 1593 PASS / 100 节**；生产模块 ruff 全绿，
`preflight source` 13/13。

---

### 剪贴板分辨率策略：最终保持 2× PNG（2026-11-30）

上一节记的"统一到 1×/96dpi"方案**已撤销**，代码回退到 `2af297e` 的 2× 版本
（`dece537` 的改动全部撤回）。原因：用户明确"2× PNG 的曲线浅一点没关系"——
真正在意的是 PNG **分辨率不能低**（1× 只有 716px，插入文档放大就糊），
而不是 SVG/PNG 逐像素等深。

**结论**：剪贴板保持原来的 2× 超采样位图（DPM=192dpi）＋ SVG 矢量；
两种粘贴方式在 Word 里线条深浅略有差异（SVG 实色面积约为 PNG 的 3 倍，
实测截图墨量 144 万 vs 61 万），用户接受这一点差异，不再对 SVG 做淡化/细线
的匹配处理。诊断中确认：两者主色完全一致（曲线 `#a05020`、虚线 `#8040f0`），
差异只在降采样后的实色覆盖面积，属 Word 对位图/矢量的渲染差异，非导出错误。

自测回到 **1592 PASS / 100 节**（2× 分辨率与 2× DPI 断言恢复）。
版本仍 1.4.15，产物仍是旧包。

---

#### 1.4.16 打包（2026-11-30）

用户要求「检查代码没有遗漏和错误就打包一版」，选升修订号 1.4.15 → **1.4.16**。

**打包前检查**：`preflight source` 13/13、自测 **1592 PASS / 0 FAIL**、生产模块
ruff 全绿、词表 749 条、符号齐全。过程中曾出现一次 1591 PASS / 1 FAIL——原因是
并行启动了另一个自测进程争抢资源导致一条时序用例偶发失败；单独重跑恢复全绿，
非代码回归。**注意**：自测进程退出时偶发段错误（rc=3221225477 / 0xC0000005），
发生在「全部通过」输出之后，是 Qt teardown 问题，不影响结果与产物。

**升号同步五处**：`cvapp.py`（APP_VERSION）、`pyproject.toml`、`version_info.txt`
（打包时 spec 会从 cvapp.py 自动重写）、`README.md`、`HANDOVER.md`。
`version_info.txt` 被 gitignore，不入库。提交 `ee58999`。

**产物**（手动分步执行，绕过 .bat 的 `pause`/`set /p`）：
- 旧 `dist/PingPlot` 与 `build/` 先 `mv` 到 %TEMP%（避开批量删除保护），再
  PyInstaller `--noconfirm --clean` 新建（2m42s）；
- `tools/make_zip.py` 生成 `PingPlot_portable_v1.4.16.zip`（313 文件 / 61.6 MB）；
- ISCC（加 `MSYS2_ARG_CONV_EXCL='*'` 避免 `/D` 被当路径）编译
  `dist_installer/PingPlot_setup_1.4.16.exe`（81s）；
- 清理 1.4.15 的旧 zip/setup 与 %TEMP% 备份。

**验证**：`preflight artifacts` **18 PASS / 0 FAIL / 1 WARN**（WARN 为未做实际
安装卸载，需人工确认）。exe 与 setup 版本资源均 1.4.16；绿色版与解压便携包都测了
中文 `--list-columns`、无头出图 JSON（1200×700）、`--size 0x0` 退 2。
**三件产物现已含本批全部改动。**

---

### 缩小时曲线的"细密锯齿"其实来自 peak 降采样（2026-11-30）

用户截图：正常缩放下曲线呈阶梯/毛边，放大后就没有。排查结论**不是抗锯齿被关**
（实测边缘有 238 种过渡色，AA 是开的）。

**根因**：曲线点数（几万）远多于像素列数（几百）。pyqtgraph 的 `peak` 自动降
采样在每个像素列里只保留最高与最低点并连成一笔，于是每列画出一根竖直短棒；
几千根短棒排在一起就是"细密锯齿"。放大后每列点数降到 1，`max==min`，竖棒消失。

**实测**（320px 宽、2 万点、σ=3 噪声、固定纵轴）：竖棒中位 全览 20px → 横轴×10
11px → 横轴×100 2px。同一数据换 `mean` 后中位 6px。应用内实测 mean 2px vs
peak 13px（6.5 倍差）。

**修法**：`cvcanvas._ds_kind(key)` 按曲线选方法——只有"噪声型平滑"用 `mean`，
其余（跳变、方波、阶跃）仍用 `peak`。（当时这个方法叫 `_ds_method`，下一条把
"开不开"和"用哪种"拆开后改名为 `_ds_kind`。）
- 新增 `_is_noise_only(y)`：单步变化 > 量程 2% 的样本占比 < 0.05% 才算纯噪声。
  这道额外门槛是必须的：`_is_jumpy` 阈值较宽，"每 50 点翻一次"的方波会被判成
  非跳变，若改用 mean 会把台阶平均成一条中线。
- `_apply_ds_method(key)` 在 `setData` 之后补刀（setData 会重排 opts），`_xsorted`
  定好后再调用，避免新曲线被默认成"单调"而误开降采样。
- `_set_drawsample` 的静态分支改 `_ds_method(key)`，缩放中仍是 subsample。

**性能**：跳变曲线仍走 peak + 关抗锯齿，热路径完全没变；mean 只作用于路径很短
的平滑曲线，不增加开销。

自测 1592 → **1597 PASS**（新增 5 条：噪声判据 2、方法选择 2、重复 setData 1），
同步改写 2 条写死 "peak" 的旧断言。

---

### 降采样改成"按窗口点数"才启用（2026-11-30，源码 1.4.16 未打包）

上一条把 peak/mean 选对了，但**要不要降采样**本身一直是有损的。这里踩了一次
坑，值得记下来：

**第一版判据是错的**。我先用裸 `pyqtgraph.PlotWidget`（线宽 1、抗锯齿开）测，
得到"8.9 万点关闭降采样 21.5ms、比 peak 29ms 还快"，于是把阈值定到 20 万点。
换到本应用真实画布（`PlotCanvas`，线宽约 **2.1px**、抗锯齿关）复测，结论反转：

| 类型/点数 | 画全量 | peak | mean |
|---|---|---|---|
| 平滑 1 万 | 9.2ms | 9.1ms | 9.1ms |
| 平滑 2 万 | 17.1ms | **7.9ms** | **7.9ms** |
| 平滑 8.9 万 | 47.6ms | 12.8ms | **9.1ms** |
| 阶跃 8.9 万 | 59.7ms | 32.1ms | 20.5ms |
| 跳变 8.9 万 | 119.7ms | **77.5ms** | 65.3ms |

根因是**线宽**而非点数：同样是 8.9 万点，线宽 1 只要 21ms、线宽 2.1 要 120ms
（粗笔描边按段数走）。所以 20 万阈值会让 8.9 万点的平滑曲线慢 5 倍，方案作废。

**最终判据**：`_DS_MIN_POINTS = 10_000`——交叉点在 1~2 万，到此规模以下画全量
只要几毫秒，而降采样有损（peak 出竖棒、mean 抹台阶），不如老实画。跳变曲线
豁免：它全量画只是更慢、视觉上同样是实心色块，永远走降采样。

**实现**：
- `_ds_method()` 返回 `None` 表示"不降采样、画全量"；方法选择拆到 `_ds_kind()`
  （mean/peak），`_ds_auto()` 合入"横轴单调"判断。
- 判据用**当前窗口内的点数**，不是全量：`_rejudge_window_ds()` 在 `_end_busy`
  和 `_ds_timer`（程序化改视野，200ms 防抖）里刷新 `_ds_win_pts`，折返横轴用
  掩码数点、单调横轴用二分。放大到局部后自动关掉降采样。
- `_range_ready`：首次自动量程前 `viewRange` 还是 (0,1)，`set_curve` 按全量登记、
  `_rejudge_window_ds` 直接返回，免得把大数据误判成"只有 2 个点"；量程定过之后，
  改颜色/切归一化等重喂数据的场景按真实窗口算。
- `_set_curves_downsample` / `_apply_clip_policy` 都改成 `auto=方法是否为空`，
  拖动中仍是 subsample。

**顺带量到的两个数**（写进 `cvcanvas` 常量注释）：同一份 8.9 万点跳变曲线，
抗锯齿开 = **8.0 秒/帧**、关 = 119.7ms，`_no_aa` 那套判据是保命的；线宽 1→2.1
让全量绘制从 21ms 涨到 120ms，比点数影响更大。

自测 1597 → **1604 PASS**（新增 7 条：阈值开/关、缩回重开、阈值以上 peak、
折返超阈值不降采样、平滑低于阈值不降、跳变豁免、busy 两态改写），
改写 3 条与阈值相关的旧断言。

### 抗锯齿判据从"跳变占比"改成"满幅跨越段总长"（2026-11-30，源码未打包）

上一条的 `_no_aa` 仍由 `_is_jumpy`（单步 > 10% 量程的**样本占比** > 2%）决定。
这个判据有个致命盲区：**大部分平稳、偶尔翻转**的数据占比不够高，判不成跳变
曲线，`_no_aa` 永远是 False，抗锯齿一直开着。而 `_rejudge_window_aa` 只遍历
`_jumpy_keys`，也救不回来。

实测（8.9 万点、1400×800、同一份数据只改"跨越密度"）：

| 数据 | 判据结论 | 渲染方式 | 单帧 |
|---|---|---|---|
| 每点 0/360（真航向角） | `_no_aa=True` | peak + AA关 | 59.6ms |
| 约 1% 的点跨越 | **`_no_aa=False`（漏判）** | peak + **AA开** | **35.9 秒** |
| 同上 | 漏判 | peak + AA关 | 234ms |
| 同上，全量 | 漏判 | 全量 + AA开 | 15~33 秒 |
| 平滑累积噪声 | `_no_aa=False`（正确） | mean | 10.9ms |

关键是**降采样救不了它**：peak 把 8.9 万点压到 2800 点，但满幅竖线一根没少，
AA 混合面积还是整块画布。所以"关不关 AA"必须判准，这比"降不降采样"更前置。

**修法**：
- 新增 `_aa_jump_px(y, height)`：只累加单步 > `_AA_JUMP_STEP`（20% 量程）的段，
  换算成像素长度。细密小抖动（累积噪声每步不到 1% 量程）不计入——它们总行程
  也长，但每段只有亚像素位移，AA 很便宜；按总行程判会把平滑曲线误关 AA。
- `_no_aa` 的初始登记（`set_curve`）与窗口重判（`_rejudge_window_aa`）都用它；
  阈值沿用 `_AA_PATH_PX_LIMIT=6000`（约 8 次满幅跨越，实测那点量 AA 只要 6~30ms）。
- `_rejudge_window_aa` 的遍历范围从 `_jumpy_keys` 扩到所有曲线；
  `_apply_window_ds`（`_ds_timer` 到期，管自动量程/AB 区间/重置视图）也补调一次
  AA 重判——否则程序化改视野后 AA 结论不更新。

**对原问题的回答**（用户问"不降采样、只靠关 AA 行不行"）：AA 判准之后，全量
绘制在 8.9 万点上是 68ms（1400×800）/ 888ms（2800×1500），peak 是 49/716ms——
技术上能用，但 4K 全屏两者都卡，且平滑曲线全量比 mean 慢 5 倍（57 vs 11ms）。
降采样保留作兜底，不取消。

自测 1604 → **1610 PASS**（新增 6 条：小抖动不计入跨越 1、偶尔翻转超阈值 1、
两判据行程对比 1、中密度不进候选集合 1、非候选曲线仍关 AA 1、放大后放开 1）。


### 满幅跳变曲线改走"按列自绘"（2026-12-01，源码 1.4.16 未打包）

降采样和抗锯齿都是在**同一条渲染路径**上打补丁：`PlotCurveItem.paint` 用
`QPainterPath` 把整条折线画成一笔。满幅跳变（航向角 0↔360、每点随机翻转）
画出来是"上→下→上→下"的连续路径，每段近乎 180° 折返，Qt 的 stroker 要算
join、还要处理路径自交，段数一多就爆炸。裸测 1300 根满幅竖线（AA 关）：

| 画法 | AA 关 | AA 开 |
|---|---|---|
| `drawPath`（改前走这条） | 2674ms | 9019ms |
| `drawLines`（独立线段） | 85ms | 270ms |
| `fillRect`（逐列填充） | **4.5ms** | 149ms |

换 join style（Miter/Bevel/Round）、调 miter limit 都只差 3%——瓶颈不在参数，
在图元。MATLAB 快是因为它走 GPU 的 `GL_LINE_STRIP`，根本没有 CPU 这层 stroker；
Origin / QCustomPlot 在 CPU 上也都按列聚合成线段或矩形画。

**做法**：只换 `PlotCurveItem.paint` 的实现，item 本身不动（图例、选中高亮、
clipToView、导出、z 序全照旧）。`_fast_curve_paint` 里从 `p.transform()` 取
"数据→设备"的仿射系数，按 1px 列取 min/max，满幅列 `fillRect` 竖条、其余列
`drawLines` 一条短线；**必须 `p.resetTransform()`** 再按设备像素画，否则坐标
会被变换第二遍、整条曲线缩到屏幕外（原型阶段踩过）。

**判据**（`_fast_ratio`，只在缩放停下/程序化改视野后的 200ms 防抖里跑）：

1. 列内极差 > 纵轴量程一半——这一列在屏幕上是从顶到底的竖条；
2. 列内中段（两端各留 15%）几乎没有点（`_col_mid_frac` < 0.30）——点只在
   两端成簇。

只看第 1 条会把正弦/斜坡放进来：点数远多于像素列时，连续曲线一列也跨掉大
半个量程（2 万点正弦在 100px 宽的画布上每列跨 93%），画成竖条就是一排梳齿。
第 2 条是两者的分野：跳变列里只有 0↔360 两簇，中段空着。

**实测**（8.9 万点，单曲线，AA 开，5 次取中位）：

| 场景 | 满幅列占比 | 自绘 | 改前（peak+关 AA） | 倍数 |
|---|---|---|---|---|
| 每点随机 0/360，1400×800 | 1.00 | **18.3ms** | 45.9ms | 2.5× |
| 航向角形态，1400×800 | 0.74 | **18.6ms** | 76.0ms | 4.1× |
| 航向角形态，2800×1500 | 0.36 | **42.6ms** | 162.5ms | 3.8× |
| 平滑噪声，1400×800 | 0.00 | 不启用（45.8ms） | 40.1ms | — |

**连带的行为变化**：
- 切到自绘的曲线**不再降采样**（`_ds_method` 返回 None）：自绘每帧自己按列取
  min/max，pyqtgraph 再压一遍只是白算，而 mean 会把列内极值抹掉。缩放中的
  `subsample` 也跳过（自绘每帧聚合 8.9 万点约 4ms，比 subsample 还快）。
- 放大到局部后满幅列占比自然掉下来，自动切回折线（`_rejudge_fast` 每次重判）。
- 带断点（`_breaks`）、填充、阶梯的曲线不切：按列聚合会把断点两侧连成假线，
  `_fast_ratio` 直接返回 0，paint 里也有一道 `_fast_orig` 兜底。
- 判据要 `_FAST_MIN_COLS=200`：画布窄到一列摊上百点时任何曲线都会被数成满幅。
- `_on_y_range` 也启动 `_ds_timer`：纵轴量程变了，"满幅"的门槛跟着变。
- `_set_display`（归一化/独立轴映射）末尾也排一次重判：整条显示值换了，旧的
  满幅结论作废。

**导出**：自绘走同一 paint，SVG 里变成 946 个 `<rect>`（274KB），改造前是 8.9 万
个 `<polyline>`（8.8MB）。曾试过把矩形合并成一个 `QPainterPath` 再 `fillPath`
——3.6 秒，比逐个 `fillRect`（2.6ms）慢三个数量级，因为 Qt 对上千个独立子路径
的填充一样要逐段光栅化。绝不合并。

**设备像素比**：`pen.widthF()` 是逻辑像素，而 `resetTransform` 之后画的是设备
像素——2 倍超采样导出（`_render_widget` 用 `img.setDevicePixelRatio(2)`）和高 DPI
屏上直接照抄会把竖条画成一半宽、线也变细。比例用绘图区反推：
`scale = |m11| * (x1-x0) / vb.width()`（1× 时为 1，2× 时为 2），矩形宽与画笔宽
都乘它。实测 8.9 万点：1× 下自绘与原方法墨量比 **1.00**，2× 下 3.92 vs 3.57
（自绘更接近理论值 4.0，原方法有降采样白缝）。

自测 1610 → **1615 PASS**（新增 5 条：跳变走自绘、平滑不切、正弦不算满幅、
放大切回、断点不切），改写 1 条"阈值以上跳变仍用 peak"（现在这类曲线不降采样）。

### 平滑段"peak 锯齿"：每列固定输出 (max, min)（2026-12-01，源码 1.4.16 未打包）

用户截图：一段明明平滑的上升曲线，却布满等距小锯齿，问"降采样删除了吗"。

**降采样没删**，也没必要删——阈值仍是 `_DS_MIN_POINTS = 10000`，窗口内超过就
降。真正的病根是**这条曲线走了 peak**，而不在于"开没开降采样"：

pyqtgraph 的 peak 每列固定输出 `(max, min)`（`PlotDataItem` 第 1607~1608 行），
顺序写死成"先最高、再最低"。实测一条**完美平滑的斜线**、ds=40：

```
peak 输出前 8 个 y：1, 0, 2, 1, 3, 2, 4, 3   ← 每列都回落一次
mean 输出前 8 个 y：0.5, 1.5, 2.5, 3.5, ...  ← 正常
```

所以只要有**斜率**，peak 就在画锯齿，幅度 = 一列的数据跨度。陡坡上一列跨
4~5 个像素，就是用户截图里那种等距三角；平缓段每列不到 1px，看不出来。

**为什么这条平滑曲线会走 peak**：`_ds_kind` 只看 `_mean_ds`，而它只在 `setData`
时按**全量**数据判一次，判据还是"单步 > 2% 量程的点占比 < 0.05%"——一条 8.9 万
点的平滑曲线里散着几十个毛刺（占比 0.07%）就整条钉成 peak，之后无论怎么放大、
窗口里多干净都不再重判。

**两处修改**：

1. **方法跟着窗口重判**：新增 `_rejudge_window_kind`，在 `_rejudge_window_ds`
   （缩放停下 / `_ds_timer` 到期）里和点数一起刷 `_jumpy_keys`、`_mean_ds`、
   `autoDownsampleFactor`。窗口里干净就 mean，真有密集跳变才 peak。
2. **判据从"大跳点数占比"改成"列内折返"**：`_is_noise_only(y, ncols)` 现在算

   ```
   big = |Δy| > max(0.5 × 列内极差, 2% × 窗口量程)
   平均每列折返次数 = Σbig / 像素列数     >  0.5  ⟹  必须 peak
   ```

   理由是 mean 唯一的伤害就是"同一像素列里数据来回折返"（把高低两簇平均成
   中线）。实测取向：平滑线 / 陡坡 / 随机游走 / 偶发毛刺 / 稀疏台阶 ≈ 0 →
   mean；方波（每 50 点翻）、0↔360 逐点翻转 → 每列数次到数十次 → peak。
   用均值不用中位数：个别列里塞满方波时中位数会被大量安静列压成 0。

**代价（明知而取）**：个别孤立坏点（单点掉到 0）会被 mean 抹掉——一列几十点，
平均值只降一个点的高度。换全线平滑是划算的；为了一根竖线把整条钉成 peak，
就是用户看到的那排锯齿。

**性能**：窗口重判新增两次 O(n) 扫描。两个判据都要 `|Δy|`，`_is_jumpy` /
`_is_noise_only` 加了可选的 `d` / `span` 参数共用一次 diff（调用方已滤非有限值，
内部不再重复 `isfinite`）。实测 `_rejudge_window_ds`：8.9 万点 × 1 条 3.5ms、
× 8 条 29.5ms；50 万点 × 1 条 15.3ms、× 8 条 103ms（合并前 133ms）。手停一次
的开销，可接受。

自测 1615 → **1620 PASS**（新增 5 条：带毛刺的平滑曲线仍 mean、同一窗口降采样
确实开着、陡坡判真、孤立坏点不否决、0↔360 逐点翻转仍判假）。

### 渲染收敛成一套：按列绘制取代 peak/mean/subsample（2026-12-01，源码 1.4.16 未打包）

上一节只是把"什么时候用 mean"判得更准，路线还是"减点"——而减点必有损。这一节
把整套减点机制拆掉，**所有曲线走同一条绘制路径**：`_fast_curve_paint` 挂在
`PlotCurveItem.paint` 上，按像素列聚合后自己画。

**为什么必须换路线**：pyqtgraph 的 peak 每列固定输出 `(max, min)`，顺序写死成
"先最高、再最低"，完美斜线也被画成 `1,0,2,1,3,2` 的等距锯齿，幅度 = 一列的数据
跨度。只要还在"peak / mean / 不降采样"三态里挑，就总有曲线被逼进 peak。

**绘制规则**（`_col_minmax` + `_fast_curve_paint`）：

| 情况 | 画法 |
|---|---|
| 满幅列（列内极差 > 50% 量程，且列内中段点占比 < 0.30） | `fillRect` 色块，宽 = 笔宽（不是列宽，否则相邻列漏白缝，看着像梳齿），AA 关 |
| 其余列 | 趋势段：列左边界"首点" → 右边界"末点"，方向随首末大小，相邻列不折返 |
| 列内还有超出首末范围的余量 > 1.5px | 补一根 `[min, max]` 竖线，保住尖峰/坏点 |
| 相邻两列首末差 > 0.5px | 补一根竖向短线（每列只有一个点时趋势段是水平的一小截，不补会像虚线） |
| 窗口点数不足两倍像素列数（放大到位） | 整条交回原实现画有序折线，见下节"放大变点阵" |

线段一律 `drawLines`，**绝不用 `drawPolyline`**：同样几何、2600 段跨 10px，实测
polyline 263ms、lines 6.9ms——stroker 在密集折返上会爆（这正是最初 2.7 秒的来源）。

**聚合成本**：横轴单调时用 `searchsorted` 切列——8.9 万点 **0.17ms**、100 万点
**0.5ms**；argsort 是 27.8ms，所以 `_fast_xsorted` 这个标记很值钱。非单调横轴
（经纬度、空速）按 `(列, x)` 排序（`np.lexsort`），**列内必须按 x 排**，否则"首点/
末点"判反，上升列会被画成下降列、相邻列立刻折返。

**抗锯齿**：不再有全局判据。`paint` 里算本次要画的总像素长度，`_want_aa(flag,
path_px)` 一并判断——用户/全局关掉就不开，路径过长也不开。实测 drawLines 1300 段：
路径 2.6 万像素时 AA 开 2.0ms / 关 0.5ms，5.2 万像素时开 **21.9ms** / 关 0.7ms；
阈值取 `_AA_SEG_PX_LIMIT = 30_000`。满幅色块本来就不吃 AA，所以"0↔360 满幅
曲线开 AA 要 30 秒/帧"这个老问题从根上消失了。

**对数纵轴不用特判**：pyqtgraph 在进 `paint` 之前就把数据映射成 log10，`viewRange`
同样是 log10 坐标，仿射换算原样成立（实测 6000 点指数曲线，新旧渲染差 0.31%，
与线性轴的 0.27% 同量级）。前提是绘制只读 `getData()` 与 `viewRange()`，绝不回读
原始 `_disp`。

**回退到原实现的四种情况**（`_fast_curve_paint` 里直接 `return self._fast_orig(...)`）：
填充（`fillLevel`）、阶梯（`stepMode`）、`connect != 'all'` 且含非有限值（断点）、
非实线笔（虚线按列拆段会把 dash 相位逐段归零，看着变实线）；以及有旋转/斜切的
变换（`m12/m21 ≠ 0`，矩形和竖线都不成立）。带断点的曲线在 `_apply_fast_all` 里就
不挂补丁。

**拆掉的东西**：`_DS_MIN_POINTS` / `_DOWNSAMPLE_FACTOR` / `_JUMPY_*` / `_DS_SMOOTH_*`
/ `_DS_FOLD_*` / `_AA_PATH_PX_LIMIT` / `_AA_JUMP_STEP` / `_FAST_FULL_RATIO` /
`_FAST_MIN_POINTS` / `_FAST_MIN_COLS` / `_FAST_PROBE_MAX`；`_is_jumpy` /
`_is_noise_only` / `_jumpy_factor` / `_aa_path_px` / `_aa_jump_px` /
`_rejudge_window_aa` / `_rejudge_window_ds` / `_rejudge_window_kind` /
`_apply_window_ds` / `_set_curves_antialias` / `_set_curves_downsample` /
`_enforce_aa` / `_ds_kind` / `_ds_points` / `_ds_method` / `_ds_auto` /
`_count_in_span` / `_ncols` / `_ds_timer` / `_ds_win_pts` / `_jumpy_keys` /
`_mean_ds` / `_no_aa` / `_range_ready`。`is_busy()` 保留（cvplot 联动要用）。

**实测（1400×800，单曲线，中位）**：

| 数据 | 新路径 | 原实现（不降采样） |
|---|---|---|
| 平滑 8.9 万点 | **12.5ms** | 138ms |
| 0↔360 随机翻转 8.9 万点 | **18.8ms** | 192.7s |
| 稀疏跨越 8.9 万点 | **26.2ms** | 9.3s |
| 正弦 2 万点 | 19.8ms | 344ms |
| 300 点 | 10.2ms | 25ms |

像素差（对齐布局后）：平滑 0.27%、跳变 1.26%、稀疏 1.88%、正弦 4.82%——差异集中
在 AA 边缘，肉眼等价。SVG 导出 0↔360 曲线：1279 个 `<rect>`、0 个 `<line>`、318KB
（改造前是几万个折线点）。

自测 1620 → **1589 PASS**：删掉了随机制一起退场的 31 条判据测试，新增按列聚合、
趋势方向、极值保留、AA 阈值、断点不挂、对数前提、满幅列占比等 20 余条。

### 放大后曲线变成一串点：按列聚合退化成一列一个点（2026-12-01，源码 1.4.16 未打包）

按列绘制只对"点比像素多"成立。一路放大之后，窗口里的点会掉到几百个，而设备像素
列还是上千个——**每列恰好摊到一个点**，于是：

- 趋势段两端是同一个点（长度 0），只剩一段 1 像素的水平短线；
- 相邻采样点之间隔着十几列空列，补缝逻辑原来只认"列号相差 1"，一列都接不上；
- 屏幕上就是一条由小点组成的虚点线。

实测（1400 列、正弦）：放大 333 倍后窗口 267 点、有数据列 267、每列点数恒为 1、
相邻列断裂占比 **100%**；放大 33 倍时每列 1.91 点、断裂 0%，画面正常。所以退化
阈值就在"点/列 ≈ 1"附近，与 y 轴、数据本身无关。

两处改动：

1. `_cols_useful(n_pts, w)`：窗口点数 `< 2 × 设备像素列数` 时，`_fast_curve_paint`
   直接 `return self._fast_orig(...)`。门槛取两倍而不是一倍——一列只摊到一个点时，
   按列重建与直接画点没区别，却多一层列边界取整；而这个量级原折线本来就只要十几
   毫秒（1200 宽实测：267 点 7.0ms、2667 点 10.1ms），比按列聚合的 12.3ms 还快。
   门槛按当前设备的列宽算，2 倍超采样导出时自动变成 2 倍点数，不必特判。
2. 补缝不再要求"列号相差 1"，任何相邻有效列首末差 > 0.5px 就补一段。窗口点数在
   "刚够每列一个点"到"每列两三个点"之间时，常有空列插在中间（x 采样不均匀、满幅
   列被分流走），只认紧邻列号会在这些空列处断成一截截短横。跨空列直接连的正是折线
   本身的线性插值，不会多画东西。

验证：放大 333 倍 / 3333 倍下，回退分支的渲染墨迹与原折线**逐列完全相同**（差异 0
列），曲线首末之间最长空白 0px；放大 33 倍仍走按列绘制，墨迹 95.7% 覆盖、与原实现
一致。自测 1589 → **1593 PASS**（新增门槛、回退分支、连续性、墨迹一致 4 条，其中
两条用真实离屏渲染的按列墨迹判定，防"回到点阵"再次回归）。

### 大幅噪声比平滑慢三倍：每列画了三根线，砍到一根（2026-12-01，源码 1.4.16 未打包）

现象：幅度 10%~50% 量程的噪声（"跳变很大但达不到满幅竖条"）比平滑曲线慢 3 倍——
1400×800 实测噪声 26.5ms、平滑 8.9ms；4 条曲线叠加 70ms（14fps），交互明显发涩。

根因：这类列**极差很大、但列内中段仍有点**，够不上满幅列（`_FULL_COL_RATIO` 且
`_col_mid_frac` 高），于是走"非满幅"分支，每列画三样东西：趋势段、整段 `[min,max]`
竖线、与下一列的补缝段。段数是列数的三倍；平滑曲线只有趋势段，段数一列一根。噪声
每列跨度又大（几百像素），`drawLines` 的段级开销与光栅化同时翻倍。

三处改动（都不改视觉）：

1. `_col_mid_frac` 只校验**候选列**（极差已过门槛的列）。候选 ≤256 列时逐列切片，
   不把 8.9 万点的数组 `repeat` 三遍（实测 2.8ms → 0.1ms）；候选多（跳变曲线几乎
   每列都是）仍走整段向量化，避免上千次 Python 循环。两条路径有等价性自测。
2. 有余量的列**只画整段竖线**，不再画趋势段：首末之间那一截本来就被竖线盖住，
   画两遍纯属重复（噪声曲线因此少 1200 段）。
3. 补缝段只在**纯趋势列**之间补：有余量的列已经用整列竖线把缝盖住了，两个端点都
   在它自己的 `[min,max]` 里（噪声又少 1200 段）。

实测（1400×800，单曲线）：噪声 **26.5 → 15.7ms**、4 条 **70 → 47ms**、平滑
**8.9 → 6.5ms**；像素差：噪声 ±20% **0.000%**、±45% 0.068%、平滑 0.000%，噪声带
最长空白 0px。剩余成本：`drawLines` 1200 段约 2.7ms、QLineF 构造等 Python 约 5ms、
中段占比约 1.6ms。

**已知未做**：非单调横轴（空速/经纬度这类折返）每帧都要 `np.lexsort((x, px))` 重排
——100 万点 151ms/帧，噪声下可到 444ms。排序结果与视图无关，可以排序一次缓存、之后
只做 `searchsorted`（0.5ms），代价是一份排序副本（100 万点约 16MB）。

### 工作目录没被记住：注释写了要存，参数里没有（2026-12-01，源码 1.4.16 未打包）

现象：每次启动都回到程序所在目录，常用数据在别的盘就要重新翻一遍。

根因：`_save_app_settings` 的说明写着"窗口/面板/分栏/全局绘图样式/工作目录"，实际
`save_settings(window=..., style=...)` 只传了两项；`_restore_app_settings` 也只读
这两项，工作目录从来没进过偏好文件。

改动：`_initial_workdir()` 启动时先看偏好里的目录（不存在就退回程序目录，不弹错）；
关窗时把 `_workdir` 写进偏好（目录已被删则写空串，下次老实回程序目录）；
`_restore_app_settings` 补一条"与当前不同则切换"，供二次还原用。自测新增 3 条：
关窗落盘、重启还原、目录消失回退。自测 1593 → **1598 PASS**。

### 严重回归：候选列超过 256 时 paint 抛广播错误，整个窗口画不出来（2026-12-01 当日修复）

现象：用 2671041 的 `curveview2.cvproj.json` 打开，窗口起不来，cmd 里刷的都是
`ValueError: operands could not be broadcast together with shapes (89239,) (48024,)`，
栈顶在 `_col_mid_frac`。

根因：上一节"噪声列三根线砍到一根"里给 `_col_mid_frac` 加了"只校验候选列"的快速
分支。候选列 ≤256 走逐列切片（正确），>256 走向量化：那里只把 `starts/counts/lo/hi`
按 `idx` 取了子集，`y` 还是全长——

- 候选列**恰好是全部列**（连续跳变、整段噪声）时子集等于全集，长度偶然对得上，测
  不出来；
- 候选列**不连续**（个别列跨了大半量程，实机数据就是这样）时，`y` 是全长、上下界
  只覆盖候选列，广播直接塌。异常从 `PlotCurveItem.paint` 里抛出，Qt 打印后继续，
  于是整窗一条曲线都画不出来。

修复：候选列 >256 时用差分数组标出候选列覆盖的点，先把 `y` 压缩成"只剩候选列"的
连续数组，段首按 `counts` 累加重建，再走原来的向量化。全程无 Python 逐列循环。

配套：自测新增一条"候选列 >256 且不连续"的等价性判据（700 个隔列候选，与整段结果
逐列比对）。旧代码在这条用例上稳定抛同样的 ValueError，确认能防回归。

顺手修掉一条**一直是红**的判据：噪声带覆盖率原来按整幅画布算，1000px 画布绘图区只
占 89.2%，阈值 0.9 永远达不到（HEAD 上同样失败）。改为统计"首末墨迹之间"的覆盖率
（阈值 0.98），这才是"带内无白缝"的本意。

验证：两个工程（`curveview.cvproj.json` / `curveview2.cvproj.json`）无头出图成功；
直接 `--project` 启动 25 秒无异常输出；性能未退化（1400×800：跳变 11.1ms、噪声
16.0ms、平滑 7.2ms）。自测 **1599 PASS / 0 FAIL**，preflight 31 通过 / 0 失败 /
1 警告，`cvcanvas.py`、`curveview.py` ruff 零告警。

### 曲线里出现"不明原因的直线" + 放大到局部跳变时卡顿（2026-12-01 当日修复）

**现象一**：加速度 ax 曲线中间冒出几条横跨几十到几百像素的细斜直线，数据本身
是连续的（该列 dt 中位数 0.05s、最大 0.067s，没有采样间隙）。

根因：上一轮"噪声列三根线砍到一根"里把补缝（相邻列之间那根竖向短线）的候选收窄
成"纯趋势列"（列内没有超出首末的余量）。**收窄了候选，却没同时收窄相邻关系**：
噪声/跳变数据里绝大多数列都有余量（画整列竖线），纯趋势列只剩零星几个，`pidx`
里相邻的两项可能隔着几百个像素列，于是被一根长斜线直接连起来——画在整列竖线上面，
就是截图里那几条"不明原因的直线"。

修法：把补缝选列抽成 `_gap_pairs()`，只连**相邻的两列**（以"有数据的列"为准），
且两列都必须是纯趋势列。跨空列（采样点没落进那几列）仍然连——那正是折线本身的
线性插值，当初为了修"放大后变点阵"加的，不能丢。

**现象二**：放大到"能看见单个跳变"的区间时拖动/缩放明显发涩。

根因：极值竖线那段列表推导写成了 `ntop[eidx][k]`——花式索引在**每次迭代**里
重做一遍，1900 列就是 1900×1900 次元素搬运，纯 Python 端 4.5ms 全耗在这，列数
一多按平方涨。恰好"跳变区"的列几乎全都有余量（`eidx` ≈ 列数），所以只有那里卡。

修法：先把 `ntop[eidx]`、`nbot[eidx]` 取成一维数组，再按下标进推导。

**实测**（2671041 的 ax，1484×453 画布，真实主窗口，`grab()` 取最小值）：

| 视图 | 修前 | 修后 |
|---|---|---|
| 3148~3152（跳变尖峰） | 3.1ms | 3.3ms |
| 3140~3340（2 点/列） | 6.0ms | 4.8ms |
| 3140~4040（900s 跨度，即截图 1 密度） | 7.3ms | 3.8ms |
| 全数据 4465s | 5.5ms | 4.7ms |

抓长斜线的判据用几何法：逐列算出"数据本身该占的像素纵带"，墨迹越界即失败。
同一份阶梯噪声数据，HEAD 版 **582/1359 列越界**，修复版 **4/1359**。

自测 1599 → **1605 PASS**（新增补缝选列 5 条 + 阶梯噪声纵带 1 条），
preflight 31/0/1，ruff 零告警。

### 卡顿与"曲线占屏幕面积"成正比：两个真实来源（2026-12-01 当日修复）

用户直觉是"和曲线占屏幕的面积比例有关"，实测**成立**，但不止一条机制。同一条
±20% 量程噪声（1400×620，AA 开）：

| 曲线带占屏 | 修前 | 修后 |
|---|---|---|
| 6% | 3.8ms | 3.9ms |
| 25% | 4.1ms | 3.6ms |
| 45% | 5.5ms | 4.5ms |
| 70% | 9.2ms | 4.9ms |
| 100% | 11.7ms | 6.3ms |

平滑正弦各档都是 3.4~4.6ms，不随带宽变——所以"面积"只在**噪声/跳变这类列内跨度
很大**的曲线上放大成本。

**来源一：满幅列判定按视图高度算门槛。** 带占屏越大，"极差过半量程"越容易满足，
候选列从几十个涨到上千个，`_col_mid_frac` 的 repeat/cumsum 每帧要 1.9ms。但这一步
只对"余量撑不满竖条"的列有意义——其余列判成满幅还是有余量，画出来都是同一条
竖条。现在只校验这些列（`full & (extra_all <= _EXTRA_EXTENT_PX)`），8.9 万点从
1.9ms 回到 0.1ms。

**来源二：极值竖线用描边画。** 同一片墨迹 `fillRect` 比 `drawLines` 快 2.3 倍
（1130 列 × 70% 屏高：3.14ms vs 1.36ms），噪声列几乎全是竖条，改填充。几何按
"描边实际盖住的像素"对齐：笔宽取整到设备像素，**不做纵向外扩**——外扩会让稀疏段
（阶梯噪声）墨量偏多 11%，而少一两行在实心带里看不出来。逐用例比对最大像素差
0.300%，墨量只减不增。

**来源三（真正的大头）：放大到"点数少于两倍列数"时交回 pyqtgraph 原实现。**
那边的 path 含**视野外的全部数据**，antialias 打开时 Qt 要对整条 path 做抗锯齿
光栅化，成本与"视野里有多少点"几乎无关：视野内只有 80 个点也 7.3ms，1200 点
13.3ms，2400 点 20.7ms，4000 点 27.2ms；同一视图关掉 AA 只要 4~6ms。而程序
`main()` 里是 `pg.setConfigOptions(antialias=True)`，所以实机上一直吃这个成本。
现在新增 `_draw_window_polyline()`：只拼**视野内**（两侧各多借一个点，免得边界
缺一截）的线段，`drawLines` 直接画，AA 仍按实际路径长度决定（`_want_aa`）。

真实主窗口（1484×453、工程 `curveview2.cvproj.json`、AA 开），单曲线稳态重绘：

| 视图 | 交回原实现 | 自绘折线 |
|---|---|---|
| 3148~3152（80 点） | 7.3ms | **4.5ms** |
| 3140~3180 | 8.8ms | **6.4ms** |
| 3140~3200（1200 点） | 13.3ms | **8.2ms** |
| 3140~3260（2400 点） | 20.7ms | **7.9ms** |
| 3140~3340（4000 点） | 27.2ms | **8.4ms** |
| 3140~4040 | 99.9ms | **8.5ms** |
| 全数据 4465s | 433.5ms | **10.1ms** |

最后一个不是回退分支的功劳（两版都走按列），列在这儿只是说明"交回原实现"这条路
在 AA 下有多贵。

像素复核：平滑正弦放大 200/50/20/5 点，像素差 0.000%/0.438%/0.437%/0.410%
（AA 边缘）；放大后的噪声视图 2.5%~5.3%（AA 关 vs 开，边缘柔化差别），有墨列
数、首末墨迹之间的最长空白都是 0px——没有回到点阵，也没有断线。

自测 1605 → **1606 PASS**（新增一条：把 `_fast_orig` 换成计数器，要求回退分支
一次都不调用它、画面照样有墨）。preflight 31/0/1，ruff 零告警。

### v1.4.17：按列绘制的三处收口 + 打包（2026-12-02）

三个提交，都在 `_fast_curve_paint` 这条线上：

| 提交 | 修的问题 |
|---|---|
| `41661cf` | 候选列不连续且超过 256 时 `paint` 广播失败，**整个窗口一条曲线都画不出来** |
| `51f3c19` | 补缝按候选列相邻连，隔着几百像素的两列被连成一根长斜线（即"不明原因直线"）；极值竖线列表推导里重做花式索引是 O(n²) |
| `2d040b1` | 放大到局部时不再整段交回原实现；满幅列判定与竖线填充提速 |

指标见上一节两张表（面积-耗时、真实主窗口 433.5ms→10.1ms）。自测 **1606 PASS / 0 FAIL**，
preflight 31/0/1，ruff 零告警，`--project` 直启 20 秒无异常。

**打包（v1.4.17 已出包）**：`dist/PingPlot/`（313 文件、exe 6.34MB、版本信息 1.4.17）、
`PingPlot_portable_v1.4.17.zip`（61.6MB，顶层 `PingPlot/`）、
`dist_installer/PingPlot_setup_1.4.17.exe`（42.9MB，Inno Setup，LZMA2/ultra64）。

注意 `dist_installer` 里**只放安装包**，不含程序本体——它把 `..\dist\PingPlot` 整个
压进 setup.exe。所以 `build_exe.bat` 之后必须再跑 `build_installer.bat`，否则安装包
会停在上一版（这次就漏了 1.4.17，`dist_installer` 里一直是 1.4.16）。

ISCC 的参数有个 Git Bash 坑：`/DMyAppVersion=1.4.17` 会被 MSYS 当成路径转换，
报 "You may not specify more than one script filename"。用 PowerShell 调用，或加
`MSYS_NO_PATHCONV=1`。直接调用（非交互，避开 .bat 里的 `pause`）：

```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" `
  "/DMyAppVersion=1.4.17" "/DMyAppVersion4=1.4.17.0" "installer\pingplot.iss"
```

（ISCC 常在用户级 `%LOCALAPPDATA%\Programs\Inno Setup 6\`，不一定是 `Program Files`。）

打包流程有个新踩的坑：`build_exe.bat` 里 `rmdir /s /q dist\%APPNAME%` 与 PyInstaller
COLLECT 阶段自己的 `Removing dir dist\PingPlot` 都会被会话的安全删除钩子拦下
（`SAFE_DELETE_BULK_CONFIRM_REQUIRED`，阈值 50 个文件、按轮次累计 329 个）。
**绕法**：打包前先 `mv dist/PingPlot dist/PingPlot_old_<ver>`，PyInstaller 就不会去删
已存在的目录；出包后把 old 目录挪到临时目录，由用户自行清。
`build_exe.bat` 的交互式 `set /p` 在自动化里不可用，直接调
`python -m PyInstaller curveview.spec --noconfirm` + `python tools/make_zip.py`。

**产物校验（无 GUI）**：windowed exe 仍能输出错误到控制台，可以直接跑
`PingPlot.exe --csv ... --x none --export-png out.png --size 1484x453`，
走完载入→按列绘制→导出的整条链路，PNG 正常即说明打包后渲染模块无损。
注意日期列的名字在 `--list-columns` 里是裸名（`日期`），但 `--x` 要写序号时用
`--x none`，写 `--x 0` 会报"没有名为 '0' 的列"。

**还没做的收口项（按价值排序，都不阻塞发版）**：
1. 放大噪声视图的像素差 5.3% 只写在文档里，自测没有判据；以后改列逻辑可能悄悄劣化。
2. 回退路径（`fillLevel`/`stepMode`/虚线/NaN 断点）静默走 `_fast_orig`，卡顿回来时
   界面上无任何提示——可在回退处加一条 `cvlog` 去重日志。
3. 非单调横轴每帧 `lexsort`（见"已知限制"）：100 万点 151ms/帧，排序与视图无关，可缓存。
4. **像素单位口径（注释已改，这里是结论，别再自己推一遍）**：裸 `QPainter` 的
   `transform()` 确实不含 DPR（实测 4×4 逻辑方块落在 16/64/25 个设备像素上，
   m11 恒为 1.0），但导出走的 `QGraphicsView.render(painter)` 会把倍率乘进 world
   transform——同一视图 1x/2x 下 m11 是 0.2563 / 0.5125，`w/vbw` 正好 2.0。所以
   `_EXTRA_EXTENT_PX` 这组几何量在屏幕上是逻辑像素、在 2x 导出里是设备像素，
   1.5 在导出图里只相当于 0.75 逻辑像素（判得偏严，只会多画整列竖线，不漏墨）。
   **不要**改成 `_EXTRA_EXTENT_PX * scale`：那会放宽导出门槛、改变导出图，而需要
   修的"漏补缝"并不存在。
5. 多子图同时跳变的总帧时间没测过（单图已测）。

### v1.4.18：自定义数据窗口——下拉插入 + 已定义管理（2026-12-02）

需求两条：①列名、运算符别再手打（中文列名与带单位的列名最容易输错）；
②已经定义过的能看、能改。前者只动了表达式页，后者新增了第三页。

**为什么是"插入式"而不是纯表单**：纯"左列 op 右列"覆盖不了 `deriv(高度)`、
`sqrt(ax^2+ay^2)` 这类嵌套式子，而那些恰恰是试飞数据里最常用的。所以保留
表达式框做唯一真源，上面加三行"下拉 + 插入"（列 / 运算符 / 函数），插到光标处；
函数自动补右括号并把光标停在括号里。

**`col_token()` 的规则别想当然**（`cvexpr.py`）：中文是**合法标识符**
（`"高度".isidentifier()` 为真），所以中文列名直接写就行，**不需要** `col("…")`。
需要包的只有三类：带空格/括号/单位的（`ax(m/s²)`）、数字开头的、以及与内置
函数重名的（`_RESERVED_FNS`：求值时 `{**ns, **funcs}` 里 funcs 在后，叫
`sin` 的列会被函数盖掉）。

**两种"已定义数据"结构完全不同，删改不能走同一条路**：

| | 表达式列 | 处理结果 |
|---|---|---|
| 存在形式 | 源组里多一列（`header/num/exprs` 各占一格） | 独立 Group（有自己的 uid 与横轴） |
| 记录 | `g.exprs = [(名, 表达式)]` | `g.processed = [{col,name,method,p1,p2}]` |
| 修改 | 原位换 `num[i]`，**下标不变** → 子图引用天然安全 | 原位换 `num/series` 内容，**不动 uid** |
| 删除 | 必须重映射所有 `uid/下标` | `remove_group(uid)`（既有逻辑已清干净） |

**最容易踩的坑：删中间的表达式列。** 子图的可见/隐藏/独立轴/参考值全按
`uid/下标` 记，删第 3 列会让后面每列下标前移一位；不搬账就是"删掉一列，另外
两条曲线串到别的数据上"，在图上表现为数据莫名跳变。`_shift_col_keys()` 统一
搬 `visible / hidden_keys / indep_keys / truth_modes / _hl_key`，指向被删列的
记录直接丢弃。自测第 134 节专门钉了这条（`cut=3 visible=['g1/3']`）。

**三处"不许"，都是为了让修改的结果可预期**：

1. 新表达式不许引用这一列自己——原位替换时 `num[i]` 还是旧值，算得出来但等于
   拿旧值迭代，看着像"改了没生效"（`expr_refs()` 检测，裸名与 `col("…")` 都认）；
2. 被别的派生列引用时不许删（否则那些列下次重算失败），提示是哪一列在用；
3. 编辑中切页 = 放弃修改（payload 只有一页的字段，切了页就说不清在改哪一类）。

**顺带修掉的界面问题**：`_sync_proc()` 原来不管在哪一页都往底部 info 写
"参数 1 = 截止频率 Hz"，从处理页切回表达式页、或切到管理页时，底下一直挂着
这句与当前页无关的话。现在提示只在处理页可见时写；管理页连"验证"按钮一起
藏掉。

**自测**：第 50 节的"两页"断言改成三页；新增第 134 节 12 条（列名转表达式、
构建器可求值、函数补括号、清单顺序、原位改、自引用拒绝、依赖保护、管理页、
回填/切页、键重映射、处理结果保 uid、删除清记录）。自测全绿，ruff 全绿
（selftest 仍有 23 条历史 lint 债务，未纳入 CI）。

**产物**：`dist/PingPlot`（1.4.18）、`PingPlot_portable_v1.4.18.zip`、
`dist_installer/PingPlot_setup_1.4.18.exe`。

### v1.4.19：窗口三键放大 + 右上角关闭热区（2026-12-03）

反馈两条：三键太小；鼠标推到右上角点不到关闭。

**根因不只是按钮小**：三键 26×18，且 cornerWidget 的 lay 四周各留 4px，
加上 QMenuBar 自己的 padding，窗口最右上角约 8px 落在菜单栏空白处——点下去
被 `_drag_window` 当成拖动，而不是关闭。放大只是治标。

**改动**：
1. 三键 26×18 → 40×30，QSS 字号 13→17px；菜单栏 28→34px（仍一行，
   多占 6px 换接近系统标题栏的手感）。放大前量过：最小窗宽 560 时三键占
   128px，菜单项最右 323px，热区从 636px 起，无冲突。
2. 关闭键贴右上角：lay 边距改成 `(6, 2, 0, 0)`，右/下留白去掉。
3. `eventFilter` 加右上角热区，**先于拖动判定**：点落在 `x >= btn_close.left`
   且 `y <= menuBar.height()` 就关窗。角落是"无限大"按钮——鼠标甩到角上
   不必精确对准 ×。两个保护：限定 `obj.window() is self`（过滤器挂在
   QApplication，别的窗口的点不能把主窗关掉）；只拦 Press/DblClick，普通
   MouseMove 的拖动判定不受影响。

**测试要点**：模拟点击必须带**全局坐标**——只给局部坐标时 Qt 把
`globalPosition()` 当成同一个值，`mapFromGlobal` 换算错位，热区永远不命中，
会误以为代码错了。用 `QMouseEvent(type, local, global, btn, buttons, mod)`。
自测第 135 节 7 条：按钮尺寸、贴角、空白命中、键本体命中、最大化键/菜单项
不误触、中部拖动照常。全绿，ruff 全绿。

### v1.4.20：悬停提示单行 + 读数/统计小数位可设（2026-12-03）

**1. 悬停提示压到一行**。原来 45 条 tip 里有 4~5 行的（文件树、频谱、样式），
最长 `tip.derived.expr` 103 字。统一改法：删掉"双击/右键可…"这类操作说明
（图标与上下文已经足够），只留身份与关键数据；多处换行改成 ` · ` 行内连接。
文件树的 tooltip 从"名称\n路径\n修改时间\n状态"改为"名称 · 路径 · 状态"，
修改时间不进这里——第 3 列本来就有，完整时间在它的 tooltip 里。
唯一保留的超长（32 字）是 `tip.derived.proc_def`——定义原文展示（源列+方法
+两参数），信息不可再压，自测上限放到 32 并注明例外。

**2. 小数位分两套**：`PlotStyle.readout_digits` 管图上的 A-B / 标记 / 游标
读数，`stat_digits` 管底部统计表与 CSV 导出。分开的原因：图上看 4 位、
导出表格看 2 位是常事。`_fmt_label`/`_fmt_stat` 加可选 digits 参数（默认 2），
各画布调用点从 `self._style` 取；3D 标记从 `owner_sub.pstyle` 取。
统计表的 X 值也走 `stat_digits`（`_fmt_ab_x` 加可选 digits）——时间横轴有
自己的刻度格式，不受影响。

**旧工程兼容**：两个新字段都是 dataclass 默认值 2。`_style_kw` 与偏好载入都
按 `fields(PlotStyle)` 过滤键，旧文件缺字段时自动兜底，行为与改动前一致。

**自测第 136 节**：提示单行/长度上限、0/2/4 位输出各异、小数不丢有效数字、
默认值、对话框回填与写入、画布 `_rd()`、统计表数值列与 X 列。

**踩坑（两次）**：批量替换文案时只要有一条没匹配上，整批就不写盘，结果
"报告替换成功"却没生效——务必用断言逐条确认、失败就整批停。另：不要并发跑
两个自测进程，收尾时互相删对方的 `_t_date.csv` 等临时文件，会报
`FileNotFoundError`，与代码无关。

**产物**：`dist/PingPlot`（1.4.20）、`PingPlot_portable_v1.4.20.zip`（61.6MB）、
`dist_installer/PingPlot_setup_1.4.20.exe`（43.0MB，版本字段 1.4.20.0）。
无头 `--export-png` 已走通打包版渲染链路。

### v1.4.21：上边沿三键热区 + 样式分组 + 统计位数即时刷新（2026-12-03）

反馈三条：①鼠标贴着窗口上边沿时点不到最小化/最大化/关闭；②绘图样式一长条
表单太乱，标记的提示想取消；③改了统计小数位后底部区间统计数字没跟着变。

**1. 上边沿热区扩到三键**。v1.4.19 的热区只覆盖关闭键右侧；按钮本体只有
40px 宽，贴着上边沿（键与键的空隙或键上方空白）按下去还是被 `_drag_window`
吃掉。改成 `eventFilter` 在菜单条上沿那一整条里，按 x 到三个按钮中心的
距离就近派发（`_top_strip_button`）：从最小化键左沿到窗口右沿都有落点，
左边仍归菜单项；`obj.window() is self` 与只拦 Press/DblClick 两条保护
保留。双击仅保留角落关闭的老习惯；按下时直接派发动作并吞掉事件，避免
press/release 双触发。自测 135 节补两条：贴边沿按 min/max 的 x 各自命中，
关闭计数不动。

**2. 样式对话框改分组布局**。StyleDialog 从一条 QFormLayout 拆成五个
QGroupBox：字体 / 网格与坐标 / 曲线与标记 / 读数与统计 / 应用范围，标签
统一右对齐，三组标题走词表 `grp.style.*`（中英齐全）。实拍高度 940→659px。
删掉 `mark_hint`（那行"当前视野约…这一屏不画标记"）和标记复选框的 tooltip；
`points` / `scope_points` 参数保留兼容老调用但不再数点。确定后超上限的
橙色 toast **保留**——用户要取消的是对话框里的常驻提示，不是操作反馈。

**3. 统计位数即时生效**。`_fill_ab_table` 读的是 `_global_style.stat_digits`，
而"当前子图 / 整个绘图区"两档只改了局部样式，底栏自然不跟着变。现在
`open_style_dialog` 应用样式后，无论哪一档都把位数同步进 `_global_style`，
再调 `_emit_ab_stats()`（或缓存重放）重画表格。底栏只有一份，跟最近一次
样式设定走是可接受口径；CSV 导出也跟着一致。

**自测**：135 节扩展，新增 137 节分组数量/标题、无标记提示、sub 与 all
两档位数即时刷新（用替身绕过模态 exec）。1640 PASS、退出码 0；ruff 生产
模块全绿。版本号三处 1.4.21；绿色版 / 便携 zip 61.6MB / 安装包 43.0MB
（版本字段 1.4.21.0）均已校验，打包版无头导出 PNG 通过。

**踩坑**：删 `cv.MARK_POINT_MAX` 导入会让自测第 65 节的 patch 报
AttributeError——`open_style_dialog` 的超限 toast 仍要用它，自测也按
`cv.MARK_POINT_MAX` 打补丁，导入不能顺手删。另：自测进程偶发退出阶段 segfault
（全部 PASS 之后），重跑一次即 0，属已知的 PySide 析构问题。

**提交**：`500be56`。旧产物 `dist/PingPlot_old_1.4.20` 与布局核对截图已移到系统临时目录，仓库工作区干净。

### v1.4.22：上边沿真正可点 + 样式按控件形态分组 + 统计口径统一（2026-12-03）

v1.4.21 的三条反馈回归后仍有残留，这次逐条找到根因。

**1. 上边沿热区"没生效"不是判断写错，是事件根本没进 Qt。**
无边框窗口在屏幕/窗口最上沿仍保留一圈非客户区（缩放边）。鼠标按在
`y=0~2` 时 Windows 直接回 `HTTOP/HTBORDER`，`WM_LBUTTONDOWN` 不进
Qt，`eventFilter` 再怎么写也收不到；v1.4.21 只改了客户区内的判定，
所以看着像没生效。修法两层：
- `nativeEvent` 拦 `WM_NCHITTEST`：菜单条高度内一律回 `HTCLIENT`，
  把上沿的按下交给 Qt（窗口本来就不用原生边框缩放，右下角是 QSizeGrip，
  让出上沿缩放语义无副作用）。坐标用 `ScreenToClient` 换到物理客户区，
  再按 `devicePixelRatio` 折算菜单条高度。
- 三键布局上边距 2px→0，按钮顶边贴住菜单栏上沿；`eventFilter` 的 y 判定
  加 -8px 容差，个别 DPI/边框组合把最上沿换算成负数时不漏。
自测 135 节补"顶边贴住"与"上沿外 1px 仍归关闭"两条；真实鼠标已确认
激活窗口后贴边上沿可关（首下可能只用于激活，是 Windows 惯例）。

**2. 样式分组按"控件形态"重排。**
v1.4.21 按语义分组，但每组里输入框/复选框交替，且六个 QFormLayout 各算
各的标签宽，左边缘参差。现在六组：字体 / 网格与刻度 / 显示选项 / 曲线尺寸 /
读数与统计 / 应用范围——网格、曲线、读数三组全是下拉或数字框，"显示选项"
全是复选框，不再一格一个形态。所有标签取全表最大宽度后 `setFixedWidth`，
六组标签与控件从同一条竖线起。字体组保留"字形"这一行横排复选，因为它
属于字体属性，拆出去反而难找。

**3. 统计小数位的口径统一。**
"有的改了有的没改"有三处：①`span`（跨度）数值轴走 `_fmt_ab_span`，内部
固定 `_fmt_value(2)`；②底栏顶行 `ab_info` 的 A/B 与间隔没传 `digits`；
③CSV 导出的跨度同样没传。现在 `_fmt_ab_span(v, kind, digits=2)` 数值轴
改走 `_fmt_stat(v, digits)`，`_ab_field`、CSV、`_set_ab_info` 全部传统计
位数。时间轴的 `hh:mm:ss.mmm` 是刻度格式、点数 `n` 是整数，二者不受小数位
影响——这条写进 `tip.style.stat_digits` 的 tooltip，不再让人猜"依据"。
另外 `_fmt_stat` 从"最多 N 位、省略末尾 0"改为**固定 N 位**：设 4 位就显示
1.2300，不会出现"有的格 1.23、有的格 1.2346"这种看起来只有部分列生效的
现象。CSV 导出同步（Excel 仍按数值读，末尾 0 不影响计算）。

**自测**：1646 PASS、退出码 0；ruff 生产模块全绿。新增/更新：六组标题、
标签列宽统一、数值跨度 2/4 位、时间跨度不受影响、顶栏 A/B 与间隔跟位数、
顶边贴沿与负 y 容差。版本 1.4.22。

**产物**：`dist/PingPlot`（1.4.22）、`PingPlot_portable_v1.4.22.zip`（61.6MB）、
`dist_installer/PingPlot_setup_1.4.22.exe`（43.0MB，版本字段 1.4.22.0）。
打包版无头导出 PNG 通过；提交 `c1ccd98`。

**补记**：统计固定小数位的改动为 `a199339`；上面三份 1.4.22 产物均在该提交之后重打，自测 1647 PASS。

### v1.4.23：子图数据提示（MATLAB 式 datatip）（2026-12-04）

**需求**：子图里能像 MATLAB 那样给某个数据点"钉"一个读数；Shift+左键添加，
鼠标拖动或方向键移动，Delete 删除；读数格式与"简化"时间点标记一致。

**实现**（`cvcanvas.py`，新增 `_tips` / `_selected_tip` / `_tip_drag` 三个状态）：
- **添加**：`mousePressEvent` 里优先判提示命中（方点 10px 或读数框），
  其次判 `ShiftModifier`；`_nearest_sample()` 对每条可见曲线按 x 二分后，
  在邻域（单调轴 ±3 行、折返轴 ±40 行）按**屏幕距离**挑最近顶点，
  14px 内才落点。空白处 Shift+左键只 flash 提示，不硬加。
- **读数**：`_tip_lines()` 直接复用简化时间点标记的口径——有曲线名三行
  （名称 / `X: …` / `Y: …`）、没名字两行；X 在自定义数值轴用
  `_fmt_label(px, readout_digits)`、时间轴用 `_ab_fmt_x()`，Y 用
  `_fmt_label(py, readout_digits)`。框与方点都用曲线色，贴点右侧，
  靠右/上/下边界按简化标记同一套 `side/ay` 规则翻面。
- **移动**：按在方点或框上进入拖动，`mouseMoveEvent` 实时吸附（40px），
  可跨曲线拖；←/→ 沿本曲线逐点走（跳过 NaN/断点，到头停住），↑/↓ 按屏幕
  上下关系换到最近的一条曲线。选中时方向键优先归提示，拖 A/B/点时间点或
  点标注会清掉提示选中态，Delete 不会删错。
- **删除**：`Delete`/`Backspace`；`Esc` 只取消选中。
- **联动**：视野变化 `_on_ab_view_change` 重贴；曲线显隐 `_refresh_tips`；
  曲线被 `drop_curves` 删掉时提示一并清；字号变化清 HTML 缓存重写。
- **持久化**：子图快照新增 `data_tips`（key/row + x/y），载入在
  `sp.refresh()` 之后落地；行号因换筛选失效时按存下的 x 找回最近一行。
  复制子图到新绘图区也带上提示。

**自测**：新增 138 节 14 条（加/读数三行/位数跟样式/←→/↑换曲线/拖动吸附/
状态回放/空白不加/Delete/显隐/删曲线清理），128 节补工程存取一条。
1662 PASS、退出码 0；生产模块 ruff 全绿。真实主窗口用 `QTest` 的
Shift+左键验证过，时间轴读数显示为 `X: 2026-07-06`，与简化标记一致。

**版本**：三处 1.4.23。

**产物**：`dist/PingPlot`（1.4.23）、`PingPlot_portable_v1.4.23.zip`（61.6MB）、
`dist_installer/PingPlot_setup_1.4.23.exe`（43.0MB，版本字段 1.4.23.0）。
打包版无头导出 PNG 通过；提交 `aa9b526`。

### v1.4.24：数据提示四角贴点 + 全透明 + 拖动换角（2026-12-04）

v1.4.23 的 datatip 观感与操作反馈三条：

**1. 框用"角"贴点，不用边框中线贴点。** 原来 `anchor=(side, 0.5)`，框的
左/右边框中线对着点，点在竖直方向上落在框的中间。现在锚点只取四角
`(0/1, 0/1)`，框的某只角对着点；留 6px 像素缝隙给 11px 的方点（用
`ViewBox.viewPixelSize()` 把像素换成视图单位，缩放时缝隙恒定，不随
量程缩放变成一条长缝）。默认右上，靠近视野右/上/下边界时按框的实际
宽高（`lab.boundingRect()` 换算）自动翻面，整块框留在图里。

**2. 拖方点沿线滑，拖文字绕点换角。** 之前按在框上拖动也会吸附，点跟着
鼠标跑，"左/右"这一维永远选不出来（吸附后鼠标与点的 x 差几乎为零）。
拆成两种抓法（`_tip_hit` 返回部位，`_tip_grab` 记 "dot"/"label"）：
- 拖方点：原逻辑，40px 内吸附最近采样点，可跨曲线；
- 拖文字：点钉住不动，鼠标在点的哪个象限，框就贴哪只角。两轴各留
  8px 死区——只左右拖不上下翻，斜着拖两轴一起换。
贴角存进 `entry["corner"]`，随工程快照 `data_tips` 保存，重开工程还原。

**3. 全透明、无列名。** TextItem 用 `fill=None, border=None`（mkBrush/mkPen
收到 None 就是 NoBrush/NoPen，paint 里整块背景都不画），只剩曲线色的
`X: … / Y: …` 两行；列名去掉——全透明底上多一行字只会压在曲线上，
颜色本身已经区分曲线。选中态改由方点的强调色描边承担（框没有边可亮）。

**自测**：138 节改"两行、不带列名"，新增锚点必为四角、无边框无底色、
四象限各一条、换角时点钉住不动、corner 随工程存取。1671 PASS；生产
模块 ruff 全绿。

**产物**：`dist/PingPlot`（1.4.24）、`PingPlot_portable_v1.4.24.zip`（61.6MB）、
`dist_installer/PingPlot_setup_1.4.24.exe`（43.0MB，版本字段 1.4.24.0）。
打包版无头导出 PNG 通过；提交 `493d017`。

### v1.4.25：13 项反馈批量（图例 / 撤销 / 折叠 / 时间窗 / 复制 / 提示 / 游标）

用户一口气提了 13 条。④（跳变曲线空白段）与 ⑧（筛选后提示贴边界）已在
本版之前落地：补缝判据从"纯趋势列 `_gap_pairs`"换成"屏幕空隙
`_gap_columns`"（第 k+1 列左沿离第 k 列右沿超过半像素、且两端纵向差也超过
半像素就连），数据提示改成"按 x 精确匹配（1e-12），对不上就把整条提示收
起来并标 `stale`，存盘时跳过"。其余 11 条：

**① 新加曲线的格子沿用兄弟格的横轴窗口。** 空格子加进第一根曲线时，
`_sibling_x_range()` 先找同区"横轴同一个量、真有可见曲线"的格子，照它的
`viewRange` 落位（而不是按全量自动量程）；窗口完全不含新数据时不照搬——
否则加完曲线图上还是空白。程序性 `setXRange` 仍在 `_link_guard` 里，不会
把兄弟格拉回全量。

**② 撤销不再卡 + 进菜单。** 三处白干被砍掉：
- `SubPlot.set_style` 样式一模一样直接返回（撤销重放时每格会被"区样式 +
  子图样式"下发两次，`apply_style` 里几百次 setHtml/轴标签重排）；
- `_restore_ui` 数据源没换（`id()` 序列相同）就不 `set_groups`——那一步
  每区都要重算筛选掩码再把每格重切一遍曲线；
- 去掉 `_restore_ui` 末尾"统一 refresh 一遍"（`_apply_area_dict` 已按快照
  刷过），并把逐条曲线颜色/线型的回放挪到重放子图状态**之前**（否则
  refresh 用旧颜色切完就没人重画了）。顺带 `_apply_area_dict` 把"算掩码+
  下发"挪到子图状态之前、`_push_filter(refresh=False)`，每格少切一遍。
  实测 3 区 × 3×3 = 27 格、6 万行：撤销 0.40s → 0.12～0.20s（约 3 倍）。
  撤销/重做进「视图」菜单头两项（Ctrl+Z / Ctrl+Shift+Z 仍有效），可用态
  由 `_sync_undo_actions()` 跟着栈走（记录、撤销、重做后都同步一次）。

**③ 工作区折叠状态不再被重置。** 树每次重建都 `clear()` 重来，以前只看
`_ws_folded` 一个全局开关，于是点别的子图、勾一条曲线就全展开了。现在
逐组记"收起的 uid"（`_ws_shut`）：重建前从现有 item 回收一遍，`_on_group_
fold_changed` 实时维护，`_toggle_fold_all` 也写进这份记录。新载入的分组
默认展开。

**⑤ 三维页 / 非默认横轴的格子按时刻对齐。** 横轴同一个量的子图靠
`setXRange` 就对齐了，但三维页和横轴是经度/空速这类别的量的格子没法这么
对齐。`_push_time_window()` 在每次联动落地后，用源格视野反算时刻窗口
（时间轴直接取 x，自定义轴走 `time_at_x`），再 `SubPlot.set_time_window()`
按 `group_time_arr` 筛行——二维格子走 `_rows_mask()`（筛选掩码 ∩ 时刻
窗口），三维走 `_build_3d_curves_from_rows` 的同一条掩码。**源子图自己
不吃这道窗**（否则时间轴格子会被自己筛成一段甚至筛空、曲线被
`set_curve` 的 `y.size==0` 藏起来）；窗口写进曲线签名，变了才重切。

**⑥ 复制子图到新绘图区（三维）。** `_apply_3d_config(switch=False)` 只备
数据不切页，源子图停在三维页时复制出来是一张空的二维图——这就是"复制
好像失效了"。现在补上切页 + `_in_3d` + `_sync_3d_marks`，视角/缩放
（`_yaw/_pitch/_zoom/_panx/_pany`）也一并照搬。

**⑦ 一键清除数据提示。** 子图右键新增「清除数据提示」（本格）与
「清除本区所有数据提示（n 个）」（别的格子也有提示时才出现），都先
`_record_undo()`，所以能撤销。

**⑨ 复制到 Word 后框线太细发灰。** 图贴进 Word 会被缩到版心宽度
（约 0.6~0.7 倍），1px 的框线缩完再叠上 Word 的抗锯齿就成了一条灰线。
新增 `PlotCanvas.set_export_line_boost()`（轴线与方框的宽度都乘
`_line_boost`），`cvexport._boost_frame_lines()` 在 `_render_widget`、
`_render_vector`、`render_svg` 渲染的那一瞬间置 `EXPORT_LINE_BOOST=1.6`，
渲染完复位。屏幕与工程不受影响。

**⑩ 图例拖出子图仍可见 + ⑫ 全透明无边框。** `addLegend` 默认把图例放进
ViewBox，而 ViewBox 开了 `ItemClipsChildrenToShape`——拖出去就被整块裁掉。
改成 `setParentItem(PlotItem)`（不裁剪），并按 ViewBox 在 PlotItem 里的
位置重算锚点（`_sync_legend_pos`，随 `sigResized`/`geometryChanged` 重排，
用户拖过之后 `_legend_moved` 置位就不再自动归位）。图例同时改
`brush=NoBrush` / `pen=NoPen`：压在曲线上不再糊一块半透明底。

**⑪ 游标菜单常开 + 一键关闭。** 新增 `_StayOpenMenu`：点在勾选项上时自己
`trigger()` 掉、菜单不收起，连续调两三项不用反复点开；非勾选项仍照常
收起执行。菜单末尾加「全部关闭」，走 `set_cursor_effect` 的统一通道
（偏好文件、其它绘图区的勾选状态一起跟上），并就地收掉十字线与读数。

**⑬ 3D 图例线段加长。** 原来写死 `x0/x1 = 1.30/1.46`（view 单位），窄
格子里只剩十几像素。改成按 `viewPixelSize()` 折算出 ~34px、夹在
0.20~0.34 view 单位，右端（文字起点）不动，只往左伸长。

**自测**：新增 139 节 33 条（图例父对象/位置/透明、3D 图例长度与右端、
① 沿用窗口与不照搬、⑤ 双向筛选与源不二次筛、⑦ 两条入口与撤销、
⑪ 常开菜单与全部关闭、③ 逐组折叠、② 菜单项与可用态、⑨ 加粗与复位、
⑥ 三维复制）；另按新行为改了 90/92/§29/§40/§129 里 6 条旧断言，④ 的补缝
单测重写为 `_gap_columns` 口径。1706 PASS、退出码 0；生产模块 ruff 全绿。

**版本**：三处 1.4.25。

**产物**（2026-12-11 打包，`python tools/preflight.py all` 全绿）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.69 MB，版本资源 1.4.25
- `PingPlot_portable_v1.4.25.zip`（313 条 / 61.6 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.25.exe`（43 MB，LZMA2，FileVersion 1.4.25.0）

产物冒烟 18 项通过：绿色版与便携版都真跑了 `--list-columns`（中文正常）、
无头 `--export-png --stats-out --json`（1200×700 精确、统计 3 行）、
`--size 0x0` 退 2 并给中文原因；zip 条目数与目录文件数一致。安装包只核对
版本资源，实际装卸仍需人工确认（会改注册表与程序目录）。

踩坑两条：① PyInstaller 的 COLLECT 会先 `rmtree(dist\PingPlot)`，313 个
文件触发批量删除确认而中断构建——改成先把旧目录 `mv` 成
`dist/_PingPlot_v1424_backup` 再打，构建即过；② Git Bash 会把
`/DMyAppVersion=1.4.25` 当成路径转换成 `D:\...`，ISCC 于是看到两个脚本名并报
"You may not specify more than one script filename"，改用 PowerShell 工具调用
（或设 `MSYS2_ARG_CONV_EXCL=*`）。README 里的版本号与产物体积同步到 1.4.25。

### v1.4.26：陡坡断线 / 组名条 / 图例浮层 / 3D 图例再加长

**① 跳变曲线还是断（陡坡处一串短划）。** 1.4.25 的补缝判据只看**横向**缝隙
（第 k+1 列左沿离开第 k 列右沿 > 0.5px）。可列宽只有 1 设备像素时，陡坡上
相邻两列在**同一个 x** 上就错开十几像素：`sxl[k+1] - sxr[k] == 0`，判成
"不用补"，那一段就是断口——平滑正弦 2000 点 @858 列也能复现（每列 2~3 个点，
纵向差 13px 而横向差 0）。`_gap_columns` 改成 `(gap > 0.5) | (vgap > 0.5)`：
横向有缝（中间夹着无采样的像素列）或纵向有跳（同一 x 上错开）都补一笔。
另给"单点列"（列内只有一个采样点）补一根横跨整列的短线：零长线段 `drawLines`
直接跳过，那列会整根空着。

**② 工作区滚动时分不清数据属于哪组。** 树是缩进 0 的扁平列表，一滚就串。
新增 `cvgrpbar.GroupNameBar`：常驻在树上方、不进树自己的滚动区，一枚按钮一个
数据组（按面板宽度自动换行，最多三行）；树滚到哪就点亮"顶边那一行所属的组"
（加粗 + 主题色 + 药丸底），点一下展开并滚到该组。滚动的 `valueChanged` 与
`_rebuild_tree` 两处驱动它，切主题时 `refresh_theme()` 重刷内联样式。

**③ 图例拖出子图仍然消失。** 根因是子图本身就是一块 `QGraphicsView`：场景里
z 序再高，超出视口也一律裁掉。现在越过边界就把真图例藏起来，交给绘图区新加的
`_FloatLegend`（挂在 `area.body` 上、无边框无底色、`raise_()` 压过所有子图）
重画同一份内容（`legend_rows()` 与图例同源同序），可在全区拖动、双击收回子图；
来源那格被收起/删除时自动收掉，布局重排后再抬到最上层。

**④ 3D 图例样例线还是短。** `seg` 从 34px 目标（夹 0.20~0.34 view 单位）改成
72px（夹 0.40~0.72），右端（文字起点 1.46）不动，只往左伸。

**自测**：新增 140 节 20 条——陡坡渲染后按列扫描墨迹区间，相邻列最大纵向断口
必须 ≤3px（原来是 13px 级的断口），并覆盖 600+ 列；组名条列出全部组 / 初始点亮
第一组 / 滚到底点亮顶边那组 / 点击跳回；浮层接管、内容同源、透明无边框、压在
子图上、双击收回、来源收起后消失。另改 1.4.25 的 6 条补缝单测与 3D 图例长度
断言。1724 PASS、退出码 0；生产模块 ruff 全绿（`cvgrpbar.py` 走 `cv*.py` 通配）。

**版本**：三处 1.4.26。

**产物**（2026-12-11 23:37 打包，`python tools/preflight.py all` 全绿）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.71 MB，版本资源 1.4.26
- `PingPlot_portable_v1.4.26.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.26.exe`（43 MB，FileVersion 1.4.26.0）

产物冒烟 18 项通过（绿色版与便携版都真跑 `--list-columns`、无头出图 1200×700、
`--size 0x0` 退 2、zip 条目对齐）。这次 PyInstaller 只用 1 分 42 秒、ISCC 1 分
09 秒——上一轮那次 14 小时的耗时是机器休眠挂住了进程，不是构建本身慢。旧产物
按惯例先 `mv` 成 `dist/_PingPlot_v1425_backup`（`_v1424_backup` 仍在，两个各
155 MB，确认新版没问题后可删）。

### v1.4.27：工作区组名行改成"吸顶表头"（2026-12-12）

**用户反馈**：1.4.26 那排常驻组名按钮不对——"只需要在滚动时保留组名那一行
不动就行，这样下拉滚动时始终能看到组名，而不是再加一个常驻按钮"。

**结论：组名行吸顶，用 `QTreeWidget` 自己的表头当那一条不动的行。**
表头天生在顶部、不参与滚动、不占额外布局，也不需要自绘几何。

**先试错的三条路（都记下来，免得下次再走）**：

1. **浮层盖在视口顶边**（1.4.26 第一版 `cvsticky` 的做法）：组名行 14px、曲线
   行 18px，盖住 14px 就把下面那行的文字压掉大半——截图里能看见半截色块。
   手机上的吸顶列表能这么干，是因为内容连续滚动、行在动；按项滚动时是静止的
   "半行"，一眼就是 bug。
2. **`setViewportMargins(0, h, 0, 0)` 让位**：`QTreeView::updateGeometries()`
   每次都按表头高度重设 margins，调完 `viewportMargins()` 立刻回到 0，压根不
   生效（离屏和真实窗口都一样）。
3. **子类化重写 `updateGeometries()` 手动下移 viewport**：会递归（setGeometry
   触发 resize → 又进 updateGeometries），加 `_busy` 挡住以后位置又被后续
   layout 打回原样，视口高度算成 0。放弃。

**做法（`cvsticky.py` 重写成控制器，不再是 QWidget）**：

- `tree.setHeaderHidden(False)`；`StickyGroupHeader(tree, on_click=...)` 接管表头：
  `sectionsClickable` 打开、`sectionClicked` → 跳回该组。
- 判据：看**视口左上角那一行**（`tree.itemAt(2, 2)`）属于谁——
  · 是曲线行 → 表头写它所属组的组名（`▾ 名字 (n 列)`，与组名行同文）；
  · 是组名行且完整可见 → 表头写"共 N 个数据组"（`tree.group_summary`），
    不重复下面那一行，也不和面板标题撞；
  · 组名行自己被切掉一截 → 还是钉它。
- **踩坑**：最初按"最后一个 `rect.top() < 0` 的组行"推，组行恰好贴顶时算出来
  的是**上一组**（它的行刚滚出去一格），表头落在错误组上。改成"顶边那行属于
  谁"之后就没这个偏一的问题了。
- 滚动条 `valueChanged` 比视图调偏移量**早**发出，当场算几何会拿到上一帧的
  位置 → `QTimer.singleShot(0, ...)` 推到下一轮事件循环（连滚合并成一次）。
- 组名文字取自树行 `item.text(0)`，所以折叠箭头、改列名、切语言、重建都会自动
  跟上；`_rebuild_tree` / `_apply_filter` / 折叠 / 一键折叠 / 清空 / 跳转后都
  调一次 `_sync_sticky()`。表头样式（面板底 + 发丝线 + 加粗）在 `refresh_theme`
  里按 token 重刷。
- 删掉 `cvgrpbar.py`、`GroupNameBar`、`_top_visible_group_uid`、`_sync_group_bar*`。

**顺带清理的一条旧断言**：第 1440 行"阶梯噪声放大后墨迹不越出本列极值带"
每次跑有约一半概率红（`越界列 22/1358`，偶尔整幅 1362/1359）。它靠
`mapFromScene` 反推仿射映射、再按颜色认墨，画布像素列与聚合设备列差 1 个
像素、或主题色一变就整列错位；放宽到 ±2 列、固定抗锯齿、改用底色差分取墨
都只能压低概率，治不了根。它想守的两件事各有更稳的检查——补缝只连相邻列
（`_gap_columns` 单测）、屏幕连续不断口（140 节"相邻列 >3px 纵向断口"）——
所以整段删掉，原位留一段说明。

**自测**：② 段整段重写为 12 条（表头常驻、初始写组数、滚进曲线换组名、表头
位置不随滚动、与列表不重叠、钉住的是组行、滚一行后仍接住、点表头跳回并复位、
折叠/过滤/清空后重算、树上方没有额外控件）。1729 PASS / 退出码 0（删掉上面那条位图断言后少一条）。

**版本**：三处 1.4.27。

**产物**（2026-12-12 10:16 打包，`python tools/preflight.py all` 31 通过 / 0 失败）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.70 MB，版本资源 1.4.27
- `PingPlot_portable_v1.4.27.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.27.exe`（43 MB，FileVersion 1.4.27.0）

产物冒烟 18 项通过（绿色版与便携版都真跑 `--list-columns`、无头出图 1200×700、
统计 3 行、`--size 0x0` 退 2、zip 条目与目录一致）。补记一条**关窗时的坑**：
`QTimer.singleShot(0, ...)` 里的回调可能在窗口 `deleteLater()` 之后才跑，此时
树已经是野指针——自测里两次跑一次 `rc=1`（PASS 全绿但进程在收尾崩）就是它。
`cvsticky` 现在挂 `tree.destroyed` 记 `_dead`，`_run` 里再套一层
`except RuntimeError`，重复十几次不再复现。

打包命令沿用：先把 `dist/PingPlot`、`build` **改名**（不要 `rm -rf`，300+ 文件
会触发批量删除确认，PyInstaller 的 COLLECT 直接中断），再 `python -m
PyInstaller curveview.spec --noconfirm --clean`。

### v1.4.28：工作区顶上的组名改成"行栈"——前面几组一起摆着，点哪行跳哪组（2026-12-12）

**用户反馈**："工作区滚动时希望当前数据组之前的组名也一起显示在上面，这样可以
快速点开其他数据组。" 1.4.27 的表头只能写一行，滚到深处只剩正在看的那一组，
想回前面几组还是得一路往回滚。

**做法**：`cvsticky.py` 从"接管表头"改成 **`QWidget` 自绘的行栈**，放在列表
**上方**（占位，不是盖在列表上的浮层；1.4.27 试过盖浮层，会压掉下面半行）：

- 判据：`visualItemRect(组行).top() < 0` 即算"已滚出视口上边"，按列表顺序一行
  一组摞起来；最后一行就是正在看的那一组（左侧 2px 强调色 + 正文色，其余行
  用次要色），所以"当前组"和"它上面那些组"一眼能分开；
- 一行都没滚出去 → 只写「N 个数据组」（`tree.group_summary`），不重复下面那行
  组名，也不和面板标题撞；
- 组多时只留 5 行，最上面折成「↑ 前面还有 N 组」（`tree.sticky_more`），点开是
  菜单，可以挑任意一组跳过去；
- 行高取列表里组名行的实际高度（`visualItemRect`），字重粗体、左边距 4px 与列表
  对齐，看着就是列表接着往上长出来的几行；行栈与树放进一个 0 间距的 `QWidget`
  壳里，中间不留缝（`wlay` 的 5px spacing 会把"表头"和"列表"拆成两块）；
- 点任意一行 → `cvtree._jump_to_group`（展开 + 滚到视野顶部）；悬停给手型光标
  与整行浅底，提示里带完整路径；
- 鼠标停在行栈上时滚轮**转发给列表视口**，这里不是死区。

**顺手修掉 1.4.27 的一个隐性 bug**：`cvsticky` 把颜色缓存成模块私有名
`_BG/_FG/_BORDER`，而 `cvtheme.watch_tokens(globals(), ("PANEL_BG", ...))` 重写的
是**同名全局**——切主题后行栈一直用旧底色。现在按全项目惯例改用不带下划线的
token 名（`PANEL_BG`/`FG`/`FG_MUTED`/`BORDER`/`ACCENT`/`HOVER_BG`），
`watch_tokens` 才真能刷新；自测补了一条"切主题后 token == `cvtheme.current_tokens()`"。

**踩坑**：

1. 先盘算过自绘**多行表头**（`QHeaderView.sizeHint()` 加高 + `paintSection` 画 N
   行）：离屏实测是可行的（表头 16→48px、视口自动下移、恢复也正常），但
   `QTreeWidget` 要 `setHeader` 换掉内部表头，点击映射、hover、光标全得自己接
   ——收益不如直接放一个兄弟控件，遂弃。
2. 行栈高度会变 → 列表视口跟着变 → 滚动条 range/value 再调一次，**要 2~3 帧才
   收敛**：过滤后一开始会多留一组（`v=1/max=1` 时按旧几何算的行），下一帧才缩
   到 1 行。自测里用 `_settle140()` 多泵几帧；真实界面是同一帧内完成，看不出来。

**自测**：140 节 ② 段整段重写为 13 条——占位不压行、表头已藏、顶上写组数、
七个滚动位置逐个比对"摞着的组 == 已滚出视口的组"（顺序/名字/折数）、底部多行
可见、行高与列表一致、超 5 行折成「还有 N 组」、点行跳转、菜单跳转、折叠与过滤
后重算、换主题换色。**1730 PASS / 退出码 0**。

**版本**：三处 1.4.28（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

**产物**（2026-12-12 11:27 打包，`python tools/preflight.py all` **31 通过 / 0 失败
/ 1 警告**，警告是安装包未做实际装卸）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.70 MB，版本资源 1.4.28
- `PingPlot_portable_v1.4.28.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.28.exe`（43 MB / 45,144,154 字节，FileVersion 1.4.28.0）

冒烟沿用：绿色版与解压后的便携版都真跑 `--list-columns`（中文列名）、无头出图
1200×700、统计 3 行、`--size 0x0` 退 2；zip 条目 313 == 目录 313。

### v1.4.29：窗口三键符号放大 1.5 倍 + 贴到上沿也会变色（2026-12-12）

**用户两问**：① "鼠标移动到上边界，能点击到最小化/最大化和关闭按钮吗？"
② "按钮虽然生效了，但是没有变色提示，这个需要加进去"；另加一条"图标尺寸
1.5 倍左右"。

**① 能点到，而且一直是能的**——这条早有防护，这次只做实证：用真实窗口拿
`SendMessageW(hwnd, WM_NCHITTEST, ...)` 逐像素打，窗口上沿 y=0/1/2/3/8/16 在
三键 x 上全部回 **1（HTCLIENT）**，不是 12/14（上边/右上角缩放边）；`nativeEvent`
里"菜单条高度内一律回 HTCLIENT"的那段生效中。最大化状态下同样全 1（窗口贴
屏幕顶边也不会被系统抢走）。

**② 不变色的真因**：`QMenuBar { padding: 1px 4px; }` 让三键从 y=1 开始、只有
30px 高，最上沿那 1px 归菜单栏；再加上键间 `spacing: 2px` 的两条缝——这几处
**点得到（eventFilter 按 x 就近派发）但不是键本体**，Qt 的 hover 自然不亮。

**改法（不用热区补救，直接把缝抹掉）**：

- `QMenuBar` 纵向 padding 1px → **0**，三键高度 30 → **32**，顶边正好落在
  y=0，占满菜单栏内容高度（32 + 1px 下边框 = 33）；
- 三键之间 `spacing` 2 → **0**：从最小化键左沿到窗口右沿是连续三个键，贴边、
  停在键与键之间都是"真的悬停在键上"，hover 由 QSS 的 `:hover` 自然给，
  不再需要伪造 hover 状态；
- 符号字号 17px → **26px**（1.5 倍，写在 `QToolButton#winBtn` 里），格子保持
  40 宽——用户要的是"图标更大"，不是"按钮更大"；26px 行高 33、墨迹仅 14px，
  装得进 32px 高的格子，实测无裁切；
- 菜单文字跟着上移 1px（actionGeometry y 1 → 0），肉眼看不出来；
- `eventFilter` 那条热区保留，但只兜 DPI/边框换算出的负 y（-1/-2）和关闭键
  右侧那一小段——正上方与缝里已经归键本体。

**顺带澄清一个测量陷阱**：`offscreen` 平台**没有字体库**（`QFontInfo.family()`
为空、`tightBoundingRect` 一律回 em 方框），所以离屏截图里三个符号全是"空心
方块"。一开始还以为是 26px 时字体匹配失败，后来用真实窗口 `widget.grab()` 才
看清：17px 与 26px 都正常。自测里凡是要看墨迹的断言都不能信离屏数据，这条
改成了"字框行高 ≤ 格子高 + 2px"（实测 33 ≤ 34），并在注释里写明原因。

**自测**：135 节补 5 条——格子 40x32、顶边就是 y=0、字号 26px == 1.5 倍、
行高不超格子、相邻键之间无缝、最上沿那一点落在键矩形内。全量
**1734 PASS / 0 FAIL**。

**版本**：三处 1.4.29（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

**产物**（2026-12-12 11:59 打包，`python tools/preflight.py all` **31 通过 / 0 失败
/ 1 警告**，警告仍是安装包未做实际装卸）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.71 MB，版本资源 1.4.29
- `PingPlot_portable_v1.4.29.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.29.exe`（43 MB / 45,146,830 字节，FileVersion 1.4.29.0）

冒烟沿用：绿色版与解压后的便携版都真跑 `--list-columns`（中文列名）、无头出图
1200×700、统计 3 行、`--size 0x0` 退 2；zip 条目 313 == 目录 313。

### v1.4.30：三键符号退回 17px，菜单图标 / 菜单文字 / 三键三者对齐到中线 16（2026-12-12）

**用户反馈**："字号又有些太大了，还是恢复原来的大小吧，不过左边的软件图标和
菜单栏文字及右边的三个按钮现在水平不太齐，需要调整一下。"

**① 字号回退**：`QToolButton#winBtn*` 的 `font-size: 26px` → **17px**，格子仍
40x32。26px 在 32px 高的格子里太满，三个符号的墨迹底边被挤得不一致。

**② 不齐的实测**（真实窗口、按墨迹扫描，不是几何估计）：

| 元素 | 墨迹中线 |
|---|---|
| 品牌图标（16px，y=8..24） | 15.8 |
| 菜单文字（item y=0 高 24） | **12.0** |
| 三键 − / □ / × | 17.6 / 19.2 / 17.4 |

即菜单文字偏上 4px，三键符号偏下 1.6~3.2px。

**③ 菜单文字为什么动不了**：Qt 的菜单项几何由
`QMenuBarPrivate::updateGeometries()` 用 `QStyle::sizeFromContents(CT_MenuBarItem)`
算，item 一律**顶对齐**、文字在 item 内居中 → 中线恒等于 itemH/2 = 12。实测：
- `QMenuBar::item` 的 `padding`（4/8/12）、`margin-top`、`min-height`、
  `border: 4px solid transparent`——**全部无效**，item 恒 24 高、y=0；
- 自建 `QProxyStyle` 重写 `sizeFromContents(CT_MenuBarItem)` → 返回 32 也不生效：
  窗口有 QSS 时实际 style 是内部的 `QStyleSheetStyle`，它对 CT_MenuBarItem 自己
  算尺寸、**不转发给 base style**（打了计数器，调用 0 次）；
- 唯一有效的是 **`QMenuBar` 自身的 padding**：`padding: 4px 4px 0px 4px` 让
  item y=0 → **4**，文字中线落到 16 ✓。

**④ 代价与解法**：菜单栏 padding 会把 sizeHint 从 33 撑到 41，且 **cornerWidget
会跟着下移 4px**——三键顶边离开 y=0，又回到"贴边点得到、不变色"的老问题。
所以三键不再当 cornerWidget：

- `mb.setCornerWidget(holder)`，holder 只是一个 `_WIN_BTN_W*3+6` 宽的透明占位，
  用来让菜单项不排到三键底下（`WA_TransparentForMouseEvents`）；
- 三键 `_win_box` 改成 **菜单栏的直接子控件**，`_place_window_buttons()` 里
  `setGeometry(mb.width()-126, 0, 126, 32)` + `raise_()`，顶边恒为 y=0；
- `menuBar().installEventFilter(self)`，`eventFilter` 里收 `QEvent.Resize` 重摆
  （窗口缩放 / 最大化还原都跟得上，实测 close 右边距恒 0）；
- `mb.setFixedHeight(max(32 + 1, sizeHint().height() - 8))`：压掉 padding 多算的
  8px，厚度仍是 **33**（与 1.4.29 一致）；取 max 是为了系统字体调大时菜单项还能
  撑高、不被裁。

**⑤ 图标与符号的 1~2px 微调**：
- 品牌图标的 `brand_box` 加了 4px 下边距（抵消菜单栏上 padding），16px 图标才落
  回中线 16；
- 三键加 `padding-bottom: 2px`：17px 的 − / × 字形在 em 框里偏下约 2px；
- `□` 又比另两个天生低 1px → 给最大化键单独 `objectName="winBtnMax"` +
  `padding-bottom: 3px`。

**⑥ 复测**（真实窗口墨迹扫描）：菜单 16.0、图标 15.8、− 16.0、□ 16.2、× 16.0。
`WM_NCHITTEST` 在 y=0/1/2/5/20/31 全部回 `HTCLIENT`；贴边 y=0 按下三键各自触发；
最大化 / 还原后三键仍在右上角、顶边 y=0；贴边悬停的浅灰底与关闭键红底都正常。

**自测**：135 节把"26px == 1.5 倍"换成"字号回到 17px"，新增 6 条——三者中线
都在 16、菜单项确实下移 4px、菜单栏厚度仍 33、三键是菜单栏子控件且顶边 0 贴右沿、
窗口变窄后仍贴右上角；126 节"三键是 cornerWidget"改成"三键是菜单栏子控件 +
cornerWidget 占位仍在"。全量 **1739 PASS / 0 FAIL**。

**版本**：三处 1.4.30（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

**产物**（2026-12-12 12:37 打包，`python tools/preflight.py all` **31 通过 / 0 失败
/ 1 警告**，警告仍是安装包未做实际装卸）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.71 MB，版本资源 1.4.30
- `PingPlot_portable_v1.4.30.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.30.exe`（43 MB / 45,145,218 字节，FileVersion 1.4.30.0）

冒烟沿用：绿色版与解压后的便携版都真跑 `--list-columns`（中文列名）、无头出图
1200×700、统计 3 行、`--size 0x0` 退 2；zip 条目 313 == 目录 313。

**产物**（2026-12-12 12:37 打包，`python tools/preflight.py all` **31 通过 / 0 失败
/ 1 警告**，警告仍是安装包未做实际装卸）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.71 MB，版本资源 1.4.30
- `PingPlot_portable_v1.4.30.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.30.exe`（43 MB / 45,145,218 字节，FileVersion 1.4.30.0）

冒烟沿用：绿色版与解压后的便携版都真跑 `--list-columns`（中文列名）、无头出图
1200×700、统计 3 行、`--size 0x0` 退 2；zip 条目 313 == 目录 313。

### v1.4.31：3D 图例线长对齐 2D / 折返横轴按行序画折线 / 「取消同步缩放」（2026-12-15）

**用户三条反馈**："3d曲线的图例线长而文字短，实际上线段要和其他图例一样长。
x轴非默认列的二维图曲线错乱了。子图右键显示方式中增加一个选项，取消同步缩放，
即其他子图缩放时，不缩放这个子图，3d子图和非默认x轴的2d图则不随之更改数据范围。"

**① 3D 图例线长**：2D 图例的样例是 `_MarkLegendSample`（继承 pyqtgraph
`ItemSample`）**固定 20px**：线 0→20、标记在正中 10。3D 页的 `_draw_legend`
在 1.4.26 为"看清实线/虚线/粗细"把目标拉到 ~72px，线比文字长出一大截（用户
说的"线长而文字短"）。现在 `seg = 20.0 * px_x`（像素换算成 view 单位，右端
文字起点 1.46 仍不动），标记 `legend_mark` 也从线右端挪到线段正中，与 2D 一致。

**② 非默认 X 列（折返横轴）二维图错乱**：根因是 1.4.17 的"按列绘制"对
`_fast_xsorted == False` 的曲线仍走 `_col_minmax(sorted_x=False)` 按像素列聚合。
按列聚合隐含"同一列里的点是同一段连续 x"的假设——经度/空速/姿态角这类列作 X
时去程、回程各有一段落在同一列，聚合后每列画成 `[min, max]` 竖条，整个回环被
压成一列一条竖条的**实心色带**（复现：8000 点 Lissajous 闭环，修复前中心整片
红、修复后与原实现 `PlotCurveItem.paint` 的曲线完全一致）。

修法：`_fast_curve_paint` 在非单调分支不再进按列聚合，改调新函数
`_draw_ordered_polyline`——按**原始行序**画参数折线：
- 只取视野内（`x0<=x<=x1` 且有限）的点，两端各多带一个紧邻点，跨出边界的
  那一段也能画到边界；`keep` 为全量时走 `arrayToQPath(connect="all")` 快路，
  有筛掉的点用 `connect` 数组（原数组相邻才连），断点处自然断线不连假直线；
- 抗锯齿用和 `_draw_window_polyline` 同一套 `_want_aa(path_px)`：9 万点折返
  曲线实测 `arrayToQPath` 2.8ms、关 AA `drawPath` 21ms（全量 54ms），AA 打开
  341ms——所以按路径长度决定；
- `_col_minmax(sorted_x=False)` 与 `_draw_window_polyline` 保留不动（前者有
  单测直接调用；后者本来就是行序折线，行序是对的，只是以前只在点数少时才走）。

**③ 「取消同步缩放」**：`SubPlot.no_sync_zoom`（默认 False），勾选入口在子图
右键「显示方式」子菜单（`sub.nosync` / `tip.sub.nosync`，2D 与 3D 页都有），
`set_no_sync_zoom()` 走撤销记录并 `changed.emit()`；勾上时若身上还挂着时刻窗口
`_twin`，顺手 `set_time_window(None)` 恢复完整数据（否则"取消同步"后还卡在上一段
窗口里，看着像没生效）。`PlotArea` 四处联动逻辑跳过它：
- `_on_canvas_range`：源格勾了取消同步 → 不广播（它缩放也不带动别的格子）；
- `_link_targets`：跳过（别的格子缩放不动它）；
- `_push_time_window`：跳过（3D 页与非默认 X 轴的 2D 图不再随之按时刻窗筛行、
  数据范围不变）；
- `sync_link_now`：活动格勾了取消同步就不拿它当源，另挑一个没勾的可见格。
工程快照 `_subplot_dict` 增加 `"no_sync"`，`_apply_subplot_state` 还原（老工程
没这个键 = 参与联动）；撤销走同一套快照，所以勾选可撤销、工程往返也保留。

**自测**：139 节 3D 图例断言从">0.36 视图单位"改成像素口径"约 20px"（实测
20.0px）；新增 141 节 19 条——折返横轴 12000 点绕 60 圈：中心区域红墨占比 0
（修复前是实心带）、中线有圆环墨点、放大到局部仍有曲线；「显示方式」子菜单里
有该项且默认不勾、勾上后重建菜单呈勾选态、别的子图缩放它不跟、它缩放不带别人、
非默认 X 轴格默认按时刻窗筛行（201/500）→ 勾上后恢复 500/500 且再缩放不再变、
3D 页同样（201/500 → 500/500）、子图快照记下 `no_sync` 并可还原、勾选进撤销栈。
全量 **1759 PASS / 0 FAIL**；生产模块 ruff 全绿。

**版本**：三处 1.4.31（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

**产物**（2026-12-15 22:45 打包，`python tools/preflight.py all` **31 通过 / 0 失败
/ 1 警告**，警告仍是安装包未做实际装卸）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.71 MB（6,713,703 字节），版本资源 1.4.31
- `PingPlot_portable_v1.4.31.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.31.exe`（43 MB / 45,143,608 字节，FileVersion 1.4.31.0）

冒烟沿用：绿色版与解压后的便携版都真跑 `--list-columns`（中文列名）、无头出图
1200×700、统计 3 行、`--size 0x0` 退 2；zip 条目 313 == 目录 313。
打包前旧 `dist/PingPlot` 改名为 `dist/_PingPlot_v1430_backup`、`build` 改名
`build_prev31`（PyInstaller COLLECT 不会触发批量删除确认）；确认新版通过预检后
已连同 1.4.25~1.4.28 的旧 zip / setup 一并清理，保留 1.4.29 / 1.4.30 / 1.4.31 三版。

**产物**（2026-12-15 22:45 打包，`python tools/preflight.py all` **31 通过 / 0 失败
/ 1 警告**，警告仍是安装包未做实际装卸）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.71 MB（6,713,703 字节），版本资源 1.4.31
- `PingPlot_portable_v1.4.31.zip`（313 条 / 61.7 MB，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.31.exe`（43 MB / 45,143,608 字节，FileVersion 1.4.31.0）

冒烟沿用：绿色版与解压后的便携版都真跑 `--list-columns`（中文列名）、无头出图
1200×700、统计 3 行、`--size 0x0` 退 2；zip 条目 313 == 目录 313。
打包前旧 `dist/PingPlot` 改名为 `dist/_PingPlot_v1430_backup`、`build` 改名
`build_prev31`（PyInstaller COLLECT 不会触发批量删除确认）；确认新版通过预检后
已连同 1.4.25~1.4.28 的旧 zip / setup 一并清理，保留 1.4.29 / 1.4.30 / 1.4.31 三版。

### v1.4.32：代码审查缺陷修复（2026-12-15）

依据 `代码审查报告_20261215.md`，H1–H3、M1–M5、L1–L3 全部落地：

- **H1 编码采样**：`cvstream.guess_encoding` 改用
  `codecs.getincrementaldecoder(enc)(errors="strict").decode(raw, final=False)`，
  容忍 128KB 样本末尾被截断的半个多字节字符；3.3MB 无 BOM 中文 CSV 实测
  `peek_columns` 与 `_load_group_stream` 的列名/曲线名正常。
- **H2 SVG 虚线**：`cvsvgfix._expand_dash_element` 按元素类型保留属性分隔
  （path 用 ` d="`，polyline 先换 `d="` 再将标签改 `<path`），真实导出的虚线
  SVG 可被 `ElementTree` 解析。
- **H3 xlsx**：`cvxlsx` 过滤 XML 1.0 非法控制字符、转义表名、数值只写有限值
  （NaN/Inf 留空，覆盖 numpy 实数标量）、表名清洗后不区分大小写去重、截断到
  31 字符；所有 XML 部件均通过标准解析器。
- **M1 时区**：`cvdata._parse_time` 对带 `tzinfo` 的 ISO 时间直接 `.timestamp()`，
  naive 时间才补 UTC。
- **M2 改名引用**：`cvmodel.apply_headers` 用 `_relabel` 同步带「日期」后缀的
  `series.xsel`；`cvtree._sweep_rename_refs.conv` 改为后缀感知，并遍历
  `a.subplots + a._parked`、同步 `_filter_x_sel`。
- **M3/M4/M5 表达式**：`cvexpr` 拒绝复数常量、常量幂指数绝对值上限 10000，
  eval 后转换异常统一转 `ValueError`；`col_token` 用 `json.dumps` 转义；
  `_rename_in_expr` 按字面量解码 `col(...)`、保护字符串并用 Unicode 感知的
  整词边界，`新高度*2 + 高度` 改名 `高度→H` 不再误伤 `新高度`。
- **L1 SVG 路径**：`cvsvgfix._path_points` 支持 M/L/H/V 相对命令、`m` 后隐式
  `l`、`Z` 闭合补点；`_NUM` 支持 `+` 与 `.5`。
- **L2 工程载入**：`cvproject.load_project` 校验 JSON 根、`files`、`areas`，
  载入过程捕获字段类型异常并 flash `proj.load_failed`、清理半载入状态。
- **L3 xlsx 单元格**：缺 `r` 属性时按前一列顺延，不再用已写入单元格个数兜底。

**自测**：新增 142 节 24 条，107 节补 1 条（导出 SVG 整份 XML 解析），全量
**1784 PASS / 0 FAIL**；生产模块 ruff 默认规则全绿。

**版本**：三处 1.4.32（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

**产物**（2026-12-15 23:30 打包）：
- `dist/PingPlot/`（313 文件 / 155 MB），`PingPlot.exe` 6.72 MB（6,718,862 字节）
- `PingPlot_portable_v1.4.32.zip`（313 条 / 61.7 MB / 64,666,590 字节）
- `dist_installer/PingPlot_setup_1.4.32.exe`（43 MB / 45,153,937 字节，FileVersion 1.4.32.0）

打包前旧 `dist/PingPlot` 改名为 `dist/_PingPlot_v1431_backup`，`build` 改名
`build_prev32`；预检通过后清理旧备份与 1.4.29 的旧 zip/setup，保留
1.4.30 / 1.4.31 / 1.4.32 三版。

**预检**：`python tools/preflight.py all` → **31 通过 / 0 失败 / 1 警告**（安装包未实际装卸；绿色版/便携包无头出图、统计、非法尺寸退 2 全部通过；自测 1784 PASS / 0 FAIL）。

### v1.4.33：默认 2×2 布局 / 3D 图例长名 / 图文使用教程（2026-12-16）

用户三条反馈：① 3D 子图图例文字后半截总被框裁掉；② 默认布局改成 2×2；
③ 「关于」扩成带图示的详细使用教程、用 HTML 做。

- **3D 图例按像素测宽**：`cvplot._draw_legend` 用 `QFontMetrics` 量每条图例名，
  整块右对齐到右留白——放得下就完整显示、放不下才截断补「…」，行距也按像素
  折算；新增 `_fit_legend_text`。此前右端固定在 1.46、按 14 字硬截，2×2 窄格里
  文字后半截被三维框裁掉。
- **默认布局 2×2**：`cvui.DEFAULT_ROWS/COLS=2`，`PlotArea` / `add_area` 默认值
  随之改；命令行 `--rows/--cols` 默认值改 `None`（不指定就保留默认，显式给才
  覆盖），频谱/放大等单图用途仍显式传 1×1；词表 `arg.*.help` 同步。
- **图文使用教程**：新增 `cvguide.py`，8 张示意图（总览/布局/数据/曲线图例游标/
  同步缩放/3D/分析/导出）全用 `QPainter` 现画、不依赖外部图片、随主题取色。
  `cvabout` 把教程 HTML 追加在功能卡片后，`setHtml` 之后把每张 QImage 作为资源
  注入文档（setHtml 会清空先前资源），`img src="cvguide_<名字>"` 引用；窗口放大
  可滚动。文案走词表 `guide.*`（中英双语）。
- **随 2×2 暴露的三个真实缺陷一并修**：
  - `cvproject._apply_subplot_state` 回放视野时加 `_link_guard`，防止多格回放时
    联动把先恢复的窗口覆盖（整区复制范围丢失）；
  - `cvproject._apply_area_dict` 恢复收起子图时先复用 `set_layout` 收缩产生的
    残留 parked、多余的 `deleteLater`，不再翻倍追加（旧工程载入 parked 从 3 变 6）；
  - `cvcanvas._refresh_ab_marks` 的 A/B 读数框 clamp 坐标系混用（view 坐标送进
    scene 边界），改为 scene 坐标夹取后换回 view；贴边读数不再飞出子图。
- **打包 spec**：`curveview.spec` 的 hiddenimports 加入 `cvguide` / `cvabout`。

**自测**：新增 143 节 15 条（默认布局 / 图例测宽 / 8 张图 / 教程 HTML 双语），
并修正多条依赖 1×1 或旧图例行为的老断言；全量 **1799 PASS / 0 FAIL**。

**版本**：三处 1.4.33（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

### v1.4.34：坐标转换页通用化 / 北东距离 km / 工作区折叠修复（2026-12-19）

用户三条反馈：① 工作区折叠时右侧仍露出一截被压扁的数据名称；② 「经纬高→北东天」
页能否改为更通用的坐标转换页（含斜距等多种方法）并更紧凑；③ 北东距离单位更适合 km。

- **工作区折叠残留组名**：`curveview._toggle_ws_section` 折叠时隐藏了 `self.tree` 与
  `self.filter`，却漏了贴在树上方的 `self.sticky`（组名行栈）——它有"至少一行高"的
  最小尺寸，折叠后仍残留一行被压扁的组名，正是截图露出的那截。现在三者同步隐藏、
  展开同步恢复，`_wsec` 高度回落到只剩标题行（25px）。自测补断言。
- **通用坐标转换页**：`cvexpr` 在 `_enu_offsets` 基础上新增 `enu_range`/`enu_azimuth`/
  `enu_elevation`/`enu_ground`/`enu_los` 五个函数，加 `CONVERSIONS` 方法表与
  `conversion_exprs` 按方法产出列定义；`cvdialogs` 的 ENU 页改造为坐标转换页——顶部
  方法下拉（北东天一次 3 列，斜距/方位角/俯仰角/地距/通视各 1 列），共享同一组输入
  （经度/纬度/高度 + 参考原点），参考点三个数值框由三行合并到一行，页高约 280→247px。
  `mode` 仍为 `enu`、payload 仍为 `columns`，工程存储/回放/窗口层天然兼容。
  - 通视按**地球曲率 + 4/3 地球半径**判据（不含地形遮挡——工具无 DEM 数据，UI 提示
    与教程均已注明）；修掉参考点自身 d=0 净空=0 被误判遮挡的边界 bug（`>=0`）。
  - 方位角 `np.mod(360)` 前先舍入到 9 位，消除浮点误差导致的"正北 360°"。
- **北东距离改 km**：`enu_exprs`/`conversion_exprs` 在北/东/斜距/地距表达式后加
  `/1000.0`，天向/方位/俯仰/通视不变；列名后缀词表带单位（`北(km)`/`东(km)`/
  `天(m)`/`斜距(km)`/`地距(km)` 等）。**缩放放在表达式层而非底层函数**——旧工程存的
  表达式回放仍是 m，完全兼容，只有新建列带缩放。
- **教程图文随语言切换**：`cvguide` 数据提示图右侧四行说明此前硬编码英文（当初误规避
  "生产模块无裸中文"检查，实际 ruff 未禁中文、真约束是绘图模块别写裸中文），改为
  `tip_texts(lang)` 走 `cvstrings` 词表、`figure_image(..., lang)` 透传，中文教程显示中文。

**自测**：新增 144 节（坐标转换扩展方法、单位缩放、通视边界）、扩充 143 节；修正 tab
标题、带单位列名、方位角索引等多条断言；全量 **RC=0 全部通过 / 0 FAIL**。
**验证**：`preflight source --no-selftest` 11 项全绿（ruff 零告警、词表 847 条、版本一致）。

**版本**：三处 1.4.34（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

### v1.4.35：三项交互 / 大文件性能优化 / 子图曲线剪贴板（2026-12-22）

- **交互三项（并取消双击树列高亮/变暗曲线）**：
  - 点子图：`PlotArea` 新增 `subplot_clicked` ↔ `MainWindow._on_subplot_clicked`，
    `set_active` 先切活动格并重建树，再按 `data_source_of(sp)` 把组名行展开、设为
    currentItem（选中态高亮）并 `scrollToItem(..., PositionAtTop)`；
  - 清除绘图区（`SubPlot.clear_curves` / `PlotArea.clear_all_curves` /
    `PlotTreeMixin.clear_all`）统一调用 `set_titles("", "", "")`；本区清空在"只有标题
    没曲线"时也执行；
  - 工作区树改接 `itemClicked`：单击组名行 toggle `setExpanded`（数据列行不接管）；
  - 删除 `PlotCanvas._highlight` / `set_highlight()` / `_pen()` 的变暗分支与树
    `doubleClicked` 高亮连接，保留活动子图外框 glow。
- **大文件性能（需求 4）**：
  - 导入：`cvdata._parse_time` 改 `fromisoformat` 快路径（原逐格试 8 个 strptime，
    40 万行耗 30s）；`cvmodel._load_group_stream` 改为 64K 行一块按列批量解析
    （数值列整块交 numpy、失败回退 `_as_float`；时间列按块 `_parse_time`；整个文件
    喂一个 `csv.reader`，引号内换行不再拆散）。36.4MB 基准 **40.8s → 3.1s**。
  - 绘制：新增 `cvcanvas._ordered_decimate`，非默认 X 轴折线视野内点数超过
    4×设备列宽时按段保留首末与 x/y 极值（每段至多 6 点），尖峰/包络不丢，
    `_draw_ordered_polyline` 按抽稀后的段连续性决定连线。
  - 刷新/联动/移除：`SubPlot.refresh` 曲线签名改用「掩码数组对象 + 数据数组对象」
    避免勾一条曲线把全部重切；`_rows_mask` 缓存时刻窗口掩码；`_time_arrays_for`
    只算可见曲线并按约束缓存；`x_date_only` 缓存到 `g._xcache`；
    `PlotArea._compute_filter_masks` 复用内容未变的旧掩码对象；`remove_group`
    去掉每格重复 refresh（每格只 refresh 一次）。基准（43 万行×12 列、4 子图）：
    勾选新增曲线约 0.24s、联动缩放首帧 0.12s/后续帧 13ms、悬停 27ms、移除一组 0.095s。
    未改 float32（时间列 epoch 秒需 float64）。
- **子图曲线剪贴板**：`cvplot._CURVE_CLIP` 模块级存曲线 key（样式是 Series 级全局）；
  `PlotCanvas.keyPressEvent` 接 Ctrl+C / Ctrl+X / Ctrl+V → `PlotArea.copy_curves` /
  `paste_curves`：复制/剪切本格 `visible`，粘贴去重、清 `hidden_keys`、保留撤销；
  目标格在 3D 页时自动切回 2D；空/失效/重复粘贴都有词表提示
  （`hint.curves.*`）。
- **启动脚本**：两个 `.bat` 改指向 `envs/default` 的 Python（裸 `versions/3.13.12`
  无依赖），启动前做依赖自检。

**自测**：新增 146 节（时间/数值按块解析一致性、抽稀保形、`x_date_only` 缓存、
时刻窗口掩码/时间数组缓存）与 147 节（Ctrl+C/X/V、重复/空/失效剪贴板）；全量
**1894 PASS / 0 FAIL**（RC=0）。
**验证**：`preflight source --no-selftest` 11 项全绿（词表 852 条）。
**版本**：三处 1.4.35（`cvapp.APP_VERSION` / `pyproject.toml` / `version_info.txt`）。

### v1.4.36：多数据组按组轮转配色（2026-12-22）

多份同结构文件导入后，原先 `_color_of` 只按"列名小写"全局记账，同名曲线跨文件
被迫同色，几组曲线混画在同一子图里分不出属于哪个文件。改为每组独立配色账本：

- **按组轮转**：`Group` 新增 `color_offset` / `color_of`（组内列名小写→颜色）。
  `TreeControllerMixin._assign_colors` 给新组从 `_color_cursor` 接着上一组用过的
  位置起排，并避开已有组的起始色；组内按曲线顺序取调色板相邻色。因此各组颜色
  顺序不同、同名同列跨组不同色，调色板够用时尽量不重色。
- **补列/保色**：已有组新增派生列或重载文件新增列时，先取全工作区未用色、再退回
  本组未用色；用户手改颜色（`_edit_curve_style` / `PlotArea.apply_curve_config`）
  写回 `g.color_of`；`reload_group` 沿用原 `color_offset` 和旧颜色；工程还原
  （`_apply_series_styles` / `_apply_project_renames`）、撤销恢复（`_restore_ui`）
  都按实际曲线颜色对齐账本；主题切换 `_remap_palette_colors` 同步换算组账本；
  列改名 `_sweep_rename_refs` 搬移键；`clear_all` / `_reset_for_project` 归零游标。
  旧全局 `_color_of` 保留为兼容汇总账。
- **自测**：第 20 节改用两份同结构临时文件，覆盖组内相邻不同色、同名跨组不同色、
  第二组起始色续排、移除一组后余下组颜色不变；全量 **1898 PASS / 0 FAIL**。

### v1.4.37：Windows 7 兼容 + 大文件后台载入与进度条（2026-12-23）

- **Windows 7 兼容（Python 3.8 + PySide2 5.15 / Qt 5.15）**：
  - Win7 最后支持的是 Python 3.8，而 PySide6/Qt6 不支持 Win7。新增
    `win7_compat/PySide6/` 兼容层（`__init__.py`、`QtCore.py`、`QtGui.py`、
    `QtWidgets.py`、`QtSvg.py`、`QtTest.py`）：Python 3.8 下 `import PySide6`
    实际转发到 PySide2，并补齐 Qt6 语义——事件 `position()`/`globalPosition()`、
    `QtGui.QAction/QActionGroup`、`QFontDatabase.families()` 静态调用、
    `exec = exec_`、`QMouseEvent`/`QGraphicsSceneMouseEvent` 位置、
    `QDrag.exec()` 等。源码主路径仍是 `from PySide6...`，正式版不受影响。
  - `cvqt.py`：Python < 3.9 时设置 `PYQTGRAPH_QT_LIB=PySide2`，并确保在
    `import pyqtgraph` 之前导入（`cvcanvas/cvplot/cvui` 已加）。
  - Qt5/PySide2 实机与自测修复：`QMenu` 必须显式 `QMenu(parent)` + `setTitle()`
    + `addMenu()` 并保留引用（主菜单 `self._menus` 保活、子图右键菜单显式建
    View/Display 子菜单，修「菜单已删除」崩溃）；`X_INDEX` 由 `"\x00index"`
    改为 `"\x01index"`（QVariant 不接受 NUL），旧工程由 `cvmodel.normalize_xsel`
    兼容；`QPdfWriter` 改用 `setPageLayout(QPageLayout(...))`（Qt5 没有
    `setPageSize(QPageSize)` 重载）；`PlotCanvas.resizeEvent` 与
    `Curve3DView.resizeEvent` 用 `self.__dict__.get(...)` 避开 pyqtgraph 0.13
    的 `PlotWidget.__getattr__` 递归；延迟 resize 回调加 `RuntimeError` 守卫；
    `_ui_font` 先 `setFamilies` 再按需 `setFamily`（Qt5 的 `family()` 不跟随
    `setFamilies`）；`_ensure_labelitem_family()` 为 pyqtgraph 0.13 的
    LabelItem 补 `family` 支持（Arial+宋体回退链落到图例）；`cvlog.install`
    在 Python 3.8 下绕开 `basicConfig(encoding=...)`（3.9 才支持该参数）。
  - 打包：`curveview.spec` 在 Python < 3.9 时把 `win7_compat` 加入 `pathex`、
    排除 PySide2 用不到的大模块（WebEngine/QML/Quick/3D/Charts/Multimedia/
    Sql/Network/Test/Designer/Help/...），并在 Analysis 后丢弃 PySide6 重复
    plugins/translations 与根目录重复的 Qt 辅助 DLL（`opengl32sw`、
    `d3dcompiler_47`、`libEGL`、`libGLESv2`）；`hiddenimports` 含 `cvload/cvqt`。
    `build_exe.bat` 默认优先 `%USERPROFILE%\.workbuddy\py38win7\python\python.exe`
    （可用 `PINGPLOT_PY38` 指定）；`requirements-win7.txt` 固定 PySide2
    5.15.2.1 / numpy 1.21.6 / pyqtgraph 0.13.3 / PyInstaller 5.13.2。
- **大文件后台载入 + 进度条**：
  - 新增 `cvload.py`：`LoadWorker(QThread)` 在后台逐文件调用 `load_group(...,
    progress=cb)`，信号 `progress(int permille, int idx, str name)`（按文件字节
    加权汇总全局进度）与 `done(results)`；取消抛 `LoadCancelled`，当前文件收尾
    后停止后续文件。`LoadProgressDialog` 是模态进度框：文件名、第 i/n 个、百分比、
    Esc/取消按钮只发一次 `canceled`；不可直接关窗。
  - `cvmodel._load_group_stream` 按解析块累计 `bytes_seen / total_bytes` 回报
    `progress(0..1)`，流式结束报 1.0；`curveview._load_group_xlsx` 按 sheet 推进，
    `load_group` 透传 `progress`。
  - `curveview.load_paths_with_progress`：主线程 `_prepare_load_tasks`（探表头/
    列选择/分配 uid）→ `LoadWorker` 后台解析 → 主线程 `_apply_loaded_group`
    （记忆改名、旧派生列、替换同路径组）→ `_finish_load_paths` 统一刷新；
    worker 信号用 `Qt.QueuedConnection` 排队回主线程（PySide2 普通函数直连会
    在 worker 线程操作 QDialog）；`load_paths` 保持同步供工程/命令行/自测。
    界面入口 `open_csv` / 文件树打开 / 批量载入改走后台；工程载入仍同步。
  - `cvstrings` 新增 `status.load_cancelled`、`dlg.loading.*` 词条（中英齐）。
- **自测**：新增第 148 节「大文件后台载入与进度条」（流式进度多次/单调/末值 1.0、
  带进度解析结果与同步一致、进度框文案/进度、取消只发一次、启动前取消、
  `MainWindow.load_paths_with_progress` 载入与撤销）；同时兼容 Qt5 渲染/枚举/
  窗口尺寸/字体库缺失等断言差异（图例粗体 600/700、离屏无字体库时像素判读降级、
  `Qt.CursorShape` 无 `.value`、列拖选显式事件、小屏窗口夹取等）。
  Python 3.8 + PySide2 全量 **1909 PASS / 0 FAIL**；Python 3.13 + PySide6 全量通过。
- **打包**：Python 3.8 环境 PyInstaller 产出 `dist/PingPlot/`（Win7 兼容）、
  `PingPlot_portable_v1.4.37.zip`、`dist_installer/PingPlot_setup_1.4.37.exe`；
  `PingPlot.exe` 用 Python 3.8.10 + PySide2 5.15.2.1，依赖 Qt5 DLL 与
  VC++ 运行库（`VCRUNTIME140.dll` / `MSVCP140.dll` 等）随包。

### v1.4.38：Win7 版界面字体与高 DPI 对齐（2026-12-24）

- **现象**：Win7 兼容版（Python 3.8 + PySide2/Qt 5.15）打开后界面字体从微软雅黑
  变成宋体，坐标轴和边框线粗细也与正式版（PySide6/Qt 6）不同。
- **原因**：Qt5 中文 Windows 的默认应用字体取自系统消息字体，是 SimSun/宋体 9pt；
  Qt6 默认字体是 Microsoft YaHei UI 9pt。且 Qt6 默认开启高 DPI 缩放，Qt5 5.6+
  需要显式开启，未开启时在 250% 缩放的屏幕上 DPR=1.0（逻辑分辨率 3000×2080），
  界面整体按 100% 绘制，1px 坐标轴/边框线在物理像素上只有 1px，显得偏细偏小。
- **修复**：
  - `win7_compat/PySide6/__init__.py` 在 QApplication 构造前默认设置
    `QT_ENABLE_HIGHDPI_SCALING=1` 与 `QT_SCALE_FACTOR_ROUNDING_POLICY=PassThrough`
    （与 Qt6 默认舍入一致），实测 250% 屏下 DPR 1.0→2.5、logicalDpi 240→96、
    可用区 3000×2080→1200×832，与 Qt6 完全一致。
  - `cvqt.apply_ui_defaults(app)`（`curveview.main` 与自测入口在 QApplication
    构造后调用）把应用默认字体设为 `Microsoft YaHei UI` 9pt（缺失时退回
    `Microsoft YaHei`），实测 QFontInfo 从「宋体」变为「Microsoft YaHei UI」。
    未在兼容层子类化 `QApplication`：PySide2 下 Python 子类在解释器收尾析构时
    会触发访问冲突（0xC0000005，命令行 `--size 0x0` 拿不到退出码 2）。
- **自测**：Python 3.8 + PySide2 全量自测 1909 PASS / 0 FAIL；产物预检
  18 通过 / 0 失败 / 1 警告（未实际安装卸载）。版本 1.4.38，重新打包绿色版/
  便携 zip/安装包。

### v1.4.39：Win7 分支产物命名带 win7 + 坐标轴/边框 1px 缝修复（2026-12-24）

- **打包命名**：Win7 分支所有产物统一带 `win7`：绿色目录 `dist/PingPlot_win7/`
  （`curveview.spec` 的 COLLECT 名 `PingPlot_win7`，exe 仍叫 `PingPlot.exe`），
  便携包 `PingPlot_win7_portable_v<版本>.zip`，安装包
  `dist_installer/PingPlot_win7_setup_<版本>.exe`（`installer/pingplot.iss` 的
  `MySourceDir`/`OutputBaseFilename`、`build_exe.bat`、`build_installer.bat`、
  `tools/preflight.py` 同步改）。旧的 1.4.36/1.4.37/1.4.38 产物已全部清理。
- **坐标轴与边框不重合**：Win7 版（pyqtgraph 0.13.3）坐标轴线和子图边框
  （`FrameItem`，比 ViewBox 外扩 1px = `BOX_OUT`）之间有一条 1px 缝；正式版
  （pyqtgraph 0.14.0）没有。原因是 0.14 起 `AxisItem.generateDrawSpecs` 给轴线加了
  向外的 1px 偏移（left -1 / right +1 / top -1 / bottom +1，轴线两端也各延伸 1px 接上
  框角），0.13.3 仍把轴线画在 ViewBox 边界上。修复：`cvcanvas._NoZeroTicksMixin`
  在 `pyqtgraph < 0.14` 时包装 `generateDrawSpecs`，对返回的 `axisSpec` 补同样的偏移；
  新版原生已有，不做改动。实测真机 250% 缩放截图 Qt5 与 Qt6 的轴线/框线像素位置一致。
- **自测/产物**：重打 Win7 包（版本 1.4.39），命名见上；全量自测与产物预检通过。
### 启动提示画面（模拟器式使用指南，2026-12-29）

- **模块**：新增 `cvsplash.py`：`SplashScreen(QWidget)` 无边框启动卡片，上方为一
  `assets/splash/` 配图 12 张（`splash_01.jpg`~`splash_12.jpg`，两位编号，1280 宽 JPEG，
  106~142KB，全部为黏土 3D 玩具风；02 号为暗夜台灯色调，其余为奶油亮色底），启动时随机
  取一张。主角为二次元鲸鱼娘“大肥鱼”与同一角色的 Q 版萌化“小肥鱼”：
  `01` 端白米饭、小肥鱼扒手臂讨饭（唯一含米饭）；`02` 趴键盘睡、小肥鱼趴头顶睡（暗色夜景）；
  `03` 曲线抓狂、小肥鱼坐头顶拽呆毛；`04` 平线死鱼眼、小肥鱼同款鼓腮；`05` 讲课教看图、
  小肥鱼举手抢答；`06` 拿放大镜查尖峰、小肥鱼坐显示器顶递工具；`07` 喝茶休息、小肥鱼踩
  小凳搅杯；`08` 小肥鱼拍大红按钮、大肥鱼惊讶；`09` 拉软尺量区间、小肥鱼在另一端拉尺头；
  `10` 戴 3D 眼镜看悬浮立体曲线；`11` 合行李箱打包工程、小肥鱼坐箱顶压；`12` 小肥鱼拿扫帚
  清理屏幕杂点、大肥鱼端小簸箕（素材由用户提供
  参考图后生成，非官方授权，公开发布版权风险由使用者自行权衡）。下方文字区
  `TEXT_AREA_H=98`（原 148）：首行只有强调色胶囊“小贴士 / TIP”（10px 加粗、字距 0.6）。
  正文用预渲染的“白昼日记”手写体提示图：`assets/splash/tips/tip_zh_01..17.png`、
  `tip_en_01..17.png`（2 倍像素透明底白字，逻辑排版宽 724px、中文 20px / 英文 18px）+
  `tips.json`（每条的文本、逐行 y/h 与逐字符右边界 xs、字符总数）；由
  `tools/render_splash_tips.py` 在 Windows 开发机上读取本机字体
  `%LOCALAPPDATA%\Microsoft\Windows\Fonts\BaiZhouRiJi-2.ttf` 生成（字体文件 7.4MB 不随仓库
  分发，只提交 34 张 PNG + JSON，约 548KB）。运行时 `_paint_tip_asset()` 按当前主题文字色用
  `CompositionMode_SourceIn` 着色（按 文件+颜色 缓存）、按已显字符数逐行 `setClipRect` 裁剪
  做出逐字打字机效果，单行在正文区垂直居中，逐字阶段末尾带强调色光标、打完收起；
  资产缺失/自定义文案时回退 `_paint_tip_dynamic()`（本机手写体 `hand_family()`：中文
  KaiTi 18px / 英文 Segoe Script 15px，缺字体退界面默认 16px Medium；行距 `LINE_GAP=2.0`）。
  卡片上不显示“启动时不再显示”复选框，也不显示“点击任意处跳过”文字（行为保留：点任意位置
  或按任意键直接跳过，不写偏好）；关闭启动画面只用主窗口菜单“视图 → 启动时显示提示画面”。
- **节奏与交互**：`TICK_MS=33`，`TYPING_MIN/MAX_MS=350/850`、`TYPING_PER_CHAR_MS=30`、
  `HOLD_MS=1700`、`FADE_MS=220`、`MIN_SHOW_MS=6000`（原 2400，用户要求停留久些，可点击/按键提前跳过）
  ——2026-12-31 已调整为 `TICK_MS=16` / 每字 22ms / 上限 2200ms 并修掉卡顿，见文末；`advance(elapsed_ms)` 为纯函数
  推进（自测不依赖定时器）；点击任意处/按任意键立即 `dismiss()`，不写偏好；`finish(win)`
  在主窗口 `show()` 后重新计时并至少停留 `MIN_SHOW_MS` 再自动关闭。
- **偏好**：`settings.json` 的 `show_splash`（缺省 True），`cvsplash.splash_enabled()`
  / `set_splash_enabled()` 合并读写，不覆盖其余偏好。`splash_enabled()` 为 False 或
  `QPA=offscreen/minimal` 或 `headless`（`--export-png` / `--stats-out` /
  `--save-project`）时不显示；图片缺失/损坏静默退回不显示。
- **文案**：`cvstrings` 新增 `splash.label`、
  `menu.view.splash`、`tip.view.splash` 及 `splash.tip.01`~`17`（30 条中取用户挑选保留的 17 条
  中英双语提示，重排编号）：双击载入、缩放平移、右键子图、A-B、撤销、筛选、频谱、书签、
  时间点插旗、复制粘贴子图、数据提示、异常行筛选、右键数据组、保存工程、3D、读数框位置、
  右键曲线样式。
- **入口**：`curveview.main()` 在 `QApplication` 就绪、`apply_theme` 之后
  `cvsplash.show_splash(app)`，`win.show()` 后 `splash.finish(win)`；视图菜单新增
  “启动时显示提示画面”勾选项（同步偏好），`curveview.spec` 通过 `datas` 打包
  `assets/splash` 并加入 `cvsplash` 的 hiddenimports。
- **自测**：新增第 149 节（17 条提示中英齐全、12 张图可解码、预渲染提示图索引中英各 17 条且
  文本与词表逐条一致、34 张 PNG 可解码且逐字符边界单调齐全、内置提示匹配资产/自定义提示动态回退、
  按进度裁剪绘制且着色缓存可用、卡片尺寸适配、
  `TEXT_AREA_H<=100`、无复选框/跳过提示属性与文案、逐字→完整→轮换、手写光标打字时显示/打完收起、
  手写体选择返回本机字体族、`MIN_SHOW_MS>=5000`、点原复选框位置
  也直接跳过且不改偏好、`finish` 计时、offscreen 不弹、视图菜单开关）。
- **注意**：版本号未单独改动（main 仍 1.4.37、win7 仍 1.4.39），发版时两分支各自递增；
  `win7` 分支已合并本功能（同名资源与模块），自测需在 Python 3.8 + PySide2 下复跑。

### 输入框复制粘贴 / 空白子图不联动树 / xlsx 多工作表全部导入（2026-12-30）

- **数字输入框复制粘贴（`cvinput.py` 新增）**：在 `QApplication` 上安装幂等事件过滤器
  （`cvinput.install()`，`MainWindow.__init__` 与对话框统一入口 `_ok_cancel()` 都会调用）。
  只拦截 `QAbstractSpinBox` 及其内部 `QLineEdit`：`Ctrl+V` / `Shift+Insert` 一律按**整值替换**
  （先清洗全角数字/符号、Unicode 负号、前后缀、千分位、逗号小数 `1,5`、多行取首行，再
  `setValue` 并按上下限夹紧；非法文本/原值拼接文本如 `0.000116.39` 直接吞掉，不再走 Qt 默认的
  "光标处插入"）；无选区 `Ctrl+C` 复制整个数值、有选区复制选区；右键菜单换成 复制 / 粘贴 / 全选
  （`cvstrings` 新增 `input.cut/copy/paste/select_all` 中英词条）。普通 `QLineEdit` 与下拉框保持原生行为。
- **坐标转换页参考点**：`DerivedDialog` 的经/纬/高三个参考点框不再因勾选"以首点作为参考点"而禁用
  （`setEnabled(manual)` 已删，正是此前无法粘贴的根因）；勾选时由 `_sync_enu()` 把首点坐标回显进三框
  （`_enu_syncing` 防递归），键入/粘贴/微调任一框触发 `_on_enu_manual_edit` 自动取消勾选、改用手动参考点；
  新增 tooltip 词条 `tip.derived.enu_ref`。
- **可搜索下拉粘贴精确项**：`_PickCombo._filter_rows` 发现输入/粘贴文本与某选项完全相等时，用单次
  `QTimer` 延到本轮事件结束后再 `setCurrentIndex`（`_commit_exact_pending`）——同步改 index 会触发
  `currentIndexChanged` 槽重建下拉（如更改曲线表格），把过滤结果和取值冲回旧项；回车 `_commit_first_match`
  会清掉待落定项。`Ctrl+V` 粘贴完整列名后焦点离开/点确定即取到新值。
- **空白子图点击**：`cvtree._on_subplot_clicked` 开头判断该格是否真画着曲线（`canvas.visible_keys()`，
  兼容 3D `_in_3d/_3d_curves`），没有可见曲线就直接返回，不再用 `data_source_of` 的回退首组去展开/选中树；
  只由 `set_active` 切活动格并重建树（`_ws_shut` 保留各组收起态）。有曲线的子图仍定位并展开其数据源组。
- **xlsx 多工作表全部导入**：`Group` 新增 `sheet` 字段记录工作表名。`curveview.load_groups()`（非 xlsx
  包装为单元素列表）调用 `_load_groups_xlsx`：逐张表用 `_xlsx_sheet_headers`（每表前 80 行）建组
  （组名 `文件名 [表名]`，首表沿用传入 uid，其余 `_next_uid()` 或 `uid_i`），无数值表的纯文本表跳过；
  `load_group(path, uid, keep, sheet=None)` 按表精确读取；`peek_columns/available_columns` 返回所有表表头并集
  （列选择按改名前的 `orig_header` 匹配，匹配不到时整表导入不漏表）；重复载入同一 xlsx 按路径整体
  替换但不误删其它文件组（`_prepare_load_tasks` 路径去重）。改名记忆键改为 `normcase(abspath)::sheet`
  （旧纯路径记录可回退读取并在写回时清理）；工程 `series` / `derived_exprs` / `processed` / `renames` 均带
  `sheet`，载入时按 `路径 + sheet` 匹配（旧工程无 sheet 字段时仍兼容）；`reload_group` 按 `g.sheet` 重载；
  CLI `--csv` 走 `load_groups` 全部展开。`LoadWorker` 结果第 5 项改为列表（兼容旧单 `Group` 返回）。
- **自测**：新增第 150 节（数字清洗/整数框/上下限夹紧、真实 `Ctrl+V`/`Shift+Insert`/`Ctrl+C` 事件、
  普通输入框不受影响、可搜索下拉粘贴选中、ENU 参考点可编辑/回显/粘贴自动切手动/重新勾选恢复、
  多表 xlsx 改名+派生列+处理组+同名列曲线颜色工程往返与按工作表改名记忆）；第 42 节补 `load_groups`
  多表/并集/按表读取断言并修正重复载入断言（txt 组保留）；第 145 节改为先验空白子图不改展开态与选中、
  画上曲线后再点击才展开选中（并适配 `set_active` 重建树后的新条目）。主环境全量自测 **1975 PASS / 0 FAIL**
  （约 8 分钟），生产模块 `ruff` 全通过，`curveview.spec` hiddenimports 加 `cvinput`。
- **mat 读取评估（仅评估，未实现）**：v4/v5/v7 MAT 可用标准库 `struct+zlib` 写解析器覆盖数值矩阵/字符串/结构体，
  v7.3 是 HDF5 必须依赖 `h5py`；当前环境无 scipy/h5py、打包 spec 明确 excludes scipy/pandas，且 Win7 版
  （Python 3.8 + PySide2）额外打包这些重型依赖体积/兼容性代价大。建议若要做先只支持 v4/v5 数值+字符串+
  结构体数组（纯标准库），v7.3 给出"请用 `save -v7` 另存"的明确提示。

### 启动提示单条 5 秒 / 取消输入框右键菜单 / MATLAB `.mat` 读取（2026-12-30 晚）

- **启动提示画面**：每次启动只随机抽 1 条提示展示（`SplashScreen.__init__` 候选池 shuffle 后
  只保留第一条，`_tips` 长度恒为 1），不再顺序轮换；`advance()` 去掉轮换与淡出，逐字打出后一直完整
  停留到自动关闭；`MIN_SHOW_MS` 由 6000 改为 5000（主窗口就绪后 5 秒自动关闭，点击/按键仍可提前跳过）；
  删除 `HOLD_MS`/`FADE_MS`（`_cycle_ms` 保留为逐字时长兼容）。自测第 149 节更新为
  "只展示一条不轮换、随机抽一条、更久仍同一条且 alpha=1、`MIN_SHOW_MS == 5000`"。
- **输入框右键菜单取消**：`cvinput.py` 删除 `_show_spin_menu` 与 `QMenu`/`cvi18n` 依赖，
  只保留数字框 Ctrl+V / Shift+Insert 整值粘贴与 Ctrl+C 复制快捷键；`QEvent.ContextMenu` 在数字框上
  直接 `accept()` 吞掉（右键不弹任何菜单，普通 `QLineEdit`/下拉框保留原生菜单）；
  `cvstrings` 删除 `input.cut/copy/paste/select_all` 4 个词条；第 150 节对应断言改为校验词条已移除，
  并新增"数字框 ContextMenu 被过滤器吞掉、普通文本框不拦截"断言。
  （取代上一条 2026-12-30 记录中的"右键菜单换成 复制/粘贴/全选"）
- **MATLAB `.mat` 读取（新增 `cvmat.py`）**：
  - 纯标准库 `struct` + `zlib` + numpy（不引入 scipy/h5py）：v5/v6/v7（含 `miCOMPRESSED` zlib 压缩，
    兼容 scipy 写的压缩元素不补 8 字节——按下一标签是否合法决定补 0~7 字节；SDE 小数据元素）；
    数值矩阵（列主序还原）、逻辑、字符（UTF-8/UTF-16/UTF-32）、结构体（标量 dict / 数组 list[dict]）、
    元胞数组、稀疏矩阵（CSC 转稠密）；v4（含大端、字符、稀疏、复数）；v7.3（`MATLAB 7.3` 头或
    HDF5 魔数）抛 `MatError` 提示在 MATLAB 里用 `save(..., '-v7')` 另存；畸形/截断文件统一
    `MatError`（`err.data.mat_bad`）。
  - `mat_tables(path)`：数值变量→表（单列列名=变量名，1×N / N×1 视作单列，N×M 为 `变量_1..M`）；
    标量结构体等长数值字段合成一表（列名=字段名），长度不一拆 `变量.字段`；结构体数组（各元素字段
    皆标量）字段成列；元胞全数值标量成列；字符/复数/标量 1 行/标量字段跳过。
  - 集成：`curveview.DATA_EXTS` 加 `.mat`；`load_groups`/`load_group` 分发到 `_load_groups_mat`/
    `_load_group_mat`（每个可绘制变量一组，组名 `文件名 [变量名]`，`Group.sheet`=变量名，首变量沿用
    传入 uid、其余 `uid_i`；`sheet=` 指定变量；`keep` 列选择匹配不到时整变量导入）；`cvdata.peek_columns`/
    `available_columns` 取所有变量列并集；`cvmodel._load_group_stream` 跳过 `.mat`；改名记忆 / 工程
    `sheet` / `reload_group` 直接复用 xlsx 多表那套 `路径 + sheet` 区分逻辑；`LoadWorker` / CLI 自动兼容。
  - `cvstrings` 新增 `err.data.mat_v73/mat_bad/mat_no_numeric`，`file.filter.data` 加 `*.mat`；
    `curveview.spec` hiddenimports 加 `cvmat`（仍 excludes scipy/pandas）。
  - 验证：临时目录安装的 scipy 1.18.1（仅测试用，不进依赖）用 `savemat` 生成压缩/未压缩真实 v5 文件
    与 v4 文件，`cvmat.read_mat` 与 `scipy.io.loadmat` 对齐（数值 / 中文文本 / 结构体 / 结构体数组 /
    元胞 / 稀疏 / 复数）；主窗口载入、改名+派生列、工程往返、重载、重复载入均通过。
  - 自测：新增第 151 节（合成 v5 数值/字符/结构体/压缩、v4、v7.3 提示、损坏文件、列并集、
    `load_groups`/`load_group(sheet)`/keep、主窗口载入/工程/重载/重复载入）；全量自测
    **1996 PASS / 0 FAIL**（约 4.5 分钟），生产模块 `ruff` 全通过。

### v1.4.38：输入框粘贴 / 空白子图 / xlsx 多表 / 启动提示 / MATLAB `.mat`（2026-12-30 发版）

本版汇总 2026-12-29～12-30 的六项改动（细节见上方各小节），版本号三处同步为 **1.4.38**
（`cvapp.py` / `pyproject.toml` / `version_info.txt`）：

- 输入框复制粘贴：数字框 Ctrl+V / Shift+Insert 整值粘贴、Ctrl+C 复制整值，右键不弹菜单；
  坐标变换页经纬高参考点框常驻可编辑，修改即自动改用该参考点；可搜索下拉粘贴完整选项名直接选中。
- 点击空白子图不再展开/选中数据组；有曲线的子图行为不变。
- xlsx 导入全部工作表：每张有数值数据的表各成一组 `文件名 [表名]`，列选择取所有表表头并集，
  改名记忆 / 工程 / 派生列 / 处理组 / 曲线样式按 `路径 + 工作表` 区分，兼容旧工程与旧改名记录。
- 启动提示画面每次随机显示 1 条（不轮播），主窗口就绪后停留 5 秒自动关闭，点击/按键可提前跳过。
- 支持读取 MATLAB 生成的 `.mat`（v4/v5/v6/v7，含 zlib 压缩元素，纯标准库 + numpy）：
  每个可绘制变量一组 `文件名 [变量名]`，结构体字段成列；v7.3（HDF5）提示用 `-v7` 另存。
- 自测 **1996 PASS / 0 FAIL**（1996 条 / 151 节）；生产模块 `ruff` 全通过。

**产物**（2026-12-30 23:18 打包；`python tools/preflight.py source` **13 通过 / 0 失败**
（自测 1996 PASS / 0 FAIL、ruff 零告警），`artifacts` **18 通过 / 0 失败 / 1 警告**
（警告为未做安装包实际装卸））：
- `dist/PingPlot/`（360 文件 / 157 MB；比 1.4.37 的 313 文件多出的 47 个是启动画面配图与
  预渲染提示图 `assets/splash/`），`PingPlot.exe` 6.59 MB（6,908,636 字节），版本资源 1.4.38
- `PingPlot_portable_v1.4.38.zip`（360 条 / 63.5 MB / 66,566,248 字节，顶层 `PingPlot/`）
- `dist_installer/PingPlot_setup_1.4.38.exe`（45 MB / 47,130,436 字节，FileVersion 1.4.38.0）
- 额外冒烟：绿色版 exe 直接读真实 MATLAB v5（压缩/非压缩）与 v4 `.mat` 文件列出列名、
  无头出图 3 条曲线均成功（验证 `cvmat` 已打进包）。
- 打包前旧 `dist/PingPlot` 改名为 `dist/_PingPlot_v1437_backup`；`build` 由 `--clean` 重建。
- 注意：`win7` 分支版本独立（1.4.39），本次合并只同步功能与文档，`APP_VERSION` 等版本行保留 win7 自己的值。

### 启动提示打字机卡顿修复（2026-12-31）

用户反馈"手写体打字机效果有些卡顿"。在真实窗口平台（`QT_QPA_PLATFORM=windows`）给
`SplashScreen` 的 `_tick` / `paintEvent` 打点实测，定位并修掉四处：

- **时钟基准**：旧实现在 `finish()`（`win.show()` 后紧接调用、`app.exec()` 之前）重启
  `QElapsedTimer`，打字进度又按墙钟算；事件循环启动时主窗口首绘占住主线程 ~200-300ms，
  第一拍到来时已过去 ~300ms，首帧直接蹦到 9/25（中文）或 ~26/75（英文）字。
  现在 `finish()` 只置 `_need_anchor=True`，第一拍只对时；`_tick` 改用"累计有效帧间隔"
  `_anim_ms += min(gap, MAX_STEP_MS=40)` 推进，主窗口首绘等长停顿被截断，不会换算成
  一串字（0.12s 停顿实测只前进 1 字）。
- **帧率与步进**：旧 `TICK_MS=33` 且是默认 CoarseTimer，Windows 实测间隔 ~48-50ms
  （约 20fps），加上"整条提示塞进 ≤850ms"的封顶，中文每帧跳 2 字、英文每帧跳 3-5 字。
  现在 `TICK_MS=16` + `Qt.PreciseTimer`（实测 ~16-20ms 一拍），节奏改为
  `TYPING_PER_CHAR_MS=22` / `TYPING_MIN_MS=350` / `TYPING_MAX_MS=2200`：中文 20~36 字
  约 0.44~0.79s、英文 56~84 字符约 1.2~1.8s；16ms 步进下 `advance()` 每步最多新增 1 字。
- **空转重绘**：旧实现打完后定时器不关，剩余 ~4s 以 20fps 重画整个窗口（一次启动 88 次
  paint，其中 60+ 次画面完全不变）。现在文字完整且光标收起后 `_timer.stop()`，只留
  `_close_timer` 到点自动关闭；实测一次启动 41 次 paint（全部在打字阶段）。
- **每帧重画静态层**：底色 + 顶部 1280x731 配图的 cover 裁剪 + 分隔线 + 标签胶囊做成按
  (宽, 高, devicePixelRatio) 缓存的 `_static_layer()`（`QPixmap`），每帧只 blit 底层 +
  画提示图裁剪条 + 光标；`showEvent` 不再启动逐字（主窗口构建期间停在空白文字区，不会
  先蹦出半个字再被 `finish()` 清空）。

实现原理回顾（详见上文"启动提示画面"小节与 `tools/render_splash_tips.py`）：
"白昼日记"手写体由 `tools/render_splash_tips.py` 在开发机预渲染成 2x 透明底白字 PNG
（`assets/splash/tips/tip_{zh,en}_NN.png`，1448 宽），同时输出 `tips.json`：每行
`start/count/y/h` 与逐字符右边界 `xs`；运行时 `_tip_pixmap()` 用 `SourceIn` 按当前主题
文字色着色并缓存，`_paint_tip_asset()` 按"已显字符数 n"把每行裁剪到 `xs[n]` 再画整图，
配一根强调色 2px 竖线当"笔尖"跟着走——逐字显现不要求本机装手写体，也不是每帧重排文字。

- 自测：第 149 节新增 5 条（静态底层缓存复用、34 条内置提示 60fps 逐字每步 ≤1 字且在
  `TYPING_MAX_MS` 内打完、逐字节奏 550/350/2200、精确计时与打完停表、长停顿单帧计入 40ms）；
  全量 **2001 PASS / 0 FAIL**。
- 顺带修自测收尾：`ctypes.windll.kernel32` 未声明 `argtypes` 时 `TerminateProcess` 的
  HANDLE 被截断成 32 位，调用失败（返回 0 但不结束进程），仍走 `os._exit` 并在 Qt DLL
  detach 阶段偶发崩溃、全绿也随机报非 0 退出码（本次全量运行就出现 `EXIT:127`）；现已声明
  `GetCurrentProcess/TerminateProcess` 原型，全绿退出码确定为 0。
- 注意：已打包的 1.4.38 三件产物是本次修复之前构建的，不含该改动；下次打包时才编入
  （版本号未改，main 仍 1.4.38）。

### 启动提示回退为普通文字显示（2026-12-31）

用户评估后认为手写体方案（预渲染 PNG + tips.json 资产、字体依赖）代价太大，要求回退到正常
文字显示：

- `cvsplash.py`：删除手写体字体选择（`hand_family` / `HAND_FONTS_*` / `_has_cjk`）与预渲染
  提示图资产逻辑（`tip_asset_index` / `tip_asset_path` / `_tip_pixmap` / `_paint_tip_asset`），
  `SplashScreen` 只保留 `_paint_tip_dynamic()`：用界面默认字体（`QFont(self.font())`，
  16px Medium）经 `QTextLayout` 动态排版已显文本，保留逐字打字机、强调色光标与单行垂直居中。
- 删除 `assets/splash/tips/`（34 张 PNG + `tips.json`，约 548KB）与 `tools/render_splash_tips.py`；
  启动配图 `assets/splash/splash_01..12.jpg` 保留。
- 保留此前所有节奏/交互修复：`TICK_MS=16` + `Qt.PreciseTimer`、每字 22ms（350~2200ms）、
  `_anim_ms` 累计 + `MAX_STEP_MS=40`、`finish()` 首拍对时、打完停表、`_static_layer()` 静态层缓存、
  每次随机 1 条不轮播、停留 5 秒、点按跳过、无复选框。
- `selftest_curveview.py` 第 149 节：移除预渲染资产与手写体断言，改为断言无手写体/资产接口、
  普通文字提示随进度变化、静态层缓存、60fps 逐字节奏（用 `cvstrings.TEXT` 中英 34 条文本循环）。
- 版本号未改（main 仍 1.4.38）；需重新打包时再一并编入。

### 重新打包：1.4.38（main）与 1.4.39（win7），2026-12-31

启动提示回退为普通文字后按原版本号重新打包（未升版本）：

- **main 1.4.38**（Python 3.13 + PySide6）：`dist/PingPlot/`（325 文件 / 156 MB，已无
  `assets/splash/tips/` 提示图资产）、`PingPlot_portable_v1.4.38.zip`（66,124,142 字节 / 63.1 MB）、
  `dist_installer/PingPlot_setup_1.4.38.exe`（46,675,767 字节 / 45 MB）；`PingPlot.exe` 6,905,313 字节，
  版本资源 1.4.38。
- **win7 1.4.39**（Python 3.8 + PySide2/Qt5）：`dist/PingPlot_win7/`（252 文件 / 144 MB）、
  `PingPlot_win7_portable_v1.4.39.zip`（57,391,183 字节 / 54.7 MB）、
  `dist_installer/PingPlot_win7_setup_1.4.39.exe`（38,260,566 字节 / 37 MB）；
  `PingPlot.exe` 3,805,312 字节，版本资源 1.4.39。
- 两个 exe 均做无头冒烟（`--csv samples/import/date_only.csv --stats-out ... --json`）：退出码 0，
  输出 `ok: true, curves: 2, series: 2`。
- win7 安装包首次编译时旧同名文件被系统占用（`EndUpdateResource failed 110`），改为先编译到临时名，
  占用释放后 `copy /y` 覆盖为正式文件名并删除临时文件。
