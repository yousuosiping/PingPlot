<div align="center">

# PingPlot

**通用曲线查看器 · General-purpose curve viewer**

CSV / 文本 / Excel / MAT 导入 · 多子图对比 · A/B 游标统计 · 频谱 · 3D 正交投影 · 无头导出  
CSV / text / Excel / MAT import · multi-subplot comparison · A/B cursor statistics · FFT · 3D projection · headless export

[![Release](https://img.shields.io/github/v/release/yousuosiping/PingPlot?style=flat-square)](https://github.com/yousuosiping/PingPlot/releases/latest)
[![License](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.13%20%7C%203.8-3776AB.svg?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Qt](https://img.shields.io/badge/Qt-PySide6%20%7C%20PySide2-41CD52.svg?style=flat-square&logo=qt&logoColor=white)](https://www.qt.io/)

[中文](#中文) · [English](#english)

</div>

![PingPlot 演示：多子图对比、A/B 区间统计与深色主题](docs/demo.gif)

---

## 中文

### 简介

PingPlot 是一个本地桌面曲线查看器（Python + PySide6 + pyqtgraph）：导入 CSV / 文本 / Excel / MAT，
多子图对比、A/B 游标统计、频谱、3D 正交投影、标记与书签，并支持脚本无人值守出图。

> 源码主文件名仍是 `curveview.py`（历史延续，自测与打包脚本都引它），产品名与可执行文件名是 **PingPlot**。

### 主要功能

- **数据导入**：CSV / 文本 / Excel（xlsx）/ MAT（v4/v5/v6/v7，纯标准库，v7.3 HDF5 会提示另存为 `-v7`），
  自动识别表头、编码与时间列；xlsx 含多张工作表时全部导入，每张数据表各成独立数据组（`文件名 [表名]`）；
  MAT 每个可绘制的数值变量各成一组（`文件名 [变量名]`，结构体按字段成列）；大文件分块流式解析；
  打开/批量导入在后台线程完成，界面不卡顿，弹出进度框显示文件名、第几个/共几个、百分比，可取消。
- **绘图**：2×2 多子图对比与联动缩放、独立 Y 轴、堆叠/归一化、任意列作横轴（含折返横轴）、
  曲线剪贴板（Ctrl+C / Ctrl+X / Ctrl+V）、大点数抽稀。
- **分析**：A/B 游标与底栏统计表（初值/终值/增量/峰值/谷值/均值/中位数/标准差/峰峰值/斜率/RMSE/主频/积分等）、
  频谱、3D 正交投影、数据提示（Shift+左键打点）、书签标记、条件筛选、派生列/表达式计算与坐标转换页。
- **导出与自动化**：PNG / JPG / WebP / BMP / SVG / PDF，统计表 CSV / JSON / XLSX；命令行无头模式
  （`--export-png` / `--stats-out` / `--json` 等）；SVG 导出文字转矢量轮廓，跨机器一致。
- **工程与界面**：`.cvproj.json` 工程文件保存数据清单、布局、样式、标题、A/B、书签、事件与派生列；
  中英文界面即时切换；5 套主题（浅色 / 暗黑 / 午夜蓝 / 暖砂 / 高对比）；撤销重做；
  启动时显示配图与打字机式使用小贴士（每次随机显示 1 条，停留约 5 秒自动关闭，可点击/按键提前跳过，
  也可在“视图 → 启动时显示提示画面”关闭）；可选的性能埋点。

### 下载与安装

- **Windows 10 / 11（通用版，`main` 分支，当前 1.4.38）**：到
  [Releases](https://github.com/yousuosiping/PingPlot/releases/latest) 下载：
  - `PingPlot_setup_<版本>.exe`：安装包（开始菜单 + 桌面快捷方式 + 卸载项）
  - `PingPlot_portable_v<版本>.zip`：绿色便携包，解压即可运行
- **Windows 7 SP1 x64（`win7` 分支，当前 1.4.39）**：Win7 最后可用的组合是 Python 3.8.10 +
  PySide2 5.15.2.1（Qt 5.15）。Win7 兼容层、PySide2 打包与字体/高 DPI 适配全部隔离在独立的
  [`win7`](https://github.com/yousuosiping/PingPlot/tree/win7) 分支，不影响主分支；源码仍统一
  `import PySide6`，由 `win7_compat/` 转发到 PySide2，并固定微软雅黑 UI 9pt + 高 DPI 缩放以对齐观感。
  该分支产物统一带 `win7` 命名：`dist/PingPlot_win7/`、`PingPlot_win7_portable_v<版本>.zip`、
  `PingPlot_win7_setup_<版本>.exe`（安装包最低 Win7 SP1 x64）。
- 其他系统可从源码运行（需 Python 3.13+、PySide6、pyqtgraph、numpy）。

### 从源码运行

```powershell
python -m pip install -r requirements.txt
python curveview.py
# Windows 也可用启动器（已配置依赖时）：
.\run_curveview.bat
.\run_curveview.bat --csv a.csv
```

### 命令行与无头导出

不开窗口、不进事件循环，跑完即退；结果用退出码与 stdout 反馈，适合脚本或 AI 直接调用
（Windows 上以隐藏方式离屏存在，Linux 服务器自动使用 offscreen 插件）。

```powershell
# 只列列名后退出（0 时间 / 1 高度 / 2 空速 …）
python curveview.py --csv a.csv --list-columns

# 出图：扩展名定格式（png/jpg/webp/bmp/svg/pdf），默认 1600x900
python curveview.py --csv a.csv --select 高度,空速 --export-png out.png --size 1600x900 --theme light

# 出统计：每条可见曲线一行（.csv 给人看，.json 给程序读）
python curveview.py --csv a.csv --stats-out stats.csv --json

# 带 A/B 区间：两端写数字或完整日期时间
python curveview.py --csv a.csv --ab "2026-07-01 10:00:00,2026-07-01 10:05:00" --stats-out ab.json --json

# 工程文件：把布局/样式/A-B/标记/事件整套存下来，下次原样打开
python curveview.py --csv a.csv --select 高度,温度 --save-project a.cvproj.json
python curveview.py --project a.cvproj.json
python curveview.py --project a.cvproj.json --export-png out.png --stats-out s.csv --json
```

- `--json` 把摘要打到 stdout，例如 `{"ok":true,"curves":2,"series":2,"images":["..."],"stats_file":"..."}`；
  出错走 stderr，退出码 2（列名写错还会给出相近名字）。
- 没勾选任何曲线时自动全选全部数值列（摘要里 `auto_selected: true`）；用过 `--select` 则保持不变。
- `--ab` 同时作用于统计与出图（图上画 A/B 两条竖线与区间标注）；出图与界面「导出图片」走同一套渲染。
- 统计列：文件、曲线、横轴类型、起点、终点、点数、跨度、最小、最大、平均、中位、标准差、有效值、
  峰峰值、过零次数、斜率、首值、末值、变化量。
- `--profile`（或环境变量 `CVPROFILE=1`）开启交互耗时埋点：逐条落盘，单环节超过 500ms 自动记录主线程调用栈
  （阈值 `CVPROFILE_WARN_MS`，日志路径 `CVPROFILE_LOG`）。

### 工程文件（`.cvproj.json`）

与界面「文件 → 保存工程」同一格式：记录数据文件清单 + 绘图区/子图布局 + 曲线颜色线型 +
X 轴与标题 + A/B 区间 + 书签 + 事件 + 派生列，不含数据本身（数据仍从原文件读取）。

- `--project` 与 `--csv` 二选一；`--columns` / `--x` 不与 `--project` 合用。
- 给出任何产出文件参数（`--export-png` / `--stats-out` / `--save-project`）即无头运行；只给 `--project` 才开窗。
- `--save-project` 可与 `--project` 连用实现「读入 → 命令行改 → 存回」。
- 数据文件搬走后用 `--relocate 目录` 按文件名重定位；无头模式不会弹选择目录对话框。

### 界面与主题

- **语言**：视图 → 语言 → 中文 / English，即时切换菜单、对话框、按钮、表头、提示与命令行 `--help`，
  并写入偏好；数据列名、文件名、图例名与自定义标题不会翻译。
- **主题**：浅色（默认）/ 暗黑 / 午夜蓝 / 暖砂 / 高对比，切换立即生效并记住；颜色派生与调色板集中在
  `cvtheme.py`，曲线颜色属于数据身份，手动指定的颜色不随主题改变。
- **菜单**：文件 / 绘图样式 / 导出图片 / 视图 / 关于；左侧为文件区与工作区树（可折叠、可过滤），
  右侧为子图与工具栏；各子图可改曲线、改标题、切换显示方式与 3D 视角。

### 自测、预检与打包

```powershell
./run_tests.ps1
python -m ruff check curveview.py cvtheme.py cvmodel.py cvstats.py cvstream.py cvlog.py cvprocess.py cvxlsx.py
python tools/preflight.py source --no-selftest   # 快速源码预检
python tools/preflight.py                        # 源码 + 产物全套预检
python tools/preflight.py artifacts              # 只查打包产物
```

- `selftest_curveview.py` 为离屏自测（`QT_QPA_PLATFORM=offscreen`），Windows 下 CI 跑同一脚本。
- **版本号唯一来源**：`cvapp.py` 顶部的 `APP_VERSION`（`curveview.spec`、`tools/read_version.py`、
  安装包与便携包名全部自动跟）。
- **绿色版**：`python -m PyInstaller curveview.spec --noconfirm --clean`，或 `build_exe.bat`
  → `dist/PingPlot/PingPlot.exe`（onedir，双击即用；窗口程序不弹黑窗，命令行参数照常可用）。
- **安装包**：安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php) 后运行 `build_installer.bat`，
  或 `ISCC /DMyAppVersion=<版本> /DMyAppVersion4=<版本>.0 installer\pingplot.iss`
  → `dist_installer/PingPlot_setup_<版本>.exe`。
- `win7` 分支的打包脚本与产物统一使用 `PingPlot_win7` / `dist/PingPlot_win7` / `PingPlot_win7_portable_*.zip` /
  `PingPlot_win7_setup_*.exe` 命名，直接双击 `build_exe.bat`、`build_installer.bat` 即可。

### 模块

- `curveview.py`：主窗口与入口、文件/工作区、绘图区联动
- `cvcanvas.py` / `cvplot.py` / `cvui.py`：画布、子图与交互组件
- `cvtree.py`：工作区树、组与曲线勾选、筛选
- `cvmodel.py`：数据模型、列解析、派生列
- `cvstats.py`：曲线统计纯函数
- `cvload.py`：后台载入线程与进度对话框
- `cvheadless.py`：无头导出（`--export-png` / `--stats-out` 等）
- `cvproject.py`：工程文件（`.cvproj.json`）读写
- `cvstream.py` / `cvprocess.py` / `cvxlsx.py`：流式解析、滤波/重采样、统计报告 xlsx 写出
- `cvmat.py`：MAT 文件读取（v4/v5/v6/v7 数值/字符/结构体/稀疏/元胞标量，纯标准库）
- `cvtheme.py` / `cvi18n.py` / `cvstrings.py`：主题、界面语言与词表
- `cvlog.py`：日志与异常记录
- `tools/`：打包、压缩、版本读取与发版预检脚本

### 最近更新

完整更新历史见 [Releases](https://github.com/yousuosiping/PingPlot/releases) 与 `HANDOVER.md`。

- **启动提示画面**：每次启动显示一张配图 + 白昼日记手写体打字机式使用小贴士（17 条中英双语预渲染提示图，
  每次随机展示 1 条、不轮播），停留 5 秒后自动关闭，点击/按键可提前跳过；关闭请用“视图 → 启动时显示提示画面”，
  无头模式不弹出。折叠工作区时隐藏“全部折叠”按钮。
- **MAT 导入**：支持 MAT v4/v5/v6/v7（含 zlib 压缩）；每个可绘制变量成一个数据组（`文件名 [变量名]`），
  多列矩阵/结构体字段成列，改名/派生列/重载/工程保存均按变量区分；v7.3（HDF5）提示在 MATLAB 中用 `-v7` 另存。
- **输入框**：数字输入框支持 Ctrl+V / Shift+Insert 整值粘贴与 Ctrl+C 复制；数字框上右键不弹出菜单。
- **1.4.38**：读取 MATLAB `.mat`（v4/v5/v6/v7）；xlsx 导入全部工作表；数字输入框整值粘贴/复制（右键不弹菜单）；
  点击空白子图不再联动数据组展开状态；启动提示每次随机 1 条、停留 5 秒。
- **1.4.37**：大文件后台载入 + 模态进度条，界面不再卡顿。
- **1.4.36**：多数据组按组轮转配色；颜色稳定性与工程还原。
- **1.4.35**：子图点选联动与高亮、单击组名展开/折叠、大文件解析与绘制性能优化、曲线剪贴板。
- **win7 分支 1.4.38 / 1.4.39**：Win7（Qt 5.15）兼容与观感对齐；产物统一带 `win7` 命名；
  修复坐标轴与边框 1px 缝隙。

### 许可

本项目采用 [MIT License](LICENSE)。

---

## English

### Overview

PingPlot is a local desktop curve viewer built with Python, PySide6 and pyqtgraph. It imports
CSV / text / Excel / MAT files and provides multi-subplot comparison, A and B cursor statistics, FFT,
3D orthographic views, markers/bookmarks, and scriptable headless export.

> The main source file is still named `curveview.py` for historical reasons (tests and build
> scripts reference it); the product and executable name is **PingPlot**.

### Highlights

- **Import**: CSV / text / Excel (xlsx) / MAT (v4/v5/v6/v7, pure standard library; v7.3 HDF5 prompts to
  resave with `-v7`), with automatic header, encoding and time-column detection; every sheet of an xlsx
  becomes its own group (`file [sheet]`), and every plottable MAT variable becomes its own group
  (`file [variable]`, struct fields become columns); chunked streaming for large files; loading and
  batch import run in a background thread with a modal progress dialog (file name, file index,
  percentage) that can be cancelled.
- **Plotting**: 2×2 subplots with linked zoom, independent Y axes, stacking and normalization,
  any column as X axis (including non-monotonic axes), curve clipboard (Ctrl+C / Ctrl+X / Ctrl+V),
  and downsampling for very large series.
- **Analysis**: A/B cursors with a statistics bar (first/last/delta/peak/valley/mean/median/std/p-p/
  slope/RMSE/dominant frequency/integral), FFT, 3D orthographic projection, data hints (Shift+left
  click), bookmarks, conditional filters, derived columns/expressions and coordinate conversion.
- **Export & automation**: PNG / JPG / WebP / BMP / SVG / PDF images; statistics as CSV / JSON /
  XLSX; headless CLI (`--export-png`, `--stats-out`, `--json`, etc.); SVG text is converted to
  vector outlines for consistent rendering across machines.
- **Projects & UI**: `.cvproj.json` projects store the data file list, layout, styles, titles,
  A/B range, bookmarks, events and derived columns; instant Chinese/English UI switching; five
  themes (Light / Dark / Midnight Blue / Warm Sand / High Contrast); undo/redo; an optional
  startup screen with an illustration and typewriter-style usage tips (click to skip, or turn
  it off under View → Show startup tips).

### Download & install

- **Windows 10 / 11 (general version, `main` branch, currently 1.4.38)**: download from
  [Releases](https://github.com/yousuosiping/PingPlot/releases/latest):
  - `PingPlot_setup_<version>.exe` — installer (Start Menu, desktop shortcut, uninstaller)
  - `PingPlot_portable_v<version>.zip` — portable package, extract and run
- **Windows 7 SP1 x64 (`win7` branch, currently 1.4.39)**: the last usable stack on Win7 is
  Python 3.8.10 + PySide2 5.15.2.1 (Qt 5.15). All Win7 compatibility layers, PySide2 packaging and
  font / high-DPI adjustments live in the separate
  [`win7` branch](https://github.com/yousuosiping/PingPlot/tree/win7) and do not affect `main`.
  Source code still imports `PySide6`; `win7_compat/` forwards it to PySide2 and fixes the default
  font (Microsoft YaHei UI 9pt) and high-DPI scaling. Artifacts on that branch carry a `win7` naming:
  `dist/PingPlot_win7/`, `PingPlot_win7_portable_v<version>.zip`,
  `PingPlot_win7_setup_<version>.exe` (installer requires Win7 SP1 x64).
- On other platforms, run from source (Python 3.13+, PySide6, pyqtgraph, numpy).

### Run from source

```powershell
python -m pip install -r requirements.txt
python curveview.py
```

On Windows you can also use `run_curveview.bat` (configured to call the Python environment with
dependencies installed).

### Command line & headless export

No window and no event loop: the process exits when done and reports results through stdout and
the exit code. On Windows it runs with an offscreen window; on Linux servers it automatically uses
the offscreen platform plugin.

```powershell
# List column names and exit
python curveview.py --csv a.csv --list-columns

# Export an image (extension selects format: png/jpg/webp/bmp/svg/pdf; default 1600x900)
python curveview.py --csv a.csv --select altitude,speed --export-png out.png --size 1600x900 --theme light

# Export statistics: one row per visible curve (.csv for humans, .json for programs)
python curveview.py --csv a.csv --stats-out stats.csv --json

# A/B range: numeric values or full date-time strings
python curveview.py --csv a.csv --ab "2026-07-01 10:00:00,2026-07-01 10:05:00" --stats-out ab.json --json

# Project files: save layout, styles, A/B range, markers and events
python curveview.py --csv a.csv --select altitude,temp --save-project a.cvproj.json
python curveview.py --project a.cvproj.json
python curveview.py --project a.cvproj.json --export-png out.png --stats-out s.csv --json
```

- `--json` prints a summary to stdout, e.g.
  `{"ok":true,"curves":2,"series":2,"images":["..."],"stats_file":"..."}`; errors go to stderr
  with exit code 2 (unknown column names also suggest close matches).
- If no curve is selected, all numeric columns are selected automatically (`auto_selected: true`);
  passing `--select` disables this.
- `--ab` applies to both statistics and image export (draws A/B vertical lines and range labels).
  Image export shares the same rendering path as the GUI's "Export image".
- Statistics columns: file, curve, X-axis type, start, end, count, span, min, max, mean, median,
  standard deviation, RMS, peak-to-peak, zero crossings, slope, first, last, delta.
- `--profile` (or environment variable `CVPROFILE=1`) enables interaction timing logs; any step
  over 500ms records the main-thread stack (`CVPROFILE_WARN_MS` changes the threshold,
  `CVPROFILE_LOG` sets the log path).

### Project files (`.cvproj.json`)

Uses the same format as "File → Save project" in the GUI. It stores the data file list, plot area /
subplot layout, curve colors and line styles, X axes and titles, A/B range, bookmarks, events and
derived columns — not the data itself (data is read from the original files).

- `--project` and `--csv` are mutually exclusive; `--columns` / `--x` cannot be combined with
  `--project`.
- Any output-file flag (`--export-png`, `--stats-out`, `--save-project`) runs headless; only
  `--project` alone opens a window.
- `--save-project` can be combined with `--project` for "load → modify via CLI → save back".
- If data files have moved, use `--relocate <dir>` to find them by file name; headless mode never
  opens a directory picker.

### UI & themes

- **Language**: View → Language → 中文 / English switches menus, dialogs, buttons, headers,
  tooltips and `--help` instantly and persists the choice. Data column names, file names, legend
  entries and custom titles are never translated.
- **Themes**: Light (default) / Dark / Midnight Blue / Warm Sand / High Contrast; switching is
  immediate and persisted. Curve colors are tied to the data: colors assigned automatically follow
  the theme, while manually chosen colors are preserved.
- **Layout**: menu bar (File / Plot style / Export image / View / About), left panel with file
  browser and workspace tree (collapsible, filterable), right side with subplots and tool strip.

### Testing, preflight & packaging

```powershell
./run_tests.ps1
python -m ruff check curveview.py cvtheme.py cvmodel.py cvstats.py cvstream.py cvlog.py cvprocess.py cvxlsx.py
python tools/preflight.py source --no-selftest   # fast source checks
python tools/preflight.py                        # source + built artifacts
python tools/preflight.py artifacts              # built artifacts only
```

- `selftest_curveview.py` is an offscreen test suite (`QT_QPA_PLATFORM=offscreen`); CI runs the
  same script on Windows.
- **Single source of truth for the version**: `APP_VERSION` at the top of `cvapp.py`; the spec
  file, `tools/read_version.py`, installer and portable archive names all follow it.
- **Portable build**: `python -m PyInstaller curveview.spec --noconfirm --clean`, or `build_exe.bat`
  → `dist/PingPlot/PingPlot.exe` (onedir, windowed: no console window, CLI flags still work).
- **Installer**: install [Inno Setup 6](https://jrsoftware.org/isinfo.php) and run
  `build_installer.bat`, or `ISCC /DMyAppVersion=<ver> /DMyAppVersion4=<ver>.0 installer\pingplot.iss`
  → `dist_installer/PingPlot_setup_<ver>.exe`.
- On the `win7` branch, the build scripts and artifacts use the `PingPlot_win7` naming:
  `dist/PingPlot_win7/`, `PingPlot_win7_portable_*.zip`, `PingPlot_win7_setup_*.exe`.

### Project layout

- `curveview.py` — main window, entry point, file/workspace panes, plot area coordination
- `cvcanvas.py` / `cvplot.py` / `cvui.py` — canvas, subplots and interactive widgets
- `cvtree.py` — workspace tree, grouping, curve toggles and filtering
- `cvmodel.py` — data model, column parsing, derived columns
- `cvstats.py` — pure curve statistics functions
- `cvload.py` — background loading thread and progress dialog
- `cvheadless.py` — headless export (`--export-png`, `--stats-out`, etc.)
- `cvproject.py` — project file (`.cvproj.json`) reader/writer
- `cvstream.py` / `cvprocess.py` / `cvxlsx.py` — streaming parser, filters/resampling, xlsx report writer
- `cvmat.py` — pure-stdlib MAT reader (v4/v5/v6/v7 numeric/char/struct/sparse/cell-of-scalars)
- `cvtheme.py` / `cvi18n.py` / `cvstrings.py` — themes, localization and string tables
- `cvlog.py` — logging and exception capture
- `tools/` — build, zip, version reading and preflight scripts

### Recent changes

Full history: [Releases](https://github.com/yousuosiping/PingPlot/releases) and `HANDOVER.md`.

- **Startup tips screen** — an illustration plus typewriter-style usage tips in a handwritten
  font (17 bilingual tips pre-rendered as images; one random tip per launch, no rotation); closes
  automatically after 5 seconds, click or press any key to skip; turn it off from View → Show
  startup tips; never shown in headless mode. The "Collapse all" button is now hidden while the
  workspace is collapsed.
- **MAT import** — MAT v4/v5/v6/v7 (including zlib-compressed elements); each plottable variable
  becomes a group (`file [variable]`), matrices/struct fields become columns, renames, derived columns,
  reload and project files are tracked per variable; v7.3 (HDF5) shows a resave-with-`-v7` hint.
- **Input boxes** — numeric spin boxes support whole-value paste (Ctrl+V / Shift+Insert) and copy
  (Ctrl+C); right-clicking a numeric box shows no menu.
- **1.4.38** — MATLAB `.mat` (v4/v5/v6/v7) import; all xlsx sheets imported; whole-value paste/copy in numeric
  inputs (no right-click menu); clicking an empty subplot no longer changes the data-group tree; startup tip
  shows one random tip for 5 seconds.
- **1.4.37** — background loading and modal progress bar for large files; UI stays responsive.
- **1.4.36** — per-group rotating color palette; color stability across add/remove/undo/projects.
- **1.4.35** — subplot click highlights the matching workspace group, collapsible groups, large-file
  parsing/plotting performance, curve clipboard.
- **`win7` branch 1.4.38 / 1.4.39** — Windows 7 (Qt 5.15) compatibility and visual alignment,
  `win7`-prefixed artifacts, 1px axis/border gap fix.

### License

[MIT License](LICENSE)
