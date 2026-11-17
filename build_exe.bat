@echo off
chcp 65001 >nul
rem ============================================================
rem  curveview 一键打包脚本（生成绿色便携版）
rem  产物：dist\curveview\  （curveview.exe + 依赖）
rem  可选：把 dist\curveview 压缩成 curveview_portable.zip
rem ============================================================
setlocal
cd /d "%~dp0"

set "PY=C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" (
    echo [ERROR] 找不到 Python：%PY%
    echo 请修改本脚本顶部的 PY 变量指向本机 python.exe
    pause
    exit /b 1
)

echo [*] 清理旧的构建缓存...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo [*] 开始打包（onedir，首次约 1-3 分钟）...
"%PY%" -m PyInstaller curveview.spec --noconfirm --clean
if errorlevel 1 (
    echo [ERROR] 打包失败
    pause
    exit /b 1
)

if not exist "dist\curveview\curveview.exe" (
    echo [ERROR] 未找到产物 dist\curveview\curveview.exe
    pause
    exit /b 1
)

echo.
echo [OK] 打包完成：dist\curveview\curveview.exe
echo.

rem 询问是否压成 zip 便携包
set /p MKZIP="是否压缩成 curveview_portable.zip？(y/N): "
if /i "%MKZIP%"=="y" (
    echo [*] 正在压缩...
    powershell -NoProfile -Command "Compress-Archive -Path 'dist\curveview\*' -DestinationPath 'curveview_portable.zip' -Force"
    if exist curveview_portable.zip echo [OK] 便携包：curveview_portable.zip
)

echo.
echo 完成。双击 dist\curveview\curveview.exe 即可运行；
echo 也可把整个 dist\curveview 文件夹拷到别的机器（无需装 Python）。
pause
