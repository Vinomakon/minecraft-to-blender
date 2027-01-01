"""Options that are remembered for each world."""
import json
import os

from core import detect

DEFAULTS = {"fluids": True, "small": True, "sharp": True, "sharp_size": 128, "origin": "area", "split": True,
            "use_mods": True, "skip_mods": [], "jar": "", "packs": None,
            "block_lights": False, "light_style": "painted", "sun_and_sky": False, "time": -1}


def _file():
    return os.path.join(os.path.dirname(detect.memory_file()), "worlds.json")


def _all():
    try:
        with open(_file(), encoding="utf-8") as f:
            out = json.load(f)
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError):
        return {}


def load(world):
    """Options of a world. Unknown or odd entries are ignored."""
    saved = _all().get(os.path.realpath(world))
    out = dict(DEFAULTS, skip_mods=[])
    for key, value in saved.items() if isinstance(saved, dict) else ():
        if key in DEFAULTS and (isinstance(value, type(DEFAULTS[key])) or key == "packs" and isinstance(value, list)):
            out[key] = value
    return out


def save(world, options):
    """Only what differs from the defaults is kept."""
    everything = _all()
    changed = {k: v for k, v in options.items() if v != DEFAULTS[k]}
    key = os.path.realpath(world)
    if changed == everything.get(key, {}):
        return
    everything.pop(key, None)
    if changed:
        everything[key] = changed
    _write(everything)


def _write(everything):
    try:
        os.makedirs(os.path.dirname(_file()), exist_ok=True)
        with open(_file() + ".part", "w", encoding="utf-8") as f:
            json.dump(everything, f, indent=1)
        os.replace(_file() + ".part", _file())
    except OSError:
        pass        # not worth a message: the options still work until the window closes


LAST = "last choice for Blender"        # no path, so it cannot be mistaken for a world


def load_last():
    """What was sent to Blender last, as a dict."""
    last = _all().get(LAST)
    if not isinstance(last, dict):
        return {}
    if not last.get("in_game_first"):       # from before 0.7.2, when "lamps" was only what everybody began with
        last.pop("light_style", None)
    return last


def save_last(settings):
    _write(dict(_all(), **{LAST: dict(settings, in_game_first=True)}))


def from_settings(options, s, found, auto_jar):
    """The options of a world, changed to what Settings `s` say. `found`: its packs, [(name, path, on)]."""
    out = dict(options, **{k: getattr(s, k) for k in ("fluids", "small", "origin", "split", "use_mods", "block_lights",
                                                        "light_style", "sun_and_sky", "time")})
    out["skip_mods"] = list(s.skip_mods)
    out["jar"] = s.jar if s.jar and s.jar != auto_jar else ""
    on = [tuple(p) for p in s.packs]
    rows = merge_packs(found, options["packs"])
    if [r[:2] for r in rows if r[2]] != on:
        # Settings only name the packs in use. The others go below them.
        off = [r[:2] for r in rows if r[:2] not in on]
        out["packs"] = [[*p, False] for p in off] + [[*p, True] for p in on]
    return out


def merge_packs(found, saved):
    """[(name, path, on)] in the saved order, plus packs that are new, minus packs that are gone. Last one wins."""
    if saved is None:
        return list(found)
    known = {(n, p): on for n, p, on in found}
    out = []
    for row in saved:
        if isinstance(row, list) and len(row) == 3 and all(isinstance(t, str) for t in row[:2]):
            name, path, on = row
            if (name, path) in known or path and os.path.exists(path):
                out.append((name, path, bool(on)))
    have = {(n, p) for n, p, _ in out}
    return out + [f for f in found if f[:2] not in have]
