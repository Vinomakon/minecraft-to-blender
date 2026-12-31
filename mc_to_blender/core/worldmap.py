"""Pictures of a world: a map from above and a cut through the ground.

Works on one chunk at a time, so that a window can show the map while it grows.
Nothing here is thread safe: give every WorldMap to one thread. Tiles are only
ever filled in, so another thread may look at them.
"""
import os

import numpy as np

from . import looks
from .job import load_assets
from .mesher import WATER_PLANTS, Mesher, is_small
from .world import World

TILE = 512                  # blocks along a tile, one region file
NOTHING = -32768            # height of a column without blocks
HIGHEST = 32767             # as a cut: nothing is cut off
UNSEEN = {"minecraft:barrier", "minecraft:light", "minecraft:structure_void", "minecraft:moving_piston"}
WATER = WATER_PLANTS | {"minecraft:water"}
TINTS = (None, "grass", "foliage", "dry", "water")
VOID = (255, 255, 255, 14)  # explored, but no blocks
CAVE = (22, 22, 28, 255)


CHUNKS = 32                 # chunks along a tile
UNREAD, EMPTY = 1 << 20, 1 << 21    # instead of a cut height in Region.cut
COARSE = 8                  # chunks between the first samples of a big world


class Tile:
    """512 x 512 columns in full detail. Arrays are ordered z, x."""

    def __init__(self):
        n = TILE
        self.height = np.full((n, n), NOTHING, np.int16)    # top visible block below the cut
        self.roof = np.full((n, n), NOTHING, np.int16)      # top block without any cut
        self.state = np.zeros((n, n), np.int32)             # block at `height`, index into registry.states
        self.colour = np.zeros((n, n, 3), np.uint8)         # before shading
        self.image = np.zeros((n, n, 4), np.uint8)          # RGBA, clear where nothing was read
        self.done = np.zeros((CHUNKS, CHUNKS), bool)


class Region:
    """What is known about each of 32 x 32 chunks, and one pixel for each. Small, so it is never dropped."""

    def __init__(self, exists):
        self.exists = exists
        self.cut = np.where(exists, UNREAD, EMPTY).astype(np.int32)     # cut height it was last read with
        self.peak = np.full(exists.shape, NOTHING, np.int16)            # highest block
        self.image = np.zeros((*exists.shape, 4), np.uint8)
        self.height = np.full(exists.shape, NOTHING, np.int16)
        self.guess = np.full(exists.shape, 99, np.uint8)    # 1 = really read, else distance to its sample


class WorldMap:
    def __init__(self, settings):
        self.settings = settings
        self.world = World(settings.world_path)
        self.dim = self.world.dimensions.get(settings.dimension) or next(iter(self.world.dimensions.values()))
        self.assets = load_assets(settings)
        self.tiles = {}             # (region x, region z) -> Tile, the ones in full detail
        self.regions = self._find_regions()
        self._mesher = Mesher(self.dim, self.assets, (0,) * 6, np.zeros(3, int))
        self._seen = self._water = np.zeros(0, bool)
        self._known = np.zeros(0, bool)
        self._rgb = np.zeros((0, 3), np.float32)
        self._tint = np.zeros(0, np.int8)
        self._range = None

    def close(self):
        self.world.close()
        self.assets.close()

    # -- what there is -----------------------------------------------------------------

    def _find_regions(self):
        out = {}
        for rx, rz in self.dim.regions():
            try:
                with open(os.path.join(self.dim.folder, f"r.{rx}.{rz}.mca"), "rb") as f:
                    out[rx, rz] = Region((np.frombuffer(f.read(4096), ">u4") != 0).reshape(CHUNKS, CHUNKS))
            except (OSError, ValueError):
                continue
        return out

    def pending(self, top, detail=None):
        """[n, 2] chunks whose picture is missing or was made with another cut that matters.

        `detail`: (x0, z0, x1, z1) in blocks, where a single pixel per chunk is not enough.
        """
        out = [np.zeros((0, 2), np.int64)]
        for (rx, rz), r in list(self.regions.items()):
            todo = r.cut == UNREAD
            todo |= (r.cut < UNREAD) & (r.cut != top) & (r.peak > np.minimum(r.cut, top))
            x, z = rx * TILE, rz * TILE
            if detail and x < detail[2] and x + TILE > detail[0] and z < detail[3] and z + TILE > detail[1]:
                tile = self.tiles.get((rx, rz))
                todo |= (r.cut < UNREAD) & ~(tile.done if tile else np.zeros_like(todo))
            cz, cx = np.nonzero(todo)
            out.append(np.stack([cx + rx * CHUNKS, cz + rz * CHUNKS], axis=1))
        return np.concatenate(out)

    def extent(self):
        """(x0, z0, x1, z1) in blocks around everything explored, as far as is known."""
        boxes = []
        for (rx, rz), r in list(self.regions.items()):
            cz, cx = np.nonzero(r.cut != EMPTY)
            if len(cx):
                boxes.append((rx * 32 + cx.min(), rz * 32 + cz.min(), rx * 32 + cx.max() + 1, rz * 32 + cz.max() + 1))
        if not boxes:
            return -64, -64, 64, 64
        b = np.array(boxes) * 16
        return int(b[:, 0].min()), int(b[:, 1].min()), int(b[:, 2].max()), int(b[:, 3].max())

    def explored(self, x0, z0, width, length):
        """How many columns of an area lie in explored chunks that have blocks."""
        total = 0
        for (rx, rz), r in list(self.regions.items()):
            if x0 < (rx + 1) * TILE and x0 + width > rx * TILE and z0 < (rz + 1) * TILE and z0 + length > rz * TILE:
                at = np.arange(CHUNKS) * 16
                w = np.clip(np.minimum(at + 16, x0 + width - rx * TILE) - np.maximum(at, x0 - rx * TILE), 0, 16)
                h = np.clip(np.minimum(at + 16, z0 + length - rz * TILE) - np.maximum(at, z0 - rz * TILE), 0, 16)
                bare = (r.cut < UNREAD) & (r.peak == NOTHING)
                total += int((((r.cut != EMPTY) & ~bare) * w[None] * h[:, None]).sum())
        return total

    def y_range(self):
        """(lowest, highest) layer this dimension can have."""
        return self._range or (-64, 319)

    # -- blocks to colours ----------------------------------------------------------------

    def _grow(self):
        states = self.world.registry.states
        n = len(self._seen)
        if n == len(states):
            return
        names = [name for name, _ in states[n:]]
        seen = [i > 0 and name not in UNSEEN for i, name in enumerate(names, n)]
        if not self.settings.small:
            seen = [ok and (name in WATER or not is_small(name, self._mesher.baker.bake(name, props)))
                    for ok, (name, props) in zip(seen, states[n:])]
        self._seen = np.append(self._seen, seen)
        self._water = np.append(self._water, [name in WATER for name in names])
        more = len(names)
        self._known = np.append(self._known, np.zeros(more, bool))
        self._rgb = np.concatenate([self._rgb, np.zeros((more, 3), np.float32)])
        self._tint = np.append(self._tint, np.zeros(more, np.int8))

    def _learn(self, ids):
        for i in np.unique(ids[~self._known[ids]]).tolist():
            colour, tint = self._state_colour(*self.world.registry.states[i])
            self._rgb[i], self._tint[i], self._known[i] = colour, TINTS.index(tint), True

    def _state_colour(self, name, props):
        """(average colour from above, kind of biome tint) of a block state."""
        if name in WATER:
            return (0.85, 0.85, 0.85), "water"
        if name == "minecraft:lava":
            return self._average("minecraft:block/lava_still", None)[0], None
        baked = self._mesher.baker.bake(name, props)
        quads = [q for alts in baked.parts for q in alts[0][1]]
        top = []
        for q in quads:
            n = np.cross(q.verts[1] - q.verts[0], q.verts[3] - q.verts[0])
            size = np.linalg.norm(n)
            if size > 1e-9 and n[1] / size > 0.9:
                top.append((float(q.verts[:, 1].max()), size, q))
        if top:
            level = max(y for y, _, _ in top)
            chosen = [(size, q) for y, size, q in top if y > level - 0.01]
            if sum(size for size, _ in chosen) < 0.05:      # a torch, say: show the whole of it
                chosen = [(1, q) for q in quads]
        else:
            chosen = [(1, q) for q in quads]
        total, weight, tints = np.zeros(3), 0.0, {}
        for size, q in chosen:
            colour, cover = self._average(q.tex, q.uv)
            if q.tint is not None and not isinstance(q.tint, str):
                colour = colour * q.tint
            w = size * cover
            total, weight = total + colour * w, weight + w
            kind = q.tint if isinstance(q.tint, str) else None
            tints[kind] = tints.get(kind, 0) + w
        if not weight:
            return looks.missing_colour(name) if name != "minecraft:end_portal" else (0, 0, 0), None
        return total / weight, max(tints, key=tints.get)

    def _average(self, tex, uv):
        """(colour, covered share) of a piece of a texture, first animation frame."""
        t = self.assets.texture(tex)
        if t.pixels is None:
            return np.array(looks.missing_colour(tex)), 1.0
        h = t.pixels.shape[0] // t.frames
        px = t.pixels[t.frame * h:(t.frame + 1) * h]
        if uv is not None:
            size = np.array((px.shape[1], h)) / 16
            lo = np.floor(uv.min(axis=0) * size + 1e-3).astype(int).clip(0)
            hi = np.maximum(np.ceil(uv.max(axis=0) * size - 1e-3).astype(int), lo + 1)
            piece = px[lo[1]:hi[1], lo[0]:hi[0]]
            px = piece if piece.size else px
        alpha = px[:, :, 3:] / 255
        cover = alpha.mean()
        return (px[:, :, :3] / 255 * alpha).mean(axis=(0, 1)) / max(cover, 1e-6), float(cover)

    def _coloured(self, chunk, ids, x, y, z):
        """Colours for blocks at x, y, z (x and z inside the chunk), with biome tint."""
        self._learn(ids)
        out = self._rgb[ids]
        tints = self._tint[ids]
        for kind in np.unique(tints[tints > 0]).tolist():
            at = np.flatnonzero(tints == kind)
            out[at] *= self._mesher._colour_table(TINTS[kind])[self._biomes(chunk, x[at], y[at], z[at])]
        return out

    @staticmethod
    def _biomes(chunk, x, y, z):
        out = np.zeros(len(x), np.int32)
        if not chunk.biomes:
            return out
        section = np.clip(y >> 4, min(chunk.biomes), max(chunk.biomes))
        for s in np.unique(section).tolist():
            b = chunk.biomes.get(s, 0)
            at = section == s
            out[at] = b if isinstance(b, int) else b[((y[at] >> 2 & 3) << 4) + ((z[at] >> 2) << 2) + (x[at] >> 2)]
        return out

    # -- the map ------------------------------------------------------------------------------

    def _surface(self, chunk, top, fluids=True):
        """(height, state, ground height, ground state) per column; 'ground' looks through water."""
        self._grow()
        height, state = np.full(256, NOTHING, np.int32), np.zeros(256, np.int32)
        ground, under = height.copy(), state.copy()
        for sy in sorted(chunk.sections, reverse=True):
            base = sy * 16
            if top is not None and base > top:
                continue
            s = chunk.sections[sy]
            rows = 16 if top is None else min(16, top - base + 1)
            if isinstance(s, int):
                if not self._seen[s]:
                    continue
                s = np.full((1, 256), s, np.int32)      # only its top layer can be seen
                base += rows - 1
            else:
                s = s.reshape(16, 256)[:rows]
            s = s[::-1]
            seen, solid = self._seen[s], self._seen[s] & ~self._water[s]
            for hit, h, ids in ((seen if fluids else solid, height, state), (solid, ground, under)):
                first = hit.argmax(axis=0)
                new = np.flatnonzero((h == NOTHING) & hit.any(axis=0))
                h[new] = base + len(s) - 1 - first[new]
                ids[new] = s[first[new], new]
            if (ground != NOTHING).all():
                break
        return height, state, ground, under

    def _chunk(self, cx, cz):
        chunk = self.dim.chunk(cx, cz)
        if chunk is not None and (chunk.biomes or chunk.sections):
            keys = chunk.biomes or chunk.sections
            low, high = min(keys) * 16, max(keys) * 16 + 15
            if self._range:
                low, high = min(low, self._range[0]), max(high, self._range[1])
            self._range = low, high
        return chunk

    def read(self, cx, cz, top=None, detail=True):
        """Put one chunk on the map, cut off above `top`. False if it has no finished terrain.

        Without `detail` only the one pixel per chunk is kept, which needs little memory.
        """
        key = cx >> 5, cz >> 5
        region = self.regions.get(key)
        if region is None or region.cut[cz & 31, cx & 31] == EMPTY:
            return False
        chunk = self._chunk(cx, cz)
        here = cz & 31, cx & 31
        if chunk is None:
            region.cut[here], region.image[here], region.height[here], region.guess[here] = EMPTY, 0, NOTHING, 1
            return False
        fluids = self.settings.fluids
        x0, z0 = (cx & 31) * 16, (cz & 31) * 16
        area = slice(z0, z0 + 16), slice(x0, x0 + 16)
        tile = self.tiles.get(key)
        if tile is None and detail:
            tile = self.tiles.setdefault(key, Tile())
        first = region.cut[here] == UNREAD or tile is not None and not tile.done[here]
        roof = self._surface(chunk, None)[0] if first else None
        if first:
            region.peak[here] = roof.max()
        height, state, ground, under = self._surface(chunk, top, fluids)
        colour = np.zeros((256, 3), np.float32)
        some = np.flatnonzero(height != NOTHING)
        if len(some):
            x, z = some & 15, some >> 4
            colour[some] = self._coloured(chunk, state[some], x, height[some], z)
            wet = some[self._water[state[some]]]
            if len(wet):
                depth = np.where(ground[wet] == NOTHING, 30, height[wet] - ground[wet])[:, None]
                deep = 1 - np.exp(-depth / 7)
                water = colour[wet] * (1 - 0.45 * deep)
                floor = water
                bed = np.flatnonzero(ground[wet] != NOTHING)
                if len(bed):
                    at = wet[bed]
                    floor = water.copy()
                    floor[bed] = self._coloured(chunk, under[at], at & 15, ground[at], at >> 4)
                share = 0.5 + 0.5 * deep
                colour[wet] = floor * (1 - share) + water * share
        self._overview(region, cx, cz, height, colour)
        region.cut[here] = HIGHEST if top is None else top
        if tile is not None:
            if first:
                tile.roof[area] = roof.reshape(16, 16)
            tile.height[area] = height.reshape(16, 16)
            tile.state[area] = state.reshape(16, 16)
            tile.colour[area] = np.clip(colour * 255 + 0.5, 0, 255).reshape(16, 16, 3)
            tile.done[here] = True
            for dx, dz in ((0, 0), (1, 0), (0, 1)):     # neighbours take their shade from this chunk's edge
                self._shade(cx + dx, cz + dz)
        return True

    @staticmethod
    def _overview(region, cx, cz, height, colour):
        """One pixel for the chunk, which also stands in for neighbours that were not read yet."""
        x, z = cx & 31, cz & 31
        some = height != NOTHING
        pixel, h = VOID, NOTHING
        if some.any():
            pixel, h = (*np.clip(colour[some].mean(axis=0) * 255 + 0.5, 0, 255).astype(int), 255), np.median(height[some])
        step = COARSE
        while x % step or z % step:
            step //= 2
        at = slice(z, z + step), slice(x, x + step)
        fill = (region.guess[at] > step) & region.exists[at]
        fill[0, 0] = True
        region.image[at][fill] = pixel
        region.height[at][fill] = h
        region.guess[at][fill] = step
        region.guess[z, x] = 1

    def _shade(self, cx, cz):
        tile = self.tiles.get((cx >> 5, cz >> 5))
        if tile is None or not tile.done[cz & 31, cx & 31]:
            return
        x0, z0 = (cx & 31) * 16, (cz & 31) * 16
        area = slice(z0, z0 + 16), slice(x0, x0 + 16)
        h = tile.height[area].astype(np.int32)
        padded = np.pad(h, ((1, 0), (1, 0)), mode="edge")
        north, west = self.tiles.get((cx >> 5, (cz - 1) >> 5)), self.tiles.get(((cx - 1) >> 5, cz >> 5))
        if north is not None and north.done[(cz - 1) & 31, cx & 31]:
            padded[0, 1:] = north.height[(z0 - 1) % TILE, x0:x0 + 16]
        if west is not None and west.done[cz & 31, (cx - 1) & 31]:
            padded[1:, 0] = west.height[z0:z0 + 16, (x0 - 1) % TILE]
        steps = np.zeros((16, 16), np.float32)
        for other in (padded[:-1, 1:], padded[1:, :-1]):
            steps += np.where((other == NOTHING) | (h == NOTHING), 0, h - other)
        light = 1 + 0.26 * np.tanh(steps / 2.2)
        # Higher ground is a little brighter.
        light *= 0.94 + 0.12 * np.clip((h - 50) / 120, 0, 1)
        out = np.empty((16, 16, 4), np.uint8)
        out[:, :, :3] = np.clip(tile.colour[area] * light[:, :, None] + 0.5, 0, 255)
        out[:, :, 3] = 255
        out[h == NOTHING] = VOID
        tile.image[area] = out

    def sample(self, xs, zs):
        """(height [z, x], colour [z, x, 3] of 0..1) for sorted columns and rows, as far as they are known."""
        height = np.full((len(zs), len(xs)), NOTHING, np.int32)
        colour = np.zeros((len(zs), len(xs), 3), np.uint8)
        for (rx, rz), region in list(self.regions.items()):
            a, b = np.searchsorted(xs, (rx * TILE, rx * TILE + TILE))
            c, d = np.searchsorted(zs, (rz * TILE, rz * TILE + TILE))
            if a == b or c == d:
                continue
            at = np.ix_(zs[c:d] - rz * TILE, xs[a:b] - rx * TILE)
            small = at[0] >> 4, at[1] >> 4
            h, rgb = region.height[small].astype(np.int32), region.image[small][:, :, :3]
            tile = self.tiles.get((rx, rz))
            if tile is not None:
                done = tile.done[small]
                h = np.where(done, tile.height[at], h)
                rgb = np.where(done[:, :, None], tile.colour[at], rgb)
            height[c:d, a:b], colour[c:d, a:b] = h, rgb
        return height, colour / np.float32(255)

    def at(self, x, z):
        """(height, block name) at a column, or None where nothing is known."""
        return look_up(self.tiles, self.world.registry.states, x, z)

    def roofs(self, x0, z0, width, length):
        """[length, width] top blocks of an area without any cut, as far as it was read."""
        out = np.full((length, width), NOTHING, np.int16)
        for (rx, rz), tile in self.tiles.items():
            ax, az = max(x0, rx * TILE), max(z0, rz * TILE)
            bx, bz = min(x0 + width, (rx + 1) * TILE), min(z0 + length, (rz + 1) * TILE)
            if ax < bx and az < bz:
                out[az - z0:bz - z0, ax - x0:bx - x0] = tile.roof[az - rz * TILE:bz - rz * TILE,
                                                                 ax - rx * TILE:bx - rx * TILE]
        return out

    # -- where to begin -------------------------------------------------------------------------

    def start(self, x, z, size=128, limit=6000):
        """(west, north, width, length, lowest, highest): a first area that has blocks in it."""
        half = size // 2
        area = x - half, z - half, size, size
        roofs = self._read_area(*area)
        if (roofs != NOTHING).mean() < 0.2:
            # Little or nothing here: go to the nearest blocks and frame them.
            near = self._nearest(roofs, area, x, z, limit)
            if near:
                x0, z0 = near[0] - size, near[1] - size
                roofs = self._read_area(x0, z0, 2 * size, 2 * size)
                spans = []
                for start, at, axis in ((x0, near[0], 0), (z0, near[1], 1)):
                    used = np.flatnonzero((roofs != NOTHING).any(axis=axis)) + start
                    if np.ptp(used) + 9 <= size:
                        spans.append((int(used[0]) - 4, int(np.ptp(used)) + 9))
                    else:
                        spans.append((at - half, size))
                area = spans[0][0], spans[1][0], spans[0][1], spans[1][1]
                roofs = self.roofs(*area)
        low, high = self.y_range()
        found = roofs[roofs != NOTHING]
        first = low
        if len(found):
            middle = int(np.median(found))
            if low < 40 < middle and high > 200:
                first = 40                  # leaves out most caves
            if self._closed(area):
                high = middle - 37          # under the Nether's roof
        return *area, first, high

    def _nearest(self, roofs, area, x, z, limit):
        """(x, z) of the column with blocks that is closest to a place, or None."""
        order = [(0, 0)]
        if (roofs == NOTHING).all():
            chunks = self.pending(HIGHEST)
            far = ((chunks * 16 + 8 - (x, z)) ** 2).sum(axis=1)
            order = chunks[np.argsort(far, kind="stable")[:limit]].tolist()
        for cx, cz in order:
            if (roofs == NOTHING).all():
                if not self.read(cx, cz):
                    continue
                area = cx * 16, cz * 16, 16, 16
                roofs = self.roofs(*area)
            rows, cols = np.nonzero(roofs != NOTHING)
            if len(rows):
                best = np.argmin((cols + area[0] - x) ** 2 + (rows + area[1] - z) ** 2)
                return int(cols[best]) + area[0], int(rows[best]) + area[1]
        return None

    def _read_area(self, x0, z0, width, length):
        for cz in range(z0 >> 4, (z0 + length - 1 >> 4) + 1):
            for cx in range(x0 >> 4, (x0 + width - 1 >> 4) + 1):
                self.read(cx, cz)
        return self.roofs(x0, z0, width, length)

    def _closed(self, area):
        """Is there a bedrock ceiling?"""
        x0, z0, width, length = area
        found = [self.at(x, z) for z in range(z0, z0 + length, 8) for x in range(x0, x0 + width, 8)]
        found = [f for f in found if f and f[1]]
        return bool(found) and sum(n == "minecraft:bedrock" and h > 60 for h, n in found) > len(found) / 2

    # -- the cut --------------------------------------------------------------------------------

    def profile(self, x0, z0, width, length, samples=640):
        """The ground along the middle of an area, on its longer side."""
        low, high = self.y_range()
        along_x = width >= length
        size, start = (width, x0) if along_x else (length, z0)
        roofs = self.roofs(x0, z0, width, length)
        if not along_x:
            roofs = roofs.T
        line = len(roofs) // 2
        if (roofs[line] == NOTHING).all():      # nothing in the middle: cut where most blocks are
            line = int((roofs != NOTHING).sum(axis=1).argmax()) or line
        line += z0 if along_x else x0
        where = start + (np.arange(min(size, samples)) + 0.5) * size / min(size, samples)
        where = np.floor(where).astype(np.int64)
        tall = high - low + 1
        image = np.zeros((tall, len(where), 4), np.uint8)
        for c in np.unique(where >> 4).tolist():
            chunk = self._chunk(c, line >> 4) if along_x else self._chunk(line >> 4, c)
            if chunk is None:
                continue
            self._grow()
            cols = np.flatnonzero(where >> 4 == c)
            inner = where[cols] & 15
            ids = np.zeros((tall, len(cols)), np.int32)
            for sy, s in chunk.sections.items():
                a = sy * 16 - low
                if a < 0 or a + 16 > tall:
                    continue
                if isinstance(s, int):
                    ids[a:a + 16] = s
                else:
                    s = s.reshape(16, 16, 16)
                    ids[a:a + 16] = s[:, line & 15, inner] if along_x else s[:, inner, line & 15]
            seen = self._seen[ids]
            y, i = np.nonzero(seen)
            if not len(y):
                continue
            across = np.full(len(y), line & 15)
            x, z = (inner[i], across) if along_x else (across, inner[i])
            piece = np.zeros((*ids.shape, 4), np.uint8)
            covered = np.maximum.accumulate(seen[::-1], axis=0)[::-1]
            piece[covered] = CAVE
            colours = self._coloured(chunk, ids[y, i], x, y + low, z)
            piece[y, i, :3] = np.clip(colours * 255, 0, 255)
            image[:, cols] = piece
        roofs = roofs.max(axis=0)
        # Every sample stands for a few columns: keep the highest of them.
        edges = np.searchsorted(np.arange(size) * len(where) // size, np.arange(len(where)))
        return Profile(image[::-1].copy(), np.maximum.reduceat(roofs, edges).astype(np.int32), low, high, along_x, line)


class Profile:
    def __init__(self, image, skyline, low, high, along_x, line):
        self.image = image          # RGBA, top layer first; clear is open sky
        self.skyline = skyline      # highest block anywhere in the area, per column
        self.low, self.high = low, high
        self.along_x = along_x      # runs west to east? otherwise north to south
        self.line = line            # the Z (or X) it cuts along


def look_up(tiles, states, x, z):
    """(height, block name) at a column; name is '' without blocks; None where nothing was read."""
    tile = tiles.get((x >> 9, z >> 9))
    if tile is None or not tile.done[(z & 511) >> 4, (x & 511) >> 4]:
        return None
    h = int(tile.height[z & 511, x & 511])
    return (h, states[int(tile.state[z & 511, x & 511])][0]) if h != NOTHING else (h, "")


FACES_PER_COLUMN = 10       # measured on real worlds
BYTES_PER_FACE = 82


def size_warning(columns, file=True):
    """Plain words about a very big area, or '' if it is fine. `columns`: explored blocks from above. `file`: is it saved?"""
    faces = columns * FACES_PER_COLUMN
    if faces < 6e6:
        return ""
    size = faces * BYTES_PER_FACE / 1e9
    text = f"Very big: roughly {round(faces / 1e6):,} million faces" + (f" and a {size:.1f} GB file." if file else ".")
    return text + (" This may run out of memory." if faces > 4e7 else " Blender will be slow with it.")
