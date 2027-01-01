"""Finds worlds, and the game jar, mods and resource packs that go with them."""
import glob
import json
import os
import re
import sys
from dataclasses import dataclass

from . import launchers, testworlds
from .launchers import Instance, System


# Launchers that are only looked for in their standard folders. See TODO.md.
def _others(system):
    j, data, home = os.path.join, system.data, system.home
    return [
        ("MultiMC", j(data, "multimc", "instances", "*", ".minecraft")),
        ("CurseForge", j(home, "curseforge", "minecraft", "Instances", "*")),
        ("CurseForge", j(home, "Documents", "curseforge", "minecraft", "Instances", "*")),
        ("ATLauncher", j(data, "ATLauncher", "instances", "*")),
        ("GDLauncher", j(data, "gdlauncher_carbon", "data", "instances", "*", "instance")),
    ]


def _guess(launcher, folder):
    """An Instance named after its folder."""
    name = os.path.basename(os.path.normpath(folder))
    if name in ("minecraft", ".minecraft", "instance"):
        name = os.path.basename(os.path.dirname(os.path.normpath(folder)))
    return Instance(launcher, name, folder)


def instances(system=None):
    """All game folders of all launchers, each once."""
    system = system or System()
    found = launchers.instances(system)
    for launcher, pattern in _others(system):
        found += [_guess(launcher, d) for d in sorted(glob.glob(pattern)) if os.path.isdir(d)]
    out, seen = [], set()
    for i in found:
        real = os.path.realpath(i.folder)
        if real not in seen:
            seen.add(real)
            out.append(i)
    return out


@dataclass
class Group:
    """An instance, or a folder the user added, with its worlds."""
    instance: Instance
    worlds: list            # paths, most recently played first
    added: str = ""         # the folder that was added to find it

    @property
    def played(self):
        return played(self.worlds[0])


def played(world):
    try:
        return os.path.getmtime(os.path.join(world, "level.dat"))
    except OSError:
        return 0


def _group(instance, worlds, added=""):
    return Group(instance, sorted(worlds, key=played, reverse=True), added)


def groups(system=None, extra=None):
    """[Group] with worlds only, most recently played launcher first, then instance."""
    out = [_group(i, launchers.saves_in(os.path.join(i.folder, "saves"))) for i in instances(system)]
    for folder in added_folders() if extra is None else extra:
        out += look_in(folder)
    seen, kept = set(), []
    for g in out:
        g.worlds = [w for w in g.worlds if os.path.realpath(w) not in seen]
        seen.update(map(os.path.realpath, g.worlds))
        if g.worlds:
            kept.append(g)
    newest = {}
    for g in kept:
        newest[g.instance.launcher] = max(newest.get(g.instance.launcher, 0), g.played)
    out = sorted(kept, key=lambda g: (-newest[g.instance.launcher], g.instance.launcher, -g.played))
    return out + test_worlds() if system is None and extra is None else out


def test_worlds():
    """[Group] with the add-on's own worlds, built when they are asked for the first time. See testworlds.py."""
    root = os.path.join(os.path.dirname(memory_file()), "Test worlds")
    jars = game_jars()
    version = max((v for v in jars if re.fullmatch(r"[\d.]+", v)), key=version_key, default="")
    try:
        found = testworlds.make(root, version, jars.get(version, ""))
    except Exception as e:      # they are an extra: without them everything else still works
        print(f"Chunkport: no test worlds ({type(e).__name__}: {e})")
        return []
    return [Group(Instance(testworlds.LAUNCHER, "", root, version), found)] if found else []


def worlds(system=None, extra=None):
    """[(label, path)], most recently played first."""
    out = [(played(w), f"{os.path.basename(w)}  ({g.instance.label})", w)
           for g in groups(system, extra) for w in g.worlds]
    return [(label, path) for _, label, path in sorted(out, reverse=True)]


# -- folders the user adds ---------------------------------------------------------------------


def look_in(path):
    """[Group] for a world, a saves folder, an instance, a folder of instances or a launcher's data folder."""
    path = os.path.normpath(os.path.expanduser(path))
    if os.path.isfile(os.path.join(path, "level.dat")):
        return [Group(Instance("Added folders", os.path.basename(os.path.dirname(path)), os.path.dirname(path)),
                      [path], path)]
    places = [path]
    if os.path.isfile(os.path.join(path, "prismlauncher.cfg")):
        places += launchers.prism_folders(path)
    elif os.path.isfile(os.path.join(path, "app.db")):
        places.append(os.path.join(launchers.modrinth_home(path), "profiles"))
    else:
        places += [os.path.join(path, n) for n in ("instances", "Instances", "profiles")]
    for place in launchers.folders(places):
        own = _one_instance(place)
        found = [own] if own else [i for i in map(_one_instance, launchers.subfolders(place)) if i]
        out = [_group(i, launchers.saves_in(os.path.join(i.folder, "saves")), path) for i in found]
        out = [g for g in out if g.worlds]
        if out:
            return out
    loose = launchers.saves_in(path)
    if loose:
        base = os.path.dirname(path) if os.path.basename(path) == "saves" else path
        near = _one_instance(base) or _guess("Added folders", base)
        return [_group(near, loose, path)]
    return []


def _one_instance(folder):
    known = launchers.prism_instance(folder)
    if not known and os.path.basename(folder) in ("minecraft", ".minecraft"):
        known = launchers.prism_instance(os.path.dirname(folder))
    if known:
        return known
    for inner in ("", "minecraft", ".minecraft", "instance"):
        game = os.path.join(folder, inner) if inner else folder
        if os.path.isdir(os.path.join(game, "saves")):
            return _guess("Added folders", game)
    return None


def memory_file():
    """The file that remembers added folders, shared by the app and the add-on."""
    if os.environ.get("MCB_CONFIG"):
        return os.environ["MCB_CONFIG"]
    system = System()
    base = system.data
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or base
    return os.path.join(own_folder(base), "folders.json")


def own_folder(base):
    """Our folder. Up to version 0.7.2 it was called "MC to Blender"; whoever has that one keeps it, with the map window's
    Python and all settings in it. The two start files follow the same rule."""
    new, old = os.path.join(base, "Chunkport"), os.path.join(base, "MC to Blender")
    return old if os.path.isdir(old) and not os.path.isdir(new) else new


def added_folders():
    try:
        with open(memory_file(), encoding="utf-8") as f:
            return [p for p in json.load(f) if isinstance(p, str)]
    except (OSError, ValueError, TypeError):
        return []


def add_folder(path):
    """Remember a folder. Returns its worlds as [Group]; an empty list means there are none, and it is not kept."""
    path = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
    found = look_in(path)
    if found and path not in added_folders():
        _remember(added_folders() + [path])
    return found


def forget_folder(path):
    _remember([p for p in added_folders() if p != path])


def _remember(paths):
    os.makedirs(os.path.dirname(memory_file()), exist_ok=True)
    with open(memory_file(), "w", encoding="utf-8") as f:
        json.dump(paths, f, indent=1)


# -- what belongs to a world -------------------------------------------------------------------


def game_dir_of(world_path):
    """The game folder a world sits in, or '' when it was copied elsewhere."""
    saves = os.path.dirname(os.path.abspath(world_path))
    return os.path.dirname(saves) if os.path.basename(saves) == "saves" else ""


def version_key(name):
    nums = [int(n) for n in re.findall(r"\d+", name)[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def game_jars(game_dir="", system=None):
    """{version: jar path} for every game version on this machine."""
    found = {}
    system = system or System()
    folders, libs = launchers.jar_folders(system)
    if game_dir:
        folders.append(os.path.join(game_dir, "versions"))
    folders += [os.path.join(system.home, "curseforge", "minecraft", "Install", "versions"),
                os.path.join(system.home, "Documents", "curseforge", "minecraft", "Install", "versions")]
    for folder in folders:
        for jar in glob.glob(os.path.join(glob.escape(folder), "*", "*.jar")):
            # Loader profiles have tiny jars without any assets.
            if os.path.getsize(jar) > 5_000_000:
                found.setdefault(os.path.basename(jar)[:-4], jar)
    libs.append(os.path.join(system.data, "multimc", "libraries"))
    if game_dir:
        libs.append(os.path.join(game_dir, "..", "..", "..", "libraries"))
    for lib in libs:
        for jar in glob.glob(os.path.join(glob.escape(lib), "com", "mojang", "minecraft", "*", "*client.jar")):
            found.setdefault(os.path.basename(os.path.dirname(jar)), os.path.abspath(jar))
    return found


def pick_jar(version, game_dir="", system=None):
    """(jar, version, exact match?) for a world, or (None, '', False)."""
    jars = game_jars(game_dir, system)
    if not version and game_dir:        # the save does not say: ask the instance
        real = os.path.realpath(game_dir)
        version = next((i.version for i in instances(system) if os.path.realpath(i.folder) == real), "")
    if version in jars:
        return jars[version], version, True
    if not jars:
        return None, "", False
    want = version_key(version)
    # Prefer the closest newer version: it still knows every older block.
    newer = sorted((v for v in jars if version_key(v) >= want), key=version_key)
    best = newer[0] if newer else max(jars, key=version_key)
    return jars[best], best, False


def mods(game_dir):
    folder = os.path.join(game_dir, "mods")
    if not game_dir or not os.path.isdir(folder):
        return []
    return sorted(os.path.join(r, f) for r, _, fs in os.walk(folder) for f in fs if f.endswith(".jar"))


def packs(game_dir):
    """[(identifier, path or '', active?)], lowest priority first.

    Inactive packs come last. `path` is '' for packs that live inside mods.
    """
    if not game_dir:
        return []
    active = []
    try:
        with open(os.path.join(game_dir, "options.txt"), encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("resourcePacks:"):
                    active = json.loads(line.split(":", 1)[1])
    except (OSError, ValueError):
        pass
    out, seen = [], set()
    folder = os.path.join(game_dir, "resourcepacks")
    for ident in active:
        if ident.startswith("file/"):
            path = os.path.join(folder, ident[5:])
            if os.path.exists(path):
                out.append((ident[5:], path, True))
                seen.add(ident[5:])
        elif ":" in ident:
            out.append((ident, "", True))
    if os.path.isdir(folder):
        for f in sorted(os.listdir(folder)):
            p = os.path.join(folder, f)
            if f not in seen and (f.endswith(".zip") or os.path.isfile(os.path.join(p, "pack.mcmeta"))):
                out.append((f, p, False))
    return out
