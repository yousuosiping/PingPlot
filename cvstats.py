"""曲线统计的纯函数（无 Qt 依赖）。

从 curveview.py 拆出来，便于单测，也避免统计逻辑和界面/导入混在一个文件里。
"""
from __future__ import annotations

import numpy as np


def clean_xy(x, y) -> tuple[np.ndarray, np.ndarray]:
    """去掉 x 或 y 非有限的行，并按 x 排序。"""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size != y.size:
        n = min(x.size, y.size)
        x, y = x[:n], y[:n]
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if x.size >= 2 and not bool(np.all(np.diff(x) >= 0)):
        order = np.argsort(x)
        x, y = x[order], y[order]
    return x, y


def zero_crossings(y) -> int:
    """过零次数：忽略零值，统计相邻非零样本的符号变化。"""
    a = np.asarray(y, dtype=float)
    a = a[np.isfinite(a)]
    a = a[a != 0]
    if a.size < 2:
        return 0
    return int(np.count_nonzero(np.signbit(a[1:]) != np.signbit(a[:-1])))


def summarize(x, y) -> dict:
    """一条曲线的基础统计；样本不足时相应值为 None/0。"""
    x, y = clean_xy(x, y)
    n = int(y.size)
    if n == 0:
        return {"n": 0, "xmin": None, "xmax": None, "duration": None,
                "ymin": None, "ymax": None, "mean": None, "median": None,
                "std": None, "rms": None, "p2p": None, "zc": 0,
                "slope": None, "first": None, "last": None, "delta": None}
    ymin = float(y.min())
    ymax = float(y.max())
    mean = float(y.mean())
    rms = float(np.sqrt(np.mean(y * y)))
    first = float(y[0])
    last = float(y[-1])
    slope = None
    if n >= 2 and float(x[-1] - x[0]) != 0.0:
        xm = float(x.mean())
        ym = mean
        den = float(np.sum((x - xm) ** 2))
        if den > 0:
            slope = float(np.sum((x - xm) * (y - ym)) / den)
    return {
        "n": n,
        "xmin": float(x[0]), "xmax": float(x[-1]),
        "duration": float(x[-1] - x[0]),
        "ymin": ymin, "ymax": ymax, "mean": mean,
        "median": float(np.median(y)),
        "std": float(y.std(ddof=1)) if n > 1 else 0.0,
        "rms": rms, "p2p": ymax - ymin,
        "zc": zero_crossings(y),
        "slope": slope,
        "first": first, "last": last, "delta": last - first,
    }
