"""Small PNG decoder (numpy + zlib), so the core works without Blender or Pillow."""
import struct
import zlib

import numpy as np


def size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    return struct.unpack_from(">II", data, 16)


def encode(px):
    """PNG bytes for a uint8 RGB or RGBA image [h, w, 3 or 4]."""
    h, w, chans = px.shape
    rows = np.zeros((h, w * chans + 1), np.uint8)
    rows[:, 1:] = px.reshape(h, -1)

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if chans == 4 else 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows.tobytes())) + chunk(b"IEND", b""))


def decode(data):
    """Return uint8 RGBA [h, w, 4]."""
    w, h = size(data)
    depth, ctype, _, _, interlace = data[24:29]
    if interlace:
        raise ValueError("interlaced PNG")
    pal = trns = None
    idat = []
    p = 8
    while p + 8 <= len(data):
        n = struct.unpack_from(">I", data, p)[0]
        tag, body = data[p + 4:p + 8], data[p + 8:p + 8 + n]
        if tag == b"PLTE":
            pal = np.frombuffer(body, np.uint8).reshape(-1, 3)
        elif tag == b"tRNS":
            trns = body
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
        p += 12 + n
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = (w * chans * depth + 7) // 8
    bpp = max(1, chans * depth // 8)
    raw = np.frombuffer(zlib.decompress(b"".join(idat)), np.uint8)[:h * (stride + 1)].reshape(h, stride + 1)
    rows = _unfilter(raw, bpp)
    if depth == 16:
        rows = rows.reshape(h, -1, 2)[:, :, 0]
    elif depth < 8:
        bits = np.unpackbits(rows, axis=1)[:, :w * chans * depth].reshape(h, -1, depth)
        rows = bits @ (1 << np.arange(depth - 1, -1, -1))
        if ctype != 3:
            rows = rows * (255 // ((1 << depth) - 1))
    px = rows.reshape(h, w, chans).astype(np.uint8)
    out = np.full((h, w, 4), 255, np.uint8)
    if ctype == 3:
        table = np.full((256, 4), 255, np.uint8)
        table[:len(pal), :3] = pal
        if trns:
            table[:len(trns), 3] = np.frombuffer(trns, np.uint8)
        return table[px[:, :, 0]]
    if ctype in (0, 4):
        out[:, :, :3] = px[:, :, :1]
    else:
        out[:, :, :3] = px[:, :, :3]
    if ctype in (4, 6):
        out[:, :, 3] = px[:, :, -1]
    elif trns:
        key = np.frombuffer(trns, ">u2").astype(int)
        if depth < 8:
            key = key * (255 // ((1 << depth) - 1))
        elif depth == 16:
            key = key >> 8
        out[(px == key).all(axis=2), 3] = 0
    return out


def _unfilter(raw, bpp):
    h, n = raw.shape[0], raw.shape[1] - 1
    out = np.zeros((h, n), np.uint8)
    prev = np.zeros(n, np.uint8)
    for y in range(h):
        kind, line = raw[y, 0], raw[y, 1:]
        if kind == 0:
            cur = line
        elif kind == 1:
            pad = np.zeros(-(-n // bpp) * bpp, np.uint8)
            pad[:n] = line
            cur = np.cumsum(pad.reshape(-1, bpp), axis=0, dtype=np.uint8).reshape(-1)[:n]
        elif kind == 2:
            cur = line + prev
        else:
            c, up, src = bytearray(n), prev.tolist(), line.tolist()
            for i in range(n):
                a = c[i - bpp] if i >= bpp else 0
                b = up[i]
                if kind == 3:
                    pred = (a + b) >> 1
                else:
                    d = up[i - bpp] if i >= bpp else 0
                    pa, pb, pc = abs(b - d), abs(a - d), abs(a + b - 2 * d)
                    pred = a if pa <= pb and pa <= pc else b if pb <= pc else d
                c[i] = (src[i] + pred) & 255
            cur = np.frombuffer(bytes(c), np.uint8)
        out[y] = prev = cur
    return out
