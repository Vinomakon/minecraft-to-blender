"""The hand-over between Blender and the map window, without Blender and without a window."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.join(HERE, "..", "mc_to_blender")
sys.path[:0] = [PACKAGE, os.path.join(PACKAGE, "app")]

import memory                                                       # noqa: E402
from core import handover, picker                                   # noqa: E402
from core.job import Settings                                       # noqa: E402

CHOICE = Settings(world_path="/w", dimension="minecraft:the_nether", center_x=-7, center_z=12, size=5, y_min=-64, y_max=100,
                  jar="/j.jar", game_dir="/g", use_mods=False, packs=[("a", ""), ("b.zip", "/b.zip")], fluids=False,
                  width=37, length=40, small=False, skip_mods=["m.jar"], sharp=False, sharp_size=64, origin="world",
                  split=False, block_lights=True, light_style="lamps", max_lights=9, sun_and_sky=True, time=6000)

# Stands in for the window: answers "show", ends with its input, and does what `mode` says.
FAKE = """
import json, os, sys, time
mode, folder = sys.argv[1], sys.argv[3]
assert sys.argv[2] == "--for-blender"
start = json.load(open(os.path.join(folder, "start.json")))
if mode == "crash":
    raise RuntimeError("no screen")
if mode == "choose":
    start["width"] = 99
    with open(os.path.join(folder, "x"), "w") as f:
        json.dump(start, f)
    os.replace(os.path.join(folder, "x"), os.path.join(folder, "choice.json"))
if mode == "wait":
    for line in sys.stdin:
        open(os.path.join(folder, "shown"), "a").write(line)
    open(sys.argv[3] + "_ended", "w").close()
"""


def until(check, limit=10):
    end = time.monotonic() + limit
    while not check() and time.monotonic() < end:
        time.sleep(0.01)
    return check()


class HandOver(unittest.TestCase):
    def test_every_setting_survives(self):
        for name, value in handover.pack(CHOICE).items():
            self.assertNotEqual(value, getattr(Settings(), name), f"{name} must differ from its default in this test")
        with tempfile.TemporaryDirectory() as d:
            handover.write(d, handover.CHOICE, handover.pack(CHOICE))
            self.assertEqual(os.listdir(d), [handover.CHOICE])
            self.assertEqual(handover.unpack(handover.read(d, handover.CHOICE)), CHOICE)

    def test_odd_files(self):
        odd = {"width": "9", "fluids": 1, "new": 1, "packs": [["a", ""], ["b"], 5, [1, 2]], "skip_mods": ["a", 3], "center_x": 4}
        self.assertEqual(handover.unpack(odd), Settings(center_x=4, packs=[("a", "")], skip_mods=["a"]))
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(handover.read(d, handover.CHOICE))
            for text in ("", "[1]", "{"):
                with open(os.path.join(d, handover.CHOICE), "w") as f:
                    f.write(text)
                self.assertIsNone(handover.read(d, handover.CHOICE))

    def test_light_is_off_until_it_is_switched_on(self):
        for name in ("block_lights", "sun_and_sky"):
            self.assertIs(getattr(Settings(), name), False)
            self.assertIs(memory.DEFAULTS[name], False)
        # Version 0.7.0 kept these for a world, as it had everything on. They must not switch it on again.
        with tempfile.TemporaryDirectory() as d, mock.patch.object(memory, "_file", lambda: os.path.join(d, "worlds.json")):
            memory._write({os.path.realpath("/w"): {"lights": "lamps", "sky": True, "small": False}})
            options = memory.load("/w")
            self.assertEqual(options, dict(memory.DEFAULTS, small=False))

    def test_in_game_light_comes_first(self):
        self.assertEqual((Settings().light_style, memory.DEFAULTS["light_style"]), ("painted", "painted"))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(memory, "_file", lambda: os.path.join(d, "worlds.json")):
            # 0.7.1 kept "lamps" in the last choice although nobody had picked it.
            memory._write({memory.LAST: {"light_style": "lamps", "size": 5}})
            self.assertEqual(memory.load_last(), {"size": 5})
            memory.save_last({"light_style": "lamps"})
            self.assertEqual(memory.load_last()["light_style"], "lamps")

    def test_the_map_starts_with_the_last_choice(self):
        found = [("a", "", True), ("c", "", True)]
        options = memory.from_settings(dict(memory.DEFAULTS), CHOICE, found, "/auto.jar")
        self.assertEqual((options["fluids"], options["small"], options["origin"], options["split"], options["use_mods"],
                          options["skip_mods"], options["jar"]), (False, False, "world", False, False, ["m.jar"], "/j.jar"))
        self.assertEqual((options["block_lights"], options["light_style"], options["sun_and_sky"], options["time"]),
                         (True, "lamps", True, 6000))
        self.assertEqual(options["packs"], [["c", "", False], ["a", "", True], ["b.zip", "/b.zip", True]])
        same = Settings(packs=[("a", ""), ("c", "")], jar="/auto.jar")
        self.assertEqual(memory.from_settings(dict(memory.DEFAULTS), same, found, "/auto.jar"), memory.DEFAULTS)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"MCB_CONFIG": os.path.join(d, "folders.json")}):
            self.assertEqual(memory.load_last(), {})
            memory.save_last(handover.pack(CHOICE))
            memory.save("/w", dict(memory.DEFAULTS, fluids=False))
            self.assertEqual(handover.unpack(memory.load_last()), CHOICE)


class Program(unittest.TestCase):
    def open(self, mode):
        m = picker.Map(handover.pack(CHOICE), [sys.executable, "-c", FAKE, mode])
        self.addCleanup(m.stop)
        return m

    def test_a_choice_comes_back(self):
        m = self.open("choose")
        self.assertTrue(until(lambda: m.poll() == "done"))
        self.assertEqual((m.choice.width, m.choice.packs), (99, CHOICE.packs))
        m.stop()
        self.assertFalse(os.path.exists(m.folder))

    def test_closed_without_a_choice(self):
        m = self.open("close")
        self.assertTrue(until(lambda: m.poll() != "running"))
        self.assertEqual((m.state, m.choice, m.error), ("done", None, ""))

    def test_a_crash_is_told(self):
        m = self.open("crash")
        self.assertTrue(until(lambda: m.poll() != "running"))
        self.assertEqual((m.state, m.error), ("failed", "The map window stopped: RuntimeError: no screen"))

    def test_to_the_front_and_end_with_blender(self):
        m = self.open("wait")
        m.show()
        shown = os.path.join(m.folder, "shown")
        m.process.stdin.flush()
        self.assertEqual(m.poll(), "running")
        m.process.stdin.close()         # what happens when Blender is gone
        self.addCleanup(lambda: os.path.exists(m.folder + "_ended") and os.remove(m.folder + "_ended"))
        self.assertTrue(until(lambda: os.path.exists(m.folder + "_ended") and m.poll() == "done"))
        with open(shown) as f:
            self.assertEqual(f.read(), "show\n")

    def test_a_missing_program(self):
        m = picker.Map({}, ["/nowhere/python"])
        self.addCleanup(m.stop)
        self.assertEqual(m.poll(), "failed")
        self.assertIn("could not be opened", m.error)


class SetUp(unittest.TestCase):
    def test_without_internet(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"MCB_ENV": os.path.join(d, "new", "python"), "PIP_NO_INDEX": "1", "PIP_CONFIG_FILE": os.devnull}
            with mock.patch.dict(os.environ, env):
                self.assertFalse(picker.ready())
                s = picker.Setup(sys.executable)
                self.addCleanup(s.stop)
                self.assertTrue(until(lambda: s.poll() != "running", 60))
                self.assertEqual(s.state, "failed")
                self.assertIn("Check your internet connection", s.error)
                self.assertTrue(os.path.isfile(picker.env_python()))
                self.assertFalse(picker.ready())        # half finished is not ready


if __name__ == "__main__":
    unittest.main()
