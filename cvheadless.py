# -*- coding: utf-8 -*-
"""无头导出：不开窗口、不进事件循环，跑完即退。

给脚本和 AI 用的两个动作：

* ``--export-png``：把绘图区渲染成图片（png/jpg/webp/bmp/svg/pdf）；
* ``--stats-out``：每条可见曲线一行统计（csv 给人看，json 给程序读）。

渲染仍然走 ``cvexport._render_widget``（界面里"导出图片"用的同一套），所以
出图和手点导出的结果一致；这一层只负责三件事——把窗口藏起来、把画布固定到
指定尺寸、把结果变成退出码和 stdout。没有这里的封装时，AI 只能拉起 GUI
再靠截图，既不能批处理也拿不到数字。

设计上刻意不碰主窗口的交互状态：不选中子图、不进导出菜单、不改用户的
主题/语言设置；``_flash`` 的提示落在隐藏的浮层上，不影响 stdout。
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import cvi18n as i18n
import cvlog
import cvstats
from cvexport import MIN_EXPORT_H, MIN_EXPORT_W, _EXT2FMT

# 无头模式的默认画布：16:9，够放 2×2 子图，也不至于让 PNG 大到几十兆
DEFAULT_SIZE = (1600, 900)
DEFAULT_WIN = (1400, 860)
MARGIN = 12                # 画布内边距：给坐标轴标签留呼吸位，同时保证输出正好 W×H
MAX_SIDE = 8000            # 再大就是误用：一张图几十兆、渲染几十秒


# ------------------------------------------------------------------ 参数解析

def parse_size(text: str) -> tuple[int, int]:
    """``1600x900`` / ``1600*900`` / ``1600×900`` → (1600, 900)。"""
    m = re.fullmatch(r"\s*(\d{2,5})\s*[x×*]\s*(\d{2,5})\s*", str(text or ""))
    if not m:
        raise ValueError(i18n.tr("cli.bad_size", text=text))
    w, h = int(m.group(1)), int(m.group(2))
    if w < MIN_EXPORT_W or h < MIN_EXPORT_H:
        raise ValueError(i18n.tr("cli.size_too_small", w=w, h=h,
                                 minw=MIN_EXPORT_W, minh=MIN_EXPORT_H))
    if w > MAX_SIDE or h > MAX_SIDE:
        raise ValueError(i18n.tr("cli.size_too_big", n=MAX_SIDE))
    return w, h


def parse_ab(text: str) -> tuple[float, float]:
    """``A,B`` → (lo, hi)。两端各自可以是数字或完整日期时间。

    只认完整日期时间（``2026-07-01 10:00:00``）而不猜"今天的 10 点"：数据里
    的日期各不相同，猜错一天就会得到一份看不出错的空统计，这种错最难发现。
    """
    from cvdata import _parse_time

    parts = [p.strip() for p in str(text or "").split(",")]
    if len(parts) != 2 or not all(parts):
        raise ValueError(i18n.tr("cli.bad_ab", text=text))
    vals: list[float] = []
    for p in parts:
        v = _parse_time(p)
        if v is None:
            try:
                v = float(p)
            except ValueError:
                raise ValueError(i18n.tr("cli.bad_ab_value", value=p)) from None
        if not np.isfinite(v):
            raise ValueError(i18n.tr("cli.bad_ab_value", value=p))
        vals.append(float(v))
    lo, hi = min(vals), max(vals)
    if lo == hi:
        raise ValueError(i18n.tr("cli.ab_empty"))
    return lo, hi


# ------------------------------------------------------------------ 数据整理

def _group_paths(win) -> dict[str, str]:
    """``短名/曲线名`` → 源文件名（统计表里要能看出这行来自哪个文件）。"""
    out: dict[str, str] = {}
    for g in getattr(win, "_groups", []):
        base = os.path.basename(getattr(g, "path", "") or "")
        for s in g.series:
            out[f"{g.short}/{s.name}"] = base
    return out


def collect(win, ab: tuple[float, float] | None = None) -> list[dict]:
    """取全部可见曲线，按 [A,B] 裁剪后算统计。

    返回的每一条都是扁平字典：既好写 CSV，也能直接塞进 JSON。
    """
    paths = _group_paths(win)
    out: list[dict] = []
    for s in win.collect_export_series("all"):
        x = np.asarray(s["x"], dtype=float)
        y = np.asarray(s["y"], dtype=float)
        if x.size != y.size:
            n = min(x.size, y.size)
            x, y = x[:n], y[:n]
        if ab is not None:
            m = (x >= ab[0]) & (x <= ab[1])
            x, y = x[m], y[m]
        st = cvstats.summarize(x, y)
        if not st["n"]:
            continue
        out.append({
            "file": paths.get(s["label"], ""),
            "label": s["label"],
            "group": s["group"],
            "name": s["name"],
            "xkind": s["kind"],
            **st,
        })
    return out


# ------------------------------------------------------------------ 输出

_STAT_COLS = (
    ("cli.col.x0", "xmin"), ("cli.col.x1", "xmax"),
    ("cli.col.n", "n"), ("cli.col.span", "duration"),
    ("cli.col.min", "ymin"), ("cli.col.max", "ymax"),
    ("cli.col.mean", "mean"), ("cli.col.median", "median"),
    ("cli.col.std", "std"), ("cli.col.rms", "rms"),
    ("cli.col.p2p", "p2p"), ("cli.col.zc", "zc"),
    ("cli.col.slope", "slope"), ("cli.col.first", "first"),
    ("cli.col.last", "last"), ("cli.col.delta", "delta"),
)


def _fmt_num(v) -> str:
    if v is None:
        return ""
    if isinstance(v, int):
        return str(v)
    v = float(v)
    if not np.isfinite(v):
        return ""
    if v != 0 and (abs(v) >= 1e7 or abs(v) < 1e-4):
        return f"{v:.6e}"
    return f"{v:.10g}"


def _xkind_text(d: dict) -> str:
    return (i18n.tr("cli.xkind.time") if d["xkind"] == "time"
            else i18n.tr("cli.xkind.value") if d["xkind"] == "value"
            else i18n.tr("cli.xkind.index"))


def _stats_table(rows: list[dict], *, keep_numbers: bool = False) -> list[list]:
    """统计行 → 二维表。keep_numbers 时数值列留原类型（给真 xlsx 用），
    否则统一转字符串（CSV 路径，Excel 双击直接可读）。两条路径共用列顺序。"""
    from cvexport import ExportMixin

    out = [[i18n.tr("cli.col.file"), i18n.tr("cli.col.label"),
            i18n.tr("cli.col.xkind")] + [i18n.tr(k) for k, _ in _STAT_COLS]]
    for d in rows:
        line = [d["file"], d["label"], _xkind_text(d)]
        for _k, key in _STAT_COLS:
            v = d.get(key)
            if key in ("xmin", "xmax") and d["xkind"] == "time" and v is not None:
                # 时间列的起止点是日期文本，不是秒数（与 A/B 表同一口径）
                line.append(ExportMixin._fmt_export_x(float(v), "time"))
            elif keep_numbers:
                line.append(v if v is None or isinstance(v, str)
                            else float(v))
            else:
                line.append(_fmt_num(v))
        out.append(line)
    return out


def write_stats(path: str, rows: list[dict]) -> str:
    """写统计表：.json 出 JSON，.xlsx 出真正的 xlsx，其余写 CSV（带 BOM）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        payload = {
            "ok": True,
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "series": rows,
        }
        with open(path, "w", encoding="utf-8", newline="") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return path
    if ext in (".xlsx", ".xlsm"):
        import cvxlsx
        cvxlsx.write_xlsx(path, [(i18n.tr("cli.stats.sheet"),
                                  _stats_table(rows, keep_numbers=True))])
        return path

    import csv as csvmod
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csvmod.writer(f)
        for line in _stats_table(rows):
            w.writerow(line)
    return path


def _ensure_visible(win) -> bool:
    """一条曲线都没勾时，自动勾上全部数值列。

    无头调用多半来自脚本/AI，它们不该先摸清"哪些列入选才会画"：什么都没勾
    时出图是一张空坐标轴、出统计是"没有可见曲线"，都是看上去成功、实际没有
    内容的结果。只在"确实一条都没勾"时才兜底，用户用 --select 指定过就不动。
    """
    if any(sp.canvas.visible_keys()
           for a in win.areas() for sp in a.subplots):
        return False
    names = {s.name.lower() for g in win._groups for s in g.series}
    if not names:
        return False
    return win.select_columns(names) > 0


def _ensure_parent(path: str) -> None:
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)


def apply_ab(win, ab: tuple[float, float]) -> list[str]:
    """把 A/B 区间应用到每个绘图区（图上会画出区间底色）。返回生效的区名。"""
    names: list[str] = []
    for a in win.areas():
        if a.is_spectrum_area():
            continue
        if a.ab_mode != "two":
            a.set_ab_mode("two")
        a.ab_a, a.ab_b = float(ab[0]), float(ab[1])
        a._sync_ab_all()
        a._emit_ab_stats()
        names.append(a.area_name)
    return names


def apply_cli_ab(win, text: str) -> list[str]:
    """``--ab`` 的文本 → 落到绘图区。存工程前也要走一遍，否则 A-B 存不进去。

    可重复调用：已经设成 two 且两端相同，再设一次结果不变。
    """
    return apply_ab(win, parse_ab(text))


def _settle_layout(area) -> None:
    """尺寸定下来之后，把"轴宽"和"刻度"这两件慢半拍的事推到终值。

    无头模式没有事件循环，`setWidth()` 只是改了 QGraphicsLayout 的约束，要等
    下一次重排才落到几何上。不推这一下，纵轴会停在 26px 的最小宽度——刻度
    数字（"1400" 这类）全被裁掉，只剩一个 "0"，图上看着像没有纵轴。
    """
    for _ in range(3):
        QApplication.processEvents()
    for sp in getattr(area, "subplots", []):
        try:
            # 刻度表带着"按当年轴长算出来的主刻度间距"缓存（_tick_sig）。窗口
            # 建起来时轴还很短，算出来是每 1000 一格；轴被撑到 600+ 像素后
            # 缓存没命中新长度就沿用旧间距，整根轴只剩 0 和 1000 两个刻度。
            # 清掉缓存重算一次，刻度与宽度才是这个大画布该有的密度。
            sp.canvas._tick_sig.clear()
            sp.canvas._sync_ticks()
            need = max(26, min(200, sp.canvas.left_axis_need()))
            sp.canvas.left_axis().setWidth(need)
        except Exception as exc:            # noqa: BLE001
            cvlog.warn_failed("headless left axis width", exc)
    for _ in range(3):
        QApplication.processEvents()


def export_image(win, path: str, size: tuple[int, int]) -> str:
    """把绘图区渲染到 path，输出像素正好是 size。

    做法是"外框当作画布"：控件先缩到 size 减去两圈内边距，再按内边距渲染，
    合起来正好 size。若直接把控件定成 size 再 margin=0 渲染，坐标轴刻度会
    贴着图边，看着像被裁了一刀。
    """
    area = win.area()
    if area is None:
        raise RuntimeError(i18n.tr("cli.no_area"))
    target = area.body
    inner = (max(1, size[0] - MARGIN * 2), max(1, size[1] - MARGIN * 2))
    old = target.size()
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    fmt = _EXT2FMT.get(ext) or ("png" if not ext else None)
    if fmt is None:
        raise ValueError(i18n.tr("cli.bad_image_ext", ext=ext))
    if not ext:
        path += ".png"

    _ensure_parent(path)
    target.setFixedSize(inner[0], inner[1])
    _settle_layout(area)
    try:
        area.set_export_mode(True)
        try:
            # 预热：按最终尺寸先画一遍再丢掉。刻度文字是"画的时候"才按当前
            # 轴长算出来的，不画这一遍，left_axis_need() 量到的还是默认视野
            # （0~1）的 "0"/"1"，纵轴只会留 31px，数据刻度全被裁掉。
            win._render_widget(target, scale=1.0, margin=MARGIN)
            _settle_layout(area)
            if fmt in ("svg", "pdf"):
                if not win._render_vector(target, path, fmt, margin=MARGIN):
                    raise RuntimeError(i18n.tr("cli.write_failed", path=path))
            else:
                img = win._render_widget(target, scale=1.0, margin=MARGIN)
                if img is None:
                    raise RuntimeError(i18n.tr("cli.render_failed"))
                if not img.save(path, fmt.upper()):
                    raise RuntimeError(i18n.tr("cli.write_failed", path=path))
        finally:
            area.set_export_mode(False)
    finally:
        target.setMinimumSize(0, 0)
        target.setMaximumSize(16777215, 16777215)
        target.resize(old)
    return path


# ------------------------------------------------------------------ 入口

def run(win, args) -> int:
    """执行无头导出；返回进程退出码（0 成功 / 2 失败）。

    窗口只是"离屏存在"：``WA_DontShowOnScreen`` 让它不弹出来，但布局、字号、
    主题仍按当前平台真实计算——这比强制 offscreen 平台插件可靠，后者拿不到
    系统中文字体，图上会出现方块。
    """
    size = DEFAULT_SIZE
    ab = None
    try:
        if getattr(args, "size", None):
            size = parse_size(args.size)
        if getattr(args, "ab", None):
            ab = parse_ab(args.ab)
    except ValueError as exc:
        print(i18n.tr("cli.error", msg=exc), file=sys.stderr)
        return 2

    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(*DEFAULT_WIN)
    win.show()
    for _ in range(8):
        QApplication.processEvents()

    if ab is not None:
        apply_ab(win, ab)
    auto = _ensure_visible(win)
    if auto:
        for _ in range(3):
            QApplication.processEvents()

    curves = sum(len(sp.canvas.visible_keys())
                 for a in win.areas() for sp in a.subplots)
    out: dict = {"ok": True, "ab": list(ab) if ab else None,
                 "auto_selected": auto, "curves": curves,
                 "images": [], "stats_file": None, "series": 0,
                 # --save-project 在主流程里已经存好了（存盘要在关窗之前），
                 # 这里只是把路径带进摘要，免得脚本再自己拼一遍
                 "project": getattr(args, "saved_project", None)}
    try:
        if getattr(args, "export_png", None):
            p = export_image(win, args.export_png, size)
            out["images"].append(os.path.abspath(p))
        if getattr(args, "stats_out", None):
            rows = collect(win, ab)
            if not rows:
                raise RuntimeError(i18n.tr("cli.no_series"))
            p = write_stats(args.stats_out, rows)
            out["stats_file"] = os.path.abspath(p)
            out["series"] = len(rows)
    except (OSError, ValueError, RuntimeError) as exc:
        print(i18n.tr("cli.error", msg=exc), file=sys.stderr)
        cvlog.warn_failed("headless export", exc)
        return 2
    finally:
        win.close()

    if getattr(args, "json", False):
        print(json.dumps(out, ensure_ascii=False))
    else:
        for p in out["images"]:
            print(i18n.tr("cli.saved_img", path=p))
        if out["stats_file"]:
            print(i18n.tr("cli.saved_stats", path=out["stats_file"],
                          n=out["series"]))
    return 0
