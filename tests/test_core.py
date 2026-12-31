"""Run with: python3 -m unittest discover tests   (needs numpy, not Blender)"""
import json
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "mc_to_blender"), HERE]

import make_world as mw                             # noqa: E402
from core import bake, defaults, job, obj, png, special, world     # noqa: E402
from core.assets import Assets                      # noqa: E402
from core.mesher import Mesher                      # noqa: E402

BLOCKS = {(1, 1, 1): "testmod:ruby_block", (3, 1, 1): "gadgets:gear", (5, 1, 1): "testmod:machine",
          (7, 1, 1): "gone:mystery[facing=east]", (9, 1, 1): "base:rock", (10, 1, 1): "base:rock"}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def file(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def world(self, blocks=BLOCKS, **kw):
        self.n += 1
        path = os.path.join(self.tmp.name, f"w{self.n}")
        mw.write_world(path, blocks, **kw)
        w = world.World(path)
        self.addCleanup(w.close)
        return w

    def assets(self, *packs):
        a = Assets()
        self.addCleanup(a.close)
        a.add_game(self.file("game.jar", mw.jar({
            "assets/base/blockstates/rock.json": {"variants": {"": {"model": "base:block/rock"}}},
            "assets/base/models/block/rock.json": mw.cube_all("base:block/rock"),
            "assets/base/textures/block/rock.png": mw.png((90, 90, 90))})))
        a.add_mod(self.file("mod.jar", mw.mod_jar()))
        for i, p in enumerate(packs):
            a.add_pack(self.file(f"pack{i}.zip", p))
        return a

    def mesh(self, w, a):
        m = Mesher(w.dimensions["minecraft:overworld"], a, (0, 0, 0, 16, 16, 16), np.zeros(3, int))
        return m, m.build(*m.tiles()[0])


class SaveFormats(Fixture):
    def test_every_format_and_compression(self):
        for fmt in ("1.15", "1.16", "1.18", "26.3"):
            for comp in (1, 2, 3, 4):
                with self.subTest(fmt=fmt, compression=comp):
                    w = self.world(fmt=fmt, compression=comp)
                    s = w.dimensions["minecraft:overworld"].chunk(0, 0).sections[0]
                    got = {(i & 15, i >> 8, i >> 4 & 15): w.registry.states[s[i]] for i in np.flatnonzero(s)}
                    want = {k: world.parse_state(v) for k, v in BLOCKS.items()}
                    self.assertEqual(got, want)
                    self.assertFalse(w.problems)

    def test_corrupt_chunk_is_reported_not_fatal(self):
        w = self.world(corrupt=True)
        d = w.dimensions["minecraft:overworld"]
        self.assertIsNone(d.chunk(1, 0))
        self.assertIsNotNone(d.chunk(0, 0))
        self.assertEqual(sum(w.problems.values()), 1)

    def test_large_palette(self):
        blocks = {(i & 15, i >> 8, i >> 4 & 15): f"m:b{i}" for i in range(40)}
        for fmt in ("1.15", "26.3"):
            s = self.world(blocks, fmt=fmt)
            c = s.dimensions["minecraft:overworld"].chunk(0, 0).sections[0]
            self.assertEqual([s.registry.states[i][0] for i in c[:40]], [f"m:b{i}" for i in range(40)])


class Modded(Fixture):
    def test_modded_blocks(self):
        m, mesh = self.mesh(self.world(), self.assets())
        self.assertIn("testmod:block/ruby_block", m.materials)
        self.assertIn("gadgets:block/gear", m.materials)             # from a jar in a jar
        self.assertIn("missing:gone:mystery", m.materials)           # mod is not installed
        self.assertEqual(dict(m.issues["unknown"]), {"gone:mystery": 1})
        self.assertEqual(dict(m.issues["special"]), {"testmod:machine": 1})
        # Six blocks with six sides, minus the two that touch.
        self.assertEqual(len(mesh.mats), 34)

    def test_pack_overrides_and_broken_pack_falls_back(self):
        good = mw.jar({"assets/testmod/textures/block/ruby_block.png": mw.png((0, 0, 255), 32)})
        broken = mw.jar({"assets/base/blockstates/rock.json": "{nope", "pack.mcmeta": "junk"})
        a = self.assets(good, broken)
        a.add_pack(self.file("notazip.zip", b"hello"))
        m, _ = self.mesh(self.world(), a)
        self.assertEqual(a.texture("testmod:block/ruby_block").pixels.shape, (32, 32, 4))
        self.assertIn("base:block/rock", m.materials)
        self.assertEqual(len(a.problems), 2)


class Special(Fixture):
    """Chests and banners, with stand-in textures."""

    def setUp(self):
        super().setUp()
        self.a = self.assets(mw.jar({
            f"assets/{k}.png": mw.png(c, 64, alpha) for k, c, alpha in (
                ("minecraft/textures/entity/chest/normal", (200, 100, 0), 255),
                ("minecraft/textures/entity/chest/normal_left", (200, 100, 0), 255),
                ("minecraft/textures/entity/chest/normal_right", (200, 100, 0), 255),
                ("minecraft/textures/entity/chest/copper_exposed", (200, 100, 0), 255),
                ("testmod/textures/entity/chest/ruby", (200, 0, 0), 255),
                ("minecraft/textures/entity/banner_base", (90, 60, 30), 255),
                ("minecraft/textures/entity/banner/base", (255, 255, 255), 255),
                ("minecraft/textures/entity/banner/border", (255, 255, 255), 255),
                ("minecraft/textures/entity/banner/creeper", (255, 255, 255), 0))}))

    def bounds(self, name, **props):
        v = np.concatenate([q.verts for q in special.build(self.a, name, props)]) * 16
        return v.min(axis=0).round(), v.max(axis=0).round()

    def test_chest_faces_the_right_way(self):
        # The lock sticks out one pixel on the front.
        for facing, axis, end in (("south", 2, 1), ("north", 2, 0), ("east", 0, 1), ("west", 0, 0)):
            lo, hi = self.bounds("minecraft:chest", facing=facing)
            self.assertEqual((lo, hi)[end][axis], (0, 16)[end], facing)
            self.assertEqual(hi[1], 14)

    def test_double_chest_halves_meet(self):
        # Facing north, the game puts the 'left' half west of the 'right' half.
        _, hi = self.bounds("minecraft:chest", facing="north", type="left")
        lo, _ = self.bounds("minecraft:chest", facing="north", type="right")
        self.assertEqual((hi[0], lo[0]), (16, 0))

    def test_chest_textures(self):
        self.assertTrue(special.chest_texture(self.a, "minecraft:waxed_exposed_copper_chest", "").endswith("copper_exposed"))
        self.assertTrue(special.chest_texture(self.a, "testmod:ruby_chest", "").endswith("chest/ruby"))
        self.assertIsNone(special.chest_texture(self.a, "testmod:other_chest", ""))

    def test_wall_banner_hangs_on_its_wall(self):
        lo, hi = self.bounds("minecraft:red_wall_banner", facing="south")
        self.assertLess(hi[2], 5)
        self.assertLess(lo[1], -10)      # hangs into the block below

    def test_banner_patterns_from_new_and_old_saves(self):
        at = {"x": 1, "y": 1, "z": 1}
        new = {"id": "minecraft:banner", **at, "patterns": [
            {"pattern": "minecraft:creeper", "color": "black"}, {"pattern": "minecraft:border", "color": "blue"}]}
        old = {"id": "minecraft:banner", **at, "Patterns": [
            {"Pattern": "cre", "Color": 15}, {"Pattern": "bo", "Color": 11}]}
        blocks = {(1, 1, 1): "minecraft:red_banner", (3, 1, 1): "minecraft:red_banner"}
        for fmt, entity in (("26.3", new), ("1.18", new), ("1.16", old), ("1.15", old)):
            with self.subTest(fmt=fmt):
                w = self.world(blocks, fmt=fmt, entities=[entity])
                self.assertFalse(w.problems)
                w.dimensions["minecraft:overworld"].chunk(0, 0)
                designs = [special.flag_texture(self.a, "red", dict(p).get(special.PATTERNS, ""))
                           for _, p in w.registry.states[1:]]
                self.assertEqual(len(set(designs)), 2)
                plain, painted = (self.a.texture(d).pixels[0, 0, :3].tolist() for d in designs)
                self.assertEqual(plain, [0xB0, 0x2E, 0x26])
                self.assertEqual(painted, [0x3C, 0x44, 0xAA])     # the clear creeper changes nothing


class CodeDrawn(Fixture):
    """Shulker boxes, beds, pots, heads and signs, with stand-in textures."""

    def setUp(self):
        super().setUp()
        entity = {k: mw.png((200, 100, 0), 64) for k in (
            "shulker/shulker", "shulker/shulker_red", "bed/red", "decorated_pot/decorated_pot_base",
            "decorated_pot/decorated_pot_side", "decorated_pot/heart_pottery_pattern", "skeleton/skeleton",
            "zombie/zombie", "piglin/piglin", "enderdragon/dragon", "player/wide/steve", "signs/oak", "signs/hanging/oak")}
        letters = np.zeros((8, 16, 4), np.uint8)
        letters[:, :5] = letters[:, 8:11] = 255         # A is 5 pixels wide, B is 3
        self.a = self.assets(mw.jar({
            **{f"assets/minecraft/textures/entity/{k}.png": v for k, v in entity.items()},
            "assets/minecraft/textures/font/ascii.png": png.encode(letters),
            "assets/minecraft/font/default.json": {"providers": [{"type": "reference", "id": "minecraft:include/all"}]},
            "assets/minecraft/font/include/all.json": {"providers": [
                {"type": "space", "advances": {" ": 4}},
                {"type": "bitmap", "file": "minecraft:font/ascii.png", "ascent": 7, "chars": ["AB"]}]}}))

    def quads(self, name, **props):
        return special.build(self.a, "minecraft:" + name, props)

    def bounds(self, name, **props):
        v = np.concatenate([q.verts for q in self.quads(name, **props)]) * 16
        return v.min(axis=0).round(1).tolist(), v.max(axis=0).round(1).tolist()

    def test_shulker_box_fills_its_block(self):
        for facing in ("up", "down", "north", "south", "east", "west"):
            self.assertEqual(self.bounds("red_shulker_box", facing=facing), ([0, 0, 0], [16, 16, 16]), facing)
        self.assertEqual({q.tex for q in self.quads("shulker_box")}, {"minecraft:entity/shulker/shulker"})

    def test_shulker_lid_and_base_are_not_in_one_plane(self):
        # Blender draws black spots where see-through faces share a plane.
        sides = sorted({round(float(q.verts[0, 0]), 5) for q in self.quads("shulker_box", facing="up")
                        if np.ptp(q.verts[:, 0]) < 1e-9})
        self.assertEqual(len(sides), 4)

    def test_bed_legs_are_at_the_outer_ends(self):
        for part, facing, side in (("head", "south", 1), ("foot", "south", 0), ("head", "north", 0), ("foot", "north", 1)):
            quads = self.quads("red_bed", part=part, facing=facing)
            legs = np.concatenate([q.verts for q in quads if q.verts[:, 1].max() < 0.01]) * 16
            self.assertEqual((legs[:, 2].min().round(), legs[:, 2].max().round()), ((0, 3), (13, 16))[side])
            lo, hi = self.bounds("red_bed", part=part, facing=facing)
            self.assertEqual((lo, hi), ([0, 0, 0], [16, 9, 16]))

    def test_pot_shows_each_sherd_on_its_side(self):
        # A pot faces the way its builder looked, so its front is on the opposite side.
        for facing, axis, edge in (("north", 2, 15), ("south", 2, 1), ("west", 0, 15), ("east", 0, 1)):
            quads = self.quads("decorated_pot", facing=facing, **{special.SHERDS: ",,,minecraft:heart_pottery_sherd"})
            front, = (q for q in quads if q.tex.endswith("heart_pottery_pattern"))
            np.testing.assert_allclose(front.verts[:, axis] * 16, edge, atol=1e-6, err_msg=facing)
        self.assertEqual(self.bounds("decorated_pot"), ([1, 0, 1], [15, 19.9, 15]))

    def test_sherds_from_new_and_old_saves(self):
        names = ["minecraft:brick", "minecraft:heart_pottery_sherd", "minecraft:brick", "minecraft:brick"]
        for sherds in (names, {k: {"id": n} for k, n in zip(("back", "left", "right", "front"), names)}):
            self.assertEqual(special.read_sherds({"sherds": sherds}), ",minecraft:heart_pottery_sherd,,")
        self.assertEqual(special.read_sherds({"sherds": ["minecraft:brick"] * 4}), "")

    def test_heads(self):
        self.assertEqual(self.bounds("skeleton_skull", rotation="0"), ([4, 0, 4], [12, 8, 12]))
        self.assertEqual(self.bounds("skeleton_wall_skull", facing="south"), ([4, 4, 0], [12, 12, 8]))
        self.assertEqual(self.bounds("skeleton_wall_skull", facing="west"), ([8, 4, 4], [16, 12, 12]))
        self.assertEqual(self.bounds("zombie_head", rotation="0")[1][0], 12.2)          # with its hat
        self.assertLess(self.bounds("dragon_head", rotation="0")[0][2], -8)              # snout to the north
        self.assertTrue(self.quads("piglin_wall_head", facing="north"))
        self.assertEqual(self.quads("player_head")[0].tex, "minecraft:entity/player/wide/steve")

    def test_faces_point_outwards(self):
        for name in ("skeleton_skull", "red_bed", "oak_sign"):
            quads = self.quads(name, rotation="0")[:6]
            middle = np.mean([q.verts.mean(axis=0) for q in quads], axis=0)
            for q in quads:
                n = np.cross(q.verts[1] - q.verts[0], q.verts[3] - q.verts[0])
                self.assertGreater((q.verts.mean(axis=0) - middle) @ n, 0, name)

    def test_empty_texture_parts_are_left_out(self):
        a = self.assets(mw.jar({"assets/minecraft/textures/entity/skeleton/skeleton.png": mw.png((9, 9, 9), 64, 0)}))
        self.assertEqual(special.build(a, "minecraft:skeleton_skull", {}), [])

    def test_signs(self):
        lo, hi = self.bounds("oak_wall_sign", facing="south")
        self.assertEqual((lo[0], hi[0], lo[2]), (0, 16, .3))
        self.assertEqual(self.bounds("oak_sign", rotation="0")[0][1], 0)
        plank = self.bounds("oak_wall_hanging_sign", facing="south")
        self.assertEqual(plank, ([0, 0, 6], [16, 16, 10]))
        chains = [len(self.quads("oak_hanging_sign", rotation="0", attached=v)) for v in ("false", "true")]
        self.assertGreater(*chains)

    def test_sign_text(self):
        quads = special.sign_text(self.a, "minecraft:oak_wall_sign", {
            "facing": "south", special.TEXT: special.read_text({"front_text": {"messages": ["AB", "", "", ""]}}, 5000)})
        self.assertEqual(len(quads), 2)
        a, b = (q.verts for q in quads)
        self.assertLess(a[:, 0].max(), b[:, 0].min())               # reads from left to right
        board = max(q.verts[:, 2].max() for q in self.quads("oak_wall_sign", facing="south"))
        self.assertTrue(board < a[:, 2].min() < board + 0.01)       # just in front of the board
        self.assertGreater(np.cross(a[1] - a[0], a[3] - a[0])[2], 0)
        self.assertAlmostEqual((np.ptp(a[:, 0]) / np.ptp(b[:, 0])), 5 / 3)

    def test_long_lines_stop_at_a_space(self):
        text = special.read_text({"front_text": {"messages": ["AAAAA AAAAA AAAAA", "A" * 40]}}, 5000)
        quads = special.sign_text(self.a, "minecraft:oak_sign", {"rotation": "0", special.TEXT: text})
        self.assertEqual(len(quads), 10 + 15)

    def test_text_from_new_and_old_saves(self):
        def read(entity, version):
            return json.loads(special.read_text(entity, version) or "[]")
        dark = 0x660000
        self.assertEqual(read({"front_text": {"messages": ["A", {"text": "B", "color": "gold"}], "color": "red"}}, 5000)[0],
                         [[["A", dark]], [["B", 0xFFAA00]]])
        self.assertEqual(read({"front_text": {"messages": ['{"text":"A","extra":["B"]}', '""'], "color": "red"}}, 3465)[0],
                         [[["A", dark], ["B", dark]], []])
        self.assertEqual(read({"Text1": '{"text":"A"}', "Text2": '{"text":""}', "Color": "red", "GlowingText": 1}, 2860)[0][0],
                         [["A", 0xFF0000]])
        self.assertEqual(read({"front_text": {"messages": ['"A"']}}, 5000)[0][0][0][0], '"A"')
        self.assertEqual(read({"front_text": {"messages": ["", ""]}}, 5000), [])

    def test_text_reaches_the_mesh_also_with_a_model_file(self):
        self.a.add_pack(self.file("model.zip", mw.jar({
            "assets/minecraft/blockstates/oak_sign.json": {"variants": {"": {"model": "base:block/rock"}}},
            "assets/minecraft/blockstates/oak_wall_sign.json": {"variants": {"": {"model": "minecraft:block/empty"}}},
            "assets/minecraft/models/block/empty.json": {"textures": {"particle": "base:block/rock"}}})))
        for name in ("oak_sign", "oak_wall_sign"):
            entity = {"id": "minecraft:sign", "x": 1, "y": 1, "z": 1, "front_text": {"messages": ["AB", "", "", ""]}}
            m, mesh = self.mesh(self.world({(1, 1, 1): "minecraft:" + name}, entities=[entity]), self.a)
            letters = mesh.mats == m.materials.index("minecraft:font/ascii")
            self.assertEqual(int(letters.sum()), 2, name)
            self.assertGreater(len(mesh.mats), 2)
            self.assertFalse(m.issues["hidden"] + m.issues["special"])


class ObjExport(Fixture):
    """Exports a small world and reads the files back."""

    def export(self, blocks, extra=None, **kw):
        files = {
            "assets/minecraft/blockstates/grass_block.json": {"variants": {"": {"model": "minecraft:block/grass"}}},
            "assets/minecraft/models/block/grass.json": mw.cube_all("minecraft:block/grass", tintindex=0),
            "assets/minecraft/textures/block/grass.png": mw.png((200, 200, 200)),
            "assets/minecraft/blockstates/sea_lantern.json": {"variants": {"": {"model": "minecraft:block/sea_lantern"}}},
            "assets/minecraft/models/block/sea_lantern.json": mw.cube_all("minecraft:block/sea_lantern"),
            # Two animation frames; the second one comes first.
            "assets/minecraft/textures/block/sea_lantern.png": png.encode(
                np.repeat(np.array([[[255, 0, 0]], [[0, 0, 255]]], np.uint8), 16, axis=0).repeat(16, axis=1)),
            "assets/minecraft/textures/block/sea_lantern.png.mcmeta": {"animation": {"frames": [1, 0]}},
            "assets/minecraft/blockstates/glass.json": {"variants": {"": {"model": "minecraft:block/glass"}}},
            "assets/minecraft/models/block/glass.json": mw.cube_all("minecraft:block/glass"),
            "assets/minecraft/textures/block/glass.png": mw.png((255, 255, 255), alpha=0), **(extra or {})}
        self.n += 1
        folder = os.path.join(self.tmp.name, f"e{self.n}")
        mw.write_world(folder, blocks)
        s = job.Settings(world_path=folder, center_x=8, center_z=8, size=16, y_min=0, y_max=15,
                         jar=self.file("obj.jar", mw.jar(files)), **kw)
        self.job = job.Job(s)
        self.addCleanup(self.job.close)
        list(self.job.run())
        path = os.path.join(self.tmp.name, f"My world {self.n}.obj")
        done = list(obj.write(path, self.job, sharp=False))
        self.assertEqual(done, sorted(done))
        self.assertAlmostEqual(done[-1], 1)
        return path

    def read(self, path):
        """({material: [face corners as (position, uv, normal)]}, {material: {key: value}})"""
        rows, faces, mats, lib = {"v": [], "vt": [], "vn": []}, {}, {}, None
        with open(path) as f:
            for line in f:
                tag, *rest = line.split()
                if tag in rows:
                    rows[tag].append([float(v) for v in rest])
                elif tag == "mtllib":
                    lib = rest
                elif tag == "usemtl":
                    now = faces.setdefault(rest[0], [])
                elif tag == "f":
                    now.append([[rows[k][int(i) - 1] for k, i in zip(rows, c.split("/"))] for c in rest])
        self.assertEqual(len(lib), 1)
        with open(os.path.join(os.path.dirname(path), lib[0])) as f:
            for line in f:
                if line.strip() and line[0] != "#":
                    tag, rest = line.split(maxsplit=1)
                    if tag == "newmtl":
                        mat = mats.setdefault(rest.strip(), {})
                    else:
                        mat[tag] = rest.strip()
        self.assertEqual(set(faces), set(mats))
        return faces, mats

    def image(self, path, name):
        with open(os.path.join(os.path.dirname(path), name), "rb") as f:
            return png.decode(f.read())

    def test_geometry_survives(self):
        path = self.export({(1, 2, 3): "minecraft:sea_lantern", (2, 2, 3): "minecraft:sea_lantern"})
        faces, _ = self.read(path)
        quads = [q for m in faces.values() for q in m]
        self.assertEqual(len(quads), 10)
        pos = np.array([[c[0] for c in q] for q in quads])
        self.assertEqual(pos.min(axis=(0, 1)).tolist(), [1 - 8, 2, 3 - 8])      # around the chosen centre
        self.assertEqual(pos.max(axis=(0, 1)).tolist(), [3 - 8, 3, 4 - 8])
        middle = pos.mean(axis=(0, 1))
        for q, p in zip(quads, pos):
            n = np.array(q[0][2])
            np.testing.assert_allclose(np.cross(p[1] - p[0], p[3] - p[0]), n, atol=1e-6)    # winding
            self.assertGreater((p.mean(axis=0) - middle) @ n, 0)                              # outwards

    def test_animated_and_glowing(self):
        path = self.export({(1, 1, 1): "minecraft:sea_lantern"})
        faces, mats = self.read(path)
        mat = mats["block_sea_lantern"]
        px = self.image(path, mat["map_Kd"])
        self.assertEqual(px.shape, (16, 16, 4))
        self.assertEqual(px[0, 0].tolist(), [0, 0, 255, 255])
        self.assertEqual({tuple(c[1]) for q in faces["block_sea_lantern"] for c in q}, {(0, 0), (0, 1), (1, 0), (1, 1)})
        self.assertIn("Ke", mat)

    def test_tint_is_in_the_picture_and_glass_is_see_through(self):
        path = self.export({(1, 1, 1): "minecraft:grass_block", (5, 1, 1): "minecraft:glass"})
        _, mats = self.read(path)
        grass, = (m for n, m in mats.items() if n.startswith("block_grass"))
        want = [round(200 * int(c * 255 + .5) / 255) for c in bake.rgb(0x91BD59)]
        self.assertEqual(self.image(path, grass["map_Kd"])[0, 0].tolist(), [*want, 255])
        self.assertNotIn("map_d", grass)
        self.assertEqual(self.image(path, mats["block_glass"]["map_d"])[0, 0, 3], 0)

    def test_unknown_block_gets_a_colour(self):
        _, mats = self.read(self.export({(1, 1, 1): "gone:mystery"}))
        mat, = mats.values()
        self.assertNotIn("map_Kd", mat)

    def test_many_shades_are_merged(self):
        self.export({(1, 1, 1): "minecraft:grass_block"})
        mesh = self.job.meshes[0][1]
        n = 5000
        mesh.mats = np.zeros(n, np.int32)
        mesh.tints = np.random.default_rng(1).uniform(0.3, 0.7, (n, 3)).astype(np.float32)
        _, colours = obj._shades([mesh], self.job.mesher)
        self.assertLessEqual(len(set(colours.tolist())), obj.MAX_SHADES)

    def test_stopping_leaves_no_half_file(self):
        self.export({(1, 1, 1): "gone:mystery"})
        path = os.path.join(self.tmp.name, "stopped.obj")
        steps = obj.write(path, self.job)
        for _ in range(3):
            next(steps)
        steps.close()
        self.assertFalse([f for f in os.listdir(self.tmp.name) if f.startswith("stopped") and "textures" not in f])


class Rules(Fixture):
    def test_defaults(self):
        for name, prop, want in (("oak_log", "axis", "y"), ("observer", "facing", "south"),
                                 ("stone_wall", "east", "none"), ("oak_fence", "east", "false"),
                                 ("powered_rail", "shape", "north_south"), ("campfire", "lit", "true"),
                                 ("dead_brain_coral", "waterlogged", "true")):
            self.assertEqual(defaults.default_for("minecraft:" + name, prop), want, name)
        self.assertEqual(defaults.default_for("minecraft:oak_door", "half", {"lower", "upper"}), "lower")
        self.assertEqual(defaults.default_for("mod:thing", "colour", {"red", "blue"}), "blue")

    def test_y_rotation_turns_clockwise(self):
        turn = bake.rotation("y", -90)
        self.assertEqual(bake.direction_of(turn @ bake.VEC[bake.NORTH]), bake.EAST)

    def test_faces_point_outwards(self):
        for d in range(6):
            a, b, _, e = bake.CORNERS[d].astype(float)
            self.assertEqual(bake.direction_of(np.cross(b - a, e - a)), d)

    def test_uvlock_without_turn_changes_nothing(self):
        uv = np.array([(0, 0), (0, 8), (16, 8), (16, 0)], float)
        for d in range(6):
            np.testing.assert_allclose(bake.lock_uv(uv, d, np.eye(3), d), uv)


if __name__ == "__main__":
    unittest.main()
