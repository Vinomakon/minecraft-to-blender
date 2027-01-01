"""The window for packs, mods, export options and the game file. Changes count at once and are kept per world."""
import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

import memory
import style
from core import detect, packinfo
from core.sky import TIMES
from lists import DATA, SwitchList

SIZES = (32, 64, 128, 256, 512)


def note(about):
    words = style.label(about, "soft")
    words.setWordWrap(True)
    return words


def text_block(title, about):
    out = QVBoxLayout()
    out.setSpacing(2)
    out.addWidget(style.label(title, "head"))
    out.addWidget(note(about))
    return out


class Choice(QWidget):
    """Two or more answers side by side, one of them chosen."""
    changed = Signal()

    def __init__(self, *answers):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        self.values = [v for v, _ in answers]
        for i, (_, text) in enumerate(answers):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setAutoDefault(False)
            self.group.addButton(b, i)
            row.addWidget(b)
        self.group.idClicked.connect(lambda _: self.changed.emit())

    def value(self):
        return self.values[max(0, self.group.checkedId())]

    def set(self, value):
        self.group.button(self.values.index(value) if value in self.values else 0).setChecked(True)


class OptionsWindow(QDialog):
    looks_changed = Signal()        # the map and the 3D view have to be made again
    export_changed = Signal()       # only the saved files differ

    def __init__(self, parent, for_blender=False):
        super().__init__(parent)
        self.setObjectName("window")
        self.setWindowTitle("Options and packs")
        self.setMinimumSize(640, 440)
        self.resize(860, 600)
        self.world = self.info = None
        self.for_blender = for_blender
        self.auto_jar, self.fallback, self.found_packs, self.filling = "", "", [], False

        self.nav = QListWidget()
        self.nav.setProperty("plain", True)
        self.nav.setProperty("nav", True)
        self.nav.addItems(["Resource packs", "Mods", "Model", "Game file"] + ["Light and sky"] * for_blender)
        self.nav.setFixedWidth(170)
        self.pages = QStackedWidget()
        # A file for other programs carries no lamps and no sky, so the last page is only for Blender.
        for page in (self.packs_page(), self.mods_page(), self.model_page(), self.game_page(), self.light_page()):
            self.pages.addWidget(page)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.for_world = style.Clipped("")
        self.for_world.setProperty("soft", True)
        self.reset = QPushButton("Reset to defaults")
        self.reset.clicked.connect(self.to_defaults)
        done = QPushButton("Done")
        done.clicked.connect(self.hide)
        for b in (self.reset, done):
            b.setAutoDefault(False)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addWidget(self.for_world, 1)
        foot.addWidget(self.reset)
        foot.addWidget(done)
        body = QHBoxLayout()
        body.setSpacing(20)
        body.addWidget(self.nav)
        body.addWidget(self.pages, 1)
        page = QVBoxLayout(self)
        page.setContentsMargins(14, 14, 14, 14)
        page.setSpacing(12)
        page.addLayout(body, 1)
        page.addLayout(foot)
        # Several clicks in a row should make the pictures again only once.
        self.wait = QTimer(self, singleShot=True, interval=400)
        self.wait.timeout.connect(self.looks_changed)

    # -- pages ------------------------------------------------------------------------------------

    @staticmethod
    def page(*parts):
        out = QWidget()
        box = QVBoxLayout(out)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(12)
        for part in parts:
            if part is None:
                box.addStretch(1)
            elif isinstance(part, int):
                box.addSpacing(part)
            elif isinstance(part, (QHBoxLayout, QVBoxLayout)):
                box.addLayout(part)
            else:
                box.addWidget(part, 1 if isinstance(part, QListWidget) else 0)
        return out

    def packs_page(self):
        self.packs = SwitchList(order=True)
        self.packs.itemChanged.connect(self.touched)
        self.packs.model().rowsMoved.connect(self.touched)
        add = QPushButton("Add pack or mod file…")
        add.setAutoDefault(False)
        add.clicked.connect(self.browse_pack)
        self.no_packs = style.label("This world's game folder has no resource packs. You can add one from a file.", "soft")
        self.no_packs.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.no_packs, 1)
        row.addStretch(0)
        row.addWidget(add)
        return self.page(text_block("Resource packs", "They change how blocks look. Drag to change the order: "
                                    "the one at the top wins, as in the game."), self.packs, row)

    def mods_page(self):
        self.use_mods = style.Switch("Use mods")
        self.use_mods.toggled.connect(self.mods_toggled)
        self.find = QLineEdit(placeholderText="Search mods", clearButtonEnabled=True)
        self.find.textChanged.connect(self.filter_mods)
        self.mods = SwitchList()
        self.mods.itemChanged.connect(self.touched)
        self.mod_count = style.label("", "soft")
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self.use_mods)
        row.addWidget(self.find, 1)
        row.addWidget(self.mod_count)
        return self.page(text_block("Mods", "Shapes and textures of modded blocks come from here. Blocks of a mod that "
                                    "is switched off become plain coloured cubes. Your game is not changed."),
                         row, self.mods)

    def model_page(self):
        self.fluids = style.Switch("Water and lava")
        self.small = style.Switch("Plants and small things, such as torches, rails and buttons")
        self.sharp = style.Switch("Keep pixels sharp in other programs")
        self.sharp_size = QComboBox()
        self.sharp_size.addItems([f"{n} pixels" for n in SIZES])
        self.sharp_size.setAccessibleName("Texture size")
        self.origin = Choice(("area", "Middle of the area"), ("world", "Same as in Minecraft"))
        self.split = Choice((True, "One object per 8 × 8 chunks"), (False, "A single object"))
        for s in (self.fluids, self.small):
            s.toggled.connect(self.touched)
        self.sharp.toggled.connect(self.export_touched)
        self.sharp.toggled.connect(self.sharp_size.setEnabled)
        self.sharp_size.currentIndexChanged.connect(self.export_touched)
        self.origin.changed.connect(self.export_touched)
        self.split.changed.connect(self.export_touched)
        size = QHBoxLayout()
        size.setContentsMargins(42, 0, 0, 0)
        size.addWidget(style.label("Enlarge small textures to", "soft"))
        size.addWidget(self.sharp_size)
        size.addStretch(1)

        def row(widget):
            line = QHBoxLayout()
            line.addWidget(widget)
            line.addStretch(1)
            return line
        zero = text_block("Zero point", "Far from 0, 0 many 3D programs get inaccurate with Minecraft's own coordinates.")
        # Blender shows sharp pixels anyway, so there this would do nothing.
        textures = () if self.for_blender else (
            text_block("Textures", "Many programs blur the tiny textures of the game unless they are enlarged."),
            self.sharp, size, 8)
        self.unused = size if self.for_blender else None        # keeps its widgets alive
        return self.page(style.label("What to include", "head"), self.fluids, self.small, 8, *textures, zero, row(self.origin), 8, style.label("Parts", "head"), row(self.split), None)

    def light_page(self):
        self.block_lights = style.Switch("Block lights", False)
        self.light_style = Choice(("painted", "In-game"), ("lamps", "Lamps"))
        self.sun_and_sky = style.Switch("Sun, moon, sky", False)
        self.time = Choice((-1, "As in the world"), *((t, n) for n, t in TIMES[:4]))
        rows = []
        for switch, part in ((self.block_lights, self.light_style), (self.sun_and_sky, self.time)):
            part.setEnabled(False)
            part.changed.connect(self.export_touched)
            switch.toggled.connect(part.setEnabled)
            switch.toggled.connect(self.export_touched)
            line = QHBoxLayout()
            line.addWidget(part)
            line.addStretch(1)
            rows.append(line)
        return self.page(text_block("Light and sky", "Both can be switched on and off in Blender at any time, without a "
                                    "new import."), 8, self.block_lights,
                         note("In-game: the light that Minecraft saved is painted on the blocks, without shadows. "
                              "Lamps light up everything in the scene and cast shadows in renders."), rows[0], 16,
                         self.sun_and_sky, note("The time can be changed and animated in Blender."), rows[1], None)

    def game_page(self):
        self.jar = QComboBox()
        self.jar.setAccessibleName("Game version")
        self.jar.activated.connect(self.jar_picked)
        find = QPushButton("Choose file…")
        find.setAutoDefault(False)
        find.clicked.connect(self.browse_jar)
        self.jar_path = style.label("", "soft", "small")
        self.jar_path.setWordWrap(True)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.jar, 1)
        row.addWidget(find)
        return self.page(text_block("Game file", "Shapes and textures of all normal blocks come from Minecraft itself. "
                                    "The version of the world is picked for you."), row, self.jar_path, None)

    # -- the current world -------------------------------------------------------------------------------

    def load(self, info, settings=None):
        """Show the options of a world: the remembered ones, or those in `settings`."""
        self.info, self.world = info, info.path
        self.for_world.setText(f"Kept for “{info.name}”")
        self.find.clear()
        options = memory.load(self.world)
        if settings:
            auto, _, _ = detect.pick_jar(info.version, info.game_dir)
            options = memory.from_settings(options, settings, detect.packs(info.game_dir), auto)
            memory.save(self.world, options)
        self.fill(options)

    def fill(self, options):
        self.filling = True
        self.auto_jar, version, exact = detect.pick_jar(self.info.version, self.info.game_dir)
        self.auto_jar = self.auto_jar or ""
        self.fallback = "" if exact else version
        self.show_jars(options["jar"] if os.path.isfile(options["jar"]) else self.auto_jar)
        for name in ("fluids", "small", "sharp", "use_mods"):
            getattr(self, name).setChecked(options[name])
        self.sharp_size.setCurrentIndex(SIZES.index(options["sharp_size"]) if options["sharp_size"] in SIZES else 2)
        self.sharp_size.setEnabled(options["sharp"])
        self.origin.set(options["origin"])
        self.split.set(options["split"])
        self.block_lights.setChecked(options["block_lights"])
        self.light_style.set(options["light_style"])
        self.sun_and_sky.setChecked(options["sun_and_sky"])
        self.time.set(options["time"])
        self.packs.clear()
        self.found_packs = detect.packs(self.info.game_dir)
        for pack in reversed(memory.merge_packs(self.found_packs, options["packs"])):
            self.add_pack(*pack)
        self.no_packs.setVisible(not self.packs.count())
        self.mods.clear()
        rows = [(packinfo.mod(path), path) for path in detect.mods(self.info.game_dir)]
        for about, path in sorted(rows, key=lambda r: r[0].name.lower()):
            base = os.path.basename(path)
            self.mods.add(about.name, about.about, about.icon, base not in options["skip_mods"], base, base)
        self.mods.setEnabled(options["use_mods"])
        self.count_mods()
        self.filling = False
        self.wait.stop()

    def add_pack(self, name, path, on, first=False):
        about = packinfo.pack(path)
        if not path:
            about.name, about.about = name.split(":")[-1].replace("_", " ").capitalize(), f"Comes with the mod {name.split(':')[0]}"
        item = self.packs.add(about.name, about.about, about.icon, on, (name, path), path or name)
        if first:
            self.packs.insertItem(0, self.packs.takeItem(self.packs.row(item)))

    def all_packs(self):
        """[(name, path, on)], the last one wins."""
        return [(*i.data(DATA), self.packs.on(i)) for i in reversed(self.packs.items())]

    def options(self):
        packs = self.all_packs()
        return {"fluids": self.fluids.isChecked(), "small": self.small.isChecked(), "sharp": self.sharp.isChecked(),
                "sharp_size": SIZES[self.sharp_size.currentIndex()], "origin": self.origin.value(),
                "split": self.split.value(), "block_lights": self.block_lights.isChecked(),
                "light_style": self.light_style.value(), "sun_and_sky": self.sun_and_sky.isChecked(),
                "time": self.time.value(), "use_mods": self.use_mods.isChecked(),
                "skip_mods": [i.data(DATA) for i in self.mods.items() if not self.mods.on(i)],
                "jar": "" if self.game_file() == self.auto_jar else self.game_file(),
                "packs": None if packs == [tuple(p) for p in self.found_packs] else [list(p) for p in packs]}

    def for_settings(self):
        """Arguments for core.job.Settings."""
        o = self.options()
        return dict(jar=self.game_file(), game_dir=self.info.game_dir, use_mods=o["use_mods"], skip_mods=o["skip_mods"],
                    packs=[(n, p) for n, p, on in self.all_packs() if on], fluids=o["fluids"], small=o["small"],
                    sharp=o["sharp"], sharp_size=o["sharp_size"], origin=o["origin"], split=o["split"],
                    block_lights=o["block_lights"], light_style=o["light_style"], sun_and_sky=o["sun_and_sky"],
                    time=o["time"])

    def export_touched(self, *_):
        if self.info and not self.filling:
            memory.save(self.world, self.options())
            self.export_changed.emit()

    def touched(self, *_):
        if self.info and not self.filling:
            self.count_mods()
            memory.save(self.world, self.options())
            self.wait.start()

    def to_defaults(self):
        if self.info:
            self.fill(dict(memory.DEFAULTS, skip_mods=[]))
            self.touched()
            self.export_changed.emit()

    # -- mods and packs ------------------------------------------------------------------------------------

    def mods_toggled(self, on):
        self.mods.setEnabled(on)
        self.touched()

    def filter_mods(self, text):
        for item in self.mods.items():
            hay = (item.text() + " " + item.data(DATA)).lower()
            item.setHidden(not all(w in hay for w in text.lower().split()))

    def count_mods(self):
        items = self.mods.items()
        on = sum(map(self.mods.on, items)) if self.use_mods.isChecked() else 0
        self.mod_count.setText(f"{on} of {len(items)} on" if items else "This world has no mods")

    def browse_pack(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose resource packs or mods", "", "Packs and mods (*.zip *.jar)")
        self.take_packs(paths)

    def take_packs(self, paths):
        for path in paths:
            if path not in [p for _, p, _ in self.all_packs()]:
                self.add_pack(os.path.basename(path), path, True, first=True)
        self.no_packs.setVisible(not self.packs.count())
        if paths:
            self.touched()

    # -- game file --------------------------------------------------------------------------------------------

    def show_jars(self, path):
        jars = sorted(detect.game_jars(self.info.game_dir).items(), key=lambda j: detect.version_key(j[0]), reverse=True)
        if path and path not in [p for _, p in jars]:
            jars.insert(0, (os.path.basename(path), path))
        self.jar.clear()
        for version, jar in jars:
            self.jar.addItem(version + ("  (fits this world best)" if jar == self.auto_jar else ""), jar)
        self.jar.setCurrentIndex(max(0, self.jar.findData(path)) if jars else -1)
        self.jar_path.setText(self.game_file() or "Minecraft was not found on this computer.")

    def game_file(self):
        return self.jar.currentData() or ""

    def jar_picked(self, _):
        self.jar_path.setText(self.game_file())
        self.touched()

    def browse_jar(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose the Minecraft version file", "", "Minecraft (*.jar)")
        if path:
            self.show_jars(path)
            self.touched()
