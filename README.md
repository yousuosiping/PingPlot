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
python -m ruff check curveview.py cvtheme.py cvmodel.py cvstats.py cvstream.py cvlog.py
```

`selftest_curveview.py` 为离屏自测（`QT_QPA_PLATFORM=offscreen`），CI 也在 Windows 上跑同一脚本。

## 模块

- `curveview.py`：主程序/入口、UI、绘图区
- `cvtheme.py`：颜色、调色板、QSS
- `cvmodel.py`：Annotation / PlotStyle 轻量模型
- `cvstats.py`：曲线统计纯函数
- `cvstream.py`：文本解码/切行/流式解析
- `cvlog.py`：日志与异常记录
- `cvprocess.py`：滤波/平滑/重采样
- `cvxlsx.py`：统计报告 .xlsx 写出（标准库）
