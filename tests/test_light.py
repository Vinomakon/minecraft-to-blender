"""Light sources, the light in saves and Minecraft's day, without Blender."""
import os
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "mc_to_blender"), HERE]

import make_world as mw                         # noqa: E402
from core import light, sky                     # noqa: E402
from core.mesher import KINDS, Mesher           # noqa: E402
from test_core import Fixture                   # noqa: E402


class Levels(unittest.TestCase):
    def test_by_block_state(self):
        for name, props, level in (
                ("torch", {}, 14), ("soul_lantern", {}, 10), ("waxed_weathered_copper_lantern", {}, 15), ("stone", {}, 0),
                ("redstone_lamp", {}, 0), ("redstone_lamp", {"lit": "true"}, 15), ("campfire", {}, 15),
                ("campfire", {"lit": "false"}, 0), ("furnace", {"lit": "true"}, 13), ("redstone_torch", {}, 7),
                ("waxed_exposed_copper_bulb", {"lit": "true"}, 12), ("oxidized_copper_bulb", {"lit": "true"}, 4),
                ("copper_bulb", {"lit": "true"}, 15), ("red_candle", {"lit": "true", "candles": "3"}, 9),
                ("candle_cake", {"lit": "true"}, 3), ("sea_pickle", {"pickles": "4", "waterlogged": "false"}, 0),
                ("sea_pickle", {"pickles": "4"}, 15), ("respawn_anchor", {"charges": "2"}, 7), ("light", {"level": "4"}, 4),
                ("cave_vines", {"berries": "true"}, 14), ("vault", {}, 6)):
            self.assertEqual(light.emission("minecraft:" + name, props), level, (name, props))
        self.assertEqual(light.emission("mod:lamp", {}), -1)

    def test_nibbles(self):
        data = np.zeros(2048, np.int8)
        data[0], data[1] = 0x21, -1
        self.assertEqual(light.nibbles(data)[:5].tolist(), [1, 2, 15, 15, 0])

    def test_group(self):
        lake = np.array([(x, 0, z) for x in range(8) for z in range(8)])
        single = np.array([(20, 0, 0), (22, 0, 0), (30, 5, 0)])
        cells = np.concatenate([lake, single])
        kind = np.r_[np.zeros(64, int), np.ones(3, int)]
        out = light.group(cells, cells + 0.5, kind, [15, 14], 100)
        self.assertEqual((sorted(out[0][1].tolist()), sorted(out[1][0].tolist())), ([16] * 4, [64, 65, 66]))
        for first, count, _ in out.values():
            self.assertEqual(len(first), len(count))
        # Too many: the faint ones go, the few torches stay where they are.
        many = np.array([(3 * i, 0, 3 * j) for i in range(30) for j in range(30)])
        cells = np.concatenate([many, many + 1, single + 500])
        kind = np.repeat([0, 1, 2], [900, 900, 3])
        out = light.group(cells, cells + 0.5, kind, [2, 7, 14], 100)
        self.assertNotIn(0, out)
        self.assertLessEqual(sum(len(v[0]) for v in out.values()), 100)
        self.assertEqual((out[1][1].sum(), len(out[2][0])), (900, 3))
        self.assertEqual(light.group(np.zeros((0, 3), int), np.zeros((0, 3)), np.zeros(0, int), [], 5), {})


class InWorlds(Fixture):
    BLOCKS = {(8, 1, 8): "testmod:ruby_block", (9, 1, 8): "testmod:ruby_block", (4, 0, 8): "base:rock",
              (12, 1, 8): "minecraft:lava[level=0]", (12, 0, 8): "base:rock"}
    # The mod's block gives off 9; next to it the light is one less with every block.
    LIGHT = {(x, y, z): max(0, 9 - min(abs(x - a) + abs(y - 1) + abs(z - 8) for a in (8, 9)))
             for x in range(16) for y in range(16) for z in range(16)}

    def run_mesher(self, on=True, **kw):
        w = self.world(self.BLOCKS, light=self.LIGHT)
        m = Mesher(w.dimensions["minecraft:overworld"], self.assets(), (0, 0, 0, 16, 16, 16), np.zeros(3, int), light=on, **kw)
        return m, m.build(*m.tiles()[0])

    def test_light_of_mods_comes_from_the_save(self):
        m, mesh = self.run_mesher()
        found = {(m.world.registry.states[s][0], int(v)) for s, v in zip(*m.sources.arrays()[2:])}
        self.assertEqual(found, {("testmod:ruby_block", 9), ("minecraft:lava", 15)})
        lamps = {name: (level, colour, len(at)) for name, level, colour, _, at, _ in m.lamps(100)}
        self.assertEqual((lamps["ruby_block"][0], lamps["ruby_block"][2], lamps["lava"][0]), (9, 1, 15))
        self.assertEqual(max(lamps["ruby_block"][1]), lamps["ruby_block"][1][0])         # it is red
        m.light_up_mods()
        self.assertEqual(m.glow["testmod:block/ruby_block"], 9)
        self.assertNotIn("lava", {x[0] for x in self.run_mesher(fluids=False)[0].lamps(9)})

    def test_lamps_keep_away_from_walls(self):
        def spot(low, high):
            quad = types.SimpleNamespace(tex="minecraft:block/glow_lichen", glow=0, verts=[low, high])
            return Mesher._spot(None, "minecraft:glow_lichen", types.SimpleNamespace(parts=[[(1, [quad])]]))
        self.assertEqual(spot((0, 0, 0.99), (1, 1, 0.99)), (0.5, 0.5, 0.5))      # on a wall
        self.assertEqual(spot((0, 0.01, 0), (1, 0.01, 1)), (0.5, 0.5, 0.5))      # on the floor
        self.assertEqual(spot((0.4, 0, 0.4), (0.6, 0.6, 0.6))[1], 0.6)           # a torch burns at its top

    def test_faces_carry_light(self):
        m, mesh = self.run_mesher()
        self.assertEqual((mesh.light.shape, mesh.kinds.shape), ((len(mesh.mats), 4, 3), (len(mesh.mats),)))
        self.assertEqual({KINDS[k] for k in mesh.kinds}, {"solid", "lava"})
        rock = [i for i, (v, t) in enumerate(zip(mesh.verts, mesh.mats)) if m.materials[t] == "base:block/rock"
                and v[:, 0].max() == 5 and np.ptp(v[:, 1]) == 0 and v[0, 1] == 1]
        self.assertEqual(len(rock), 1)
        # Over the rock at x 4 the save says 5; the corners average it with their neighbours.
        self.assertTrue(np.all(np.abs(mesh.light[rock[0], :, 0].astype(int) - 5) <= 1), mesh.light[rock[0]])
        self.assertTrue((mesh.light[:, :, 1] == 15).all())
        self.assertIsNone(self.run_mesher(on=False)[1].light)

    def test_time(self):
        w = self.world(self.BLOCKS)
        self.assertEqual(w.ticks(), 1000)
        os.makedirs(os.path.join(w.path, "data", "minecraft"))
        import gzip
        with open(os.path.join(w.path, "data", "minecraft", "world_clocks.dat"), "wb") as f:
            f.write(gzip.compress(mw.nbt({"data": {"minecraft:overworld": {"total_ticks": 54321}}})))
        self.assertEqual((w.ticks(), sky.moon_phase(w.ticks())), (54321, 2))


class Day(unittest.TestCase):
    def test_path_of_the_sun(self):
        self.assertAlmostEqual(sky.sun_angle(6000), 0, 3)
        self.assertAlmostEqual(sky.sun_angle(18000), 180, 3)
        self.assertGreater(sky.height(12700), 0)
        self.assertLess(sky.height(12900), 0)
        self.assertLess(sky.height(23100), 0)
        self.assertGreater(sky.height(23400), 0)

    def test_tracks(self):
        self.assertEqual((sky.at("strength", 6000), sky.at("strength", 18000)), (1.0, 0.24))
        self.assertAlmostEqual(sky.at("strength", 12205), 0.62, 2)
        self.assertAlmostEqual(sky.at("stars", 23999), 0.101 + (0.037 - 0.101) * 241 / 334, 3)     # across the end
        for track in sky.TRACKS:
            for t in range(0, 24000, 97):
                v = sky.at(track, t)
                self.assertTrue(all(0 <= x <= 1 for x in (v if isinstance(v, tuple) else (v,))))

    def test_clock(self):
        self.assertEqual([sky.clock(t) for t in (0, 6000, 12500, 18000, 30000, 23999)],
                         ["06:00", "12:00", "18:30", "00:00", "12:00", "05:59"])


if __name__ == "__main__":
    unittest.main()
