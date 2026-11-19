"""把 cvstrings.TEXT 导出成 CSV，便于人工校对或交给翻译。

用法：
    python tools/export_strings.py                # 打印到屏幕
    python tools/export_strings.py out.csv        # 写到文件（UTF-8 BOM，Excel 直接开）

列：key, zh, en, 占位符。占位符列是给校对者看的——中英两边必须一致，
不一致的行在最后一列标 "MISMATCH"，自测里也有同一项检查（cvstrings.problems()）。
"""

from __future__ import annotations

import csv
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import cvstrings  # noqa: E402


def rows() -> list[list[str]]:
    out = [["key", "zh", "en", "placeholders"]]
    for key in cvstrings.keys():
        ent = cvstrings.TEXT[key]
        pz = cvstrings.placeholders(ent.zh)
        pe = cvstrings.placeholders(ent.en)
        mark = "" if pz == pe else "MISMATCH"
        out.append([key, ent.zh, ent.en, ",".join(sorted(pz)), mark])
    return out


def main(argv: list[str]) -> int:
    data = rows()
    if len(argv) < 2:
        for r in data:
            print(" | ".join(r))
        print(f"\n共 {len(data) - 1} 条；结构问题 {len(cvstrings.problems())} 处", file=sys.stderr)
        return 0
    path = argv[1]
    # utf-8-sig：Excel 双击打开不乱码
    with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(data)
    print(f"已写出 {path}（{len(data) - 1} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
