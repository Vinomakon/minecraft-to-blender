"""Small worlds for trying out the importer. They are built here by code and hold nothing from the game.

They lie in the app's own data folder, never in a launcher's saves, and are listed under "Test worlds".
"""
import gzip
import json
import os
import re
import struct
import zipfile
import zlib

import numpy as np

from . import light

BUILD = 1                   # raise it when a world changes, so that it is built again
LAUNCHER = "Test worlds"
PREFIX = "Chunkport - "
OLD_NAME = "MC to Blender"      # up to version 0.7.2
AGE = 1321617600            # 18 November 2011, the release of Minecraft: old enough to stay below real worlds
DYES = ("white light_gray gray black brown red orange yellow lime green cyan light_blue blue purple magenta pink").split()
FLOOR = 63
SIZE = "size.json"


# -- writing saves ------------------------------------------------------------------------------------------


class Tagged:
    """A number of a certain kind: 'b' byte, 'q' long."""

    def __init__(self, kind, value):
        self.kind, self.value = kind, value


def _tag(v):
    if isinstance(v, Tagged):
        return {"b": 1, "q": 4}[v.kind], struct.pack(">" + v.kind, v.value)
    if isinstance(v, int):
        return 3, struct.pack(">i", v)
    if isinstance(v, str):
        b = v.encode()
        return 8, struct.pack(">H", len(b)) + b
    if isinstance(v, np.ndarray):
        if v.dtype == np.uint8:
            return 7, struct.pack(">i", len(v)) + v.tobytes()
        return 12, struct.pack(">i", len(v)) + v.astype(">u8").tobytes()
    if isinstance(v, dict):
        return 10, b"".join(bytes([_tag(x)[0]]) + _tag(k)[1] + _tag(x)[1] for k, x in v.items()) + b"\0"
    items = [_tag(x) for x in v]
    return 9, bytes([items[0][0] if items else 0]) + struct.pack(">i", len(items)) + b"".join(b for _, b in items)


def _nbt(root):
    return b"\x0a\0\0" + _tag(root)[1]


def _pack(index, least):
    """(palette, packed data or None) of an array of numbers."""
    palette, index = np.unique(index, return_inverse=True)
    if len(palette) == 1:
        return palette, None
    bits = max(least, int(len(palette) - 1).bit_length())
    per = 64 // bits
    rows = np.zeros((-(-index.size // per), per), np.uint64)
    rows.reshape(-1)[:index.size] = index.reshape(-1)
    return palette, np.bitwise_or.reduce(rows << (np.arange(per, dtype=np.uint64) * np.uint64(bits)), axis=1)


class Builder:
    """A box of blocks from x, z = 0 on, `LOW` to `LOW` + 64 high."""
    LOW = 32

    def __init__(self, width, length, biome="plains", ground="grass_block"):
        self.width, self.length = -(-width // 16) * 16, -(-length // 16) * 16
        self.states, self.index = [("minecraft:air", ())], {("minecraft:air", ()): 0}
        self.blocks = np.zeros((64, self.length, self.width), np.int32)
        self.biome_names = [biome]
        self.biomes = np.zeros((self.length // 4, self.width // 4), np.int32)
        self.entities = []
        if ground:
            self.fill((0, FLOOR - 7, 0), (width - 1, FLOOR - 4, length - 1), "stone")
            self.fill((0, FLOOR - 3, 0), (width - 1, FLOOR - 1, length - 1), "dirt")
            self.fill((0, FLOOR, 0), (width - 1, FLOOR, length - 1), ground)

    def state(self, name, props):
        key = "minecraft:" + name, tuple(sorted((k.rstrip("_"), str(v).lower()) for k, v in props.items()))
        if key not in self.index:
            self.index[key] = len(self.states)
            self.states.append(key)
        return self.index[key]

    def put(self, x, y, z, name, **props):
        self.blocks[y - self.LOW, z, x] = self.state(name, props)

    def fill(self, low, high, name, **props):
        (x0, y0, z0), (x1, y1, z1) = low, high
        self.blocks[y0 - self.LOW:y1 - self.LOW + 1, z0:z1 + 1, x0:x1 + 1] = self.state(name, props)

    def biome(self, x0, x1, name):
        if name not in self.biome_names:
            self.biome_names.append(name)
        self.biomes[:, x0 // 4:-(-x1 // 4)] = self.biome_names.index(name)

    def sign(self, x, y, z, text, wood="oak", colour="black", glowing=False, **props):
        """Text with | between the lines. The sign faces south."""
        if "facing" in props:       # on the wall behind it
            wood += "_wall"
        self.put(x, y, z, wood + "_sign", **(props or {"rotation": 0}))
        lines = (text.split("|") + [""] * 4)[:4]
        self.entities.append({"id": "minecraft:sign", "x": x, "y": y, "z": z, "front_text": {
            "messages": lines, "color": colour, "has_glowing_text": Tagged("b", glowing)}})

    def tall(self, x, y, z, name, **props):
        self.put(x, y, z, name, half="lower", **props)
        self.put(x, y + 1, z, name, half="upper", **props)

    def connect(self):
        """Fences, panes and walls join what is next to them."""
        def kind(state):
            name = state[0]
            for ending in ("_fence", "_wall", "_pane", "_bars"):
                if name.endswith(ending):
                    return "pane" if ending in ("_pane", "_bars") else ending
            return ""
        kinds = np.array([kind(s) for s in self.states])
        solid = np.array([self._opaque(s[0]) for s in self.states])
        for y, z, x in np.argwhere(kinds[self.blocks] != "").tolist():
            name, props = self.states[self.blocks[y, z, x]]
            wall = kinds[self.blocks[y, z, x]] == "_wall"
            sides = {}
            for side, dx, dz in (("north", 0, -1), ("south", 0, 1), ("west", -1, 0), ("east", 1, 0)):
                a, b = x + dx, z + dz
                other = self.blocks[y, b, a] if 0 <= a < self.width and 0 <= b < self.length else 0
                joined = bool(solid[other] or kinds[other] == kinds[self.blocks[y, z, x]])
                sides[side] = ("low" if joined else "none") if wall else joined
            if wall:
                on = [s for s in sides if sides[s] == "low"]
                sides["up"] = sorted(on) not in (["north", "south"], ["east", "west"])
            now = self.state(name.split(":")[1], {**dict(props), **sides})
            if now >= len(kinds):           # joined states are new, but of the same kind
                kinds = np.append(kinds, kind(self.states[now]))
                solid = np.append(solid, False)
            self.blocks[y, z, x] = now

    @staticmethod
    def _opaque(name):
        return bool(re.search(r"(:|_)(stone|dirt|sand|planks|log|grass_block|bricks|concrete|terracotta|wool|glowstone|"
                              r"sea_lantern|shroomlight|froglight|lamp|furnace|smooth_stone|obsidian|magma_block|bulb|"
                              r"mud|quartz_block|jack_o_lantern|deepslate|amethyst_block)$", name))

    def _light(self):
        """(from blocks, from the sky): levels that get one weaker with every block, as in the game."""
        solid = np.array([self._opaque(s[0]) for s in self.states])[self.blocks]
        dim = np.array([s[0].endswith(("leaves", ":water")) for s in self.states])[self.blocks]
        emits = np.array([max(0, light.emission(n, dict(p))) for n, p in self.states], np.int8)[self.blocks]
        shut = np.maximum.accumulate((solid | dim)[::-1], axis=0)[::-1]
        out = []
        for start in (emits, np.where(shut, 0, 15).astype(np.int8)):
            level = np.pad(start, 1)
            for _ in range(15):
                near = np.maximum.reduce([np.roll(level, s, a) for a in range(3) for s in (1, -1)]) - 1
                near = np.where(solid, 0, near[1:-1, 1:-1, 1:-1])
                new = np.maximum(start, near)
                if np.array_equal(new, level[1:-1, 1:-1, 1:-1]):
                    break
                level[1:-1, 1:-1, 1:-1] = new
            out.append(level[1:-1, 1:-1, 1:-1].astype(np.uint8))
        return out

    def save(self, folder, title, version, spawn, ticks):
        region = os.path.join(folder, "region")
        os.makedirs(region, exist_ok=True)
        self.connect()
        lights = self._light()
        head, body = bytearray(8192), bytearray()
        for cz in range(self.length // 16):
            for cx in range(self.width // 16):
                raw = zlib.compress(_nbt(self._chunk(cx, cz, lights)), 1)
                blob = struct.pack(">IB", len(raw) + 1, 2) + raw
                blob += b"\0" * (-len(blob) % 4096)
                at = 4 * (cz * 32 + cx)
                head[at:at + 4] = (2 + len(body) // 4096 << 8 | len(blob) // 4096).to_bytes(4, "big")
                body += blob
        _write(os.path.join(region, "r.0.0.mca"), bytes(head + body))
        x, y, z = spawn
        _write(os.path.join(folder, "level.dat"), gzip.compress(_nbt({"Data": {
            "LevelName": title, "Version": {"Name": version}, "SpawnX": x, "SpawnY": y, "SpawnZ": z,
            "DayTime": Tagged("q", ticks)}})))
        os.utime(os.path.join(folder, "level.dat"), (AGE, AGE))

    def _chunk(self, cx, cz, lights):
        sections = []
        x, z = cx * 16, cz * 16
        for i in range(4):
            box = slice(i * 16, i * 16 + 16), slice(z, z + 16), slice(x, x + 16)
            palette, data = _pack(self.blocks[box], 4)
            names = [{"Name": n, **({"Properties": dict(p)} if p else {})} for n, p in (self.states[s] for s in palette)]
            section = {"Y": Tagged("b", i + self.LOW // 16),
                       "block_states": {"palette": names, **({} if data is None else {"data": data})}}
            floor = np.broadcast_to(self.biomes[z // 4:z // 4 + 4, x // 4:x // 4 + 4], (4, 4, 4))
            palette, data = _pack(floor, 1)
            section["biomes"] = {"palette": ["minecraft:" + self.biome_names[b] for b in palette],
                                 **({} if data is None else {"data": data})}
            for key, levels in zip(("BlockLight", "SkyLight"), lights):
                v = levels[box].reshape(-1)
                section[key] = (v[0::2] | v[1::2] << 4).astype(np.uint8)
            sections.append(section)
        here = [e for e in self.entities if e["x"] >> 4 == cx and e["z"] >> 4 == cz]
        return {"DataVersion": 4671, "Status": "minecraft:full", "xPos": cx, "zPos": cz, "sections": sections,
                "block_entities": here}


def _write(path, data):
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)


# -- the worlds ------------------------------------------------------------------------------------------------


def lighting(_):
    w, y = Builder(64, 64), FLOOR + 1
    # A hut, a camp, a pond and lava, all close together
    w.fill((4, y, 4), (10, y + 3, 9), "oak_planks")
    w.fill((5, y, 5), (9, y + 3, 8), "air")
    w.fill((4, y + 4, 4), (10, y + 4, 9), "spruce_planks")
    w.fill((7, y, 9), (7, y + 1, 9), "air")
    for x, z in ((5, 9), (9, 9), (10, 6), (4, 6)):
        w.put(x, y + 1, z, "glass")
    w.put(7, y + 3, 6, "lantern", hanging=True)
    w.put(5, y, 5, "furnace", facing="south", lit=True)
    w.put(6, y + 2, 10, "wall_torch", facing="south")
    w.put(8, y + 2, 10, "wall_torch", facing="south")
    w.fill((14, FLOOR, 5), (17, FLOOR, 8), "lava", level=0)
    w.fill((13, FLOOR, 12), (18, FLOOR, 17), "water", level=0)
    w.fill((13, FLOOR - 1, 12), (18, FLOOR - 1, 17), "sand")
    w.put(15, FLOOR - 1, 14, "sea_lantern")
    w.put(17, FLOOR, 16, "sea_pickle", pickles=4, waterlogged=True)
    w.put(12, y, 15, "soul_torch")
    w.put(5, y, 14, "torch")
    w.put(8, y, 16, "campfire", lit=True)
    w.put(11, y, 12, "cobblestone_wall")
    w.put(11, y + 1, 12, "glowstone")
    w.put(4, y, 17, "jack_o_lantern", facing="south")
    w.put(12, y, 10, "redstone_torch", lit=True)
    w.put(7, y, 12, "poppy")
    for x, z in ((9, 13), (6, 15), (20, 11), (22, 16)):
        w.put(x, y, z, "short_grass")
    for x, z in ((16, 10), (26, 6), (24, 18), (56, 8), (50, 16)):       # trees on the open ground
        w.fill((x - 2, y + 3, z - 2), (x + 2, y + 4, z + 2), "oak_leaves", persistent=True)
        w.fill((x - 1, y + 5, z - 1), (x + 1, y + 5, z + 1), "oak_leaves", persistent=True)
        w.fill((x, y, z), (x, y + 4, z), "oak_log", axis="y")
    # Every strength and colour, each on a block of its own
    sources = [
        ("glowstone", {}, "15"), ("sea_lantern", {}, "15"), ("shroomlight", {}, "15"), ("ochre_froglight", {}, "15"),
        ("verdant_froglight", {}, "15"), ("pearlescent_froglight", {}, "15"), ("redstone_lamp", {"lit": True}, "15"),
        ("beacon", {}, "15"), ("lantern", {}, "15"), ("torch", {}, "14"), ("end_rod", {}, "14"),
        ("respawn_anchor", {"charges": 4}, "15"), ("candle", {"candles": 4, "lit": True}, "12"),
        ("candle", {"candles": 1, "lit": True}, "3"),
        ("copper_bulb", {"lit": True}, "15"), ("exposed_copper_bulb", {"lit": True}, "12"),
        ("weathered_copper_bulb", {"lit": True}, "8"), ("oxidized_copper_bulb", {"lit": True}, "4"),
        ("crying_obsidian", {}, "10"), ("soul_lantern", {}, "10"), ("soul_campfire", {"lit": True}, "10"),
        ("redstone_ore", {"lit": True}, "9"), ("ender_chest", {"facing": "south"}, "7"), ("enchanting_table", {}, "7"),
        ("redstone_torch", {"lit": True}, "7"), ("amethyst_cluster", {}, "5"), ("magma_block", {}, "3"),
        ("brewing_stand", {}, "1")]
    for i, (name, props, level) in enumerate(sources):
        x, z = 4 + 4 * (i % 14), 25 + 7 * (i // 14)
        w.put(x, y, z, "smooth_stone")
        w.put(x, y + 1, z, name, **props)
        w.sign(x, y, z + 1, name.replace("_", "|") + "|" + level, "birch", facing="south")
    # A dark hall: eight rooms with one kind of light each, open to the south by a door
    w.fill((3, y, 41), (43, y + 5, 51), "stone_bricks")
    w.fill((3, FLOOR, 41), (43, FLOOR, 52), "smooth_stone")
    rooms = [("torch", {}), ("soul_torch", {}), ("redstone_torch", {"lit": True}), ("", {}), ("candle", {"candles": 2, "lit": True}),
             ("sea_lantern", {}), ("cave", {}), ("nether_portal", {"axis": "x"})]
    for i, (name, props) in enumerate(rooms):
        x = 4 + 5 * i
        w.fill((x, y, 42), (x + 3, y + 4, 50), "air")
        w.fill((x + 1, y, 51), (x + 2, y + 2, 51), "air")
        w.sign(x + 1, y + 3, 52, (name or "no light").replace("_", "|"), facing="south")
        if name == "cave":
            w.fill((x, y - 1, 42), (x + 3, y - 1, 44), "lava", level=0)
            w.fill((x, y + 1, 46), (x, y + 2, 47), "glow_lichen", west=True)
            for dz in (45, 47, 49):
                w.put(x + 2, y + 4, dz, "cave_vines_plant", berries=True)
                w.put(x + 2, y + 3, dz, "cave_vines", berries=dz != 47)
            w.put(x + 3, y, 48, "amethyst_cluster", facing="up")
        elif name == "nether_portal":
            w.fill((x, y, 45), (x + 3, y + 4, 45), "obsidian")
            w.fill((x + 1, y + 1, 45), (x + 2, y + 3, 45), name, **props)
        elif name:
            w.put(x + 1, y, 45, name, **props)
    # Falling water and lava into basins
    for x, name in ((48, "water"), (56, "lava")):
        w.fill((x, y, 42), (x + 5, y + 5, 44), "stone")
        w.fill((x, y, 45), (x + 5, y, 50), "stone_bricks")
        w.fill((x + 1, y, 45), (x + 4, y, 49), name, level=0)
        w.fill((x + 2, y + 1, 45), (x + 3, y + 5, 45), name, level=8)
        w.fill((x + 2, y + 5, 44), (x + 3, y + 5, 44), name, level=0)
    return w, (12, y, 14), 12000


BIOMES = ("plains snowy_plains taiga birch_forest forest dark_forest swamp mangrove_swamp jungle savanna desert badlands "
          "cherry_grove meadow warm_ocean pale_garden").split()


def tints(_):
    w, y = Builder(12 * len(BIOMES), 48), FLOOR + 1
    leaves = "oak spruce birch jungle acacia dark_oak mangrove azalea".split()
    for i, biome in enumerate(BIOMES):
        x = 12 * i
        w.biome(x, x + 12, biome)
        w.sign(x + 5, y, 44, biome.replace("_", "|"))
        for j, name in enumerate(("short_grass", "fern", "bush")):
            w.put(x + 2 + 3 * j, y, 40, name)
        w.tall(x + 2, y, 37, "tall_grass")
        w.tall(x + 5, y, 37, "large_fern")
        w.fill((x + 8, y, 37), (x + 8, y + 2, 37), "sugar_cane")
        w.put(x + 8, FLOOR, 36, "water", level=0)
        w.fill((x + 1, FLOOR, 28), (x + 10, FLOOR, 33), "water", level=0)       # the pond joins no other: edges stay clear
        w.fill((x + 1, FLOOR - 1, 28), (x + 10, FLOOR - 1, 33), "sand")
        w.put(x + 3, y, 31, "lily_pad")
        for j, kind in enumerate(leaves):
            at = x + 1 + 3 * (j % 4), y, 20 - 6 * (j // 4)
            w.fill(at, (at[0] + 1, y + 1, at[2] + 1), kind + "_leaves", persistent=True)
        w.fill((x + 2, y, 24), (x + 6, y + 2, 24), "stone")
        w.fill((x + 2, y, 25), (x + 6, y + 2, 25), "vine", north=True)
        w.put(x + 9, y, 24, "leaf_litter", segment_amount=4)
        w.put(x + 10, y, 24, "pink_petals", flower_amount=4)
    # The same everywhere: redstone at all 16 strengths, and stems of all ages
    w.fill((0, FLOOR, 0), (69, FLOOR, 9), "smooth_stone")
    w.sign(1, y, 6, "Redstone|0 to 15")
    for p in range(16):
        w.put(3 + 2 * p, y, 6, "redstone_wire", power=p, east="side", west="side", north="none", south="none")
    w.sign(37, y, 6, "Stems|age 0 to 7")
    for age in range(8):
        for z, name in ((6, "melon_stem"), (3, "pumpkin_stem")):
            w.put(39 + 2 * age, FLOOR, z, "farmland", moisture=7)
            w.put(39 + 2 * age, y, z, name, age=age)
    for x, name, props in ((58, "water_cauldron", {"level": 3}), (61, "attached_melon_stem", {"facing": "east"}),
                           (62, "melon", {}), (65, "flowering_azalea_leaves", {}), (67, "cherry_leaves", {})):
        w.put(x, y, 6, name, **props)
    return w, (96, y, 32), 6000


def colours(_):
    families = ["wool", "carpet", "concrete", "concrete_powder", "terracotta", "glazed_terracotta", "stained_glass",
                "stained_glass_pane", "shulker_box", "candle", "bed", "banner", "wall_banner", "sign"]
    w, y = Builder(56, 72, ground="smooth_stone"), FLOOR + 1
    for i, dye in enumerate(DYES):
        w.sign(6 + 3 * i, y, 68, dye.replace("_", "|"))
    for j, family in enumerate(families):
        z = 64 - 4 * j
        w.sign(2, y, z, family.replace("_", "|"))
        for i, dye in enumerate(DYES):
            x, name = 6 + 3 * i, f"{dye}_{family}"
            if family == "bed":
                w.put(x, y, z, name, part="foot", facing="north")
                w.put(x, y, z - 1, name, part="head", facing="north")
            elif family == "wall_banner":
                w.fill((x, y, z - 1), (x, y + 1, z - 1), "smooth_stone")
                w.put(x, y + 1, z, name, facing="south")
                other = DYES[(i + 5) % 16]
                w.entities.append({"id": "minecraft:banner", "x": x, "y": y + 1, "z": z, "patterns": [
                    {"pattern": "minecraft:" + p, "color": c} for p, c in (("stripe_center", other), ("border", "black"))]})
            elif family == "banner":
                w.put(x, y, z, name, rotation=0)
            elif family == "sign":
                w.sign(x, y, z, dye.replace("_", "|"), colour=dye)
                w.sign(x, y, z - 3, dye.replace("_", "|") + "|glowing", "dark_oak", colour=dye, glowing=True)
            elif family == "stained_glass_pane":
                w.fill((x, y, z), (x + 1, y, z), name)
            elif family == "candle":
                w.put(x, y, z, name, candles=1 + i % 4, lit=i % 2 == 0)
            elif family == "glazed_terracotta":
                w.put(x, y, z, name, facing="north")
            else:
                w.put(x, y, z, name)
    return w, (28, y, 36), 4000


def shapes(_):
    w, y = Builder(64, 80, ground="smooth_stone"), FLOOR + 1
    row = [76]

    def label(text):
        w.sign(1, y, row[0], text)
        row[0] -= 6
        return row[0] + 6
    z = label("Stairs")
    for i, shape in enumerate(("straight", "inner_left", "inner_right", "outer_left", "outer_right")):
        for j, half in enumerate(("bottom", "top")):
            w.put(4 + 3 * i + 16 * j, y, z, "oak_stairs", facing="north", shape=shape, half=half)
    for i, side in enumerate(("north", "east", "south", "west")):
        w.put(37 + 3 * i, y, z, "stone_brick_stairs", facing=side)
    z = label("Slabs")
    for i, name in enumerate(("oak", "stone", "sandstone", "quartz")):
        for j, kind in enumerate(("bottom", "top", "double")):
            w.put(4 + 3 * j + 11 * i, y, z, name + "_slab", type=kind)
    z = label("Fences|walls|panes|bars")
    for i, name in enumerate(("oak_fence", "cobblestone_wall", "glass_pane", "iron_bars", "nether_brick_fence")):
        x = 4 + 11 * i                              # an end, a corner, a crossing and a single post
        w.fill((x, y, z), (x + 5, y, z), name)
        w.fill((x + 5, y, z - 2), (x + 5, y, z), name)
        w.put(x + 2, y, z - 1, name)
        w.put(x + 7, y, z, name)
    w.fill((15, y + 1, z), (18, y + 1, z), "cobblestone_wall")
    z = label("Doors")
    for i, name in enumerate(("oak", "iron", "crimson", "copper")):
        for j, (hinge, is_open) in enumerate((("left", False), ("right", False), ("left", True))):
            w.tall(4 + 3 * j + 11 * i, y, z, name + "_door", facing="north", hinge=hinge, open=is_open)
    z = label("Trapdoors|gates")
    for i, (half, is_open) in enumerate((("bottom", False), ("top", False), ("bottom", True), ("top", True))):
        w.put(4 + 3 * i, y, z, "spruce_trapdoor", facing="north", half=half, open=is_open)
        w.put(17 + 3 * i, y, z, "oak_fence_gate", facing="south", open=is_open, in_wall=half == "top")
    for i, face in enumerate(("floor", "wall", "ceiling")):
        w.put(31 + 3 * i, y, z, "lever", face=face, facing="south", powered=i == 1)
        w.put(41 + 3 * i, y, z, "stone_button", face=face, facing="south")
    z = label("Chests|beds")
    w.put(4, y, z, "chest", facing="south")
    w.put(7, y, z, "chest", facing="south", type="right")
    w.put(8, y, z, "chest", facing="south", type="left")
    w.put(11, y, z, "trapped_chest", facing="south")
    w.put(14, y, z, "ender_chest", facing="south")
    w.put(17, y, z, "barrel", facing="up")
    for i, side in enumerate(("north", "east", "south", "west")):
        dx, dz = {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}[side]
        w.put(22 + 4 * i, y, z, "red_bed", part="foot", facing=side)
        w.put(22 + 4 * i + dx, y, z + dz, "red_bed", part="head", facing=side)
    z = label("Heads")
    for i, name in enumerate(("skeleton_skull", "wither_skeleton_skull", "zombie_head", "creeper_head", "piglin_head",
                              "dragon_head", "player_head")):
        w.put(4 + 3 * i, y, z, name, rotation=0)
        w.put(26 + 3 * i, y, z - 1, "smooth_stone")
        w.put(26 + 3 * i, y, z, name.replace("_skull", "_wall_skull").replace("_head", "_wall_head"), facing="south")
    z = label("Pots")
    for i, name in enumerate(("flower_pot potted_poppy potted_oak_sapling potted_cactus potted_fern potted_bamboo "
                              "potted_azalea_bush potted_red_mushroom").split()):
        w.put(4 + 3 * i, y, z, name)
    w.put(30, y, z, "decorated_pot", facing="south")
    w.put(33, y, z, "decorated_pot", facing="south")
    w.entities.append({"id": "minecraft:decorated_pot", "x": 33, "y": y, "z": z, "sherds": [
        "minecraft:" + s for s in ("heart_pottery_sherd", "arms_up_pottery_sherd", "skull_pottery_sherd", "prize_pottery_sherd")]})
    z = label("Signs")
    for i, wood in enumerate("oak spruce birch jungle acacia dark_oak mangrove cherry bamboo crimson warped".split()):
        w.sign(4 + 3 * i, y, z, wood.replace("_", "|"), wood)
        w.sign(4 + 3 * i, y + 2, z, "hanging", wood + "_hanging", rotation=0, attached=False)
        w.put(4 + 3 * i, y + 3, z, "smooth_stone")
    z = label("Under water")
    w.fill((3, y, z - 1), (40, y + 1, z + 1), "glass")
    w.fill((4, y, z), (39, y, z), "water", level=0)
    w.fill((4, y + 1, z), (39, y + 1, z), "air")
    for i, (name, props) in enumerate((("oak_stairs", {"facing": "north"}), ("stone_slab", {"type": "bottom"}),
                                       ("oak_fence", {}), ("ladder", {"facing": "south"}), ("lantern", {}),
                                       ("chest", {"facing": "south"}), ("sea_pickle", {"pickles": 3}), ("oak_trapdoor", {}),
                                       ("tube_coral", {}), ("brain_coral_fan", {}), ("scaffolding", {"distance": 0}))):
        w.put(5 + 3 * i, y, z, name, waterlogged=True, **props)
    z = label("Rails|redstone")
    for i, shape in enumerate(("east_west", "south_east", "north_west", "ascending_east")):
        w.put(4 + 3 * i, y, z, "rail", shape=shape)
    for i, (name, props) in enumerate((("powered_rail", {"powered": True}), ("repeater", {"delay": 3, "facing": "south"}),
                                       ("comparator", {"facing": "south"}), ("piston", {"facing": "up", "extended": True}),
                                       ("observer", {"facing": "south"}), ("hopper", {}), ("tripwire_hook", {"facing": "south"}),
                                       ("redstone_wire", {"north": "side", "east": "side", "power": 15}))):
        w.put(17 + 3 * i, y, z, name, **props)
    w.put(26, y + 1, z, "piston_head", facing="up")
    z = label("Others")
    for i, (name, props) in enumerate((
            ("bell", {"attachment": "floor"}), ("lectern", {"facing": "south"}), ("grindstone", {"face": "floor"}),
            ("stonecutter", {}), ("cake", {"bites": 3}), ("end_portal_frame", {"eye": True}),
            ("conduit", {"waterlogged": False}),
            ("anvil", {}), ("snow", {"layers": 4}), ("cobweb", {}), ("pointed_dripstone", {"vertical_direction": "up"}),
            ("bamboo", {"leaves": "large"}), ("chorus_plant", {"up": True, "east": True}), ("dragon_egg", {}),
            ("turtle_egg", {"eggs": 4}), ("campfire", {"lit": False}), ("composter", {"level": 5}), ("honey_block", {}))):
        w.put(4 + 3 * i, y, z, name, **props)
    return w, (30, y, 42), 4000


NOT_ALONE = {"air", "cave_air", "void_air", "moving_piston", "structure_void", "barrier", "light", "bubble_column"}


def all_blocks(jar):
    with zipfile.ZipFile(jar) as z:
        found = {}
        for name in z.namelist():
            m = re.fullmatch(r"assets/minecraft/blockstates/(\w+)\.json", name)
            if m and m[1] not in NOT_ALONE and not m[1].endswith("item_frame"):
                found[m[1]] = z.read(name).decode("utf-8", "replace")
    names = sorted(found)
    across = 40
    rows = -(-len(names) // across)
    w, y = Builder(2 * across + 8, 3 * rows + 8, ground="smooth_stone"), FLOOR + 1
    for i, name in enumerate(names):
        x, z = 6 + 2 * (i % across), 3 * rows - 3 * (i // across) + 2
        if i % across == 0:
            w.sign(2, y, z, f"{name.replace('_', ' ')[:15]}|to|{names[min(i + across, len(names)) - 1].replace('_', ' ')[:15]}")
        text = found[name]
        if "half=upper" in text:
            w.tall(x, y, z, name)
        elif name.endswith("_bed"):
            w.put(x, y, z, name, part="foot", facing="north")
            w.put(x, y, z - 1, name, part="head", facing="north")
        else:
            props = {"waterlogged": False} if "coral" in name or name in ("conduit", "sea_pickle") else {}
            if name.endswith(("_wall_sign", "_wall_hanging_sign", "_wall_banner", "_wall_head", "_wall_skull", "wall_torch",
                              "chest", "furnace", "smoker")):
                props["facing"] = "south"
            elif name in ("vine", "glow_lichen", "sculk_vein", "resin_clump"):
                props["north"] = True
            elif name == "water" or name == "lava":
                props["level"] = 0
            w.put(x, y, z, name, **props)
    return w, (44, y, 3 * rows // 2), 6000


WORLDS = (("Lighting Test", lighting), ("Biome Tint Test", tints), ("Colour Test", colours), ("Shape Test", shapes),
          ("All Blocks Test", all_blocks))


def size(world):
    """(width, length) of a test world, to show all of it at once. None for any other world."""
    try:
        with open(os.path.join(world, SIZE), encoding="utf-8") as f:
            width, length = json.load(f)
        return int(width), int(length)
    except (OSError, ValueError, TypeError):
        return None


def make(root, version="", jar=""):
    """Build the worlds that are missing or old. Returns the folders of all worlds."""
    out = []
    for name, build in WORLDS:
        folder = os.path.join(root, PREFIX + name)
        old = os.path.join(root, f"{OLD_NAME} - {name}")
        if os.path.isdir(old) and not os.path.exists(folder):
            os.rename(old, folder)
        stamp = {"build": BUILD, "version": version}
        note = os.path.join(folder, "made by Chunkport.json")
        try:
            with open(note, encoding="utf-8") as f:
                fresh = json.load(f) == stamp and os.path.isfile(os.path.join(folder, "level.dat"))
        except (OSError, ValueError):
            fresh = False
        if not fresh:
            if build is all_blocks and not jar:
                continue
            world, spawn, ticks = build(jar)
            world.save(folder, name, version, spawn, ticks)
            _write(os.path.join(folder, SIZE), json.dumps([world.width, world.length]).encode())
            _write(note, json.dumps(stamp).encode())
        out.append(folder)
    return out
