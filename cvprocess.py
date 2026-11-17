"""曲线处理纯函数：滤波/平滑/重采样（无 Qt、无 scipy）。"""
from __future__ import annotations

import numpy as np


def _fs(x: np.ndarray) -> float:
    d = np.diff(np.asarray(x, float))
    d = d[np.isfinite(d) & (d > 0)]
    return float(1.0 / np.median(d)) if d.size else 1.0


def lowpass(y: np.ndarray, cutoff: float, fs: float) -> np.ndarray:
    """一阶 RC 低通；cutoff 单位 Hz。"""
    y = np.asarray(y, float)
    if cutoff <= 0 or fs <= 0:
        return y.copy()
    dt = 1.0 / fs
    rc = 1.0 / (2.0 * np.pi * cutoff)
    alpha = dt / (rc + dt)
    out = np.empty_like(y)
    acc = np.nan
    for i, v in enumerate(y):
        if not np.isfinite(v):
            out[i] = np.nan
            continue
        acc = v if not np.isfinite(acc) else acc + alpha * (v - acc)
        out[i] = acc
    return out


def highpass(y: np.ndarray, cutoff: float, fs: float) -> np.ndarray:
    return np.asarray(y, float) - lowpass(y, cutoff, fs)


def bandpass(y: np.ndarray, lo: float, hi: float, fs: float) -> np.ndarray:
    if lo > hi:
        lo, hi = hi, lo
    return lowpass(highpass(y, lo, fs), hi, fs)


def smooth(y: np.ndarray, window: int) -> np.ndarray:
    """居中滑动平均，窗口自动限制为奇数。"""
    y = np.asarray(y, float)
    n = max(1, int(window))
    if n <= 1:
        return y.copy()
    if n % 2 == 0:
        n += 1
    half = n // 2
    out = np.empty_like(y)
    for i in range(y.size):
        a, b = max(0, i - half), min(y.size, i + half + 1)
        seg = y[a:b]
        out[i] = np.nanmean(seg) if np.isfinite(seg).any() else np.nan
    return out


def resample(x: np.ndarray, y: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """按 x 的固定步长线性重采样；step <= 0 时原样返回。"""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    if step <= 0 or x.size < 2:
        return x.copy(), y.copy()
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if x.size < 2:
        return x, y
    nx = np.arange(float(x[0]), float(x[-1]) + step * 0.5, step)
    return nx, np.interp(nx, x, y)


def apply(y: np.ndarray, x: np.ndarray, method: str, p1: float, p2: float = 0.0
          ) -> tuple[np.ndarray, np.ndarray]:
    """返回 (新 x, 新 y)；滤波/平滑保持 x 不变，重采样可能变短。"""
    fs = _fs(x)
    if method == "lowpass":
        return x, lowpass(y, p1, fs)
    if method == "highpass":
        return x, highpass(y, p1, fs)
    if method == "bandpass":
        return x, bandpass(y, p1, p2, fs)
    if method == "smooth":
        return x, smooth(y, int(p1))
    if method == "resample":
        return resample(x, y, p1)
    return x, np.asarray(y, float)
