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

在当前机器已生成好交付物（大文件，未入 git，本地保留）：

- `dist/curveview/curveview.exe`：绿色版，双击即用，无需 Python
- `curveview_portable_v88.zip`：61MB 便携压缩包，解压即用

整个文件夹可拷到未装 Python 的 Windows 机器，无需任何运行环境。

重新打包（需先 `pip install pyinstaller`）：

```powershell
python -m PyInstaller curveview.spec --noconfirm --clean
# 或直接双击 build_exe.bat（会清理旧构建并可选压缩成 zip）
```

- `curveview.spec`：PyInstaller 配置（onedir 模式，排除 QtWebEngine/Pdf 等未用模块）
- `build_exe.bat`：一键打包脚本，产物在 `dist/curveview/`
- 说明：这是绿色便携版，不是需要安装的 `.msi` 安装包。若日后需要安装向导，
  可安装 Inno Setup 后用其向导打包 `dist/curveview` 目录。

## 模块

- `curveview.py`：主程序/入口、UI、绘图区
- `cvtheme.py`：颜色、调色板、QSS
- `cvmodel.py`：Annotation / PlotStyle 轻量模型
- `cvstats.py`：曲线统计纯函数
- `cvstream.py`：文本解码/切行/流式解析
- `cvlog.py`：日志与异常记录
- `cvprocess.py`：滤波/平滑/重采样
- `cvxlsx.py`：统计报告 .xlsx 写出（标准库）
