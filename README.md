# CurveView

飞行试验/遥测曲线的查看器（PySide6 + pyqtgraph）。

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

## Windows 打包（无需 Python 即可运行）

两种分发形态，都是本地大文件、不入 git：

| 产物 | 体积 | 用途 |
|---|---|---|
| `dist/curveview/curveview.exe` | 154 MB（313 文件） | 绿色版，双击即用，整个文件夹可拷走 |
| `curveview_portable_v90.zip` | 61 MB | 绿色版的压缩包（顶层 `curveview/`），方便发给别人 |
| `dist_installer/curveview_setup_v90.exe` | 43 MB | 安装包：开始菜单 + 桌面快捷方式 + 卸载项 |

三者的关系：zip 是 `dist/curveview` 的原样压缩；安装包把同一份目录装到 `%LOCALAPPDATA%\Programs\CurveView`（或 Program Files）。

### 绿色版

```powershell
python -m pip install pyinstaller
python -m PyInstaller curveview.spec --noconfirm --clean
# 或直接双击 build_exe.bat（会清理旧构建并可选压缩成 zip）
```

- `curveview.spec`：PyInstaller 配置（onedir 模式，排除 QtWebEngine/Pdf 等未用模块）
- `build_exe.bat`：一键打包脚本，产物在 `dist/curveview/`

### 安装包（Inno Setup）

前置：`winget install JRSoftware.InnoSetup`，且已由上面生成 `dist/curveview`。

```powershell
# 双击 build_installer.bat，或手动：
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\curveview.iss
```

- `installer/curveview.iss`：安装脚本（LZMA2 极限压缩 154MB→43MB；**默认"仅为我安装"免管理员**，安装时可切"为所有用户"；覆盖安装先删 `_internal` 防旧 DLL 残留；AppId 固定，升级会替换而非并存）
- `installer/ChineseSimplified.isl`：简体中文消息文件（Inno 官方包不含中文，取自 jrsoftware/issrc）
- 发版时改 `.iss` 顶部的 `#define MyAppVersion` / `OutputBaseFilename`
- 产物未做代码签名，首次运行会弹 SmartScreen"未知发布者"
- 安装包与绿色版是两套交付物，发版时各自重建

## 模块

- `curveview.py`：主程序/入口、UI、绘图区
- `cvtheme.py`：颜色、调色板、QSS
- `cvmodel.py`：Annotation / PlotStyle 轻量模型
- `cvstats.py`：曲线统计纯函数
- `cvstream.py`：文本解码/切行/流式解析
- `cvlog.py`：日志与异常记录
- `cvprocess.py`：滤波/平滑/重采样
- `cvxlsx.py`：统计报告 .xlsx 写出（标准库）
