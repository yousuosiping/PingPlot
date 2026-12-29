# -*- coding: utf-8 -*-
"""把启动提示语用「白昼日记」手写体预渲染成图片资产（Windows 开发机运行）。

用法（在项目根目录）：
    python tools/render_splash_tips.py [--font 字体路径]

默认从本机用户字体目录找：%LOCALAPPDATA%\\Microsoft\\Windows\\Fonts\\BaiZhouRiJi-2.ttf

产物（assets/splash/tips/）：
    tip_zh_01.png … tip_zh_17.png   中文提示（2 倍像素、透明底白字）
    tip_en_01.png … tip_en_17.png   英文提示
    tips.json                       每条提示的逐字符布局（行坐标 / 字符边界），
                                    运行时按它做逐字打字机裁剪与着色

字体文件本身不随仓库分发，只提交渲染后的图片；缺资产时 cvsplash 会退回
系统手写体/默认字体动态绘制，不影响功能。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

W = 724.0                 # 逻辑排版宽度（780 卡片宽 - 左右各 28px 留白）
SCALE = 2                 # 2 倍像素渲染，高分屏不发虚
LINE_GAP = 2.0            # 行间距（逻辑像素）
SIZES = {"zh": 20, "en": 18}   # 逻辑字号
EXTRA_H = 1.0             # 图片底部多留 1px，避免收笔被裁
OUT_DIR = os.path.join(ROOT, "assets", "splash", "tips")
DEFAULT_FONT = os.path.join(
    os.environ.get("LOCALAPPDATA", ""),
    "Microsoft", "Windows", "Fonts", "BaiZhouRiJi-2.ttf")


def _layout_text(text, family, px_logical):
    """按卡片可用宽度排版，返回 (lines, h, layout, font)。坐标为逻辑像素。"""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QFont, QFontMetricsF, QTextLayout, QTextOption

    font = QFont(family)
    font.setPixelSize(int(round(px_logical * SCALE)))
    fm = QFontMetricsF(font)
    layout = QTextLayout(text, font)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(opt)
    layout.beginLayout()
    y = 0.0
    lines = []
    while True:
        ln = layout.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(W * SCALE)
        ln.setPosition(QPointF(0.0, y))
        start = ln.textStart()
        cnt = ln.textLength()
        # xs[k]：本行显示前 k 个字符时的右边界（相对正文左缘，逻辑像素）
        xs = []
        for k in range(cnt + 1):
            w = ln.x() + fm.horizontalAdvance(text[start:start + k])
            xs.append(round(w / SCALE, 2))
        lines.append({
            "start": start,
            "count": cnt,
            "y": round(y / SCALE, 2),
            "h": round(ln.height() / SCALE, 2),
            "xs": xs,
        })
        y += ln.height() + LINE_GAP * SCALE
    layout.endLayout()
    total_h = round(y / SCALE - LINE_GAP, 2)
    return lines, total_h, layout


def _render_png(text, family, px_logical, path):
    """渲染成透明底白字 PNG（2x 像素），返回布局信息。"""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    lines, total_h, layout = _layout_text(text, family, px_logical)
    pw = int(math.ceil(W * SCALE))
    ph = int(math.ceil((total_h + EXTRA_H) * SCALE))
    img = QImage(pw, ph, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
    p.setPen(QColor(255, 255, 255))
    layout.draw(p, QPointF(0.0, 0.0))
    p.end()
    img.save(path, "PNG")
    return lines, total_h


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", default=DEFAULT_FONT, help="字体文件路径（ttf/otf）")
    args = ap.parse_args()
    if not os.path.isfile(args.font):
        print(f"找不到字体文件：{args.font}", file=sys.stderr)
        return 2
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])       # noqa: F841
    fid = QFontDatabase.addApplicationFont(args.font)
    fams = QFontDatabase.applicationFontFamilies(fid)
    if not fams:
        print("字体加载失败", file=sys.stderr)
        return 2
    family = fams[0]
    print("字体族：", fams)

    import cvstrings
    import cvsplash

    os.makedirs(OUT_DIR, exist_ok=True)
    keys = cvsplash.tip_keys()
    data = {"font": family, "scale": SCALE, "width": W, "items": {"zh": [], "en": []}}
    for lang in ("zh", "en"):
        for i, key in enumerate(keys, 1):
            text = getattr(cvstrings.TEXT[key], lang)
            fname = f"tip_{lang}_{i:02d}.png"
            lines, total_h = _render_png(
                text, family, SIZES[lang], os.path.join(OUT_DIR, fname))
            data["items"][lang].append({
                "key": key, "file": fname, "text": text,
                "chars": len(text), "w": W, "h": total_h, "lines": lines,
            })
            print(f"  {fname}: {len(text)} 字 {len(lines)} 行 h={total_h}")
    with open(os.path.join(OUT_DIR, "tips.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("写入：", os.path.join(OUT_DIR, "tips.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
