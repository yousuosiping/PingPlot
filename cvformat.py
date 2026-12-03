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

# 读数不再插入任何分组分隔符（万位窄空格 / 千分位逗号都不要）：
# 连续的数字串最好读，也不该在读数里混进不可见的 U+2009。
# 保留 _NARROW_SP 常量只为兼容旧引用，_group4 现在原样返回。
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
    """原样返回，不插任何分组符（读数要连续数字串， See 需求：去掉万分位间隔）。"""
    return text


def _fmt_value(v: float, digits: int = 2) -> str:
    """读数格式：默认 2 位小数；太小/太大改用科学计数，整数部分万分隔。"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v == 0 or 1e-2 <= abs(v) < 1e5:
        return _group4(f"{v:.{digits}f}")
    m, e = f"{v:.4e}".split("e")
    return f"{m}e{int(e)}"


def _fmt_stat(v, digits: int = 2) -> str:
    """底部统计的数值：固定 digits 位小数；极端值用 2 位小数的科学计数。

    不省略末尾的 0——"统计小数位设为 4"就该看到 1.2300，而不是有的格
    1.23、有的格 1.2346，让人以为设置只对一部分列生效。
    """
    if v is None or not np.isfinite(float(v)):
        return "—"
    v = float(v)
    if v != 0 and (abs(v) >= 1e6 or abs(v) < 1e-3):
        return f"{v:.2e}"
    return _group4(f"{v:.{digits}f}")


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


def _fmt_label(v: float, digits: int = 2) -> str:
    """图上读数框（A-B / 标记 / 游标读数）：与底栏口径一致。

    digits 由绘图样式给出；小于 1 的值仍保证至少 digits 位小数，免得
    0.0012 在 2 位下变成 0.00 看起来像零。
    """
    if v is None or not np.isfinite(float(v)):
        return "—"
    return (_fmt_small_at_least(v, digits) if abs(float(v)) < 1.0
            else _fmt_value(v, digits))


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
