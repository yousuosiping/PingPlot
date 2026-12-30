# -*- coding: utf-8 -*-
"""MAT 文件读取（纯标准库 + numpy，不依赖 scipy / h5py）。

支持范围
--------
* MAT v5 / v6 / v7（含 zlib 压缩的 miCOMPRESSED 元素）：数值矩阵、逻辑数组、
  字符（UTF-8 / UTF-16 / UTF-32）、结构体（标量与结构体数组）、元胞数组、
  稀疏矩阵，以及 v5 的小数据元素（SDE）格式。
* MAT v4：双精度 / 单精度 / 整型 / 字符矩阵与稀疏矩阵。
* MAT v7.3：底层是 HDF5，本模块读不了——抛出带提示的 :class:`MatError`，
  提示在 MATLAB 里用 ``save(..., '-v7')`` 另存。

解析结果（``read_mat``）
-----------------------
变量名 → 值。数值矩阵为 ``numpy.ndarray``（形状即 MATLAB 维度，列主序还原），
字符为 ``str``，标量结构体为 ``dict``，结构体数组为 ``list[dict]``，
元胞数组为 ``list``；复数矩阵保留为 complex ndarray（转表时会跳过）。

给绘图界面用的表（``mat_tables``）
---------------------------------
每个可绘制的变量转成一张或多张 :class:`MatTable`：
* 数值向量 / 标量数组 → 一张表（单列列名就是变量名；N×M 矩阵为
  ``变量_1`` … ``变量_M``）；
* 标量结构体 → 各数值字段合成一张表（字段等长时，列名是字段名），
  字段长度不一时按字段拆成 ``变量.字段`` 多张表；
* 结构体数组（每个元素各字段都是标量时）→ 每个字段一列；
* 元胞数组（元素全是数值标量时）→ 单列。
纯文本 / 复数 / 空数组 / 标量 1 行等无法成表的会被跳过。
"""
from __future__ import annotations

import os
import struct
import zlib

import numpy as np

import cvi18n as i18n

# ---- miXXX 数据类型 ----
MI_INT8 = 1
MI_UINT8 = 2
MI_INT16 = 3
MI_UINT16 = 4
MI_INT32 = 5
MI_UINT32 = 6
MI_SINGLE = 7
MI_DOUBLE = 9
MI_INT64 = 12
MI_UINT64 = 13
MI_MATRIX = 14
MI_COMPRESSED = 15
MI_UTF8 = 16
MI_UTF16 = 17
MI_UTF32 = 18

_MI_DTYPE = {
    MI_INT8: "i1", MI_UINT8: "u1", MI_INT16: "i2", MI_UINT16: "u2",
    MI_INT32: "i4", MI_UINT32: "u4", MI_SINGLE: "f4", MI_DOUBLE: "f8",
    MI_INT64: "i8", MI_UINT64: "u8", MI_UTF8: "u1", MI_UTF16: "u2",
    MI_UTF32: "u4",
}
_KNOWN_TYPES = set(_MI_DTYPE) | {MI_MATRIX, MI_COMPRESSED}

# ---- mxXXX 数组类别（flags 低 8 位） ----
MX_CELL = 1
MX_STRUCT = 2
MX_OBJECT = 3
MX_CHAR = 4
MX_SPARSE = 5
MX_DOUBLE = 6
MX_SINGLE = 7
MX_INT8 = 8
MX_UINT8 = 9
MX_INT16 = 10
MX_UINT16 = 11
MX_INT32 = 12
MX_UINT32 = 13
MX_INT64 = 14
MX_UINT64 = 15
MX_FUNCTION = 16
MX_OPAQUE = 17

_NUMERIC_CLASSES = {
    MX_DOUBLE, MX_SINGLE, MX_INT8, MX_UINT8, MX_INT16, MX_UINT16,
    MX_INT32, MX_UINT32, MX_INT64, MX_UINT64,
}

_V4_DTYPES = ("f8", "f4", "i4", "i2", "u2", "u1")

_MAX_DEPTH = 32
_MAX_ELEMS = 200_000_000        # 防御畸形维度（如 10^9 × 10^9）


class MatError(ValueError):
    """MAT 文件解析失败（消息已按当前语言本地化）。"""


class _BadData(ValueError):
    """内部解析错误；由公开入口转成带文件名的 MatError。"""


class MatTable:
    """从一个 MAT 变量整理出来的二维表（每列一个 float64 数组）。"""

    __slots__ = ("name", "header", "columns", "rows")

    def __init__(self, name: str, header: list[str],
                 columns: list[np.ndarray], rows: int) -> None:
        self.name = name
        self.header = header
        self.columns = columns
        self.rows = rows

    def __repr__(self) -> str:            # pragma: no cover - 调试用
        return f"MatTable({self.name!r}, {self.header!r}, rows={self.rows})"


# ---------------------------------------------------------------- 字节读取
class _Reader:
    """在 bytes 上按指定字节序读取 MAT v5 数据元素。"""

    __slots__ = ("buf", "pos", "endian", "depth")

    def __init__(self, buf: bytes, endian: str, depth: int = 0) -> None:
        self.buf = buf
        self.pos = 0
        self.endian = endian
        self.depth = depth

    def eof(self) -> bool:
        return self.pos >= len(self.buf)

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.buf):
            raise _BadData("truncated")
        out = self.buf[self.pos:self.pos + n]
        self.pos += n
        return out

    def _plausible_tag(self, pos: int) -> bool:
        """pos 处是否像一个合法的元素标签（用于判断压缩元素后有没有补齐）。"""
        if pos == len(self.buf):
            return True
        if pos < 0 or pos + 8 > len(self.buf):
            return False
        w0 = struct.unpack(self.endian + "I", self.buf[pos:pos + 4])[0]
        sde_size = w0 >> 16
        if sde_size:
            return (w0 & 0xFFFF) in _KNOWN_TYPES and sde_size <= 4
        if w0 not in _KNOWN_TYPES:
            return False
        n = struct.unpack(self.endian + "I", self.buf[pos + 4:pos + 8])[0]
        return n <= len(self.buf) - pos - 8

    def read_tag(self) -> tuple[int, bytes]:
        """读一个数据元素标签，返回 (类型, 数据字节)；兼容 SDE 小元素格式。"""
        raw = self.take(8)
        w0 = struct.unpack(self.endian + "I", raw[:4])[0]
        sde_size = w0 >> 16
        if sde_size:
            # 小数据元素：高 16 位是长度，低 16 位是类型，8 字节里紧跟 4 字节数据
            if sde_size > 4:
                raise _BadData("bad small data element")
            return w0 & 0xFFFF, raw[4:4 + sde_size]
        n = struct.unpack(self.endian + "I", raw[4:8])[0]
        if n > len(self.buf) - self.pos:
            raise _BadData("truncated element")
        payload = self.buf[self.pos:self.pos + n]
        pad = (-n) % 8
        if w0 == MI_COMPRESSED and pad and self.pos + n < len(self.buf):
            # 规范要求元素补齐到 8 字节，但 scipy 写出的压缩元素不补齐：
            # 两个候选位置哪个像下一个标签就按哪个走。
            raw_end = self.pos + n
            if not self._plausible_tag(raw_end + pad) and self._plausible_tag(raw_end):
                self.pos = raw_end
                return w0, payload
        self.pos += n + min(pad, len(self.buf) - self.pos)
        return w0, payload


def _iter_elements(rd: _Reader):
    """顺序产出 (mdtype, payload)；压缩元素解压后展开成里面的元素。"""
    while not rd.eof():
        rest = len(rd.buf) - rd.pos
        if rest < 8:
            if not any(rd.buf[rd.pos:]):      # 末尾补齐的 0 字节，忽略
                break
            raise _BadData("truncated element")
        mdtype, payload = rd.read_tag()
        if mdtype == MI_COMPRESSED:
            if rd.depth >= _MAX_DEPTH:
                raise _BadData("compressed element nested too deep")
            try:
                raw = zlib.decompress(payload)
            except zlib.error as exc:
                raise _BadData(f"zlib: {exc}") from exc
            sub = _Reader(raw, rd.endian, rd.depth + 1)
            yield from _iter_elements(sub)
        else:
            yield mdtype, payload


def _numeric_array(mdtype: int, payload: bytes, endian: str) -> np.ndarray:
    code = _MI_DTYPE.get(mdtype)
    if code is None:
        raise _BadData(f"unknown element type {mdtype}")
    dt = np.dtype(endian + code)
    n = len(payload) // dt.itemsize
    if n <= 0:
        return np.empty(0, dtype=dt)
    return np.frombuffer(payload, dtype=dt, count=n)


def _char_codes(mdtype: int, payload: bytes, endian: str) -> list[int]:
    """字符数据元素 → Unicode 码点列表。"""
    if mdtype in (MI_UTF8, MI_UINT8, MI_INT8):
        if mdtype == MI_UTF8:
            text = payload.decode("utf-8", "replace")
        else:
            try:
                text = payload.decode("utf-8")
            except UnicodeDecodeError:
                text = payload.decode("latin-1")
        return [ord(ch) for ch in text]
    if mdtype in (MI_UTF16, MI_UINT16, MI_INT16):
        if mdtype == MI_INT16:
            units = np.frombuffer(payload[:len(payload) // 2 * 2],
                                  dtype=endian + "i2").astype(np.int64) & 0xFFFF
        else:
            units = np.frombuffer(payload[:len(payload) // 2 * 2],
                                  dtype=endian + "u2")
        raw = units.astype("<u2").tobytes()
        text = raw.decode("utf-16-le", "replace")
        return [ord(ch) for ch in text]
    if mdtype in (MI_UTF32, MI_UINT32, MI_INT32):
        units = np.frombuffer(payload[:len(payload) // 4 * 4],
                              dtype=endian + ("i4" if mdtype == MI_INT32 else "u4"))
        if mdtype == MI_INT32:
            units = units.astype(np.int64) & 0xFFFFFFFF
        raw = units.astype("<u4").tobytes()
        text = raw.decode("utf-32-le", "replace")
        return [ord(ch) for ch in text]
    raise _BadData(f"bad char element type {mdtype}")


def _chars_to_str(codes: list[int], dims: list[int]) -> str:
    """码点 + MATLAB 维度（列主序）→ 字符串；多行用换行连接。"""
    total = 1
    for d in dims:
        total *= int(d)
    if total <= 0:
        return ""
    codes = list(codes[:total]) + [0] * max(0, total - len(codes))
    if len(dims) <= 1:
        return "".join(chr(c) for c in codes[:total])
    rows = int(dims[0])
    cols = total // rows if rows else 0
    if rows <= 0 or cols <= 0:
        return ""
    mat = np.array(codes[:total], dtype=np.int64).reshape((rows, cols), order="F")
    lines = ["".join(chr(int(c)) for c in mat[r]) for r in range(rows)]
    return "\n".join(lines)


def _dense_from_sparse(ir, jc, pr, pi, dims) -> np.ndarray:
    """稀疏矩阵（CSC 三元组）→ 稠密数组；索引越界的数据忽略。"""
    if len(dims) != 2:
        raise _BadData("sparse dims")
    nrows, ncols = int(dims[0]), int(dims[1])
    if nrows < 0 or ncols < 0 or nrows * ncols > _MAX_ELEMS:
        raise _BadData("sparse too large")
    dt = complex if pi is not None else float
    out = np.zeros((nrows, ncols), dtype=dt)
    ir_a = np.asarray(ir).ravel()
    jc_a = np.asarray(jc).ravel()
    pr_a = np.asarray(pr, dtype=float).ravel()
    pi_a = None if pi is None else np.asarray(pi, dtype=float).ravel()
    for col in range(ncols):
        if col >= len(jc_a):
            break
        lo = int(jc_a[col])
        hi = int(jc_a[col + 1]) if col + 1 < len(jc_a) else len(ir_a)
        lo = max(0, lo)
        hi = min(len(ir_a), len(pr_a), hi)
        for k in range(lo, max(lo, hi)):
            r = int(ir_a[k])
            if 0 <= r < nrows:
                out[r, col] = (pr_a[k] + 1j * pi_a[k]) if pi_a is not None \
                    else pr_a[k]
    return out


# ---------------------------------------------------------------- v5 元素解析
def _parse_matrix(payload: bytes, endian: str, depth: int = 0):
    """解析 miMATRIX 数据荷载 → (变量名, 值)。"""
    if depth > _MAX_DEPTH:
        raise _BadData("matrix nested too deep")
    rd = _Reader(payload, endian, depth)
    t_flags, p_flags = rd.read_tag()
    if t_flags not in (MI_UINT32, MI_INT32) or len(p_flags) < 8:
        raise _BadData("bad array flags")
    flags = struct.unpack(endian + "I", p_flags[:4])[0]
    cls = flags & 0xFF
    is_complex = bool(flags & 0x0800)
    is_logical = bool(flags & 0x0200)

    t_dims, p_dims = rd.read_tag()
    if t_dims not in (MI_INT32, MI_UINT32):
        raise _BadData("bad dimensions")
    dims = [int(x) for x in np.frombuffer(p_dims, dtype=endian + "i4")]
    if not dims:
        dims = [1, 1]
    numel = 1
    for d in dims:
        if d < 0:
            raise _BadData("negative dimension")
        numel *= d
        if numel > _MAX_ELEMS:
            raise _BadData("array too large")

    t_name, p_name = rd.read_tag()
    name = p_name.split(b"\0", 1)[0].decode("utf-8", "replace")
    # 名字有时是中文 UTF-8；极端情况下不是合法 UTF-8 已由 replace 兜底

    if cls in _NUMERIC_CLASSES:
        t_data, p_data = rd.read_tag()
        real = _numeric_array(t_data, p_data, endian)
        if real.size < numel:
            raise _BadData("numeric data truncated")
        try:
            arr = real[:numel].reshape(tuple(dims), order="F")
        except ValueError as exc:
            raise _BadData("reshape failed") from exc
        if is_complex:
            t_im, p_im = rd.read_tag()
            imag = _numeric_array(t_im, p_im, endian)
            if imag.size < numel:
                raise _BadData("complex data truncated")
            arr = arr.astype(np.complex128) + 1j * imag[:numel].reshape(
                tuple(dims), order="F")
        if is_logical:
            arr = arr.astype(bool)
        return name, arr

    if cls == MX_CHAR:
        t_data, p_data = rd.read_tag()
        codes = _char_codes(t_data, p_data, endian)
        return name, _chars_to_str(codes, dims)

    if cls in (MX_STRUCT, MX_OBJECT):
        t_fl, p_fl = rd.read_tag()
        if t_fl not in (MI_INT32, MI_UINT32) or len(p_fl) < 4:
            raise _BadData("bad struct field length")
        flen = int(struct.unpack(endian + "i", p_fl[:4])[0])
        t_fn, p_fn = rd.read_tag()
        if flen <= 0:
            raise _BadData("bad struct field name length")
        nfields = len(p_fn) // flen
        names = [p_fn[i * flen:(i + 1) * flen].split(b"\0", 1)[0]
                 .decode("utf-8", "replace") for i in range(nfields)]
        items = []
        for _ in range(numel):
            rec = {}
            for fname in names:
                rec[fname] = _read_sub_value(rd)
            items.append(rec)
        if numel == 1:
            return name, items[0]
        return name, items

    if cls == MX_CELL:
        items = [_read_sub_value(rd) for _ in range(numel)]
        return name, items

    if cls == MX_SPARSE:
        t_ir, p_ir = rd.read_tag()
        t_jc, p_jc = rd.read_tag()
        ir = _numeric_array(t_ir, p_ir, endian)
        jc = _numeric_array(t_jc, p_jc, endian)
        t_pr, p_pr = rd.read_tag()
        pr = _numeric_array(t_pr, p_pr, endian)
        pi = None
        if is_complex:
            t_pi, p_pi = rd.read_tag()
            pi = _numeric_array(t_pi, p_pi, endian)
        return name, _dense_from_sparse(ir, jc, pr, pi, dims)

    # 函数句柄 / opaque 等：本模块不支持，跳过（返回 None）
    return name, None


def _read_sub_value(rd: _Reader):
    """读结构体字段 / 元胞元素（可能是 miMATRIX，也可能是内联的数值/字符元素）。"""
    t, p = rd.read_tag()
    if t == MI_MATRIX:
        return _parse_matrix(p, rd.endian, rd.depth + 1)[1]
    if t == MI_COMPRESSED:
        raw = zlib.decompress(p)
        sub = _Reader(raw, rd.endian, rd.depth + 1)
        vals = list(_iter_elements(sub))
        if not vals:
            return None
        t2, p2 = vals[0]
        if t2 == MI_MATRIX:
            return _parse_matrix(p2, rd.endian, rd.depth + 2)[1]
        return _numeric_array(t2, p2, rd.endian)
    if t in (MI_UTF8, MI_UTF16, MI_UTF32):
        codes = _char_codes(t, p, rd.endian)
        return "".join(chr(c) for c in codes)
    if t in _MI_DTYPE:
        return _numeric_array(t, p, rd.endian)
    return None


# ---------------------------------------------------------------- v5 文件
def _parse_v5(data: bytes, name: str) -> dict:
    if len(data) < 128:
        raise MatError(i18n.tr("err.data.mat_bad", name=name,
                               detail="header too short"))
    endian = "<" if data[126:128] == b"IM" else ">"
    out: dict = {}
    rd = _Reader(data[128:], endian)
    for mdtype, payload in _iter_elements(rd):
        if mdtype != MI_MATRIX:
            continue
        vname, val = _parse_matrix(payload, endian, 0)
        if vname:
            out[vname] = val
    return out


# ---------------------------------------------------------------- v4 文件
def _v4_decode(mopt: int):
    """MAT v4 的 MOPT 四位数：M 字节序、O 必须 0、P 数据类型、T 矩阵类。"""
    if mopt < 0 or mopt > 5000:
        return None
    m, rest = divmod(mopt, 1000)
    if m not in (0, 1):
        return None
    o, rest = divmod(rest, 100)
    if o != 0:
        return None
    p, t = divmod(rest, 10)
    if p > 5 or t > 2:
        return None
    return ("<" if m == 0 else ">"), p, t


def _v4_tables_and_sparse(arr, t: int):
    """v4 字符矩阵 / 稀疏矩阵的转换；普通数值矩阵在调用处直接返回。"""
    if t == 1:
        codes = np.asarray(arr).astype(np.uint8)
        if codes.ndim == 2:
            lines = ["".join(chr(int(c)) for c in codes[r])
                     for r in range(codes.shape[0])]
            return "\n".join(lines)
        return "".join(chr(int(c)) for c in codes.ravel())
    # t == 2 稀疏：最后一行为 (行数, 列数)，其余每行 (i, j, 值[, 虚部])
    if arr.ndim != 2 or arr.shape[0] < 1:
        return None
    last = arr[-1]
    dims = [int(last[0]), int(last[1])]
    tmp = arr[:-1, :]
    ncols_ = tmp.shape[1] if tmp.ndim == 2 else 0
    if ncols_ < 3:
        return None
    ir = tmp[:, 0].astype(np.int64) - 1
    jc_col = tmp[:, 1].astype(np.int64) - 1
    if dims[0] < 0 or dims[1] < 0 or dims[0] * dims[1] > _MAX_ELEMS:
        raise _BadData("sparse too large")
    out = np.zeros((dims[0], dims[1]), dtype=complex if ncols_ >= 4 else float)
    for k in range(tmp.shape[0]):
        r, c = int(ir[k]), int(jc_col[k])
        if 0 <= r < dims[0] and 0 <= c < dims[1]:
            if ncols_ >= 4:
                out[r, c] = float(tmp[k, 2]) + 1j * float(tmp[k, 3])
            else:
                out[r, c] = float(tmp[k, 2])
    return out


def _parse_v4(data: bytes, name: str) -> dict:
    out: dict = {}
    pos, total = 0, len(data)
    if total < 20:
        raise MatError(i18n.tr("err.data.mat_bad", name=name,
                               detail="v4 header too short"))
    prev_order: str | None = None
    while pos + 20 <= total:
        order = None
        cands = [prev_order, "<", ">"] if prev_order else ["<", ">"]
        for cand in cands:
            if not cand:
                continue
            m0 = struct.unpack_from(cand + "i", data, pos)[0]
            dec = _v4_decode(m0)
            if dec is not None and dec[0] == cand:
                order = cand
                break
        if order is None:
            if not out:
                raise MatError(i18n.tr("err.data.mat_bad", name=name,
                                       detail="bad v4 mopt"))
            break
        prev_order = order
        mopt, mrows, ncols, imagf, namlen = struct.unpack_from(
            order + "5i", data, pos)
        dec = _v4_decode(mopt)
        if dec is None:
            if not out:
                raise MatError(i18n.tr("err.data.mat_bad", name=name,
                                       detail="bad v4 mopt"))
            break
        _, pcode, tcode = dec
        if mrows < 0 or ncols < 0 or namlen < 0 or mrows * ncols > _MAX_ELEMS:
            if not out:
                raise MatError(i18n.tr("err.data.mat_bad", name=name,
                                       detail="bad v4 dims"))
            break
        name_bytes = data[pos + 20:pos + 20 + namlen]
        vname = name_bytes.split(b"\0", 1)[0].decode("latin-1", "replace")
        start = pos + 20 + namlen
        if start > total:
            if not out:
                raise MatError(i18n.tr("err.data.mat_bad", name=name,
                                       detail="truncated v4 header"))
            break
        dt = np.dtype(order + _V4_DTYPES[pcode])
        count = mrows * ncols
        nbytes = count * dt.itemsize
        comp = 2 if (imagf == 1 and tcode != 2) else 1
        need = nbytes * comp
        if start + need > total:
            if not out:
                raise MatError(i18n.tr("err.data.mat_bad", name=name,
                                       detail="truncated v4 data"))
            break
        try:
            arr = np.frombuffer(data, dtype=dt, count=count,
                                offset=start).reshape((mrows, ncols), order="F")
        except ValueError as exc:
            if not out:
                raise MatError(i18n.tr("err.data.mat_bad", name=name,
                                       detail="v4 reshape")) from exc
            break
        if tcode == 0:
            val = arr
            if comp == 2:
                im = np.frombuffer(data, dtype=dt, count=count,
                                   offset=start + nbytes).reshape(
                    (mrows, ncols), order="F")
                val = arr.astype(np.complex128) + 1j * im
        else:
            val = _v4_tables_and_sparse(arr, tcode)
        if vname and val is not None:
            out[vname] = val
        pos = start + need
    if not out:
        raise MatError(i18n.tr("err.data.mat_bad", name=name,
                               detail="no variables"))
    return out


# ---------------------------------------------------------------- 公开入口
def _is_hdf5(data: bytes) -> bool:
    if len(data) < 8:
        return False
    if data[:128].find(b"MATLAB 7.3") >= 0:
        return True
    return data.find(b"\x89HDF\r\n\x1a\n", 0, 800) >= 0


def read_mat(path: str) -> dict:
    """读取 MAT 文件，返回 {变量名: 值}（保持文件里的变量顺序）。"""
    name = os.path.basename(path)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise MatError(i18n.tr("err.data.mat_bad", name=name,
                               detail=str(exc))) from exc
    if not data:
        raise MatError(i18n.tr("err.data.mat_bad", name=name, detail="empty"))
    if _is_hdf5(data):
        raise MatError(i18n.tr("err.data.mat_v73", name=name))
    try:
        if len(data) >= 128 and data[126:128] in (b"IM", b"MI"):
            return _parse_v5(data, name)
        return _parse_v4(data, name)
    except MatError:
        raise
    except (_BadData, struct.error, ValueError, IndexError, OverflowError,
            zlib.error, MemoryError) as exc:
        raise MatError(i18n.tr("err.data.mat_bad", name=name,
                               detail=str(exc))) from exc


# ---------------------------------------------------------------- 转表
def _uniq_names(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for n in names:
        if n not in seen:
            seen[n] = 1
            out.append(n)
            continue
        k = seen[n]
        while f"{n}_{k}" in seen:
            k += 1
        seen[n] = k + 1
        seen[f"{n}_{k}"] = 1
        out.append(f"{n}_{k}")
    return out


def _numeric_table(name: str, arr: np.ndarray):
    """数值数组 → MatTable；不可绘制返回 None。"""
    if not isinstance(arr, np.ndarray) or arr.dtype.kind not in "biuf":
        return None
    a = np.asarray(arr, dtype=np.float64)
    if a.ndim == 0:
        return None
    if a.ndim == 1:
        a2 = a.reshape(-1, 1)
    elif a.ndim == 2:
        if a.shape[0] == 1 and a.shape[1] > 1:
            a2 = a.reshape(-1, 1)
        else:
            a2 = a
    else:
        rows = a.shape[0]
        cols = (a.size // rows) if rows else 0
        if rows <= 0 or cols <= 0:
            return None
        a2 = a.reshape((rows, cols), order="F")
    rows, cols = a2.shape
    if rows < 2 or cols < 1:
        return None
    if cols == 1:
        header = [name]
    else:
        header = _uniq_names([f"{name}_{k + 1}" for k in range(cols)])
    return MatTable(name, header, [np.ascontiguousarray(a2[:, k])
                                   for k in range(cols)], rows)


def _struct_tables(var: str, rec: dict) -> list[MatTable]:
    field_tables: list[tuple[str, MatTable]] = []
    for fname, val in rec.items():
        if not isinstance(val, np.ndarray):
            continue
        tbl = _numeric_table(fname, val)
        if tbl is not None:
            field_tables.append((fname, tbl))
    if not field_tables:
        return []
    if len({t.rows for _f, t in field_tables}) == 1:
        rows = field_tables[0][1].rows
        header: list[str] = []
        cols: list[np.ndarray] = []
        for _f, t in field_tables:
            header.extend(t.header)
            cols.extend(t.columns)
        return [MatTable(var, _uniq_names(header), cols, rows)]
    # 字段长度不一：拆成 变量.字段 的多张表
    out: list[MatTable] = []
    for fname, t in field_tables:
        out.append(MatTable(f"{var}.{fname}", t.header, t.columns, t.rows))
    return out


def _struct_array_tables(var: str, items: list) -> list[MatTable]:
    if not items or not all(isinstance(it, dict) for it in items):
        return []
    fields: list[str] = []
    for it in items:
        for k in it:
            if k not in fields:
                fields.append(k)
    header: list[str] = []
    cols: list[np.ndarray] = []
    for f in fields:
        vals = [it.get(f) for it in items]
        if all(isinstance(v, np.ndarray) and v.dtype.kind in "biuf"
               and v.size == 1 for v in vals):
            header.append(f)
            cols.append(np.array([float(np.asarray(v).ravel()[0])
                                  for v in vals], dtype=np.float64))
    if not cols or len(items) < 2:
        return []
    return [MatTable(var, _uniq_names(header), cols, len(items))]


def _cell_tables(var: str, items: list) -> list[MatTable]:
    if len(items) < 2:
        return []
    vals: list[float] = []
    for v in items:
        if (isinstance(v, np.ndarray) and v.dtype.kind in "biuf"
                and v.size == 1):
            vals.append(float(np.asarray(v).ravel()[0]))
        else:
            return []
    return [MatTable(var, [var], [np.array(vals, dtype=np.float64)],
                     len(vals))]


def _value_tables(var: str, val) -> list[MatTable]:
    if isinstance(val, dict):
        return _struct_tables(var, val)
    if isinstance(val, list):
        if val and isinstance(val[0], dict):
            return _struct_array_tables(var, val)
        return _cell_tables(var, val)
    if isinstance(val, np.ndarray):
        tbl = _numeric_table(var, val)
        return [tbl] if tbl is not None else []
    return []


def mat_tables(path: str) -> list[MatTable]:
    """读 MAT 文件并整理成可绘制的表；一个可画变量都没有时抛 MatError。"""
    raw = read_mat(path)
    out: list[MatTable] = []
    used: set[str] = set()
    for var, val in raw.items():
        for tbl in _value_tables(var, val):
            nm = tbl.name
            if nm in used:
                k = 2
                while f"{nm}_{k}" in used:
                    k += 1
                nm = f"{nm}_{k}"
                tbl = MatTable(nm, tbl.header, tbl.columns, tbl.rows)
            used.add(nm)
            out.append(tbl)
    if not out:
        raise MatError(i18n.tr("err.data.mat_no_numeric",
                               name=os.path.basename(path)))
    return out
