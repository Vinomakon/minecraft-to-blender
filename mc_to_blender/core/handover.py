"""What Blender and the map window tell each other: small JSON files in a private folder."""
import json
import os
from dataclasses import asdict, fields

from .job import Settings

START, CHOICE = "start.json", "choice.json"


def pack(settings):
    return asdict(settings)


def unpack(data):
    """Settings from a dict. Unknown names and values of the wrong kind are left out."""
    out = Settings()
    for f in fields(Settings):
        value, usual = data.get(f.name), getattr(out, f.name)
        if type(value) is not type(usual):
            continue
        if f.name == "packs":
            value = [tuple(p) for p in value if isinstance(p, (list, tuple)) and len(p) == 2
                     and all(isinstance(t, str) for t in p)]
        elif f.name == "skip_mods":
            value = [m for m in value if isinstance(m, str)]
        setattr(out, f.name, value)
    return out


def write(folder, name, data):
    """The other side sees the whole file or none."""
    path = os.path.join(folder, name)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".part", path)


def read(folder, name):
    """The dict in a file, or None."""
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
