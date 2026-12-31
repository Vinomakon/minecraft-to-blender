"""Name, description and picture of resource packs and mods, for showing them in a list."""
import os
import re
import zipfile
from dataclasses import dataclass

from .assets import loads


@dataclass
class Info:
    name: str
    about: str = ""
    icon: bytes = b""


def _reader(path):
    """(function that reads a file from a pack or mod or gives None, function to close it)"""
    if os.path.isdir(path):
        def read(name):
            try:
                with open(os.path.join(path, *name.split("/")), "rb") as f:
                    return f.read()
            except OSError:
                return None
        return read, lambda: None
    archive = zipfile.ZipFile(path)

    def read(name):
        try:
            return archive.read(name)
        except (KeyError, OSError, RuntimeError, zipfile.BadZipFile):
            return None
    return read, archive.close


def plain(text):
    """The words of a Minecraft text: a string, or nested parts, without colour codes."""
    if isinstance(text, list):
        return "".join(map(plain, text))
    if isinstance(text, dict):
        words = text.get("text", text.get("fallback", ""))
        return plain(words) + plain(text.get("extra", []))
    return re.sub("§.", "", text) if isinstance(text, str) else ""


def _json(raw):
    try:
        out = loads(raw) if raw else None
    except ValueError:
        out = None
    return out if isinstance(out, dict) else {}


def _line(text):
    return " ".join(text.split())


def pack(path):
    """Info about a resource pack. `path` is '' for packs that live inside mods."""
    name = os.path.basename(path)
    out = Info(name[:-4] if name.lower().endswith((".zip", ".jar")) else name)
    if not path:
        return out
    if path.lower().endswith(".jar"):
        return mod(path)
    try:
        read, close = _reader(path)
    except (OSError, zipfile.BadZipFile):
        out.about = "This file cannot be read"
        return out
    try:
        meta = _json(read("pack.mcmeta")).get("pack")
        out.about = _line(plain(meta.get("description", ""))) if isinstance(meta, dict) else ""
        out.icon = read("pack.png") or b""
    finally:
        close()
    return out


def mod(path):
    """Info about a mod for Fabric, Quilt, Forge or NeoForge."""
    out = Info(os.path.basename(path).removesuffix(".jar"))
    try:
        read, close = _reader(path)
    except (OSError, zipfile.BadZipFile):
        out.about = "This file cannot be read"
        return out
    try:
        icon = version = ""
        fabric = _json(read("fabric.mod.json"))
        quilt = _json(read("quilt.mod.json")).get("quilt_loader")
        toml = read("META-INF/neoforge.mods.toml") or read("META-INF/mods.toml")
        if fabric:
            meta = fabric
            version = fabric.get("version")
        elif isinstance(quilt, dict):
            meta = quilt.get("metadata") if isinstance(quilt.get("metadata"), dict) else {}
            version = quilt.get("version")
        elif toml:
            text = toml.decode("utf-8", "replace")
            found = {k: re.search(rf'^\s*{k}\s*=\s*(?:"""|\'\'\'|"|\')\s*(.*?)\s*(?:"""|\'\'\'|"|\')\s*(?:#.*)?$', text, re.M | re.S)
                     for k in ("displayName", "version", "logoFile", "description")}
            found = {k: m[1] for k, m in found.items() if m}
            meta = {"name": found.get("displayName"), "description": found.get("description"), "icon": found.get("logoFile")}
            version = found.get("version")
        else:
            meta = {}
        icon = meta.get("icon")
        if isinstance(icon, dict):          # one picture per size: the middle one will do
            icon = icon[sorted(icon, key=lambda k: int(k) if k.isdigit() else 0)[len(icon) // 2]] if icon else ""
        if isinstance(meta.get("name"), str) and meta["name"]:
            out.name = meta["name"]
        about = _line(plain(meta.get("description") or ""))
        version = version if isinstance(version, str) and "${" not in version else ""
        out.about = "  ·  ".join(t for t in (version, about) if t)
        if isinstance(icon, str) and icon:
            out.icon = read(icon.lstrip("./")) or b""
    finally:
        close()
    return out
