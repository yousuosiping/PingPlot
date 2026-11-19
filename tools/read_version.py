"""输出 `应用名|版本号|四段版本`，供 .bat 打包脚本读取。

版本唯一来源是 cvapp.py 顶部的 APP_NAME / APP_VERSION（早期在 curveview.py，
拆分后下沉，这里先读 cvapp.py、读不到再退回老位置）；打包脚本不重复硬编码，
改版本时只改源码一处。

用法：
    for /f "tokens=1,2,3 delims=|" %%a in ('python tools\\read_version.py') do ...
"""

from __future__ import annotations

import io
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 新位置优先；curveview.py 仅作兼容回退
SOURCES = ("cvapp.py", "curveview.py")


def _read(name: str) -> str:
    path = os.path.join(ROOT, name)
    if not os.path.exists(path):
        return ""
    return io.open(path, encoding="utf-8").read()


def main() -> int:
    src = ""
    name = ver = None
    for cand in SOURCES:
        src = _read(cand)
        name = re.search(r'^APP_NAME = "(.+?)"', src, re.M)
        ver = re.search(r'^APP_VERSION = "(.+?)"', src, re.M)
        if name and ver:
            break
    if not (name and ver):
        print("ERROR|0.0.0|0.0.0.0")
        return 1
    app, v = name.group(1), ver.group(1)
    nums = [int(x) for x in re.findall(r"\d+", v)][:4]
    nums += [0] * (4 - len(nums))
    print(f"{app}|{v}|{'.'.join(str(n) for n in nums)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
