"""Turns block states into quads, following the game's own model rules."""
import math

import numpy as np

from .defaults import default_for

DOWN, UP, NORTH, SOUTH, WEST, EAST = range(6)
DIRS = {"down": 0, "up": 1, "north": 2, "south": 3, "west": 4, "east": 5, "bottom": 0, "top": 1}
VEC = np.array([(0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0)], float)
OPPOSITE = (1, 0, 3, 2, 5, 4)

# Corner order the game uses; each entry picks "from" (0) or "to" (1) per axis.
CORNERS = np.array([
    [(0, 0, 1), (0, 0, 0), (1, 0, 0), (1, 0, 1)],
    [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)],
    [(1, 1, 0), (1, 0, 0), (0, 0, 0), (0, 1, 0)],
    [(0, 1, 1), (0, 0, 1), (1, 0, 1), (1, 1, 1)],
    [(0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1)],
    [(1, 1, 1), (1, 0, 1), (1, 0, 0), (1, 1, 0)],
])

MISSING = "minecraft:missingno"

# Blocks that are meant to be invisible.
INVISIBLE = {"barrier", "light", "structure_void", "moving_piston", "water", "lava",
             "bubble_column", "end_portal", "end_gateway"}

# Drawn by game code rather than by a model file. A plain box is a fair stand-in.
BOXES = [
    (("chest",), (1, 0, 1, 15, 14, 15)),
    (("conduit",), (5, 5, 5, 11, 11, 11)),
]

GRASS = {"grass_block", "short_grass", "grass", "tall_grass", "fern", "large_fern", "potted_fern",
         "sugar_cane", "bush", "pink_petals", "wildflowers"}
FIXED_TINT = {
    "spruce_leaves": 0x619961, "birch_leaves": 0x80A755, "lily_pad": 0x208030,
    "attached_melon_stem": 0xE0C71C, "attached_pumpkin_stem": 0xE0C71C,
}

# Small plants that the game nudges off centre.
JITTER = {"short_grass", "grass", "fern", "dandelion", "poppy", "blue_orchid", "allium", "azure_bluet",
          "red_tulip", "orange_tulip", "white_tulip", "pink_tulip", "oxeye_daisy", "cornflower",
          "lily_of_the_valley", "wither_rose", "torchflower", "crimson_roots", "warped_roots",
          "nether_sprouts", "tall_grass", "large_fern", "sunflower", "lilac", "rose_bush", "peony",
          "bamboo", "pointed_dripstone", "short_dry_grass", "tall_dry_grass"}


def rgb(value):
    """Colour as floats from 0xRRGGBB, '#rrggbb' or [r, g, b]."""
    if isinstance(value, str):
        value = int(value.lstrip("#"), 16)
    if isinstance(value, (list, tuple)):
        return tuple(float(c) for c in value[:3])
    return ((value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255)


def rotation(axis, degrees):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    if degrees % 90 == 0:
        c, s = round(c), round(s)
    return np.array({"x": [[1, 0, 0], [0, c, -s], [0, s, c]],
                     "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
                     "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis], float)


def direction_of(vec):
    return int(np.argmax(VEC @ vec))


def default_uv(d, lo, hi):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    return ((x0, 16 - z1, x1, 16 - z0), (x0, z0, x1, z1), (16 - x1, 16 - y1, 16 - x0, 16 - y0),
            (x0, 16 - y1, x1, 16 - y0), (z0, 16 - y1, z1, 16 - y0), (16 - z1, 16 - y1, 16 - z0, 16 - y0))[d]


def _uv_frame(d):
    """Directions in the block along which u and v grow on face d."""
    return [((1, 0, 0), (0, 0, -1)), ((1, 0, 0), (0, 0, 1)), ((-1, 0, 0), (0, -1, 0)),
            ((1, 0, 0), (0, -1, 0)), ((0, 0, 1), (0, -1, 0)), ((0, 0, -1), (0, -1, 0))][d]


def lock_uv(uv, d, turn, d2):
    """Rotate UVs so the texture stays aligned with the world (uvlock)."""
    u, v = (np.array(a, float) for a in _uv_frame(d))
    pos = (uv[:, :1] - 8) * u + (uv[:, 1:] - 8) * v
    pos = pos @ turn.T
    u2, v2 = (np.array(a, float) for a in _uv_frame(d2))
    return np.stack([pos @ u2, pos @ v2], axis=1) + 8


class Quad:
    __slots__ = ("verts", "uv", "tex", "tint", "cull", "glow", "flat")

    def __init__(self, verts, uv, tex, tint, cull, glow, flat=False):
        self.verts = verts    # 4x3, in block units
        self.uv = uv          # 4x2, in texture pixels of 16, v pointing down
        self.tex = tex        # texture id
        self.tint = tint      # None, 'grass', 'foliage', 'dry', 'water' or (r, g, b)
        self.cull = cull      # direction index or -1
        self.glow = glow      # 0..15
        self.flat = flat      # lit as if it faced up, like the crossed planes of plants


class Baked:
    def __init__(self):
        self.parts = []                        # each: [(weight, [Quad, ...]), ...]
        self.full = np.zeros(6, bool)          # face covers the whole block side
        self.occludes = np.zeros(6, bool)      # ... and is opaque
        self.jitter = False
        self.issue = ""                        # '', 'unknown', 'special' or 'hidden'


class Baker:
    def __init__(self, assets):
        self.assets = assets
        self._quads = {}

    # -- state -> model references ---------------------------------------------

    def bake(self, name, props):
        out = Baked()
        ns, _, short = name.partition(":")
        if ns == "minecraft" and short in INVISIBLE:
            return out
        out.jitter = ns == "minecraft" and short in JITTER
        props = dict(props)
        data = self.assets.blockstate(name)
        groups = self._select(name, props, data) if data else []
        if data is None or (not groups and "multipart" not in data):
            out.issue = "unknown"
            out.parts = [[(1, self._box((0, 0, 0, 16, 16, 16), "missing:" + name))]]
            out.full[:] = out.occludes[:] = True
            return out
        particle, has_model = None, False
        for group in groups:
            alts = []
            for ref in group:
                quads, part, found = self._model(name, props, ref)
                particle = particle or part
                has_model |= found
                alts.append((max(1, int(ref.get("weight", 1))), quads))
            if any(q for _, q in alts):
                out.parts.append(alts)
        if not out.parts and groups:
            self._stand_in(out, ns, short, name, props, particle, has_model)
        if short.endswith("_sign") and out.parts and not out.issue:
            self._add(out, name, props, "sign_text")
        elif name == "minecraft:bell" and out.parts:
            self._add(out, name, props, "bell_body")
        self._coverage(out)
        return out

    def _add(self, out, name, props, what):
        """What the game draws by code on top of a model."""
        from . import special
        try:
            quads = getattr(special, what)(self.assets, name, props)
        except Exception as e:
            self.assets.problems[f"{what.replace('_', ' ')} of {name} not drawn ({type(e).__name__}: {e})"] += 1
            return
        if quads:
            out.parts.append([(1, quads)])

    def _stand_in(self, out, ns, short, name, props, particle, has_model):
        from . import special       # it builds on this module
        try:
            quads = special.build(self.assets, name, props)
        except Exception as e:
            self.assets.problems[f"{name} not drawn ({type(e).__name__}: {e})"] += 1
            quads = None
        if quads:
            out.parts = [[(1, quads)]]
            return
        tex = particle or "missing:" + name
        for ends, box in BOXES:
            if short.endswith(ends):
                out.issue = "special"
                out.parts = [[(1, self._box(box, tex))]]
                return
        if ns == "minecraft":
            out.issue = "hidden"
            return
        out.issue = "special" if has_model else "unknown"
        out.parts = [[(1, self._box((0, 0, 0, 16, 16, 16), tex))]]

    def _select(self, name, props, data):
        """List of groups; every group is a list of alternatives to pick one from."""
        def as_list(v):
            return [r for r in (v if isinstance(v, list) else [v]) if isinstance(r, dict) and "model" in r]

        if isinstance(data.get("multipart"), list):
            allowed = {}
            for case in data["multipart"]:
                self._collect(case.get("when"), allowed)

            def value(k):
                if k not in props:
                    props[k] = default_for(name, k, allowed.get(k, ()))
                return props[k]
            return [g for case in data["multipart"] if self._when(case.get("when"), value)
                    for g in [as_list(case.get("apply"))] if g]

        parsed, allowed = [], {}
        for key, v in (data.get("variants") or {}).items():
            cond = dict(p.strip().split("=", 1) for p in key.split(",") if "=" in p)
            parsed.append((cond, v))
            for k, val in cond.items():
                allowed.setdefault(k, set()).add(val)
        for k in allowed:
            props.setdefault(k, default_for(name, k, allowed[k]))
        best, best_score = None, None
        for cond, v in parsed:
            score = sum(props[k] != val for k, val in cond.items())
            if best is None or score < best_score:
                best, best_score = v, score
        refs = as_list(best) if best is not None else []
        return [refs] if refs else []

    def _collect(self, when, allowed):
        if isinstance(when, dict):
            for k, v in when.items():
                if k in ("OR", "AND"):
                    for w in v:
                        self._collect(w, allowed)
                else:
                    vals = allowed.setdefault(k, {"none"} if str(v) in ("low", "tall", "side") else set())
                    vals.update(self._values(v))
                    if vals & {"true", "false"}:
                        vals.update(("true", "false"))

    @staticmethod
    def _values(v):
        if isinstance(v, bool):
            return {"true" if v else "false"}
        return set(str(v).lstrip("!").split("|"))

    def _when(self, when, value):
        if not when:
            return True
        if "OR" in when:
            return any(self._when(w, value) for w in when["OR"])
        if "AND" in when:
            return all(self._when(w, value) for w in when["AND"])
        return all((value(k) in self._values(v)) != str(v).startswith("!") for k, v in when.items())

    # -- models -> quads -----------------------------------------------------------

    def _model(self, name, props, ref):
        """(quads, particle texture, model file found?)"""
        tints = self._tint(name, props)
        key = (ref["model"], ref.get("x", 0), ref.get("y", 0), ref.get("z", 0), bool(ref.get("uvlock")), tints)
        if key not in self._quads:
            try:
                self._quads[key] = self._bake_model(*key)
            except Exception as e:
                self.assets.problems[f"model {ref['model']} not usable ({type(e).__name__}: {e})"] += 1
                self._quads[key] = [], None, False
        return self._quads[key]

    def _bake_model(self, model_id, rx, ry, rz, uvlock, tints):
        model = self.assets.model(model_id) if isinstance(model_id, str) else model_id
        if model is None:
            self.assets.problems[f"missing model {model_id}"] += 1
            return [], None, False
        textures = model.get("textures") or {}
        turn = rotation("y", -ry) @ rotation("x", -rx) @ rotation("z", -rz)
        quads = []
        for el in model.get("elements") or []:
            quads += self._element(el, textures, turn, uvlock, tints)
        # NeoForge/Forge composite models: several child models in one.
        for child in (model.get("children") or {}).values():
            if isinstance(child, dict):
                parent = (self.assets.model(child["parent"]) or {}) if child.get("parent") else {}
                merged = {**parent, **child,
                          "textures": {**(parent.get("textures") or {}), **textures, **(child.get("textures") or {})}}
                for el in merged.get("elements") or []:
                    quads += self._element(el, merged["textures"], turn, uvlock, tints)
        particle = self._resolve("#particle", textures)
        return self._separate(quads), None if particle == MISSING else particle, True

    def _resolve(self, ref, textures):
        for _ in range(16):
            if isinstance(ref, dict):
                ref = ref.get("sprite")
            if not isinstance(ref, str):
                break
            if ref.startswith("#"):
                ref = textures.get(ref[1:])
            elif ref in textures:      # some mods leave the '#' out
                ref = textures[ref]
            else:
                return ref if ":" in ref else "minecraft:" + ref
        return MISSING

    def _element(self, el, textures, turn, uvlock, tints):
        lo, hi = np.array(el["from"], float), np.array(el["to"], float)
        spin = el.get("rotation")
        quads = []
        for face, f in (el.get("faces") or {}).items():
            d = DIRS.get(face)
            if d is None:
                continue
            verts = lo + CORNERS[d] * (hi - lo)
            u0, v0, u1, v1 = f.get("uv") or default_uv(d, lo, hi)
            uv = np.array([(u0, v0), (u0, v1), (u1, v1), (u1, v0)], float)
            uv = np.roll(uv, -(int(f.get("rotation", 0)) // 90 % 4), axis=0)
            if spin:
                verts = self._spin(verts, spin)
            verts = (verts - 8) @ turn.T + 8
            d2 = direction_of(turn @ VEC[d])
            if uvlock:
                uv = lock_uv(uv, d, turn, d2)
            cull = DIRS.get(f.get("cullface"), -1)
            if cull >= 0:
                cull = direction_of(turn @ VEC[cull])
            index = f.get("tintindex", -1)
            tint = tints[min(index, len(tints) - 1)] if index >= 0 and tints else None
            quads.append(Quad(verts / 16, uv, self._resolve(f.get("texture"), textures), tint, cull,
                              el.get("light_emission", 0),
                              el.get("shade") is False or el.get("shade_direction_override") == "up"))
        return quads

    @staticmethod
    def _spin(verts, r):
        origin = np.array(r.get("origin", (8, 8, 8)), float)
        if "axis" in r:
            axis, angle = r["axis"], float(r.get("angle", 0))
            m = rotation(axis, angle)
            if r.get("rescale"):
                k = 1 / max(abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle))))
                m = m @ np.diag([1 if a == axis else k for a in "xyz"])
        else:
            m = rotation("z", r.get("z", 0)) @ rotation("y", r.get("y", 0)) @ rotation("x", r.get("x", 0))
            if r.get("rescale"):
                m = m @ np.diag(1 / np.abs(m).max(axis=0))
        return (verts - origin) @ m.T + origin

    @staticmethod
    def _separate(quads):
        """Blender draws both sides of a face, so overlapping faces would flicker.

        Back-to-back copies are dropped, layers on top of a face move out a hair.
        """
        out, seen = [], {}
        for q in quads:
            a, b, c, d = q.verts
            n = np.cross(b - a, d - a)
            size = np.linalg.norm(n)
            if size < 1e-9:
                continue
            n /= size
            key = tuple(sorted(tuple(np.round(v, 4)) for v in q.verts))
            stack = seen.setdefault(key, [])
            if any(n @ m < 0 for m in stack):
                continue
            if stack:
                q.verts = q.verts + n * 0.001 * len(stack)
            stack.append(n)
            out.append(q)
        return out

    def _box(self, box, tex):
        lo, hi = np.array(box[:3], float), np.array(box[3:], float)
        quads = []
        for d in range(6):
            u0, v0, u1, v1 = default_uv(d, lo, hi)
            flush = (hi if d in (UP, SOUTH, EAST) else lo)[(1, 1, 2, 2, 0, 0)[d]] in (0, 16)
            quads.append(Quad((lo + CORNERS[d] * (hi - lo)) / 16,
                              np.array([(u0, v0), (u0, v1), (u1, v1), (u1, v0)], float),
                              tex, None, d if flush else -1, 0))
        return quads

    def _coverage(self, out):
        """Which sides hide the neighbour's face."""
        for alts in out.parts:
            full, solid = np.ones(6, bool), np.ones(6, bool)
            for _, quads in alts:
                f, s = np.zeros(6, bool), np.zeros(6, bool)
                for q in quads:
                    lo, hi = q.verts.min(axis=0), q.verts.max(axis=0)
                    for d in range(6):
                        ax = (1, 1, 2, 2, 0, 0)[d]
                        edge = float(d in (UP, SOUTH, EAST))
                        if abs(lo[ax] - edge) > 1e-3 or abs(hi[ax] - edge) > 1e-3:
                            continue
                        rest = [a for a in range(3) if a != ax]
                        if (lo[rest] < 1e-3).all() and (hi[rest] > 1 - 1e-3).all():
                            f[d] = True
                            s[d] |= self.assets.texture(q.tex).alpha == "opaque"
                full &= f
                solid &= s
            out.full |= full
            out.occludes |= solid

    # -- tints -----------------------------------------------------------------------

    def _tint(self, name, props):
        """Colours for tintindex 0, 1, ... The last one repeats."""
        ns, _, short = name.partition(":")
        if ns == "minecraft":
            if short in FIXED_TINT:
                return (rgb(FIXED_TINT[short]),)
            if short in ("pink_petals", "wildflowers"):
                return (None, "grass")
            if short in GRASS:
                return ("grass",)
            if short == "leaf_litter":
                return ("dry",)
            if short == "redstone_wire":
                f = int(props.get("power", 0)) / 15
                return ((f * .6 + (.4 if f > 0 else .3), max(0., f * f * .7 - .5), max(0., f * f * .6 - .7)),)
            if short in ("melon_stem", "pumpkin_stem"):
                a = int(props.get("age", 0))
                return ((a * 32 / 255, (255 - a * 8) / 255, a * 4 / 255),)
            if short == "water_cauldron":
                return ("water",)
        # Mods set tints in code. Their block names are the best clue there is.
        if any(w in short for w in ("leaves", "leaf", "vine", "foliage", "hedge")):
            return ("foliage",)
        if any(w in short for w in ("grass", "fern", "clover", "sprout", "reed", "bush", "moss", "turf")):
            return ("grass",)
        if "water" in short:
            return ("water",)
        return ()
