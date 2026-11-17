"""运行日志与未捕获异常记录（无 Qt 依赖）。"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from datetime import datetime


def install(log_dir: str | None = None) -> str:
    """把日志写到 %LOCALAPPDATA%/curveview/logs，并挂上 excepthook。"""
    base = log_dir or os.path.join(
        os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "curveview", "logs")
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, f"curveview-{datetime.now():%Y%m%d}.log")
    logging.basicConfig(
        filename=path, level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        encoding="utf-8")
    old = sys.excepthook

    def hook(exc_type, exc, tb):
        logging.exception("uncaught", exc_info=(exc_type, exc, tb))
        old(exc_type, exc, tb)

    sys.excepthook = hook
    logging.info("start %s", path)
    return path
