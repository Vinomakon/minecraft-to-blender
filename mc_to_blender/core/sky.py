"""Minecraft's day: where the sun is and which colours the sky has at which time.

The numbers are those of data/minecraft/timeline/day.json in Minecraft 26.3. Older versions had the same day
written as formulas.
"""
import math

DAY = 24000
NOON = 6000
BLACK = (0.0, 0.0, 0.0)
WHITE = (1.0, 1.0, 1.0)

TRACKS = {  # tick -> factor for the colour (sRGB), or a number
    "sky": ((133, WHITE), (11867, WHITE), (13670, BLACK), (22330, BLACK)),
    "fog": ((133, WHITE), (11867, WHITE), (13670, (15 / 255, 15 / 255, 22 / 255)), (22330, (15 / 255, 15 / 255, 22 / 255))),
    "light": ((730, WHITE), (11270, WHITE), (13140, (0x7A / 255, 0x7A / 255, 1.0)), (22860, (0x7A / 255, 0x7A / 255, 1.0))),
    "strength": ((730, 1.0), (11270, 1.0), (13140, 0.24), (22860, 0.24)),
    "stars": ((92, 0.037), (627, 0.0), (11373, 0.0), (11732, 0.016), (11959, 0.044), (12399, 0.143), (12729, 0.258),
              (13228, 0.5), (22772, 0.5), (23032, 0.364), (23356, 0.225), (23758, 0.101)),
}
# The glow around the rising and setting sun: tick, AARRGGBB
GLOW = [(t, int(c, 16)) for t, c in (
    (71, "5fefa333"), (310, "29f5ba33"), (565, "06fbd433"), (730, "00ffe533"), (11270, "00ffe533"), (11397, "04fcd833"),
    (11522, "0ff9cb33"), (11690, "29f5ba33"), (11929, "5fefa333"), (12243, "b1e78733"), (12358, "cce47e33"),
    (12512, "e9e07233"), (12613, "f6dd6b33"), (12732, "feda6333"), (12841, "fed75c33"), (13035, "ecd25133"),
    (13252, "c1cc4733"), (13775, "36be3733"), (13888, "1fbb3533"), (14039, "09b73333"), (14192, "00b33333"),
    (21807, "00b23333"), (21961, "09b73333"), (22112, "1fbb3533"), (22225, "36be3733"), (22748, "c1cc4733"),
    (22965, "ecd25133"), (23159, "fed75c33"), (23272, "feda6333"), (23488, "e9e07233"), (23642, "cce47e33"),
    (23757, "b1e78733"))]
TRACKS["glow"] = tuple((t, ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255, (c >> 24) / 255))
                       for t, c in GLOW)

TIMES = (("Morning", 1000), ("Noon", 6000), ("Sunset", 12500), ("Midnight", 18000), ("Sunrise", 23300))
PHASES = ("full_moon", "waning_gibbous", "third_quarter", "waning_crescent", "new_moon", "waxing_crescent",
          "first_quarter", "waxing_gibbous")


def at(track, tick):
    """Value of a track at a time: a number or a tuple."""
    keys = TRACKS[track]
    tick %= DAY
    after = next((i for i, k in enumerate(keys) if k[0] > tick), 0)
    (t0, a), (t1, b) = keys[after - 1], keys[after]
    f = (tick - t0) % DAY / ((t1 - t0) % DAY or DAY)
    if isinstance(a, tuple):
        return tuple(x + (y - x) * f for x, y in zip(a, b))
    return a + (b - a) * f


def sun_angle(tick):
    """Degrees since noon: 0 overhead, 90 at the western horizon, 270 at the eastern one."""
    x = (tick - NOON) % DAY / DAY
    # cubic_bezier(0.362, 0.241, 0.638, 0.759): find the curve's parameter for x
    low, high = 0.0, 1.0
    for _ in range(40):
        t = (low + high) / 2
        if 3 * (1 - t) ** 2 * t * 0.362 + 3 * (1 - t) * t * t * 0.638 + t ** 3 < x:
            low = t
        else:
            high = t
    return 360 * (3 * (1 - t) ** 2 * t * 0.241 + 3 * (1 - t) * t * t * 0.759 + t ** 3)


def height(tick):
    """Height of the sun, -1 to 1."""
    return math.cos(math.radians(sun_angle(tick)))


def linear(c):
    return tuple(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c)


def clock(tick):
    minutes = int((tick + 6000) % DAY * 60 // 1000)
    return f"{minutes // 60:02}:{minutes % 60:02}"


def moon_phase(ticks):
    return int(ticks // DAY % 8)


def _colour(value):
    if isinstance(value, str):
        value = int(value.lstrip("#")[-6:], 16)
    return (value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255


USUAL = {"overworld": (0x78A7FF, 0xC0D8FF), "the_nether": (0x000000, 0x330808), "the_end": (0x000000, 0x181318)}
AMBIENT = {"overworld": 0x0A0A0A, "the_nether": 0x302821, "the_end": 0x3F473F}


def surroundings(assets, dimension, biome):
    """(kind of dimension, sky colour, fog colour, ambient light), colours in sRGB."""
    kind = dimension.split(":")[-1]
    kind = kind if kind in USUAL else "overworld"       # unknown dimensions of mods get a day as well
    space, _, short = biome.partition(":")
    data = assets.json(f"data/{space}/worldgen/biome/{short}.json") or {}
    new, old = data.get("attributes") or {}, data.get("effects") or {}
    out = []
    for name, usual in zip(("sky_color", "fog_color"), USUAL[kind]):
        value = new.get("minecraft:visual/" + name, old.get(name, usual))
        if name == "sky_color" and kind != "overworld":
            value = usual
        try:
            out.append(_colour(value))
        except (ValueError, TypeError):
            out.append(_colour(usual))
    return kind, out[0], out[1], _colour(AMBIENT[kind])


def pictures(assets, phase):
    """PNG data of the sun and the moon: ((data, (x, y, width, height) as shares), ...); data may be None."""
    folder = "assets/minecraft/textures/environment/"
    whole = (0, 0, 1, 1)
    sun = assets.read(folder + "celestial/sun.png") or assets.read(folder + "sun.png")
    moon = assets.read(folder + f"celestial/moon/{PHASES[phase]}.png")
    if moon:
        return (sun, whole), (moon, whole)
    # Up to 1.21.10: one picture with 4 x 2 moons
    return (sun, whole), (assets.read(folder + "moon_phases.png"), (phase % 4 / 4, 1 - (phase // 4 + 1) / 2, 1 / 4, 1 / 2))
