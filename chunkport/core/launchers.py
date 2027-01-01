"""Where launchers keep their instances: the default Minecraft launcher, Prism Launcher and Modrinth App.

Folders and names come from the launchers' own settings, so moved folders are found as well.
Everything is only read. Accounts are never touched: from settings files that may hold keys
only the wanted lines are kept, and from Modrinth's database only the tables named here.
"""
import glob
import json
import os
import re
import sys
from dataclasses import dataclass

LOADERS = {"net.fabricmc.fabric-loader": "Fabric", "org.quiltmc.quilt-loader": "Quilt",
           "net.minecraftforge": "Forge", "net.neoforged": "NeoForge", "com.mumfrey.liteloader": "LiteLoader"}
MODRINTH_LOADERS = {"fabric": "Fabric", "quilt": "Quilt", "forge": "Forge", "neoforge": "NeoForge"}


@dataclass
class Instance:
    launcher: str
    name: str               # '' for the default Minecraft folder
    folder: str             # the game folder, with saves, mods and resourcepacks
    version: str = ""
    loader: str = ""

    @property
    def label(self):
        return f"{self.launcher} / {self.name}" if self.name else self.launcher

    @property
    def about(self):
        return "  ·  ".join(t for t in (self.launcher, self.version, self.loader) if t)


class System:
    """The computer, or a made-up one in the tests."""

    def __init__(self, name=None, home=None, env=None):
        self.name = name or sys.platform
        self.home = home or os.path.expanduser("~")
        self.env = os.environ if env is None else env

    def path(self, *parts):
        return os.path.join(self.home, *parts)

    @property
    def data(self):
        if self.name == "darwin":
            return self.path("Library", "Application Support")
        if self.name == "win32":
            return self.env.get("APPDATA") or self.path("AppData", "Roaming")
        return self.env.get("XDG_DATA_HOME") or self.path(".local", "share")

    # -- where each launcher may be --------------------------------------------------------

    def minecraft(self):
        if self.name == "darwin":
            return [os.path.join(self.data, "minecraft")]
        if self.name == "win32":
            return [os.path.join(self.data, ".minecraft")]
        return [self.path(".minecraft"), self.path(".var", "app", "com.mojang.Minecraft", ".minecraft"),
                self.path(".var", "app", "com.mojang.Minecraft", "data", "minecraft")]

    def prism(self):
        out = [self.env.get("PRISMLAUNCHER_DATA_DIR"), os.path.join(self.data, "PrismLauncher")]
        if self.name == "win32":
            local = self.env.get("LOCALAPPDATA") or self.path("AppData", "Local")
            scoop = self.env.get("SCOOP") or self.path("scoop")
            # Portable copies keep everything next to the program.
            for d in (os.path.join(local, "Programs", "PrismLauncher"),
                      os.path.join(scoop, "persist", "prismlauncher"),
                      os.path.join(scoop, "apps", "prismlauncher", "current"),
                      *(self.path(p, "PrismLauncher") for p in ("Desktop", "Downloads", "Documents"))):
                out += [os.path.join(d, "UserData"), d]
        elif self.name != "darwin":
            out.append(self.path(".var", "app", "org.prismlauncher.PrismLauncher", "data", "PrismLauncher"))
        return folders(out)

    def modrinth(self):
        out = [self.env.get("THESEUS_CONFIG_DIR"), os.path.join(self.data, "ModrinthApp"),
               os.path.join(self.data, "com.modrinth.theseus")]
        if self.name not in ("darwin", "win32"):
            out.append(self.path(".var", "app", "com.modrinth.ModrinthApp", "data", "ModrinthApp"))
        return folders(out)


def folders(paths):
    """Those that exist, each once."""
    out, seen = [], set()
    for p in paths:
        if p and os.path.isdir(p) and os.path.realpath(p) not in seen:
            seen.add(os.path.realpath(p))
            out.append(p)
    return out


# -- default launcher ------------------------------------------------------------------------


def minecraft_instances(system):
    out = []
    for root in folders(system.minecraft()):
        out.append(Instance("Minecraft", "", root))
        for profile in _profiles(root):
            folder = profile.get("gameDir")
            if folder and os.path.isdir(folder) and not os.path.realpath(folder) == os.path.realpath(root):
                last = str(profile.get("lastVersionId") or "")
                number = re.search(r"(?:^|-)(\d+\.\d+(?:\.\d+)?)$", last) or re.match(r"(\d+\.\d+(?:\.\d+)?)-", last)
                loader = next((v for k, v in (("neoforge", "NeoForge"), ("fabric", "Fabric"), ("quilt", "Quilt"),
                                              ("forge", "Forge")) if k in last), "")
                out.append(Instance("Minecraft", str(profile.get("name") or os.path.basename(folder)), folder,
                                    number[1] if number and loader != "NeoForge" else "", loader))
    return out


def _profiles(root):
    """The launcher's installations. Skipped for very old launchers, which kept logins in the same file."""
    for ending in ("", "_microsoft_store"):
        if not os.path.isfile(os.path.join(root, f"launcher_accounts{ending}.json")):
            continue
        data = _json(os.path.join(root, f"launcher_profiles{ending}.json"))
        found = data.get("profiles") if isinstance(data, dict) else None
        if isinstance(found, dict):
            yield from (p for p in found.values() if isinstance(p, dict))


def _json(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# -- Prism Launcher ----------------------------------------------------------------------------


def prism_folders(root):
    """The instance folders of a Prism Launcher data folder."""
    found = read_ini(os.path.join(root, "prismlauncher.cfg"), ("InstanceDir", "AdditionalInstanceDirs"))
    dirs = [found.get("InstanceDir") or "instances"]
    try:
        dirs += [d for d in json.loads(found.get("AdditionalInstanceDirs") or "[]") if isinstance(d, str)]
    except ValueError:
        pass
    return folders(os.path.join(root, os.path.expanduser(d)) for d in dirs if d)


def prism_instance(folder, launcher="Prism Launcher"):
    """The Instance in a folder with an instance.cfg, or None."""
    cfg = os.path.join(folder, "instance.cfg")
    if not os.path.isfile(cfg):
        return None
    game = os.path.join(folder, "minecraft")
    if not os.path.isdir(game):
        game = os.path.join(folder, ".minecraft")
    out = Instance(launcher, read_ini(cfg, ("name",)).get("name") or os.path.basename(folder), game)
    pack = _json(os.path.join(folder, "mmc-pack.json"))
    parts = pack.get("components") if isinstance(pack, dict) else None
    for part in parts if isinstance(parts, list) else ():
        if isinstance(part, dict):
            if part.get("uid") == "net.minecraft":
                out.version = str(part.get("version") or part.get("cachedVersion") or "")
            out.loader = LOADERS.get(part.get("uid"), out.loader)
    return out


def prism_instances(system):
    out = []
    for root in system.prism():
        for folder in prism_folders(root):
            out += filter(None, (prism_instance(d) for d in subfolders(folder)))
    return out


def subfolders(folder):
    try:
        return sorted(e.path for e in os.scandir(folder) if e.is_dir())
    except OSError:
        return []


def read_ini(path, wanted):
    """Some values of a Qt settings file. All other lines are dropped unread."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                key, eq, value = line.partition("=")
                if eq and key.strip() in wanted:
                    out.setdefault(key.strip(), _plain(value.strip()))
    except OSError:
        pass
    return out


def _plain(value):
    if len(value) > 1 and value[0] == value[-1] == '"':
        value = value[1:-1]
    simple = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}
    return re.sub(r"\\(?:x([0-9a-fA-F]{1,4})|(.))",
                  lambda m: chr(int(m[1], 16)) if m[1] else simple.get(m[2], m[2]), value)


# -- Modrinth App --------------------------------------------------------------------------------


def _ask(root, *questions):
    """Rows of the first question that this version of Modrinth's database can answer."""
    path = os.path.join(root, "app.db")
    if not os.path.isfile(path):
        return []
    try:
        import sqlite3
        from pathlib import Path
        # 'immutable' keeps SQLite from putting helper files next to the database.
        db = sqlite3.connect(Path(os.path.abspath(path)).as_uri() + "?mode=ro&immutable=1", uri=True)
    except Exception:
        return []
    try:
        for q in questions:
            try:
                return db.execute(q).fetchall()
            except sqlite3.Error:
                continue
        return []
    finally:
        db.close()


def modrinth_home(root):
    """The folder with profiles and game files: the app's own, or the one chosen in its settings."""
    rows = _ask(root, "SELECT custom_dir FROM settings")
    custom = rows[0][0] if rows else None
    return custom if custom and os.path.isdir(custom) else root


def modrinth_instances(system):
    out = []
    for root in system.modrinth():
        rows = _ask(root, "SELECT i.path, i.name, c.game_version, c.loader FROM instances i "
                          "LEFT JOIN instance_content_sets c ON c.id = i.applied_content_set_id",
                    "SELECT path, name, game_version, mod_loader FROM profiles")
        known = {r[0]: r[1:] for r in rows}
        for folder in subfolders(os.path.join(modrinth_home(root), "profiles")):
            base = os.path.basename(folder)
            name, version, loader = known.get(base, (base, "", ""))
            out.append(Instance("Modrinth App", name or base, folder, version or "",
                                MODRINTH_LOADERS.get(str(loader).lower(), "")))
    return out


# -- together ----------------------------------------------------------------------------------------


def instances(system=None):
    system = system or System()
    return minecraft_instances(system) + prism_instances(system) + modrinth_instances(system)


def jar_folders(system=None):
    """(folders with <version>/<version>.jar, folders with libraries)"""
    system = system or System()
    versions = [os.path.join(d, "versions") for d in system.minecraft()]
    versions += [os.path.join(modrinth_home(d), "meta", "versions") for d in system.modrinth()]
    return versions, [os.path.join(d, "libraries") for d in system.prism()]


def saves_in(folder):
    """World folders directly inside a folder."""
    return [os.path.dirname(p) for p in glob.glob(os.path.join(glob.escape(folder), "*", "level.dat"))]
