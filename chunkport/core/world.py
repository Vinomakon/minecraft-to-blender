"""Reads Minecraft Java worlds (1.13 and newer).

Nothing here looks up block names in a list of known blocks, so modded blocks
are carried through like any other. A damaged chunk is counted and skipped; it
never aborts the whole import.
"""
import gzip
import os
import re
import struct
import zlib
from collections import Counter, OrderedDict

import numpy as np

from . import nbt
from .special import read_entity

AIR = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air", "air", "cave_air", "void_air"}

# Chunks that stopped at one of these stages hold no finished terrain.
UNFINISHED = {"empty", "structure_starts", "structure_references", "biomes",
              "noise", "surface", "carvers", "liquid_carvers"}

REGION_RE = re.compile(r"^r\.(-?\d+)\.(-?\d+)\.mca$")


class WorldError(Exception):
    """A problem worth showing to the user as is."""


def with_ns(name):
    return name if ":" in name else "minecraft:" + name


def lz4_blocks(data):
    """Decode the lz4-java block stream used by region-file-compression=lz4."""
    out = bytearray()
    p = 0
    while p + 21 <= len(data) and data[p:p + 8] == b"LZ4Block":
        method = data[p + 8] & 0xF0
        clen, dlen = struct.unpack_from("<ii", data, p + 9)
        p += 21
        if dlen == 0:
            break
        block = data[p:p + clen]
        p += clen
        out += block if method == 0x10 else _lz4_raw(block, dlen)
    if not out:
        raise WorldError("unreadable LZ4 chunk")
    return bytes(out)


def _lz4_raw(src, size):
    out = bytearray()
    p, end = 0, len(src)
    while p < end:
        token = src[p]
        p += 1
        n = token >> 4
        if n == 15:
            while True:
                b = src[p]
                p += 1
                n += b
                if b != 255:
                    break
        out += src[p:p + n]
        p += n
        if p >= end:
            break
        off = src[p] | src[p + 1] << 8
        p += 2
        n = (token & 15) + 4
        if n == 19:
            while True:
                b = src[p]
                p += 1
                n += b
                if b != 255:
                    break
        start = len(out) - off
        if off >= n:
            out += out[start:start + n]
        else:
            piece = bytes(out[start:])
            out += (piece * (n // off + 1))[:n]
    if len(out) != size:
        raise WorldError("corrupt LZ4 chunk")
    return out


def unpack(longs, bits, count, spanning):
    """Unpack `count` unsigned ints of `bits` bits from a packed long array."""
    longs = np.asarray(longs).astype(np.uint64)
    mask = np.uint64((1 << bits) - 1)
    i = np.arange(count, dtype=np.int64)
    if not spanning:
        per = 64 // bits
        return ((longs[i // per] >> (i % per * bits).astype(np.uint64)) & mask).astype(np.int32)
    at = i * bits
    word, shift = at >> 6, (at & 63).astype(np.uint64)
    lo = longs[word] >> shift
    high = longs[np.minimum(word + 1, len(longs) - 1)]
    # A shift by 64 is undefined, so do it in two steps.
    hi = (high << (np.uint64(63) - shift)) << np.uint64(1)
    return ((lo | hi) & mask).astype(np.int32)


def unpack_palette(data, size, count, min_bits):
    """Indices for a paletted container, tolerating unusual bit widths."""
    if data is None or len(data) == 0 or size <= 1:
        return np.zeros(count, np.int32)
    expected = max(min_bits, (size - 1).bit_length())
    for bits in [expected] + [b for b in range(expected, 33) if b != expected]:
        if len(data) == -(-count // (64 // bits)):
            idx = unpack(data, bits, count, False)
            break
        if len(data) == -(-count * bits // 64):
            idx = unpack(data, bits, count, True)
            break
    else:
        raise WorldError("block data has an unknown size")
    idx[idx >= size] = 0
    return idx


def parse_state(entry):
    """One palette entry -> (name, ((prop, value), ...)).

    Up to 26.2: {"Name": ..., "Properties": {...}}
    From 26.3:  "name", or {"id": ..., "properties": {...}}
    """
    if isinstance(entry, str):
        name, _, rest = entry.partition("[")
        props = dict(p.split("=", 1) for p in rest.rstrip("]").split(",") if "=" in p)
    else:
        name = entry.get("Name") or entry.get("id") or entry.get("name") or "minecraft:air"
        props = entry.get("Properties") or entry.get("properties") or {}
    return with_ns(name), tuple(sorted((k, str(v)) for k, v in props.items()))


class Registry:
    """Gives every distinct block state a small integer. 0 is always air."""

    def __init__(self):
        self.states = [("minecraft:air", ())]
        self.index = {self.states[0]: 0}

    def add(self, state):
        if state[0] in AIR:
            return 0
        i = self.index.get(state)
        if i is None:
            i = self.index[state] = len(self.states)
            self.states.append(state)
        return i


class Chunk:
    __slots__ = ("sections", "biomes", "light")

    def __init__(self):
        self.sections = {}  # section y -> int or int32[4096], ordered y, z, x
        self.biomes = {}    # section y -> int or int32[64], ordered y, z, x
        self.light = {}     # section y -> (block light, sky light), 2048 bytes each or None


class Dimension:
    def __init__(self, world, key, folder):
        self.world = world
        self.key = key
        self.folder = folder
        self._cache = OrderedDict()
        self._files = {}

    def regions(self):
        out = []
        for f in os.listdir(self.folder):
            m = REGION_RE.match(f)
            if m and os.path.getsize(os.path.join(self.folder, f)) >= 8192:
                out.append((int(m[1]), int(m[2])))
        return sorted(out)

    def close(self):
        for f in self._files.values():
            if f:
                f.close()
        self._files.clear()
        self._cache.clear()

    def _region(self, rx, rz):
        if (rx, rz) not in self._files:
            path = os.path.join(self.folder, f"r.{rx}.{rz}.mca")
            ok = os.path.isfile(path) and os.path.getsize(path) >= 8192
            self._files[rx, rz] = open(path, "rb") if ok else None
        return self._files[rx, rz]

    def raw_chunk(self, cx, cz):
        """Parsed NBT of a chunk, or None if it was never generated."""
        f = self._region(cx >> 5, cz >> 5)
        if f is None:
            return None
        f.seek(((cx & 31) + (cz & 31) * 32) * 4)
        loc = int.from_bytes(f.read(4), "big")
        if loc >> 8 == 0:
            return None
        f.seek((loc >> 8) * 4096)
        head = f.read(5)
        if len(head) < 5:
            raise WorldError("chunk points past the end of its region file")
        length, kind = struct.unpack(">IB", head)
        if kind & 128:
            with open(os.path.join(self.folder, f"c.{cx}.{cz}.mcc"), "rb") as ext:
                data = ext.read()
            kind &= 127
        else:
            data = f.read(length - 1)
        if kind == 1:
            data = gzip.decompress(data)
        elif kind == 2:
            data = zlib.decompress(data)
        elif kind == 4:
            data = lz4_blocks(data)
        elif kind != 3:
            raise WorldError(f"unsupported chunk compression ({kind})")
        return nbt.parse(data)

    def chunk(self, cx, cz):
        """Decoded chunk or None. Problems are recorded in world.problems."""
        key = cx, cz
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        try:
            raw = self.raw_chunk(cx, cz)
            out = None if raw is None else self._decode(raw)
        except Exception as e:  # one bad chunk must not stop the import
            self.world.problems[f"chunk unreadable ({type(e).__name__}: {e})"] += 1
            out = None
        self._cache[key] = out
        while len(self._cache) > 600:
            self._cache.popitem(last=False)
        return out

    def _decode(self, raw):
        level = raw.get("Level", raw)
        status = str(level.get("Status", "full")).split(":")[-1]
        if status in UNFINISHED:
            return None
        out = Chunk()
        sections = level.get("sections")
        if sections is None:
            sections = level.get("Sections") or []
        for s in sections:
            y = s.get("Y")
            if y is None:
                continue
            try:
                self._section(out, y, s)
            except Exception as e:
                self.world.problems[f"16x16x16 section unreadable ({type(e).__name__}: {e})"] += 1
            light = [v if v is not None and len(v) == 2048 else None for v in (s.get("BlockLight"), s.get("SkyLight"))]
            if any(v is not None for v in light):
                out.light[y] = light
        entities = level.get("block_entities")
        if entities is None:
            entities = level.get("TileEntities") or []
        for e in entities:
            try:
                self._entity(out, e, raw.get("DataVersion", 0))
            except Exception as err:
                self.world.problems[f"block entity unreadable ({type(err).__name__}: {err})"] += 1
        return out

    def _entity(self, out, entity, data_version):
        """Give a painted banner, a pot with sherds or a written sign its own block state."""
        found = read_entity(entity, data_version)
        if not found:
            return
        ending, prop, value = found
        x, y, z = entity["x"], entity["y"], entity["z"]
        section = out.sections.get(y >> 4)
        if section is None:
            return
        at = (y & 15) << 8 | (z & 15) << 4 | (x & 15)
        name, props = self.world.registry.states[section if isinstance(section, int) else section[at]]
        if name.endswith(ending):
            if isinstance(section, int):
                section = out.sections[y >> 4] = np.full(4096, section, np.int32)
            section[at] = self.world.registry.add((name, props + ((prop, value),)))

    def _section(self, out, y, s):
        reg = self.world.registry
        states = s.get("block_states")
        if states is not None:
            palette, data = states.get("palette"), states.get("data")
        else:
            palette, data = s.get("Palette"), s.get("BlockStates")
            if palette is None and "Blocks" in s:
                raise WorldError("world is from before Minecraft 1.13; open it once in a newer version")
        if palette:
            ids = np.array([reg.add(parse_state(e)) for e in palette], np.int32)
            if not ids.any():
                pass
            elif len(ids) == 1:
                out.sections[y] = int(ids[0])
            else:
                out.sections[y] = ids[unpack_palette(data, len(ids), 4096, 4)]
        biomes = s.get("biomes")
        if biomes and biomes.get("palette"):
            names = [b if isinstance(b, str) else b.get("id", "minecraft:plains") for b in biomes["palette"]]
            ids = np.array([self.world.biome_id(with_ns(n)) for n in names], np.int32)
            out.biomes[y] = int(ids[0]) if len(ids) == 1 else ids[unpack_palette(biomes.get("data"), len(ids), 64, 1)]


class World:
    def __init__(self, path):
        path = os.path.abspath(path)
        if os.path.isfile(path):
            path = os.path.dirname(path)
        # Accept a folder picked from inside the save.
        while not os.path.isfile(os.path.join(path, "level.dat")):
            parent = os.path.dirname(path)
            if parent == path:
                raise WorldError("No level.dat found. Pick a world folder (the one that contains level.dat).")
            path = parent
        self.path = path
        self.problems = Counter()
        self.registry = Registry()
        self.biomes = ["minecraft:plains"]
        self._biome_index = {"minecraft:plains": 0}
        self.level = {}
        for name in ("level.dat", "level.dat_old"):
            try:
                root = nbt.load(os.path.join(path, name))
                self.level = root.get("Data", root)
                break
            except Exception as e:
                self.problems[f"{name} unreadable ({e})"] += 1
        self.dimensions = self._find_dimensions()
        if not self.dimensions:
            raise WorldError("This world has no region files, so there is nothing to import.")

    def biome_id(self, name):
        i = self._biome_index.get(name)
        if i is None:
            i = self._biome_index[name] = len(self.biomes)
            self.biomes.append(name)
        return i

    @property
    def name(self):
        return str(self.level.get("LevelName") or os.path.basename(self.path))

    @property
    def version(self):
        v = self.level.get("Version")
        return str(v.get("Name", "")) if isinstance(v, dict) else ""

    def _find_dimensions(self):
        found = {}

        def add(key, folder):
            if key not in found and os.path.isdir(folder):
                d = Dimension(self, key, folder)
                if d.regions():
                    found[key] = d

        # 26.x keeps every dimension here; older versions only modded ones.
        base = os.path.join(self.path, "dimensions")
        for root, dirs, _ in os.walk(base):
            if "region" in dirs:
                parts = os.path.relpath(root, base).split(os.sep)
                if len(parts) >= 2:
                    add(parts[0] + ":" + "/".join(parts[1:]), os.path.join(root, "region"))
                dirs[:] = [d for d in dirs if d not in ("region", "entities", "poi", "data")]
        add("minecraft:overworld", os.path.join(self.path, "region"))
        add("minecraft:the_nether", os.path.join(self.path, "DIM-1", "region"))
        add("minecraft:the_end", os.path.join(self.path, "DIM1", "region"))
        # Old Forge style: DIM<number> or a folder named by the mod.
        for d in sorted(os.listdir(self.path)):
            if d not in ("DIM-1", "DIM1", "dimensions", "region"):
                add("folder:" + d, os.path.join(self.path, d, "region"))
        order = {"minecraft:overworld": 0, "minecraft:the_nether": 1, "minecraft:the_end": 2}
        return {k: found[k] for k in sorted(found, key=lambda k: (order.get(k, 3), k))}

    def ticks(self):
        """Age of the world's day in ticks, all days counted. Midnight of the first day is 18000."""
        try:
            clocks = nbt.load(os.path.join(self.path, "data", "minecraft", "world_clocks.dat")).get("data") or {}
            return max(0, int(clocks["minecraft:overworld"]["total_ticks"]))
        except Exception:       # up to 1.21 the time is in level.dat
            return max(0, int(self.level.get("DayTime", self.level.get("Time", 1000))))

    def spawn(self):
        s = self.level.get("spawn")
        if isinstance(s, dict) and s.get("pos") is not None and len(s["pos"]) == 3:
            return tuple(int(v) for v in s["pos"])
        return tuple(int(self.level.get(k, d)) for k, d in (("SpawnX", 0), ("SpawnY", 64), ("SpawnZ", 0)))

    def player(self):
        """(x, y, z, dimension) of the last player, or None."""
        data = self.level.get("Player")
        if not isinstance(data, dict):
            files = []
            for sub in (("players", "data"), ("playerdata",)):
                folder = os.path.join(self.path, *sub)
                if os.path.isdir(folder):
                    files += [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".dat")]
            if not files:
                return None
            try:
                data = nbt.load(max(files, key=os.path.getmtime))
            except Exception:
                return None
        pos = data.get("Pos")
        if not pos or len(pos) != 3:
            return None
        dim = data.get("Dimension", "minecraft:overworld")
        dim = {0: "minecraft:overworld", -1: "minecraft:the_nether", 1: "minecraft:the_end"}.get(dim, dim)
        return int(pos[0] // 1), int(pos[1] // 1), int(pos[2] // 1), str(dim)

    def close(self):
        for d in self.dimensions.values():
            d.close()
