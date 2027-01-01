"""The main window: ties the world, the map, the 3D view and the export together."""
import os

import numpy as np
from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QPlainTextEdit,
                               QProgressBar, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

import memory
import preview3d
import style
from area import EDGE, HIGHEST, LARGEST, LOWEST, Area
from core import handover, obj, testworlds
from core.job import Settings, dimension_label, probe
from core.world import WorldError
from core.worldmap import FACES_PER_COLUMN, NOTHING, size_warning
from heightview import HeightView
from mapview import MapView
from options import OptionsWindow
from sheet import Sheet
from workers import Exporter, MapWorker, PreviewWorker
from worlds import WorldButton, WorldWindow

TITLE = "Chunkport"
EXACT = 200_000         # columns up to which the 3D view shows every block
BOTH = 1040             # window width from which map and 3D view fit side by side


def across(*items, margins=(0, 0, 0, 0), gap=8):
    line = QHBoxLayout()
    line.setContentsMargins(*margins)
    line.setSpacing(gap)
    for w in items:
        if isinstance(w, int):
            line.addStretch(w)
        elif isinstance(w, str):
            line.addWidget(style.label(w, "soft"))
        else:
            line.addWidget(w)
    return line


class Window(QWidget):
    def __init__(self, blender=None):
        """`blender`: where the choice goes if the add-on opened this window (see main.py)."""
        super().__init__()
        self.blender = blender
        self.verb = "import" if blender else "export"
        self.setObjectName("window")
        self.setWindowTitle("Choose for Blender" if blender else TITLE)
        self.setStyleSheet(style.SHEET)
        self.setMinimumSize(800, 540)
        self.resize(1280, 800)
        self.store = QSettings("mc_to_blender", "app")      # the old name, or the window would forget its size
        self.info = self.export_job = self.saved = None
        self.mapper = self.builder = self.world_map = None
        self.old_workers = []
        self.simple, self.limit, self.origin = False, EXACT, (0, 0, 0)
        self.exact_faces = None
        self.area = Area()

        # Top bar
        self.world = WorldButton()
        self.dimension = QComboBox()
        self.dimension.activated.connect(lambda _: self.begin())
        self.show_map, self.show_3d = QPushButton("Map"), QPushButton("3D view")
        self.tabs = QButtonGroup(self)
        for i, b in enumerate((self.show_map, self.show_3d)):
            b.setCheckable(True)
            self.tabs.addButton(b, i)
        self.show_map.setChecked(True)
        self.tabs.idClicked.connect(self.arrange)
        self.reading = style.label("", "soft", "small")
        self.options = style.IconButton("sliders", "Water, mods, resource packs and the game file", text="Options and packs")
        self.notice = style.label("", "warn")
        self.notice.setWordWrap(True)
        self.notice.setContentsMargins(16, 0, 16, 8)
        self.notice.hide()

        # Views
        self.map = MapView(self.area)
        self.view = preview3d.create(self.area)
        self.cut = HeightView(self.area)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(8)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.map)
        self.split.addWidget(self.view)
        self.split.setSizes([620, 430])
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.top, self.bottom = style.NumberBox(LOWEST, HIGHEST, 62), style.NumberBox(LOWEST, HIGHEST, 62)
        side = QVBoxLayout()
        side.setContentsMargins(8, 0, 12, 0)
        side.setSpacing(4)
        side.addLayout(across("Highest layer", 1, self.top))
        side.addWidget(self.cut, 1)
        side.addLayout(across("Lowest layer", 1, self.bottom))
        self.side = QWidget()
        self.side.setLayout(side)
        self.side.setFixedWidth(200)

        # Bottom bar
        self.x, self.z = style.NumberBox(-EDGE, EDGE), style.NumberBox(-EDGE, EDGE)
        self.wide, self.long = style.NumberBox(1, LARGEST, 58), style.NumberBox(1, LARGEST, 58)
        for box, tip in ((self.x, "West edge"), (self.z, "North edge"), (self.wide, "Blocks from west to east"),
                         (self.long, "Blocks from north to south"), (self.top, "Highest layer"),
                         (self.bottom, "Lowest layer")):
            box.setToolTip(tip)
            box.setAccessibleName(tip)
            box.valueChanged.connect(self.typed)
        fields = QVBoxLayout()
        fields.setSpacing(5)
        fields.addLayout(across("From X", self.x, "Z", self.z))
        fields.addLayout(across("Size", self.wide, "×", self.long, 1))
        self.size_text, self.detail = style.label("", "head"), style.label("", "soft")
        self.size_text.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.detail.setWordWrap(True)
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addStretch(1)
        words.addWidget(self.size_text)
        words.addWidget(self.detail)
        words.addStretch(1)
        self.go = QPushButton("Import into Blender" if blender else "Export OBJ…")
        self.go.setObjectName("go")
        self.go.setEnabled(False)
        self.options.setEnabled(False)
        self.go.clicked.connect(self.hand_over if blender else self.export)
        ready = QWidget()
        line = across(margins=(0, 0, 0, 0), gap=16)
        line.addLayout(words, 1)
        line.addWidget(self.go)
        ready.setLayout(line)

        self.message, self.bar, self.stop = style.label(), QProgressBar(textVisible=False), QPushButton("Stop")
        self.stop.clicked.connect(self.cancel)
        busy = QWidget()
        inner = QVBoxLayout()
        inner.addStretch(1)
        inner.addWidget(self.message)
        inner.addWidget(self.bar)
        inner.addStretch(1)
        line = across(gap=16)
        line.addLayout(inner, 1)
        line.addWidget(self.stop)
        busy.setLayout(line)

        self.result = style.label()
        self.result.setWordWrap(True)
        self.result.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.folder, self.more, self.again = QPushButton("Open folder"), QPushButton("Details"), QPushButton("Done")
        self.folder.clicked.connect(self.open_folder)
        self.again.clicked.connect(lambda: (self.report_sheet.hide(), self.foot.setCurrentIndex(0)))
        done = QWidget()
        line = across(gap=8)
        line.addWidget(self.result, 1)
        for b in (self.folder, self.more, self.again):
            line.addWidget(b)
        done.setLayout(line)
        self.foot = QStackedWidget()
        for w in (ready, busy, done):
            self.foot.addWidget(w)
        self.foot.setFixedHeight(66)

        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        page.addLayout(across(self.world, self.dimension, self.show_map, self.show_3d, 1, self.reading, self.options,
                              margins=(12, 10, 12, 10)))
        page.addWidget(self.notice)
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        middle.addWidget(self.split, 1)
        middle.addWidget(self.side)
        page.addLayout(middle, 1)
        last = across(gap=24, margins=(16, 8, 12, 8))
        last.addLayout(fields)
        last.addWidget(self.foot, 1)
        page.addLayout(last)

        # Other windows
        self.worlds, self.looks = WorldWindow(self), OptionsWindow(self, bool(blender))
        self.world.clicked.connect(lambda: self.worlds.show_for(self.info.path if self.info else None))
        self.options.clicked.connect(self.show_options)
        self.worlds.picked.connect(self.load)
        self.looks.looks_changed.connect(lambda: self.begin(keep=True))
        self.report_sheet = Sheet(self, "What was exported")
        self.report = QPlainTextEdit(readOnly=True)
        self.report_sheet.box.addWidget(self.report, 1)
        self.more.clicked.connect(self.toggle_report)

        self.later = QTimer(self, singleShot=True, interval=130)
        self.later.timeout.connect(self.push_preview)
        self.area.changed.connect(self.area_changed)
        self.map.looked.connect(self.looked)
        self.arrange()
        self.fill_fields()
        start = handover.unpack(blender.start or memory.load_last()) if blender else Settings()
        if os.path.isdir(start.world_path):
            QTimer.singleShot(0, lambda: self.info or self.resume(start))
        elif self.worlds.entries:
            QTimer.singleShot(0, lambda: self.info or self.load(self.worlds.newest()))
        else:
            self.map.close_map("No worlds found on this computer. Add a folder at the top left.")

    # -- layout ----------------------------------------------------------------------------

    def arrange(self, *_):
        both = self.width() >= BOTH
        self.show_map.setVisible(not both)
        self.show_3d.setVisible(not both)
        self.map.setVisible(both or self.show_map.isChecked())
        self.view.setVisible(both or self.show_3d.isChecked())
        self.place_report()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def place_report(self):
        self.report_sheet.setFixedSize(min(520, self.width() - 24), min(400, self.height() - 100))
        self.report_sheet.move(self.width() - self.report_sheet.width() - 12,
                               self.height() - self.report_sheet.height() - 90)

    def toggle_report(self):
        self.report_sheet.setVisible(not self.report_sheet.isVisible())
        self.report_sheet.raise_()

    def show_options(self):
        self.looks.show()
        self.looks.raise_()

    # -- choosing a world ----------------------------------------------------------------------

    def resume(self, start):
        """Begin with an earlier choice. If `width` is 0, only the world and the dimension are given."""
        self.load(start.world_path, start)
        if not self.info and self.worlds.entries:
            self.load(self.worlds.newest())

    def load(self, path, start=None):
        try:
            info = probe(path)
        except (WorldError, OSError) as e:
            self.tell(str(e))
            return
        self.info = info
        self.world.fill(info, self.worlds.loader(path))
        self.dimension.clear()
        for key in info.dimensions:
            self.dimension.addItem(dimension_label(key), key)
        known = start and start.dimension in info.dimensions
        self.dimension.setCurrentIndex(info.dimensions.index(start.dimension if known else info.dimension))
        self.dimension.setVisible(len(info.dimensions) > 1)
        self.options.setEnabled(True)
        placed = bool(start and start.width and start.length)
        self.looks.load(info, start if placed else None)
        if placed:
            x, low, z, _, _, _ = start.bounds()
            self.area.set(x=x, z=z, width=start.width, length=start.length, low=low, high=start.y_max)
        elif testworlds.size(path):
            width, length = testworlds.size(path)
            self.area.set(x=0, z=0, width=width, length=length, low=testworlds.FLOOR - 7, high=testworlds.FLOOR + 32)
            placed = True
        self.begin(placed=placed)

    def settings(self):
        a = self.area
        return Settings(world_path=self.info.path, dimension=self.dimension.currentData(), width=a.width, length=a.length,
                        center_x=a.x + a.width // 2, center_z=a.z + a.length // 2, y_min=a.low, y_max=a.high,
                        **self.looks.for_settings())

    def home(self):
        info, dim = self.info, self.dimension.currentData()
        if info.player and info.player[2] == dim:
            return info.player[:2]
        if dim == "minecraft:the_nether":
            return info.spawn[0] // 8, info.spawn[1] // 8
        return info.spawn if dim == "minecraft:overworld" else (0, 0)

    def begin(self, keep=False, placed=False):
        """Read the chosen world and dimension from the start.
        `keep`: the area and the view stay as they are. `placed`: the area does, and the view goes to it."""
        if not self.info:
            return
        keep = keep and self.world_map is not None
        self.stop_workers()
        settings = self.settings()
        has_jar = os.path.isfile(settings.jar)
        other = self.looks.fallback if settings.jar == self.looks.auto_jar else ""
        self.tell((f"Minecraft {self.info.version} is not installed, so {other} is used for shapes and textures."
                   if other else "") if has_jar else
                  "Minecraft's own game file was not found, so colours and shapes are missing. "
                  "Start this version once in the launcher, or choose the file under Options and packs.")
        self.go.setEnabled(False)
        self.simple, self.limit, self.exact_faces = False, EXACT, None
        view = self.map.center, self.map.scale, self.map.framed
        self.map.close_map("Opening the world…")
        self.cut.set_profile(None)
        self.view.clear()
        self.view.note("Opening the world…")
        m = self.mapper = MapWorker(settings, self.home(), self.area.box() if keep or placed else None)
        m.opened.connect(self.map_open)
        m.started.connect(self.map_started)
        m.painted.connect(self.map.painted)
        m.waiting.connect(self.map_waiting)
        m.profiled.connect(self.profiled)
        m.ground.connect(self.ground)
        m.failed.connect(self.map_failed)
        if keep:
            self.map.center, self.map.scale, self.map.framed = view
            m.opened.connect(lambda _: self.map_started(None))
        elif placed:
            m.opened.connect(lambda _: self.map_started((*self.area.values(),)))
        m.start()

    def stop_workers(self):
        for w in (self.mapper, self.builder):
            if w:
                w.disconnect(self)      # late news from an old world must not reach the new one
                w.disconnect(self.map)
                w.stop()
                self.old_workers.append(w)
        self.mapper = self.builder = self.world_map = None
        self.old_workers = [w for w in self.old_workers if not w.isFinished()]

    def tell(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    # -- news from the map ---------------------------------------------------------------------

    def marks(self):
        info, dim, out = self.info, self.dimension.currentData(), []
        if dim == "minecraft:overworld":
            out.append((*info.spawn, "Spawn", False))
        if info.player and info.player[2] == dim:
            out.append((info.player[0], info.player[1], "You", True))
        return out

    def map_open(self, world_map):
        self.world_map = world_map
        self.map.open(world_map, self.marks())

    def map_started(self, start):
        if start is not None:
            x, z, w, l, low, high = start
            self.map.framed = False
            self.area.set(x=x, z=z, width=w, length=l, low=low, high=high)
            self.map.show_area()
        else:
            self.map.moved()
        self.make_builder()
        self.go.setEnabled(True)
        self.area_changed()

    def map_waiting(self, left):
        self.reading.setText(f"Reading the map, {left:,} chunks left" if left else "")

    def map_failed(self, text):
        self.map.close_map(text)
        self.view.note("")
        self.reading.setText("")

    def looked(self, view):
        if self.mapper:
            self.mapper.want(view=view)

    def profiled(self, profile):
        self.cut.set_profile(profile)
        a = self.area
        rows = np.flatnonzero(profile.image[:, :, 3].any(axis=1))       # top layer first
        tops = profile.skyline[profile.skyline != NOTHING]
        high = min(a.high, int(tops.max())) + 1 if len(tops) else a.high
        low = max(a.low, profile.high - int(rows[-1])) if len(rows) else a.low
        self.view.frame(min(low, high - 1), high)
        self.summary()

    # -- the area ----------------------------------------------------------------------------------

    def typed(self):
        a = self.area
        for box, name, now in ((self.x, "x", a.x), (self.z, "z", a.z), (self.wide, "width", a.width),
                               (self.long, "length", a.length), (self.top, "high", a.high), (self.bottom, "low", a.low)):
            if box is self.sender() and box.value() != now:
                a.set(**{name: box.value()})
        self.fill_fields()

    def fill_fields(self):
        for box, value in zip((self.x, self.z, self.wide, self.long, self.bottom, self.top), self.area.values()):
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)

    def area_changed(self):
        self.fill_fields()
        self.exact_faces = None
        if self.mapper:
            self.mapper.want(area=self.area.box())
        self.later.start()
        self.summary()

    def summary(self):
        a = self.area
        self.size_text.setText(f"{a.width:,} × {a.length:,} × {a.high - a.low + 1:,} blocks")
        text, warn = "", False
        if self.world_map:
            columns = self.world_map.explored(a.x, a.z, a.width, a.length)
            text = size_warning(columns, not self.blender)
            warn = bool(text)
            if not columns:
                text, warn = f"There is nothing to {self.verb} here.", True
            elif not text and self.exact_faces is not None:
                text, warn = (f"{self.exact_faces:,} faces", False) if self.exact_faces else (
                    "No blocks between these two layers.", True)
            elif not text and (self.simple or not self.view.works):
                text = f"Roughly {columns * FACES_PER_COLUMN / 1e6:.1f} million faces"
            elif not text:
                text = "Counting faces…"
        self.detail.setText(text)
        self.detail.setProperty("warn", warn)
        self.detail.style().polish(self.detail)

    # -- the 3D view ----------------------------------------------------------------------------------

    def make_builder(self):
        if not self.view.works:
            return
        if self.builder:
            old, self.builder = self.builder, None
            old.disconnect(self)
            old.stop()
            self.old_workers.append(old)
        self.origin = self.area.x, 0, self.area.z
        self.view.clear(self.origin)
        b = self.builder = PreviewWorker(self.settings(), self.origin)
        b.planned.connect(self.planned)
        b.built.connect(lambda key, piece: self.simple or self.view.add(key, piece))
        b.textures.connect(self.view_layers)
        b.finished_box.connect(self.preview_done)
        b.too_big.connect(self.preview_too_big)
        b.failed.connect(lambda text: self.view.note("The 3D preview stopped: " + text.strip().splitlines()[-1]))
        b.start()

    def view_layers(self, layers):
        self.view.add_layers(layers)

    def push_preview(self):
        if not self.builder:
            return
        a = self.area
        if max(abs(a.x - self.origin[0]), abs(a.z - self.origin[2])) > 50_000:
            self.make_builder()         # small numbers keep the picture steady
        self.simple = a.width * a.length > self.limit
        if self.simple:
            self.builder.want(box=None)
            self.mapper.want(simple=self.origin)
            self.summary()
        else:
            self.mapper.want(simple=None)
            self.builder.want(box=a.box())

    def planned(self, keys):
        if not self.simple:
            self.view.plan(keys)
            self.view.note("Building the 3D view…")

    def preview_done(self, box, faces):
        if self.simple or box != self.area.box():
            return
        self.exact_faces = faces
        self.view.note(f"Exactly what gets {self.verb}ed: {faces:,} faces" if faces else "No blocks between these two layers")
        self.summary()

    def preview_too_big(self, box):
        if box == self.area.box():
            self.limit = self.area.width * self.area.length - 1
            self.push_preview()

    def ground(self, piece, step):
        if self.simple:
            self.view.set_ground(piece)
            columns = f"one column for {step} × {step} blocks" if step > 1 else "only the ground, as plain columns"
            self.view.note(f"Simplified, because the area is big: {columns}. The {self.verb} has every block.")

    # -- into Blender --------------------------------------------------------------------------------

    def hand_over(self):
        settings = self.settings()
        try:
            self.blender.send(settings)
        except OSError as e:
            self.tell(f"The choice could not be handed to Blender: {e.strerror}")
            return
        memory.save_last(handover.pack(settings))
        self.close()

    # -- exporting -----------------------------------------------------------------------------------

    def export(self):
        folder = self.store.value("folder", os.path.expanduser("~"))
        start = os.path.join(folder, obj.safe_name(self.info.name) + ".obj")
        path, _ = QFileDialog.getSaveFileName(self, "Save the model", start, "OBJ model (*.obj)")
        if path:
            self.store.setValue("folder", os.path.dirname(path))
            self.start(path if path.lower().endswith(".obj") else path + ".obj")

    def start(self, path):
        self.saved = path
        settings = self.settings()
        self.export_job = Exporter(settings, path, self)
        self.export_job.progress.connect(self.bar.setValue)
        self.export_job.ended.connect(self.ended)
        self.bar.setValue(0)
        self.stop.setEnabled(True)
        self.message.setText(f"Exporting {settings.width:,} × {settings.length:,} blocks…")
        self.report_sheet.hide()
        self.foot.setCurrentIndex(1)
        self.export_job.start()

    def cancel(self):
        self.export_job.requestInterruption()
        self.stop.setEnabled(False)
        self.message.setText("Stopping…")

    def ended(self, result, text):
        self.export_job.wait()
        good = result == "done"
        lines = text.splitlines() or [""]
        self.result.setText(f"Saved {os.path.basename(self.saved)}\n{lines[1]}" if good else lines[0])
        self.result.setProperty("warn", result == "failed")
        self.result.style().polish(self.result)
        self.folder.setVisible(good)
        self.more.setVisible(good or len(lines) > 1)
        self.report.setPlainText(text)
        self.foot.setCurrentIndex(2)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.saved)))

    def closeEvent(self, event):
        self.stop_workers()
        if self.export_job and self.export_job.isRunning():
            self.export_job.requestInterruption()
            self.export_job.wait()
        for w in self.old_workers:
            w.wait()
        self.view.free()
        event.accept()
