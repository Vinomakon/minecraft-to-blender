"""Geometry for a live 3D view: the export's own mesh in small pieces, or plain terrain for big areas.

Makes arrays that a graphics card can take as they are. Knows nothing about windows.
"""
import numpy as np

from . import looks
from .job import load_assets
from .mesher import Mesher
from .world import World
from .worldmap import HIGHEST, NOTHING

PIECE = 32                      # blocks along one piece
LAYER = 64                      # pixels along one texture
VERTEX = np.dtype([("pos", "<f4", 3), ("uv", "<f4", 2), ("layer", "<f4"), ("colour", "u1", 4)])
LIGHT = np.array([0.5, 1.0, 0.8, 0.8, 0.62, 0.62])      # down, up, north, south, west, east; as in the game
STONE = 0.36, 0.36, 0.38


class Piece:
    def __init__(self, vertices, solid):
        self.vertices = vertices    # VERTEX, four per face
        self.solid = solid          # so many faces come first; the rest is see-through
        self.faces = len(vertices) // 4


class Preview:
    """Use it from one thread only."""

    def __init__(self, settings, origin):
        self.world = World(settings.world_path)
        dim = self.world.dimensions.get(settings.dimension) or next(iter(self.world.dimensions.values()))
        self.assets = load_assets(settings)
        self.origin = np.array(origin)
        self.mesher = Mesher(dim, self.assets, (0,) * 6, self.origin, PIECE // 16, settings.fluids,
                             small=settings.small)

    def close(self):
        self.world.close()
        self.assets.close()

    def plan(self, bounds):
        """Keys of all pieces of a box, middle first. Pieces with the same key look the same."""
        x0, y0, z0, x1, y1, z1 = bounds
        out = []
        for tx in range(x0 // PIECE, (x1 - 1) // PIECE + 1):
            for tz in range(z0 // PIECE, (z1 - 1) // PIECE + 1):
                a, b = tx * PIECE, tz * PIECE
                box = (max(x0, a - 1), y0, max(z0, b - 1), min(x1, a + PIECE + 1), y1, min(z1, b + PIECE + 1))
                far = (a + PIECE / 2 - (x0 + x1) / 2) ** 2 + (b + PIECE / 2 - (z0 + z1) / 2) ** 2
                out.append((far, (tx, tz, box)))
        return [key for _, key in sorted(out)]

    def build(self, key):
        """Piece for a key from plan(). It has no faces where there are no blocks."""
        tx, tz, box = key
        x0, y0, z0, x1, y1, z1 = box
        a, b = tx * PIECE, tz * PIECE
        # One block past the piece only says that the neighbour is part of the box as well.
        self.mesher.aim((x0 if x0 >= a else a - PIECE, y0, z0 if z0 >= b else b - PIECE,
                         x1 if x1 <= a + PIECE else a + 2 * PIECE, y1,
                         z1 if z1 <= b + PIECE else b + 2 * PIECE))
        mesh = self.mesher.build(tx, tz)
        if mesh is None:
            return Piece(np.zeros(0, VERTEX), 0)
        used = np.unique(mesh.mats)
        clear = np.zeros(used[-1] + 1, bool)
        uvs = mesh.uvs.copy()
        glow = np.zeros(used[-1] + 1, bool)
        for mat in used.tolist():
            tex = self.mesher.materials[mat]
            t = self.assets.texture(tex)
            clear[mat] = t.alpha == "blend"
            glow[mat] = looks.glow_strength(tex, self.mesher.glow.get(tex, 0)) > 0
            if t.frames > 1:
                rows = mesh.mats == mat
                uvs[rows, :, 1] = uvs[rows, :, 1] * t.frames - (t.frames - 1 - t.frame)
        order = np.argsort(clear[mesh.mats], kind="stable")
        mats = mesh.mats[order]
        return Piece(vertices(mesh.verts[order], uvs[order], mats + 1, mesh.tints[order], glow[mats]),
                     int((~clear[mats]).sum()))

    def layers(self, known):
        """[n, LAYER, LAYER, 4] textures from number `known` on, bottom row first. Number 0 is plain white."""
        out = [] if known else [np.full((LAYER, LAYER, 4), 255, np.uint8)]
        for tex in self.mesher.materials[max(0, known - 1):]:
            out.append(layer(self.assets.texture(tex), tex))
        return np.array(out, np.uint8).reshape(-1, LAYER, LAYER, 4)


def vertices(quads, uvs, layers, colours, glow):
    """VERTEX array for faces [n, 4, 3], lit from above like in the game."""
    n = np.cross(quads[:, 2] - quads[:, 0], quads[:, 3] - quads[:, 1]).astype(np.float64)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    axis = n * n
    light = (axis[:, 0] * LIGHT[4] + axis[:, 2] * LIGHT[2] + axis[:, 1] * np.where(n[:, 1] > 0, LIGHT[1], LIGHT[0]))
    light = np.where(glow, 1, light)
    out = np.empty((len(quads), 4), VERTEX)
    out["pos"], out["uv"] = quads, uvs
    out["layer"] = np.asarray(layers)[:, None]
    out["colour"][:, :, :3] = np.clip(colours * light[:, None] * 255 + 0.5, 0, 255).astype(np.uint8)[:, None]
    out["colour"][:, :, 3] = 255
    return out.reshape(-1)


def layer(texture, name):
    """One texture as LAYER x LAYER pixels, bottom row first."""
    px = texture.pixels
    if px is None:
        out = np.full((LAYER, LAYER, 4), 255, np.uint8)
        out[:, :, :3] = np.array(looks.missing_colour(name)) * 255
        return out
    h = px.shape[0] // texture.frames
    px = px[texture.frame * h:(texture.frame + 1) * h]
    rows, cols = (np.arange(LAYER) * n // LAYER for n in px.shape[:2])
    out = px[rows[::-1]][:, cols].copy()
    clear = out[:, :, 3] == 0
    if clear.any() and not clear.all():     # otherwise edges turn dark when seen from far away
        out[clear, :3] = out[~clear][:, :3].mean(axis=0)
    return out


def terrain(world_map, bounds, origin, cells=120_000):
    """(Piece, blocks per column) of the bare ground of a big area, from what the map has read."""
    x0, y0, z0, x1, y1, z1 = bounds
    step = max(1, int(np.ceil(np.sqrt((x1 - x0) * (z1 - z0) / cells))))
    xs, zs = (np.arange(a, b, step) for a, b in ((x0, x1), (z0, z1)))
    middle = step // 2
    height, colour = world_map.sample(np.minimum(xs + middle, x1 - 1), np.minimum(zs + middle, z1 - 1))
    there = (height != NOTHING) & (height >= y0)
    top = np.where(there, np.minimum(height, y1 - 1) + 1, y0)
    around = np.pad(top, 1, constant_values=y0)
    r, c = np.nonzero(there)
    west, north = xs[c] - origin[0], zs[r] - origin[2]
    east, south = np.minimum(xs[c] + step, x1) - origin[0], np.minimum(zs[r] + step, z1) - origin[2]
    high, own = top[r, c], colour[r, c]
    quads, colours = [], []

    def add(corners, rows, tint):
        quads.append(np.stack([np.stack(np.broadcast_arrays(*p), axis=1) for p in corners], axis=1)[rows])
        colours.append(np.broadcast_to(tint, (len(r), 3))[rows])

    everything = slice(None)
    add([(west, high, north), (west, high, south), (east, high, south), (east, high, north)], everything, own)
    for dr, dc, ax, az, bx, bz in ((0, 1, west, north, east, north), (2, 1, east, south, west, south),
                                   (1, 0, west, south, west, north), (1, 2, east, north, east, south)):
        low = around[r + dr, c + dc]
        edge = np.maximum(low, high - 3 * max(1, step // 2))        # soil on top, stone below
        for bottom, upper, tint in ((edge, high, own), (low, edge, np.array(STONE))):
            add([(bx, upper, bz), (bx, bottom, bz), (ax, bottom, az), (ax, upper, az)], upper > bottom, tint)
    quads = np.concatenate(quads).astype(np.float32)
    quads[:, :, 1] -= origin[1]
    n = len(quads)
    return Piece(vertices(quads, np.zeros((n, 4, 2)), np.zeros(n), np.concatenate(colours), np.zeros(n, bool)), n), step
