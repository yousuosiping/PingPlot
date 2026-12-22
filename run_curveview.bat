@echo off
chcp 65001 >nul
rem Launcher for curveview.py -- double click to run, or drag a CSV onto this file.
set "PY=C:\Users\zhouping\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
set "PY_ALT=C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe"

if not exist "%PY%" set "PY=%PY_ALT%"
if not exist "%PY%" (
    echo [ERROR] Python not found at:
    echo     %PY%
    echo Edit this .bat and set PY to your python.exe path.
    pause
    exit /b 1
)

"%PY%" -c "import numpy, PySide6, pyqtgraph" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 缺少运行依赖：numpy / PySide6 / pyqtgraph
    echo     %PY%
    echo 请运行: "%PY%" -m pip install -r "%~dp0requirements.txt"
    pause
    exit /b 1
)

rem If a file was dropped onto the bat, treat it as --csv
if not "%~1"=="" (
    if exist "%~1" (
        "%PY%" "%~dp0curveview.py" --csv "%~1"
        if errorlevel 1 pause
        exit /b 0
    )
)

"%PY%" "%~dp0curveview.py" %*
if errorlevel 1 pause
