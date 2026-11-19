# -*- coding: utf-8 -*-
"""3D 视图的纯数学：投影、立方体棱角、刻度取值、文字锚点与框重叠判定。

阶段 D 拆分第十一刀（#19）。这些函数**不碰 Qt、不碰窗口状态**，输入参数、
输出数组/数值，因此可以脱离界面直接断言——原先它们混在 Curve3DView 里，
要做一次投影验证得先建一个 PlotWidget。

Curve3DView 保留同名方法作为薄委托（self 状态 → 参数），所以
``view._project(P)`` 这类内部调用点不用改，外部行为完全一致。
"""
from __future__ import annotations

import math

import numpy as np

# 立方体 12 条棱（角索引 = x*4 + y*2 + z，与 corner_points 的顺序一致）
EDGES = ((0, 1), (0, 2), (1, 3), (2, 3), (4, 5), (4, 6),
         (5, 7), (6, 7), (0, 4), (1, 5), (2, 6), (3, 7))


def corner_points() -> np.ndarray:
    """立方体 8 个角：索引 = x*4 + y*2 + z（与 EDGES 的编号一致）。"""
    return np.array([[x, y, z] for x in (-1.0, 1.0)
                     for y in (-1.0, 1.0) for z in (-1.0, 1.0)], dtype=float)


def project(P: np.ndarray, yaw: float = -37.5, pitch: float = 30.0,
            zoom: float = 1.0, panx: float = 0.0,
            pany: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """世界坐标 → 屏幕坐标。

    ``yaw`` / ``pitch`` 用**角度**（和界面上的预设一致，调用方不必自己转弧度）。
    返回 (sx, sy, depth)：depth 只用来排序与找最近角，不做真实透视除法。
    """
    ay = math.radians(yaw)
    ap = math.radians(pitch)
    cy, sy = math.cos(ay), math.sin(ay)
    cp, sp = math.cos(ap), math.sin(ap)
    X = P[:, 0] * cy - P[:, 1] * sy
    Y = P[:, 0] * sy + P[:, 1] * cy
    sx = X * zoom + panx
    sy2 = (P[:, 2] * cp - Y * sp) * zoom + pany
    depth = Y * cp + P[:, 2] * sp
    return sx, sy2, depth


def box_segments() -> list:
    """坐标框的 12 条棱（MATLAB 的 box on 是整框都画，不再分深/浅边）。"""
    corners = corner_points()
    return [(corners[i], corners[j]) for i, j in EDGES]


def front_corner(yaw: float = -37.5, pitch: float = 30.0, zoom: float = 1.0,
                 panx: float = 0.0, pany: float = 0.0) -> int:
    """离视点最近的底角（depth 最大）：X/Y 两条轴的刻度都从这里出发。"""
    corners = corner_points()
    _sx, _sy, depth = project(corners, yaw, pitch, zoom, panx, pany)
    bottom = [i for i in range(len(corners)) if corners[i][2] < 0]
    return max(bottom, key=lambda i: float(depth[i]))


def nice_ticks(lo: float, hi: float, target: int = 6) -> list[float]:
    """按 1 / 2 / 2.5 / 5 序列取"好看"的刻度值（1000、2000…），最多 target 个。"""
    span = float(hi - lo)
    if not np.isfinite(span) or span <= 0:
        return []
    mag = 10.0 ** math.floor(math.log10(span / max(2.0, target - 1.0)))
    step = mag
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        step = m * mag
        if span / step <= target:
            break
    v = math.ceil(lo / step) * step
    out: list[float] = []
    # 浮点累加会漂（0.30000000000000004），round 到 10 位再收
    while v <= hi + step * 1e-6 and len(out) < 64:
        out.append(round(v, 10))
        v += step
    return out


def tick_text(value: float, step: float) -> str:
    """刻度数字：整数不带小数点（9530 而不是 9530.00），小数按步长定位数。"""
    if step >= 1.0:
        return f"{value:.0f}"
    if step >= 0.1:
        return f"{value:.1f}"
    if step >= 0.01:
        return f"{value:.2f}"
    return f"{value:.3g}"


def norm_t(value: float, lo: float, hi: float) -> float:
    """真实值 → [-1, 1] 归一化坐标（和曲线的投影共用一把尺）。"""
    span = hi - lo
    return (float(value) - lo) / span * 2.0 - 1.0 if span else 0.0


def anchor_for(dx: float, dy: float) -> tuple[float, float]:
    """文字往哪边偏，就用哪边的锚点（右偏左对齐、左偏右对齐、下偏顶对齐）。"""
    if abs(dx) >= abs(dy):
        return (0.0, 0.5) if dx > 0 else (1.0, 0.5)
    return (0.5, 1.0) if dy > 0 else (0.5, 0.0)


def boxes_overlap(a, b, pad: float = 0.015) -> bool:
    """两个框是否相交（pad 是留白；小格子里宁可少标一个数字也不叠字）。"""
    return not (a[2] + pad < b[0] or a[0] - pad > b[2]
                or a[3] + pad < b[1] or a[1] - pad > b[3])
