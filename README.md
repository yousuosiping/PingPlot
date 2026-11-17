# PingPlot

通用曲线查看器（PySide6 + pyqtgraph）：CSV / 文本 / Excel 导入，多子图对比、
AB 游标统计、频谱、3D 正交投影、事件与书签标记。

> 源码主文件名仍是 `curveview.py`（历史延续，自测与打包脚本都引它），产品名与
> 可执行文件名是 **PingPlot**。

## 运行

```powershell
python -m pip install -r requirements.txt
python curveview.py
```

## 自测与 lint

```powershell
./run_tests.ps1
python -m ruff check curveview.py cvtheme.py cvmodel.py cvstats.py cvstream.py cvlog.py cvprocess.py cvxlsx.py
```

`selftest_curveview.py` 为离屏自测（`QT_QPA_PLATFORM=offscreen`），CI 也在 Windows 上跑同一脚本。

## 版本号

**唯一来源是 `curveview.py` 顶部的 `APP_VERSION`**，其余全部自动跟：

| 用处 | 怎么取 |
|---|---|
| 窗口标题、「关于」对话框 | 直接读 `APP_VERSION` |
| exe 文件属性（右键 → 详细信息） | `curveview.spec` 按 `APP_VERSION` 生成 `version_info.txt` |
| 安装包版本、`PingPlot_setup_<版本>.exe` | `build_installer.bat` → `tools/read_version.py` → `/D` 传给 ISCC |
| 便携包名 `PingPlot_portable_v<版本>.zip` | `build_exe.bat` 同上 |

发版只改一处：

```python
APP_VERSION = "1.0.0"      # curveview.py 顶部
```

采用语义化三段式（`主.次.修订`）：修 bug 加修订号、加功能加次版本、界面/数据格式不兼容才动主版本。

## Windows 打包（无需 Python 即可运行）

两种分发形态，都是本地大文件、不入 git：

| 产物 | 体积 | 用途 |
|---|---|---|
| `dist/PingPlot/PingPlot.exe` | 154 MB（313 文件） | 绿色版，双击即用，整个文件夹可拷走 |
| `PingPlot_portable_v1.0.0.zip` | 61 MB | 绿色版的压缩包（顶层 `PingPlot/`），方便发给别人 |
| `dist_installer/PingPlot_setup_1.0.0.exe` | 43 MB | 安装包：开始菜单 + 桌面快捷方式 + 卸载项 |

zip 是 `dist/PingPlot` 的原样压缩；安装包把同一份目录装到 `%LOCALAPPDATA%\Programs\PingPlot`（或 Program Files）。

### 绿色版

```powershell
python -m pip install pyinstaller
python -m PyInstaller curveview.spec --noconfirm --clean
# 或直接双击 build_exe.bat（读版本号、按需生成图标、可选压 zip）
```

- `curveview.spec`：PyInstaller 配置（onedir；应用名/版本/图标都从源码与 `assets/` 读取，不硬编码）
- `build_exe.bat`：一键打包，产物在 `dist/PingPlot/`
- `assets/pingplot.ico`：exe 内嵌图标，由 `tools/make_icon.py` 从 `_app_icon_pixmap()` 逐尺寸渲染后合成

### 安装包（Inno Setup）

前置：`winget install JRSoftware.InnoSetup`，且已由上面生成 `dist/PingPlot`。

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
- `cvtheme.py`：颜色、调色板、QSS
- `cvmodel.py`：Annotation / PlotStyle 轻量模型
- `cvstats.py`：曲线统计纯函数
- `cvstream.py`：文本解码/切行/流式解析
- `cvlog.py`：日志与异常记录
- `cvprocess.py`：滤波/平滑/重采样
- `cvxlsx.py`：统计报告 .xlsx 写出（标准库）
- `tools/make_icon.py`：生成多尺寸 `.ico`
- `tools/read_version.py`：向打包脚本输出 `应用名|版本|四段版本`
- `tools/make_zip.py`：把 onedir 产物压成便携 zip
