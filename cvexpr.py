# -*- coding: utf-8 -*-
"""PingPlot 自定义表达式求值（无 Qt 依赖）。

从 curveview.py 拆出的第三批（优化项 #14）：受限 AST 的用户表达式求值，
不执行任意代码。只依赖 numpy / ast / keyword；对 Group 只用鸭子类型属性
（header/num/rows），不 import Group 类，避免循环依赖。

版本 1.2.17（阶段 D / curveview 拆分第三刀）。
"""
from __future__ import annotations

import ast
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
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in funcs:
                raise ValueError(i18n.tr("expr.only_builtins"))
    try:
        val = eval(compile(tree, "<expression>", "eval"),
                   {"__builtins__": {}}, {**ns, **funcs})
    except ValueError:
        raise
    except Exception as exc:            # noqa: BLE001
        raise ValueError(i18n.tr("expr.eval_failed", exc=exc)) from exc
    arr = np.asarray(val, dtype=float)
    if arr.ndim == 0:
        arr = np.full(g.rows, float(arr))
    if arr.shape != (g.rows,):
        raise ValueError(i18n.tr("expr.length_mismatch", shape=arr.shape, rows=g.rows))
    return arr


