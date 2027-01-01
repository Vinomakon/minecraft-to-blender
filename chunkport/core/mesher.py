"""Builds mesh arrays for a box of blocks, one tile at a time."""
from collections import Counter

import numpy as np

from . import light
from .bake import CORNERS, OPPOSITE, Baked, Baker, rgb
from .defaults import default_for
from .looks import glow_strength

WHITE = (1.0, 1.0, 1.0)
SMALL = 0.08            # share of a block; a potted plant is just below
FLUIDS = {1: "minecraft:block/water_still", 2: "minecraft:block/lava_still"}
WATER_PLANTS = {"minecraft:seagrass", "minecraft:tall_seagrass", "minecraft:kelp",
                "minecraft:kelp_plant", "minecraft:bubble_column"}


# What a face belongs to, for shaders: Mesh.kinds
KINDS = ("solid", "detail", "leaves", "water", "lava", "translucent", "light source")


class Mesh:
    """Quads in Minecraft coordinates (Y up), relative to the import origin."""

    def __init__(self, verts, uvs, mats, tints, light=None, kinds=None):
        self.verts = verts    # n, 4, 3
        self.uvs = uvs        # n, 4, 2; v pointing up, as in Blender
        self.mats = mats      # n
        self.tints = tints    # n, 3; sRGB
        self.light = light    # n, 4, 3; levels 0 to 15: from blocks, from the sky, given off by the block itself
        self.kinds = kinds    # n; index in KINDS

    @classmethod
    def joined(cls, meshes):
        return cls(*(None if getattr(meshes[0], k) is None else np.concatenate([getattr(m, k) for m in meshes])
                     for k in ("verts", "uvs", "mats", "tints", "light", "kinds")))


class Sources:
    """Blocks that give off light."""

    def __init__(self):
        self.cells, self.spots, self.states, self.levels = [], [], [], []

    def add(self, cells, spots, states, levels):
        for have, new in zip((self.cells, self.spots, self.states, self.levels), (cells, spots, states, levels)):
            have.append(new)

    def arrays(self):
        if not self.cells:
            return np.zeros((0, 3), int), np.zeros((0, 3)), np.zeros(0, int), np.zeros(0, int)
        return tuple(np.concatenate(a) for a in (self.cells, self.spots, self.states, self.levels))


class Mesher:
    def __init__(self, dimension, assets, bounds, origin, tile_chunks=8, fluids=True, blend=2, small=True, light=False):
        """bounds: (x0, y0, z0, x1, y1, z1), upper ends exclusive."""
        self.dim, self.world, self.assets = dimension, dimension.world, assets
        self.baker = Baker(assets)
        self.bounds, self.origin = bounds, origin
        self.tile_chunks, self.fluids, self.blend, self.small = tile_chunks, fluids, blend, small
        self.light = light            # also read the light in the save and find the sources
        self.sources = Sources()
        self.materials = []           # texture ids; index = Mesh.mats
        self.tinted = set()           # texture ids that use the tint attribute
        self.glow = {}                # texture id -> emission 0..15 from the model
        self.flat = {}                # texture id -> True if all its faces are lit as if they faced up
        self.issues = {"unknown": Counter(), "special": Counter(), "hidden": Counter()}
        self.block_count = 0
        self._mat_index = {}
        self._baked = []
        self._colours = {}
        self._grow_tables()

    def aim(self, bounds):
        """Work on another box. Everything learned about blocks, and the material numbers, are kept."""
        self.bounds = bounds

    # -- per-state lookup tables ------------------------------------------------------

    def _grow_tables(self):
        states = self.world.registry.states
        for name, props in states[len(self._baked):]:
            if not self._baked:
                self._baked.append((Baked(), 0, 0.0, -1, False))    # air
                continue
            p = dict(props)
            fluid, height = 0, 0.0
            if name in ("minecraft:water", "minecraft:lava"):
                fluid = 1 if name.endswith("water") else 2
                level = int(p.get("level", 0))
                height = 8 / 9 if level == 0 or level >= 8 else (8 - level) / 9
            elif name in WATER_PLANTS or p.get("waterlogged", default_for(name, "waterlogged")) == "true":
                fluid, height = 1, 8 / 9
            baked = self.baker.bake(name, props)
            if not self.small and is_small(name, baked):
                baked = Baked()
            clear = bool(baked.full.all() and not baked.occludes.any())
            self._baked.append((baked, fluid, height, hash_name(name) if clear else -1,
                                clear and "leaves" in name))
        self.occ = np.array([b[0].occludes for b in self._baked])
        self.fluid = np.array([b[1] for b in self._baked], np.int8)
        self.height = np.array([b[2] for b in self._baked], np.float32)
        self.clear = np.array([b[3] for b in self._baked], np.int64)
        self.leaves = np.array([b[4] for b in self._baked])
        self.solid = self.occ.all(axis=1)
        if self.light:
            known = len(getattr(self, "spot", ()))
            self.emits = np.array([light.emission(n, dict(p)) for n, p in states], np.int16)
            self.modded = self.emits < 0
            new = [self._spot(s[0], b[0]) for s, b in zip(states[known:], self._baked[known:])]
            self.spot = np.array((list(self.spot) if known else []) + new, np.float64)
            self.kind = np.array([6 if e > 0 else 2 if "leaves" in s[0] else 0 if b[0].full.all() else 1
                                  for s, e, b in zip(states, self.emits, self._baked)], np.uint8)

    def _spot(self, name, baked):
        """Where in its block the light of a source is. NaN: this block is not in the model, so it gives no light."""
        quads = [q for alts in baked.parts for q in alts[0][1]]
        if name in ("minecraft:lava", "minecraft:light"):
            return 0.5, 0.5, 0.5
        if not quads:
            return (np.nan,) * 3
        glows = [q for q in quads if glow_strength(q.tex, q.glow)]
        v = np.array([q.verts for q in glows or quads], np.float64).reshape(-1, 3)
        low, high = v.min(axis=0), v.max(axis=0)
        x, y, z = (low + high) / 2
        if not glows:
            y = high[1] + 0.15              # its own sides would hide a light inside
        elif low[1] < 0.05 and high[1] < 0.9:
            y = high[1]                     # flames are at the top of torches, candles and campfires
        # A lamp right on a wall, such as at glow lichen, would make a small glaring spot on it.
        on_side = (high - low < 0.1) & ((low < 0.1) | (high > 0.9))
        return tuple(np.where(on_side, 0.5, (x, y, z)).tolist())

    def material(self, tex):
        i = self._mat_index.get(tex)
        if i is None:
            i = self._mat_index[tex] = len(self.materials)
            self.materials.append(tex)
        return i

    # -- volume loading ------------------------------------------------------------------

    def tiles(self):
        x0, _, z0, x1, _, z1 = self.bounds
        n = self.tile_chunks
        return [(tx, tz) for tz in range((z0 >> 4) // n, ((z1 - 1) >> 4) // n + 1)
                for tx in range((x0 >> 4) // n, ((x1 - 1) >> 4) // n + 1)]

    def _load(self, tx, tz):
        n = self.tile_chunks
        bx0, by0, bz0, bx1, by1, bz1 = self.bounds
        x0, x1 = max(bx0, tx * n * 16), min(bx1, (tx + 1) * n * 16)
        z0, z1 = max(bz0, tz * n * 16), min(bz1, (tz + 1) * n * 16)
        cx0, cx1 = (x0 - 1) >> 4, (x1 >> 4) + 1
        cz0, cz1 = (z0 - 1) >> 4, (z1 >> 4) + 1
        chunks = {(cx, cz): self.dim.chunk(cx, cz) for cz in range(cz0, cz1) for cx in range(cx0, cx1)}
        inner = [c for (cx, cz), c in chunks.items()
                 if c and x0 >> 4 <= cx <= (x1 - 1) >> 4 and z0 >> 4 <= cz <= (z1 - 1) >> 4]
        ys = [y for c in inner for y in c.sections if by0 >> 4 <= y <= (by1 - 1) >> 4]
        if not ys:
            return None
        y0, y1 = max(by0, min(ys) * 16), min(by1, max(ys) * 16 + 16)
        sy0, sy1 = (y0 - 1) >> 4, (y1 >> 4) + 1
        shape = ((sy1 - sy0) * 16, (cz1 - cz0) * 16, (cx1 - cx0) * 16)
        vol = np.zeros(shape, np.int32)
        bio = np.zeros(tuple(s // 4 for s in shape), np.int32)
        for (cx, cz), c in chunks.items():
            if not c:
                continue
            a, b = (cz - cz0) * 16, (cx - cx0) * 16
            for y, s in c.sections.items():
                if sy0 <= y < sy1:
                    h = (y - sy0) * 16
                    vol[h:h + 16, a:a + 16, b:b + 16] = s if isinstance(s, int) else s.reshape(16, 16, 16)
            for y, s in c.biomes.items():
                if sy0 <= y < sy1:
                    h = (y - sy0) * 4
                    bio[h:h + 4, a // 4:a // 4 + 4, b // 4:b // 4 + 4] = s if isinstance(s, int) else s.reshape(4, 4, 4)
        oy, oz, ox = y0 - 1 - sy0 * 16, z0 - 1 - cz0 * 16, x0 - 1 - cx0 * 16
        vol = vol[oy:oy + y1 - y0 + 2, oz:oz + z1 - z0 + 2, ox:ox + x1 - x0 + 2].copy()
        # Blocks past the selection count as air, so the cut comes out closed.
        if y0 == by0:
            vol[0] = 0
        if y1 == by1:
            vol[-1] = 0
        if z0 == bz0:
            vol[:, 0] = 0
        if z1 == bz1:
            vol[:, -1] = 0
        if x0 == bx0:
            vol[:, :, 0] = 0
        if x1 == bx1:
            vol[:, :, -1] = 0
        self._lit = None
        if self.light:
            lit = self._load_light(chunks, (sy0, sy1), cz0, cx0, shape)
            self._lit = lit[:, oy:oy + y1 - y0 + 2, oz:oz + z1 - z0 + 2, ox:ox + x1 - x0 + 2].reshape(2, -1)
        return vol, (x0 - 1, y0 - 1, z0 - 1), bio, (cx0 * 4, sy0 * 4, cz0 * 4)

    def _load_light(self, chunks, ys, cz0, cx0, shape):
        """Light levels from blocks and from the sky, as the game saved them."""
        dark = self.dim.key.endswith("the_nether")
        out = np.zeros((2, *shape), np.uint8)
        out[1] = 0 if dark else 15
        for (cx, cz), c in chunks.items():
            if not c or not c.light:
                continue
            a, b = (cz - cz0) * 16, (cx - cx0) * 16
            above = np.full((16, 16), 0 if dark else 15, np.uint8)
            for y in range(max(max(c.light) + 1, ys[1]) - 1, ys[0] - 1, -1):
                block, sky = c.light.get(y, (None, None))
                # Where a section says nothing about the sky, it is as bright as right above.
                sky = np.broadcast_to(above, (16, 16, 16)) if sky is None else light.nibbles(sky).reshape(16, 16, 16)
                above = sky[0]
                if ys[0] <= y < ys[1]:
                    h = (y - ys[0]) * 16
                    out[1, h:h + 16, a:a + 16, b:b + 16] = sky
                    if block is not None:
                        out[0, h:h + 16, a:a + 16, b:b + 16] = light.nibbles(block).reshape(16, 16, 16)
        return out

    # -- meshing ---------------------------------------------------------------------------

    def build(self, tx, tz):
        """Mesh for one tile, or None if there is nothing in it."""
        loaded = self._load(tx, tz)
        if loaded is None:
            return None
        vol, base, bio, bio_base = loaded
        self._grow_tables()
        self._bio = bio, bio_base
        sy, sz, sx = vol.shape
        flat = vol.reshape(-1)
        step = (-sx * sz, sx * sz, -sx, sx, -1, 1)

        self._flat = flat
        inside = np.zeros(vol.shape, bool)
        inside[1:-1, 1:-1, 1:-1] = vol[1:-1, 1:-1, 1:-1] != 0
        cells = np.flatnonzero(inside)
        self.block_count += len(cells)
        self._out = [], [], [], [], [], []
        if self.light:
            self._find_sources(flat, cells, step, base, vol.shape)
        if self.fluids:
            self._fluid_faces(flat, cells, step, base, vol.shape)

        # Blocks buried in solid blocks on all sides can never be seen.
        seen = np.zeros(len(cells), bool)
        for d in range(6):
            seen |= ~self.occ[flat[cells + step[d]], OPPOSITE[d]]
        cells = cells[seen]
        cells = cells[np.argsort(flat[cells], kind="stable")]
        ids, starts = np.unique(flat[cells], return_index=True)
        for sid, group in zip(ids.tolist(), np.split(cells, starts[1:])):
            baked = self._baked[sid][0]
            if baked.issue:
                self.issues[baked.issue][self.world.registry.states[sid][0]] += len(group)
            if baked.parts:
                self._state_faces(sid, baked, group, flat, step, base, vol.shape)
        if not self._out[0]:
            return None
        return Mesh(*(np.concatenate(a) if a else None for a in self._out))

    def _find_sources(self, flat, cells, step, base, shape):
        states = flat[cells]
        levels = self.emits[states].astype(np.int64)
        lit = self._lit[0]
        modded = np.flatnonzero(self.modded[states] & (lit[cells] > 0))
        levels[levels < 0] = 0
        if len(modded):
            # Light gets weaker with every block, so a block with no brighter neighbour must be a source.
            at = cells[modded]
            level = lit[at].astype(np.int64)
            level[np.max([lit[at + s] for s in step], axis=0) >= level + 1] = 0
            levels[modded] = level
        lava = self.fluid[states] == 2
        ok = (levels > 0) & ~np.isnan(self.spot[states][:, 0])
        if not self.fluids:
            ok &= ~lava
        cells, states, levels, lava = cells[ok], states[ok], levels[ok], lava[ok]
        # Sources walled in on all sides light up nothing.
        open_ = np.zeros(len(cells), bool)
        for d, s in enumerate(step):
            other = flat[cells + s]
            open_ |= ~self.occ[other, OPPOSITE[d]] & ~(lava & (self.fluid[other] == 2))
        cells, states, levels, lava = cells[open_], states[open_], levels[open_], lava[open_]
        if not len(cells):
            return
        pos = self._positions(cells, base, shape)
        spots = pos + self.spot[states]
        above = flat[cells + step[1]]
        spots[lava & ~self.occ[above, 0] & (self.fluid[above] != 2), 1] += 0.6     # over the surface, not in it
        self.sources.add(pos, spots, states, levels)

    def lamps(self, limit):
        """[(name, level, linear colour, joined area, positions n x 3, blocks per lamp n)] for the whole area."""
        cells, spots, states, levels = self.sources.arrays()
        self.source_count = len(cells)
        kinds, looks = {}, {}
        kind = np.zeros(len(cells), np.int64)
        for sid in np.unique(states).tolist():
            name = self.world.registry.states[sid][0]
            quads = [q for alts in self._baked[sid][0].parts for q in alts[0][1]]
            glows = [q for q in quads if glow_strength(q.tex, q.glow)] or quads
            looks[sid] = light.colour(name, [self.assets.texture(t) for t in sorted({q.tex for q in glows})])
        for sid, level in np.unique(np.column_stack([states, levels]), axis=0).tolist():
            name = self.world.registry.states[sid][0].split(":")[-1].replace("_wall_", "_")
            key = name, level, looks[sid]
            kind[(states == sid) & (levels == level)] = kinds.setdefault(key, len(kinds))
        groups = light.group(cells, spots, kind, [level for _, level, _ in kinds], limit)
        return [(name, level, look, groups[k][2], spots[groups[k][0]] - self.origin, groups[k][1])
                for (name, level, look), k in kinds.items() if k in groups]

    def light_up_mods(self):
        """Let plain cubes from mods glow if the save says that they give off light."""
        _, _, states, levels = self.sources.arrays()
        for sid in np.unique(states[self.modded[states]] if len(states) else states).tolist():
            _, props = self.world.registry.states[sid]
            baked = self._baked[sid][0]
            if baked.full.all() and not {"facing", "axis"} & set(dict(props)):
                level = int(levels[states == sid].max())
                for tex in {q.tex for alts in baked.parts for q in alts[0][1]}:
                    self.glow[tex] = max(level, self.glow.get(tex, 0))

    def _shade(self, cells, corners, outside, step):
        """Smooth light at the corners of faces: the mean of the open blocks around each corner, as in the game.

        corners: 4, 3 within the block. outside: (axis, side) if the face is on the side of its block, or None.
        """
        out = np.empty((len(cells), 4, 2), np.uint8)
        if outside is None:
            for i in (0, 1):
                out[:, :, i] = self._lit[i][cells][:, None]
            return out
        axis, side = outside
        stride = {0: step[5], 1: step[1], 2: step[3]}
        face = cells + side * stride[axis]
        others = [a for a in (0, 1, 2) if a != axis]
        for i, corner in enumerate(corners):
            ways = [(0,) + ((-1,) if corner[a] < 0.01 else (1,) if corner[a] > 0.99 else ()) for a in others]
            total, weight = np.zeros((2, len(cells)), np.float32), np.zeros(len(cells), np.float32)
            for a in ways[0]:
                for b in ways[1]:
                    at = face + a * stride[others[0]] + b * stride[others[1]]
                    use = np.ones(len(at), bool) if a == b == 0 else ~self.solid[self._flat[at]]
                    weight += use
                    for k in (0, 1):
                        total[k] += self._lit[k][at] * use
            out[:, i] = np.rint(total / weight).T
        return out

    @staticmethod
    def _positions(cells, base, shape):
        y, rest = np.divmod(cells, shape[1] * shape[2])
        z, x = np.divmod(rest, shape[2])
        return np.stack([x + base[0], y + base[1], z + base[2]], axis=1)

    def _state_faces(self, sid, baked, cells, flat, step, base, shape):
        pos = self._positions(cells, base, shape)
        rel = (pos - self.origin).astype(np.float32)
        if baked.jitter:
            rel = rel + jitter(pos)
        visible, colours = {}, {}
        for part, alts in enumerate(baked.parts):
            if len(alts) > 1:
                total = np.cumsum([w for w, _ in alts])
                pick = np.searchsorted(total, position_hash(pos, part) % total[-1], side="right")
            for i, (_, quads) in enumerate(alts):
                chosen = pick == i if len(alts) > 1 else None
                for q in quads:
                    if q.cull >= 0 and q.cull not in visible:
                        visible[q.cull] = self._visible(sid, q.cull, flat[cells + step[q.cull]])
                    show = visible.get(q.cull)
                    if chosen is not None:
                        show = chosen if show is None else show & chosen
                    at = rel if show is None else rel[show]
                    if not len(at):
                        continue
                    self.flat[q.tex] = q.flat and self.flat.get(q.tex, True)
                    if q.glow:
                        self.glow[q.tex] = max(q.glow, self.glow.get(q.tex, 0))
                    tint = WHITE
                    if q.tint is not None:
                        self.tinted.add(q.tex)
                        if isinstance(q.tint, str):
                            if q.tint not in colours:
                                colours[q.tint] = self._biome_tint(q.tint, pos)
                            tint = colours[q.tint] if show is None else colours[q.tint][show]
                        else:
                            tint = q.tint
                    self._emit(at[:, None] + q.verts.astype(np.float32), q.uv, q.tex, tint)
                    if self.light:
                        mine = cells if show is None else cells[show]
                        kind = self.kind[sid]
                        if kind < 2 and self.assets.texture(q.tex).alpha == "blend":
                            kind = 5
                        self._emit_light(self._shade(mine, q.verts, side_of(q.verts), step),
                                         max(0, self.emits[sid]), kind)

    def _visible(self, sid, d, other):
        hidden = self.occ[other, OPPOSITE[d]]
        if self.leaves[sid]:
            # Touching leaves would put two faces in the same place: keep one.
            if d in (0, 2, 4):
                hidden = hidden | self.leaves[other]
        elif self.clear[sid] >= 0:
            hidden = hidden | (self.clear[other] == self.clear[sid])
        return ~hidden

    def _emit(self, verts, uv, tex, tint):
        n = len(verts)
        t = self.assets.texture(tex)
        uv = np.broadcast_to(np.asarray(uv, np.float32), (n, 4, 2)) / 16
        out = np.empty((n, 4, 2), np.float32)
        out[:, :, 0] = uv[:, :, 0]
        out[:, :, 1] = 1 - (t.frame + uv[:, :, 1]) / t.frames
        self._out[0].append(verts.astype(np.float32))
        self._out[1].append(out)
        self._out[2].append(np.full(n, self.material(tex), np.int32))
        self._out[3].append(np.broadcast_to(np.asarray(tint, np.float32), (n, 3)))

    def _emit_light(self, levels, own, kind):
        n = len(levels)
        self._out[4].append(np.concatenate([levels, np.full((n, 4, 1), own, np.uint8)], axis=2))
        self._out[5].append(np.full(n, kind, np.uint8))

    # -- water and lava ------------------------------------------------------------------------

    def _fluid_faces(self, flat, cells, step, base, shape):
        kinds = self.fluid[flat[cells]]
        up, south, east = step[1], step[3], step[5]
        size = len(flat)
        for kind, tex in FLUIDS.items():
            c = cells[kinds == kind]
            if not len(c):
                continue
            same = [self.fluid[flat[c + s]] == kind for s in step]
            hidden = [self.occ[flat[c + s], OPPOSITE[d]] for d, s in enumerate(step)]
            show = [~(same[d] | hidden[d]) for d in range(6)]
            keep = np.logical_or.reduce(show)
            c = c[keep]
            if not len(c):
                continue
            show = [s[keep] for s in show]
            corner = {}
            for dx in (0, 1):
                for dz in (0, 1):
                    total, weight = np.zeros(len(c)), np.zeros(len(c))
                    top = same[1][keep].copy()
                    for ox in (dx - 1, dx):
                        for oz in (dz - 1, dz):
                            n = c + ox * east + oz * south
                            fl = self.fluid[flat[n]] == kind
                            top |= fl & (self.fluid[flat[np.minimum(n + up, size - 1)]] == kind)
                            h = self.height[flat[n]]
                            w = np.where(fl, np.where(h >= 0.8, 10, 1), np.where(self.solid[flat[n]], 0, 1))
                            total += np.where(fl, h, 0) * w
                            weight += w
                    corner[dx, dz] = np.where(top, 1.0, total / np.maximum(weight, 1))
            pos = self._positions(c, base, shape)
            rel = (pos - self.origin).astype(np.float32)
            if kind == 1:
                self.tinted.add(tex)
                tint = self._biome_tint("water", pos)
            for d in range(6):
                s = show[d]
                if not s.any():
                    continue
                v = np.repeat(CORNERS[d][None].astype(np.float32), int(s.sum()), axis=0)
                uv = np.empty((len(v), 4, 2), np.float32)
                for i, (x, y, z) in enumerate(CORNERS[d].tolist()):
                    h = corner[x, z][s] if y else 0.0
                    v[:, i, 1] = h
                    if d < 2:
                        uv[:, i] = x * 16, z * 16
                    else:
                        uv[:, i, 0] = (x if d in (2, 3) else z) * 16
                        uv[:, i, 1] = 16 - np.asarray(h) * 16
                if d >= 2:
                    # Keep clear of glass or other blocks touching the fluid.
                    v[:, :, 0 if d >= 4 else 2] += 0.001 if d in (2, 4) else -0.001
                self._emit(rel[s][:, None] + v, uv, tex, tint[s] if kind == 1 else WHITE)
                if self.light:
                    self._emit_light(self._shade(c[s], CORNERS[d], side_of(CORNERS[d]), step),
                                     15 if kind == 2 else 0, 4 if kind == 2 else 3)

    # -- biome colours ---------------------------------------------------------------------------

    def _biome_tint(self, kind, pos):
        """Average biome colour around each block, like the game's biome blend."""
        bio, (bx, by, bz) = self._bio
        table = self._colour_table(kind)
        y = np.clip((pos[:, 1] >> 2) - by, 0, bio.shape[0] - 1)
        total = np.zeros((len(pos), 3), np.float32)
        r = self.blend
        for dz in range(-r, r + 1):
            z = np.clip(((pos[:, 2] + dz) >> 2) - bz, 0, bio.shape[1] - 1)
            for dx in range(-r, r + 1):
                x = np.clip(((pos[:, 0] + dx) >> 2) - bx, 0, bio.shape[2] - 1)
                total += table[bio[y, z, x]]
        return total / (2 * r + 1) ** 2

    def _colour_table(self, kind):
        names = self.world.biomes
        rows = self._colours.setdefault(kind, [])
        for name in names[len(rows):]:
            rows.append(self._biome_colour(kind, name))
        return np.array(rows, np.float32)

    def _biome_colour(self, kind, name):
        ns, _, short = name.partition(":")
        data = self.assets.json(f"data/{ns}/worldgen/biome/{short}.json") or {}
        fx = data.get("effects") or {}
        field = {"grass": "grass_color", "foliage": "foliage_color", "dry": "dry_foliage_color",
                 "water": "water_color"}[kind]
        modifier = fx.get("grass_color_modifier", "none") if kind == "grass" else "none"
        try:
            if modifier == "swamp":
                return rgb(0x6A7039)
            if field in fx:
                return rgb(fx[field])
        except (ValueError, TypeError):
            pass
        if kind == "water":
            return rgb(0x3F76E4)
        t = min(1.0, max(0.0, float(data.get("temperature", 0.8))))
        rain = min(1.0, max(0.0, float(data.get("downfall", 0.4)))) * t
        px = self.assets.texture("colormap/" + {"dry": "dry_foliage"}.get(kind, kind)).pixels
        if px is None or px.shape[0] < 256 or px.shape[1] < 256:
            return rgb({"grass": 0x91BD59, "foliage": 0x77AB2F, "dry": 0xA17448}[kind])
        c = tuple(px[int((1 - rain) * 255), int((1 - t) * 255), :3] / 255.0)
        if modifier == "dark_forest":
            c = tuple((a + b) / 2 for a, b in zip(c, rgb(0x28340A)))
        return c


def side_of(verts):
    """(axis, -1 or 1) if a face lies on the side of its block, else None."""
    for axis in range(3):
        flat = verts[:, axis]
        if np.ptp(flat) < 1e-4 and np.ptp(verts[:, axis - 1]) > 1e-4 and np.ptp(verts[:, axis - 2]) > 1e-4:
            return (axis, -1) if flat[0] < 0.01 else (axis, 1) if flat[0] > 0.99 else None
    return None


def is_small(name, baked):
    """Plants, torches, rails, carpets, signs and the like: things that fill next to nothing of their block."""
    quads = [q for alts in baked.parts for q in alts[0][1]]
    if name.endswith(("_bars", "ladder")):          # sheets as well, but parts of buildings
        return False
    if not quads or baked.occludes.any() or baked.full.any():
        return False
    v = np.array([q.verts for q in quads], np.float64)
    normal = np.cross(v[:, 2] - v[:, 0], v[:, 3] - v[:, 1]) / 2
    area = np.linalg.norm(normal, axis=1)
    normal /= np.maximum(area, 1e-9)[:, None]
    # Only sides with a counterpart straight behind them enclose anything. Sheets, like leaves of grass, do not.
    apart = v.mean(axis=1)[:, None] - v.mean(axis=1)[None]
    depth = (apart * normal[:, None]).sum(axis=2)
    beside = np.linalg.norm(apart - depth[:, :, None] * normal[:, None], axis=2)
    pair = (normal @ normal.T < -0.99) & (depth > 0.01) & (beside < 0.01)
    solid = pair.any(axis=1)
    if not solid.any():
        return True
    axis = np.abs(normal).argmax(axis=1)
    thick = np.where(pair, depth, 0).max(axis=1)
    volume = max((area * thick)[axis == i].sum() for i in range(3))
    span = np.ptp(v[solid].reshape(-1, 3), axis=0)
    beam = volume > 0.01 and span[1] > 0.1 and span.max() > 0.99     # fences, gates, panes, bars
    return bool(volume < SMALL and not beam)


def hash_name(name):
    h = 0
    for ch in name:
        h = (h * 31 + ord(ch)) & 0x7FFFFFFFFFFFFF
    return h


def position_seed(x, y, z):
    """The game's own per-position seed (wraps like Java's long)."""
    with np.errstate(over="ignore"):
        s = (x * 3129871).astype(np.int32).astype(np.int64) ^ z * np.int64(116129781) ^ y
        return (s * s * np.int64(42317861) + s * np.int64(11)) >> np.int64(16)


def position_hash(pos, salt):
    p = pos.astype(np.int64)
    return (position_seed(p[:, 0], p[:, 1], p[:, 2]) >> np.int64(5 + salt)) & 0xFFFF


def jitter(pos):
    p = pos.astype(np.int64)
    s = position_seed(p[:, 0], np.zeros(len(p), np.int64), p[:, 2])
    out = np.zeros((len(p), 3), np.float32)
    out[:, 0] = ((s & 15) / 15 - 0.5) * 0.5
    out[:, 2] = ((s >> 8 & 15) / 15 - 0.5) * 0.5
    return out
