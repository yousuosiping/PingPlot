@echo off
chcp 65001 >nul
rem ============================================================
rem  PingPlot 一键打包脚本（生成绿色便携版）
rem  产物：dist\PingPlot_win7\  （PingPlot.exe + 依赖；Win7 分支命名带 _win7）
rem  Win7 兼容版：自动优先使用 Python 3.8 + PySide2（Qt5）；无该环境时退回
rem  正式版 Python 3.13 + PySide6（仅 Win10+）
rem  可选：压缩成 PingPlot_win7_portable_v<版本>.zip
rem
rem  应用名与版本号从 curveview.py 的 APP_NAME / APP_VERSION 读取，
rem  本脚本不硬编码版本；发版只改源码那一处。
rem ============================================================
setlocal
cd /d "%~dp0"

rem 默认打 Win7 兼容版：Python 3.8 + PySide2(Qt5.15)。可用 PINGPLOT_PY38 指定
rem 该环境；找不到再退回正式版（Python 3.13 + PySide6，仅支持 Win10+）。
set "PY="
if defined PINGPLOT_PY38 set "PY=%PINGPLOT_PY38%"
if not defined PY if exist "%USERPROFILE%\.workbuddy\py38win7\python\python.exe" set "PY=%USERPROFILE%\.workbuddy\py38win7\python\python.exe"
if not defined PY set "PY=C:\Users\zhouping\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" set "PY=C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "%PY%" (
    echo [ERROR] 找不到 Python：%PY%
    echo 请修改本脚本顶部的 PY 变量指向本机 python.exe
    pause
    exit /b 1
)

"%PY%" -c "import numpy, PySide6, pyqtgraph, PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 缺少打包依赖：numpy / PySide6 / pyqtgraph / PyInstaller
    echo     %PY%
    echo 请运行: "%PY%" -m pip install -r "%~dp0requirements.txt" PyInstaller
    pause
    exit /b 1
)

for /f "usebackq tokens=1,2,3 delims=|" %%a in (`"%PY%" tools\read_version.py`) do (
    set "APPNAME=%%a"
    set "APPVER=%%b"
)
if not defined APPNAME (
    echo [ERROR] 读取版本信息失败（tools\read_version.py）
    pause
    exit /b 1
)
echo [*] 应用：%APPNAME%  版本：%APPVER%

rem 图标：缺失时先从源码绘制逻辑生成
if not exist "assets\pingplot.ico" (
    echo [*] 生成图标 assets\pingplot.ico ...
    "%PY%" tools\make_icon.py
)

echo [*] 清理旧的构建缓存...
if exist build rmdir /s /q build
set "DISTDIR=dist\%APPNAME%_win7"

if exist "%DISTDIR%" rmdir /s /q "%DISTDIR%"

echo [*] 开始打包（onedir，首次约 1-3 分钟）...
"%PY%" -m PyInstaller curveview.spec --noconfirm --clean
if errorlevel 1 (
    echo [ERROR] 打包失败
    pause
    exit /b 1
)

if not exist "%DISTDIR%\%APPNAME%.exe" (
    echo [ERROR] 未找到产物 %DISTDIR%\%APPNAME%.exe
    pause
    exit /b 1
)

echo.
echo [OK] 打包完成：%DISTDIR%\%APPNAME%.exe
echo.

rem 询问是否压成 zip 便携包
set "ZIPNAME=%APPNAME%_win7_portable_v%APPVER%.zip"
set /p MKZIP="是否压缩成 %ZIPNAME%？(y/N): "
if /i "%MKZIP%"=="y" (
    echo [*] 正在压缩...
    "%PY%" tools\make_zip.py "%DISTDIR%" "%ZIPNAME%"
    if exist "%ZIPNAME%" echo [OK] 便携包：%ZIPNAME%
)

echo.
echo 完成。双击 %DISTDIR%\%APPNAME%.exe 即可运行；
echo 也可把整个 %DISTDIR% 文件夹拷到别的机器（无需装 Python）。
pause
