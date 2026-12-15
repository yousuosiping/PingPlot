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
_NUM = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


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


def _normal_scale(pts: list[tuple[float, float]],
                  a: float, b: float, c: float, d: float) -> float | None:
    """轴对齐的线在屏幕上实际被放大多少（沿法向）。

    老写法只看 |a|（竖线）/|d|（横线），遇到旋转 90° 的组就退化：时间点竖线
    是 ``matrix(0,-0.0137,-38.375,0,…)`` 里的**本地横线**，d=0、真正的粗细
    由 |c| 决定。用 hypot 把 b/c 也算进来，横线/竖线/旋转后的线都换算得准。

    斜线仍返回 None（交给 sqrt|det|）：非等比变换下斜线的描边粗细沿走向
    变化，没有单一标量，保持原有近似。
    """
    if not pts or len(pts) < 2:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if max(ys) - min(ys) <= 1e-9:              # 本地横线：法向是 y
        s = math.hypot(c, d)
    elif max(xs) - min(xs) <= 1e-9:            # 本地竖线：法向是 x
        s = math.hypot(a, b)
    else:
        return None
    return s if s > 1e-12 else None


def _ink_scale(tag: str, a: float, b: float, c: float, d: float) -> float:
    """这条线该按哪个缩放折算线宽。

    等比矩阵用几何平均（sqrt|ad-bc|）就够准；但 pyqtgraph 在二维视图里会写出
    ``matrix(0.6, 0, 0, -266, …)`` 这种极端不等比的变换（x 是时间轴、y 只有
    0~1 一个量程），几何平均会让横线的粗细差 12 倍，成了一条灰带。共线的
    折线按法向缩放换算（横线只由 y、竖线只由 x 决定，旋转后的线也认得）。
    """
    m = _POINTS.search(tag)
    if m:
        nums = [float(v) for v in _NUM.findall(m.group(1))]
    else:
        dm = _D_ATTR.search(tag)
        nums = [float(v) for v in _NUM.findall(dm.group(2))] if dm else []
    pts = list(zip(nums[0::2], nums[1::2]))
    if pts:
        s = _normal_scale(pts, a, b, c, d)
        if s is not None:
            return s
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


def _singular_ratio(a: float, b: float, c: float, d: float) -> float:
    """2×2 矩阵的最大/最小奇异值之比，判断"极端不等比"。

    不能用 max(|a|,|d|)/min(|a|,|d|)：时间点竖线的矩阵是
    ``matrix(0,-0.0137,-38.375,0)``，a=d=0 会直接除零，而它恰恰是最需要
    打平的那种（两个方向差 2800 倍）。
    """
    s11 = a * a + b * b
    s22 = c * c + d * d
    s12 = a * c + b * d
    tr = s11 + s22
    det = s11 * s22 - s12 * s12
    disc = max(0.0, tr * tr / 4.0 - det)
    r = math.sqrt(disc)
    hi = tr / 2.0 + r
    lo = tr / 2.0 - r
    if lo <= 1e-18:
        return float("inf") if hi > 1e-18 else 1.0
    return math.sqrt(hi / lo)


def _path_points(d: str) -> list[tuple[float, float]] | None:
    """只认得 M/L/H/V/Z 组成的折线；带曲线命令就返回 None（不动它）。

    按 SVG 语义处理大小写：大写是绝对坐标，小写是相对当前点的增量；
    M/m 后多余坐标对按隐式 L/l 处理；Z/z 回到当前子路径起点并补上闭合点。
    """
    if not _LINE_PATH.match(d):
        return None
    pts: list[tuple[float, float]] = []
    cur = [0.0, 0.0]
    start: list[float] | None = None
    for cmd, args in re.findall(r"([MLHVZmlhvz])([^MLHVZmlhvz]*)", d):
        nums = [float(v) for v in _NUM.findall(args)]
        rel = cmd.islower()
        lo = cmd.lower()
        if lo in ("m", "l"):
            if len(nums) < 2:
                return None
            pairs = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
            for k, (vx, vy) in enumerate(pairs):
                if rel:
                    cur = [cur[0] + vx, cur[1] + vy]
                else:
                    cur = [vx, vy]
                pts.append((cur[0], cur[1]))
                if lo == "m" and k == 0:
                    start = list(cur)
        elif lo == "h":
            if not nums:
                return None
            for vx in nums:
                cur = [cur[0] + vx if rel else vx, cur[1]]
                pts.append((cur[0], cur[1]))
        elif lo == "v":
            if not nums:
                return None
            for vy in nums:
                cur = [cur[0], cur[1] + vy if rel else vy]
                pts.append((cur[0], cur[1]))
        elif lo == "z":
            if start is not None:
                if cur[0] != start[0] or cur[1] != start[1]:
                    cur = list(start)
                    pts.append((cur[0], cur[1]))
                else:
                    cur = list(start)
                start = None
        else:
            return None
    return pts or None


def _seg_scale(pts: list[tuple[float, float]],
               a: float, b: float, c: float, d: float) -> float:
    """一条折线该按哪个缩放换算线宽：共线时按法向，其余取几何平均。

    法向算法同时覆盖横线、竖线和旋转 90° 的组（时间点竖线就是后者）。
    """
    s = _normal_scale(pts, a, b, c, d)
    if s is not None:
        return s
    det = abs(a * d - b * c)
    return math.sqrt(det) if det > 1e-12 else 1.0


def _fmt(v: float) -> str:
    return f"{v:.6g}"


def _flatten_element(tok: str, a: float, b: float, c: float, d: float,
                     sw: float | None) -> str | None:
    """把一个 path/polyline 的坐标乘进矩阵；改不了就返回 None。

    用完整 2×2 矩阵（含旋转）：时间点竖线是 ``matrix(0,-0.0137,-38.375,0,…)``
    的旋转组，只乘 a/d 会把线画横。
    """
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
        scale = _seg_scale(pts, a, b, c, d)
        new_pts = " ".join(
            f"{_fmt(a * x + c * y)},{_fmt(b * x + d * y)}" for x, y in pts)
        body = tok.replace(pm.group(0), f'points="{new_pts}"')
    else:
        dm = _PATH_D.search(tok)
        if not dm:
            return None
        pts = _path_points(dm.group(2))
        if pts is None:
            return None
        scale = _seg_scale(pts, a, b, c, d)
        new_d = ("M" + _fmt(a * pts[0][0] + c * pts[0][1]) + ","
                 + _fmt(b * pts[0][0] + d * pts[0][1])
                 + "".join(" L" + _fmt(a * x + c * y) + ","
                           + _fmt(b * x + d * y) for x, y in pts[1:]))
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
        # 旋转组也要打平：时间点竖线是 matrix(0,-0.0137,-38.375,0,…)，按
        # a/d 判断会除零并被跳过，Word 会把 1.7px 的线按 38 倍画成色带。
        #
        # 虚线组是另一条要打平的路子：横纵量程接近时（如纵轴 -150~150、横轴
        # 0~4500 的秒数），旋转组的两个缩放只差 1.2 倍，达不到 _SKEW_RATIO，
        # 原来会放过；但组上的 stroke-dasharray 留在旋转组里，expand_dashes
        # 只认纯平移组也跟着跳过 Word 就把这段 dash 按自己的预设画成又粗又
        # 稀疏的虚线（PNG 走 Qt 渲染则正常）。dasharray 的值本来就是像素，
        # 打平后坐标成了最终像素、组变纯平移，正好交给 expand_dashes 切段。
        _has_dash = bool(_DASHARRAY.search(tag))
        if _singular_ratio(a, b, c, d) < _SKEW_RATIO and not _has_dash:
            continue                                  # 接近等比且无虚线，Word 也不会错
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
            new = _flatten_element(m.group(0), a, b, c, d, sw)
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


# ---------------------------------------------------------------- 文字转轮廓
# Qt 的 SVG 写出器把文字存成 <text font-family="...">串</text>：字体名是一个
# 族列表（``Arial,SimSun``），有的干脆是 Qt 内部通用名（``Sans Serif``），
# 位置只有一个起点 x/y。浏览器按 CSS 规则逐字回退还能看对，Office / WPS 的
# 渲染器只认第一个族名、找不到就换成自己的默认字体，于是"汉字字体被换了"；
# 换字体后字符宽度变了，起点又只有一个，整串字就按新字体重新排版，字距看着
# 不对。屏幕上的位置是 Qt 用真实字体逐字量出来的，SVG 里没留下这个信息。
#
# 唯一的可靠办法是导出前把文字转成矢量轮廓：字形由本机同一套 QFont 生成，
# 位置写死在坐标里，任何渲染器都只能照画。代价是 Word 里不能再改文字内容——
# matplotlib 的 SVG 默认也是 path，工程图普遍这么做。
_TEXT_TAG = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.S)
_XML_ENT = re.compile(r"&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);")


def _unescape(s: str) -> str:
    """XML 实体还原；Qt 会转义 & < > 和引号。"""
    import html
    return html.unescape(s) if "&" in s else s


def _attr(attrs: str, name: str, default: str | None = None) -> str | None:
    m = re.search(r'(?:^|\s)' + re.escape(name) + r'="([^"]*)"', attrs)
    return m.group(1) if m else default


def _family_list(value: str) -> list[str]:
    """"Arial,SimSun" / "'Arial', 'SimSun'" -> ['Arial', 'SimSun']。"""
    out = []
    for part in value.split(","):
        fam = part.strip().strip("\"'").strip()
        if fam:
            out.append(fam)
    return out


_GENERIC = {"sans serif", "sans-serif", "serif", "monospace", "cursive",
            "fantasy", "system-ui"}


def _num(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _path_d(path, sx: float, tx: float, ty: float) -> str:
    """QPainterPath -> SVG 的 d，顺便把缩放和平移乘进去。"""
    from PySide6.QtGui import QPainterPath
    E = QPainterPath.ElementType
    parts: list[str] = []
    i, n = 0, path.elementCount()
    while i < n:
        e = path.elementAt(i)
        if e.type == E.MoveToElement:
            parts.append("M%s %s" % (_num(e.x * sx + tx), _num(e.y * sx + ty)))
            i += 1
        elif e.type == E.LineToElement:
            parts.append("L%s %s" % (_num(e.x * sx + tx), _num(e.y * sx + ty)))
            i += 1
        elif e.type == E.CurveToElement and i + 2 < n:
            c1, c2, c3 = e, path.elementAt(i + 1), path.elementAt(i + 2)
            parts.append("C%s %s %s %s %s %s" % (
                _num(c1.x * sx + tx), _num(c1.y * sx + ty),
                _num(c2.x * sx + tx), _num(c2.y * sx + ty),
                _num(c3.x * sx + tx), _num(c3.y * sx + ty)))
            i += 3
        else:
            i += 1
    return "".join(parts)


# 生成轮廓用的基准像素：QFont 的 setPixelSize 只收整数，先按大字号取轮廓再
# 缩放到真正的 font-size，精度足够（1000px 上的一个量化步是千分之一）。
_GLYPH_BASE = 1000.0


def text_to_path(text: str,
                 fallback_families: list[str] | None = None) -> tuple[str, int]:
    """把 SVG 里的 <text> 全部换成 <path>，返回 (新文本, 转换个数)。

    ``fallback_families`` 用来接管 Qt 的通用族名（``Sans Serif`` 之类）——
    那个名字在系统里不存在，屏幕上的文字用的是 QApplication 的默认字体，
    导出时必须换成同一族，否则中文字形和屏幕上不是一套。
    """
    if "<text" not in text:
        return text, 0
    from PySide6.QtGui import QFont, QFontInfo, QPainterPath

    if not fallback_families:
        from PySide6.QtWidgets import QApplication
        f = QApplication.font()
        fallback_families = list(f.families()) or ([f.family()] if f.family() else [])

    done = 0

    def repl(m: "re.Match[str]") -> str:
        nonlocal done
        attrs, body = m.group(1), m.group(2)
        if "<" in body:            # 有 tspan 之类的嵌套，保持原样不冒险
            return m.group(0)
        txt = _unescape(body)
        if not txt.strip():
            return m.group(0)
        try:
            x = float(_attr(attrs, "x", "0") or 0)
            y = float(_attr(attrs, "y", "0") or 0)
            size = float(_attr(attrs, "font-size", "12") or 12)
        except ValueError:
            return m.group(0)

        fams = _family_list(_attr(attrs, "font-family", "") or "")
        if (not fams or fams[0].lower() in _GENERIC) and fallback_families:
            fams = list(fallback_families)

        font = QFont()
        if fams:
            font.setFamilies(fams)
        font.setPixelSize(int(_GLYPH_BASE))
        weight = _attr(attrs, "font-weight", "400") or "400"
        try:
            font.setBold(int(float(weight)) >= 600)
        except ValueError:
            font.setBold(weight.lower() in ("bold", "bolder"))
        font.setItalic((_attr(attrs, "font-style", "") or "").lower() == "italic")

        # 没有字体数据库的环境（offscreen 无头平台）里 QFont 解析不到任何族，
        # addText 会给每个字符一个 em 方块——转出来全是黑块，比不转更糟。
        # 这种情况原样保留 <text>，交给渲染器自己找字体。
        if not QFontInfo(font).family():
            return m.group(0)

        path = QPainterPath()
        path.addText(0.0, 0.0, font, txt)
        if path.elementCount() == 0:      # 字体缺字或不可用，退回原样
            return m.group(0)

        d = _path_d(path, size / _GLYPH_BASE, x, y)
        fill = _attr(attrs, "fill", "#000000")
        op = _attr(attrs, "fill-opacity")
        sw = ' stroke="none"'
        fo = f' fill-opacity="{op}"' if op is not None else ""
        done += 1
        return f'<path fill="{fill}"{fo}{sw} d="{d}"/>'

    out = _TEXT_TAG.sub(repl, text)
    return out, done


# ---------------------------------------------------------------- 虚线实体化
#
# Word 把 SVG 的 stroke-dasharray 转成 DrawingML 预设虚线时并不按用户坐标的
# 长度画：标记竖线打平后明明是 15px 实 + 10px 空，粘进 Word 却成了很长一段
# 才有一小截线（"虚线变得很稀疏"）。与其猜各家的换算规则，不如直接把虚线
# 切成一段段独立的路径——没有 dasharray，谁都只能照坐标画。
#
# 只在"纯平移"的组里做：这时元素坐标就是最终像素，算出来的虚线长度才准。
# 带缩放的组留给浏览器/Qt（它们本来就能正确解释 dasharray）。

_DASHARRAY = re.compile(r'\s*stroke-dasharray="([^"]*)"')
_DASHOFFSET = re.compile(r'\s*stroke-dashoffset="[^"]*"')


def _dash_pattern(tag: str) -> tuple[list[float], float] | None:
    m = _DASHARRAY.search(tag)
    if not m:
        return None
    pat = []
    for v in re.split(r"[\s,]+", m.group(1).strip()):
        if not v:
            continue
        try:
            pat.append(max(0.0, float(v)))
        except ValueError:
            return None
    if not pat or sum(pat) <= 1e-9:
        return None
    om = _DASHOFFSET.search(tag)
    off = 0.0
    if om:
        try:
            off = float(om.group(1))
        except (ValueError, IndexError):
            off = 0.0
    return pat, off


def _clip_line(pts: list[tuple[float, float]], lens: list[float],
               a: float, b: float) -> list[tuple[tuple[float, float],
                                               tuple[float, float]]]:
    out: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for i in range(len(pts) - 1):
        s, e = lens[i], lens[i + 1]
        if e <= a or s >= b:
            continue
        t0, t1 = max(a, s), min(b, e)
        if t1 - t0 <= 1e-9:
            continue
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        d = e - s
        u0, u1 = (t0 - s) / d, (t1 - s) / d
        out.append(((x0 + (x1 - x0) * u0, y0 + (y1 - y0) * u0),
                    (x0 + (x1 - x0) * u1, y0 + (y1 - y0) * u1)))
    return out


def _dash_segments(pts: list[tuple[float, float]], pat: list[float],
                   off: float) -> list[tuple[tuple[float, float],
                                             tuple[float, float]]]:
    lens = [0.0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        lens.append(lens[-1] + math.hypot(x1 - x0, y1 - y0))
    total = lens[-1]
    if total <= 1e-9:
        return []
    if len(pat) % 2:                    # SVG 规则：奇数项重复一遍凑成实/空对
        pat = pat + pat
    period = sum(pat)
    pos = -off
    out: list[tuple[tuple[float, float], tuple[float, float]]] = []
    limit = min(20000, int((total + abs(off)) / period + 3) * len(pat))
    for k in range(limit):
        if pos >= total:
            break
        end = pos + pat[k % len(pat)]
        if k % 2 == 0 and end > 0:      # 偶数项是"画"，奇数项是"空"
            a, b = max(pos, 0.0), min(end, total)
            if b > a + 1e-6:
                out.extend(_clip_line(pts, lens, a, b))
        pos = end
    return out


def _expand_dash_element(tok: str, pat: list[float],
                         off: float) -> str | None:
    m = _ELEM.match(tok)
    if not m:
        return None
    kind = m.group(1)
    if kind == "polyline":
        pm = _POINTS.search(tok)
        if not pm:
            return None
        nums = [float(v) for v in _NUM.findall(pm.group(1))]
        pts = _num_pair_list(nums)
        attr = pm.group(0)
    else:
        dm = _PATH_D.search(tok)
        if not dm:
            return None
        pts = _path_points(dm.group(2))
        attr = dm.group(0)
    if not pts or len(pts) < 2:
        return None
    segs = _dash_segments(pts, pat, off)
    if not segs or len(segs) > 4000:
        return None
    d = " ".join(f"M{_fmt(x0)},{_fmt(y0)} L{_fmt(x1)},{_fmt(y1)}"
                 for (x0, y0), (x1, y1) in segs)
    # _PATH_D 的匹配包含 d 前面的那个空格（`\sd="`），这里必须把空格
    # 补回去，否则会生成 `fill-rule="evenodd"d="..."` 这种非法 XML；
    # polyline 的 _POINTS 匹配不含前导空格，直接换成 d="..."（标签随后
    # 改成 <path），原有空格仍在，不会粘连。
    replacement = f' d="{d}"' if kind == "path" else f'd="{d}"'
    body = tok.replace(attr, replacement, 1)
    if kind == "polyline":
        body = body.replace("<polyline", "<path", 1)
    body = _DASHARRAY.sub("", body)
    body = _DASHOFFSET.sub("", body)
    return body


def expand_dashes(text: str) -> tuple[str, int]:
    """把纯平移组里的 dasharray 换成一条条实体短线段。返回 (新文本, 元素数)。"""
    events: list[tuple[int, int, str]] = []
    for m in _G_OPEN.finditer(text):
        events.append((m.start(), 0, m.group(0)))
    for m in _G_CLOSE.finditer(text):
        events.append((m.start(), 1, m.group(0)))
    events.sort(key=lambda e: e[0])
    groups: list[tuple[int, int, str]] = []
    stack2: list[tuple[int, int, str]] = []
    for pos, kind, tok in events:
        if kind == 0:
            stack2.append((pos, pos + len(tok), tok))
        elif stack2:
            s, o_e, tag = stack2.pop()
            groups.append((s, o_e, tag))

    edits: list[tuple[int, int, str]] = []
    done = 0
    for o_s, o_e, tag in groups:
        got = _dash_pattern(tag)
        if got is None:
            continue
        pat, off = got
        a, b, c, d = _matrix(tag)
        if (abs(a - 1.0) > 1e-6 or abs(b) > 1e-6
                or abs(c) > 1e-6 or abs(d - 1.0) > 1e-6):
            continue
        depth = 0
        close_at = -1
        close_len = 0
        for m in _TAG.finditer(text, o_e):
            t = m.group(0)
            if _G_OPEN.match(t):
                depth += 1
            elif _G_CLOSE.match(t):
                if depth == 0:
                    close_at, close_len = m.start(), len(t)
                    break
                depth -= 1
        if close_at < 0:
            continue
        inner = text[o_e:close_at]
        if _G_OPEN.search(inner):       # 嵌套组可能还有变换，别算错长度
            continue
        parts: list[str] = []
        last = 0
        ok = True
        changed = 0
        for m in _ELEM.finditer(inner):
            new = _expand_dash_element(m.group(0), pat, off)
            if new is None:
                ok = False
                break
            parts.append(inner[last:m.start()])
            parts.append(new)
            last = m.end()
            changed += 1
        if not ok or not changed:
            continue
        new_tag = _DASHARRAY.sub("", tag)
        new_tag = _DASHOFFSET.sub("", new_tag)
        edits.append((o_s, close_at + close_len,
                      new_tag + "".join(parts) + inner[last:]
                      + text[close_at:close_at + close_len]))
        done += changed
    for s, e, rep in sorted(edits, key=lambda x: x[0], reverse=True):
        text = text[:s] + rep + text[e:]
    return text, done
