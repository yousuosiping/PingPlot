"""极简 .xlsx 写出（仅标准库）：多个工作表、字符串/数字/空值。

不依赖 openpyxl；报告只写值，不写公式/样式，Excel/WPS 可直接打开。
"""
from __future__ import annotations

import math
import numbers
import zipfile
import cvi18n as i18n
from xml.sax.saxutils import escape

_ATTR_ESC = {'"': "&quot;"}


def _xml_clean(text: str) -> str:
    """去掉 XML 1.0 不允许的字符（控制字符、代理项、非字符）。"""
    out = []
    for ch in text:
        o = ord(ch)
        if (o in (0x9, 0xA, 0xD)
                or (0x20 <= o <= 0xD7FF)
                or (0xE000 <= o <= 0xFFFD)
                or (0x10000 <= o <= 0x10FFFF)):
            if o not in (0xFFFE, 0xFFFF):
                out.append(ch)
    return "".join(out)


def _cell(ref: str, value) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"><v>{int(value)}</v></c>'
    if isinstance(value, numbers.Integral):
        return f'<c r="{ref}"><v>{int(value)}</v></c>'
    if isinstance(value, numbers.Real):
        try:
            f = float(value)
        except (OverflowError, ValueError):
            return ""
        if not math.isfinite(f):
            return ""
        return f'<c r="{ref}"><v>{f!r}</v></c>'
    text = escape(_xml_clean(str(value)))
    return (f'<c r="{ref}" t="inlineStr"><is>'
            f'<t xml:space="preserve">{text}</t></is></c>')


def _col_name(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_xml(rows: list[list]) -> str:
    lines = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row, start=1):
            cell = _cell(f"{_col_name(c)}{r}", value)
            if cell:
                cells.append(cell)
        lines.append(f'<row r="{r}">{"".join(cells)}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><sheetData>'
            + "".join(lines) + "</sheetData></worksheet>")


def _clean_sheet_name(name, fallback: str) -> str:
    """按 Excel 规则清工作表名：去非法字符/控制字符/首尾单引号，限 31 字符。"""
    s = _xml_clean(str(name))
    s = "".join(ch for ch in s
                if ch not in '[]:*?/\\"').strip().strip("'").strip()
    return (s[:31].strip() or fallback)


def _unique_sheet_names(raw_names: list) -> list[str]:
    """按 Excel 不区分大小写的规则去重，超长时保留后缀不越过 31 字符。"""
    out: list[str] = []
    used: set[str] = set()
    for i, name in enumerate(raw_names, start=1):
        base = _clean_sheet_name(name, f"Sheet{i}")
        cand = base
        n = 2
        while cand.lower() in used:
            suffix = f"_{n}"
            cand = base[:max(1, 31 - len(suffix))] + suffix
            n += 1
        used.add(cand.lower())
        out.append(cand)
    return out


def write_xlsx(path: str, sheets: list[tuple[str, list[list]]]) -> None:
    """sheets: [(工作表名, 二维行数据), ...]。"""
    if not sheets:
        raise ValueError(i18n.tr("err.xlsx.no_sheets"))
    names = _unique_sheet_names([name for name, _rows in sheets])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   + "".join(
                       f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                       'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                       for i in range(1, len(sheets) + 1))
                   + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(n, _ATTR_ESC)}" sheetId="{i}" r:id="rId{i}"/>'
                             for i, n in enumerate(names, start=1))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(
                       f'<Relationship Id="rId{i}" '
                       'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                       f'Target="worksheets/sheet{i}.xml"/>'
                       for i in range(1, len(sheets) + 1))
                   + "</Relationships>")
        for i, (_name, rows) in enumerate(sheets, start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(rows))
