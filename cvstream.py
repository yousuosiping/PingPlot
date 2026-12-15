"""文本表格的底层读取/解码/分隔符识别（无 Qt 依赖）。

从 curveview.py 拆出来：导入解析、流式读取共用同一套切行规则。
"""
from __future__ import annotations

import codecs
import csv as csvmod
import re


def _decode_sample(raw: bytes, enc: str) -> str:
    """按 enc 解码采样字节，但允许末尾停在一个多字节字符中间。

    读文件只取前 128KB，UTF-8 汉字/GBK 双字节可能正好被切断；直接
    ``raw.decode(enc)`` 会把这种「半个字符」误判成整段编码非法，随后
    降级到 latin-1，导致大文件中文列名全部乱码。incremental decoder
    的 final=False 会把这半个字符留在缓冲里，中段真正非法的字节仍会报错。
    """
    dec = codecs.getincrementaldecoder(enc)(errors="strict")
    return dec.decode(raw, final=False)


def decode_bytes(raw: bytes) -> str:
    """文本解码：BOM 优先，其次 utf-8 / gbk；最后 latin-1 兜底。"""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    if b"\x00" in raw[:400]:
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def guess_encoding(raw: bytes) -> tuple[str, str]:
    """返回 (文本, 编码名)；流式读取需要编码名重新打开文件。

    采样按增量方式解码（final=False），容忍末尾被截断的半个多字节字符。
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        return _decode_sample(raw, "utf-8-sig"), "utf-8-sig"
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return _decode_sample(raw, "utf-16"), "utf-16"
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return _decode_sample(raw, enc), enc
        except UnicodeDecodeError:
            continue
    if b"\x00" in raw[:400]:
        try:
            return _decode_sample(raw, "utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1"), "latin-1"


def split_line(line: str, delim: str | None) -> list[str]:
    """按分隔符切一行；delim=None 表示按空白切。"""
    if delim is None:
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) == 1:
            parts = re.split(r"\s+", line.strip())
        return [p for p in parts if p != ""]
    try:
        return next(csvmod.reader([line], delimiter=delim,
                                  quotechar='"', skipinitialspace=True))
    except (csvmod.Error, StopIteration):
        return line.split(delim)


def split_text_rows_ex(text: str) -> tuple[list[list[str]], str | None]:
    """把文本切成二维表，并返回选中的分隔符。"""
    lines = [ln for ln in text.splitlines()
             if ln.strip() and not ln.lstrip().startswith(("#", "//"))]
    if not lines:
        return [], None

    def score(rows: list[list[str]], delim: str | None) -> tuple[float, int, int]:
        widths = [len(r) for r in rows if r]
        if not widths:
            return (0.0, 0, 0)
        w = max(widths)
        frac = sum(1 for x in widths if x == w) / len(widths)
        bad = set(";|\t") - ({delim} if delim else set())
        # 残留其他分隔符的「行数占比」：表头里偶尔出现一次 `KOL<<4|开关量输入`
        # 不该把整个逗号分隔文件误判成竖线分隔；反之若每行都残留分号，
        # 说明分号才是真分隔符（欧洲式小数逗号场景）。
        dirty_rows = sum(1 for r in rows
                         if r and any(any(ch in c for ch in bad) for c in r))
        # 第三位必须是列数 w：下面的 wide 过滤用 c[0][2] >= 2
        return (round(frac - dirty_rows / len(widths), 3), -dirty_rows, w)

    sample = lines[:120]
    cands: list[tuple[tuple[float, int, int], str | None, list[list[str]]]] = []
    for delim in (",", ";", "\t", "|"):
        cands.append((score([split_line(ln, delim) for ln in sample], delim),
                      delim, [split_line(ln, delim) for ln in sample]))
    white = [split_line(ln, None) for ln in sample]
    cands.append((score(white, None), None, white))
    wide = [c for c in cands if c[0][2] >= 2]
    if not wide:
        return [[ln.strip()] for ln in lines], None
    _best, delim, _rows = max(wide, key=lambda c: c[0])
    return [split_line(ln, delim) for ln in lines], delim


def split_text_rows(text: str) -> list[list[str]]:
    return split_text_rows_ex(text)[0]
