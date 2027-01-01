"""How textures should look: glow and stand-in colours. Shared by every output."""
import colorsys
import re
import zlib

# Textures of things that give off light, with emission strength.
GLOWING = [
    (re.compile(p), s) for p, s in (
        (r"lava_(still|flow)$", 4), (r"(glowstone|sea_lantern|shroomlight|_froglight(_side|_top)?)$", 4),
        (r"(^|/)(copper_|soul_|redstone_)?torch$", 3), (r"(^|/)(\w+_)?lantern$", 3),
        (r"fire(_\d)?$", 5), (r"redstone_lamp_on$", 4), (r"_bulb_lit(_powered)?$", 4),
        (r"jack_o_lantern$", 3), (r"end_rod$", 3), (r"magma$", 1), (r"nether_portal$", 2),
        (r"(furnace|smoker)_front_on$", 1.5), (r"candle_lit$", 2), (r"cave_vines(_plant)?_lit$", 1.5),
        (r"(crying_obsidian|sea_pickle)$", 1), (r"respawn_anchor_top$", 2), (r"amethyst_(cluster|bud)$", 0.3),
        (r"glow_lichen$", 0.3), (r"campfire_log_lit$", 1), (r"beacon$", 3))
]


def glow_strength(tex, model_glow):
    if "/chest/" in tex or "/banner/" in tex:
        return 0
    if model_glow:
        return model_glow / 5
    for pattern, strength in GLOWING:
        if pattern.search(tex):
            return strength
    return 0


def missing_colour(tex):
    """A steady colour per block name, so unknown blocks stay tell-apart-able."""
    if tex == "minecraft:missingno":
        return 1.0, 0.0, 1.0
    return colorsys.hsv_to_rgb(zlib.crc32(tex.encode()) % 360 / 360, 0.6, 0.6)
