"""轻量数据模型：标注、绘图样式、曲线/数据组与横轴解析（无 Qt 依赖）。

阶段 D 拆分第四刀：把 curveview.py 里的数据层搬到这里——标记形状常量、
A/B 统计列定义、时间戳格式化与"时间列→秒"换算、横轴解析（x_values/resolve_x）、
Series/Group 两个数据类，以及建组与流式读取。只依赖 numpy / cvdata / cvformat /
cvstream / cvtheme，不碰 Qt，因此可以被任何模块安全导入。

curveview.py 以原名 import 回来，cv.Series / cv.X_AUTO / cv.x_values 等
既有引用（含自测）保持有效。

版本 1.2.16（阶段 D / curveview 拆分第四刀）。
"""
from __future__ import annotations

import ast
import csv as csvmod
import json
import os
import re
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from operator import itemgetter

import numpy as np

import cvi18n as i18n
import cvtheme
from cvdata import (STREAM_MIN_BYTES, _as_float, _finalize_table,
                    _looks_monotonic, _num_col_chunk, _numeric_column,
                    _parse_time, _time_col_chunk, _time_column)
from cvformat import _fmt_count, _fmt_stat, _fmt_value, _timeish
from cvstream import (guess_encoding as _guess_encoding,
                      split_line as _split_line,
                      split_text_rows_ex as _split_text_rows_ex)
from cvtheme import ACCENT
from cvui import _LS2QT

# 子图 X 轴选择器的两个哨兵值（原 curveview 常量，随数据层一起搬来）
X_AUTO = ""              # 跟随各文件自动识别的时间列
# 行号：用 \x01 前缀而不是 \x00——PySide2（Qt5）的 QVariant 不接受内嵌 NUL，
# 列表控件存这个哨兵会抛 ValueError。旧工程里的 \x00index 由 normalize_xsel 折算。
X_INDEX = "\x01index"
_LEGACY_X_INDEX = "\x00index"


def normalize_xsel(val):
    """兼容旧工程：把历史哨兵 "\\x00index" 折成当前 X_INDEX。"""
    if val == _LEGACY_X_INDEX:
        return X_INDEX
    return val

# Series 的默认配色：与原实现一致，固定取浅色主题调色板首色。
# （建组时 build_series 先用 _color_for 按列名占位，进工作区后由按组轮转
# 的 _assign_colors 重新定色；这里只是兜底。）
_DEFAULT_COLOR = cvtheme.tokens(cvtheme.DEFAULT_THEME)["PALETTE"][0]

@dataclass
class Annotation:
    """图内文字/箭头标注：位置用数据坐标，缩放跟着走。"""
    kind: str = "text"          # text | arrow
    text: str = ""
    x: float = 0.0
    y: float = 0.0
    color: str = ACCENT
    angle: float = -45.0
    dx: float = 32.0
    dy: float = -24.0


@dataclass
class PlotStyle:
    """一张子图的绘制属性。改样式不必重建窗口。"""

    font_family: str = ""          # "" = 跟随应用默认字体
    font_size: int = 100           # 相对字号（%）
    font_bold: bool = False        # 刻度/标题加粗
    font_italic: bool = False      # 刻度/标题斜体
    # 网格：none 不显示 / major 只主网格 / both 主+次网格
    grid: str = "major"
    grid_alpha: float = 0.25
    # 刻度线：none 不显示 / major 只主刻度 / both 主+次刻度
    ticks: str = "major"
    box: bool = True               # 画不画 ViewBox 的四边框
    axis_labels: bool = True       # 显示 X/Y 轴标题
    log_y: bool = False
    # 相对线宽（%）：100 = 基准。
    # 默认改为 50（约原来的一半），细线更接近前八十回那种清淡笔意。
    # 旧工程里的百分比（20~300）在载入时按 /3 换算，保证外观不变。
    line_width: float = 50.0
    # 数据点标记：总开关 + 相对大小（%）。
    # 形状不在这里——那是曲线自己的属性（Series.mark），一行里几条曲线
    # 各用一种形状，和颜色一样用来区分"这条是谁"。每个采样点都画，
    # 点太密时由界面提示用户关掉，不做抽样。
    marks: bool = False
    mark_size: float = 100.0
    # 图例里是否带上数据名（"文件名/列名"）。多组数据叠在一格时，同名曲线
    # 分不清出自哪个文件；名字太长或只想看列名时可以关掉。
    legend_tag: bool = False       # 默认只写列名（不带文件名前缀）
    # 纵轴标题。默认空——纵轴一律留空，名字统一交给图例，各格画幅才同宽；
    # 只有频谱这类"纵轴单位非写不可"的图才填（见 PlotArea.make_spectrum）。
    y_label: str = ""
    # 读数小数位：readout 管图上的 A-B / 标记 / 游标读数，stat 管底部统计表
    # 与统计导出。两者分开——图上的读数想看 4 位、导出表格想看 2 位是常事。
    # 旧工程没有这两个字段，载入时 dataclass 默认值兜底为 2，行为与以前一致。
    readout_digits: int = 2
    stat_digits: int = 2

    def with_grid_lines(self) -> tuple[bool, bool]:
        on = self.grid != "none"
        return (on, on)


# ---------------------------------------------------------------- 标记与列定义
# (词表 key, 内部值)：内部值是 pyqtgraph symbol，存进工程文件、永不翻译。
# key 逐个显式写而不是拼 "mk."+内部值——"+" 这类符号拼不进合法的词表键名。
MARKER_STYLES = (
    ("mk.o_open", "o_open"),
    ("mk.o", "o"),
    ("mk.s", "s"),
    ("mk.t", "t"),
    ("mk.d", "d"),
    ("mk.x", "x"),
    ("mk.plus", "+"),
)
MARK_UNSET = "mk.auto"          # 下拉里"交给自动分配"那一项的 key
# 当前可视范围里超过这么多采样点，标记就画不成"点"、只会连成一条粗带，
# 索性直接不显示（见 open_style_dialog）。只数**当前横轴窗口里**的点，
# 不数全量数据——十万行的曲线缩到一小段，照样只有几百个点。
# 3000 ≈ "一格 800~1200px 宽时曲线比像素还密"。
MARK_POINT_MAX = 3000
_MARK_KEYS = tuple(k for _t, k in MARKER_STYLES)   # 校验用：认不认得出这个形状
# 自动分配的顺序：空心圆/方块/三角比实心圆更"透气"，密集数据下先给它们
_MARK_CYCLE = ("o_open", "s", "t", "d", "o", "x", "+")


def _mark_parts(mark: str) -> tuple[str, bool]:
    """标记键 -> (pyqtgraph symbol, 是否实心)。认不出的键退回空心圆。"""
    if not mark:
        return "o", False
    if mark.endswith("_open"):
        return (mark[:-5] or "o"), False
    return mark, True


def _next_free_mark(used) -> str:
    """在"已经被占用"的形状里挑一个还没用过的，按 _MARK_CYCLE 顺序轮换。

    七个形状全被占了就按已用数量错开——总比所有曲线挤在一个圆上好。
    """
    used = {m for m in used if m}
    for m in _MARK_CYCLE:
        if m not in used:
            return m
    return _MARK_CYCLE[len(used) % len(_MARK_CYCLE)]

# ---------------------------------------------------------------- A/B 统计列
# (词表 key, 内部值)。第一项是界面表头的 key；导出 CSV/Excel 时用
# cvstrings.zh(key) 取固定中文——导出的是数据产物，不随界面语言变。
AB_COLUMNS = (
    ("ab.sub", "sub"), ("ab.name", "name"),
    ("ab.t0", "t0"), ("ab.t1", "t1"), ("ab.span", "span"),
    ("ab.n", "n"), ("ab.y0", "y0"), ("ab.y1", "y1"),
    ("ab.delta", "delta"),
    ("ab.vmax", "vmax"), ("ab.vmin", "vmin"),
    ("ab.vmax_x", "vmax_x"), ("ab.vmin_x", "vmin_x"),
    ("ab.mean", "mean"), ("ab.median", "median"), ("ab.std", "std"),
    ("ab.p2p", "p2p"), ("ab.slope", "slope"),
    ("ab.rmse", "rmse"),
    ("ab.fdom", "fdom"), ("ab.integ", "integ"),
)


def _fmt_axis_time(v: float) -> str:
    """日期轴的 A/B 文本：零点值只写日期，其它写时分秒（带 2 位小数）。"""
    dt = datetime.fromtimestamp(float(v), tz=timezone.utc)
    if (dt.hour, dt.minute, dt.second, dt.microsecond) == (0, 0, 0, 0):
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%H:%M:%S.%f")[:-4]


def _fmt_ab_x(v: float, kind: str, bj: bool = False,
             date_only: bool = False, digits: int = 2) -> str:
    """AB 面板里的"时间"格，和图上刻度行的时间块**同格式**。

    digits 只作用于数值横轴；时间横轴有自己的刻度格式，不受它影响。
    """
    if kind == "time":
        if bj:
            return _fmt_clock(v)
        if date_only:
            return datetime.fromtimestamp(float(v), tz=timezone.utc).strftime("%Y-%m-%d")
        return _fmt_axis_time(v)
    if kind == "value":
        return _fmt_value(v, digits)
    return f"#{int(round(v))}"


def _ab_field(d: dict, key: str, *, for_excel: bool,
              kind: str, bj: bool, donly: bool, digits: int = 2):
    """按 AB_COLUMNS 的单个 key 从统计字典取一个字段。

    两处调用（Excel 导出 / 表格填充）原先各手写 21 字段，字段顺序与格式化
    容易漂移（优化项 #7）。这里统一字段取值规则，同时保留两条路径既有的
    None 语义差异：Excel 路径数值列保留原值/None，表格路径 None 显示 "—"、
    数值列格式化为字符串。时间列两条路径都走同一格式化器。
    """
    v = d.get(key)
    # 时间与间隔列：两条路径都格式化为字符串；None 时 Excel 给 None、表格给 "—"
    if key == "t0":
        return _fmt_ab_x(d["t0"], kind, bj, donly, digits)
    if key in ("t1", "vmax_x", "vmin_x"):
        if for_excel:
            return (_fmt_ab_x(v, kind, bj, donly, digits)
                    if v is not None else None)
        return "—" if v is None else _fmt_ab_x(v, kind, bj, donly, digits)
    if key == "span":
        return (_fmt_ab_span(d["span"], kind, digits)
                if d.get("span") is not None
                else (None if for_excel else "—"))
    # sub/name：文本原样
    if key in ("sub", "name"):
        return v
    # 数值列
    if v is None:
        return None if for_excel else "—"
    if key == "n":
        return v if for_excel else _fmt_count(v)
    if key == "fdom":
        return v if for_excel else _fmt_stat(v, digits) + " Hz"
    return v if for_excel else _fmt_stat(v, digits)


# ---------------------------------------------------------------- 时间与格式化
BJ_TZ = timezone(timedelta(hours=8))


def _is_bj_time_col(name: str) -> bool:
    """列名是不是"北京/本地时间"：BJTimeInt、BJTime、北京时间…（UTCTime 不算）。"""
    s = (name or "").strip().lower()
    if "bj" in s:
        return True
    _bj = chr(0x5317) + chr(0x4EAC)
    _local = chr(0x672C) + chr(0x5730) + chr(0x65F6) + chr(0x95F4)
    if _bj in (name or "") or _local in (name or ""):
        return True
    return any(k in s for k in ("localtime", "loc_time", "local_time"))


def _fmt_clock(v: float, with_ms: bool | None = None) -> str:
    """北京时间 → hh:mm:ss（时分秒之间加冒号：缺省正是"hhmmss"的要求，"""
    if v is None or not np.isfinite(float(v)):
        return "—"
    try:
        dt = datetime.fromtimestamp(float(v), tz=BJ_TZ)
    except (OverflowError, OSError, ValueError):
        return "—"
    text = dt.strftime("%H:%M:%S")
    if dt.microsecond and (with_ms is None or with_ms):
        text += f".{dt.microsecond // 1000:03d}"
    return text


def _packed_sod(v: float) -> float | None:
    """把一个"打包时刻"整数解析成当日秒数（含毫秒）；不是合法时刻返回 None。"""
    n = int(round(v))
    if n <= 0:
        return None
    digits = str(n)

    def mk(h, mi, s, ms):
        if 0 <= h < 24 and 0 <= mi < 60 and 0 <= s < 60 and 0 <= ms < 1000:
            return h * 3600 + mi * 60 + s + ms / 1000.0
        return None

    L = len(digits)
    cands = []
    if L <= 4:
        # 零点过后不到 10 秒：前导 0 全丢了（000000050 → 50，000000001000 → 1000），
        # 这个量级只可能是"当日毫秒数"
        cands.append(mk(0, 0, n // 1000, n % 1000))
    if L >= 9:                                  # HHMMSSmmm
        cands.append(mk(n // 10_000_000, (n // 100_000) % 100,
                        (n // 1_000) % 100, n % 1000))
    if L == 8:                                  # HHMMSScc 或 HMMSSmmm
        cands.append(mk(n // 1_000_000, (n // 10_000) % 100,
                        (n // 100) % 100, (n % 100) * 10))
        cands.append(mk(n // 10_000_000, (n // 100_000) % 100,
                        (n // 1_000) % 100, n % 1000))
    if L == 7:                                  # HMMSScc
        cands.append(mk(n // 1_000_000, (n // 10_000) % 100,
                        (n // 100) % 100, (n % 100) * 10))
    if L == 6:                                  # HHMMSS
        cands.append(mk(n // 10_000, (n // 100) % 100, n % 100, 0))
    if L == 5:                                  # HMMSS
        cands.append(mk(n // 10_000, (n // 100) % 100, n % 100, 0))
    for c in cands:
        if c is not None:
            return c
    return None


def _tod_to_epoch(sod: np.ndarray) -> np.ndarray:
    """当日秒数 → epoch 秒（锚在固定日期 2000-01-01 的北京零点）。"""
    base = datetime(2000, 1, 1, tzinfo=BJ_TZ).timestamp()
    out = np.full(sod.shape, np.nan)
    day = 0.0
    prev = None
    for i, v in enumerate(sod):
        if not np.isfinite(v):
            continue
        if prev is not None and v - prev < -43200.0:
            day += 86400.0
        prev = v
        out[i] = base + day + v
    return out


def _bj_time_array(vals: np.ndarray) -> np.ndarray:
    """把"北京时间"列换成 epoch 秒（含时区，可直接按 hh:mm:ss 显示）。"""
    a = np.asarray(vals, dtype=float)
    out = np.full(a.shape, np.nan)
    fin = a[np.isfinite(a) & (a > 0)]
    if fin.size == 0:
        return out
    med = float(np.median(fin))
    txt = f"{int(round(med))}"
    packed = (1e13 <= med < 1e17 and len(txt) in (14, 17)
              and 1990 <= int(txt[:4]) <= 2100)
    if packed:
        for i, v in enumerate(a):
            if not np.isfinite(v) or v <= 0:
                continue
            s = f"{int(round(v))}"
            if len(s) == 13:            # 到秒的 14 位被误写成 13 位（丢了一位）
                s = s.zfill(14)
            try:
                if len(s) >= 17:
                    dt = datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]),
                                  int(s[8:10]), int(s[10:12]), int(s[12:14]),
                                  int(s[14:17]) * 1000, tzinfo=BJ_TZ)
                else:
                    dt = datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]),
                                  int(s[8:10]), int(s[10:12]), int(s[12:14]),
                                  tzinfo=BJ_TZ)
                out[i] = dt.timestamp()
            except ValueError:
                continue
        return out

    # 只有时分秒的打包时刻（BJTimeInt 的常见写法）：按位数解析
    if 0 < med < 1e9 and len(txt) <= 9:
        sod = np.array([_packed_sod(v) if np.isfinite(v) else np.nan for v in a],
                       dtype=float)
        if np.isfinite(sod).any():
            return _tod_to_epoch(sod)

    if med >= 1e14:
        div = 1e6                  # 微秒
    elif med >= 1e11:
        div = 1e3                  # 毫秒
    else:
        div = 1.0                  # 秒
    return a / div


def group_time_arr(g: Group) -> tuple[np.ndarray, str]:
    """该数据源的"时间轴"数组与标签：所有跨子图的时间对齐都走它。"""
    idx = resolve_x(g, getattr(g, "x_col", X_AUTO))
    arr, kind, label = g.x_arr(idx)
    if kind == "time" or (kind == "value" and _timeish(label)):
        return arr, label
    if g.x_idx is not None:
        arr2, kind2, label2 = g.x_arr(g.x_idx)
        if kind2 == "time" or (kind2 == "value" and _timeish(label2)):
            return arr2, label2
    for i in list(g.times)[:1]:
        arr3, _k, label3 = g.x_arr(i)
        return arr3, label3
    return np.arange(g.rows, dtype=np.float64), i18n.tr("x.index_label")


def _x_sel_meta(g: Group, sel: str) -> tuple[int | None, str]:
    """把子图的横轴选择解析成 (列下标, kind)，不取数组。"""
    idx = resolve_x(g, sel)
    arr = g._xcache.get(idx)
    if arr is not None:
        return idx, arr[1]
    return idx, x_values(g, idx)[1]


def _fmt_ab_span(v: float, kind: str, digits: int = 2) -> str:
    """A-B 跨度：时间轴按"天/时:分:秒"读，数值轴跟统计小数位走。

    数值轴原来固定走 _fmt_value(2)，所以统计小数位改到 4/6 时"跨度"这一格
    不动，看起来像有的生效有的没生效。时间轴的 3 位毫秒是刻度格式的一部分，
    不受统计小数位影响。
    """
    if kind == "time":
        v = abs(v)
        # 超过一天就别再写成 192:00:00.000：日期轴的间隔按"天"读才直观
        if v >= 86400:
            days = v / 86400.0
            if abs(days - round(days)) < 1e-6:
                return i18n.tr("span.days_int", n=int(round(days)))
            return i18n.tr("span.days_float", n=f"{days:.2f}")
        if v < 60:
            return f"{v:.3f} s"
        m, s = divmod(v, 60)
        if m < 60:
            return f"{int(m)}:{s:06.3f}"
        h, m = divmod(int(m), 60)
        return f"{h}:{int(m):02d}:{s:06.3f}"
    return _fmt_stat(v, digits)

# ---------------------------------------------------------------- 数据层
@dataclass
class Series:
    """一条曲线。"""

    key: str
    uid: str
    idx: int
    name: str
    y: np.ndarray
    color: str = _DEFAULT_COLOR
    # 自定义图例名（"更改曲线"里逐条改）："" = 用列名。只影响图例文字，
    # 不改曲线的列名/数据组归属，导出仍按原列名。
    legend: str = ""
    # 线型（solid/dash/dot/…）：默认实线，可经工作区右键逐条改
    lstyle: str = "solid"
    # 数据点标记形状（见 MARKER_STYLES）。"" = 还没定，载入后由
    # _assign_colors 按同一份数据内不重样的顺序补上（像颜色一样逐条区分）。
    mark: str = ""
    # 这条曲线自己的横轴列（"更改曲线"里逐行选）。None = 跟随子图；
    # "" = 用该文件自动识别的时间列；"\x00index" = 行号；其余是列名。
    xsel: str | None = None
    # 有效值的上下界，载入时算一次。工作区树的 tooltip 每次重建都要显示范围，
    # 原来在那里现算 nanmin/nanmax：几十列 × 上万行，一勾一选就白扫一遍。
    lo: float = 0.0
    hi: float = 0.0

    def __len__(self) -> int:
        return int(self.y.size)


def apply_series_record(s: "Series", rec: dict) -> None:
    """把工程文件 / 撤销快照里的一条曲线记录盖到 s 上：缺的字段不动。

    "xsel" 用 in 判断而不是取真值：空串是合法的（表示回到自动横轴），
    漏掉这一条会把用户的横轴选择在载入时丢掉。
    """
    if rec.get("color"):
        s.color = str(rec["color"])
    if rec.get("lstyle") in _LS2QT:
        s.lstyle = str(rec["lstyle"])
    if rec.get("mark") in _MARK_KEYS:
        s.mark = str(rec["mark"])
    if "legend" in rec:
        s.legend = str(rec["legend"] or "")
    if "xsel" in rec:
        s.xsel = normalize_xsel(rec["xsel"])


def _relabel(label: str, old: str, new: str) -> str:
    """候选横轴标签里的旧列名换成新列名，保留"（日期）"这类后缀。"""
    if label == old:
        return new
    suf = i18n.tr("lbl.date_suffix")
    if suf and label == old + suf:
        return new + suf
    return label


_COL_CALL_RE = re.compile(
    r"\bcol\s*\(\s*(?P<q>['\"])(?P<body>(?:\\.|(?!\1).)*)\1\s*\)")
_STR_LIT_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
_EXPR_TOKEN_RE = re.compile(r"\x01(\d+)\x02")


def _rename_in_expr(expr: str, mapping: dict[str, str]) -> str:
    """把表达式里对旧列名的引用换成新名（一次可换多列）。

    自定义数据有两种引用写法，都要认：裸标识符（``Alt * 2``）和
    ``col("带空格的列名")``。只换整个标识符（Unicode 感知：中文列名
    ``新高度`` 不会被改名 ``高度`` 误伤），col() 字符串按字面量解码后再
    比较，引号/反斜杠列名不会拼出坏表达式；多列同时改名用占位符，A→B、
    B→A 这种互换不会串。
    """
    if not expr or not mapping:
        return expr
    repl: list[str] = []

    def tok(text: str) -> str:
        repl.append(text)
        return f"\x01{len(repl) - 1}\x02"

    def sub_col(m: re.Match) -> str:
        q, body = m.group("q"), m.group("body")
        try:
            val = ast.literal_eval(q + body + q)
        except (SyntaxError, ValueError):
            return tok(m.group(0))
        if isinstance(val, str) and val in mapping:
            return tok(f"col({json.dumps(mapping[val], ensure_ascii=False)})")
        return tok(m.group(0))

    expr = _COL_CALL_RE.sub(sub_col, expr)
    # 其余字符串字面量先保护起来，避免裸列名替换误改字符串内容
    expr = _STR_LIT_RE.sub(lambda m: tok(m.group(0)), expr)
    for old, new in mapping.items():
        if old.isidentifier():
            expr = re.sub(
                rf"(?<![\w.]){re.escape(old)}(?!\w)",
                lambda _m, new=new: tok(new), expr)
    return _EXPR_TOKEN_RE.sub(
        lambda m: repl[int(m.group(1))]
        if int(m.group(1)) < len(repl) else m.group(0), expr)


def can_rename(g: "Group", names: list[str]) -> bool:
    """校验一套新列名是否可用（改过名的那些非空、且不与别的列重名）。

    单独拆出来是给窗口层"先校验、再记撤销点"用的：校验不过就不该在
    撤销栈里留一步什么都没改的空记录。
    """
    if len(names) != len(g.header) or list(names) == list(g.header):
        return False
    change = {o: n for o, n in zip(g.header, names) if o != n}
    if not change or not all(change.values()):
        return False
    return len(set(names)) == len(names)


def apply_headers(g: "Group", names: list[str]) -> bool:
    """按整表把列名改成 names。**只改内存里的显示名，原始文件一字不动。**

    一次改多列也安全：拆成"旧名→新名"的映射后统一搬引用，互换
    （A→B、B→A）不会互相覆盖。一并搬走所有"按列名存"的东西：统一横轴、
    逐条曲线的横轴、候选轴标签、自定义数据表达式、改名记录。
    子图 x_sel、3D 行配置、筛选规则不在数据组里，由窗口层另行搬。
    """
    cur = list(g.header)
    names = [re.sub(r"\s+", " ", str(n or "")).strip() for n in names]
    if not can_rename(g, names):
        return False
    mapping = {o: n for o, n in zip(cur, names) if o != n}
    moved = {cur.index(o): n for o, n in mapping.items()}
    g.header = list(names)

    def relabel(label: str) -> str:
        if not isinstance(label, str):
            return label
        for o, n in mapping.items():
            hit = _relabel(label, o, n)
            if hit != label:
                return hit
        return label

    for s in g.series:
        if s.idx in moved:
            s.name = moved[s.idx]
        if isinstance(s.xsel, str):
            s.xsel = relabel(s.xsel)

    g.candidates = [(i, relabel(n)) for i, n in g.candidates]
    g.x_any = [(i, relabel(n)) for i, n in g.x_any]
    g.x_col = relabel(g.x_col)
    g.x_label = relabel(g.x_label)
    g.exprs = [(mapping.get(name, name), _rename_in_expr(expr, mapping))
               for name, expr in g.exprs]
    # 改名记录整表重建：改回原名的那条自然消失，不会越积越脏
    g.renames = {}
    for i, name in enumerate(names):
        orig = g.orig_header[i] if i < len(g.orig_header) else cur[i]
        if name != orig:
            g.renames[orig] = name
    g._xcache.clear()
    return True


def apply_rename(g: "Group", old: str, new: str) -> bool:
    """改一列的显示名（apply_headers 的单列版）。"""
    old = str(old or "")
    if old not in g.header:
        return False
    return apply_headers(g, [new if h == old else h for h in g.header])


def reset_renames(g: "Group") -> int:
    """把所有列名恢复成文件里的原名，返回恢复了几列。"""
    want = [g.orig_header[i] if i < len(g.orig_header) else h
            for i, h in enumerate(g.header)]
    n = sum(1 for a, b in zip(want, g.header) if a != b)
    if n and apply_headers(g, want):
        g.renames.clear()
        return n
    return 0



@dataclass
class Group:
    """一个数据文件对应的曲线组。"""

    uid: str
    path: str
    short: str                          # 文件名（去扩展名）
    rows: int = 0                       # 数据行数（首列可能是文本，不能靠 num[0] 取长度）
    tag: str = ""                       # 界面显示名（自动算出来的，见 _retag_groups）
    # 用户手改的显示名（"" = 用自动名）。自动命名每次增删组都会重算，
    # 所以手改的必须单独存一份，否则一加文件就被冲掉。
    tag_custom: str = ""
    # xlsx 工作簿里的工作表名（文本/CSV 等单表文件为空）。同一文件多张
    # 工作表会各成一个数据组，重载/改名记忆/工程记录都靠它区分。
    sheet: str = ""
    header: list[str] = field(default_factory=list)
    # 文件里的原列名（改名前）。重载文件、宽表列选择、写工程都按它对齐——
    # 改名只改界面，原文件和这串名字始终是同一份。
    orig_header: list[str] = field(default_factory=list)
    # 列改名记录：原列名 → 当前显示名。随工程/偏好保存，载入时按它重放。
    renames: dict[str, str] = field(default_factory=dict)
    num: list[np.ndarray | None] = field(default_factory=list)
    times: dict[int, np.ndarray] = field(default_factory=dict)   # 日期列解析缓存
    candidates: list[tuple[int, str]] = field(default_factory=list)   # 单调列：自动挑轴的候选
    x_any: list[tuple[int, str]] = field(default_factory=list)        # 全部可当横轴的列
    x_idx: int | None = None            # 默认横轴（自动识别的时间列）
    x_kind: str = "index"               # index | value | time
    x_label: str = i18n.tr("x.index_label")
    # "data"=来自文件；"spectrum"=由频谱分析生成（不能再被频谱一次）
    kind: str = "data"
    series: list[Series] = field(default_factory=list)
    skipped: int = 0
    # 工作区里给这组数据选的"统一横轴"（列名；X_AUTO=跟随自动时间列）。
    # 改它等于把整组数据的 X 换掉：所有"没自定义横轴"的子图跟着变。
    x_col: str = X_AUTO
    # 用户新增的自定义数据：(列名, 表达式)，工程文件里按这个顺序重算
    exprs: list[tuple[str, str]] = field(default_factory=list)
    processed: list[dict] = field(default_factory=list)
    streamed: bool = False      # 是否走了流式读取
    # 宽表载入时用户选中的列（None = 全列）。随工程保存，重新载入时免弹框、
    # 且列选择不丢（优化项 M2）。保存时可据此判断该组是否曾做过列裁剪。
    kept_columns: list[str] | None = None
    # 自动配色记账（按组独立）：本组从调色板第几位开始 + 组内"列名小写 → 颜色"。
    # 多个同结构文件导入时每组从不同色位起排，同名列不再跨组被迫同色；
    # 用户改过的颜色 / 工程还原的颜色也记在这里，后续刷新不会把它们冲掉。
    color_offset: int = 0
    color_of: dict[str, str] = field(default_factory=dict, repr=False)
    _xcache: dict = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        # 原列名只记一次：任何构造路径（文本/流式/xlsx/自定义列组）都给得上，
        # 省得每个 new Group(...) 各写一遍还容易漏。
        if not self.orig_header and self.header:
            self.orig_header = list(self.header)

    def orig_of(self, col: str) -> str:
        """当前显示名 → 文件里的原列名（没改过名的原样返回）。

        写工程、重载文件都要用原名对齐，改过名的列在这里换回去。
        """
        for old, new in self.renames.items():
            if new == col:
                return old
        return col

    def _valid_mask(self, col: int, x: np.ndarray, kind: str,
                    mask: np.ndarray | None) -> np.ndarray:
        """xy()/gap_positions() 共用的有效行掩码（优化项 #20）。"""
        a = self.num[col]
        m = np.isfinite(a)
        if kind != "index":
            m &= np.isfinite(x)
        if mask is not None and mask.size == a.size:
            m &= mask
        return m

    # -- 横轴 ----------------------------------------------------------
    def x_arr(self, x_idx: int | None) -> tuple[np.ndarray, str, str]:
        """取横轴数组，按列缓存（换轴频繁，避免每次重新解析日期列）。"""
        got = self._xcache.get(x_idx)
        if got is None:
            got = x_values(self, x_idx)
            self._xcache[x_idx] = got
        return got

    def xy(self, col: int, x_idx: int | None,
           mask: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """取第 col 列在当前横轴下的 (x, y)，两侧非有限值的行一起剔除。"""
        x, kind, _ = self.x_arr(x_idx)
        a = self.num[col]
        if a is None:
            return np.empty(0), np.empty(0)
        m = self._valid_mask(col, x, kind, mask)
        return x[m], a[m]

    def gap_positions(self, col: int, x_idx: int | None,
                      mask: np.ndarray | None = None) -> np.ndarray | None:
        """筛选在数据里"挖掉"的区段，相对于 xy() 返回数组的断点下标。"""
        if mask is None or mask.all():
            return None
        x, kind, _ = self.x_arr(x_idx)
        a = self.num[col]
        if a is None:
            return None
        m = self._valid_mask(col, x, kind, mask)
        idx = np.flatnonzero(m)
        if idx.size < 2:
            return None
        gaps = np.flatnonzero(np.diff(idx) > 1) + 1
        return gaps if gaps.size else None


@dataclass
class Curve3DRow:
    """3D 页的一行：一个数据组 + 组内三列 = 一条三维折线。

    group 存文件路径而不是 uid：工程重新载入会重建 Group，只有路径是跨会话
    稳定的引用（和工程里其它曲线引用同一套）。legend / color 留空表示"用默认"：
    图例默认组名、颜色默认按组分；用户改过的行写死具体值，不再跟着默认变。
    """

    group: str = ""
    x: str = ""
    y: str = ""
    z: str = ""
    show: bool = True
    legend: str = ""
    color: str = ""
    # 三维折线上的标记形状：空 = 不画点（只画线），其余与 2D 的 mark 同一套键
    mark: str = ""
    # 三维折线线型：与 2D 的 Series.lstyle 同一套键，空按实线
    lstyle: str = ""


def assign_3d_colors(rows: list[Curve3DRow]) -> dict[str, str]:
    """3D 默认配色：同一组一个色、不同组不同色，避开用户手改的颜色。

    返回 组路径 → 颜色。不能用 _color_for(组名) 的 crc32 取色：两个组名
    很容易落到调色板里相邻的两个灰上，画出来像同一条线。两条路径单算
    一遍（对话框色块和 3D 页实际曲线）也必须得到同一份结果。
    """
    pal = cvtheme.current_palette()
    taken = {r.color for r in rows if r.color}
    out: dict[str, str] = {}
    for r in rows:
        key = os.path.abspath(r.group) if r.group else ""
        if not key or key in out:
            continue
        color = next((c for c in pal if c not in taken),
                     pal[len(out) % len(pal)])
        out[key] = color
        taken.add(color)
    return out


def _color_for(name: str) -> str:
    """按列名算一个初始占位色（不会是最终配色）。

    真正上屏前 `TreeControllerMixin._assign_colors` 会按数据组轮转重排，
    同名列在不同文件里不再强行同色。这里只给尚未走到窗口层的临时
    Series / 3D 兜底色用；调色板取"当前主题"的（cvtheme.current_palette()），
    不能用 import 时的快照——否则切主题后新载入的曲线还会用上一套颜色。
    """
    pal = cvtheme.current_palette()
    return pal[zlib.crc32(name.lower().encode("utf-8")) % len(pal)]


def _pick_default_x(cands: list[tuple[int, str]], header: list[str]) -> int | None:
    """默认 X 轴：优先时间味儿的列名，其次第一个候选。"""
    if not cands:
        return None
    for kw in ("systime", "gpstime", "timestamp", "utctime", "time", "utc"):
        for i, _ in cands:
            if kw in header[i].lower():
                return i
    return cands[0][0]


def x_date_only(g: Group, idx: int | None) -> bool:
    """该横轴列是不是纯日期（解析出来全落在 UTC 零点）。

    结果按列缓存在组上（_xcache 跟着列/数据变化统一清空）：每次刷新都对
    几十万行做 isfinite + 取模，光这一项就让空刷新白扫十几毫秒。
    """
    if idx is None or idx not in g.times:
        return False
    key = ("xdo", idx)
    got = g._xcache.get(key)
    if got is not None:
        return got
    t = g.times[idx]
    fin = t[np.isfinite(t)]
    res = bool(fin.size >= 2 and np.all(np.mod(fin, 86400.0) == 0.0))
    g._xcache[key] = res
    return res


def x_values(g: Group, idx: int | None) -> tuple[np.ndarray, str, str]:
    """取某一列的 X 值，返回 (数组, kind, 轴标签)。"""
    if idx is None:
        return (np.arange(g.rows, dtype=np.float64), "index",
                i18n.tr("x.index_label"))
    if idx in g.times:
        return g.times[idx], "time", g.header[idx]
    a = g.num[idx]
    if a is None:
        return (np.arange(g.rows, dtype=np.float64), "index",
                i18n.tr("x.index_label"))
    name = g.header[idx] if idx < len(g.header) else ""
    if _is_bj_time_col(name):
        # 北京时间列不要求单调：打包时刻跨零点会从 235959 跳回 000001，
        # 单调性判断会把它当成"不能当时轴"；_tod_to_epoch 自己会补一天。
        t = _bj_time_array(a)
        if np.isfinite(t).any():
            return t, "time", name
    return a, "value", name


def resolve_x(g: Group, sel: str) -> int | None:
    """把子图的横轴选择解析成该文件的列下标。找不到就退回文件默认横轴。"""
    if sel == X_INDEX:
        return None
    if not sel:
        sel = getattr(g, "x_col", X_AUTO)
    if not sel:
        return g.x_idx
    for i, n in g.x_any:
        if n == sel:
            return i
    return g.x_idx


def set_group_x(g: Group, sel: str) -> bool:
    """设置该组数据的统一横轴（列名；"" 退回自动时间列）。返回是否真的变了。"""
    sel = sel or X_AUTO
    if sel and sel != X_INDEX and not any(n == sel for _i, n in g.x_any):
        return False
    if sel == g.x_col:
        return False
    g.x_col = sel
    return True


def group_x_choices(g: Group) -> list[tuple[str, str]]:
    """工作区里"统一横轴"可选的值：(显示名, 选择值)。"""
    # 叫"该文件默认横轴"而不是"时间列"：文件若指定过统一横轴，"" 解析出来
    # 就是那一列，不一定是时间列。
    # 这个函数产出的是"给人看的选项"，所以这里直接把 key 翻成文本；
    # 需要随语言实时刷新的调用方（更改曲线窗的横轴下拉）另行按 key 绑定。
    out: list[tuple[str, str]] = [(i18n.tr("x.auto"), X_AUTO),
                                  (i18n.tr("x.index"), X_INDEX)]
    out.extend((n, n) for _i, n in g.x_any)
    return out


def group_x_label(g: Group) -> str:
    """该组当前统一横轴的人类可读名字（树里作 tooltip）。"""
    sel = getattr(g, "x_col", X_AUTO)
    if not sel:
        _, kind, label = x_values(g, g.x_idx)
        text = i18n.tr("x.auto_prefix", label=label)
        if kind == "time" and _is_bj_time_col(label):
            text += i18n.tr("x.bj_suffix")
        return text
    if sel == X_INDEX:
        return i18n.tr("x.index_label")
    return sel


def build_series(g: Group) -> None:
    """重建该组的曲线列表（只挑可用列，不涉及横轴）。"""
    g.skipped = 0
    g.series = []
    for i, a in enumerate(g.num):
        if a is None:
            continue
        fin = np.isfinite(a)
        if not fin.any():
            continue
        vals = a[fin]
        # 常量列判断（CONST_UNIQUE_MAX=1）：所有值相等即跳过。
        # 用 min/max 等价替代 np.unique 的全排序，大文件每列省一次 O(n log n)。
        if vals.min() == vals.max():
            g.skipped += 1
            continue
        g.series.append(
            Series(
                key=f"{g.uid}/{i}", uid=g.uid, idx=i,
                name=g.header[i], y=a, color=_color_for(g.header[i]),
                lo=float(vals.min()), hi=float(vals.max()),
            )
        )


def _assemble_group(uid: str, path: str, short: str, header: list[str],
                    num_flags: list[bool], time_flags: list[bool],
                    buckets: list[list[float]], nrows: int) -> Group | None:
    """把逐列解析结果组装成 Group，并选默认 X。流式/文本/xlsx 共用。"""
    ncol = len(header)
    num: list[np.ndarray | None] = [None] * ncol
    times: dict[int, np.ndarray] = {}
    for i in range(ncol):
        if num_flags[i]:
            arr = np.asarray(buckets[i], dtype=float)
            if arr.size == nrows:
                num[i] = arr
        elif time_flags[i]:
            arr = np.asarray(buckets[i], dtype=float)
            if arr.size == nrows:
                times[i] = arr
    if not any(a is not None for a in num):
        return None
    g = Group(uid=uid, path=path, short=short, rows=nrows,
              header=header, num=num, times=times, streamed=True)
    for i in range(ncol):
        if num[i] is not None:
            if _looks_monotonic(num[i]):
                g.candidates.append((i, header[i]))
        elif i in times:
            g.candidates.append((i, header[i] + i18n.tr("lbl.date_suffix")))
    g.x_idx = _pick_default_x(g.candidates, header)
    date_label = {i: n for i, n in g.candidates if i in g.times}
    for i in range(ncol):
        if i in g.times:
            g.x_any.append((i, date_label.get(i, header[i] + i18n.tr("lbl.date_suffix"))))
        elif num[i] is not None:
            g.x_any.append((i, header[i]))
    build_series(g)
    if not g.series:
        return None
    g._xcache[g.x_idx] = x_values(g, g.x_idx)
    g.x_kind, g.x_label = g._xcache[g.x_idx][1], g._xcache[g.x_idx][2]
    g.x_col = X_AUTO
    return g

def column_flags(body: list, keep_idx: list[int]) -> tuple[list[bool], list[bool]]:
    """判定每列是数值列还是时间列：只看前 200 行，数值列优先。

    返回 (num_flags, time_flags)，长度都等于 keep_idx。整表读取和流式读取
    原来各写了一遍（连同样的 200 行采样都在两处重复），现在共用这一份。
    """
    cols = [[(r[i] if i < len(r) else "") for r in body[:200]] for i in keep_idx]
    num = [_numeric_column(c) is not None for c in cols]
    time = [False if num[i] else (_time_column(cols[i]) is not None)
            for i in range(len(keep_idx))]
    return num, time


def fill_buckets(rows, keep_idx: list[int], num_flags: list[bool],
                 time_flags: list[bool], width: int) -> tuple[list[list[float]], int]:
    """把逐行单元格按 keep_idx 抽进各列的桶，返回 (buckets, 行数)。

    width 是该行"应有的列数"（表头宽度）：行短的补空串，避免索引越界。
    """
    buckets: list[list[float]] = [[] for _ in keep_idx]
    nrows = 0
    for row in rows:
        cells = list(row)
        if len(cells) < width:
            cells += [""] * (width - len(cells))
        for j, i in enumerate(keep_idx):
            cell = cells[i] if i < len(cells) else ""
            if num_flags[j]:
                v = _as_float(cell)
                buckets[j].append(np.nan if v is None else float(v))
            elif time_flags[j]:
                v = _parse_time(cell)
                buckets[j].append(np.nan if v is None else float(v))
        nrows += 1
    return buckets, nrows


# ---------------------------------------------------------------- 建组与流式读取
def _load_group_stream(path: str, uid: str, keep: set[str] | None = None,
                       progress=None) -> Group | None:
    """大文本文件的流式读取：样本判表头/分隔符，逐块按列批量解析。

    数值列/时间列不再逐格调 Python 解析函数：一个块攒够行数后按列取出，
    数值列整列交给 numpy 的 C 解析（带坏值自动回退逐格 _as_float），时间列
    走 _parse_time 的 fromisoformat 快路径；整表读取仍保留给小于阈值/解析
    失败（脏表头/多行引号等）的文件。

    progress: 可选回调 progress(0.0~1.0)，每解析完一块报一次已读字节占比；
    回调抛异常（如取消）会原样向上传播，不会被下面的解析失败兜底吞掉。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm", ".xls", ".mat"):
        return None
    try:
        total_bytes = max(1, os.path.getsize(path))
        if os.path.getsize(path) < STREAM_MIN_BYTES:
            return None
        with open(path, "rb") as fh:
            raw = fh.read(131072)
    except OSError:
        return None
    if not raw:
        return None
    sample_text, enc = _guess_encoding(raw)
    rows, delim = _split_text_rows_ex(sample_text)
    if not rows:
        return None
    try:
        header, body = _finalize_table(rows)
    except ValueError:
        return None
    all_header = list(header)
    keep_idx = [i for i, n in enumerate(all_header)
                if keep is None or n in keep]
    if not keep_idx:
        return None
    header = [all_header[i] for i in keep_idx]
    ncol = len(header)
    if ncol < 1:
        return None
    skip = len(rows) - len(body)
    if skip < 0:
        return None
    num_flags, time_flags = column_flags(body, keep_idx)
    if not any(num_flags):
        return None
    width = len(all_header)
    seen = 0
    bytes_seen = [0]

    def _line_nbytes(line: str) -> int:
        """该行在原文件里约占多少字节：用于进度，不追求精确到 BOM。"""
        if enc == "utf-16":
            return 2 * len(line)
        if line.isascii() or enc in ("latin-1", "ascii"):
            return len(line)
        if enc == "utf-8-sig":
            return len(line.encode("utf-8", "replace"))
        return len(line.encode(enc, "replace"))

    def _lines():
        """逐行产出（跳空行/注释行与前 skip 行），保留行尾换行给 csv.reader。"""
        nonlocal seen
        with open(path, encoding=enc, errors="replace", newline="") as fh:
            for line in fh:
                if progress is not None:
                    bytes_seen[0] += _line_nbytes(line)
                if not line.strip() or line.lstrip().startswith(("#", "//")):
                    continue
                if seen < skip:
                    seen += 1
                    continue
                yield line

    def _iter_cells():
        if delim is None:
            for line in _lines():
                cells = _split_line(line.rstrip("\r\n"), None)
                if cells and any(cells):
                    yield cells
        else:
            # 整个文件喂给一个 csv.reader：比每行新建 reader 快一倍多，
            # 引号内的换行也能正确粘回同一行（原逐行调用会拆散）。
            for cells in csvmod.reader(_lines(), delimiter=delim,
                                       quotechar='"', skipinitialspace=True):
                if cells and any(cells):
                    yield cells

    CHUNK = 65536
    buckets: list[list[np.ndarray]] = [[] for _ in range(ncol)]
    nrows = 0

    def _flush(buf: list) -> None:
        nonlocal nrows
        for j, i in enumerate(keep_idx):
            col = list(map(itemgetter(i), buf))
            if num_flags[j]:
                buckets[j].append(_num_col_chunk(col))
            elif time_flags[j]:
                buckets[j].append(_time_col_chunk(col))
        nrows += len(buf)
        if progress is not None:
            progress(max(0.0, min(1.0, bytes_seen[0] / total_bytes)))

    buf: list = []
    try:
        for cells in _iter_cells():
            if len(cells) < width:
                cells = list(cells) + [""] * (width - len(cells))
            buf.append(cells)
            if len(buf) >= CHUNK:
                _flush(buf)
                buf.clear()
        if buf:
            _flush(buf)
    except (OSError, UnicodeError, ValueError, csvmod.Error):
        return None
    if nrows < 2:
        return None
    if progress is not None:
        progress(1.0)
    out_buckets: list = [np.concatenate(b) if b else np.empty(0, dtype=np.float64)
                         for b in buckets]
    base = os.path.basename(path)
    short = os.path.splitext(base)[0]
    return _assemble_group(uid, path, short, header, num_flags,
                           time_flags, out_buckets, nrows)
