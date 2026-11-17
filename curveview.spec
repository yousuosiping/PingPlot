# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：curveview 飞行试验曲线查看器（onedir 绿色版）。

用法（在本目录）：
    python -m PyInstaller curveview.spec --noconfirm --clean

产物：dist/curveview/ 目录，curveview.exe 双击即可运行。
"""
from PyInstaller.utils.hooks import collect_submodules

# 只收实际用到的本地模块；QtSvg 为可选矢量导出，交给 hook 自动处理。
hiddenimports = []
for _m in ("cvtheme", "cvmodel", "cvstats", "cvstream", "cvlog",
           "cvprocess", "cvxlsx"):
    hiddenimports += collect_submodules(_m)

block_cipher = None

a = Analysis(
    ["curveview.py"],
    pathex=["."],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 用到的都显式列出，避免 PyInstaller 误收 torch/tkinter 等无关大包
    excludes=[
        "tkinter", "matplotlib", "scipy", "pandas", "IPython", "jupyter",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngine", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
        "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml",
        "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="curveview",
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
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="curveview",
)
