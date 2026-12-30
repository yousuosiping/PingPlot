# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：PingPlot 曲线查看器（onedir 绿色版）。

用法（在本目录）：
    python -m PyInstaller curveview.spec --noconfirm --clean

产物：dist/PingPlot_win7/ 目录（Win7 分支专用命名，避免覆盖 main 的 dist/PingPlot），
PingPlot.exe 双击即可运行。

应用名、版本号、图标都由 cvapp.py / assets 提供，本文件不硬编码：
  APP_NAME / APP_VERSION  ── 从 cvapp.py 顶部常量正则读取（唯一来源）
  assets/pingplot.ico     ── tools/make_icon.py 生成（exe 内嵌图标）
"""
import os
import re
import sys

from PyInstaller.utils.hooks import collect_submodules

# ---- 从源码读取唯一版本来源（不 import，避免打包时拉起 PySide6）----------
_src_path = "cvapp.py" if os.path.exists("cvapp.py") else "curveview.py"
_src = open(_src_path, encoding="utf-8").read()
APP_NAME = re.search(r'^APP_NAME = "(.+?)"', _src, re.M).group(1)
APP_VERSION = re.search(r'^APP_VERSION = "(.+?)"', _src, re.M).group(1)

# ---- 版本资源：写进 exe 属性页（右键属性→详细信息可查）---------------------
_nums = [int(x) for x in re.findall(r"\d+", APP_VERSION)][:4]
_nums += [0] * (4 - len(_nums))
_ver = tuple(_nums)
_version_file = "version_info.txt"
with open(_version_file, "w", encoding="utf-8") as _f:
    _f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={_ver}, prodvers={_ver},
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([StringTable('080404B0', [
      StringStruct('CompanyName', '{APP_NAME}'),
      StringStruct('FileDescription', '{APP_NAME}'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', '{APP_NAME}'),
      StringStruct('OriginalFilename', '{APP_NAME}.exe'),
      StringStruct('ProductName', '{APP_NAME}'),
      StringStruct('ProductVersion', '{APP_VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
""")

# 只收实际用到的本地模块；QtSvg 为可选矢量导出，交给 hook 自动处理。
hiddenimports = []
for _m in ("cvtheme", "cvmodel", "cvstats", "cvstream", "cvlog",
           "cvprocess", "cvxlsx", "cvi18n", "cvconfig", "cvformat", "cvdata",
           "cvexpr", "cvui", "cvinput", "cvdialogs", "cvcanvas", "cvplot",
           "cvapp", "cvexport", "cvtree", "cvproject", "cv3dmath",
           "cvheadless", "cvstrings", "cvguide", "cvabout", "cvload",
           "cvqt", "cvsplash", "cvmat"):
    hiddenimports += collect_submodules(_m)

# 启动提示画面的配图（assets/splash/*.jpg）：运行时由 cvsplash 从资源目录读取
_splash_dir = os.path.join("assets", "splash")
_splash_datas = ([(_splash_dir, os.path.join("assets", "splash"))]
                 if os.path.isdir(_splash_dir) else [])

block_cipher = None

# Win7 版用 Python 3.8 + PySide2（Qt 5.15），源码的 `from PySide6...` 由
# win7_compat/PySide6 兼容层转发；正式版（Python 3.13 + PySide6）不加这个路径。
_pathex = ["."]
if sys.version_info < (3, 9) and os.path.isdir("win7_compat"):
    _pathex.insert(0, "win7_compat")

_excludes = [
    "tkinter", "matplotlib", "scipy", "pandas", "IPython", "jupyter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngine", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml",
    "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
]
if sys.version_info < (3, 9):
    # Win7 运行时是 PySide2：排除用不到的大模块（WebEngine 单个就近 100MB）
    _excludes += [
        "PySide2.QtWebEngine", "PySide2.QtWebEngineCore",
        "PySide2.QtWebEngineWidgets", "PySide2.QtWebChannel",
        "PySide2.QtWebSockets", "PySide2.QtQml", "PySide2.QtQuick",
        "PySide2.QtQuickWidgets", "PySide2.Qt3DCore", "PySide2.Qt3DRender",
        "PySide2.Qt3DInput", "PySide2.Qt3DLogic", "PySide2.Qt3DExtras",
        "PySide2.Qt3DAnimation", "PySide2.QtCharts", "PySide2.QtMultimedia",
        "PySide2.QtMultimediaWidgets", "PySide2.QtBluetooth",
        "PySide2.QtLocation", "PySide2.QtPositioning", "PySide2.QtSql",
        "PySide2.QtNetwork", "PySide2.QtTest", "PySide2.QtDesigner",
        "PySide2.QtHelp", "PySide2.QtUiTools", "PySide2.QtXmlPatterns",
        "PySide2.QtSerialPort", "PySide2.QtSensors", "PySide2.QtNfc",
        "PySide2.QtRemoteObjects", "PySide2.QtScxml", "PySide2.QtStateMachine",
        "PySide2.QtSensors", "PySide2.QtScript", "PySide2.QtScriptTools",
        "PySide2.QtOpenGL", "PySide2.QtPrintSupport", "PySide2.QtXml",
    ]

a = Analysis(
    ["curveview.py"],
    pathex=_pathex,
    binaries=[],
    datas=_splash_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 用到的都显式列出，避免 PyInstaller 误收 torch/tkinter 等无关大包
    excludes=_excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
if sys.version_info < (3, 9):
    # 源码以 `from PySide6...` 导入，PyInstaller 会把 PySide6 的 Qt hook 也跑一遍，
    # 而兼容层是纯 Python 包、实际二进制全来自 PySide2：于是 PySide6/plugins、
    # translations 被重复收一份，Qt 运行时辅助 DLL 也在根目录再拷一份。
    # 运行时只用 PySide2/ 下那套，这里丢掉重复项（纯 Python 兼容模块仍在 PYZ 里）。
    _dup_root = {"opengl32sw.dll", "d3dcompiler_47.dll", "libEGL.dll", "libGLESv2.dll"}

    def _keep(entry):
        dest = str(entry[0]).replace("/", chr(92))
        return not (dest.startswith("PySide6" + chr(92)) or dest in _dup_root)

    a.binaries = [x for x in a.binaries if _keep(x)]
    a.datas = [x for x in a.datas if _keep(x)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,          # GUI 程序：不弹黑色控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join("assets", APP_NAME.lower() + ".ico"),
    version=_version_file,  # exe 属性页里的版本号，与窗口标题同源
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    # Win7 分支的打包目录统一带 _win7，与 main（dist/PingPlot）区分开
    name=APP_NAME + "_win7",
)
