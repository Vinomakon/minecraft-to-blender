"""Which blocks give off light, how much, in which colour, and how to make few lamps out of many blocks."""
import re

import numpy as np

from .defaults import default_for

# Light levels of the game's own blocks, 0 to 15. They exist only in the game's code.
ALWAYS = {name: level for level, names in {
    15: "beacon conduit end_gateway end_portal fire glowstone jack_o_lantern lantern lava lava_cauldron sea_lantern "
        "shroomlight ochre_froglight verdant_froglight pearlescent_froglight",
    14: "torch wall_torch end_rod copper_torch copper_wall_torch", 11: "nether_portal",
    10: "soul_fire soul_torch soul_wall_torch soul_lantern crying_obsidian",
    7: "enchanting_table ender_chest glow_lichen", 6: "sculk_catalyst", 5: "amethyst_cluster", 4: "large_amethyst_bud",
    3: "magma_block", 2: "medium_amethyst_bud firefly_bush",
    1: "small_amethyst_bud brewing_stand brown_mushroom dragon_egg end_portal_frame sculk_sensor "
       "calibrated_sculk_sensor"}.items() for name in names.split()}
LIT = {"campfire": 15, "redstone_lamp": 15, "furnace": 13, "blast_furnace": 13, "smoker": 13, "soul_campfire": 10,
       "redstone_ore": 9, "deepslate_redstone_ore": 9, "redstone_torch": 7, "redstone_wall_torch": 7}
BULBS = (("oxidized", 4), ("weathered", 8), ("exposed", 12), ("copper", 15))


def emission(name, props):
    """Light level of a block state, or -1 for a block of a mod: only a save can tell."""
    space, _, short = name.partition(":")
    if space != "minecraft":
        return -1

    def value(prop):
        return props.get(prop) or default_for(name, prop)
    if short in ALWAYS:
        return ALWAYS[short]
    if short.endswith("copper_lantern"):
        return 15
    if short == "light":
        return int(value("level"))
    if short in ("cave_vines", "cave_vines_plant"):
        return 14 if value("berries") == "true" else 0
    if short == "sea_pickle":
        return 3 + 3 * int(value("pickles")) if value("waterlogged") == "true" else 0
    if short == "respawn_anchor":
        return (0, 3, 7, 11, 15)[int(value("charges"))]
    if short == "trial_spawner":
        return {"inactive": 0, "cooldown": 0, "waiting_for_players": 4}.get(value("trial_spawner_state"), 8)
    if short == "vault":
        return 6 if value("vault_state") == "inactive" else 12
    if short in LIT or short.endswith(("candle", "candle_cake", "copper_bulb")):
        if value("lit") != "true":
            return 0
        if short in LIT:
            return LIT[short]
        if short.endswith("copper_bulb"):
            return next(level for word, level in BULBS if word in short)
        return 3 if short.endswith("cake") else 3 * int(value("candles"))
    return 0


# Linear colours. The game lights everything in one warm white; these follow the look of the block instead.
COLOURS = [(re.compile(p), c) for p, c in (
    (r"soul_", (0.25, 0.8, 1.0)), (r"redstone_(wall_)?torch|redstone_ore", (1.0, 0.12, 0.05)),
    (r"copper_(wall_)?torch", (0.45, 1.0, 0.45)), (r"lava|magma", (1.0, 0.36, 0.09)),
    (r"torch|lantern$|fire|candle|furnace|smoker|jack_o", (1.0, 0.56, 0.24)))]
NOT_WARM = {"minecraft:sea_lantern"}
WARM = (1.0, 0.66, 0.36)


def colour(name, textures):
    """Colour of the light: known, or taken from the bright pixels of the block's textures."""
    if name not in NOT_WARM:
        for pattern, c in COLOURS:
            if pattern.search(name):
                return c
    total, weight = np.zeros(3), 0.0
    for t in textures:
        if t.pixels is None:
            continue
        px = t.pixels.reshape(-1, 4) / 255.0
        lin = px[:, :3] ** 2.2
        w = px[:, 3] * lin.max(axis=1) ** 2
        total += (lin * w[:, None]).sum(axis=0)
        weight += w.sum()
    if weight < 1e-6:
        return WARM
    c = total / weight
    return tuple(np.round(c / max(c.max(), 1e-6), 2).tolist())


def nibbles(data):
    """4096 light levels from the 2048 bytes in a save."""
    b = np.asarray(data).astype(np.uint8)
    out = np.empty(4096, np.uint8)
    out[0::2], out[1::2] = b & 15, b >> 4
    return out


def power(level, count=1):
    """Watts of a lamp. Half the level reaches half as far, as in the game, where many lights also don't add up."""
    weak = min(1.0, level / 10)         # glow lichen and the like only shimmer
    return 0.5 * level * level * weak * count ** 0.3


def _touching(cells):
    """Which blocks have an equal one right next to them."""
    low = cells.min(axis=0) - 1
    span = cells.max(axis=0) - low + 2
    code = np.ravel_multi_index((cells - low).T, span)
    out = np.zeros(len(code), bool)
    for step in (1, span[2], span[1] * span[2]):
        out |= np.isin(code + step, code) | np.isin(code - step, code)
    return out


def _join(cells, spots, size):
    """One lamp per `size` blocks: (index of the source nearest to the middle, number of sources) of each."""
    if size > 1:
        joined = np.ones(len(cells), bool) if size > 4 else _touching(cells)
    else:
        joined = np.zeros(len(cells), bool)
    member = np.arange(len(cells))
    if joined.any():
        member[joined] = len(cells) + np.unique(cells[joined] // size, axis=0, return_inverse=True)[1].reshape(-1)
    _, member, count = np.unique(member, return_inverse=True, return_counts=True)
    member = member.reshape(-1)
    middle = np.stack([np.bincount(member, spots[:, i]) for i in range(3)], axis=1) / count[:, None]
    far = ((spots - middle[member]) ** 2).sum(axis=1)
    order = np.lexsort((far, member))
    return order[np.r_[True, np.diff(member[order]) > 0]], count


def group(cells, spots, kind, level, limit):
    """Make at most `limit` lamps out of all sources; more only if there are more kinds than that.

    cells: n, 3 block positions. spots: n, 3 where the light would be. kind: n, only equal ones share a lamp.
    level: of each kind. Returns {kind: (indices of the sources that get a lamp, blocks each stands for, size)}.
    Single lights stay where they are; touching ones, such as a lake of lava, share a lamp per 4 blocks. If that is
    still too many, the faintest go first, then the most frequent kinds share lamps over larger areas.
    """
    members = {k: np.flatnonzero(kind == k) for k in range(len(level))}
    out = {}

    def join(k, size):
        first, count = _join(cells[members[k]], spots[members[k]], size)
        out[k] = members[k][first], count, size

    def total():
        return sum(len(v[0]) for v in out.values())
    for k in members:
        if len(members[k]):
            join(k, 4)
    for k in sorted(out, key=lambda k: level[k]):
        if total() > limit and level[k] <= 3:
            del out[k]
    while total() > limit:
        k = max(out, key=lambda k: len(out[k][0]) / level[k] if out[k][2] < 64 else 0)
        if out[k][2] >= 64:
            break
        join(k, out[k][2] * 2)
    return out
