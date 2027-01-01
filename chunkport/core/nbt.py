"""Minimal, forgiving NBT reader. Numeric arrays come back as numpy arrays."""
import gzip
import struct
import zlib

import numpy as np

_b = struct.Struct(">b").unpack_from
_h = struct.Struct(">h").unpack_from
_H = struct.Struct(">H").unpack_from
_i = struct.Struct(">i").unpack_from
_q = struct.Struct(">q").unpack_from
_f = struct.Struct(">f").unpack_from
_d = struct.Struct(">d").unpack_from


class NBTError(ValueError):
    pass


def _string(buf, p):
    n = _H(buf, p)[0]
    p += 2
    return buf[p:p + n].decode("utf-8", "replace"), p + n


def _array(dtype, size):
    def read(buf, p):
        n = _i(buf, p)[0]
        p += 4
        if n < 0 or p + n * size > len(buf):
            raise NBTError("array runs past end of data")
        return np.frombuffer(buf, dtype, n, p), p + n * size
    return read


def _list(buf, p):
    kind = buf[p]
    n = _i(buf, p + 1)[0]
    p += 5
    if n <= 0:
        return [], p
    read = _READ.get(kind)
    if read is None:
        raise NBTError(f"unknown tag {kind}")
    out = []
    for _ in range(n):
        v, p = read(buf, p)
        # Lists of mixed types (1.21.5+) wrap odd elements as {"": value}.
        if kind == 10 and len(v) == 1 and "" in v:
            v = v[""]
        out.append(v)
    return out, p


def _compound(buf, p):
    out = {}
    while True:
        kind = buf[p]
        p += 1
        if kind == 0:
            return out, p
        name, p = _string(buf, p)
        read = _READ.get(kind)
        if read is None:
            raise NBTError(f"unknown tag {kind}")
        out[name], p = read(buf, p)


_READ = {
    1: lambda b, p: (_b(b, p)[0], p + 1),
    2: lambda b, p: (_h(b, p)[0], p + 2),
    3: lambda b, p: (_i(b, p)[0], p + 4),
    4: lambda b, p: (_q(b, p)[0], p + 8),
    5: lambda b, p: (_f(b, p)[0], p + 4),
    6: lambda b, p: (_d(b, p)[0], p + 8),
    7: _array(np.int8, 1),
    8: _string,
    9: _list,
    10: _compound,
    11: _array(">i4", 4),
    12: _array(">i8", 8),
}


def parse(buf):
    """Parse uncompressed NBT bytes and return the root compound."""
    try:
        if not buf or buf[0] != 10:
            raise NBTError("root tag is not a compound")
        _, p = _string(buf, 1)
        return _compound(buf, p)[0]
    except (IndexError, struct.error, RecursionError) as e:
        raise NBTError(f"truncated or corrupt data: {e}") from e


def load(path):
    """Read an NBT file, whatever its compression."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    elif raw[:1] == b"\x78":
        raw = zlib.decompress(raw)
    return parse(raw)
