"""生成 assets/pingplot.ico —— 供 exe 内嵌与快捷方式使用。

图标绘制只有一份逻辑：curveview._app_icon_pixmap()。本脚本按 APP_ICON_SIZES
逐尺寸渲染成 PNG，再用 Pillow 合成多分辨率 .ico，因此 exe 文件图标、桌面
快捷方式图标、窗口左上角图标三者形态完全一致。

用法（项目根目录）：
    python tools/make_icon.py
产物：
    assets/<应用名>.ico   （16/24/32/48/64/128/256 七种尺寸）
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication          # noqa: E402
from PIL import Image                                # noqa: E402

import curveview as cv                               # noqa: E402


def main() -> int:
    app = QApplication.instance() or QApplication([])   # noqa: F841  QPixmap 需要 GUI 实例
    out_dir = os.path.join(ROOT, "assets")
    os.makedirs(out_dir, exist_ok=True)

    # 逐尺寸精绘（不是拿大图缩：小尺寸下描边要重新算，才不会糊成一团）
    images = []
    for px in cv.APP_ICON_SIZES:
        pm = cv._app_icon_pixmap(px)
        tmp = os.path.join(out_dir, f"_tmp_{px}.png")
        pm.save(tmp, "PNG")
        images.append(Image.open(tmp).convert("RGBA"))
        os.remove(tmp)

    ico_path = os.path.join(out_dir, f"{cv.APP_NAME.lower()}.ico")
    big = images[-1]
    big.save(ico_path, format="ICO",
             sizes=[(im.width, im.height) for im in images],
             append_images=images[:-1])

    size_kb = os.path.getsize(ico_path) / 1024
    print(f"已生成 {ico_path}（{len(images)} 种尺寸，{size_kb:.1f} KB）")
    print("  尺寸: " + ", ".join(f"{im.width}x{im.height}" for im in images))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
