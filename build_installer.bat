@echo off
chcp 65001 >nul
rem ============================================================
rem  PingPlot 一键打安装包（Windows setup.exe）
rem  前置：先跑 build_exe.bat 生成 dist\PingPlot_win7
rem  产物：dist_installer\PingPlot_win7_setup_<版本>.exe
rem  依赖：Inno Setup 6（winget install JRSoftware.InnoSetup）
rem
rem  版本号取自 curveview.py 的 APP_VERSION，经 /D 传给 .iss，不在此硬编码。
rem ============================================================
setlocal
cd /d "%~dp0"

set "PY=C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"

for /f "usebackq tokens=1,2,3 delims=|" %%a in (`"%PY%" tools\read_version.py`) do (
    set "APPNAME=%%a"
    set "APPVER=%%b"
    set "APPVER4=%%c"
)
if not defined APPNAME (
    echo [ERROR] 读取版本信息失败（tools\read_version.py）
    pause
    exit /b 1
)

set "ISS=installer\pingplot.iss"
set "SETUP=dist_installer\%APPNAME%_win7_setup_%APPVER%.exe"

rem 找 ISCC.exe：默认安装（Program Files）与 winget 用户级安装都要认
set "ISCC="
for %%P in (
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 6\ISCC.exe"
    "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
) do if exist "%%~P" set "ISCC=%%~P"

if not defined ISCC (
    echo [ERROR] 未找到 Inno Setup 6 的 ISCC.exe
    echo 请先安装：winget install JRSoftware.InnoSetup
    pause
    exit /b 1
)

if not exist "dist\%APPNAME%_win7\%APPNAME%.exe" (
    echo [ERROR] 缺少 dist\%APPNAME%_win7\%APPNAME%.exe
    echo 请先运行 build_exe.bat 生成绿色版
    pause
    exit /b 1
)

if not exist "assets\pingplot.ico" (
    echo [*] 生成图标 assets\pingplot.ico ...
    "%PY%" tools\make_icon.py
)

echo [*] 应用：%APPNAME%  版本：%APPVER%
echo [*] 编译器：%ISCC%
echo [*] 正在编译安装包（LZMA2 极限压缩，约 2-3 分钟）...
"%ISCC%" "/DMyAppVersion=%APPVER%" "/DMyAppVersion4=%APPVER4%" "%ISS%"
if errorlevel 1 (
    echo [ERROR] 编译失败，请看上方 ISCC 输出
    pause
    exit /b 1
)

if exist "%SETUP%" (
    echo.
    echo [OK] 安装包：%SETUP%
    for %%F in ("%SETUP%") do echo      体积：%%~zF 字节
)
echo.
echo 安装包默认「仅为我安装」（免管理员）；安装时也可选「为所有用户安装」。
pause
