$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
python selftest_curveview.py
exit $LASTEXITCODE
