"""Default block state properties.

From Minecraft 26.3 on, a block in its default state is saved as a bare name,
and the defaults themselves exist only in the game's code. They are regular
enough to express as rules, which also gives a sensible guess for modded blocks.
tests/ checks these rules against the game's own block report.
"""

COMMON = {
    "age": "0", "attached": "false", "attachment": "floor", "axis": "y", "berries": "false",
    "bites": "0", "candles": "1", "charges": "0", "delay": "1", "distance": "7", "drag": "true",
    "eggs": "1", "enabled": "true", "face": "wall", "facing": "north", "flower_amount": "1",
    "half": "bottom", "hinge": "left", "layers": "1", "leaves": "none", "level": "0",
    "mode": "compare", "orientation": "north_up", "part": "foot", "pickles": "1", "power": "0",
    "rotation": "8", "segment_amount": "1", "shape": "straight", "thickness": "tip",
    "tilt": "none", "tip": "true", "type": "bottom", "up": "true", "vertical_direction": "up",
    "instrument": "harp", "copper_golem_pose": "standing", "creaking_heart_state": "uprooted",
    "sculk_sensor_phase": "inactive", "trial_spawner_state": "inactive", "vault_state": "inactive",
    "side_chain": "unconnected", "potent_sulfur_state": "dry",
    "stage": "0", "note": "0", "moisture": "0", "hydration": "0", "honey_level": "0", "hatch": "0",
    "dusted": "0",
}

_MUSHROOM = {k: "true" for k in ("north", "south", "east", "west", "up", "down")}
_WALL = {k: "none" for k in ("north", "south", "east", "west")}
_NO_UP = {"up": "false"}
_LIT = {"lit": "true"}
_WET = {"waterlogged": "true"}

EXACT = {
    "nether_portal": {"axis": "x"}, "hopper": {"facing": "down"}, "observer": {"facing": "south"},
    "campfire": _LIT, "soul_campfire": _LIT, "redstone_torch": _LIT, "redstone_wall_torch": _LIT,
    "structure_block": {"mode": "load"}, "test_block": {"mode": "start"}, "light": {"level": "15"},
    "powder_snow_cauldron": {"level": "1"}, "water_cauldron": {"level": "1"},
    "moving_piston": {"type": "normal"}, "piston_head": {"type": "normal"},
    "chorus_plant": _NO_UP, "fire": _NO_UP, "glow_lichen": _NO_UP, "resin_clump": _NO_UP,
    "sculk_vein": _NO_UP, "vine": _NO_UP,
    "brown_mushroom_block": _MUSHROOM, "red_mushroom_block": _MUSHROOM, "mushroom_stem": _MUSHROOM,
    "end_rod": {"facing": "up"},
    "redstone_wire": _WALL,
    "pale_moss_carpet": {"bottom": "true"},
    "sea_pickle": _WET, "conduit": _WET,
}

SUFFIX = [
    (("_coral", "_coral_fan", "_coral_wall_fan"), _WET),
    (("_wall",), _WALL),
    (("rail",), {"shape": "north_south"}),
    (("shulker_box", "amethyst_cluster", "amethyst_bud", "lightning_rod"), {"facing": "up"}),
    (("_skull", "_head"), {"rotation": "0"}),
    (("chest",), {"type": "single"}),
]


def default_for(name, prop, allowed=()):
    """Default value of one property. `allowed` are values seen in the blockstate file."""
    short = name.split(":")[-1]
    value = EXACT.get(short, {}).get(prop)
    if value is None:
        for ends, props in SUFFIX:
            if prop in props and short.endswith(ends):
                value = props[prop]
                break
    if value is None:
        value = COMMON.get(prop, "false")
    if allowed and value not in allowed:
        # Same property name, other vocabulary: doors use lower/upper, for example.
        for guess in ("lower", "false", "none", "north", "0", "1", "single", "normal", "bottom", "straight"):
            if guess in allowed:
                return guess
        return sorted(allowed)[0]
    return value
