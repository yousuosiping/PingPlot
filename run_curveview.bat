@echo off
chcp 65001 >nul
rem Launcher for curveview.py -- double click to run, or drag a CSV onto this file.
set "PY=C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe"

if not exist "%PY%" (
    echo [ERROR] Python not found at:
    echo     %PY%
    echo Edit this .bat and set PY to your python.exe path.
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
