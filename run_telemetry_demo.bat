@echo off
chcp 65001 >nul
rem Double-click to open the flight-test telemetry demo.
rem Kept pure ASCII on purpose: cmd reads .bat in the OEM code page,
rem so a UTF-8 Chinese path here would turn into garbage.
set "PY=C:\Users\zhouping\.workbuddy\binaries\python\versions\3.13.12\python.exe"

if not exist "%PY%" (
    echo [ERROR] Python not found at %PY%
    pause
    exit /b 1
)

"%PY%" "%~dp0demo_telemetry.py"
if errorlevel 1 pause
