"""发版冒烟检查：把过去两次打包才暴露的问题固化成可重复运行的检查。

两个阶段：

    python tools/preflight.py source      打包前：版本一致性、自测、lint、词表、符号
    python tools/preflight.py artifacts   打包后：产物版本、中文输出、无头出图、错误码、zip 实跑

不带参数时两个阶段都跑。任一 FAIL 退出码为 1，全绿为 0。

检查项都来自真实踩过的坑：

- 版本源分散（pyproject / version_info / 文档曾长期停在旧号）
- 自测绿但漏了真机路径（这里只保证基线不倒退，真机路径另见 §8.6 的场景验收）
- 窗口版 exe 的 stdout 为 None / 管道 cp936 乱码（只能靠实跑发现）
- 便携包解压后不等于绿色目录（曾只查了 zip 结构没跑）
- --size 0x0 必须退 2（错误路径不能悄悄成功）
"""

from __future__ import annotations

import ast
import csv
import glob
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PROD_MODULES = sorted(
    os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "cv*.py"))
) + ["curveview.py"]


class Report:
    """逐条打印检查结论，末尾汇总结数。"""

    def __init__(self) -> None:
        self.n_ok = self.n_fail = self.n_warn = self.n_skip = 0

    def check(self, cond: bool, name: str, detail: str = "") -> bool:
        if cond:
            self.n_ok += 1
            print(f"[OK]   {name}" + (f" — {detail}" if detail else ""))
        else:
            self.n_fail += 1
            print(f"[FAIL] {name}" + (f" — {detail}" if detail else ""))
        return bool(cond)

    def warn(self, name: str, detail: str = "") -> None:
        self.n_warn += 1
        print(f"[WARN] {name}" + (f" — {detail}" if detail else ""))

    def skip(self, name: str, detail: str = "") -> None:
        self.n_skip += 1
        print(f"[SKIP] {name}" + (f" — {detail}" if detail else ""))

    def finish(self) -> int:
        print(
            f"\n小结：{self.n_ok} 通过 / {self.n_fail} 失败 / "
            f"{self.n_warn} 警告 / {self.n_skip} 跳过"
        )
        return 1 if self.n_fail else 0


def _read(rel: str) -> str:
    path = os.path.join(ROOT, rel)
    if not os.path.isfile(path):
        return ""
    return io.open(path, encoding="utf-8", errors="replace").read()


def _app_version() -> str:
    for name in ("cvapp.py", "curveview.py"):
        m = re.search(r'^APP_VERSION = "([^"]+)"', _read(name), re.M)
        if m:
            return m.group(1)
    return ""


def _quad(version: str) -> str:
    nums = [int(x) for x in re.findall(r"\d+", version)][:4]
    nums += [0] * (4 - len(nums))
    return ".".join(str(n) for n in nums)


def check_source(rep: Report, skip_selftest: bool = False) -> None:
    """打包前：源码自身的健康度，不依赖任何产物。"""
    print("\n=== 阶段 1/2：打包前源码检查 ===")
    ver = _app_version()
    rep.check(bool(ver), "源码能读到 APP_VERSION", ver or "未找到")

    # 版本四处一致：APP_VERSION / pyproject / version_info / 打包脚本读取结果
    pyproject = re.search(r'^version = "([^"]+)"', _read("pyproject.toml"), re.M)
    rep.check(bool(pyproject) and pyproject.group(1) == ver,
              "pyproject.toml 版本与源码一致",
              pyproject.group(1) if pyproject else "缺 version 字段")

    vi = _read("version_info.txt")
    m_vi = re.search(r"StringStruct\('FileVersion',\s*'([^']+)'\)", vi)
    m_quad = re.search(r"(\d+,\s*\d+,\s*\d+,\s*\d+)", vi)
    rep.check(bool(m_vi) and m_vi.group(1) == ver,
              "version_info.txt 字符串版本一致",
              m_vi.group(1) if m_vi else "缺字符串版本")
    want_quad = _quad(ver).replace(".", ", ")
    rep.check(bool(m_quad) and re.sub(r"\s+", " ", m_quad.group(1)) == want_quad,
              "version_info.txt 四段版本一致",
              m_quad.group(1) if m_quad else "缺四段版本")

    out = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "read_version.py")],
        cwd=ROOT, capture_output=True, timeout=30,
    )
    fields = out.stdout.decode("utf-8", "replace").strip().split("|")
    rep.check(out.returncode == 0 and len(fields) == 3 and fields[1] == ver,
              "read_version.py 输出与源码一致", "|".join(fields))

    # 文档头部版本：这一项过去总是靠手工补，最容易漏
    for doc in ("README.md", "HANDOVER.md"):
        rep.check(ver in _read(doc), f"{doc} 正文写的是当前版本", ver)

    # 自测：PASS 数只增不减，FAIL 必须为 0
    if skip_selftest:
        rep.skip("自测（--no-selftest）")
    else:
        try:
            p = subprocess.run(
                [sys.executable, "selftest_curveview.py"],
                cwd=ROOT, capture_output=True, timeout=900,
            )
            text = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
            n_pass = len(re.findall(r"\bPASS\b", text))
            n_fail = len(re.findall(r"\bFAIL\b", text))
            rep.check(n_fail == 0 and n_pass >= 1000,
                      "自测无 FAIL 且 PASS 数在基线之上",
                      f"PASS={n_pass} FAIL={n_fail} rc={p.returncode}")
            hm = re.search(r"自测：\*\*(\d+) 条 PASS", _read("HANDOVER.md"))
            if hm:
                rep.check(int(hm.group(1)) <= n_pass,
                          "HANDOVER 头部 PASS 数不超过实测",
                          f"文档={hm.group(1)} 实测={n_pass}")
        except subprocess.TimeoutExpired:
            rep.check(False, "自测在 15 分钟内跑完", "超时")

    # ruff 只管生产模块：selftest 里有 21 条存量告警，不纳入门槛
    p = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *PROD_MODULES,
         "--output-format", "concise"],
        cwd=ROOT, capture_output=True, timeout=180,
    )
    detail = p.stdout.decode("utf-8", "replace").strip().splitlines()[:3]
    rep.check(p.returncode == 0, "生产模块 ruff 零告警",
              "；".join(detail) if detail else f"{len(PROD_MODULES)} 个模块")

    # 词表双语齐全、占位符一致
    try:
        import cvstrings
        problems = cvstrings.problems()
        rep.check(not problems, "词表健康度",
                  f"{len(cvstrings.keys())} 条；{problems[:2]}" if problems
                  else f"{len(cvstrings.keys())} 条")
    except Exception as exc:                       # noqa: BLE001 - 脚本要给出可读原因
        rep.check(False, "词表健康度", repr(exc))

    # 拆分后靠 import * 保住的 cv.X 符号，ruff 容易误删
    try:
        import curveview as cv
        # 走 AST 而不是正则：自测的注释里写着 `cv.X = ...`，那是说明文字，
        # 不是真用到的符号（正则会把它当成缺失的 X 报出来）。
        tree = ast.parse(_read("selftest_curveview.py"))
        used = sorted({n.attr for n in ast.walk(tree)
                       if isinstance(n, ast.Attribute)
                       and isinstance(n.value, ast.Name) and n.value.id == "cv"})
        missing = [n for n in used if not hasattr(cv, n)]
        rep.check(not missing, "自测用到的 cv.* 符号仍然存在",
                  f"{len(used)} 个符号，缺 {missing[:5]}" if missing
                  else f"{len(used)} 个符号")
    except Exception as exc:                       # noqa: BLE001
        rep.check(False, "自测用到的 cv.* 符号仍然存在", repr(exc))

    # 语法检查（ruff 不查语法错误以外的 import 期问题，这里补一道）
    targets = [os.path.join(ROOT, "curveview.py"),
               os.path.join(ROOT, "selftest_curveview.py"),
               *glob.glob(os.path.join(ROOT, "cv*.py"))]
    p = subprocess.run([sys.executable, "-m", "py_compile", *targets],
                       cwd=ROOT, capture_output=True, timeout=180)
    rep.check(p.returncode == 0, "全部生产模块与自测可编译",
              p.stderr.decode("utf-8", "replace")[:160])


def _ps_field(path: str, field: str) -> str:
    """读 exe 的版本资源；非 Windows 返回空串。"""
    if os.name != "nt":
        return ""
    cmd = f"(Get-Item '{path}').VersionInfo.{field}"
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-Command", cmd],
                           capture_output=True, timeout=60)
    except OSError:
        return ""
    return p.stdout.decode("utf-8", "replace").strip()


def _png_size(path: str) -> tuple[int, int] | None:
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def _sample_csv(d: str) -> str:
    """造一份带中文列名的样本，专测中文输出与管道编码。"""
    path = os.path.join(d, "f.csv")
    t0 = datetime(2026, 7, 1, 8, 0)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["时间", "高度", "空速"])
        for i in range(400):
            w.writerow([(t0 + timedelta(seconds=2 * i)).strftime("%Y-%m-%d %H:%M:%S"),
                        3000 + 900 * math.sin(i / 30), 220 + 30 * math.sin(i / 20)])
    return path


def _run_exe(exe: str, args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    # 隔离用户真实偏好：本机 settings.json 可能是英文（lang=en），会让词表错误文案
    # 走英文，冒烟断言"中文原因"假失败。指向临时空目录后语言走默认 zh，测的是产品
    # 默认行为而非用户当前偏好；CSV 列名本身与语言无关，其余检查不受影响。
    env = os.environ.copy()
    env["LOCALAPPDATA"] = os.path.join(tempfile.gettempdir(), "pingplot_preflight_appdata")
    os.makedirs(env["LOCALAPPDATA"], exist_ok=True)
    return subprocess.run([exe, *args], capture_output=True, timeout=timeout, env=env)


def _smoke_exe(rep: Report, exe: str, d: str, tag: str) -> None:
    """对一个 exe 跑四条真实命令行路径，中文输出必须可直接按 UTF-8 读。"""
    csv_path = _sample_csv(d)

    p = _run_exe(exe, ["--csv", csv_path, "--list-columns"])
    text = p.stdout.decode("utf-8", "replace")
    rep.check(p.returncode == 0 and all(x in text for x in ("时间", "高度", "空速")),
              f"{tag}：--list-columns 中文正常", text.strip().replace("\n", " / ")[:80])

    out_png = os.path.join(d, f"{tag}_out.png")
    out_csv = os.path.join(d, f"{tag}_stats.csv")
    p = _run_exe(exe, ["--csv", csv_path, "--select", "高度,空速",
                       "--export-png", out_png, "--stats-out", out_csv,
                       "--size", "1200x700", "--json"])
    raw = p.stdout.decode("utf-8", "replace").strip()
    try:
        summary = json.loads(raw)
    except (ValueError, TypeError):
        summary = {}
    rep.check(p.returncode == 0 and summary.get("ok") is True
              and summary.get("curves") == 2,
              f"{tag}：无头出图+统计返回 JSON 摘要", raw[:120])
    rep.check(_png_size(out_png) == (1200, 700),
              f"{tag}：导出图尺寸精确等于 1200x700", str(_png_size(out_png)))
    if os.path.isfile(out_csv):
        lines = io.open(out_csv, encoding="utf-8-sig", errors="replace").read().splitlines()
        rep.check(len(lines) == 3, f"{tag}：统计表含表头与两条曲线", f"{len(lines)} 行")
    else:
        rep.check(False, f"{tag}：统计表落地", "文件不存在")

    p = _run_exe(exe, ["--csv", csv_path, "--export-png",
                       os.path.join(d, f"{tag}_bad.png"), "--size", "0x0"])
    err = p.stderr.decode("utf-8", "replace")
    rep.check(p.returncode == 2 and "尺寸" in err,
              f"{tag}：非法尺寸退出码 2 且给出中文原因",
              f"rc={p.returncode} {err.strip()[:60]}")


def check_artifacts(rep: Report) -> None:
    """打包后：三件产物的版本、结构与真机命令行路径。"""
    print("\n=== 阶段 2/2：打包产物冒烟 ===")
    ver = _app_version()
    # Win7 分支产物统一带 win7 后缀，避免与 main 的产物重名互相覆盖
    exe = os.path.join(ROOT, "dist", "PingPlot_win7", "PingPlot.exe")
    zip_path = os.path.join(ROOT, f"PingPlot_win7_portable_v{ver}.zip")
    setup = os.path.join(ROOT, "dist_installer", f"PingPlot_win7_setup_{ver}.exe")

    for path, name in ((exe, "绿色版 exe"),
                       (zip_path, "便携 zip"),
                       (setup, "安装包")):
        rep.check(os.path.isfile(path), f"{name}存在且文件名带当前版本",
                  os.path.relpath(path, ROOT))
    if not os.path.isfile(exe):
        rep.warn("后续产物检查跳过", "绿色版 exe 不存在（还没打包？）")
        return

    got = _ps_field(exe, "FileVersion")
    rep.check(got.startswith(ver), "绿色版 exe 版本资源正确",
              f"期望 {ver} / 实得 {got or '非 Windows 或读不到'}")
    if os.path.isfile(setup):
        got_setup = _ps_field(setup, "ProductVersion")
        rep.check(got_setup.startswith(ver), "安装包版本资源正确",
                  f"期望 {ver} / 实得 {got_setup or '非 Windows 或读不到'}")

    if os.path.isfile(zip_path):
        try:
            with zipfile.ZipFile(zip_path) as z:
                names = z.namelist()
                top = {n.split("/")[0] for n in names}
                n_src = sum(len(files) for _root, _dirs, files
                            in os.walk(os.path.join(ROOT, "dist", "PingPlot_win7")))
                rep.check(top == {"PingPlot_win7"} and
                          "PingPlot_win7/PingPlot.exe" in names,
                          "zip 顶层是 PingPlot_win7/ 且含 exe", f"{len(names)} 条")
                rep.check(len(names) == n_src,
                          "zip 条目数与绿色目录文件数一致",
                          f"zip={len(names)} 目录={n_src}")
        except zipfile.BadZipFile as exc:
            rep.check(False, "zip 可正常打开", str(exc))

    with tempfile.TemporaryDirectory(prefix="pingplot_preflight_") as d:
        _smoke_exe(rep, exe, d, "green")
        if os.path.isfile(zip_path):
            unzip_dir = os.path.join(d, "unzipped")
            os.makedirs(unzip_dir, exist_ok=True)
            try:
                with zipfile.ZipFile(zip_path) as z:
                    z.extractall(unzip_dir)
                unpacked = os.path.join(unzip_dir, "PingPlot_win7", "PingPlot.exe")
                rep.check(os.path.isfile(unpacked), "便携包解压出 exe")
                if os.path.isfile(unpacked):
                    _smoke_exe(rep, unpacked, d, "portable")
            except (zipfile.BadZipFile, OSError) as exc:
                rep.check(False, "便携包解压实跑", str(exc))

    rep.warn("未做安装包实际安装/卸载", "会改注册表与程序目录，需人工确认")


def main(argv: list[str]) -> int:
    stage = argv[1] if len(argv) > 1 else "all"
    if stage not in ("source", "artifacts", "all"):
        print("用法: python tools/preflight.py [source|artifacts|all] [--no-selftest]")
        return 2
    rep = Report()
    if stage in ("source", "all"):
        check_source(rep, "--no-selftest" in argv)
    if stage in ("artifacts", "all"):
        check_artifacts(rep)
    return rep.finish()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
