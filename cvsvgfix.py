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


# ---------------------------------------------------------------- 不等比变换打平
#
# 还有第二处坑，和 vector-effect 无关。pyqtgraph 的二维视图把"数据坐标"映到
# "像素"时用的是极端不等比的矩阵：时间轴 0..500 映射到 0.55 倍，纵轴 0..1
# 映射到 279 倍。SVG 规范里描边宽度长在用户坐标系里，一条竖线该按 x 缩放
# 变粗（0.55 倍，还是细线），Qt 和浏览器都这么算。
#
# Word 的 SVG 导入会把图形转成 DrawingML 形状，而形状只能有一个标量线宽，
# 它取的是几何平均 sqrt|ad| —— 0.55×279 开方是 12.4，于是 0.9px 的网格线
# 画成 11px 宽，一片灰条（三维视图的矩阵 97×78 接近等比，所以那边没事）。
#
# 修法：把这类"极端不等比、组内只有折线"的组，坐标直接乘进 a/d、矩阵降成
# 纯平移，线宽换成缩放后的最终值。换算完 transform 里没有缩放了，谁都不会
# 再乘第二次，Qt、浏览器、Word 三个渲染器看到的是同一件事。

_SKEW_RATIO = 5.0
_G_OPEN = re.compile(r"<g\b[^>]*>", re.IGNORECASE)
_G_CLOSE = re.compile(r"</g\s*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")
_PATH_D = re.compile(r'(\sd=")([^"]*)(")')
_LINE_PATH = re.compile(r"^[\sMLHVZmlhvz0-9.,\-+eE]*$")
_ELEM = re.compile(r"<(path|polyline)\b[^>]*>")


def _num_pair_list(nums: list[float]) -> list[tuple[float, float]]:
    return list(zip(nums[0::2], nums[1::2]))


def _path_points(d: str) -> list[tuple[float, float]] | None:
    """只认得 M/L/H/V/Z 组成的折线；带曲线命令就返回 None（不动它）。"""
    if not _LINE_PATH.match(d):
        return None
    pts: list[tuple[float, float]] = []
    cur = [0.0, 0.0]
    for cmd, args in re.findall(r"([MLHVZmlhvz])([^MLHVZmlhvz]*)", d):
        nums = [float(v) for v in _NUM.findall(args)]
        lo = cmd.lower()
        if lo == "m" and nums:
            for i in range(0, len(nums) - 1, 2):
                cur = [nums[i], nums[i + 1]]
                pts.append(tuple(cur))  # type: ignore[arg-type]
        elif lo == "l" and nums:
            for i in range(0, len(nums) - 1, 2):
                cur = [nums[i], nums[i + 1]]
                pts.append(tuple(cur))  # type: ignore[arg-type]
        elif lo == "h" and nums:
            for v in nums:
                cur = [v, cur[1]]
                pts.append(tuple(cur))  # type: ignore[arg-type]
        elif lo == "v" and nums:
            for v in nums:
                cur = [cur[0], v]
                pts.append(tuple(cur))  # type: ignore[arg-type]
        elif lo == "z":
            continue
        else:
            return None
    return pts or None


def _seg_scale(pts: list[tuple[float, float]], a: float, d: float) -> float:
    """一条折线该按哪个轴缩放线宽：竖线看 x、横线看 y、其余取几何平均。"""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if max(xs) - min(xs) < 1e-9 and abs(a) > 1e-9:
        return abs(a)
    if max(ys) - min(ys) < 1e-9 and abs(d) > 1e-9:
        return abs(d)
    det = abs(a * d)
    return math.sqrt(det) if det > 1e-12 else 1.0


def _fmt(v: float) -> str:
    return f"{v:.6g}"


def _flatten_element(tok: str, a: float, d: float,
                     sw: float | None) -> str | None:
    """把一个 path/polyline 的坐标乘进矩阵；改不了就返回 None。"""
    m = _ELEM.match(tok)
    if not m:
        return None
    kind = m.group(1)
    own = _own_sw(tok)
    width = own if own is not None else sw

    if kind == "polyline":
        pm = _POINTS.search(tok)
        if not pm:
            return None
        nums = [float(v) for v in _NUM.findall(pm.group(1))]
        pts = _num_pair_list(nums)
        if not pts:
            return None
        scale = _seg_scale(pts, a, d)
        new_pts = " ".join(f"{_fmt(x * a)},{_fmt(y * d)}" for x, y in pts)
        body = tok.replace(pm.group(0), f'points="{new_pts}"')
    else:
        dm = _PATH_D.search(tok)
        if not dm:
            return None
        pts = _path_points(dm.group(2))
        if pts is None:
            return None
        scale = _seg_scale(pts, a, d)
        new_d = ("M" + _fmt(pts[0][0] * a) + "," + _fmt(pts[0][1] * d)
                 + "".join(" L" + _fmt(x * a) + "," + _fmt(y * d) for x, y in pts[1:]))
        body = _PATH_D.sub(lambda _mm: f' d="{new_d}"', tok, count=1)

    if width is None:
        width = 1.0
    return _with_width(body, width * scale)


def flatten_skewed(text: str) -> tuple[str, int]:
    """把"极端不等比 + 组内只有折线"的叶子组打平成纯平移坐标。

    返回 (新文本, 打平的组数)。宁可少动：组里有 rect/text/image 或嵌套组就
    整组放过（那些组通常是等比矩阵，或者改起来风险比重画更大）。
    """
    # 1) 配对出所有组（开标签位置 → 标签文本），闭合位置在下面按深度找
    events: list[tuple[int, int, str]] = []
    for m in _G_OPEN.finditer(text):
        events.append((m.start(), 0, m.group(0)))
    for m in _G_CLOSE.finditer(text):
        events.append((m.start(), 1, m.group(0)))
    events.sort(key=lambda e: e[0])
    groups: list[tuple[int, int, str, str]] = []
    stack2: list[tuple[int, int, str]] = []
    for pos, kind, tok in events:
        if kind == 0:
            stack2.append((pos, pos + len(tok), tok))
        elif stack2:
            s, o_e, tag = stack2.pop()
            groups.append((s, o_e, tag, tok))

    edits: list[tuple[int, int, str]] = []
    done = 0
    for o_s, o_e, tag, _close_tok in groups:
        mt = _matrix(tag)
        a, b, c, d = mt
        if abs(b) > 1e-9 or abs(c) > 1e-9:          # 带旋转/斜切，别碰
            continue
        lo, hi = min(abs(a), abs(d)), max(abs(a), abs(d))
        if lo < 1e-9 or hi / lo < _SKEW_RATIO:       # 接近等比，Word 也不会错
            continue
        # 找本组的闭合位置
        depth = 0
        close_at = -1
        close_len = 0
        for m in _TAG.finditer(text, o_e):
            t = m.group(0)
            if _G_OPEN.match(t):
                depth += 1
            elif _G_CLOSE.match(t):
                if depth == 0:
                    close_at = m.start()
                    close_len = len(t)
                    break
                depth -= 1
        if close_at < 0:
            continue
        inner = text[o_e:close_at]
        if _G_OPEN.search(inner) or "<text" in inner or "<rect" in inner \
                or "<image" in inner or "<circle" in inner or "<ellipse" in inner:
            continue
        sw = _own_sw(tag)
        parts: list[str] = []
        last = 0
        changed = 0
        ok = True
        for m in _ELEM.finditer(inner):
            new = _flatten_element(m.group(0), a, d, sw)
            if new is None:
                ok = False      # 有一个改不了，整组放弃
                break
            parts.append(inner[last:m.start()])
            parts.append(new)
            last = m.end()
            changed += 1
        if not ok or not changed:
            continue
        out = "".join(parts) + inner[last:]
        e_off = _matrix_offsets(tag)
        new_tag = re.sub(r'transform="matrix\([^)]*\)"',
                         f'transform="matrix(1,0,0,1,{_fmt(e_off[0])},{_fmt(e_off[1])})"',
                         tag, count=1)
        edits.append((o_s, close_at + close_len,
                      new_tag + out + text[close_at:close_at + close_len]))
        done += 1

    if not edits:
        return text, 0
    edits.sort(key=lambda x: x[0], reverse=True)
    for s, e, rep in edits:
        text = text[:s] + rep + text[e:]
    return text, done


def _matrix_offsets(tag: str) -> tuple[float, float]:
    m = _MATRIX.search(tag)
    if not m:
        return 0.0, 0.0
    nums = re.findall(r"[-0-9.eE+]+", m.group(0))
    try:
        return float(nums[4]), float(nums[5])
    except (IndexError, ValueError):
        return 0.0, 0.0
