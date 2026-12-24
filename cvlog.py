"""运行日志与未捕获异常记录（无 Qt 依赖）。"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from datetime import datetime

# 已记过的"兜底失败"：(位置, 异常类型, 异常消息)。见 warn_failed()。
_SEEN: set[str] = set()
_SEEN_MAX = 200


def install(log_dir: str | None = None) -> str:
    """把日志写到 %LOCALAPPDATA%/curveview/logs，并挂上 excepthook。"""
    base = log_dir or os.path.join(
        os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "curveview", "logs")
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, f"curveview-{datetime.now():%Y%m%d}.log")
    _fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    if sys.version_info >= (3, 9):
        logging.basicConfig(filename=path, level=logging.INFO, format=_fmt,
                            encoding="utf-8")
    else:
        # Python 3.8（Win7 兼容版）的 basicConfig 不认 encoding 参数，直接建
        # 带 UTF-8 的 FileHandler；否则日志初始化会报 Unrecognised argument。
        _root = logging.getLogger()
        _root.setLevel(logging.INFO)
        if not _root.handlers:
            _h = logging.FileHandler(path, encoding="utf-8")
            _h.setFormatter(logging.Formatter(_fmt))
            _root.addHandler(_h)
    old = sys.excepthook

    def hook(exc_type, exc, tb):
        logging.exception("uncaught", exc_info=(exc_type, exc, tb))
        old(exc_type, exc, tb)

    sys.excepthook = hook
    logging.info("start %s", path)
    return path


def _note(level: int, tag: str, exc: BaseException | None) -> None:
    """按 (位置, 异常类型, 消息) 去重写一条日志。"""
    if exc is None:
        logging.getLogger("curveview").log(level, "%s failed", tag)
        return
    key = f"{tag}|{type(exc).__name__}|{exc}"
    if key in _SEEN:
        return
    if len(_SEEN) < _SEEN_MAX:
        _SEEN.add(key)
    logging.getLogger("curveview").log(
        level, "%s failed: %s", tag, exc, exc_info=exc)


def warn_failed(tag: str, exc: BaseException | None = None) -> None:
    """记一条"被兜住的异常"，同一处同一异常只写一次。

    这些位置（重建树、刷新文件列表、重映射颜色、导出前对齐）都兜着"失败也
    别弹框"的意图，早先直接 pass，真出问题时日志里一片空白，只能靠猜。
    拖动/重绘这类每帧都会走到的路径若逐帧写，一次故障能刷满整个文件，所以
    按 (tag, 异常类型, 消息) 去重；超过 _SEEN_MAX 种就不再记新键，只不写
    日志，不影响功能。
    """
    _note(logging.WARNING, tag, exc)


def debug_failed(tag: str, exc: BaseException | None = None) -> None:
    """同 warn_failed，但写成 DEBUG：用于"本来就这么兜底"的分支。

    正常日志级别是 INFO，所以这类记录平时看不见，排查时把级别调一档才有。
    """
    _note(logging.DEBUG, tag, exc)

