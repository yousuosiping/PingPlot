# -*- coding: utf-8 -*-
"""PingPlot 数据解析与列裁剪（无 Qt 依赖）。

从 curveview.py 拆出的第二批（优化项 #14）：CSV/文本/Excel 文件的表头探测、
数值/日期解析、列裁剪与 Group 组装的底层工具。只依赖 numpy / 标准库。
curveview.py 以原名 import 回来，cv._parse_time / cv.peek_columns 等引用保持有效。

版本 1.2.17（阶段 D / curveview 拆分第二刀）。
"""
from __future__ import annotations

import math
import os
import cvi18n as i18n
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import numpy as np

from cvstream import (decode_bytes as _decode_bytes,
                      split_text_rows as _split_text_rows,
                      split_text_rows_ex as _split_text_rows_ex,
                      guess_encoding as _guess_encoding)

# 日期格式（原 curveview.DATE_FORMATS，仅 _parse_time 使用）

DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d",
    "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S.%f", "%Y/%m/%d %H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f",
)


def _parse_time(text: str) -> float | None:
    """解析一条日期时间文本为 epoch 秒（无时区按 UTC）。

    快路径直接走 fromisoformat（C 实现）：它一次就覆盖 DATE_FORMATS 里的
    "-" 分隔格式（日期、日期+时间、T 分隔、1~6 位小数秒、带时区）。旧实现
    对每格依次试 8 个 strptime 模板，40 万行时间列要跑 30 秒；fromisoformat
    只要零点几秒。"/" 分隔先把斜杠换成横杠再试；非补零月份（2026-1-5）、
    双空格这类 fromisoformat 不认的写法再退到 strptime 模板。
    """
    text = text.strip()
    if not text:
        return None
    s = text.replace("/", "-") if "/" in text else text
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = None
    if dt is not None:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    if "  " in s:
        s = " ".join(s.split())
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            dt = None
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


_NULL_TOKENS = {
    "", "-", "--", "---", "na", "n/a", "#n/a", "nan", "null", "none", "nil",
    "...", "—", "－", "inf", "-inf", "∞",
}
# Excel 内置的日期/时间格式编号（14~22、27~36、45~47、50~58）
_DATE_FMT_IDS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 27, 28, 29, 30, 31, 32,
                 33, 34, 35, 36, 45, 46, 47, 50, 51, 52, 53, 54, 55, 56, 57, 58}


def _clean_cell(raw: object) -> str:
    """清一个单元格：去 BOM/零宽/引号，全角转半角，空白压成一个空格。"""
    if raw is None:
        return ""
    s = str(raw)
    if s.startswith("\ufeff"):
        s = s[1:]
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u200b", "").replace("\xa0", " ").replace("\u3000", " ")
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    return re.sub(r"\s+", " ", s)


def _as_float(text: object, comma_decimal: bool = False) -> float | None:
    """宽松转数字：千分位、全角数字、括号负数、百分号、多种空值标记。"""
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    if not comma_decimal:
        # 快路径：干净数字直接交给 float（几十万单元格时差一倍以上）
        try:
            v = float(raw)
            return v if math.isfinite(v) else None
        except ValueError:
            pass
    s = _clean_cell(raw)
    if not s or s.casefold() in _NULL_TOKENS:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    s = s.replace("_", "").replace(" ", "")
    if comma_decimal:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    if s.endswith("%"):
        s = s[:-1]
    try:
        v = float(s)
    except ValueError:
        return None
    if not math.isfinite(v):
        return None
    return -v if neg else v


def _numeric_column(cells: list[str]) -> np.ndarray | None:
    """整列转 float，坏值置 NaN；有效值太少返回 None。"""
    n = len(cells)
    if not n:
        return None
    out = np.empty(n, dtype=np.float64)
    ok = 0
    for i, c in enumerate(cells):
        v = _as_float(c)
        if v is None:
            out[i] = np.nan
        else:
            out[i] = v
            ok += 1
    if ok < max(1, int(n * 0.1)):
        # 欧洲式小数逗号（1.234,56）整列再试一遍
        alt = np.empty(n, dtype=np.float64)
        ok2 = 0
        for i, c in enumerate(cells):
            v = _as_float(c, comma_decimal=True)
            if v is None:
                alt[i] = np.nan
            else:
                alt[i] = v
                ok2 += 1
        if ok2 > ok:
            return alt if ok2 else None
    return out if ok else None


def _num_col_chunk(cells) -> np.ndarray:
    """一列字符串（一个数据块）→ float64 数组，空值/坏值 → NaN。

    快路径整块交给 numpy 的 C 解析（几十万格零点几秒，逐格 _as_float 要
    几秒）；只要块里有空串、"N/A"、千分位、括号负数这类写法就回退逐格
    _as_float，结果与逐格解析完全一致（含 inf 也按原语义变成 NaN）。
    """
    n = len(cells)
    if not n:
        return np.empty(0, dtype=np.float64)
    try:
        arr = np.array(cells, dtype=np.float64)
    except (TypeError, ValueError):
        arr = None
    if arr is not None and np.isfinite(arr).all():
        return arr
    out = np.empty(n, dtype=np.float64)
    for i, c in enumerate(cells):
        v = _as_float(c)
        out[i] = np.nan if v is None else v
    return out


def _time_col_chunk(cells) -> np.ndarray:
    """一列时间字符串（一个数据块）→ epoch 秒 float64，空值/坏值 → NaN。"""
    n = len(cells)
    if not n:
        return np.empty(0, dtype=np.float64)
    pt = _parse_time
    return np.fromiter((np.nan if (v := pt(c)) is None else v for c in cells),
                       dtype=np.float64, count=n)


def _row_is_data(row: list[str]) -> bool:
    """这一行像数据（过半能解析成数字/时间），而不是表头文字。"""
    cells = [c for c in row if c]
    if not cells:
        return False
    hit = sum(1 for c in cells
              if _as_float(c) is not None or _as_float(c, True) is not None
              or _parse_time(c) is not None)
    return hit / len(cells) >= 0.6


def _unique_header(names: list[str], width: int) -> list[str]:
    """表头清洗：去空、补列名、重名加 _2；顺便把多余的列补上名字。"""
    out: list[str] = []
    seen: dict[str, int] = {}
    for i in range(width):
        s = _clean_cell(names[i]) if i < len(names) else ""
        s = s.strip("\"'").strip()
        if not s or s.casefold() in _NULL_TOKENS:
            s = i18n.tr("hdr.column", n=i + 1)
        key = s.casefold()
        if key in seen:
            seen[key] += 1
            s = f"{s}_{seen[key]}"
        else:
            seen[key] = 1
        out.append(s)
    return out


def _finalize_table(rows: list[list[str]]) -> tuple[list[str], list[list[str]]]:
    """原始二维表 → (干净表头, 数据行)：跳前置杂行、判无表头、补列、裁空列。"""
    rows = [[(c or "").strip() for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    # 表头前常见的单格杂行（"sep=;"、"设备: XYZ"）：先削掉
    while len(rows) > 1 and sum(1 for c in rows[0] if c) <= 1:
        rows.pop(0)
    if not rows:
        raise ValueError(i18n.tr("err.data.no_table"))
    widths = [len(r) for r in rows]
    maxw = max(widths)
    # 表头前的"设备/导出时间"这类杂行通常只有一列：从第一行够宽的地方开始
    start = next((i for i, w in enumerate(widths) if w >= max(2, int(maxw * 0.6))), 0)
    rows = rows[start:]
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    # 末尾整列为空（多余的分隔符）就裁掉
    while width > 1 and all(not r[width - 1] for r in rows):
        width -= 1
        rows = [r[:width] for r in rows]

    if _row_is_data(rows[0]):
        header = [i18n.tr("hdr.column", n=i + 1) for i in range(width)]
        body = rows
    else:
        header = _unique_header(rows[0], width)
        body = rows[1:]
    if not body:
        raise ValueError(i18n.tr("err.data.header_only"))
    return header, body


def _excel_date_text(serial: str) -> str:
    """Excel 日期序列号 → 'YYYY-MM-DD HH:MM:SS'（纯时间则只留时分秒）。"""
    try:
        val = float(serial)
    except (TypeError, ValueError):
        return serial
    try:
        dt = datetime(1899, 12, 30) + timedelta(days=val)
    except (OverflowError, ValueError):
        return serial
    if 0 <= val < 1:
        return dt.strftime("%H:%M:%S")
    if dt.hour or dt.minute or dt.second:
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return dt.strftime("%Y-%m-%d")


def _is_date_code(code: str) -> bool:
    """numFmt 的格式串是不是日期/时间（排除把 y/m/d 当普通字符的写法）。"""
    code = re.sub(r'"[^"]*"', "", code)
    code = re.sub(r"\[[^\]]*\]", "", code)
    code = code.replace("\\", "")
    return bool(re.search(r"[yYmMdDhHsS]", code)) and "%" not in code


def _col_index(ref: str) -> int:
    """'AB12' → 27（0 基列号）；没有列字母时返回 -1。"""
    n = 0
    for ch in ref:
        if ch.isalpha():
            n = n * 26 + (ord(ch.upper()) - 64)
        elif n:
            break
    return n - 1


def _xlsx_row_cells(row, shared: list[str], date_styles: set[int]) -> list[str]:
    """一行 XML → 字符串列表（按列号补空）。"""
    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    cells: dict[int, str] = {}
    next_idx = 0
    for c in row:
        if local(c.tag) != "c":
            continue
        idx = _col_index(c.get("r", ""))
        if idx < 0:
            idx = next_idx
        next_idx = idx + 1
        typ = c.get("t", "n")
        text = ""
        if typ == "inlineStr":
            text = "".join(t.text or "" for t in c.iter() if local(t.tag) == "t")
        else:
            v = next((x for x in c if local(x.tag) == "v"), None)
            raw = (v.text if v is not None else "") or ""
            if typ == "s":
                try:
                    text = shared[int(raw)]
                except (ValueError, IndexError):
                    text = ""
            elif typ == "b":
                text = "1" if raw == "1" else "0"
            elif typ in ("str", "e"):
                text = raw
            else:
                text = raw
                try:
                    style = int(c.get("s", "0"))
                except ValueError:
                    style = 0
                if style in date_styles and raw:
                    text = _excel_date_text(raw)
        if text:
            cells[idx] = text
    if not cells:
        return []
    width = max(cells) + 1
    return [cells.get(i, "") for i in range(width)]


def _xlsx_meta(path: str):
    """读 workbook/rels/sharedStrings/styles；返回 (sheets, shared, date_styles)。"""
    import zipfile
    from xml.etree import ElementTree as ET

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError(i18n.tr("err.data.bad_xlsx", name=os.path.basename(path)))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels: dict[str, str] = {}
        rel_path = "xl/_rels/workbook.xml.rels"
        if rel_path in names:
            for r in ET.fromstring(z.read(rel_path)):
                rels[r.get("Id", "")] = r.get("Target", "")
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")):
                shared.append("".join(t.text or "" for t in si.iter()
                                      if local(t.tag) == "t"))
        date_styles: set[int] = set()
        if "xl/styles.xml" in names:
            st = ET.fromstring(z.read("xl/styles.xml"))
            custom = {nf.get("numFmtId", ""): nf.get("formatCode", "")
                      for nf in st.iter() if local(nf.tag) == "numFmt"}
            cellxfs = next((e for e in st.iter() if local(e.tag) == "cellXfs"), None)
            xfs = list(cellxfs) if cellxfs is not None else []
            for idx, xf in enumerate(xfs):
                fid = xf.get("numFmtId", "0")
                if fid in {str(i) for i in _DATE_FMT_IDS} or _is_date_code(custom.get(fid, "")):
                    date_styles.add(idx)
        sheets: list[tuple[str, str]] = []
        for sh in wb.iter():
            if local(sh.tag) != "sheet":
                continue
            rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", "")
            target = rels.get(rid, "").lstrip("/")
            if target and not target.startswith("xl/"):
                target = "xl/" + target
            if target in names:
                sheets.append((sh.get("name", ""), target))
        return sheets, shared, date_styles


def _iter_xlsx_rows(z, target: str, shared: list[str], date_styles: set[int]):
    """逐行迭代 worksheet XML，不建整表。"""
    from xml.etree import ElementTree as ET

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    with z.open(target) as fh:
        for _event, elem in ET.iterparse(fh, events=("end",)):
            if local(elem.tag) != "row":
                continue
            cells = _xlsx_row_cells(elem, shared, date_styles)
            elem.clear()
            if cells:
                yield cells


def _xlsx_sheet_headers(path: str) -> list[tuple[str, list[str]]]:
    """每张工作表读前 80 行取表头；返回 [(工作表名, 表头), ...]（跳过空表/坏表）。"""
    import zipfile

    sheets, shared, styles = _xlsx_meta(path)
    out: list[tuple[str, list[str]]] = []
    with zipfile.ZipFile(path) as z:
        for name, target in sheets:
            rows: list[list[str]] = []
            try:
                for row in _iter_xlsx_rows(z, target, shared, styles):
                    rows.append(row)
                    if len(rows) >= 80:
                        break
            except (KeyError, OSError, ValueError):
                continue
            if not rows:
                continue
            try:
                header, _body = _finalize_table(rows)
            except ValueError:
                continue
            out.append((name, header))
    return out


def _xlsx_all_columns(path: str) -> list[str]:
    """工作簿所有工作表的表头并集（按首次出现顺序去重）。"""
    cols: list[str] = []
    seen: set[str] = set()
    for _name, header in _xlsx_sheet_headers(path):
        for c in header:
            if c and c not in seen:
                seen.add(c)
                cols.append(c)
    return cols


def _xlsx_peek_header(path: str) -> tuple[list[str], str, int]:
    """只读各表前 80 行：返回第一张有效表的表头 / 表名 / 工作表总数。"""
    hdrs = _xlsx_sheet_headers(path)
    if not hdrs:
        raise ValueError(i18n.tr("err.data.workbook_empty", name=os.path.basename(path)))
    try:
        n_sheets = len(_xlsx_meta(path)[0])
    except (OSError, ValueError):
        n_sheets = len(hdrs)
    name, header = hdrs[0]
    return header, name, n_sheets


def _time_column(cells: list[str]) -> np.ndarray | None:
    """整列按日期解析；成功比例够高才认，否则 None。"""
    probe = [c for c in cells[:60] if c.strip()]
    if not probe:
        return None
    parsed = [_parse_time(c) for c in probe]
    hit = sum(p is not None for p in parsed)
    if hit < max(1, int(len(parsed) * 0.9)):
        return None
    out = np.array([_parse_time(c) if c.strip() else np.nan for c in cells], dtype=np.float64)
    return out if np.isfinite(out).any() else None


def _looks_monotonic(a: np.ndarray | None) -> bool:
    """判断一列数值是否像时间/序号轴：单调、无缺失、几乎无重复。"""
    if a is None or a.size < 3:
        return False
    if not np.isfinite(a).all():
        return False
    d = np.diff(a)
    # d 全正或全负 => 严格单调 => 不可能有重复值，无需再 np.unique 全排序验证
    return bool(np.all(d > 0) or np.all(d < 0))


def _read_table(path: str, keep: set[str] | None = None) -> tuple[list[str], list[list[str]], str]:
    """读任意支持的数据文件 → (表头, 数据行, 备注)；keep 为列裁剪集合。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xls":
        raise ValueError(i18n.tr("err.data.xls_unsupported",
                                 name=os.path.basename(path)))
    with open(path, "rb") as fh:
        rows = _split_text_rows(_decode_bytes(fh.read()))
    header, body = _finalize_table(rows)
    if keep is not None:
        idx = [i for i, n in enumerate(header) if n in keep]
        if not idx:
            raise ValueError(i18n.tr("err.data.no_columns"))
        header = [header[i] for i in idx]
        body = [[row[i] if i < len(row) else "" for i in idx] for row in body]
    return header, body, ""


def _mat_all_columns(path: str) -> list[str]:
    """MAT 文件里所有可绘制表的列名并集（按首次出现顺序去重）。"""
    import cvmat

    cols: list[str] = []
    seen: set[str] = set()
    for tbl in cvmat.mat_tables(path):
        for c in tbl.header:
            if c and c not in seen:
                seen.add(c)
                cols.append(c)
    return cols


def available_columns(path: str) -> list[str]:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        # 所有工作表都会被导入：列清单给各表表头的并集
        return _xlsx_all_columns(path)
    if ext == ".mat":
        return _mat_all_columns(path)
    header, _body, _note = _read_table(path)
    return header


def peek_columns(path: str) -> list[str]:
    """只读表头（文本读 128KB 样本；xlsx 取所有工作表表头的并集；mat 取所有变量列并集）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return _xlsx_all_columns(path)
    if ext == ".mat":
        return _mat_all_columns(path)
    if ext == ".xls":
        return available_columns(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(131072)
        text, _enc = _guess_encoding(raw)
        rows, _delim = _split_text_rows_ex(text)
        if rows:
            header, _body = _finalize_table(rows)
            return header
    except (OSError, ValueError, UnicodeError):
        pass
    return available_columns(path)


# 大文件流式读取阈值 / 宽表列选择阈值（原在 curveview 表达式簇之后）
STREAM_MIN_BYTES = 1_500_000
COLUMN_PICK_THRESHOLD = 200
