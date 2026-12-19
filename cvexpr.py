# -*- coding: utf-8 -*-
"""PingPlot 自定义表达式求值（无 Qt 依赖）。

从 curveview.py 拆出的第三批（优化项 #14）：受限 AST 的用户表达式求值，
不执行任意代码。只依赖 numpy / ast / keyword；对 Group 只用鸭子类型属性
（header/num/rows），不 import Group 类，避免循环依赖。

版本 1.2.17（阶段 D / curveview 拆分第三刀）。
"""
from __future__ import annotations

import ast
import json
import cvi18n as i18n
import cvlog
import keyword
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from curveview import Group

_EXPR_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant,
    ast.Compare, ast.BoolOp, ast.IfExp, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod,
    ast.USub, ast.UAdd, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.And, ast.Or, ast.Not,
)
_MAX_POW_EXP = 10000

# WGS84 椭球参数（长半轴 m、扁率、第一偏心率平方）。经纬度按度输入，高度 m。
_WGS84_A = 6378137.0
_WGS84_F = 1.0 / 298.257223563
_WGS84_E2 = _WGS84_F * (2.0 - _WGS84_F)


def _geodetic_to_ecef(lon_deg, lat_deg, h):
    """WGS84 大地坐标（经度/纬度 °，高度 m）→ ECEF 直角坐标（m）。"""
    lon = np.deg2rad(np.asarray(lon_deg, dtype=float))
    lat = np.deg2rad(np.asarray(lat_deg, dtype=float))
    h = np.asarray(h, dtype=float)
    sin_lat, cos_lat = np.sin(lat), np.cos(lat)
    n = _WGS84_A / np.sqrt(1.0 - _WGS84_E2 * sin_lat * sin_lat)
    x = (n + h) * cos_lat * np.cos(lon)
    y = (n + h) * cos_lat * np.sin(lon)
    z = (n * (1.0 - _WGS84_E2) + h) * sin_lat
    return x, y, z


def _enu_offsets(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """经纬高 → 相对参考点的北/东/天偏移（m），返回 (north, east, up)。

    参考点（ lon0/lat0/alt0 ）省略时取三列的第一个点。先把两端都转到 ECEF，
    再用参考点处的本地 ENU 旋转矩阵把 ECEF 差值转到北/东/天——WGS84 椭球上
    精确转换，小范围近似也能用，但大范围/高纬度不会像切平面那样失真。
    """
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    alt = np.asarray(alt, dtype=float)
    if not (lon.shape == lat.shape == alt.shape):
        raise ValueError(i18n.tr("expr.enu_shape"))
    if lon.size == 0:
        empty = np.zeros(0, dtype=float)
        return empty.copy(), empty.copy(), empty.copy()
    lo0 = float(lon.flat[0]) if lon0 is None else float(lon0)
    la0 = float(lat.flat[0]) if lat0 is None else float(lat0)
    h0 = float(alt.flat[0]) if alt0 is None else float(alt0)
    x, y, z = _geodetic_to_ecef(lon, lat, alt)
    x0, y0, z0 = _geodetic_to_ecef(lo0, la0, h0)
    dx, dy, dz = x - x0, y - y0, z - z0
    lo, la = np.deg2rad(lo0), np.deg2rad(la0)
    slo, clo = np.sin(lo), np.cos(lo)
    sla, cla = np.sin(la), np.cos(la)
    east = -slo * dx + clo * dy
    north = -sla * clo * dx - sla * slo * dy + cla * dz
    up = cla * clo * dx + cla * slo * dy + sla * dz
    return north, east, up


def enu_n(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """北向偏移（m）：enu_n(经度, 纬度, 高度[, 参考经度, 参考纬度, 参考高度])。"""
    return _enu_offsets(lon, lat, alt, lon0, lat0, alt0)[0]


def enu_e(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """东向偏移（m），参数同 enu_n。"""
    return _enu_offsets(lon, lat, alt, lon0, lat0, alt0)[1]


def enu_u(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """天向偏移（m，即高度差），参数同 enu_n。"""
    return _enu_offsets(lon, lat, alt, lon0, lat0, alt0)[2]


def enu_range(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """斜距（m）：参考点到每行目标的直线距离 sqrt(N²+E²+U²)。"""
    n, e, u = _enu_offsets(lon, lat, alt, lon0, lat0, alt0)
    return np.sqrt(n * n + e * e + u * u)


def enu_ground(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """地距（m）：北东平面水平距离 sqrt(N²+E²)，不含高度。"""
    n, e, _u = _enu_offsets(lon, lat, alt, lon0, lat0, alt0)
    return np.sqrt(n * n + e * e)


def enu_azimuth(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """方位角（°）：正北为 0、顺时针为正，范围 [0, 360)。"""
    n, e, _u = _enu_offsets(lon, lat, alt, lon0, lat0, alt0)
    # 正北方向的 E 分量是浮点 -0，atan2 给出 -1e-14 → mod 360 会变 360°；
    # 先舍入到 9 位消掉这个边缘，再归一化到 [0, 360)。
    az = np.round(np.degrees(np.arctan2(e, n)), 9)
    return np.mod(az, 360.0)


def enu_elevation(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """俯仰角（°）：水平为 0、向上为正，范围 [-90, 90]。"""
    n, e, u = _enu_offsets(lon, lat, alt, lon0, lat0, alt0)
    return np.degrees(np.arctan2(u, np.sqrt(n * n + e * e)))


# 等效地球半径：标准大气折射取 4/3 地球半径（无线电/测控常用）；用于视线
# 是否被地球曲率遮挡的通视判据。光学视角可用 1.0，这里按测控场景取 4/3。
_WGS84_REFRACT_K = 4.0 / 3.0
_WGS84_R_EQ = _WGS84_A * _WGS84_REFRACT_K


def enu_los(lon, lat, alt, lon0=None, lat0=None, alt0=None):
    """通视判据：1=参考点与目标间视线不被地球曲率遮挡，0=遮挡。

    只判地球曲率 + 标准大气折射（等效半径 4/3 R），不含地形/建筑遮挡——
    本工具没有 DEM 数据。视线间隙沿路径是开口向上的二次函数，最小值在
    中点，故只需判中点：h1/h2 是两端绝对海拔，d 是水平地距。
    """
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    alt = np.asarray(alt, dtype=float)
    h0 = float(alt.flat[0]) if alt0 is None else float(alt0)
    d = enu_ground(lon, lat, alt, lon0, lat0, alt0)
    # 中点视线净空 = 两端海拔均值 - d²/(8R')；>=0 通视（视线刚好贴地也算
    # 通视）。用 >= 还保证参考点自身（d=0、净空=0）恒为 1，不出现零距离
    # 反而遮挡的荒谬结果。
    mid_clearance = (h0 + alt) / 2.0 - (d * d) / (8.0 * _WGS84_R_EQ)
    return (mid_clearance >= 0.0).astype(float)


# 距离量的输出单位：北/东/地距/斜距用 km（数值大，读着直观），天向高度差
# 仍用 m（高度惯例）。缩放放在表达式层（/1000），不改底层函数返回值——这样
# 旧工程里存的 enu_n(...) 表达式回放仍是 m、不受影响，只有新生成的列带缩放。
_DIST_KM_SCALE = "/1000.0"


def enu_exprs(lon_token: str, lat_token: str, alt_token: str,
              ref: tuple[float, float, float] | None = None) -> list[tuple[str, str]]:
    """拼出北/东/天三条表达式（列名 token 由 col_token 生成）。

    ref 为 None 时用首点作参考（表达式不传后三个参数）；给了参考点就把三个
    数作为字面量追加。返回值是 [(列名后缀, 表达式), ...]，列名后缀由调用方
    加前缀后写进工程——固定中文、随语言不变。北/东输出 km，天向输出 m。
    """
    tail = "" if ref is None else "," + ",".join(repr(float(v)) for v in ref)
    call = f"({lon_token},{lat_token},{alt_token}{tail})"
    return [("n", f"enu_n{call}{_DIST_KM_SCALE}"),
            ("e", f"enu_e{call}{_DIST_KM_SCALE}"),
            ("u", f"enu_u{call}")]


# 坐标转换页的方法表：方法 key → (调用的函数名, 列名后缀 key, 距离量用 km)。
# 北东天一次出三列，其余各出一列。列名后缀 key 由 cvdialogs 经词表取中文。
# km=True 的方法在表达式层除 1000（底层函数仍返回 m，旧工程回放不变）。
CONVERSIONS: dict[str, tuple[str, str, bool]] = {
    "enu": ("enu", "n/e/u", True),     # 特殊：走 enu_exprs（北/东 km、天 m）
    "range": ("enu_range", "range", True),
    "azimuth": ("enu_azimuth", "azimuth", False),
    "elevation": ("enu_elevation", "elevation", False),
    "ground": ("enu_ground", "ground", True),
    "los": ("enu_los", "los", False),
}
CONVERSION_KEYS = tuple(CONVERSIONS)


def conversion_exprs(method: str, lon_token: str, lat_token: str,
                     alt_token: str,
                     ref: tuple[float, float, float] | None = None
                     ) -> list[tuple[str, str]]:
    """按方法产出 [(列名后缀 key, 表达式), ...]。

    "enu" 复用 enu_exprs 出 n/e/u 三列；其余方法各出一列，后缀 key 与
    CONVERSIONS 里登记的一致（cvdialogs 用同名 key 从词表取中文后缀）。
    距离量（斜距/地距）在表达式层除 1000 输出 km。
    """
    if method == "enu":
        return enu_exprs(lon_token, lat_token, alt_token, ref)
    fn = CONVERSIONS.get(method)
    if fn is None:
        raise ValueError(f"unknown conversion method: {method}")
    tail = "" if ref is None else "," + ",".join(repr(float(v)) for v in ref)
    call = f"({lon_token},{lat_token},{alt_token}{tail})"
    scale = _DIST_KM_SCALE if fn[2] else ""
    return [(fn[1], f"{fn[0]}{call}{scale}")]


def _eval_derived(g: Group, expr: str) -> np.ndarray:
    """把用户表达式算成与 g.rows 等长的数组（受限 AST，不执行任意代码）。"""
    expr = (expr or "").strip()
    if not expr:
        raise ValueError(i18n.tr("expr.empty"))
    ns: dict[str, object] = {}
    for i, name in enumerate(g.header):
        arr = g.num[i] if i < len(g.num) else None
        if arr is not None and name.isidentifier() and not keyword.iskeyword(name):
            ns[name] = arr

    def col(name: str):
        i = next((i for i, h in enumerate(g.header) if h == name), None)
        if i is None or g.num[i] is None:
            raise ValueError(i18n.tr("expr.no_column", name=name))
        return g.num[i]

    def xbase() -> np.ndarray:
        try:
            arr = np.asarray(g.x_arr(g.x_idx)[0], dtype=float)
            if arr.size == g.rows:
                return arr
        except Exception as exc:            # noqa: BLE001
            # 横轴取不出来就退回"行号当 x"：这是设计好的兜底（deriv/integ 仍能用），
            # 所以只记 DEBUG——排查"积分结果不对"时能看到它真的退化了。
            cvlog.debug_failed("expression x base", exc)
        return np.arange(g.rows, dtype=float)

    def deriv(v, x=None):
        y = np.asarray(v, dtype=float)
        xx = np.asarray(x if x is not None else xbase(), dtype=float)
        if y.size < 2 or xx.size != y.size:
            return np.full(g.rows, np.nan)
        try:
            return np.gradient(y, xx, edge_order=1)
        except (TypeError, ValueError):
            return np.full(g.rows, np.nan)

    def integ(v, x=None):
        y = np.asarray(v, dtype=float)
        xx = np.asarray(x if x is not None else xbase(), dtype=float)
        if y.size < 2 or xx.size != y.size:
            return np.full(g.rows, np.nan)
        dx = np.diff(xx)
        return np.concatenate(([0.0], np.cumsum(dx * (y[1:] + y[:-1]) / 2.0)))

    def smooth(v, n=5):
        y = np.asarray(v, dtype=float)
        k = int(n)
        if k < 3:
            return y.copy()
        k = min(k, 101)
        k += 1 if k % 2 == 0 else 0
        pad = k // 2
        if y.size < 2:
            return y.copy()
        padded = np.pad(y, pad, mode="edge")
        return np.convolve(padded, np.ones(k) / k, mode="valid")

    funcs = {
        "col": col, "deriv": deriv, "integ": integ, "smooth": smooth,
        "enu_n": enu_n, "enu_e": enu_e, "enu_u": enu_u,
        "enu_range": enu_range, "enu_ground": enu_ground,
        "enu_azimuth": enu_azimuth, "enu_elevation": enu_elevation,
        "enu_los": enu_los,
        "sin": np.sin, "cos": np.cos, "tan": np.tan,
        "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan,
        "sqrt": np.sqrt, "abs": np.abs, "exp": np.exp,
        "log": np.log, "log10": np.log10, "where": np.where,
        "clip": np.clip, "minimum": np.minimum, "maximum": np.maximum,
        "pi": np.pi, "e": np.e,
    }
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _EXPR_NODES):
            raise ValueError(i18n.tr("expr.not_allowed", node=type(node).__name__))
        if isinstance(node, ast.Constant) and isinstance(node.value, complex):
            raise ValueError(i18n.tr("expr.complex"))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in funcs:
                raise ValueError(i18n.tr("expr.only_builtins"))
        if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow)
                and isinstance(node.right, ast.Constant)
                and isinstance(node.right.value, (int, float))
                and not isinstance(node.right.value, bool)
                and abs(node.right.value) > _MAX_POW_EXP):
            raise ValueError(i18n.tr("expr.pow_too_large", limit=_MAX_POW_EXP))
    try:
        val = eval(compile(tree, "<expression>", "eval"),
                   {"__builtins__": {}}, {**ns, **funcs})
    except ValueError:
        raise
    except Exception as exc:            # noqa: BLE001
        raise ValueError(i18n.tr("expr.eval_failed", exc=exc)) from exc
    try:
        arr = np.asarray(val, dtype=float)
    except (TypeError, OverflowError, ValueError) as exc:
        raise ValueError(i18n.tr("expr.eval_failed", exc=exc)) from exc
    if arr.ndim == 0:
        arr = np.full(g.rows, float(arr))
    if arr.shape != (g.rows,):
        raise ValueError(i18n.tr("expr.length_mismatch", shape=arr.shape, rows=g.rows))
    return arr


# 求值命名空间里由 funcs 提供的名字。列名与它们重名时，裸写会被函数盖掉
# （``{**ns, **funcs}`` 里 funcs 在后），只能写成 col("…")。
RESERVED_FNS = frozenset({
    "col", "deriv", "integ", "smooth", "enu_n", "enu_e", "enu_u",
    "enu_range", "enu_ground", "enu_azimuth", "enu_elevation", "enu_los",
    "sin", "cos", "tan", "asin", "acos",
    "atan", "sqrt", "abs", "exp", "log", "log10", "where", "clip",
    "minimum", "maximum", "pi", "e",
})


def col_token(name: str) -> str:
    """列名写进表达式：能当标识符就直接写，否则走 col("…")。

    中文是合法标识符（``"高度".isidentifier()`` 为真），不必包 col()；
    需要包的是带空格/括号/单位的（``ax(m/s²)``）、数字开头的，以及与内置
    函数重名的。
    """
    if (name.isidentifier() and not keyword.iskeyword(name)
            and name not in RESERVED_FNS):
        return name
    return f"col({json.dumps(str(name), ensure_ascii=False)})"


def expr_refs(expr: str) -> set[str]:
    """表达式里引用到的列名（Name 节点 + col("…") 的字面参数）。

    只用来做"修改派生列时不许引用自己"这类检查，不参与求值——语法错就
    返回空集，交给 ``_eval_derived`` 去报真正的错，别在这里抢先报一句
    含糊的"表达式有误"。

    注意列名可能不是合法标识符（带空格/单位），那种列在表达式里只能写成
    ``col("ax(m/s²)")``，所以两种形态都要认。
    """
    try:
        tree = ast.parse(expr or "", mode="eval")
    except SyntaxError:
        return set()
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == "col" and node.args
              and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str)):
            out.add(node.args[0].value)
    return out


