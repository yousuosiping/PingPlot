# -*- coding: utf-8 -*-
"""PingPlot 纯显示/格式化工具（无 Qt 依赖，无主题 token 依赖）。

从 curveview.py 拆出的第一批（优化项 #14）：数值/时间/计数的显示格式化，
以及最近点索引。只依赖 numpy / math / datetime。curveview.py 以原名 import
回来，自测里的 cv._fmt_value / cv._fmt_stat 等引用保持有效。

版本 1.2.17（阶段 D / curveview 拆分第一刀）。
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

# 万分隔用的窄空格：中文报表里千分位的逗号容易被误读成小数点，
# 也和外文数字习惯混着看；按 4 位一组（万位）分开更清楚
_NARROW_SP = "\u2009"


def _human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _short_mtime(ts: float) -> str:
    """文件列表里的修改时间：今年的只写"月-日 时:分"，往年的带上年份。"""
    try:
        dt = datetime.fromtimestamp(float(ts))
    except (OSError, OverflowError, ValueError):
        return ""
    if dt.year == datetime.now().year:
        return dt.strftime("%m-%d %H:%M")
    return dt.strftime("%Y-%m-%d")


def _full_mtime(ts: float) -> str:
    """完整的修改时刻（tooltip 用）。"""
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "—"


def _group4(text: str) -> str:
    """整数部分每 4 位插一个窄空格（万分隔）；负号与小数部分原样保留。"""
    neg = text.startswith("-")
    body = text[1:] if neg else text
    ip, dot, fp = body.partition(".")
    groups: list[str] = []
    while len(ip) > 4:
        groups.insert(0, ip[-4:])
        ip = ip[:-4]
    groups.insert(0, ip)
    out = _NARROW_SP.join(groups)
    if dot:
        out += "." + fp
    return ("-" + out) if neg else out


def _fmt_value(v: float, digits: int = 2) -> str:
    """读数格式：默认 2 位小数；太小/太大改用科学计数，整数部分万分隔。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v == 0 or 1e-2 <= abs(v) < 1e5:
        return _group4(f"{v:.{digits}f}")
    m, e = f"{v:.4e}".split("e")
    return f"{m}e{int(e)}"


def _fmt_stat(v) -> str:
    """底部统计的数值：最多 2 位小数；极端值用 2 位小数的科学计数。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v != 0 and (abs(v) >= 1e6 or abs(v) < 1e-3):
        return f"{v:.2e}"
    text = f"{v:.2f}".rstrip("0").rstrip(".")
    return _group4(text if text else "0")


def _nearest_index(xs: np.ndarray, x: float, *, sorted_ok: bool | None) -> int:
    """找 xs 里离 x 最近的下标（单调走 searchsorted，非单调走线性扫描）。"""
    if xs.size == 0:
        return 0
    if sorted_ok is None:
        sorted_ok = xs.size < 3 or bool(np.all(np.diff(xs) >= 0))
    if not sorted_ok:
        return int(np.argmin(np.abs(xs - x)))
    i = int(np.searchsorted(xs, x))
    i = min(max(i, 0), xs.size - 1)
    if i > 0 and abs(xs[i - 1] - x) < abs(xs[i] - x):
        i -= 1
    return i


def _fmt_small_at_least(v: float, digits: int = 2) -> str:
    """底栏的主频/积分：**至少** digits 位小数，不转科学计数。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v == 0 or abs(v) >= 1.0:
        return _group4(f"{v:.{digits}f}")
    need = digits - math.floor(math.log10(abs(v))) - 1
    return _group4(f"{v:.{max(digits, min(6, need))}f}")


def _fmt_label(v: float) -> str:
    """图上读数框（AB 读数、悬停读数）：与底栏口径一致。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    return _fmt_small_at_least(v, 2) if abs(float(v)) < 1.0 else _fmt_value(v, 2)


def _html_escape(text: str) -> str:
    """用户输入的名字进 TextItem 的 HTML 前先转义。"""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _fmt_count(n: float) -> str:
    """计数（数据量）：整数 + 万分隔。"""
    return _group4(f"{int(round(n))}")


def _timeish(name: str) -> bool:
    """列名看起来是不是"时间（秒）"：频谱换算 Hz 与否靠它判断。"""
    s = (name or "").strip().lower()
    if s in ("t", "s", "sec", "secs", "second", "seconds"):
        return True
    _TIME_WORDS = ("time", chr(0x65F6) + chr(0x95F4), chr(0x79D2))
    return any(k in s for k in _TIME_WORDS)
