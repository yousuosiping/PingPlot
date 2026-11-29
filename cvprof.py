"""交互耗时埋点 + 卡死看门狗（无 Qt 依赖）。

默认关闭，零开销。开启方式二选一：
  1) 环境变量  CVPROFILE=1
  2) 命令行    python curveview.py --profile

开启后：
  - 每个埋点环节一行，逐条 flush 落盘（卡死也留得住卡之前的数据）；
  - 看门狗线程盯住"当前正在进行的环节"，超过阈值就 dump 主线程调用栈，
    直接指出卡在哪一行；
  - 退出时打印一份汇总（次数/总耗时/最大/平均）。

日志位置：%LOCALAPPDATA%/curveview/logs/curveview-profile-<日期>.log
也可用 CVPROFILE_LOG 指定完整路径。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime

_ENABLED = os.environ.get("CVPROFILE", "").strip().lower() in ("1", "true", "yes", "on")
_WARN_MS = float(os.environ.get("CVPROFILE_WARN_MS", "500"))

_path = os.environ.get("CVPROFILE_LOG", "")
_log = None
_lock = threading.RLock()
_stats: dict[str, list[float]] = {}       # name -> [count, total_ms, max_ms]
# 用栈而不是单值：嵌套 span 退出时不能把外层也从看门狗视野里摘掉
# （原来的 _active.pop 会让 1.4s 的 paintEvent 逃过 STUCK 检测）。
_active: dict[int, list[tuple[str, float]]] = {}  # thread_id -> [(name, t0), ...]
_dumped: set[tuple] = set()
_wd = None


def log_path() -> str:
    return _path


def enable(path: str | None = None) -> str:
    """显式开启（供 --profile 调用），返回日志路径。"""
    global _ENABLED, _path
    if path:
        _path = path
    _ENABLED = True
    return _ensure_path()


def is_enabled() -> bool:
    return _ENABLED


def _ensure_path() -> str:
    global _path, _log
    if _path:
        return _path
    base = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(),
                        "curveview", "logs")
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        base = tempfile.gettempdir()
    _path = os.path.join(base, f"curveview-profile-{datetime.now():%Y%m%d}.log")
    return _path


def _f():
    global _log
    if _log is None:
        _ensure_path()
        try:
            _log = open(_path, "a", encoding="utf-8", buffering=1)  # 行缓冲，逐条落盘
            _log.write("\n==== profile session %s ====\n" % datetime.now())
        except OSError:
            _log = False
    return _log


def write(line: str) -> None:
    """直接写一行（用于阶段标记、栈）。"""
    if not _ENABLED:
        return
    with _lock:
        try:
            f = _f()
            if f:
                f.write(str(line).rstrip() + "\n")
        except OSError:
            pass


def mark(name: str, ms: float, detail: str = "") -> None:
    """记一条耗时（毫秒）。"""
    if not _ENABLED:
        return
    with _lock:
        st = _stats.setdefault(name, [0.0, 0.0, 0.0])
        st[0] += 1
        st[1] += ms
        st[2] = max(st[2], ms)
        try:
            f = _f()
            if f:
                f.write("%8.1fms  %-26s %s\n" % (ms, name, detail))
        except OSError:
            pass


class span:
    """上下文管理器：with cvprof.span("wheelEvent"): ..."""

    __slots__ = ("name", "detail", "t0", "tid", "on")

    def __init__(self, name: str, detail: str = "") -> None:
        self.name = name
        self.detail = detail
        self.t0 = 0.0
        self.tid = 0
        self.on = False

    def __enter__(self):
        if not _ENABLED:
            return self
        self.on = True
        self.tid = threading.get_ident()
        self.t0 = time.perf_counter()
        with _lock:
            _active.setdefault(self.tid, []).append((self.name, self.t0))
            try:
                _f().write(">>> %-26s %s\n" % (self.name, self.detail))
            except OSError:
                pass
        return self

    def __exit__(self, exc_type, exc, tb):
        if not self.on:
            return False
        ms = (time.perf_counter() - self.t0) * 1000.0
        with _lock:
            st = _active.get(self.tid)
            if st and st[-1][1] == self.t0:
                st.pop()
            if st is not None and not st:
                _active.pop(self.tid, None)
        mark(self.name, ms, self.detail)
        return False

    def elapsed_ms(self) -> float:
        """环节还没结束时查已耗时（便于在长方法中间打点）。"""
        return (time.perf_counter() - self.t0) * 1000.0 if self.on else 0.0


def timed(name: str, detail: str = ""):
    """方法装饰器：不动方法体，整段计时。关闭时只多一次函数调用。"""
    def deco(fn):
        def wrapper(*args, **kwargs):
            if not _ENABLED:
                return fn(*args, **kwargs)
            d = detail() if callable(detail) else detail
            with span(name, d):
                return fn(*args, **kwargs)
        wrapper.__name__ = getattr(fn, "__name__", name)
        wrapper.__qualname__ = getattr(fn, "__qualname__", name)
        wrapper.__doc__ = getattr(fn, "__doc__", None)
        wrapper.__wrapped__ = fn   # inspect.unwrap 能还原，源码检查类自测要用
        return wrapper
    return deco


def checkpoint(detail: str) -> None:
    """给当前最内层 span 补一条中间耗时（不结束 span）。"""
    if not _ENABLED:
        return
    tid = threading.get_ident()
    with _lock:
        st = _active.get(tid)
        cur = st[-1] if st else None
        if cur and cur[1]:
            try:
                _f().write("    +%7.1fms  %s\n" % (
                    (time.perf_counter() - cur[1]) * 1000.0, detail))
            except OSError:
                pass


def _watchdog() -> None:
    while True:
        time.sleep(0.1)
        if not _ENABLED:
            return
        now = time.perf_counter()
        with _lock:
            items = [(tid, st[-1]) for tid, st in _active.items() if st]
        for tid, (name, t0) in items:
            ms = (now - t0) * 1000.0
            key = (tid, name, round(t0, 3))
            if ms >= _WARN_MS and key not in _dumped:
                with _lock:
                    _dumped.add(key)
                write("!! STUCK %.0fms in %s (tid=%d)" % (ms, name, tid))
                frames = sys._current_frames()
                fr = frames.get(tid)
                if fr is not None:
                    write("".join(traceback.format_stack(fr)))


def start() -> str:
    """启动看门狗。应在窗口事件循环开始前调用。"""
    global _wd
    if not _ENABLED:
        return ""
    path = _ensure_path()
    write("==== profile start %s warn=%.0fms ====" % (datetime.now(), _WARN_MS))
    if _wd is None:
        _wd = threading.Thread(target=_watchdog, daemon=True, name="cvprof-wd")
        _wd.start()
    return path


def summary() -> str:
    """输出汇总，返回文本。"""
    if not _ENABLED:
        return ""
    lines = ["---- profile summary ----"]
    with _lock:
        for name, (n, total, mx) in sorted(_stats.items(), key=lambda kv: -kv[1][1]):
            lines.append("%-26s n=%-5d total=%9.1fms max=%8.1fms avg=%7.1fms"
                         % (name, int(n), total, mx, total / n if n else 0))
    text = "\n".join(lines)
    write(text)
    return text
