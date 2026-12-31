"""Writes tiny worlds, mods and packs for the tests, in several save formats."""
import gzip
import io
import json
import os
import struct
import zipfile
import zlib

import numpy as np


class Long(int):
    pass


class Byte(int):
    pass


class Bytes(bytes):
    pass


def _payload(v):
    if isinstance(v, Byte):
        return 1, struct.pack(">b", v)
    if isinstance(v, Bytes):
        return 7, struct.pack(">i", len(v)) + v
    if isinstance(v, Long):
        return 4, struct.pack(">q", v)
    if isinstance(v, int):
        return 3, struct.pack(">i", v)
    if isinstance(v, float):
        return 6, struct.pack(">d", v)
    if isinstance(v, str):
        b = v.encode()
        return 8, struct.pack(">H", len(b)) + b
    if isinstance(v, np.ndarray):
        return 12, struct.pack(">i", len(v)) + v.astype(">u8").tobytes()
    if isinstance(v, dict):
        out = b""
        for k, x in v.items():
            t, b = _payload(x)
            out += bytes([t]) + _payload(k)[1] + b
        return 10, out + b"\0"
    if isinstance(v, list):
        kinds = {_payload(x)[0] for x in v}
        if len(kinds) > 1:      # mixed list: wrap plain values like the game does
            v = [x if isinstance(x, dict) else {"": x} for x in v]
        items = [_payload(x) for x in v]
        return 9, bytes([items[0][0] if items else 0]) + struct.pack(">i", len(v)) + b"".join(b for _, b in items)
    raise TypeError(type(v))


def nbt(root):
    return b"\x0a\0\0" + _payload(root)[1]


def pack_bits(idx, bits, spanning):
    if spanning:
        big = 0
        for i, v in enumerate(idx.tolist()):
            big |= v << (i * bits)
        n = -(-len(idx) * bits // 64)
        return np.array([(big >> (64 * i)) & (2 ** 64 - 1) for i in range(n)], np.uint64)
    per = 64 // bits
    out = [0] * -(-len(idx) // per)
    for i, v in enumerate(idx.tolist()):
        out[i // per] |= v << (i % per * bits)
    return np.array(out, np.uint64)


def entry(state, fmt):
    name, _, rest = state.partition("[")
    props = dict(p.split("=") for p in rest.rstrip("]").split(",")) if rest else {}
    if fmt == "26.3":
        return {"id": name, "properties": props} if props else name
    return {"Name": name, **({"Properties": props} if props else {})}


def write_world(path, blocks, fmt="26.3", compression=2, corrupt=False, version="26.3", entities=(), light=None):
    """blocks: {(x, y, z): 'ns:name[prop=value]'}, all inside chunk 0,0. light: {(x, y, z): level from blocks}."""
    region = {"26.3": "dimensions/minecraft/overworld/region"}.get(fmt, "region")
    os.makedirs(os.path.join(path, region))
    data = {"LevelName": "Fixture", "Version": {"Name": version}, "SpawnX": 8, "SpawnY": 1, "SpawnZ": 8}
    with open(os.path.join(path, "level.dat"), "wb") as f:
        f.write(gzip.compress(nbt({"Data": data})))
    sections = []
    for sy in sorted({y >> 4 for _, y, _ in blocks}):
        palette, idx = ["minecraft:air"], np.zeros(4096, int)
        for (x, y, z), state in blocks.items():
            if y >> 4 == sy:
                if state not in palette:
                    palette.append(state)
                idx[(y & 15) * 256 + z * 16 + x] = palette.index(state)
        bits = max(4, (len(palette) - 1).bit_length())
        pal, packed = [entry(p, fmt) for p in palette], pack_bits(idx, bits, fmt == "1.15")
        if fmt in ("1.15", "1.16"):
            sections.append({"Y": Byte(sy), "Palette": pal, "BlockStates": packed})
        else:
            sections.append({"Y": Byte(sy), "block_states": {"palette": pal, "data": packed},
                             "biomes": {"palette": ["minecraft:plains"]}})
        if light is not None:
            levels = np.zeros(4096, int)
            for (x, y, z), level in light.items():
                if y >> 4 == sy:
                    levels[(y & 15) * 256 + z * 16 + x] = level
            sections[-1]["BlockLight"] = Bytes((levels[0::2] | levels[1::2] << 4).astype(np.uint8).tobytes())
    if fmt in ("1.15", "1.16"):
        chunk = {"DataVersion": 2230, "Level": {"Status": "full", "Sections": sections, "TileEntities": list(entities)}}
    else:
        chunk = {"DataVersion": 5023, "Status": "minecraft:full", "sections": sections,
                 "block_entities": list(entities)}
    raw = nbt(chunk)
    body = {1: gzip.compress, 2: zlib.compress, 3: bytes, 4: lz4_store}[compression](raw)
    blob = struct.pack(">IB", len(body) + 1, compression) + body
    n = -(-len(blob) // 4096)
    out = bytearray(8192 + n * 4096)
    out[0:4] = (2 << 8 | n).to_bytes(4, "big")
    out[8192:8192 + len(blob)] = blob
    if corrupt:             # a second chunk full of garbage
        out[4:8] = ((2 + n) << 8 | 1).to_bytes(4, "big")
        out += struct.pack(">IB", 100, 2) + b"garbage" * 584
        out += b"\0" * (-len(out) % 4096)
    with open(os.path.join(path, region, "r.0.0.mca"), "wb") as f:
        f.write(out)


def lz4_store(raw):
    """lz4-java stream with one literal-only LZ4 block, then the end mark."""
    n = len(raw)
    token = bytes([min(n, 15) << 4])
    if n >= 15:
        token += b"\xff" * ((n - 15) // 255) + bytes([(n - 15) % 255])
    block = token + raw
    return (b"LZ4Block\x25" + struct.pack("<iii", len(block), n, 0) + block
            + b"LZ4Block\x15" + struct.pack("<iii", 0, 0, 0))


def png(colour, size=16, alpha=255):
    row = b"\0" + bytes((*colour, alpha)) * size

    def part(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + part(b"IDAT", zlib.compress(row * size)) + part(b"IEND", b""))


def jar(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v if isinstance(v, (bytes, str)) else json.dumps(v))
    return buf.getvalue()


def cube_all(tex, **face):
    faces = {d: {"texture": "#all", "cullface": d, **face} for d in ("down", "up", "north", "south", "west", "east")}
    return {"textures": {"all": tex, "particle": tex}, "elements": [{"from": [0, 0, 0], "to": [16, 16, 16], "faces": faces}]}


def mod_jar():
    """A mod with a normal block, sloppy JSON, a code-drawn block and a nested jar."""
    inner = jar({
        "assets/gadgets/blockstates/gear.json": {"variants": {"": {"model": "gadgets:block/gear"}}},
        "assets/gadgets/models/block/gear.json": cube_all("gadgets:block/gear"),
        "assets/gadgets/textures/block/gear.png": png((220, 170, 40))})
    return jar({
        "META-INF/jars/gadgets.jar": inner,
        "assets/testmod/blockstates/ruby_block.json":
            '{ // comments and trailing commas are common in mods\n "variants": {"": {"model": "testmod:block/ruby_block"},} }',
        "assets/testmod/models/block/ruby_block.json": cube_all("testmod:block/ruby_block"),
        "assets/testmod/textures/block/ruby_block.png": png((200, 20, 40)),
        "assets/testmod/blockstates/machine.json": {"variants": {"": {"model": "testmod:block/machine"}}},
        "assets/testmod/models/block/machine.json": {"textures": {"particle": "testmod:block/ruby_block"}},
    })
