"""把 PyInstaller onedir 产物压成便携 zip（顶层保留产品文件夹名）。

用法：
    python tools/make_zip.py dist/PingPlot PingPlot_portable_v1.0.0.zip

用标准库而非 Compress-Archive：后者会与同时运行的 ISCC 抢 DLL 文件锁，
失败信息也难读。
"""

from __future__ import annotations

import os
import sys
import zipfile


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("用法: python tools/make_zip.py <源目录> <输出.zip>")
        return 2
    src, out = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    if not os.path.isdir(src):
        print(f"[ERROR] 源目录不存在: {src}")
        return 1
    base = os.path.basename(src)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, _dirs, files in os.walk(src):
            for fn in files:
                path = os.path.join(root, fn)
                arc = f"{base}/{os.path.relpath(path, src).replace(os.sep, '/')}"
                z.write(path, arc)
                n += 1
    print(f"[OK] {out}")
    print(f"     {n} 个文件，{os.path.getsize(out) / 1048576:.1f} MB，顶层目录 {base}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
