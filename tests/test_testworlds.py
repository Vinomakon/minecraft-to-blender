"""Tests for the built-in test worlds, and for what they brought to light."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "chunkport"), HERE]

import make_world as mw                                             # noqa: E402
from core import detect, light, special, testworlds                 # noqa: E402
from core.assets import Assets                                      # noqa: E402
from core.bake import Baker                                         # noqa: E402
from core.world import World                                        # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def file(self, name, data):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def jar(self, **more):
        plane = {"from": [0, 0, 8], "to": [16, 16, 8], "faces": {"north": {"texture": "#t"}}}
        return self.file("game.jar", mw.jar({
            "assets/minecraft/blockstates/stone.json": {"variants": {"": {"model": "block/stone"}}},
            "assets/minecraft/blockstates/oak_door.json": {"variants": {"half=upper": {"model": "block/stone"}}},
            "assets/minecraft/blockstates/bell.json": {"variants": {"": {"model": "block/frame"}}},
            "assets/minecraft/blockstates/air.json": {"variants": {"": {"model": "block/air"}}},
            "assets/minecraft/models/block/stone.json": mw.cube_all("block/stone"),
            "assets/minecraft/models/block/frame.json": mw.cube_all("block/stone"),
            "assets/minecraft/models/block/old.json": {"textures": {"t": "block/stone"}, "elements": [{**plane, "shade": False}]},
            "assets/minecraft/models/block/new.json": {"textures": {"t": "block/stone"},
                                                       "elements": [{**plane, "shade_direction_override": "up"}]},
            "assets/minecraft/textures/block/stone.png": mw.png((90, 90, 90)),
            "assets/minecraft/textures/entity/bell/bell_body.png": mw.png((200, 160, 0), 32),
            "assets/minecraft/textures/entity/conduit/base.png": mw.png((90, 60, 30), 32)}))


class Worlds(Case):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp, "Test worlds")
        self.made = testworlds.make(self.root, "26.3", self.jar())

    def test_old_name_keeps_folders(self):
        """Up to 0.7.2 the add-on was called "MC to Blender"."""
        base = os.path.join(self.tmp, "base")
        old, new = os.path.join(base, "MC to Blender"), os.path.join(base, "Chunkport")
        self.assertEqual(detect.own_folder(base), new)
        os.makedirs(old)
        self.assertEqual(detect.own_folder(base), old)
        os.makedirs(new)
        self.assertEqual(detect.own_folder(base), new)
        folder = next(p for p in self.made if p.endswith("Lighting Test"))
        former = os.path.join(self.root, "MC to Blender - Lighting Test")
        os.rename(folder, former)
        testworlds.make(self.root, "26.3", self.jar())
        self.assertTrue(os.path.isfile(os.path.join(folder, "level.dat")))
        self.assertFalse(os.path.exists(former))

    def test_all_can_be_read(self):
        self.assertEqual(len(self.made), 5)
        self.assertIsNone(testworlds.size(self.tmp))
        for path in self.made:
            world = World(path)
            self.assertEqual(testworlds.PREFIX + world.name, os.path.basename(path))
            self.assertGreaterEqual(min(testworlds.size(path)), 16)
            self.assertFalse(world.problems)

    def test_built_once_and_again_for_another_game(self):
        note = os.path.join(self.made[0], "level.dat")
        with mock.patch.object(testworlds.Builder, "save") as save:
            testworlds.make(self.root, "26.3", self.jar())
            save.assert_not_called()
            testworlds.make(self.root, "26.4", self.jar())
            self.assertEqual(save.call_count, 5)
        self.assertTrue(os.path.isfile(note))

    def test_listed_last_and_only_on_the_real_computer(self):
        with mock.patch.dict(os.environ, {"MCB_CONFIG": os.path.join(self.tmp, "folders.json")}), \
                mock.patch.object(detect, "instances", return_value=[]), \
                mock.patch.object(detect, "game_jars", return_value={"26.3": self.jar(), "26.4-snapshot-1": "x"}):
            groups = detect.groups()
            self.assertEqual([g.instance.label for g in groups], ["Test worlds"])
            self.assertEqual(groups[0].instance.version, "26.3")
            self.assertEqual(detect.groups(detect.System(), ()), [])

    def test_without_a_game_there_is_no_wall_of_blocks(self):
        self.assertEqual(len(testworlds.make(os.path.join(self.tmp, "none"))), 4)


class Building(unittest.TestCase):
    def test_light_gets_weaker_and_stops_at_walls(self):
        w = testworlds.Builder(16, 16, ground="")
        w.put(4, 70, 4, "torch")
        w.fill((8, 60, 0), (8, 90, 15), "stone")
        blocks, sky = w._light()
        row = blocks[70 - w.LOW, 4]
        self.assertEqual([int(v) for v in row[4:9]], [14, 13, 12, 11, 0])
        self.assertEqual(light.emission("minecraft:torch", {}), 14)
        self.assertEqual(int(sky[0, 4, 4]), 15)

    def test_neighbours_join(self):
        w = testworlds.Builder(16, 16, ground="")
        w.fill((2, 64, 2), (4, 64, 2), "oak_fence")
        w.put(2, 64, 5, "cobblestone_wall")
        w.connect()
        props = [dict(w.states[w.blocks[64 - w.LOW, 2, x]][1]) for x in (2, 3)]
        self.assertEqual([(p["west"], p["east"]) for p in props], [("false", "true"), ("true", "true")])
        self.assertEqual(dict(w.states[w.blocks[64 - w.LOW, 5, 2]][1])["up"], "true")

    def test_packing(self):
        index = np.arange(4096).reshape(16, 16, 16) % 21
        palette, data = testworlds._pack(index, 4)
        self.assertEqual((len(palette), len(data)), (21, -(-4096 // 12)))
        self.assertEqual([int(data[1]) >> 5 * i & 31 for i in range(3)], [12, 13, 14])


class Found(Case):
    """Mistakes that these worlds showed."""

    def setUp(self):
        super().setUp()
        self.assets = Assets()
        self.assets.add_pack(self.jar())
        self.addCleanup(self.assets.close)

    def test_bell_has_a_body(self):
        baked = Baker(self.assets).bake("minecraft:bell", {})
        quads = [q for alts in baked.parts for q in alts[0][1]]
        body = [q for q in quads if "bell_body" in q.tex]
        self.assertEqual(len(body), 12)
        verts = np.concatenate([q.verts for q in body]) * 16
        np.testing.assert_allclose([verts.min(axis=0), verts.max(axis=0)], [(4, 4, 4), (12, 13, 12)])

    def test_conduit(self):
        verts = np.concatenate([q.verts for q in special.build(self.assets, "minecraft:conduit", {})]) * 16
        np.testing.assert_allclose([verts.min(axis=0), verts.max(axis=0)], [(5, 5, 5), (11, 11, 11)])

    def test_plants_are_lit_like_the_ground(self):
        baker = Baker(self.assets)
        for model, flat in (("old", True), ("new", True), ("stone", False)):
            quads, *_ = baker._bake_model("block/" + model, 0, 0, 0, False, ())
            self.assertEqual({q.flat for q in quads}, {flat}, model)


if __name__ == "__main__":
    unittest.main()
