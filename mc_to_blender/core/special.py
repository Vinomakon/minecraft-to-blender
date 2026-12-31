"""Shapes that the game builds in code instead of loading from a model file.

Sizes, offsets and texture positions are the game's own (Minecraft 26.3; for
beds and signs, which have model files since then, 1.21.9 and 1.21.11).
"""
import json
import math
import re
import zlib

import numpy as np

from .bake import DOWN, EAST, NORTH, UP, VEC, WEST, Quad, rgb, rotation
from .defaults import default_for

# Extra block state properties that carry what the save keeps apart from the block state.
PATTERNS = "mcb:patterns"   # banner: "minecraft:creeper|red,minecraft:border|black"
SHERDS = "mcb:sherds"       # decorated pot: items on the back, left, right and front, with commas
TEXT = "mcb:text"           # sign: JSON [front, back], each a list of lines, each a list of [text, colour]

DYES = {
    "white": 0xF9FFFE, "orange": 0xF9801D, "magenta": 0xC74EBD, "light_blue": 0x3AB3DA,
    "yellow": 0xFED83D, "lime": 0x80C71F, "pink": 0xF38BAA, "gray": 0x474F52,
    "light_gray": 0x9D9D97, "cyan": 0x169C9C, "purple": 0x8932B8, "blue": 0x3C44AA,
    "brown": 0x835432, "green": 0x5E7C16, "red": 0xB02E26, "black": 0x1D1D21,
}
DYE_NAMES = list(DYES)

# Pattern codes in saves from before 1.20.5.
OLD_PATTERNS = {
    "b": "base", "bl": "square_bottom_left", "br": "square_bottom_right", "tl": "square_top_left",
    "tr": "square_top_right", "bs": "stripe_bottom", "ts": "stripe_top", "ls": "stripe_left",
    "rs": "stripe_right", "cs": "stripe_center", "ms": "stripe_middle", "drs": "stripe_downright",
    "dls": "stripe_downleft", "ss": "small_stripes", "cr": "cross", "sc": "straight_cross",
    "bt": "triangle_bottom", "tt": "triangle_top", "bts": "triangles_bottom", "tts": "triangles_top",
    "ld": "diagonal_left", "rd": "diagonal_up_right", "lud": "diagonal_up_left", "rud": "diagonal_right",
    "mc": "circle", "mr": "rhombus", "vh": "half_vertical", "hh": "half_horizontal",
    "vhr": "half_vertical_right", "hhb": "half_horizontal_bottom", "bo": "border", "cbo": "curly_border",
    "gra": "gradient", "gru": "gradient_up", "bri": "bricks", "glb": "globe", "cre": "creeper",
    "sku": "skull", "flo": "flower", "moj": "mojang", "pig": "piglin",
}

YAW = {"south": 0, "west": 90, "north": 180, "east": 270}


def read_patterns(entity):
    """Value for the PATTERNS property from a banner's block entity, '' if plain."""
    out = []
    for layer in entity.get("patterns") or entity.get("Patterns") or []:
        if not isinstance(layer, dict):
            continue
        pattern = layer.get("pattern", layer.get("Pattern"))
        colour = layer.get("color", layer.get("Color", 0))
        if isinstance(pattern, dict):       # written out in place instead of by name
            pattern = "=" + str(pattern.get("asset_id", ""))
        if not isinstance(colour, str):
            colour = DYE_NAMES[int(colour) & 15]
        pattern = OLD_PATTERNS.get(pattern, pattern)
        if pattern:
            out.append(f"{pattern}|{colour}")
    return ",".join(out)


def read_entity(entity, data_version):
    """(block name ending, property, value) for a block entity that changes how its block looks, or None."""
    kind = str(entity.get("id", "")).split(":")[-1]
    if kind == "banner":
        ending, prop, value = "_banner", PATTERNS, read_patterns(entity)
    elif kind == "decorated_pot":
        ending, prop, value = "decorated_pot", SHERDS, read_sherds(entity)
    elif "front_text" in entity or "Text1" in entity:
        ending, prop, value = "_sign", TEXT, read_text(entity, data_version)
    else:
        return None
    return (ending, prop, value) if value else None


def box(tex, at, lo, size, skip=(), grow=(0, 0, 0, 0, 0, 0), sheet=(64, 64), mirror=False):
    """The game's cuboid with its unfolded texture starting at `at`.

    `grow` moves the sides out: (-x, +x, -y, +y, -z, +z), in pixels.
    `sheet` is the size of the whole texture, `mirror` flips the box from left to right.
    """
    u, v = at
    w, h, d = size
    x0, y0, z0 = lo
    x1, y1, z1 = x0 + w, y0 + h, z0 + d
    x0, x1, y0, y1, z0, z1 = (x0 - grow[0], x1 + grow[1], y0 - grow[2], y1 + grow[3], z0 - grow[4], z1 + grow[5])
    if mirror:
        x0, x1 = x1, x0
    a, b, c, e = (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)
    f, g, i, j = (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)
    us = [u, u + d, u + d + w, u + 2 * d + w, u + 2 * d + 2 * w, u + d + 2 * w]
    top, mid, low = v, v + d, v + d + h
    sides = [
        (g, f, a, b, us[1], top, us[2], mid), (c, e, j, i, us[2], mid, us[5], top),     # down, up
        (b, a, e, c, us[1], mid, us[2], low), (f, g, i, j, us[3], mid, us[4], low),     # north, south
        (a, f, j, e, us[0], mid, us[1], low), (g, b, c, i, us[2], mid, us[3], low),     # west, east
    ]
    quads = []
    for side, (p, q, r, s, u0, v0, u1, v1) in enumerate(sides):
        if side in skip:
            continue
        verts = np.array((p, q, r, s), float)
        uv = np.array(((u1, v0), (u0, v0), (u0, v1), (u1, v1)), float) * 16 / sheet
        outward = -VEC[side] if mirror and side in (WEST, EAST) else VEC[side]
        if np.cross(verts[1] - verts[0], verts[3] - verts[0]) @ outward < 0:
            verts, uv = verts[::-1], uv[::-1]
        quads.append(Quad(verts, uv, tex, None, -1, 0))
    return quads


def place(quads, turn, scale=(1, 1, 1), centre=(8, 0, 8)):
    """Scale, rotate and move quads into the block; pixels become block units."""
    m = turn @ np.diag(np.array(scale, float))
    for q in quads:
        q.verts = (q.verts @ m.T + centre) / 16
    return quads


def move(x, y, z):
    m = np.eye(4)
    m[:3, 3] = x, y, z
    return m


def turn(axis, degrees):
    m = np.eye(4)
    m[:3, :3] = rotation(axis, degrees)
    return m


def scale(x, y, z):
    return np.diag((x, y, z, 1.0))


PIXELS = scale(1 / 16, 1 / 16, 1 / 16)      # model pixels to block units


def transform(quads, m):
    for q in quads:
        q.verts = q.verts @ m[:3, :3].T + m[:3, 3]
    return quads


def visible(assets, quads):
    """Leaves out faces without area and faces whose piece of the texture is empty."""
    out = []
    for q in quads:
        if np.linalg.norm(np.cross(q.verts[1] - q.verts[0], q.verts[3] - q.verts[0])) < 1e-9:
            continue
        px = assets.texture(q.tex).pixels
        if px is not None:
            size = np.array((px.shape[1], px.shape[0])) / 16
            (u0, v0), (u1, v1) = np.floor(q.uv.min(axis=0) * size + 1e-6), np.ceil(q.uv.max(axis=0) * size - 1e-6)
            if not px[int(v0):int(v1), int(u0):int(u1), 3].any():
                continue
        out.append(q)
    return out


def first_texture(assets, *idents):
    return next((i for i in idents if not assets.texture(i).missing), None)


def build(assets, name, props):
    """Quads for a code-drawn block, or None if this file does not know it."""
    short = name.split(":")[-1]
    for ending, shape in (("shulker_box", shulker_box), ("_bed", bed), ("decorated_pot", decorated_pot),
                          ("_skull", head), ("_head", head), ("_hanging_sign", hanging_sign), ("_sign", sign)):
        if short.endswith(ending):
            quads = shape(assets, name, props)
            return quads and visible(assets, quads)
    if short.endswith("chest"):
        return chest(assets, name, props)
    if short.endswith("_banner"):
        return banner(assets, name, props)
    if short == "conduit":
        return conduit(assets)
    return None


def bell_body(assets, name, props):
    """The model file only has the frame."""
    tex = first_texture(assets, "minecraft:entity/bell/bell_body")
    return tex and transform(box(tex, (0, 0), (5, 6, 5), (6, 7, 6), sheet=(32, 32))
                             + box(tex, (0, 13), (4, 4, 4), (8, 2, 8), sheet=(32, 32)), PIXELS)


def conduit(assets):
    """The closed one. It opens in the game when it is at work."""
    tex = first_texture(assets, "minecraft:entity/conduit/base")
    return tex and transform(box(tex, (0, 0), (5, 5, 5), (6, 6, 6), sheet=(32, 16)), PIXELS)


def _prop(name, props, key, allowed=()):
    value = props.get(key)
    return default_for(name, key, allowed) if value is None else value


# -- chests -------------------------------------------------------------------------

def chest_texture(assets, name, side):
    """Texture id for a chest; `side` is '', '_left' or '_right'."""
    ns, _, short = name.partition(":")
    if ns == "minecraft":
        base = short.removeprefix("waxed_")
        if base == "chest":
            base = "normal"
        elif base.endswith("copper_chest"):
            state = base.removesuffix("copper_chest").rstrip("_")
            base = "copper_" + state if state else "copper"
        else:
            base = base.removesuffix("_chest")
        names = [base]
    else:       # mods mostly follow the game's folder layout
        stem = short.removesuffix("_chest")
        names = [short, stem, f"{stem}/normal", f"{stem}/{stem}"]
    for n in names:
        for path in (f"{ns}:entity/chest/{n}{side}", f"{ns}:entity/{n}{side}", f"{ns}:model/{n}{side}"):
            tex = assets.texture(path)
            if not tex.missing and tex.pixels is not None and tex.pixels.shape[0] == tex.pixels.shape[1]:
                return path
    return None


def chest(assets, name, props):
    kind = _prop(name, props, "type")
    side = "_" + kind if kind in ("left", "right") else ""
    tex = chest_texture(assets, name, side)
    if tex is None:
        return None
    # Halves of a double chest are open towards each other.
    x, width, seam = {"": (1, 14, None), "_left": (0, 15, WEST), "_right": (1, 15, EAST)}[side]
    lock_x, lock_w = {"": (7, 2), "_left": (0, 1), "_right": (15, 1)}[side]
    skip = {seam}
    # Lid and body overlap by a pixel. The lid is drawn on top, so make it a hair bigger.
    e = 0.02
    grow = (0 if seam == WEST else e, 0 if seam == EAST else e, 0, 0, e, e)
    quads = (box(tex, (0, 19), (x, 0, 1), (width, 10, 14), skip | {UP})
             + box(tex, (0, 0), (x, 9, 1), (width, 5, 14), skip | {DOWN}, grow)
             + box(tex, (0, 0), (lock_x, 7, 15), (lock_w, 4, 1), skip))
    for q in quads:
        q.verts = q.verts - (8, 0, 8)
    return place(quads, rotation("y", -YAW.get(_prop(name, props, "facing"), 180)))


# -- banners --------------------------------------------------------------------------

def _wood(assets):
    for ident in ("minecraft:entity/banner/banner_base", "minecraft:entity/banner_base"):
        if not assets.texture(ident).missing:
            return ident
    return None


def _pattern_texture(assets, pattern):
    if pattern.startswith("="):
        ident = pattern[1:]
    else:
        ns, _, path = (pattern if ":" in pattern else "minecraft:" + pattern).partition(":")
        data = assets.json(f"data/{ns}/banner_pattern/{path}.json") or {}
        ident = data.get("asset_id") or f"{ns}:{path}"
    ns, _, path = (ident if ":" in ident else "minecraft:" + ident).partition(":")
    return f"{ns}:entity/banner/{path}"


def flag_texture(assets, colour, patterns):
    """One image per design: cloth, base colour and patterns, blended like the game does."""
    ident = f"minecraft:banner/{colour}"
    if patterns:
        ident += f"_{zlib.crc32(patterns.encode()):08x}"
    if assets.has_image(ident):
        return ident
    layers = [(_wood(assets), (1, 1, 1)), ("minecraft:entity/banner/base", rgb(DYES[colour]))]
    for item in filter(None, patterns.split(",")):
        pattern, _, dye = item.rpartition("|")
        layers.append((_pattern_texture(assets, pattern), rgb(DYES.get(dye, 0xFFFFFF))))
    images = []
    for tex, tint in layers:
        t = assets.texture(tex) if tex else None
        if t is None or t.pixels is None:
            assets.problems[f"banner texture missing {tex}"] += 1
            continue
        images.append((t.pixels / 255.0, tint))
    if not images:
        return None
    size = max(max(p.shape[:2]) for p, _ in images)
    out = np.zeros((size, size, 3))
    for px, tint in images:
        rows, cols = (np.arange(size) * n // size for n in px.shape[:2])
        px = px[rows][:, cols]              # packs may mix resolutions
        a = px[:, :, 3:]
        out = px[:, :, :3] * tint * a + out * (1 - a)
    assets.add_image(ident, np.round(out * 255).astype(np.uint8))
    return ident


def banner(assets, name, props):
    short = name.split(":")[-1]
    wall = short.endswith("_wall_banner")
    colour = short.removesuffix("_banner").removesuffix("_wall")
    if colour not in DYES:
        return None
    wood, flag = _wood(assets), flag_texture(assets, colour, props.get(PATTERNS, ""))
    if not wood or not flag:
        return None
    if wall:
        yaw = YAW.get(_prop(name, props, "facing"), 180)
        quads = box(wood, (0, 42), (-10, -20.5, 9.5), (20, 2, 2))
        pivot = (0, -20.5, 10.5)
    else:
        yaw = int(_prop(name, props, "rotation")) * 22.5
        quads = (box(wood, (44, 0), (-1, -42, -1), (2, 42, 2))
                 + box(wood, (0, 42), (-10, -44, -1), (20, 2, 2)))
        pivot = (0, -44, 0)
    cloth = box(flag, (0, 0), (-10, 0, -2), (20, 40, 1))
    # The cloth sways in the game; this is the middle of that motion.
    sway = rotation("x", math.degrees(-0.0125 * math.pi))
    for q in cloth:
        q.verts = q.verts @ sway.T + pivot
    k = 2 / 3
    return place(quads + cloth, rotation("y", -yaw), (k, -k, -k))


# -- shulker boxes ----------------------------------------------------------------------

def shulker_box(assets, name, props):
    ns, _, short = name.partition(":")
    colour = short.removesuffix("shulker_box").rstrip("_")
    tex = first_texture(assets, f"{ns}:entity/shulker/shulker" + (f"_{colour}" if colour else ""))
    if not tex:
        return None
    # Lid and base interlock in one plane, which Blender draws with black spots. Set the base back a hair.
    e = -0.02
    quads = (box(tex, (0, 0), (-8, 8, -8), (16, 12, 16))        # lid
             + box(tex, (0, 28), (-8, 16, -8), (16, 8, 16), (), (e, e, 0, 0, e, e)))
    lay = turn("x", 90)
    facing = {"down": turn("x", 180), "north": lay @ turn("z", 180), "south": lay,
              "west": lay @ turn("z", 90), "east": lay @ turn("z", -90)}.get(_prop(name, props, "facing"), np.eye(4))
    k = 0.9995
    return transform(quads, move(.5, .5, .5) @ scale(k, k, k) @ facing @ scale(1, -1, -1) @ move(0, -1, 0) @ PIXELS)


# -- beds (model files from 26.3 on) ------------------------------------------------------

def bed(assets, name, props):
    ns, _, short = name.partition(":")
    tex = first_texture(assets, f"{ns}:entity/bed/{short.removesuffix('_bed')}")
    if not tex:
        return None
    if _prop(name, props, "part") == "head":
        main, legs = (0, 0), (((50, 6), (0, 6, 0), 90), ((50, 18), (-16, 6, 0), 180))
    else:
        main, legs = (0, 22), (((50, 0), (0, 6, -16), 0), ((50, 12), (-16, 6, -16), 270))
    quads = box(tex, main, (0, 0, 0), (16, 16, 6))
    for at, lo, angle in legs:
        quads += transform(box(tex, at, lo, (3, 3, 3)), turn("z", angle) @ turn("x", 90))
    yaw = YAW.get(_prop(name, props, "facing"), 180)
    return transform(quads, move(0, .5625, 0) @ turn("x", 90) @ move(.5, .5, .5) @ turn("z", 180 + yaw)
                     @ move(-.5, -.5, -.5) @ PIXELS)


# -- decorated pots -----------------------------------------------------------------------

def read_sherds(entity):
    """Value for the SHERDS property from a pot's block entity, '' if plain."""
    sherds = entity.get("sherds") or []
    if isinstance(sherds, dict):        # from 26.3 on
        sherds = [sherds.get(side) for side in ("back", "left", "right", "front")]
    names = [str(s.get("id", "") if isinstance(s, dict) else s or "") for s in sherds][:4]
    names = ["" if n.split(":")[-1] == "brick" else n for n in names]
    return ",".join(names + [""] * (4 - len(names))) if any(names) else ""


def decorated_pot(assets, name, props):
    folder = "minecraft:entity/decorated_pot/"
    base, plain = (first_texture(assets, folder + n) for n in ("decorated_pot_base", "decorated_pot_side"))
    if not base or not plain:
        return None
    sheet = (32, 32)
    quads = transform(box(base, (0, 0), (4, 17, 4), (8, 3, 8), (), (-.1,) * 6, sheet)
                      + box(base, (0, 5), (5, 20, 5), (6, 1, 6), (), (.2,) * 6, sheet),
                      move(0, 37, 16) @ turn("x", 180))
    for y, side in ((0, DOWN), (16, UP)):
        quads += box(base, (-14, 13), (1, y, 1), (14, 0, 14), set(range(6)) - {side}, sheet=sheet)
    sherds = props.get(SHERDS, ",,,").split(",")
    for sherd, pose in zip(sherds, (move(15, 16, 1) @ turn("z", 180),
                                    move(1, 16, 1) @ turn("z", 180) @ turn("y", -90),
                                    move(15, 16, 15) @ turn("z", 180) @ turn("y", 90),
                                    move(1, 16, 15) @ turn("x", 180))):
        ns, _, item = sherd.rpartition(":")
        pattern = f"{ns or 'minecraft'}:entity/decorated_pot/{item.removesuffix('_sherd')}_pattern"
        tex = (first_texture(assets, pattern) if sherd else None) or plain
        quads += transform(box(tex, (1, 0), (0, 0, 0), (14, 16, 0), set(range(6)) - {NORTH}, sheet=(16, 16)), pose)
    yaw = YAW.get(_prop(name, props, "facing"), 180)
    return transform(quads, move(.5, .5, .5) @ turn("y", 180 - yaw) @ move(-.5, -.5, -.5) @ PIXELS)


# -- mob and player heads --------------------------------------------------------------------

# Texture (first one that exists) and its size. The save only links to a player's own skin, so players get Steve's.
HEADS = {
    "skeleton": (("skeleton/skeleton",), (64, 32)),
    "wither_skeleton": (("skeleton/wither_skeleton",), (64, 32)),
    "creeper": (("creeper/creeper",), (64, 32)),
    "zombie": (("zombie/zombie",), (64, 64)),
    "player": (("player/slim/steve", "player/wide/steve", "steve"), (64, 64)),
    "piglin": (("piglin/piglin",), (64, 64)),
    "dragon": (("enderdragon/dragon",), (256, 256)),
}


def head(assets, name, props):
    ns, _, short = name.partition(":")
    kind = short.rpartition("_")[0]
    wall = kind.endswith("_wall")
    kind = kind.removesuffix("_wall")
    if ns != "minecraft" or kind not in HEADS:
        return None
    files, sheet = HEADS[kind]
    tex = first_texture(assets, *("minecraft:entity/" + f for f in files))
    if not tex:
        return None

    def part(at, lo, size, grow=0.0, mirror=False):
        return box(tex, at, lo, size, (), (grow,) * 6, sheet, mirror)

    if kind == "dragon":
        quads = (part((176, 44), (-6, -1, -24), (12, 5, 16)) + part((112, 30), (-8, -8, -10), (16, 16, 16))
                 + part((0, 0), (-5, -12, -4), (2, 4, 6), mirror=True) + part((112, 0), (-5, -3, -22), (2, 2, 4), mirror=True)
                 + part((0, 0), (3, -12, -4), (2, 4, 6)) + part((112, 0), (3, -3, -22), (2, 2, 4))
                 + transform(part((176, 65), (-6, 0, -16), (12, 4, 16)), move(0, 4, -8) @ turn("x", math.degrees(.2))))
        transform(quads, move(0, -7.986666, 0) @ scale(.75, .75, .75))
    elif kind == "piglin":
        ear = math.degrees(.7)
        quads = (part((0, 0), (-5, -8, -4), (10, 8, 8)) + part((31, 1), (-2, -4, -5), (4, 4, 1))
                 + part((2, 4), (2, -2, -5), (1, 2, 1)) + part((2, 0), (-3, -2, -5), (1, 2, 1))
                 + transform(part((51, 6), (0, 0, -2), (1, 5, 4)), move(4.5, -6, 0) @ turn("z", -ear))
                 + transform(part((39, 6), (-1, 0, -2), (1, 5, 4)), move(-4.5, -6, 0) @ turn("z", ear)))
    else:
        quads = part((0, 0), (-4, -8, -4), (8, 8, 8))
        if kind in ("zombie", "player"):
            quads += part((32, 0), (-4, -8, -4), (8, 8, 8), .25)       # hat
    if wall:
        yaw = YAW.get(_prop(name, props, "facing"), 180)
        sin, cos = round(math.sin(math.radians(yaw))), round(math.cos(math.radians(yaw)))
        m = move(.5 + .25 * sin, .25, .5 - .25 * cos) @ turn("y", -(yaw + 180))
    else:
        m = move(.5, 0, .5) @ turn("y", -22.5 * int(_prop(name, props, "rotation")))
    return transform(quads, m @ scale(-1, -1, 1) @ PIXELS)


# -- signs (boards are model files from 26.3 on, the text never is) -----------------------------

SIGN_SHEET = (64, 32)


def _sign_base(name, props):
    """(position of a sign's board in the block, hangs on a wall?)"""
    short = name.split(":")[-1]
    wall = short.endswith(("_wall_sign", "_wall_hanging_sign"))
    yaw = YAW.get(_prop(name, props, "facing"), 180) if wall else 22.5 * int(_prop(name, props, "rotation"))
    if short.endswith("_hanging_sign"):
        return move(.5, .9375, .5) @ turn("y", -yaw) @ move(0, -.3125, 0), wall
    m = move(.5, .5, .5) @ turn("y", -yaw)
    return m @ move(0, -.3125, -.4375) if wall else m, wall


def sign(assets, name, props):
    ns, _, short = name.partition(":")
    tex = first_texture(assets, f"{ns}:entity/signs/{short.removesuffix('_sign').removesuffix('_wall')}")
    if not tex:
        return None
    base, wall = _sign_base(name, props)
    quads = box(tex, (0, 0), (-12, -14, -1), (24, 12, 2), sheet=SIGN_SHEET)
    if not wall:
        quads += box(tex, (0, 14), (-1, -2, -1), (2, 14, 2), sheet=SIGN_SHEET)
    k = 2 / 3
    return transform(quads, base @ scale(k, -k, -k) @ PIXELS)


def hanging_sign(assets, name, props):
    ns, _, short = name.partition(":")
    tex = first_texture(assets, f"{ns}:entity/signs/hanging/{short.removesuffix('_hanging_sign').removesuffix('_wall')}")
    if not tex:
        return None
    base, wall = _sign_base(name, props)
    quads = box(tex, (0, 12), (-7, 0, -1), (14, 10, 2), sheet=SIGN_SHEET)
    if wall:
        quads += box(tex, (0, 0), (-8, -6, -2), (16, 2, 4), sheet=SIGN_SHEET)
    if not wall and _prop(name, props, "attached") == "true":
        quads += box(tex, (14, 6), (-6, -6, 0), (12, 6, 0), sheet=SIGN_SHEET)
    else:
        for x in (-5, 5):
            for u, angle in ((0, -45), (6, 45)):
                quads += transform(box(tex, (u, 6), (-1.5, 0, 0), (3, 6, 0), sheet=SIGN_SHEET),
                                   move(x, -6, 0) @ turn("y", angle))
    return transform(quads, base @ scale(1, -1, -1) @ PIXELS)


# Colours of dyed sign text, and of text that was coloured by a command.
TEXT_DYES = {
    "white": 0xFFFFFF, "orange": 0xFF681F, "magenta": 0xFF00FF, "light_blue": 0x9AC0CD,
    "yellow": 0xFFFF00, "lime": 0xBFFF00, "pink": 0xFF69B4, "gray": 0x808080,
    "light_gray": 0xD3D3D3, "cyan": 0x00FFFF, "purple": 0xA020F0, "blue": 0x0000FF,
    "brown": 0x8B4513, "green": 0x00FF00, "red": 0xFF0000, "black": 0x000000,
}
TEXT_NAMES = {
    "black": 0x000000, "dark_blue": 0x0000AA, "dark_green": 0x00AA00, "dark_aqua": 0x00AAAA,
    "dark_red": 0xAA0000, "dark_purple": 0xAA00AA, "gold": 0xFFAA00, "gray": 0xAAAAAA,
    "dark_gray": 0x555555, "blue": 0x5555FF, "green": 0x55FF55, "aqua": 0x55FFFF,
    "red": 0xFF5555, "light_purple": 0xFF55FF, "yellow": 0xFFFF55, "white": 0xFFFFFF,
}
JSON_TEXT_UNTIL = 4298      # data version from which text is saved as plain NBT


def _runs(part, colour):
    """[[text, colour], ...] of a text component."""
    if isinstance(part, list):
        first = _runs(part[0], colour) if part else []
        if part and isinstance(part[0], dict):
            colour = _text_colour(part[0].get("color"), colour)
        return first + [run for p in part[1:] for run in _runs(p, colour)]
    if isinstance(part, dict):
        colour = _text_colour(part.get("color"), colour)
        text = part.get("text", part.get("fallback", part.get("translate", "")))
        return _runs(str(text), colour) + [run for p in part.get("extra") or [] for run in _runs(p, colour)]
    text = "" if part is None else re.sub("\u00a7.?", "", str(part))
    return [[text, colour]] if text else []


def _text_colour(value, default):
    if isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{1,6}", value):
        return int(value[1:], 16)
    return TEXT_NAMES.get(value, default) if isinstance(value, str) else default


def read_text(entity, data_version):
    """Value for the TEXT property from a sign's block entity, '' if nothing is written on it."""
    sides = [entity.get("front_text"), entity.get("back_text")]
    if "front_text" not in entity:      # before 1.20
        sides = [{"messages": [entity.get(f"Text{i}", "") for i in range(1, 5)],
                  "color": entity.get("Color", "black"), "has_glowing_text": entity.get("GlowingText", 0)}, None]
    out = []
    for side in sides:
        side = side if isinstance(side, dict) else {}
        colour = TEXT_DYES.get(side.get("color", "black"), 0)
        if not side.get("has_glowing_text"):
            colour = sum(int((colour >> s & 255) * 0.4) << s for s in (16, 8, 0))
        lines = []
        for line in list(side.get("messages") or [])[:4]:
            if data_version < JSON_TEXT_UNTIL and isinstance(line, str):
                try:
                    line = json.loads(line) if line else ""
                except ValueError:
                    pass
            lines.append(_runs(line, colour))
        out.append(lines)
    return json.dumps(out) if any(line for lines in out for line in lines) else ""


def glyphs(assets):
    """{character: (texture, uv box or None if blank, width, height, offset from the top, step to the next)}"""
    if assets.glyphs is None:
        assets.glyphs = {}
        _load_font(assets, "minecraft:default", assets.glyphs, 0)
    return assets.glyphs


def _load_font(assets, ident, out, depth):
    ns, _, path = (ident if ":" in ident else "minecraft:" + ident).partition(":")
    for p in (assets.json(f"assets/{ns}/font/{path}.json") or {}).get("providers") or []:
        if p.get("type") == "reference" and depth < 8:
            _load_font(assets, p.get("id", ""), out, depth + 1)
        elif p.get("type") == "space":
            for char, step in (p.get("advances") or {}).items():
                out.setdefault(char, (None, None, 0, 0, 0, step))
        elif p.get("type") == "bitmap" and p.get("chars"):
            tex, rows = p["file"].removesuffix(".png"), p["chars"]
            px = assets.texture(tex).pixels
            if px is None:
                continue
            h, w = px.shape[0] // len(rows), px.shape[1] // len(rows[0])
            k = p.get("height", 8) / h
            for r, row in enumerate(rows):
                for c, char in enumerate(row):
                    if char == "\0" or char in out:
                        continue
                    used = np.flatnonzero(px[r * h:(r + 1) * h, c * w:(c + 1) * w, 3].any(axis=0))
                    n = int(used[-1]) + 1 if len(used) else 0
                    uv = (c * w, r * h, c * w + n, (r + 1) * h) / np.array(px.shape[1::-1] * 2) * 16 if n else None
                    out[char] = tex, uv, n * k, h * k, 7 - p.get("ascent", 7), int(.5 + n * k) + 1


def sign_text(assets, name, props):
    """Quads for what is written on a sign, one per letter."""
    if TEXT not in props:
        return []
    base, _ = _sign_base(name, props)
    hanging = name.endswith("_hanging_sign")
    height, limit = (9, 60) if hanging else (10, 90)
    offset = move(0, -.32, .073) if hanging else move(0, 1 / 3, .046666667)
    k = .0140625 if hanging else .010416667
    font, quads = glyphs(assets), []
    for lines, facing in zip(json.loads(props[TEXT]), (np.eye(4), turn("y", 180))):
        m = base @ facing @ offset @ scale(k, -k, k)
        for i, line in enumerate(lines):
            letters = [(font[char], colour) for text, colour in line for char in text if char in font]
            ends = np.cumsum([g[5] for g, _ in letters]) if letters else np.zeros(1)
            if ends[-1] > limit:            # the game wraps the line and shows the first piece
                fits = int((ends <= limit).sum())
                spaces = [n for n in range(1, fits + 1) if letters[n][0] is font.get(" ")]
                letters = letters[:spaces[-1] if spaces else fits]
            x = -(sum(g[5] for g, _ in letters) // 2)
            for (tex, uv, w, h, down, step), colour in letters:
                if uv is not None:
                    y = i * height - 2 * height + down
                    u0, v0, u1, v1 = uv
                    verts = np.array([(x, y, 0), (x, y + h, 0), (x + w, y + h, 0), (x + w, y, 0)], float)
                    quads.append(Quad(verts, np.array([(u0, v0), (u0, v1), (u1, v1), (u1, v0)], float),
                                      tex, rgb(colour), -1, 0))
                    transform(quads[-1:], m)
                x += step
    return quads
