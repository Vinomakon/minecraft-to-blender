"""One conversion from world to meshes. The Blender add-on and the app both use this."""
import os
import time
from dataclasses import dataclass, field

import numpy as np

from . import detect
from .assets import Assets
from .mesher import Mesher
from .world import World, WorldError


@dataclass
class Settings:
    world_path: str = ""
    dimension: str = "minecraft:overworld"
    center_x: int = 0
    center_z: int = 0
    size: int = 128
    y_min: int = 40
    y_max: int = 319
    jar: str = ""
    game_dir: str = ""
    use_mods: bool = True
    packs: list = field(default_factory=list)    # (name, path or ''), last one wins
    fluids: bool = True
    width: int = 0          # blocks from west to east; 0 means `size`
    length: int = 0         # blocks from north to south; 0 means `size`

    small: bool = True      # plants, torches, rails and other small things
    skip_mods: list = field(default_factory=list)   # file names of mods to leave out
    sharp: bool = True      # enlarge small textures when saving them
    sharp_size: int = 128   # ... to about this many pixels
    origin: str = "area"    # where 0, 0, 0 of the model is: middle of the "area", or as in the "world"
    split: bool = True      # one object per 8 x 8 chunks, or a single one

    # Only for Blender:
    block_lights: bool = False  # light from torches, lava and so on
    light_style: str = "lamps"  # real "lamps", or "painted" as the game saved it
    max_lights: int = 500   # join lamps when there would be more
    sun_and_sky: bool = False
    time: int = -1          # time of day in ticks; -1 means the world's own

    def bounds(self):
        """(x0, y0, z0, x1, y1, z1), upper ends exclusive."""
        width, length = self.width or self.size, self.length or self.size
        x0, z0 = self.center_x - width // 2, self.center_z - length // 2
        return x0, self.y_min, z0, x0 + width, self.y_max + 1, z0 + length


@dataclass
class WorldInfo:
    path: str
    name: str
    version: str
    dimensions: list
    dimension: str      # where the player is
    center: tuple       # x, z
    game_dir: str
    spawn: tuple = (0, 0)       # x, z
    player: tuple = None        # x, z, dimension
    last_played: float = 0.0    # seconds since 1970
    time: int = 6000            # of the day, in ticks


def probe(path):
    """The basics of a world, for filling in a form. Raises WorldError or OSError."""
    world = World(path)
    try:
        keys = list(world.dimensions)
        dimension = keys[0]
        x, _, z = spawn = world.spawn()
        player = world.player()
        if player and player[3] in world.dimensions:
            x, _, z, dimension = player
        return WorldInfo(world.path, world.name, world.version, keys, dimension, (x, z),
                         detect.game_dir_of(world.path), (spawn[0], spawn[2]),
                         (player[0], player[2], player[3]) if player else None,
                         float(world.level.get("LastPlayed") or 0) / 1000, world.ticks() % 24000)
    finally:
        world.close()


def dimension_label(key):
    return key.replace("minecraft:", "").replace("_", " ").title()


def load_assets(s):
    assets = Assets()
    assets.add_game(s.jar)
    if s.use_mods:
        for path in detect.mods(s.game_dir):
            if os.path.basename(path) not in s.skip_mods:
                assets.add_mod(path)
    for name, path in s.packs:
        if not path:
            assets.add_builtin_pack(name)
        elif path.endswith(".jar"):
            assets.add_mod(path)
        else:
            assets.add_pack(path)
    return assets


class Job:
    def __init__(self, settings, light=False):
        self.settings, self.light = settings, light
        self.world = self.assets = self.mesher = None
        self.origin = np.array((settings.center_x, 0, settings.center_z))
        self.meshes = []        # ((tile x, tile z), Mesh)
        self.started = time.time()

    def run(self):
        """Generator that yields progress (0..1), so that a window can stay alive."""
        s = self.settings
        if not s.jar or not os.path.isfile(s.jar):
            raise WorldError("No Minecraft jar found. Start this Minecraft version once, or set Game Jar")
        if s.y_max < s.y_min:
            raise WorldError("'To Y' is below 'From Y'")
        yield 0.0
        self.world = World(s.world_path)
        dim = self.world.dimensions.get(s.dimension) or next(iter(self.world.dimensions.values()))
        self.assets = load_assets(s)
        yield 0.05
        self.mesher = Mesher(dim, self.assets, s.bounds(), self.origin, fluids=s.fluids, small=s.small,
                             light=self.light)
        tiles = self.mesher.tiles()
        for i, tile in enumerate(tiles):
            mesh = self.mesher.build(*tile)
            if mesh:
                self.meshes.append((tile, mesh))
            yield 0.05 + 0.95 * (i + 1) / len(tiles)
        if self.light:
            self.mesher.light_up_mods()
        if not self.meshes:
            raise WorldError("No blocks in this area. It may not be explored yet: check X, Z and the Y range")

    def close(self):
        if self.world:
            self.world.close()
        if self.assets:
            self.assets.close()

    def report(self):
        """(all lines, one-line summary, anything wrong?)"""
        world, assets, mesher = self.world, self.assets, self.mesher
        faces = sum(len(m.mats) for _, m in self.meshes)
        unknown, special, hidden = (mesher.issues[k] for k in ("unknown", "special", "hidden"))
        summary = (f"{mesher.block_count:,} blocks, {faces:,} faces, {len(mesher.materials)} materials, "
                   f"{time.time() - self.started:.1f} s")
        lines = [f"{world.name} (Minecraft {world.version})", summary]

        def section(title, counter):
            if counter:
                lines.extend(["", title] + [f"  {n:>7,}  {name}" for name, n in counter.most_common()])
        section("No model found, imported as coloured cubes (is the mod in the mods folder?):", unknown)
        section("Drawn by game code, imported as simple boxes:", special)
        section("Drawn by game code, left out:", hidden)
        section("Problems in the save:", world.problems)
        section("Problems in mods or packs:", assets.problems)
        lines += ["", "Loaded, lowest priority first:"] + ["  " + layer for layer in assets.layers]
        if unknown:
            summary += f". {len(unknown)} block types had no model"
        if world.problems:
            summary += f". {sum(world.problems.values())} problems in the save"
        return lines, summary, bool(unknown or world.problems)
