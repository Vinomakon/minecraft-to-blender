"""Layered access to blockstates, models and textures.

Layers go from low to high priority: game jar, mods, resource packs. When the
top file is broken, lookup falls back to the layer below.
"""
import io
import json
import os
import re
import zipfile
from collections import Counter

from . import png
from .world import with_ns

WANTED = re.compile(
    r"^(?:assets/[^/]+/(?:blockstates|models|textures|font)/.+\.(?:json|png|mcmeta)"
    r"|data/[^/]+/(?:worldgen/biome|banner_pattern)/.+\.json)$")


def loads(raw):
    """JSON as mods and packs really write it: BOMs, comments, trailing commas."""
    text = raw.decode("utf-8-sig", "replace")
    try:
        return json.loads(text, strict=False)
    except ValueError:
        text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m[1] or "", text, flags=re.S)
        text = re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m[1] or "", text)
        return json.loads(text, strict=False)


class ZipFiles:
    def __init__(self, src):
        self.zip = zipfile.ZipFile(src)
        self.names = self.zip.namelist()

    def read(self, name):
        return self.zip.read(name)

    def close(self):
        self.zip.close()


class DirFiles:
    def __init__(self, path):
        self.path = path
        self.names = []
        for root, _, files in os.walk(path):
            rel = os.path.relpath(root, path).replace(os.sep, "/")
            self.names += [f if rel == "." else f"{rel}/{f}" for f in files]

    def read(self, name):
        with open(os.path.join(self.path, *name.split("/")), "rb") as f:
            return f.read()

    def close(self):
        pass


def _format_range(entry):
    """(low, high) resource pack formats that a pack.mcmeta overlay applies to."""
    def major(v):
        return v[0] if isinstance(v, list) else v
    if "min_format" in entry:
        return major(entry["min_format"]), major(entry.get("max_format", 1 << 30))
    f = entry.get("formats", 0)
    if isinstance(f, dict):
        return f.get("min_inclusive", 0), f.get("max_inclusive", 1 << 30)
    if isinstance(f, list):
        return f[0], f[-1]
    return f, f


class Assets:
    def __init__(self):
        self.index = {}          # path -> [(files, real name)], lowest priority first
        self.layers = []         # labels, for the report
        self.problems = Counter()
        self.pack_format = None
        self._open = []
        self._json = {}
        self._tex = {}
        self.glyphs = None       # letters for signs, filled in by special.py
        self._mods = {}          # jar path -> files

    # -- adding layers -----------------------------------------------------

    def _open_path(self, path):
        files = DirFiles(path) if os.path.isdir(path) else ZipFiles(path)
        self._open.append(files)
        return files

    def _add(self, files, prefix=""):
        n = len(prefix)
        for name in files.names:
            if name.startswith(prefix) and WANTED.match(name[n:]):
                self.index.setdefault(name[n:], []).append((files, name))

    def _overlays(self, files, prefix=""):
        try:
            meta = loads(files.read(prefix + "pack.mcmeta"))
            entries = (meta.get("overlays") or {}).get("entries") or []
        except (KeyError, OSError, ValueError, AttributeError):
            return
        for e in entries:
            try:
                low, high = _format_range(e)
                if self.pack_format is None or low <= self.pack_format <= high:
                    self._add(files, prefix + e["directory"].strip("/") + "/")
            except (KeyError, TypeError, IndexError):
                self.problems["resource pack overlay ignored"] += 1

    def _try(self, what, path, fn):
        try:
            fn()
            self.layers.append(f"{what}: {os.path.basename(path)}")
            return True
        except (OSError, zipfile.BadZipFile, ValueError, RuntimeError) as e:
            self.problems[f"{what} unreadable: {os.path.basename(path)} ({e})"] += 1
            return False

    def add_game(self, jar):
        def go():
            files = self._open_path(jar)
            try:
                v = loads(files.read("version.json")).get("pack_version")
                if isinstance(v, dict):
                    v = v.get("resource_major", v.get("resource"))
                self.pack_format = v
            except (KeyError, ValueError):
                pass
            self._add(files)
        return self._try("game", jar, go)

    def add_mod(self, path):
        def go():
            files = self._open_path(path)
            self._mods[path] = files
            self._nested(files, 0)
            self._add(files)
        return self._try("mod", path, go)

    def _nested(self, files, depth):
        """Fabric and NeoForge ship libraries, even whole mods, as jars in jars."""
        for name in files.names:
            if depth < 3 and name.endswith(".jar") and name.startswith(("META-INF/jars/", "META-INF/jarjar/")):
                try:
                    inner = ZipFiles(io.BytesIO(files.read(name)))
                except (zipfile.BadZipFile, OSError, RuntimeError):
                    continue
                self._nested(inner, depth + 1)
                if any(WANTED.match(n) for n in inner.names):
                    self._open.append(inner)
                    self._add(inner)

    def add_pack(self, path):
        def go():
            files = self._open_path(path)
            prefix = ""
            if not any(n.startswith("assets/") for n in files.names):
                # Packs that were zipped together with their outer folder.
                for n in files.names:
                    if n.count("/") == 1 and n.endswith("/pack.mcmeta"):
                        prefix = n[:-len("pack.mcmeta")]
            self._add(files, prefix)
            self._overlays(files, prefix)
        return self._try("pack", path, go)

    def add_builtin_pack(self, ident):
        """Packs that live inside a mod, such as 'continuity:default'."""
        prefix = f"resourcepacks/{ident.split(':')[-1]}/"
        for path, files in self._mods.items():
            if any(n.startswith(prefix) for n in files.names):
                self._add(files, prefix)
                self._overlays(files, prefix)
                self.layers.append(f"pack: {ident} (inside {os.path.basename(path)})")
                return True
        return False

    def close(self):
        for f in self._open:
            f.close()
        self._open.clear()

    # -- lookups -------------------------------------------------------------

    def read(self, path):
        for files, name in reversed(self.index.get(path, ())):
            try:
                return files.read(name)
            except Exception:
                self.problems[f"unreadable file {path}"] += 1
        return None

    def json(self, path):
        """Parsed JSON object from the highest layer that has a valid one, or None."""
        if path not in self._json:
            out = None
            for files, name in reversed(self.index.get(path, ())):
                try:
                    out = loads(files.read(name))
                    if isinstance(out, dict):
                        break
                    out = None
                except Exception:
                    self.problems[f"invalid JSON {path}"] += 1
            self._json[path] = out
        return self._json[path]

    @staticmethod
    def path(kind, ident, ext):
        ns, _, p = with_ns(ident).partition(":")
        return f"assets/{ns}/{kind}/{p}.{ext}"

    def blockstate(self, name):
        return self.json(self.path("blockstates", name, "json"))

    def model(self, name):
        """Model with its parents merged in, or None."""
        merged, seen = {}, set()
        while name and not str(name).startswith("builtin/"):
            name = with_ns(name)
            if name in seen or len(seen) > 32:
                break
            seen.add(name)
            m = self.json(self.path("models", name, "json"))
            if m is None:
                if len(seen) == 1:
                    return None
                self.problems[f"missing parent model {name}"] += 1
                break
            textures = dict(m.get("textures") or {})
            textures.update(merged.get("textures") or {})
            merged = {**m, **merged, "textures": textures}
            name = m.get("parent")
        return merged

    def texture(self, ident):
        ident = with_ns(ident)
        if ident not in self._tex:
            self._tex[ident] = Texture(self, ident)
        return self._tex[ident]

    def has_image(self, ident):
        return ident in self._tex

    def add_image(self, ident, rgb):
        """Register a generated texture (uint8 RGB)."""
        self._tex[ident] = Texture(self, ident, png.encode(rgb))


class Texture:
    """What the mesher needs to know about one texture."""

    def __init__(self, assets, ident, data=None):
        self.ident = ident
        self.data = data or assets.read(assets.path("textures", ident, "png"))
        self.missing = self.data is None
        self.frames, self.frame = 1, 0
        self.alpha = "opaque"    # opaque, cutout or blend
        self.pixels = None
        if self.missing:
            return
        try:
            w, h = png.size(self.data)
        except Exception:
            self.missing, self.data = True, None
            assets.problems[f"broken texture {ident}"] += 1
            return
        meta = assets.json(assets.path("textures", ident, "png.mcmeta")) or {}
        anim = meta.get("animation")
        if isinstance(anim, dict):
            fh = anim.get("height") or (h if anim.get("width") else min(w, h))
            self.frames = max(1, h // fh)
            order = anim.get("frames")
            if order:
                first = order[0].get("index", 0) if isinstance(order[0], dict) else order[0]
                self.frame = first if 0 <= first < self.frames else 0
        try:
            self.pixels = png.decode(self.data)
            a = self.pixels[:, :, 3]
            if a.min() < 255:
                partial = ((a > 25) & (a < 230)).mean()
                self.alpha = "blend" if partial > 0.02 else "cutout"
        except Exception:
            self.alpha = "cutout"
            assets.problems[f"texture not analysed {ident}"] += 1
