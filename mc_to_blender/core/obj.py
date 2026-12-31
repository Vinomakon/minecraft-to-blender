"""Writes OBJ + MTL + PNG textures, which nearly every 3D program can open.

OBJ has no biome colours, animated textures or pixel-art filtering. So tinted
textures are saved once per colour, only the first animation frame is kept, and
small textures are enlarged so that they stay sharp.
"""
import os
import re
import zlib

import numpy as np

from . import looks, png

MAX_SHADES = 16         # colours kept per tinted texture
NO_TINT = 0xFFFFFF


def safe_name(text):
    """A name without spaces or odd characters: many programs trip over those."""
    out = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._") or "world"
    return out if len(out) <= 80 else f"{out[:70]}_{zlib.crc32(text.encode()):08x}"


def write(path, job, sharp=None):
    """Generator that yields progress (0..1) and writes `path`, a .mtl and a texture folder.

    `sharp` overrules the job's setting.
    """
    sharp = job.settings.sharp if sharp is None else sharp
    size = job.settings.sharp_size if sharp else 0
    shift = job.origin if job.settings.origin == "world" else np.zeros(3, int)
    folder, base = os.path.split(os.path.abspath(path))
    stem = safe_name(os.path.splitext(base)[0])
    mtl_name, tex_name = stem + ".mtl", stem + "_textures"
    mesher = job.mesher
    meshes = [mesh for _, mesh in job.meshes]
    codes, colours = _shades(meshes, mesher)
    names = _names(codes, colours, mesher.materials)
    os.makedirs(os.path.join(folder, tex_name), exist_ok=True)
    yield 0.02

    mtl = ["# Made with MC to Blender"]
    for i, (code, colour) in enumerate(zip(codes.tolist(), colours.tolist())):
        tex = mesher.materials[code >> 24]
        mtl += _material(names[i], tex, job.assets.texture(tex), colour, mesher.glow.get(tex, 0),
                         folder, tex_name, size)
        yield 0.02 + 0.28 * (i + 1) / len(codes)

    # Written under other names first, so that stopping halfway leaves no broken file.
    parts = [(os.path.join(folder, n) + ".part", os.path.join(folder, n)) for n in (base, mtl_name)]
    try:
        with open(parts[1][0], "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(mtl) + "\n")
        with open(parts[0][0], "w", encoding="utf-8", newline="\n") as f:
            x, y, z = (job.origin - shift).tolist()
            f.write(f"# Made with MC to Blender. 1 unit = 1 block, Y is up.\n"
                    f"# The origin is at X {x}, Y {y}, Z {z} in Minecraft.\nmtllib {mtl_name}\n")
            counts = [1, 1, 1]
            for i, ((tx, tz), mesh) in enumerate(job.meshes):
                order = np.searchsorted(codes, _codes(mesh, mesher))
                if job.settings.split:
                    f.write(f"o tile_{tx}_{tz}\n")
                elif i == 0:
                    f.write(f"o {stem}\n")
                _write_mesh(f, mesh, order, names, codes, job, counts, shift)
                yield 0.3 + 0.7 * (i + 1) / len(meshes)
        for part, final in reversed(parts):
            os.replace(part, final)
    finally:
        for part, _ in parts:
            if os.path.exists(part):
                os.unlink(part)


# -- colours --------------------------------------------------------------------------


def _codes(mesh, mesher):
    """One number per face: texture index and tint colour."""
    rgb = np.rint(np.clip(mesh.tints, 0, 1) * 255).astype(np.int64)
    rgb = rgb[:, 0] << 16 | rgb[:, 1] << 8 | rgb[:, 2]
    tinted = np.array([m in mesher.tinted for m in mesher.materials])
    return mesh.mats.astype(np.int64) << 24 | np.where(tinted[mesh.mats], rgb, NO_TINT)


def _shades(meshes, mesher):
    """(every code in use, the colour to save it with). Close colours share one."""
    found = [np.unique(_codes(m, mesher), return_counts=True) for m in meshes]
    codes, where = np.unique(np.concatenate([c for c, _ in found]), return_inverse=True)
    counts = np.bincount(where.reshape(-1), np.concatenate([n for _, n in found]))
    colours = codes & 0xFFFFFF
    for mat in np.unique(codes >> 24):
        rows = np.flatnonzero(codes >> 24 == mat)
        if len(rows) <= MAX_SHADES:
            continue
        rgb = np.stack([colours[rows] >> s & 255 for s in (16, 8, 0)], axis=1)
        for bits in range(1, 9):
            _, bins = np.unique(rgb >> bits, axis=0, return_inverse=True)
            bins = bins.reshape(-1)
            if bins.max() < MAX_SHADES:
                break
        weight = np.bincount(bins, counts[rows])
        mean = np.stack([np.bincount(bins, counts[rows] * rgb[:, i]) / weight for i in range(3)], axis=1)
        mean = np.rint(mean).astype(np.int64)
        colours[rows] = (mean[:, 0] << 16 | mean[:, 1] << 8 | mean[:, 2])[bins]
    return codes, colours


def _names(codes, colours, materials):
    """Material name per code. Codes that look the same get the same name."""
    out, taken = [], {}
    for code, colour in zip(codes.tolist(), colours.tolist()):
        key = code >> 24, colour
        name = safe_name(materials[key[0]].replace("minecraft:", "", 1))
        if colour != NO_TINT:
            name += f"_{colour:06x}"
        base, n = name, 2
        while taken.setdefault(name, key) != key:
            name, n = f"{base}_{n}", n + 1
        out.append(name)
    return out


# -- materials --------------------------------------------------------------------------


def _material(name, tex, texture, colour, model_glow, folder, tex_name, size):
    lines = ["", f"newmtl {name}"]
    if texture.missing:
        return lines + ["Kd %.4f %.4f %.4f" % looks.missing_colour(tex), "Ks 0 0 0", "d 1", "illum 1"]
    image = f"{tex_name}/{name}.png"
    with open(os.path.join(folder, tex_name, name + ".png"), "wb") as f:
        f.write(_image(texture, colour, size))
    lines += ["Kd 1 1 1", f"map_Kd {image}", "d 1"]
    if texture.alpha != "opaque":
        lines.append(f"map_d {image}")
    lines += ["Ks 0.5 0.5 0.5", "Ns 800", "illum 2"] if "water" in tex else ["Ks 0 0 0", "Ns 10", "illum 1"]
    glow = looks.glow_strength(tex, model_glow)
    if glow:
        lines += [f"Ke {glow:g} {glow:g} {glow:g}", f"map_Ke {image}"]
    return lines


def _image(texture, colour, size):
    px = texture.pixels
    if px is None:          # a kind of PNG the decoder does not know: pass it on as it is
        return texture.data
    h = px.shape[0] // texture.frames
    px = px[texture.frame * h:(texture.frame + 1) * h]
    if colour != NO_TINT:
        tint = np.array([colour >> 16, colour >> 8 & 255, colour & 255, 255], np.uint16)
        px = ((px * tint + 127) // 255).astype(np.uint8)
    if px.shape[1] < size:
        k = size // px.shape[1]
        px = px.repeat(k, axis=0).repeat(k, axis=1)
    return png.encode(px[:, :, :3] if texture.alpha == "opaque" else px)


# -- geometry ---------------------------------------------------------------------------


def _write_mesh(f, mesh, material, names, codes, job, counts, shift):
    n = len(mesh.mats)
    by_name = {}
    group = np.array([by_name.setdefault(name, len(by_name)) for name in names])[material]
    order = np.argsort(group, kind="stable")
    group = group[order]
    verts = mesh.verts[order]

    uvs = mesh.uvs[order].astype(np.float64)
    for mat in np.unique(mesh.mats):        # textures are cropped to one frame, so stretch V to match
        t = job.assets.texture(job.mesher.materials[mat])
        if t.frames > 1 and t.pixels is not None:
            rows = mesh.mats[order] == mat
            uvs[rows, :, 1] = uvs[rows, :, 1] * t.frames - (t.frames - 1 - t.frame)

    a, b, c, d = (verts[:, i].astype(np.float64) for i in range(4))
    normals = np.cross(c - a, d - b)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)

    # Added at the very end: far from 0, 0 the meshes' own numbers would be too coarse.
    verts = verts.astype(np.float64) + shift
    corner = [_shared(verts.reshape(-1, 3), 1024), _shared(uvs.reshape(-1, 2), 4096), _shared(normals, 1000)]
    for tag, (rows, _) in zip(("v", "vt", "vn"), corner):
        line = tag + " %.4f" * rows.shape[1] + "\n"
        f.write((line * len(rows)) % tuple((rows + 0.0).ravel().tolist()))
    index = np.empty((n, 4, 3), np.int64)
    index[:, :, 0] = corner[0][1].reshape(n, 4) + counts[0]
    index[:, :, 1] = corner[1][1].reshape(n, 4) + counts[1]
    index[:, :, 2] = corner[2][1][:, None] + counts[2]
    for i in range(3):
        counts[i] += len(corner[i][0])

    label = list(by_name)
    starts = np.flatnonzero(np.r_[True, group[1:] != group[:-1]])
    for start, end in zip(starts.tolist(), [*starts[1:].tolist(), n]):
        f.write(f"usemtl {label[group[start]]}\ns off\n")
        f.write(("f %d/%d/%d %d/%d/%d %d/%d/%d %d/%d/%d\n" * (end - start)) % tuple(index[start:end].ravel().tolist()))


def _shared(rows, steps):
    """(distinct rows, index of each input row). Rows closer than 1/steps count as equal."""
    grid = np.rint(rows * steps).astype(np.int64)
    grid -= grid.min(axis=0)
    key = np.zeros(len(rows), np.int64)
    for i, size in enumerate((grid.max(axis=0) + 1).tolist()):
        key = key * size + grid[:, i]
    _, first, index = np.unique(key, return_index=True, return_inverse=True)
    return rows[first], index.reshape(-1)
