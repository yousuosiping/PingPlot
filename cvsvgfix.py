# -*- coding: utf-8 -*-
"""SVG 后处理：让 QSvgGenerator 写出的矢量图在 Office 里也能看对。

Qt 的 SVG 写出器用 ``vector-effect="non-scaling-stroke"`` 表达"线宽不随变换
缩放"（画笔是 cosmetic 的时候）。浏览器和 Qt 自己的渲染器都认这个属性，
Word / PowerPoint 的 SVG 渲染器不认：它老老实实按 ``transform`` 缩放线宽，
而 pyqtgraph 在三维视图里用的变换矩阵是 ~97 倍，于是 1px 的曲线连同填充被
放大成整屏色带——把 SVG 粘进 Word 看到"一大块红、一大块绿"就是这个原因。

修正办法是把这个属性换成等价的 ``stroke-width``：线宽 ÷ 该元素累积的变换
缩放。谁都不认 ``vector-effect`` 时结果一样，认的渲染器也一样，因为写进去
的就是它按比例换算后的绝对值。只动这一处，其余标签原样保留。
"""
from __future__ import annotations

import math
import re

_VE = 'vector-effect="non-scaling-stroke"'
_SPLIT_TAG = re.compile(r"(<[^>]*>)")
_MATRIX = re.compile(
    r'transform="matrix\(\s*([-0-9.eE+]+)\s*,\s*([-0-9.eE+]+)\s*,'
    r'\s*([-0-9.eE+]+)\s*,\s*([-0-9.eE+]+)\s*,[^)]*\)"')
_SW = re.compile(r'stroke-width="([-0-9.eE+]+)"')
_POINTS = re.compile(r'points="([^"]*)"')
_D_ATTR = re.compile(r'(\sd=")([^"]*)(")')
_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _matrix(tag: str) -> tuple[float, float, float, float]:
    """取 matrix(a,b,c,d,…) 的 2×2 部分；没有矩阵就是单位阵。"""
    m = _MATRIX.search(tag)
    if not m:
        return 1.0, 0.0, 0.0, 1.0
    return tuple(float(m.group(i)) for i in (1, 2, 3, 4))  # type: ignore[return-value]


def _det_scale(a: float, b: float, c: float, d: float) -> float:
    """矩阵的等比缩放量：sqrt(|ad-bc|)。"""
    det = abs(a * d - b * c)
    return math.sqrt(det) if det > 1e-12 else 1.0


def _matrix_scale(tag: str) -> float:
    """单个 matrix(a,b,c,d,e,f) 的等比缩放量；没有矩阵就是 1。"""
    return _det_scale(*_matrix(tag))


def _ink_scale(tag: str, a: float, b: float, c: float, d: float) -> float:
    """这条线该按哪个缩放折算线宽。

    等比矩阵用几何平均（sqrt|ad-bc|）就够准；但 pyqtgraph 在二维视图里会写出
    ``matrix(0.6, 0, 0, -266, …)`` 这种极端不等比的变换（x 是时间轴、y 只有
    0~1 一个量程），几何平均会让横线的粗细差 12 倍，成了一条灰带。横线的
    视觉粗细只由 y 缩放决定、竖线只由 x 缩放决定，认得走向就换算得准。
    """
    m = _POINTS.search(tag)
    if m:
        nums = [float(v) for v in _NUM.findall(m.group(1))]
    else:
        dm = _D_ATTR.search(tag)
        nums = [float(v) for v in _NUM.findall(dm.group(2))] if dm else []
    xs, ys = nums[0::2], nums[1::2]
    if xs and max(xs) - min(xs) < 1e-9 and abs(a) > 1e-9:      # 竖线
        return abs(a)
    if ys and max(ys) - min(ys) < 1e-9 and abs(d) > 1e-9:      # 横线
        return abs(d)
    return _det_scale(a, b, c, d)


def _split_path(tag: str) -> list[str]:
    """一条 path 里的多个子路径拆成多条。

    pyqtgraph 把网格的横线和竖线画在同一条 ``d`` 里（``M0,-0.03 L0,1.03 M200,…``），
    而横竖线在不等比变换下需要的线宽不一样，只有拆开才都算得准。
    """
    m = _D_ATTR.search(tag)
    if not m:
        return [tag]
    subs = [s for s in re.split(r"(?=M)", m.group(2)) if s.strip()]
    if len(subs) <= 1:
        return [tag]
    return [_D_ATTR.sub(lambda _mm, s=s: f' d="{s}"', tag, count=1) for s in subs]


def _with_width(tag: str, val: float) -> str:
    """把 stroke-width 换成 val：有就替、没有就插在标签名后面。"""
    attr = f'stroke-width="{val:.4f}"'
    if _SW.search(tag):
        return _SW.sub(attr, tag, count=1)
    head = re.match(r"<[A-Za-z][^ \t\r\n/>]*", tag)
    cut = head.end() if head else 1
    return tag[:cut] + " " + attr + tag[cut:]



def _own_sw(tag: str) -> float | None:
    m = _SW.search(tag)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def sanitize_svg(text: str) -> tuple[str, int]:
    """把 non-scaling-stroke 换成按累积变换折算过的 stroke-width。

    返回 (新文本, 改写的元素个数)。元素自己带 stroke-width 的以它为准，
    否则沿祖先链取最近的一个（Qt 总是写在组上），都没有就按默认 1。
    """
    parts = _SPLIT_TAG.split(text)
    out: list[str] = []
    # 每层：(累积 2×2 矩阵, 该组自己的线宽)。None = 这层没写线宽，往上看
    stack: list[tuple[tuple[float, float, float, float], float | None]] = []
    fixed = 0
    for tok in parts:
        if not tok.startswith("<"):
            out.append(tok)
            continue
        low = tok[:3].lower()
        if low == "<g>" or low == "<g ":
            a, b, c, d = _matrix(tok)
            if stack:
                pa, pb, pc, pd = stack[-1][0]
                a, b, c, d = (pa * a + pb * c, pa * b + pb * d,
                              pc * a + pd * c, pc * b + pd * d)
            stack.append(((a, b, c, d), _own_sw(tok)))
            out.append(tok)
            continue
        if tok.lower().startswith("</g"):
            if stack:
                stack.pop()
            out.append(tok)
            continue
        if _VE not in tok:
            out.append(tok)
            continue
        a, b, c, d = stack[-1][0] if stack else (1.0, 0.0, 0.0, 1.0)
        width = None
        for _m, sw in reversed(stack):
            if sw is not None:
                width = sw
                break
        if width is None:
            width = _own_sw(tok)
        if width is None:
            width = 1.0
        base = tok.replace(_VE, "")
        while "  " in base:
            base = base.replace("  ", " ")
        for piece in _split_path(base):
            scale = _ink_scale(piece, a, b, c, d)
            eff = width / scale if scale > 1e-9 else width
            out.append(_with_width(piece, eff))
            fixed += 1
    return "".join(out), fixed


def sanitize_svg_file(path: str) -> int:
    """就地把已写出的 .svg 修一遍；读写失败时保持原文件不动，返回 0。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        new, fixed = sanitize_svg(text)
        if fixed:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new)
        return fixed
    except (OSError, UnicodeDecodeError):
        return 0
