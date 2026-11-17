@echo off
chcp 65001 >nul
rem ============================================================
rem  curveview 一键打安装包（Windows setup.exe）
rem  前置：先跑 build_exe.bat 生成 dist\curveview
rem  产物：dist_installer\curveview_setup_v90.exe
rem  依赖：Inno Setup 6（winget install JRSoftware.InnoSetup）
rem ============================================================
setlocal
cd /d "%~dp0"

set "ISS=installer\curveview.iss"
set "SETUP=dist_installer\curveview_setup_v90.exe"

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

if not exist "dist\curveview\curveview.exe" (
    echo [ERROR] 缺少 dist\curveview\curveview.exe
    echo 请先运行 build_exe.bat 生成绿色版
    pause
    exit /b 1
)

echo [*] 编译器：%ISCC%
echo [*] 正在编译安装包（LZMA2 极限压缩，约 2-3 分钟）...
"%ISCC%" "%ISS%"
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
