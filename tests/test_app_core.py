"""Tests for what the app's window shows: map, side view, 3D pieces, and worlds of all launchers."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "mc_to_blender"), HERE, os.path.join(HERE, "..", "mc_to_blender", "app")]

import make_world as mw                                             # noqa: E402
import memory                                                       # noqa: E402
from core import detect, launchers, obj, packinfo, png, preview, worldmap      # noqa: E402
from core.job import Job, Settings, probe                           # noqa: E402
from core.launchers import System                                   # noqa: E402
from core.worldmap import EMPTY, HIGHEST, NOTHING, WorldMap         # noqa: E402

ROCK, RED = (90, 90, 90), (200, 20, 40)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.jar = os.path.join(self.tmp, "game.jar")
        cube = {"variants": {"": {"model": "base:block/rock"}}}
        glass = {"variants": {"": {"model": "base:block/glass"}}}
        with open(self.jar, "wb") as f:
            f.write(mw.jar({
                "assets/base/blockstates/rock.json": cube, "assets/minecraft/blockstates/bedrock.json": cube,
                "assets/base/models/block/rock.json": mw.cube_all("base:block/rock"),
                "assets/base/textures/block/rock.png": mw.png(ROCK),
                "assets/base/blockstates/glass.json": glass,
                "assets/base/models/block/glass.json": mw.cube_all("base:block/glass"),
                "assets/base/textures/block/glass.png": mw.png(RED, alpha=128)}))

    def make(self, blocks, name="w", **kw):
        path = os.path.join(self.tmp, name)
        mw.write_world(path, blocks, **kw)
        return Settings(path, "minecraft:overworld", 8, 8, 16, 0, 15, self.jar)

    def map(self, settings):
        m = WorldMap(settings)
        self.addCleanup(m.close)
        return m


HILL = {(x, y, z): "base:rock" for x in range(16) for z in range(16) for y in range(1 + (x == 5) * 3)}


class Map(Case):
    def test_height_colour_and_name(self):
        m = self.map(self.make(HILL))
        self.assertTrue(m.read(0, 0))
        self.assertEqual(m.at(5, 3), (3, "base:rock"))
        self.assertEqual(m.at(4, 3), (0, "base:rock"))
        tile = m.tiles[0, 0]
        np.testing.assert_array_equal(tile.colour[3, 4], ROCK)
        self.assertGreater(tile.image[3, 5, 0], tile.image[3, 4, 0])     # higher than its west neighbour
        self.assertLess(tile.image[3, 6, 0], tile.image[3, 4, 0])        # lower than its west neighbour
        self.assertEqual(tile.image[3, 40, 3], 0)                         # never explored
        self.assertIsNone(m.at(40, 3))

    def test_cut_takes_the_roof_off(self):
        m = self.map(self.make({**HILL, (2, 9, 2): "base:glass"}))
        m.read(0, 0, HIGHEST)
        self.assertEqual(m.at(2, 2), (9, "base:glass"))
        self.assertEqual(len(m.pending(20)), 0)         # nothing above 20: still right
        self.assertEqual(len(m.pending(5)), 1)
        m.read(0, 0, 5)
        self.assertEqual(m.at(2, 2), (0, "base:rock"))
        self.assertEqual(len(m.pending(5)), 0)
        self.assertEqual(m.roofs(0, 0, 16, 16)[2, 2], 9)
        self.assertEqual(len(m.pending(9)), 1)

    def test_water_shows_the_ground_when_switched_off(self):
        s = self.make({(1, 0, 1): "base:rock", (1, 1, 1): "minecraft:water"})
        self.assertEqual(self.map(s).start(8, 8)[4:], (0, 15))
        m = self.map(s)
        m.read(0, 0)
        self.assertEqual(m.at(1, 1), (1, "minecraft:water"))
        s.fluids = False
        m = self.map(s)
        m.read(0, 0)
        self.assertEqual(m.at(1, 1), (0, "base:rock"))

    def test_unreadable_and_missing_chunks_stay_empty(self):
        m = self.map(self.make(HILL, corrupt=True))
        self.assertEqual(len(m.pending(HIGHEST)), 2)
        self.assertFalse(m.read(1, 0))
        self.assertFalse(m.read(9, 9))
        self.assertEqual(m.regions[0, 0].cut[0, 1], EMPTY)
        m.read(0, 0)
        self.assertEqual(m.extent(), (0, 0, 16, 16))
        self.assertEqual(m.explored(-10, 4, 20, 100), 10 * 12)

    def test_coarse_reading_keeps_one_pixel(self):
        m = self.map(self.make(HILL))
        m.read(0, 0, HIGHEST, detail=False)
        self.assertFalse(m.tiles)
        np.testing.assert_array_equal(m.regions[0, 0].image[0, 0], (*ROCK, 255))
        self.assertEqual(len(m.pending(HIGHEST)), 0)
        self.assertEqual(len(m.pending(HIGHEST, (0, 0, 50, 50))), 1)     # the view came closer
        m.read(0, 0)
        self.assertEqual(len(m.pending(HIGHEST, (0, 0, 50, 50))), 0)

    def test_starts_where_blocks_are(self):
        m = self.map(self.make({(x, 3, z): "base:rock" for x in (4, 5, 6) for z in (7, 8)}))
        x, z, w, l, low, high = m.start(3000, -500)
        self.assertEqual((x, z, w, l), (0, 3, 11, 10))
        self.assertTrue(low <= 3 <= high)
        # Close to the blocks, but with most of them outside: frame them all as well.
        self.assertEqual(m.start(60, 8)[:4], (0, 3, 11, 10))

    def test_starts_under_a_bedrock_roof(self):
        blocks = {(x, y, z): "base:rock" for x in range(16) for z in range(16) for y in (30, 100)}
        blocks.update({(x, 127, z): "minecraft:bedrock" for x in range(16) for z in range(16)})
        s = self.make(blocks, fmt="1.18")
        os.makedirs(os.path.join(s.world_path, "DIM-1"))
        shutil.move(os.path.join(s.world_path, "region"), os.path.join(s.world_path, "DIM-1", "region"))
        s.dimension = "minecraft:the_nether"
        m = self.map(s)
        *area, low, high = m.start(8, 8)
        self.assertTrue(30 < high < 100)
        m.read(0, 0, high)
        self.assertEqual(m.at(3, 3), (30, "base:rock"))

    def test_profile(self):
        m = self.map(self.make(HILL))
        m.start(8, 8, 16)
        p = m.profile(0, 0, 16, 16)
        self.assertTrue(p.along_x)
        rows = (p.high - np.arange(len(p.image)))
        self.assertEqual(rows[p.image[:, 5, 3] > 0].max(), 3)
        self.assertEqual(rows[p.image[:, 4, 3] > 0].max(), 0)
        self.assertEqual(p.skyline.tolist(), [3 if x == 5 else 0 for x in range(16)])
        self.assertEqual(m.profile(0, 0, 4, 16).skyline.max(), 0)
        self.assertEqual(m.profile(900, 0, 4, 16).skyline.max(), NOTHING)

    def test_warning_grows_with_the_area(self):
        self.assertEqual(worldmap.size_warning(128 * 128), "")
        self.assertIn("Blender will be slow", worldmap.size_warning(1024 * 1024))
        self.assertIn("run out of memory", worldmap.size_warning(4096 * 4096))


class View3D(Case):
    def build(self, settings):
        v = preview.Preview(settings, (0, 0, 0))
        self.addCleanup(v.close)
        return v

    def test_same_faces_as_the_export(self):
        blocks = {**HILL, (15, 1, 3): "base:glass", (3, 1, 15): "minecraft:water", (0, 1, 0): "base:glass"}
        s = self.make(blocks)
        v = self.build(s)
        for box in ((16, 16, 0, 15), (7, 12, 0, 15), (10, 3, 1, 2), (64, 80, 0, 15)):
            with self.subTest(box=box):
                s.width, s.length, s.y_min, s.y_max = box
                job = Job(s)
                self.addCleanup(job.close)
                list(job.run())
                pieces = [v.build(k) for k in v.plan(s.bounds())]
                self.assertEqual(sum(p.faces for p in pieces), sum(len(m.mats) for _, m in job.meshes))

    def test_unchanged_pieces_keep_their_key(self):
        v = self.build(self.make(HILL))
        a, b = set(v.plan((0, 0, 0, 160, 9, 160))), set(v.plan((5, 0, 0, 165, 9, 160)))
        self.assertEqual(len(a), 25)
        self.assertEqual(len(a & b), 20 - 5)            # all but the first and the last two columns
        self.assertFalse(a & set(v.plan((0, 1, 0, 160, 9, 160))))

    def test_see_through_faces_come_last(self):
        v = self.build(self.make({(1, 1, 1): "base:rock", (4, 1, 1): "base:glass"}))
        p = v.build(v.plan((0, 0, 0, 16, 16, 16))[0])
        self.assertEqual((p.faces, p.solid), (12, 6))
        layers = v.layers(0)
        self.assertEqual(layers.shape, (3, 64, 64, 4))
        self.assertEqual(layers[int(p.vertices["layer"][-1]), 0, 0, 3], 128)
        self.assertEqual(len(v.layers(3)), 0)

    def test_plain_ground(self):
        m = self.map(self.make(HILL))
        m.read(0, 0)
        p, step = preview.terrain(m, (0, 0, 0, 16, 16, 16), (0, 0, 0))
        self.assertEqual(step, 1)
        self.assertEqual((p.vertices["pos"].min(), p.vertices["pos"].max()), (0, 16))
        self.assertEqual(p.vertices["pos"][:, 1].max(), 4)
        cut, _ = preview.terrain(m, (0, 0, 0, 16, 2, 16), (0, 0, 0))
        self.assertEqual(cut.vertices["pos"][:, 1].max(), 2)
        self.assertGreater(preview.terrain(m, (0, 0, 0, 16, 16, 16), (0, 0, 0), cells=20)[1], 1)
        self.assertEqual(preview.terrain(m, (900, 0, 0, 916, 16, 16), (0, 0, 0))[0].faces, 0)


class Rectangle(Case):
    def test_bounds(self):
        self.assertEqual(Settings(center_x=5, center_z=-5, size=10, y_min=1, y_max=2).bounds(), (0, 1, -10, 10, 3, 0))
        s = Settings(center_x=5, center_z=-5, width=3, length=8)
        self.assertEqual(s.bounds()[0::3] + s.bounds()[2::3], (4, 7, -9, -1))

    def test_exported_size(self):
        s = self.make(HILL)
        s.center_x, s.center_z, s.width, s.length = 1 + 9 // 2, 2 + 4 // 2, 9, 4
        path = os.path.join(self.tmp, "out.obj")
        job = Job(s)
        self.addCleanup(job.close)
        list(job.run())
        list(obj.write(path, job))
        with open(path) as f:
            v = np.array([line.split()[1:] for line in f if line.startswith("v ")], float) + job.origin
        self.assertEqual(v.min(axis=0).tolist() + v.max(axis=0).tolist(), [1, 0, 2, 10, 4, 6])


class Options(Case):
    """Settings that change what is saved."""

    def export(self, s, **new):
        for k, v in new.items():
            setattr(s, k, v)
        self.n = getattr(self, "n", 0) + 1
        path = os.path.join(self.tmp, f"out{self.n}", "m.obj")
        os.makedirs(os.path.dirname(path))
        job = Job(s)
        self.addCleanup(job.close)
        list(job.run())
        list(obj.write(path, job))
        with open(path) as f:
            return job, f.read().splitlines(), os.path.dirname(path)

    def test_zero_point(self):
        s = self.make(HILL)
        s.center_x, s.center_z = 9, 7
        both = [np.array([x.split()[1:] for x in self.export(s, origin=o)[1] if x.startswith("v ")], float)
                for o in ("area", "world")]
        np.testing.assert_allclose(both[1] - both[0], np.tile((9, 0, 7), (len(both[0]), 1)))
        self.assertIn("X 0, Y 0, Z 0", "\n".join(self.export(s)[1][:3]))

    def test_parts(self):
        s = self.make({(x, 0, 0): "base:rock" for x in range(16)})
        s.center_x = 0
        job, _, _ = self.export(s)
        job.meshes = [((0, 0), job.meshes[0][1]), ((1, 0), job.meshes[0][1])]
        for split, want in ((True, 2), (False, 1)):
            s.split = split
            path = os.path.join(self.tmp, "parts.obj")
            list(obj.write(path, job))
            with open(path) as f:
                self.assertEqual(sum(line.startswith("o ") for line in f), want)

    def test_texture_size(self):
        s = self.make(HILL)
        for new, want in (({}, 128), ({"sharp_size": 512}, 512), ({"sharp": False}, 16)):
            _, _, folder = self.export(s, **new)
            with open(os.path.join(folder, "m_textures", "base_block_rock.png"), "rb") as f:
                self.assertEqual(png.size(f.read()), (want, want))

    def test_plants_and_small_things(self):
        def model(*boxes, **more):
            return {"textures": {"all": "base:block/rock"}, "elements": [
                {"from": a, "to": b, **more, "faces": {d: {"texture": "#all"} for d in faces.split()}} for a, b, faces in boxes]}
        sides = "down up north south west east"
        models = {"weed": model(([0.8, 0, 8], [15.2, 16, 8], "north south")), "torch": model(([7, 0, 7], [9, 10, 9], sides)),
                  "post": model(([6, 0, 6], [10, 16, 10], sides)), "slab": model(([0, 0, 0], [16, 8, 16], sides)),
                  "some_bars": model(([0, 0, 8], [16, 16, 8], "north south"))}
        files = {f"assets/base/models/block/{k}.json": v for k, v in models.items()}
        files.update({f"assets/base/blockstates/{k}.json": {"variants": {"": {"model": f"base:block/{k}"}}} for k in models})
        pack = os.path.join(self.tmp, "pack.zip")
        with open(pack, "wb") as f:
            f.write(mw.jar({"pack.mcmeta": {"pack": {"pack_format": 80, "description": "d"}}, **files}))
        blocks = {(2 * i + 1, 1, 1): f"base:{k}" for i, k in enumerate(models)}
        blocks[(1, 1, 5)] = "minecraft:seagrass"
        s = self.make(blocks)
        s.packs = [("pack.zip", pack)]
        full, less = (sum(len(m.mats) for _, m in self.export(s, small=v)[0].meshes) for v in (True, False))
        self.assertEqual(full - less, 1 + 6)        # the weed (one sheet) and the torch, but not the water around seagrass
        m = self.map(s)
        m.read(0, 0)
        self.assertEqual([bool(m.at(2 * i + 1, 1)[1]) for i in range(5)], [False, False, True, True, True])

    def test_a_mod_can_be_left_out(self):
        game = os.path.join(self.tmp, "game")
        os.makedirs(os.path.join(game, "mods"))
        with open(os.path.join(game, "mods", "m.jar"), "wb") as f:
            f.write(mw.mod_jar())
        s = self.make({(1, 1, 1): "testmod:ruby_block"})
        s.game_dir = game
        self.assertFalse(self.export(s)[0].mesher.issues["unknown"])
        self.assertTrue(self.export(s, skip_mods=["m.jar"])[0].mesher.issues["unknown"])

    def test_names_and_pictures_of_packs_and_mods(self):
        def file(name, files):
            path = os.path.join(self.tmp, name)
            with open(path, "wb") as f:
                f.write(mw.jar(files))
            return path
        icon = mw.png(RED)
        p = packinfo.pack(file("Nice.zip", {"pack.png": icon, "pack.mcmeta": {"pack": {"description": [
            {"text": "§lA "}, "good\n", {"text": "pack", "extra": ["!"]}]}}}))
        self.assertEqual((p.name, p.about, p.icon), ("Nice", "A good pack!", icon))
        p = packinfo.mod(file("a.jar", {"i.png": icon, "fabric.mod.json": {"name": "A", "version": "1", "description": "x",
                                                                         "icon": {"16": "no.png", "64": "./i.png"}}}))
        self.assertEqual((p.name, p.about, p.icon), ("A", "1  ·  x", icon))
        toml = "[[mods]]\nmodId=\"b\"\nversion=\"${file.jarVersion}\"\ndisplayName=\"B\" # c\ndescription='''\nLong\nwords\n'''"
        p = packinfo.mod(file("b.jar", {"META-INF/mods.toml": toml}))
        self.assertEqual((p.name, p.about), ("B", "Long words"))
        broken = os.path.join(self.tmp, "c.jar")
        with open(broken, "w") as f:
            f.write("nothing")
        self.assertEqual((packinfo.mod(broken).name, packinfo.pack(broken).about), ("c", "This file cannot be read"))

    def test_remembered_per_world(self):
        with mock.patch.dict(os.environ, {"MCB_CONFIG": os.path.join(self.tmp, "c", "folders.json")}):
            self.assertEqual(memory.load("/a"), memory.DEFAULTS)
            memory.save("/a", dict(memory.DEFAULTS, fluids=False, sharp_size=64, packs=[["p", "/p", True]]))
            self.assertEqual((memory.load("/a")["fluids"], memory.load("/a")["sharp_size"], memory.load("/b")["fluids"]),
                             (False, 64, True))
            memory.save("/a", dict(memory.DEFAULTS))
            self.assertEqual(memory.load("/a"), memory.DEFAULTS)
        found = [("a", "", True), ("b", "", False)]
        self.assertEqual(memory.merge_packs(found, None), found)
        self.assertEqual(memory.merge_packs(found, [["b", "", True], ["gone", "/gone.zip", True]]),
                         [("b", "", True), ("a", "", True)])


class Launchers(Case):
    """Fake computers. Paths follow the launchers' source code."""

    def world(self, *parts):
        path = os.path.join(*parts)
        os.makedirs(path)
        with open(os.path.join(path, "level.dat"), "wb") as f:
            f.write(b"")
        return path

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))

    def prism(self, folder, name, version="1.21.4", uid="net.neoforged", game=".minecraft"):
        self.write(os.path.join(folder, "instance.cfg"), f"[General]\nConfigVersion=1.3\nname={name}\n")
        self.write(os.path.join(folder, "mmc-pack.json"),
                   {"components": [{"uid": "net.minecraft", "version": version}, {"uid": uid, "version": "1"}]})
        return self.world(folder, game, "saves", "Base")

    def modrinth(self, root, custom=None, new=True):
        os.makedirs(root)
        db = sqlite3.connect(os.path.join(root, "app.db"))
        db.execute("CREATE TABLE settings (id INTEGER, custom_dir TEXT)")
        db.execute("INSERT INTO settings VALUES (0, ?)", (custom,))
        if new:
            db.execute("CREATE TABLE instances (id TEXT, path TEXT, name TEXT, applied_content_set_id TEXT)")
            db.execute("CREATE TABLE instance_content_sets (id TEXT, game_version TEXT, loader TEXT)")
            db.execute("INSERT INTO instances VALUES ('i', 'pack-folder', 'My Pack', 'c')")
            db.execute("INSERT INTO instance_content_sets VALUES ('c', '1.21.1', 'fabric')")
        else:
            db.execute("CREATE TABLE profiles (path TEXT, name TEXT, game_version TEXT, mod_loader TEXT)")
            db.execute("INSERT INTO profiles VALUES ('pack-folder', 'My Pack', '1.21.1', 'fabric')")
        db.commit()
        db.close()
        return self.world(custom or root, "profiles", "pack-folder", "saves", "Base")

    def systems(self):
        """(System, data folder, default Minecraft folder)"""
        for name, data, game in (("darwin", "Library/Application Support", "Library/Application Support/minecraft"),
                                 ("win32", "AppData/Roaming", "AppData/Roaming/.minecraft"),
                                 ("linux", ".local/share", ".minecraft")):
            home = os.path.join(self.tmp, name)
            yield System(name, home, {}), os.path.join(home, data), os.path.join(home, game)

    def seen(self, system, extra=()):
        return {(g.instance.launcher, g.instance.name, g.instance.version, g.instance.loader): g.worlds
                for g in detect.groups(system, extra)}

    def test_default_folders(self):
        for system, data, game in self.systems():
            with self.subTest(system.name):
                a = self.world(game, "saves", "Home")
                b = self.prism(os.path.join(data, "PrismLauncher", "instances", "x1"), "Big Pack")
                c = self.modrinth(os.path.join(data, "ModrinthApp"))
                self.assertEqual(self.seen(system), {
                    ("Minecraft", "", "", ""): [a], ("Prism Launcher", "Big Pack", "1.21.4", "NeoForge"): [b],
                    ("Modrinth App", "My Pack", "1.21.1", "Fabric"): [c]})

    def test_moved_folders(self):
        for system, data, game in self.systems():
            with self.subTest(system.name):
                far = os.path.join(self.tmp, system.name + " Größe")
                quoted = far.replace("ö", "\\xf6").replace("ße", "\\xdf\\x65")
                self.write(os.path.join(data, "PrismLauncher", "prismlauncher.cfg"),
                           f'[General]\nModrinthToken=secret\nInstanceDir="{quoted}/one"\n'
                           + 'AdditionalInstanceDirs="[\\"%s/two\\"]"\n' % quoted)
                a = self.prism(os.path.join(far, "one", "x"), "A", game="minecraft")
                b = self.prism(os.path.join(far, "two", "y"), "B", uid="net.fabricmc.fabric-loader")
                c = self.modrinth(os.path.join(data, "ModrinthApp"), os.path.join(far, "modrinth"), new=False)
                self.assertEqual(self.seen(system), {
                    ("Prism Launcher", "A", "1.21.4", "NeoForge"): [a], ("Prism Launcher", "B", "1.21.4", "Fabric"): [b],
                    ("Modrinth App", "My Pack", "1.21.1", "Fabric"): [c]})

    def test_portable_flatpak_and_environment(self):
        win, linux = System("win32", self.tmp + "/w", {}), System("linux", self.tmp + "/l", {})
        base = os.path.join(win.home, "AppData/Local/Programs/PrismLauncher/UserData")
        self.assertIn(self.prism(base + "/instances/x", "P"), sum(self.seen(win).values(), []))
        for root in ("org.prismlauncher.PrismLauncher/data/PrismLauncher",):
            self.prism(os.path.join(linux.home, ".var/app", root, "instances/x"), "F")
        self.modrinth(os.path.join(linux.home, ".var/app/com.modrinth.ModrinthApp/data/ModrinthApp"))
        self.assertEqual({k[1] for k in self.seen(linux)}, {"F", "My Pack"})
        moved = System("linux", self.tmp + "/e", {"PRISMLAUNCHER_DATA_DIR": self.tmp + "/env"})
        self.prism(self.tmp + "/env/instances/x", "E")
        self.assertEqual({k[1] for k in self.seen(moved)}, {"E"})

    def test_installations_of_the_default_launcher(self):
        system, _, game = next(self.systems())
        other = os.path.join(self.tmp, "elsewhere")
        world = self.world(other, "saves", "Modded")
        os.makedirs(game)
        self.write(os.path.join(game, "launcher_profiles.json"), {"profiles": {
            "a": {"name": "Fabric fun", "gameDir": other, "lastVersionId": "fabric-loader-0.16.9-1.21.4"},
            "b": {"name": "", "lastVersionId": "latest-release"}}})
        self.assertEqual(self.seen(system), {})             # an old file that may hold logins stays closed
        self.write(os.path.join(game, "launcher_accounts.json"), "not to be read")
        self.assertEqual(self.seen(system), {("Minecraft", "Fabric fun", "1.21.4", "Fabric"): [world]})

    def test_accounts_are_never_opened_and_nothing_is_written(self):
        for system, data, game in self.systems():
            self.world(game, "saves", "Home")
            for f in ("PrismLauncher/accounts.json", "ModrinthApp/x"):
                self.write(os.path.join(data, f), "secret")
            self.write(os.path.join(game, "launcher_accounts.json"), "secret")
            self.write(os.path.join(data, "PrismLauncher", "prismlauncher.cfg"), "InstanceDir=instances\nToken=secret\n")
            opened, real = [], open
            before = {p: os.stat(p).st_mtime_ns for p, _, _ in os.walk(system.home)}
            with mock.patch("builtins.open", lambda p, *a, **k: (opened.append(str(p)), real(p, *a, **k))[1]):
                detect.groups(system, ())
            self.assertFalse([p for p in opened if "accounts" in p])
            self.assertEqual(before, {p: os.stat(p).st_mtime_ns for p, _, _ in os.walk(system.home)})
        cfg = os.path.join(data, "PrismLauncher", "prismlauncher.cfg")
        self.assertEqual(launchers.read_ini(cfg, ("InstanceDir",)), {"InstanceDir": "instances"})

    def test_broken_metadata_still_finds_worlds(self):
        system, data, _ = next(self.systems())
        inst = os.path.join(data, "PrismLauncher", "instances", "x")
        self.prism(inst, "N")
        self.write(os.path.join(inst, "mmc-pack.json"), "{broken")
        self.world(data, "ModrinthApp", "profiles", "odd", "saves", "W")
        self.write(os.path.join(data, "ModrinthApp", "app.db"), "not a database")
        self.assertEqual({k[1:] for k in self.seen(system)}, {("N", "", ""), ("odd", "", "")})

    def test_added_folders(self):
        memory = os.path.join(self.tmp, "remember", "folders.json")
        far = os.path.join(self.tmp, "disk")
        a = self.prism(os.path.join(far, "instances", "x"), "A")
        b = self.world(far, "instances", "plain", "saves", "B")
        loose = self.world(self.tmp, "backup", "Old")
        with mock.patch.dict(os.environ, {"MCB_CONFIG": memory}):
            for path, want in ((far + "/instances", {a, b}), (far, {a, b}), (far + "/instances/x", {a}),
                               (far + "/instances/x/.minecraft", {a}), (os.path.dirname(a), {a}), (a, {a}),
                               (os.path.dirname(loose), {loose}), (loose, {loose})):
                with self.subTest(path):
                    self.assertEqual({w for g in detect.look_in(path) for w in g.worlds}, want)
            self.assertEqual(detect.look_in(os.path.dirname(a))[0].instance.name, "A")
            self.assertEqual(detect.add_folder(self.tmp + "/remember-not"), [])
            self.assertEqual(detect.added_folders(), [])
            detect.add_folder(far)
            detect.add_folder(far)
            detect.add_folder(a)                # inside the other one: listed once
            self.assertEqual(len(detect.added_folders()), 2)
            empty = System("linux", self.tmp + "/none", {})
            self.assertEqual(sorted(p for _, p in detect.worlds(empty)), sorted([a, b]))
            detect.forget_folder(far)
            self.assertEqual([p for _, p in detect.worlds(empty)], [a])

    def test_game_file_of_the_right_instance(self):
        for system, data, game in self.systems():
            with self.subTest(system.name):
                jars = {"1.20.1": os.path.join(game, "versions/1.20.1/1.20.1.jar"),
                        "1.21.4": os.path.join(data, "PrismLauncher/libraries/com/mojang/minecraft/1.21.4",
                                               "minecraft-1.21.4-client.jar"),
                        "1.21.1": os.path.join(self.tmp, system.name + "-moved/meta/versions/1.21.1/1.21.1.jar")}
                for path in jars.values():
                    self.write(path, "")
                    os.truncate(path, 6_000_000)
                self.prism(os.path.join(data, "PrismLauncher/instances/x"), "A")
                w = self.modrinth(os.path.join(data, "ModrinthApp"), os.path.join(self.tmp, system.name + "-moved"))
                self.assertEqual(detect.game_jars("", system), jars)
                self.assertEqual(detect.pick_jar("1.21.4", "", system), (jars["1.21.4"], "1.21.4", True))
                # A save that does not name its version gets the one of its instance.
                self.assertEqual(detect.pick_jar("", detect.game_dir_of(w), system), (jars["1.21.1"], "1.21.1", True))

    def test_probe_tells_who_was_where(self):
        info = probe(self.make(HILL).world_path)
        self.assertEqual((info.spawn, info.player, info.name), ((8, 8), None, "Fixture"))


if __name__ == "__main__":
    unittest.main()
