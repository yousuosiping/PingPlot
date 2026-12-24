# PingPlot

通用曲线查看器（PySide6 + pyqtgraph）：CSV / 文本 / Excel 导入，多子图对比、
AB 游标统计、频谱、3D 正交投影、标记与书签。

> 源码主文件名仍是 `curveview.py`（历史延续，自测与打包脚本都引它），产品名与
> 可执行文件名是 **PingPlot**。

## 运行

Windows（PowerShell）下优先用项目自带的启动器，它指向已装好依赖的解释器；
CSV 文件也可以直接拖到 `run_curveview.bat` 上：

```powershell
.\run_curveview.bat
.\run_curveview.bat --csv a.csv
```

若要用自己的 Python，先确认 `python -c "import numpy, PySide6, pyqtgraph"` 能跑通。
PowerShell 里的 `python` 若指向 `%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe`
（微软商店的占位别名），里面没有依赖；要么先 `python -m pip install -r requirements.txt`，
要么改用上面的启动器。

通用写法（已装好依赖的 Python）：

```powershell
python -m pip install -r requirements.txt
python curveview.py
```

## 命令行与无头导出（给脚本 / AI）

不开窗口、不进事件循环，跑完即退；结果用退出码与 stdout 反馈，适合被脚本或
AI 直接调用（不需要显示器：Windows 上窗口以隐藏方式离屏存在，Linux 服务器
自动改用 offscreen 插件）。

```powershell
# 只列列名后退出（0 日期 / 1 高度 / 2 温度 …）
python curveview.py --csv a.csv --list-columns

# 出图：扩展名定格式（png/jpg/webp/bmp/svg/pdf），默认 1600x900
python curveview.py --csv a.csv --select 高度,温度 --export-png out.png --size 1600x900 --theme light

# 出统计：每条可见曲线一行（.csv 给人看，.json 给程序读）
python curveview.py --csv a.csv --stats-out stats.csv --json

# 带区间：两端写数字或完整日期时间
python curveview.py --csv a.csv --ab "2026-07-01 10:00:00,2026-07-01 10:05:00" --stats-out ab.json --json

# 工程文件：把布局/样式/A-B/标记/事件整套存下来，下次原样打开
python curveview.py --csv a.csv --select 高度,温度 --save-project a.cvproj.json
python curveview.py --project a.cvproj.json                  # 直接开窗看
python curveview.py --project a.cvproj.json --export-png out.png --stats-out s.csv --json
```

- `--json` 把摘要打到 stdout，例如
  `{"ok":true,"curves":2,"series":2,"images":["..."],"stats_file":"..."}`；
  出错时原因走 stderr，退出码 2（列名写错还会给出相近的名字）。
- 一条曲线都没勾时自动全选全部数值列（摘要里 `auto_selected: true`）；用过
  `--select` 就不动。
- `--ab` 同时作用于统计与出图：图上会画出 A / B 两条竖线与区间标注。
- 出图走的是界面里“导出图片”的同一套渲染，两条路看到的结果一致。
- SVG 导出（以及复制到 Word 用的矢量）会把文字转成矢量轮廓：Qt 只写
  `font-family="Arial,SimSun"` 这种族列表和一个起点，Office 找不到就换默认
  字体、字距跟着重排。转轮廓后字形和位置由本机字体算出，任何渲染器都一致；
  代价是 Word/Illustrator 里不能再改文字内容。环境没有字体库时自动保留原文。
- 统计列：文件、曲线、横轴类型、起点、终点、点数、跨度、最小、最大、平均、
  中位、标准差、有效值、峰峰值、过零次数、斜率、首值、末值、变化量。

### 工程文件（`--project` / `--save-project`）

`.cvproj.json` 是界面里「文件 → 保存工程」的同一个格式：记的是数据文件清单 +
绘图区/子图布局 + 每条曲线的颜色线型 + X 轴与标题 + A/B 区间 + 书签标记 + 事件 +
派生列，不含数据本身（数据仍从原文件读）。

- `--project` 与 `--csv` 二选一：工程里已经记着数据文件清单，再给 `--csv` 说不清
  用哪份，直接报错退出。同理 `--columns` / `--x` 也不与 `--project` 合用，列选择
  与横轴由工程决定。
- 给了任何一个“产出文件”的参数（`--export-png` / `--stats-out` / `--save-project`）
  就是跑一趟拿结果，不开窗；只给 `--project` 才是“以这个现场开窗”。
- `--save-project` 可与 `--project` 合用，即“读入 → 命令行改 → 存回”；也可只配
  `--csv` 把一次配置固化成工程。
- 数据文件搬走了：`--relocate 目录` 让程序按文件名到新目录里找。无头模式不会弹
  “选新目录”的对话框（没人值守的进程里那是死锁），而是把缺失的文件逐个列到
  stderr 并提示用 `--relocate`。
- 命令行给的 `--rows/--cols` 优先于工程里记的布局。

## 自测与 lint

```powershell
./run_tests.ps1
python -m ruff check curveview.py cvtheme.py cvmodel.py cvstats.py cvstream.py cvlog.py cvprocess.py cvxlsx.py
```

`selftest_curveview.py` 为离屏自测（`QT_QPA_PLATFORM=offscreen`），CI 也在 Windows 上跑同一脚本。

## 交互耗时埋点（排查卡顿）

界面操作慢/卡死时，开埋点抓每个环节的耗时：

```powershell
.\run_curveview.bat --profile
# 或：设环境变量后正常启动（PowerShell 写法）
$env:CVPROFILE = "1"; .\run_curveview.bat
```

日志写到 `%LOCALAPPDATA%\curveview\logs\curveview-profile-<日期>.log`：

- 每个环节一行，**逐条落盘**，卡死也留得住卡之前的数据；
- 某环节超过 500ms，看门狗自动把当时的主线程调用栈写进日志，直接指出卡在哪；
- 退出时（或在 profile 日志末尾）有汇总：各环节的 次数 / 总耗时 / 最大 / 平均。

埋点默认关闭、关闭时零开销。要改卡死阈值用 `CVPROFILE_WARN_MS`（默认 500），
要指定日志路径用 `CVPROFILE_LOG`。自测里的源码文本检查会对带埋点的方法 `inspect.unwrap`，
所以给生产方法加埋点装饰器时不必担心破坏这类断言。

## 标记（时刻竖线）

工具栏 **标记 → 添加标记** 在某一时刻打一条竖线，全区子图同步。
（和下面「数据点标记」不是一回事：那个是曲线上采样点的小图形。）

添加时：

- **定位条件**：与「筛选数据」同一套规则（列 + 运算符 + 阈值），取第一个满足
  条件的采样点作为标记；不勾选就按当前 A 游标或视野中心。
- **名称可留空**：竖线旁不写名字，只留读数与时刻。
- **读数**：默认显示，样式与 A-B 的 A 一致——曲线交点处打一个圆点，读数小方框
  贴在交点旁边（靠边自动翻到另一侧），时刻块贴在横轴刻度行；可在 **标记 →
  管理标记** 里逐条关掉。
- **简化显示**：不画贯穿全高的虚线、不画轴下时刻块与顶部名字块，只留曲线交点
  圆点和一个三行读数框（名称 / X: … / Y: …）。简化形态同样可以关读数，关掉后
  只剩交点圆点。

所有形态都保持"文字像素大小不随缩放变化"：名字块与时刻块用场景坐标贴边，读数框
跟着数据点走但字高固定。

工具条 **标记** 下拉里还有 **管理标记…**（改名/开关读数与简化/删除）和
**清空标记**（一次清掉本区全部，清前会问一句，可撤销）。竖线可以直接拖：靠近
任意竖线（A/B 或标记）时光标变成左右双箭头，此时按 ←/→ 就把那条线挪到相邻
采样点，不需要先点一下或拖一下。

## 数据点标记

菜单 **绘图样式**（顶部菜单）里「数据点」一栏，管两件事：

- **显示数据点标记**：总开关，默认关。开了以后每条可见曲线在**每个采样点**上
  打标记；
- **标记大小**：相对百分比，100% = 随子图尺寸自动（和曲线线宽同一口径，多格
  布局下大小协调）。

**点太多会实时隐藏**：每个采样点都画一个 symbol，几千个点挤在几百像素里只会
叠成一条粗带。所以画不画是**跟着视野实时判断**的：`PlotCanvas` 在每次 X 轴
缩放/平移后（防抖 140ms）数一遍当前窗口里的点，超过 3000 就把 symbol 摘掉，
缩回点数少的一段又自动挂回来——开关本身不动，右下角浮出的提示条只在你"缩出去"的那一下
提示一句「已暂时隐藏数据点标记（放大后自动恢复）」。样式对话框里的提示也用
同一套数：它显示的是**当前应用范围、当前视野**里的点数。

改标记/线宽/网格这类样式不会动缩放——用户放大到某一段看细节，改完样子视野
还是那一段（只有切对数轴这种换了量纲的才重新按数据算）。

**形状是逐条曲线的属性，和颜色一样**：载入数据时按列自动分配（空心圆 / 方块 /
三角 / 菱形 / 实心圆 / 叉 / 十字，同一条数据里不重样）；往一格子里再加曲线时，
新曲线会挑一个这格还没用过的形状。要改去 **更改曲线** 的「标记」列（选
「（自动）」就交回本格轮流分配），或直接右键工作区里的那条曲线打开「曲线样式」
（颜色、线型、点形状在同一个窗里）。

**图例里也画标记**：图例样例是自绘的（`_MarkLegendSample`），一小段线 + 该曲线
的形状，形状和"曲线上这一屏画不画点"解耦——被点数上限临时藏起来时，图例照样
能看出谁是谁。总开关关掉时图例不画形状（那时曲线上确实没有点）。

## 界面语言

**视图 → 语言 → 中文 / English**，点一下即时切换整站界面（菜单、对话框、按钮、
表头、提示、命令行 `--help` 都跟随），并写进偏好文件，下次启动沿用。翻译集中在
`cvi18n.py`：内部 key（线型 `solid`、标记 `o_open`、筛选条件等）不翻译，数据列名、
文件名、图例名、自定义标题也永不翻译——切换语言不影响数据与工程。

## 更改曲线

右键子图 → **更改曲线…**，一张表管完：每行一条曲线，列是 **显示 / 数据组 /
X 轴 / Y 轴 / 图例名 / 颜色 / 线型 / 标记 / 独立Y / 删除**。数据组和列名分两列，
不再把「文件名/列名」拼进一个格子（长文件名会把列名挤没）。表格上方还有
**本子图横轴**：各行的 X 轴选「跟随子图」时用它；某一行单独选了别的列，就
只有那一条按自己的横轴画（混用时轴标题会写成「X（各曲线不同：…）」）。

## 标题

右键子图 → **更改标题…**，一扇窗改三样：子图标题、横轴标题、纵轴标题。
留空即用自动值（横轴是所选列名，纵轴按样式/堆叠状态），占位文字会把自动值
写出来。三个标题都进工程文件与撤销栈。

实现要点：标记就是 `PlotDataItem` 自带的 `symbol`（`setSymbol` / `setSymbolSize` /
`setSymbolBrush` / `setSymbolPen`），跟着 `setData` 一起走，不另铺图层，所以
归一化、堆叠、独立轴、显隐、切主题都自动同步。

## AB 统计表

底栏表格按「子图 / 曲线 / 起点 / 终点 / 间隔 / 数据量 / 初值 / 终值 / 增量 /
峰值 / 谷值 / 峰值点 / 谷值点 / 均值 / 中位数 / 标准差 / 峰峰值 / 斜率 / RMSE /
主频 / 积分」给出区间指标，列宽随窗口等比铺满；窗口特别窄时出现横向滚动条。

## 界面主题

菜单 **视图 → 界面主题** 切换，立即生效并记住，下次启动沿用：

| 主题 | 观感 | 适合 |
|---|---|---|
| 浅色（默认） | 白底、近黑字、蓝强调 | 打印、截图进报告 |
| 暗黑 | 石墨灰底、亮字、亮蓝强调 | 长时间盯屏、暗光机房 |
| 午夜蓝 | 深蓝底、青蓝强调 | 与深色桌面/开发环境协调 |
| 暖砂 | 米色底、赭石强调 | 白天强光、少一点蓝光 |
| 高对比 | 纯黑底、白字、黄强调 | 投影、现场强光 |

实现要点：

- `cvtheme.py` 里每套主题只写 11 个基础色 + 20 色调色板 + 3 个标记色；悬停/选中/
  禁用/表头/图例底/轴下时间块等都由 `mix()`、`shade()` 从基础色派生，一套主题
  二十多个色值不用手工凑。加主题只需在 `THEMES` 里加一段。
- 切换时 `apply_theme()` 先更新 `curveview` 的主题全局名（之后新建的图元自动用新色），
  再换全局 QSS 与 pyqtgraph 背景/前景，最后让每个画布 `refresh_theme()` 重刷已画出的
  底色、坐标轴、图例、标注与 AB/标记读数框。
- **曲线颜色属于数据身份，不会整体跟着换**：只有"当初由调色板自动分配"的颜色按索引
  换成新主题同位置的色（暗色主题整组提亮），用户手动指定的颜色原样保留——来回切
  主题不会把颜色越改越偏。
- 偏好存在 `%LOCALAPPDATA%\curveview\settings.json` 的 `theme` 键里，不写注册表；
  文件损坏或缺失就退回浅色，不影响启动。

## 版本号

**唯一来源是 `cvapp.py` 顶部的 `APP_VERSION`**（拆分后从 `curveview.py` 下沉过去，
`cv.APP_VERSION` 仍可用），其余全部自动跟：

| 用处 | 怎么取 |
|---|---|
| 窗口标题、「关于」对话框 | 直接读 `APP_VERSION` |
| exe 文件属性（右键 → 详细信息） | `curveview.spec` 按 `APP_VERSION` 生成 `version_info.txt` |
| 安装包版本、`PingPlot_win7_setup_<版本>.exe`（Win7 分支带 win7） | `build_installer.bat` → `tools/read_version.py` → `/D` 传给 ISCC |
| 便携包名 `PingPlot_win7_portable_v<版本>.zip`（Win7 分支带 win7） | `build_exe.bat` 同上 |

发版前用一个脚本把上面四处版本、自测、lint、词表、产物冒烟全查一遍，
任一失败退出码为 1：

```powershell
python tools/preflight.py             # 源码 + 产物，31 项
python tools/preflight.py source      # 只查源码（打包前）
python tools/preflight.py artifacts   # 只查产物（打包后）
python tools/preflight.py source --no-selftest   # 迭代时跳过 40 秒自测
```

产物阶段会真跑绿色版和解压后的便携版：中文列名、无头出图的 JSON 摘要与
1200×700 尺寸、`--size 0x0` 退 2、zip 条目数对齐。安装包只核对版本资源，
不做实际安装（会改注册表与程序目录）。

> 当前版本是 **1.4.39**（Win7 分支，**已打包**：`dist/PingPlot_win7/`、
> `PingPlot_win7_portable_v1.4.39.zip`、`dist_installer/PingPlot_win7_setup_1.4.39.exe`）。
> v1.4.39：Win7 分支打包产物统一带 `win7` 命名（目录 `dist/PingPlot_win7/`、便携包
> `PingPlot_win7_portable_v<版本>.zip`、安装包 `PingPlot_win7_setup_<版本>.exe`），与 main
> 的 `dist/PingPlot` 区分；修 Win7 版坐标轴线与边框不重合：pyqtgraph 0.14 起轴线向 ViewBox
> 外偏 1px 贴住框线，Win7 用的 0.13.3 仍画在边界上留出 1px 缝，现已在旧版补齐相同偏移。
> v1.4.38：修 Win7 兼容版的两处观感差异——Qt5 在中文系统的默认界面字体是宋体 9pt
> （Qt6 是微软雅黑 UI 9pt），且默认不开启高 DPI 缩放（Qt6 默认开启），导致界面字体
> 变宋体、坐标轴和边框线相对偏细；现已在兼容层固定微软雅黑 UI 9pt，并开启 Qt5 高 DPI
> 缩放及 PassThrough 舍入，与正式版在同一屏幕缩放下保持一致。
> v1.4.37：① **Windows 7 兼容**——Win7 上只能用最后支持它的 Python 3.8 + Qt 5.15，
> 本版新增 `win7_compat/PySide6` 兼容层（底层 PySide2 5.15.2.1）与 `cvqt` 启动补丁，
> 源码继续按 PySide6 写、打包版与运行时的 Qt6/PySide6 差异集中在兼容层；
> 修复了 Qt5 下菜单子项被提前回收、`QPdfWriter` 页尺寸 API、3D 文本字体族、
> 图例字体回退链等兼容问题。② **大文件后台载入 + 进度条**——打开或批量拖入数据文件时，
> 解析与 numpy 转换移到后台线程，主界面保持响应并弹出模态进度条（当前文件名、第几个/
> 共几个、百分比），可点取消（当前文件收尾后停止后续文件）；解析完成回主线程再套改名、
> 派生列、配色并刷新界面，可撤销。正式版（Python 3.13 + PySide6）同样生效。
> v1.4.36：多个数据组自动配色改为**按组轮转**——每组从调色板不同位置起排（接上一组
> 用过的色位、避开已有组起始色），同名列在不同文件里不再被迫同色；组内新增列与
> 重载新增列优先取全工作区未用色，用户手改颜色、工程还原颜色与撤销恢复均保持稳定。
> v1.4.35 两块更新：① 交互三项——点子图自动高亮并定位工作区数据组名，
> 清除绘图区（本格 / 本区 / 整个工作区）同步清空子图标题，单击组名行切换展开/折叠；
> 同时取消原「双击树列高亮/变暗曲线」功能；② 大文件性能优化——大文本按块批量解析
> （36MB 基准加载 40.8s→3.1s）、非默认 X 轴折线按段抽稀（43 万点单帧不再几百毫秒）、
> 刷新/联动/移除复用缓存并去掉重复刷新（勾选加曲线约 0.24s、拖动缩放帧约 13ms、
> 移除一组约 0.1s）。另新增曲线剪贴板：Ctrl+C 复制 / Ctrl+X 剪切本子图可见曲线，
> 点目标子图后 Ctrl+V 粘贴（跨绘图区可用）；启动脚本改指向带依赖的 Python 环境。
> v1.4.34 三项更新：① 修掉工作区折叠后仍露出一截被压扁组名的问题（折叠时组名行栈
> 没跟着树一起隐藏）；② 「经纬高→北东天」页扩成通用**坐标转换**页，新增斜距、方位角、
> 俯仰角、地距、通视五种方法（共享同一组输入、参考点三框合并到一行，界面更紧凑）；
> ③ 北/东/地距/斜距输出改 **km**、天向高度差保持 m，列名带单位后缀（缩放放在表达式层，
> 旧工程回放不受影响）。另外教程数据提示图四行说明改为随界面语言切换。
> v1.4.33 三条反馈：① 3D 图例名按像素测宽、整块右对齐，长名在窄格里也能完整显示
> （放不下才截断补省略号）；② 新建窗口/绘图区默认改成 **2×2** 布局（命令行不指定
> 行列就保留默认，频谱/放大等单图仍显式 1×1）；③ 「关于」窗口扩成带 9 张示意图的
> 详细使用教程（HTML + QPainter 现画、随主题与语言变化）。同时修掉 2×2 暴露的三个
> 真实缺陷：整区复制时可视范围被联动覆盖、收起子图载入工程后翻倍、A/B 贴边读数框
> 因坐标系混用飞出子图。
> v1.4.32 是一轮代码审查的修复版：大文件（>1.5MB）无 BOM 中文 CSV 的 128KB 样本
> 按字节截断半个字符时不再降级 latin-1（列名/曲线名不再乱码）；虚线 SVG 展开后
> 属性间保留空格，导出文件恢复为合法 XML；xlsx 写出器清洗非法控制字符、正确处理
> NaN/Inf 与数值标量、表名去重并转义；带时区 ISO 时间按真实偏移换算；列改名时
> 带「日期」后缀的曲线横轴、子图横轴、筛选依据轴与收起的子图一起迁移；表达式
> 拒绝复数与超大常量指数、col() 列名正确转义、中文列名子串不再误替换；SVG 路径
> 支持相对命令与 Z 闭合；畸形工程 JSON 返回载入失败提示而不是抛异常。
> v1.4.31 修 3 条反馈：① 3D 图例的样例线收到 20px，与 2D 图例等长（1.4.26 为了
> 看清线型拉到 ~72px，比文字还长一截）；② 非默认 X 轴（折返横轴）的二维图改回
> 按原始行序画参数折线——按列聚合会把来回折返的回环压成一列一条竖条的实心色带；
> ③ 子图右键「显示方式」新增「取消同步缩放」：勾上后这一格退出联动，别的子图缩放
> 时不跟着缩放，3D 页和非默认 X 轴的 2D 图也不再随之按时刻窗改数据范围（勾上时
> 清掉自身的时刻窗口、恢复完整数据；工程保存与撤销都会记住这个开关）。
> v1.4.30 把三键符号退回 17px（26px 在 32px 格子里太满），并把左边软件图标、
> 菜单文字、右边三键的中线统一到 16：菜单项下移 4px（不能再靠 `QMenuBar::item`
> 的 padding，得用菜单栏自身的 padding），三键则改成菜单栏里自己定位的子控件
> ——否则它们会跟着这 4px 一起往下掉、离开窗口上沿，贴边就不变色了。
> v1.4.29 让三键占满菜单栏高度、顶到窗口 y=0、彼此不留缝：**鼠标贴到窗口最上沿**
> 时不再落在菜单条上，而是真的悬停在键上，所以既点得到、也会像普通按钮一样变色
> （关闭键仍是红底）。符号放大到 1.5 倍那一条在 1.4.30 已按用户意见退回。
> v1.4.28 把工作区顶上那条组名改成"行栈"：滚出视口的组名按顺序一行一个摞在
> 列表上方，最后一行就是正在看的那一组，前面几组也一起摆着——点哪一行就展开并
> 跳回哪一组（组多时最上面折成「↑ 前面还有 N 组」，点开是菜单）。顶上没滚出去
> 的组时只写「N 个数据组」，不占多余的行。
> v1.4.27 先把那条常驻组名条换成"用树表头吸顶"：表头不参与滚动，滚进某组曲线
> 里就显示那一组的组名（箭头 + 名字 + 曲线数），点一下跳回该组。
> v1.4.26 修 4 条反馈：按列绘制补缝同时看"横向缝"和"同一 x 上的纵向跳"，
> 陡坡/跳变处不再断成一串短划；图例拖出子图后改由绘图区浮层绘制，压在
> 其他子图之上，双击收回；3D 图例样例线再加长一倍到约 72 像素。
> v1.4.25 按一批 13 条反馈落地：新增子图/曲线沿用兄弟子图的横轴窗口；撤销重做
> 提速（27 格 6 万行 undo 0.46s→0.12~0.21s）并进「视图」菜单；工作区折叠态不再
> 被勾曲线/点子图重置；按列绘制的跳变空白段按屏幕空隙补缝；3D 子图与非默认 x 轴
> 子图按其他子图缩放后的**时间范围**筛数据；「复制子图到新绘图区」对 3D 子图生效；
> 右键可一键清除本格/全区数据提示；筛选范围改小后越界提示隐藏而非贴边；出图线宽
> ×1.6 让 Word 里不再发细发淡；图例可拖到子图外仍在最上层、且全透明无边框；游标
> 菜单支持连续勾选并加「全部关闭」；3D 图例线段加长。
> v1.4.24 加数据提示（Shift+左键在曲线上打点）：角贴点、可拖动、无列名。
> v1.4.16 汇总自 1.4.15 打包后的一批改动：SVG 导出保真（汉字轮廓/字距、虚线实体化、
> 散点与标记矢量）、标记/筛选/书签跨绘图区共享、整区与子图复制保留坐标范围、
> 数据组与列名重命名（不改原文件）、设置关闭保存下次沿用、边界读数布局、
> 抗锯齿按路径像素长度、窗口几何夹取、文件区双击载入 json 工程。
> v1.4.15 修 3D 曲线子图的字不跟「绘图样式」走：3D 的刻度/轴名/图例/读数框
> 是自绘 TextItem，以前只换了字号基准、没设 QFont，字体族与加粗/斜体完全
> 无效，字号也要等下次缩放才更新；现在与 2D 刻度共用 `_ui_font`，样式一改
> 立刻重画。
> v1.4.14 只修一个**只有绿色版才暴露**的坑：PyInstaller 窗口版（`console=False`）
> 里 `sys.stdout` / `sys.stderr` 都是 `None`，`print` 会抛 `AttributeError`，而
> `--list-columns` 与无头摘要正好走这两条路——`main()` 入口补一个 `_NullStream`。
> v1.4.13 命令行补工程文件（`--project` / `--save-project` / `--relocate`）；
> v1.4.12 加无头子命令（`--export-png` / `--stats-out` / `--ab` / `--size` /
> `--json` / `--theme`），详见上文「命令行与无头导出」。
> v1.2.14 及之前：中英文即时切换（视图 → 语言），即时生效、写入偏好；数据列名/
> 文件名/图例/自定义标题不会被误翻；短词不误伤、tooltip/placeholder/主题名等整句翻译。

发版只改一处：

```python
APP_VERSION = "1.4.38"     # cvapp.py 顶部
```

采用语义化三段式（`主.次.修订`）：修 bug 加修订号、加功能加次版本、界面/数据格式不兼容才动主版本。

## Windows 打包（无需 Python 即可运行）

两种分发形态，都是本地大文件、不入 git：

| 产物 | 体积 | 用途 |
|---|---|---|
| `dist/PingPlot_win7/PingPlot.exe` | 143 MB（240 文件） | 绿色版（Win7 兼容版），双击即用，整个文件夹可拷走 |
| `PingPlot_win7_portable_v1.4.39.zip` | 约 53 MB | 绿色版的压缩包（顶层 `PingPlot_win7/`），方便发给别人 |
| `dist_installer/PingPlot_win7_setup_1.4.39.exe` | 约 35 MB | 安装包：开始菜单 + 桌面快捷方式 + 卸载项 |

zip 是 `dist/PingPlot_win7` 的原样压缩；安装包把同一份目录装到 `%LOCALAPPDATA%\Programs\PingPlot`（或 Program Files），
安装包最低系统设为 Windows 7 SP1 x64（`MinVersion=6.1sp1`），Win10+ 同样可用。

### Windows 7 兼容版（Python 3.8 + PySide2 / Qt 5.15）

Qt 6 / PySide6 不支持 Windows 7，Win7 最后可用的是 Python 3.8 + PySide2 5.15
（Qt 5.15）。本项目把两套差异全部收在 `win7_compat/PySide6/`：Python 3.8 环境里
`import PySide6` 实际拿到的是 PySide2 的转发模块，源码不用改 import；`cvqt.py`
在 Python < 3.9 时把 pyqtgraph 锁到 `PySide2` 后端。打包配置 `curveview.spec`
在 Python < 3.9 下自动加入 `win7_compat` 并排除 Qt5 用不到的大模块（WebEngine、
QML、Quick、3D、Charts、Multimedia、Sql、Network 等）。

- 构建环境：Python 3.8.10（x64）＋ `PySide2==5.15.2.1`、`numpy==1.21.6`、
  `pyqtgraph==0.13.3`、`pyinstaller==5.13.2`（固定版本见 `requirements-win7.txt`，
  安装：`<py38>\python.exe -m pip install -r requirements-win7.txt`）。
- `build_exe.bat` **默认优先使用** `%USERPROFILE%\.workbuddy\py38win7\python\python.exe`
  （也可用环境变量 `PINGPLOT_PY38` 指定），找不到才退回 Python 3.13 + PySide6
  （那只适合 Win10+）。产物在 `dist/PingPlot_win7/PingPlot.exe`，可整体拷到 Win7 SP1 x64。
- Win7 运行时需要的 VC++ 2015-2019 x64 运行库（`vcruntime140.dll` /
  `vcruntime140_1.dll`）会随包带上；系统需为 Win7 SP1 x64。
- 手工打包：`<py38>\python.exe -m PyInstaller curveview.spec --noconfirm --clean`
  （在源码根目录执行即可）。
- 正式版：Python 3.13 + PySide6，直接在 `win10+` 运行与打包，不受这套兼容层影响。

### 绿色版

```powershell
python -m pip install pyinstaller
python -m PyInstaller curveview.spec --noconfirm --clean
# 或直接双击 build_exe.bat（读版本号、按需生成图标、可选压 zip）
```

- `curveview.spec`：PyInstaller 配置（onedir；应用名/版本/图标都从源码与 `assets/` 读取，不硬编码）
- `build_exe.bat`：一键打包，产物在 `dist/PingPlot_win7/`（Win7 分支命名带 win7）
- `assets/pingplot.ico`：exe 内嵌图标，由 `tools/make_icon.py` 从 `_app_icon_pixmap()` 逐尺寸渲染后合成
- 绿色版是**窗口程序**（`console=False`）：双击不弹黑窗，命令行参数照常可用。因为
  没有控制台时 `sys.stdout`/`sys.stderr` 是 `None`，`main()` 启动时补了空流；输出被
  重定向到管道/文件时自动转 UTF-8（终端里仍用系统代码页，免得 cmd 花屏）。

### 安装包（Inno Setup）

前置：`winget install JRSoftware.InnoSetup`，且已由上面生成 `dist/PingPlot_win7`。

```powershell
# 双击 build_installer.bat，或手动：
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" /DMyAppVersion=1.0.0 `
    /DMyAppVersion4=1.0.0.0 installer\pingplot.iss
```

- `installer/pingplot.iss`：LZMA2 极限压缩 154MB→43MB；**默认「仅为我安装」免管理员**，安装时可切「为所有用户」；覆盖安装先删 `_internal` 防旧 DLL 残留；AppId 固定，升级替换而非并存
- `installer/ChineseSimplified.isl`：简体中文消息文件（Inno 官方包不含中文，取自 jrsoftware/issrc）
- `.iss` 里的 `#define MyAppVersion` 只是直接调 ISCC 时的兜底，正常走 bat 会被源码版本覆盖
- 产物未做代码签名，首次运行会弹 SmartScreen「未知发布者」
- 图标同时写进 exe 与 setup.exe：`SetupIconFile=..\assets\pingplot.ico`

## 模块

- `curveview.py`：主程序/入口、UI、绘图区
- `cvtheme.py`：5 套预设主题（浅色/暗黑/午夜蓝/暖砂/高对比）、颜色派生、QSS 模板
- `cvmodel.py`：Annotation / PlotStyle 轻量模型
- `cvstats.py`：曲线统计纯函数
- `cvheadless.py`：无头导出（`--export-png` / `--stats-out`），不开窗、跑完即退
- `cvproject.py`：工程文件（`.cvproj.json`）读写，命令行 `--project/--save-project` 也走这里
- `cvstream.py`：文本解码/切行/流式解析
- `cvlog.py`：日志与异常记录
- `cvprocess.py`：滤波/平滑/重采样
- `cvxlsx.py`：统计报告 .xlsx 写出（标准库）
- `tools/make_icon.py`：生成多尺寸 `.ico`
- `tools/read_version.py`：向打包脚本输出 `应用名|版本|四段版本`
- `tools/make_zip.py`：把 onedir 产物压成便携 zip
- `tools/preflight.py`：发版前冒烟检查，分 `source` / `artifacts` / `all` 三段
