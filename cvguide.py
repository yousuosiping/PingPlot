# -*- coding: utf-8 -*-
"""「关于 / 使用教程」里的示意图：全部用 QPainter 现画，不依赖外部图片。

每张图只画结构与符号（坐标框、曲线、图例、游标、编号圆点）；少量需要朗读
的说明文字（目前只有数据提示图的操作步骤）走 cvstrings 词表，按界面语言
切换，绝不在绘图模块里写死某一语言。颜色一律取当前主题 token，因此浅色/
深色/高对比等主题下图与页面同色系、不发灰。

对外只暴露 ``figure_image(name, tokens, scale, lang)`` 与 ``FIG_SIZES``。
"""
from __future__ import annotations

import math

import cvstrings
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QPainter,
                           QPainterPath, QPen, QPolygonF)

# 逻辑尺寸（px）。HTML 里 <img width= height=> 与这里一致，渲染按 2× 出图。
FIG_SIZES: dict[str, tuple[int, int]] = {
    "overview": (660, 330),
    "layout": (660, 214),
    "data": (660, 216),
    "curves": (660, 228),
    "tip": (660, 206),
    "sync": (660, 206),
    "view3d": (660, 264),
    "analysis": (660, 232),
    "export": (660, 198),
}


def figure_names() -> list[str]:
    return list(FIG_SIZES)


def tip_texts(lang: str = "zh") -> dict[str, str]:
    """数据提示图里的朗读型文字（标题 + 四步操作），按语言从词表取。

    zh 用中文词条、其余用英文词条；绘图模块不写死任何一语文案。
    """
    keys = {
        "after": "guide.fig.tip.after",
        "shift": "guide.fig.tip.shift",
        "click": "guide.fig.tip.click",
        "op1": "guide.fig.tip.drag_square",
        "d1": "guide.fig.tip.snap_sample",
        "op2": "guide.fig.tip.drag_readout",
        "d2": "guide.fig.tip.change_corner",
        "op3": "guide.fig.tip.delete",
        "d3": "guide.fig.tip.remove",
        "op4": "guide.fig.tip.right_click",
        "d4": "guide.fig.tip.clear",
    }
    use_zh = lang == "zh"
    return {k: (cvstrings.TEXT[v].zh if use_zh else cvstrings.TEXT[v].en)
            for k, v in keys.items()}


class _Canvas:
    """一块按逻辑像素作画、内部按 scale 放大的画布。"""

    def __init__(self, name: str, tokens: dict, scale: float = 2.0,
                 lang: str = "zh") -> None:
        self.w, self.h = FIG_SIZES[name]
        self.c = tokens
        self.lang = lang
        self.img = QImage(int(round(self.w * scale)), int(round(self.h * scale)),
                          QImage.Format_ARGB32_Premultiplied)
        self.img.fill(self.q("UI_BG"))
        self.p = QPainter(self.img)
        self.p.setRenderHint(QPainter.Antialiasing, True)
        self.p.setRenderHint(QPainter.TextAntialiasing, True)
        self.p.scale(scale, scale)

    # -- 基础 ---------------------------------------------------------
    def q(self, key: str, alpha: int | None = None) -> QColor:
        if isinstance(key, QColor):
            col = QColor(key)
        elif isinstance(key, str) and key.startswith("#"):
            col = QColor(key)
        else:
            col = QColor(self.c[key])
        if alpha is not None:
            col.setAlpha(alpha)
        return col

    @staticmethod
    def font(px: float = 9.0, bold: bool = False, mono: bool = False) -> QFont:
        f = QFont("Consolas" if mono else "Microsoft YaHei UI")
        f.setPixelSize(max(6, int(round(px))))
        f.setBold(bold)
        return f

    def rr(self, x, y, w, h, r=5.0, fill=None, stroke=None, sw=1.0,
           dash=False, alpha=None) -> None:
        p = self.p
        if fill is None:
            p.setBrush(Qt.NoBrush)
        else:
            p.setBrush(QBrush(self.q(fill, alpha)))
        if stroke is None:
            p.setPen(QPen(Qt.NoPen))
        else:
            pen = QPen(self.q(stroke), sw)
            if dash:
                pen.setStyle(Qt.DashLine)
                pen.setDashPattern([3.0, 2.4])
            p.setPen(pen)
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    def line(self, x0, y0, x1, y1, color="BORDER", sw=1.0, dash=False,
             alpha=None) -> None:
        pen = QPen(self.q(color, alpha), sw)
        if dash:
            pen.setStyle(Qt.DashLine)
            pen.setDashPattern([3.0, 2.4])
        self.p.setPen(pen)
        self.p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

    def text(self, x, y, s, px=9.0, color="FG", bold=False, mono=False,
             align=Qt.AlignLeft | Qt.AlignVCenter, w=240.0, h=18.0,
             alpha=None) -> None:
        p = self.p
        p.setFont(self.font(px, bold, mono))
        p.setPen(QPen(self.q(color, alpha)))
        p.drawText(QRectF(x, y - h / 2.0, w, h), int(align), s)

    def bar(self, x, y, w, h, color="FG_MUTED", alpha=130, r=None) -> None:
        self.rr(x, y, w, h, min(h / 2.0, 2.5) if r is None else r,
                fill=color, alpha=alpha)

    def badge(self, x, y, n, r=8.5) -> None:
        p = self.p
        acc = self.q("ACCENT")
        p.setPen(QPen(self.q("UI_BG"), 1.8))
        p.setBrush(QBrush(acc))
        p.drawEllipse(QPointF(x, y), r, r)
        luma = 0.2126 * acc.redF() + 0.7152 * acc.greenF() + 0.0722 * acc.blueF()
        ink = QColor("#111111") if luma > 0.6 else QColor("#ffffff")
        p.setPen(QPen(ink))
        p.setFont(self.font(10.5, bold=True))
        p.drawText(QRectF(x - r, y - r, 2 * r, 2 * r), int(Qt.AlignCenter), str(n))

    def poly(self, pts, color, sw=1.8, fill=None, close=False) -> None:
        if len(pts) < 2:
            return
        pen = QPen(self.q(color), sw)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        path = QPainterPath(QPointF(*pts[0]))
        for pt in pts[1:]:
            path.lineTo(QPointF(*pt))
        if close:
            path.closeSubpath()
        self.p.setPen(pen)
        self.p.setBrush(QBrush(self.q(fill)) if fill is not None else Qt.NoBrush)
        self.p.drawPath(path)

    def arrow(self, pts, color="ACCENT", sw=1.5, dashed=False, head=6.0) -> None:
        if len(pts) < 2:
            return
        pen = QPen(self.q(color), sw)
        pen.setCapStyle(Qt.RoundCap)
        if dashed:
            pen.setStyle(Qt.DashLine)
            pen.setDashPattern([3.0, 2.2])
        self.p.setPen(pen)
        self.p.setBrush(Qt.NoBrush)
        path = QPainterPath(QPointF(*pts[0]))
        for pt in pts[1:]:
            path.lineTo(QPointF(*pt))
        self.p.drawPath(path)
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        ang = math.atan2(y1 - y0, x1 - x0)
        a1 = ang + math.radians(152)
        a2 = ang - math.radians(152)
        tri = QPolygonF([QPointF(x1, y1),
                         QPointF(x1 + head * math.cos(a1), y1 + head * math.sin(a1)),
                         QPointF(x1 + head * math.cos(a2), y1 + head * math.sin(a2))])
        self.p.setPen(QPen(Qt.NoPen))
        self.p.setBrush(QBrush(self.q(color)))
        self.p.drawPolygon(tri)

    def finish(self) -> QImage:
        self.p.end()
        return self.img

    # -- 组合件 -------------------------------------------------------
    def subplot(self, x, y, w, h, curves, *, active=False, legend=0,
                grid=True, axis=True, marks=False, pad_l=11.0, pad_b=9.0,
                pad_t=7.0, pad_r=7.0) -> None:
        """一个迷你 2D 子图：坐标框 + 网格 + 若干条曲线（可带样例图例）。"""
        self.rr(x, y, w, h, 5.0, fill="PLOT_BG",
                stroke="ACCENT" if active else "BORDER", sw=2.0 if active else 1.0)
        ix0, iy0 = x + pad_l, y + pad_t
        iw, ih = w - pad_l - pad_r, h - pad_t - pad_b
        if iw <= 6 or ih <= 6:
            return
        if grid:
            for k in (0.25, 0.5, 0.75):
                gx = ix0 + iw * k
                gy = iy0 + ih * k
                self.line(gx, iy0, gx, iy0 + ih, "DIM_LINE", 0.8, alpha=90)
                self.line(ix0, gy, ix0 + iw, gy, "DIM_LINE", 0.8, alpha=90)
        if axis:
            self.line(ix0, iy0, ix0, iy0 + ih, "DIM_LINE", 1.2)
            self.line(ix0, iy0 + ih, ix0 + iw, iy0 + ih, "DIM_LINE", 1.2)
        for ci, fn in enumerate(curves):
            color = ("PALETTE", ci % 12)
            pts = []
            n = 40
            for i in range(n + 1):
                t = i / n
                v = max(0.02, min(0.98, float(fn(t))))
                pts.append((ix0 + iw * t, iy0 + ih * (1.0 - v)))
            self.poly(pts, self.c["PALETTE"][color[1]], 1.7)
            if marks:
                for i in range(4, n, 8):
                    px, py = pts[i]
                    self.p.setPen(QPen(self.q("PLOT_BG"), 1.0))
                    self.p.setBrush(QBrush(self.q(self.c["PALETTE"][color[1]])))
                    self.p.drawEllipse(QPointF(px, py), 2.4, 2.4)
        if legend:
            lx, ly = ix0 + 4, iy0 + 5
            for k in range(min(legend, len(curves))):
                yy = ly + k * 11
                col = self.c["PALETTE"][k]
                self.line(lx, yy, lx + 16, yy, col, 2.2)
                self.bar(lx + 20, yy - 1.8, 26 + (k * 13) % 20, 3.6,
                         "FG_MUTED", 150)


def _wave(a=0.35, b=0.55, fa=6.0, fb=13.0, ph=0.4, slope=0.0):
    def fn(t):
        return (a + slope * (t - 0.5) + b * 0.5 * (1 + math.sin(2 * math.pi * fa * t + ph))
                + (1 - b) * 0.25 * math.sin(2 * math.pi * fb * t + 1.1 + ph))
    return fn


# ---------------------------------------------------------------- 图 1 总览
def _fig_overview(g: _Canvas) -> None:
    # 窗口外框
    g.rr(8, 8, 644, 314, 10, fill="UI_BG", stroke="BORDER", sw=1.2)
    # 菜单栏
    g.line(8, 38, 652, 38, "BORDER", 1.0)
    g.rr(18, 17, 14, 12, 3, fill="ACCENT")            # 品牌图标
    x = 42
    for w in (26, 34, 34, 22, 22):
        g.bar(x, 20, w, 6, "FG_MUTED", 150)
        x += w + 9
    # 窗口三键：最小化 / 最大化 / 关闭
    g.line(618, 24, 626, 24, "FG_MUTED", 1.3)
    g.rr(633, 19, 8, 8, 1.2, stroke="FG_MUTED", sw=1.1)
    g.line(642, 19, 648, 25, "FG_MUTED", 1.3)
    g.line(648, 19, 642, 25, "FG_MUTED", 1.3)
    # 左栏（文件 / 工作区）
    g.rr(16, 46, 152, 234, 6, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.bar(26, 56, 62, 6, "FG_MUTED", 170)
    g.bar(26, 72, 42, 5, "FG_MUTED", 110)
    rows = [(26, 0), (26, 1), (40, 2), (54, 2), (40, 1), (54, 2), (40, 2), (54, 1), (40, 2)]
    yy = 90
    for i, (indent, lvl) in enumerate(rows):
        bx = 26 + indent
        if lvl == 1:
            g.rr(bx, yy - 3.5, 7, 7, 1.5, fill="ACCENT", alpha=200)
            g.bar(bx + 13, yy - 2.5, 49 + (i * 7) % 22, 5, "FG", 150)
        elif lvl == 2:
            col = g.c["PALETTE"][(i * 3) % 10]
            g.line(bx, yy, bx + 9, yy, col, 2.2)
            g.bar(bx + 15, yy - 2.5, 42 + (i * 11) % 26, 5, "FG_MUTED", 140)
            # 勾选框
            g.rr(x=16 + 152 - 26, y=yy - 4.5, w=9, h=9, r=1.8, stroke="FG_MUTED", sw=1.0)
            if i in (2, 3, 5):
                g.rr(x=16 + 152 - 24, y=yy - 2.5, w=5, h=5, r=1.0, fill="ACCENT")
        yy += 17.5
    # 绘图区（2×2）
    g.rr(176, 46, 396, 234, 6, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    sx = [182, 376]
    sy = [52, 166]
    sw_, sh_ = 188, 108
    curves = [
        (_wave(0.3, 0.55, 2.0, 5.0, 0.2), _wave(0.25, 0.4, 3.0, 7.0, 1.2)),
        (_wave(0.35, 0.5, 2.5, 6.0, 0.7),),
        (_wave(0.4, 0.45, 1.8, 4.0, 1.9), _wave(0.2, 0.5, 4.0, 8.0, 0.4), _wave(0.3, 0.4, 3.2, 6.0, 2.2)),
        (_wave(0.3, 0.6, 2.2, 5.5, 0.9),),
    ]
    for i in range(4):
        r, c = divmod(i, 2)
        g.subplot(sx[c], sy[r], sw_, sh_, curves[i], active=(i == 0),
                  legend=2 if i == 0 else 0, marks=(i == 3))
    # 底部统计栏
    g.rr(16, 286, 556, 28, 5, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.text(42, 300, "A-B", 9.5, "ACCENT", bold=True, w=40)
    for k in range(6):
        g.bar(78 + k * 80, 297, 58 - (k % 2) * 14, 5, "FG_MUTED", 140)
    # 右工具条
    g.rr(580, 46, 54, 268, 6, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    for k in range(8):
        by = 56 + k * 31
        hl = k in (1, 3, 5)
        g.rr(590, by, 34, 21, 4.0, fill="ACCENT" if hl else "UI_BG",
             stroke="ACCENT" if hl else "BORDER", sw=1.0, alpha=48 if hl else None)
        if hl:
            g.rr(590, by, 34, 21, 4.0, stroke="ACCENT", sw=1.1)
        g.bar(600, by + 8, 14, 5, "ACCENT" if hl else "FG_MUTED", 190 if hl else 130)
    # 编号
    g.badge(38, 39, 1)
    g.badge(160, 60, 2)
    g.badge(570, 290, 3)
    g.badge(586, 53, 4)
    g.badge(27, 300, 5)


# ---------------------------------------------------------------- 图 2 布局
def _fig_layout(g: _Canvas) -> None:
    xs, ys = 14, 14
    cw, ch = 196, 86
    gap = 8
    fs = [_wave(0.3, 0.55, 2.0, 5.0, 0.2), _wave(0.35, 0.5, 2.5, 6.0, 0.7),
          _wave(0.4, 0.45, 1.8, 4.0, 1.9), _wave(0.3, 0.6, 2.2, 5.5, 0.9)]
    for i in range(4):
        r, c = divmod(i, 2)
        x = xs + c * (cw + gap)
        y = ys + r * (ch + gap)
        g.subplot(x, y, cw, ch, (fs[i],), active=(i == 0))
        g.text(x + cw / 2 - 10, y + ch / 2, str(i + 1), 12, "FG_MUTED",
               bold=True, align=Qt.AlignCenter, w=20, alpha=110)
    # 1 号子图右上角的拖动把手（2×3 圆点）
    hx, hy = xs + cw - 16, ys + 10
    g.rr(hx - 8, hy - 8, 16, 15, 4, fill="PANEL_BG", stroke="ACCENT", sw=1.0)
    for rr_ in range(2):
        for cc_ in range(3):
            g.p.setPen(QPen(Qt.NoPen))
            g.p.setBrush(QBrush(g.q("ACCENT")))
            g.p.drawEllipse(QPointF(hx - 3.6 + cc_ * 3.6, hy - 2.6 + rr_ * 5.2), 1.15, 1.15)
    # 虚线箭头：把 1 号拖到 4 号交换
    cx4, cy4 = xs + (cw + gap) + cw * 0.62, ys + (ch + gap) + ch * 0.62
    g.arrow([(hx - 2, hy + 10), (hx + 26, hy + 44), (cx4 - 6, cy4 - 16)],
            "ACCENT", 1.5, dashed=True, head=6.5)
    # 右侧：放大的工具条（布局按钮 + 行列数）
    g.rr(470, 14, 176, 186, 7, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    # 布局按钮
    g.rr(486, 30, 42, 30, 5, fill="ACCENT", alpha=42)
    g.rr(486, 30, 42, 30, 5, stroke="ACCENT", sw=1.3)
    for rr_ in range(2):
        for cc_ in range(2):
            g.rr(495 + cc_ * 11, 39 + rr_ * 11, 8, 8, 1.5, fill="ACCENT", alpha=200)
    # 行列微调框 2 × 2
    g.rr(538, 30, 42, 30, 5, fill="UI_BG", stroke="BORDER", sw=1.0)
    g.text(538, 45, "2", 13, "FG", bold=True, align=Qt.AlignCenter, w=42)
    g.rr(588, 30, 42, 30, 5, fill="UI_BG", stroke="BORDER", sw=1.0)
    g.text(588, 45, "2", 13, "FG", bold=True, align=Qt.AlignCenter, w=42)
    g.text(580, 45, "×", 12, "FG_MUTED", align=Qt.AlignCenter, w=10)
    # 其余按钮示意
    for k in range(4):
        by = 76 + k * 29
        g.rr(486, by, 144, 21, 4, fill="UI_BG", stroke="BORDER", sw=1.0)
        g.bar(498, by + 8, 40 - k * 4, 5, "FG_MUTED", 120)
    g.badge(516, 24, 2, r=8)
    g.badge(566, 24, 3, r=8)
    g.badge(hx - 26, hy, 1, r=8.5)


# ---------------------------------------------------------------- 图 3 数据
def _fig_data(g: _Canvas) -> None:
    files = ["CSV", "TXT", "TSV", "DAT", "XLSX"]
    for i, nm in enumerate(files):
        y = 16 + i * 38
        g.rr(14, y, 122, 30, 5, fill="PANEL_BG", stroke="BORDER", sw=1.0)
        # 文件图标
        g.rr(24, y + 8, 11, 14, 2, fill="UI_BG", stroke="ACCENT", sw=1.0)
        g.line(26.5, y + 12, 32.5, y + 12, "ACCENT", 1.0)
        g.line(26.5, y + 15.5, 32.5, y + 15.5, "ACCENT", 1.0)
        g.text(44, y + 15, nm, 10.5, "FG", bold=True, mono=True, w=86)
    # 拖入箭头
    g.arrow([(142, 108), (176, 108), (206, 108)], "ACCENT", 1.6, dashed=True, head=7)
    g.badge(176, 90, 1)
    # 右侧：导入后的数据树
    g.rr(212, 14, 434, 188, 7, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.bar(224, 26, 70, 5, "FG_MUTED", 120)
    g.line(212, 42, 646, 42, "BORDER", 1.0)
    cols = [("Time", True), ("Alt", True), ("Temp", False), ("RPM", True), ("Vib", False)]
    yy = 62
    for i, (nm, checked) in enumerate(cols):
        if i == 0:
            g.rr(224, yy - 9, 12, 12, 2, fill="ACCENT", alpha=205)
            g.text(227, yy - 2.5, "X", 8.5, "UI_BG", bold=True, w=12)
        else:
            g.line(224, yy - 3, 236, yy - 3, g.c["PALETTE"][i - 1], 2.4)
        g.text(248, yy - 2, nm, 10, "FG", mono=True, w=60)
        g.bar(302, yy - 4.5, 40 + (i * 17) % 26, 4, "FG_MUTED", 90)
        bx = 616
        g.rr(bx, yy - 8, 13, 13, 2.5, fill="ACCENT" if checked else "UI_BG",
             stroke="ACCENT" if checked else "BORDER", sw=1.1)
        if checked:
            g.p.setPen(QPen(g.q("UI_BG"), 1.8))
            g.p.drawLine(QPointF(bx + 3, yy - 1.5), QPointF(bx + 5.6, yy + 1.2))
            g.p.drawLine(QPointF(bx + 5.6, yy + 1.2), QPointF(bx + 10, yy - 4.5))
        yy += 25
    g.line(212, 160, 646, 160, "BORDER", 1.0)
    g.text(224, 177, "Time  →  X", 10, "FG_MUTED", mono=True, w=110)
    g.text(330, 177, "Alt / RPM  →  Y", 10, "FG_MUTED", mono=True, w=150)
    g.badge(424, 60, 2, r=8)
    g.badge(494, 177, 3, r=8)


# ---------------------------------------------------------------- 图 4 曲线与游标
def _fig_curves(g: _Canvas) -> None:
    x, y, w, h = 16, 14, 628, 196
    g.rr(x, y, w, h, 6, fill="PLOT_BG", stroke="BORDER", sw=1.1)
    ix0, iy0 = x + 26, y + 22
    iw, ih = w - 44, h - 58
    ix1, iy1 = ix0 + iw, iy0 + ih
    for k in range(1, 6):
        g.line(ix0 + iw * k / 6, iy0, ix0 + iw * k / 6, iy1, "DIM_LINE", 0.8, alpha=70)
    for k in range(1, 4):
        g.line(ix0, iy0 + ih * k / 4, ix1, iy0 + ih * k / 4, "DIM_LINE", 0.8, alpha=70)
    g.line(ix0, iy0, ix0, iy1, "DIM_LINE", 1.3)
    g.line(ix0, iy1, ix1, iy1, "DIM_LINE", 1.3)
    # 刻度小短线
    for k in range(1, 7):
        xx = ix0 + iw * k / 6
        g.line(xx, iy1, xx, iy1 + 3.5, "DIM_LINE", 1.0)
    for k in range(1, 4):
        yy = iy0 + ih * k / 4
        g.line(ix0 - 3.5, yy, ix0, yy, "DIM_LINE", 1.0)
    # 轴标题（用短条示意）
    g.bar(ix0 + iw / 2 - 26, iy1 + 15, 52, 5, "FG_MUTED", 130)
    g.p.save()
    g.p.translate(x + 10, iy0 + ih / 2)
    g.p.rotate(-90)
    g.bar(-24, -2.5, 48, 5, "FG_MUTED", 130)
    g.p.restore()
    # 两条曲线
    def fn_a(t):
        return 0.52 + 0.26 * math.sin(2 * math.pi * 2.1 * t + 0.4) + 0.10 * math.sin(2 * math.pi * 5.2 * t + 1.0)
    def fn_b(t):
        return 0.28 + 0.42 * t + 0.10 * math.sin(2 * math.pi * 3.0 * t + 0.2) - 0.10 * t * t
    pts_a, pts_b = [], []
    n = 90
    for i in range(n + 1):
        t = i / n
        pts_a.append((ix0 + iw * t, iy1 - ih * fn_a(t)))
        pts_b.append((ix0 + iw * t, iy1 - ih * fn_b(t)))
    g.poly(pts_a, g.c["PALETTE"][0], 2.0)
    g.poly(pts_b, g.c["PALETTE"][1], 2.0)
    for i in range(8, n, 12):       # 第二条带数据点标记
        px, py = pts_b[i]
        g.p.setPen(QPen(g.q("PLOT_BG"), 1.2))
        g.p.setBrush(QBrush(g.q(g.c["PALETTE"][1])))
        g.p.drawEllipse(QPointF(px, py), 2.6, 2.6)
    # 图例（左上）
    lx, ly = ix0 + 8, iy0 + 6
    g.rr(lx - 4, ly - 4, 104, 34, 4, fill="PLOT_BG", alpha=210)
    for i, colr in enumerate((g.c["PALETTE"][0], g.c["PALETTE"][1])):
        yy = ly + 5 + i * 15
        g.line(lx + 2, yy, lx + 22, yy, colr, 2.6)
        g.bar(lx + 28, yy - 2.2, 34 + (i * 14) % 18, 4.4, "FG", 175)
    g.badge(lx + 118, ly + 4, 2, r=8)
    # A-B 游标与区间
    ax = ix0 + iw * 0.32
    bx = ix0 + iw * 0.66
    g.rr(ax, iy0, bx - ax, ih, 0, fill="ACCENT", alpha=26)
    g.line(ax, iy0, ax, iy1, "AB_A", 1.6)
    g.line(bx, iy0, bx, iy1, "AB_B", 1.6)
    for cx, colr, lab in ((ax, g.c["AB_A"], "A"), (bx, g.c["AB_B"], "B")):
        g.rr(cx - 8, iy0 - 9, 16, 15, 3.5, fill=colr)
        g.text(cx - 8, iy0 - 1.5, lab, 10, "#ffffff", bold=True,
               align=Qt.AlignCenter, w=16)
    g.badge(ax + 16, iy0 + 28, 3, r=8)
    # 读数框（贴在曲线上）
    t0 = 0.45
    rx, ry = ix0 + iw * t0, iy1 - ih * fn_b(t0)
    g.line(rx, ry, rx + 34, ry - 26, "BORDER", 1.0)
    g.rr(rx + 34, ry - 46, 66, 32, 4, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.p.setPen(QPen(Qt.NoPen))
    g.p.setBrush(QBrush(g.q(g.c["PALETTE"][1])))
    g.p.drawEllipse(QPointF(rx + 43, ry - 30), 2.6, 2.6)
    g.bar(rx + 49, ry - 34, 40, 4, "FG", 160)
    g.bar(rx + 49, ry - 24, 28, 3.5, "FG_MUTED", 140)
    g.badge(rx + 104, ry - 48, 1, r=8)


# ---------------------------------------------------------------- 图 5 数据提示
def _fig_tip(g: _Canvas) -> None:
    x, y, w, h = 16, 12, 400, 180
    g.rr(x, y, w, h, 6, fill="PLOT_BG", stroke="BORDER", sw=1.1)
    ix0, iy0 = x + 26, y + 18
    iw, ih = w - 40, h - 42
    ix1, iy1 = ix0 + iw, iy0 + ih
    for k in (1, 2, 3):
        g.line(ix0 + iw * k / 4, iy0, ix0 + iw * k / 4, iy1, "DIM_LINE", 0.8, alpha=70)
        g.line(ix0, iy0 + ih * k / 4, ix1, iy0 + ih * k / 4, "DIM_LINE", 0.8, alpha=70)
    g.line(ix0, iy0, ix0, iy1, "DIM_LINE", 1.3)
    g.line(ix0, iy1, ix1, iy1, "DIM_LINE", 1.3)
    # 一条曲线
    def fn(t):
        return 0.5 + 0.3 * math.sin(2 * math.pi * 2.0 * t + 0.5) + 0.08 * math.sin(2 * math.pi * 6.0 * t + 1.2)
    pts = [(ix0 + iw * i / 80, iy1 - ih * fn(i / 80)) for i in range(81)]
    g.poly(pts, g.c["PALETTE"][0], 2.0)
    # 吸附到采样点的方点 + 引线 + 读数框
    t0 = 0.58
    px, py = ix0 + iw * t0, iy1 - ih * fn(t0)
    g.line(px, py, px + 30, py - 24, "BORDER", 1.0)
    g.rr(px - 4.5, py - 4.5, 9, 9, 1.5, fill=g.c["PALETTE"][0],
         stroke="UI_BG", sw=1.2)
    g.rr(px + 30, py - 46, 92, 34, 4, fill="PANEL_BG", stroke="ACCENT", sw=1.3)
    g.bar(px + 37, py - 37, 44, 4.5, "FG", 175)
    g.bar(px + 37, py - 27, 62, 3.6, "FG_MUTED", 140)
    g.bar(px + 37, py - 19, 52, 3.6, "FG_MUTED", 140)
    g.badge(px - 16, py + 16, 1, r=8.5)     # 方点=吸附采样点
    g.badge(px + 128, py - 44, 2, r=8.5)    # 读数框
    # Shift+click 提示：文案随界面语言走词表，详细说明见 guide.html 词条
    t = tip_texts(g.lang)
    g.rr(x + 12, y + h - 28, 118, 20, 4, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.text(x + 22, y + h - 18, t["shift"], 10, "ACCENT", bold=True, mono=True, w=44)
    g.text(x + 68, y + h - 18, t["click"], 9.5, "FG", w=58)
    g.badge(x + 4, y + h - 18, 3, r=8.5)
    # 右侧操作说明：文字垂直居中到卡片中线（yy+4）
    rx0, ry0 = 432, 24
    g.text(rx0, ry0, t["after"], 11, "FG", bold=True, w=200)
    steps = [(t["op1"], t["d1"]), (t["op2"], t["d2"]),
             (t["op3"], t["d3"]), (t["op4"], t["d4"])]
    for i, (op, desc) in enumerate(steps):
        yy = ry0 + 26 + i * 34
        mid = yy + 4                      # 卡片 (yy-11 .. yy+19) 的垂直中线
        g.rr(rx0, yy - 11, 210, 30, 5, fill="PANEL_BG", stroke="BORDER", sw=1.0)
        g.rr(rx0 + 9, mid - 6, 3, 12, 1.5, fill="ACCENT", alpha=170)
        g.text(rx0 + 18, mid, op, 9.5, "FG", bold=True, w=74)
        g.text(rx0 + 96, mid, desc, 9.5, "FG_MUTED", w=110)


# ---------------------------------------------------------------- 图 6 同步缩放
def _fig_sync(g: _Canvas) -> None:
    # 左：联动的一对子图（视窗一致）
    def zoomed(t):
        return 0.5 + 0.38 * math.sin(2 * math.pi * 2.4 * t + 0.6) + 0.10 * math.sin(2 * math.pi * 5 * t)
    def full(t):
        return 0.5 + 0.36 * math.sin(2 * math.pi * 7.0 * t + 0.6) + 0.10 * math.sin(2 * math.pi * 15 * t)
    g.subplot(18, 16, 288, 80, (zoomed,), grid=True)
    g.subplot(18, 112, 288, 80, (zoomed,), grid=True)
    # 两格之间的联动标志：双向箭头
    g.arrow([(162, 97), (162, 103), (162, 109)], "ACCENT", 1.6, head=4.5)
    g.arrow([(162, 109), (162, 103), (162, 97)], "ACCENT", 1.6, head=4.5)
    g.badge(190, 104, 1, r=8.5)
    # 右：取消同步缩放的子图（仍在完整量程上）
    g.subplot(352, 46, 290, 110, (full,), active=True, grid=True, marks=False)
    g.badge(624, 66, 2, r=8.5)
    # 锁形图标（表示"固定不动"）
    lx, ly = 372, 62
    g.rr(lx, ly + 7, 16, 12, 2.5, fill="ACCENT")
    g.p.setPen(QPen(g.q("ACCENT"), 1.8))
    g.p.setBrush(Qt.NoBrush)
    g.p.drawArc(QRectF(lx + 3, ly, 10, 13), 0, 180 * 16)
    # 被挡住的箭头：左边缩放传不到右边
    g.line(314, 100, 344, 100, "FG_MUTED", 1.4, dash=True)
    g.line(322, 92, 332, 108, "AB_A", 2.0)
    g.line(332, 92, 322, 108, "AB_A", 2.0)


# ---------------------------------------------------------------- 图 6 三维
def _fig_view3d(g: _Canvas) -> None:
    cx, cy, sc = 176.0, 146.0, 56.0
    yaw, pitch = math.radians(36.0), math.radians(26.0)

    def proj(p):
        x, y, z = p
        x1 = x * math.cos(yaw) - y * math.sin(yaw)
        y1 = x * math.sin(yaw) + y * math.cos(yaw)
        y2 = y1 * math.cos(pitch) - z * math.sin(pitch)
        return (cx + x1 * sc, cy - y2 * sc + z * sc * 0.0)

    # 地面三块背面网格
    for k in (-0.5, 0.0, 0.5):
        g.line(*proj((-1, k, -1)), *proj((1, k, -1)), "DIM_LINE", 0.7, alpha=80)
        g.line(*proj((k, -1, -1)), *proj((k, 1, -1)), "DIM_LINE", 0.7, alpha=80)
        g.line(*proj((-1, 1, k)), *proj((1, 1, k)), "DIM_LINE", 0.7, alpha=80)
        g.line(*proj((k, 1, -1)), *proj((k, 1, 1)), "DIM_LINE", 0.7, alpha=80)
    # 12 条棱
    corners = [(a, b, c) for a in (-1.0, 1.0) for b in (-1.0, 1.0) for c in (-1.0, 1.0)]
    for i in range(8):
        for j in range(i + 1, 8):
            if sum(1 for k in range(3) if corners[i][k] != corners[j][k]) == 1:
                g.line(*proj(corners[i]), *proj(corners[j]), "GRID", 1.15, alpha=190)
    # 两条空间曲线
    helix, arc = [], []
    for i in range(61):
        t = i / 60.0
        a = 2 * math.pi * 1.6 * t
        helix.append(proj((0.62 * math.cos(a), 0.62 * math.sin(a), -0.85 + 1.7 * t)))
    for i in range(41):
        t = i / 40.0
        arc.append(proj((-0.8 + 1.6 * t, 0.55 * math.sin(math.pi * t) - 0.1,
                         0.55 * math.cos(math.pi * t))))
    g.poly(arc, g.c["PALETTE"][1], 2.0)
    g.poly(helix, g.c["PALETTE"][0], 2.0)
    # 轴名：放在各自角点外侧
    for corner, lab in (((1.0, -1.0, -1.0), "X"),
                        ((1.0, 1.0, -1.0), "Y"),
                        ((-1.0, 1.0, 1.0), "Z")):
        px, py = proj(corner)
        dx, dy = px - cx, py - cy
        n = math.hypot(dx, dy) or 1.0
        g.text(px + dx / n * 10 - 8, py + dy / n * 10 - 1, lab, 11,
               "FG_MUTED", bold=True, align=Qt.AlignCenter, w=16, h=16)
    # 三维图例（右上角、整块右对齐在框内）
    lgx, lgy = 330, 24
    for i, colr in enumerate((g.c["PALETTE"][0], g.c["PALETTE"][1])):
        yy = lgy + i * 17
        g.line(lgx + 34, yy, lgx + 54, yy, colr, 2.6)
        g.bar(lgx + 60, yy - 2.3, 40 + i * 12, 4.6, "FG", 175)
    g.badge(lgx + 22, lgy + 8, 3, r=8.5)

    # 右侧：视角预设卡片 2×2
    g.rr(442, 56, 200, 186, 7, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.bar(456, 68, 56, 5, "FG_MUTED", 130)
    labels = ("ISO", "XY", "XZ", "YZ")
    for i, lab in enumerate(labels):
        r, c = divmod(i, 2)
        tx = 456 + c * 90
        ty = 84 + r * 72
        hl = i == 0
        g.rr(tx, ty, 80, 60, 5, fill="UI_BG", stroke="ACCENT" if hl else "BORDER", sw=1.3 if hl else 1.0)
        g.text(tx, ty + 46, lab, 9.5, "ACCENT" if hl else "FG_MUTED", bold=True,
               align=Qt.AlignCenter, w=80, h=16)
    g.badge(622, 74, 4, r=8.5)
    g.badge(52, 226, 2, r=8.5)

    # 左下的旋转/平移/滚轮提示：几枚小图标
    g.rr(16, 232, 400, 24, 6, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.arrow([(30, 248), (38, 240), (46, 248)], "FG_MUTED", 1.3, head=4.0)
    g.bar(54, 242.5, 40, 4, "FG_MUTED", 130)
    g.line(112, 244, 128, 244, "FG_MUTED", 1.4)
    g.line(112, 244, 112, 237, "FG_MUTED", 1.4)
    g.line(112, 244, 112, 251, "FG_MUTED", 1.4)
    g.bar(136, 242.5, 46, 4, "FG_MUTED", 130)
    g.p.setPen(QPen(g.q("FG_MUTED"), 1.3))
    g.p.setBrush(Qt.NoBrush)
    g.p.drawEllipse(QPointF(208, 244), 5.2, 5.2)
    g.bar(220, 242.5, 42, 4, "FG_MUTED", 130)
    g.bar(284, 242.5, 50, 4, "FG_MUTED", 130)
    g.bar(348, 242.5, 44, 4, "FG_MUTED", 130)


# ---------------------------------------------------------------- 图 7 分析
def _fig_analysis(g: _Canvas) -> None:
    # 左：A-B 统计表
    g.rr(14, 14, 304, 200, 7, fill="PANEL_BG", stroke="BORDER", sw=1.0)
    g.rr(26, 24, 42, 18, 4, fill="ACCENT", alpha=45)
    g.rr(26, 24, 42, 18, 4, stroke="ACCENT", sw=1.0)
    g.text(26, 33, "A-B", 10, "ACCENT", bold=True, align=Qt.AlignCenter, w=42)
    # 表头
    for k, wbar in enumerate((38, 54, 48, 40, 46)):
        g.bar(28 + sum((38, 54, 48, 40, 46)[:k]) + k * 5, 54, wbar, 5, "FG_MUTED", 185)
    g.line(24, 66, 308, 66, "BORDER", 1.0)
    widths = [(34, 50, 44), (30, 60, 38), (40, 44, 52), (28, 66, 40),
              (36, 52, 46), (32, 58, 44)]
    for r, row in enumerate(widths):
        yy = 82 + r * 22
        xx = 28
        for k, wbar in enumerate(row):
            g.bar(xx, yy - 3, wbar, 5, "ACCENT" if k == 1 else "FG_MUTED",
                  150 if k == 1 else 120)
            xx += wbar + 22
        g.line(24, yy + 10, 308, yy + 10, "BORDER", 0.8, alpha=150)
    g.badge(298, 30, 1, r=8.5)
    # 右：频谱子图
    x, y, w, h = 336, 14, 310, 200
    g.rr(x, y, w, h, 6, fill="PLOT_BG", stroke="BORDER", sw=1.0)
    ix0, iy0 = x + 20, y + 16
    iw, ih = w - 34, h - 44
    ix1, iy1 = ix0 + iw, iy0 + ih
    for k in range(1, 5):
        g.line(ix0 + iw * k / 5, iy0, ix0 + iw * k / 5, iy1, "DIM_LINE", 0.8, alpha=70)
    g.line(ix0, iy0, ix0, iy1, "DIM_LINE", 1.2)
    g.line(ix0, iy1, ix1, iy1, "DIM_LINE", 1.2)
    # 频谱：底噪 + 两个峰
    spec = []
    n = 120
    for i in range(n + 1):
        t = i / n
        base = 0.10 + 0.035 * math.sin(37 * t + 0.5) + 0.025 * math.sin(91 * t)
        p1 = 0.62 * math.exp(-((t - 0.24) / 0.035) ** 2)
        p2 = 0.34 * math.exp(-((t - 0.58) / 0.045) ** 2)
        v = min(0.95, base + p1 + p2)
        spec.append((ix0 + iw * t, iy1 - ih * v))
    fill_pts = [(ix0, iy1)] + spec + [(ix1, iy1)]
    g.p.setPen(QPen(Qt.NoPen))
    g.p.setBrush(QBrush(g.q("ACCENT", 38)))
    path = QPainterPath(QPointF(*fill_pts[0]))
    for pt in fill_pts[1:]:
        path.lineTo(QPointF(*pt))
    path.closeSubpath()
    g.p.drawPath(path)
    g.poly(spec, g.c["PALETTE"][1], 1.7)
    g.text(ix1 - 22, iy1 + 12, "Hz", 9.5, "FG_MUTED", mono=True, w=22)
    g.bar(ix0 + iw / 2 - 22, iy1 + 15, 44, 5, "FG_MUTED", 120)
    g.badge(x + 10, y + 14, 2, r=8.5)


# ---------------------------------------------------------------- 图 8 导出
def _fig_export(g: _Canvas) -> None:
    # 源：绘图区缩略
    sx, sy, sw, sh = 14, 36, 186, 124
    g.subplot(sx, sy, sw, sh, (_wave(0.3, 0.55, 2.0, 5.0, 0.2), _wave(0.25, 0.5, 3.0, 7.0, 1.2)),
              legend=2)
    g.text(sx, sy - 16, "PNG  ×2", 9.5, "FG_MUTED", mono=True, w=100)
    # 右侧格式目标
    tiles = [("PNG ×2", 248, 14, "ACCENT"), ("SVG", 452, 14, "PALETTE"),
             ("PDF", 248, 76, "AB_A"), ("CSV", 452, 76, "AB_B"),
             (".cvproj.json", 248, 138, "FG_MUTED")]
    tw, th = 194, 48
    tx0, ty0 = 210, 51
    for lab, tx, ty, colr in tiles:
        g.arrow([(tx0, ty0), (tx - 8, ty + th / 2)], "FG_MUTED", 1.2, head=5.0)
    for lab, tx, ty, colr in tiles:
        g.rr(tx, ty, tw, th, 6, fill="PANEL_BG", stroke="BORDER", sw=1.0)
        cc = g.c["ACCENT"] if colr in ("ACCENT", "PALETTE") else g.c[colr]
        g.rr(tx + 12, ty + 13, 22, 22, 4, fill=cc, alpha=55)
        g.rr(tx + 12, ty + 13, 22, 22, 4, stroke=cc, sw=1.2)
        g.text(tx + 44, ty + th / 2, lab, 11.5, "FG", bold=True,
               mono=lab.startswith(".") or "×" in lab or lab in ("CSV",), w=tw - 50)


_DRAW = {
    "overview": _fig_overview,
    "layout": _fig_layout,
    "data": _fig_data,
    "curves": _fig_curves,
    "tip": _fig_tip,
    "sync": _fig_sync,
    "view3d": _fig_view3d,
    "analysis": _fig_analysis,
    "export": _fig_export,
}


def figure_image(name: str, tokens: dict, scale: float = 2.0,
                 lang: str = "zh") -> QImage:
    """按当前主题 token 与界面语言画一张示意图；未知名字返回空图。"""
    fn = _DRAW.get(name)
    if fn is None:
        return QImage()
    g = _Canvas(name, tokens, scale, lang)
    try:
        fn(g)
    finally:
        img = g.finish()
    return img
